"""ymir: hotkeys."""
import time

from ymir.control import hotkey_record, hotkey_start, toggle_pause
from ymir.events import log
from ymir.platform_input import keyboard, pydirectinput
from ymir import state as state_mod


# ----------------------------- hotkeys ----------------------------------
_hotkey_handles = []


HOTKEY_REPEAT_GAP = 0.6   # a hotkey can't fire again within this long (also ignores a held key's repeats)


def unregister_hotkeys():
    for kind, handle in _hotkey_handles:
        try:
            if kind == "combo":
                keyboard.remove_hotkey(handle)
            else:
                keyboard.unhook(handle)
        except Exception:  # noqa: BLE001
            pass
    _hotkey_handles.clear()


def _hotkey_handler(name, fn):
    """Wrap a hotkey action: never raises (an exception inside a keyboard callback can kill
    the library's listener thread, and then NO hotkey works any more) and ignores key repeats."""
    last = [0.0]

    def handler(_event=None):
        now = time.time()
        gap = now - last[0]
        last[0] = now        # a held key keeps refreshing this, so its repeats never re-fire
        if gap < HOTKEY_REPEAT_GAP:
            return
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            log(f"Hotkey '{name}' error: {type(e).__name__}: {e}")
    return handler


def register_hotkeys():
    """(Re)bind F8 (start / stop toggle) / F6 (pause) / F7 (record) - or whatever they were changed to in Settings.
    A single key is bound with on_press_key, so it fires whatever other keys are (or seem to
    be) held down - add_hotkey stops working when the library thinks some key is stuck."""
    unregister_hotkeys()
    for key, fn in ((state_mod.PAUSE_KEY, toggle_pause), (state_mod.RECORD_KEY, hotkey_record),
                    (state_mod.START_KEY, hotkey_start)):
        handler = _hotkey_handler(key, fn)
        try:
            if "+" in key and key != "+":
                _hotkey_handles.append(("combo", keyboard.add_hotkey(key, handler)))
            else:
                _hotkey_handles.append(("key", keyboard.on_press_key(key, handler)))
        except (ValueError, KeyError) as e:
            log(f"Error: could not bind hotkey '{key}': {e}")


def to_game_key(name, keypad=False):
    """Turn a name from the keyboard library ('left shift') into one pydirectinput
    understands ('shiftleft'). Returns None if pydirectinput can't press that key."""
    n = name.lower().strip()
    if keypad and n.isdigit():
        n = "num" + n
    for side in ("left", "right"):
        if n.startswith(side + " "):
            n = n[len(side) + 1:] + side
    n = n.replace(" ", "").replace("windows", "win")
    known = getattr(pydirectinput, "KEYBOARD_MAPPING", None) or getattr(pydirectinput, "KEYBOARD_KEYS", None)
    if known is not None and n not in known:
        return None
    return n
