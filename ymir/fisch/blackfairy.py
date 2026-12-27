"""ymir: fisch.blackfairy."""
import cv2
import numpy as np
import os
import time

from ymir.config import BASE_HEIGHT, SCALE_THRESHOLD_RELAX
from ymir.events import log
from ymir.fisch.bar_finder import fisch_settings
from ymir.fisch.levels import screen_box
from ymir.fisch.reel import _save_later
from ymir.macros.files import builtin_dir, pack_file
from ymir.paths import asset_path, fisch_path, override_path
from ymir.preferences import settings
from ymir.vision import debug_note
from ymir import events


# ----- Blackfairy: the reel is followed by pictures instead of colours -----
BLACKFAIRY = "Blackfairy"


BLACKFAIRY_PICTURES = {"bar": "blackfairy_bar.png", "fish": "blackfairy_fish.png",
                       "reel": "blackfairy_reel.png"}


BF_FIND, BF_KEEP = 0.65, 0.50       # score needed to lock on / to keep following


_bf_pictures = {}                   # "bar" -> (picture, mask or None)


_bf_sizes = {}                      # "bar" -> (w, h) as last seen on this screen


_bf_missing_said = set()


_bf_loaded_said = set()


_bf_track_seen = False              # was blackfairy_reel.png itself found?


def blackfairy_paths(name):
    """Every place a Blackfairy picture may be, best first."""
    return [override_path(name), pack_file("images", name),
            os.path.join(builtin_dir(), "fisch_auto", "images", name),
            os.path.join(builtin_dir(), "fisch_auto", "images", "blackfairy", name),
            asset_path(os.path.join("fisch", name)), asset_path(name)]


def blackfairy_picture(kind):
    """(grey picture, mask of its solid pixels or None), or None. See blackfairy_paths."""
    if kind in _bf_pictures:
        return _bf_pictures[kind]
    name = BLACKFAIRY_PICTURES[kind]
    for path in blackfairy_paths(name):
        if not path or not os.path.exists(path):
            continue
        img = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_UNCHANGED)
        if img is None or img.dtype != np.uint8:
            continue
        mask = None
        if img.ndim == 2:
            img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        elif img.shape[2] == 4:             # cut away see-through borders, ignore see-through pixels
            solid = img[:, :, 3] >= 128
            if not solid.any():
                continue
            ys, xs = np.nonzero(solid)
            img = img[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
            solid = img[:, :, 3] >= 128
            mask = None if solid.all() else np.dstack([solid.astype(np.uint8) * 255] * 3)
            img = img[:, :, :3].copy()
        grey = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)       # grey is three times quicker to match
        _bf_pictures[kind] = (grey, None if mask is None else mask[:, :, 0])
        if path not in _bf_loaded_said:
            _bf_loaded_said.add(path)
            log(f"reel: loaded {name} from {path}")
        return _bf_pictures[kind]
    if kind not in _bf_missing_said:
        _bf_missing_said.add(kind)
        looked = ", ".join(os.path.dirname(p) for p in blackfairy_paths(name) if p)
        log(f"reel: {name} not found or unreadable - looked in: {looked}")
    return None


def _bf_match(img, pic, w, h):
    """(score, left, top) of the picture at size w x h inside img (img and picture in grey)."""
    tpl, mask = pic
    if w < 3 or h < 3 or w > img.shape[1] or h > img.shape[0]:
        return 0.0, 0, 0
    t = cv2.resize(tpl, (w, h), interpolation=cv2.INTER_AREA)
    if mask is None:
        res = cv2.matchTemplate(img, t, cv2.TM_CCOEFF_NORMED)
    else:
        m = cv2.resize(mask, (w, h), interpolation=cv2.INTER_NEAREST)
        res = cv2.matchTemplate(img, t, cv2.TM_CCOEFF_NORMED, mask=m)
    res[~np.isfinite(res) | (res > 1.001)] = 0      # flat patches give nonsense with a mask
    _lo, score, _a, (x, y) = cv2.minMaxLoc(res)
    return score, x, y


def _bf_search(img, pic, sizes):
    """Try every (w, h) on a shrunk copy, then fine-tune the best one around where it was found.
    (score, x, y, w, h)."""
    k = 0.5 if min(h for _w, h in sizes) < 40 else 0.33
    small = cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    best = (0.0, 0, 0, 0, 0)
    for w, h in sizes:
        score, x, y = _bf_match(small, pic, int(round(w * k)), int(round(h * k)))
        if score > best[0]:
            best = (score, int(x / k), int(y / k), w, h)
    if not best[3]:
        return best
    _s, x0, y0, w0, h0 = best
    left, top = max(0, x0 - 12), max(0, y0 - 12)
    near = img[top:y0 + h0 + 16, left:x0 + w0 + 16 + w0 // 10]
    out = (0.0, 0, 0, 0, 0)
    for w in sorted({max(3, int(w0 * f)) for f in (0.92, 0.96, 1.0, 1.04, 1.08)}):
        for h in sorted({max(3, h0 + d) for d in (-3, -1, 0, 1, 3)}):
            score, x, y = _bf_match(near, pic, w, h)
            if score > out[0]:
                out = (score, x + left, y + top, w, h)
    return out


def _bf_bar_sizes(track_width, screen_height):
    """Bar sizes to try, evenly spread by ratio so small and large bars are covered alike."""
    return [(int(w), int(h)) for w in np.geomspace(track_width * 0.04, track_width * 0.95, 34)
            for h in np.unique(np.geomspace(max(5, screen_height * 0.007), screen_height * 0.09, 12).astype(int))]


def _bf_find(img, kind, track_width):
    """(score, x, y, w, h) of one picture. The size is remembered once it has been found."""
    pic = blackfairy_picture(kind)
    if pic is None:
        return None
    if kind in _bf_sizes:
        w, h = _bf_sizes[kind]
        score, x, y = _bf_match(img, pic, w, h)
        if score >= BF_KEEP:
            return score, x, y, w, h
        return None
    ph, pw = pic[0].shape[:2]
    top = img.shape[0]
    if kind == "fish":              # keeps its shape, roughly
        sizes = [(int(round(h * pw / ph * stretch)), int(h)) for stretch in (0.8, 1.0, 1.25)
                 for h in np.unique(np.geomspace(max(5, top * 0.15), top, 22).astype(int))]
    else:                           # the bar's length depends on the rod, so width is free
        sizes = _bf_bar_sizes(track_width, top / 3)
    best = _bf_search(img, pic, sizes)
    if best[0] >= BF_FIND:
        return best
    if kind == "fish":              # something covers part of it: try one half at a time
        for start, end, upright in BF_FISH_PARTS:
            piece = _bf_piece(pic, start, end, upright)
            share_w, share_h = (1.0, end - start) if upright else (end - start, 1.0)
            score, x, y, w, h = _bf_search(img, piece, [(max(3, int(a * share_w)), max(3, int(b * share_h)))
                                                        for a, b in sizes])
            if score >= 0.75:
                full_w, full_h = int(round(w / share_w)), int(round(h / share_h))
                x -= 0 if upright else int(full_w * start)
                y -= int(full_h * start) if upright else 0
                return score, x, y, full_w, full_h
    return None


_bf_last = {}           # "centre", "width" of the bar in the previous frame


BF_PART = 0.45          # score needed for a piece of a picture near where it should be


# pieces of each picture as (from, to); whatever covers one piece leaves the others to be found
BF_BAR_PARTS = {"left": (0.0, 0.2), "middle": (0.35, 0.65), "right": (0.8, 1.0)}


# (from, to, True = a slice of the height, False = of the width)
BF_FISH_PARTS = ((0.0, 0.4, True), (0.6, 1.0, True), (0.0, 0.5, False), (0.5, 1.0, False))


def _bf_piece(pic, start, end, upright=False):
    """The part of a picture from `start` to `end` of its width (or of its height)."""
    grey, mask = pic
    size = grey.shape[0 if upright else 1]
    cut = slice(int(size * start), max(int(size * start) + 2, int(size * end)))
    index = (cut, slice(None)) if upright else (slice(None), cut)
    return grey[index], None if mask is None else mask[index]


def _bf_part(img, name, centre, width, reach):
    """(score, left edge, width) of one piece of the bar within `reach` of where it should be,
    or None. The piece may be a bit longer or shorter than last time."""
    start, end = BF_BAR_PARTS[name]
    piece = _bf_piece(blackfairy_picture("bar"), start, end)
    h = _bf_sizes["bar"][1]
    expect = centre - width / 2 + width * start
    size = width * (end - start)
    x0 = max(0, int(expect - reach))
    window = img[:, x0:int(expect + size * 1.2 + reach)]
    best = None
    for stretch in (0.85, 1.0, 1.18):
        w = int(round(size * stretch))
        score, x, _y = _bf_match(window, piece, w, h)
        if score >= BF_PART and (best is None or score > best[0]):
            best = (score, float(x0 + x), float(w))
    return best


def _bf_bar(img):
    """(centre, width) of the bar, from whichever parts of it can be seen, or None."""
    n = img.shape[1]
    centre, width = _bf_last["centre"], _bf_last["width"]
    reach = max(n * 0.12, width * 0.5)
    left = _bf_part(img, "left", centre, width, reach)
    right = _bf_part(img, "right", centre, width, reach)
    # both ends: this also measures a bar that has grown or shrunk
    if left and right:
        span = right[1] + right[2] - left[1]
        if 0.6 * width <= span <= 1.6 * width:
            return left[1] + span / 2, span
    w, h = _bf_sizes["bar"]
    score, x, _y = _bf_match(img, blackfairy_picture("bar"), w, h)
    if score >= BF_KEEP and abs(x + w / 2 - centre) <= reach:
        return x + w / 2, float(w)
    # one end only: the other is covered, so keep the last width
    ends = [(left[0], left[1] + width / 2)] if left else []
    if right:
        ends.append((right[0], right[1] + right[2] - width / 2))
    if ends:        # of two that disagree, believe the one that moved least
        return min(ends, key=lambda e: abs(e[1] - centre))[1], width
    middle = _bf_part(img, "middle", centre, width, reach)
    return (middle[1] + middle[2] / 2, width) if middle else None


def _bf_fish(img):
    """x of the fish's middle, or None. Its top and bottom stick out past the bar, so they are
    tried on their own when the whole picture is hidden."""
    pic = blackfairy_picture("fish")
    if pic is None or "fish" not in _bf_sizes:
        return None
    w, h = _bf_sizes["fish"]
    score, x, _y = _bf_match(img, pic, w, h)
    if score >= BF_KEEP:
        return x + w / 2.0
    best = None
    for start, end, upright in BF_FISH_PARTS:
        piece = _bf_piece(pic, start, end, upright)
        pw, ph = (w, int(h * (end - start))) if upright else (int(w * (end - start)), h)
        score, x, _y = _bf_match(img, piece, pw, ph)
        if score >= 0.6 and (best is None or score > best[0]):
            left = x if upright else x - w * start      # where the whole fish would begin
            best = (score, left + w / 2.0)
    return best[1] if best else None


_bfx = {"pics": False, "h": 0, "top": 0, "bar": None, "scale": None, "fish_scale": None, "cache": {}, "known": {}, "misses": 0}


def _bfx_load(source):
    """(grey picture, mask or None) from a file path or PNG bytes, kept in memory."""
    key = source if isinstance(source, str) else "built in sword"
    stamp = os.path.getmtime(source) if isinstance(source, str) else 0
    hit = _bfx["cache"].get(key)
    if hit and hit[0] == stamp:
        return hit[1]
    data = np.fromfile(source, np.uint8) if isinstance(source, str) else np.frombuffer(source, np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_UNCHANGED)
    pic = None
    if img is not None and img.dtype == np.uint8:
        if img.ndim == 2:
            pic = img, None
        else:
            mask = None
            if img.shape[2] == 4 and img[:, :, 3].min() < 128:
                mask = (img[:, :, 3] >= 128).astype(np.uint8) * 255
            pic = cv2.cvtColor(img[:, :, :3], cv2.COLOR_BGR2GRAY), mask
    _bfx["cache"][key] = (stamp, pic)
    return pic


def _sword_png():
    """The bytes of the built-in sword picture (image/fisch/blackfairy_sword.png)."""
    with open(asset_path(os.path.join("fisch", "blackfairy_sword.png")), "rb") as f:
        return f.read()


def _bfx_picture(kind):
    for path in blackfairy_paths(BLACKFAIRY_PICTURES[kind]):
        if path and os.path.isfile(path):
            return _bfx_load(path)
    return None


def _bfx_match(img, pic, scale):
    """(score, x, y, w, h) of the picture at `scale` inside img (grey)."""
    tpl, mask = pic
    w, h = int(round(tpl.shape[1] * scale[0])), int(round(tpl.shape[0] * scale[1]))
    if w < 4 or h < 4 or w > img.shape[1] or h > img.shape[0]:
        return 0.0, 0, 0, w, h
    t = cv2.resize(tpl, (w, h), interpolation=cv2.INTER_AREA)
    m = None if mask is None else cv2.resize(mask, (w, h), interpolation=cv2.INTER_NEAREST)
    res = cv2.matchTemplate(img, t, cv2.TM_CCOEFF_NORMED, mask=m)
    res[~np.isfinite(res) | (res > 1.001)] = 0
    _lo, score, _at, (x, y) = cv2.minMaxLoc(res)
    return score, x, y, w, h


def _bfx_near(img, pic, scale, x, reach, least):
    """_bfx_match close to x first (much quicker), across the whole strip only if it isn't there."""
    f = min(1.0, BASE_HEIGHT / events._monitor["height"])     # big screens: match on a smaller copy
    if f < 1:
        img = cv2.resize(img, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
        scale, reach = (scale[0] * f, scale[1] * f), reach * f
        x = None if x is None else x * f
    w = int(round(pic[0].shape[1] * scale[0]))
    if x is not None:
        x0 = max(0, int(x - w / 2 - reach))
        score, mx, y, mw, h = _bfx_match(img[:, x0:int(x + w / 2 + reach)], pic, scale)
        if score >= least:
            return tuple([score] + [int(round(v / f)) for v in (x0 + mx, y, mw, h)])
    score, mx, y, mw, h = _bfx_match(img, pic, scale)
    return tuple([score] + [int(round(v / f)) for v in (mx, y, mw, h)])


def _bfx_res():
    """How much to resize the 1080p pictures for this screen (by height)."""
    return events._monitor["height"] / BASE_HEIGHT


def _bfx_stretches():
    """Width / height corrections to try. 1.0 = the game keeps the picture's shape; `wide` = it
    stretches with the screen, as on 16:10, 5:4 and 4:3."""
    wide = (events._monitor["width"] / events._monitor["height"]) / (16 / 9)
    if abs(wide - 1.0) < 0.03:
        return [1.0]
    return [1.0, wide ** 0.5, wide]


def _bfx_least(score=0.65):
    """A resized picture is blurrier, so ask a bit less of it away from 1920x1080."""
    exact = events._monitor["width"] == 1920 and events._monitor["height"] == BASE_HEIGHT
    return score if exact else score - SCALE_THRESHOLD_RELAX


def _bfx_search(img, pic):
    """(score, x, y, w, h, (x scale, y scale)) trying every size and shape. Slow next to one
    match, so it is only used until the size for this screen is known."""
    base = _bfx_res()
    k = min(1.0, 360.0 / events._monitor["height"])      # rough search on a copy of a 360 tall screen
    small = cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    # 1.0 as well as base: a picture you took yourself is already this screen's size
    heights = sorted(set(base * np.geomspace(0.6, 1.7, 13)) | {base, 1.0})
    found = []
    for r in _bfx_stretches():      # the best of every shape, so no shape is left out
        sy, rough = max(((v, _bfx_match(small, pic, (v * r * k, v * k))) for v in heights), key=lambda t: t[1][0])
        _score, rx, ry, rw, rh = (int(v / k) if i else v for i, v in enumerate(rough))
        pad = int(6 / k) + 4        # then look closely, only around where that was
        left, top = max(0, rx - pad - rw // 10), max(0, ry - pad)
        around = img[top:ry + rh + pad + rh // 10, left:rx + rw + pad + rw // 10]
        for a in (0.96, 1.0, 1.04):
            for b in (0.96, 1.0, 1.04):
                n = (sy * r * a, sy * b)
                score, x, y, w, h = _bfx_match(around, pic, n)
                found.append((score, x + left, y + top, w, h, n))
    top = max(f[0] for f in found)
    # a narrower copy of a plain bar scores about as well as the whole one: take the widest of those
    return max((f for f in found if f[0] >= top - 0.03), key=lambda f: (f[3], f[0]))


def _bfx_locate(img, pic):
    """(score, x, y, w, h) of the bar picture in img, or None. Once the size for this screen is
    known this is a single match; the full search then only runs on every 6th miss."""
    screen = (events._monitor["width"], events._monitor["height"])
    known = _bfx["known"].get(screen)
    if known:
        f = min(1.0, BASE_HEIGHT / events._monitor["height"])     # big screens: match on a smaller copy
        little = cv2.resize(img, None, fx=f, fy=f, interpolation=cv2.INTER_AREA) if f < 1 else img
        score, *spot = _bfx_match(little, pic, (known[0] * f, known[1] * f))
        hit = (score, *(int(round(v / f)) for v in spot))
        if score >= _bfx_least():
            _bfx["scale"], _bfx["misses"] = known, 0
            return hit
        _bfx["misses"] += 1
        if _bfx["misses"] % 6:
            return None
    *hit, scale = _bfx_search(img, pic)
    if hit[0] < _bfx_least():
        return None
    _bfx["scale"] = _bfx["known"][screen] = scale
    _bfx["misses"] = 0
    return tuple(hit)


def _bfx_boxes(grey, screen_h, screen_w):
    """[(left, top, width, height)] of bar boxes, by pixel brightness only: a left side that gets
    brighter and a right side that gets darker, with the near-black track just outside."""
    g = grey.astype(np.int16)
    step = np.zeros_like(g)
    step[:, 2:-2] = g[:, 4:] - g[:, :-4]
    tall = np.ones((max(8, int(screen_h * 0.022)), 1), np.uint8)

    def lines(mask):
        mask = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_OPEN, tall)
        n, _l, stats, _c = cv2.connectedComponentsWithStats(mask)
        return [tuple(int(v) for v in s[:4]) for s in stats[1:n] if s[2] <= max(8, screen_w * 0.008)]

    flat = np.zeros_like(g, dtype=bool)
    flat[2:-2] = np.abs(g[4:] - g[:-4]) > 8

    def edge_row(y, a, b):      # how much of a..b has a level line within a few rows of y
        rows = flat[max(0, y - 4):y + 5, a:b]
        return float(rows.mean(axis=1).max()) if rows.size else 0.0

    out, rights = [], lines(step < -14)
    for x1, y1, w1, h1 in lines(step > 14):
        a = x1 + w1 // 2
        for x2, y2, w2, h2 in rights:
            b = x2 + w2 // 2
            if not (screen_w * 0.05 <= b - a <= screen_w * 0.45 and abs(y1 - y2) <= 6
                    and abs(h1 - h2) <= 8 and h1 <= screen_h * 0.07 and a >= 6 and b + 6 < grey.shape[1]):
                continue
            rows = grey[y1:y1 + h1]
            if (np.median(rows[:, a - 5]) < 45 and np.median(rows[:, b + 5]) < 45
                    and min(edge_row(y1, a, b), edge_row(y1 + h1, a, b)) >= 0.65):
                out.append((a, y1, b - a + 1, h1))
    return out


def _bfx_top_line(img, last_w=None):
    """(left, right, row) of the bar box's greenish top border, by pixel colour, or None."""
    screen_w, screen_h = events._monitor["width"], events._monitor["height"]
    b, g, r = (img[..., i].astype(np.int16) for i in range(3))
    mask = (g >= 74) & (g <= 130) & (g - r >= 7) & (g - b >= 3)
    best = None
    for y in np.flatnonzero(mask.sum(axis=1) >= screen_w * 0.03):
        cols = np.flatnonzero(mask[y])
        # the sword crosses the line, so gaps of its width are joined
        for run in np.split(cols, np.flatnonzero(np.diff(cols) > max(8, int(screen_w * 0.025))) + 1):
            a, c = int(run[0]), int(run[-1])
            length = c - a + 1
            fill = len(run) / length
            if not screen_w * 0.04 <= length <= screen_w * 0.45 or fill < 0.65:
                continue
            inside = img[y + int(screen_h * 0.005):y + int(screen_h * 0.015), a:c + 1]
            if not inside.size or np.median(inside) > 80:      # the box is dark under its border
                continue
            score = length * fill
            if last_w:
                score -= 0.5 * min(abs(length - last_w), last_w)
            if best is None or score > best[0]:
                best = (score, a, c, int(y))
    return best[1:] if best else None


def _bfx_record(img, hit):
    """Debug: keeps the last 60 captures (one every 0.4 s) and logs what was read in each."""
    now = time.time()
    if now - _bfx.get("saved_at", 0.0) < 0.4:
        return
    number = _bfx.get("saved", 0) % 60 + 1
    _bfx.update(saved=_bfx.get("saved", 0) + 1, saved_at=now)
    try:
        folder = fisch_path("blackfairy_debug")
        os.makedirs(folder, exist_ok=True)
        _save_later(os.path.join(folder, f"{number:02d}.png"), img.copy())
        read = "no bar" if hit is None else (
            f"bar {hit[1]:.0f} size {hit[2]:.0f} fish {'-' if hit[0] is None else round(hit[0])}")
        log(f"reel debug {number:02d}: {read} (capture {img.shape[1]}x{img.shape[0]})")
    except Exception as e:  # noqa: BLE001
        log(f"reel debug: {e}")


def _bfx_standard(img):
    """(fish x or None, bar centre, bar width) by pixel colours only, or None without a bar."""
    img = np.ascontiguousarray(img)
    n, screen_h = img.shape[1], events._monitor["height"]
    last_w = _bfx["bar"][1] if _bfx["bar"] else None
    line = _bfx_top_line(img, last_w)
    if line is None:
        return None
    a, c, y = line
    centre, width = (a + c) / 2.0, float(c - a + 1)
    old = _bfx["bar"][0] if last_w else 0.0
    # one end hidden: keep the size, but only if the other end is where it just was (not a false start)
    if last_w and width < last_w * 0.9 and min(abs(a - (old - last_w / 2)), abs(c - (old + last_w / 2))) <= n * 0.03:
        centre = min((a + last_w / 2, c - last_w / 2), key=lambda x: abs(x - old))
        width = last_w
    _bfx["bar"] = (centre, width)
    rows = img[y + int(screen_h * 0.006):y + int(screen_h * 0.03)].astype(np.int16)
    fish = None
    if rows.size:       # the sword: a narrow plain grey strip
        plain = (rows.max(axis=2) - rows.min(axis=2) <= 10) & (rows[..., 1] >= 78) & (rows[..., 1] <= 235)
        cols = np.flatnonzero(plain.mean(axis=0) >= 0.45)
        for side in (centre - width / 2, centre + width / 2):
            cols = cols[np.abs(cols - side) > 5]
        if len(cols):
            runs = np.split(cols, np.flatnonzero(np.diff(cols) > max(6, n // 50)) + 1)
            runs = [k for k in runs if k[-1] - k[0] <= max(24, n * 0.08)]
            if runs:
                best = max(runs, key=len)
                fish = float(best[0] + best[-1]) / 2
    return fish, centre, width


def find_blackfairy_bar(img, hint=None):
    """[x, y, w, h] in percent of the screen (track, bar row), or None. The selected region
    (`hint`) is tried first, then the whole screen."""
    H, W = img.shape[:2]
    pics = fisch_settings()["detect"] == "Pictures"
    if not pics:
        line = _bfx_top_line(np.ascontiguousarray(img))
        if line is None:
            return None
        a, c, y = line
        half = max(W / 2 - a, c - W / 2, W * 0.198)
        left, right = max(0, int(W / 2 - half)), min(W, int(W / 2 + half))
        h = int(H * 0.035)
        _bf_sizes.clear()
        _bf_sizes["bar"] = (c - a + 1, h)
        return [round(100.0 * v, 3) for v in (left / W, y / H, (right - left) / W, h / H)]
    bar_pic = _bfx_picture("bar")
    # (top, bottom, left, right): the selected region or the usual spot
    if hint:        # with room around it, so a region that is a little off still works
        areas = [(max(0, int(H * (hint[1] - 6) / 100)), int(H * (hint[1] + hint[3] + 6) / 100), 0, W)]
    else:
        areas = [(int(H * 0.68), int(H * 0.96), int(W * 0.2), int(W * 0.8))]
    _bfx["looks"] = _bfx.get("looks", 0) + 1
    if _bfx["looks"] % 8 == 0:      # somewhere else (a window, an odd layout): check now and then
        areas.append((0, H, 0, W))
    box, by_picture = None, False
    for y0, y1, x0, x1 in areas:
        grey = cv2.cvtColor(np.ascontiguousarray(img[y0:y1, x0:x1]), cv2.COLOR_BGR2GRAY)
        if bar_pic is not None:
            hit = _bfx_locate(grey, bar_pic)
            if hit:
                _score, x, y, w, h = hit
                box, by_picture = (x0 + x, y0 + y, w, h), True
        if box is None:             # Standard, or the bar picture did not match
            boxes = _bfx_boxes(grey, H, W)
            if boxes:
                x, y, w, h = max(boxes, key=lambda k: k[2] * k[3])
                box = (x0 + x, y0 + y, w, h)
        if box:
            break
    if not box:
        if pics and settings.get("debug") and time.time() - _bfx.get("miss_at", 0.0) >= 2.0:
            _bfx["miss_at"] = time.time()
            try:
                folder = fisch_path("blackfairy_debug")
                os.makedirs(folder, exist_ok=True)
                _save_later(os.path.join(folder, "bar_not_found.png"), np.ascontiguousarray(img).copy())
                log(f"reel debug: bar not found on {W}x{H}, saved bar_not_found.png")
            except Exception as e:  # noqa: BLE001
                log(f"reel debug: {e}")
        return None
    x, y, w, h = box
    left, right = int(W * 0.302), int(W * 0.699)        # the usual track
    if hint:
        left, right = int(W * hint[0] / 100), int(W * (hint[0] + hint[2]) / 100)
    if pics:
        reel = _bfx_picture("reel")
        if reel is not None:
            rows = cv2.cvtColor(np.ascontiguousarray(img[max(0, y - 2 * h):y + 3 * h]), cv2.COLOR_BGR2GRAY)
            sx, sy = _bfx["scale"] or (_bfx_res() * _bfx_stretches()[-1], _bfx_res())
            score, rx, _y, rw, _h = max((_bfx_match(rows, reel, (sx * a, sy)) for a in (0.98, 1.0, 1.02)),
                                        key=lambda r: r[0])
            if score >= _bfx_least() and rx <= x + 3 and rx + rw >= x + w - 3:
                left, right = rx, rx + rw
    if x < left or x + w > right:               # found outside the region: widen the track
        half = max(W / 2 - x, x + w - W / 2, W * 0.198)
        left, right = max(0, int(W / 2 - half)), min(W, int(W / 2 + half))
    _bfx.update(pics=by_picture, h=h, bar=(x - left + w / 2.0, float(w)))
    _bf_sizes.clear()
    _bf_sizes["bar"] = (w, h)
    return [round(100.0 * v, 3) for v in (left / W, y / H, (right - left) / W, h / H)]


def blackfairy_box(area):
    """What is captured while reeling: the sword is about four times as tall as the bar."""
    x, y, w, h = area
    if fisch_settings()["detect"] != "Pictures":       # the region, with a little room above and below
        pad = max(h, 4.0)
        return screen_box(x, max(0.0, y - pad), w, min(100.0 - max(0.0, y - pad), h + 2 * pad))
    top = max(0.0, y - h * 2.5)
    box = screen_box(x, top, w, min(100.0 - top, y - top + h * 2.7))
    _bfx["top"] = int(events._monitor["height"] * y / 100) - (box["top"] - events._monitor["top"])
    return box


def _reel_find_blackfairy(img):
    """_bfx_read, and every 2 s the log says how long one look takes."""
    started = time.perf_counter()
    hit = _bfx_read(img)
    now = time.perf_counter()
    _bfx.setdefault("times", []).append(now - started)
    if now - _bfx.get("timed_at", 0.0) >= 2.0:
        times = _bfx["times"]
        log(f"reel speed: {1000 * sum(times) / len(times):.0f} ms per look, "
            f"slowest {1000 * max(times):.0f} ms, {len(times)} looks")
        _bfx.update(times=[], timed_at=now)
    return hit


def _bfx_read(img):
    """(fish x or None, bar centre, bar width) from the blackfairy_box picture, or None."""
    if fisch_settings()["detect"] != "Pictures":
        hit = _bfx_standard(img)
        _bfx_record(img, hit)
        if hit:
            _bf_sizes["bar"] = (int(hit[2]), int(events._monitor["height"] * 0.035))
        return hit
    top, h = _bfx["top"], _bfx["h"]
    if not h or _bfx["bar"] is None:
        return None
    img = np.ascontiguousarray(img)
    grey = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    n = img.shape[1]
    centre, width = _bfx["bar"]
    inner = slice(top + h // 8, top + h - h // 8)
    bar = fish = None
    if _bfx["pics"]:
        score, x, _y, w, _h = _bfx_near(grey[max(0, top - 4):top + h + 4], _bfx_picture("bar"), _bfx["scale"],
                                        centre, n * 0.12, 0.7)
        if score >= 0.5:
            bar = (x + w / 2.0, float(w))
    if bar is None:
        g = grey[inner].astype(np.int16)
        step = g[:, 4:] - g[:, :-4]
        dark = np.median(g, axis=0) < 45
        lefts = [x + 2 for x in np.flatnonzero((step > 14).mean(axis=0) >= 0.6)
                 if x >= 3 and dark[x - 3]]
        rights = [x + 2 for x in np.flatnonzero((step < -14).mean(axis=0) >= 0.6)
                  if x + 7 < n and dark[x + 7]]
        pairs = [(a, b) for a in lefts for b in rights if abs(b - a + 1 - width) <= width * 0.1]
        if pairs:
            a, b = min(pairs, key=lambda p: abs((p[0] + p[1]) / 2 - centre))
            bar = ((a + b) / 2.0, float(b - a + 1))
        else:                       # the sword hides one side: follow the other
            ends = [a + width / 2 for a in lefts] + [b - width / 2 for b in rights]
            near = [c for c in ends if abs(c - centre) <= width * 0.25]
            if near:
                bar = (min(near, key=lambda c: abs(c - centre)), width)
    if _bfx["pics"] or fisch_settings()["detect"] == "Pictures":
        mine = _bfx_picture("fish")
        for pic, known in ((mine, "own"), (_bfx_load(_sword_png()), "sword")):
            if pic is None:
                continue
            # the sword picture was cut where the bar box was 41 pixels tall
            stretch = _bfx["scale"][0] / _bfx["scale"][1] if _bfx["scale"] else _bfx_stretches()[-1]
            if known == "sword":
                scale = (h / 41.0 * stretch, h / 41.0)
            else:
                scale = (_bfx_res() * stretch, _bfx_res())
            if _bfx["fish_scale"] and _bfx["fish_scale"][0] == known:
                scale = _bfx["fish_scale"][1]
                score, x, y, w, fh = _bfx_near(grey, pic, scale, _bfx.get("fish_x"), n * 0.08, 0.7)
            else:
                tries = [(scale[0] * a, scale[1] * b) for a in (1.0, 0.9, 1.1) for b in (1.0, 0.9, 1.1)]
                f = min(1.0, BASE_HEIGHT / events._monitor["height"])
                little = cv2.resize(grey, None, fx=f, fy=f, interpolation=cv2.INTER_AREA) if f < 1 else grey
                found = ((_bfx_match(little, pic, (t[0] * f, t[1] * f)), t) for t in tries)
                best = None
                for m, t in found:                  # expected size first
                    if best is None or m[0] > best[0][0]:
                        best = (m, t)
                    if m[0] >= 0.85:
                        break
                (score, x, y, w, fh), scale = best
                x, y, w, fh = (int(round(v / f)) for v in (x, y, w, fh))
            if score >= _bfx_least(0.6):
                fish, _bfx["fish_scale"] = x + w / 2.0, (known, scale)
                _bfx["fish_x"] = fish
                _bf_sizes["fish"] = (w, fh)
                break
    if fish is None:                # pixels: the plain grey blade inside the bar's rows
        pix = img[inner].astype(np.int16)
        value = pix[..., 1]
        plain = (pix.max(axis=2) - pix.min(axis=2) <= 10) & (value >= 80) & (value <= 235)
        cols = np.flatnonzero(plain.mean(axis=0) >= 0.5)
        if bar:                     # not the sides of the bar itself
            for side in (bar[0] - bar[1] / 2, bar[0] + bar[1] / 2):
                cols = cols[np.abs(cols - side) > 6]
        if len(cols):
            runs = np.split(cols, np.flatnonzero(np.diff(cols) > max(6, n // 50)) + 1)
            best = max(runs, key=len)
            if best[-1] - best[0] <= max(24, n * 0.08):
                fish = float(best[0] + best[-1]) / 2
    if settings.get("debug"):
        _bfx_record(img, None if bar is None else (fish, *bar))
    if bar is None:
        return None
    _bfx["bar"] = bar
    return fish, bar[0], bar[1]


def outline_blackfairy(box, area, hit):
    """Show overlay: outline the bar, fish and track that the reel reader is following.
    `box` = the captured part of the screen, `area` = the track in percent, `hit` = its reading."""
    if not settings.get("debug") or "bar" not in _bf_sizes:
        return
    fish_x, centre, bar_w = hit
    left, top = box["left"] - events._monitor["left"], box["top"] - events._monitor["top"]
    h = _bf_sizes["bar"][1]
    mid = area[1] * events._monitor["height"] / 100 + h / 2        # middle of the bar's row

    def note(label, cx, w, height):     # DebugOverlay wants 1080p positions
        debug_note(label, (cx / events._scale, mid / events._scale, None, w / events._scale, height / events._scale), True)

    note("blackfairy_bar", left + centre, bar_w, h)
    if fish_x is not None and "fish" in _bf_sizes:
        fw, fh = _bf_sizes["fish"]
        note("blackfairy_fish", left + fish_x, fw, fh)
    if _bf_track_seen:
        note("blackfairy_reel", left + box["width"] / 2, box["width"], h * 2.6)
