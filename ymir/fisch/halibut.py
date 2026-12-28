"""ymir: fisch.halibut. The Halibut Harpoon reel, read by colour: a light violet bar on a darker
violet track, a near-black harpoon as the fish, and a blue "!" that has to be caught."""
import cv2
import numpy as np

from ymir.fisch.reel import NoteChaser


HALIBUT = "Halibut Harpoon"
TRACK = (30.2, 39.7)        # left and width of the reel track, in % of the screen
TRACK_GREEN = 37            # the track is about BGR (115, 37, 42), the bar (161, 72, 84)
BAR_GREEN = 52              # anything violet and lighter than this is the bar
FISH_DARK = 48              # no channel of the harpoon is above this


def _violet(img):
    b, g, r = (img[:, :, i].astype(np.int16) for i in range(3))
    return (b >= 80) & (b - g >= 30) & (b - r >= 30) & (g < 130) & (r < 140)


def _runs(flags, gap):
    """[(first, last)] of the True stretches, joining holes up to `gap` long."""
    at = np.flatnonzero(flags)
    if not len(at):
        return []
    return [(int(r[0]), int(r[-1])) for r in np.split(at, np.flatnonzero(np.diff(at) > gap + 1) + 1)]


def _track_rows(violet, least):
    """(top, bottom) of the inside of the reel, or None."""
    blocks = [b for b in _runs(violet.mean(axis=1) >= least, 2) if b[1] - b[0] >= 5]
    if not blocks:
        return None
    top, bottom = max(blocks, key=lambda b: b[1] - b[0])
    return top, bottom + 1


def read_harpoon(img):
    """(harpoon x or None, bar centre, bar width) in the captured reel, or None."""
    violet = _violet(img)
    rows = _track_rows(violet, 0.6)
    if rows is None:
        return None
    mid = img[rows[0]:rows[1]]
    W = img.shape[1]
    # the middle value of each column ignores the thin sound-wave lines on the track
    column = np.median(mid, axis=0).astype(np.uint8)[None]
    is_violet = _violet(column)[0]
    light = is_violet & (column[0, :, 1] >= BAR_GREEN)
    # the harpoon splits the bar in two, so small gaps are joined
    bars = [r for r in _runs(light, max(6, W // 30)) if W * 0.06 <= r[1] - r[0] + 1 <= W * 0.95]
    if not bars:
        return None
    left, right = max(bars, key=lambda r: r[1] - r[0])
    centre, width = (left + right) / 2.0, float(right - left + 1)

    inside = _runs(is_violet, W)        # first to last violet column: the dark frame is outside
    fish = None
    dark = (mid.max(axis=2) <= FISH_DARK).mean(axis=0) >= 0.7
    if inside:
        lo, hi = inside[0]
        found = [r for r in _runs(dark, 2) if r[0] >= lo - 2 and r[1] <= hi + 2
                 and r[1] - r[0] + 1 <= max(16, W * 0.04)]
        if found:
            a, b = max(found, key=lambda r: r[1] - r[0])
            fish = (a + b) / 2.0
    return fish, centre, width


def find_harpoon(img):
    """The reel region [x, y, w, h] in % from a picture of the whole screen, or None."""
    H, W = img.shape[:2]
    left, right = int(W * TRACK[0] / 100), int(W * (TRACK[0] + TRACK[1]) / 100)
    y0 = int(H * 0.60)
    low = img[y0:int(H * 0.97), left:right]
    violet = _violet(low)
    for top, bottom in _runs(violet.mean(axis=1) >= 0.6, 2):
        bottom += 1
        if not H * 0.008 <= bottom - top <= H * 0.08:
            continue
        band = low[top:bottom]
        # the track's own colour must be there, or it is just something violet
        track = (np.abs(band.astype(np.int16) - (115, TRACK_GREEN, 42)) <= 28).all(axis=2)
        hit = read_harpoon(band)
        if track.mean() >= 0.1 and hit and hit[0] is not None:
            return [round(v, 2) for v in (TRACK[0], 100.0 * (y0 + top) / H, TRACK[1],
                                          100.0 * (bottom - top) / H)]
    return None


def find_marks(img):
    """(centre x, centre y, width, height) of every blue "!" circle above the reel."""
    b, g, r = (img[:, :, i].astype(np.int16) for i in range(3))
    mask = ((b >= 130) & (b - r >= 60) & (b - g >= 50) & (5 * b >= 11 * r)).astype(np.uint8) * 255
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    W = img.shape[1]
    out = []
    for edge in cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
        x, y, w, h = cv2.boundingRect(edge)
        if not (W * 0.025 <= w <= W * 0.12 and 0.75 <= w / h <= 1.33):
            continue
        if not 0.65 <= cv2.contourArea(edge) / (w * h) <= 0.9:     # round, not square or ragged
            continue
        heart = img[y + h // 5:y + h - h // 5, x + 2 * w // 5:x + w - 2 * w // 5]
        if not 0.15 <= (heart.max(axis=2) <= 95).mean() <= 0.9:     # the dark "!" in the middle
            continue
        out.append((float(x + w / 2), float(y + h / 2), int(w), int(h)))
    return out


def mark_zone(area):
    """Where "!" marks are looked for (in %): from well above the reel down over the reel itself,
    and a little wider, so a mark touching the bar or an end of the track is not cut off."""
    x, y, w, h = area
    top = max(5.0, y - 55.0)
    return (x - 3.0, top, w + 6.0, min(100.0, y + h * 2) - top)


class MarkChaser(NoteChaser):
    """For the "!": it does not fall like a note. It stays where the harpoons are going to land,
    and one lands if the mark and the fish are both inside the bar."""
    bird = False
    folder = "halibut_debug"

    def judge(self, now, bar_x, bar_w, zone_h):
        self.bar_x = bar_x

    def update(self, found, now, width, zone_h, fish_x):
        old, self.tracks = self.tracks, []
        for x, y, w, h in found:
            near = [t for t in old if abs(t["x"] - x) < width * 0.04 and abs(t["y"] - y) < width * 0.08]
            seen = 1
            if near:
                t = min(near, key=lambda t: abs(t["x"] - x))
                old.remove(t)
                seen = t["seen"] + 1
            self.tracks.append(dict(x=x, y=y, t=now, w=w, h=h, vy=0.0, seen=seen))
        self.tracks += [t for t in old if now - t["t"] < 0.2]      # hidden for a moment

    def falling(self, width):
        """The marks to act on: seen twice, so a single flash is ignored."""
        return [t for t in self.tracks if t["seen"] >= 2]

    def aim(self, now, fish_x, bar_w, width, zone_h):
        """Between the fish and the nearest mark the bar can cover together with it."""
        reach = bar_w * 0.85
        marks = [t["x"] for t in self.falling(width) if abs(t["x"] - fish_x) <= reach]
        self.goal = min(marks, key=lambda x: abs(x - fish_x)) if marks else None
        return fish_x if self.goal is None else (self.goal + fish_x) / 2.0
