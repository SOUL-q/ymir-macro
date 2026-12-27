"""ymir: macros.recorder."""
import ctypes
import struct
import threading
import time

from ymir.config import IS_WIN
from ymir.hotkeys import register_hotkeys, to_game_key, unregister_hotkeys
from ymir.platform_input import keyboard
from ymir import state as state_mod


# ----- recording -----
def start_mouse_watch(on_click):
    """Call on_click(x, y, 'left' | 'right') for every click anywhere on the screen.
    Returns a function that stops watching, or None if clicks can't be watched on this system."""
    if IS_WIN:
        from ctypes import wintypes
        stop = threading.Event()

        def poll():
            user32 = ctypes.windll.user32
            pt = wintypes.POINT()
            was = {0x01: False, 0x02: False}
            while not stop.is_set():
                for vk, name in ((0x01, "left"), (0x02, "right")):
                    down = bool(user32.GetAsyncKeyState(vk) & 0x8000)
                    if down and not was[vk]:
                        user32.GetCursorPos(ctypes.byref(pt))
                        try:
                            on_click(pt.x, pt.y, name)
                        except Exception:  # noqa: BLE001
                            pass
                    was[vk] = down
                time.sleep(0.004)
        threading.Thread(target=poll, daemon=True).start()
        return stop.set
    try:
        from pynput import mouse as pm
    except Exception:  # noqa: BLE001
        return None

    def on_c(x, y, button, pressed):
        if pressed and button in (pm.Button.left, pm.Button.right):
            on_click(int(x), int(y), "left" if button == pm.Button.left else "right")
    lis = pm.Listener(on_click=on_c)
    lis.daemon = True
    lis.start()
    return lis.stop


class MacroRecorder:
    """Records key presses and mouse clicks and turns them into pseudo-script lines.
    Not recorded: mouse movement (camera turns) - add those with 'moverel'."""
    MIN_WAIT = 0.02         # shorter gaps are not written
    PRESS_MAX = 0.30        # a key held shorter than this becomes 'press', longer becomes 'hold'
    PRESS_COST = 0.05       # what a 'press' takes while it runs (taken off the next 'wait')
    CLICK_COST = 0.15

    def __init__(self, use_binds=True):
        self.use_binds = use_binds
        self.events = []                # (seconds, "down" | "up" | "click", data)
        self.t0 = None                  # None = not recording yet (countdown)
        self.stop_requested = False
        self.skipped = set()
        self.ignore = None              # (x1, y1, x2, y2): clicks in here (the indicator) are not recorded
        self.mouse_ok = False
        self._down = set()
        self._handles = []
        self._mouse_stop = None

    def start(self):
        unregister_hotkeys()            # F8 / F6 / F7 must not run the macro while the player plays
        self._handles = [keyboard.on_press(self._on_down), keyboard.on_release(self._on_up)]
        self._mouse_stop = start_mouse_watch(self._on_click)
        self.mouse_ok = self._mouse_stop is not None
        state_mod._recording = True

    def begin(self):
        self.t0 = time.perf_counter()

    def stop(self):
        state_mod._recording = False
        for h in self._handles:
            try:
                keyboard.unhook(h)
            except (KeyError, ValueError):
                pass
        self._handles = []
        if self._mouse_stop is not None:
            try:
                self._mouse_stop()
            except Exception:  # noqa: BLE001
                pass
            self._mouse_stop = None
        register_hotkeys()

    def _now(self):
        return time.perf_counter() - self.t0

    def _on_down(self, e):
        if self.t0 is None:
            return
        name = (e.name or "").lower()
        if name == state_mod.RECORD_KEY.lower():
            self.stop_requested = True
            return
        if name in (state_mod.START_KEY.lower(), state_mod.PAUSE_KEY.lower()):
            return
        key = to_game_key(name, bool(getattr(e, "is_keypad", False)))
        if key is None:
            self.skipped.add(name)
            return
        if key in self._down:           # auto-repeat of a key that is held
            return
        self._down.add(key)
        self.events.append((self._now(), "down", key))

    def _on_up(self, e):
        if self.t0 is None:
            return
        key = to_game_key((e.name or "").lower(), bool(getattr(e, "is_keypad", False)))
        if key is None or key not in self._down:
            return
        self._down.discard(key)
        self.events.append((self._now(), "up", key))

    def _on_click(self, x, y, button):
        if self.t0 is None:
            return
        r = self.ignore
        if r and r[0] <= x <= r[2] and r[1] <= y <= r[3]:
            return
        self.events.append((self._now(), "click", (int(x), int(y), button)))

    def _name(self, key):
        return key

    def to_lines(self):
        evs = sorted(self.events, key=lambda e: e[0])
        lines, held = [], set()
        cursor, owed, i = 0.0, 0.0, 0
        while i < len(evs):
            t, kind, data = evs[i]
            span = t - cursor
            if span - owed >= self.MIN_WAIT:
                lines.append(f"wait {span - owed:.2f}")
                owed = 0.0
            else:
                owed = max(0.0, owed - span)
            cursor = t
            if kind == "click":
                x, y, button = data
                lines.append(f"click {x} {y}" + (" right" if button == "right" else ""))
                owed += self.CLICK_COST
            elif kind == "down":
                nxt = evs[i + 1] if i + 1 < len(evs) else None
                if nxt and nxt[1] == "up" and nxt[2] == data:
                    dur = nxt[0] - t
                    if dur < self.PRESS_MAX:
                        lines.append(f"press {self._name(data)}")
                        owed += self.PRESS_COST
                    else:
                        lines.append(f"hold {self._name(data)} {dur:.2f}")
                    cursor = nxt[0]
                    i += 1
                else:
                    lines.append(f"down {self._name(data)}")
                    held.add(data)
            else:
                lines.append(f"up {self._name(data)}")
                held.discard(data)
            i += 1
        for k in sorted(held):          # still held when recording stopped
            lines.append(f"up {self._name(k)}")
        return lines


def hotkey_vk(name):
    """Windows virtual-key code of the last key of a hotkey name like 'f7' or 'ctrl+f8' (None = unknown)."""
    name = str(name).strip().lower()
    key = "+" if name == "+" else name.split("+")[-1].strip()
    if len(key) >= 2 and key[0] == "f" and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        return 0x6F + int(key[1:])
    named = {"esc": 0x1B, "space": 0x20, "tab": 0x09, "enter": 0x0D, "backspace": 0x08, "insert": 0x2D,
             "delete": 0x2E, "home": 0x24, "end": 0x23, "page up": 0x21, "page down": 0x22,
             "pause": 0x13, "scroll lock": 0x91, "caps lock": 0x14, "num lock": 0x90,
             "print screen": 0x2C, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28}
    if key in named:
        return named[key]
    if len(key) == 1:
        if key.isalnum() and key.isascii():
            return ord(key.upper())
        try:
            return ctypes.windll.user32.VkKeyScanW(ord(key)) & 0xFF
        except Exception:  # noqa: BLE001
            return None
    return None


class TinyTaskRecorder:
    """Records everything like TinyTask does - every mouse move, click and key press with its exact
    timing - and writes it as a TinyTask .rec file: a plain list of 20-byte records
    (action u16, 0 u16, x-or-key u16, 0 u16, y-or-scancode u16, 0 u16, time in ms u32, id u32)
    with the actions 0x200 move, 0x201/0x202 left down/up, 0x204/0x205 right down/up and
    0x100/0x101 key down/up. Windows only (it polls the mouse and keyboard state)."""
    MOVE, LDOWN, LUP, RDOWN, RUP, KDOWN, KUP = 0x200, 0x201, 0x202, 0x204, 0x205, 0x100, 0x101
    SIDED = {0xA0: 0x10, 0xA1: 0x10, 0xA2: 0x11, 0xA3: 0x11, 0xA4: 0x12, 0xA5: 0x12}
    EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B, 0x5C, 0x5D,
                0xA3, 0xA5, 0x6F, 0x90}
    RECORD_SIZE = 20

    def __init__(self):
        self.t0 = None                  # None = not recording yet (countdown)
        self.stop_requested = False
        self.ignore = None              # (x1, y1, x2, y2): clicks in here (the indicator) are not recorded
        self.mouse_ok = True
        self.raw = []                   # (ms since the start, action, a, b)
        self._tick0 = 0
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        if not IS_WIN:
            raise RuntimeError(".rec recording is only available on Windows")
        unregister_hotkeys()            # F8 / F6 / F7 must not run the macro while the player plays
        state_mod._recording = True
        self._stop.clear()
        self._thread = threading.Thread(target=self._poll, daemon=True)
        self._thread.start()

    def begin(self):
        self._tick0 = ctypes.windll.kernel32.GetTickCount() if IS_WIN else 0
        self.t0 = time.perf_counter()

    def stop(self):
        state_mod._recording = False
        self._stop.set()
        if self._thread is not None:
            self._thread.join(0.5)
        register_hotkeys()

    def event_count(self):
        return len(self.raw)

    def _in_ignore(self, x, y):
        r = self.ignore
        return bool(r and r[0] <= x <= r[2] and r[1] <= y <= r[3])

    def _add(self, ms, act, a, b):
        self.raw.append((ms, act, max(0, int(a)), max(0, int(b))))

    def _add_key(self, ms, vk, down):
        user32 = ctypes.windll.user32
        scan = user32.MapVirtualKeyW(vk, 0) & 0xFF
        ext = 0x8000 if vk in self.EXTENDED else 0
        self._add(ms, self.KDOWN if down else self.KUP, self.SIDED.get(vk, vk) | (scan << 8), scan | ext)

    def _poll(self):
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        pt = wintypes.POINT()
        skip = {v for v in (hotkey_vk(state_mod.START_KEY), hotkey_vk(state_mod.PAUSE_KEY)) if v}
        quit_vk = hotkey_vk(state_mod.RECORD_KEY)
        vks = [v for v in range(0x08, 0xFF) if v not in (0x10, 0x11, 0x12, 0x0A, 0x0B, 0x0E, 0x0F)]
        state, swallowed, last = {}, set(), None
        while not self._stop.is_set():
            recording = self.t0 is not None
            user32.GetCursorPos(ctypes.byref(pt))
            x, y = pt.x, pt.y
            ms = int((time.perf_counter() - self.t0) * 1000) if recording else 0
            if recording and (last is None or (x, y) != last):
                self._add(ms, self.MOVE, x, y)          # the first one is the start position
                last = (x, y)
            for vk, down_act, up_act in ((0x01, self.LDOWN, self.LUP), (0x02, self.RDOWN, self.RUP)):
                down = bool(user32.GetAsyncKeyState(vk) & 0x8000)
                if down == state.get(vk, False):
                    continue
                state[vk] = down
                if not recording:
                    continue
                if down:
                    if self._in_ignore(x, y):           # a click on the indicator is not recorded
                        swallowed.add(vk)
                    else:
                        self._add(ms, down_act, x, y)
                elif vk in swallowed:
                    swallowed.discard(vk)
                else:
                    self._add(ms, up_act, x, y)
            for vk in vks:
                down = bool(user32.GetAsyncKeyState(vk) & 0x8000)
                if down == state.get(vk, False):
                    continue
                state[vk] = down
                if not recording or vk in skip:
                    continue
                if vk == quit_vk:
                    if down:
                        self.stop_requested = True
                    continue
                self._add_key(ms, vk, down)
            time.sleep(0.005)

    def to_bytes(self):
        out = bytearray()
        for ms, act, a, b in self.raw:
            out += struct.pack("<HHHHHHII", act, 0, a & 0xFFFF, 0, b & 0xFFFF, 0,
                               (self._tick0 + ms) & 0xFFFFFFFF, 0)
        return bytes(out)
