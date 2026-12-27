"""ymir: macros.actions."""
import ctypes
import os
import random
import time

from ymir.asset_data import image_conf
from ymir.config import IS_WIN
from ymir.engine import tick, wait
from ymir.events import detail, log
from ymir.macros.files import CUSTOM_IMG_THRESHOLD, pack_file
from ymir.macros.runtime import _input_lock
from ymir.paths import asset_path, override_path
from ymir.platform_input import pydirectinput
from ymir.vision import find_template, grab_screen, load_template
from ymir import events


# ----- the pseudo-script: running (inside the macro thread, so stop / pause / retry just work) -----
def _macro_mouse_rel(dx, dy):
    if IS_WIN:
        ctypes.windll.user32.mouse_event(0x0001, int(dx), int(dy), 0, 0)   # MOUSEEVENTF_MOVE
    else:
        pydirectinput.moveRel(int(dx), int(dy), _pause=False)


def _macro_click(x, y, button):
    with _input_lock:                       # two lanes never move / click the mouse at once
        if x is not None:
            pydirectinput.moveTo(x, y)
            wait(0.08, scan=False)
            pydirectinput.moveRel(1, 0)         # a real mouse move first
            wait(0.05, scan=False)
        pydirectinput.click(button=button)


def _fast_click(button):
    """One mouse click without the library's built-in pause (it would cap the click rate)."""
    try:
        pydirectinput.click(button=button, _pause=False)
    except TypeError:                       # an older library without the _pause option
        pydirectinput.click(button=button)


def _macro_spamclick(seconds, gap, x, y, button):
    """Click over and over for `seconds`, one click every `gap` seconds (clicks per second = 1 / gap),
    at the spot X Y (or wherever the mouse is). Stop / pause keep working the whole time."""
    if x is not None:
        with _input_lock:
            pydirectinput.moveTo(x, y)
            wait(0.08, scan=False)
            pydirectinput.moveRel(1, 0)         # a real mouse move first
            wait(0.05, scan=False)
            pydirectinput.moveTo(x, y)
    start = time.time()
    end = start + seconds
    nxt = start
    clicks = 0
    last_detail = 0.0
    while True:
        now = time.time()
        if now >= end:
            break
        tick(scan=False)                        # raises SystemExit when stopped, waits while paused
        if now - last_detail >= 0.5:
            last_detail = now
            detail(f"Spam clicking... {max(0.0, end - now):.0f}s left")
        with _input_lock:
            _fast_click(button)
        clicks += 1
        nxt = max(nxt + gap, time.time())       # never burst to catch up after a slow click / a pause
        while True:
            left = min(nxt, end) - time.time()
            if left <= 0:
                break
            time.sleep(min(0.02, left))
            tick(scan=False)
    took = max(time.time() - start, 0.001)
    log(f"Spam click: {clicks} clicks in {took:.1f}s (about {clicks / took:.1f} per second)")


_macro_img_cache = {}      # picture name -> (stamp, template or None)


_macro_img_warned = set()  # pictures already reported as missing (one log line each)


def _macro_image(name):
    """The picture a script looks for: the user's own copy in asset_override wins, else a built-in
    one of that name in the image folder. Their picture is scaled to 1080p size like every other
    (see load_template). Returns None - and says so once in the log - when there is none."""
    mine = override_path(name) or pack_file("images", name)
    try:
        stamp = ("mine", os.path.getmtime(mine)) if mine else ("built", os.path.isfile(asset_path(name)))
    except OSError:
        stamp = ("mine", 0)
    stamp += (round(events._scale, 3),)
    hit = _macro_img_cache.get(name)
    if hit and hit[0] == stamp:
        return hit[1]
    try:
        tpl = load_template(name)
    except FileNotFoundError:
        tpl = None
    _macro_img_cache[name] = (stamp, tpl)
    if tpl is None and name not in _macro_img_warned:
        _macro_img_warned.add(name)
        log(f"Macro picture '{name}' not found - add it in Settings > Macros > Pictures "
            "(until then 'find' says not seen)")
    return tpl


def _macro_find(name, screen):
    """Match (cx, cy, score, w, h) of the picture on that screenshot, or None."""
    tpl = _macro_image(name)
    if tpl is None:
        return None
    return find_template(screen, tpl, image_conf(name, CUSTOM_IMG_THRESHOLD), label=name)


def _macro_eval(cond, shot):
    """True / False for a condition tree. `shot` = [screenshot or None]: taken the first time a
    'find' needs it, so 'a and b' / 'a or b' look at one and the same picture of the screen."""
    kind = cond[0]
    if kind == "find":
        if shot[0] is None:
            shot[0] = grab_screen()
        return _macro_find(cond[1], shot[0]) is not None
    if kind == "not":
        return not _macro_eval(cond[1], shot)
    if kind == "and":
        return _macro_eval(cond[1], shot) and _macro_eval(cond[2], shot)
    return _macro_eval(cond[1], shot) or _macro_eval(cond[2], shot)


def _macro_imgclick(name, seconds, button):
    """Find the picture on screen and click its middle. With seconds > 0 keep looking that long
    (stop / pause / the retry button keep working meanwhile); not found = skipped, the macro goes on."""
    end = time.time() + seconds
    while True:
        tick()
        hit = _macro_find(name, grab_screen())
        if hit:
            cx, cy, _score, tw, th = hit
            jit = max(1, int(min(tw, th) * events._scale)) // 6
            x = events._monitor["left"] + int(cx * events._scale) + random.randint(-jit, jit)
            y = events._monitor["top"] + int(cy * events._scale) + random.randint(-jit, jit)
            detail(f"Clicking {name}")
            _macro_click(x, y, button)
            return True
        left = end - time.time()
        if left <= 0:
            if seconds > 0:
                log(f"imgclick: {name} not seen after {seconds:g}s - skipped")
            else:
                detail(f"{name} not on screen - skipped")
            return False
        detail(f"Looking for {name}... {left:.0f}s")
        wait(min(0.15, left))
