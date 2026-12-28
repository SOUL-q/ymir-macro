"""ymir: fisch.bar_finder."""
import numpy as np
import time

from ymir.fisch.halibut import HALIBUT, find_harpoon
from ymir.fisch.reel import ARIA, _column_edges, _reel_read, find_aria_bar
from ymir.preferences import settings


def find_any_bar(img, rodtype, fish, bars, tol, hint=None):
    """The chosen rod's detector first, then the other one."""
    from ymir.fisch import blackfairy, custom_rods
    custom = custom_rods.selected_rod()
    if custom:
        return custom.find(img)
    if rodtype == HALIBUT:
        return find_harpoon(img)
    if rodtype == blackfairy.BLACKFAIRY:
        return blackfairy.find_blackfairy_bar(img, hint)
    white = lambda: find_reel_bar(img, fish, bars, tol)
    pastel = lambda: find_aria_bar(img)
    for look in ((pastel, white) if rodtype == ARIA else (white, pastel)):
        region = look()
        if region:
            return region
    return None


def find_reel_bar(img, fish, bars, tol):
    """Find the Fisch reel bar in a picture of the whole screen (BGR). Returns [x, y, w, h] in
    percent, or None. It needs both the white bar and the thin fish line in the same rows, so it
    only answers while a reel is on screen."""
    H, W = img.shape[:2]
    y0, x0 = int(H * 0.60), int(W * 0.15)
    pix = img[y0:int(H * 0.96), x0:int(W * 0.85)].astype(np.int16)
    mask = np.zeros(pix.shape[:2], bool)
    for c in bars:
        mask |= (np.abs(pix - np.array(c, np.int16)) <= tol).all(axis=2)
    groups = []                 # [first row, last row, left, right] of stacked, equally long runs
    for y in np.flatnonzero(mask.sum(axis=1) >= W * 0.03):
        cols = np.flatnonzero(mask[y])
        runs = np.split(cols, np.flatnonzero(np.diff(cols) > max(4, W // 60)) + 1)
        run = max(runs, key=len)
        a, b = int(run[0]) + x0, int(run[-1]) + x0
        if not W * 0.035 <= b - a <= W * 0.38:
            continue
        g = groups[-1] if groups else None
        if g and y + y0 - g[1] <= 2 and abs(a - g[2]) <= W * 0.01 and abs(b - g[3]) <= W * 0.01:
            g[1] = int(y) + y0
        else:
            groups.append([int(y) + y0, int(y) + y0, a, b])
    for top, bottom, a, b in sorted(groups, key=lambda g: g[0] - g[1]):     # tallest first
        h = bottom - top + 1
        if not H * 0.008 <= h <= H * 0.06:
            continue
        band = img[top:bottom + 1]
        # the track is centred on the screen: look for a matching pair of edges round it
        edges = _column_edges(band.astype(np.int16))
        pairs = [(min(g1, g2), x1, x2) for x1, g1 in edges for x2, g2 in edges
                 if W * 0.2 <= x1 <= min(a, W * 0.38) and x2 >= b and abs(x1 + x2 - W) <= W * 0.006 and min(g1, g2) >= 30]
        left, right = max(pairs)[1:] if pairs else (int(W * 0.302), int(W * 0.699))
        if a < left - 3 or b > right + 3:
            continue
        hit = _reel_read(band[:, left:right], fish, bars, tol)
        if hit and hit[0] is not None and hit[2]:
            return [round(100.0 * v, 2) for v in (left / W, top / H, (right - left) / W, h / H)]
    return None


def sim_spot(pos, left, top, width, height, w, h, gap):
    """Top-left corner of the simulation panel. It depends only on the screen and the choice in
    the Macro tab, never on the reel region, so the panel stays put."""
    x, y = left + (width - w) // 2, top + height - h - 2               # Middle: bottom centre
    if pos == "Top":
        y = top + gap * 8                                              # clear of the mini stats bar
    elif pos in ("Left", "Right"):
        x = left + gap if pos == "Left" else left + width - w - gap
        y = top + (height - h) // 2
    return x, y


def fisch_settings():
    """The Macro tab's Fisch options, with defaults for anything missing or broken."""
    from ymir.fisch import blackfairy
    out = {"nav": "Navigation", "shake_ms": 35.0, "cast": 1.0, "wait": 25.0, "rod": "1", "region": None, "setup": "On", "rodtype": "Normal", "music": "On", "sword": "On", "special_key": "F", "detect": "Standard", "sim": "On", "sim_pos": "Middle", "custom_rod": "Off"}
    saved = settings.get("fisch")
    if isinstance(saved, dict):
        for k, v in saved.items():
            if k in ("shake_ms", "cast", "wait") and isinstance(v, (int, float)):
                out[k] = float(v)
            elif k in ("nav", "rod", "setup", "rodtype", "music", "sword", "special_key", "detect", "sim", "sim_pos", "custom_rod") and isinstance(v, str):
                out[k] = ARIA if v == "Crystal" else v
            elif k == "region" and isinstance(v, list) and len(v) == 4:
                out[k] = v
    if out["rodtype"] == blackfairy.BLACKFAIRY:     # its reel can only be followed with pictures
        out["detect"] = "Pictures"
    return out


# What the reel block is seeing right now, shown on the region outlines (written by the macro thread).
_reel_state = {}


def reel_state_reset():
    _reel_state.update(text="Idle", result="", result_until=0.0, bite_until=0.0, hud=None)


reel_state_reset()


def reel_status_text():
    now = time.time()
    if now < _reel_state["bite_until"]:
        return "Fish bit!"
    if now < _reel_state["result_until"]:
        return _reel_state["result"]        # stays up a moment, even if the next cast has started
    return _reel_state["text"]


def reel_result(text):
    _reel_state.update(text=text, result=text, result_until=time.time() + 2.0, bite_until=0.0)
