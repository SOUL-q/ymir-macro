"""ymir: vision."""
import cv2
import mss
import numpy as np
import threading
import time

from ymir.asset_data import image_conf
from ymir.config import BASE_HEIGHT, FORCE_SCALE, IS_MAC, SCALES, SCALE_THRESHOLD_RELAX
from ymir.events import _sct_lock, log, state
from ymir.monitors import pick_monitor
from ymir.paths import asset_path, override_path
from ymir import events


# ------------------------- screen detection -----------------------------
def _read_image(path):
    """cv2.imread that also works with non-ASCII folder names (Documents of a user called "José")."""
    try:
        data = np.fromfile(path, dtype=np.uint8)
        return cv2.imdecode(data, cv2.IMREAD_COLOR)
    except Exception:  # noqa: BLE001
        return None


_tpl_names = {}        # id(template) -> picture file name (so Show overlay can label the outlines)


def _named(img, filename):
    if len(_tpl_names) > 500:
        _tpl_names.clear()
    _tpl_names[id(img)] = filename
    return img


def load_template(filename):
    """Load one picture. The user's own copy in asset_override wins over the built-in one.
    Their picture is taken on THEIR screen, so it is scaled to the 1080p size the screen is
    matched at (see grab_screen); the built-in pictures already are 1080p."""
    from ymir.macros import files
    mine = override_path(filename)
    if mine:
        img = _read_image(mine)
        if img is not None:
            if abs(events._scale - 1.0) > 0.01:
                interp = cv2.INTER_AREA if events._scale > 1 else cv2.INTER_CUBIC
                img = cv2.resize(img, None, fx=1 / events._scale, fy=1 / events._scale, interpolation=interp)
            return _named(img, filename)
        log(f"asset_override: could not read {filename} - using the built-in picture")
    packed = files.pack_file("images", filename)
    if packed:                          # already 1080p: no scaling
        img = _read_image(packed)
        if img is not None:
            return _named(img, filename)
    path = asset_path(filename)
    img = cv2.imread(path, cv2.IMREAD_COLOR)
    if img is None:
        raise FileNotFoundError(f"Could not load template image: {path}")
    return _named(img, filename)


def find_quality_template(screen_bgr, templates, threshold, scales=None):
    """Look for every look of a template. Returns (match, quality) of the best one that
    passes the threshold, or None. The quality says which look it was ("normal" / "low")."""
    best = None
    for quality, tpl in templates.items():
        m = find_template(screen_bgr, tpl, threshold, scales)
        if m and (best is None or m[2] > best[0][2]):
            best = (m, quality)
    return best


_small_cache = (None, None)


_scale_hint = {}      # id(template) -> (best size, scans left before sweeping again)


def _coarse_best_scale(screen_bgr, template, scales):
    """Pick the template size that fits best using a half-resolution picture (4x cheaper than
    matching every size at full resolution)."""
    global _small_cache
    hint = _scale_hint.get(id(template))
    if hint and hint[1] > 0:                  # the best size is the same every scan: reuse it
        _scale_hint[id(template)] = (hint[0], hint[1] - 1)
        return hint[0]
    if _small_cache[0] is not screen_bgr:
        _small_cache = (screen_bgr, cv2.resize(screen_bgr, None, fx=0.5, fy=0.5,
                                               interpolation=cv2.INTER_AREA))
    small = _small_cache[1]
    best_scale, best_score = 1.0, -1.0
    for scale in scales:
        t = cv2.resize(template, None, fx=scale * 0.5, fy=scale * 0.5,
                       interpolation=cv2.INTER_AREA)
        th, tw = t.shape[:2]
        if th < 4 or tw < 4 or th > small.shape[0] or tw > small.shape[1]:
            continue
        score = cv2.minMaxLoc(cv2.matchTemplate(small, t, cv2.TM_CCOEFF_NORMED))[1]
        if score > best_score:
            best_scale, best_score = scale, score
    if best_score >= 0.6:       # only trust it when the button really is on screen
        _scale_hint[id(template)] = (best_scale, 20)     # sweep again after 20 scans
    return best_scale


def best_match(screen_bgr, template, scales=None):
    """Return (center_x, center_y, score, w, h) of the best match, or None."""
    best = None
    scales = scales or SCALES
    if len(scales) > 1:
        scales = [_coarse_best_scale(screen_bgr, template, scales)]   # one full-size match only
    for scale in scales:
        t = template if scale == 1.0 else cv2.resize(
            template, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        th, tw = t.shape[:2]
        if th > screen_bgr.shape[0] or tw > screen_bgr.shape[1]:
            continue
        result = cv2.matchTemplate(screen_bgr, t, cv2.TM_CCOEFF_NORMED)
        _, score, _, loc = cv2.minMaxLoc(result)
        if best is None or score > best[2]:
            best = (loc[0] + tw // 2, loc[1] + th // 2, score, tw, th)
    return best


LOOT_OVERLAY_SIZES = tuple(n / 10 for n in range(5, 17))     # drops can be 0.5x - 1.6x


def outline_loot(label, picture):
    """Show overlay: a 'loot' block only counts, so look for its picture here and outline it.
    Never changes what gets counted."""
    from ymir.macros import actions
    from ymir.macros import files
    from ymir import preferences
    if not preferences.settings.get("debug") or not picture or picture.startswith("emoji_"):   # icons only
        return
    try:
        template = actions._macro_image(picture)
        if template is None:
            return
        screen = grab_screen()
        wanted = relax(image_conf(picture, files.CUSTOM_IMG_THRESHOLD))
        match = best_match(screen, template)
        if not match or match[2] < wanted:          # not at its saved size: try other sizes
            small = cv2.resize(screen, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
            other, _size = _any_size_match(screen, small, template, LOOT_OVERLAY_SIZES)
            if other and (not match or other[2] > match[2]):
                match = other
        if match and match[2] >= DEBUG_SHOW_MISS:
            debug_note(f"Loot: {label}", match, match[2] >= wanted)
        else:
            log(f"Overlay: {label} counted, but its picture was not seen on screen")
    except Exception as e:  # noqa: BLE001  (the overlay must never stop the macro)
        log(f"Overlay: could not outline {label}: {e}")


def _any_size_match(screen_bgr, small, template, scales, top=3):
    """The work of best_match_any_size. `small` = the screen at half resolution. Touches no shared
    state, so the asset test window can use it while the macro runs.
    Returns ((center_x, center_y, score, w, h), size) or (None, 1.0)."""
    coarse = []
    for scale in scales:
        t = cv2.resize(template, None, fx=scale * 0.5, fy=scale * 0.5, interpolation=cv2.INTER_AREA)
        th, tw = t.shape[:2]
        if th < 4 or tw < 4 or th > small.shape[0] or tw > small.shape[1]:
            continue
        coarse.append((cv2.minMaxLoc(cv2.matchTemplate(small, t, cv2.TM_CCOEFF_NORMED))[1], scale))
    coarse.sort(reverse=True)
    best, best_scale = None, 1.0
    for _score, scale in coarse[:top]:
        t = template if scale == 1.0 else cv2.resize(
            template, None, fx=scale, fy=scale,
            interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
        th, tw = t.shape[:2]
        if th > screen_bgr.shape[0] or tw > screen_bgr.shape[1]:
            continue
        _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(screen_bgr, t, cv2.TM_CCOEFF_NORMED))
        if best is None or score > best[2]:
            best = (loc[0] + tw // 2, loc[1] + th // 2, score, tw, th)
            best_scale = scale
    return best, best_scale


def best_match_any_size(screen_bgr, template, scales, top=3):
    """Like best_match, but for a picture that can be shown at ANY size (resized loot drops).
    Every size in `scales` is tried on a half-resolution copy of the screen (cheap), then the
    `top` best sizes are checked again at full resolution.
    Returns ((center_x, center_y, score, w, h), size) or (None, 1.0)."""
    global _small_cache
    if _small_cache[0] is not screen_bgr:
        _small_cache = (screen_bgr, cv2.resize(screen_bgr, None, fx=0.5, fy=0.5,
                                               interpolation=cv2.INTER_AREA))
    return _any_size_match(screen_bgr, _small_cache[1], template, scales, top)


def relax(threshold):
    """Match thresholds are a bit lower on screens that are not 1080p (the scaled picture is blurrier)."""
    if abs(events._scale - 1.0) > 0.01:
        return threshold - SCALE_THRESHOLD_RELAX
    return threshold


# --- Show overlay (Settings > Macros): the latest match of every picture, drawn on screen by DebugOverlay ---
_debug_lock = threading.Lock()


_debug_hits = {}          # label -> (time, center_x, center_y, w, h, score, passed)   (1080p positions)


DEBUG_SHOW_MISS = 0.6     # a picture that was NOT accepted still shows (in amber) from this score up


DEBUG_HIT_SECONDS = 1.5   # an outline stays this long after the last scan that saw it


def debug_note(label, match, passed):
    with _debug_lock:
        _debug_hits[label] = (time.time(), match[0], match[1], match[3], match[4], match[2], passed)


def debug_forget(*labels):
    """Take outlines off now, for something known to be gone."""
    with _debug_lock:
        for label in labels:
            _debug_hits.pop(label, None)


def find_template(screen_bgr, template, threshold, scales=None, label=None):
    from ymir import preferences
    best = best_match(screen_bgr, template, scales)
    ok = bool(best and best[2] >= relax(threshold))
    if best and preferences.settings.get("debug") and (ok or best[2] >= DEBUG_SHOW_MISS):
        debug_note(label or _tpl_names.get(id(template)) or "picture", best, ok)
    return best if ok else None


# --- Monitor turned off (DisplayPort drops the display when the monitor is switched off) ---
_MONITOR_OFF_RETRY_INTERVAL = 2.0   # seconds between reinit attempts while the monitor is off


_monitor_was_off = False            # used to log "monitor back" once


def _reinit_mss():
    """Create a fresh mss instance (called when a grab fails or returns a black frame).
    Returns True when the new instance works, False when the monitor is still unreachable."""
    with _sct_lock:
        # Close the stale instance cleanly (best-effort).
        try:
            if events._sct is not None:
                events._sct.close()
        except Exception:  # noqa: BLE001
            pass
        new_sct = None
        try:
            new_sct = mss.mss()
            mon = pick_monitor(new_sct.monitors)
            # Quick sanity-grab to confirm the monitor is really back.
            test = np.array(new_sct.grab(mon))
            if test.max() == 0:
                new_sct.close()
                return False
            events._sct = new_sct
            events._monitor = mon
            events._scale = FORCE_SCALE if FORCE_SCALE else events._monitor["height"] / BASE_HEIGHT
            return True
        except Exception:  # noqa: BLE001
            try:
                if new_sct is not None:
                    new_sct.close()
            except Exception:  # noqa: BLE001
                pass
            return False


def _to_points(img):
    """macOS Retina: mss returns the screenshot in real pixels (2x) while the monitor size and the
    mouse use points. Bring it to the monitor size so every position / scale below stays right."""
    if IS_MAC and events._monitor and img.shape[1] != events._monitor["width"]:
        img = cv2.resize(img, (events._monitor["width"], events._monitor["height"]), interpolation=cv2.INTER_AREA)
    return img


def _thread_sct():
    """The screen grabber of this thread: the macro thread's own, or one per lane thread."""
    from ymir.macros import runtime
    if getattr(runtime._lane, "abort", None) is None:
        return events._sct
    s = getattr(runtime._lane_sct, "s", None)
    if s is None:
        s = runtime._lane_sct.s = mss.mss()
    return s


def grab_screen():
    """The screen as a BGR image, always scaled to 1080p size so the template images (which are
    1080p) match on any resolution. Positions in this image are 1080p positions: multiply by
    _scale to get real screen pixels.

    If the monitor is turned off (physical button), mss raises or returns a black frame.
    The function then waits in a loop, logging once, until the monitor comes back, and
    continues transparently so the macro never crashes or stops. Stop (F8) still works
    while it waits."""
    global _monitor_was_off
    while True:
        try:
            shot = np.array(_thread_sct().grab(events._monitor))
            img = _to_points(cv2.cvtColor(shot, cv2.COLOR_BGRA2BGR))
            # An all-black frame means the monitor is off (or going to sleep).
            if img.max() == 0:
                raise OSError("All-black frame - monitor appears to be off")
            if _monitor_was_off:
                _monitor_was_off = False
                log("Monitor is back - resuming screen detection")
            if abs(events._scale - 1.0) > 0.01:
                interp = cv2.INTER_AREA if events._scale > 1 else cv2.INTER_CUBIC
                img = cv2.resize(img, None, fx=1 / events._scale, fy=1 / events._scale, interpolation=interp)
            return img
        except SystemExit:
            raise
        except Exception:  # noqa: BLE001
            if not _monitor_was_off:
                _monitor_was_off = True
                log("Monitor appears to be off - waiting for it to come back (screen detection paused)")
            if state["quit"]:
                raise SystemExit
            # Try to reconnect mss; if it fails, wait and try again (in short steps, so Stop works).
            if not _reinit_mss():
                end = time.time() + _MONITOR_OFF_RETRY_INTERVAL
                while time.time() < end:
                    if state["quit"]:
                        raise SystemExit
                    time.sleep(0.1)
