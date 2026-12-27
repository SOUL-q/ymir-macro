"""ymir: platform_input."""
import ctypes
import threading
import types

from ymir.config import IS_WIN


class _MacKeyboard:
    """The few functions of the `keyboard` library this macro uses, on macOS (built on pynput).
    `keyboard` itself needs root there; this only needs the Accessibility / Input Monitoring
    permission. Key names are given in the keyboard library's style ('left shift', 'f8', ...)."""
    NAMES = {"shift": "left shift", "shift_l": "left shift", "shift_r": "right shift",
             "ctrl": "left ctrl", "ctrl_l": "left ctrl", "ctrl_r": "right ctrl",
             "alt": "left alt", "alt_l": "left alt", "alt_r": "right alt", "alt_gr": "right alt",
             "cmd": "left windows", "cmd_l": "left windows", "cmd_r": "right windows",
             "caps_lock": "caps lock", "page_up": "page up", "page_down": "page down",
             "print_screen": "print screen", "num_lock": "num lock", "scroll_lock": "scroll lock",
             "esc": "esc", "enter": "enter", "space": "space", "tab": "tab"}

    def __init__(self):
        self._listener = None
        self._pk = None
        self._entries = {}          # id -> (kind, spec, handler)
        self._next = 1
        self._down = set()          # names of the keys that are down now (modifiers without side)
        self._lock = threading.Lock()

    @staticmethod
    def _base(name):
        for side in ("left ", "right "):
            if name.startswith(side):
                return name[len(side):]
        return name

    def _name(self, key):
        if isinstance(key, self._pk.Key):
            return self.NAMES.get(key.name, key.name.replace("_", " "))
        ch = getattr(key, "char", None)
        return ch.lower() if ch else None

    def _ensure(self):
        if self._listener is None:
            from pynput import keyboard as pk      # imported late: only needed on macOS
            self._pk = pk
            self._listener = pk.Listener(on_press=self._on_press, on_release=self._on_release)
            self._listener.daemon = True
            self._listener.start()

    def _on_press(self, key):
        name = self._name(key)
        if not name:
            return
        base = self._base(name)
        self._down.add(base)
        event = types.SimpleNamespace(name=name, is_keypad=False)
        with self._lock:
            entries = list(self._entries.values())
        for kind, spec, handler in entries:
            try:
                if kind == "key" and spec == name:
                    handler(event)
                elif kind == "combo" and base in spec and spec <= self._down:
                    handler()
                elif kind == "any":
                    handler(event)
            except Exception:  # noqa: BLE001  (never let a callback kill the listener thread)
                pass

    def _on_release(self, key):
        name = self._name(key)
        if name:
            self._down.discard(self._base(name))
            event = types.SimpleNamespace(name=name, is_keypad=False)
            with self._lock:
                entries = list(self._entries.values())
            for kind, _spec, handler in entries:
                if kind == "anyup":
                    try:
                        handler(event)
                    except Exception:  # noqa: BLE001
                        pass

    def _add(self, kind, spec, handler):
        self._ensure()
        with self._lock:
            hid = self._next
            self._next += 1
            self._entries[hid] = (kind, spec, handler)
        return hid

    def add_hotkey(self, combo, handler):
        return self._add("combo", {self._base(k.strip().lower()) for k in combo.split("+")}, handler)

    def on_press_key(self, key, handler):
        return self._add("key", str(key).lower(), handler)

    def on_press(self, handler):
        return self._add("any", None, handler)

    def on_release(self, handler):
        return self._add("anyup", None, handler)

    def remove_hotkey(self, hid):
        self.unhook(hid)

    def unhook(self, hid):
        with self._lock:
            self._entries.pop(hid, None)

    def unhook_all(self):
        with self._lock:
            self._entries.clear()
        if self._listener is not None:
            self._listener.stop()
            self._listener = None


if IS_WIN:
    import keyboard
    import pydirectinput
else:
    import pyautogui as pydirectinput       # same keyDown / keyUp / moveTo / moveRel / click calls
    keyboard = _MacKeyboard()


if IS_WIN:
    _orig_moveTo = pydirectinput.moveTo

    def _moveTo(x=None, y=None, *args, **kwargs):
        """pydirectinput only knows the PRIMARY monitor. A spot that is outside of it (a second
        monitor) is reached with SetCursorPos; spots on the primary monitor behave exactly as before."""
        try:
            u = ctypes.windll.user32
            pw, ph = u.GetSystemMetrics(0), u.GetSystemMetrics(1)
            if x is not None and y is not None and not (0 <= x < pw and 0 <= y < ph):
                u.SetCursorPos(int(x), int(y))
                return
        except Exception:  # noqa: BLE001
            pass
        return _orig_moveTo(x, y, *args, **kwargs)
    pydirectinput.moveTo = _moveTo


# ----------------------------- SETTINGS ---------------------------------

# --- Update checker (footer > Updates) ---

# --- Window logo / icons (kept in the image folder; skipped if missing) ---

# --- Screen / image detection ---
MONITOR_INDEX = 1         # 1 = primary monitor, 2 = second monitor, ...


# -------------------------------------------------------------------------

if IS_WIN:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass


pydirectinput.PAUSE = 0.0


pydirectinput.FAILSAFE = True
