"""ymir: fisch.reel."""
import cv2
import numpy as np
import os
import re
import threading
import time

from ymir.asset_data import image_conf
from ymir.events import log
from ymir.fisch.wiki import _ocr_words
from ymir.macros.files import CUSTOM_IMG_THRESHOLD, picture_path
from ymir.paths import asset_path, fisch_path
from ymir.vision import _any_size_match, relax


# x, y, width, height of the reel bar in PERCENT of the screen. A first guess for Fisch: adjust it.
REEL_DEFAULT_AREA = (30.2, 84.0, 39.7, 3.0)


def _reel_colors(text):
    """'#rrggbb,#rrggbb' -> list of BGR tuples."""
    from ymir.macros import syntax
    out = []
    for c in text.split(","):
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", c):
            raise syntax.MacroSyntaxError(f"'{c}' is not a color (use #rrggbb)")
        out.append(tuple(int(c[i:i + 2], 16) for i in (5, 3, 1)))
    return out


def _parse_reel(args):
    """reel [X Y W H] [wait=30] [fish=#434b5b] [bar=#ffffff] [tol=25] [shake=0] [cast=0]   (X Y W H in % of the screen)"""
    from ymir.macros import syntax
    opts = {"wait": "30", "fish": "#434b5b", "bar": "#f1f1f1,#ffffff", "tol": "25", "shake": "0", "cast": "0"}
    area = []
    for a in args:
        key, eq, value = a.partition("=")
        if not eq:
            area.append(syntax._macro_num(a, "reel area", 0, 100))
        elif key.lower() in opts:
            opts[key.lower()] = value
        else:
            raise syntax.MacroSyntaxError(f"'reel' has no option '{key}' (wait, fish, bar, tol, shake, cast)")
    if len(area) not in (0, 4):
        raise syntax.MacroSyntaxError("'reel' needs all of X Y W H, or none of them")
    area = tuple(area) or REEL_DEFAULT_AREA
    if area[2] <= 0 or area[3] <= 0:
        raise syntax.MacroSyntaxError("'reel' width and height must be above 0")
    return ("reel", area, syntax._macro_num(opts["wait"], "wait", 1, 600), _reel_colors(opts["fish"]),
            _reel_colors(opts["bar"]), syntax._macro_num(opts["tol"], "tol", 0, 120),
            syntax._macro_num(opts["shake"], "shake", 0, 2),
            syntax._macro_num(opts["cast"], "cast", 0, 5))


def _reel_read(img, fish, bars, tol):
    """(fish x or None, bar centre, bar width) inside the reel strip, or None without a bar."""
    pix = img.astype(np.int16)

    def columns(colors):
        mask = np.zeros(pix.shape[:2], bool)
        for c in colors:
            mask |= (np.abs(pix - np.array(c, np.int16)) <= tol).all(axis=2)
        return np.flatnonzero(mask.mean(axis=0) >= 0.3)

    f, b = columns(fish), columns(bars)
    def arrow():        # the bar loses its white when the fish gets away: follow the grey arrow
        mask = (np.abs(pix - np.array((135, 133, 132), np.int16)) <= 14).all(axis=2)
        cols = np.flatnonzero(mask.sum(axis=0) >= max(2, pix.shape[0] // 10))
        thin = len(f) and f[-1] - f[0] <= max(24, pix.shape[1] * 0.06)
        return (float(np.median(f)), float(np.median(cols)), None) if thin and len(cols) else None

    if not len(b):
        return arrow()
    # the fish marker can split the bar in two, so small gaps are joined
    runs = np.split(b, np.flatnonzero(np.diff(b) > max(4, pix.shape[1] // 25)) + 1)
    run = max(runs, key=len)
    if not pix.shape[1] * 0.08 <= run[-1] - run[0] + 1 <= pix.shape[1] * 0.95:
        return arrow()
    # a wide patch of the fish colour is scenery, not the thin fish line
    thin = len(f) and f[-1] - f[0] <= max(24, pix.shape[1] * 0.06)
    return float(np.median(f)) if thin else None, (run[0] + run[-1]) / 2.0, run[-1] - run[0] + 1


def _aria_fish(mid):
    """x of Pinion's Aria's marker: the thin upright strip whose colour changes most from top to
    bottom. Other things that change (edges, notes, sparkles) no longer hide it."""
    third = max(1, mid.shape[0] // 3)       # cyan on top, purple below: red rises going down
    top, low = mid[:third].mean(axis=0), mid[-third:].mean(axis=0)
    widest = max(24, mid.shape[1] * 0.03)
    exact = np.flatnonzero((low[:, 2] - top[:, 2] >= 25) & (top[:, 1] - low[:, 1] >= 20)
                           & (top[:, 0] >= 220) & (low[:, 0] >= 220))
    if len(exact):
        runs = [r for r in np.split(exact, np.flatnonzero(np.diff(exact) > 3) + 1)
                if 2 <= r[-1] - r[0] + 1 <= widest]
        if runs:
            return float(np.median(max(runs, key=lambda r: (low[r, 2] - top[r, 2]).mean())))
    change = mid[-third:, :, 2].mean(axis=0) - mid[:third, :, 2].mean(axis=0)
    cols = np.flatnonzero((change >= 12) & (mid.max(axis=2).mean(axis=0) >= 120))
    if not len(cols):
        return None
    runs = [r for r in np.split(cols, np.flatnonzero(np.diff(cols) > 3) + 1)
            if 2 <= r[-1] - r[0] + 1 <= widest]
    if not runs:
        return None
    return float(np.median(max(runs, key=lambda r: change[r].mean())))


def _pastel_bars(img, sat=35, val=232, least=0.08):
    """[(left, right, top row, bottom row)] of every long cyan-to-lilac glowing block (BGR picture).
    Brightness alone is not enough: white scenery, light beams and the pale track are bright too."""
    w = img.shape[1]
    hsv = cv2.cvtColor(np.ascontiguousarray(img), cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (85, sat, val), (158, 190, 255)) > 0
    rows = np.flatnonzero(mask.sum(axis=1) >= w * least)
    out = []
    if not len(rows):
        return out
    for block in np.split(rows, np.flatnonzero(np.diff(rows) > 2) + 1):
        if len(block) < 4:
            continue
        cols = np.flatnonzero(mask[block[0]:block[-1] + 1].mean(axis=0) >= 0.6)
        if not len(cols):
            continue
        # the fish marker splits the bar, so small gaps are joined
        for run in np.split(cols, np.flatnonzero(np.diff(cols) > max(4, w // 50) + 1) + 1):
            if w * least <= run[-1] - run[0] + 1 <= w * 0.7:
                out.append((int(run[0]), int(run[-1]), int(block[0]), int(block[-1])))
    return out


class BarTracker:
    """Remembers the bar. Something of another size, or too far away to have got there, is not
    the bar, unless it stays for a while (then the first guess was the wrong one)."""

    RELOCK = 0.35               # seconds a different candidate must persist

    def __init__(self):
        self.reset()

    def reset(self):
        self.bar, self.speed, self.at, self.other, self.coloured_at = None, 0.0, 0.0, None, 0.0
        self.small = None           # (width, since): a shorter bar that keeps being seen

    def _take(self, centre, width, now):
        if self.bar:
            dt = max(1e-3, now - self.at)
            self.speed = 0.6 * self.speed + 0.4 * (centre - self.bar[0]) / dt
            width = 0.85 * self.bar[1] + 0.15 * width
        self.bar, self.at, self.other = (centre, width), now, None
        return self.bar

    def pick(self, found, now, n):
        """found = [(centre, width)] in this frame. Returns the bar, or None if none is it."""
        if self.bar is None:
            return self._take(*max(found, key=lambda c: c[1]), now) if found else None
        centre, width = self.bar
        # something lying over the bar cuts it in pieces: two that together span it are one
        spans = sorted((c - w / 2, c + w / 2) for c, w in found)
        found = found + [((a + d) / 2, d - a) for i, (a, _b) in enumerate(spans)
                         for _c, d in spans[i + 1:] if abs((d - a) - width) <= width * 0.1]
        dt = now - self.at
        guess = centre + self.speed * min(dt, 0.1)
        reach = n * (0.06 + 2.5 * dt)
        best = None
        for c, w in found:
            if abs(w - width) <= width * 0.18:
                self.small = None
                cost, spot = abs(c - guess) + 2 * abs(w - width), c
            elif w < width:         # partly covered: one end still lines up, so keep the full size
                left = abs((c - w / 2) - (guess - width / 2))
                right = abs((c + w / 2) - (guess + width / 2))
                if min(left, right) > n * 0.03:
                    continue
                spot = c - w / 2 + width / 2 if left < right else c + w / 2 - width / 2
                cost = abs(spot - guess) + n * 0.02
                if not self.small or abs(w - self.small[0]) > self.small[0] * 0.08:
                    self.small = (w, now)
                elif now - self.small[1] >= 1.0:    # not just covered: it has shrunk
                    self.bar, self.speed, self.small = None, 0.0, None
                    return self._take(c, w, now)
            else:
                continue
            if abs(spot - guess) <= reach and (best is None or cost < best[0]):
                best = (cost, spot, w if abs(w - width) <= width * 0.18 else width)
        if best:
            return self._take(best[1], best[2], now)
        if found:
            c, w = max(found, key=lambda x: x[1])
            o = self.other
            if o and abs(c - o[0]) <= n * 0.08 and abs(w - o[1]) <= o[1] * 0.12:
                self.other = (c, w, o[2])
                if now - o[2] >= self.RELOCK:
                    self.bar, self.speed = None, 0.0
                    return self._take(c, w, now)
            else:
                self.other = (c, w, now)
        else:
            self.other = None
        return None


def _reel_read_crystal(img, tracker=None, now=0.0):
    """_reel_read for the rod with the glowing pastel bar. Returns (fish x, bar centre, bar width)."""
    h, w = img.shape[:2]
    blocks = _pastel_bars(img)
    found = [((a + b) / 2.0, b - a + 1) for a, b, _t, _u in blocks]
    tracker = tracker or BarTracker()
    if tracker.bar:             # once locked, short pieces count too
        found = [((a + b) / 2.0, b - a + 1) for a, b, _t, _u in _pastel_bars(img, least=0.03)]
    bar = tracker.pick(found, now, w)
    if bar is None and tracker.bar:             # dimmed: look for a weaker but still coloured bar
        waiting = tracker.other
        dim = _pastel_bars(img, sat=60, val=170)
        bar = tracker.pick([((a + b) / 2.0, b - a + 1) for a, b, _t, _u in dim], now, w)
        if bar is None:
            tracker.other = waiting
    if bar:
        tracker.coloured_at = now
    top, bottom = h // 4, max(h // 4 + 2, h - h // 4)
    if blocks:                          # read the marker in the bar's own rows
        best = max(blocks, key=lambda k: k[1] - k[0])
        if best[3] - best[2] >= 6:
            top, bottom = best[2] + 1, best[3]
    fish_x = _aria_fish(img[top:bottom].astype(np.int16))
    if fish_x is None:                  # those rows may belong to something else: try the middle
        fish_x = _aria_fish(img[h // 4:max(h // 4 + 2, h - h // 4)].astype(np.int16))
    return (fish_x, bar[0], bar[1]) if bar else None


ARIA = "Pinion's Aria"


def note_zone(area):
    """The part of the screen above the reel region where Pinion's Aria drops its notes (in %)."""
    x, y, w, h = area
    top = max(5.0, y - 55.0)
    return (x, top, w, max(1.0, y - 0.5 - top))


def _find_notes(img):
    """(centre x, centre y, width, height) of every glowing pastel note in the picture (BGR)."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (98, 25, 200), (160, 150, 255))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    n, _labels, stats, _c = cv2.connectedComponentsWithStats(mask)
    W = img.shape[1]
    out = []
    for x, y, w, h, area in stats[1:n]:
        if W * 0.025 <= h <= W * 0.14 and W * 0.015 <= w <= W * 0.13 and 0.18 <= area / (w * h) <= 0.7:
            out.append((float(x + w / 2), float(y + h / 2), int(w), int(h)))
    return out


NOTE_PICTURES = ("note_single.png", "note_double.png")


def load_note_shapes():
    """The note pictures, if there are any, as grey shapes cropped to the note."""
    out = []
    for name in NOTE_PICTURES:
        path = picture_path(name)       # your own or the macro's, else the one that comes with ymir
        if not path:
            path = asset_path(os.path.join("fisch", "pinions_aria", name))
        if not os.path.isfile(path):
            continue
        img = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_UNCHANGED)
        if img is None:
            log(f"reel: could not read {name}")
            continue
        if img.ndim == 3 and img.shape[2] == 4 and img[:, :, 3].min() < 128:
            alpha = img[:, :, 3]                        # see-through background: match the outline
            x, y, w, h = cv2.boundingRect((alpha > 40).astype(np.uint8))
            pad = max(2, h // 12)
            out.append(cv2.copyMakeBorder(alpha[y:y + h, x:x + w], pad, pad, pad, pad,
                                          cv2.BORDER_CONSTANT, value=0))
        else:                                           # a screenshot: match it as it looks
            out.append(img if img.ndim == 2 else img[:, :, :3].max(axis=2))
    return out


def _match_notes(img, shapes, locked, threshold=0.7):
    """_find_notes by picture. The size on screen is not known, so several are tried."""
    bright = cv2.resize(img.max(axis=2), None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    W = bright.shape[1]
    hits = []
    for i, shape in enumerate(shapes):
        sizes = np.geomspace(0.05, 0.14, 9)              # picture height, as a part of the width
        if i in locked:                                  # size already known: only try that one
            sizes = [locked[i]]
        best = 0.0
        for size in sizes:
            h = int(W * size)
            w = int(h * shape.shape[1] / shape.shape[0])
            if h < 8 or w < 5 or h >= bright.shape[0] or w >= W:
                continue
            res = cv2.matchTemplate(bright, cv2.resize(shape, (w, h), interpolation=cv2.INTER_AREA),
                                    cv2.TM_CCOEFF_NORMED)
            for _ in range(4):
                _low, score, _at, (x, y) = cv2.minMaxLoc(res)
                if not threshold <= score <= 1.01:
                    break
                if score >= 0.8 and score > best:
                    best, locked[i] = score, size
                hits.append((score, 2.0 * x + w, 2.0 * y + h, 2 * w, 2 * h))
                res[max(0, y - h // 2):y + h // 2 + 1, max(0, x - w // 2):x + w // 2 + 1] = -1
    out = []
    for _score, x, y, w, h in sorted(hits, reverse=True):       # best first, no doubles
        if all(abs(x - a) > (w + c) / 4 or abs(y - b) > (h + d) / 4 for a, b, c, d in out):
            out.append((float(x), float(y), int(w), int(h)))
    return out


def _save_later(path, img):
    """Writing a PNG is slow, so do it on a thread and keep the reel loop running."""
    threading.Thread(target=cv2.imwrite, args=(path, img), daemon=True).start()


class NoteChaser:
    """Follows the falling notes and moves the bar under them one after another.
    All notes fall at about the same speed, so that speed is learnt and used for every note."""
    bird = True                 # skip what rides on the fish marker
    folder = "aria_debug"

    def __init__(self):
        self.tracks, self.goal, self.looked_at = [], None, 0.0
        self.saved, self.saved_at = 0, 0.0
        self.falling_all = []
        self.missed = 0
        self.fall = 0.0             # learnt falling speed, pixels per second
        self.bar_x = None

    def judge(self, now, bar_x, bar_w, zone_h):
        """When a note lands, was the bar under it?"""
        self.bar_x = bar_x
        for t in self.tracks:
            if t.get("judged"):
                continue
            if t in self.falling_all and now - t["t"] < 0.1:
                t["land"] = t["t"] + max(0.0, zone_h - t["y"]) / t["vy"]
            if "land" not in t or now < t["land"] - 0.1:
                continue
            if abs(t["x"] - bar_x) <= bar_w / 2 + t["w"] * 0.4:
                t["judged"] = True
            elif now >= t["land"] + 0.2:
                t["judged"] = True
                if t["y"] >= zone_h * 0.5:      # lost sight of it high up: not enough to tell
                    self.missed += 1
                    log(f"reel: missed a note ({self.missed} so far) - going for the next one")

    def update(self, found, now, width, zone_h, fish_x):
        old, self.tracks = self.tracks, []
        for x, y, w, h in found:
            # the bird that rides on the fish marker has the same colours: leave it out
            if self.bird and abs(x - fish_x) < width * 0.06 and y + h / 2 > zone_h - width * 0.11:
                continue
            near = []
            for t in old:       # compare with where each note should be by now
                expected = t["y"] + t["vy"] * (now - t["t"])
                if abs(t["x"] - x) < width * 0.04 and y - t["y"] >= -3 and abs(y - expected) < width * 0.12:
                    near.append((abs(y - expected), len(near), t))
            if near:
                t = min(near)[2]
                old.remove(t)
                if abs(y - t["y"]) < 1 and now - t["t"] < 0.05:     # same game frame again
                    self.tracks.append(t)
                    continue
                if now - t["t"] > 0.005:
                    vy = (y - t["y"]) / (now - t["t"])
                    t.update(vy=vy if not t["vy"] else 0.6 * t["vy"] + 0.4 * vy)
                t.update(x=x, y=y, t=now, w=w, h=h, seen=t["seen"] + 1)
            else:
                t = dict(x=x, y=y, y0=y, t=now, w=w, h=h, vy=self.fall, seen=1)
            self.tracks.append(t)
        # a note hidden for a moment, or just before landing, is still followed
        self.tracks += [t for t in old if now - t["t"] < 0.3 or
                        ("land" in t and not t.get("judged") and now < t["land"] + 0.25)]
        speeds = sorted(t["vy"] for t in self.tracks
                        if t["seen"] >= 3 and t["y"] - t["y0"] >= width * 0.03 and t["vy"] > 0)
        if speeds:
            mid = speeds[len(speeds) // 2]        # smoothed, so one burst of debris can't swing it
            self.fall = 0.8 * self.fall + 0.2 * mid if self.fall else mid
        self.falling_all = self.falling(width)

    def snapshot(self, pic, found, now):
        """Keeps a few pictures of what was searched (boxes = seen as a note), to fix misses."""
        if self.saved >= 20 or now - self.saved_at < 0.4:
            return
        self.saved, self.saved_at = self.saved + 1, now
        try:
            folder = fisch_path(self.folder)
            os.makedirs(folder, exist_ok=True)
            shot = pic.copy()
            for x, y, w, h in found:
                cv2.rectangle(shot, (int(x - w / 2), int(y - h / 2)), (int(x + w / 2), int(y + h / 2)),
                              (0, 255, 0), 2)
            _save_later(os.path.join(folder, f"{self.saved:02d}.png"), shot)
        except Exception:  # noqa: BLE001
            pass

    def falling(self, width):
        """Only things that really move down count, so still scenery is ignored."""
        return [t for t in self.tracks
                if t["seen"] >= (2 if self.fall else 3)
                and t["y"] - t["y0"] >= width * (0.004 if self.fall else 0.01) and t["vy"] > 0
                and (not self.fall or 0.6 * self.fall <= t["vy"] <= 1.6 * self.fall)]

    def shown(self, now, width, zone_h):
        """What the overlay draws."""
        return self.falling(width)

    def aim(self, now, fish_x, bar_w, width, zone_h):
        """Where the bar should go: under the next note it can still reach, otherwise on the fish."""
        soon = []
        at, speed = fish_x if self.bar_x is None else self.bar_x, width * 0.7   # rough bar speed
        for t in self.falling(width):
            eta = (zone_h - t["y"]) / t["vy"] - (now - t["t"])
            # leave the fish only when it is time to travel there (plus a margin)
            if -0.08 <= eta <= min(3.0, abs(t["x"] - at) / speed + 0.6):
                soon.append((eta, t["x"]))
        soon.sort()
        for i, (eta, x) in enumerate(soon):
            # too far to make it: let it go, so the following one is not lost as well
            if abs(x - at) - bar_w / 2 > speed * max(0.0, eta) + width * 0.08 and i + 1 < len(soon):
                continue
            self.goal = x
            for later, other in soon[i + 1:]:       # two landing together: get under both
                if later - eta < 0.25 and abs(other - x) <= bar_w * 0.8:
                    self.goal = (x + other) / 2
                    break
            reach = max(0.0, bar_w * 0.2 - abs(self.goal - x) / 2)
            return max(self.goal - reach, min(self.goal + reach, fish_x))
        self.goal = None
        return fish_x


def _reel_find_aria(img, tracker, now):
    """_reel_read_crystal, and if the bar dims or changes colour, follow it by its edges for a
    few seconds, only close to where it was."""
    hit = _reel_read_crystal(img, tracker, now)
    if hit or tracker.bar is None or now - tracker.coloured_at > 4.0:
        return hit
    pix = img.astype(np.int16)
    shape = _bar_by_shape(pix, tracker.bar, False)
    waiting = tracker.other
    shape = tracker.pick([shape], now, img.shape[1]) if shape else None
    if shape is None:
        tracker.other = waiting
        return None
    h = img.shape[0]
    return (_aria_fish(pix[h // 4:max(h // 4 + 2, h - h // 4)]), shape[0], shape[1])


_shake_seen = {"at": 0.0, "readable": False, "busy": False}


def _look_for_shake_picture(screen, tpl, taken_at):
    """Thread: search for the person's shake.png at several sizes, so its scale need not be exact."""
    try:
        sizes = tuple(n / 20 for n in range(10, 33))        # 0.5x to 1.6x
        small = cv2.resize(screen, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)    # not the shared cache
        match = _any_size_match(screen, small, tpl, sizes, 3)[0]
        if match and match[2] >= relax(image_conf("shake.png", CUSTOM_IMG_THRESHOLD)):
            _shake_seen.update(at=taken_at, readable=True)
    finally:
        _shake_seen["busy"] = False


def look_for_shake(shot):
    """Reads a picture of the screen for the game's SHAKE button (slow, so it runs on a thread)."""
    try:
        if any(word[4].strip(" !.").lower() == "shake" for word in _ocr_words(shot)):
            _shake_seen.update(at=time.time(), readable=True)
    except Exception as e:  # noqa: BLE001
        log(f"reel: could not look for the shake button: {e}")
    finally:
        _shake_seen["busy"] = False


def _column_edges(pix):
    """(column, strength) of every upright edge that runs through most of the strip's height."""
    step = np.abs(pix[:, 2:] - pix[:, :-2]).max(axis=2)
    grad = np.percentile(step, 40, axis=0)          # 60% of the rows must see it
    out = []
    for i in np.flatnonzero(grad >= 10):
        if grad[i] >= grad[max(0, i - 2):i + 3].max() and (not out or i + 1 - out[-1][0] > 3):
            out.append((int(i) + 1, float(grad[i])))
    return out


def _bar_by_shape(pix, last, anywhere):
    """(centre, width) of the bar whatever its colour: two upright edges as far apart as the bar
    was last seen, close to where it was. None if nothing fits."""
    n = pix.shape[1]
    centre, width = last
    edges = _column_edges(pix)
    ends = [(x, 10.0) for x in (0, n) if all(abs(x - e) > 3 for e, _g in edges)]   # pinned at an end
    edges = sorted(edges + ends)
    reach = n if anywhere else n * 0.18
    best, best_score = None, None
    for i, (a, ga) in enumerate(edges):
        for b, gb in edges[i + 1:]:
            off, moved = abs((b - a) - width), abs((a + b) / 2.0 - centre)
            if off > max(5.0, width * 0.07) or moved > reach or (a == 0 and b == n):
                continue
            score = min(ga, gb) - 80.0 * moved / n - 3.0 * off
            if best_score is None or score > best_score:
                best, best_score = ((a + b) / 2.0, float(b - a)), score
    return best


def _reel_find(img, fish, bars, tol, last=None, anywhere=False):
    """_reel_read, plus: once the bar has been seen, keep following it even when it changes colour.
    last = (centre, width) of the bar in the previous frames."""
    hit = _reel_read(img, fish, bars, tol)
    if last is None:
        return hit
    n = img.shape[1]
    if hit and hit[2] and abs(hit[2] - last[1]) <= last[1] * 0.15 and (anywhere or abs(hit[1] - last[0]) <= n * 0.25):
        return hit                                  # the usual colour, where the bar should be
    pix = img.astype(np.int16)
    shape = _bar_by_shape(pix, last, anywhere)
    if shape is None:
        return hit
    mask = np.zeros(pix.shape[:2], bool)
    for c in fish:
        mask |= (np.abs(pix - np.array(c, np.int16)) <= tol).all(axis=2)
    f = np.flatnonzero(mask.mean(axis=0) >= 0.3)
    thin = len(f) and f[-1] - f[0] <= max(24, n * 0.06)
    return (float(np.median(f)) if thin else None, shape[0], shape[1])


def find_aria_bar(img):
    """find_reel_bar for Pinion's Aria: needs the pastel bar and its two-colour fish marker."""
    H, W = img.shape[:2]
    y0, x0 = int(H * 0.60), int(W * 0.15)
    for a, b, top, bottom in _pastel_bars(img[y0:int(H * 0.96), x0:int(W * 0.85)]):
        a, b, top, bottom = a + x0, b + x0, top + y0, bottom + y0
        h = bottom - top + 1
        if not (H * 0.012 <= h <= H * 0.07 and W * 0.035 <= b - a <= W * 0.3):
            continue
        band = img[top + h // 6:bottom + 1 - h // 6]        # the bar is a bit taller than its track
        left, right = int(W * 0.302), int(W * 0.699)
        if a < left - 3 or b > right + 3:
            continue
        if _aria_fish(band[:, left:right].astype(np.int16)) is not None:
            return [round(100.0 * v, 2) for v in
                    (left / W, (top + h // 6) / H, (right - left) / W, band.shape[0] / H)]
    return None
