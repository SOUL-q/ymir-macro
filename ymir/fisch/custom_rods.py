"""ymir: fisch.custom_rods. Rods the person teaches the macro, by colours or by pictures.
Each one is a folder in Documents\\ymir\\fisch\\custom_rods."""
import cv2
import json
import numpy as np
import os
import re
import shutil

from ymir.events import log
from ymir.fisch.blackfairy import _bf_match
from ymir.paths import fisch_path
from ymir.preferences import settings


CUSTOM = "Custom"               # what the reel loop calls any of these rods
OFF = "Off"
MAX_BAR, MAX_FISH = 4, 2
TRACK = (30.2, 39.7)            # left and width of the reel track, in % of the screen
SCALES = np.geomspace(0.6, 1.6, 21)
FIND, KEEP = 0.65, 0.55         # picture score needed to lock on / to keep following


def clean_name(name):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name).strip(" .")[:40]


def rod_dir(name):
    return os.path.join(fisch_path("custom_rods"), name)


def rod_names():
    base = fisch_path("custom_rods")
    try:
        return sorted((n for n in os.listdir(base)
                       if os.path.isfile(os.path.join(base, n, "rod.json"))), key=str.lower)
    except OSError:
        return []


def read_picture(path, flags=cv2.IMREAD_UNCHANGED):
    try:
        img = cv2.imdecode(np.fromfile(path, np.uint8), flags)
    except (OSError, cv2.error):
        return None
    return img if img is not None and img.dtype == np.uint8 else None


def write_picture(path, img):
    ok, data = cv2.imencode(".png", img)
    if not ok:
        raise OSError("could not encode the picture")
    data.tofile(path)


def as_template(img):
    """(grey picture, mask of its solid pixels or None), or None."""
    mask = None
    if img.ndim == 2:
        return img, None
    if img.shape[2] == 4:
        solid = img[:, :, 3] >= 128
        if not solid.any():
            return None
        ys, xs = np.nonzero(solid)
        img = img[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        solid = img[:, :, 3] >= 128
        mask = None if solid.all() else solid.astype(np.uint8) * 255
    return cv2.cvtColor(np.ascontiguousarray(img[:, :, :3]), cv2.COLOR_BGR2GRAY), mask


def too_plain(img):
    """A flat picture has nothing to match against."""
    pic = as_template(img)
    return pic is None or (pic[1] is None and float(pic[0].std()) < 6.0)


class Rod:
    def __init__(self, name, data):
        self.name = name
        self.mode = "Pictures" if data.get("mode") == "Pictures" else "Colour"
        self.tol = int(data.get("tol", 20))
        self.bar = [tuple(c) for c in data.get("bar", [])][:MAX_BAR]       # BGR
        self.fish = [tuple(c) for c in data.get("fish", [])][:MAX_FISH]
        self.pics = {}
        if self.mode == "Pictures":
            for kind in ("bar", "fish"):
                img = read_picture(os.path.join(rod_dir(name), kind + ".png"))
                if img is not None and not too_plain(img):
                    self.pics[kind] = as_template(img)
        self.reset()

    def ready(self):
        if self.mode == "Pictures":
            return len(self.pics) == 2
        return bool(self.bar and self.fish)

    def reset(self):
        """Forget what was seen, at the start of a cast."""
        self.scale, self.last_bar, self.misses = None, None, 0

    # ----- colours -----
    def _mask(self, pix, colors):
        mask = np.zeros(pix.shape[:2], bool)
        for c in colors:
            mask |= (np.abs(pix - np.array(c, np.int16)) <= self.tol).all(axis=2)
        return mask

    def _fish_column(self, mask, least=0.25):
        cols = np.flatnonzero(mask.mean(axis=0) >= least)
        if not len(cols):
            return None
        widest = max(24, mask.shape[1] * 0.06)      # a wide patch is scenery
        runs = [r for r in np.split(cols, np.flatnonzero(np.diff(cols) > 3) + 1)
                if r[-1] - r[0] + 1 <= widest]
        if not runs:
            return None
        run = max(runs, key=len)
        return float(run[0] + run[-1]) / 2.0

    def _bar_run(self, mask, least=0.25):
        """(centre, width) or None."""
        n = mask.shape[1]
        cols = np.flatnonzero(mask.mean(axis=0) >= least)
        if not len(cols):
            return None
        # the fish can split the bar in two, so small gaps are joined
        runs = [r for r in np.split(cols, np.flatnonzero(np.diff(cols) > max(4, n // 25)) + 1)
                if n * 0.05 <= r[-1] - r[0] + 1 <= n * 0.95]
        if not runs:
            return None
        spans = [((r[0] + r[-1]) / 2.0, float(r[-1] - r[0] + 1)) for r in runs]
        if self.last_bar:
            c0, w0 = self.last_bar
            alike = [s for s in spans if abs(s[1] - w0) <= w0 * 0.25]
            if alike:
                return min(alike, key=lambda s: abs(s[0] - c0))
        return max(spans, key=lambda s: s[1])

    # ----- pictures -----
    def _match(self, grey, kind, scales):
        """(score, left, top, w, h, scale), the best over the scales."""
        pic = self.pics[kind]
        th, tw = pic[0].shape
        best = (0.0, 0, 0, 0, 0, None)
        for s in scales:
            w, h = int(round(tw * s)), int(round(th * s))
            score, x, y = _bf_match(grey, pic, w, h)
            if score > best[0]:
                best = (score, x, y, w, h, s)
        return best

    # ----- both -----
    def read(self, img):
        """(fish x or None, bar centre, bar width) inside the captured strip, or None."""
        if self.mode == "Colour":
            pix = img.astype(np.int16)
            bar = self._bar_run(self._mask(pix, self.bar))
            if bar is None:
                return None
            self.last_bar = bar
            return self._fish_column(self._mask(pix, self.fish)), bar[0], bar[1]
        grey = cv2.cvtColor(np.ascontiguousarray(img), cv2.COLOR_BGR2GRAY)
        scales = SCALES if self.scale is None else [self.scale]
        score, x, _y, w, _h, s = self._match(grey, "bar", scales)
        bar = None
        if score >= (FIND if self.scale is None else KEEP):
            self.scale, self.misses = s, 0
            bar = (x + w / 2.0, float(w))
        else:
            self.misses += 1
            if self.misses >= 30:           # the remembered size may be wrong
                self.scale, self.misses = None, 0
        scales = SCALES[::2] if self.scale is None else [self.scale]
        score, x, _y, w, _h, _s = self._match(grey, "fish", scales)
        fish = x + w / 2.0 if score >= FIND else None
        if bar is None:
            return None
        self.last_bar = bar
        return fish, bar[0], bar[1]

    def find(self, img):
        """The reel region [x, y, w, h] in % from a picture of the whole screen, or None."""
        H, W = img.shape[:2]
        left, right = int(W * TRACK[0] / 100), int(W * (TRACK[0] + TRACK[1]) / 100)
        y0 = int(H * 0.60)
        low = np.ascontiguousarray(img[y0:int(H * 0.97), left:right])
        if self.mode == "Colour":
            pix = low.astype(np.int16)
            mask = self._mask(pix, self.bar)
            rows = np.flatnonzero(mask.sum(axis=1) >= low.shape[1] * 0.05)
            if not len(rows):
                return None
            blocks = np.split(rows, np.flatnonzero(np.diff(rows) > 2) + 1)
            for block in sorted(blocks, key=len, reverse=True):
                top, bottom = int(block[0]), int(block[-1]) + 1
                if not H * 0.006 <= bottom - top <= H * 0.08:
                    continue
                self.last_bar = None
                if (self._bar_run(mask[top:bottom], 0.4) is not None
                        and self._fish_column(self._mask(pix[top:bottom], self.fish)) is not None):
                    break
            else:
                return None
        else:
            score, _x, top, _w, h, s = self._match(cv2.cvtColor(low, cv2.COLOR_BGR2GRAY), "bar", SCALES)
            if score < FIND:
                return None
            bottom = top + h
            strip = cv2.cvtColor(low[max(0, top - h):bottom + h], cv2.COLOR_BGR2GRAY)
            if self._match(strip, "fish", [s])[0] < FIND:
                return None
        return [round(v, 2) for v in (TRACK[0], 100.0 * (y0 + top) / H, TRACK[1], 100.0 * (bottom - top) / H)]

    def box_area(self, area):
        """The part of the screen (in %) to capture while reeling."""
        x, y, w, h = area
        if self.mode == "Colour":
            return x, y, w, h
        pad = max(h, 3.0)               # room for pictures taller than the region
        top = max(0.0, y - pad)
        return x, top, w, min(100.0 - top, h + 2 * pad)


def load_rod(name):
    try:
        with open(os.path.join(rod_dir(name), "rod.json"), "r", encoding="utf-8") as fh:
            return Rod(name, json.load(fh))
    except (OSError, ValueError, TypeError) as e:
        log(f"reel: could not load the custom rod '{name}': {e}")
        return None


def selected_rod(cfg=None):
    """The rod picked under Advanced settings -> Custom Rods, or None."""
    if cfg is None:
        saved = settings.get("fisch")
        cfg = saved if isinstance(saved, dict) else {}
    name = cfg.get("custom_rod", OFF)
    if name == OFF or name not in rod_names():
        return None
    rod = load_rod(name)
    if rod and not rod.ready():
        log(f"reel: custom rod '{name}' is missing its markers or pictures")
        return None
    return rod


def delete_rod(name):
    if name in rod_names():
        shutil.rmtree(rod_dir(name), ignore_errors=True)
