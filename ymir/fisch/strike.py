"""ymir: fisch.strike. Blackfairy's extra minigame, run beside the normal reeling: a marker
slides across a big sword, and the special move key (F by default) is pressed as it reaches the sword's middle hole."""
import cv2
import mss
import numpy as np
import os
import threading
import time

from ymir import events
from ymir.config import IS_WIN
from ymir.events import log, state
from ymir.fisch.blackfairy import blackfairy_paths
from ymir.paths import fisch_path
from ymir.platform_input import keyboard
from ymir.vision import debug_forget, debug_note


# the "Special move Keybind" choices, and the name each one is pressed by
SPECIAL_KEYS = {"Shift": "shift", "F": "f", "Command": "win" if IS_WIN else "command",
                "Control": "ctrl", "Alt": "alt", "Space": "space"}
PICTURES = {"sword": "blackfairy_strike_sword.png", "marker": "blackfairy_strike_marker.png"}
HOLE = 0.49             # where the middle hole is, across the sword picture
FIND_SWORD = 0.62       # match score needed (a look without the sword scores far less)
FIND_MARKER = 0.60
KEEP_SWORD = 0.50       # still there: about 0.9 with the marker on it, about 0.1 once gone
SHRINK = 0.25           # the screen is searched for the sword at this size
LEAD = 0.035            # seconds between deciding to press and the game getting the key
_sizes = {}             # screen size -> (sword width, marker height), kept between casts


def _load(name):
    """(grey picture, mask) of the solid part, or None."""
    for path in blackfairy_paths(name):
        if not path or not os.path.isfile(path):
            continue
        img = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_UNCHANGED)
        if img is None or img.ndim != 3 or img.dtype != np.uint8:
            continue
        solid = img[:, :, 3] >= 128 if img.shape[2] == 4 else np.ones(img.shape[:2], bool)
        ys, xs = np.nonzero(solid)
        if not len(ys):
            continue
        box = (slice(ys.min(), ys.max() + 1), slice(xs.min(), xs.max() + 1))
        grey = cv2.cvtColor(np.ascontiguousarray(img[:, :, :3][box]), cv2.COLOR_BGR2GRAY)
        # the whole picture's width, so HOLE stays right after the see-through edges are cut
        return grey, solid[box].astype(np.uint8) * 255, img.shape[1], int(xs.min())
    return None


def _match(img, pic, w, h):
    """(score, x, y) of the picture at w x h inside img (grey)."""
    if w < 3 or h < 8 or w > img.shape[1] or h > img.shape[0]:
        return 0.0, 0, 0
    tpl = cv2.resize(pic[0], (w, h), interpolation=cv2.INTER_AREA)
    mask = cv2.resize(pic[1], (w, h), interpolation=cv2.INTER_NEAREST)
    res = cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED, mask=mask)
    res[~np.isfinite(res) | (res > 1.001)] = 0
    _lo, score, _at, (x, y) = cv2.minMaxLoc(res)
    return score, x, y


class Strike:
    """One look at a time: find the sword, then follow the marker over it."""

    def __init__(self):
        self.sword, self.marker = _load(PICTURES["sword"]), _load(PICTURES["marker"])
        self.box = None             # the sword on screen: (x, y, w, h)
        self.size = None            # its width, remembered between sightings
        self.marker_h = None
        self.seen = []              # [(time, marker x)]
        self.gone = 0               # looks in a row without the sword
        self.side = 1               # which way the marker was going at the last press
        self.armed, self.misses, self.saved = True, 0, 0

    def find_sword(self, grey):
        """(x, y, w, h) in a picture of the whole screen, or None."""
        small = cv2.resize(grey, None, fx=SHRINK, fy=SHRINK, interpolation=cv2.INTER_AREA)
        th, tw = self.sword[0].shape
        widths = ([self.size] if self.size else
                  [int(v) for v in np.geomspace(grey.shape[1] * 0.1, grey.shape[1] * 0.6, 24)])
        best = (0.0, None)
        for width in widths:
            w, h = int(round(width * SHRINK)), int(round(width * th / tw * SHRINK))
            score, x, y = _match(small, self.sword, w, h)
            if score > best[0]:
                best = (score, (x, y, width))
        if best[0] < FIND_SWORD:
            return None
        # sharpen the size and place at full size, close to where it was found
        x, y, width = best[1]
        x, y = int(x / SHRINK), int(y / SHRINK)
        fine = (0.0, None)
        for width2 in ([width] if self.size else [int(width * f) for f in (0.94, 0.97, 1.0, 1.03, 1.06)]):
            h = int(round(width2 * th / tw))
            left, top = max(0, x - 12), max(0, y - 12)
            score, dx, dy = _match(grey[top:y + h + 20, left:x + int(width2 * 1.08) + 20], self.sword, width2, h)
            if score > fine[0]:
                fine = (score, (left + dx, top + dy, width2, h))
        if fine[0] < FIND_SWORD:
            return None
        self.size = fine[1][2]
        return fine[1]

    def still_there(self, grey):
        """Is the sword still where it was? `grey` = the band."""
        x, y, w, h = self.box
        left, top = max(0, int(x - w * 0.15)), max(0, int(y - h))      # as in band()
        x, y = x - left, y - top
        near = grey[max(0, y - 8):y + h + 8, max(0, x - 8):x + w + 8]
        return _match(near, self.sword, w, h)[0] >= KEEP_SWORD

    def target(self):
        """Screen x of the middle hole."""
        _grey, _mask, full, cut = self.sword
        x, _y, w, _h = self.box
        scale = w / self.sword[0].shape[1]
        return x + (full * HOLE - cut) * scale

    def band(self, width, height):
        """The part of the screen the marker is looked for in: (left, top, width, height)."""
        x, y, w, h = self.box
        left, top = max(0, int(x - w * 0.15)), max(0, int(y - h))
        return left, top, min(width - left, int(w * 1.3)), min(height - top, int(h * 3))

    def find_marker(self, grey):
        """x of the marker's middle inside the band, or None."""
        th, tw = self.marker[0].shape
        _x, _y, _w, sh = self.box
        heights = ([self.marker_h] if self.marker_h else
                   [int(v) for v in np.geomspace(sh * 0.6, sh * 2.2, 18)])
        best = (0.0, 0, 0, 0)
        for h in heights:
            w = max(3, int(round(h * tw / th)))
            score, x, _y = _match(grey, self.marker, w, h)
            if score > best[0]:
                best = (score, x, w, h)
        if best[0] < FIND_MARKER:
            return None
        self.marker_h = best[3]
        return best[1] + best[2] / 2.0

    def decide(self, now, x, target, width):
        """Seconds to wait before pressing the key, or None. `x` = the marker, `width` = the sword's."""
        before = self.seen[-1] if self.seen else None
        self.seen = [p for p in self.seen if now - p[0] < 0.2][-2:] + [(now, x)]   # recent only
        if not self.armed:
            # one press for each pass: ready again once it is well away, or starts over
            jumped = len(self.seen) > 1 and abs(x - self.seen[-2][1]) > width * 0.3
            # well past the hole, not merely far from it: a fast marker is pressed for early
            if (x - target) * self.side > width * 0.2 or jumped:
                self.armed, self.seen = True, [(now, x)]
            return None
        if len(self.seen) < 2:
            return None
        # it went over the hole between two looks (a slow frame, or unseen on the hole): press now
        if (before and now - before[0] < 0.2 and (before[1] - target) * (x - target) < 0
                and abs(x - before[1]) < width * 0.3):
            self.armed, self.side = False, 1 if x > before[1] else -1
            return 0.0
        if len(self.seen) > 2 and (self.seen[1][1] - self.seen[0][1]) * (x - self.seen[1][1]) < 0:
            self.seen = self.seen[1:]       # it turned round: the older step points the wrong way
        (t0, x0), (t1, x1) = self.seen[0], self.seen[-1]
        speed = (x1 - x0) / max(1e-3, t1 - t0)          # either direction
        if abs(speed) < width * 0.05:
            return None
        left = (target - x) / speed                     # time until it is on the hole
        frame = (t1 - t0) / (len(self.seen) - 1)
        if -0.02 <= left <= LEAD + frame + 0.04:    # early is fine, the wait is exact
            self.armed, self.side = False, 1 if speed > 0 else -1
            return max(0.0, left - LEAD)
        return None


class StrikeWatch(threading.Thread):
    """Looks for the minigame for as long as one reel lasts. It has its own thread so that the
    reeling is not slowed down. `pad` presses the key (it does nothing in Test overlay)."""

    def __init__(self, pad, dry=False, key="F"):
        super().__init__(daemon=True)
        self.pad, self.dry, self.done = pad, dry, threading.Event()
        self.label = key if key in SPECIAL_KEYS else "F"
        self.key = SPECIAL_KEYS[self.label]

    def stop(self):
        self.done.set()

    def run(self):
        try:
            strike = Strike()
            if strike.sword is None or strike.marker is None:
                log("strike: the sword or marker picture is missing")
                return
            screen = (events._monitor["width"], events._monitor["height"])
            strike.size, strike.marker_h = _sizes.get(screen, (None, None))
            with mss.mss() as sct:          # a grabber must stay on the thread that made it
                while not (self.done.is_set() or state["quit"]):
                    if state["paused"]:
                        self.done.wait(0.1)
                        continue
                    self.look(strike, sct)
                    if strike.size:
                        _sizes[screen] = (strike.size, strike.marker_h)
        except Exception as e:  # noqa: BLE001 - never take the reeling down with it
            log(f"strike: stopped watching ({type(e).__name__}: {e})")

    def look(self, strike, sct):
        monitor = events._monitor
        if strike.box is None:
            grey = cv2.cvtColor(np.array(sct.grab(monitor))[:, :, :3], cv2.COLOR_BGR2GRAY)
            strike.box = strike.find_sword(grey)
            if strike.box is None:
                self.done.wait(0.15)
                return
            strike.seen, strike.armed, strike.misses, strike.gone = [], True, 0, 0
            log("strike: sword on screen")
        left, top, width, height = strike.band(monitor["width"], monitor["height"])
        area = {"left": monitor["left"] + left, "top": monitor["top"] + top, "width": width, "height": height}
        now = time.time()
        pic = np.array(sct.grab(area))[:, :, :3]
        grey = cv2.cvtColor(pic, cv2.COLOR_BGR2GRAY)
        # checked first: without the sword, anything like the marker must not count
        if not strike.still_there(grey):
            strike.gone += 1
            if strike.gone >= 2:
                strike.box = None
                debug_forget("strike_sword", "strike_press_here", "strike_marker")
                log("strike: sword gone")
            return
        strike.gone = 0
        x = strike.find_marker(grey)
        self.outline(strike, None if x is None else left + x)
        if x is None:
            strike.misses += 1
            if strike.misses >= 8:          # gone, or the sword moved: search again
                strike.box = None
            return
        strike.misses = 0
        delay = strike.decide(now, left + x, strike.target(), strike.box[2])
        if delay is not None:
            if self.done.wait(delay):
                return
            if self.key == "win" and not self.dry:
                keyboard.send("left windows")      # pydirectinput sends the Windows key wrongly
            else:
                self.pad.press(self.key)
            log(f"strike: {self.label} (test overlay, not pressed)" if self.dry
                else f"strike: pressed {self.label}")
            self.save(strike, pic, left)
        self.done.wait(0.002)

    @staticmethod
    def outline(strike, marker_x):
        """For the overlay (positions are given as on a 1080p screen)."""
        k = events._scale
        x, y, w, h = strike.box

        def note(label, cx, nw):
            debug_note(label, (cx / k, (y + h / 2) / k, None, nw / k, h / k), True)

        note("strike_sword", x + w / 2, w)
        note("strike_press_here", strike.target(), max(4, w * 0.03))
        if marker_x is not None:
            note("strike_marker", marker_x, max(4, w * 0.05))

    @staticmethod
    def save(strike, pic, left):
        """Debug: what was seen at the moment of each press (the last 20)."""
        try:
            folder = fisch_path("blackfairy_debug")
            os.makedirs(folder, exist_ok=True)
            shot = np.ascontiguousarray(pic).copy()
            at = int(strike.target() - left)
            cv2.line(shot, (at, 0), (at, shot.shape[0] - 1), (0, 0, 255), 1)
            strike.saved = strike.saved % 20 + 1
            cv2.imwrite(os.path.join(folder, f"strike_{strike.saved:02d}.png"), shot)
        except Exception:  # noqa: BLE001
            pass
