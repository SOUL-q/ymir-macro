"""ymir: monitors."""
import mss

from ymir import platform_input


def list_monitors():
    """The real monitors as mss sees them (left / top / width / height), first monitor first."""
    try:
        with mss.mss() as sct:
            return [dict(m) for m in sct.monitors[1:]]
    except Exception:  # noqa: BLE001
        return []


def pick_monitor(monitors):
    """`monitors` = an mss .monitors list (entry 0 = all screens together). The monitor chosen in
    Settings > Keybinds > Monitor, or the first one when that monitor isn't connected any more."""
    idx = platform_input.MONITOR_INDEX if 1 <= platform_input.MONITOR_INDEX < len(monitors) else 1
    return monitors[idx] if idx < len(monitors) else monitors[0]


def macro_monitor_rect(owner=None):
    """(left, top, width, height) of the chosen monitor, in screen pixels."""
    try:
        with mss.mss() as sct:
            m = pick_monitor(sct.monitors)
            return m["left"], m["top"], m["width"], m["height"]
    except Exception:  # noqa: BLE001
        if owner is not None:
            return 0, 0, owner.winfo_screenwidth(), owner.winfo_screenheight()
        return 0, 0, 1920, 1080
