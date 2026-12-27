"""ymir: macros.recordings."""
import ctypes
import os
import shutil
import struct
import time

from ymir.config import IS_WIN
from ymir.engine import fmt_time, tick
from ymir.events import detail, log


# ----- .rec playback (TinyTask-style recordings) -----
# A .rec file is a plain list of 20-byte records (see TinyTaskRecorder): action, x-or-key,
# y-or-scancode, time in ms, window id. Playing = doing every record again at its own time.
REC_MOUSE_DOWN_FLAGS = {0x201: 0x0002, 0x203: 0x0002,       # left   (MOUSEEVENTF_LEFTDOWN)
                        0x204: 0x0008, 0x206: 0x0008,       # right  (MOUSEEVENTF_RIGHTDOWN)
                        0x207: 0x0020, 0x209: 0x0020}       # middle (MOUSEEVENTF_MIDDLEDOWN)


REC_MOUSE_UP_FLAGS = {0x202: 0x0004, 0x205: 0x0010, 0x208: 0x0040}


REC_UP_OF = {0x0002: 0x0004, 0x0008: 0x0010, 0x0020: 0x0040}   # button down flag -> its up flag


REC_KEY_DOWN, REC_KEY_UP = (0x100, 0x104), (0x101, 0x105)


REC_ACTIONS = ({0x200} | set(REC_MOUSE_DOWN_FLAGS) | set(REC_MOUSE_UP_FLAGS)
               | set(REC_KEY_DOWN) | set(REC_KEY_UP))


_rec_cache = {}             # path -> (mtime, events)


def _s32(v):
    return v - (1 << 32) if v >= (1 << 31) else v


def read_rec_file(path):
    """A .rec file -> tuple of (ms since the first event, action, a, b). Raises RuntimeError."""
    try:
        stamp = os.path.getmtime(path)
    except OSError as e:
        raise RuntimeError(f"recording '{os.path.basename(path)}' could not be read: {e}")
    hit = _rec_cache.get(path)
    if hit and hit[0] == stamp:
        return hit[1]
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError as e:
        raise RuntimeError(f"recording '{os.path.basename(path)}' could not be read: {e}")
    events, t0, last = [], None, 0
    for i in range(len(data) // 20):
        act, a, b, t, _win = struct.unpack_from("<IIIII", data, i * 20)
        if act not in REC_ACTIONS:
            continue
        if t0 is None:
            t0 = t
        ms = (t - t0) & 0xFFFFFFFF
        ms = last if ms > 0x7FFFFFFF else max(ms, last)       # a clock that went backwards
        last = ms
        events.append((ms, act, a, b))
    if len(events) < 2:
        raise RuntimeError(f"'{os.path.basename(path)}' is empty or not a TinyTask .rec recording")
    result = tuple(events)
    _rec_cache[path] = (stamp, result)
    return result


# ----- .rec -> blocks: the converter -----
REC_VK_NAMES = {
    0x08: "backspace", 0x09: "tab", 0x0D: "enter", 0x13: "pause", 0x14: "capslock", 0x1B: "esc",
    0x20: "space", 0x21: "pageup", 0x22: "pagedown", 0x23: "end", 0x24: "home", 0x25: "left",
    0x26: "up", 0x27: "right", 0x28: "down", 0x2C: "printscreen", 0x2D: "insert", 0x2E: "delete",
    0x5B: "winleft", 0x5C: "winright", 0x6A: "multiply", 0x6B: "add", 0x6D: "subtract",
    0x6E: "decimal", 0x6F: "divide", 0x90: "numlock", 0x91: "scrolllock",
    0xA0: "shiftleft", 0xA1: "shiftright", 0xA2: "ctrlleft", 0xA3: "ctrlright",
    0xA4: "altleft", 0xA5: "altright", 0xBA: ";", 0xBB: "=", 0xBC: ",", 0xBD: "-", 0xBE: ".",
    0xBF: "/", 0xC0: "`", 0xDB: "[", 0xDC: "\\", 0xDD: "]", 0xDE: "'"}


REC_BUTTON_DOWN = {0x0002: "left", 0x0008: "right", 0x0020: "middle"}      # by down flag


REC_BUTTON_UP = {0x0004: "left", 0x0010: "right", 0x0040: "middle"}        # by up flag


REC_CV_PRESS_MAX = 0.30         # a key held shorter than this becomes 'press', longer 'hold'


REC_CV_PRESS_COST = 0.05        # what a 'press' / 'click' block takes while it runs (taken off the next wait)


REC_CV_CLICK_COST = 0.15


REC_CV_MIN_WAIT = 0.02          # shorter gaps are not written


REC_CV_REST = 0.40              # the mouse stays put this long -> a 'move' block marks the spot


def rec_key_name(a, b):
    """The key of a .rec key record -> the name a script uses (None = no name for it)."""
    vk, scan, ext = a & 0xFF, (a >> 8) & 0xFF, bool(b & 0x8000)
    if vk == 0x10:
        return "shiftright" if scan == 0x36 else "shiftleft"
    if vk == 0x11:
        return "ctrlright" if ext else "ctrlleft"
    if vk == 0x12:
        return "altright" if ext else "altleft"
    if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:
        return chr(vk).lower()
    if 0x60 <= vk <= 0x69:
        return f"num{vk - 0x60}"
    if 0x70 <= vk <= 0x87:
        return f"f{vk - 0x6F}"
    return REC_VK_NAMES.get(vk)


def rec_to_lines(events, title=""):
    """A .rec recording -> (script lines, info). Every line is one block: press / hold / down / up
    for keys, click for mouse clicks, move where the mouse rests, and wait for the time in between,
    so playing the blocks takes about as long as the recording did. What blocks can't do (mouse
    drags, the middle button, keys without a name) becomes a comment line, never silently lost."""
    from ymir.macros import syntax
    items, held_ids = [], set()
    for ms, act, a, b in events:
        t = ms / 1000.0
        if act == 0x200:
            items.append((t, "move", (_s32(a), _s32(b))))
        elif act in REC_MOUSE_DOWN_FLAGS:
            items.append((t, "mdown", (REC_BUTTON_DOWN[REC_MOUSE_DOWN_FLAGS[act]], _s32(a), _s32(b))))
        elif act in REC_MOUSE_UP_FLAGS:
            items.append((t, "mup", (REC_BUTTON_UP[REC_MOUSE_UP_FLAGS[act]], _s32(a), _s32(b))))
        else:                                               # a key
            name = rec_key_name(a, b)
            if name is not None and not syntax.resolve_macro_key(name):
                name = None
            ident = name or f"vk{a & 0xFF:02x}"
            if act in REC_KEY_DOWN:
                if ident in held_ids:                       # auto-repeat of a key that is held
                    continue
                held_ids.add(ident)
                items.append((t, "kdown", (ident, name)))
            else:
                held_ids.discard(ident)
                items.append((t, "kup", (ident, name)))

    lines = []
    info = {"keys": 0, "clicks": 0, "moves": 0, "drags": 0, "middle": 0, "skipped": []}
    st = {"cursor": 0.0, "owed": 0.0}
    used, held, last_pos = set(), {}, None
    n = len(items)

    def wait_until(t):
        span = max(0.0, t - st["cursor"])
        if span - st["owed"] >= REC_CV_MIN_WAIT:
            lines.append(f"wait {span - st['owed']:.2f}")
            st["owed"] = 0.0
        else:
            st["owed"] = max(0.0, st["owed"] - span)
        st["cursor"] = max(st["cursor"], t)

    for i, (t, kind, data) in enumerate(items):
        if i in used:
            continue
        if kind == "move":
            nxt = items[i + 1][0] if i + 1 < n else None
            if nxt is not None and nxt - t >= REC_CV_REST and data != last_pos:
                wait_until(t)
                lines.append(f"move {data[0]} {data[1]}")
                last_pos = data
                info["moves"] += 1
        elif kind == "mdown":
            btn, x, y = data
            j = next((k for k in range(i + 1, n) if k not in used and items[k][1] == "mup"
                      and items[k][2][0] == btn), None)
            t_up, (x2, y2) = (items[j][0], items[j][2][1:]) if j is not None else (t, (x, y))
            if j is not None:
                used.add(j)
            wait_until(t)
            if btn == "middle":
                lines.append(f"# middle click at {x} {y} (there is no block for it)")
                info["middle"] += 1
            else:
                lines.append(f"click {x} {y}" + (" right" if btn == "right" else ""))
                info["clicks"] += 1
                st["owed"] += REC_CV_CLICK_COST
            last_pos = (x, y)
            if t_up - t >= 0.6 or max(abs(x2 - x), abs(y2 - y)) > 8:
                lines.append(f"# the button was held {t_up - t:.1f} s and let go at {x2} {y2} "
                             "- a click block only clicks once, at the start")
                info["drags"] += 1
            else:
                st["cursor"] = max(st["cursor"], t_up)
        elif kind == "kdown":
            ident, name = data
            if name is None:
                if ident not in info["skipped"]:
                    info["skipped"].append(ident)
                continue
            k = next((q for q in range(i + 1, n) if items[q][1] != "move"), None)
            if k is not None and k not in used and items[k][1] == "kup" and items[k][2][0] == ident:
                used.add(k)
                t_up = items[k][0]
                wait_until(t)
                if t_up - t < REC_CV_PRESS_MAX:
                    lines.append(f"press {name}")
                    st["owed"] += REC_CV_PRESS_COST
                else:
                    lines.append(f"hold {name} {t_up - t:.2f}")
                st["cursor"] = max(st["cursor"], t_up)
                info["keys"] += 1
            else:
                wait_until(t)
                lines.append(f"down {name}")
                held[ident] = name
                info["keys"] += 1
        elif kind == "kup":
            ident, _name = data
            if ident in held:
                wait_until(t)
                lines.append(f"up {held.pop(ident)}")
    for name in held.values():                              # still held when the recording ended
        lines.append(f"up {name}")
    for ident in info["skipped"]:
        lines.append(f"# a key without a name was not converted (code 0x{ident[2:].upper()})")
    if title:
        lines.insert(0, f"# converted from the recording {title}")
    info["blocks"] = len(lines)
    return lines, info


def copy_rec_to_library(path):
    """A .rec from anywhere -> Documents\\ymir\\Recordings (it stays where it is when it already
    is in a recordings folder). Returns its file name. Raises RuntimeError."""
    from ymir.macros import files
    path = os.path.abspath(path)
    name = os.path.basename(path)
    if os.path.dirname(path) not in [os.path.abspath(f) for f in files.rec_folders()]:
        base, ext = os.path.splitext(name)
        target, n = os.path.join(files.rec_dir(), name), 2
        while os.path.exists(target):
            target = os.path.join(files.rec_dir(), f"{base} ({n}){ext}")
            n += 1
        try:
            shutil.copyfile(path, target)
        except OSError as e:
            raise RuntimeError(f"could not copy the recording: {e}")
        name = os.path.basename(target)
    read_rec_file(files.rec_path(files.REC_PREFIX + name))              # raises when it is not a .rec
    return name


def play_rec(events, title=""):
    """Plays one .rec recording: every move, click and key press again, with its original timing.
    Stop / Pause work the whole time; whatever is still held down at the end is let go."""
    from ymir.macros import runtime
    if not IS_WIN:
        raise RuntimeError("playing .rec recordings is only available on Windows")
    user32 = ctypes.windll.user32
    total = len(events)
    log(f"Playing {title or 'recording'}: {total} events, {fmt_time(events[-1][0] / 1000)} long")
    held_keys, held_buttons = set(), set()
    pos = None
    start = time.perf_counter()
    last_detail = 0.0
    try:
        for i, (ms, act, a, b) in enumerate(events):
            t_before = time.perf_counter()
            tick(scan=False)                        # raises SystemExit when stopped
            spent = time.perf_counter() - t_before
            if spent > 0.05:                        # it was paused: the schedule moves with it
                start += spent
            due = start + ms / 1000.0
            while True:
                left = due - time.perf_counter()
                if left <= 0:
                    break
                t_before = time.perf_counter()
                tick(scan=False)
                spent = time.perf_counter() - t_before
                if spent > 0.05:
                    start += spent
                    due += spent
                    continue
                if events[-1][0]:
                    runtime.progress_rec((time.perf_counter() - start) * 1000 / events[-1][0])
                time.sleep(min(left, 0.005))
            now = time.time()
            if now - last_detail >= 0.5:
                last_detail = now
                detail(f"Playing {title}: {i * 100 // total}%")
            if act == 0x200 or act in REC_MOUSE_DOWN_FLAGS or act in REC_MOUSE_UP_FLAGS:
                x, y = _s32(a), _s32(b)
                if pos != (x, y):
                    user32.SetCursorPos(x, y)
                    pos = (x, y)
                if act in REC_MOUSE_DOWN_FLAGS:
                    flag = REC_MOUSE_DOWN_FLAGS[act]
                    held_buttons.add(flag)
                    user32.mouse_event(flag, 0, 0, 0, 0)
                elif act in REC_MOUSE_UP_FLAGS:
                    flag = REC_MOUSE_UP_FLAGS[act]
                    held_buttons.discard(next((d for d, u in REC_UP_OF.items() if u == flag), 0))
                    user32.mouse_event(flag, 0, 0, 0, 0)
            else:
                vk = a & 0xFF
                scan = ((a >> 8) & 0xFF) or (user32.MapVirtualKeyW(vk, 0) & 0xFF)
                ext = 1 if (b & 0x8000) else 0          # KEYEVENTF_EXTENDEDKEY
                if act in REC_KEY_DOWN:
                    held_keys.add((scan, ext))
                    user32.keybd_event(0, scan, 0x0008 | ext, 0)            # KEYEVENTF_SCANCODE
                else:
                    held_keys.discard((scan, ext))
                    user32.keybd_event(0, scan, 0x0008 | 0x0002 | ext, 0)   # ... | KEYEVENTF_KEYUP
    finally:
        for scan, ext in list(held_keys):
            try:
                user32.keybd_event(0, scan, 0x0008 | 0x0002 | ext, 0)
            except Exception:  # noqa: BLE001
                pass
        for flag in list(held_buttons):
            try:
                user32.mouse_event(REC_UP_OF[flag], 0, 0, 0, 0)
            except Exception:  # noqa: BLE001
                pass
