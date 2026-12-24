import atexit
import base64
import difflib
import ctypes
import json
import math
import os
import hashlib
import queue
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import types
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
import zipfile
from tkinter import colorchooser, filedialog, messagebox, simpledialog, ttk
from tkinter import font as tkfont

import cv2
import mss
import numpy as np

IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"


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
VERSION = "v2.2.2"             # release version tag (shown in the footer)

# --- Update checker (footer > Updates) ---
UPDATE_REPO = "SOUL-q/ymir-macro"   # GitHub "owner/repo" (public) the releases are read from
UPDATE_CHECK_ON_START = True
UPDATE_TIMEOUT = 15

# --- Window logo / icons (kept in the image folder; skipped if missing) ---
LOGO_FILE = "ymir_logo_app.png"
ICON_FILE = "ymir.ico"
FILE_ICON_FILE = "ymir_file.ico"   # icon of the .ymir files in Explorer
PACK_ICON_FILE = "ymirpack_file.ico"   # icon of the .ymirpack files in Explorer

# --- Screen / image detection ---
MONITOR_INDEX = 1         # 1 = primary monitor, 2 = second monitor, ...
SCALES = [1.0]            # extra template sizes tried on top of the automatic resolution scaling
BASE_HEIGHT = 1080        # pictures are expected to be taken at this screen height (1080p)
FORCE_SCALE = None        # None = automatic (screen height / 1080)
SCALE_THRESHOLD_RELAX = 0.05   # on a non-1080p screen every match threshold is lowered by this much

# --- Saved data ---
STATS_FILE = "ymir_stats.json"   # saved in Documents\ymir
STATS_FOLDER = "ymir"
OLD_STATS_FOLDER = "Ymir Macro"
OVERRIDE_FOLDER = "asset_override"   # inside Documents\ymir: your own pictures live here
IMAGE_FOLDER = "image"               # logo / icons, next to this script

# --- Macro timings ---
DOUBLE_TAP_GAP = (0.06, 0.12)    # seconds between the two presses of a double-tap
DEFAULT_LOOP_DELAY = 0.0         # pause between two runs of a macro

# --- Default keys / hotkeys (changeable in Settings) ---
START_KEY = "f8"
PAUSE_KEY = "f6"
RECORD_KEY = "f7"   # opens the Record window; while recording, stops the recording

# --- Settings window ---
MINI_POS_OPTIONS = ("Left", "Middle", "Right")      # where the mini stats bar sits on the screen
DEFAULT_MINI_POS = "Middle"
MINI_POS_BADGES = {
    "Left":   ("L", "#3b82f6", "#ffffff"),
    "Middle": ("M", "#a855f7", "#ffffff"),
    "Right":  ("R", "#14b8a6", "#ffffff"),
}
STEP_NAMES = ["Running macro", "Between runs"]


def step_names():
    """The steps shown on the status card."""
    return _macro_steps or STEP_NAMES


_macro_steps = []     # names of the 'step' blocks of the running macro
STAT_NAMES = {"runs": "Runs", "errors": "Errors"}
stat_names = dict(STAT_NAMES)   # what the running macro calls the two counters
loot_store = {}       # config -> {name: [amount, picture file or "", kind]}, saved with the stats
config_names = {}     # config -> what its Rename blocks called Runs / Errors
run_config = ""       # the config of the macro that is running / ran last


def loot_of(config):
    return loot_store.setdefault(config, {})


def use_config_names(config):
    stat_names.update(STAT_NAMES)
    stat_names.update(config_names.get(config, {}))


def move_config_data(old, new=None):
    """A config was renamed (new) or deleted (None): its loot and counter names go with it."""
    for table in (loot_store, config_names):
        data = table.pop(old, None)
        if new and data is not None:
            table[new] = data


# The two kinds of loot (rename them here - the words are what you type in a script):
#   main  -> shown as a counter (picture, number, name) on the stats card
#   extra -> folded away under the stats card's "Details" button
LOOT_MAIN, LOOT_EXTRA = "main", "extra"
LOOT_KINDS = (LOOT_MAIN, LOOT_EXTRA)
LOOT_KIND_NOTES = {LOOT_MAIN: "a counter on the main window", LOOT_EXTRA: "folded under Details"}
_recording = False


def collect_steps(nodes):
    out = []
    for n in nodes:
        if n[0] == "step":
            out.append(n[1])
        for part in n[1:]:
            if n[0] == "together" and part is n[2]:
                for lane in part:
                    out += collect_steps(lane[1])
            elif isinstance(part, list):
                out += collect_steps(part)
    return list(dict.fromkeys(out))


# --- Themes (Settings > Themes). Every theme = 5 base colours (the rest is blended from
# them) + optional hand-picked overrides + style (font, corner radius, card outline).
DEFAULT_THEME = "Mono"
_BASE_STYLE = dict(FONT="Segoe UI", MONO="Consolas",
                   R_TILE=10,      # corner radius of the buttons / tiles
                   R_PILL=None,    # corner radius of the status pill (None = fully round)
                   R_SEG=3,        # corner radius of the step bar
                   R_SWITCH=10,    # roundness of the on/off switches (10 = fully round)
                   CARD_BW=1)      # card outline: 1 = thin line, 0 = borderless
ACCENT_CHOICES = ("#3b82f6", "#8b5cf6", "#f472b6", "#ef4444", "#f97316", "#eab308",
                  "#22c55e", "#06b6d4")
FONT_CHOICES = ("Segoe UI", "Bahnschrift", "Calibri", "Verdana", "Trebuchet MS", "Arial",
                "Helvetica Neue", "Consolas")
CORNER_STYLES = {      # "theme" (not listed) keeps the theme's own shapes
    "square": dict(R_TILE=2, R_PILL=2, R_SEG=0, R_SWITCH=2),
    "soft": dict(R_TILE=8, R_PILL=8, R_SEG=2, R_SWITCH=7),
    "round": dict(R_TILE=14, R_PILL=None, R_SEG=3, R_SWITCH=10),
}
ANIM_SPEEDS = {"fast": 0.6, "normal": 1.0, "relaxed": 1.6}
THEMES = {
    "Nord": dict(colors=("#242933", "#2e3440", "#eceff4", "#9aa5b8", "#88c0d0"), over={},
                 style=dict(R_TILE=8)),
    "Forest": dict(colors=("#0c120e", "#131c16", "#e8f0e6", "#8a9d8c", "#84cc16"), over={},
                   style=dict(R_TILE=12)),
    "Synthwave": dict(colors=("#120b1f", "#1c1230", "#f5eaff", "#9d86bd", "#ff4fd8"), over={},
                      style=dict(FONT="Bahnschrift", R_TILE=6)),
    "Slate": dict(colors=("#15181d", "#1e232a", "#e8ebef", "#929cab", "#5eead4"), over={},
                  style=dict(R_TILE=8, CARD_BW=0)),
    "Default": dict(
        colors=("#0b0e14", "#11151e", "#e6e9f2", "#7a8398", "#3b82f6"),   # bg, card, text, sub, accent
        over={
            "BORDER": "#1a2030", "LOGBG": "#0f121a", "FIELD": "#1a1e29", "FIELD_EDGE": "#2a3042",
            "FIELD_HOVER": "#212637", "FIELD_EDGE_HOVER": "#3a4156", "ACCENT_BG": "#16254a",
            "ACCENT_BG_HOVER": "#1d3266", "ACCENT_LINE": "#3b6fe0", "ACCENT_BADGE": "#3b5cb0",
            "ACCENT_TEXT": "#9db8ff", "ACCENT_SOFT": "#7aa7ff", "STEP_DONE": "#2f55b8",
            "STEP_PENDING": "#232a3b", "SCROLL": "#262c3d", "SCROLL_HOVER": "#323a52",
            "DIS_FILL": "#13161e", "DIS_EDGE": "#1b202c", "DIS_TEXT": "#4b5264",
            "DIS_BADGE": "#232837", "DIS_ICON": "#3c4254", "BADGE_HOVER": "#4a5270",
            "BADGE_FG": "#9aa3b8", "BADGE_FG_HOVER": "#b4bcd0", "LOG_TS": "#586073",
            "SWITCH_OFF": "#272e40",
            "PILLS": {"idle": ("Idle", "#1d2230", "#9aa3b8"),
                      "waiting": ("Waiting", "#2e2410", "#fbbf24"),
                      "running": ("Running", "#0f2a22", "#34d399"),
                      "retrying": ("Retrying", "#14243f", "#60a5fa"),
                      "paused": ("Paused", "#251d3f", "#a78bfa")},
        },
        style={}),
    "Violet": dict(
        colors=("#0e0b17", "#161225", "#ece8f8", "#8a82a8", "#8b5cf6"),
        over={}, style=dict(R_TILE=12)),
    "Rose": dict(
        colors=("#140c10", "#1f1319", "#f7e9ee", "#a88994", "#f472b6"),
        over={}, style=dict(R_TILE=16, CARD_BW=0)),
    "Ember": dict(
        colors=("#12100d", "#1b1814", "#f1ebe2", "#9a8f80", "#f97316"),
        over={}, style=dict(FONT="Bahnschrift", R_TILE=6, R_SEG=1, R_SWITCH=6)),
    "Terminal": dict(
        colors=("#050806", "#0a110c", "#c7f9d4", "#5f8f6f", "#22c55e"),
        over={"BORDER": lambda P: _mix(P["CARD"], P["ACCENT"], 0.35),
              "FIELD_EDGE": lambda P: _mix(P["CARD"], P["ACCENT"], 0.3)},
        style=dict(FONT="Consolas", R_TILE=2, R_PILL=2, R_SEG=0, R_SWITCH=2)),
    "Ocean": dict(
        colors=("#08111a", "#0d1a27", "#e3f1f7", "#7e97a8", "#06b6d4"),
        over={}, style=dict(R_TILE=8, CARD_BW=0)),
    "Crimson": dict(
        colors=("#110a0b", "#1a1012", "#f5e8e9", "#a38588", "#ef4444"),
        over={}, style=dict(R_TILE=8, R_SEG=2)),
    "Gold": dict(
        colors=("#110e08", "#1a150c", "#f6efdc", "#a39777", "#eab308"),
        over={"BORDER": lambda P: _mix(P["CARD"], "#ffffff", 0.8),          # white outlines
              "FIELD_EDGE": lambda P: _mix(P["CARD"], "#ffffff", 0.7),
              "FIELD_EDGE_HOVER": "#ffffff"},
        style=dict(R_TILE=10, R_SEG=3, CARD_BW=1)),
    "Midnight": dict(
        colors=("#070a1a", "#0d1229", "#e4e8fb", "#7f89b5", "#818cf8"),
        over={}, style=dict(R_TILE=14, CARD_BW=0, R_SEG=4)),
    "Mono": dict(
        colors=("#0a0a0a", "#141414", "#ededed", "#8a8a8a", "#d4d4d4"),
        over={}, style=dict(FONT="Bahnschrift", R_TILE=4, R_SEG=1, R_SWITCH=4)),
}


def _mix(a, b, t):
    """Blend colour a towards colour b by t (0..1). Colours are '#rrggbb'."""
    ca = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip(ca, cb))


_font_names = None


def _font_or(family, fallback="Segoe UI"):
    """The font if this PC has it, otherwise the fallback (so a theme never looks broken)."""
    global _font_names
    if _font_names is None:
        try:
            from tkinter import font as tkfont
            _font_names = {f.lower() for f in tkfont.families()}
        except Exception:
            _font_names = set()
    return family if (not _font_names or family.lower() in _font_names) else fallback


_palette_cache = {}


def build_palette(name):
    """All colours + style values of one theme, as a dict (keys become App.<KEY>). Built once per
    theme, then reused (the theme cards ask for every theme each time the UI tab is built)."""
    custom = settings.get("accent", "")
    font, corners = settings.get("font", ""), settings.get("corners", "theme")
    cache_key = (name, custom, font, corners)
    hit = _palette_cache.get(cache_key)
    if hit is not None:
        return hit
    spec = THEMES.get(name) or THEMES[DEFAULT_THEME]
    bg, card, text, sub, accent = spec["colors"]
    accent = custom or accent
    m = _mix
    field = m(card, text, 0.05)
    acc_bg = m(card, accent, 0.22)
    soft = m(accent, "#ffffff", 0.3)
    P = {
        "BG": bg, "CARD": card, "TEXT": text, "SUB": sub, "ACCENT": accent,
        "BORDER": m(card, text, 0.07), "LOGBG": m(bg, card, 0.65),
        "FIELD": field, "FIELD_EDGE": m(card, text, 0.12), "FIELD_HOVER": m(card, text, 0.09),
        "FIELD_EDGE_HOVER": m(card, text, 0.18),
        "ACCENT_BG": acc_bg, "ACCENT_BG_HOVER": m(card, accent, 0.32),
        "ACCENT_LINE": m(accent, "#000000", 0.1), "ACCENT_BADGE": m(card, accent, 0.65),
        "ACCENT_TEXT": m(accent, "#ffffff", 0.45), "ACCENT_SOFT": soft,
        "STEP_DONE": m(card, accent, 0.75), "STEP_PENDING": m(card, text, 0.09),
        "SCROLL": m(card, text, 0.12), "SCROLL_HOVER": m(card, text, 0.2),
        "DIS_FILL": m(card, bg, 0.3), "DIS_EDGE": m(card, text, 0.08),
        "DIS_TEXT": m(card, text, 0.28), "DIS_BADGE": m(card, text, 0.1),
        "DIS_ICON": m(card, text, 0.22), "BADGE_HOVER": m(card, text, 0.25),
        "BADGE_FG": m(card, text, 0.63), "BADGE_FG_HOVER": m(card, text, 0.76),
        "LOG_TS": m(card, text, 0.35), "SWITCH_OFF": m(card, text, 0.12), "KNOB": "#ffffff",
        "PILLS": {"idle": ("Idle", field, m(card, text, 0.63)),
                  "waiting": ("Waiting", m(card, "#fbbf24", 0.16), "#fbbf24"),
                  "running": ("Running", m(card, "#34d399", 0.16), "#34d399"),
                  "retrying": ("Retrying", acc_bg, soft),
                  "paused": ("Paused", m(card, "#a78bfa", 0.16), "#a78bfa")},
    }
    for key, value in spec["over"].items():
        if custom and (key.startswith("ACCENT") or key == "STEP_DONE"):
            continue                        # these follow the chosen accent instead
        P[key] = value(P) if callable(value) else value
    P.update(_BASE_STYLE)
    P.update(spec["style"])
    P.update(CORNER_STYLES.get(corners, {}))
    P["FONT"] = _font_or(font or P["FONT"])
    P["MONO"] = _font_or(P["MONO"], "Courier New")
    _palette_cache[cache_key] = P
    return P

MAX_GRAPH_HOURS = 24             # the stats graph interval can be 1 .. this many hours
WEBHOOK_TIMEOUT = 15             # seconds before a Discord request is given up
# -------------------------------------------------------------------------

if IS_WIN:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass

pydirectinput.PAUSE = 0.0
pydirectinput.FAILSAFE = True


UI_SCALE = 1.0    # GUI size compared to 1080p (worked out once, when the macro starts)


def S(v):
    """A size designed for 1080p, in pixels on this screen."""
    return round(v * UI_SCALE)


def unS(v):
    return v / UI_SCALE


def icon_scale(widget):
    dpi = widget.winfo_fpixels("1i") / 96
    return max(1.0, dpi) if UI_SCALE == 1.0 else dpi


def apply_ui_scale(root):
    """Fonts are in points, so one Tk setting resizes all of them. 1080p is left untouched."""
    if UI_SCALE != 1.0:
        root.tk.call("tk", "scaling", UI_SCALE * 96 / 72)


class ScaledCanvas(tk.Canvas):
    """A canvas that is drawn in 1080p pixels and shown at UI_SCALE."""

    def __init__(self, parent, **kw):
        super().__init__(parent, **self._size(kw))

    def _size(self, kw):
        for key in ("width", "height"):
            if key in kw:
                kw[key] = S(float(kw[key]))
        if isinstance(kw.get("scrollregion"), (tuple, list)):
            kw["scrollregion"] = tuple(S(v) for v in kw["scrollregion"])
        return kw

    def configure(self, cnf=None, **kw):
        if isinstance(cnf, str):
            return super().configure(cnf)
        return super().configure(**self._size({**(cnf or {}), **kw}))

    config = configure

    def _points(self, args):
        flat = []
        for a in args:
            flat += self._points(a) if isinstance(a, (tuple, list)) else [a * UI_SCALE]
        return flat

    def _create(self, kind, args, kw):
        if args and isinstance(args[-1], dict):
            args, kw = args[:-1], {**args[-1], **kw}
        if "width" in kw:
            kw["width"] = kw["width"] * UI_SCALE
        if "height" in kw:
            kw["height"] = kw["height"] * UI_SCALE
        return super()._create(kind, self._points(args), kw)

    def coords(self, item, *args):
        if args:
            return super().coords(item, *self._points(args))
        return [unS(v) for v in super().coords(item)]

    def itemconfigure(self, item, cnf=None, **kw):
        for key in ("width", "height"):
            if key in kw:
                kw[key] = kw[key] * UI_SCALE
        return super().itemconfigure(item, cnf, **kw)

    itemconfig = itemconfigure

    def move(self, item, dx, dy):
        super().move(item, dx * UI_SCALE, dy * UI_SCALE)

    def bbox(self, *items):
        box = super().bbox(*items)
        return box and tuple(unS(v) for v in box)

    def winfo_width(self):
        return round(unS(super().winfo_width()))

    def winfo_height(self):
        return round(unS(super().winfo_height()))

    def bind(self, sequence=None, func=None, add=None):
        if not callable(func):
            return super().bind(sequence, func, add)

        def scaled(e):
            for name in ("x", "y", "width", "height"):
                v = getattr(e, name, None)
                if isinstance(v, int):
                    setattr(e, name, round(unS(v)))
            return func(e)

        return super().bind(sequence, scaled, add)


def app_dir():
    """Folder of the .exe (when compiled) or of this script. Templates, stats and
    debug screenshots live here, so they survive between runs."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


CHANGELOG_FILE = "change.md"     # shown by footer > Changelog; add it to the build: --add-data "change.md;."


def changelog_text():
    """The text of change.md: bundled inside the .exe (PyInstaller --add-data), or next to the script."""
    for base in (getattr(sys, "_MEIPASS", None), app_dir()):
        if not base:
            continue
        path = os.path.join(base, CHANGELOG_FILE)
        try:
            with open(path, "r", encoding="utf-8") as f:
                return f.read()
        except OSError:
            continue
    return f"# Changelog\n\n{CHANGELOG_FILE} was not found next to the macro."


CREDITS_FILE = "credit.md"       # Settings > Credits; add it to the build: --add-data "credit.md;."
CREDITS_FALLBACK = """# Credits

## ymir by SOUL
- Main UI and design
- Base macro and custom macros
https://github.com/SOUL-q/ymir-macro
https://www.youtube.com/@SOULisCOOL1

## Helping with the Fisch macro
- .7ith. (oreo) for the main idea
- FreakyJuice for providing their account

## DeepFish by Yato
Parts of ymir's Fisch mode are adapted from DeepFish BETA, Copyright (c) 2026 Yato:
- Auto setup at start (graphics, zoom, camera)
- Rod modes for Dreambreaker, Requiem and Darkheart
- Reel control ideas
- The live reel bar in the overlay
https://github.com/yatonomacro/DeepFish
https://www.youtube.com/@yatoark

## IRUS by AsphaltCake
DeepFish's Precision / Lines control method, which ymir's reel control draws ideas from, is adapted from IRUS IDIOTPROOF and IRUS COMET by AsphaltCake.
https://www.youtube.com/@AsphaltCake
"""


def credits_text():
    """credit.md: next to the macro, or bundled in the .exe. The built-in copy is used without it,
    so the credits are never missing."""
    for base in (app_dir(), getattr(sys, "_MEIPASS", None)):
        if not base:
            continue
        try:
            with open(os.path.join(base, CREDITS_FILE), "r", encoding="utf-8-sig") as f:
                return f.read()
        except (OSError, UnicodeDecodeError):
            continue
    return CREDITS_FALLBACK


def asset_path(filename):
    """Images are loaded from the "image" folder. One next to the .exe / script wins
    (so you can swap an image without recompiling); otherwise the copy bundled
    inside the .exe is used."""
    local = os.path.join(app_dir(), IMAGE_FOLDER, filename)
    if os.path.exists(local):
        return local
    return os.path.join(getattr(sys, "_MEIPASS", app_dir()), IMAGE_FOLDER, filename)


GUIDE_FOLDER = "guides"     # the Guide window reads <name>.md (or build_<name>.md) from here
GUIDE_NAMES = {"Macros": "macros", "Discord": "webhook",
               "Script help": "syntax_script", "Block help": "syntax_blocks"}      # family -> the <name> part of the md file names


def guide_path(filename):
    """guides/<filename>: one next to the .exe / script wins, else the copy bundled in the .exe."""
    local = os.path.join(app_dir(), GUIDE_FOLDER, filename)
    if os.path.exists(local):
        return local
    return os.path.join(getattr(sys, "_MEIPASS", app_dir()), GUIDE_FOLDER, filename)


# ----- pictures from the web inside a guide: ![text](https://...) -----
# They are downloaded once into Documents\\ymir\\guide_cache (so they also show offline afterwards).
GUIDE_CACHE_FOLDER = "guide_cache"
GUIDE_WEB_TIMEOUT = 10.0
GUIDE_WEB_MAX_BYTES = 12 * 1024 * 1024
_guide_web = {"loading": set(), "failed": set(), "version": 0}     # shared by every Guide window
_guide_web_lock = threading.Lock()


def is_web_url(text):
    return re.match(r"https?://", text.strip(), re.IGNORECASE) is not None


def guide_cache_file(url):
    """Where the downloaded copy of a web picture lives (None if the folder can't be made)."""
    path = os.path.join(data_dir(), GUIDE_CACHE_FOLDER)
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        return None
    return os.path.join(path, hashlib.sha1(url.encode("utf-8")).hexdigest()[:24] + ".img")


def guide_web_download(url):
    """Thread: download one web picture into the cache. Marks it failed if it can't be read as a picture."""
    ok = False
    try:
        dest = guide_cache_file(url)
        if dest is not None:
            req = urllib.request.Request(url, headers={
                "User-Agent": "Mozilla/5.0 (compatible; ymir-macro guide)", "Accept": "image/*,*/*;q=0.5"})
            with urllib.request.urlopen(req, timeout=GUIDE_WEB_TIMEOUT) as r:
                data = r.read(GUIDE_WEB_MAX_BYTES + 1)
            if 0 < len(data) <= GUIDE_WEB_MAX_BYTES and \
                    cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_UNCHANGED) is not None:
                tmp = dest + ".part"
                with open(tmp, "wb") as fh:
                    fh.write(data)
                os.replace(tmp, dest)
                ok = True
    except Exception:  # noqa: BLE001 - offline, 404, not a picture ... all just "failed"
        ok = False
    with _guide_web_lock:
        _guide_web["loading"].discard(url)
        if not ok:
            _guide_web["failed"].add(url)
        _guide_web["version"] += 1


def guide_web_start(url):
    with _guide_web_lock:
        if url in _guide_web["loading"] or url in _guide_web["failed"]:
            return
        _guide_web["loading"].add(url)
    threading.Thread(target=guide_web_download, args=(url,), daemon=True).start()


def documents_dir():
    """The user's real Documents folder (follows OneDrive redirection on Windows)."""
    if sys.platform == "win32":
        try:
            buf = ctypes.create_unicode_buffer(260)
            # CSIDL_PERSONAL = 5 (My Documents), SHGFP_TYPE_CURRENT = 0
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:
                return buf.value
        except Exception:  # noqa: BLE001
            pass
    return os.path.join(os.path.expanduser("~"), "Documents")


def data_dir():
    """Documents\\ymir - created if it doesn't exist yet. The json lives here."""
    path = os.path.join(documents_dir(), STATS_FOLDER)
    old = os.path.join(documents_dir(), OLD_STATS_FOLDER)
    try:
        if os.path.isdir(old) and not os.path.exists(path):
            tmp = path + ".migrating"          # a half copy is never taken for the real folder
            shutil.copytree(old, tmp, dirs_exist_ok=True)
            os.replace(tmp, path)
        os.makedirs(path, exist_ok=True)
    except OSError:
        if os.path.isdir(old):
            return old
        return app_dir()   # can't create it: fall back to next to the script
    return path

def override_dir():
    """Documents\\ymir\\asset_override - the user's own pictures (not created here)."""
    return os.path.join(data_dir(), OVERRIDE_FOLDER)


def ensure_override_dir():
    """Create the asset_override folder if it doesn't exist yet and return its path."""
    path = override_dir()
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        pass
    return path


def override_path(filename):
    """The user's own copy of an image (asset_override/<filename>) or None if they didn't add one.
    `filename` is relative to the image folder, e.g. "retry_text.png" or
    "low quality fix/retry_text.png"."""
    path = os.path.join(override_dir(), filename)
    return path if os.path.isfile(path) else None


def open_override_folder():
    """Open the asset_override folder in the file explorer."""
    try:
        folder = ensure_override_dir()
        if IS_WIN:
            os.startfile(folder)
        else:
            subprocess.Popen(["open" if IS_MAC else "xdg-open", folder])
    except Exception:  # noqa: BLE001
        pass


# ------------------------------ settings --------------------------------
# bind id -> (label shown in the Settings window, default key)
HOTKEY_BINDS = {
    "start": ("Start / stop (toggle)", START_KEY),
    "pause": ("Pause / resume", PAUSE_KEY),
    "record": ("Record", RECORD_KEY),
}
BIND_LABELS = {k: v[0] for k, v in HOTKEY_BINDS.items()}
DEFAULT_KEYBINDS = {k: v[1] for k, v in HOTKEY_BINDS.items()}
DEFAULT_WEBHOOK = {
    "enabled": True,        # False = send nothing and ignore bot !commands (details are kept)
    "url": "",              # empty = Discord is off
    "mention": False,       # ping the user in error messages
    "user_id": "",          # the Discord user ID that gets pinged
    "hourly_graph": False,  # send a stats graph every graph_hours hours
    "graph_hours": 1,       # that interval, in hours
    "graph_on_clock": False,  # True = send on the clock (14:00, 15:00) instead of counting from the start
    "notify_run": True,     # post a message after every finished run of the macro
    "notify_error": True,   # message when the macro hits an error
    "use_bot": False,       # True = send with a Discord bot (and obey its !commands) instead of the webhook
    "bot_token": "",        # the bot's token
    "channel_id": "",       # the channel the bot posts in and listens to
    "graph_channel_id": "", # optional, bot only: stats graphs go to this channel instead
}
LOOP_MODES = ("forever", "times", "once")
DEFAULT_LOOP = {"mode": "forever", "times": 1, "delay": DEFAULT_LOOP_DELAY}
MAX_LOOP_TIMES = 100000
MAX_LOOP_DELAY = 3600.0

# the live settings (saved in STATS_FILE under "settings")
settings = {
    "keybinds": dict(DEFAULT_KEYBINDS),
    "webhook": dict(DEFAULT_WEBHOOK),
    "family": "",           # the macro that is picked: "custom:<file name>" ("" = none yet)
    "loop": dict(DEFAULT_LOOP),   # how often the picked macro runs: forever / N times / once
    "theme": DEFAULT_THEME,
    "always_on_top": False, # footer switch "Always on top" (kept between runs)
    "compact_ui": True,     # while the macro runs, hide the main window and show the small stats bar
    "accent": "",           # Settings > UI > Customize: "" = the theme's own colour
    "font": "",             # "" = the theme's own font
    "corners": "theme",     # theme / square / soft / round
    "anim_speed": "normal", # fast / normal / relaxed
    "mini_pos": DEFAULT_MINI_POS,   # Settings > UI: Left / Middle / Right edge of the screen
    "animations": True,     # Settings > UI > "GUI animations"
    "less_windows": True,   # Settings > UI > "Less windows": a window opened from Settings replaces it
    "rec_countdown": True,  # Record window > Countdown: wait 5 s (with an on-screen countdown) before recording
    "show_conf": False,     # Fix image detection: show the Confidence sliders
    "debug": False,         # Settings > Macros > Show overlay: outline every picture the macro finds, with its score
    "capture_fps": 0,       # Settings > Macros > Overlay: reel screenshots per second (0 = no limit)
    "image_conf": {},       # {picture file name: confidence} (only the sliders that were moved)
    "monitor": 1,           # Settings > Keybinds > Monitor: 1 = first monitor, 2 = second, ...
    "window": None,         # {"x", "y", "w", "h"} of the main window (None = never moved/resized)
    "windows": {},          # {window name: {"x", "y", "w", "h"}} - where every other window was left
}


def apply_settings():
    """Copy the saved keybinds into the key variables the macro uses."""
    global START_KEY, PAUSE_KEY, RECORD_KEY, MONITOR_INDEX
    kb = settings["keybinds"]
    START_KEY, PAUSE_KEY, RECORD_KEY = kb["start"], kb["pause"], kb["record"]
    MONITOR_INDEX = max(1, int(settings["monitor"]))


def loop_summary():
    """The repeat settings in a few words (the Settings card and the log)."""
    lp = settings["loop"]
    d = lp["delay"]
    gap = f", {d:g}s pause between runs" if d else ""
    if lp["mode"] == "once" or (lp["mode"] == "times" and lp["times"] <= 1):
        return "runs one time"
    if lp["mode"] == "times":
        return f"runs {lp['times']} times{gap}"
    return f"repeats until you press Stop{gap}"


def load_settings(saved):
    """Merge the "settings" part of the json into the defaults (bad values are ignored)."""
    if not isinstance(saved, dict):
        return
    if isinstance(saved.get("ui_scale"), (int, float)):
        settings["ui_scale"] = saved["ui_scale"]
    kb = saved.get("keybinds")
    if isinstance(kb, dict):
        merged = dict(DEFAULT_KEYBINDS)
        if "record" not in kb and isinstance(kb.get("stop"), str):
            kb = dict(kb, record=kb["stop"])            # the old "Stop" key becomes the Record key
        for bind_id in merged:
            value = kb.get(bind_id)
            if isinstance(value, str) and value.strip():
                merged[bind_id] = value.strip().lower()
        if len(set(merged.values())) == len(merged):   # a hand-edited file with clashes -> defaults
            settings["keybinds"] = merged
    wh = saved.get("webhook")
    if isinstance(wh, dict):
        for key, default in DEFAULT_WEBHOOK.items():
            value = wh.get(key, default)
            settings["webhook"][key] = value if isinstance(value, type(default)) else default
        hours = settings["webhook"]["graph_hours"]
        settings["webhook"]["graph_hours"] = min(MAX_GRAPH_HOURS, max(1, hours))
    if family_valid(saved.get("family")):
        settings["family"] = saved["family"]
    lp = saved.get("loop")
    if isinstance(lp, dict):
        if lp.get("mode") in LOOP_MODES:
            settings["loop"]["mode"] = lp["mode"]
        t = lp.get("times")
        if isinstance(t, int) and not isinstance(t, bool):
            settings["loop"]["times"] = min(MAX_LOOP_TIMES, max(1, t))
        d = lp.get("delay")
        if isinstance(d, (int, float)) and not isinstance(d, bool):
            settings["loop"]["delay"] = float(min(MAX_LOOP_DELAY, max(0.0, d)))
    if saved.get("theme") in THEMES:
        settings["theme"] = saved["theme"]
    if isinstance(saved.get("always_on_top"), bool):
        settings["always_on_top"] = saved["always_on_top"]
    accent = saved.get("accent")
    if isinstance(accent, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", accent):
        settings["accent"] = accent
    if saved.get("font") in FONT_CHOICES:
        settings["font"] = saved["font"]
    if saved.get("corners") in CORNER_STYLES:
        settings["corners"] = saved["corners"]
    if saved.get("anim_speed") in ANIM_SPEEDS:
        settings["anim_speed"] = saved["anim_speed"]
    if saved.get("mini_pos") in MINI_POS_OPTIONS:
        settings["mini_pos"] = saved["mini_pos"]
    if isinstance(saved.get("compact_ui"), bool):
        settings["compact_ui"] = saved["compact_ui"]
    if isinstance(saved.get("show_conf"), bool):
        settings["show_conf"] = saved["show_conf"]
    if isinstance(saved.get("debug"), bool):
        settings["debug"] = saved["debug"]
    if saved.get("capture_fps") in (0, 30, 60, 120):
        settings["capture_fps"] = int(saved["capture_fps"])
    ic = saved.get("image_conf")
    if isinstance(ic, dict):
        settings["image_conf"] = {str(k): round(float(min(IMAGE_CONF_MAX, max(IMAGE_CONF_MIN, v))), 2)
                                  for k, v in ic.items()
                                  if isinstance(v, (int, float)) and not isinstance(v, bool)}
    if isinstance(saved.get("animations"), bool):
        settings["animations"] = saved["animations"]
    if isinstance(saved.get("less_windows"), bool):
        settings["less_windows"] = saved["less_windows"]
    if isinstance(saved.get("rec_countdown"), bool):
        settings["rec_countdown"] = saved["rec_countdown"]
    if isinstance(saved.get("fisch"), dict):
        settings["fisch"] = saved["fisch"]
    wins = saved.get("windows")
    if isinstance(wins, dict):
        for name, geo in wins.items():
            if isinstance(name, str) and isinstance(geo, dict):
                ok = {k: v for k, v in geo.items() if k in ("x", "y", "w", "h")
                      and isinstance(v, int) and not isinstance(v, bool)}
                if ok:
                    settings["windows"][name] = ok
    mon = saved.get("monitor")
    if isinstance(mon, int) and not isinstance(mon, bool) and 1 <= mon <= 16:
        settings["monitor"] = mon
    win = saved.get("window")
    if (isinstance(win, dict) and all(
            isinstance(win.get(k), int) and not isinstance(win.get(k), bool)
            for k in ("x", "y", "w", "h"))):
        settings["window"] = {k: win[k] for k in ("x", "y", "w", "h")}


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
    idx = MONITOR_INDEX if 1 <= MONITOR_INDEX < len(monitors) else 1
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
    for key, fn in ((PAUSE_KEY, toggle_pause), (RECORD_KEY, hotkey_record),
                    (START_KEY, hotkey_start)):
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


# --------------------------- custom macros (.ymir) -------------------------
# Settings > Macros > "+" : your own macro, written as a pseudo-script or recorded. Every macro is
# ONE plain text file in Documents\ymir\Custom-Macros, so sharing it = sending the file
# (drop a received .ymir into that folder and it shows up in the dropdown).
CUSTOM_FOLDER = "Custom-Macros"
REC_FOLDER = "Recordings"          # Documents\\ymir\\Recordings: the suggested place for TinyTask-style .rec files
REC_COUNTDOWN_SECONDS = 5          # Record window > Countdown
MACRO_EXT = ".ymir"
REC_EXT = ".rec"                   # TinyTask-style recordings can be played too
REC_PREFIX = "rec:"                # settings["family"] of a recording = "rec:<file name>"
CUSTOM_PREFIX = "custom:"          # settings["family"] of a custom macro = "custom:<file name>"
CUSTOM_BADGE_COLORS = (("#14b8a6", "#04201d"), ("#a855f7", "#ffffff"), ("#f97316", "#1c0a00"),
                       ("#ec4899", "#ffffff"), ("#22c55e", "#052e12"), ("#0ea5e9", "#021824"))
BUILTIN_FOLDER = "built in"        # macros shipped with the app; build with --add-data "built in;built in"
BUILTIN_MARK = "|"                 # "custom:|<file name>" = built in (Windows file names can't hold "|")
MACRO_HEADER_RE = re.compile(r"^(name|author|description|version|type|tag)\s*:\s*(.*)$", re.I)
# "type: ..." is the run mode of the macro:
#   forever  - the macro starts again as soon as it is finished, until you press Stop (default)
#   once     - the macro runs one time and then stops
MACRO_TYPES = {
    "forever": "repeats until you press Stop (default)",
    "once": "runs one time, then stops",
}
MACRO_TYPE_ALIASES = {"loop": "forever", "repeat": "forever", "infinite": "forever", "endless": "forever",
                      "mission": "forever", "missions": "forever", "raid": "forever", "raids": "forever",
                      "single": "once", "one": "once", "one-shot": "once", "oneshot": "once", "1": "once"}
# functions a macro can call (with or without the brackets):  stop()
MACRO_FUNCS = ("stop", "addrun", "adderror", "resettime")
MACRO_CALL_RE = re.compile(r"^([A-Za-z_]+)\s*\(\s*\)$")
DEFAULT_MACRO_TYPE = "forever"             # a macro without a type: line repeats
MACRO_MAX_SECONDS = 3600.0
SPAMCLICK_MIN_GAP = 0.005          # spamclick: shortest delay between two clicks (= 200 clicks per second)
MACRO_MAX_DEPTH = 6                 # repeat / if inside repeat / if inside ...
MACRO_MAX_LANES = 6                 # 'together' blocks: how many things can run at once
MACRO_IMG_EXTS = (".png", ".jpg", ".jpeg", ".bmp")   # pictures a macro can look for (find / imgclick)
MACRO_INDENT = "    "                # one level of indentation (optional in a script, ignored when running)
IMAGE_CONF_MIN, IMAGE_CONF_MAX = 0.30, 0.99   # Fix image detection > Confidence sliders
CUSTOM_IMG_THRESHOLD = 0.85         # how well a macro picture has to match to count as seen
_custom_held = set()                # keys a macro has pressed with "down" and not released yet
_mouse_held = set()                 # mouse buttons held with "mousedown"


def custom_dir():
    """Documents\\ymir\\Custom-Macros - created if it doesn't exist yet."""
    path = os.path.join(data_dir(), CUSTOM_FOLDER)
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        pass
    return path


FILE_PROGID = "Ymir.Macro"      # the Windows file type .ymir is attached to
PACK_PROGID = "Ymir.Pack"       # ... and .ymirpack


def register_ymir_file_type():
    """Windows: give every .ymir file its own icon in Explorer (the lambda, FILE_ICON_FILE) and every
    .ymirpack the lambda with a parcel on it (PACK_ICON_FILE). Written under HKEY_CURRENT_USER, so no
    admin rights are needed, and only when something is different, so a normal start touches
    nothing. The icons are copied into Documents\\ymir first: a one-file .exe unpacks itself into a
    temp folder that is deleted again, and the registry has to point at a file that stays.
    Double-clicking a file is not changed (no open command is set).
    Never raises - a missing icon or a locked registry just means the files keep the plain icon."""
    if not IS_WIN:
        return
    try:
        import filecmp
        import winreg
        changed = False

        def stage(name):
            src = asset_path(name)
            if not os.path.isfile(src):
                return None
            dest = os.path.join(data_dir(), name)
            try:
                if not os.path.isfile(dest) or not filecmp.cmp(src, dest, shallow=False):
                    shutil.copyfile(src, dest)
            except OSError:
                dest = src                      # can't copy it: point at the bundled one
            return dest

        def put(path, name, value):
            nonlocal changed
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, path, 0,
                                    winreg.KEY_READ | winreg.KEY_WRITE) as key:
                try:
                    if winreg.QueryValueEx(key, name)[0] == value:
                        return
                except OSError:
                    pass
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
                changed = True

        classes = "Software\\Classes\\"
        icon = stage(FILE_ICON_FILE)
        if icon:
            put(classes + MACRO_EXT, "", FILE_PROGID)
            put(classes + MACRO_EXT, "Content Type", "text/plain")      # a .ymir is plain text
            put(classes + MACRO_EXT, "PerceivedType", "text")
            put(classes + FILE_PROGID, "", "Ymir macro")                # the "Type" column in Explorer
            put(classes + FILE_PROGID + "\\DefaultIcon", "", icon + ",0")
        icon = stage(PACK_ICON_FILE)
        if icon:
            put(classes + PACK_EXT, "", PACK_PROGID)
            put(classes + PACK_PROGID, "", "Ymir macro pack")
            put(classes + PACK_PROGID + "\\DefaultIcon", "", icon + ",0")
        if changed:                             # tell Explorer, so the icon shows without a restart
            ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)   # SHCNE_ASSOCCHANGED
    except Exception:  # noqa: BLE001
        pass


def is_custom(key):
    return isinstance(key, str) and key.startswith(CUSTOM_PREFIX)


def is_builtin(key):
    """A macro shipped with the app (the "built in" folder). Editing it saves a copy."""
    return is_custom(key) and key.startswith(CUSTOM_PREFIX + BUILTIN_MARK)


def builtin_dir():
    """The "built in" folder next to the .exe / script, else the copy bundled in the .exe."""
    local = os.path.join(app_dir(), BUILTIN_FOLDER)
    if os.path.isdir(local):
        return local
    return os.path.join(getattr(sys, "_MEIPASS", app_dir()), BUILTIN_FOLDER)


def custom_filename(key):
    if is_builtin(key):
        return key[len(CUSTOM_PREFIX + BUILTIN_MARK):]
    return key[len(CUSTOM_PREFIX):] if is_custom(key) else str(key)


def custom_path(key):
    """Full path of a macro; basename() so a hand-edited setting can never leave the folder."""
    folder = builtin_dir() if is_builtin(key) else custom_dir()
    return os.path.join(folder, os.path.basename(custom_filename(key)))


def is_rec(key):
    return isinstance(key, str) and key.startswith(REC_PREFIX)


def rec_filename(key):
    return key[len(REC_PREFIX):] if is_rec(key) else str(key)


def rec_dir():
    """Documents\\ymir\\Recordings - created if it doesn't exist yet."""
    path = os.path.join(data_dir(), REC_FOLDER)
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        pass
    return path


def safe_rec_name(text):
    """What the person typed -> a file name without extension ('' when nothing usable is left)."""
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "", text or "").strip().strip(".").strip()
    if name.lower().endswith(REC_EXT):
        name = name[:-len(REC_EXT)].strip()
    return name[:80]


def rec_folders():
    """Where .rec files are looked for: Recordings first, then Custom-Macros."""
    return [rec_dir(), custom_dir()]


def rec_path(key):
    """Full path of a recording; basename() so a hand-edited setting can never leave the folders."""
    name = os.path.basename(rec_filename(key))
    packed = pack_file("rec", name)
    if packed:
        return packed
    for folder in rec_folders():
        path = os.path.join(folder, name)
        if os.path.isfile(path):
            return path
    return os.path.join(rec_dir(), name)


def family_valid(key):
    """A macro (.ymir) or a recording (.rec) whose file is still there."""
    if is_rec(key):
        return os.path.isfile(rec_path(key))
    return is_custom(key) and os.path.isfile(custom_path(key))


def safe_macro_filename(name):
    base = re.sub(r"[^\w\- ]+", "", name, flags=re.UNICODE).strip().replace(" ", "_")[:60]
    return (base or "macro") + MACRO_EXT


def custom_badge(name):
    letter = next((ch for ch in name if ch.isalnum()), "?").upper()
    if settings.get("theme") == "Mono":         # the monochrome theme keeps every badge grey
        return (letter, "#3a3a3a", "#ededed")
    bg, fg = CUSTOM_BADGE_COLORS[sum(name.encode("utf-8")) % len(CUSTOM_BADGE_COLORS)]
    return (letter, bg, fg)


# --------------------------- macro packs (.ymirpack) -------------------------
# A macro can have a folder of its own next to it (Custom-Macros\<name>\ beside <name>.ymir):
#   guide.md, pics\ (guide pictures), images\ (pictures it looks for, 1080p), rec\ (recordings).
# Share zips the script and everything it uses into one .ymirpack; adding that file unpacks it.
PACK_EXT = ".ymirpack"
PACK_MAX_BYTES = 50 * 1024 * 1024
PACK_OK = re.compile(r"manifest\.json|macro\.ymir|guide\.md|images/[\w\-.]+\.(png|jpe?g|bmp)"
                     r"|pics/[^/\\:]+\.(png|jpe?g|bmp|webp)|rec/[^/\\:]+\.rec", re.I)
PACK_GUIDE_PIC = re.compile(r'!\[[^\]]*\]\(\s*([^)\s]+)(?:\s+"[^"]*")?\s*\)')
GUIDE_PIC_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".webp")    # pictures a macro's guide can show
# a ``` block (group 1, up to its closing fence) or an <!-- HTML comment -->
GUIDE_SKIP = re.compile(r"(^[ \t]*```.*?(?:^[ \t]*```[^\n]*$|\Z))|<!--.*?-->", re.M | re.S)
_pack = {"run": None, "ui": None}      # folder of the running macro / of the one open in the editor


def pack_dir(key):
    return os.path.splitext(custom_path(key))[0]


def guide_template(name):
    return (f"# {name or 'My macro'}\n\nWhat it does and how to set it up.\n\n"
            "## Setup\n\n1. First step\n2. Second step\n")


def strip_guide_comments(md):
    """The guide without <!-- comments --> (those inside ``` blocks stay)."""
    return GUIDE_SKIP.sub(lambda m: m.group(1) or "", md)


def guide_picture_refs(md):
    """The pictures a guide really shows: not the ones in comments, ``` blocks or `code`."""
    md = re.sub(r"`[^`\n]*`", "", GUIDE_SKIP.sub("", md))
    return PACK_GUIDE_PIC.findall(md)


def current_pack():
    """The folder to look in first. The macro thread and the windows each have their own, so
    editing one macro never changes the pictures of the one that is running."""
    if threading.current_thread() is not threading.main_thread():
        return _pack["run"]
    if _pack["ui"] is not None:
        return _pack["ui"] or None
    key = settings.get("family")
    return pack_dir(key) if is_custom(key) else None


def pack_file(sub, name):
    folder = current_pack()
    path = os.path.join(folder, sub, name) if folder else None
    return path if path and os.path.isfile(path) else None


def picture_path(name):
    """The user's own picture, else the macro's, else the built-in one (None if there is none)."""
    built_in = asset_path(name)
    return (override_path(name) or pack_file("images", name)
            or (built_in if os.path.isfile(built_in) else None))


def move_pack(old_path, new_path):
    """A macro file was renamed: its folder goes with it."""
    old, new = os.path.splitext(old_path)[0], os.path.splitext(new_path)[0]
    if old == new or not os.path.isdir(old):
        return
    if os.path.isdir(new) and not os.path.samefile(old, new):
        shutil.rmtree(new)          # the macro of that name was just replaced
    os.rename(old, new)


def export_pack(key, dest):
    """Write the macro and everything it uses to `dest`. Raises RuntimeError / OSError."""
    with open(custom_path(key), "r", encoding="utf-8-sig") as fh:
        text = fh.read()
    folder = pack_dir(key)
    before, _pack["ui"] = _pack["ui"], folder
    try:
        _meta, program, errors = parse_macro(text)
        if errors:
            raise RuntimeError(f"fix line {errors[0][0]} first: {errors[0][1]}")
        scale = _screen_scale()
        files = {}                  # name in the zip -> bytes, or a path to copy
        conf = {}
        for name in macro_node_images(program):
            if name in settings.get("image_conf", {}):
                conf[name] = settings["image_conf"][name]
            mine, packed = override_path(name), pack_file("images", name)
            if mine:                # taken on this screen: stored at 1080p size
                img = _read_image(mine)
                if img is None:
                    raise RuntimeError(f"picture {name} could not be read")
                if abs(scale - 1.0) > 0.01:
                    img = cv2.resize(img, None, fx=1 / scale, fy=1 / scale,
                                     interpolation=cv2.INTER_AREA if scale > 1 else cv2.INTER_CUBIC)
                files[f"images/{name}"] = cv2.imencode(os.path.splitext(name)[1], img)[1].tobytes()
            elif packed:
                files[f"images/{name}"] = packed
            elif not os.path.isfile(asset_path(name)):
                raise RuntimeError(f"picture {name} is missing")
        for raw in text.splitlines():
            words = _strip_macro_comment(raw).split(None, 1)
            if len(words) == 2 and words[0].lower() == "rec":
                rec = words[1].strip()
                if not rec.lower().endswith(REC_EXT):
                    rec += REC_EXT
                files[f"rec/{os.path.basename(rec)}"] = rec_path(REC_PREFIX + rec)
        guide = os.path.join(folder, "guide.md")
        if os.path.isfile(guide):
            files["guide.md"] = guide
            with open(guide, "r", encoding="utf-8-sig") as fh:
                md = fh.read()
            for ref in guide_picture_refs(md):
                if is_web_url(ref):
                    continue
                rel = urllib.parse.unquote(ref.strip()).replace("\\", "/")
                while rel.startswith("./"):
                    rel = rel[2:]
                if rel in files:
                    continue
                path = os.path.join(folder, rel)
                if not PACK_OK.fullmatch(rel) or not os.path.isfile(path):
                    raise RuntimeError(f"guide picture '{ref}' must be a file in the pics folder")
                files[rel] = path
    finally:
        _pack["ui"] = before
    manifest = {"format": 1, "screen_height": round(scale * BASE_HEIGHT), "image_conf": conf}
    tmp = dest + ".tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("macro.ymir", text)
        z.writestr("manifest.json", json.dumps(manifest))
        for arc, what in files.items():
            if isinstance(what, bytes):
                z.writestr(arc, what)
            else:
                z.write(what, arc)
    os.replace(tmp, dest)
    return sorted(files)


def read_pack(path):
    """Check a .ymirpack without writing anything -> (script text, manifest, file names)."""
    with zipfile.ZipFile(path) as z:
        items = [i for i in z.infolist() if not i.is_dir()]
        names = [i.filename for i in items]
        if any(not PACK_OK.fullmatch(n) for n in names) or "macro.ymir" not in names:
            raise RuntimeError("this is not a macro pack (unexpected or missing files)")
        if sum(i.file_size for i in items) > PACK_MAX_BYTES:
            raise RuntimeError("the pack is too big")
        text = z.read("macro.ymir").decode("utf-8-sig", errors="replace")
        manifest = json.loads(z.read("manifest.json")) if "manifest.json" in names else {}
    if not isinstance(manifest, dict):
        raise RuntimeError("the pack's manifest is damaged")
    return text, manifest, names


def import_pack(path):
    """Unpack into Custom-Macros without overwriting anything -> the new .ymir file name."""
    _text, manifest, names = read_pack(path)
    base = os.path.splitext(safe_macro_filename(os.path.splitext(os.path.basename(path))[0]))[0]
    name, n = base, 2
    while any(os.path.exists(os.path.join(custom_dir(), name + e)) for e in ("", MACRO_EXT)):
        name, n = f"{base}_{n}", n + 1
    folder = os.path.join(custom_dir(), name)
    try:
        with zipfile.ZipFile(path) as z:
            for item in names:
                if item not in ("macro.ymir", "manifest.json"):
                    z.extract(item, folder)
            with open(folder + MACRO_EXT, "wb") as fh:
                fh.write(z.read("macro.ymir"))
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)     # never leave half a pack behind
        raise
    conf = manifest.get("image_conf")
    if isinstance(conf, dict):
        store = settings.setdefault("image_conf", {})
        for img, value in conf.items():
            if f"images/{img}" in names and isinstance(value, (int, float)):
                store.setdefault(img, round(float(min(IMAGE_CONF_MAX, max(IMAGE_CONF_MIN, value))), 2))
    return name + MACRO_EXT


_custom_list_cache = {"sig": None, "found": []}


def list_custom_macros():
    """[(key, display name, file name)] of every .ymir in Custom-Macros, then the built in ones. The
    headers are only read again when a file was added, removed or changed."""
    sources = []        # (folder, key prefix, file name)
    sig = []
    for folder, prefix in ((custom_dir(), CUSTOM_PREFIX), (builtin_dir(), CUSTOM_PREFIX + BUILTIN_MARK)):
        try:
            files = sorted(os.listdir(folder), key=str.lower)
        except OSError:
            continue
        for fname in files:
            if not fname.lower().endswith(MACRO_EXT):
                continue
            try:
                stamp = os.path.getmtime(os.path.join(folder, fname))
            except OSError:
                stamp = 0
            sources.append((folder, prefix, fname))
            sig.append((prefix, fname, stamp))
    sig = tuple(sig)
    if _custom_list_cache["sig"] == sig:
        return list(_custom_list_cache["found"])
    found = _read_custom_macros(sources)
    _custom_list_cache["sig"], _custom_list_cache["found"] = sig, found
    return list(found)


def _read_custom_macros(sources):
    found = []
    for folder, prefix, fname in sources:
        name = os.path.splitext(fname)[0]
        try:
            with open(os.path.join(folder, fname), "r", encoding="utf-8-sig") as fh:
                for i, line in enumerate(fh):
                    m = MACRO_HEADER_RE.match(line.strip())
                    if m and m.group(1).lower() == "name" and m.group(2).strip():
                        name = m.group(2).strip()
                        break
                    if i > 40:
                        break
        except (OSError, UnicodeDecodeError):
            continue
        found.append((prefix + fname, name, fname))
    return found


def normalize_macro_type(word):
    """'Mission' / 'raid' ... -> 'mission' | 'raid'. None when it is not a known type."""
    w = (word or "").strip().lower()
    w = MACRO_TYPE_ALIASES.get(w, w)
    return w if w in MACRO_TYPES else None


_macro_type_cache = {}      # file name -> (mtime, type)


def custom_macro_type(key):
    """The type: of a custom macro ('mission' when the line is missing or unknown)."""
    path = custom_path(key)
    try:
        stamp = os.path.getmtime(path)
    except OSError:
        return DEFAULT_MACRO_TYPE
    hit = _macro_type_cache.get(path)
    if hit and hit[0] == stamp:
        return hit[1]
    kind = DEFAULT_MACRO_TYPE
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            for i, line in enumerate(fh):
                m = MACRO_HEADER_RE.match(_strip_macro_comment(line))
                if m and m.group(1).lower() == "type":
                    kind = normalize_macro_type(m.group(2)) or DEFAULT_MACRO_TYPE
                    break
                if i > 40:
                    break
    except (OSError, UnicodeDecodeError):
        pass
    _macro_type_cache[path] = (stamp, kind)
    return kind


_macro_author_cache = {}    # file path -> (mtime, author)


def custom_macro_author(key):
    """The author: line of a custom macro ('' when there is none)."""
    path = custom_path(key)
    try:
        stamp = os.path.getmtime(path)
    except OSError:
        return ""
    hit = _macro_author_cache.get(path)
    if hit and hit[0] == stamp:
        return hit[1]
    author = ""
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            for i, line in enumerate(fh):
                m = MACRO_HEADER_RE.match(line.strip())
                if m and m.group(1).lower() == "author":
                    author = m.group(2).strip()
                    break
                if i > 40:
                    break
    except (OSError, UnicodeDecodeError):
        pass
    _macro_author_cache[path] = (stamp, author)
    return author


def custom_macro_is_fisch(key):
    """True when the macro has a "tag: fisch" line."""
    try:
        with open(custom_path(key), "r", encoding="utf-8-sig") as fh:
            for i, line in enumerate(fh):
                m = MACRO_HEADER_RE.match(_strip_macro_comment(line))
                if m and m.group(1).lower() == "tag":
                    return m.group(2).strip().lower() == "fisch"
                if i > 40:
                    break
    except (OSError, UnicodeDecodeError):
        pass
    return False


def list_rec_macros():
    """[(key, display name, file name)] of every .rec in Recordings and Custom-Macros."""
    found, seen = [], set()
    for folder in rec_folders():
        try:
            files = sorted(os.listdir(folder), key=str.lower)
        except OSError:
            continue
        for fname in files:
            low = fname.lower()
            if low.endswith(REC_EXT) and low not in seen and os.path.isfile(os.path.join(folder, fname)):
                seen.add(low)
                found.append((REC_PREFIX + fname, os.path.splitext(fname)[0], fname))
    return found


def family_items():
    """Everything the macro dropdown lists (key, name, badge, tags): the .ymir macros first (tag
    'ymir'), then the .rec recordings (tag 'rec')."""
    items = []
    for key, name, _fname in list_custom_macros():
        tags = ("fisch",) if custom_macro_is_fisch(key) else ("ymir",)
        by = "built in" if is_builtin(key) else custom_macro_author(key)
        items.append((key, name, custom_badge(name), tags, by))
    for key, name, _fname in list_rec_macros():
        items.append((key, name, custom_badge(name), ("rec",)))
    return items


# ----- the pseudo-script: parsing -----
class MacroSyntaxError(Exception):
    pass


def resolve_macro_key(word):
    """A key word of a script -> what pydirectinput presses (None = unknown key).
    Plain key names: a, space, shiftleft, ctrl, f5, enter ..."""
    n = word.strip().lower()
    key = to_game_key(n)
    if key is None and "_" in n:
        key = to_game_key(n.replace("_", " "))
    return key


def normalize_image_name(word):
    """What a script wrote after find / imgclick -> the file name in asset_override ('retry' and
    'retry.png' both give 'retry.png'). None when it can't be a picture there (folders, odd names)."""
    w = (word or "").strip()
    if (not w or w.startswith(".") or "/" in w or "\\" in w
            or not re.fullmatch(r"[\w\-.]+", w, re.UNICODE)):
        return None
    if not w.lower().endswith(MACRO_IMG_EXTS):
        w += ".png"
    return w


def safe_image_name(name):
    """A name typed in a dialog -> a file name a script can use (no spaces / folders)."""
    base = os.path.basename((name or "").replace("\\", "/"))
    stem, ext = os.path.splitext(base)
    stem = re.sub(r"[^\w\-]+", "_", stem, flags=re.UNICODE).strip("_")[:50]
    if not stem:
        return None
    ext = ext.lower()
    return stem + (ext if ext in MACRO_IMG_EXTS else ".png")


def image_exists(name):
    """Is there a picture of that name - the user's own (asset_override) or a built-in one?"""
    return picture_path(name) is not None


def _parse_condition(words):
    """The words after 'if' -> a condition tree:
    ('find', picture) | ('not', cond) | ('and', a, b) | ('or', a, b)   (and binds tighter than or)"""
    usage = "if find IMAGE.png   (also: not find ..., and, or)"
    pos = [0]

    def peek():
        return words[pos[0]].lower() if pos[0] < len(words) else None

    def take():
        pos[0] += 1
        return words[pos[0] - 1]

    def atom():
        w = peek()
        if w is None:
            raise MacroSyntaxError(f"the condition is not finished - use: {usage}")
        if w == "not":
            take()
            return ("not", atom())
        if w == "find":
            take()
            if peek() is None:
                raise MacroSyntaxError("'find' needs a picture, like: find button.png")
            raw = take()
            img = normalize_image_name(raw)
            if img is None:
                raise MacroSyntaxError(f"'{raw}' is not a picture file name (use a name like "
                                       "button.png - no spaces, no folders)")
            return ("find", img)
        raise MacroSyntaxError(f"unknown condition '{words[pos[0]]}' - use: {usage}")

    def conj():
        node = atom()
        while peek() == "and":
            take()
            node = ("and", node, atom())
        return node

    def disj():
        node = conj()
        while peek() == "or":
            take()
            node = ("or", node, conj())
        return node

    node = disj()
    if pos[0] < len(words):
        raise MacroSyntaxError(f"unexpected '{words[pos[0]]}' in the condition - use: {usage}")
    return node


def macro_node_images(nodes):
    """Every picture name a parsed script looks for (find / imgclick), sorted."""
    out = set()

    def conds(c):
        if c is None:
            return
        if c[0] == "find":
            out.add(c[1])
        elif c[0] == "not":
            conds(c[1])
        else:
            conds(c[1])
            conds(c[2])

    def walk(ns):
        for n in ns:
            if n[0] == "step":
                walk(n[2])
            if n[0] == "loot" and n[3]:
                out.add(n[3])
            if n[0] in ("imgclick", "waitgone"):
                out.add(n[1])
            elif n[0] == "if":
                conds(n[1])
                walk(n[2])
                walk(n[3])
            elif n[0] in ("repeat", "initial", "schedule"):
                walk(n[2])
            elif n[0] == "listen":
                conds(n[1])
                walk(n[2])
            elif n[0] == "together":
                for lane in n[2]:
                    walk(lane[1])
    walk(nodes)
    return sorted(out, key=str.lower)


def macro_image_usage():
    """{picture name: [names of the macros that use it]} over every .ymir in Custom-Macros. Anyone
    who gets a macro sees its pictures listed in Fix image detection > Macros (their own copy of
    each picture goes in asset_override, with the same name)."""
    used = {}
    for key, name, _fname in list_custom_macros():
        try:
            with open(custom_path(key), "r", encoding="utf-8-sig") as fh:
                text = fh.read()
        except (OSError, UnicodeDecodeError):
            continue
        for raw in text.splitlines():
            words = _strip_macro_comment(raw).split()
            if not words:
                continue
            found = []
            if words[0].lower() == "imgclick" and len(words) > 1:
                found.append(words[1])
            found += [words[i + 1] for i, w in enumerate(words[:-1]) if w.lower() == "find"]
            for w in found:
                img = normalize_image_name(w)
                if img and name not in used.setdefault(img, []):
                    used[img].append(name)
    return used


def macro_picture_list():
    """[(file name, [macros that use it])] for the Macros tab of Fix image detection: every picture
    a macro looks for, plus every picture the user dropped into asset_override that isn't one of
    the macro's own (those are on the UI / Loot tabs)."""
    builtin = {f for _label, f in ASSET_LIST}
    used = macro_image_usage()
    names = set(used)
    try:
        for f in os.listdir(override_dir()):
            if f.lower().endswith(MACRO_IMG_EXTS) and os.path.isfile(os.path.join(override_dir(), f)):
                names.add(f)
    except OSError:
        pass
    names -= builtin
    return [(n, used.get(n, [])) for n in sorted(names, key=str.lower)]


def _macro_num(word, what, lo=0.0, hi=MACRO_MAX_SECONDS):
    try:
        v = float(word)
    except ValueError:
        raise MacroSyntaxError(f"'{word}' is not a number ({what})")
    if not (lo <= v <= hi):
        raise MacroSyntaxError(f"{what} must be between {lo:g} and {hi:g}")
    return v


def _macro_int(word, what, lo=-20000, hi=20000):
    try:
        v = int(word)
    except ValueError:
        raise MacroSyntaxError(f"'{word}' is not a whole number ({what})")
    if not (lo <= v <= hi):
        raise MacroSyntaxError(f"{what} must be between {lo} and {hi}")
    return v


def _macro_key(word):
    key = resolve_macro_key(word)
    if not key:
        raise MacroSyntaxError(f"unknown key '{word}'")
    return key


def _macro_args(cmd, args, lo, hi, usage):
    if not (lo <= len(args) <= hi):
        raise MacroSyntaxError(f"'{cmd}' needs: {usage}")


# a comment starts at " #" or " //" - but " #ff0000" is a colour
BLOCK_NOTE_RE = re.compile(r"\s+(?:#(?![0-9a-fA-F]{6}(?:\s|$))|//)")


def _strip_macro_comment(s):
    s = s.strip()
    if s.startswith("#") or s.startswith("//"):
        return ""
    return BLOCK_NOTE_RE.split(s, maxsplit=1)[0].strip()


def _parse_macro_command(cmd, args, line):
    """One line -> a node tuple (op, ...)."""
    if cmd in ("press", "tap"):
        _macro_args(cmd, args, 1, 1, "press KEY")
        return ("press", _macro_key(args[0]))
    if cmd in ("doubletap", "dtap"):
        _macro_args(cmd, args, 1, 1, "doubletap KEY")
        return ("doubletap", _macro_key(args[0]))
    if cmd == "down":
        _macro_args(cmd, args, 1, 1, "down KEY")
        return ("down", _macro_key(args[0]))
    if cmd == "up":
        _macro_args(cmd, args, 1, 1, "up KEY")
        return ("up", _macro_key(args[0]))
    if cmd == "hold":
        _macro_args(cmd, args, 2, 2, "hold KEY SECONDS")
        return ("hold", _macro_key(args[0]), _macro_num(args[1], "seconds"))
    if cmd in ("wait", "sleep"):
        _macro_args(cmd, args, 1, 1, "wait SECONDS   (or a random one: wait 0.5-1.2)")
        word = args[0]
        if "-" in word[1:]:
            a, b = word.split("-", 1)
            lo, hi = _macro_num(a, "seconds"), _macro_num(b, "seconds")
            if hi < lo:
                raise MacroSyntaxError("in 'wait A-B' the second number must not be smaller")
            return ("wait", lo, hi)
        v = _macro_num(word, "seconds")
        return ("wait", v, v)
    if cmd == "spam":
        _macro_args(cmd, args, 2, 3, "spam KEY SECONDS [GAP]")
        gap = _macro_num(args[2], "gap", 0.02, 60) if len(args) == 3 else 0.1
        return ("spam", _macro_key(args[0]), _macro_num(args[1], "seconds"), gap, args[0].lower())
    if cmd == "spamclick":
        usage = ("spamclick SECONDS GAP [X Y] [right]   (GAP = seconds between two clicks, "
                 "clicks per second = 1 / GAP)")
        rest = list(args)
        button = "left"
        if rest and rest[-1].lower() in ("left", "right"):
            button = rest.pop().lower()
        if len(rest) not in (2, 4):
            raise MacroSyntaxError(f"'spamclick' needs: {usage}")
        secs = _macro_num(rest[0], "seconds")
        gap = _macro_num(rest[1], "click delay", SPAMCLICK_MIN_GAP, 60)
        x = y = None
        if len(rest) == 4:
            x, y = _macro_int(rest[2], "X", 0), _macro_int(rest[3], "Y", 0)
        return ("spamclick", secs, gap, x, y, button)
    if cmd == "click":
        button = "left"
        rest = list(args)
        if rest and rest[-1].lower() in ("left", "right"):
            button = rest.pop().lower()
        if len(rest) not in (0, 2):
            raise MacroSyntaxError("'click' needs: click   or   click X Y   (+ left / right)")
        if rest:
            return ("click", _macro_int(rest[0], "X", 0), _macro_int(rest[1], "Y", 0), button)
        return ("click", None, None, button)
    if cmd in ("mousedown", "mouseup"):
        _macro_args(cmd, args, 0, 1, f"{cmd} [left|right]")
        button = args[0].lower() if args else "left"
        if button not in ("left", "right"):
            raise MacroSyntaxError(f"'{cmd}' takes left or right")
        return (cmd, button)
    if cmd == "reel":
        return _parse_reel(args)
    if cmd == "move":
        _macro_args(cmd, args, 2, 2, "move X Y")
        return ("move", _macro_int(args[0], "X", 0), _macro_int(args[1], "Y", 0))
    if cmd == "moverel":
        _macro_args(cmd, args, 2, 2, "moverel DX DY")
        return ("moverel", _macro_int(args[0], "DX"), _macro_int(args[1], "DY"))
    if cmd == "imgclick":
        usage = "imgclick IMAGE.png [SECONDS] [right]   (SECONDS = keep looking for it that long)"
        rest = list(args)
        button = "left"
        if rest and rest[-1].lower() in ("left", "right"):
            button = rest.pop().lower()
        if not 1 <= len(rest) <= 2:
            raise MacroSyntaxError(f"'imgclick' needs: {usage}")
        img = normalize_image_name(rest[0])
        if img is None:
            raise MacroSyntaxError(f"'{rest[0]}' is not a picture file name (use a name like "
                                   "button.png - no spaces, no folders)")
        secs = _macro_num(rest[1], "seconds") if len(rest) == 2 else 0.0
        return ("imgclick", img, secs, button)
    if cmd == "rec":
        name = line.split(None, 1)[1].strip() if args else ""
        if not name:
            raise MacroSyntaxError("'rec' needs the name of a recording:  rec NAME   "
                                   "(a .rec file from Documents/ymir/Recordings)")
        fname = name if name.lower().endswith(REC_EXT) else name + REC_EXT
        path = rec_path(REC_PREFIX + fname)
        if not os.path.isfile(path):
            raise MacroSyntaxError(f"there is no recording named '{name}' - put the .rec file in "
                                   "Documents/ymir/Recordings")
        try:
            events = read_rec_file(path)
        except RuntimeError as e:
            raise MacroSyntaxError(str(e))
        return ("recplay", events, os.path.splitext(fname)[0])
    if cmd in MACRO_FUNCS:
        _macro_args(cmd, args, 0, 0, f"{cmd}()")
        return (cmd,)
    if cmd in ("retry", "trackloot", "openchest", "addwin", "addlose", "addmission", "addraid",
               "strafe", "strafefor", "dashfor", "lookdown"):
        raise MacroSyntaxError(f"'{cmd}' was a game-specific command of ymir v1 and no longer exists - "
                               "use press / spam / hold / wait / moverel / imgclick instead")
    if cmd == "waitgone":
        _macro_args(cmd, args, 1, 1, "waitgone IMAGE.png")
        img = normalize_image_name(args[0])
        if img is None:
            raise MacroSyntaxError(f"'{args[0]}' is not a picture file name")
        return (cmd, img)
    if cmd == "discordgraph":
        return (cmd, line.split(None, 1)[1].strip() if args else "Stats report")
    if cmd == "find":
        raise MacroSyntaxError("'find' only works inside a condition, like:  if find button.png")
    if cmd in ("action", "loot"):
        parts = [p.strip() for p in (line.split(None, 1)[1] if args else "").split("|")]
        if not parts[0]:
            raise MacroSyntaxError("use:  action TITLE | DETAIL    or    "
                                   "loot NAME | AMOUNT | PICTURE | " + "/".join(LOOT_KINDS))
        parts += ["", "", ""]
        if cmd == "action":
            return (cmd, parts[0], parts[1])
        amount = _macro_int(parts[1] or "1", "amount", 1, 1000000)
        kind = parts[3].lower() or LOOT_MAIN
        if kind not in LOOT_KINDS:
            raise MacroSyntaxError(f"the loot type is '{' or '.join(LOOT_KINDS)}', not '{parts[3]}'")
        return (cmd, parts[0], amount, normalize_image_name(parts[2]) if parts[2] else "", kind)
    if cmd in ("log", "status", "runsname", "errorsname"):
        text = line.split(None, 1)[1] if len(args) else ""
        return (cmd, text)
    if cmd in ("discord", "discordshot", "discordembed"):
        rest = line.split(None, 1)[1] if len(args) else ""
        ping = False
        first = rest.split(None, 1)
        if first and first[0].lower() == "ping":        # 'ping' as the first word = mention me
            ping = True
            rest = first[1] if len(first) > 1 else ""
        rest = rest.strip()
        if cmd == "discordembed" and rest.startswith('{"'):
            try:
                spec = json.loads(rest)
            except ValueError:
                raise MacroSyntaxError("the embed design is damaged - open it in the Embed builder")
            return ("discordembed", "", "", 0, ping, check_embed_spec(spec))
        if cmd == "discordembed":
            parts = [p.strip() for p in rest.split("|")]
            if not parts[0]:
                raise MacroSyntaxError("'discordembed' needs a title:  discordembed [ping] TITLE | TEXT | COLOR")
            if len(parts) > 3:
                raise MacroSyntaxError("'discordembed' has TITLE | TEXT | COLOR - one '|' too many")
            color = _discord_color(parts[2]) if len(parts) == 3 and parts[2] else DISCORD_COLORS["blue"]
            return ("discordembed", parts[0], parts[1] if len(parts) > 1 else "", color, ping, None)
        if not rest:
            raise MacroSyntaxError(f"'{cmd}' needs a message:  {cmd} [ping] TEXT")
        return (cmd, rest, ping)
    raise MacroSyntaxError(f"unknown command '{cmd}'")


DISCORD_COLORS = {"blue": 0x3B82F6, "green": 0x22C55E, "red": 0xEF4444, "yellow": 0xFBBF24,
                  "orange": 0xFB923C, "purple": 0xA855F7, "pink": 0xF472B6, "teal": 0x2DD4BF,
                  "gray": 0x94A3B8}


def _discord_color(word):
    w = word.strip().lower()
    if w in DISCORD_COLORS:
        return DISCORD_COLORS[w]
    if re.fullmatch(r"#[0-9a-f]{6}", w):
        return int(w[1:], 16)
    raise MacroSyntaxError(f"'{word}' is not a colour - use {', '.join(DISCORD_COLORS)} or #rrggbb")


# ----- rich embeds (the Embed builder): discordembed [ping] {json} -----
EMBED_TEXT_LIMITS = {"content": 1900, "title": 256, "description": 4096, "author": 256, "footer": 2048}
EMBED_URL_KEYS = ("url", "author_icon", "footer_icon", "thumbnail", "image")
EMBED_MAX_FIELDS, EMBED_MAX_TOTAL = 25, 6000


def embed_total(spec):
    """Characters that count towards Discord's 6000 limit."""
    n = sum(len(str(spec.get(k, ""))) for k in ("title", "description", "author", "footer"))
    return n + sum(len(f[0]) + len(f[1]) for f in spec.get("fields", []))


def check_embed_spec(spec):
    """Validate / normalise an embed spec. Raises MacroSyntaxError."""
    if not isinstance(spec, dict):
        raise MacroSyntaxError("the embed design is not valid")
    out = {}
    for key in list(EMBED_TEXT_LIMITS) + list(EMBED_URL_KEYS):
        val = str(spec.get(key) or "").strip()
        if not val:
            continue
        if key in EMBED_URL_KEYS and not re.match(r"https?://\S+$", val):
            raise MacroSyntaxError(f"embed {key.replace('_', ' ')} must be a http(s) link")
        if len(val) > EMBED_TEXT_LIMITS.get(key, 2000):
            raise MacroSyntaxError(f"embed {key} is too long (max {EMBED_TEXT_LIMITS.get(key, 2000)})")
        out[key] = val
    if spec.get("color"):
        _discord_color(str(spec["color"]))
        out["color"] = str(spec["color"]).strip().lower()
    for key in ("timestamp", "screenshot"):
        if spec.get(key):
            out[key] = True
    fields = spec.get("fields") or []
    if not isinstance(fields, list) or len(fields) > EMBED_MAX_FIELDS:
        raise MacroSyntaxError(f"an embed has at most {EMBED_MAX_FIELDS} fields")
    clean = []
    for i, f in enumerate(fields, 1):
        if not isinstance(f, list) or len(f) != 3:
            raise MacroSyntaxError(f"embed field {i} is not valid")
        name, value = str(f[0]).strip(), str(f[1]).strip()
        if not name or not value:
            raise MacroSyntaxError(f"embed field {i} needs both a name and a value")
        if len(name) > 256 or len(value) > 1024:
            raise MacroSyntaxError(f"embed field {i} is too long (name 256, value 1024)")
        clean.append([name, value, bool(f[2])])
    if clean:
        out["fields"] = clean
    if not any(out.get(k) for k in ("title", "description", "fields", "image", "thumbnail",
                                    "author", "footer", "screenshot")):
        raise MacroSyntaxError("the embed is empty - give it a title, text, a field or a picture")
    if embed_total(out) > EMBED_MAX_TOTAL:
        raise MacroSyntaxError(f"the embed has more than {EMBED_MAX_TOTAL} characters")
    return out


def encode_embed_spec(spec):
    """Spec -> one line of JSON that the script's comment / '|' rules can never cut apart."""
    text = json.dumps(spec, ensure_ascii=False, separators=(",", ":"))
    for ch in ("#", "/", "|", "\u2028", "\u2029", "\x85"):
        text = text.replace(ch, "\\u%04x" % ord(ch))
    return text


def build_embed_payload(spec):
    """Checked spec -> (message text, Discord embed dict, attach a screenshot?)."""
    def fill(key, limit):
        return discord_fill(spec.get(key, ""))[:limit]
    embed = {"color": _discord_color(spec.get("color") or "blue")}
    for key, limit in (("title", 256), ("description", 4096)):
        if spec.get(key):
            embed[key] = fill(key, limit)
    if spec.get("url"):
        embed["url"] = spec["url"]
    for key, name_key, limit in (("author", "name", 256), ("footer", "text", 2048)):
        if spec.get(key):
            embed[key] = {name_key: fill(key, limit)}
            if spec.get(key + "_icon"):
                embed[key]["icon_url"] = spec[key + "_icon"]
    for key in ("thumbnail", "image"):
        if spec.get(key):
            embed[key] = {"url": spec[key]}
    if spec.get("fields"):
        embed["fields"] = [{"name": discord_fill(n)[:256], "value": discord_fill(v)[:1024], "inline": i}
                           for n, v, i in spec["fields"]]
    if spec.get("timestamp"):
        embed["timestamp"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    return fill("content", 1900), embed, bool(spec.get("screenshot"))


def split_listen_args(args):
    """['find', 'a.png', 'every', '2'] -> (['find', 'a.png'], {'every': '2'})"""
    words, opts = list(args), {}
    while len(words) >= 2 and words[-2].lower() in ("every", "cooldown"):
        value = words.pop()
        opts[words.pop().lower()] = value
    return words, opts


# x, y, width, height of the reel bar in PERCENT of the screen. A first guess for Fisch: adjust it.
REEL_DEFAULT_AREA = (30.2, 84.0, 39.7, 3.0)


def _reel_colors(text):
    """'#rrggbb,#rrggbb' -> list of BGR tuples."""
    out = []
    for c in text.split(","):
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", c):
            raise MacroSyntaxError(f"'{c}' is not a color (use #rrggbb)")
        out.append(tuple(int(c[i:i + 2], 16) for i in (5, 3, 1)))
    return out


def _parse_reel(args):
    """reel [X Y W H] [wait=30] [fish=#434b5b] [bar=#ffffff] [tol=25] [shake=0] [cast=0]   (X Y W H in % of the screen)"""
    opts = {"wait": "30", "fish": "#434b5b", "bar": "#f1f1f1,#ffffff", "tol": "25", "shake": "0", "cast": "0"}
    area = []
    for a in args:
        key, eq, value = a.partition("=")
        if not eq:
            area.append(_macro_num(a, "reel area", 0, 100))
        elif key.lower() in opts:
            opts[key.lower()] = value
        else:
            raise MacroSyntaxError(f"'reel' has no option '{key}' (wait, fish, bar, tol, shake, cast)")
    if len(area) not in (0, 4):
        raise MacroSyntaxError("'reel' needs all of X Y W H, or none of them")
    area = tuple(area) or REEL_DEFAULT_AREA
    if area[2] <= 0 or area[3] <= 0:
        raise MacroSyntaxError("'reel' width and height must be above 0")
    return ("reel", area, _macro_num(opts["wait"], "wait", 1, 600), _reel_colors(opts["fish"]),
            _reel_colors(opts["bar"]), _macro_num(opts["tol"], "tol", 0, 120),
            _macro_num(opts["shake"], "shake", 0, 2),
            _macro_num(opts["cast"], "cast", 0, 5))


def _reel_read(img, fish, bars, tol):
    """(fish x or None, bar centre, bar width) inside the reel strip, or None without a bar."""
    pix = img.astype(np.int16)

    def columns(colors):
        mask = np.zeros(pix.shape[:2], bool)
        for c in colors:
            mask |= (np.abs(pix - np.array(c, np.int16)) <= tol).all(axis=2)
        return np.flatnonzero(mask.mean(axis=0) >= 0.3)

    f, b = columns(fish), columns(bars)
    def arrow():        # the bar loses its white when the fish gets away: follow the grey arrow
        mask = (np.abs(pix - np.array((135, 133, 132), np.int16)) <= 14).all(axis=2)
        cols = np.flatnonzero(mask.sum(axis=0) >= max(2, pix.shape[0] // 10))
        thin = len(f) and f[-1] - f[0] <= max(24, pix.shape[1] * 0.06)
        return (float(np.median(f)), float(np.median(cols)), None) if thin and len(cols) else None

    if not len(b):
        return arrow()
    # the fish marker can split the bar in two, so small gaps are joined
    runs = np.split(b, np.flatnonzero(np.diff(b) > max(4, pix.shape[1] // 25)) + 1)
    run = max(runs, key=len)
    if not pix.shape[1] * 0.08 <= run[-1] - run[0] + 1 <= pix.shape[1] * 0.95:
        return arrow()
    # a wide patch of the fish colour is scenery, not the thin fish line
    thin = len(f) and f[-1] - f[0] <= max(24, pix.shape[1] * 0.06)
    return float(np.median(f)) if thin else None, (run[0] + run[-1]) / 2.0, run[-1] - run[0] + 1


def _aria_fish(mid):
    """x of Pinion's Aria's marker: the thin upright strip whose colour changes most from top to
    bottom. Other things that change (edges, notes, sparkles) no longer hide it."""
    third = max(1, mid.shape[0] // 3)       # cyan on top, purple below: red rises going down
    change = mid[-third:, :, 2].mean(axis=0) - mid[:third, :, 2].mean(axis=0)
    cols = np.flatnonzero((change >= 12) & (mid.max(axis=2).mean(axis=0) >= 120))
    if not len(cols):
        return None
    widest = max(24, mid.shape[1] * 0.03)
    runs = [r for r in np.split(cols, np.flatnonzero(np.diff(cols) > 3) + 1)
            if 2 <= r[-1] - r[0] + 1 <= widest]
    if not runs:
        return None
    return float(np.median(max(runs, key=lambda r: change[r].mean())))


def _reel_read_crystal(img):
    """_reel_read for the rod with the glowing pastel bar. Its colours are a gradient, so go by
    brightness (bar) and by the top-to-bottom colour change of the thin fish marker."""
    h, w = img.shape[:2]
    mid = img[h // 4:max(h // 4 + 2, h - h // 4)].astype(np.int16)     # skip the edges of the track
    glow = (mid.max(axis=2) >= 238).mean(axis=0) >= 0.7
    fish_x = _aria_fish(mid)
    b = np.flatnonzero(glow)
    if not len(b):
        return None
    runs = np.split(b, np.flatnonzero(np.diff(b) > max(4, w // 50) + 1) + 1)
    run = max(runs, key=len)
    if not w * 0.08 <= run[-1] - run[0] + 1 <= w * 0.95:
        return None
    return fish_x, (run[0] + run[-1]) / 2.0, run[-1] - run[0] + 1


ARIA = "Pinion's Aria"


def note_zone(area):
    """The part of the screen above the reel region where Pinion's Aria drops its notes (in %)."""
    x, y, w, h = area
    top = max(5.0, y - 55.0)
    return (x, top, w, max(1.0, y - 0.5 - top))


def _find_notes(img):
    """(centre x, centre y, width, height) of every glowing pastel note in the picture (BGR)."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (98, 25, 200), (160, 150, 255))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    n, _labels, stats, _c = cv2.connectedComponentsWithStats(mask)
    W = img.shape[1]
    out = []
    for x, y, w, h, area in stats[1:n]:
        if W * 0.025 <= h <= W * 0.14 and W * 0.015 <= w <= W * 0.13 and 0.18 <= area / (w * h) <= 0.7:
            out.append((float(x + w / 2), float(y + h / 2), int(w), int(h)))
    return out


NOTE_PICTURES = ("note_single.png", "note_double.png")


def load_note_shapes():
    """The note pictures, if there are any, as grey shapes cropped to the note."""
    out = []
    for name in NOTE_PICTURES:
        path = picture_path(name)
        if not path:
            continue
        img = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_UNCHANGED)
        if img is None:
            log(f"reel: could not read {name}")
            continue
        if img.ndim == 3 and img.shape[2] == 4 and img[:, :, 3].min() < 128:
            alpha = img[:, :, 3]                        # see-through background: match the outline
            x, y, w, h = cv2.boundingRect((alpha > 40).astype(np.uint8))
            pad = max(2, h // 12)
            out.append(cv2.copyMakeBorder(alpha[y:y + h, x:x + w], pad, pad, pad, pad,
                                          cv2.BORDER_CONSTANT, value=0))
        else:                                           # a screenshot: match it as it looks
            out.append(img if img.ndim == 2 else img[:, :, :3].max(axis=2))
    return out


def _match_notes(img, shapes, threshold=0.7):
    """_find_notes by picture. The size on screen is not known, so several are tried."""
    bright = cv2.resize(img.max(axis=2), None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    W = bright.shape[1]
    hits = []
    for shape in shapes:
        for size in np.geomspace(0.05, 0.14, 9):         # picture height, as a part of the width
            h = int(W * size)
            w = int(h * shape.shape[1] / shape.shape[0])
            if h < 8 or w < 5 or h >= bright.shape[0] or w >= W:
                continue
            res = cv2.matchTemplate(bright, cv2.resize(shape, (w, h), interpolation=cv2.INTER_AREA),
                                    cv2.TM_CCOEFF_NORMED)
            for _ in range(4):
                _low, score, _at, (x, y) = cv2.minMaxLoc(res)
                if not threshold <= score <= 1.01:
                    break
                hits.append((score, 2.0 * x + w, 2.0 * y + h, 2 * w, 2 * h))
                res[max(0, y - h // 2):y + h // 2 + 1, max(0, x - w // 2):x + w // 2 + 1] = -1
    out = []
    for _score, x, y, w, h in sorted(hits, reverse=True):       # best first, no doubles
        if all(abs(x - a) > (w + c) / 4 or abs(y - b) > (h + d) / 4 for a, b, c, d in out):
            out.append((float(x), float(y), int(w), int(h)))
    return out


class NoteChaser:
    """Follows the falling notes and moves the bar under them one after another."""

    def __init__(self):
        self.tracks, self.goal, self.until, self.looked_at = [], None, 0.0, 0.0
        self.saved, self.saved_at = 0, 0.0
        self.falling_all = []
        self.failed = False         # one missed note: no more chasing on this reel

    def judge(self, now, bar_x, bar_w, zone_h):
        """When a note lands, was the bar under it?"""
        for t in self.tracks:
            if t.get("judged"):
                continue
            if t in self.falling_all and now - t["t"] < 0.1:
                t["land"] = t["t"] + max(0.0, zone_h - t["y"]) / t["vy"]
            if "land" not in t or now < t["land"] - 0.2:
                continue
            # the landing time is an estimate: under the bar at any moment around it counts
            if abs(t["x"] - bar_x) <= bar_w / 2 + t["w"] * 0.5:
                t["judged"] = True
            elif now >= t["land"] + 0.35:
                t["judged"] = True
                if t["y"] >= zone_h * 0.5:      # lost sight of it high up: not enough to tell
                    self.failed, self.goal = True, None
                    log("reel: missed a note - staying on the fish for the rest of this reel")

    def update(self, found, now, width, zone_h, fish_x):
        old, self.tracks = self.tracks, []
        for x, y, w, h in found:
            # the bird that rides on the fish marker has the same colours: leave it out
            if abs(x - fish_x) < width * 0.06 and y + h / 2 > zone_h - width * 0.11:
                continue
            near = [t for t in old if abs(t["x"] - x) < width * 0.04 and -3 <= y - t["y"] < width * 0.15]
            t = min(near, key=lambda t: abs(t["y"] - y)) if near else None
            if t:
                old.remove(t)
                vy = (y - t["y"]) / max(1e-3, now - t["t"])
                t.update(vy=vy if not t["vy"] else 0.5 * (vy + t["vy"]), x=x, y=y, t=now, w=w, h=h)
            else:
                t = dict(x=x, y=y, y0=y, t=now, w=w, h=h, vy=0.0)
            self.tracks.append(t)
        # a note hidden just before landing is still judged
        self.tracks += [t for t in old if now - t["t"] < 0.25 or
                        ("land" in t and not t.get("judged") and t["land"] - t["t"] < 0.6)]
        self.falling_all = self.falling(width)

    def snapshot(self, pic, found, now):
        """Keeps a few pictures of what was searched (boxes = seen as a note), to fix misses."""
        if self.saved >= 20 or now - self.saved_at < 0.4:
            return
        self.saved, self.saved_at = self.saved + 1, now
        try:
            folder = os.path.join(data_dir(), "aria_debug")
            os.makedirs(folder, exist_ok=True)
            shot = pic.copy()
            for x, y, w, h in found:
                cv2.rectangle(shot, (int(x - w / 2), int(y - h / 2)), (int(x + w / 2), int(y + h / 2)),
                              (0, 255, 0), 2)
            cv2.imwrite(os.path.join(folder, f"{self.saved:02d}.png"), shot)
        except Exception:  # noqa: BLE001
            pass

    def falling(self, width):
        """Only things that really move down count, so still scenery is ignored."""
        return [t for t in self.tracks if t["y"] - t["y0"] >= width * 0.01 and t["vy"] > 0]

    def aim(self, now, fish_x, bar_w, width, zone_h):
        """Where the bar should go: under a note for a moment, otherwise on the fish."""
        if self.failed:
            return fish_x
        if now >= self.until:
            self.goal = None
            soon = [(max(0.0, zone_h - t["y"]) / t["vy"], t["x"]) for t in self.falling(width) if not t.get("judged")]
            soon = [s for s in soon if s[0] <= 4.0]
            if soon:
                eta, self.goal = min(soon)
                self.until = now + eta + 0.1      # then straight on to the next one
        if self.goal is None:
            return fish_x
        reach = bar_w * 0.15        # well under the note, so a lagging bar still catches it
        return max(self.goal - reach, min(self.goal + reach, fish_x))


def _reel_find_aria(img, last=None, anywhere=False):
    """_reel_read_crystal, and if the bar dims or changes colour, keep following it by its edges."""
    hit = _reel_read_crystal(img)
    if last is None or (hit and hit[0] is not None and abs(hit[2] - last[1]) <= last[1] * 0.15):
        return hit
    pix = img.astype(np.int16)
    shape = _bar_by_shape(pix, last, anywhere)
    if shape is None:
        return hit
    h, w = img.shape[:2]
    mid = pix[h // 4:max(h // 4 + 2, h - h // 4)]
    return (_aria_fish(mid), shape[0], shape[1])


_shake_seen = {"at": 0.0, "readable": False, "busy": False}


def look_for_shake(shot):
    """Reads a picture of the screen for the game's SHAKE button (slow, so it runs on a thread)."""
    try:
        if any(word[4].strip(" !.").lower() == "shake" for word in _ocr_words(shot)):
            _shake_seen.update(at=time.time(), readable=True)
    except Exception as e:  # noqa: BLE001
        log(f"reel: could not look for the shake button: {e}")
    finally:
        _shake_seen["busy"] = False


def _column_edges(pix):
    """(column, strength) of every upright edge that runs through most of the strip's height."""
    step = np.abs(pix[:, 2:] - pix[:, :-2]).max(axis=2)
    grad = np.percentile(step, 40, axis=0)          # 60% of the rows must see it
    out = []
    for i in np.flatnonzero(grad >= 10):
        if grad[i] >= grad[max(0, i - 2):i + 3].max() and (not out or i + 1 - out[-1][0] > 3):
            out.append((int(i) + 1, float(grad[i])))
    return out


def _bar_by_shape(pix, last, anywhere):
    """(centre, width) of the bar whatever its colour: two upright edges as far apart as the bar
    was last seen, close to where it was. None if nothing fits."""
    n = pix.shape[1]
    centre, width = last
    edges = _column_edges(pix)
    ends = [(x, 10.0) for x in (0, n) if all(abs(x - e) > 3 for e, _g in edges)]   # pinned at an end
    edges = sorted(edges + ends)
    reach = n if anywhere else n * 0.18
    best, best_score = None, None
    for i, (a, ga) in enumerate(edges):
        for b, gb in edges[i + 1:]:
            off, moved = abs((b - a) - width), abs((a + b) / 2.0 - centre)
            if off > max(5.0, width * 0.07) or moved > reach or (a == 0 and b == n):
                continue
            score = min(ga, gb) - 80.0 * moved / n - 3.0 * off
            if best_score is None or score > best_score:
                best, best_score = ((a + b) / 2.0, float(b - a)), score
    return best


def _reel_find(img, fish, bars, tol, last=None, anywhere=False):
    """_reel_read, plus: once the bar has been seen, keep following it even when it changes colour.
    last = (centre, width) of the bar in the previous frames."""
    hit = _reel_read(img, fish, bars, tol)
    if last is None:
        return hit
    n = img.shape[1]
    if hit and hit[2] and abs(hit[2] - last[1]) <= last[1] * 0.15 and (anywhere or abs(hit[1] - last[0]) <= n * 0.25):
        return hit                                  # the usual colour, where the bar should be
    pix = img.astype(np.int16)
    shape = _bar_by_shape(pix, last, anywhere)
    if shape is None:
        return hit
    mask = np.zeros(pix.shape[:2], bool)
    for c in fish:
        mask |= (np.abs(pix - np.array(c, np.int16)) <= tol).all(axis=2)
    f = np.flatnonzero(mask.mean(axis=0) >= 0.3)
    thin = len(f) and f[-1] - f[0] <= max(24, n * 0.06)
    return (float(np.median(f)) if thin else None, shape[0], shape[1])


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


def fisch_settings():
    """The Macro tab's Fisch options, with defaults for anything missing or broken."""
    out = {"nav": "Navigation", "shake_ms": 35.0, "cast": 1.0, "wait": 25.0, "rod": "1", "region": None, "setup": "On", "rodtype": "Normal", "music": "Off", "detect": "Standard"}
    saved = settings.get("fisch")
    if isinstance(saved, dict):
        for k, v in saved.items():
            if k in ("shake_ms", "cast", "wait") and isinstance(v, (int, float)):
                out[k] = float(v)
            elif k in ("nav", "rod", "setup", "rodtype", "music", "detect") and isinstance(v, str):
                out[k] = ARIA if v == "Crystal" else v
            elif k == "region" and isinstance(v, list) and len(v) == 4:
                out[k] = v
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


# ----- reading the "You just caught a ..." message (screen only) -----
CATCH_RE = re.compile(r"caught\s+an?\s+(.+?)\s+at\s+([\d.,]+)\s*kg", re.I)
# Rarity is looked up by fish name (a list from the Fisch wiki). The letter colours are only the
# backup: the flat colours, plus the Exotic / Secret / Divine Secret gradients by their mix.
FISH_WIKI_URL = "https://fischipedia.org/wiki/Fish"
CATCH_COLOURS = {"#909090": "Trash", "#8bb7bb": "Common", "#a0fea8": "Uncommon", "#c087c6": "Unusual",
                 "#746ab1": "Rare", "#edb36b": "Legendary", "#f93c75": "Mythical", "#4963d7": "Limited",
                 "#75f9b2": "Relic", "#f93d04": "Fragment", "#abfa2e": "Seed", "#a938fb": "Gemstone",
                 "#fa0000": "Apex", "#faafaf": "Extinct"}
_catch = {"last": "", "seen": ("", 0.0)}

# The OCR built into Windows 10 / 11, so nothing has to be installed. Prints x|y|w|h|word.
OCR_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$as = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, $type) { $task = $as.MakeGenericMethod($type).Invoke($null, @($op)); $task.Wait(-1) | Out-Null; $task.Result }
[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics,ContentType=WindowsRuntime] | Out-Null
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('@PATH@')) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$dec = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bmp = Await ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
$result = Await ($engine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
foreach ($line in $result.Lines) { foreach ($word in $line.Words) { $r = $word.BoundingRect; '{0}|{1}|{2}|{3}|{4}' -f [int]$r.X, [int]$r.Y, [int]$r.Width, [int]$r.Height, $word.Text } }
$stream.Dispose()
"""


def _ocr_words(img):
    """[(x, y, w, h, word)] in the picture's own pixels."""
    grow = min(2.0, 2500.0 / max(img.shape[:2]))         # the Windows reader has a size limit
    ok, png = cv2.imencode(".png", cv2.resize(img, None, fx=grow, fy=grow, interpolation=cv2.INTER_CUBIC))
    fd, path = tempfile.mkstemp(suffix=".png")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(png.tobytes())
        script = OCR_SCRIPT.replace("@PATH@", path.replace("'", "''"))
        run = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", "-"],
                             input=script.replace("\n\n", "\n").encode("utf-8"), capture_output=True,
                             timeout=20, creationflags=0x08000000)     # no console window
        words = []
        for line in run.stdout.decode("utf-8", "replace").splitlines():
            part = line.strip().split("|", 4)
            if len(part) == 5 and all(v.lstrip("-").isdigit() for v in part[:4]):
                words.append((*(int(int(v) / grow) for v in part[:4]), part[4]))
        if not words and run.stderr:
            log("catch: text reading failed: " + run.stderr.decode("utf-8", "replace").strip()[:200])
        return words
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def _text_colour(img):
    """(name, (r, g, b)) of the letters in a word's box: the commonest bright colour next to the
    dark outline, so the scenery behind the text is mostly ignored."""
    dark = (img.max(axis=2) < 80).astype(np.uint8)
    near = cv2.dilate(dark, np.ones((5, 5), np.uint8)) > 0
    pix = img[near & (img.max(axis=2) > 140)]
    if not len(pix):
        return "unknown", (128, 128, 128)
    keys, counts = np.unique(pix >> 5, axis=0, return_counts=True)
    b, g, r = (int(v) for v in pix[((pix >> 5) == keys[counts.argmax()]).all(axis=1)].mean(axis=0))
    h, sat, _v = (int(v) for v in cv2.cvtColor(np.uint8([[[b, g, r]]]), cv2.COLOR_BGR2HSV)[0, 0])
    if sat < 50:
        name = "white"
    else:
        name = next((n for top, n in ((8, "red"), (23, "orange"), (35, "yellow"), (85, "green"),
                                      (130, "blue"), (155, "purple"), (173, "pink")) if h < top), "red")
    return name, (r, g, b)


def _wiki_fish(page):
    """{fish name: rarity} from the rows of the wiki's fish table."""
    out = {}
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S | re.I):
        cell = re.search(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.S | re.I)
        rarity = re.search(r"rarity-([a-z]+(?:[-_](?:secret|plus))?)", row, re.I)
        if not (cell and rarity):
            continue
        name = re.sub(r"<[^>]+>", " ", cell.group(1))
        name = re.sub(r"rarity-[\w-]+;?", " ", name.replace("&#39;", "'").replace("&amp;", "&"))
        name = " ".join(name.split())
        if name and len(name) < 50:
            out[name] = rarity.group(1).replace("-", " ").replace("_", " ").title()
    return out


def fish_table():
    """The wiki list (kept for a week) plus the user's own fixes in fisch_fish_custom.json."""
    def read(path):
        try:
            with open(path, "r", encoding="utf-8-sig") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    path = os.path.join(data_dir(), "fisch_fish.json")
    table = read(path)
    old = not table or time.time() - os.path.getmtime(path) > 7 * 86400
    if old and time.time() - _catch.get("tried", 0) > 600:
        _catch["tried"] = time.time()
        try:
            req = urllib.request.Request(FISH_WIKI_URL, headers={"User-Agent": "Mozilla/5.0 ymir-macro"})
            with urllib.request.urlopen(req, timeout=20) as page:
                fresh = _wiki_fish(page.read().decode("utf-8", "replace"))
            if len(fresh) < 100:
                raise ValueError(f"only {len(fresh)} fish found on the page")
            table = fresh
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(table, fh, indent=1)
            log(f"catch: fish list updated ({len(table)} fish)")
        except (OSError, ValueError) as e:
            log(f"catch: couldn't get the fish list: {e}")
    return {**table, **read(os.path.join(data_dir(), "fisch_fish_custom.json"))}


def rarity_by_name(fish, table):
    """Rarity for a name as read, or None. Mutations come first ("Shiny Big Floppy"), so the
    longest ending of the name that is in the list wins; small reading mistakes are forgiven."""
    known = {k.lower(): v for k, v in table.items()}
    words = fish.lower().split()
    for i in range(len(words)):
        name = " ".join(words[i:])
        if name in known:
            return known[name]
    for i in range(len(words)):
        close = difflib.get_close_matches(" ".join(words[i:]), list(known), 1, 0.88)
        if close:
            return known[close[0]]
    return None


def rarity_by_gradient(img):
    """Exotic / Secret / Divine Secret from the mix of letter colours in a name, or None."""
    dark = (img.max(axis=2) < 80).astype(np.uint8)
    near = cv2.dilate(dark, np.ones((5, 5), np.uint8)) > 0
    pix = img[near & (img.max(axis=2) > 140)]
    if len(pix) < 40:
        return None
    hue, sat, val = cv2.cvtColor(pix.reshape(-1, 1, 3), cv2.COLOR_BGR2HSV)[:, 0].astype(int).T
    colourful = sat >= 60
    if colourful.mean() > 0.6:
        h = hue[colourful]
        warm = ((h < 25) | (h >= 170)).mean()
        green = ((h >= 35) & (h < 80)).mean()
        cool = ((h >= 80) & (h < 130)).mean()
        if min(warm, green, cool) >= 0.1:                   # rainbow
            return "Exotic"
        if (((h >= 112) & (h < 160)).mean() > 0.85 and np.percentile(val, 75) > 225
                and np.percentile(h, 90) - np.percentile(h, 10) >= 8):     # blue to lilac shimmer
            return "Divine Secret"
    elif (sat < 40).mean() > 0.9:                           # white to grey shimmer
        if (val > 205).mean() >= 0.15 and ((val > 140) & (val < 185)).mean() >= 0.15:
            return "Secret"
    return None


def rarity_by_colour(rgb):
    """Nearest flat rarity colour, or None if none is close."""
    def lab(c):
        return cv2.cvtColor(np.float32([[c]]) / 255, cv2.COLOR_RGB2LAB)[0, 0]

    seen = lab(rgb)
    dist, name = min((float(np.linalg.norm(seen - lab([int(k[i:i + 2], 16) for i in (1, 3, 5)]))), v)
                     for k, v in CATCH_COLOURS.items())
    return name if dist < 18 else None


CATCH_TRAITS = ("shiny", "sparkling")
CATCH_SIZES = ("big", "tiny", "giant")


def _word_colour(img, box):
    """(colour name, rgb) of one word; "gradient" when the letters change colour along it."""
    x, y, w, h = box[:4]
    crop = img[max(0, y - 2):y + h + 2, max(0, x - 2):x + w + 2]
    colour, rgb = _text_colour(crop)
    parts = [_text_colour(c) for c in np.array_split(crop, 3, axis=1) if c.size]
    if any(n != "unknown" and np.abs(np.subtract(c, rgb)).max() > 70 for n, c in parts):
        colour = "gradient"
    return colour, rgb


def _name_start(img, boxes, table):
    """Index of the first word of the fish's name. The message is built as
    [Shiny/Sparkling] [Big/Tiny/Giant] [mutation] name, with the name in one colour."""
    names = [b[4].lower() for b in boxes]
    known = {k.lower() for k in table}
    for i in range(len(names)):             # a name on the wiki list wins (longest first)
        if " ".join(names[i:]) in known:
            return i
    start = len(boxes) - 1
    colour, rgb = _word_colour(img, boxes[start])
    while (colour != "unknown" and start > 0 and names[start - 1] not in CATCH_TRAITS + CATCH_SIZES
           and np.abs(np.subtract(_word_colour(img, boxes[start - 1])[1], rgb)).max() <= 40):
        start -= 1
    return start


def parse_catch(img, words, table=None):
    """What the message says, as a dict, or None."""
    words = sorted(words, key=lambda w: (round((w[1] + w[3] / 2) / 12), w[0]))
    text = " ".join(w[4] for w in words)
    found = CATCH_RE.search(text)
    if not found:
        return None
    first = text[:found.start(1)].count(" ")
    boxes = words[first:first + len(found.group(1).split())]
    start = _name_start(img, boxes, table or {})
    fish = " ".join(b[4] for b in boxes[start:])
    before = [b[4] for b in boxes[:start]]
    traits = [w for w in before if w.lower() in CATCH_TRAITS]
    sizes = [w for w in before if w.lower() in CATCH_SIZES]
    mutation = [w for w in before if w.lower() not in CATCH_TRAITS + CATCH_SIZES]
    colour, rgb = _word_colour(img, boxes[-1])
    name = boxes[start:]                    # a gradient runs across the whole name
    x1, y1 = min(b[0] for b in name), min(b[1] for b in name)
    x2, y2 = max(b[0] + b[2] for b in name), max(b[1] + b[3] for b in name)
    gradient = rarity_by_gradient(img[max(0, y1 - 2):y2 + 2, max(0, x1 - 2):x2 + 2])
    return {"fish": fish, "kg": found.group(2), "colour": colour, "rgb": rgb, "gradient": gradient,
            "traits": ", ".join(traits), "size": " ".join(sizes), "mutation": " ".join(mutation)}


LEVEL_RE = re.compile(r"level\s*[:.]?\s*(\d[\d,]*)", re.I)
LEVEL_EVERY = 60.0          # seconds between looks at the bottom right corner


def screen_box(x, y, w, h):
    """Part of the macro's monitor, given in percent."""
    return {"left": _monitor["left"] + int(_monitor["width"] * x / 100),
            "top": _monitor["top"] + int(_monitor["height"] * y / 100),
            "width": max(1, int(_monitor["width"] * w / 100)),
            "height": max(1, int(_monitor["height"] * h / 100))}


def read_level(box):
    """Background thread: the level only. The money shown under it is never kept or sent."""
    try:
        img = np.array(_thread_sct().grab(box))[:, :, :3]
        found = LEVEL_RE.search(" ".join(w[4] for w in _ocr_words(img)))
        if found and found.group(1) != _catch.get("level"):
            _catch["level"] = found.group(1)
            log(f"level: {found.group(1)}")
    except Exception as e:  # noqa: BLE001  (must never stop the macro)
        log(f"level: {e}")


def check_level():
    """Called at the start of every reel; only looks once in a while."""
    if IS_WIN and time.time() - _catch.get("level_at", 0.0) >= LEVEL_EVERY:
        _catch["level_at"] = time.time()
        threading.Thread(target=read_level, args=(screen_box(80, 75, 20, 25),), daemon=True).start()


# ----- relics: counted from the saved catches, so Reset stats clears them too -----
RELIC_KINDS = ("Enchanted", "Sovereign", "Exalted", "Cosmic", "Empyrean", "Crusted")
def relic_icon(name, size):
    """The relic's logo (images\\fisch\\<kind>_relic.png) as BGRA within size x size, or None."""
    kind = name.split()[0].lower()
    file = f"{'enchanted' if kind == 'enchant' else kind}_relic.png"
    places = [asset_path(os.path.join("fisch", file))]
    places += [os.path.join(base, "images", "fisch", file)
               for base in (app_dir(), getattr(sys, "_MEIPASS", app_dir()))]
    for path in places:
        if os.path.isfile(path):
            img = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_UNCHANGED)
            if img is not None and img.ndim == 3 and img.shape[2] == 4:
                g = size / max(img.shape[:2])
                return cv2.resize(img, None, fx=g, fy=g, interpolation=cv2.INTER_AREA)
    return None


def load_relics():
    """{relic name: how many are in the saved catches}."""
    with _catches_lock:
        try:
            with open(catches_path(), "r", encoding="utf-8-sig") as fh:
                catches = json.load(fh)
        except (OSError, ValueError):       # none yet, or damaged (save_catch keeps a copy)
            return {}
    counts = {}
    for e in catches if isinstance(catches, list) else []:
        if isinstance(e, dict) and e.get("rarity") == "Relic" and str(e.get("fish", "")).endswith("Relic"):
            counts[e["fish"]] = counts.get(e["fish"], 0) + 1
    return counts


def relic_name(fish):
    """'shiny exaited Relic' -> 'Exalted Relic'; None when it isn't a relic."""
    words = fish.strip(" .!").split()
    if not words or not difflib.get_close_matches(words[-1].lower(), ["relic"], 1, 0.8):
        return None
    words = [w for w in words[:-1] if w.lower() not in CATCH_TRAITS + CATCH_SIZES]
    if not words:
        return "Relic"
    kind = words[-1].capitalize()           # anything before the kind is a mutation
    known = set(RELIC_KINDS) | {n.split()[0] for n in load_relics() if " " in n}
    if kind not in known:
        kind = (difflib.get_close_matches(kind, list(known), 1, 0.85) or [kind])[0]
    return f"{kind} Relic"


# ----- every catch with its details, in a file of its own (Reset stats clears it) -----
_catches_lock = threading.Lock()


def catches_path():
    return os.path.join(data_dir(), "fisch_catches.json")


def save_catch(entry):
    with _catches_lock:
        try:
            try:
                with open(catches_path(), "r", encoding="utf-8-sig") as fh:
                    catches = json.load(fh)
                if not isinstance(catches, list):
                    raise ValueError("not a list")
            except FileNotFoundError:
                catches = []
            except ValueError:          # damaged: keep a copy instead of writing over it
                os.replace(catches_path(), catches_path() + ".bad")
                log("catch: fisch_catches.json was damaged, kept as fisch_catches.json.bad")
                catches = []
            catches.append(entry)
            with open(catches_path() + ".tmp", "w", encoding="utf-8") as fh:
                json.dump(catches, fh, indent=1, ensure_ascii=False)
            os.replace(catches_path() + ".tmp", catches_path())
        except OSError as e:
            log(f"catch: could not save it: {e}")


def clear_catches():
    with _catches_lock:
        try:
            os.remove(catches_path())
        except FileNotFoundError:
            pass
        except OSError as e:
            log(f"catch: could not clear the saved catches: {e}")


def read_catch(box):
    """Background thread: wait for the message, then log it and send it to Discord."""
    try:
        for _ in range(4):
            time.sleep(0.5)
            img = np.array(_thread_sct().grab(box))[:, :, :3].copy()
            words = _ocr_words(img)
            if not parse_catch(img, words):
                continue
            table = fish_table()
            got = parse_catch(img, words, table)
            fish, kg, colour, rgb = (got[k] for k in ("fish", "kg", "colour", "rgb"))
            key = f"{fish}|{kg}"
            if key == _catch["seen"][0] and time.time() - _catch["seen"][1] < 12:
                return                      # the message from the previous catch is still up
            _catch["seen"] = (key, time.time())
            rarity = (rarity_by_name(fish, table) or got["gradient"]
                      or (colour != "gradient" and rarity_by_colour(rgb)) or "Unknown")
            if rarity == "Mythic":
                rarity = "Mythical"
            if rarity == "Divine":
                rarity = "Divine Secret"
            relic = relic_name(f"{got['mutation']} {fish}")
            if relic:
                fish, rarity = relic, "Relic"
                got["mutation"] = " ".join(w for w in got["mutation"].split()
                                           if w.lower() not in relic.lower().split())
            fisch_event("catch", fish=fish, kg=kg, rarity=rarity, mutation=got["mutation"])
            save_catch({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "fish": fish,
                        "kg": _kg({"kg": kg}), "rarity": rarity, "mutation": got["mutation"],
                        "size": got["size"], "traits": got["traits"],
                        "colour": "#%02x%02x%02x" % tuple(rgb), "level": _catch.get("level", "")})
            _reel_state.update(result=f"Caught {fish} ({rarity})", result_until=time.time() + 2.0)
            extra = [(label, got[key]) for label, key in
                     (("Mutation", "mutation"), ("Size", "size"), ("Special", "traits")) if got[key]]
            log("".join(f"catch: {label.lower()} {value}; " for label, value in extra) +
                f"catch: {fish}, {kg} kg, {rarity} ({colour} #{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x})")
            if webhook_url():
                embed = {"title": f"Caught: {fish}", "color": rgb[0] << 16 | rgb[1] << 8 | rgb[2],
                         "description": f"**Rarity:** {rarity}\n**Weight:** {kg} kg"}
                for label, value in extra:
                    embed["description"] += f"\n**{label}:** {value}"
                if _catch.get("level"):
                    embed["description"] += f"\n**Current level:** {_catch['level']}"
                ok, msg = post_webhook("", cv2.imencode(".png", img)[1].tobytes(), ping=False, embed=embed)
                if not ok:
                    log(f"Discord: {msg}")
            return
        fisch_event("miss")
        log("catch: no \"You just caught\" message - the fish got away, or it couldn't be read")
    except Exception as e:  # noqa: BLE001  (reading the catch must never stop the macro)
        log(f"catch: {e}")


def _macro_reel(area, start_wait, fish, bars, tol, shake=0.0, cast=0.0):
    """Wait for the bite (tapping Enter every `shake` seconds if set), then steer the bar with a
    PD controller: distance to the fish, damped by how fast the bar closes in on it."""
    cfg = None
    if is_custom(settings.get("family", "")) and custom_macro_is_fisch(settings["family"]):
        cfg = fisch_settings()          # the Macro tab wins over the script
        area = cfg["region"] or area
        start_wait = cfg["wait"]
        shake = max(10.0, cfg["shake_ms"]) / 1000.0 if cfg["nav"] == "Navigation" else 0.0
        cast = cfg["cast"] if cast else 0.0     # only if the script lets reel do the casting
    box = screen_box(*area)
    top = max(0.0, area[1] - 18)        # the "You just caught" message shows just above the region
    cbox = screen_box(20, top, 60, max(1.0, area[1] - top))

    def announce():
        if IS_WIN:
            threading.Thread(target=read_catch, args=(cbox,), daemon=True).start()

    check_level()
    last_w, bar_at = box["width"] * 0.25, 0.0
    bar_x = 0.0
    width = box["width"]
    start = time.time()
    seen = prev = None              # prev = (time, bar centre, fish x)
    target, target_at, jumps = None, 0.0, 0
    bar_v = fish_v = tapped = 0.0
    found = 0
    held = False
    pressed_at = 0.0
    rodtype = cfg["rodtype"] if cfg else "Normal"
    first_x = moved_at = dark_at = None
    changed_at = 0.0
    auto = bool(cfg) and not cfg["region"] and rodtype != ARIA      # no region picked: look for the bar ourselves
    looked_at, candidate = 0.0, None
    lost_saved, lost_saved_at = 0, 0.0
    bar_saved, bar_saved_at = 0, 0.0
    steer_logged = 0.0
    music = NoteChaser() if rodtype == ARIA and cfg["music"] == "On" else None
    zone = screen_box(*note_zone(area)) if music else None
    shapes = load_note_shapes() if music and cfg["detect"] == "Pictures" else []
    _reel_state["notes"] = []

    def hold(want):
        nonlocal held, pressed_at
        # while holding, press again now and then in case the game missed it
        if want != held or (want and time.time() - pressed_at > 0.4):
            (pydirectinput.mouseDown if want else pydirectinput.mouseUp)(button="left")
            held, pressed_at = want, time.time()

    def steer(want):
        """hold() as the chosen rod needs it."""
        nonlocal changed_at
        if rodtype == "Dreambreaker" and ((moved_at and time.time() - moved_at >= 1.4)
                                          or time.time() - start >= 3.1):
            want = not want                     # this rod flips the controls
        if rodtype == "Requiem":                # it ignores quick clicking
            if want != held and time.time() - changed_at < 0.2:
                return
            if want != held:
                changed_at = time.time()
        hold(want)

    frame_at = 0.0
    try:
        if cast:
            _reel_state.update(text="Casting")
            detail("Casting")
            hold(True)
            wait(cast, scan=False)
            hold(False)
            wait(1.0, scan=False)
            start = time.time()
        _reel_state.update(text="Waiting for a bite")
        detail("Waiting for the reel bar")
        waiting_since, shake_looked = time.time(), 0.0
        while True:
            tick()
            fps = settings.get("capture_fps", 0)
            if fps:                     # the chosen limit on screenshots per second
                wait(max(0.0, frame_at + 1.0 / fps - time.time()), scan=False)
                frame_at = time.time()
            now = time.time()
            by_picture = (seen is None and cfg and cfg["detect"] == "Pictures"
                          and image_exists("shake.png"))
            if by_picture and now - shake_looked >= 0.8:      # the person's own picture of the button
                shake_looked = now
                tpl = _macro_image("shake.png")      # several sizes, so its scale need not be exact
                sizes = tuple(n / 20 for n in range(10, 33))        # 0.5x to 1.6x
                match = tpl is not None and best_match_any_size(grab_screen(), tpl, sizes)[0]
                if match and match[2] >= relax(image_conf("shake.png", CUSTOM_IMG_THRESHOLD)):
                    _shake_seen.update(at=time.time(), readable=True)
            elif seen is None and cfg and IS_WIN and not _shake_seen["busy"] and now - shake_looked >= 0.8:
                shake_looked, _shake_seen["busy"] = now, True
                # stops above the reel region, so our own status label is not read
                pic = np.array(_thread_sct().grab(screen_box(10, 8, 80, max(10.0, area[1] - 16))))[:, :, :3]
                threading.Thread(target=look_for_shake, args=(pic,), daemon=True).start()
            last, lost = None, False
            if seen is not None and bar_at:
                lost = now - seen > 0.3                 # out of sight for a while: search everywhere
                drift = bar_v * min(0.08, now - seen)
                last = (bar_x + drift, last_w)
            if auto and seen is None and now - looked_at >= 0.25:
                looked_at = now
                region = find_reel_bar(np.array(_thread_sct().grab(_monitor))[:, :, :3], fish, bars, tol)
                if region and candidate and abs(region[1] - candidate[1]) <= 1.0:   # seen twice
                    box = screen_box(*region)
                    width, last_w, auto = box["width"], box["width"] * 0.25, False
                    cbox = screen_box(20, max(0.0, region[1] - 18), 60, max(1.0, min(18.0, region[1])))
                    log("reel: found the reel bar automatically")
                candidate = region
            shot = np.array(_thread_sct().grab(box))[:, :, :3]
            if rodtype == ARIA:
                hit = _reel_find_aria(shot, last, lost)
                if seen is not None and (hit is None or hit[0] is None) and lost_saved < 20 \
                        and now - lost_saved_at >= 0.5:     # keep a few pictures of misses
                    lost_saved, lost_saved_at = lost_saved + 1, now
                    try:
                        folder = os.path.join(data_dir(), "aria_debug")
                        os.makedirs(folder, exist_ok=True)
                        cv2.imwrite(os.path.join(folder, f"fish_lost_{lost_saved:02d}.png"), shot)
                    except Exception:  # noqa: BLE001
                        pass
            else:
                hit = _reel_find(shot, fish, bars, tol, last, lost)
            if seen is None:        # not biting yet: two good frames in a row start the reel
                if _shake_seen["at"] >= waiting_since:
                    _reel_state.update(text="Shaking" if now - _shake_seen["at"] < 3 else "Waiting for a bite")
                found = found + 1 if hit and hit[0] is not None and hit[2] else 0
                if found >= 2:
                    _reel_state.update(text="Minigame: reeling", result_until=0.0, bite_until=now + 1.0)
                    detail("Reeling")
                    seen = start = now
                # only trusted once the button has been read at least once since the program started
                elif (_shake_seen["readable"] and not found
                      and now - max(_shake_seen["at"], waiting_since) > 7.0):
                    reel_result("Cast failed")
                    log("reel: no shake button and no reel bar - casting again")
                    if cfg["rod"].strip():
                        for _ in range(2):
                            pydirectinput.press(cfg["rod"].strip().lower())
                            wait(0.4, scan=False)
                    return
                elif now - start > start_wait:
                    reel_result("No bite")
                    fisch_event("nobite")
                    log("reel: no bite - check the reel region if this keeps happening")
                    if cfg and cfg["rod"].strip():      # unstick: put the rod away and back
                        for _ in range(2):
                            pydirectinput.press(cfg["rod"].strip().lower())
                            wait(0.4, scan=False)
                    return
                elif shake and not found and now - tapped >= shake:
                    pydirectinput.press("enter")
                    tapped = now
            elif hit is None:
                if rodtype == "Darkheart" and (np.array(_thread_sct().grab(box))[:, :, :3].mean(axis=2)
                                               < 40).mean() >= 0.85:
                    dark_at = dark_at or now
                    if now - dark_at < 4:       # a black flash, not the end of the reel
                        seen = now
                        wait(0.004, scan=False)
                        continue
                hold(False)         # never keep holding blind
                prev = None
                gone = now - seen
                if gone > 3:
                    reel_result("Reel finished")
                    log("reel: finished")
                    announce()
                    return
            else:
                seen = now
                dark_at = None
                raw, centre, bar_w = hit
                bar_w = bar_w or last_w
                last_w = bar_w if not bar_at else 0.9 * last_w + 0.1 * bar_w
                bar_x, bar_at = centre, now
                first_x = centre if first_x is None else first_x
                if not moved_at and abs(centre - first_x) > max(6, width * 0.02):
                    moved_at = now
                _reel_state["hud"] = (centre / width, bar_w / width,
                                      None if raw is None else raw / width, held)
                if rodtype == ARIA and bar_saved < 40 and now - bar_saved_at >= 0.5:
                    bar_saved, bar_saved_at = bar_saved + 1, now   # debug: what is seen as the bar
                    try:
                        folder = os.path.join(data_dir(), "aria_debug")
                        os.makedirs(folder, exist_ok=True)
                        marked = np.ascontiguousarray(shot).copy()
                        for x, colour in ((centre - bar_w / 2, (0, 255, 0)), (centre + bar_w / 2, (0, 255, 0)),
                                          (raw, (0, 0, 255))):
                            if x is not None:
                                x = max(0, min(marked.shape[1] - 1, int(x)))
                                cv2.line(marked, (x, 0), (x, marked.shape[0] - 1), colour, 2)
                        cv2.imwrite(os.path.join(folder, f"bar_{bar_saved:02d}.png"), np.vstack((shot, marked)))
                        log(f"reel debug {bar_saved:02d}: bar {centre / width:.2f} size {bar_w / width:.2f} "
                            f"fish {'-' if raw is None else round(raw / width, 2)} held {held}")
                    except Exception as e:  # noqa: BLE001
                        log(f"reel debug: {e}")
                if raw is not None:
                    # ignore a one or two frame jump of the fish line (flashes, particles)
                    if target is not None and abs(raw - target) > width * 0.25 and jumps < 2:
                        jumps += 1
                    else:
                        if prev and abs(raw - prev[2]) > width * 0.15:
                            prev, fish_v = (prev[0], prev[1], raw), 0.0
                        target, target_at, jumps = raw, now, 0
                if target is not None and now - target_at < 0.45:     # remember a hidden fish briefly
                    aim = target
                    if music and not music.failed:
                        music.judge(now, centre, bar_w, zone["height"])
                        if music.failed:
                            _reel_state["notes"] = []
                    if music and not music.failed:
                        if now - music.looked_at >= 0.04:
                            music.looked_at = now
                            pic = np.array(_thread_sct().grab(zone))[:, :, :3]
                            # Pictures mode (with note pictures there), else by colour
                            found_notes = _match_notes(pic, shapes) if shapes else _find_notes(pic)
                            music.update(found_notes, now, width, zone["height"], target)
                            music.snapshot(pic, found_notes, now)
                            _reel_state["notes"] = [
                                (t["x"] / width, t["y"] / zone["height"], t["w"] / width,
                                 t["h"] / zone["height"], t["vy"] / zone["height"], t["t"])
                                for t in music.falling(width)]
                        aim = music.aim(now, target, bar_w, width, zone["height"])
                    if prev and now > prev[0]:
                        dt, limit = now - prev[0], width * 2.5
                        bar_v += 0.6 * (max(-limit, min(limit, (centre - prev[1]) / dt)) - bar_v)
                        fish_v += 0.6 * (max(-limit, min(limit, (target - prev[2]) / dt)) - fish_v)
                    prev = (now, centre, target)
                    if aim < bar_w / 2:                  # fish at an end: just pin the bar there
                        steer(False)
                    elif aim > width - bar_w / 2:
                        steer(True)
                    else:
                        control = 0.5 * (aim - centre) - 0.28 * (bar_v - (fish_v if aim == target else 0.0))
                        dead = max(2.0, width * 0.005)
                        # on target: tap quickly so the bar hovers instead of drifting
                        steer(control > 0 if abs(control) > dead else now % 0.06 < 0.03)
                    if rodtype == ARIA and now - steer_logged >= 0.2:     # debug: what it decided
                        steer_logged = now
                        side = ("left end" if aim < bar_w / 2 else
                                "right end" if aim > width - bar_w / 2 else "follow")
                        log(f"reel steer: aim {aim / width:.2f} fish {target / width:.2f} "
                            f"bar {centre / width:.2f} size {bar_w / width:.2f} "
                            f"speed {bar_v / width:.2f} {side} held {held}")
                else:
                    hold(False)
                    prev = None
                    _reel_state["notes"] = []
            if seen is not None and now - start > 120:
                reel_result("Gave up (too long)")
                log("reel: gave up after too long")
                return
            wait(0.004, scan=False)
    finally:
        if held:
            pydirectinput.mouseUp(button="left")


def _release_mouse():
    for button in list(_mouse_held):
        try:
            pydirectinput.mouseUp(button=button)
        except Exception:  # noqa: BLE001
            pass
    _mouse_held.clear()


def parse_macro(text):
    """Pseudo-script text -> (meta dict, program, errors).
    program = list of nodes. A repeat node is ("repeat", count or None, [nodes], line); an if node is
    ("if", condition, [nodes when true], [nodes when false], line).
    errors = [(line number, message)] - empty when the script is fine.
    Indentation is optional: only the words on a line matter, never the spaces before them."""
    meta, errors = {}, []
    root = []
    stack = [(root, 0, "root", None)]   # (list the next node goes into, line that opened it, kind, node)
    for no, raw in enumerate(text.splitlines(), 1):
        line = _strip_macro_comment(raw)
        if not line:
            continue
        m = MACRO_HEADER_RE.match(line)
        if m:
            field, value = m.group(1).lower(), m.group(2).strip()
            if field == "type":
                kind = normalize_macro_type(value)
                if kind is None:
                    errors.append((no, f"unknown type '{value}' - use: " + ", ".join(MACRO_TYPES)))
                else:
                    value = kind
            meta[field] = value
            continue
        parts = line.split()
        call = MACRO_CALL_RE.match(line)            # stop()
        if call:
            cmd, args = call.group(1).lower(), []
        else:
            cmd, args = parts[0].lower(), parts[1:]
        try:
            if cmd == "repeat":
                _macro_args(cmd, args, 0, 1, "repeat [TIMES]  ...  end")
                times = _macro_int(args[0], "times", 1, 100000) if args else None     # None = forever
                if len(stack) > MACRO_MAX_DEPTH:
                    raise MacroSyntaxError(f"blocks are nested more than {MACRO_MAX_DEPTH} deep")
                node = ("repeat", times, [], no)
                stack[-1][0].append(node)
                stack.append((node[2], no, "repeat", node))
            elif cmd == "initial":
                _macro_args(cmd, args, 0, 0, "initial  ...  end")
                if len(stack) > MACRO_MAX_DEPTH:
                    raise MacroSyntaxError(f"blocks are nested more than {MACRO_MAX_DEPTH} deep")
                node = ("initial", None, [], no)
                stack[-1][0].append(node)
                stack.append((node[2], no, "initial", node))
            elif cmd == "step":
                name = line.split(None, 1)[1].strip() if args else ""
                node = ("step", name, [], no)
                stack[-1][0].append(node)
                stack.append((node[2], no, "step", node))
                if not name:
                    raise MacroSyntaxError("'step' needs a name:  step NAME  ...  end")
            elif cmd == "if":
                err = None
                try:
                    cond = _parse_condition(args)
                except MacroSyntaxError as e:
                    cond, err = None, e         # still opens a block, so its 'end' isn't a second error
                if len(stack) > MACRO_MAX_DEPTH and err is None:
                    err = MacroSyntaxError(f"blocks are nested more than {MACRO_MAX_DEPTH} deep")
                node = ("if", cond, [], [], no)
                stack[-1][0].append(node)
                stack.append((node[2], no, "if", node))
                if err is not None:
                    raise err
            elif cmd == "listen":
                words, opts = split_listen_args(args)
                err, cond, every, cooldown = None, None, 1.0, 5.0
                try:
                    if any(k in ("listen", "together") for _b, _o, k, _n in stack):
                        raise MacroSyntaxError("'listen' can't be inside another 'listen' or a 'together'")
                    if len(stack) > MACRO_MAX_DEPTH:
                        raise MacroSyntaxError(f"blocks are nested more than {MACRO_MAX_DEPTH} deep")
                    cond = _parse_condition(words)
                    every = _macro_num(opts.get("every", "1"), "every", 0.2)
                    cooldown = _macro_num(opts.get("cooldown", "5"), "cooldown")
                except MacroSyntaxError as e:
                    err = e                     # still opens a block, so its 'end' isn't a second error
                node = ("listen", cond, [], every, cooldown, no)
                stack[-1][0].append(node)
                stack.append((node[2], no, "listen", node))
                if err is not None:
                    raise err
            elif cmd == "together":
                _macro_args(cmd, args, 0, 1, "together [all|main]  ...  also [SECONDS]  ...  end")
                mode = args[0].lower() if args else "all"
                if mode not in ("all", "main"):
                    raise MacroSyntaxError("'together' can end when 'all' lanes are finished or "
                                           "when the first ('main') lane is - not '" + args[0] + "'")
                if len(stack) > MACRO_MAX_DEPTH:
                    raise MacroSyntaxError(f"blocks are nested more than {MACRO_MAX_DEPTH} deep")
                lane = [0.0, []]
                node = ("together", mode, [lane], no)
                stack[-1][0].append(node)
                stack.append((lane[1], no, "together", node))
            elif cmd == "schedule":
                _macro_args(cmd, args, 1, 2, "schedule interval|clock [HOURS]  ...  end")
                mode, hours, err = args[0].lower(), 1.0, None
                try:
                    if mode not in ("interval", "clock"):
                        raise MacroSyntaxError("'schedule' takes interval or clock")
                    if len(args) == 2:
                        hours = _macro_num(args[1], "hours", 0.01, 24)
                except MacroSyntaxError as e:
                    err = e
                node = ("schedule", mode, [], hours, no)
                stack[-1][0].append(node)
                stack.append((node[2], no, "schedule", node))
                if err is not None:
                    raise err
            elif cmd == "also":
                _macro_args(cmd, args, 0, 1, "also [SECONDS]   (seconds after the 'together' started)")
                if stack[-1][2] != "together":
                    raise MacroSyntaxError("'also' without a 'together' above it")
                _body, opened, _kind, node = stack[-1]
                if len(node[2]) >= MACRO_MAX_LANES:
                    raise MacroSyntaxError(f"a 'together' can run at most {MACRO_MAX_LANES} lanes at once")
                lane = [_macro_num(args[0], "seconds") if args else 0.0, []]
                node[2].append(lane)
                stack[-1] = (lane[1], opened, "together", node)
            elif cmd == "else":
                _macro_args(cmd, args, 0, 0, "else   (on its own line)")
                if stack[-1][2] == "else":
                    raise MacroSyntaxError("this 'if' already has an 'else'")
                if stack[-1][2] != "if":
                    raise MacroSyntaxError("'else' without an 'if' above it")
                _body, opened, _kind, node = stack[-1]
                stack[-1] = (node[3], opened, "else", node)
            elif cmd == "end":
                _macro_args(cmd, args, 0, 0, "end   (on its own line)")
                if len(stack) == 1:
                    raise MacroSyntaxError("'end' without an 'if' or 'repeat' above it")
                stack.pop()
            else:
                parsed = _parse_macro_command(cmd, args, line)
                stack[-1][0].append(parsed + (no,))
        except MacroSyntaxError as e:
            errors.append((no, str(e)))
    for _body, opened, kind, _node in stack[1:]:
        errors.append((opened, f"'{'if' if kind == 'else' else kind}' is never closed with 'end'"))
    return meta, root, sorted(errors)


def count_macro_nodes(nodes):
    total = 0
    for n in nodes:
        total += 1
        if n[0] in ("repeat", "listen", "step", "initial", "schedule"):
            total += count_macro_nodes(n[2])
        elif n[0] == "if":
            total += count_macro_nodes(n[2]) + count_macro_nodes(n[3])
        elif n[0] == "together":
            total += sum(count_macro_nodes(lane[1]) for lane in n[2])
    return total


def estimate_nodes(nodes):
    """(seconds, exact): about how long a parsed script takes - waits, holds, spams ... added up.
    exact is False when part of it has no fixed length (repeat forever, looking for pictures ...). Used for the timeline of 'together' blocks."""
    total, exact = 0.0, True
    for n in nodes:
        op = n[0]
        if op == "wait":
            total += (n[1] + n[2]) / 2
        elif op in ("hold", "spam"):
            total += n[2]
        elif op == "spamclick":
            total += n[1]
        elif op in ("press", "doubletap"):
            total += 0.15
        elif op == "recplay":
            total += n[1][-1][0] / 1000.0
        elif op == "reel":
            exact = False
        elif op == "imgclick":
            total += n[2]
            exact = False
        elif op == "if":
            a, ea = estimate_nodes(n[2])
            b, eb = estimate_nodes(n[3])
            total += max(a, b)
            exact = exact and ea and eb and abs(a - b) < 0.01
        elif op == "repeat":
            if n[1] is None:
                exact = False
            else:
                sec, ex = estimate_nodes(n[2])
                total += sec * n[1]
                exact = exact and ex
        elif op == "step":
            sec, ex = estimate_nodes(n[2])
            total += sec
            exact = exact and ex
        elif op == "together":
            info = together_timeline(n)
            total += info["total"]
            exact = exact and info["exact"]
        elif op in ("stop", "listen", "schedule", "waitgone"):
            exact = False
    return total, exact


def together_timeline(node):
    """A parsed 'together' node -> {'mode', 'lanes': [(start, length, exact)], 'total', 'exact',
    'overlap'} where overlap = seconds in which two or more lanes run at once."""
    lanes = []
    for delay, body in node[2]:
        sec, ex = estimate_nodes(body)
        lanes.append((delay, sec, ex))
    if node[1] == "main" and lanes:
        total = lanes[0][0] + lanes[0][1]
        spans = [(d, min(d + s, total)) for d, s, _e in lanes if d < total]
    else:
        total = max([d + s for d, s, _e in lanes] or [0.0])
        spans = [(d, d + s) for d, s, _e in lanes]
    points = sorted({p for sp in spans for p in sp})
    overlap = 0.0
    for a, b in zip(points, points[1:]):
        if sum(1 for x, y in spans if x <= a and y >= b) >= 2:
            overlap += b - a
    return {"mode": node[1], "lanes": lanes, "total": total, "overlap": overlap,
            "exact": all(e for _d, _s, e in lanes)}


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
    stamp += (round(_scale, 3),)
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
            jit = max(1, int(min(tw, th) * _scale)) // 6
            x = _monitor["left"] + int(cx * _scale) + random.randint(-jit, jit)
            y = _monitor["top"] + int(cy * _scale) + random.randint(-jit, jit)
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


# ----- popup guard: rare "are you still playing?" style windows -----
# Any picture in asset_override whose name starts with "popup" (popup_afk.png, popup_ok.png ...) is
# the button of such a window. Whenever it is on screen - during any macro, built-in or your own -
# the macro clicks it and carries on. It runs inside tick() (the macro thread), so it never sends
# input at the same time as the macro does, and it costs nothing when you added no popup pictures.
POPUP_PREFIX = "popup"
POPUP_CHECK_INTERVAL = 1.5      # seconds between two looks at the screen
POPUP_COOLDOWN = 5.0            # the same popup is not clicked again for this long
_popup = {"next": 0.0, "busy": False, "list": [], "list_t": 0.0, "clicked": {}}


def popup_names():
    """The popup pictures in asset_override (re-read every few seconds)."""
    now = time.time()
    if now - _popup["list_t"] > 3.0:
        _popup["list_t"] = now
        names = []
        try:
            for f in sorted(os.listdir(override_dir()), key=str.lower):
                if (f.lower().startswith(POPUP_PREFIX) and f.lower().endswith(MACRO_IMG_EXTS)
                        and os.path.isfile(os.path.join(override_dir(), f))):
                    names.append(f)
        except OSError:
            pass
        _popup["list"] = names
    return _popup["list"]


def popup_guard():
    """Look for a popup button now and then and click it. Called from tick()."""
    if _popup["busy"]:
        return
    now = time.time()
    if now < _popup["next"]:
        return
    _popup["next"] = now + POPUP_CHECK_INTERVAL
    names = popup_names()
    if not names:
        return
    _popup["busy"] = True
    try:
        screen = grab_screen()
        for name in names:
            if now - _popup["clicked"].get(name, 0.0) < POPUP_COOLDOWN:
                continue
            hit = _macro_find(name, screen)
            if not hit:
                continue
            cx, cy, _score, tw, th = hit
            jit = max(1, int(min(tw, th) * _scale)) // 6
            x = _monitor["left"] + int(cx * _scale) + random.randint(-jit, jit)
            y = _monitor["top"] + int(cy * _scale) + random.randint(-jit, jit)
            _popup["clicked"][name] = time.time()
            log(f"Popup guard: {name} is on screen - clicking it")
            _macro_click(x, y, "left")
            time.sleep(0.15)
            _macro_click(x, y, "left")      # a second click, in case the first only focused the window
            break
    finally:
        _popup["busy"] = False


# ----- listeners: 'listen find x.png' ... 'end' -----
_listeners = {}                 # script line -> listener, active until the current run ends
_listen = {"busy": False}       # True while a listener body or a 'together' block runs
_listen_rest = {}               # script line -> time before which it stays quiet (across runs)


def add_listener(node):
    _op, cond, body, every, cooldown, line = node
    if line not in _listeners:
        _listeners[line] = {"cond": cond, "body": body, "every": every, "cooldown": cooldown,
                            "next": _listen_rest.get(line, 0.0)}
        log(f"Listener on line {line} is on")


def listener_check():
    """Run the body of every listener whose condition is true. Macro thread only (from tick()),
    so it never sends input at the same time as the macro. Returns the seconds the bodies took."""
    if _listen["busy"] or not _listeners:
        return 0.0
    spent, shot = 0.0, [None]
    for line, item in list(_listeners.items()):
        now = time.time()
        if now < item["next"]:
            continue
        item["next"] = now + item["every"]
        _listen["busy"] = True
        try:
            if not _macro_eval(item["cond"], shot):
                continue
            log(f"Listener on line {line} triggered")
            run_macro_nodes(item["body"])
            shot = [None]               # the screen has changed
            item["next"] = _listen_rest[line] = time.time() + max(item["cooldown"], item["every"])
            spent += time.time() - now
        finally:
            _listen["busy"] = False
    return spent


_discord_gate = threading.Lock()    # one Discord message at a time, a little apart (rate limit)
_discord_last = [0.0]
_discord_warned = [False]


def discord_fill(text):
    """{runs} {time} in a Discord block's text."""
    values = {"{time}": time.strftime("%H:%M"), "{runs}": stats["runs"], "{errors}": stats["errors"]}
    for k, v in values.items():
        text = text.replace(k, str(v))
    return text


def macro_discord(node, test=False):
    """discord / discordshot / discordembed: send it in the background through the webhook (or bot)
    from Settings. Never slows the macro down; if Discord is not set up it logs that once."""
    if not webhook_url():
        if test or not _discord_warned[0]:
            _discord_warned[0] = True
            log("Discord block skipped: no webhook (or bot) is set up in Settings > Discord")
        return False
    op = node[0]
    ping = bool(node[4] if op == "discordembed" else node[2])   # (the line number is appended after them)
    text, embed, png = "", None, None
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    want_shot = False
    if op == "discordembed" and node[5]:
        text, embed, want_shot = build_embed_payload(node[5])
        if test and want_shot and len(embed) <= 2:     # nothing else to show in a test
            embed["description"] = "(the screenshot goes here)"
    elif op == "discordembed":
        embed = {"title": discord_fill(node[1])[:250], "color": node[3], "timestamp": stamp}
        if node[2]:
            embed["description"] = discord_fill(node[2])[:3900]
    elif op == "discordshot":
        embed = {"description": discord_fill(node[1])[:3900], "color": DISCORD_COLORS["blue"],
                 "timestamp": stamp}
        want_shot = True
    else:
        text = discord_fill(node[1])[:1900]
    if want_shot and not test:
        try:
            png = cv2.imencode(".png", grab_screen())[1].tobytes()
        except Exception as e:  # noqa: BLE001
            log(f"Discord: no screenshot ({type(e).__name__}: {e})")

    def work():
        with _discord_gate:
            gap = 0.7 - (time.time() - _discord_last[0])
            if gap > 0:
                time.sleep(gap)
            ok, msg = post_webhook(text, png=png, ping=ping, embed=embed)
            _discord_last[0] = time.time()
        if not ok:
            log(f"Discord: {msg}")
    threading.Thread(target=work, daemon=True).start()
    return True


_lane = threading.local()           # .abort = the Event of a lane thread (set only inside 'together')
_lane_sct = threading.local()       # a lane's own screen grabber (mss is not shared between threads)
_input_lock = threading.RLock()     # mouse actions of different lanes never interleave


def lane_tick():
    """tick() for a lane thread: only stop / pause / 'the block was cancelled'. Everything else
    (retry button, failsafe, popups) stays with the macro thread, which is waiting for the lanes."""
    if state["quit"]:
        raise SystemExit
    while state["paused"]:
        if state["quit"]:
            raise SystemExit
        time.sleep(0.1)
    ev = getattr(_lane, "abort", None)
    if ev is not None and ev.is_set():
        raise SystemExit


def run_together(mode, lanes):
    """Run the lanes of a 'together' block at the same time. Lane N starts `delay` seconds after
    the block started (how much the lanes overlap). mode 'all' = done when every lane is done,
    'main' = done when the first lane is (the others are cancelled)."""
    abort = threading.Event()
    errors = []

    def lane_main(delay, body):
        _lane.abort = abort
        try:
            if delay > 0:
                wait(delay, scan=False)
            run_macro_nodes(body)
        except SystemExit:
            pass
        except BaseException as e:  # noqa: BLE001
            errors.append(e)
            abort.set()
        finally:
            sct = getattr(_lane_sct, "s", None)
            if sct is not None:
                try:
                    sct.close()
                except Exception:  # noqa: BLE001
                    pass
                _lane_sct.s = None

    threads = [threading.Thread(target=lane_main, args=(lane[0], lane[1]), daemon=True)
               for lane in lanes]
    log(f"Macro: running {len(threads)} lanes together" + (" (ends with the first lane)" if mode == "main" else ""))
    was_busy, _listen["busy"] = _listen["busy"], True    # listeners wait while lanes send input
    for t in threads:
        t.start()
    try:
        while True:
            done = (not threads[0].is_alive()) if mode == "main" else not any(t.is_alive() for t in threads)
            if done:
                break
            tick()                          # stop / pause / retry button / failsafe, on the macro thread
            time.sleep(0.03)
    except BaseException:
        abort.set()
        for t in threads:
            t.join(3.0)
        raise
    finally:
        _listen["busy"] = was_busy
    abort.set()
    for t in threads:
        t.join(3.0)
    if state["quit"]:
        raise SystemExit
    if errors:
        raise errors[0]


MINI_MAX_SEGMENTS = 24      # more blocks than this: the mini bar becomes one continuous bar
_progress = {"nodes": None, "total": 0, "rec": False, "sent": 0.0}


def progress_start(program):
    """Pick what the mini bar follows: the macro's blocks (looking inside a lone repeat / step
    around everything), or the playing time of a recording."""
    nodes = program
    while True:
        blocks = [n for n in nodes if n[0] != "listen"]
        if len(blocks) != 1 or blocks[0][0] not in ("repeat", "step"):
            break
        nodes = blocks[0][2]
    rec = len(blocks) == 1 and blocks[0][0] == "recplay"
    _progress.update(nodes=None if rec else nodes, total=0 if rec else len(blocks), rec=rec, sent=0.0)
    ev.put(("progress", (0 if rec else len(blocks), 0, 0.0,
                         "Recording" if rec else "Starting")))


def progress_block(index, op):
    total = _progress["total"]
    name = BLOCK_LABELS.get("rec" if op == "recplay" else op, op)
    ev.put(("progress", (total, index, index / total, f"Block {index + 1} of {total}  -  {name}")))


def progress_rec(fraction):
    now = time.perf_counter()
    if _progress["rec"] and now - _progress["sent"] >= 0.08:
        _progress["sent"] = now
        ev.put(("progress", (0, 0, min(1.0, fraction), "Recording")))


_initial_ran = set()        # line numbers of "initial" blocks already played since Start


_schedules = {}             # line of a "schedule" block -> (Start time, when it is next due)


def schedule_due(mode, hours, line):
    """interval: on the hours of the wall clock.  clock: every N hours of run time."""
    now, step = time.time(), hours * 3600.0
    born = report["t0"]
    seen = _schedules.get(line)
    local = now + time.localtime(now).tm_gmtoff
    if seen is None or seen[0] != born:
        due = (local // step + 1) * step - (local - now) if mode == "interval" else (born or now) + step
        _schedules[line] = (born, due)
        return False
    due = seen[1]
    if now < due:
        return False
    while due <= now:
        due += step
    _schedules[line] = (born, due)
    return True


def macro_wait_gone(name):
    """Wait until the picture has been off the screen for three looks in a row."""
    misses = 0
    while misses < 3:
        wait(0.5)
        misses = 0 if _macro_find(name, grab_screen()) else misses + 1


def macro_graph(title):
    if not webhook_url():
        log("Discord graph skipped: no webhook (or bot) is set up in Settings > Discord")
        return

    def work():
        try:
            ok, msg = send_stats_graph(title, partial=True)
            log("Discord: stats graph sent" if ok else f"Discord: {msg}")
        except Exception as e:  # noqa: BLE001
            log(f"Discord: could not build the graph: {type(e).__name__}: {e}")
    threading.Thread(target=work, daemon=True).start()


def run_macro_nodes(nodes):
    tracked = nodes is _progress["nodes"]
    index = 0
    for node in nodes:
        if _listeners:
            tick()
        op = node[0]
        if tracked and op != "listen":
            progress_block(index, op)
            index += 1
        if op == "listen":
            add_listener(node)
        elif op == "press":
            tap(node[1])
        elif op == "doubletap":
            double_tap(node[1])
        elif op == "down":
            pydirectinput.keyDown(node[1])
            _custom_held.add(node[1])
        elif op == "up":
            pydirectinput.keyUp(node[1])
            _custom_held.discard(node[1])
        elif op == "hold":
            pydirectinput.keyDown(node[1])
            try:
                wait(node[2])
            finally:
                pydirectinput.keyUp(node[1])
        elif op == "wait":
            secs = random.uniform(node[1], node[2]) if node[2] > node[1] else node[1]
            detail(f"Waiting {secs:.1f}s")
            wait(secs)
        elif op == "spam":
            spam_key_for(node[1], node[2], node[3], node[4])
        elif op == "click":
            _macro_click(node[1], node[2], node[3])
        elif op == "spamclick":
            _macro_spamclick(node[1], node[2], node[3], node[4], node[5])
        elif op == "imgclick":
            _macro_imgclick(node[1], node[2], node[3])
        elif op == "mousedown":
            pydirectinput.mouseDown(button=node[1])
            _mouse_held.add(node[1])
        elif op == "mouseup":
            pydirectinput.mouseUp(button=node[1])
            _mouse_held.discard(node[1])
        elif op == "reel":
            _macro_reel(*node[1:-1])        # the last item is the line number
        elif op == "if":
            tick()                              # stop / pause work even in a tight loop of ifs
            run_macro_nodes(node[2] if _macro_eval(node[1], [None]) else node[3])
        elif op == "stop":
            log("Macro: stop() - stopping")
            request_stop()
            raise SystemExit
        elif op in ("addrun", "adderror"):
            stats["runs" if op == "addrun" else "errors"] += 1
            push_stats()
        elif op == "resettime":
            ev.put(("run_started",))           # "Last run" counts from 0 again
        elif op in ("runsname", "errorsname"):
            key = "runs" if op == "runsname" else "errors"
            stat_names[key] = node[1].strip()[:12] or STAT_NAMES[key]
            ev.put(("stat_names",))
        elif op == "schedule":
            if schedule_due(node[1], node[3], node[4]):
                run_macro_nodes(node[2])
        elif op == "waitgone":
            macro_wait_gone(node[1])
        elif op == "discordgraph":
            macro_graph(node[1])
        elif op == "move":
            pydirectinput.moveTo(node[1], node[2])
        elif op == "moverel":
            _macro_mouse_rel(node[1], node[2])
        elif op == "log":
            log(node[1])
        elif op == "step":
            if node[1] in _macro_steps:
                set_step(_macro_steps.index(node[1]))
            log(f"Step: {node[1]}")
            run_macro_nodes(node[2])
        elif op == "action":
            show(node[1], node[2])
        elif op == "loot":
            ev.put(("loot", node[1], node[2], node[3], node[4]))
            outline_loot(node[1], node[3])
        elif op == "status":
            show(node[1])
        elif op in ("discord", "discordshot", "discordembed"):
            macro_discord(node)
        elif op == "together":
            run_together(node[1], node[2])
        elif op == "recplay":
            play_rec(node[1], node[2])
        elif op == "initial":
            if node[3] not in _initial_ran:
                run_macro_nodes(node[2])
                _initial_ran.add(node[3])
        elif op == "repeat":
            if node[1] is None:             # no number: forever (until you press Stop)
                while True:
                    run_macro_nodes(node[2])
                    wait(0.02)              # never a hot loop, even with an empty body
            else:
                for _ in range(node[1]):
                    run_macro_nodes(node[2])


def load_macro_program(key):
    """Read + parse the picked macro. Returns (title, run mode, program). Raises RuntimeError."""
    _pack["run"] = pack_dir(key) if is_custom(key) else None
    if is_rec(key):                     # a .rec recording: one 'recplay' block
        title = os.path.splitext(rec_filename(key))[0]
        events = read_rec_file(rec_path(key))
        return title, DEFAULT_MACRO_TYPE, [("recplay", events, title)]
    try:
        with open(custom_path(key), "r", encoding="utf-8-sig") as fh:
            text = fh.read()
    except (OSError, UnicodeDecodeError) as e:
        raise RuntimeError(f"macro '{custom_filename(key)}' could not be read: {e}")
    meta, program, errors = parse_macro(text)
    title = meta.get("name") or os.path.splitext(custom_filename(key))[0]
    if errors:
        for no, msg in errors[:8]:
            log(f"{title}: line {no}: {msg}")
        raise RuntimeError(f"macro '{title}' has {len(errors)} error(s) - fix it in "
                           "Settings > Macros (the Edit button next to the dropdown)")
    mode = normalize_macro_type(meta.get("type")) or DEFAULT_MACRO_TYPE
    return title, mode, program


def run_macro_once(title, program):
    """One run of the macro. Keys it left pressed with "down" are released afterwards."""
    _macro_img_cache.clear()
    _macro_img_warned.clear()
    _listeners.clear()
    _listen["busy"] = False
    progress_start(program)
    try:
        run_macro_nodes(program)
        total = _progress["total"]
        ev.put(("progress", (total, total, 1.0, "Run finished")))
    finally:
        _listeners.clear()
        for k in list(_custom_held):        # a macro that pressed "down" and never "up"
            try:
                pydirectinput.keyUp(k)
            except Exception:  # noqa: BLE001
                pass
        _custom_held.clear()
        _release_mouse()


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
            if name is not None and not resolve_macro_key(name):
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
    path = os.path.abspath(path)
    name = os.path.basename(path)
    if os.path.dirname(path) not in [os.path.abspath(f) for f in rec_folders()]:
        base, ext = os.path.splitext(name)
        target, n = os.path.join(rec_dir(), name), 2
        while os.path.exists(target):
            target = os.path.join(rec_dir(), f"{base} ({n}){ext}")
            n += 1
        try:
            shutil.copyfile(path, target)
        except OSError as e:
            raise RuntimeError(f"could not copy the recording: {e}")
        name = os.path.basename(target)
    read_rec_file(rec_path(REC_PREFIX + name))              # raises when it is not a .rec
    return name


def play_rec(events, title=""):
    """Plays one .rec recording: every move, click and key press again, with its original timing.
    Stop / Pause work the whole time; whatever is still held down at the end is let go."""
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
                    progress_rec((time.perf_counter() - start) * 1000 / events[-1][0])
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
        global _recording
        _recording = True

    def begin(self):
        self.t0 = time.perf_counter()

    def stop(self):
        global _recording
        _recording = False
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
        if name == RECORD_KEY.lower():
            self.stop_requested = True
            return
        if name in (START_KEY.lower(), PAUSE_KEY.lower()):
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
        global _recording
        _recording = True
        self._stop.clear()
        self._thread = threading.Thread(target=self._poll, daemon=True)
        self._thread.start()

    def begin(self):
        self._tick0 = ctypes.windll.kernel32.GetTickCount() if IS_WIN else 0
        self.t0 = time.perf_counter()

    def stop(self):
        global _recording
        _recording = False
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
        skip = {v for v in (hotkey_vk(START_KEY), hotkey_vk(PAUSE_KEY)) if v}
        quit_vk = hotkey_vk(RECORD_KEY)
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


# --------------------------- Discord webhook ----------------------------
DISCORD_API = "https://discord.com/api/v10"


def bot_ready():
    """True when bot mode is on and the token / channel ID look usable."""
    wh = settings["webhook"]
    return bool(wh["use_bot"] and len(wh["bot_token"].strip()) >= 30
                and wh["channel_id"].strip().isdigit())


def webhook_url():
    """Where messages are sent: the bot's channel (bot mode) or the webhook URL. '' = Discord is off.
    (The name is kept: every "is Discord on?" check in the macro uses it.)"""
    wh = settings["webhook"]
    if not wh["enabled"]:
        return ""
    if wh["use_bot"]:
        return f"{DISCORD_API}/channels/{wh['channel_id'].strip()}/messages" if bot_ready() else ""
    url = wh["url"].strip()
    return url if url.startswith("https://") and "/api/webhooks/" in url else ""


def graph_channel_id():
    """The bot's separate channel for stats graphs. '' = none (webhook mode, empty or not a number)."""
    wh = settings["webhook"]
    cid = wh["graph_channel_id"].strip()
    return cid if wh["use_bot"] and cid.isdigit() else ""


def mention_id():
    wh = settings["webhook"]
    uid = wh["user_id"].strip()
    return uid if wh["mention"] and uid.isdigit() else ""


def post_webhook(text, png=None, ping=True, title="ymir", embed=None, channel=""):
    """Send one message (optionally with a PNG picture). Blocks; returns (ok, message).
    channel = bot mode only: post in this channel ID instead of the main one."""
    url = webhook_url()
    if url and channel and settings["webhook"]["use_bot"]:
        url = f"{DISCORD_API}/channels/{channel}/messages"
    if not url:
        if not settings["webhook"]["enabled"]:
            return False, "Discord is turned off"
        if settings["webhook"]["use_bot"]:
            return False, "The bot token or the channel ID is missing / not valid"
        return False, "No valid webhook URL (it starts with https://discord.com/api/webhooks/)"
    uid = mention_id() if ping else ""
    payload = {"content": f"<@{uid}> {text}" if uid else text,
               "allowed_mentions": {"users": [uid]} if uid else {"parse": []}}
    if embed is not None:
        payload["embeds"] = [embed]
    if png is None:
        body = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json"}
    else:
        base = embed if embed is not None else {"title": title, "color": 0x3B82F6}
        payload["embeds"] = [dict(base, image={"url": "attachment://stats.png"})]
        boundary = uuid.uuid4().hex
        body = b"".join([
            (f"--{boundary}\r\n"
             'Content-Disposition: form-data; name="payload_json"\r\n'
             "Content-Type: application/json\r\n\r\n").encode(),
            json.dumps(payload).encode("utf-8"), b"\r\n",
            (f"--{boundary}\r\n"
             'Content-Disposition: form-data; name="files[0]"; filename="stats.png"\r\n'
             "Content-Type: image/png\r\n\r\n").encode(),
            png, b"\r\n",
            f"--{boundary}--\r\n".encode(),
        ])
        headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
    headers["User-Agent"] = "ymir-macro/1.0"   # Discord rejects the default python user agent
    if settings["webhook"]["use_bot"]:
        headers["Authorization"] = "Bot " + settings["webhook"]["bot_token"].strip()
    try:
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=WEBHOOK_TIMEOUT):
            return True, "Sent"
    except urllib.error.HTTPError as e:
        if settings["webhook"]["use_bot"] and e.code in (401, 403, 404):
            where = "graph channel" if channel else "channel"
            return False, {401: "Discord rejected the bot token (401)",
                           403: f"The bot can't write in that {where} (403): give it View Channel, "
                                "Send Messages and Attach Files",
                           404: f"The {where} was not found (404): check its ID"}[e.code]
        return False, f"Discord answered {e.code} {e.reason}"
    except (urllib.error.URLError, OSError, ValueError) as e:
        return False, f"Could not reach Discord: {e}"


def notify_async(text):
    """Send a webhook message in the background (never slows the macro down)."""
    if not webhook_url():
        return

    def work():
        ok, msg = post_webhook(text)
        if not ok:
            log(f"Discord: {msg}")
    threading.Thread(target=work, daemon=True).start()


# ------------------------- Discord bot: !commands -------------------------
# The bot reads the channel with plain HTTPS requests (no extra library): every BOT_POLL_SECONDS it
# asks for the messages that are newer than the last one it has seen. Needs "Message Content Intent"
# turned on for the bot in the Discord developer portal. Only the user IDs typed in Settings may use it.
BOT_PREFIX = "!"
BOT_POLL_SECONDS = 2.0
BOT_COMMANDS_TEXT = "!start  !pause  !resume  !stop  !screenshot  !stats  !status  !help"
_bot = {"stop": None, "sig": None}


def bot_allowed_ids():
    """The Discord user IDs that may give commands (the User ID box; several separated by commas)."""
    raw = settings["webhook"]["user_id"]
    return {p for p in re.split(r"[,\s]+", raw.strip()) if p.isdigit()}


def _bot_api_get(path, token):
    req = urllib.request.Request(DISCORD_API + path, method="GET", headers={
        "Authorization": "Bot " + token, "User-Agent": "ymir-macro/1.0"})
    with urllib.request.urlopen(req, timeout=WEBHOOK_TIMEOUT) as r:
        return json.loads(r.read().decode("utf-8") or "[]")


def _bot_say(text, png=None, title="ymir"):
    ok, msg = post_webhook(text, png=png, ping=False, title=title)
    if not ok:
        log(f"Discord bot: {msg}")


def _bot_status_text():
    if not running():
        phase = "Not running"
    elif state["quit"]:
        phase = "Stopping"
    elif state["paused"]:
        phase = "Paused"
    else:
        phase = str(state["phase_status"]).capitalize()
    return f"{phase}  -  runs: {stats['runs']}, errors: {stats['errors']}"


def _bot_run(cmd):
    """Run one command (in its own thread, so a slow screenshot never blocks the listener)."""
    try:
        if cmd == "start":
            if running() and not state["quit"]:
                request_start()
                _bot_say("The macro is already running. " + _bot_status_text())
            else:
                request_start()
                _bot_say("Starting the macro...")
        elif cmd == "pause":
            if not running():
                _bot_say("The macro isn't running.")
            else:
                toggle_pause()
                _bot_say("Paused." if state["paused"] else "Resumed.")
        elif cmd == "resume":
            if running() and state["paused"]:
                toggle_pause()
                _bot_say("Resumed.")
            else:
                _bot_say("The macro isn't paused.")
        elif cmd == "stop":
            if running():
                request_stop()
                _bot_say("Stopping the macro...")
            else:
                _bot_say("The macro isn't running.")
        elif cmd in ("screenshot", "ss", "screen"):
            png = cv2.imencode(".png", grab_monitor())[1].tobytes()
            _bot_say("", png=png, title="Screenshot")
        elif cmd in ("stats", "graph"):
            ok, msg = send_stats_graph("Stats", partial=True)
            other = graph_channel_id()
            if not ok:
                _bot_say(f"Could not send the stats: {msg}")
            elif other and other != settings["webhook"]["channel_id"].strip():
                _bot_say(f"Stats posted in <#{other}>")
        elif cmd == "status":
            _bot_say(_bot_status_text())
        elif cmd in ("help", "commands"):
            _bot_say("Commands: " + BOT_COMMANDS_TEXT)
    except Exception as e:  # noqa: BLE001
        log(f"Discord bot: command '{cmd}' failed: {type(e).__name__}: {e}")


def _bot_handle(msg, warned):
    author = msg.get("author") or {}
    if author.get("bot"):
        return
    text = (msg.get("content") or "").strip()
    if not text:
        if not warned.get("empty") and not msg.get("attachments") and not msg.get("embeds"):
            warned["empty"] = True
            log("Discord bot: the messages arrive empty - turn on 'Message Content Intent' "
                "for the bot in the Discord developer portal")
        return
    if not text.startswith(BOT_PREFIX):
        return
    parts = text[len(BOT_PREFIX):].split()
    if not parts:
        return
    cmd = parts[0].lower()
    allowed = bot_allowed_ids()
    if str(author.get("id")) not in allowed:
        if not allowed and not warned.get("noid"):
            warned["noid"] = True
            _bot_say("Commands are off: type your Discord user ID in ymir > Settings > Discord first.")
        return
    threading.Thread(target=_bot_run, args=(cmd,), daemon=True).start()


def _bot_loop(stop, token, channel):
    last, warned, down = None, {}, False
    while not stop.is_set():
        wait_s = BOT_POLL_SECONDS
        try:
            if last is None:     # first look: remember the newest message, don't run old commands
                first = _bot_api_get(f"/channels/{channel}/messages?limit=1", token)
                last = max((int(m["id"]) for m in first), default=0)
                log(f"Discord bot: listening for commands ({BOT_COMMANDS_TEXT})")
            else:
                msgs = _bot_api_get(f"/channels/{channel}/messages?after={last}&limit=20", token)
                for m in sorted(msgs, key=lambda m: int(m["id"])):
                    last = max(last, int(m["id"]))
                    _bot_handle(m, warned)
            down = False
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 404):
                why = {401: "the token was rejected (401)",
                       403: "the bot can't read that channel (403): give it View Channel + Read Message History",
                       404: "channel not found (404)"}[e.code]
                log(f"Discord bot: {why} - check Settings > Discord")
                return
            if e.code == 429:
                try:
                    wait_s = min(30.0, float(json.loads(e.read().decode("utf-8")).get("retry_after", 5)))
                except Exception:  # noqa: BLE001
                    wait_s = 5.0
            elif not down:
                down = True
                log(f"Discord bot: Discord answered {e.code} {e.reason}")
        except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError) as e:
            if not down:
                down = True
                log(f"Discord bot: could not reach Discord ({e})")
        stop.wait(wait_s)


def bot_restart():
    """Start / stop / restart the command listener so it matches the Discord settings."""
    wh = settings["webhook"]
    sig = (bool(wh["use_bot"]), wh["bot_token"].strip(), wh["channel_id"].strip(), wh["enabled"])
    if sig == _bot["sig"]:
        return
    _bot["sig"] = sig
    if _bot["stop"] is not None:
        _bot["stop"].set()
        _bot["stop"] = None
    if wh["enabled"] and bot_ready():
        stop = threading.Event()
        _bot["stop"] = stop
        threading.Thread(target=_bot_loop, args=(stop, sig[1], sig[2]), daemon=True).start()


def grab_monitor():
    """BGR screenshot of the chosen monitor, at most 1080 tall (Discord upload limit). Uses its own
    mss instance, so it works from any thread and when the macro isn't running."""
    with mss.mss() as sct:
        area = pick_monitor(sct.monitors)
        shot = cv2.cvtColor(np.array(sct.grab(area)), cv2.COLOR_BGRA2BGR)
    if shot.shape[0] > 1080:
        f = 1080 / shot.shape[0]
        shot = cv2.resize(shot, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
    return shot


# ------------------------- hourly stats graph ---------------------------
report = {"run": 0, "base": None, "hourly": [], "t0": 0.0}


def snapshot():
    return {"runs": stats["runs"], "errors": stats["errors"]}


def report_rebase():
    """Call after the stats were reset, so the next hour doesn't count negative."""
    report["base"] = snapshot()


def render_graph(hourly, totals, run_seconds, hours=1):
    """Draw the report picture (bars per hour + totals) and return it as PNG bytes."""
    W, H = 960, 560
    BG, CARD, GRID = (23, 16, 13), (34, 23, 19), (56, 40, 34)       # BGR colours
    TEXT, SUB = (242, 233, 230), (152, 131, 122)
    GREEN, RED = (153, 211, 52), (113, 113, 248)
    font = cv2.FONT_HERSHEY_SIMPLEX
    img = np.full((H, W, 3), BG, np.uint8)

    def text(s, x, y, scale=0.55, color=TEXT, thick=1, anchor="l"):
        (tw, _), _ = cv2.getTextSize(s, font, scale, thick)
        if anchor == "c":
            x -= tw // 2
        elif anchor == "r":
            x -= tw
        cv2.putText(img, s, (int(x), int(y)), font, scale, color, thick, cv2.LINE_AA)

    text("ymir  |  stats report", 30, 48, 0.9, TEXT, 2)
    text(time.strftime("%Y-%m-%d %H:%M"), W - 30, 48, 0.55, SUB, 1, "r")
    cv2.rectangle(img, (660, 70), (940, 540), CARD, -1)

    def bar_chart(y1, y2, title, series, empty_text):
        """One panel of bars per interval. series = [(label, key, colour)], one bar each per slot."""
        cv2.rectangle(img, (20, y1), (640, y2), CARD, -1)
        text(title, 40, y1 + 32, 0.6, SUB)
        x = 620                                     # legend, right aligned
        for label, _key, color in reversed(series):
            (tw, _), _ = cv2.getTextSize(label, font, 0.45, 1)
            x -= tw
            text(label, x, y1 + 32, 0.45)
            x -= 18
            cv2.rectangle(img, (x, y1 + 20), (x + 12, y1 + 32), color, -1)
            x -= 16
        bars = hourly[-12:]
        left, right, top_y, bottom_y = 70, 620, y1 + 65, y2 - 50
        peak = max([1] + [h.get(key, 0) for h in bars for _l, key, _c in series])
        step = max(1, -(-peak // 5))
        top = step * -(-peak // step)
        for v in range(0, top + 1, step):
            y = bottom_y - (bottom_y - top_y) * v // top
            cv2.line(img, (left, y), (right, y), GRID, 1)
            text(str(v), left - 10, y + 5, 0.45, SUB, 1, "r")
        if not bars:
            text(empty_text, (left + right) // 2, (top_y + bottom_y) // 2, 0.6, SUB, 1, "c")
            return
        n = len(series)
        slot = (right - left) / len(bars)
        bar_w = int(min(36, slot * 0.8 / n))
        total_w = n * bar_w + (n - 1) * 2
        for i, h in enumerate(bars):
            cx = int(left + slot * (i + 0.5))
            for j, (_label, key, color) in enumerate(series):
                v = h.get(key, 0)
                if v:
                    x1 = cx - total_w // 2 + j * (bar_w + 2)
                    y1b = bottom_y - (bottom_y - top_y) * v // top
                    cv2.rectangle(img, (x1, y1b), (x1 + bar_w, bottom_y), color, -1)
                    text(str(v), x1 + bar_w // 2, y1b - 6, 0.45, TEXT, 1, "c")
            text(time.strftime("%H:%M", time.localtime(h["t"])), cx, bottom_y + 24, 0.45, SUB, 1, "c")

    per = "per hour" if hours == 1 else f"per {hours} hours"
    bar_chart(70, 540, f"{stat_names['runs']} {per}",
              [(stat_names["runs"], "runs", GREEN), (stat_names["errors"], "errors", RED)],
              "No full hour recorded yet")

    text("Totals (since reset)", 680, 102, 0.6, SUB)
    rows = ((stat_names["runs"], totals["runs"], GREEN), (stat_names["errors"], totals["errors"], RED),
            ("Run time", fmt_time(run_seconds), TEXT))
    y = 144
    for label, value, color in rows:
        text(label, 680, y, 0.55, SUB)
        text(str(value), 920, y, 0.7, color, 2, "r")
        y += 40
    ok, buf = cv2.imencode(".png", img)
    return buf.tobytes()


# ----- Fisch report: what was caught, not just how many runs -----
fisch_events = []     # {"t", "kind": "catch" / "miss" / "nobite", fish, kg, rarity, mutation}
RARITY_ORDER = ("Trash", "Common", "Uncommon", "Unusual", "Rare", "Legendary", "Relic",
                "Limited", "Mythical", "Exotic", "Secret", "Divine Secret", "Unknown")
RARITY_BGR = ((110, 110, 110), (190, 190, 190), (120, 200, 110), (200, 190, 70), (235, 140, 70),
              (50, 180, 250), (178, 249, 117), (215, 99, 73), (200, 90, 220), (90, 90, 245), (245, 245, 245),
              (252, 160, 185), (140, 120, 110))


def fisch_event(kind, **info):
    fisch_events.append({"t": time.time(), "kind": kind, **info})


def _kg(e):
    try:
        return float(str(e.get("kg", 0)).replace(",", ""))
    except ValueError:
        return 0.0


def _rarity_index(name):
    return RARITY_ORDER.index(name) if name in RARITY_ORDER else len(RARITY_ORDER) - 1


def _top_tier(e):
    return e["rarity"] in ("Mythical", "Exotic", "Secret", "Divine Secret")


def render_fisch_graph(events, start, end, totals, run_seconds):
    """Fisch report for the time start..end, as PNG bytes. events = the whole session."""
    BG, CARD, GRID = (23, 16, 13), (34, 23, 19), (56, 40, 34)       # BGR colours
    TEXT, SUB, BLUE = (242, 233, 230), (152, 131, 122), (255, 161, 78)
    font = cv2.FONT_HERSHEY_SIMPLEX
    relics = sorted(load_relics().items(), key=lambda kv: (-kv[1], kv[0]))
    relic_rows = (min(len(relics), 16) + 1) // 2
    height = 720 + (68 + relic_rows * 52 if relics else 0)
    img = np.full((height, 960, 3), BG, np.uint8)

    def text(s, x, y, scale=0.5, color=TEXT, thick=1, anchor="l"):
        s = str(s).replace("\u2019", "'").encode("ascii", "replace").decode()
        tw = cv2.getTextSize(s, font, scale, thick)[0][0]
        x -= tw if anchor == "r" else tw // 2 if anchor == "c" else 0
        cv2.putText(img, s, (int(x), int(y)), font, scale, color, thick, cv2.LINE_AA)

    def card(x1, y1, x2, y2, title=""):
        cv2.rectangle(img, (x1, y1), (x2, y2), CARD, -1)
        if title:
            text(title, x1 + 18, y1 + 28, 0.55, SUB)

    now = [e for e in events if start <= e["t"] <= end]
    got = [e for e in now if e["kind"] == "catch"]
    every = [e for e in events if e["kind"] == "catch" and e["t"] <= end]
    span = max(60.0, end - start)
    before = [e for e in events if e["kind"] == "catch" and start - span <= e["t"] < start]
    tries = len(now)

    text("ymir  |  Fisch report", 20, 40, 0.85, TEXT, 2)
    text(time.strftime("%H:%M", time.localtime(start)) + " - "
         + time.strftime("%H:%M", time.localtime(end)), 940, 40, 0.55, SUB, 1, "r")

    change = f"{len(got) - len(before):+d} vs previous" if before else "this period"
    tiles = (("Fish caught", len(got), change),
             ("Fish per hour", f"{len(got) * 3600 / span:.0f}", "at this pace"),
             ("Catch rate", f"{100 * len(got) / tries:.0f}%" if tries else "-",
              f"{len(got)} of {tries} casts"),
             ("Mythical or better", sum(map(_top_tier, got)),
              f"{sum(map(_top_tier, every))} this session"))
    for i, (label, value, note) in enumerate(tiles):
        x = 20 + i * 232
        card(x, 58, x + 224, 158, label)
        text(value, x + 18, 122, 1.05, TEXT, 2)
        text(note, x + 18, 146, 0.45, SUB)

    # timeline: 12 slices of the period, each bar stacked by rarity
    card(20, 170, 610, 440, "Catches over time, by rarity")
    bins = [[] for _ in range(12)]
    for e in got:
        bins[min(11, int((e["t"] - start) / span * 12))].append(_rarity_index(e["rarity"]))
    top = max(4, -(-max(map(len, bins)) // 4) * 4)
    for k in range(5):
        y = 405 - 180 * k // 4
        cv2.line(img, (65, y), (590, y), GRID, 1)
        text(top * k // 4, 55, y + 4, 0.4, SUB, 1, "r")
    for i, b in enumerate(bins):
        x, done = 70 + i * 43, 0
        for r in sorted(b):
            y1, y2 = 405 - 180 * (done + 1) // top, 405 - 180 * done // top
            cv2.rectangle(img, (x, y1), (x + 32, y2), RARITY_BGR[r], -1)
            done += 1
        if i % 3 == 0:
            text(time.strftime("%H:%M", time.localtime(start + span * i / 12)), x, 426, 0.4, SUB)

    # donut: rarity share
    card(620, 170, 940, 440, "Rarity")
    counts = [0] * len(RARITY_ORDER)
    for e in got:
        counts[_rarity_index(e["rarity"])] += 1
    angle = -90.0
    for r, n in enumerate(counts):
        if n:
            sweep = 360 * n / len(got)
            cv2.ellipse(img, (710, 305), (70, 70), 0, angle, angle + sweep, RARITY_BGR[r], -1,
                        cv2.LINE_AA)
            angle += sweep
    cv2.circle(img, (710, 305), 70 if not got else 44, GRID if not got else CARD, -1, cv2.LINE_AA)
    text(len(got), 710, 313, 0.75, TEXT, 2, "c")
    y = 220
    row_h = min(22, 210 // max(1, sum(map(bool, counts))))     # keep a long legend inside the card
    for r, n in reversed(list(enumerate(counts))):
        if n:
            cv2.rectangle(img, (800, y - 10), (810, y), RARITY_BGR[r], -1)
            text(RARITY_ORDER[r], 818, y, 0.4)
            text(n, 928, y, 0.4, SUB, 1, "r")
            y += row_h

    card(20, 452, 610, 700, "Best catches this period")
    best = sorted(got, key=lambda e: (-1 if e["rarity"] not in RARITY_ORDER[:-1] else _rarity_index(e["rarity"]), _kg(e)), reverse=True)[:5]
    for i, e in enumerate(best):
        y = 516 + i * 40
        r = _rarity_index(e["rarity"])
        cv2.rectangle(img, (38, y - 16), (44, y + 6), RARITY_BGR[r], -1)
        text(f"{e.get('mutation', '')} {e['fish']}".strip()[:32], 56, y, 0.55)
        text(RARITY_ORDER[r], 430, y, 0.45, RARITY_BGR[r])
        text(f"{_kg(e):,.1f} kg", 592, y, 0.5, TEXT, 1, "r")
    if not best:
        text("No catches read in this period", 315, 580, 0.55, SUB, 1, "c")

    card(620, 452, 940, 700, "This session")
    rows = (("Fish caught", len(every)), ("Mutated fish", sum(1 for e in every if e.get("mutation"))),
            ("No bite (period)", sum(e["kind"] == "nobite" for e in now)),
            ("Not caught / unread", sum(e["kind"] == "miss" for e in now)),
            ("Errors", totals["errors"]), ("Run time", fmt_time(run_seconds)))
    for i, (label, value) in enumerate(rows):
        y = 510 + i * 29
        text(label, 638, y, 0.48, SUB)
        text(value, 922, y, 0.55, BLUE, 1, "r")

    if relics:
        card(20, 712, 940, height - 20, f"Relics: {sum(n for _k, n in relics)} caught since reset")
        if len(relics) > 16:
            text(f"+{len(relics) - 16} more kinds", 922, 740, 0.45, SUB, 1, "r")
        recent = [e["fish"] for e in now if e["kind"] == "catch" and e["rarity"] == "Relic"]
        for i, (name, count) in enumerate(relics[:16]):
            x, y = 38 + (i % 2) * 460, 782 + (i // 2) * 52
            cv2.circle(img, (x + 23, y - 6), 25, (96, 84, 76), -1, cv2.LINE_AA)    # lifts dark logos
            icon = relic_icon(name, 46)
            if icon is not None:            # blended onto the card by its transparency
                h, w = icon.shape[:2]
                top, left = y - 6 - h // 2, x + (46 - w) // 2
                alpha = icon[:, :, 3:] / 255.0
                under = img[top:top + h, left:left + w]
                under[:] = (icon[:, :, :3] * alpha + under * (1 - alpha)).astype(np.uint8)
            text(name[:28], x + 58, y, 0.5)
            if name in recent:
                text(f"+{recent.count(name)} this period", x + 360, y, 0.4, SUB, 1, "r")
            text(count, x + 420, y, 0.55, BLUE, 1, "r")
    return cv2.imencode(".png", img)[1].tobytes()


def current_entry():
    """What happened since the last report (or all-time numbers if nothing is running yet)."""
    now, base = snapshot(), report["base"]
    entry = {"t": time.time()}
    entry.update(now if base is None else {k: max(0, now[k] - base[k]) for k in now})
    return entry


def send_stats_graph(label, partial=False):
    """Draw the graph and post it. partial=True adds the interval that is still running
    (used by the test button). Blocks; returns (ok, message)."""
    hours = settings["webhook"]["graph_hours"]
    entries = list(report["hourly"])
    if partial:
        entries.append(current_entry())
    run = time.time() - report["t0"] if report["t0"] and running() else 0
    family = settings.get("family", "")
    if IS_WIN and is_custom(family) and custom_macro_is_fisch(family):   # catches are read on Windows only
        start, end = ((report.get("since", time.time()), time.time()) if partial
                      else report["window"])
        png = render_fisch_graph(list(fisch_events), start, end, snapshot(), run)
    else:
        png = render_graph(entries, snapshot(), run, hours)
    return post_webhook(label, png=png, ping=False, title="Stats report",
                        channel=graph_channel_id())


def next_clock_mark(after, hours):
    """The next full hour after `after` that is a multiple of `hours` (local time, restarts at midnight)."""
    t = time.localtime(after)
    hour = min(24, (t.tm_hour // hours + 1) * hours)
    mark = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, hour, 0, 0, 0, 0, -1))
    while mark <= after:        # the repeated hour when the clocks go back
        mark += 3600
    return mark


def reporter_main(run_id):
    """Background timer: every N hours (Settings) while the macro runs, record that interval
    and (if turned on) send the graph to Discord."""
    last = time.time()
    plan, due = None, 0.0
    while report["run"] == run_id and running():
        time.sleep(1)
        wh = settings["webhook"]
        wanted = (wh["graph_on_clock"], wh["graph_hours"])
        if wanted != plan:          # first pass, after a report, or the setting was changed
            plan = wanted
            on_clock, hours = plan
            due = next_clock_mark(time.time(), hours) if on_clock else last + 3600 * hours
        if time.time() < due:
            continue
        plan = None
        last = time.time()
        report["window"] = (report["since"], last)
        report["since"] = last
        entry = current_entry()
        report["base"] = snapshot()
        report["hourly"].append(entry)
        del report["hourly"][:-24]
        if settings["webhook"]["hourly_graph"] and webhook_url():
            try:
                ok, msg = send_stats_graph("Stats report")
                log("Discord: stats graph sent" if ok else f"Discord: {msg}")
            except Exception as e:  # noqa: BLE001 - never kill the timer
                log(f"Discord: could not build the graph: {type(e).__name__}: {e}")


def start_reporter():
    report["run"] += 1
    fisch_events.clear()
    report.update(base=snapshot(), hourly=[], t0=time.time(), since=time.time())
    threading.Thread(target=reporter_main, args=(report["run"],), daemon=True).start()


# ------------------- shared state + events to the window ----------------
ev = queue.Queue()  # macro thread -> window
state = {"paused": False, "quit": False, "manual_start": False,
         "phase_status": "waiting",
         "run_t0": None}            # when the current run of the macro began (None = between runs)
stats = {"runs": 0, "errors": 0}
worker = None

_sct = None
_sct_lock = threading.Lock()   # guards _sct re-creation when the monitor turns off/on
_monitor = None
_scale = 1.0     # real screen height / BASE_HEIGHT (set when the macro starts)


def log(msg):
    ev.put(("log", msg))


def show(title, detail_text=""):
    ev.put(("now", title, detail_text))


def detail(text):
    ev.put(("detail", text))


def set_step(i):
    ev.put(("step", i))


def stats_path():
    return os.path.join(data_dir(), STATS_FILE)


def migrate_old_stats():
    """One time: if the json used to live next to the script, copy it into the Documents/ymir folder."""
    old = os.path.join(app_dir(), STATS_FILE)
    new = stats_path()
    if os.path.exists(old) and not os.path.exists(new) and os.path.abspath(old) != os.path.abspath(new):
        try:
            shutil.copy2(old, new)
        except OSError:
            pass


_save_lock = threading.Lock()


def stats_file_settings():
    """The settings part of the stats json (window places have their own file)."""
    return {k: v for k, v in settings.items() if k not in ("window", "windows")}


WINDOWS_FILE = "ymir_windows.json"     # Documents\\ymir: where every window was left


def windows_path():
    return os.path.join(data_dir(), WINDOWS_FILE)


def save_windows():
    try:
        with _save_lock:
            tmp = windows_path() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"window": settings.get("window"), "windows": settings.get("windows", {})},
                          f, indent=2)
            os.replace(tmp, windows_path())
    except OSError as e:
        log(f"Could not save the window positions: {e}")


def save_stats():
    """Writes stats AND settings (same json). Resetting stats never touches settings."""
    data = {"runs": stats["runs"], "errors": stats["errors"], "settings": stats_file_settings(),
            "loot": {k: v for k, v in loot_store.items() if v}, "counter_names": config_names}
    try:
        with _save_lock:   # the macro thread and the Settings window both save
            tmp = stats_path() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            os.replace(tmp, stats_path())  # never leaves a half-written file behind
    except OSError as e:
        log(f"Could not save stats: {e}")


BACKUP_FOLDER = "backup"         # Documents\ymir\backup: a copy of the json file


def backup_dir():
    path = os.path.join(data_dir(), BACKUP_FOLDER)
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        pass
    return path


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _backup_pairs():
    """[(file name, file in use, its backup)] for the stats json."""
    return [(name, os.path.join(data_dir(), name), os.path.join(backup_dir(), name))
            for name in (STATS_FILE,)]


def save_backups(only_missing=False):
    """Copy the json file into the backup folder. A file that can't be read (or is not valid
    json) is never copied, so a broken file can't replace a good backup."""
    for _name, live, bak in _backup_pairs():
        if only_missing and os.path.exists(bak):
            continue
        if _read_json(live) is None:
            continue
        try:
            tmp = bak + ".tmp"
            shutil.copyfile(live, tmp)
            os.replace(tmp, bak)
        except OSError:
            pass


def differing_backups():
    """Names of the json files whose backup is different from the file in use (a missing /
    unreadable file in use counts as different, a missing backup does not)."""
    out = []
    for name, live, bak in _backup_pairs():
        saved = _read_json(bak)
        if saved is not None and saved != _read_json(live):
            out.append(name)
    return out


def restore_backups(names):
    for name, live, bak in _backup_pairs():
        if name in names:
            try:
                tmp = live + ".tmp"
                shutil.copyfile(bak, tmp)
                os.replace(tmp, live)
            except OSError:
                pass


def offer_backup_restore():
    """At start: when a backup differs from the files in use (e.g. the computer shut off and a
    json was reset), ask whether the backup should overwrite them. Runs before anything is read."""
    names = differing_backups()
    if not names:
        return
    root = tk.Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", True)
    except tk.TclError:
        pass
    try:
        yes = messagebox.askyesno(
            "ymir - backup found",
            "The backup of your settings is different from the file in use:\n\n  "
            + "\n  ".join(names)
            + "\n\nThis can happen when the computer shut off and a file was reset.\n\n"
              "Overwrite the file in use with the backup?\n"
              "Yes = restore the backup.  No = keep the current file "
              "(the backup is replaced when the macro closes).",
            parent=root)
    finally:
        root.destroy()
    if yes:
        restore_backups(names)


def load_stats():
    migrate_old_stats()
    places = _read_json(windows_path())
    places = places if isinstance(places, dict) else None
    try:
        with open(stats_path(), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        load_settings(places)
        return  # no file yet (or unreadable): start from zero
    saved = data.get("settings")
    saved = dict(saved) if isinstance(saved, dict) else {}
    saved.update(places or {})
    load_settings(saved)
    if places is None:              # first time: move the old positions into their own file
        save_windows()
    try:
        stats["runs"] = int(data.get("runs", 0))
        stats["errors"] = int(data.get("errors", 0))
    except (TypeError, ValueError):
        pass
    try:
        for config, items in data.get("loot", {}).items():
            loot_store[config] = {name: [int(v[0]), str(v[1]), str(v[2])] for name, v in items.items()}
        for config, names in data.get("counter_names", {}).items():
            config_names[config] = {k: str(names[k]) for k in STAT_NAMES if k in names}
    except (AttributeError, TypeError, ValueError, IndexError):
        pass
    use_config_names(settings["family"])


def push_stats(save=True):
    ev.put(("stats", stats["runs"], stats["errors"]))
    if save:
        save_stats()


def reset_stats():
    """Erase the counters back to 0 (every setting stays)."""
    stats.update(runs=0, errors=0)
    fisch_events.clear()
    clear_catches()
    report["since"] = time.time()
    ev.put(("loot_clear", settings["family"]))
    report_rebase()
    push_stats()
    log("Stats reset to 0")


def set_status(key):
    if key in ("waiting", "running", "retrying"):
        state["phase_status"] = key
    if not state["paused"] or key in ("idle", "paused"):
        ev.put(("status", key))


# ----------------------------- controls ---------------------------------
def running():
    return worker is not None and worker.is_alive()


def toggle_pause():
    if not running():
        return
    state["paused"] = not state["paused"]
    if state["paused"]:
        ev.put(("status", "paused"))
        log("Paused")
    else:
        ev.put(("status", state["phase_status"]))
        log("Resumed")


def request_stop():
    if running():
        state["quit"] = True
        state["paused"] = False
        ev.put(("stopping",))   # hide the mini bar now, not when the worker has finished


def start_macro(manual=False):
    if _recording:
        return
    global worker
    if running():
        return
    if not settings["family"] or not family_valid(settings["family"]):
        log("Pick or create a macro first: Settings > Macros")
        return
    state.update(paused=False, quit=False, manual_start=manual,
                 phase_status="running", run_t0=None)
    reel_state_reset()
    worker = threading.Thread(target=macro_main, daemon=True)
    worker.start()
    start_reporter()
    ev.put(("started",))


def hotkey_start():
    """The start key as a hotkey. With no macro picked there is nothing to run, so it opens the
    Record window instead (the UI thread opens it); otherwise it toggles the macro."""
    if (not running() and not _recording
            and not (settings["family"] and family_valid(settings["family"]))):
        ev.put(("record_menu",))
        return
    toggle_macro()


def hotkey_record():
    """The record key as a hotkey: opens the Record window (the UI thread opens it). While a
    recording is running the recorder watches this key itself and stops with it."""
    ev.put(("record_menu",))


def toggle_macro():
    """The start key (F8) and the Run / Stop tile: stops the macro while it runs, starts it otherwise."""
    if running() and not state["quit"]:
        request_stop()
    else:
        request_start()


def request_start():
    if running():
        if state["quit"]:
            # still shutting down after a stop: start again as soon as it has finished
            old = worker

            def restart():
                old.join(3.0)
                if not running():
                    start_macro()
            threading.Thread(target=restart, daemon=True).start()
    else:
        start_macro()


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
    mine = override_path(filename)
    if mine:
        img = _read_image(mine)
        if img is not None:
            if abs(_scale - 1.0) > 0.01:
                interp = cv2.INTER_AREA if _scale > 1 else cv2.INTER_CUBIC
                img = cv2.resize(img, None, fx=1 / _scale, fy=1 / _scale, interpolation=interp)
            return _named(img, filename)
        log(f"asset_override: could not read {filename} - using the built-in picture")
    packed = pack_file("images", filename)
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
    if not settings.get("debug") or not picture or picture.startswith("emoji_"):   # icons only
        return
    try:
        template = _macro_image(picture)
        if template is None:
            return
        screen = grab_screen()
        wanted = relax(image_conf(picture, CUSTOM_IMG_THRESHOLD))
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
    if abs(_scale - 1.0) > 0.01:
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


def find_template(screen_bgr, template, threshold, scales=None, label=None):
    best = best_match(screen_bgr, template, scales)
    ok = bool(best and best[2] >= relax(threshold))
    if best and settings.get("debug") and (ok or best[2] >= DEBUG_SHOW_MISS):
        debug_note(label or _tpl_names.get(id(template)) or "picture", best, ok)
    return best if ok else None


# --- Monitor turned off (DisplayPort drops the display when the monitor is switched off) ---
_MONITOR_OFF_RETRY_INTERVAL = 2.0   # seconds between reinit attempts while the monitor is off
_monitor_was_off = False            # used to log "monitor back" once


def _reinit_mss():
    """Create a fresh mss instance (called when a grab fails or returns a black frame).
    Returns True when the new instance works, False when the monitor is still unreachable."""
    global _sct, _monitor, _scale
    with _sct_lock:
        # Close the stale instance cleanly (best-effort).
        try:
            if _sct is not None:
                _sct.close()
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
            _sct = new_sct
            _monitor = mon
            _scale = FORCE_SCALE if FORCE_SCALE else _monitor["height"] / BASE_HEIGHT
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
    if IS_MAC and _monitor and img.shape[1] != _monitor["width"]:
        img = cv2.resize(img, (_monitor["width"], _monitor["height"]), interpolation=cv2.INTER_AREA)
    return img


def _thread_sct():
    """The screen grabber of this thread: the macro thread's own, or one per lane thread."""
    if getattr(_lane, "abort", None) is None:
        return _sct
    s = getattr(_lane_sct, "s", None)
    if s is None:
        s = _lane_sct.s = mss.mss()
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
            shot = np.array(_thread_sct().grab(_monitor))
            img = _to_points(cv2.cvtColor(shot, cv2.COLOR_BGRA2BGR))
            # An all-black frame means the monitor is off (or going to sleep).
            if img.max() == 0:
                raise OSError("All-black frame - monitor appears to be off")
            if _monitor_was_off:
                _monitor_was_off = False
                log("Monitor is back - resuming screen detection")
            if abs(_scale - 1.0) > 0.01:
                interp = cv2.INTER_AREA if _scale > 1 else cv2.INTER_CUBIC
                img = cv2.resize(img, None, fx=1 / _scale, fy=1 / _scale, interpolation=interp)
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


def notify_run_async(title, seconds, run_no):
    """Discord: one small embed per finished run (if the webhook / bot is set up and it is switched on)."""
    if not webhook_url() or not settings["webhook"]["notify_run"]:
        return
    family = settings.get("family", "")
    if is_custom(family) and custom_macro_is_fisch(family):
        return                          # Fisch macros only post the "Caught" embeds
    embed = {"title": f"{title} - run {run_no} finished", "color": DISCORD_COLORS["green"],
             "description": f"Took {fmt_time(seconds)}  |  {stats['runs']} runs so far",
             "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}

    def work():
        ok, msg = post_webhook("", ping=False, embed=embed)
        if not ok:
            log(f"Discord: {msg}")
    threading.Thread(target=work, daemon=True).start()


def tick(scan=True):
    """Called constantly while the macro runs: handles stop, pause and the popup guard."""
    if getattr(_lane, "abort", None) is not None:      # a lane of a 'together' block
        lane_tick()
        return
    if state["quit"]:
        raise SystemExit
    while state["paused"]:
        if state["quit"]:
            raise SystemExit
        time.sleep(0.1)
    if scan:
        popup_guard()
        return listener_check()
    return 0.0


def wait(seconds, scan=True):
    end = time.time() + seconds
    while True:
        end += tick(scan) or 0.0        # time spent in a listener doesn't eat the pause
        remaining = end - time.time()
        if remaining <= 0:
            break
        time.sleep(min(0.05, remaining))


# ----------------------------- inputs -----------------------------------
_pressed_keys = set()      # every key the macro pressed (released again when it stops)


def tap(key):
    _pressed_keys.add(key)
    pydirectinput.keyDown(key)
    try:
        wait(random.uniform(0.03, 0.07), scan=False)   # raises SystemExit when stopped
    finally:
        pydirectinput.keyUp(key)   # never leave the key held down (it breaks the hotkeys)


def release_all_keys():
    """Best effort: let go of every key the macro pressed (called when it stops)."""
    for key in list(_pressed_keys | _custom_held):
        try:
            pydirectinput.keyUp(key)
        except Exception:  # noqa: BLE001
            pass
    _pressed_keys.clear()
    _custom_held.clear()
    _release_mouse()


def double_tap(key):
    """One quick double-press of a key (like a-a)."""
    tap(key)
    wait(random.uniform(*DOUBLE_TAP_GAP), scan=False)
    tap(key)


def spam_key_for(key, seconds, interval, label):
    """Press one key over and over for a while."""
    end = time.time() + seconds
    while True:
        remaining = end - time.time()
        if remaining <= 0:
            return
        detail(f"Spamming {label}... {remaining:.0f}s left")
        tap(key)
        wait(min(interval, max(remaining, 0.01)))


# --------------------------- macro thread -------------------------------
def _screen_scale():
    """real screen height / BASE_HEIGHT, worked out before the pictures are loaded (the user's own
    pictures have to be scaled to 1080p size when they are loaded)."""
    if FORCE_SCALE:
        return FORCE_SCALE
    try:
        with mss.mss() as tmp:
            return pick_monitor(tmp.monitors)["height"] / BASE_HEIGHT
    except Exception:  # noqa: BLE001
        return 1.0


def _log_overrides():
    """Tell the user which pictures from asset_override are available."""
    folder = ensure_override_dir()
    mine = []
    for root, _dirs, files in os.walk(folder):
        for f in files:
            if f.lower().endswith((".png", ".jpg", ".jpeg", ".bmp")):
                mine.append(os.path.relpath(os.path.join(root, f), folder).replace("\\", "/"))
    if mine:
        log(f"Pictures in asset_override: {', '.join(sorted(mine))}")


def fisch_auto_setup():
    """Before the first cast: lowest graphics, zoomed in, camera looking down. Adapted from
    DeepFish by Yato. Makes the screen look the same every time, so the region still lines up."""
    if not IS_WIN:
        return
    user32 = ctypes.windll.user32

    def scroll(notches):
        user32.mouse_event(0x0800, 0, 0, 120 * notches, 0)

    log("Fisch: setting up graphics and camera")
    window = user32.FindWindowW(None, "Roblox")
    if window:
        user32.SetForegroundWindow(window)
    wait(0.5, scan=False)
    centre = (_monitor["left"] + _monitor["width"] // 2, _monitor["top"] + _monitor["height"] // 2)
    pydirectinput.moveTo(*centre)
    try:
        if "f10" not in (START_KEY.lower(), PAUSE_KEY.lower(), RECORD_KEY.lower()):
            pydirectinput.press("shift")        # twice in all, so shift lock ends up unchanged
            pydirectinput.keyDown("shift")
            for _ in range(20):
                pydirectinput.press("f10")
                wait(0.05, scan=False)
            pydirectinput.keyUp("shift")
        for _ in range(20):
            scroll(1)
            wait(0.05, scan=False)
        scroll(-1)
        wait(0.3, scan=False)
        pydirectinput.mouseDown(button="right")
        wait(0.2, scan=False)
        for _ in range(10):
            _macro_mouse_rel(0, 1000)
            wait(0.02, scan=False)
        wait(0.2, scan=False)
    finally:
        pydirectinput.keyUp("shift")
        pydirectinput.mouseUp(button="right")
    pydirectinput.moveTo(*centre)
    wait(0.5, scan=False)


def config_main_loot(config):
    """{name: picture} of the main drops in a config's script, also before it has ever run."""
    if not (is_custom(config) and family_valid(config)):
        return {}
    try:
        with open(custom_path(config), "r", encoding="utf-8-sig") as fh:
            return main_loot_of(parse_macro(fh.read())[1])
    except (OSError, UnicodeDecodeError):
        return {}


def main_loot_of(node, found=None):
    """{name: picture} of every main drop the macro can count, in script order."""
    found = {} if found is None else found
    if isinstance(node, (list, tuple)):
        if len(node) >= 5 and node[0] == "loot":
            if node[4] == LOOT_MAIN:
                found[node[1]] = found.get(node[1]) or node[3]
        else:
            for child in node:
                main_loot_of(child, found)
    return found


def macro_main():
    """The macro thread: run the picked macro (.ymir or .rec) as often as Settings > Macros > Repeat says."""
    global _sct, _monitor, _scale, run_config
    try:
        run_config = settings["family"]
        _scale = _screen_scale()     # pictures you added are scaled with it
        _log_overrides()
        _listen_rest.clear()
        title, _mode, program = load_macro_program(settings["family"])
        log(f"Started '{title}' ({loop_summary()})")
        stat_names.update(STAT_NAMES)
        ev.put(("stat_names",))
        ev.put(("loot_seed", main_loot_of(program)))
        done = 0                         # runs finished since Start
        _initial_ran.clear()

        # Initialise mss manually so _reinit_mss() can replace it while running.
        try:
            _sct = mss.mss()
            _monitor = pick_monitor(_sct.monitors)
            _scale = FORCE_SCALE if FORCE_SCALE else _monitor["height"] / BASE_HEIGHT
            if abs(_scale - 1.0) > 0.01:
                log(f"Screen is {_monitor['width']}x{_monitor['height']}: scaling the picture "
                    f"to 1080p size (x{1 / _scale:.2f}) so the images match")
            set_status("running")
            family = settings["family"]
            if is_custom(family) and custom_macro_is_fisch(family) and fisch_settings()["setup"] == "On":
                fisch_auto_setup()
            while True:
                state["run_t0"] = time.time()
                ev.put(("run_started",))
                _macro_steps[:] = collect_steps(program)
                ev.put(("steps",))
                if not _macro_steps:
                    set_step(0)
                lp = settings["loop"]
                show(title, f"Run {done + 1}" + (f" of {lp['times']}" if lp["mode"] == "times" else ""))
                log(f"Run {stats['runs'] + 1} started")
                run_macro_once(title, program)
                took = time.time() - state["run_t0"]
                state["run_t0"] = None
                stats["runs"] += 1
                ev.put(("run_ended",))
                push_stats()
                log(f"Run {stats['runs']} finished in {fmt_time(took)}")
                notify_run_async(title, took, stats["runs"])
                done += 1
                lp = settings["loop"]
                if lp["mode"] == "once":
                    log("The macro runs once: done")
                    break
                if lp["mode"] == "times" and done >= lp["times"]:
                    log(f"All {done} runs done" if done > 1 else "The macro runs once: done")
                    break
                if not _macro_steps:
                    set_step(1)
                delay = lp["delay"]
                show("Between runs", f"Starting again in {delay:g}s" if delay else "Starting again")
                if delay:
                    wait(delay)
        finally:
            # Clean up the mss instance (whether we're stopping or _reinit_mss() replaced it):
            # close whatever is current now.
            with _sct_lock:
                try:
                    if _sct is not None:
                        _sct.close()
                except Exception:  # noqa: BLE001
                    pass
    except SystemExit:
        log("Stopped")
    except Exception as e:  # noqa: BLE001 - show any error in the window
        stats["errors"] += 1
        push_stats()
        log(f"Error: {type(e).__name__}: {e}")
        if settings["webhook"]["notify_error"]:
            notify_async(f"ymir stopped because of an error: {type(e).__name__}: {e}")
    finally:
        state["run_t0"] = None
        release_all_keys()
        ev.put(("done",))


# ------------------------------- window ---------------------------------
def fmt_time(sec):
    sec = int(sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


GITHUB_URL = "https://github.com/SOUL-q/ymir-macro"
DISCORD_URL = "https://discord.gg/dFfFXEtRr9"     # Settings footer > Discord (invite link)
PATREON_URL = "https://www.patreon.com/"          # Settings footer > Patreon  <-- put your Patreon page here
# 64x64 alpha mask of the GitHub mark; it is tinted + resized at runtime (any theme colour, any DPI)
GITHUB_MASK_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAAAAACPAi4CAAADt0lEQVR42pVXW2yMQRT+dnbpUvRCU3Vp1a0Xl7RItEE9IAgSkVQkLiVUCNEiooQEaUKppCX60gfx5E5F4vZC0jTufRGqoi5NpFRbLVva0j0edv+d88/+u//seZoz53zfP//MnMs4EEJScrPTUhNj3OjpbP3QWP+kGRGIyDvTRIq8r5zn0IQPL/lIlvKhZLgOvNxDIcVzMt4G7ir+QWGlY5czHH7Kc7KVpxmh8Vt+k4Z0bwq1/CrSlLOWvzHoNmnLLbcF/gFFIPeDGFy3KSKpUf+iiiKUSmX/KWLZwPGZgfNbNmPthZ+hML8vFWRndRu3Mo1tQOD+vAaAocUtVvAfh+MB4KahPxYA4AKAnbMMqocA8KuiumRfFLoamr62ERCblJo5At7qQ20AgEcr/b45288Z8SPv/3aDKaMwjUdv8rq5xnBBwLndiKxTcpmr7MN1mvQ+7l+AJyKCKdL7ZxwggK3R0ppgT5Aoh0O3AAKikFmn2xNwl60OAHn8qF7ZE1zj/rkAzjDdu1xjBd0McBoAz79VOkm3iAHeAuOY2qWTdeFqZJDRYjYzXWjXIfjHAzFXzGDaRb3CcaVfjrNFulQ8z/QI2thZpYsUqTT0a9au13I4ToyUyjfd2tkihyNFjFT6dAmYY4yIkspAXQLmOEiw+VhdAuZIolcqSboEo+WwR3SypiRKk2CyHHYKtvWuLM0OZDw7EPGZWRbqESxg2fKTaGCW1XoE+WzcgDU8P8zTwSf3EU+iKZygVqcRO88Ro4D3XN9pj1/iZf5vAFRygt5FdvipHdy/HMB8c/3MD4+f02pyzwEgzG2ltzpMXosu/WtyfusAgANERNR45FitPzOWTbSGjzr4VSnYe1hpuyWAxcb6XpatTBUm8NilR+v+qQW/y58LThIR0b1kIKNdWutYZDhuWDYcpcbd9m3slxRgRcDYN5kvIMGqA/4eCOtd/ibWxW7JZfP/l1sQbAtYnU99M7sB9x2/db2ZIC8YX8d2Kd1X7zqGAc6iZiLyXFWyS2xw62/6x42+ySIAcEyamTEg6Ax7VQJlib4a3RK6wehW8BWK3VlDRETPQuZF5SVwI6hhd9/zdV6HJgAABquB/ceEv2uRPt1GB/m9/kX9F+9gxdzD8dct06+zgvtEh9nEilDvpg2s4RuiljP55CkIk/DrAm7DFFMgjp+khX2zbmvz+6l1zh+K7TucdnWvtIuIiNS00k9E9OtEnEbWjdn7jqhZ/dAboqb9cZq1z5G7eYw6l7R5vu7jOzL5D54ffEhC1T+eAAAAAElFTkSuQmCC"
)


DISCORD_MASK_B64 = (     # 64x64 alpha mask of the Discord mark (same use as the GitHub one)
    "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAAAAACPAi4CAAADKUlEQVRYCaXBf2iUdRzA8ffnca5Mc3rZEVuxCik2c3Yz7YcQ5sjZls2MsCEUShmSsfAH6JwLF2tROiSJ3NZqMBhLZH/UUqozzITM0igXcYxWWxbr0DvB9sNt19PdPc+z+z43Cu/5vl6CJkGToEnQJGgSNAmaBE3CFLPK1pTMrGrFrbTDONnVfYl0gpv/yTUrsoGxB75HldszFxg/c6T7FxOVoCgsf2qJgeX33WdGcWQtqluA7XzXJ9+SIjiMzS8VcG0GmhtHsAmOt1/m2n20NoZFsK08ZpCBF5uxCJbrfryLTFwqDJMkWPbUkZm2DSQJSQXnricz/5QGSRCSgiVkKlQ0RpyQUNlB5mrqiRPifD/7ydxIIAQIcU2b8CL4KCDAg19Nw5PKThDI/roYb/4oiiCw4028OrQZ4caBOXg1cXefsK4T76obhL21ePfhM8KBKtKEPg/fXnYLbpePhnKWF5PmWJlw+Glchra0x2BGdbWBonVHFOSxD/y4nL1P+PhxVFdXnSBpy0FSGrebJBSc8qH69U7hu8Wo6l7F1l2O43zxBJbn2lBFfULvfBSjuVFsy07heLYdW1bfbShMnxCZi+KLEhxZgzdhieWGcbQ8jypfciIGipZNTDpbjCXij+HY2YBqmeRdQPXeC0w6F8AS8cdw7Hod1Xq5/zSqE4/gmD7owxK7dRBH60ZU9bKuE9VoXgTbw1/i2NCGLeu3PFS9srcWl/oaLHJ0FY6fAuNYNrbiJj0LcBkrD5K0dT8pB6tMEhaenIObmKQZeeX9CZhVu81A0b71IhgVzfNIIyZT9AXDd6y8Gbcrn4VmL7+HKcREj5joERM9YqJHTPSIiR4ZnoEWuaFi10K8Gmg8ImBU1N6LF3+9dWgIIU5W715KSl/vEh9TDX0zc6kw6cK+lmFASJLSNxZh66ocmx4oLQnMJmW45/inp6+yswHbxdeaR0kQbMbaPUUkDBZGScr1zcvLzp/WP95/OdqP5fgKEsL73v0bizDJeKJmMbC+g/+W/0MO/Lm/aQiHoJCybQ+9s93kf6xuu9J0YIQUQZOgSdAkaBI0CZoETYImQdO/36PgccbCGAwAAAAASUVORK5CYII="
)


_icon_cache = {}      # (kind, ...) -> tk.PhotoImage, kept alive here


def tinted_icon(color_hex, px, mask_b64=None):
    """The GitHub mark (or the mask given) in one colour, px x px, as a tk.PhotoImage (None if it
    can't be made). Cached: a theme change rebuilds the windows, the icons stay the same."""
    key = ("tint", color_hex, px, mask_b64)
    if key in _icon_cache:
        return _icon_cache[key]
    try:
        raw = base64.b64decode(mask_b64 or GITHUB_MASK_B64)
        mask = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_GRAYSCALE)
        mask = cv2.resize(mask, (px, px), interpolation=cv2.INTER_AREA)
        r, g, b = (int(color_hex[i:i + 2], 16) for i in (1, 3, 5))
        img = np.zeros((px, px, 4), np.uint8)
        img[..., 0], img[..., 1], img[..., 2], img[..., 3] = b, g, r, mask
        ok, buf = cv2.imencode(".png", img)
        photo = tk.PhotoImage(data=base64.b64encode(buf.tobytes())) if ok else None
        if photo is not None:
            _icon_cache[key] = photo
        return photo
    except Exception:
        return None


def trash_icon(color_hex, px):
    """A dustbin, px x px, as a tk.PhotoImage (None if it can't be made). Drawn here so it stays
    a real icon on Windows, where a trash emoji in a label is a missing-glyph box."""
    key = ("trash", color_hex, px)
    if key in _icon_cache:
        return _icon_cache[key]
    try:
        s = 8
        n = px * s
        mask = np.zeros((n, n), np.uint8)
        u = n / 16.0

        def pt(x, y):
            return (int(round(x * u)), int(round(y * u)))

        cv2.rectangle(mask, pt(6.3, 1.5), pt(9.7, 3.1), 255, -1)          # handle
        cv2.rectangle(mask, pt(2.0, 3.3), pt(14.0, 5.2), 255, -1)         # lid
        body = np.array([pt(3.4, 6.2), pt(12.6, 6.2), pt(11.5, 14.6), pt(4.5, 14.6)], np.int32)
        cv2.fillPoly(mask, [body], 255)
        thick = max(1, int(0.85 * u))
        cv2.line(mask, pt(6.3, 7.8), pt(6.8, 12.8), 0, thick)
        cv2.line(mask, pt(8.0, 7.6), pt(8.0, 12.8), 0, thick)
        cv2.line(mask, pt(9.7, 7.8), pt(9.2, 12.8), 0, thick)
        mask = cv2.resize(mask, (px, px), interpolation=cv2.INTER_AREA)
        r, g, b = (int(color_hex[i:i + 2], 16) for i in (1, 3, 5))
        img = np.zeros((px, px, 4), np.uint8)
        img[..., 0], img[..., 1], img[..., 2], img[..., 3] = b, g, r, mask
        ok, buf = cv2.imencode(".png", img)
        photo = tk.PhotoImage(data=base64.b64encode(buf.tobytes())) if ok else None
        if photo is not None:
            _icon_cache[key] = photo
        return photo
    except Exception:
        return None


def book_icon(color_hex, px):
    """An open book in one colour, px x px, as a tk.PhotoImage (None if it can't be made). Drawn
    here because the book emoji doesn't render in tkinter labels."""
    key = ("book", color_hex, px)
    if key in _icon_cache:
        return _icon_cache[key]
    try:
        s = 8                                   # draw big, shrink = smooth edges
        n = px * s
        mask = np.zeros((n, n), np.uint8)
        u = n / 16.0
        def pt(x, y):
            return [int(x * u), int(y * u)]
        # two pages (slightly curved tops meeting at the spine) ...
        left = np.array([pt(1, 3.2), pt(7.5, 4.4), pt(7.5, 13.6), pt(1, 12.4)], np.int32)
        right = np.array([pt(15, 3.2), pt(8.5, 4.4), pt(8.5, 13.6), pt(15, 12.4)], np.int32)
        cv2.fillPoly(mask, [left, right], 255)
        # ... and a few text lines cut out of the pages
        for y in (6.6, 8.6, 10.6):
            cv2.line(mask, tuple(pt(2.6, y)), tuple(pt(6.2, y + 0.5)), 0, max(1, int(0.7 * u)))
            cv2.line(mask, tuple(pt(9.8, y + 0.5)), tuple(pt(13.4, y)), 0, max(1, int(0.7 * u)))
        mask = cv2.resize(mask, (px, px), interpolation=cv2.INTER_AREA)
        r, g, b = (int(color_hex[i:i + 2], 16) for i in (1, 3, 5))
        img = np.zeros((px, px, 4), np.uint8)
        img[..., 0], img[..., 1], img[..., 2], img[..., 3] = b, g, r, mask
        ok, buf = cv2.imencode(".png", img)
        photo = tk.PhotoImage(data=base64.b64encode(buf.tobytes())) if ok else None
        if photo is not None:
            _icon_cache[key] = photo
        return photo
    except Exception:
        return None


def tag_image(kind, height):
    """tag_rec.png / tag_ymir.png from the image folder, scaled to `height` px tall, as a
    tk.PhotoImage (None when the picture is missing - the callers then draw a plain tag instead).
    Transparent edges are trimmed so the tag lines up like normal text."""
    key = ("tagimg", kind, height)
    if key in _icon_cache:
        return _icon_cache[key]
    photo = None
    try:
        path = asset_path(f"tag_{kind}.png")
        if not os.path.isfile(path):        # also accept a folder called "images"
            path = os.path.join(getattr(sys, "_MEIPASS", app_dir()), "images", f"tag_{kind}.png")
        if os.path.isfile(path):
            img = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_UNCHANGED)
            if img is not None:
                if img.ndim == 2:
                    img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGRA)
                elif img.shape[2] == 3:
                    img = cv2.cvtColor(img, cv2.COLOR_BGR2BGRA)
                ys, xs = np.where(img[..., 3] > 6)
                if len(xs):
                    img = img[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
                h, w = img.shape[:2]
                new_w = max(1, round(w * height / h))
                f = img.astype(np.float32)
                f[..., :3] *= f[..., 3:4] / 255.0                # premultiply: no dark fringes
                f = cv2.resize(f, (new_w, height), interpolation=cv2.INTER_AREA)
                a = f[..., 3:4]
                f[..., :3] = np.where(a > 0, f[..., :3] * 255.0 / np.maximum(a, 1e-3), 0)
                out = np.clip(f, 0, 255).astype(np.uint8)
                ok, buf = cv2.imencode(".png", out)
                if ok:
                    photo = tk.PhotoImage(data=base64.b64encode(buf.tobytes()))
    except Exception:
        photo = None
    if photo is not None:
        _icon_cache[key] = photo
    return photo


def glyph_icon(kind, color_hex, px):
    """Line icons for the macro buttons ('plus', 'folder', 'edit'), px x px, drawn big and shrunk
    so the edges are smooth. Returns a tk.PhotoImage (None if it can't be made)."""
    key = ("glyph", kind, color_hex, px)
    if key in _icon_cache:
        return _icon_cache[key]
    try:
        s = 8
        n = px * s
        mask = np.zeros((n, n), np.uint8)
        u = n / 24.0
        thick = max(2, int(round(1.9 * u)))

        def P(x, y):
            return (int(round(x * u)), int(round(y * u)))

        def stroke(pts, closed=False):
            pts = [P(*p) for p in pts]
            cv2.polylines(mask, [np.array(pts, np.int32)], closed, 255, thick, cv2.LINE_AA)
            for p in pts:                                         # round joins and caps
                cv2.circle(mask, p, thick // 2, 255, -1, cv2.LINE_AA)

        if kind == "plus":
            stroke([(12, 5), (12, 19)])
            stroke([(5, 12), (19, 12)])
        elif kind == "folder":
            stroke([(3.2, 6.0), (9.2, 6.0), (11.2, 8.4), (20.8, 8.4), (20.8, 19.2), (3.2, 19.2)], True)
        elif kind == "trash":                                     # a bin: lid, handle, body, two slats
            stroke([(4, 7), (20, 7)])
            stroke([(9.5, 7), (9.5, 4), (14.5, 4), (14.5, 7)])
            stroke([(6, 7), (7.2, 20), (16.8, 20), (18, 7)])
            stroke([(10.2, 11), (10.2, 16)])
            stroke([(13.8, 11), (13.8, 16)])
        elif kind == "list":                                      # three rows, each with a dot
            for y in (6.5, 12, 17.5):
                stroke([(4.5, y), (4.6, y)])
                stroke([(9, y), (20, y)])
        else:                                                     # 'edit': a pencil, tip bottom-left
            d = np.array([1.0, -1.0]) / np.sqrt(2)
            p = np.array([1.0, 1.0]) / np.sqrt(2)
            w = 2.7
            tip = np.array([4.0, 20.0])
            shoulder, end = tip + d * 5.4, tip + d * 20.5
            band = end - d * 3.6
            stroke([tip, shoulder + p * w, end + p * w, end - p * w, shoulder - p * w], True)
            stroke([band + p * w, band - p * w])
        mask = cv2.resize(mask, (px, px), interpolation=cv2.INTER_AREA)
        r, g, b = (int(color_hex[i:i + 2], 16) for i in (1, 3, 5))
        img = np.zeros((px, px, 4), np.uint8)
        img[..., 0], img[..., 1], img[..., 2], img[..., 3] = b, g, r, mask
        ok, buf = cv2.imencode(".png", img)
        photo = tk.PhotoImage(data=base64.b64encode(buf.tobytes())) if ok else None
        if photo is not None:
            _icon_cache[key] = photo
        return photo
    except Exception:
        return None


def rounded_rect(c, x1, y1, x2, y2, r, **kw):
    """Draw a rounded rectangle on a canvas (a plain rectangle when the corners are ~square)."""
    if r < 2.5:
        return c.create_rectangle(x1, y1, x2, y2, **kw)
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
           x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
           x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return c.create_polygon(pts, smooth=True, **kw)


class ActionTile(ScaledCanvas):
    """
    Control tile: icon top-left, hotkey badge top-right, label bottom-left.

    States:  normal  -> clickable
             active  -> blue border + tinted background (the current mode)
             disabled-> dimmed, not clickable
    """
    # (fill, outline, outline_width, label_fg, badge_outline, badge_fg)
    LOOK = {
        "normal":   ("#1a1e29", "#2a3042", 1, "#e6e9f2", "#3a4156", "#9aa3b8"),
        "hover":    ("#212637", "#3a4156", 1, "#ffffff", "#4a5270", "#b4bcd0"),
        "active":   ("#16254a", "#3b6fe0", 2, "#ffffff", "#3b5cb0", "#9db8ff"),
        "disabled": ("#13161e", "#1b202c", 1, "#4b5264", "#232837", "#4b5264"),
    }
    OFF_ICON = "#3c4254"

    def __init__(self, parent, label, key_text, icon, icon_color, on_click,
                 parent_bg, height=66):
        super().__init__(parent, width=120, height=height, bg=parent_bg,
                         highlightthickness=0, bd=0)
        self.th = height
        self.label_text = label
        self.key_text = key_text
        self.icon = icon
        self.icon_color = icon_color
        self.on_click = on_click
        self.enabled = True
        self.active = False
        self.hovering = False
        self.pressed = False
        self.bind("<Configure>", lambda _e: self.draw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)

    # ----- drawing -----
    def draw(self):
        self.delete("all")
        w, h = max(self.winfo_width(), 60), self.th
        if not self.enabled:
            look = self.LOOK["disabled"]
        elif self.active:
            look = self.LOOK["active"]
        elif self.hovering:
            look = self.LOOK["hover"]
        else:
            look = self.LOOK["normal"]
        fill, outline, ow, label_fg, badge_line, badge_fg = look

        inset = ow / 2 + 0.5
        rounded_rect(self, inset, inset, w - inset, h - inset, App.R_TILE,
                     fill=fill, outline=outline, width=ow)

        self._draw_icon(24, 24, self.icon_color if self.enabled else self.OFF_ICON)

        # hotkey badge
        bx2, by1, bx2_h = w - 12, 12, 18
        bx1 = bx2 - max(30, 8 * len(self.key_text) + 14)
        rounded_rect(self, bx1, by1, bx2, by1 + bx2_h, min(5, App.R_TILE),
                     fill="", outline=badge_line, width=1)
        self.create_text((bx1 + bx2) / 2, by1 + bx2_h / 2, text=self.key_text,
                         fill=badge_fg, font=(App.FONT, 8, "bold"))

        self.create_text(16, h - 15, text=self.label_text, fill=label_fg,
                         anchor="w", font=(App.FONT, 10, "bold"))

    def _draw_icon(self, cx, cy, color):
        if self.icon == "play":
            self.create_polygon(cx - 5, cy - 8, cx - 5, cy + 8, cx + 8, cy,
                                fill=color, outline=color, width=2, joinstyle="round")
        elif self.icon == "pause":
            for dx in (-6, 2):
                rounded_rect(self, cx + dx, cy - 8, cx + dx + 5, cy + 8, 1.5,
                             fill=color, outline="")
        elif self.icon == "rec":
            self.create_oval(cx - 7, cy - 7, cx + 7, cy + 7, fill=color, outline="")
        elif self.icon == "stop":
            rounded_rect(self, cx - 7, cy - 7, cx + 7, cy + 7, min(3, App.R_TILE),
                         fill=color, outline="")

    # ----- state -----
    def update_tile(self, label=None, enabled=None, active=None, key_text=None):
        if label is not None:
            self.label_text = label
        if key_text is not None:
            self.key_text = key_text
        if enabled is not None:
            self.enabled = enabled
            self.configure(cursor="hand2" if enabled else "arrow")
        if active is not None:
            self.active = active
        self.draw()

    # ----- mouse -----
    def _on_enter(self, _e):
        self.hovering = True
        self.draw()

    def _on_leave(self, _e):
        self.hovering = False
        self.pressed = False
        self.draw()

    def _on_press(self, _e):
        self.pressed = True

    def _on_release(self, e):
        was_pressed, self.pressed = self.pressed, False
        if (was_pressed and self.enabled and self.on_click
                and 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.th):
            self.on_click()


class Pill(ScaledCanvas):
    """Small rounded status badge with a coloured dot."""

    def __init__(self, parent, parent_bg, width=94, height=26):
        super().__init__(parent, width=width, height=height, bg=parent_bg,
                         highlightthickness=0, bd=0)
        self.pw, self.ph = width, height

    def update_pill(self, text, bg, fg):
        self.delete("all")
        rounded_rect(self, 1, 1, self.pw - 1, self.ph - 1,
                     self.ph // 2 if App.R_PILL is None else App.R_PILL,
                     fill=bg, outline="")
        r = 3.5
        self.create_oval(14 - r, self.ph / 2 - r, 14 + r, self.ph / 2 + r,
                         fill=fg, outline="")
        self.create_text(26, self.ph / 2, text=text, fill=fg, anchor="w",
                         font=(App.FONT, 9, "bold"))


class ToggleSwitch(ScaledCanvas):
    """Modern on/off switch bound to a BooleanVar (replaces the old tick boxes)."""
    ON, OFF, KNOB = "#3b82f6", "#272e40", "#ffffff"

    def __init__(self, parent, variable, command=None, parent_bg=None):
        super().__init__(parent, width=38, height=22, bg=parent_bg or App.CARD,
                         highlightthickness=0, bd=0, cursor="hand2")
        self.var = variable
        self.command = command
        self.locked = False
        self.var.trace_add("write", lambda *_: self.draw())
        self.bind("<Button-1>", self.flip)
        self.draw()

    def lock(self):
        """Greyed out: shown off, does not react to clicks."""
        self.locked = True
        self.configure(cursor="arrow")
        self.draw()

    def flip(self, _e=None):
        if self.locked:
            return
        self.var.set(not self.var.get())
        if self.command:
            self.command()

    def draw(self):
        try:
            self.delete("all")
            if self.locked:
                rounded_rect(self, 1, 1, 37, 21, App.R_SWITCH, fill=App.DIS_FILL,
                             outline=App.DIS_EDGE)
                rounded_rect(self, 10 - 7, 11 - 7, 10 + 7, 11 + 7, max(0, App.R_SWITCH - 3),
                             fill=App.DIS_ICON, outline="")
                return
            on = bool(self.var.get())
            rounded_rect(self, 1, 1, 37, 21, App.R_SWITCH, fill=self.ON if on else self.OFF,
                         outline="")
            x = 28 if on else 10
            rounded_rect(self, x - 7, 11 - 7, x + 7, 11 + 7, max(0, App.R_SWITCH - 3),
                         fill=self.KNOB, outline="")
        except tk.TclError:
            pass    # the window was closed


def switch_row(parent, text, var, command, bg, fg, sub_font=None, pady=4, locked=False):
    """Label on the left, switch on the right. Clicking the label flips it too.
    locked=True: greyed out and off (cannot be switched)."""
    row = tk.Frame(parent, bg=bg)
    row.pack(fill="x", pady=pady)
    sw = ToggleSwitch(row, var, command, parent_bg=bg)
    sw.pack(side="right")
    if locked:
        sw.lock()
        tk.Label(row, text=text, font=sub_font or (App.FONT, 10), fg=App.DIS_TEXT, bg=bg,
                 anchor="w").pack(side="left", fill="x", expand=True)
        return row
    lbl = tk.Label(row, text=text, font=sub_font or (App.FONT, 10), fg=fg, bg=bg, anchor="w",
                   cursor="hand2")
    lbl.pack(side="left", fill="x", expand=True)
    lbl.bind("<Button-1>", sw.flip)
    return row


class Stepper(ScaledCanvas):
    """A row of small segments showing which step is running."""

    def __init__(self, parent, n_segments, parent_bg, colors):
        super().__init__(parent, height=6, bg=parent_bg, highlightthickness=0, bd=0)
        self.n_segments = n_segments
        self.current = -1
        self.seg_colors = colors  # (done, current, pending)
        self.bind("<Configure>", lambda _e: self.draw())

    def set_index(self, idx):
        self.current = idx
        self.draw()

    def set_count(self, n):
        self.n_segments = n
        self.draw()

    def draw(self):
        self.delete("all")
        width = max(int(self.winfo_width()), 20)
        gap = 5
        seg = (width - gap * (self.n_segments - 1)) / self.n_segments
        done, cur, pending = self.seg_colors
        for i in range(self.n_segments):
            x1 = i * (seg + gap)
            if self.current < 0 or i > self.current:
                col = pending
            elif i < self.current:
                col = done
            else:
                col = cur
            rounded_rect(self, x1, 0, x1 + seg, 6, App.R_SEG, fill=col, outline="")


class MiniHud(tk.Canvas):
    """The compact bar, drawn as a small screen: what is running and its state on top, the four
    numbers, then the progress (one segment per block, or one continuous bar)."""
    W, H = 300, 116

    def __init__(self, parent, name, kind, values):
        self.s = icon_scale(parent)
        w, h = self.px(self.W), self.px(self.H)
        super().__init__(parent, width=w, height=h, bg=App.CARD, highlightthickness=0, bd=0)
        self.name, self.kind, self.values = name, kind, dict(values)
        self.status, self.state = "running", (0, 0, 0.0, "Starting")
        self.screen = _mix(App.LOGBG, App.ACCENT, 0.035)
        self.back = crt_glass(self, w, h, self.screen, 0)
        self.tag_photo = tag_image(kind, self.px(17)) if kind else None
        self.loot = []
        self.draw()

    def set_loot(self, items):
        """Main drops as (name, amount, picture): up to four a row, under the four numbers."""
        if items == self.loot:
            return
        rows = (len(items) + 3) // 4
        grew = rows != (len(self.loot) + 3) // 4
        self.loot = items
        if grew:
            w, h = self.px(self.W), self.px(self.H + 26 * rows)
            self.configure(height=h)
            self.back = crt_glass(self, w, h, self.screen, 0)
        self.draw()

    def px(self, v):
        return round(v * self.s)

    def set_value(self, key, text):
        if self.values.get(key) != text:
            self.values[key] = text
            self.draw()

    def set_status(self, key):
        if key != self.status:
            self.status = key
            self.draw()

    def show(self, total, index, fraction, text):
        self.state = (total, index, fraction, text)
        self.draw()

    def _text(self, x, y, text, colour, size, bold=False, anchor="w", glow=True):
        font = (App.FONT, size, "bold" if bold else "normal")
        if glow:
            halo = _mix(self.screen, colour, 0.25)
            for dx, dy in ((-1, 0), (1, 0), (0, 1)):
                self.create_text(x + dx, y + dy, text=text, fill=halo, font=font, anchor=anchor)
        return self.create_text(x, y, text=text, fill=colour, font=font, anchor=anchor)

    def _fit(self, text, width, size, bold=False):
        font = tkfont.Font(family=App.FONT, size=size, weight="bold" if bold else "normal")
        if font.measure(text) <= width:
            return text
        while text and font.measure(text + "\u2026") > width:
            text = text[:-1]
        return text.rstrip() + "\u2026"

    def draw(self):
        px, dim = self.px, _mix(self.screen, App.TEXT, 0.5)
        left, right = px(14), px(self.W - 14)
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=self.back)

        # header: tag + name on the left, state on the right
        label, _bg, colour = App.PILLS.get(self.status, App.PILLS["running"])
        y = px(18)
        state = self._text(right, y, label, colour, 8, True, "e")
        dot = self.bbox(state)[0] - px(9)
        self.create_oval(dot - px(3), y - px(3), dot + px(3), y + px(3), fill=colour, outline="")
        x = left
        if self.tag_photo is not None:
            self.create_image(x, y, anchor="w", image=self.tag_photo)
            x += self.tag_photo.width() + px(8)
        if self.name:
            self._text(x, y, self._fit(self.name, dot - px(12) - x, 10, True), App.TEXT, 10, True)
        rule = _mix(self.screen, App.TEXT, 0.12)
        self.create_line(left, px(34), right, px(34), fill=rule)

        # the four numbers, in equal columns
        col = (right - left) / len(App.MINI_ITEMS)
        for i, (key, caption) in enumerate(App.MINI_ITEMS):
            cx = left + col * (i + 0.5)
            value = self.values.get(key, "0")
            colour = App.TEXT
            if key == "errors":
                colour = dim if value == "0" else "#f87171"
            size = 14
            while size > 9 and tkfont.Font(family=App.FONT, size=size,
                                           weight="bold").measure(value) > col - px(4):
                size -= 1
            self._text(cx, px(52), value, colour, size, True, "center")
            self._text(cx, px(70), stat_names.get(key, caption), dim, 7, anchor="center", glow=False)

        # main loot
        col = (right - left) / 4
        for i, (name, amount, picture) in enumerate(self.loot):
            x, y = left + col * (i % 4) + px(6), px(89 + 26 * (i // 4))
            img = block_thumb(picture, px(20), px(20), self.screen)
            if img is not None:
                self.create_image(x, y, anchor="w", image=img)
                self._text(x + px(24), y, f"{amount:,}", App.TEXT, 10, True)
            else:
                self._text(x, y, self._fit(f"{amount:,} {name}", col - px(8), 8), App.TEXT, 8)
        drop = px(26 * ((len(self.loot) + 3) // 4))

        # progress
        total, index, fraction, text = self.state
        live = App.PILLS["paused"][2] if self.status == "paused" else App.ACCENT
        empty = _mix(self.screen, App.TEXT, 0.13)
        done = _mix(self.screen, live, 0.55)
        top, bottom = px(83) + drop, px(88) + drop
        if 0 < total <= MINI_MAX_SEGMENTS:
            gap = px(3 if total <= 14 else 2)
            seg = (right - left - gap * (total - 1)) / total
            for i in range(total):
                x = left + i * (seg + gap)
                fill = done if i < index else live if i == index else empty
                self.create_rectangle(x, top, x + seg, bottom, fill=fill, outline="")
        else:
            self.create_rectangle(left, top, right, bottom, fill=empty, outline="")
            if fraction > 0:
                end = left + max(px(6), (right - left) * min(1.0, fraction))
                self.create_rectangle(left, top, end, bottom, fill=live, outline="")
        percent = self._text(right, px(102) + drop, f"{int(fraction * 100)}%", App.TEXT, 8, True, "e")
        room = self.bbox(percent)[0] - px(8) - left
        self._text(left, px(102) + drop, self._fit(text, room, 8), dim, 8, glow=False)


def prepare_window(win):
    """First line of a window's __init__: invisible AND hidden while it is being built, so nothing
    of it can show (the default white window background, a half-built layout, the light title
    bar) before it is finished."""
    try:
        win.attributes("-alpha", 0.0)
    except tk.TclError:
        pass
    win.withdraw()


def _ease_out(t):
    return 1 - (1 - t) ** 3


def animations_on():
    """Settings > UI > GUI animations (off by default)."""
    return bool(settings.get("animations"))


def mix_color(c1, c2, t):
    """Colour t (0..1) of the way from c1 to c2 (both '#rrggbb')."""
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def _win_pos(win):
    """(x, y) of the window's top-left corner as wm geometry reports it, or None."""
    m = re.search(r"([+-]-?\d+)([+-]-?\d+)$", win.geometry())
    if not m:
        return None
    return int(m.group(1).replace("+-", "-")), int(m.group(2).replace("+-", "-"))


def reveal_window(win, steps=9, delay=14, rise=14):
    """Show a window that is completely built. It is mapped while still fully transparent, Tk lays
    it out and paints it (all the <Configure> re-wrapping happens now, unseen), and only then it
    fades in - so it appears finished instead of flashing white / jumping into place.
    Sub windows also glide up `rise` pixels while they fade in (the main window only fades)."""
    try:
        win.attributes("-alpha", 0.0)
        win.deiconify()
        win.update()
    except tk.TclError:
        return
    if win.__dict__.get("_tb_bound"):
        retitle_window(win)              # the frame exists now: dark title bar before it fades in
    anim = animations_on()
    if not anim:                         # animations off: the plain quick fade, no gliding
        steps, delay, rise = 6, 12, 0
    else:
        delay = round(delay * ANIM_SPEEDS[settings["anim_speed"]])
    pos = _win_pos(win) if isinstance(win, tk.Toplevel) and rise else None

    def step(i=1):
        try:
            if not win.winfo_exists():
                return
            k = _ease_out(min(1.0, i / steps)) if anim else min(1.0, i / steps)
            win.attributes("-alpha", k)
            if pos:
                win.geometry(f"+{pos[0]}+{pos[1] + round(rise * (1 - k))}")
        except tk.TclError:
            return
        if i < steps:
            win.after(delay, step, i + 1)
    step()


def remember_window(win, key, keep=("x", "y", "w", "h")):
    """Give the window back the place / size it was left at (settings['windows'][key]) and keep
    that up to date while it is moved or resized. Call it once the window has its first geometry
    (the default) and before it is shown. keep = which of x / y / w / h to remember (a window that
    sizes itself, or can't be resized, only keeps its place). A window that is minimized or hidden
    is not recorded, and a saved place that is off every screen is pulled back in."""
    mem = settings.setdefault("windows", {})
    pat = r"(\d+)x(\d+)([+-])(-?\d+)([+-])(-?\d+)$"

    def parse(geo):
        m = re.match(pat, geo)
        if not m:
            return None
        return {"w": int(m.group(1)), "h": int(m.group(2)),
                "x": int(m.group(4)) * (1 if m.group(3) == "+" else -1),
                "y": int(m.group(6)) * (1 if m.group(5) == "+" else -1)}
    try:
        cur, saved = parse(win.geometry()), mem.get(key)
        if cur and saved:
            for k in keep:
                if isinstance(saved.get(k), int):
                    cur[k] = saved[k]
            vx, vy = win.winfo_vrootx(), win.winfo_vrooty()
            vw = max(win.winfo_vrootwidth(), win.winfo_screenwidth())
            vh = max(win.winfo_vrootheight(), win.winfo_screenheight())
            mw, mh = win.minsize()
            cur["w"], cur["h"] = max(mw, min(cur["w"], vw)), max(mh, min(cur["h"], vh))
            cur["x"] = min(max(cur["x"], vx - cur["w"] + 120), vx + vw - 120)
            cur["y"] = min(max(cur["y"], vy), vy + vh - 80)
            win.geometry(f"{cur['w']}x{cur['h']}+{cur['x']}+{cur['y']}")
    except tk.TclError:
        pass
    win._has_spot = isinstance((mem.get(key) or {}).get("x"), int)
    last = {"geo": None, "job": None}

    def save_now():
        last["job"] = None
        geo = last["geo"]
        if not geo:
            return
        new = {k: geo[k] for k in keep}
        if new != mem.get(key):
            mem[key] = new
            win._has_spot = True
            save_windows()

    def on_configure(e):
        if e.widget is not win:
            return
        try:
            if win.state() != "normal":
                return
            last["geo"] = parse(win.geometry()) or last["geo"]
            if last["job"]:
                win.after_cancel(last["job"])
            last["job"] = win.after(700, save_now)
        except tk.TclError:
            pass

    def on_destroy(e):
        if e.widget is win and last["job"]:
            save_now()
    win.bind("<Configure>", on_configure, add="+")
    win.bind("<Destroy>", on_destroy, add="+")


def fade_close(win, steps=5, delay=12):
    """Fade a window out, then destroy it (use instead of win.destroy() for a close button)."""
    if getattr(win, "_closing", False):
        return
    win._closing = True
    if not animations_on():              # animations off: close right away
        try:
            win.destroy()
        except tk.TclError:
            pass
        return

    def step(i=1):
        try:
            if not win.winfo_exists():
                return
            win.attributes("-alpha", max(0.0, 1 - i / steps))
        except tk.TclError:
            return
        if i < steps:
            win.after(delay, step, i + 1)
        else:
            try:
                win.destroy()
            except tk.TclError:
                pass
    step()


# ---- "Less windows": sub windows replace the one that opened them ---------------------------
_nav = {"stack": [], "app": None}      # [(window, label)]: settings > reconnect > images ...


def less_windows_on():
    """Settings > UI > Less windows (on by default)."""
    return bool(settings.get("less_windows", True))


def _nav_alive(win):
    try:
        return bool(win.winfo_exists())
    except tk.TclError:
        return False


def _nav_request_close(win):
    """Close a window the way its own X button does (so unsaved-changes prompts etc. still run)."""
    try:
        win._nav_xy = _win_pos(win) or getattr(win, "_nav_xy", None)
        cmd = win.protocol("WM_DELETE_WINDOW")
        if cmd:
            win.tk.call(cmd)
        else:
            fade_close(win)
    except tk.TclError:
        pass


def nav_back(win):
    _nav_request_close(win)


def nav_jump(win, idx):
    """Breadcrumb click: go back up to level idx, closing everything above it."""
    st = _nav["stack"]
    above = [w for w, _l in st[idx + 1:]]
    for w in above[:-1]:
        w._nav_quiet = True                 # these are closed too: do not flash them on the way
    for w in reversed(above):
        _nav_request_close(w)
    app = _nav.get("app")
    if app is not None:
        def clear():
            for w in above:
                if _nav_alive(w):
                    w._nav_quiet = False
        app.root.after(700, clear)


def _nav_pop(win):
    """A sub window is gone: show the one underneath again, where this one was."""
    st = _nav["stack"]
    idx = next((i for i, e in enumerate(st) if e[0] is win), -1)
    if idx < 0:
        return
    was_top = idx == len(st) - 1
    st.pop(idx)
    if not was_top or not st:
        return
    parent = st[-1][0]
    if getattr(parent, "_nav_quiet", False) or not _nav_alive(parent):
        return
    xy = getattr(win, "_nav_xy", None)
    try:
        if xy and not getattr(parent, "_has_spot", False):   # it keeps its own place
            parent.geometry(f"+{xy[0]}+{xy[1]}")
        parent.deiconify()
        retitle_window(parent)
        parent.attributes("-topmost", True)
        parent.lift()
        parent.focus_force()
    except tk.TclError:
        pass
    app = _nav.get("app")
    if app is not None:
        app.keep_settings_on_top()


class NavBackButton(ScaledCanvas):
    """The big rounded "< Back" button: accent coloured, the arrow slides left on hover."""
    H = 34

    def __init__(self, parent, command):
        self.font = tkfont.Font(family=App.FONT, size=10, weight="bold")
        self.tw = unS(self.font.measure("Back"))
        self.w = 18 + 14 + 8 + self.tw + 18
        super().__init__(parent, width=self.w, height=self.H, bg=App.BG, highlightthickness=0,
                         bd=0, cursor="hand2")
        self.command = command
        self.state = "normal"
        self.draw()
        self.bind("<Enter>", lambda _e: self.set_state("hover"))
        self.bind("<Leave>", lambda _e: self.set_state("normal"))
        self.bind("<ButtonPress-1>", lambda _e: self.set_state("down"))
        self.bind("<ButtonRelease-1>", self.on_release)

    def set_state(self, state):
        if state != self.state:
            self.state = state
            self.draw()

    def on_release(self, e):
        inside = 0 <= e.x <= self.w and 0 <= e.y <= self.H
        self.set_state("hover" if inside else "normal")
        if inside:
            self.command()

    def draw(self):
        self.delete("all")
        look = {"normal": (App.ACCENT_BG, App.ACCENT_LINE, App.ACCENT_TEXT),
                "hover": (App.ACCENT_BG_HOVER, App.ACCENT, App.TEXT),
                "down": (App.ACCENT, App.ACCENT, "#ffffff")}[self.state]
        fill, line, fg = look
        rounded_rect(self, 1, 1, self.w - 1, self.H - 1,
                     min(App.R_TILE, self.H // 2) if App.R_TILE else 8,
                     fill=fill, outline=line, width=1)
        cy = self.H / 2
        ax = 17 - (3 if self.state != "normal" else 0)          # the arrow glides left on hover
        self.create_line(ax + 7, cy - 6, ax, cy, ax + 7, cy + 6, fill=fg, width=2.4,
                         capstyle="round", joinstyle="round")
        self.create_line(ax + 1, cy, ax + 14, cy, fill=fg, width=2.4, capstyle="round")
        self.create_text(18 + 14 + 8, cy, text="Back", anchor="w", fill=fg, font=self.font)


class NavCrumbs(ScaledCanvas):
    """The path next to the Back button: settings > reconnect > images. Earlier steps are
    clickable (they jump back there), the current one is bold. Long paths shorten with an ellipsis."""
    H = 34

    def __init__(self, parent, labels, on_jump):
        super().__init__(parent, height=self.H, bg=App.BG, highlightthickness=0, bd=0)
        self.labels, self.on_jump = labels, on_jump
        self.norm = tkfont.Font(family=App.FONT, size=10)
        self.bold = tkfont.Font(family=App.FONT, size=10, weight="bold")
        self.under = tkfont.Font(family=App.FONT, size=10, underline=True)
        self.bind("<Configure>", lambda e: self.draw(e.width))

    def draw(self, width):
        self.delete("all")
        rounded_rect(self, 1, 1, width - 1, self.H - 1, min(App.R_TILE, 12) if App.R_TILE else 8,
                     fill=App.CARD, outline=App.BORDER, width=1)
        n = len(self.labels)
        shown = list(range(n))
        pad, sep = 14, 22

        def total(idx):
            t = 2 * pad
            for k, i in enumerate(idx):
                t += (1 / UI_SCALE) * (self.bold if i == n - 1 else self.norm).measure(
                    "\u2026" if i < 0 else self.labels[i]) + (sep if k else 0)
            return t
        while total(shown) > width and len([i for i in shown if i >= 0]) > 2:
            first_real = next(k for k, i in enumerate(shown) if i > 0)
            shown[first_real] = -1                      # becomes the "..." step
            while len(shown) > first_real + 1 and shown[first_real + 1] == -1:
                shown.pop(first_real + 1)
            if total(shown) <= width:
                break
            real = [k for k, i in enumerate(shown) if i > 0 and i < n - 1]
            if not real:
                break
        x, cy = pad, self.H / 2
        for k, i in enumerate(shown):
            if k:
                self.create_text(x + sep / 2, cy, text="\u203a", fill=App.SUB, font=self.bold)
                x += sep
            last = i == n - 1
            text = "\u2026" if i < 0 else self.labels[i]
            fnt = self.bold if last else self.norm
            if last:
                self.create_oval(x - 1, cy - 3, x + 5, cy + 3, fill=App.ACCENT, outline="")
                x += 11
            tid = self.create_text(x, cy, text=text, anchor="w", fill=App.TEXT if last else App.SUB,
                                   font=fnt)
            x += fnt.measure(text) / UI_SCALE
            if not last and i >= 0:
                self.tag_bind(tid, "<Enter>", lambda _e, t=tid: (
                    self.itemconfigure(t, fill=App.TEXT, font=self.under),
                    self.configure(cursor="hand2")))
                self.tag_bind(tid, "<Leave>", lambda _e, t=tid: (
                    self.itemconfigure(t, fill=App.SUB, font=self.norm),
                    self.configure(cursor="")))
                self.tag_bind(tid, "<Button-1>", lambda _e, j=i: self.on_jump(j))


def nav_attach(child, label, app):
    """Call at the end of a sub window's __init__, right before reveal_window(). With Less windows
    on: the window that opened it is hidden, this one takes its place and gets a
    "< Back   settings / macros / pictures" bar. Off: nothing happens (the old way)."""
    if not less_windows_on():
        return
    st = _nav["stack"]
    st[:] = [e for e in st if _nav_alive(e[0])]
    sw = app.settings_win
    if not st:
        if sw is None or not _nav_alive(sw) or child is sw:
            return                          # not opened from Settings (e.g. changelog from the main window)
        st.append((sw, "settings"))
    _nav["app"] = app
    parent = st[-1][0]
    pos = None if getattr(child, "_has_spot", False) else _win_pos(parent)
    st.append((child, label))
    child._nav_xy = pos
    try:
        child.transient(app.root)           # a hidden owner would hide a transient window with it
        if pos:
            x = pos[0]
            y = max(0, min(pos[1], child.winfo_screenheight() - 160))
            child.geometry(f"+{x}+{y}")
    except tk.TclError:
        pass

    head = tk.Frame(child, bg=App.BG)
    slaves = child.pack_slaves()
    if slaves:
        head.pack(side="top", fill="x", before=slaves[0])
    else:
        head.pack(side="top", fill="x")
    row = tk.Frame(head, bg=App.BG)
    row.pack(fill="x", padx=S(18), pady=(S(12), S(10)))
    NavBackButton(row, lambda: nav_back(child)).pack(side="left")
    crumbs = NavCrumbs(row, [lab for _w, lab in st],
                       lambda k: nav_jump(child, k))
    crumbs.pack(side="left", fill="x", expand=True, padx=(S(10), 0))
    tk.Frame(head, bg=App.BORDER, height=S(1)).pack(fill="x", padx=S(18))   # thin divider under the bar
    child.bind("<Alt-Left>", lambda _e: nav_back(child), add="+")

    def moved(e):
        if e.widget is child:
            child._nav_xy = _win_pos(child) or child._nav_xy
    child.bind("<Configure>", moved, add="+")
    child.bind("<Destroy>", lambda e: _nav_pop(child) if e.widget is child else None, add="+")
    try:
        parent.withdraw()
    except tk.TclError:
        pass


# ---- collapsing a window to its title bar ------------------------------------------------
COLLAPSED_H = 56          # height of the strip that stays visible when a window is collapsed


def _animate_height(win, h0, h1, done=None, steps=10, delay=14):
    """Smoothly change the window height (width and place stay) from h0 to h1."""
    try:
        w = win.winfo_width()
        if not animations_on():          # animations off: jump straight to the end size
            win.geometry(f"{w}x{max(1, h1)}")
            win.update_idletasks()
            if done:
                done()
            return
    except tk.TclError:
        return

    def step(i=1):
        try:
            if not win.winfo_exists():
                return
            k = _ease_out(min(1.0, i / steps))
            win.geometry(f"{w}x{max(1, round(h0 + (h1 - h0) * k))}")
        except tk.TclError:
            return
        if i < steps:
            win.after(delay, step, i + 1)
        elif done:
            done()
    step()


def toggle_collapse(win):
    """Minimize <-> restore: the window rolls up to a slim bar under its title bar (with the
    title in big text) and rolls back down to the size it had. The bar covers the whole window
    for the entire animation, so the real content is never seen re-laying itself out (that was
    the flicker). Never raises: if anything goes wrong the window is simply left as it is."""
    try:
        if not win.winfo_exists():
            return
        st = win.__dict__.setdefault("_col", {"on": False, "busy": False})
        if st["busy"]:
            return
        st["busy"] = True
        if not st["on"]:
            st.update(h=win.winfo_height(), min=win.minsize(), max=win.maxsize(),
                      title=win.title())
            win.minsize(st["min"][0], S(1))             # lift the minimum height while collapsed
            _build_collapsed_strip(win, st)          # covers the content before it shrinks
            win.update_idletasks()

            def collapsed():
                try:
                    win.title("ymir")                # the big text says which window it is
                    win.maxsize(st["max"][0], COLLAPSED_H)    # can't be dragged taller
                    st["on"] = True
                except Exception as e:  # noqa: BLE001
                    log(f"Error: collapse - {type(e).__name__}: {e}")
                finally:
                    st["busy"] = False
            _animate_height(win, st["h"], COLLAPSED_H, collapsed, steps=12, delay=12)
        else:
            win.title(st["title"])
            win.maxsize(*st["max"])                  # so the window is allowed to grow again

            def expanded():
                try:
                    win.minsize(*st["min"])
                    win.update_idletasks()           # the content is laid out under the cover
                    st["strip"].destroy()            # one clean swap at the very end
                except Exception:  # noqa: BLE001
                    pass
                st["on"] = False
                st["busy"] = False
            _animate_height(win, win.winfo_height(), st["h"], expanded, steps=12, delay=12)
    except Exception as e:  # noqa: BLE001
        try:
            win.__dict__["_col"]["busy"] = False
        except Exception:  # noqa: BLE001
            pass
        log(f"Error: collapse - {type(e).__name__}: {e}")


def expand_if_collapsed(win):
    """Roll a collapsed window back down (does nothing when it is not collapsed)."""
    try:
        st = win.__dict__.get("_col")
        if st and st.get("on") and win.winfo_exists():
            toggle_collapse(win)
    except Exception:  # noqa: BLE001
        pass


def _round_rect(cv, x1, y1, x2, y2, r, **kw):
    """A rounded rectangle on a canvas (smoothed polygon)."""
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2,
           x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return cv.create_polygon(pts, smooth=True, **kw)


def _build_collapsed_strip(win, st):
    """The cover / bar of a collapsed window. Everything is drawn on ONE canvas (no stacked
    widgets, so nothing flickers while the window rolls): accent stripe on the left, a small
    window icon in a rounded chip, the window name in big bold text with a 'Minimized' hint
    under it, and an 'Expand' pill on the right. It lights up under the mouse; a click
    anywhere on it expands the window. Below the bar (while the window is still tall) it is
    just the window's own background."""
    name = st["title"].split(" - ", 1)[-1]
    name = name[:1].upper() + name[1:]
    H = COLLAPSED_H
    accent = getattr(App, "ACCENT", "#3b82f6")
    card = getattr(App, "CARD", "#11151e")
    text = getattr(App, "TEXT", "#e6e9f2")
    sub = getattr(App, "SUB", "#7a8398")
    win_bg = getattr(App, "BG", "#0b0e14")
    bg_idle = mix_color(card, accent, 0.10)
    bg_hover = mix_color(card, accent, 0.20)
    chip_idle = mix_color(card, accent, 0.30)
    chip_hover = mix_color(card, accent, 0.45)
    pill_idle = accent
    pill_hover = mix_color(accent, "#ffffff", 0.22)
    pill_font = (App.FONT, 9, "bold")
    pill_text = "Expand  \u25be"
    pill_w = tkfont.Font(font=pill_font).measure(pill_text) / UI_SCALE + 30
    hov = {"on": False}

    strip = tk.Frame(win, bg=win_bg)
    strip.place(x=0, y=0, relwidth=1, relheight=1)
    cv = ScaledCanvas(strip, height=H, bg=bg_idle, highlightthickness=0, bd=0, cursor="hand2")
    cv.place(x=0, y=0, relwidth=1, height=H)

    def draw(_e=None):
        try:
            w = max(cv.winfo_width(), 120)
            on = hov["on"]
            cv.delete("all")
            cv.configure(bg=bg_hover if on else bg_idle)
            cv.create_rectangle(0, 0, 5, H, fill=accent, outline="")             # left stripe
            cv.create_rectangle(0, H - 2, w, H, fill=accent, outline="")         # bottom edge
            _round_rect(cv, 20, 11, 52, 43, 8, fill=chip_hover if on else chip_idle,
                        outline=accent)                                          # icon chip
            cv.create_rectangle(27, 19, 45, 35, outline=accent, width=2)         # tiny window
            cv.create_line(27, 24, 45, 24, fill=accent, width=2)                 # ... title bar
            cv.create_text(66, 21, text=name, anchor="w", fill=text,
                           font=(App.FONT, 14, "bold"))
            cv.create_text(67, 40, text="Minimized  \u00b7  click to expand", anchor="w",
                           fill=sub, font=(App.FONT, 8))
            x2 = w - 16
            _round_rect(cv, x2 - pill_w, 12, x2, 42, 14,
                        fill=pill_hover if on else pill_idle, outline="")        # Expand pill
            cv.create_text(x2 - pill_w / 2, 27, text=pill_text, fill="#ffffff", font=pill_font)
        except tk.TclError:
            pass

    def hover(on):
        hov["on"] = on
        draw()

    cv.bind("<Configure>", draw)
    cv.bind("<Enter>", lambda _e: hover(True))
    cv.bind("<Leave>", lambda _e: hover(False))
    cv.bind("<Button-1>", lambda _e: toggle_collapse(win))
    strip.bind("<Button-1>", lambda _e: toggle_collapse(win))
    draw()
    st["strip"] = strip


def _unminimize(win):
    """The minimize button was pressed: bring the window straight back and collapse it."""
    try:
        if win.winfo_exists() and win.state() == "iconic":
            win.deiconify()
            toggle_collapse(win)
    except Exception:  # noqa: BLE001
        pass


if IS_WIN:
    from ctypes import wintypes
    _U32 = ctypes.WinDLL("user32")
    _U32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    _U32.GetWindowLongW.restype = ctypes.c_long
    _U32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
    _U32.SetWindowLongW.restype = ctypes.c_long
    _U32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                  ctypes.c_int, ctypes.c_int, wintypes.UINT]


def _enable_collapse(win):
    """Give a sub window a minimize button (Windows) - pressing it collapses / restores the
    window instead of sending it to the taskbar. No window-procedure hooks are used: the button
    is switched on with a style flag and the resulting minimize is turned into a collapse.
    macOS: Cmd+M does the same."""
    try:
        if IS_MAC:
            win.bind("<Command-m>", lambda _e: (toggle_collapse(win), "break")[1])
            return
        if not IS_WIN:
            return
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        if hwnd:
            style = _U32.GetWindowLongW(hwnd, -16)
            if not style & 0x20000:                   # WS_MINIMIZEBOX
                _U32.SetWindowLongW(hwnd, -16, style | 0x20000)
                _U32.SetWindowPos(hwnd, None, 0, 0, 0, 0, 0x37)   # redraw the frame
        if not win.__dict__.get("_min_bound"):
            win.__dict__["_min_bound"] = True

            def on_unmap(e):
                try:
                    if e.widget is win and win.state() == "iconic":
                        win.after(0, _unminimize, win)
                except Exception:  # noqa: BLE001
                    pass
            win.bind("<Unmap>", on_unmap, add="+")
    except Exception:  # noqa: BLE001  (no minimize button - everything else still works)
        pass


def _dwm_title_colors(win, bg_hex):
    """Paint the title bar of one window dark (Windows 10/11 DWM attributes). Raises on failure."""
    hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
    if not hwnd:
        return
    dwm = ctypes.windll.dwmapi
    on = ctypes.c_int(1)
    for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (new / old id)
        dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(on), ctypes.sizeof(on))
    r, g, b = (int(bg_hex[i:i + 2], 16) for i in (1, 3, 5))
    color = ctypes.c_int(b << 16 | g << 8 | r)  # COLORREF 0x00BBGGRR
    dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(color), ctypes.sizeof(color))   # caption
    dwm.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(color), ctypes.sizeof(color))   # border (Win 11)
    txt = App.TEXT
    tr, tg, tb = (int(txt[i:i + 2], 16) for i in (1, 3, 5))
    tcolor = ctypes.c_int(tb << 16 | tg << 8 | tr)
    dwm.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(tcolor), ctypes.sizeof(tcolor))  # caption text


def retitle_window(win):
    """Paint the title bar again (colours of the live theme). Windows forgets it when a window is
    hidden and shown again, or when Tk re-creates the frame (transient / nav bar) - that was the
    white strip on top of a sub window."""
    if not IS_WIN:
        return
    try:
        _dwm_title_colors(win, App.BG)
    except Exception:  # noqa: BLE001
        pass


def _on_title_map(event, win):
    if event.widget is win:
        retitle_window(win)                         # right away, before the first paint ...
        try:
            win.after_idle(retitle_window, win)     # ... and once more when Tk has settled
        except tk.TclError:
            pass


def style_title_bar(root, bg_hex):
    """Dark title bar on Windows 10/11 (silently skipped if unsupported / on macOS). The window
    repaints its title bar every time it is shown again."""
    if not IS_WIN:
        if isinstance(root, tk.Toplevel):
            _enable_collapse(root)
        return
    try:
        root.update()
        _dwm_title_colors(root, bg_hex)
    except Exception:
        pass
    try:
        if not root.__dict__.get("_tb_bound"):
            root.__dict__["_tb_bound"] = True
            root.bind("<Map>", lambda e, w=root: _on_title_map(e, w), add="+")
    except Exception:  # noqa: BLE001
        pass
    if isinstance(root, tk.Toplevel):
        _enable_collapse(root)      # minimize button = collapse to the title bar


# ------------------------------- updater --------------------------------
_update = {"busy": False}


def parse_version(text):
    """'v1.1.2' -> (1, 1, 2, 0) so versions can be compared."""
    nums = [int(n) for n in re.findall(r"\d+", str(text))][:4]
    return tuple(nums + [0] * (4 - len(nums)))


def update_repo_ok():
    return bool(re.fullmatch(r"[\w.-]+/[\w.-]+", UPDATE_REPO)) and "REPO_NAME" not in UPDATE_REPO


def fetch_latest_release():
    """Ask GitHub for the latest (non-draft, non-prerelease) release of UPDATE_REPO."""
    req = urllib.request.Request(
        f"https://api.github.com/repos/{UPDATE_REPO}/releases/latest",
        headers={"User-Agent": "ymir-macro-updater", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=UPDATE_TIMEOUT) as r:
        data = json.loads(r.read().decode("utf-8"))
    info = {"tag": str(data.get("tag_name", "")),
            "page": data.get("html_url") or f"https://github.com/{UPDATE_REPO}/releases",
            "url": None, "size": None, "digest": None}
    prefix = f"https://github.com/{UPDATE_REPO}/releases/download/"
    for a in data.get("assets", []):
        url = a.get("browser_download_url", "")
        if IS_WIN and a.get("name", "").lower().endswith(".exe") and url.startswith(prefix):
            info.update(url=url, size=a.get("size"), digest=a.get("digest"))
            break
    return info


def _update_check_worker(manual):
    info, error = None, None
    try:
        info = fetch_latest_release()
    except urllib.error.HTTPError as e:
        error = "no release found on GitHub" if e.code == 404 else f"GitHub answered {e.code}"
    except Exception as e:  # noqa: BLE001  (no internet, timeout, bad json ...)
        error = f"{type(e).__name__}: {e}"
    ev.put(("update_result", manual, info, error))


def start_update_check(manual=False):
    if _update["busy"]:
        return
    if not update_repo_ok():
        if manual:
            log("Error: update checker - set UPDATE_REPO (owner/repo) at the top of the script")
        return
    _update["busy"] = True
    log("Checking for updates...")
    threading.Thread(target=_update_check_worker, args=(manual,), daemon=True).start()


def _install_update_worker(info):
    """Download the new .exe next to the running one, check it, then hand over to a small .bat
    that waits for this program to close, swaps the files and starts the new version."""
    exe = sys.executable
    new_path = exe + ".new"
    try:
        log(f"Downloading {info['tag']}...")
        req = urllib.request.Request(info["url"], headers={"User-Agent": "ymir-macro-updater"})
        sha = hashlib.sha256()
        done, last_pct = 0, -1
        with urllib.request.urlopen(req, timeout=UPDATE_TIMEOUT) as r, open(new_path, "wb") as f:
            total = int(r.headers.get("Content-Length") or info.get("size") or 0)
            while True:
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                f.write(chunk)
                sha.update(chunk)
                done += len(chunk)
                if total:
                    pct = done * 100 // total // 20 * 20
                    if pct != last_pct:
                        last_pct = pct
                        log(f"Downloading update... {pct}%")
        # make sure it is the whole, real file
        if info.get("size") and done != info["size"]:
            raise RuntimeError(f"incomplete download ({done} of {info['size']} bytes)")
        with open(new_path, "rb") as f:
            if f.read(2) != b"MZ":
                raise RuntimeError("the downloaded file is not a Windows program")
        digest = str(info.get("digest") or "")
        if digest.startswith("sha256:") and digest[7:].lower() != sha.hexdigest():
            raise RuntimeError("the download does not match GitHub's checksum")

        q = lambda path: path.replace("%", "%%")      # % is special inside a .bat
        bat = os.path.join(tempfile.gettempdir(), "ymir_update.bat")
        with open(bat, "w", encoding="mbcs", errors="replace", newline="\r\n") as f:
            f.write("\n".join([
                "@echo off",
                "set _MEIPASS2=",
                "set PYINSTALLER_RESET_ENVIRONMENT=1",
                f'cd /d "{q(os.path.dirname(exe))}"',
                "set /a n=0",
                ":wait",
                "set /a n+=1",
                f'move /y "{q(new_path)}" "{q(exe)}" >nul 2>&1',
                "if not errorlevel 1 goto done",
                "if %n% geq 60 goto end",
                "ping -n 2 127.0.0.1 >nul",
                "goto wait",
                ":done",
                f'start "" "{q(exe)}"',
                ":end",
                '(goto) 2>nul & del "%~f0"',
            ]) + "\n")
        env = {k: v for k, v in os.environ.items() if k != "_MEIPASS2"}
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        subprocess.Popen(["cmd", "/c", bat], env=env, close_fds=True,
                         creationflags=0x08000000 | 0x00000008)   # no window, detached
        log("Update downloaded - restarting...")
        ev.put(("update_ready",))
    except Exception as e:  # noqa: BLE001
        log(f"Error: update failed - {type(e).__name__}: {e}")
        try:
            os.remove(new_path)
        except OSError:
            pass
        _update["busy"] = False


def install_update(info):
    threading.Thread(target=_install_update_worker, args=(info,), daemon=True).start()


def crt_glass(master, w, h, screen, radius):
    """A w x h picture of an old monitor's glass: scanlines, dark edges, a little glare and a thin
    rim. *radius* rounds the corners (0 = square)."""
    def bgr(colour):
        return np.array([int(colour[i:i + 2], 16) for i in (5, 3, 1)], np.float32)

    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    nx, ny = x / (w - 1) * 2 - 1, y / (h - 1) * 2 - 1
    light = 1.22 - 0.30 * nx ** 4 - 0.30 * ny ** 4 - 0.12 * (nx ** 2 + ny ** 2)
    light *= np.where(y.astype(int) % 3 == 0, 0.72, 1.0)              # scanlines
    img = bgr(screen) * light[..., None]
    img += (7 * np.clip(1 - (nx + 0.45) ** 2 - ((ny + 1) * 1.5) ** 2, 0, 1))[..., None]  # glare
    # signed distance to the (rounded) outline, smoothed over one pixel
    r = min(radius, w // 2, h // 2)
    qx = np.abs(x - (w - 1) / 2) - ((w - 1) / 2 - r)
    qy = np.abs(y - (h - 1) / 2) - ((h - 1) / 2 - r)
    dist = np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - r
    edge = np.clip(1 - np.abs(dist + (1 if r else 0)), 0, 1)[..., None]
    img = img * (1 - edge) + bgr(_mix(screen, App.TEXT, 0.16)) * edge
    inside = np.clip(0.5 - dist, 0, 1)[..., None] if r else 1
    img = img * inside + bgr(App.CARD) * (1 - inside)
    png = cv2.imencode(".png", np.clip(img, 0, 255).astype(np.uint8))[1]
    return tk.PhotoImage(master=master, data=base64.b64encode(png.tobytes()))


class CrtScreen(ScaledCanvas):
    """The activity log drawn like an old monitor: scanlines, dark edges, a soft glow and a
    blinking cursor. *source* is a Text widget (never shown) that holds the lines and colours."""
    PAD_X, PAD_Y, RADIUS, BLINK_MS = 14, 11, 4, 530

    def __init__(self, parent, source):
        self.font = tkfont.Font(family=App.MONO, size=9)
        self.bold = tkfont.Font(family=App.MONO, size=9, weight="bold")
        self.line_h = round(unS(self.font.metrics("linespace"))) + 3
        super().__init__(parent, width=1, height=8 * self.line_h + 2 * self.PAD_Y, bg=App.CARD,
                         highlightthickness=0, bd=0)
        self.source = source
        self.screen = _mix(App.LOGBG, App.ACCENT, 0.035)      # a faint "phosphor" tint
        self.offset = 0                 # rows scrolled up from the newest one
        self.max_offset = 0
        self.back = self.cursor = self.job = self.blink_job = None
        self.cursor_on = True
        self.drag_y = 0
        self.bind("<Configure>", lambda _e: self._resize())
        self.bind("<MouseWheel>", lambda e: self.scroll(3 if e.delta > 0 else -3))
        self.bind("<Button-4>", lambda _e: self.scroll(3))
        self.bind("<Button-5>", lambda _e: self.scroll(-3))
        self.bind("<Button-1>", lambda e: setattr(self, "drag_y", e.y))
        self.bind("<B1-Motion>", self._drag)
        self.bind("<Button-2>" if IS_MAC else "<Button-3>", lambda _e: self._copy())
        self.bind("<Destroy>", lambda _e: self._stop())
        self._blink()

    def refresh(self):
        """The log changed: jump to the newest line and redraw (once, however many lines came)."""
        self.offset = 0
        self._schedule()

    def scroll(self, rows):
        offset = max(0, min(self.max_offset, self.offset + rows))
        if offset != self.offset:
            self.offset = offset
            self._schedule()

    def _drag(self, e):
        rows = int((e.y - self.drag_y) / self.line_h)
        if rows:
            self.drag_y += rows * self.line_h
            self.scroll(rows)

    def _copy(self):
        self.clipboard_clear()
        self.clipboard_append(self.source.get("1.0", "end-1c"))

    def _schedule(self):
        if self.job is None:
            self.job = self.after_idle(self._draw)

    def _stop(self):
        for job in (self.job, self.blink_job):
            if job:
                self.after_cancel(job)
        self.job = self.blink_job = None

    def _blink(self):
        self.cursor_on = not self.cursor_on
        if self.cursor:
            self.itemconfigure(self.cursor, state="normal" if self.cursor_on else "hidden")
        self.blink_job = self.after(self.BLINK_MS, self._blink)

    def _resize(self):
        """Paint the glass (only when the size changes)."""
        w, h = self.winfo_width(), self.winfo_height()
        if w < 8 or h < 8:
            return

        self.back = crt_glass(self, S(w), S(h), self.screen, S(self.RADIUS))
        self._schedule()

    def _rows(self, width):
        """The log as screen rows: each a list of (column, text, tag), long lines wrapped."""
        lines, line, tags = [], [], set()
        for kind, value, _index in self.source.dump("1.0", "end-1c", text=True, tag=True):
            if kind == "tagon":
                tags.add(value)
            elif kind == "tagoff":
                tags.discard(value)
            elif kind == "text":
                tag = next((t for t in tags if t != "sel"), "")
                for i, part in enumerate(value.split("\n")):
                    if i:
                        lines.append(line)
                        line = []
                    line.extend((ch, tag) for ch in part)
        if line:
            lines.append(line)
        rows = []
        for line in lines:
            while True:
                cut = len(line)
                if cut > width:
                    space = "".join(c for c, _t in line[:width + 1]).rfind(" ")
                    cut = space + 1 if space > width // 2 else width
                row, col = [], 0
                for ch, tag in line[:cut]:
                    if row and row[-1][2] == tag:
                        row[-1][1] += ch
                    else:
                        row.append([col, ch, tag])
                    col += 1
                rows.append(row)
                line = line[cut:]
                if not line:
                    break
        return rows

    def _glow(self, x, y, text, colour, font, **kw):
        halo = _mix(self.screen, colour, 0.28)
        for dx, dy in ((-1, 0), (1, 0), (0, 1)):
            self.create_text(x + dx, y + dy, text=text, fill=halo, font=font, **kw)
        self.create_text(x, y, text=text, fill=colour, font=font, **kw)

    def _draw(self):
        self.job = None
        if self.back is None:
            return
        self.delete("all")
        self.cursor = None
        w, h = self.winfo_width(), self.winfo_height()
        self.create_image(0, 0, anchor="nw", image=self.back)
        char_w = max(1, self.font.measure("0") / UI_SCALE)
        rows = self._rows(max(10, int((w - 2 * self.PAD_X) // char_w)))
        if not rows:
            self._glow(w // 2, h // 2, f"No activity yet\nPress {START_KEY.upper()} to run your macro",
                       _mix(self.screen, App.TEXT, 0.5), self.font, justify="center")
            x, y = self.PAD_X, self.PAD_Y
        else:
            visible = max(1, (h - 2 * self.PAD_Y) // self.line_h)
            total = len(rows) + 1                            # +1: the cursor's own row
            self.max_offset = max(0, total - visible)
            self.offset = min(self.offset, self.max_offset)
            start = max(0, total - visible - self.offset)
            y = self.PAD_Y
            for row in rows[start:start + visible]:
                for col, text, tag in row:
                    colour = (self.source.tag_cget(tag, "foreground") if tag else "") or App.TEXT
                    self._glow(self.PAD_X + col * char_w, y, text, colour,
                               self.bold if tag == "warn" else self.font, anchor="nw")
                y += self.line_h
            if self.max_offset:                              # thin scroll position marker
                track = h - 2 * self.RADIUS
                size = max(16, track * visible / total)
                top = self.RADIUS + (track - size) * start / self.max_offset
                self.create_rectangle(w - 7, top, w - 4, top + size, outline="",
                                      fill=_mix(self.screen, App.TEXT, 0.28))
            x = self.PAD_X
            if self.offset:
                return
        self.cursor = self.create_rectangle(
            x, y + 1, x + char_w, y + self.line_h - 3, outline="",
            fill=_mix(self.screen, App.TEXT, 0.7), state="normal" if self.cursor_on else "hidden")


class Picker(tk.Frame):
    """A themed dropdown bound to a StringVar. items = [(value, note, tag picture or None)]."""

    def __init__(self, parent, var, items):
        super().__init__(parent, bg=App.LOGBG, highlightbackground=App.BORDER,
                         highlightthickness=1, cursor="hand2")
        self.var, self.items, self.pop = var, items, None
        self.paint()
        var.trace_add("write", lambda *_a: self.paint())

    def row(self, parent, item, bg, arrow=""):
        value, note, kind = item
        row = tk.Frame(parent, bg=bg)
        pic = tag_image(kind, 18) if kind else None
        if pic:
            lbl = tk.Label(row, image=pic, bg=bg)
            lbl.image = pic
            lbl.pack(side="left", padx=(S(8), 0))
        tk.Label(row, text=value, font=(App.FONT, 10, "bold"), fg=App.TEXT, bg=bg).pack(
            side="left", padx=(S(8), 0), pady=S(6))
        tk.Label(row, text=arrow or note, font=(App.FONT, 8), fg=App.SUB, bg=bg).pack(
            side="right", padx=S(10))
        return row

    def bind_all_parts(self, widget, event, func):
        widget.bind(event, func)
        for child in widget.winfo_children():
            child.bind(event, func)

    def paint(self):
        for child in self.winfo_children():
            child.destroy()
        item = next((i for i in self.items if i[0] == self.var.get()), self.items[0])
        row = self.row(self, item, App.LOGBG, arrow="\u25be")
        row.pack(fill="x", ipadx=S(30))
        self.bind_all_parts(row, "<Button-1>", self.toggle)

    def close(self, _e=None):
        if self.pop is not None:
            self.pop.destroy()
            self.pop = None

    def toggle(self, _e=None):
        if self.pop is not None:
            self.close()
            return
        self.pop = pop = tk.Toplevel(self)
        pop.overrideredirect(True)
        pop.attributes("-topmost", True)
        box = tk.Frame(pop, bg=App.CARD, highlightbackground=App.BORDER, highlightthickness=1)
        box.pack(fill="both", expand=True)
        for item in self.items:
            bg = App.ACCENT_BG if item[0] == self.var.get() else App.CARD
            row = self.row(box, item, bg)
            row.pack(fill="x")

            def pick(_e, value=item[0]):
                self.close()
                self.var.set(value)
            self.bind_all_parts(row, "<Button-1>", pick)
        pop.update_idletasks()
        width = max(self.winfo_width(), pop.winfo_reqwidth())
        pop.geometry(f"{width}x{pop.winfo_reqheight()}+{self.winfo_rootx()}"
                     f"+{self.winfo_rooty() + self.winfo_height() + 2}")
        pop.bind("<Escape>", self.close)
        pop.bind("<FocusOut>", self.close)
        pop.focus_force()


class App:
    BG = "#0b0e14"
    CARD = "#11151e"
    BORDER = "#1a2030"
    LOGBG = "#0f121a"
    TEXT = "#e6e9f2"
    SUB = "#7a8398"
    ACCENT = "#3b82f6"
    # label, pill background, pill text/dot colour
    PILLS = {
        "idle":     ("Idle",     "#1d2230", "#9aa3b8"),
        "waiting":  ("Waiting",  "#2e2410", "#fbbf24"),
        "running":  ("Running",  "#0f2a22", "#34d399"),
        "retrying": ("Retrying", "#14243f", "#60a5fa"),
        "paused":   ("Paused",   "#251d3f", "#a78bfa"),
    }
    def idle_hint(self):
        fam = settings["family"]
        if not fam or not family_valid(fam):
            return "No macro yet. Press + above to build one from blocks, a script or a recording."
        try:
            title, _mode, _prog = load_macro_program(fam)
            how = loop_summary()
        except Exception:  # noqa: BLE001 - a hint must never break the window
            return "This macro has errors - press Edit above to fix it."
        return f"{title} {how}. Press Run Macro or {START_KEY.upper()}."

    def __init__(self, root):
        self.root = root
        self.run_t0 = None
        self.run_start = None
        self.run_last = None
        self.reset_armed = False
        self.reset_job = None
        self.settings_win = None
        self.pill_key = "idle"
        self.step_idx = -1
        self.geo_job = None
        self.mini = None    # small stats bar shown instead of the window while the macro runs

        prepare_window(root)    # hidden + transparent while building, so the window never flickers on open
        apply_theme(settings["theme"])
        root.title("ymir")
        try:
            root.iconbitmap(asset_path(ICON_FILE))
        except (tk.TclError, OSError):
            pass  # no icon file: keep the default window icon
        root.configure(bg=self.BG)
        root.geometry(f"{S(430)}x{S(720)}+20+20")  # top-left
        root.minsize(S(400), S(600))
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        try:
            ttk.Style(root).theme_use("clam")
        except tk.TclError:
            pass

        self.build_ui()
        self.set_pill("idle")
        self.set_step(-1)
        # size the window to what the content really needs (fonts get bigger with
        # Windows display scaling), so nothing is cut off when it opens
        root.update_idletasks()
        w = max(S(430), root.winfo_reqwidth())
        h = max(S(720), root.winfo_reqheight())
        min_h = max(S(520), h - S(160))
        w, h, x, y = self.restore_geometry(w, h, min_h)   # last size / spot (default: top-left)
        root.geometry(f"{w}x{h}+{x}+{y}")
        root.minsize(S(400), min_h)
        style_title_bar(root, self.BG)
        reveal_window(root)
        enable_file_drop(root, self.add_macro_files)      # drop a .ymir / .rec anywhere on the window
        root.bind("<Configure>", self.on_configure)       # remember moves / resizes
        root.bind("<FocusIn>", self.keep_settings_on_top, add="+")   # settings stays above this window
        root.bind("<ButtonPress>", self.keep_settings_on_top, add="+")
        self.pump()
        if UPDATE_CHECK_ON_START:
            root.after(1500, start_update_check)

    # ----- (re)building the window, themes -----
    def apply_styles(self):
        style = ttk.Style(self.root)
        style.configure("Vertical.TScrollbar", troughcolor=self.LOGBG,
                        background=self.SCROLL, bordercolor=self.LOGBG,
                        arrowcolor=self.SUB, lightcolor=self.SCROLL,
                        darkcolor=self.SCROLL, gripcount=0)
        style.map("Vertical.TScrollbar", background=[("active", self.SCROLL_HOVER)])
        try:    # slim, arrow-less scrollbar: just a thumb on the track
            style.layout("Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {
                "sticky": "ns", "children": [("Vertical.Scrollbar.thumb",
                                               {"expand": "1", "sticky": "nswe"})]})])
            style.configure("Vertical.TScrollbar", arrowsize=9, borderwidth=0, relief="flat")
        except tk.TclError:
            pass

    def build_ui(self):
        self.apply_styles()
        self.build_header()
        self.build_macro_bar()
        self.build_now()
        self.build_stats()      # (the loot section sits inside the stats card)
        self.build_footer()    # bottom-packed first, so these two never get cut off
        self.build_controls()
        self.build_log_pane()   # the activity log

    def set_theme(self, name):
        apply_theme(name)
        self.rebuild_ui()
        save_stats()           # the theme lives in the settings part of the json

    def finish_theme(self):
        """The theme was already applied (the settings window followed first): rebuild this window."""
        self.rebuild_ui()
        save_stats()

    def rebuild_ui(self):
        """Rebuild every widget in the new theme and put back what was on screen."""
        r = self.root
        self.disarm_reset()
        geo = r.geometry()      # size + position now: the theme change must not move / resize the window
        try:
            r.attributes("-alpha", 0.0)     # rebuilt unseen, then shown at once (no half-drawn flicker)
        except tk.TclError:
            pass
        keep = {
            "title": self.now_title.cget("text"),
            "detail": self.now_detail.cget("text"),
            "stats": {k: w.cget("text") for k, w in self.stat_labels.items()},
            "topmost": bool(self.topmost.get()),
            "log": self.log_text.dump("1.0", "end-1c", text=True, tag=True),
        }
        for child in r.winfo_children():
            if child is not self.settings_win:      # the settings window is rebuilt by itself
                child.destroy()
        had_mini, self.mini = self.mini is not None, None   # (destroyed above with the rest)
        r.configure(bg=self.BG)
        self.build_ui()
        if had_mini:
            self.show_mini()
        self.now_title.configure(text=keep["title"])
        self.now_detail.configure(text=keep["detail"])
        for k, text in keep["stats"].items():
            self.stat_labels[k].configure(text=text)
        self.topmost.set(keep["topmost"])
        self.set_pill(self.pill_key)
        self.set_step(self.step_idx)
        t = self.log_text
        t.configure(state="normal")
        active = set()
        runs = []                   # neighbouring pieces with the same tags go in as one insert
        for kind, value, _index in keep["log"]:
            if kind == "tagon":
                active.add(value)
            elif kind == "tagoff":
                active.discard(value)
            elif kind == "text":
                tags = tuple(sorted(tag for tag in active if tag in ("ts", "err", "good", "info", "warn", "loot", "step")))
                if runs and runs[-1][1] == tags:
                    runs[-1][0] += value
                else:
                    runs.append([value, tags])
        for value, tags in runs:
            t.insert("end", value, tags)
        t.configure(state="disabled")
        self.crt.refresh()
        r.update_idletasks()
        r.geometry(geo)         # same size and place as before (the log takes up any difference)
        style_title_bar(r, self.BG)     # (this also lets Tk paint everything once, still unseen)
        try:
            r.attributes("-alpha", 1.0)
        except tk.TclError:
            pass
        self.keep_settings_on_top()      # (debounced: one single lift, no flicker)

    # ----- layout helpers -----
    def card(self, title=None, expand=False, pad=(18, 14)):
        outer = tk.Frame(self.root, bg=self.CARD, highlightbackground=self.BORDER,
                         highlightthickness=self.CARD_BW)
        outer.pack(fill="both" if expand else "x", expand=expand, padx=S(16), pady=S(6))
        inner = tk.Frame(outer, bg=self.CARD)
        inner.pack(fill="both", expand=True, padx=pad[0], pady=pad[1])
        if title:
            tk.Label(inner, text=title, font=(App.FONT, 8, "bold"), fg=self.SUB,
                     bg=self.CARD, anchor="w").pack(fill="x", pady=(0, S(10)))
        return inner

    def build_header(self):
        head = tk.Frame(self.root, bg=self.BG)
        head.pack(fill="x", padx=S(18), pady=(S(16), S(8)))
        self.logo_img = None  # keep a reference, or tkinter drops the image
        try:
            logo_path = asset_path(LOGO_FILE)
            stamp = (logo_path, os.path.getmtime(logo_path))
            if _icon_cache.get("logo_stamp") != stamp or "logo" not in _icon_cache:
                _icon_cache["logo"] = tk.PhotoImage(file=logo_path)     # decoded once, not on every rebuild
                _icon_cache["logo_stamp"] = stamp
            self.logo_img = _icon_cache["logo"]
        except (tk.TclError, OSError):
            pass
        if self.logo_img:
            tk.Label(head, image=self.logo_img, bg=self.BG, bd=0).pack(side="left")
        else:
            tk.Label(head, text="ymir", font=(App.FONT, 16, "bold"),
                     fg=self.TEXT, bg=self.BG).pack(side="left")
        self.pill = Pill(head, self.BG)
        self.pill.pack(side="right")

    def build_macro_bar(self):
        """The macro picker: the one thing you do most. Dropdown + New + Edit."""
        row = tk.Frame(self.root, bg=self.BG)
        row.pack(fill="x", padx=S(16), pady=(S(2), S(6)))
        self.macro_dd = ModernDropdown(row, family_items(), settings["family"],
                                       self.on_macro_pick, provider=family_items)
        self.macro_group = IconButtonGroup(row)
        self.macro_group.pack(side="right", fill="y", padx=(S(8), 0))
        self.macro_dd.pack(side="left", fill="x", expand=True)     # packed last: it is what shrinks
        self.macro_group.add("plus", self.open_add_macro)
        self.macro_group.add("list", self.open_manage_macros)
        self.macro_edit_btn = self.macro_group.add("edit", self.edit_macro)
        self.update_macro_edit()
        self.root.after(500, self.update_outline)

    def update_macro_edit(self):
        """The pencil edits the picked macro: greyed out for recordings / when nothing is picked."""
        try:
            self.macro_edit_btn.set_enabled(is_custom(settings["family"]))
        except (tk.TclError, AttributeError):
            pass

    def open_add_macro(self, parent=None, on_create=None):
        """The + button: make a new macro, or add a .ymir / .rec file (picked or dropped)."""
        win = getattr(self, "add_win", None)
        try:
            if win is not None and win.winfo_exists():
                win.deiconify()
                win.lift()
                win.focus_force()
                return
        except tk.TclError:
            pass
        self.add_win = AddMacroDialog(parent or self.root, self, on_create or (lambda: self._open_editor(None)))

    def open_manage_macros(self, parent=None):
        """The list button: every macro in a list - rename, edit or delete each one."""
        win = getattr(self, "manage_win", None)
        try:
            if win is not None and win.winfo_exists():
                win.deiconify()
                win.lift()
                win.focus_force()
                return
        except tk.TclError:
            pass
        self.manage_win = ManageMacrosWindow(parent or self.root, self)

    def macros_changed(self, new_family=None):
        """A macro was renamed / deleted in the list: refresh the dropdowns and the picked macro."""
        if new_family is not None:
            settings["family"] = new_family
        if settings["family"] and not family_valid(settings["family"]):
            settings["family"] = ""
        save_stats()
        self.refresh_macro_bar()
        sw = self.settings_win
        if sw is not None:
            try:
                sw.v_family.set(settings["family"])
                sw.family_dd.set_items(family_items(), settings["family"])
                sw.update_edit_btn()
            except (tk.TclError, AttributeError):
                pass

    def on_macro_pick(self, key):
        if key == settings["family"]:
            return
        settings["family"] = key if family_valid(key) else ""
        save_stats()
        self.refresh_macro_bar()
        if self.settings_win is not None:
            try:
                self.settings_win.v_family.set(settings["family"])
                self.settings_win.family_dd.set_items(family_items(), settings["family"])
                self.settings_win.update_edit_btn()
            except (tk.TclError, AttributeError):
                pass

    def _open_editor(self, key):
        self.open_settings()
        sw = self.settings_win
        if sw is not None:
            sw.show_tab("family")
            sw.open_macro_editor(key)

    def new_macro(self):
        self._open_editor(None)

    def add_rec_file(self, path):
        """Make sure `path` is in a folder the dropdown reads, then pick it."""
        path = os.path.abspath(path)
        folders = [os.path.abspath(f) for f in rec_folders()]
        name = os.path.basename(path)
        if os.path.dirname(path) not in folders:
            base, ext = os.path.splitext(name)
            target, n = os.path.join(rec_dir(), name), 2
            while os.path.exists(target):
                target = os.path.join(rec_dir(), f"{base} ({n}){ext}")
                n += 1
            try:
                shutil.copyfile(path, target)
            except OSError as e:
                self.add_log(f"Error: could not copy the recording: {e}")
                return False
            name = os.path.basename(target)
        try:
            read_rec_file(rec_path(REC_PREFIX + name))
        except RuntimeError as e:
            self.add_log(f"Error: {e}")
            return False
        self.on_macro_pick(REC_PREFIX + name)
        self.refresh_macro_bar()
        self.add_log(f"Picked {name}", "good")
        return True

    def add_ymir_file(self, path):
        """Make sure a .ymir macro is in Documents/ymir/Custom-Macros (copied there when it comes
        from somewhere else, never overwriting a macro of the same name), then pick it."""
        path = os.path.abspath(path)
        name = os.path.basename(path)
        try:
            with open(path, "rb") as f:
                raw = f.read(2 * 1024 * 1024 + 1)
            if len(raw) > 2 * 1024 * 1024:
                raise OSError("the file is too big for a macro")
            text = raw.decode("utf-8-sig", errors="replace")
            if "\x00" in text:
                raise OSError("this is not a text macro")
        except OSError as e:
            self.add_log(f"Error: could not read {name}: {e}")
            return False
        if os.path.dirname(path) != os.path.abspath(custom_dir()):
            base, ext = os.path.splitext(name)
            target, n = os.path.join(custom_dir(), name), 2
            while os.path.exists(target):
                target = os.path.join(custom_dir(), f"{base} ({n}){ext}")
                n += 1
            try:
                shutil.copyfile(path, target)
            except OSError as e:
                self.add_log(f"Error: could not copy the macro: {e}")
                return False
            name = os.path.basename(target)
        try:
            before, _pack["ui"] = _pack["ui"], pack_dir(CUSTOM_PREFIX + name)
            try:
                errors = parse_macro(text)[2]
            finally:
                _pack["ui"] = before
        except Exception:  # noqa: BLE001
            errors = []
        self.on_macro_pick(CUSTOM_PREFIX + name)
        self.refresh_macro_bar()
        if errors:
            self.add_log(f"Added {name}, but line {errors[0][0]} has a problem: {errors[0][1]}", "warn")
        else:
            self.add_log(f"Added {name}", "good")
        return True

    def ask_pack(self, path):
        """Ask about a .ymirpack inside the Add a macro window (opened if needed)."""
        self.open_add_macro()
        self.add_win.ask_pack(path)

    def pack_summary(self, path):
        """What a .ymirpack contains -> (name, details, warning). Raises if it is not a pack."""
        text, manifest, names = read_pack(path)
        meta = {m.group(1).lower(): m.group(2).strip()
                for m in (MACRO_HEADER_RE.match(x.strip()) for x in text.splitlines()) if m}
        recs = sum(n.startswith("rec/") for n in names)
        details = (f"Author: {meta.get('author') or 'unknown'}\n"
                   f"Pictures: {sum(n.startswith('images/') for n in names)}    Recordings: {recs}    "
                   f"Guide: {'yes' if 'guide.md' in names else 'no'}")
        warning = ("A macro can press keys and click anywhere on your PC. Only add it if you trust "
                   "the person who sent it.")
        height = manifest.get("screen_height")
        mine = round(_screen_scale() * BASE_HEIGHT)
        if recs and height and height != mine:
            warning += (f"\n\nIts recordings were shared from a {height}p screen and yours is "
                        f"{mine}p, so their clicks may miss.")
        return meta.get("name") or os.path.basename(path), details, warning

    def add_pack_file(self, path):
        """Unpack a .ymirpack the person has agreed to."""
        try:
            name = import_pack(path)
        except Exception as e:  # noqa: BLE001
            self.add_log(f"Error: could not add {os.path.basename(path)}: {e}")
            return False
        self.on_macro_pick(CUSTOM_PREFIX + name)
        self.refresh_macro_bar()
        save_stats()
        self.add_log(f"Added {name}", "good")
        return True

    def add_macro_files(self, paths):
        """Drag and drop / Browse: a .ymir goes to Custom-Macros, a .rec to Recordings. The last
        one added is picked. Returns (how many were added, how many were not usable)."""
        added = bad = 0
        for p in paths:
            ext = os.path.splitext(str(p))[1].lower()
            if ext == MACRO_EXT:
                ok = self.add_ymir_file(p)
            elif ext == REC_EXT:
                ok = self.add_rec_file(p)
            elif ext == PACK_EXT:
                self.ask_pack(str(p))       # counted once the person answers
                continue
            else:
                self.add_log(f"Skipped {os.path.basename(str(p))}: only {MACRO_EXT}, {REC_EXT} and {PACK_EXT} files can be added")
                ok = False
            added += bool(ok)
            bad += not ok
        return added, bad

    def edit_macro(self):
        self._open_editor(settings["family"])

    def clear_outline(self):
        for strip in getattr(self, "outline", []):
            try:
                strip.destroy()
            except tk.TclError:
                pass
        self.outline, self.outline_at = [], None
        self.outline_status = {}
        self.outline_hud = None
        self.outline_notes = None

    GLASS, EDGE, INK, MUTED = "#10121a", "#2b3040", "#eef0f6", "#8b90a3"
    CYAN, GREEN, AMBER, PINK = "#5eead4", "#4ade80", "#fbbf24", "#ff5fb8"
    CLEAR = "#010203"               # see-through on Windows (rounded corners)

    def update_outline(self):
        """While a Fisch macro runs: corner marks round the reel region, a name pill (top right),
        a status pill (top left) and a live picture of the reel underneath. Nothing is drawn
        inside the region, because the macro reads the screen there."""
        cfg = fisch_settings()
        key = settings.get("family", "")
        region = cfg["region"]
        if not (settings.get("debug") and running() and region and is_custom(key)
                and custom_macro_is_fisch(key)):
            self.clear_outline()
            return
        music = cfg["rodtype"] == ARIA and cfg["music"] == "On"
        if getattr(self, "outline_at", None) == (region, music):
            return
        self.clear_outline()
        left, top, width, height = macro_monitor_rect(self.root)
        px, py, pw, ph = region
        x, y = left + int(width * px / 100), top + int(height * py / 100)
        w, h = max(1, int(width * pw / 100)), max(1, int(height * ph / 100))

        def window(bg, alpha):
            win = tk.Toplevel(self.root)
            win.overrideredirect(True)
            win.attributes("-topmost", True)
            win.configure(bg=bg)
            self.outline.append(win)
            try:
                win.attributes("-alpha", alpha)
                if IS_WIN and bg == self.CLEAR:
                    win.attributes("-transparentcolor", self.CLEAR)
            except tk.TclError:
                pass
            return win

        def pass_clicks(win):
            """Windows: clicks go through, and it never takes focus from the game."""
            if not IS_WIN:
                return
            try:
                win.update_idletasks()
                user32 = ctypes.windll.user32
                hwnd = user32.GetParent(win.winfo_id()) or win.winfo_id()
                style = user32.GetWindowLongW(hwnd, -20)
                user32.SetWindowLongW(hwnd, -20, style | 0x00080000 | 0x00000020 | 0x08000000)
            except Exception:  # noqa: BLE001
                pass

        def panel(pw_, ph_, gx, gy, alpha=0.94):
            """A rounded dark panel of that size at that place; returns its canvas."""
            bg = self.CLEAR if IS_WIN else self.GLASS
            win = window(bg, alpha)
            cv = tk.Canvas(win, width=pw_, height=ph_, bg=bg, highlightthickness=0, bd=0)
            cv.pack()
            rounded_rect(cv, 0, 0, pw_ - 1, ph_ - 1, ph_ // 2 if ph_ < 30 else 12,
                         fill=self.GLASS, outline=self.EDGE)
            win.geometry(f"{pw_}x{ph_}+{gx}+{gy}")
            pass_clicks(win)
            return cv

        def strip(sw, sh, sx, sy, colour, alpha):
            win = window(colour, alpha)
            win.geometry(f"{sw}x{sh}+{sx}+{sy}")
            pass_clicks(win)

        # a hair-thin frame, with brighter marks on the four corners
        for sw, sh, sx, sy in ((w + 4, 1, x - 2, y - 2), (w + 4, 1, x - 2, y + h + 1),
                               (1, h + 2, x - 2, y - 1), (1, h + 2, x + w + 1, y - 1)):
            strip(sw, sh, sx, sy, self.CYAN, 0.35)
        arm, down = min(18, w // 4), min(8, h + 4)
        for cx, ax in ((x - 4, x - 4), (x + w + 2, x + w + 4 - arm)):
            strip(arm, 2, ax, y - 4, self.CYAN, 1.0)
            strip(arm, 2, ax, y + h + 2, self.CYAN, 1.0)
            strip(2, down, cx, y - 4, self.CYAN, 1.0)
            strip(2, down, cx, y + h + 4 - down, self.CYAN, 1.0)

        bold = tkfont.Font(root=self.root, family=App.FONT, size=9, weight="bold")
        ph_ = bold.metrics("linespace") + 10
        above = y - ph_ - 10
        if above < top:
            above = y + h + 10

        name_w = bold.measure("REEL") + 24
        name = panel(name_w, ph_, x + w + 4 - name_w, above)
        name.create_text(name_w // 2, ph_ // 2, text="REEL", fill=self.MUTED, font=bold)

        status_w = bold.measure("Waiting for a bite") + 40
        status = panel(status_w, ph_, x - 4, above)
        dot = status.create_oval(12, ph_ // 2 - 3, 18, ph_ // 2 + 3, fill=self.MUTED, outline="")
        text = status.create_text(26, ph_ // 2, anchor="w", text="Idle", fill=self.INK, font=bold)
        self.outline_status = {"cv": status, "dot": dot, "text": text, "bold": bold, "h": ph_}

        hud_w = max(240, min(w, 520))
        hud_y = min(y + h + 40, top + height - 36)
        hud_h = 46 if music else 30
        hud_y = min(hud_y, top + height - hud_h - 6)
        self.outline_hud = panel(hud_w, hud_h, x + (w - hud_w) // 2, hud_y, 0.9)

        self.outline_notes = None
        if music and IS_WIN:            # needs a see-through window
            _zx, zy, _zw, zh = note_zone(region)
            nh = max(1, int(height * zh / 100))
            win = window(self.CLEAR, 1.0)
            cv = tk.Canvas(win, width=w, height=nh, bg=self.CLEAR, highlightthickness=0, bd=0)
            cv.pack()
            win.geometry(f"{w}x{nh}+{x}+{top + int(height * zy / 100)}")
            pass_clicks(win)
            try:                        # keep our own drawing out of the macro's screenshots
                user32 = ctypes.windll.user32
                user32.SetWindowDisplayAffinity(user32.GetParent(win.winfo_id()) or win.winfo_id(), 0x11)
            except Exception:  # noqa: BLE001
                pass
            self.outline_notes = cv
            self.note_tick(cv)
        self.outline_at = (region, music)

    def note_tick(self, over):
        """Moves the note boxes about 30 times a second, between the macro's own looks."""
        if over is not getattr(self, "outline_notes", None):
            return                      # the overlay was closed or rebuilt
        try:
            live = reel_status_text() in ("Minigame: reeling", "Fish bit!")
            notes = list(_reel_state.get("notes", [])) if live else []
            ow, oh = int(over.cget("width")), int(over.cget("height"))
            pool = getattr(over, "pool", None)
            if pool is None:
                pool = over.pool = []
            while len(pool) < len(notes):
                pool.append((over.create_rectangle(0, 0, 0, 0, outline=self.PINK, width=2),
                             over.create_line(0, 0, 0, 0, fill=self.PINK, width=2)))
            now = time.time()
            for i, (box, line) in enumerate(pool):
                if i >= len(notes):
                    over.itemconfigure(box, state="hidden")
                    over.itemconfigure(line, state="hidden")
                    continue
                nx, ny, nw, nh, vy, seen_at = notes[i]
                ny = min(1.0, ny + vy * min(0.25, max(0.0, now - seen_at)))   # where it is by now
                px, py = nx * ow, ny * oh
                rx, ry = nw * ow / 2 + 5, nh * oh / 2 + 5
                over.coords(box, px - rx, py - ry, px + rx, py + ry)
                over.coords(line, px, py + ry, px, oh)
                over.itemconfigure(box, state="normal")
                over.itemconfigure(line, state="normal")
            self.root.after(33, self.note_tick, over)
        except tk.TclError:
            pass

    def update_outline_status(self):
        status = getattr(self, "outline_status", {})
        text = reel_status_text()
        if status:
            cv = status["cv"]
            if text.startswith(("Caught", "Fish caught")):
                colour = self.GREEN
            elif text in ("Fish bit!", "Shaking", "Waiting for a bite", "Casting"):
                colour = self.AMBER
            elif text.startswith("Minigame"):
                colour = self.CYAN
            else:
                colour = self.MUTED
            if cv.itemcget(status["text"], "text") != text:
                cv.itemconfigure(status["text"], text=text)
                cv.itemconfigure(status["dot"], fill=colour)
                wide = status["bold"].measure(text) + 40            # long fish names
                if wide > int(cv.cget("width")):
                    cv.configure(width=wide)
                    cv.master.geometry(f"{wide}x{status['h']}")
                    cv.delete("back")
                    back = rounded_rect(cv, 0, 0, wide - 1, status["h"] - 1, status["h"] // 2,
                                        fill=self.GLASS, outline=self.EDGE, tags="back")
                    cv.tag_lower(back)
        cv = getattr(self, "outline_hud", None)
        if cv is None:
            return
        cv.delete("live")
        bw = int(cv.cget("width"))
        left, span = 14, bw - 28
        rounded_rect(cv, left, 11, left + span, 19, 4, fill="#252a39", outline="", tags="live")
        data = _reel_state.get("hud")
        notes = _reel_state.get("notes", []) if text in ("Minigame: reeling", "Fish bit!") else []
        for note in notes:
            cv.create_text(left + note[0] * span, 34, text="\u266a", fill=self.PINK,
                           font=(App.FONT, 13, "bold"), tags="live")
        if data and text in ("Minigame: reeling", "Fish bit!"):
            centre, size, fish, held = data
            a = left + max(0.0, centre - size / 2) * span
            b = left + min(1.0, centre + size / 2) * span
            rounded_rect(cv, a, 8, b, 22, 7, fill=self.CYAN if held else "#cbd0dd",
                         outline="", tags="live")
            if fish is not None:
                fx = left + fish * span
                cv.create_line(fx, 5, fx, 25, fill=self.GREEN, width=3, capstyle="round", tags="live")

    def show_stat_names(self):
        for key, name in stat_names.items():
            self.stat_captions[key].configure(text=name)

    def refresh_macro_bar(self):
        """The picked macro or the list of macros changed (here or in Settings)."""
        try:
            self.macro_dd.set_items(family_items(), settings["family"])
            if (settings["family"] != getattr(self, "loot_shown", None)       # or the script was edited
                    or config_main_loot(settings["family"]) != self.loot_zero):
                use_config_names(settings["family"])
                self.show_stat_names()
                self.draw_loot()
            self.update_macro_edit()
            self.update_outline()
            if not running() and self.now_title.cget("text") == "Not running":
                self.now_detail.configure(text=self.idle_hint())
        except (tk.TclError, AttributeError):
            pass

    def _loot_thumb(self, picture, size):
        """The loot picture as a small image (None without one). Kept alive: Tk drops pictures
        nobody holds on to."""
        try:
            img = block_thumb(picture, size, size) if picture else None
        except Exception:  # noqa: BLE001
            img = None
        if img is not None:
            self.loot_images.append(img)
        return img

    def draw_loot(self):
        """The loot section of the stats card. Main drops look like the Runs / Errors counters,
        with their picture in front; extra drops are listed behind the Details button."""
        box = self.loot_box
        for w in box.winfo_children():
            w.destroy()
        self.loot_images = []
        self.loot_shown = settings["family"]
        self.loot_zero = config_main_loot(self.loot_shown)
        loot_items = {n: [0, pic, LOOT_MAIN] for n, pic in self.loot_zero.items()}
        loot_items.update(loot_of(self.loot_shown))
        main = [(n, v) for n, v in loot_items.items() if v[2] == LOOT_MAIN]
        extra = [(n, v) for n, v in loot_items.items() if v[2] != LOOT_MAIN]
        if not (main or extra):
            box.pack_forget()
            return
        box.pack(fill="x", pady=(S(10), 0))
        tk.Frame(box, height=S(1), bg=self.BORDER).pack(fill="x", pady=(0, S(10)))

        per_row = min(4, len(main))
        for r0 in range(0, len(main), 4):
            row = tk.Frame(box, bg=self.CARD)
            row.pack(fill="x", pady=(0 if r0 == 0 else 8, 0))
            for i in range(per_row):
                row.grid_columnconfigure(i * 2, weight=1, uniform="lootcol")
            for i, (name, (amount, picture, _kind)) in enumerate(main[r0:r0 + 4]):
                if i:
                    tk.Frame(row, width=S(1), bg=self.BORDER).grid(row=0, column=i * 2 - 1, sticky="ns", pady=S(2))
                cell = tk.Frame(row, bg=self.CARD)
                cell.grid(row=0, column=i * 2)
                img = self._loot_thumb(picture, 30)
                if img is not None:
                    tk.Label(cell, image=img, bg=self.CARD, bd=0).pack(side="left", padx=(0, S(8)))
                txt = tk.Frame(cell, bg=self.CARD)
                txt.pack(side="left")
                tk.Label(txt, text=f"{amount:,}", font=(App.FONT, 16, "bold"), fg=self.TEXT,
                         bg=self.CARD).pack()
                short = name if len(name) <= 11 else name[:10] + "\u2026"
                tk.Label(txt, text=short.upper(), font=(App.FONT, 7, "bold"), fg=self.SUB,
                         bg=self.CARD).pack(pady=(S(1), 0))

        if not extra:
            return
        bar = tk.Frame(box, bg=self.CARD, cursor="hand2")
        bar.pack(fill="x", pady=(10 if main else 0, 0))
        lbl = tk.Label(bar, text=f"DETAILS  ({len(extra)})", font=(App.FONT, 8, "bold"), fg=self.SUB,
                       bg=self.CARD, cursor="hand2")
        lbl.pack(side="left")
        chev = block_icon(bar, "chev_up" if self.loot_open else "chev_down", 14, self.SUB, self.CARD)
        chev.configure(cursor="hand2")
        chev.pack(side="left", padx=(S(4), 0))

        def toggle(_e=None):
            self.loot_open = not self.loot_open
            self.draw_loot()
        for w in (bar, lbl, chev):
            w.bind("<Button-1>", toggle)
        if not self.loot_open:
            return
        lst = tk.Frame(box, bg=self.LOGBG, padx=S(10), pady=S(6))
        lst.pack(fill="x", pady=(S(6), 0))
        for name, (amount, picture, _kind) in extra[:8]:
            line = tk.Frame(lst, bg=self.LOGBG)
            line.pack(fill="x", pady=S(2))
            img = self._loot_thumb(picture, 20)
            slot = tk.Frame(line, bg=self.LOGBG, width=S(24), height=S(20))
            slot.pack(side="left")
            slot.pack_propagate(False)
            if img is not None:
                tk.Label(slot, image=img, bg=self.LOGBG, bd=0).pack(expand=True)
            tk.Label(line, text=name, font=(App.FONT, 9), fg=self.TEXT, bg=self.LOGBG,
                     anchor="w").pack(side="left", padx=(S(6), 0))
            tk.Label(line, text=f"{amount:,}", font=(App.FONT, 9, "bold"), fg=self.TEXT,
                     bg=self.LOGBG).pack(side="right")
        if len(extra) > 8:
            tk.Label(lst, text=f"+ {len(extra) - 8} more", font=(App.FONT, 8), fg=self.SUB,
                     bg=self.LOGBG, anchor="w").pack(fill="x", pady=(S(2), 0))

    def toggle_record(self):
        """Record button (or F8 while no macro is picked): ask which format, then record."""
        if running() or _recording:
            self.add_log("Warning: stop the macro or recording first")
            return
        win = getattr(self, "_rec_choice", None)
        try:
            if win is not None and win.winfo_exists():
                win.lift()
                win.focus_force()
                return
        except tk.TclError:
            pass
        self._rec_choice = RecordChoiceWindow(self, self.start_recording)

    def start_recording(self, fmt, countdown):
        """fmt: 'ymir' (simple steps, edited later) or 'rec' (TinyTask-style). countdown: wait first."""
        if running() or _recording:
            return
        seconds = REC_COUNTDOWN_SECONDS if countdown else 0
        save_stats()                                    # remembers the countdown switch
        rec = TinyTaskRecorder() if fmt == "rec" else MacroRecorder(use_binds=False)
        try:
            rec.start()
        except Exception as e:  # noqa: BLE001
            self.add_log(f"Error: could not start recording: {e}")
            return
        ind = tk.Toplevel(self.root)
        ind.overrideredirect(True)
        ind.attributes("-topmost", True)
        label = tk.Label(ind, font=(App.FONT, 11, "bold"), fg="#ffffff", bg="#111111", padx=S(14), pady=S(8), width=34)
        label.pack(side="left")
        stop = tk.Label(ind, text="Stop", fg="#ffffff", bg="#ef4444", padx=S(12), pady=S(8), cursor="hand2")
        stop.pack(side="left", fill="y")
        stop.bind("<Button-1>", lambda _e: setattr(rec, "stop_requested", True))
        ind.update_idletasks()
        left, top, width, _h = macro_monitor_rect(self.root)
        w, h = ind.winfo_reqwidth(), ind.winfo_reqheight()
        x, y = left + (width - w) // 2, top + 8
        ind.geometry(f"{w}x{h}{x:+d}{y:+d}")
        rec.ignore = (x, y, x + w, y + h)
        overlay = CountdownOverlay(self.root) if seconds else None
        self.root.iconify()
        live_text = f"\u25cf REC {'.rec' if fmt == 'rec' else '.ymir'}   press {RECORD_KEY.upper()} to stop"

        def tick_rec(n):
            if n > 0:
                if rec.stop_requested:                  # cancelled during the countdown
                    rec.stop()
                    if overlay is not None:
                        overlay.close()
                    ind.destroy()
                    self.root.deiconify()
                    self.add_log("Recording cancelled")
                    return
                label.configure(text=f"Recording starts in {n}")
                if overlay is not None:
                    overlay.show(n)
                self.root.after(1000, tick_rec, n - 1)
                return
            if n == 0:
                label.configure(text=live_text)
                if overlay is not None:
                    overlay.go()
                rec.begin()
            if not rec.stop_requested:
                self.root.after(80, tick_rec, -1)
                return
            try:
                data = rec.to_bytes() if fmt == "rec" else rec.to_lines()
            finally:
                rec.stop()
            ind.destroy()
            self.root.deiconify()
            if fmt == "rec":
                self.save_rec(rec, data)
                return
            if not data:
                self.add_log("Warning: nothing was recorded")
                return
            name = "Recording " + time.strftime("%Y-%m-%d %H-%M-%S")
            try:
                with open(os.path.join(custom_dir(), name + MACRO_EXT), "w", encoding="utf-8") as fh:
                    fh.write(f"name: {name}\ntype: once\n\n" + "\n".join(data) + "\n")
            except OSError as e:
                self.add_log(f"Error: could not save the recording: {e}")
                return
            self.on_macro_pick(CUSTOM_PREFIX + name + MACRO_EXT)
            self.refresh_macro_bar()
            self.add_log(f"Saved {name}", "good")

        tick_rec(seconds)

    def save_rec(self, rec, data):
        """A finished TinyTask-style recording -> a .rec file in Documents\\ymir\\Recordings. The
        person is asked for a name first (cancelling keeps the dated default, so it is never lost)."""
        if rec.event_count() < 2:                       # only the start position = nothing happened
            self.add_log("Warning: nothing was recorded")
            return
        folder = rec_dir()
        default = "Recording " + time.strftime("%Y-%m-%d %H-%M-%S")
        dlg = SaveRecordingWindow(self, default, folder, rec.event_count())
        self.root.wait_window(dlg)                      # closing / Esc keeps the dated default name
        name = safe_rec_name(dlg.result) or default
        path, n = os.path.join(folder, name + REC_EXT), 2
        while os.path.exists(path):                     # never overwrite an older recording
            path = os.path.join(folder, f"{name} ({n}){REC_EXT}")
            n += 1
        try:
            with open(path, "wb") as fh:
                fh.write(data)
        except OSError as e:
            self.add_log(f"Error: could not save the recording: {e}")
            return
        self.add_log(f"Saved {os.path.basename(path)} ({rec.event_count()} events) in "
                     f"{os.path.dirname(path)}", "good")
        self.add_rec_file(path)                         # listed in the dropdown + picked

    def build_controls(self):
        row = tk.Frame(self.root, bg=self.BG)
        row.pack(side="bottom", fill="x", padx=S(16), pady=(S(5), S(5)))
        for col in range(3):
            row.columnconfigure(col, weight=1, uniform="tiles")

        self.btn_start = ActionTile(row, "Run Macro", START_KEY.upper(), "play",
                                    self.ACCENT, toggle_macro, self.BG)
        self.btn_pause = ActionTile(row, "Pause", PAUSE_KEY.upper(), "pause",
                                    "#f5b942", toggle_pause, self.BG)
        self.btn_record = ActionTile(row, "Record", RECORD_KEY.upper(), "rec", "#ef4444",
                                     self.toggle_record, self.BG)
        for col, tile in enumerate((self.btn_start, self.btn_pause, self.btn_record)):
            tile.grid(row=0, column=col, sticky="ew",
                      padx=(0 if col == 0 else 4, 0 if col == 2 else 4))

    def build_now(self):
        self.overview = self.card()
        c = self.now_box = tk.Frame(self.overview, bg=self.CARD)
        c.pack(fill="x")
        top = tk.Frame(c, bg=self.CARD)
        top.pack(fill="x")
        self.now_title = tk.Label(top, text="Not running", font=(App.FONT, 16, "bold"),
                                  fg=self.TEXT, bg=self.CARD, anchor="w")
        self.now_title.pack(side="left")
        self.step_count = tk.Label(top, text="", font=(App.FONT, 9),
                                   fg=self.SUB, bg=self.CARD)
        self.step_count.pack(side="right")
        self.now_detail = tk.Label(c, text=self.idle_hint(), font=(App.FONT, 10),
                                   fg=self.SUB, bg=self.CARD, anchor="w",
                                   justify="left", wraplength=S(380))
        self.now_detail.pack(fill="x", pady=(S(2), S(12)))
        self.now_detail.bind("<Configure>", lambda e: self.now_detail.configure(wraplength=max(200, e.width - 4)))
        self.stepper = Stepper(c, len(step_names()), self.CARD,
                               (self.STEP_DONE, self.ACCENT_SOFT, self.STEP_PENDING))
        self.stepper.pack(fill="x")

    def build_stats(self):
        self.overview_line = tk.Frame(self.now_box, height=S(1), bg=self.BORDER)
        self.overview_line.pack(fill="x", pady=(S(14), S(12)))
        c = self.stats_box = tk.Frame(self.overview, bg=self.CARD)
        c.pack(fill="x")
        row = tk.Frame(c, bg=self.CARD)
        row.pack(fill="x")
        self.stat_labels = {}
        self.stat_captions = {}
        items = (("runs", "Runs"), ("errors", "Errors"), ("run_last", "Last run"),
                 ("run_time", "Total time"))
        px = max(16, round(16 * icon_scale(self.root)))
        self.reset_img = trash_icon(self.SUB, px)
        self.reset_img_hot = trash_icon("#f87171", px) or self.reset_img
        self.reset_btn = tk.Label(row, image=self.reset_img, bg=self.CARD, bd=0, cursor="hand2",
                                  text="" if self.reset_img is not None else "\u25a0",
                                  fg=self.SUB, font=(App.FONT, 12))
        self.reset_btn.pack(side="right", padx=(S(6), 0))
        self.reset_btn.bind("<Button-1>", self.on_reset_click)
        self.reset_btn.bind("<Enter>", lambda _e: self._paint_reset(True))
        self.reset_btn.bind("<Leave>", lambda _e: self._paint_reset(False))
        colors = {"errors": self.SUB}      # turns red when there is an error
        for i, (key, caption) in enumerate(items):
            box = tk.Frame(row, bg=self.CARD)
            box.pack(side="left", expand=True, fill="x")
            val = tk.Label(box, text="--:--" if key in ("run_last", "run_time") else "0",
                           font=(App.FONT, 16, "bold"),
                           fg=colors.get(key, self.TEXT), bg=self.CARD)
            val.pack()
            cap = tk.Label(box, text=stat_names.get(key, caption), font=(App.FONT, 8), fg=self.SUB,
                           bg=self.CARD)
            cap.pack(pady=(S(1), 0))
            self.stat_captions[key] = cap
            self.stat_labels[key] = val
        # loot: main drops as counters, extra drops folded under "Details"
        self.loot_open = getattr(self, "loot_open", False)
        self.loot_images = []
        self.loot_box = tk.Frame(c, bg=self.CARD)
        self.draw_loot()

    def build_log_pane(self):
        """The activity log card, filling the rest of the window."""
        outer = tk.Frame(self.root, bg=self.BG)
        outer.pack(fill="both", expand=True, padx=S(16), pady=S(6))
        log_host = tk.Frame(outer, bg=self.CARD, highlightbackground=self.BORDER,
                            highlightthickness=self.CARD_BW)
        log_host.pack(fill="both", expand=True)
        self.build_log(parent=log_host)

    def refresh_labels(self):
        """The macro was changed in Settings: the number of steps stays the same, nothing to do."""
        try:
            self.stepper.set_count(len(step_names()))
            self.set_step(-1 if self.step_idx >= len(step_names()) else self.step_idx)
        except (tk.TclError, AttributeError, KeyError):
            pass
        self.refresh_macro_bar()

    def _paint_reset(self, hot=False):
        """Red bin. A second click is armed for 3s: the bin turns brighter on a red pad."""
        img = self.reset_img_hot if (hot or self.reset_armed) else self.reset_img
        try:
            if img is not None:
                self.reset_btn.configure(image=img, bg="#3f1d24" if self.reset_armed else self.CARD)
            else:
                self.reset_btn.configure(fg="#f87171" if (hot or self.reset_armed) else self.SUB,
                                         bg="#3f1d24" if self.reset_armed else self.CARD)
        except tk.TclError:
            pass

    def on_reset_click(self, _e=None):
        """First click arms the bin, a second click within 3s erases everything."""
        if self.reset_armed:
            self.disarm_reset()
            reset_stats()
        else:
            self.reset_armed = True
            self._paint_reset(True)
            self.reset_job = self.root.after(3000, self.disarm_reset)

    def disarm_reset(self):
        if self.reset_job:
            try:
                self.root.after_cancel(self.reset_job)
            except tk.TclError:
                pass
            self.reset_job = None
        self.reset_armed = False
        self._paint_reset(False)

    def build_log(self, parent=None):
        """Build the activity log inside *parent* (a Frame from the PanedWindow) or as a
        standalone card on self.root when parent is None (kept for compatibility)."""
        if parent is None:
            c = self.card("ACTIVITY", expand=True)
        else:
            c = tk.Frame(parent, bg=self.CARD)
            c.pack(fill="both", expand=True, padx=S(18), pady=(S(10), S(10)))
            head = tk.Frame(c, bg=self.CARD)
            head.pack(fill="x", pady=(0, S(8)))
            tk.Label(head, text="Activity", font=(App.FONT, 9, "bold"), fg=self.TEXT,
                     bg=self.CARD).pack(side="left")
            clear = tk.Label(head, text="Clear", font=(App.FONT, 8), fg=self.SUB, bg=self.CARD,
                             cursor="hand2")
            clear.pack(side="right")
            clear.bind("<Button-1>", lambda _e: self.clear_log())
            clear.bind("<Enter>", lambda _e: clear.configure(fg=self.TEXT))
            clear.bind("<Leave>", lambda _e: clear.configure(fg=self.SUB))
        # the Text only stores the lines and their colours; CrtScreen is what you see
        self.log_text = tk.Text(c, state="disabled")
        self.crt = CrtScreen(c, self.log_text)
        self.crt.pack(fill="both", expand=True)
        self.log_text.tag_configure("ts", foreground=self.LOG_TS)
        self.log_text.tag_configure("err", foreground="#f87171")
        self.log_text.tag_configure("good", foreground="#34d399")
        self.log_text.tag_configure("info", foreground=self.ACCENT_SOFT)
        self.log_text.tag_configure("loot", foreground="#fb923c")
        self.log_text.tag_configure("step", foreground="#c084fc")
        self.log_text.tag_configure("warn", foreground="#facc15", font=(App.MONO, 9, "bold"))

    def clear_log(self):
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")
        self.crt.refresh()

    def keep_settings_on_top(self, _event=None):
        """The settings window stays above the main window, even when that one is always on top."""
        if self.settings_win is None or getattr(self, "_lift_job", None):
            return                       # nothing to do, or a lift is already scheduled
        self._lift_job = self.root.after(60, self._lift_settings)

    def _lift_settings(self):
        """One single lift, 60 ms after the last request (many events -> no flicker)."""
        self._lift_job = None
        win = self.settings_win
        if win is None:
            return
        try:
            if win.state() == "withdrawn":
                return                   # hidden behind a sub window (Less windows)
            win.lift()                   # it is owned by the main window and topmost already
        except tk.TclError:
            pass

    def on_topmost_toggle(self):
        on = bool(self.topmost.get())
        self.root.attributes("-topmost", on)
        self.keep_settings_on_top()
        settings["always_on_top"] = on
        save_stats()

    def build_footer(self):
        foot = tk.Frame(self.root, bg=self.BG)
        foot.pack(side="bottom", fill="x", padx=S(18), pady=(S(8), S(12)))
        tk.Frame(self.root, height=S(1), bg=self.BORDER).pack(side="bottom", fill="x", padx=S(16))
        self.topmost = tk.BooleanVar(value=bool(settings.get("always_on_top")))
        self.root.attributes("-topmost", self.topmost.get())     # restore the saved state
        left = tk.Frame(foot, bg=self.BG)
        left.pack(side="left")
        sw = ToggleSwitch(left, self.topmost, self.on_topmost_toggle, parent_bg=self.BG)
        sw.pack(side="left")
        lbl = tk.Label(left, text="Always on top", font=(App.FONT, 9), fg=self.SUB,
                       bg=self.BG, cursor="hand2")
        lbl.pack(side="left", padx=(S(8), 0))
        lbl.bind("<Button-1>", sw.flip)
        tk.Label(left, text=VERSION, font=(App.FONT, 9), fg=self.SUB,
                 bg=self.BG).pack(side="left", padx=(S(14), 0))
        upd = tk.Label(left, text="\u21bb  Updates", font=(App.FONT, 9), fg=self.SUB,
                       bg=self.BG, cursor="hand2")
        upd.pack(side="left", padx=(S(14), 0))
        upd.bind("<Button-1>", lambda _e: start_update_check(manual=True))
        upd.bind("<Enter>", lambda _e: upd.configure(fg=self.TEXT))
        upd.bind("<Leave>", lambda _e: upd.configure(fg=self.SUB))

        self.settings_btn = tk.Label(foot, text="\u2699  Settings", font=(App.FONT, 9),
                                     fg=self.SUB, bg=self.BG, cursor="hand2")
        self.settings_btn.pack(side="right")
        self.settings_btn.bind("<Button-1>", lambda _e: self.open_settings())
        self.settings_btn.bind("<Enter>", lambda _e: self.settings_btn.configure(fg=self.TEXT))
        self.settings_btn.bind("<Leave>", lambda _e: self.settings_btn.configure(fg=self.SUB))

    # ----- state updates -----
    def set_pill(self, key):
        self.pill_key = key
        text, bg, fg = self.PILLS[key]
        self.pill.update_pill(text, bg, fg)
        if key == "idle":
            self.now_box.pack_forget()
        else:
            self.now_box.pack(fill="x", before=self.stats_box)
        if self.mini is not None:
            self.mini_bar.set_status(key)
        if key == "idle":
            self.btn_start.update_tile(label="Run Macro", enabled=True, active=False)
            self.btn_pause.update_tile(label="Pause", enabled=False, active=False)
        elif key == "paused":
            self.btn_start.update_tile(label="Stop Macro", enabled=True, active=False)
            self.btn_pause.update_tile(label="Resume", enabled=True, active=True)
        else:  # waiting / running / retrying
            self.btn_start.update_tile(label="Stop Macro", enabled=True, active=True)
            self.btn_pause.update_tile(label="Pause", enabled=True, active=False)

    def set_step(self, idx):
        self.step_idx = idx
        self.stepper.set_index(idx)
        self.step_count.configure(
            text="" if idx < 0 else f"Step {idx + 1} of {len(step_names())}")

    def add_log(self, msg, style=None):
        t = self.log_text
        t.configure(state="normal")
        t.insert("end", time.strftime("%H:%M:%S") + "   ", "ts")
        low = msg.lower()
        if low.startswith("error"):
            label, tag, msg = "ERROR", "err", msg[5:].lstrip(" :-")
        elif style == "warn" or low.startswith("warn"):
            label, tag = "WARN", "warn"
        elif low.startswith("loot:"):
            label, tag, msg = "LOOT", "loot", msg[5:].strip()
        elif low.startswith("step:"):
            label, tag, msg = "STEP", "step", msg[5:].strip()
        elif style == "good" or low.startswith("started") or (low.startswith("run ") and "finished" in low):
            label, tag = "OK", "good"
        elif low.startswith(("waiting", "stopped", "run ", "paused", "resumed")):
            label, tag = "STATUS", "info"
        else:
            label, tag = "INFO", "ts"
        t.insert("end", f"[{label}] ", tag)
        t.insert("end", msg + "\n", style or (tag if tag == "err" else ""))
        lines = int(t.index("end-1c").split(".")[0])
        if lines > 300:
            t.delete("1.0", f"{lines - 300}.0")
        t.configure(state="disabled")
        self.crt.refresh()

    def handle(self, e):
        kind = e[0]
        if kind == "log":
            self.add_log(e[1], e[2] if len(e) > 2 else None)
        elif kind == "steps":
            self.stepper.set_count(len(step_names()))
            self.set_step(-1)
        elif kind == "progress":
            self.progress = e[1]
            if self.mini is not None:
                self.mini_bar.show(*e[1])
        elif kind == "stat_names":
            config_names[run_config] = dict(stat_names)
            self.show_stat_names()
        elif kind == "loot_seed":
            self.loot_seed = e[1]
        elif kind == "loot_clear":
            loot_of(e[1]).clear()
            self.draw_loot()
            save_stats()
        elif kind == "loot":
            item = loot_of(run_config).setdefault(e[1], [0, "", LOOT_MAIN])
            item[0] += e[2]
            item[1] = e[3] or item[1]
            item[2] = e[4] if len(e) > 4 else item[2]
            self.draw_loot()
            save_stats()
            self.add_log(f"Loot: +{e[2]} {e[1]}")
        elif kind == "now":
            self.now_title.configure(text=e[1])
            self.now_detail.configure(text=e[2])
        elif kind == "detail":
            self.now_detail.configure(text=e[1])
        elif kind == "step":
            self.set_step(e[1])
        elif kind == "status":
            self.set_pill(e[1])
        elif kind == "stats":
            self.stat_labels["runs"].configure(text=str(e[1]))
            self.stat_labels["errors"].configure(text=str(e[2]), fg="#f87171" if e[2] else self.SUB)
        elif kind == "captured":
            if self.settings_win:
                self.settings_win.on_captured(e[1], e[2])
        elif kind == "settings_msg":
            if self.settings_win:
                self.settings_win.say(e[1], error=e[2], good=e[3])
        elif kind == "update_result":
            self.on_update_result(e[1], e[2], e[3])
        elif kind == "update_ready":
            self.on_close()          # the .bat swaps the files and starts the new version
        elif kind == "run_started":
            self.run_start = time.time()
        elif kind == "run_ended":
            if self.run_start:
                self.run_last = time.time() - self.run_start
            self.run_start = None
        elif kind == "started":
            self.run_t0 = time.time()
            self.run_start = None
            self.run_last = None
            self.set_pill("running")
            self.show_mini()
        elif kind == "stopping":
            self.hide_mini()
        elif kind == "record_menu":
            self.toggle_record()
        elif kind == "done":
            self.hide_mini()
            self.run_t0 = None
            self.run_start = None
            self.set_pill("idle")
            _macro_steps.clear()
            self.stepper.set_count(len(step_names()))
            self.set_step(-1)
            self.now_title.configure(text="Stopped")
            self.now_detail.configure(text=self.idle_hint())

    def debug_tick(self):
        """Show overlay: show / update / remove the outlines overlay (called from pump)."""
        state = (bool(settings.get("debug")), settings.get("family"), running())
        if state != getattr(self, "outline_state", None):
            self.outline_state = state
            self.update_outline()
        self.update_outline_status()
        want = bool(settings.get("debug")) and running() and (IS_WIN or IS_MAC)
        ov = getattr(self, "debug_overlay", None)
        if not want:
            if ov is not None:
                ov.close()
                self.debug_overlay = None
                with _debug_lock:
                    _debug_hits.clear()
            return
        try:
            if ov is None:
                ov = self.debug_overlay = DebugOverlay(self.root)
            ov.refresh()
        except tk.TclError:
            self.debug_overlay = None

    def pump(self):
        try:
            while True:
                self.handle(ev.get_nowait())
        except queue.Empty:
            pass
        self.debug_tick()
        if self.run_t0:
            self.stat_labels["run_time"].configure(text=fmt_time(time.time() - self.run_t0))
        if self.run_start:
            self.stat_labels["run_last"].configure(text=fmt_time(time.time() - self.run_start))
        elif self.run_last is not None:
            self.stat_labels["run_last"].configure(text=fmt_time(self.run_last))
        if self.mini is not None:      # the mini bar mirrors the window's numbers
            for key, _caption in self.MINI_ITEMS:
                self.mini_bar.set_value(key, self.stat_labels[key].cget("text"))
            shown = {n: (n, 0, pic) for n, pic in getattr(self, "loot_seed", {}).items()}
            shown.update({n: (n, v[0], v[1]) for n, v in loot_of(run_config).items() if v[2] == LOOT_MAIN})
            self.mini_bar.set_loot(list(shown.values()))
        self.root.after(100, self.pump)

    # ----- mini stats bar (instead of the window while the macro runs) -----
    MINI_ITEMS = (("runs", "Runs"), ("errors", "Errors"), ("run_last", "Last run"),
                  ("run_time", "Total time"))

    def show_mini(self):
        """Hide the window and show a small always-on-top stats bar in the top-right corner.
        It goes away (and the window comes back) when the macro stops."""
        if self.mini is not None or not settings.get("compact_ui", False):
            return
        m = self.mini = tk.Toplevel(self.root, bg=self.CARD)
        m.withdraw()                        # built + placed unseen, shown at the end
        m.overrideredirect(True)            # no title bar / taskbar button
        m.attributes("-topmost", True)
        name, kind = self.mini_config()     # which macro is running
        values = {key: self.stat_labels[key].cget("text") for key, _c in self.MINI_ITEMS}
        self.mini_bar = MiniHud(m, name, kind, values)
        self.mini_bar.pack()
        self.mini_bar.show(*getattr(self, "progress", (0, 0, 0.0, "Starting")))
        self.mini_bar.set_status(self.pill_key)
        self.place_mini()
        m.deiconify()
        self.root.withdraw()

    def mini_config(self):
        """(name, tag "ymir" / "rec" / "fisch") of the config that is running, or ("", None)."""
        key = settings.get("family", "")
        if not key or not family_valid(key):
            return "", None
        name = next((it[1] for it in family_items() if it[0] == key), "")
        if not name:
            name = os.path.splitext(rec_filename(key) if is_rec(key) else custom_filename(key))[0]
        return name, "rec" if is_rec(key) else "fisch" if custom_macro_is_fisch(key) else "ymir"

    def place_mini(self):
        """Keep the bar at the top of the screen, left / middle / right as picked in Settings > UI."""
        if self.mini is None:
            return
        m = self.mini
        m.update_idletasks()
        a = {"left": 0, "top": 0, "width": m.winfo_screenwidth()}
        free = a["width"] - m.winfo_reqwidth()           # room left over beside the bar
        pos = settings.get("mini_pos", DEFAULT_MINI_POS)
        x = a["left"] + (0 if pos == "Left" else free if pos == "Right" else free // 2)
        m.geometry(f"+{x}+{a['top']}")

    def hide_mini(self):
        """Remove the stats bar and bring the window back."""
        if self.mini is None:
            return
        self.mini.destroy()
        self.mini = None
        reveal_window(self.root)

    def on_update_result(self, manual, info, error):
        _update["busy"] = False
        if error:
            log(f"Error: update check failed - {error}")
            return
        if not info or parse_version(info["tag"]) <= parse_version(VERSION):
            log(f"You are on the latest version ({VERSION})")
            return
        log(f"Update available: {info['tag']} (you have {VERSION})")
        if running():
            log("Stop the macro first, then click Updates to install it")
            return
        if not getattr(sys, "frozen", False) or not info["url"]:
            # plain .py (or a release without an .exe): just open the release page
            if messagebox.askyesno("Update available",
                                   f"{info['tag']} is available (you have {VERSION}).\n\n"
                                   "Open the release page?", parent=self.root):
                webbrowser.open(info["page"])
            return
        if messagebox.askyesno("Update available",
                               f"{info['tag']} is available (you have {VERSION}).\n\n"
                               "Download it and restart the macro now?", parent=self.root):
            _update["busy"] = True
            install_update(info)

    def open_changelog(self):
        """Footer > Changelog: a window showing change.md."""
        win = getattr(self, "changelog_win", None)
        try:
            if win is not None and win.winfo_exists():
                win.lift()
                win.focus_force()
                return
        except tk.TclError:
            pass
        self.changelog_win = ChangelogWindow(self)

    def open_settings(self):
        if self.settings_win is not None:
            self.settings_win.deiconify()
            expand_if_collapsed(self.settings_win)       # rolled up to its bar: roll it back down
            self.settings_win.attributes("-topmost", True)
            self.settings_win.lift()
            self.settings_win.focus_force()
            return
        self.settings_win = SettingsWindow(self)

    def refresh_hotkeys(self):
        """Hotkeys were changed in Settings: update the tile badges and the hint."""
        self.btn_start.update_tile(key_text=START_KEY.upper())
        self.btn_pause.update_tile(key_text=PAUSE_KEY.upper())
        self.btn_record.update_tile(key_text=RECORD_KEY.upper())
        if not running():
            self.now_detail.configure(text=self.idle_hint())

    # ----- remembering the window size / position -----
    def restore_geometry(self, w, h, min_h):
        """Saved size + position, kept inside the screen. Returns (w, h, x, y)."""
        win = settings.get("window")
        if not win:
            return w, h, 20, 20
        r = self.root
        vx, vy = r.winfo_vrootx(), r.winfo_vrooty()
        vw = max(r.winfo_vrootwidth(), r.winfo_screenwidth())
        vh = max(r.winfo_vrootheight(), r.winfo_screenheight())
        w = min(max(win["w"], S(400)), vw)
        h = min(max(win["h"], min_h), vh)
        # keep a good part of the window (and its title bar) on a screen, e.g. after a
        # monitor was unplugged
        x = min(max(win["x"], vx - w + 120), vx + vw - 120)
        y = min(max(win["y"], vy), vy + vh - 80)
        return w, h, x, y

    def on_configure(self, event):
        if event.widget is not self.root:      # ignore the child widgets
            return
        if self.geo_job:
            self.root.after_cancel(self.geo_job)
        self.geo_job = self.root.after(800, self.save_window)   # once it stops moving

    def save_window(self):
        self.geo_job = None
        r = self.root
        try:
            if r.state() != "normal":          # minimized / maximized: keep the last good one
                return
            m = re.match(r"(\d+)x(\d+)([+-])(-?\d+)([+-])(-?\d+)$", r.geometry())
        except tk.TclError:
            return
        if not m:
            return
        w, h = int(m.group(1)), int(m.group(2))
        x = int(m.group(4)) * (1 if m.group(3) == "+" else -1)
        y = int(m.group(6)) * (1 if m.group(5) == "+" else -1)
        new = {"x": x, "y": y, "w": w, "h": h}
        if new != settings.get("window"):
            settings["window"] = new
            save_windows()

    def on_close(self):
        if self.geo_job:
            self.root.after_cancel(self.geo_job)
        self.save_window()
        if self.settings_win is not None:
            self.settings_win.close()
        request_stop()
        try:
            save_stats()            # write the latest state, then keep a backup of both json files
            save_backups()
        except Exception:  # noqa: BLE001
            pass
        try:
            keyboard.unhook_all()
        except Exception:
            pass
        self.root.destroy()


class KeyButton(tk.Label):
    """Clickable key badge: shows the current key, or 'Press a key...' while capturing."""
    NORMAL, HOVER, CAPTURE = "#1a1e29", "#212637", "#16254a"

    def __init__(self, parent, key, on_click):
        super().__init__(parent, width=14, font=(App.FONT, 9, "bold"), bd=0, pady=S(5),
                         cursor="hand2", highlightthickness=1)
        self.capturing = False
        self.show_key(key)
        self.bind("<Button-1>", lambda _e: on_click())
        self.bind("<Enter>", lambda _e: None if self.capturing else self.configure(bg=self.HOVER))
        self.bind("<Leave>", lambda _e: None if self.capturing else self.configure(bg=self.NORMAL))

    def show_key(self, key):
        self.capturing = False
        self.configure(text=key.upper(), fg=App.TEXT, bg=self.NORMAL,
                       highlightbackground=App.FIELD_EDGE, highlightcolor=App.FIELD_EDGE)

    def show_capturing(self):
        self.capturing = True
        self.configure(text="Press a key...", fg=App.ACCENT_TEXT, bg=self.CAPTURE,
                       highlightbackground=App.ACCENT_LINE, highlightcolor=App.ACCENT_LINE)


class IconButton(ScaledCanvas):
    """One square button of the IconButtonGroup, drawn with a smooth icon:
    kind 'plus' (new macro), 'folder' (open a .rec recording) or 'edit' (a pencil)."""
    W = 42

    def __init__(self, parent, kind, command, height=38):
        super().__init__(parent, width=self.W, height=height, bg=ModernDropdown.BG, bd=0,
                         cursor="hand2", highlightthickness=0)
        self.kind, self.command, self.hot = kind, command, False
        self.enabled = True
        self.bind("<Configure>", lambda _e: self.draw())
        self.bind("<Enter>", lambda _e: self.set_hot(True))
        self.bind("<Leave>", lambda _e: self.set_hot(False))
        self.bind("<Button-1>", lambda _e: self.command() if self.enabled else None)

    def set_enabled(self, on):
        if on != self.enabled:
            self.enabled = on
            self.configure(cursor="hand2" if on else "arrow")
            self.draw()

    def set_hot(self, on):
        self.hot = on
        self.draw()

    def draw(self):
        self.delete("all")
        hot = self.hot and self.enabled
        self.configure(bg=ModernDropdown.HOVER if hot else ModernDropdown.BG)
        scale = icon_scale(self)
        color = "#7fb0ff" if hot else ModernDropdown.ACCENT
        if not self.enabled:
            color = ModernDropdown.SUB
        photo = glyph_icon(self.kind, color, round(18 * scale))
        if photo is not None:
            self._photo = photo                                   # keep it alive
            self.create_image(self.winfo_width() // 2, self.winfo_height() // 2, image=photo)


class IconButtonGroup(tk.Frame):
    """The buttons beside the macro dropdown as ONE bordered section with thin dividers
    (instead of three separate boxes). Buttons can be hidden again (the Edit button only exists
    while one of your own macros is picked)."""

    def __init__(self, parent):
        super().__init__(parent, bg=ModernDropdown.EDGE, highlightthickness=1,
                         highlightbackground=ModernDropdown.EDGE, highlightcolor=ModernDropdown.EDGE)
        self.segments = []              # [(button, divider, visible)]
        self.bind("<Enter>", lambda _e: self._edge(True))
        self.bind("<Leave>", lambda _e: self._edge(False))

    def _edge(self, on):
        colour = ModernDropdown.ACCENT if on else ModernDropdown.EDGE
        self.configure(highlightbackground=colour, highlightcolor=colour)

    def add(self, kind, command, visible=True):
        btn = IconButton(self, kind, command)
        div = tk.Frame(self, bg=ModernDropdown.EDGE, width=S(1))
        for w in (btn,):
            w.bind("<Enter>", lambda _e: self._edge(True), add="+")
            w.bind("<Leave>", lambda _e: self._edge(False), add="+")
        self.segments.append([btn, div, visible])
        self._layout()
        return btn

    def set_visible(self, btn, visible):
        for seg in self.segments:
            if seg[0] is btn and seg[2] != visible:
                seg[2] = visible
                self._layout()
                return

    def _layout(self):
        for btn, div, _v in self.segments:
            btn.pack_forget()
            div.pack_forget()
        first = True
        for btn, div, vis in self.segments:
            if not vis:
                continue
            if not first:
                div.pack(side="left", fill="y")
            btn.pack(side="left", fill="both")
            first = False


class ActionBar(tk.Frame):
    """One bordered row of equal-width buttons, each an icon with its name under it."""

    def __init__(self, parent):
        super().__init__(parent, bg=ModernDropdown.EDGE, padx=S(1), pady=S(1))
        self.count = 0

    def add(self, kind, text, command):
        col, self.count = self.count, self.count + 1
        cell = ActionCell(self, kind, text, command)
        self.columnconfigure(col, weight=1, uniform="actions")
        cell.grid(row=0, column=col, sticky="nsew", padx=(1 if col else 0, 0))   # thin divider
        return cell


class ActionCell(tk.Frame):
    def __init__(self, parent, kind, text, command):
        super().__init__(parent, bg=ModernDropdown.BG, cursor="hand2")
        self.kind, self.command, self.enabled, self.hot = kind, command, True, False
        self.icon = tk.Label(self, bd=0)
        self.icon.pack(pady=(S(9), S(3)))
        self.text = tk.Label(self, text=text, font=(App.FONT, 8), bd=0)
        self.text.pack(pady=(0, S(8)))
        for w in (self, self.icon, self.text):
            w.bind("<Button-1>", lambda _e: self.command() if self.enabled else None)
            w.bind("<Enter>", lambda _e: self.set_hot(True))
            w.bind("<Leave>", lambda _e: self.set_hot(False))
        self.draw()

    def set_enabled(self, on):
        self.enabled = on
        self.configure(cursor="hand2" if on else "arrow")
        self.draw()

    def set_hot(self, on):
        self.hot = on
        self.draw()

    def draw(self):
        bg = ModernDropdown.HOVER if self.hot and self.enabled else ModernDropdown.BG
        color = ModernDropdown.ACCENT if self.enabled else ModernDropdown.SUB
        px = round(18 * icon_scale(self))
        photo = book_icon(color, px) if self.kind == "book" else glyph_icon(self.kind, color, px)
        self.configure(bg=bg)
        self.icon.configure(bg=bg, image=photo or "")
        self.icon.photo = photo
        self.text.configure(bg=bg, fg=ModernDropdown.TEXT if self.enabled else ModernDropdown.SUB)


class ModernDropdown(tk.Frame):
    """Flat dark dropdown. Every entry shows a round letter badge, its name and an
    optional tag (WIP / Beta). items = [(key, label, (letter, badge_bg, letter_fg), tag), ...]
    where tag is None, "WIP" or "Beta"."""
    BG, HOVER, EDGE = "#1a1e29", "#232a3d", "#2a3042"
    TEXT, SUB, ACCENT = "#e6e9f2", "#7a8398", "#3b82f6"
    WIP_BG, WIP_FG = "#2e2410", "#fbbf24"
    BETA_BG, BETA_FG = "#10223d", "#60a5fa"
    # solid tags, the same colours as the cards of the Record window: name -> (fill, text, label)
    KIND_TAGS = {"ymir": ("#a855f7", "#ffffff", ".ymir"),
                 "rec": ("#ef4444", "#ffffff", ".rec"),
                 "fisch": ("#0ea5e9", "#021824", "FISCH")}

    EMPTY_ITEM = ("", "No macros yet - press +", ("+", "#2a3042", "#9aa3b8"), None)

    def __init__(self, parent, items, value, on_change, provider=None):
        super().__init__(parent, bg=self.BG, cursor="hand2", highlightthickness=1,
                         highlightbackground=self.EDGE, highlightcolor=self.EDGE)
        items = list(items) or [self.EMPTY_ITEM]       # an empty list still shows something
        self.items = {it[0]: it for it in items}
        self.order = [it[0] for it in items]
        self.value = value if value in self.items else self.order[0]
        self.on_change = on_change
        self.provider = provider    # optional: called each time the list opens (new / deleted entries)
        self.popup = None
        self.row = None
        self.render_trigger()
        self.bind("<Configure>", lambda _e: self.fit_author())
        self.bind("<Destroy>", lambda e: self.close_popup() if e.widget is self else None)

    # ----- pieces -----
    def make_badge(self, parent, spec, bg):
        letter, color, fg = spec
        c = ScaledCanvas(parent, width=22, height=22, bg=bg, highlightthickness=0, bd=0)
        c.create_oval(1, 1, 21, 21, fill=color, outline="")
        c.create_text(11, 11, text=letter, fill=fg, font=(App.FONT, 9, "bold"))
        return c

    def make_row(self, parent, key, bg, trailing):
        """One entry laid out as: [.ymir / .rec tag]  name  [Once / WIP / Beta]  ....  trailing symbol."""
        _key, label, _badge, tag_text = self.items[key][:4]
        author = self.items[key][4] if len(self.items[key]) > 4 else ""
        row = tk.Frame(parent, bg=bg, cursor="hand2")
        parts = []
        sym = tk.Label(row, text=trailing, font=(App.FONT, 9), bg=bg,
                       fg=self.ACCENT if trailing == "\u2713" else self.SUB)
        sym.pack(side="right", padx=(0, S(14)))
        parts.append(sym)
        row.by_label = None
        tags = (tag_text,) if isinstance(tag_text, str) else tuple(tag_text or ())
        kind_tags = [t for t in tags if t in self.KIND_TAGS]
        status_tags = [t for t in tags if t not in self.KIND_TAGS]
        for one in kind_tags:                                   # the file type comes first ...
            parts.append(self.make_tag(row, one, bg, padx=(S(12), 0)))
        name = tk.Label(row, text=label, font=(App.FONT, 10), fg=self.TEXT, bg=bg)
        name.pack(side="left", padx=(10 if kind_tags else 14, 0), pady=S(11))
        parts.append(name)                                      # ... then the name
        if author:                                              # ... who made it
            if len(author) > 18:
                author = author[:17].rstrip() + "\u2026"
            by = tk.Label(row, text=author if is_builtin(key) else f"by {author}", font=(App.FONT, 8), fg=self.SUB, bg=bg)
            by.pack(side="left", padx=(S(8), 0))
            parts.append(by)
            row.by_label, row.name_label = by, name
        for one in status_tags:
            parts.append(self.make_tag(row, one, bg))
        return row, parts

    def make_tag(self, parent, text, bg, padx=(8, 0)):
        """One small tag after the name: '.ymir' (purple) / '.rec' (red), or WIP / Beta / Once."""
        if text in self.KIND_TAGS:
            fill, fg, label = self.KIND_TAGS[text]
            scale = icon_scale(parent)
            photo = tag_image(text, round(22 * scale))            # tag_rec.png / tag_ymir.png
            if photo is not None:
                tag = tk.Label(parent, image=photo, bg=bg, bd=0)
                tag.photo = photo
                tag.pack(side="left", padx=padx)
                return tag                                        # not keep_bg: follows the row's hover
            tag = tk.Label(parent, text=label, font=(App.FONT, 8, "bold"), fg=fg, bg=fill, padx=S(7), pady=S(1))
        else:
            beta = text == "Beta"
            tag = tk.Label(parent, text=text, font=(App.FONT, 7, "bold"),
                           fg=self.BETA_FG if beta else self.WIP_FG,
                           bg=self.BETA_BG if beta else self.WIP_BG, padx=S(6), pady=S(1))
        tag.keep_bg = True
        tag.pack(side="left", padx=padx)
        return tag

    @staticmethod
    def paint(row, bg):
        row.configure(bg=bg)
        for w in row.winfo_children():
            if not getattr(w, "keep_bg", False):
                w.configure(bg=bg)

    # ----- closed state -----
    def render_trigger(self):
        if self.row is not None:
            self.row.destroy()
        self.row, parts = self.make_row(self, self.value, self.BG, "\u25be")
        self.row.pack(fill="x")
        self._full_width = None                 # width the row needs with the author shown
        self.after_idle(self.fit_author)
        for w in [self, self.row] + parts:
            w.bind("<Button-1>", lambda _e: self.toggle())
            w.bind("<Enter>", lambda _e: self.hover(True))
            w.bind("<Leave>", lambda _e: self.hover(False))

    def fit_author(self):
        """Show "by ..." only while the closed dropdown is wide enough for the whole row."""
        try:
            by = self.row.by_label
            if by is None or self.winfo_width() <= 1:
                return
            if self._full_width is None:
                self.update_idletasks()
                self._full_width = self.row.winfo_reqwidth()
            fits = self._full_width <= self.winfo_width() - 2      # 2 = the border
            shown = bool(by.winfo_manager())
            if fits and not shown:
                by.pack(side="left", padx=(S(8), 0), after=self.row.name_label)
            elif shown and not fits:
                by.pack_forget()
        except tk.TclError:
            pass

    def hover(self, on):
        edge = self.ACCENT if (on or self.popup) else self.EDGE
        self.configure(highlightbackground=edge, highlightcolor=edge)

    def set_items(self, items, value=None, notify=False):
        """Swap the entries. value=None keeps the pick (falls back to the first entry if it is gone)."""
        old = self.items
        items = list(items) or [self.EMPTY_ITEM]
        self.items = {it[0]: it for it in items}
        self.order = [it[0] for it in items]
        want = self.value if value is None else value
        new = want if want in self.items else self.order[0]
        changed = new != self.value
        self.value = new
        if changed or value is not None or old.get(new) != self.items.get(new):
            self.render_trigger()
        if changed and notify:
            self.on_change(new)

    # ----- open state -----
    def toggle(self):
        if self.popup is not None:
            self.close_popup()
            return
        if self.provider is not None:
            self.set_items(self.provider(), notify=True)
        self.update_idletasks()
        x = self.winfo_rootx()
        y = self.winfo_rooty() + self.winfo_height() + 4
        pop = tk.Toplevel(self)
        pop.withdraw()                         # hidden until it is sized + placed (no flicker)
        pop.overrideredirect(True)
        pop.attributes("-topmost", True)      # stays above the always-on-top settings window
        pop.attributes("-alpha", 0.0)
        pop.configure(bg=self.EDGE)
        inner = tk.Frame(pop, bg=self.BG)
        inner.pack(fill="both", expand=True, padx=S(1), pady=S(1))
        rows = []
        small = self.row.by_label is not None and not self.row.by_label.winfo_manager()
        for key in self.order:
            selected = key == self.value
            row, parts = self.make_row(inner, key, self.BG, "\u2713" if selected else "")
            row.pack(fill="x")
            rows.append(row)
            for w in [row] + parts:
                w.bind("<Button-1>", lambda _e, k=key: self.pick(k))
                w.bind("<Enter>", lambda _e, r=row: self.paint(r, self.HOVER))
                w.bind("<Leave>", lambda _e, r=row: self.paint(r, self.BG))
        pop.update_idletasks()
        for row in rows:                       # the list is as wide as the dropdown: same rule
            if row.by_label is not None and (small or row.winfo_reqwidth() > self.winfo_width() - 2):
                row.by_label.pack_forget()
        pop.geometry(f"{self.winfo_width()}x{pop.winfo_reqheight()}+{x}+{y}")
        pop.bind("<Escape>", lambda _e: self.close_popup())
        pop.bind("<FocusOut>", lambda _e: self.after(60, self.check_focus))
        self.popup = pop
        self.hover(True)
        pop.deiconify()
        pop.update_idletasks()
        pop.attributes("-alpha", 1.0)
        pop.lift()
        pop.focus_force()

    def check_focus(self):
        """Close when the user clicks anywhere outside the list."""
        pop = self.popup
        if pop is None:
            return
        try:
            f = pop.focus_get()
        except KeyError:
            f = None
        if f is None or not str(f).startswith(str(pop)):
            self.close_popup()

    def close_popup(self):
        pop, self.popup = self.popup, None
        if pop is not None:
            try:
                pop.destroy()
            except tk.TclError:
                pass
        try:
            self.hover(False)
        except tk.TclError:
            pass

    def pick(self, key):
        self.close_popup()
        if key != self.value:
            self.value = key
            self.render_trigger()
            self.on_change(key)


class ThemeCard(ScaledCanvas):
    """Clickable preview of one theme: a tiny mock of the window in that theme's look."""
    W, H = 170, 96

    def __init__(self, parent, name, selected, on_click, parent_bg):
        super().__init__(parent, width=self.W, height=self.H, bg=parent_bg,
                         highlightthickness=0, bd=0, cursor="hand2")
        self.name, self.selected, self.on_click = name, selected, on_click
        self.P = build_palette(name)
        self.hover = False
        self.bind("<Enter>", lambda _e: self.set_hover(True))
        self.bind("<Leave>", lambda _e: self.set_hover(False))
        self.bind("<Button-1>", lambda _e: self.on_click(self.name))
        self.draw()

    def set_hover(self, on):
        self.hover = on
        self.draw()

    def draw(self):
        P, W, H = self.P, self.W, self.H
        self.delete("all")
        if self.selected:
            line, lw = P["ACCENT"], 2
        elif self.hover:
            line, lw = P["FIELD_EDGE_HOVER"], 2
        else:
            line, lw = P["FIELD_EDGE"], 1
        rounded_rect(self, 1, 1, W - 1, H - 1, min(P["R_TILE"] + 2, 14),
                     fill=P["BG"], outline=line, width=lw)
        cr = min(P["R_TILE"] // 2, 6)
        # mini card: title bars + a status pill
        rounded_rect(self, 10, 10, W - 10, 40, cr, fill=P["CARD"],
                     outline=P["BORDER"] if P["CARD_BW"] else "")
        rounded_rect(self, 18, 18, 66, 24, 2, fill=P["TEXT"], outline="")
        rounded_rect(self, 18, 28, 48, 32, 2, fill=P["SUB"], outline="")
        pill_r = 7 if P["R_PILL"] is None else min(P["R_PILL"], 7)
        rounded_rect(self, W - 54, 18, W - 18, 32, pill_r, fill=P["ACCENT_BG"], outline="")
        self.create_oval(W - 48, 22, W - 42, 28, fill=P["ACCENT"], outline="")
        # three mini tiles, the first one "active"
        tw = (W - 20 - 12) / 3
        for i in range(3):
            x1 = 10 + i * (tw + 6)
            if i == 0:
                rounded_rect(self, x1, 48, x1 + tw, 64, cr, fill=P["ACCENT_BG"],
                             outline=P["ACCENT_LINE"], width=1)
            else:
                rounded_rect(self, x1, 48, x1 + tw, 64, cr, fill=P["FIELD"],
                             outline=P["FIELD_EDGE"], width=1)
        # name (in the theme's own font) + a tick when selected
        self.create_text(12, H - 16, text=self.name, fill=P["TEXT"], anchor="w",
                         font=(P["FONT"], 9, "bold"))
        if self.selected:
            self.create_oval(W - 25, H - 23, W - 11, H - 9, fill=P["ACCENT"], outline="")
            self.create_text(W - 18, H - 16, text="\u2713", fill="#ffffff",
                             font=("Segoe UI", 8, "bold"))
        else:
            self.create_oval(W - 20, H - 20, W - 12, H - 12, fill=P["ACCENT"], outline="")


class SettingsWindow(tk.Toplevel):
    """Settings: Keybinds / Macros / Discord / UI. Every change is saved right away
    (into the same json as the stats)."""
    TABS = (("family", "Macros"), ("keys", "Keybinds"), ("discord", "Discord"), ("themes", "UI"),
            ("credits", "Credits"))
    UID_HELP = ("Discord > Settings > Advanced > Developer Mode on, then right-click "
                "your name > Copy User ID.")

    def __init__(self, app):
        super().__init__(app.root)
        prepare_window(self)    # build everything hidden, then show it once - no flicker
        self.app = app
        self.capturing = None       # bind id waiting for a key press
        self.capture_hook = None
        self.save_job = None
        self.say_job = None
        self.key_buttons = {}
        self.pages = {}
        self.tab_widgets = {}

        self.title("ymir - settings")
        try:
            self.iconbitmap(asset_path(ICON_FILE))
        except (tk.TclError, OSError):
            pass
        self.resizable(True, True)
        self.minsize(S(420), S(380))
        self.wrap_w = S(353)                   # wraplength of the notes / hints (follows the width)
        self.transient(app.root)             # owned by the main window = always drawn above it
        self.attributes("-topmost", True)    # settings always stays above everything
        self.protocol("WM_DELETE_WINDOW", self.close)

        self.build_ui("family")
        self.update_idletasks()
        x, y = app.root.winfo_x() + 40, app.root.winfo_y() + 40
        h = min(self.winfo_reqheight(), max(S(380), self.winfo_screenheight() - S(120)))
        self.geometry(f"{S(460)}x{h}+{x}+{max(0, min(y, self.winfo_screenheight() - h - 60))}")
        remember_window(self, "settings")       # the pages scroll, so the height is kept too
        style_title_bar(self, App.BG)
        reveal_window(self)
        self.lift()
        self.attributes("-topmost", True)
        self.focus_force()

    def build_ui(self, tab):
        """(Re)build every widget - on open, and again when the theme changes."""
        self.cancel_capture()
        for child in self.winfo_children():
            if isinstance(child, (AssetOverrideWindow, GuideWindow)):
                continue
            child.destroy()
        self.key_buttons, self.pages, self.tab_widgets = {}, {}, {}
        self.configure(bg=App.BG)
        self.build_tab_bar()
        # footer first, so it always stays visible when the window is made small
        foot = tk.Frame(self, bg=App.BG)
        foot.pack(side="bottom", fill="x", padx=S(22), pady=(S(4), S(14)))
        # the pages sit in a scrollable area: the window can be resized, a scrollbar shows when
        # the content no longer fits
        body = tk.Frame(self, bg=App.BG)
        body.pack(side="top", fill="both", expand=True, padx=(S(18), S(4)))
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(body, bg=App.BG, highlightthickness=0, bd=0)
        self.vscroll = ttk.Scrollbar(body, orient="vertical", command=self.canvas.yview)
        # the scrollbar's column keeps its width even while the bar is hidden: the pages then
        # keep the same width on every tab, so switching tabs never re-wraps / jumps the text
        body.columnconfigure(1, minsize=max(12, self.vscroll.winfo_reqwidth()))
        self.canvas.configure(yscrollcommand=self.vscroll.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.vscroll.grid(row=0, column=1, sticky="ns")
        inner = tk.Frame(self.canvas, bg=App.BG)
        self.inner_id = self.canvas.create_window((0, 0), window=inner, anchor="nw")
        inner.columnconfigure(0, weight=1)
        inner.rowconfigure(0, weight=1)
        inner.bind("<Configure>", lambda _e: self.on_size())
        self.canvas.bind("<Configure>", lambda e: self.on_size(e.width))
        self.bind("<MouseWheel>", self.on_wheel)
        for key, _text in self.TABS:    # all pages sit on top of each other, one is raised
            page = tk.Frame(inner, bg=App.BG)
            page.grid(row=0, column=0, sticky="nsew")
            self.pages[key] = page
        self.build_keys(self.pages["keys"])
        self.build_discord(self.pages["discord"])
        self.build_family(self.pages["family"])
        self.build_themes(self.pages["themes"])
        self.build_credits(self.pages["credits"])
        self.update_idletasks()
        # opens tall enough to show the whole Macros tab (capped to the screen in __init__);
        # a taller page on another tab is reached by scrolling
        try:
            shown = self.pages["family"].winfo_reqheight()
        except (KeyError, tk.TclError):
            shown = inner.winfo_reqheight()
        self.canvas.configure(height=shown)

        # footer: the status line on the left, Changelog + GitHub on the right
        self.status = tk.Label(foot, text="", font=(App.FONT, 9), fg=App.SUB, bg=App.BG,
                               anchor="w", wraplength=S(170), justify="left")
        self.status.pack(side="left", fill="x", expand=True)
        links = tk.Frame(foot, bg=App.BG)
        links.pack(side="right")
        px = max(14, round(16 * icon_scale(self)))
        pat = tk.Label(links, text="\u2665 Patreon", font=(App.FONT, 9, "bold"), fg="#ff7a66",
                       bg=App.BG, cursor="hand2")
        pat.pack(side="left", padx=(0, S(16)))
        pat.bind("<Button-1>", lambda _e: webbrowser.open(PATREON_URL))
        pat.bind("<Enter>", lambda _e: pat.configure(fg="#ffb3a6"))
        pat.bind("<Leave>", lambda _e: pat.configure(fg="#ff7a66"))
        self.dc_dim = tinted_icon(App.SUB, px, DISCORD_MASK_B64)
        self.dc_hi = tinted_icon(App.TEXT, px, DISCORD_MASK_B64)
        if self.dc_dim is not None and self.dc_hi is not None:
            dc = tk.Label(links, image=self.dc_dim, bg=App.BG, bd=0, cursor="hand2")
            dc.bind("<Enter>", lambda _e: dc.configure(image=self.dc_hi))
            dc.bind("<Leave>", lambda _e: dc.configure(image=self.dc_dim))
        else:
            dc = tk.Label(links, text="Discord", font=(App.FONT, 9), fg=App.SUB,
                          bg=App.BG, cursor="hand2")
            dc.bind("<Enter>", lambda _e: dc.configure(fg=App.TEXT))
            dc.bind("<Leave>", lambda _e: dc.configure(fg=App.SUB))
        dc.pack(side="left", padx=(0, S(16)))
        dc.bind("<Button-1>", lambda _e: webbrowser.open(DISCORD_URL))
        chg = tk.Label(links, text="\u2630  Changelog", font=(App.FONT, 9), fg=App.SUB,
                       bg=App.BG, cursor="hand2")
        chg.pack(side="left")
        chg.bind("<Button-1>", lambda _e: self.app.open_changelog())
        chg.bind("<Enter>", lambda _e: chg.configure(fg=App.TEXT))
        chg.bind("<Leave>", lambda _e: chg.configure(fg=App.SUB))
        # GitHub icon (opens the author's page); dim normally, bright on hover
        self.gh_dim, self.gh_hi = tinted_icon(App.SUB, px), tinted_icon(App.TEXT, px)
        if self.gh_dim is not None and self.gh_hi is not None:
            gh = tk.Label(links, image=self.gh_dim, bg=App.BG, bd=0, cursor="hand2")
            gh.bind("<Enter>", lambda _e: gh.configure(image=self.gh_hi))
            gh.bind("<Leave>", lambda _e: gh.configure(image=self.gh_dim))
        else:
            gh = tk.Label(links, text="GitHub", font=(App.FONT, 9), fg=App.SUB, bg=App.BG,
                          cursor="hand2")
            gh.bind("<Enter>", lambda _e: gh.configure(fg=App.TEXT))
            gh.bind("<Leave>", lambda _e: gh.configure(fg=App.SUB))
        gh.pack(side="left", padx=(S(16), 0))
        gh.bind("<Button-1>", lambda _e: webbrowser.open(GITHUB_URL))
        self.show_tab(tab)

    def on_size(self, width=None):
        """Keep the pages as wide as the window, wrap the notes to it, show the scrollbar only if needed."""
        try:
            inner = self.canvas.nametowidget(self.canvas.itemcget(self.inner_id, "window"))
            if width is not None:
                self.canvas.itemconfigure(self.inner_id, width=width)
                wrap = max(S(200), width - S(34))
                if wrap != self.wrap_w:
                    self.wrap_w = wrap
                    self.rewrap(inner)
            page = self.pages.get(getattr(self, "cur_tab", None))
            need = page.winfo_reqheight() if page is not None else inner.winfo_reqheight()
            self.canvas.configure(scrollregion=(0, 0, 1, need))
            if need > self.canvas.winfo_height() > 1:
                self.vscroll.grid()
            else:
                self.vscroll.grid_remove()
                self.canvas.yview_moveto(0)
        except tk.TclError:
            pass

    def rewrap(self, widget):
        for w in widget.winfo_children():
            if isinstance(w, tk.Label) and int(w.cget("wraplength") or 0) > 0:
                w.configure(wraplength=self.wrap_w)
            self.rewrap(w)

    def on_wheel(self, e):
        if self.vscroll.winfo_ismapped():
            self.canvas.yview_scroll(-1 if e.delta > 0 else 1, "units")

    def retheme(self, tab):
        """The theme changed: rebuild this window in the new look (same place, same size)."""
        self.commit()
        old_w, old_h = self.winfo_width(), self.winfo_height()
        try:
            self.attributes("-alpha", 0.0)      # rebuilt unseen
        except tk.TclError:
            pass
        self.build_ui(tab)
        self.update_idletasks()
        # keep the size it had; it only grows if the new look really needs more room
        self.geometry(f"{max(old_w, self.winfo_reqwidth())}x{max(old_h, self.winfo_reqheight())}")
        style_title_bar(self, App.BG)   # (this also lets Tk paint everything once, still unseen)
        try:
            self.attributes("-alpha", 1.0)
        except tk.TclError:
            pass
        self.app.keep_settings_on_top()

    # ----- look -----
    def setup_styles(self):
        pass    # nothing to style: the dropdown and theme cards are custom widgets

    def card(self, parent, title, note=None, hot=False):
        """hot=True: a brighter, bigger title and note (for a card that must not be overlooked)."""
        outer = tk.Frame(parent, bg=App.CARD, highlightbackground=App.BORDER,
                         highlightthickness=App.CARD_BW)
        outer.pack(fill="x", pady=S(6))
        inner = tk.Frame(outer, bg=App.CARD)
        inner.pack(fill="x", padx=S(16), pady=S(14))
        tk.Label(inner, text=title, font=(App.FONT, 12 if hot else 11, "bold"),
                 fg=App.TEXT, bg=App.CARD,
                 anchor="w").pack(fill="x")
        if note:
            tk.Label(inner, text=note, font=(App.FONT, 9), fg=App.TEXT if hot else App.SUB,
                     bg=App.CARD,
                     anchor="w", justify="left",
                     wraplength=self.wrap_w).pack(fill="x", pady=(S(2), 0))
        tk.Frame(inner, height=S(8), bg=App.CARD).pack()
        return inner

    def check(self, parent, text, var, command):
        return switch_row(parent, text, var, command, App.CARD, App.TEXT)

    def entry(self, parent, var, show=None):
        e = tk.Entry(parent, textvariable=var, show=show, font=(App.FONT, 10),
                     bg=App.LOGBG, fg=App.TEXT, insertbackground=App.TEXT, relief="flat",
                     disabledbackground=App.DIS_FILL, disabledforeground=App.DIS_TEXT,
                     highlightthickness=1, highlightbackground=App.BORDER,
                     highlightcolor=App.ACCENT)
        e.pack(fill="x", ipady=S(5))
        return e

    def flat_button(self, parent, text, command):
        b = tk.Label(parent, text=text, font=(App.FONT, 9, "bold"), fg=App.ACCENT_TEXT,
                     bg=App.ACCENT_BG, padx=S(14), pady=S(6), cursor="hand2",
                     highlightthickness=1, highlightbackground=App.ACCENT_BG,
                     highlightcolor=App.ACCENT_BG)
        b.bind("<ButtonPress-1>", lambda _e: b.configure(bg=App.ACCENT_LINE))
        b.bind("<ButtonRelease-1>", lambda _e: b.configure(bg=App.ACCENT_BG_HOVER))
        b.bind("<Button-1>", lambda _e: command())
        b.bind("<Enter>", lambda _e: b.configure(bg=App.ACCENT_BG_HOVER,
                                                 highlightbackground=App.ACCENT_LINE))
        b.bind("<Leave>", lambda _e: b.configure(bg=App.ACCENT_BG,
                                                 highlightbackground=App.ACCENT_BG))
        return b

    def hint(self, parent, text="", color=None):
        lbl = tk.Label(parent, text=text, font=(App.FONT, 8), fg=color or App.SUB,
                       bg=App.CARD, anchor="w", justify="left", wraplength=self.wrap_w)
        lbl.pack(fill="x", pady=(S(4), 0))
        return lbl

    # ----- tabs -----
    def build_tab_bar(self):
        bar = tk.Frame(self, bg=App.BG)
        bar.pack(fill="x", padx=S(22), pady=(S(16), S(10)))
        for i, (key, text) in enumerate(self.TABS):
            bar.columnconfigure(i, weight=1, uniform="tabs")    # equal widths, fill the window
            cell = tk.Frame(bar, bg=App.BG, cursor="hand2")
            cell.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 6, 0))
            lbl = tk.Label(cell, text=text, font=(App.FONT, 11, "bold"), fg=App.SUB,
                           bg=App.BG, cursor="hand2")
            lbl.pack(fill="x")
            line = tk.Frame(cell, height=S(3), bg=App.BG)
            line.pack(fill="x", pady=(S(5), 0))
            for w in (cell, lbl):
                w.bind("<Button-1>", lambda _e, k=key: self.show_tab(k))
            self.tab_widgets[key] = (lbl, line)

    def show_tab(self, key):
        self.cancel_capture()
        prev = getattr(self, "cur_tab", None)
        job = getattr(self, "tab_job", None)
        if job:                              # a switch still animating: finish it at once
            try:
                self.after_cancel(job)
                self.canvas.coords(self.inner_id, 0, 0)
            except tk.TclError:
                pass
            self.tab_job = None
        animate = animations_on() and prev in self.pages and prev != key
        if not animate:
            for k, (lbl, line) in self.tab_widgets.items():
                on = k == key
                lbl.configure(fg=App.TEXT if on else App.SUB)
                line.configure(bg=App.ACCENT if on else App.BG)
        self.pages[key].tkraise()
        self.cur_tab = key
        self.canvas.yview_moveto(0)          # every page starts at its top
        self.on_size()                       # scroll extent / scrollbar follow this page
        self.say("")
        if animate:
            self.animate_tab(prev, key)

    def animate_tab(self, old, new, steps=9, delay=14, dx=18):
        delay = round(delay * ANIM_SPEEDS[settings["anim_speed"]])
        """Tab switch: the new page slides in a few pixels while the tab names / underlines
        fade between their two colours."""
        def paint(k):
            for name, (lbl, line) in self.tab_widgets.items():
                if name == new:
                    lbl.configure(fg=mix_color(App.SUB, App.TEXT, k))
                    line.configure(bg=mix_color(App.BG, App.ACCENT, k))
                elif name == old:
                    lbl.configure(fg=mix_color(App.TEXT, App.SUB, k))
                    line.configure(bg=mix_color(App.ACCENT, App.BG, k))
                else:
                    lbl.configure(fg=App.SUB)
                    line.configure(bg=App.BG)
            self.canvas.coords(self.inner_id, round(dx * (1 - k)), 0)

        def step(i=1):
            try:
                paint(_ease_out(min(1.0, i / steps)))
            except (tk.TclError, ValueError):
                self.tab_job = None
                return
            self.tab_job = self.after(delay, step, i + 1) if i < steps else None
        try:
            paint(0)
        except (tk.TclError, ValueError):
            return
        step()

    # ----- keybinds tab -----
    def build_keys(self, page):
        c = self.card(page, "HOTKEYS", "Work even while another program is focused.")
        for bind_id, (label, _default) in HOTKEY_BINDS.items():
            self.key_row(c, bind_id, label)
        reset = tk.Label(c, text="Reset all keybinds to default", font=(App.FONT, 9),
                         fg=App.SUB, bg=App.CARD, cursor="hand2")
        reset.pack(anchor="e", pady=(S(8), 0))
        reset.bind("<Button-1>", lambda _e: self.reset_keybinds())
        reset.bind("<Enter>", lambda _e: reset.configure(fg=App.TEXT))
        reset.bind("<Leave>", lambda _e: reset.configure(fg=App.SUB))
        self.build_monitor_card(page)

    def build_monitor_card(self, page):
        """More than one screen: pick the monitor the macro looks at and clicks on."""
        mons = list_monitors()
        c = self.card(page, "MONITOR",
                      "Using more than one screen? Pick the monitor the macro should use - it "
                      "only looks at and clicks on that one.")
        if not mons:
            self.hint(c, "Could not read your monitors.", "#f87171")
            return
        items = []
        for i, m in enumerate(mons, 1):
            label = f"Monitor {i}  \u00b7  {m['width']}\u00d7{m['height']}"
            if m["left"] == 0 and m["top"] == 0:
                label += "  \u00b7  main"
            items.append((i, label, (str(i), "#10223d", "#60a5fa"), None))
        cur = settings["monitor"] if settings["monitor"] <= len(mons) else 1
        self.monitor_dd = ModernDropdown(c, items, cur, self.on_monitor_pick)
        self.monitor_dd.pack(fill="x")
        self.hint(c, "Change it before pressing Start. Coordinates you typed in a macro "
                     "(click / move) refer to that monitor.")

    def on_monitor_pick(self, key):
        if running():
            self.say("Stop the macro before changing the monitor.", error=True)
            self.monitor_dd.value = min(settings["monitor"], len(self.monitor_dd.order))
            self.monitor_dd.render_trigger()
            return
        settings["monitor"] = int(key)
        apply_settings()
        save_stats()
        self.say(f"Monitor {key} selected", good=True)

    def key_row(self, parent, bind_id, label):
        row = tk.Frame(parent, bg=App.CARD)
        row.pack(fill="x", pady=S(4))
        tk.Label(row, text=label, font=(App.FONT, 10), fg=App.TEXT,
                 bg=App.CARD).pack(side="left")
        btn = KeyButton(row, settings["keybinds"][bind_id],
                        lambda b=bind_id: self.start_capture(b))
        btn.pack(side="right")
        self.key_buttons[bind_id] = btn

    def refresh_key_buttons(self):
        for bind_id, btn in self.key_buttons.items():
            btn.show_key(settings["keybinds"][bind_id])

    def start_capture(self, bind_id):
        if running():
            self.say("Stop the macro before changing keybinds.", error=True)
            return
        self.cancel_capture()
        self.capturing = bind_id
        self.key_buttons[bind_id].show_capturing()
        unregister_hotkeys()    # so pressing e.g. F8 here doesn't start the macro
        self.capture_hook = keyboard.on_press(
            lambda e: ev.put(("captured", e.name, bool(getattr(e, "is_keypad", False)))))
        self.say(f"Press the new key for {BIND_LABELS[bind_id]} (Esc to cancel)")

    def cancel_capture(self):
        if self.capturing is None:
            return
        if self.capture_hook is not None:
            try:
                keyboard.unhook(self.capture_hook)
            except (KeyError, ValueError):
                pass
            self.capture_hook = None
        self.capturing = None
        self.refresh_key_buttons()
        register_hotkeys()

    def on_captured(self, name, keypad):
        """A key was pressed while a button was waiting for one."""
        bind_id = self.capturing
        if bind_id is None:
            return
        self.cancel_capture()
        name = name.lower()
        if name == "esc":
            self.say("Cancelled")
            return
        key = name
        for other, value in settings["keybinds"].items():
            if other != bind_id and value == key:
                self.say(f"{key.upper()} is already used by {BIND_LABELS[other]}.", error=True)
                return
        settings["keybinds"][bind_id] = key
        self.keybinds_changed()
        self.say(f"{BIND_LABELS[bind_id]} = {key.upper()}", good=True)

    def reset_keybinds(self):
        if running():
            self.say("Stop the macro before changing keybinds.", error=True)
            return
        self.cancel_capture()
        settings["keybinds"] = dict(DEFAULT_KEYBINDS)
        self.keybinds_changed()
        self.say("Keybinds reset to default", good=True)

    def keybinds_changed(self):
        apply_settings()
        register_hotkeys()
        save_stats()
        self.refresh_key_buttons()
        self.app.refresh_hotkeys()

    # ----- discord tab -----
    def build_discord(self, page):
        wh = settings["webhook"]
        self.v_url = tk.StringVar(value=wh["url"])
        self.v_enabled = tk.BooleanVar(value=wh["enabled"])
        self.v_mention = tk.BooleanVar(value=wh["mention"])
        self.v_uid = tk.StringVar(value=wh["user_id"])
        self.v_hourly = tk.BooleanVar(value=wh["hourly_graph"])
        self.v_hours = tk.StringVar(value=str(wh["graph_hours"]))
        self.v_on_clock = tk.BooleanVar(value=wh["graph_on_clock"])
        self.v_mission = tk.BooleanVar(value=wh["notify_run"])
        self.v_error = tk.BooleanVar(value=wh["notify_error"])
        self.v_bot = tk.BooleanVar(value=wh["use_bot"])
        self.v_token = tk.StringVar(value=wh["bot_token"])
        self.v_channel = tk.StringVar(value=wh["channel_id"])
        self.v_graph_channel = tk.StringVar(value=wh["graph_channel_id"])
        self.v_show_token = tk.BooleanVar(value=False)

        def label(parent, text):
            row = tk.Frame(parent, bg=App.CARD)
            row.pack(fill="x", pady=(S(10), S(4)))
            tk.Label(row, text=text, font=(App.FONT, 9), fg=App.TEXT, bg=App.CARD).pack(side="left")
            return row

        def link(parent, text, command):
            lbl = tk.Label(parent, text=text, font=(App.FONT, 9, "bold"), fg=App.SUB, bg=App.CARD,
                           cursor="hand2")
            lbl.bind("<Button-1>", lambda _e: command())
            lbl.bind("<Enter>", lambda _e: lbl.configure(fg=App.TEXT))
            lbl.bind("<Leave>", lambda _e: lbl.configure(fg=App.SUB))
            return lbl

        def secret(parent, text, var, toggle):
            """A hidden text field with a Show / Hide link beside its name."""
            row = label(parent, text)

            def flip():
                var.set(not var.get())
                eye.configure(text="Hide" if var.get() else "Show")
                toggle()

            eye = link(row, "Show", flip)
            eye.pack(side="right")

        def option(parent, text, sub, var):
            self.check(parent, text, var, self.on_toggle)
            tk.Label(parent, text=sub, font=(App.FONT, 8), fg=App.SUB, bg=App.CARD, anchor="w",
                     justify="left", wraplength=self.wrap_w).pack(fill="x", pady=(0, S(6)))

        # how to connect: one choice of two
        c = self.card(page, "CONNECTION")
        seg = tk.Frame(c, bg=App.BORDER, padx=S(1), pady=S(1))
        seg.pack(fill="x", pady=(S(8), 0))
        self.bot_seg = {}
        for i, (value, text) in enumerate(((False, "Webhook"), (True, "Bot"))):
            tab = tk.Label(seg, font=(App.FONT, 9, "bold"), text=text, pady=S(6), cursor="hand2")
            seg.columnconfigure(i, weight=1, uniform="connection")
            tab.grid(row=0, column=i, sticky="ew")
            tab.bind("<Button-1>", lambda _e, v=value: self.v_bot.get() != v and (
                self.v_bot.set(v), self.on_bot_toggle()))
            self.bot_seg[value] = tab
        self.check(c, "Discord on", self.v_enabled, self.on_toggle)
        self.bot_note = self.hint(c, "")
        # the guide: a full-width accent button, so a first-time user sees it
        self.book_img = book_icon("#ffffff", max(16, round(18 * icon_scale(self))))
        guide = tk.Label(c, text="  New here? Open the setup guide", font=(App.FONT, 10, "bold"),
                         fg="#ffffff", bg=App.ACCENT_LINE, pady=S(10), cursor="hand2")
        if self.book_img is not None:
            guide.configure(image=self.book_img, compound="left")
        # a pale accent (Mono) needs dark text and a dark icon
        r, g, b = (int(App.ACCENT_LINE[i:i + 2], 16) for i in (1, 3, 5))
        if 0.299 * r + 0.587 * g + 0.114 * b > 150:
            guide.configure(fg=App.BG)
            if self.book_img is not None:
                self.book_img = book_icon(App.BG, self.book_img.width())
                guide.configure(image=self.book_img)
        guide.pack(fill="x", pady=(S(10), 0))
        guide.bind("<Button-1>", lambda _e: self.open_guide_window("Discord"))
        guide.bind("<Enter>", lambda _e: guide.configure(bg=App.ACCENT))
        guide.bind("<Leave>", lambda _e: guide.configure(bg=App.ACCENT_LINE))

        c = self.card(page, "WEBHOOK")
        self.wh_outer = c.master
        self.v_show = tk.BooleanVar(value=False)
        secret(c, "Webhook URL", self.v_show, self.toggle_show)
        self.url_entry = self.entry(c, self.v_url, show="\u2022")
        self.hint_url = self.hint(c, "", "#f87171")
        self.hint(c, "Leave it empty to keep Discord off.")
        self.flat_button(c, "Send test message", self.test_webhook).pack(fill="x", pady=(S(10), 0))

        c = self.card(page, "BOT")
        self.bot_outer = c.master
        secret(c, "Bot token", self.v_show_token, self.toggle_show_token)
        self.token_entry = self.entry(c, self.v_token, show="\u2022")
        label(c, "Channel ID")
        self.entry(c, self.v_channel)
        label(c, "Graph channel ID  (optional)")
        self.entry(c, self.v_graph_channel)
        self.hint(c, "Stats graphs are posted only there. Empty = use the channel above.")
        label(c, "Your user ID  (only you can use the commands)")
        self.entry(c, self.v_uid)
        self.hint_bot = self.hint(c, "", "#f87171")
        self.flat_button(c, "Send test message", self.test_webhook).pack(fill="x", pady=(S(6), 0))
        self.hint(c, "Commands:  " + BOT_COMMANDS_TEXT)
        steps = tk.Label(c, font=(App.FONT, 8), fg=App.SUB, bg=App.CARD, anchor="w",
                         justify="left", wraplength=self.wrap_w, text=(
                             "1.  discord.com/developers > New Application > Bot.\n"
                             "2.  Turn on Message Content Intent and copy the token.\n"
                             "3.  Invite the bot with View Channel, Send Messages, Attach Files "
                             "and Read Message History.\n"
                             "4.  With Developer Mode on, right-click the channel > Copy Channel ID."))

        def flip_steps():
            if steps.winfo_manager():
                steps.pack_forget()
                more.configure(text="How to set up a bot  \u25be")
            else:
                steps.pack(fill="x", pady=(S(6), 0))
                more.configure(text="How to set up a bot  \u25b4")

        more = link(c, "How to set up a bot  \u25be", flip_steps)
        more.pack(anchor="w", pady=(S(8), 0))

        c = self.card(page, "NOTIFICATIONS")
        self.msgs_outer = c.master
        option(c, "Finished runs", "Post a message after every run of the macro.", self.v_mission)
        option(c, "Errors", "Message me when the macro hits an error.", self.v_error)
        option(c, "Mention me", "Ping me in error messages.", self.v_mention)
        self.uid_box = tk.Frame(c, bg=App.CARD)          # only shown while "Mention me" is on
        label(self.uid_box, "Your user ID")
        self.uid_entry = self.entry(self.uid_box, self.v_uid)
        self.hint_uid = self.hint(self.uid_box, self.UID_HELP)

        c = self.card(page, "STATS GRAPH")
        option(c, "Send on a schedule", "Sent while the macro is running. It never pings you.",
               self.v_hourly)
        self.sched_box = tk.Frame(c, bg=App.CARD)        # only shown while the schedule is on
        self.hours_row = tk.Frame(self.sched_box, bg=App.CARD)
        self.hours_row.pack(fill="x", pady=(0, S(8)))
        tk.Label(self.hours_row, text="Send every", font=(App.FONT, 10), fg=App.TEXT,
                 bg=App.CARD).pack(side="left")
        tk.Label(self.hours_row, text="hour(s)", font=(App.FONT, 9), fg=App.SUB,
                 bg=App.CARD).pack(side="right", padx=(S(8), 0))
        self.hours_spin = tk.Spinbox(self.hours_row, from_=1, to=MAX_GRAPH_HOURS, width=4,
                                     textvariable=self.v_hours, command=self.save_soon,
                                     font=(App.FONT, 10), justify="center", bg=App.LOGBG,
                                     fg=App.TEXT, insertbackground=App.TEXT,
                                     buttonbackground=App.FIELD, relief="flat",
                                     highlightthickness=1, highlightbackground=App.BORDER,
                                     highlightcolor=App.ACCENT)
        self.hours_spin.pack(side="right", ipady=S(3))
        option(self.sched_box, "On the clock",
               "On: send at full hours (14:00, 15:00). Off: count from when the macro starts.",
               self.v_on_clock)
        self.test_graph_btn = self.flat_button(c, "Send test graph", self.test_graph)
        self.test_graph_btn.pack(fill="x", pady=(S(4), 0))

        for var in (self.v_url, self.v_uid, self.v_hours, self.v_token, self.v_channel,
                    self.v_graph_channel):
            var.trace_add("write", lambda *_: self.save_soon())
        self.update_dependents()
        self.show_bot_cards(redraw=False)

    def toggle_show(self):
        self.url_entry.configure(show="" if self.v_show.get() else "\u2022")

    def toggle_show_token(self):
        self.token_entry.configure(show="" if self.v_show_token.get() else "\u2022")

    def show_bot_cards(self, redraw=True):
        """Bot switch on: the BOT card replaces the WEBHOOK card."""
        on = bool(self.v_bot.get())
        self.wh_outer.pack_forget()
        self.bot_outer.pack_forget()
        (self.bot_outer if on else self.wh_outer).pack(fill="x", pady=S(6), before=self.msgs_outer)
        for value, tab in self.bot_seg.items():
            tab.configure(bg=App.ACCENT_BG if value == on else App.CARD,
                          fg=App.ACCENT_TEXT if value == on else App.SUB)
        self.bot_note.configure(text="A bot posts messages and takes commands like !start, !pause "
                                     "and !stop." if on else
                                     "The easiest way: paste one link to receive messages.")
        if redraw:
            self.on_size()

    def on_bot_toggle(self):
        self.show_bot_cards()
        self.commit()

    def update_dependents(self):
        if self.v_mention.get():
            self.uid_box.pack(fill="x")
        else:
            self.uid_box.pack_forget()
        if self.v_hourly.get():
            self.sched_box.pack(fill="x", before=self.test_graph_btn)
        else:
            self.sched_box.pack_forget()

    def on_toggle(self):
        self.update_dependents()
        self.commit()

    def test_webhook(self):
        self.commit()
        if not settings["webhook"]["enabled"]:
            self.say("Turn Discord on first.", error=True)
            return
        if not webhook_url():
            self.say("Fill in the bot token and the channel ID first." if self.v_bot.get()
                     else "Paste a valid webhook URL first.", error=True)
            return
        self.say("Sending test message...")

        def work():
            try:
                png = cv2.imencode(".png", grab_monitor())[1].tobytes()
                embed = {"title": "Test message  ·  the webhook works", "color": DISCORD_COLORS["green"],
                         "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
                ok, msg = post_webhook("Test message from ymir - the webhook works.",
                                       png=png, embed=embed)
            except Exception as e:  # noqa: BLE001
                ok, msg = False, f"Could not take the screenshot: {type(e).__name__}: {e}"
            ev.put(("settings_msg", "Test message sent" if ok else msg, not ok, ok))
        threading.Thread(target=work, daemon=True).start()

    def test_graph(self):
        self.commit()
        if not settings["webhook"]["enabled"]:
            self.say("Turn Discord on first.", error=True)
            return
        if not webhook_url():
            self.say("Fill in the bot token and the channel ID first." if self.v_bot.get()
                     else "Paste a valid webhook URL first.", error=True)
            return
        self.say("Building the graph...")

        def work():
            try:
                ok, msg = send_stats_graph("Test graph", partial=True)
            except Exception as e:  # noqa: BLE001
                ok, msg = False, f"Could not build the graph: {type(e).__name__}: {e}"
            ev.put(("settings_msg", "Test graph sent" if ok else msg, not ok, ok))
        threading.Thread(target=work, daemon=True).start()

    # ----- configs tab -----
    def build_family(self, page):
        # section 1: the macro that runs
        self.v_family = tk.StringVar(value=settings["family"])
        c = self.card(page, "MACRO", "Choose what runs when you press Start.")
        self.family_dd = ModernDropdown(c, family_items(), settings["family"],
                                        self.on_family_pick, provider=family_items)
        self.family_dd.pack(fill="x", pady=(S(8), S(8)))
        bar = ActionBar(c)
        bar.pack(fill="x")
        bar.add("book", "Guide", self.open_selected_guide)
        bar.add("plus", "New", lambda: self.app.open_add_macro(self, self.open_macro_editor))
        self.edit_macro_btn = bar.add("edit", "Edit", self.edit_current_macro)
        bar.add("list", "Manage", lambda: self.app.open_manage_macros(self))
        bar.add("folder", "Folder", self.open_data_folder)
        self.update_edit_btn()
        self.hint(c, "To add a recording, put the .rec file in the Recordings folder. "
                     "To share a macro, open Manage and press Share.")

        # the overlay, right under the macro
        c = self.card(page, "OVERLAY")
        self.v_debug = tk.BooleanVar(value=bool(settings.get("debug", False)))
        self.check(c, "Show overlay", self.v_debug, self.on_debug_toggle)
        self.hint(c, "On: while the macro runs, every picture it recognises is outlined on screen in "
                     "real time with its match score (green = accepted, amber = seen but below its "
                     "threshold). Windows and macOS only.")
        self.reel_box = tk.Frame(c, bg=App.CARD)    # fisch macros only (see show_fisch)
        tk.Label(self.reel_box, text="Reel screenshots per second", font=(App.FONT, 10), fg=App.TEXT, bg=App.CARD,
                 anchor="w").pack(fill="x", pady=(S(10), S(4)))
        ModernDropdown(self.reel_box, [(str(n), f"{n} per second" if n else "No limit",
                            (str(n)[0] if n else "\u221e", "#2a3042", "#9aa3b8"), None)
                           for n in (0, 120, 60, 30)],
                       str(settings.get("capture_fps", 0)), self.on_capture_fps).pack(fill="x")
        self.hint(self.reel_box, "Lower uses less CPU, but the bar may follow the fish less accurately.")

        self.fisch_box = tk.Frame(page, bg=page.cget("bg"), height=S(1))
        self.fisch_box.pack(fill="x")
        self.build_fisch()
        self.v_family.trace_add("write", lambda *_a: self.show_fisch())
        self.show_fisch()

        # section 2: how it repeats (the same for .ymir macros and .rec recordings)
        lp = settings["loop"]
        self.v_loop_on = tk.BooleanVar(value=lp["mode"] != "once")
        self.v_loop_kind = tk.StringVar(value="times" if lp["mode"] == "times" else "forever")
        self.v_loop_times = tk.StringVar(value=str(lp["times"]))
        self.v_loop_delay = tk.StringVar(value=f"{lp['delay']:g}")
        r = self.card(page, "REPEAT", "Choose how often it runs.")
        self.check(r, "Repeat the macro", self.v_loop_on, self.on_loop_change)
        opts = self.loop_opts = tk.Frame(r, bg=App.CARD)      # only shown while repeat is on
        opts.columnconfigure(0, weight=1)

        def cap(row, text):
            tk.Label(opts, text=text, font=(App.FONT, 10), fg=App.TEXT, bg=App.CARD,
                     anchor="w").grid(row=row, column=0, sticky="w", pady=S(5))

        def box(parent, var):
            return tk.Entry(parent, textvariable=var, width=5, justify="center", font=(App.FONT, 10),
                            fg=App.TEXT, bg=App.FIELD, insertbackground=App.TEXT, relief="flat",
                            highlightthickness=1, highlightbackground=App.FIELD_EDGE,
                            highlightcolor=App.ACCENT)

        def unit(parent, text):
            return tk.Label(parent, text=text, font=(App.FONT, 9), fg=App.SUB, bg=App.CARD,
                            width=7, anchor="w")

        cap(0, "How many times")
        seg = tk.Frame(opts, bg=App.BORDER, padx=S(1), pady=S(1))
        seg.grid(row=0, column=1, sticky="e", pady=S(5))
        self.loop_seg = {}
        for kind, label in (("forever", "Forever"), ("times", "Set number")):
            b = tk.Label(seg, text=label, font=(App.FONT, 9, "bold"), padx=S(12), pady=S(4), cursor="hand2")
            b.pack(side="left")
            b.bind("<Button-1>", lambda _e, k=kind: self.set_loop_kind(k))
            self.loop_seg[kind] = b

        self.loop_times_row = []                              # only shown for "Set number"
        cap(1, "Number of runs")
        self.loop_times_row.append(opts.grid_slaves(row=1, column=0)[0])
        times = tk.Frame(opts, bg=App.CARD)
        times.grid(row=1, column=1, sticky="e", pady=S(5))
        box(times, self.v_loop_times).pack(side="left", ipady=S(4))
        unit(times, "times").pack(side="left", padx=(S(8), 0))
        self.loop_times_row.append(times)

        cap(2, "Wait between runs")
        delay = tk.Frame(opts, bg=App.CARD)
        delay.grid(row=2, column=1, sticky="e", pady=S(5))
        box(delay, self.v_loop_delay).pack(side="left", ipady=S(4))
        unit(delay, "seconds").pack(side="left", padx=(S(8), 0))

        # what will happen, in one sentence
        self.loop_sum = tk.Label(r, font=(App.FONT, 9), fg=App.TEXT, bg=App.LOGBG, anchor="w",
                                 justify="left", padx=S(10), pady=S(7), wraplength=self.wrap_w - S(20))
        self.loop_sum.pack(side="bottom", fill="x", pady=(S(8), 0))
        for v in (self.v_loop_times, self.v_loop_delay):
            v.trace_add("write", lambda *_: self.save_soon())
        self.paint_loop()

        # section 3: pictures
        a = self.card(page, "PICTURES",
                      "Screenshots your macros look for with find / imgclick, and how strict the matching is.")
        self.asset_open_btn = self.flat_button(a, "Open", lambda: self.open_asset_window("Macros"))
        self.asset_open_btn.pack(anchor="w")


    # ----- custom macros (the "+" next to the config dropdown) -----
    def square_button(self, parent, text, command):
        """A small button that looks like the dropdown next to it."""
        one = len(text) == 1
        b = tk.Label(parent, text=text, font=(App.FONT, 15 if one else 9, "bold"),
                     fg=ModernDropdown.ACCENT, bg=ModernDropdown.BG, width=3 if one else 5,
                     cursor="hand2", highlightthickness=1,
                     highlightbackground=ModernDropdown.EDGE, highlightcolor=ModernDropdown.EDGE)
        b.bind("<Button-1>", lambda _e: command())
        b.bind("<Enter>", lambda _e: b.configure(highlightbackground=ModernDropdown.ACCENT))
        b.bind("<Leave>", lambda _e: b.configure(highlightbackground=ModernDropdown.EDGE))
        return b

    def update_edit_btn(self):
        """The pencil edits the picked macro: greyed out for recordings / when nothing is picked."""
        self.edit_macro_btn.set_enabled(is_custom(self.v_family.get()))

    def open_macro_editor(self, key=None):
        win = getattr(self, "macro_win", None)
        try:
            if win is not None and win.winfo_exists():
                win.deiconify()
                win.lift()
                win.focus_force()
                return
        except tk.TclError:
            pass
        self.macro_win = MacroEditorWindow(self, key if is_custom(key) else None)

    def edit_current_macro(self):
        self.open_macro_editor(self.v_family.get())

    def macro_saved(self, key):
        """The editor saved a macro: list it and pick it."""
        self.v_family.set(key)
        self.family_dd.set_items(family_items(), key)
        self.commit()
        self.update_edit_btn()

    def macro_deleted(self, key):
        if self.v_family.get() == key:
            items = family_items()
            self.v_family.set(items[0][0] if items else "")
        self.family_dd.set_items(family_items(), self.v_family.get())
        self.commit()
        self.update_edit_btn()

    def open_data_folder(self):
        """The folder button: show Documents/ymir (Custom-Macros and Recordings) in the file manager."""
        rec_dir()
        custom_dir()                    # make sure both are there
        folder = data_dir()
        try:
            if IS_WIN:
                os.startfile(folder)    # noqa
            else:
                subprocess.Popen(["open" if IS_MAC else "xdg-open", folder])
        except Exception:  # noqa: BLE001
            self.say(folder)

    def open_asset_window(self, tab=None):
        """tab = "UI" / "Macros": open straight on that tab (the macro editor's Images button)."""
        win = getattr(self, "asset_win", None)
        try:
            if win is not None and win.winfo_exists():
                win.deiconify()
                win.lift()
                win.focus_force()
                if tab:
                    win.set_tab(tab, force=True)
                return
        except tk.TclError:
            pass
        self.asset_win = AssetOverrideWindow(self)
        if tab:
            self.asset_win.set_tab(tab, force=True)

    def open_guide_window(self, family=None):
        fam = family if family is not None else "Macros"
        win = getattr(self, "guide_win", None)
        try:
            if win is not None and win.winfo_exists():
                win.set_family(fam)
                win.deiconify()
                win.lift()
                win.focus_force()
                return
        except tk.TclError:
            pass
        self.guide_win = GuideWindow(self, fam)

    def open_selected_guide(self):
        """The picked macro's own guide.md if it has one, else the general macros guide."""
        key = self.v_family.get()
        self.open_guide_window("Macros")
        if is_custom(key):
            folder = pack_dir(key)
            if os.path.isfile(os.path.join(folder, "guide.md")):
                name = next((it[1] for it in family_items() if it[0] == key), "")
                self.guide_win.show_pack(folder, name)

    def build_fisch(self):
        self.fisch_inner = tk.Frame(self.fisch_box, bg=self.fisch_box.cget("bg"))
        c = self.card(self.fisch_inner, "FISCH")
        cfg = fisch_settings()
        grid = tk.Frame(c, bg=App.CARD)
        grid.pack(fill="x", pady=(S(8), S(8)))
        look = dict(font=(App.FONT, 10), fg=App.TEXT, bg=App.LOGBG, relief="flat",
                    highlightthickness=1, highlightbackground=App.BORDER)
        self.fisch_vars = {}
        rows = (("rodtype", "Rod type"), ("music", "Do music minigame"), ("detect", "Notes / SHAKE detection"), ("nav", "Shake mode"), ("shake_ms", "Shake every (ms)"), ("cast", "Cast hold (s)"),
                ("wait", "Give up on a bite after (s)"), ("rod", "Rod slot key (to unstick)"),
                ("setup", "Auto setup at start"))
        self.music_row = []
        for i, (key, label) in enumerate(rows):
            title = tk.Label(grid, text=label, font=(App.FONT, 9), fg=App.TEXT, bg=App.CARD)
            title.grid(row=i, column=0, sticky="w", pady=S(3), padx=(0, S(12)))
            value = cfg[key]
            var = self.fisch_vars[key] = tk.StringVar(
                value=value if isinstance(value, str) else f"{value:g}")
            if key == "nav":
                field = Picker(grid, var, [("Navigation", "taps Enter for you", None),
                                           ("Off", "you shake yourself", None)])
            elif key == "music":
                field = Picker(grid, var, [("Off", "just catch the fish", None),
                                           ("On", "catch some falling notes", None)])
            elif key == "detect":
                field = Picker(grid, var, [("Standard", "colour, reads SHAKE", None),
                                           ("Pictures", "match your pictures", None)])
            elif key == "setup":
                field = Picker(grid, var, [("On", "graphics, zoom, look down", None),
                                           ("Off", "leave the camera alone", None)])
            elif key == "rodtype":
                field = Picker(grid, var, [("Normal", "most rods", None),
                                           ("Dreambreaker", "controls flip mid-reel", None),
                                           ("Requiem", "slower clicks", None),
                                           ("Darkheart", "screen goes black", None),
                                           (ARIA, "glowing pastel bar", None)])
            else:
                field = tk.Entry(grid, textvariable=var, width=14, insertbackground=App.TEXT, **look)
            field.grid(row=i, column=1, sticky="w", pady=S(3))
            var.trace_add("write", lambda *_a: self.save_fisch())
            if key == "music":
                self.music_row = [title, field]
        self.fisch_region = tk.Label(c, font=(App.FONT, 9), fg=App.SUB, bg=App.CARD, anchor="w")
        self.fisch_region.pack(fill="x", pady=(0, S(6)))
        bar = ActionBar(c)
        bar.pack(fill="x")
        bar.add("plus", "Auto detect", self.auto_region)
        bar.add("edit", "Select region", self.pick_region)
        bar.add("folder", "Reset", lambda: self.save_fisch(region=None))
        self.hint(c, "Navigation shakes with Enter: press \\ in Roblox once to turn UI navigation on. "
                     "Region: leave it on automatic, or press Auto detect and start a reel within 20 seconds. "
                     "Select region lets you draw it yourself.")
        self.save_fisch()

    def show_fisch(self):
        key = self.v_family.get()
        if is_custom(key) and custom_macro_is_fisch(key):
            self.reel_box.pack(fill="x")
            self.fisch_inner.pack(fill="x")
        else:
            self.reel_box.pack_forget()
            self.fisch_inner.pack_forget()
            self.fisch_box.configure(height=1)

    def save_fisch(self, **change):
        cfg = fisch_settings()
        for key, var in self.fisch_vars.items():
            text = var.get().strip()
            if key in ("nav", "rod", "setup", "rodtype", "music", "detect"):
                cfg[key] = text
                continue
            try:
                cfg[key] = min(600.0, max(0.0, float(text)))
            except ValueError:
                pass                        # half typed: keep the last good number
        cfg.update(change)
        for widget in self.music_row:       # only Pinion's Aria has this one
            widget.grid() if cfg["rodtype"] == ARIA else widget.grid_remove()
        self.fisch_region.configure(
            text="Reel region: {}".format("selected" if cfg["region"] else "automatic"))
        if cfg != settings.get("fisch"):
            settings["fisch"] = cfg
            save_stats()
            self.app.update_outline()

    def auto_region(self):
        """Hide the window and watch the screen for up to 20 s until a reel bar shows up."""
        left, top, width, height = macro_monitor_rect(self)
        area = {"left": left, "top": top, "width": width, "height": height}
        look = _parse_reel([])          # the default colours: (.., .., .., fish, bars, tol, ..)
        fish, bars, tol = look[3], look[4], look[5]
        end, previous = time.time() + 20.0, [None]
        sct = mss.mss()
        self.app.clear_outline()
        self.withdraw()

        def finish(region):
            sct.close()
            self.deiconify()
            if region:
                self.save_fisch(region=region)
                self.say("Reel bar found", good=True)
            else:
                self.say("No reel bar seen. Start a reel, then try again.")
            self.app.update_outline()

        def look_once():
            try:
                region = find_reel_bar(np.array(sct.grab(area))[:, :, :3], fish, bars, tol)
            except Exception as e:  # noqa: BLE001
                log(f"Auto detect failed: {e}")
                return finish(None)
            if region and previous[0] and abs(region[1] - previous[0][1]) <= 1.0:
                return finish(region)
            previous[0] = region
            if time.time() > end:
                return finish(None)
            self.after(200, look_once)

        self.after(300, look_once)

    def pick_region(self, key="region", what="reel bar"):
        """Drag a box over the reel bar; stored in percent of the macro's monitor."""
        left, top, width, height = macro_monitor_rect(self)
        self.app.clear_outline()
        self.withdraw()
        over = tk.Toplevel(self.app.root)
        over.overrideredirect(True)
        over.geometry(f"{width}x{height}+{left}+{top}")
        over.attributes("-topmost", True)
        over.attributes("-alpha", 0.35)
        cv = tk.Canvas(over, bg="black", highlightthickness=0, cursor="crosshair")
        cv.pack(fill="both", expand=True)
        cv.create_text(width // 2, height // 3, fill="white", font=(App.FONT, 18),
                       text=f"Drag a box tightly around the {what}  (Esc cancels)")
        start, box = [0, 0], cv.create_rectangle(0, 0, 0, 0, outline="#22d3ee", width=2)

        def close(region=None):
            over.destroy()
            self.deiconify()
            if region:
                self.save_fisch(**{key: region})
            self.app.update_outline()

        def down(e):
            start[:] = e.x, e.y

        def drag(e):
            cv.coords(box, start[0], start[1], e.x, e.y)

        def up(e):
            x0, x1 = sorted((start[0], e.x))
            y0, y1 = sorted((start[1], e.y))
            if x1 - x0 > 50 and y1 - y0 > 2:
                close([round(100 * v, 2) for v in (x0 / width, y0 / height,
                                                   (x1 - x0) / width, (y1 - y0) / height)])

        cv.bind("<ButtonPress-1>", down)
        cv.bind("<B1-Motion>", drag)
        cv.bind("<ButtonRelease-1>", up)
        over.bind("<Escape>", lambda _e: close())
        over.focus_force()

    def on_family_pick(self, key):
        self.v_family.set(key)
        self.commit()
        self.update_edit_btn()

    # ----- themes tab -----
    def build_credits(self, page):
        """One card per "## " part of credit.md; lines that are web links can be clicked."""
        c = None
        for line in credits_text().splitlines():
            line = line.strip().replace("**", "")
            if line.startswith("## "):
                c = self.card(page, line[3:].upper())
            elif not line or line.startswith("# "):
                continue
            else:
                if c is None:
                    c = self.card(page, "CREDITS")
                if line.startswith(("https://", "http://")):
                    self.credit_link(c, line)
                elif line.startswith("- "):
                    row = tk.Frame(c, bg=App.CARD)
                    row.pack(fill="x", pady=(S(4), 0))
                    tk.Label(row, text="\u2022", font=(App.FONT, 9), fg=App.SUB,
                             bg=App.CARD).pack(side="left", anchor="n")
                    tk.Label(row, text=line[2:], font=(App.FONT, 9), fg=App.TEXT, bg=App.CARD,
                             anchor="w", justify="left", wraplength=self.wrap_w - S(18)
                             ).pack(side="left", fill="x", padx=(S(6), 0))
                else:
                    self.hint(c, line)

    def credit_link(self, parent, url):
        """A blue link (without the https://) that is underlined while the mouse is on it."""
        # lighter blue on dark cards, darker blue on light themes, so it stays readable
        dark = sum(self.winfo_rgb(App.CARD)) < 3 * 0x8000
        blue, hover = ("#4ea1ff", "#86c1ff") if dark else ("#0b5ed7", "#0a46a0")
        plain, under = (App.FONT, 9), (App.FONT, 9, "underline")
        text = url.split("://", 1)[1]
        if text.startswith("www."):
            text = text[4:]
        link = tk.Label(parent, text=text, font=plain, fg=blue, bg=App.CARD, cursor="hand2",
                        anchor="w", justify="left", wraplength=self.wrap_w)
        link.pack(anchor="w", pady=(S(6), 0))
        link.bind("<Enter>", lambda _e: link.configure(font=under, fg=hover))
        link.bind("<Leave>", lambda _e: link.configure(font=plain, fg=blue))
        link.bind("<Button-1>", lambda _e: webbrowser.open(url))

    def build_themes(self, page):
        c = self.card(page, "THEME", "Pick a look - the whole app updates instantly.")
        grid = tk.Frame(c, bg=App.CARD)
        grid.pack(fill="x")
        grid.columnconfigure(0, weight=1)
        grid.columnconfigure(1, weight=1)
        first = ["Mono", "Forest", "Terminal", "Violet", "Rose", "Crimson"]
        names = first + [n for n in THEMES if n not in first]
        cards = []
        for i, name in enumerate(names):
            card = ThemeCard(grid, name, name == settings["theme"], self.on_theme_pick,
                             App.CARD)
            card.grid(row=i // 2, column=i % 2, padx=S(4), pady=S(4))
            cards.append(card)

        # five themes + a "More" tile; open already if the picked theme is one of the hidden ones
        if not hasattr(self, "themes_open"):
            self.themes_open = settings["theme"] not in names[:5]
        tile = ScaledCanvas(grid, width=ThemeCard.W, height=ThemeCard.H, bg=App.CARD,
                         highlightthickness=0, bd=0, cursor="hand2")

        def draw_tile(hover=False):
            tile.delete("all")
            rounded_rect(tile, 1, 1, ThemeCard.W - 1, ThemeCard.H - 1, min(App.R_TILE + 2, 14),
                         fill=App.FIELD_HOVER if hover else App.FIELD, outline=App.FIELD_EDGE)
            tile.create_text(ThemeCard.W // 2, ThemeCard.H // 2 - 10, text="More themes",
                             fill=App.TEXT, font=(App.FONT, 10, "bold"))
            tile.create_text(ThemeCard.W // 2, ThemeCard.H // 2 + 12, fill=App.SUB,
                             text=f"{len(names) - 5} more  \u25be", font=(App.FONT, 8))

        fewer = tk.Label(c, text="Show fewer  \u25b4", font=(App.FONT, 9, "bold"), fg=App.SUB,
                         bg=App.CARD, pady=S(6), cursor="hand2")

        def show(opened):
            self.themes_open = opened
            for extra in cards[5:]:
                extra.grid() if opened else extra.grid_remove()
            if opened:
                tile.grid_remove()
                fewer.pack(fill="x", pady=(S(4), 0))
            else:
                tile.grid(row=2, column=1, padx=S(4), pady=S(4))
                fewer.pack_forget()

        draw_tile()
        tile.bind("<Enter>", lambda _e: draw_tile(True))
        tile.bind("<Leave>", lambda _e: draw_tile(False))
        tile.bind("<Button-1>", lambda _e: show(True))
        fewer.bind("<Button-1>", lambda _e: show(False))
        show(self.themes_open)

        self.build_customize(page)

        c = self.card(page, "LAYOUT")
        self.v_compact = tk.BooleanVar(value=bool(settings.get("compact_ui", False)))
        self.check(c, "Compact mode", self.v_compact, self.on_compact_toggle)
        self.hint(c, "On (default): while the macro runs, the window is replaced by a small stats bar "
                     "at the top of the screen. Off: the main window stays open.")
        c = self.card(page, "WINDOWS")
        self.v_less_win = tk.BooleanVar(value=less_windows_on())
        self.check(c, "Less windows", self.v_less_win, self.on_less_windows_toggle)
        self.hint(c, "On (default): a window opened from Settings replaces it, with a Back button "
                     "and a path like settings / macros / pictures. Off: every window opens on "
                     "top of the previous one. Applies to windows opened from now on.")
        c = self.card(page, "ANIMATIONS")
        self.v_anim = tk.BooleanVar(value=bool(settings.get("animations", False)))
        self.check(c, "GUI animations", self.v_anim, self.on_animations_toggle)
        self.hint(c, "On (default): windows glide and fade in and out, tabs slide, and collapsing a window "
                     "is animated. Off: everything appears instantly.")
        c = self.card(page, "MINI BAR POSITION",
                      "Where the small stats bar sits along the top of the screen (when Compact mode is on).")
        items = [(o, o, MINI_POS_BADGES[o], None) for o in MINI_POS_OPTIONS]
        self.mini_pos_dd = ModernDropdown(c, items, settings.get("mini_pos", DEFAULT_MINI_POS),
                                          self.on_mini_pos_pick)
        self.mini_pos_dd.pack(fill="x")

    def build_customize(self, page):
        card = self.card(page, "CUSTOMIZE")
        head = tk.Label(card, font=(App.FONT, 10), fg=App.TEXT, bg=App.CARD, anchor="w",
                        cursor="hand2")
        head.pack(fill="x", pady=(S(6), 0))
        c = tk.Frame(card, bg=App.CARD)          # the options, packed only while open

        def show(opened):
            self.advanced_open = opened          # kept when a choice rebuilds the window
            head.configure(text="Advanced settings  " + ("\u25b4" if opened else "\u25be"))
            if opened:
                c.pack(fill="x")
            else:
                c.pack_forget()

        head.bind("<Button-1>", lambda _e: show(not self.advanced_open))
        show(getattr(self, "advanced_open", False))
        tk.Label(c, text="Your choices stay when you switch themes.", font=(App.FONT, 8),
                 fg=App.SUB, bg=App.CARD, anchor="w").pack(fill="x", pady=(S(8), 0))

        def title(text):
            tk.Label(c, text=text, font=(App.FONT, 9), fg=App.TEXT, bg=App.CARD,
                     anchor="w").pack(fill="x", pady=(S(10), S(4)))

        def choices(key, options):
            row = tk.Frame(c, bg=App.BORDER, padx=S(1), pady=S(1))
            row.pack(fill="x")
            for i, (value, text) in enumerate(options):
                on = settings[key] == value
                b = tk.Label(row, text=text, font=(App.FONT, 9, "bold"), pady=S(5), cursor="hand2",
                             bg=App.ACCENT_BG if on else App.CARD,
                             fg=App.ACCENT_TEXT if on else App.SUB)
                row.columnconfigure(i, weight=1, uniform="choice")
                b.grid(row=0, column=i, sticky="ew")
                b.bind("<Button-1>", lambda _e, v=value, k=key: self.set_look(k, v))

        title("Accent colour")
        row = tk.Frame(c, bg=App.CARD)
        row.pack(fill="x")

        def swatch(text, colour, command, selected):
            b = tk.Label(row, text=text, width=2, font=(App.FONT, 10, "bold"), bg=colour,
                         fg="#ffffff", cursor="hand2", highlightthickness=2,
                         highlightbackground=App.TEXT if selected else App.CARD)
            b.pack(side="left", padx=(0, S(3)), ipady=S(1))
            b.bind("<Button-1>", lambda _e: command())

        current = settings["accent"]
        swatch("A", App.FIELD, lambda: self.set_look("accent", ""), not current)   # A = automatic
        for colour in ACCENT_CHOICES:
            swatch("", colour, lambda v=colour: self.set_look("accent", v), current == colour)
        swatch("+", App.FIELD, self.pick_accent, bool(current) and current not in ACCENT_CHOICES)

        title("Font")
        installed = set(tkfont.families())
        items = [(f, f or "Theme font", ("Aa", App.FIELD_EDGE, App.TEXT), None)
                 for f in ("",) + FONT_CHOICES if not f or f in installed]
        ModernDropdown(c, items, settings["font"],
                       lambda v: self.set_look("font", v)).pack(fill="x")
        title("Corners")
        choices("corners", (("theme", "Theme"), ("square", "Square"), ("soft", "Soft"),
                            ("round", "Round")))
        title("Animation speed")
        choices("anim_speed", (("fast", "Fast"), ("normal", "Normal"), ("relaxed", "Relaxed")))

    def pick_accent(self):
        colour = colorchooser.askcolor(settings["accent"] or App.ACCENT, parent=self,
                                       title="Accent colour")[1]
        if colour:
            self.set_look("accent", colour)

    def set_look(self, key, value):
        if settings[key] == value:
            return
        settings[key] = value
        save_stats()
        apply_theme(settings["theme"])
        self.after_idle(self.theme_follow)     # rebuild this window, then the main one

    def on_debug_toggle(self):
        settings["debug"] = bool(self.v_debug.get())
        save_stats()
        if not settings["debug"]:
            with _debug_lock:
                _debug_hits.clear()

    def on_capture_fps(self, key):
        settings["capture_fps"] = int(key)
        save_stats()

    def on_mini_pos_pick(self, key):
        if key not in MINI_POS_OPTIONS:
            return
        settings["mini_pos"] = key
        save_stats()
        self.app.place_mini()   # move the bar right away

    def set_loop_kind(self, kind):
        if not self.v_loop_on.get():
            return
        self.v_loop_kind.set(kind)
        self.on_loop_change()

    def on_loop_change(self):
        self.sync_loop()
        save_stats()
        self.paint_loop()
        self.app.refresh_macro_bar()

    def sync_loop(self):
        """The Repeat card -> settings['loop'] (a box that is empty / being typed keeps its old value)."""
        if not hasattr(self, "v_loop_on"):
            return
        lp = settings["loop"]
        lp["mode"] = self.v_loop_kind.get() if self.v_loop_on.get() else "once"
        try:
            lp["times"] = min(MAX_LOOP_TIMES, max(1, int(float(self.v_loop_times.get().replace(",", ".")))))
        except ValueError:
            pass
        try:
            lp["delay"] = min(MAX_LOOP_DELAY, max(0.0, float(self.v_loop_delay.get().replace(",", "."))))
        except ValueError:
            pass
        self.paint_loop()

    def paint_loop(self):
        if not hasattr(self, "loop_seg"):
            return
        on, kind = self.v_loop_on.get(), self.v_loop_kind.get()
        for k, b in self.loop_seg.items():
            b.configure(bg=App.ACCENT_BG if k == kind else App.CARD,
                        fg=App.ACCENT_TEXT if k == kind else App.SUB)
        for w in self.loop_times_row:
            w.grid() if kind == "times" else w.grid_remove()
        if on:
            self.loop_opts.pack(fill="x", pady=(S(4), 0))
        else:
            self.loop_opts.pack_forget()
        self.loop_sum.configure(text=loop_summary().capitalize() + ".")

    def on_less_windows_toggle(self):
        settings["less_windows"] = bool(self.v_less_win.get())
        save_stats()

    def on_animations_toggle(self):
        settings["animations"] = bool(self.v_anim.get())
        save_stats()

    def on_compact_toggle(self):
        settings["compact_ui"] = bool(self.v_compact.get())
        save_stats()
        if not settings["compact_ui"]:
            self.app.hide_mini()                 # bar goes away, window comes back
        elif running():
            self.app.show_mini()

    def on_theme_pick(self, name):
        if name == settings["theme"]:
            return
        apply_theme(name)                                  # every widget built from now on uses it
        self.after_idle(self.theme_follow)                 # (not inside the card's own click)

    def theme_follow(self):
        """This window changes first - it is the one being looked at - then the main window."""
        self.retheme("themes")
        self.after_idle(self.app.finish_theme)

    # ----- saving -----
    def save_soon(self):
        """Typing in a text box saves a moment after the last key."""
        if self.save_job:
            self.after_cancel(self.save_job)
        self.save_job = self.after(500, self.commit)

    def commit(self):
        if self.save_job:
            try:
                self.after_cancel(self.save_job)
            except tk.TclError:
                pass
            self.save_job = None
        wh = settings["webhook"]
        wh["url"] = self.v_url.get().strip()
        wh["enabled"] = bool(self.v_enabled.get())
        wh["mention"] = bool(self.v_mention.get())
        wh["user_id"] = self.v_uid.get().strip()
        wh["hourly_graph"] = bool(self.v_hourly.get())
        wh["graph_on_clock"] = bool(self.v_on_clock.get())
        wh["notify_run"] = bool(self.v_mission.get())
        try:
            hours = int(self.v_hours.get())
        except ValueError:
            hours = wh["graph_hours"]      # box is empty / being typed: keep the old value
        wh["graph_hours"] = min(MAX_GRAPH_HOURS, max(1, hours))
        wh["notify_error"] = bool(self.v_error.get())
        wh["use_bot"] = bool(self.v_bot.get())
        wh["bot_token"] = self.v_token.get().strip()
        wh["channel_id"] = self.v_channel.get().strip()
        wh["graph_channel_id"] = self.v_graph_channel.get().strip()
        fam = self.v_family.get()
        settings["family"] = fam if family_valid(fam) else ""
        self.app.refresh_macro_bar()
        self.sync_loop()
        save_stats()
        bot_restart()                       # start / stop the Discord command listener if needed
        # gentle warnings (it still saves what was typed)
        bad_url = wh["enabled"] and (not wh["use_bot"]) and bool(wh["url"]) and not webhook_url()
        self.hint_url.configure(
            text="That doesn't look like a Discord webhook URL." if bad_url else "")
        bad_uid = wh["mention"] and not wh["user_id"].isdigit()
        self.hint_uid.configure(
            text="The user ID must be numbers only." if bad_uid else
                 self.UID_HELP,
            fg="#f87171" if bad_uid else App.SUB)
        bad_bot = wh["use_bot"] and bool(wh["bot_token"] or wh["channel_id"]) and not bot_ready()
        bad_graph = (wh["use_bot"] and bool(wh["graph_channel_id"])
                     and not wh["graph_channel_id"].isdigit())
        self.hint_bot.configure(
            text="Check the bot token and the channel ID (numbers only)." if bad_bot else
                 "The graph channel ID must be numbers only. Graphs use the main channel for now."
                 if bad_graph else "")

    def say(self, msg, error=False, good=False):
        self.status.configure(text=msg,
                              fg="#f87171" if error else "#34d399" if good else App.SUB)
        if self.say_job:
            self.after_cancel(self.say_job)
            self.say_job = None
        if msg and not msg.startswith("Press the new key"):
            self.say_job = self.after(5000, lambda: self.status.configure(text=""))

    def close(self):
        self.cancel_capture()
        self.commit()
        self.app.settings_win = None
        fade_close(self)


_spot_picker = {"win": None}   # the open picker overlay (only one at a time)


def pick_screen_spot(owner, prompt, on_pick):
    """Tint the screen, show the live coordinates next to the cursor and call on_pick(x, y) with
    the spot of the next click (Esc / right click cancels). Used by the macro editor."""
    if _spot_picker["win"] is not None:
        return
    ml, mt, sw, sh = macro_monitor_rect(owner)     # the monitor the macro runs on
    pk = tk.Toplevel(owner)
    _spot_picker["win"] = pk
    pk.overrideredirect(True)
    pk.attributes("-topmost", True)
    pk.attributes("-alpha", 0.55)                    # the tint
    pk.configure(bg="black", cursor="fleur")         # "fleur" = the four-arrow move cursor
    pk.geometry(f"{sw}x{sh}{ml:+d}{mt:+d}")
    tk.Label(pk, text=prompt, font=(App.FONT, 16, "bold"), fg="white", bg="black",
             cursor="fleur").pack(pady=S(40))

    # the coordinates live in their own opaque little window that follows the cursor
    tip = tk.Toplevel(pk)
    tip.overrideredirect(True)
    tip.attributes("-topmost", True)
    tip.configure(bg="#111111")
    lbl = tk.Label(tip, text="", font=("Consolas", 11, "bold"), fg="white", bg="#111111",
                   padx=S(8), pady=S(3))
    lbl.pack()

    def follow(x, y):
        lbl.configure(text=f"{x}, {y}")
        tip.update_idletasks()
        w, h = tip.winfo_reqwidth(), tip.winfo_reqheight()
        tx, ty = x + 18, y + 18                      # bottom right of the cursor
        if tx + w > ml + sw:                         # flip near the screen edges
            tx = x - 18 - w
        if ty + h > mt + sh:
            ty = y - 18 - h
        tip.geometry(f"+{tx}+{ty}")

    def close():
        _spot_picker["win"] = None
        try:
            tip.destroy()
            pk.destroy()
        except tk.TclError:
            pass
        try:
            owner.lift()
        except tk.TclError:
            pass

    def done(event):
        x, y = int(event.x_root), int(event.y_root)
        close()
        on_pick(x, y)

    pk.bind("<Motion>", lambda e: follow(int(e.x_root), int(e.y_root)))
    pk.bind("<Button-1>", done)
    pk.bind("<Escape>", lambda _e: close())
    pk.bind("<Button-3>", lambda _e: close())
    follow(pk.winfo_pointerx(), pk.winfo_pointery())
    pk.focus_force()


# ============================ macro editor: block helpers ============================
# Everything the Blocks tab needs that is not a window: how a block's fields are read from /
# written to a script line, the picture list, the drawn icons, the picture dropdown (thumbnails,
# autofill, "Add") and the if-condition builder.

BLOCK_KEY_CHOICES = ("space", "enter", "tab", "esc", "shiftleft", "ctrlleft", "altleft",
                     "up", "down", "left", "right", "a", "d", "e", "f", "q", "r", "w", "s",
                     "1", "2", "3", "4", "5", "f1", "f2", "f3", "f4", "f5")
BLOCK_ALIASES = {"tap": "press", "dtap": "doubletap", "sleep": "wait"}

# cmd -> [(field, caption, kind, width)]    kinds: key btn img num int wait text
BLOCK_FIELDS = {
    "runsname": [("msg", "new name", "text", 14)],
    "errorsname": [("msg", "new name", "text", 14)],
    "resettime": [],
    "step": [("msg", "step name", "text", 30)],
    "action": [("msg", "title", "text", 26), ("desc", "detail", "text", 30)],
    "loot": [("msg", "item", "text", 22), ("amount", "amount", "int", 6),
             ("img", "picture (optional)", "img", 24), ("kind", "type", "lootkind", 8)],
    "press": [("key", "key", "key", 11)],
    "doubletap": [("key", "key", "key", 11)],
    "hold": [("key", "key", "key", 11), ("secs", "for (s)", "num", 6)],
    "down": [("key", "key", "key", 11)],
    "up": [("key", "key", "key", 11)],
    "spam": [("key", "key", "key", 11), ("secs", "for (s)", "num", 6), ("gap", "gap (s)", "num", 6)],
    "wait": [("secs", "seconds", "wait", 9)],
    "click": [("x", "x", "int", 6), ("y", "y", "int", 6), ("btn", "button", "btn", 6)],
    "spamclick": [("secs", "for (s)", "num", 6), ("cps", "clicks / s (CPS)", "num", 7),
                  ("gap", "click delay (s)", "num", 7), ("x", "x", "int", 6), ("y", "y", "int", 6),
                  ("btn", "button", "btn", 6)],
    "move": [("x", "x", "int", 6), ("y", "y", "int", 6)],
    "moverel": [("dx", "\u0394x", "int", 6), ("dy", "\u0394y", "int", 6)],
    "imgclick": [("img", "picture", "img", 24), ("secs", "look for (s)", "num", 6),
                 ("btn", "button", "btn", 6)],
    "rec": [("file", "recording", "rec", 30)],
    "mousedown": [("btn", "button", "btn", 6)], "mouseup": [("btn", "button", "btn", 6)],
    "reel": [("x", "left %", "num", 6), ("y", "top %", "num", 6), ("w", "width %", "num", 6),
             ("h", "height %", "num", 6), ("opts", "options (fish= bar= tol= wait=)", "text", 30)],
    "log": [("msg", "message", "text", 38)],
    "status": [("msg", "message", "text", 38)],
    "initial": [],
    "repeat": [("times", "times  (blank = forever, until you press Stop)", "int", 8)],
    "if": [],                       # the condition builder
    "listen": [("every", "check every (s)", "num", 6), ("cooldown", "then rest (s)", "num", 6)],
    "discord": [("msg", "message   ({runs} {time})", "text", 38),
                ("ping", "", "toggle", 0)],
    "discordshot": [("msg", "message   ({runs} {time})", "text", 38),
                    ("ping", "", "toggle", 0)],
    "discordembed": [("title", "title", "text", 26), ("desc", "text", "text", 30),
                     ("color", "colour", "color", 9), ("ping", "", "toggle", 0),
                     ("json", "", "hidden", 0)],
    "together": [("mode", "the block is done when", "mode", 0)],
    "also": [("secs", "starts after (s)", "num", 7)],
    "waitgone": [("img", "picture", "img", 24)],
    "discordgraph": [("msg", "title", "text", 38)],
    "schedule": [("mode", "timing", "sched", 10), ("hours", "every (hours)", "num", 6)],
    "_comment": [("text", "note", "text", 44)],
    "_raw": [("text", "line", "text", 44)],
}

SCHEDULE_NOTES = {"interval": "on the hours of the clock", "clock": "every N hours of run time"}
# (block, field) -> values offered in a dropdown (anything else can still be typed)
BLOCK_PRESETS = {
    ("wait", "secs"): ("0.1", "0.5", "1", "1.5", "2", "3", "5", "0.5-1.2"),
    ("imgclick", "secs"): ("0", "2", "5", "10", "30"),
    ("listen", "every"): ("0.5", "1", "2", "5"),
    ("listen", "cooldown"): ("1", "5", "10", "30"),
    ("repeat", "times"): ("", "2", "5", "10", "100"),
    ("schedule", "hours"): ("0.5", "1", "2", "3", "6", "12", "24"),
    ("discordgraph", "msg"): ("Hourly report", "Stats report"),
}

# what a freshly added block starts with (so it is valid at once)
BLOCK_NEW = {
    "runsname": {"msg": "Win"}, "errorsname": {"msg": "Loss"},
    "waitgone": {}, "discordgraph": {"msg": "Hourly report"}, "schedule": {"mode": "interval", "hours": "1"},
    "mousedown": {"btn": "left"}, "mouseup": {"btn": "left"},
    "reel": {"x": "", "y": "", "w": "", "h": "", "opts": ""},
    "step": {"msg": "Step 1"}, "action": {"msg": "Working", "desc": ""},
    "loot": {"msg": "Item", "amount": "1", "kind": LOOT_MAIN},
    "press": {"key": "space"}, "doubletap": {"key": "space"},
    "hold": {"key": "space", "secs": "1"}, "down": {"key": "shiftleft"},
    "up": {"key": "shiftleft"}, "spam": {"key": "space", "secs": "3", "gap": "0.1"},
    "wait": {"secs": "1"}, "click": {"btn": "left"}, "move": {"x": "960", "y": "540"},
    "spamclick": {"secs": "5", "cps": "10", "gap": "0.1", "btn": "left"},
    "moverel": {"dx": "0", "dy": "50"}, "imgclick": {"secs": "5", "btn": "left"},
    "log": {"msg": "Hello"}, "status": {"msg": "Working..."}, "repeat": {"times": "3"}, "initial": {},
    "if": {"cond": "find "}, "listen": {"cond": "find ", "every": "1", "cooldown": "5"}, "_comment": {"text": "note"},
    "together": {"mode": "all"}, "also": {"secs": "0"},
    "discord": {"msg": "Hello from ymir"}, "discordshot": {"msg": "Screenshot"},
    "discordembed": {"title": "Run done", "desc": "{runs} runs so far", "color": "green"},
}

BLOCK_LABELS = {
    "waitgone": "Wait until gone", "discordgraph": "Discord graph", "schedule": "Schedule",
    "addrun": "Add run count", "adderror": "Add error count", "resettime": "Reset run time",
    "runsname": "Rename Runs", "errorsname": "Rename Errors",
    "mousedown": "Mouse down", "mouseup": "Mouse up", "reel": "Reel minigame",
    "step": "Step", "action": "Action text", "loot": "Add loot",
    "press": "Press key", "doubletap": "Double-tap key", "hold": "Hold key", "down": "Key down",
    "up": "Key up", "spam": "Spam key", "wait": "Wait", "click": "Click", "spamclick": "Spam click",
    "move": "Move mouse", "moverel": "Move relative", "imgclick": "Click picture",
    "rec": "REC block", "_recimport": "Import .rec",
    "log": "Log message", "status": "Status message", "stop": "Stop macro",
    "initial": "Initial", "repeat": "Repeat", "listen": "Listener", "if": "If", "else": "Else", "end": "End",
    "together": "At the same time", "also": "Lane",
    "discord": "Discord message", "discordshot": "Discord screenshot",
    "discordembed": "Discord embed",
    "_comment": "Comment", "_raw": "Unknown line",
}

BLOCK_HINTS = {
    "resettime": "Set the Last run timer back to 0. Total time keeps going.",
    "runsname": "Change the name shown for the Runs counter.",
    "errorsname": "Change the name shown for the Errors counter.",
    "mousedown": "Hold a mouse button until Mouse up.",
    "mouseup": "Release a held mouse button.",
    "reel": "Hold and release the mouse so the bar follows the fish. Area is in % of the screen.",
    "step": "Put blocks inside: they belong to this step on the status card.",
    "action": "Set the title and detail text of the status card.",
    "loot": "Count a drop. Main drops show as counters on the main window, extra drops are folded under Details.",
    "press": "Tap a key once.", "doubletap": "Tap a key twice quickly.",
    "hold": "Hold a key down for a set time.", "down": "Press a key and keep it held until 'Key up'.",
    "up": "Release a key held with 'Key down'.", "spam": "Tap a key over and over for a set time.",
    "wait": "Pause the macro (a range like 0.5-1.2 is a random pause).",
    "click": "Click a mouse button, at a spot or wherever the mouse is.",
    "spamclick": "Click over and over for a set time, at a spot or wherever the mouse is.",
    "move": "Move the mouse to a spot on the screen.",
    "moverel": "Move the mouse by pixels (turns the camera in many games).",
    "imgclick": "Find a picture on the screen and click it.",
    "rec": "Play a .rec recording exactly as it was recorded: every mouse move and key press with its timing.",
    "_recimport": "Pick a .rec file, then add it as one REC block or convert it into separate blocks you can edit.",
    "log": "Write a message in the activity log.", "status": "Show a message on the status card.",
    "waitgone": "Wait until a picture is no longer on the screen.",
    "discordgraph": "Send the stats graph to Discord.",
    "schedule": "interval: on the hours of the clock. clock: every N hours of run time.",
    "addrun": "Add one to Runs.", "adderror": "Add one to Errors.",
    "stop": "Stop the whole macro right here (like pressing the Start / stop hotkey).",
    "initial": "Run the blocks inside once, on the first loop only.",
    "repeat": "Run the blocks inside N times (blank = forever).",
    "if": "Run the blocks inside only when the picture(s) are on screen.",
    "listen": "Watch the screen in the background; run the blocks inside whenever the picture shows up.",
    "_comment": "A note for yourself - the macro ignores it.",
    "discord": "Send a message to your Discord webhook (or bot).",
    "discordshot": "Send a message with a screenshot of the screen.",
    "discordembed": "Send a coloured card with a title and text.",
    "together": "Run several lanes at once - e.g. keep clicking while keys are pressed.",
    "also": "Another lane. It starts N seconds after the block started (the overlap).",
}
BLOCK_KEY_NOTES = {}
BLOCK_DIR_NOTES = {}
BLOCK_OPENERS = ("initial", "step", "if", "repeat", "together", "listen", "schedule")
BLOCK_COLOR_NAMES = ("blue", "green", "red", "yellow", "orange", "purple", "pink", "teal", "gray")

BLOCK_SIMPLE_OFFABLE = (
    "press", "doubletap", "hold", "down", "up", "spam", "wait", "click", "spamclick", "move",
    "moverel", "action", "loot", "imgclick", "rec", "log", "status", "stop", "discord", "discordshot",
    "discordembed", "mousedown", "mouseup", "reel", "waitgone", "discordgraph", "addrun", "adderror",
    "resettime", "runsname", "errorsname")


def _fmt_num(v, digits):
    return f"{v:.{digits}g}"


def rate_from_gap(text):
    """Click delay in seconds -> clicks per second, as text ('' when the delay is not a number)."""
    try:
        v = float(str(text).strip())
    except ValueError:
        return ""
    return _fmt_num(1.0 / v, 4) if v > 0 else ""


def gap_from_rate(text):
    """Clicks per second -> click delay in seconds, as text ('' when the rate is not a number)."""
    try:
        v = float(str(text).strip())
    except ValueError:
        return ""
    return _fmt_num(1.0 / v, 6) if v > 0 else ""


def block_split_note(line):
    """'press a   # my note' -> ('press a', 'my note')   (same rule the macro uses for comments)"""
    m = BLOCK_NOTE_RE.search(line)
    if not m:
        return line.strip(), ""
    return line[:m.start()].strip(), line[m.end():].strip()


def block_parse_args(cmd, rest):
    """The text after a command word -> {field: text}. Never loses a word: multi-word log /
    status text and whole if conditions stay in one field."""
    words = rest.split()

    def w(i):
        return words[i] if i < len(words) else ""
    d = {}
    if cmd in ("press", "doubletap", "down", "up"):
        d["key"] = w(0)
    elif cmd == "hold":
        d.update(key=w(0), secs=w(1))
    elif cmd == "spam":
        d.update(key=w(0), secs=w(1), gap=w(2))
    elif cmd == "wait":
        d["secs"] = w(0)
    elif cmd == "click":
        btn = words.pop().lower() if words and words[-1].lower() in ("left", "right") else "left"
        d.update(x=w(0), y=w(1), btn=btn)
    elif cmd == "spamclick":
        btn = words.pop().lower() if words and words[-1].lower() in ("left", "right") else "left"
        d.update(secs=w(0), gap=w(1), cps=rate_from_gap(w(1)), x=w(2), y=w(3), btn=btn)
    elif cmd == "move":
        d.update(x=w(0), y=w(1))
    elif cmd == "moverel":
        d.update(dx=w(0), dy=w(1))
    elif cmd == "imgclick":
        btn = words.pop().lower() if words and words[-1].lower() in ("left", "right") else "left"
        d.update(img=w(0), secs=w(1), btn=btn)
    elif cmd == "waitgone":
        d["img"] = w(0)
    elif cmd == "discordgraph":
        d["msg"] = rest.strip()
    elif cmd == "schedule":
        d.update(mode=w(0), hours=w(1))
    elif cmd in ("mousedown", "mouseup"):
        d["btn"] = w(0).lower() or "left"
    elif cmd == "reel":
        nums = [a for a in words if "=" not in a]
        d.update(zip(("x", "y", "w", "h"), nums))
        d["opts"] = " ".join(a for a in words if "=" in a)
    elif cmd == "rec":
        d["file"] = rest.strip()
    elif cmd in ("step", "action", "loot"):
        p = [x.strip() for x in rest.split("|")] + ["", "", ""]
        d["msg"] = p[0] if cmd != "step" else rest.strip()
        if cmd == "action":
            d["desc"] = p[1]
        elif cmd == "loot":
            d.update(amount=p[1], img=p[2], kind=p[3].lower() or LOOT_MAIN)
    elif cmd in ("log", "status", "runsname", "errorsname"):
        d["msg"] = rest.strip()
    elif cmd == "repeat":
        d["times"] = w(0)
    elif cmd == "if":
        d["cond"] = rest.strip()
    elif cmd == "listen":
        cond, opts = split_listen_args(words)
        d.update(cond=" ".join(cond), every=opts.get("every", ""), cooldown=opts.get("cooldown", ""))
    elif cmd in ("discord", "discordshot", "discordembed"):
        msg = rest.strip()
        ping = bool(words) and words[0].lower() == "ping"
        if ping:
            parts = msg.split(None, 1)
            msg = parts[1] if len(parts) > 1 else ""
        d["ping"] = "1" if ping else ""
        if cmd == "discordembed" and msg.startswith('{"'):
            d["json"] = msg
        elif cmd == "discordembed":
            bits = [p.strip() for p in msg.split("|")]
            d.update(title=bits[0], desc=bits[1] if len(bits) > 1 else "",
                     color=bits[2] if len(bits) > 2 else "")
        else:
            d["msg"] = msg
    elif cmd == "together":
        d["mode"] = w(0).lower() if w(0).lower() in ("all", "main") else "all"
    elif cmd == "also":
        d["secs"] = w(0)
    return d


def block_build_line(cmd, v):
    """cmd + {field: text} -> the script line (the opposite of block_parse_args)."""
    def g(k):
        return str(v.get(k, "") or "").strip()
    if cmd in MACRO_FUNCS:
        return f"{cmd}()"
    if cmd in ("else", "end"):
        return cmd
    parts = [cmd]
    if cmd in ("press", "doubletap", "down", "up"):
        parts += [g("key")]
    elif cmd == "hold":
        parts += [g("key"), g("secs")]
    elif cmd == "spam":
        parts += [g("key"), g("secs")] + ([g("gap")] if g("gap") else [])
    elif cmd == "wait":
        parts += [g("secs")]
    elif cmd == "click":
        if g("x") and g("y"):
            parts += [g("x"), g("y")]
        elif g("x") or g("y"):
            parts += [g("x") or "0", g("y") or "0"]
        if g("btn") == "right":
            parts += ["right"]
    elif cmd == "spamclick":
        gap = g("gap") or gap_from_rate(g("cps"))
        parts += [g("secs"), gap]
        if g("x") or g("y"):
            parts += [g("x") or "0", g("y") or "0"]
        if g("btn") == "right":
            parts += ["right"]
    elif cmd == "move":
        parts += [g("x"), g("y")]
    elif cmd == "moverel":
        parts += [g("dx"), g("dy")]
    elif cmd in ("mousedown", "mouseup"):
        parts += [g("btn") or "left"]
    elif cmd == "reel":
        parts += [v for v in (g("x"), g("y"), g("w"), g("h"), g("opts")) if v]
    elif cmd == "imgclick":
        parts += [g("img")]
        if g("secs"):
            parts += [g("secs")]
        if g("btn") == "right":
            parts += ["right"]
    elif cmd == "rec":
        parts += [g("file")]
    elif cmd == "step":
        parts += [g("msg")]
    elif cmd in ("action", "loot"):
        vals = [g(k).replace("|", "/") for k in
                (("msg", "desc") if cmd == "action" else ("msg", "amount", "img", "kind"))]
        if cmd == "loot" and vals[3] == LOOT_MAIN:
            vals[3] = ""                    # 'main' is the default: keep the script line short
        while len(vals) > 1 and not vals[-1]:
            vals.pop()
        parts += [" | ".join(vals)]
    elif cmd in ("log", "status", "runsname", "errorsname"):
        parts += [g("msg")]
    elif cmd == "repeat":
        parts += [g("times")]
    elif cmd == "waitgone":
        parts += [g("img")]
    elif cmd == "discordgraph":
        parts += [g("msg")]
    elif cmd == "schedule":
        parts += [g("mode"), g("hours")]
    elif cmd == "if":
        parts += [g("cond")]
    elif cmd == "listen":
        parts += [g("cond")]
        for k in ("every", "cooldown"):
            if g(k):
                parts += [k, g(k)]
    elif cmd in ("discord", "discordshot", "discordembed"):
        if g("ping"):
            parts += ["ping"]
        if cmd == "discordembed" and g("json"):
            parts += [g("json")]
        elif cmd == "discordembed":
            text = g("title").replace("|", "/")
            if g("desc") or g("color"):
                text += " | " + g("desc").replace("|", "/")
            if g("color"):
                text += " | " + g("color")
            parts += [text]
        else:
            parts += [g("msg").replace("|", "/")]
    elif cmd == "together":
        if g("mode") == "main":
            parts += ["main"]
    elif cmd == "also":
        parts += [g("secs")]
    return " ".join(p for p in parts if p != "")


def cond_text_to_terms(text):
    """'find a.png and not find b.png or find c' -> ([(neg, picture), ...], ['and', 'or']) or None
    when the condition is not that simple shape (then the editor shows it as plain text)."""
    words = text.split()
    terms, ops, i = [], [], 0
    while True:
        neg = False
        if i < len(words) and words[i].lower() == "not":
            neg = True
            i += 1
        if i >= len(words):
            if not terms and not neg:
                return [(False, "")], []          # an empty condition: one empty row
            return None
        if words[i].lower() != "find":
            return None
        i += 1
        img = ""
        if i < len(words) and words[i].lower() not in ("and", "or", "not", "find"):
            img = words[i]
            i += 1
        terms.append((neg, img))
        if i >= len(words):
            return terms, ops
        if words[i].lower() in ("and", "or"):
            ops.append(words[i].lower())
            i += 1
            continue
        return None


def cond_terms_to_text(terms, ops):
    out = []
    for i, (neg, img) in enumerate(terms):
        if i:
            out.append(ops[i - 1])
        out.append(("not " if neg else "") + "find" + (" " + img if img else ""))
    return " ".join(out)


# ---- the picture list (your own pictures + the built-in ones) ----
_block_cat = {"t": 0.0, "items": []}


def block_image_catalog(force=False):
    """[{'name', 'label', 'src'}] every picture a macro can look for: yours (asset_override)
    first, then the built-in ones. Cached for a moment, so typing stays fast."""
    now = time.time()
    if not force and _block_cat["items"] and now - _block_cat["t"] < 2.0:
        return _block_cat["items"]
    labels = {f.lower(): label for label, f in ASSET_LIST}
    items, seen = [], set()
    try:
        for f in sorted(os.listdir(override_dir()), key=str.lower):
            if f.lower().endswith(MACRO_IMG_EXTS) and os.path.isfile(os.path.join(override_dir(), f)):
                items.append({"name": f, "label": labels.get(f.lower(), ""), "src": "yours"})
                seen.add(f.lower())
    except OSError:
        pass
    for label, f in ASSET_LIST:
        if f.lower() in seen or "/" in f or "\\" in f:
            continue
        if os.path.isfile(asset_path(f)):
            items.append({"name": f, "label": label, "src": "built-in"})
            seen.add(f.lower())
    _block_cat["t"], _block_cat["items"] = now, items
    return items


def _in_order(needle, hay):
    """Do the letters of needle appear in hay, in that order?"""
    it = iter(hay)
    return all(ch in it for ch in needle)


def block_image_matches(query, items):
    """Pictures matching what was typed, best first: starts with it, contains it, its label
    contains it, then the letters appear in that order. Nothing typed = all of them."""
    q = (query or "").strip().lower()
    if q.endswith(MACRO_IMG_EXTS):
        q = os.path.splitext(q)[0]
    if not q:
        return list(items)
    scored = []
    for it in items:
        name = it["name"].lower()
        stem = os.path.splitext(name)[0]
        label = (it.get("label") or "").lower()
        if stem.startswith(q):
            s = 0
        elif q in stem:
            s = 1
        elif q in label:
            s = 2
        elif len(q) >= 3 and _in_order(q, stem):
            s = 3
        else:
            continue
        scored.append((s, len(stem), name, it))
    scored.sort(key=lambda t: t[:3])
    return [t[3] for t in scored]


_block_thumbs = {}


def _read_thumb(path, bg):
    """_read_image for showing: see-through parts take the colour behind it."""
    try:
        img = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
        if img is not None and img.ndim == 3 and img.shape[2] == 4 and img.dtype == np.uint8:
            back = np.array([int(bg[i:i + 2], 16) for i in (5, 3, 1)], np.float32)
            a = img[:, :, 3:].astype(np.float32) / 255
            return (img[:, :, :3] * a + back * (1 - a)).astype(np.uint8)
    except Exception:  # noqa: BLE001
        pass
    return _read_image(path)


def block_thumb(filename, w, h, bg=None):
    """A picture as a small tk.PhotoImage (None if there is no such picture). Cached until the
    file changes."""
    if not filename:
        return None
    path = picture_path(filename)
    if not path:
        return None
    try:
        stamp = os.path.getmtime(path)
    except OSError:
        return None
    bg = bg or App.CARD
    key = (filename, w, h, bg)
    hit = _block_thumbs.get(key)
    if hit and hit[0] == stamp and hit[2] == path:
        return hit[1]
    img = _read_thumb(path, bg)
    if img is None:
        return None
    ih, iw = img.shape[:2]
    k = min(w / iw, h / ih, 3.0)
    img = cv2.resize(img, (max(1, int(iw * k)), max(1, int(ih * k))),
                     interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC)
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        return None
    photo = tk.PhotoImage(data=base64.b64encode(buf.tobytes()))
    _block_thumbs[key] = (stamp, photo, path)
    return photo


# ---- drawn icons (no emoji fonts, crisp at any size) ----
def draw_block_icon(cv, name, size, fg):
    """Draw the icon `name` on the canvas `cv` (size x size px) in the colour fg."""
    cv.delete("all")
    name = {"schedule": "repeat", "waitgone": "wait", "discordgraph": "discord",
            "addrun": "action", "adderror": "action", "resettime": "wait",
            "runsname": "action", "errorsname": "action"}.get(name, name)
    s = size / 24.0
    lw = max(1.6, 1.9 * s)

    def sc(pts):
        return [p * s for p in pts]

    def L(*pts, **kw):
        cv.create_line(*sc(pts), fill=fg, width=lw, capstyle="round", joinstyle="round", **kw)

    def R(x1, y1, x2, y2, fill=""):
        cv.create_rectangle(*sc((x1, y1, x2, y2)), outline=fg, width=lw, fill=fill)

    def O(x1, y1, x2, y2, fill=""):
        cv.create_oval(*sc((x1, y1, x2, y2)), outline=fg, width=lw, fill=fill)

    def P(*pts, filled=False):
        cv.create_polygon(*sc(pts), fill=fg if filled else "", outline=fg, width=lw,
                          joinstyle="round")

    def A(x1, y1, x2, y2, start, extent):
        cv.create_arc(*sc((x1, y1, x2, y2)), start=start, extent=extent, style="arc",
                      outline=fg, width=lw)

    def head(x, y, ang, sz=4.6):
        a = math.radians(ang)
        dx, dy = math.cos(a), -math.sin(a)
        bx, by = x - dx * sz, y - dy * sz
        px, py = -dy, dx
        cv.create_polygon(*sc((x, y, bx + px * sz * 0.62, by + py * sz * 0.62,
                               bx - px * sz * 0.62, by - py * sz * 0.62)),
                          fill=fg, outline=fg, width=1)

    def arc_arrow(cx, cy, r, start, extent):
        A(cx - r, cy - r, cx + r, cy + r, start, extent)
        t = math.radians(start + extent)
        head(cx + r * math.cos(t), cy - r * math.sin(t), start + extent + 90)

    n = name
    if n in ("mousedown", "mouseup", "reel"):
        n = "click"
    if n == "press":
        R(3.5, 6, 20.5, 18)
        for x in (7.5, 12, 16.5):
            cv.create_oval(*sc((x - 1, 9, x + 1, 11)), fill=fg, outline=fg)
        L(8, 14.5, 16, 14.5)
    elif n == "doubletap":
        R(3.5, 3.5, 15, 15)
        R(9, 9, 20.5, 20.5)
    elif n == "hold":
        R(4, 3.5, 20, 12.5)
        L(12, 15, 12, 20)
        head(12, 21.5, 270, 4)
    elif n == "down":
        L(12, 4, 12, 15)
        L(7, 11, 12, 16, 17, 11)
        L(5, 20, 19, 20)
    elif n == "up":
        L(12, 20, 12, 9)
        L(7, 13, 12, 8, 17, 13)
        L(5, 4, 19, 4)
    elif n == "spam":
        P(13.5, 2.5, 5, 13.5, 11, 13.5, 10, 21.5, 19, 10, 13, 10, filled=True)
    elif n == "wait":
        O(3.5, 3.5, 20.5, 20.5)
        L(12, 7.5, 12, 12.5, 15.5, 14.5)
    elif n == "click":
        P(6, 3, 6, 18.5, 10, 14.5, 13, 21, 15.3, 20, 12.3, 13.5, 18, 13.5, filled=True)
    elif n == "spamclick":
        P(5, 8, 5, 21, 8.5, 17.8, 11, 22.5, 13, 21.6, 10.8, 17, 15.5, 17, filled=True)
        L(13, 6, 16.5, 3.5)
        L(15, 10, 20, 9)
        L(11, 4.5, 11.5, 1.5)
    elif n == "move":
        L(12, 3, 12, 21)
        L(3, 12, 21, 12)
        L(9, 6, 12, 3, 15, 6)
        L(9, 18, 12, 21, 15, 18)
        L(6, 9, 3, 12, 6, 15)
        L(18, 9, 21, 12, 18, 15)
    elif n == "moverel":
        L(6, 18, 17, 7)
        head(18.5, 5.5, 45, 5)
        cv.create_oval(*sc((3, 16, 8, 21)), fill=fg, outline=fg)
    elif n == "imgclick":
        R(3, 4, 17, 16)
        L(5, 14, 9, 9.5, 12, 12.5, 14, 10.5, 16, 13)
        P(14, 14, 14, 22, 16.2, 20, 17.8, 23, 19.2, 22.3, 17.6, 19.4, 20.5, 19.4, filled=True)
    elif n == "rec":
        O(3.5, 3.5, 20.5, 20.5)
        cv.create_oval(*sc((8, 8, 16, 16)), fill=fg, outline=fg)
    elif n == "_recimport":
        cv.create_oval(*sc((2.5, 9, 8.5, 15)), fill=fg, outline=fg)
        R(11, 3.5, 21.5, 8.5)
        R(11, 9.5, 21.5, 14.5)
        R(11, 15.5, 21.5, 20.5)
    elif n == "stack":
        R(3, 3.5, 21, 8.5)
        R(3, 9.5, 21, 14.5)
        R(3, 15.5, 21, 20.5)
    elif n == "log":
        R(5, 3, 19, 21)
        L(8, 8, 16, 8)
        L(8, 12, 16, 12)
        L(8, 16, 13, 16)
    elif n == "status":
        P(3.5, 5, 20.5, 5, 20.5, 16, 11, 16, 7, 20, 7, 16, 3.5, 16)
        L(8, 9, 16, 9)
        L(8, 12, 13, 12)
    elif n == "stop":
        R(5, 5, 19, 19)
    elif n in ("repeat", "initial"):
        arc_arrow(12, 12, 8, 25, 130)
        arc_arrow(12, 12, 8, 205, 130)
    elif n == "listen":
        cv.create_oval(*sc((9.5, 9.5, 14.5, 14.5)), fill=fg, outline=fg)
        A(6, 6, 18, 18, -55, 110)
        A(6, 6, 18, 18, 125, 110)
        A(2.5, 2.5, 21.5, 21.5, -50, 100)
        A(2.5, 2.5, 21.5, 21.5, 130, 100)
    elif n == "if":
        L(6, 12, 12, 12)
        L(12, 12, 17, 6.5)
        L(12, 12, 17, 17.5)
        cv.create_oval(*sc((3.5, 9.5, 8.5, 14.5)), fill=fg, outline=fg)
        O(15.5, 3.5, 20.5, 8.5)
        O(15.5, 15.5, 20.5, 20.5)
    elif n == "else":
        L(6, 12, 12, 12)
        L(12, 12, 17, 17.5)
        L(12, 12, 17, 6.5, dash=(2, 3))
        cv.create_oval(*sc((3.5, 9.5, 8.5, 14.5)), fill=fg, outline=fg)
        O(15.5, 3.5, 20.5, 8.5)
        cv.create_oval(*sc((15.5, 15.5, 20.5, 20.5)), fill=fg, outline=fg)
    elif n == "end":
        L(7, 5, 7, 18, 19, 18)
        L(15, 14.5, 19, 18, 15, 21.5)
    elif n == "discord":
        P(4, 7.5, 6.5, 5, 17.5, 5, 20, 7.5, 20, 16.5, 17.5, 19, 6.5, 19, 4, 16.5)
        cv.create_oval(*sc((8, 10.5, 10.6, 14)), fill=fg, outline=fg)
        cv.create_oval(*sc((13.4, 10.5, 16, 14)), fill=fg, outline=fg)
    elif n == "discordembed":
        R(3.5, 4.5, 20.5, 19.5)
        L(7, 8, 7, 16)
        L(10.5, 9, 17, 9)
        L(10.5, 12, 17, 12)
        L(10.5, 15, 14, 15)
    elif n == "discordshot":
        R(3, 7.5, 21, 19)
        P(8, 7.5, 9.5, 4.5, 14.5, 4.5, 16, 7.5)
        O(8.5, 9.5, 15.5, 16.5)
    elif n == "together":
        L(3.5, 7, 15, 7)
        L(8.5, 12, 20.5, 12)
        L(5.5, 17, 17, 17)
        for x, y in ((3.5, 7), (8.5, 12), (5.5, 17)):
            cv.create_oval(*sc((x - 1.6, y - 1.6, x + 1.6, y + 1.6)), fill=fg, outline=fg)
    elif n == "also":
        L(4, 5, 4, 19)
        L(4, 12, 17, 12)
        head(21, 12, 0, 5)
    elif n == "_comment":
        L(9.5, 4, 7.5, 20)
        L(16.5, 4, 14.5, 20)
        L(4, 9, 20, 9)
        L(3.5, 15, 19.5, 15)
    elif n == "_raw":
        L(9, 7, 4, 12, 9, 17)
        L(15, 7, 20, 12, 15, 17)
        L(13.5, 5, 10.5, 19)
    # ---- small UI icons ----
    elif n == "copy":
        R(8.5, 8.5, 20, 20)
        L(15.5, 8.5, 15.5, 4, 4, 4, 4, 15.5, 8.5, 15.5)
    elif n == "chev_up":
        L(5, 15, 12, 8, 19, 15)
    elif n == "chev_down":
        L(5, 9, 12, 16, 19, 9)
    elif n == "chev_right":
        L(9, 5, 16, 12, 9, 19)
    elif n == "trash":
        L(4, 7, 20, 7)
        L(9.5, 7, 9.5, 4, 14.5, 4, 14.5, 7)
        P(6, 7, 7, 21, 17, 21, 18, 7)
        L(10, 11, 10, 17)
        L(14, 11, 14, 17)
    elif n == "x":
        L(6.5, 6.5, 17.5, 17.5)
        L(17.5, 6.5, 6.5, 17.5)
    elif n == "plus":
        L(12, 5, 12, 19)
        L(5, 12, 19, 12)
    elif n == "undo":
        L(8, 6, 4, 10, 8, 14)
        L(4, 10, 14, 10, 19.5, 12.5, 19.5, 18)
    elif n == "redo":
        L(16, 6, 20, 10, 16, 14)
        L(20, 10, 10, 10, 4.5, 12.5, 4.5, 18)
    elif n == "pick":
        O(7, 7, 17, 17)
        L(12, 2.5, 12, 8)
        L(12, 16, 12, 21.5)
        L(2.5, 12, 8, 12)
        L(16, 12, 21.5, 12)
    elif n == "eye_off":
        O(2.5, 6.5, 21.5, 17.5)
        L(4, 20, 20, 4)
    elif n == "tab_script":                                     # </>
        L(8, 7, 3, 12, 8, 17)
        L(16, 7, 21, 12, 16, 17)
        L(13.5, 5, 10.5, 19)
    elif n == "tab_blocks":                                     # four blocks
        R(3.5, 3.5, 10.5, 10.5)
        R(13.5, 3.5, 20.5, 10.5)
        R(3.5, 13.5, 10.5, 20.5)
        R(13.5, 13.5, 20.5, 20.5, fill=fg)
    elif n == "tab_guide":                                      # an open book
        L(12, 19, 12, 7)
        L(12, 7, 6, 5.5, 3.5, 6, 3.5, 17.5, 6, 17, 12, 19)
        L(12, 7, 18, 5.5, 20.5, 6, 20.5, 17.5, 18, 17, 12, 19)
    elif n == "help":                                           # a ? in a circle
        O(3.5, 3.5, 20.5, 20.5)
        A(9, 7.5, 15, 13.5, 180, -270)
        L(12, 13.5, 12, 15)
        cv.create_oval(*sc((11.1, 17.2, 12.9, 19)), fill=fg, outline=fg)
    elif n == "grip":
        for cx in (9, 15):
            for cy in (6, 12, 18):
                cv.create_oval(*sc((cx - 1.4, cy - 1.4, cx + 1.4, cy + 1.4)), fill=fg, outline=fg)
    else:
        O(5, 5, 19, 19)


def block_icon(parent, name, size, fg, bg):
    """A small Canvas with the icon drawn on it."""
    cv = ScaledCanvas(parent, width=size, height=size, bg=bg, highlightthickness=0, bd=0)
    draw_block_icon(cv, name, size, fg)
    return cv


def block_icon_button(parent, name, size, fg, hover, bg, command, hover_bg=None):
    """A clickable icon (no frame) that lights up under the mouse."""
    cv = block_icon(parent, name, size, fg, bg)
    cv.configure(cursor="hand2")

    def enter(_e):
        if hover_bg:
            cv.configure(bg=hover_bg)
        draw_block_icon(cv, name, size, hover)

    def leave(_e):
        cv.configure(bg=bg)
        draw_block_icon(cv, name, size, fg)
    cv.bind("<Enter>", enter)
    cv.bind("<Leave>", leave)
    cv.bind("<Button-1>", lambda _e: command())
    return cv


# ---- compact modern dropdown for the fields on a card ----
class FieldDropdown(tk.Frame):
    """A flat dropdown (current value + chevron) in the look of the app's other dropdowns. The
    list opens under it with hover, a tick on the current value, an optional grey note per entry
    and a scroll wheel when it is long. editable=True: you can also type (the list narrows as you
    type, and any text is allowed - for keys like 'f5')."""
    VISIBLE = 8

    def __init__(self, parent, var, values, editor, accent, width=10, editable=False, notes=None,
                 on_focus=None):
        self.C = ModernDropdown                      # its colours follow the theme
        super().__init__(parent, bg=self.C.BG, highlightthickness=1, highlightbackground=self.C.EDGE,
                         highlightcolor=accent, takefocus=1)
        self.var, self.values, self.editor, self.accent = var, list(values), editor, accent
        self.editable, self.notes, self.on_focus = editable, notes or {}, on_focus
        self.pop = None
        self.body = None
        self.matches = []
        self.top = 0
        self.sel = -1
        self._rows = []
        if editable:
            self.field = tk.Entry(self, textvariable=var, width=width, font=(App.FONT, 10),
                                  bg=self.C.BG, fg=App.TEXT, insertbackground=App.TEXT,
                                  relief="flat", highlightthickness=0, bd=0)
            self.field.pack(side="left", fill="x", expand=True, padx=(S(8), 0), ipady=S(5))
        else:
            self.field = tk.Label(self, textvariable=var, font=(App.FONT, 10), fg=App.TEXT,
                                  bg=self.C.BG, anchor="w", width=width, padx=S(8), pady=S(5),
                                  cursor="hand2")
            self.field.pack(side="left", fill="x", expand=True)
        self.arrow = block_icon(self, "chev_down", 14, App.SUB, self.C.BG)
        self.arrow.configure(cursor="hand2")
        self.arrow.pack(side="right", padx=(S(2), S(7)))
        for w in ((self.arrow,) if editable else (self.arrow, self.field, self)):
            w.bind("<Button-1>", lambda _e: self.toggle())
        if editable:
            self.field.bind("<Button-1>", lambda _e: self.after(10, self.open_all), add="+")
            self.field.bind("<KeyRelease>", self._typed)
        for w in (self, self.field, self.arrow):
            w.bind("<Enter>", lambda _e: self._hover(True), add="+")
            w.bind("<Leave>", lambda _e: self._hover(False), add="+")
        key_target = self.field if editable else self
        key_target.bind("<KeyPress>", self._key)
        key_target.bind("<FocusIn>", lambda _e: self.on_focus() if self.on_focus else None, add="+")
        self.bind("<Destroy>", lambda e: self.close() if e.widget is self else None, add="+")

    def _hover(self, on):
        try:
            edge = self.accent if (on or self.pop is not None) else self.C.EDGE
            self.configure(highlightbackground=edge)
        except tk.TclError:
            pass

    # ----- open / close -----
    def toggle(self):
        if self.pop is not None:
            self.close()
            return
        if not self.editable:
            self.focus_set()
        self.open_all()

    def open_all(self):
        self.matches = list(self.values)
        cur = self.var.get().strip()
        self.sel = self.matches.index(cur) if cur in self.matches else -1
        self.top = max(0, min(self.sel, len(self.matches) - self.VISIBLE)) if self.sel >= 0 else 0
        self._open()
        self._render()

    def _typed(self, e):
        if e.keysym in ("Up", "Down", "Return", "KP_Enter", "Tab", "Escape", "Left", "Right",
                        "Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R"):
            return
        q = self.var.get().strip().lower()
        if not q:
            self.matches = list(self.values)
        else:
            first = [v for v in self.values if v.lower().startswith(q)]
            self.matches = first + [v for v in self.values if q in v.lower() and v not in first]
        self.top = 0
        self.sel = 0 if (self.matches and q) else -1
        if self.matches:
            self._open()
            self._render()
        else:
            self.close()

    def _open(self):
        if self.pop is not None:
            try:
                if self.pop.winfo_exists():
                    return
            except tk.TclError:
                pass
        self.editor._open_floating(self)
        pw = tk.Toplevel(self.winfo_toplevel())
        pw.withdraw()
        pw.overrideredirect(True)
        pw.attributes("-topmost", True)
        pw.configure(bg=self.accent)
        self.body = tk.Frame(pw, bg=self.C.BG)
        self.body.pack(fill="both", expand=True, padx=S(1), pady=S(1))
        pw.bind("<MouseWheel>", lambda e: self._scroll(-1 if e.delta > 0 else 1))
        pw.bind("<Button-4>", lambda _e: self._scroll(-1))
        pw.bind("<Button-5>", lambda _e: self._scroll(1))
        self.pop = pw
        self._hover(True)

    def close(self):
        pw, self.pop, self.body = self.pop, None, None
        self._rows = []
        if pw is not None:
            try:
                pw.destroy()
            except tk.TclError:
                pass
        if getattr(self.editor, "_floating", None) is self:
            self.editor._floating = None
        self._hover(False)

    def _scroll(self, d):
        if len(self.matches) > self.VISIBLE:
            self.top = max(0, min(len(self.matches) - self.VISIBLE, self.top + d))
            self._render()

    # ----- keyboard -----
    def _key(self, e):
        k = e.keysym
        if k in ("Down", "Up"):
            if self.pop is None:
                self.open_all()
                return "break"
            n = len(self.matches)
            if n:
                if self.sel < 0:
                    self.sel = 0 if k == "Down" else n - 1
                else:
                    self.sel = (self.sel + (1 if k == "Down" else -1)) % n
                if self.sel < self.top:
                    self.top = self.sel
                elif self.sel >= self.top + self.VISIBLE:
                    self.top = self.sel - self.VISIBLE + 1
                self._render()
            return "break"
        if k in ("Return", "KP_Enter", "space") and not (self.editable and k == "space"):
            if self.pop is None:
                if not self.editable:
                    self.open_all()
                    return "break"
                return None
            if 0 <= self.sel < len(self.matches):
                self.choose(self.matches[self.sel])
            else:
                self.close()
            return "break"
        if k == "Tab" and self.pop is not None:
            if self.editable and 0 <= self.sel < len(self.matches):
                self.choose(self.matches[self.sel])
            else:
                self.close()
            return None
        if k == "Escape" and self.pop is not None:
            self.close()
            return "break"
        return None

    # ----- the list -----
    def _render(self):
        if self.pop is None or self.body is None:
            return
        try:
            for w in self.body.winfo_children():
                w.destroy()
        except tk.TclError:
            return
        self._rows = []
        end = min(len(self.matches), self.top + self.VISIBLE)
        cur = self.var.get().strip()
        for i in range(self.top, end):
            v = self.matches[i]
            row = tk.Frame(self.body, bg=self.C.BG, cursor="hand2")
            row.pack(fill="x")
            name = tk.Label(row, text=v, font=(App.FONT, 10), fg=App.TEXT, bg=self.C.BG, anchor="w")
            name.pack(side="left", padx=(S(12), S(8)), pady=S(6))
            parts = [row, name]
            note = self.notes.get(v)
            if note:
                nl = tk.Label(row, text=note, font=(App.FONT, 8), fg=App.SUB, bg=self.C.BG)
                nl.pack(side="left")
                parts.append(nl)
            tick_lbl = tk.Label(row, text="\u2713" if v == cur else "", font=(App.FONT, 9, "bold"),
                                fg=self.accent, bg=self.C.BG, width=2)
            tick_lbl.pack(side="right", padx=(0, S(8)))
            parts.append(tick_lbl)
            for w in parts:
                w.bind("<Button-1>", lambda _e, val=v: self.choose(val))
                w.bind("<Enter>", lambda _e, k=i: self._hover_row(k))
                w.bind("<MouseWheel>", lambda e: self._scroll(-1 if e.delta > 0 else 1))
            self._rows.append((i, parts))
        if len(self.matches) > self.VISIBLE:
            tk.Label(self.body, text=f"{len(self.matches)} entries - scroll", font=(App.FONT, 7),
                     fg=App.SUB, bg=self.C.BG).pack(fill="x", pady=(0, S(3)))
        self._paint()
        self._place()

    def _hover_row(self, k):
        if self.sel != k:
            self.sel = k
            self._paint()

    def _paint(self):
        for i, parts in self._rows:
            colour = self.C.HOVER if i == self.sel else self.C.BG
            for w in parts:
                try:
                    w.configure(bg=colour)
                except tk.TclError:
                    pass

    def _place(self):
        pw = self.pop
        if pw is None:
            return
        try:
            pw.update_idletasks()
            w = max(self.winfo_width(), 150)
            h = pw.winfo_reqheight()
            x = self.winfo_rootx()
            y = self.winfo_rooty() + self.winfo_height() + 3
            if y + h > self.winfo_screenheight() - 50:
                y = max(0, self.winfo_rooty() - h - 3)
            x = max(0, min(x, self.winfo_screenwidth() - w - 6))
            pw.geometry(f"{w}x{h}+{x}+{y}")
            pw.deiconify()
            pw.lift()
        except tk.TclError:
            pass

    def choose(self, value):
        self.close()
        self.var.set(value)
        try:
            if self.editable:
                self.field.icursor("end")
                self.field.focus_set()
            else:
                self.focus_set()
        except tk.TclError:
            pass


TL_COLORS = ("#fb923c", "#60a5fa", "#34d399", "#f472b6", "#fbbf24", "#a78bfa")


def draw_timeline(cv, info):
    """The lanes of a 'together' block as bars on a time line (how much they overlap)."""
    cv.delete("all")
    W = max(160, cv.winfo_width())
    lanes = info["lanes"]
    total = max(info["total"], 0.05)
    left, right = 24, W - 10
    k = (right - left) / total
    for i, (start, length, exact) in enumerate(lanes):
        y = 6 + i * 17
        cv.create_text(6, y + 6, text=str(i + 1), fill=App.SUB, font=(App.FONT, 8), anchor="w")
        cv.create_rectangle(left, y, right, y + 12, fill=App.LOGBG, outline="")
        end = start + length
        if info["mode"] == "main" and i > 0:
            end = min(end, info["total"])
        x0 = left + min(start, total) * k
        x1 = left + min(end, total) * k
        col = TL_COLORS[i % len(TL_COLORS)]
        cv.create_rectangle(x0, y, max(x0 + 3, x1), y + 12, fill=col, outline="")
        if not exact:
            cv.create_text(min(right - 4, x1 + 8), y + 6, text="?", fill=App.SUB,
                           font=(App.FONT, 8, "bold"))
    y = 6 + len(lanes) * 17
    cv.create_text(left, y + 4, text="0 s", fill=App.SUB, font=(App.FONT, 7), anchor="w")
    cv.create_text(right, y + 4, text=f"{info['total']:.1f} s", fill=App.SUB, font=(App.FONT, 7),
                   anchor="e")
    cv.configure(height=y + 14)


# ---- the picture box: type a name, pick it from a dropdown with thumbnails ----
class ImageAutocomplete(tk.Frame):
    """[thumbnail] [name box v]   Typing narrows the dropdown (every matching picture with its
    thumbnail), fills in the rest of the first match, Up / Down / Enter / Tab pick one. When
    nothing matches, an Add button under the box adds that picture (a file, or a screenshot from
    the clipboard) to asset_override under the typed name."""
    VISIBLE = 6
    NAV_KEYS = {"Up", "Down", "Left", "Right", "Return", "KP_Enter", "Tab", "ISO_Left_Tab", "Escape",
                "Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R", "Home", "End",
                "Caps_Lock", "Prior", "Next"}

    def __init__(self, parent, var, editor, accent, bg, width=24, on_change=None, on_focus=None):
        super().__init__(parent, bg=bg)
        self.var, self.editor, self.accent, self.on_change = var, editor, accent, on_change
        self.on_focus = on_focus
        self.pop = None
        self.body = None
        self.matches = []
        self.top = 0
        self.sel = -1
        self._busy = False
        self._close_job = None
        self._photo = None
        self._thumbs = []
        self._rows = []

        box = tk.Frame(self, bg=App.LOGBG, width=S(52), height=S(32), highlightthickness=1,
                       highlightbackground=App.BORDER)
        box.pack(side="left", padx=(0, S(6)))
        box.pack_propagate(False)
        self.preview = tk.Label(box, bg=App.LOGBG, fg=App.SUB, font=(App.FONT, 10, "bold"))
        self.preview.pack(expand=True)
        self.box = box

        self.entry = tk.Entry(self, textvariable=var, width=width, font=(App.FONT, 10),
                              bg=App.LOGBG, fg=App.TEXT, insertbackground=App.TEXT, relief="flat",
                              highlightthickness=1, highlightbackground=App.BORDER,
                              highlightcolor=accent)
        self.entry.pack(side="left", ipady=S(5))
        arrow = block_icon_button(self, "chev_down", 18, App.SUB, App.TEXT, bg, self.toggle)
        arrow.pack(side="left", padx=(S(4), 0))

        self.entry.bind("<KeyPress>", self._key_press)
        self.entry.bind("<KeyRelease>", self._key_release)
        self.entry.bind("<Button-1>", lambda _e: self.after(10, self.show), add="+")
        self.entry.bind("<FocusOut>", self._focus_out)
        self.entry.bind("<FocusIn>", lambda _e: self.on_focus() if self.on_focus else None, add="+")
        self.bind("<Destroy>", lambda _e: self.close(), add="+")
        self.var.trace_add("write", lambda *_: self._state())
        self._state()

    # ---- state: thumbnail + red / green edge ----
    def current_name(self):
        text = self.var.get().strip()
        return normalize_image_name(text) if text else None

    def _state(self):
        try:
            text = self.var.get().strip()
            name = self.current_name()
            ok = bool(name and image_exists(name))
            colour = App.BORDER if not text else ("#2dd4bf" if ok else "#f87171")
            self.entry.configure(highlightbackground=colour)
            self.box.configure(highlightbackground=colour)
            photo = block_thumb(name, 48, 28) if ok else None
            self._photo = photo
            if photo is not None:
                self.preview.configure(image=photo, text="")
            else:
                self.preview.configure(image="", text="?" if text else "")
        except tk.TclError:
            pass

    # ---- keyboard ----
    def _key_press(self, e):
        k = e.keysym
        if k in ("Down", "Up"):
            if self.pop is None:
                self.show()
                return "break"
            n = len(self.matches)
            if n:
                if self.sel < 0:
                    self.sel = 0 if k == "Down" else n - 1
                else:
                    self.sel = (self.sel + (1 if k == "Down" else -1)) % n
                if self.sel < self.top:
                    self.top = self.sel
                elif self.sel >= self.top + self.VISIBLE:
                    self.top = self.sel - self.VISIBLE + 1
                self._render()
            return "break"
        if k in ("Return", "KP_Enter"):
            if self.pop is not None:
                if 0 <= self.sel < len(self.matches):
                    self.choose(self.matches[self.sel])
                else:
                    self._accept()
                return "break"
            return None
        if k == "Tab":
            if self.pop is not None and 0 <= self.sel < len(self.matches):
                self.choose(self.matches[self.sel])
            else:
                self._accept()
            return None
        if k == "Escape":
            if self.pop is not None:
                self.close()
                return "break"
        return None

    def _accept(self):
        try:
            self.entry.selection_clear()
            self.entry.icursor("end")
        except tk.TclError:
            pass
        self.close()

    def _key_release(self, e):
        if e.keysym in self.NAV_KEYS:
            return
        text = self.var.get()
        typed = text
        try:
            if self.entry.selection_present():
                typed = text[:self.entry.index("sel.first")]
        except tk.TclError:
            pass
        self._refresh(typed, fill=e.keysym not in ("BackSpace", "Delete") and bool(typed.strip()))

    def _refresh(self, typed, fill):
        items = block_image_catalog()
        self.matches = block_image_matches(typed, items)
        self.top = 0
        self.sel = 0 if (self.matches and typed.strip()) else -1
        if fill and self.matches:
            first = self.matches[0]["name"]
            if first.lower().startswith(typed.lower()) and len(first) > len(typed):
                full = typed + first[len(typed):]
                self._busy = True
                try:
                    self.entry.delete(0, "end")
                    self.entry.insert(0, full)
                    self.entry.selection_range(len(typed), "end")
                    self.entry.icursor(len(typed))
                finally:
                    self._busy = False
        self._open()
        self._render()

    # ---- opening / closing ----
    def toggle(self):
        if self.pop is not None:
            self.close()
        else:
            self.entry.focus_set()
            self.show()

    def show(self):
        text = self.var.get()
        typed = text
        try:
            if self.entry.selection_present():
                typed = text[:self.entry.index("sel.first")]
        except tk.TclError:
            pass
        self.matches = block_image_matches(typed if not self.current_exact() else "",
                                           block_image_catalog(force=True))
        self.top = 0
        self.sel = -1
        if self.current_exact():
            names = [m["name"] for m in self.matches]
            cur = self.current_name()
            if cur in names:
                self.sel = names.index(cur)
                self.top = max(0, min(self.sel, len(names) - self.VISIBLE))
        self._open()
        self._render()

    def current_exact(self):
        name = self.current_name()
        return bool(name and image_exists(name))

    def _open(self):
        if self._close_job:
            try:
                self.after_cancel(self._close_job)
            except tk.TclError:
                pass
            self._close_job = None
        if self.pop is not None:
            try:
                if self.pop.winfo_exists():
                    return
            except tk.TclError:
                pass
        self.editor._open_floating(self)
        pw = tk.Toplevel(self.winfo_toplevel())
        pw.overrideredirect(True)
        pw.attributes("-topmost", True)
        pw.configure(bg=self.accent, highlightthickness=0)
        self.body = tk.Frame(pw, bg=App.CARD)
        self.body.pack(fill="both", expand=True, padx=S(1), pady=S(1))
        pw.bind("<MouseWheel>", self._wheel)
        pw.bind("<Button-4>", lambda _e: self._scroll(-1))
        pw.bind("<Button-5>", lambda _e: self._scroll(1))
        self.pop = pw
        self.entry.focus_set()
        self.after(30, self._refocus)

    def _refocus(self):
        try:
            if self.pop is not None:
                self.entry.focus_force()
        except tk.TclError:
            pass

    def close(self):
        pw, self.pop, self.body = self.pop, None, None
        self._rows = []
        if pw is not None:
            try:
                pw.destroy()
            except tk.TclError:
                pass
        if getattr(self.editor, "_floating", None) is self:
            self.editor._floating = None

    def _focus_out(self, _e=None):
        if self._close_job:
            return
        self._close_job = self.after(180, self._close_if_away)

    def _close_if_away(self):
        self._close_job = None
        try:
            if self.focus_get() is self.entry:
                return
        except (tk.TclError, KeyError):
            pass
        self.close()

    def _wheel(self, e):
        self._scroll(-1 if e.delta > 0 else 1)

    def _scroll(self, d):
        if len(self.matches) <= self.VISIBLE:
            return
        self.top = max(0, min(len(self.matches) - self.VISIBLE, self.top + d))
        self._render()

    # ---- the dropdown ----
    def _render(self):
        if self.pop is None or self.body is None:
            return
        try:
            for w in self.body.winfo_children():
                w.destroy()
        except tk.TclError:
            return
        self._rows, self._thumbs = [], []
        typed = self.var.get().strip()
        if self.entry.selection_present():
            try:
                typed = self.var.get()[:self.entry.index("sel.first")].strip()
            except tk.TclError:
                pass
        if not self.matches:
            self._render_empty(typed)
        else:
            end = min(len(self.matches), self.top + self.VISIBLE)
            for i in range(self.top, end):
                self._row(i, self.matches[i])
            foot = tk.Frame(self.body, bg=App.CARD)
            foot.pack(fill="x")
            more = len(self.matches) - end
            tip = f"{len(self.matches)} pictures" + (f"  -  scroll for {more} more" if more > 0 else "")
            tk.Label(foot, text=tip, font=(App.FONT, 8), fg=App.SUB, bg=App.CARD,
                     anchor="w").pack(side="left", padx=S(10), pady=(S(3), S(4)))
            add = tk.Label(foot, text="+ Add a new picture", font=(App.FONT, 8, "bold"),
                           fg=App.ACCENT_TEXT, bg=App.CARD, cursor="hand2")
            add.pack(side="right", padx=S(10))
            add.bind("<Button-1>", lambda e, t=typed: self._add_menu(t, e))
        self._paint()
        self._place()

    def _render_empty(self, typed):
        box = tk.Frame(self.body, bg=App.CARD)
        box.pack(fill="x", padx=S(12), pady=(S(10), S(10)))
        if typed:
            tk.Label(box, text=f"No picture matches \u201c{typed}\u201d", font=(App.FONT, 9),
                     fg=App.TEXT, bg=App.CARD, anchor="w").pack(fill="x")
        else:
            tk.Label(box, text="No pictures yet", font=(App.FONT, 9), fg=App.TEXT, bg=App.CARD,
                     anchor="w").pack(fill="x")
        add = tk.Label(box, text="+  Add this picture" if typed else "+  Add a picture",
                       font=(App.FONT, 10, "bold"), fg=App.ACCENT_TEXT, bg=App.ACCENT_BG,
                       padx=S(14), pady=S(7), cursor="hand2")
        add.pack(fill="x", pady=(S(8), 0))
        add.bind("<Button-1>", lambda e, t=typed: self._add_menu(t, e))
        add.bind("<Enter>", lambda _e: add.configure(bg=App.ACCENT_BG_HOVER))
        add.bind("<Leave>", lambda _e: add.configure(bg=App.ACCENT_BG))
        sub = (f"Saved as {safe_image_name(typed)} - a file or a screenshot you copied."
               if typed and safe_image_name(typed) else "A file, or a screenshot you copied.")
        tk.Label(box, text=sub, font=(App.FONT, 8), fg=App.SUB, bg=App.CARD, anchor="w",
                 justify="left", wraplength=S(300)).pack(fill="x", pady=(S(5), 0))

    def _row(self, i, it):
        row = tk.Frame(self.body, bg=App.CARD, cursor="hand2")
        row.pack(fill="x")
        tb = tk.Frame(row, bg=App.LOGBG, width=S(60), height=S(38))
        tb.pack(side="left", padx=(S(8), S(10)), pady=S(4))
        tb.pack_propagate(False)
        photo = block_thumb(it["name"], 56, 34)
        self._thumbs.append(photo)
        im = tk.Label(tb, bg=App.LOGBG, fg=App.SUB, font=(App.FONT, 8))
        if photo is not None:
            im.configure(image=photo)
        else:
            im.configure(text="no\npreview")
        im.pack(expand=True)
        col = tk.Frame(row, bg=App.CARD)
        col.pack(side="left", fill="x", expand=True)
        name = tk.Label(col, text=it["name"], font=(App.FONT, 10, "bold"), fg=App.TEXT, bg=App.CARD,
                        anchor="w")
        name.pack(fill="x")
        sub_text = it["label"] or ("your picture" if it["src"] == "yours" else "built-in")
        sub = tk.Label(col, text=sub_text, font=(App.FONT, 8), fg=App.SUB, bg=App.CARD, anchor="w")
        sub.pack(fill="x")
        tag = tk.Label(row, text="YOURS" if it["src"] == "yours" else "BUILT-IN",
                       font=(App.FONT, 7, "bold"), fg="#2dd4bf" if it["src"] == "yours" else App.SUB,
                       bg=App.CARD)
        tag.pack(side="right", padx=S(10))
        follow = [row, col, name, sub, tag]
        for wdg in (row, tb, im, col, name, sub, tag):
            wdg.bind("<Button-1>", lambda _e, item=it: self.choose(item))
            wdg.bind("<Enter>", lambda _e, k=i: self._hover(k))
            wdg.bind("<MouseWheel>", self._wheel)
        self._rows.append((i, follow))

    def _hover(self, k):
        if self.sel != k:
            self.sel = k
            self._paint()

    def _paint(self):
        for i, widgets in self._rows:
            colour = App.ACCENT_BG if i == self.sel else App.CARD
            for w in widgets:
                try:
                    w.configure(bg=colour)
                except tk.TclError:
                    pass

    def _place(self):
        pw = self.pop
        if pw is None:
            return
        try:
            pw.update_idletasks()
            w = max(self.winfo_width() + 40, 330)
            h = pw.winfo_reqheight()
            x = self.winfo_rootx()
            y = self.winfo_rooty() + self.winfo_height() + 2
            if y + h > self.winfo_screenheight() - 50:
                y = max(0, self.winfo_rooty() - h - 2)
            x = max(0, min(x, self.winfo_screenwidth() - w - 6))
            pw.geometry(f"{w}x{h}+{x}+{y}")
        except tk.TclError:
            pass

    # ---- picking / adding ----
    def choose(self, item):
        self.close()
        self.set_name(item["name"])

    def set_name(self, name):
        self._busy = True
        try:
            self.var.set(name)
        finally:
            self._busy = False
        try:
            self.entry.selection_clear()
            self.entry.icursor("end")
            self.entry.focus_set()
        except tk.TclError:
            pass
        self._state()
        if self.on_change:
            self.on_change()

    def _add_menu(self, typed, event):
        x, y = event.x_root, event.y_root
        self.close()
        m = tk.Menu(self, tearoff=0, bg=App.CARD, fg=App.TEXT, activebackground=App.ACCENT_BG,
                    activeforeground=App.ACCENT_TEXT, bd=0, font=(App.FONT, 9))
        m.add_command(label="Choose a picture file...", command=lambda: self._add_file(typed))
        m.add_command(label="Paste a screenshot (Win+Shift+S first)",
                      command=lambda: self._add_paste(typed))
        try:
            m.tk_popup(x, y)
        finally:
            m.grab_release()

    def _target_name(self, typed, fallback=""):
        return (safe_image_name(typed) if typed else None) or safe_image_name(fallback) \
            or "picture.png"

    def _add_file(self, typed):
        top = self.winfo_toplevel()
        path = filedialog.askopenfilename(
            parent=top, title="Pick the picture to look for",
            filetypes=[("Pictures", "*.png *.jpg *.jpeg *.bmp"), ("All files", "*.*")])
        try:
            top.lift()
        except tk.TclError:
            pass
        if not path:
            return
        name = self._target_name(typed, os.path.basename(path))
        if import_override_picture(path, name):
            block_image_catalog(force=True)
            self.set_name(name)
            self.editor.say(f"{name} added - it is in asset_override now.", good=True)
        else:
            self.editor.say("Could not read that picture.", error=True)

    def _add_paste(self, typed):
        img = clipboard_image()
        if img is None:
            self.editor.say("No screenshot on the clipboard. Take one first (Win+Shift+S), "
                            "then press Add again.", error=True)
            return
        name = self._target_name(typed)
        if save_override_image(img, name):
            block_image_catalog(force=True)
            self.set_name(name)
            self.editor.say(f"{name} added - it is in asset_override now.", good=True)
        else:
            self.editor.say("Could not save the picture.", error=True)


class ConditionBuilder(tk.Frame):
    """The condition of an if block as rows:  [NOT] find [picture v]   AND / OR   ...
    Every row is a picture box with the dropdown. Keeps `var` (the script text) up to date. A
    condition that is not of that shape is shown as plain text instead."""

    def __init__(self, parent, var, editor, accent, bg, on_change=None, on_focus=None):
        super().__init__(parent, bg=bg)
        self.var, self.editor, self.accent, self.bg_, self.on_change = var, editor, accent, bg, on_change
        self.on_focus = on_focus
        self.terms = []         # [{"neg": BooleanVar, "img": StringVar}]
        self.ops = []           # [StringVar "and" / "or"]
        self.raw = False
        parsed = cond_text_to_terms(var.get())
        if parsed is None:
            self.raw = True
        else:
            for neg, img in parsed[0]:
                self._new_term(neg, img)
            self.ops = [tk.StringVar(value=o) for o in parsed[1]]
            for o in self.ops:
                o.trace_add("write", lambda *_: self._sync())
        self.first_entry = None
        self.acs = []
        self._build()

    def _new_term(self, neg=False, img=""):
        t = {"neg": tk.BooleanVar(value=neg), "img": tk.StringVar(value=img)}
        t["neg"].trace_add("write", lambda *_: self._sync())
        t["img"].trace_add("write", lambda *_: self._sync())
        self.terms.append(t)

    def _sync(self):
        if self.raw:
            return
        text = cond_terms_to_text([(t["neg"].get(), t["img"].get().strip()) for t in self.terms],
                                  [o.get() for o in self.ops])
        self.var.set(text)
        if self.on_change:
            self.on_change()

    def _pill(self, parent, text, on, command, wide=False):
        lbl = tk.Label(parent, text=text, font=(App.FONT, 8, "bold"), padx=9 if wide else 7, pady=S(3),
                       cursor="hand2", bg=self.accent if on else App.LOGBG,
                       fg=App.BG if on else App.SUB, highlightthickness=1,
                       highlightbackground=self.accent if on else App.BORDER)
        lbl.bind("<Button-1>", lambda _e: command())
        return lbl

    def _build(self):
        for w in self.winfo_children():
            w.destroy()
        self.first_entry = None
        self.acs = []
        if self.raw:
            e = tk.Entry(self, textvariable=self.var, width=34, font=(App.FONT, 10), bg=App.LOGBG,
                         fg=App.TEXT, insertbackground=App.TEXT, relief="flat",
                         highlightthickness=1, highlightbackground=App.BORDER,
                         highlightcolor=self.accent)
            e.pack(anchor="w", ipady=S(4))
            e.bind("<FocusIn>", lambda _e: self.on_focus() if self.on_focus else None, add="+")
            self.first_entry = e
            tk.Label(self, text="Advanced condition - write it like:  find a.png and not find b.png",
                     font=(App.FONT, 8), fg=App.SUB, bg=self.bg_, anchor="w").pack(fill="x", pady=(S(3), 0))
            return
        for i, t in enumerate(self.terms):
            if i:
                op = self.ops[i - 1]
                line = tk.Frame(self, bg=self.bg_)
                line.pack(fill="x", pady=(S(5), S(5)))
                tk.Frame(line, bg=App.BORDER, width=S(14), height=S(1)).pack(side="left")
                lbl = self._pill(line, op.get().upper(), True,
                                 lambda o=op: o.set("or" if o.get() == "and" else "and"), wide=True)
                lbl.pack(side="left", padx=S(4))
                op.trace_add("write", lambda *_a, o=op, l=lbl: self._flip_look(o, l))
                tk.Label(line, text="click to switch AND / OR", font=(App.FONT, 7), fg=App.SUB,
                         bg=self.bg_).pack(side="left", padx=(S(4), 0))
            row = tk.Frame(self, bg=self.bg_)
            row.pack(fill="x", anchor="w")
            neg_btn = tk.Label(row, font=(App.FONT, 8, "bold"), padx=S(8), pady=S(5), cursor="hand2")
            neg_btn.pack(side="left", padx=(0, S(6)))
            self._paint_neg(neg_btn, t["neg"].get())
            neg_btn.bind("<Button-1>", lambda _e, tt=t, b=neg_btn: self._flip_neg(tt, b))
            tk.Label(row, text="find", font=(App.FONT, 9, "bold"), fg=self.accent,
                     bg=self.bg_).pack(side="left", padx=(0, S(8)))
            ac = ImageAutocomplete(row, t["img"], self.editor, self.accent, self.bg_, width=15,
                                   on_change=self.on_change, on_focus=self.on_focus)
            ac.pack(side="left")
            if self.first_entry is None:
                self.first_entry = ac.entry
            self.acs.append(ac)
            if len(self.terms) > 1:
                x = block_icon_button(row, "x", 16, App.SUB, "#f87171", self.bg_,
                                      lambda tt=t: self._remove_term(tt))
                x.pack(side="left", padx=(S(8), 0))
        add = tk.Label(self, text="+ Add condition", font=(App.FONT, 8, "bold"), fg=App.ACCENT_TEXT,
                       bg=self.bg_, cursor="hand2")
        add.pack(anchor="w", pady=(S(7), 0))
        add.bind("<Button-1>", lambda _e: self._add_term())
        add.bind("<Enter>", lambda _e: add.configure(fg=App.TEXT))
        add.bind("<Leave>", lambda _e: add.configure(fg=App.ACCENT_TEXT))

    def _flip_look(self, op, lbl):
        try:
            lbl.configure(text=op.get().upper())
        except tk.TclError:
            pass

    def _paint_neg(self, btn, on):
        btn.configure(text="NOT" if on else "IS", bg="#7f1d1d" if on else App.LOGBG,
                      fg="#fecaca" if on else App.SUB)

    def _flip_neg(self, term, btn):
        term["neg"].set(not term["neg"].get())
        self._paint_neg(btn, term["neg"].get())

    def _add_term(self):
        self._new_term()
        self.ops.append(tk.StringVar(value="and"))
        self.ops[-1].trace_add("write", lambda *_: self._sync())
        self._build()
        self._sync()
        if self.acs:
            self.acs[-1].entry.focus_set()

    def _remove_term(self, term):
        i = self.terms.index(term)
        self.terms.pop(i)
        if self.ops:
            self.ops.pop(i - 1 if i > 0 else 0)
        self._build()
        self._sync()

    def pictures(self):
        return [t["img"].get().strip() for t in self.terms if t["img"].get().strip()]


class EmbedBuilderWindow(tk.Toplevel):
    """Design a Discord embed: form on the left, live Discord-style preview on the right."""
    SWATCHES = ("blue", "green", "red", "yellow", "orange", "purple", "pink", "teal", "gray")
    CHAT, CARD, INK, MUTED, LINK = "#313338", "#2b2d31", "#dbdee1", "#949ba4", "#00a8fc"
    PRESETS = {
        "Run done": {"title": "Run finished", "description": "The macro completed another run.",
                     "color": "green", "fields": [["Runs", "{runs}", True], ["Time", "{time}", True]],
                     "footer": "ymir", "timestamp": True},
        "Alert": {"content": "Something needs a look", "title": "Check the game",
                  "description": "A listener saw something unexpected.", "color": "red",
                  "screenshot": True, "timestamp": True},
        "Status": {"author": "ymir", "title": "Still running", "color": "blue",
                   "fields": [["Runs so far", "{runs}", False]], "timestamp": True},
    }

    def __init__(self, editor, spec, on_save):
        super().__init__(editor)
        prepare_window(self)
        self.editor, self.on_save = editor, on_save
        self.title("ymir - embed builder")
        self.configure(bg=App.BG)
        self.transient(editor)
        self.attributes("-topmost", True)
        self.vars, self.texts, self.fields = {}, {}, []
        self._job = self._net_job = self._poll_job = self._fade_job = None
        self._shown_color = None
        self._photos, self._seen_version = [], _guide_web["version"]
        self._loading = True

        bottom = tk.Frame(self, bg=App.BG)
        bottom.pack(side="bottom", fill="x", padx=S(18), pady=(S(6), S(14)))
        sw = editor.sw
        sw.flat_button(bottom, "Use this design", self.save).pack(side="right")
        sw.flat_button(bottom, "Send test", self.send_test).pack(side="right", padx=(0, S(8)))
        sw.flat_button(bottom, "Cancel", self.destroy).pack(side="left")
        self.status = tk.Label(bottom, text="", font=(App.FONT, 9), fg=App.SUB, bg=App.BG,
                               anchor="w", wraplength=S(380), justify="left")
        self.status.pack(side="left", fill="x", expand=True, padx=S(10))
        self.meter = ScaledCanvas(self, height=22, bg=App.BG, highlightthickness=0)
        self.meter.pack(side="bottom", fill="x", padx=S(18))

        presets = tk.Frame(self, bg=App.BG)
        presets.pack(side="top", fill="x", padx=S(18), pady=(S(14), S(8)))
        tk.Label(presets, text="Start from", font=(App.FONT, 9), fg=App.SUB, bg=App.BG).pack(side="left")
        for name, preset in self.PRESETS.items():
            self._chip(presets, name, lambda p=preset: self.load(p)).pack(side="left", padx=(S(8), 0))

        body = tk.Frame(self, bg=App.BG)
        body.pack(side="top", fill="both", expand=True, padx=S(18))
        left = tk.Frame(body, bg=App.BG, width=S(400))
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        self.form_cv = tk.Canvas(left, bg=App.BG, highlightthickness=0)
        bar = ttk.Scrollbar(left, orient="vertical", command=self.form_cv.yview)
        self.form_cv.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.form_cv.pack(side="left", fill="both", expand=True)
        self.form = tk.Frame(self.form_cv, bg=App.BG)
        win = self.form_cv.create_window(0, 0, window=self.form, anchor="nw")
        self.form.bind("<Configure>", lambda _e: self.form_cv.configure(
            scrollregion=self.form_cv.bbox("all")))
        self.form_cv.bind("<Configure>", lambda e: self.form_cv.itemconfigure(win, width=e.width - 8))
        self.preview = tk.Canvas(body, bg=self.CHAT, highlightthickness=1,
                                 highlightbackground=App.BORDER, width=500)
        self.preview.pack(side="left", fill="both", expand=True, padx=(S(14), 0))
        self.preview.bind("<Configure>", lambda _e: self.refresh())
        self.bind("<MouseWheel>", lambda e: self._wheel(e, -1 if e.delta > 0 else 1))
        self.bind("<Button-4>", lambda e: self._wheel(e, -1))
        self.bind("<Button-5>", lambda e: self._wheel(e, 1))
        self.bind("<Destroy>", self._cleanup, add="+")

        self._build_form()
        self.load(spec)
        w, h = S(960), min(S(720), self.winfo_screenheight() - S(90))
        self.geometry(f"{w}x{h}+{max(0, editor.winfo_x() - 40)}+{max(0, editor.winfo_y())}")
        remember_window(self, "embed_builder")
        self.minsize(S(820), S(520))
        style_title_bar(self, App.BG)
        nav_attach(self, "embed builder", editor.sw.app)
        reveal_window(self)
        self.lift()
        self.focus_force()
        try:
            self.grab_set()         # the card being edited must not change underneath
        except tk.TclError:
            pass
        self._poll()

    # ----- form -----
    def _chip(self, parent, text, command):
        lbl = tk.Label(parent, text=text, font=(App.FONT, 8, "bold"), fg=App.ACCENT_TEXT,
                       bg=App.ACCENT_BG, padx=S(10), pady=S(3), cursor="hand2")
        lbl.bind("<Button-1>", lambda _e: command())
        lbl.bind("<Enter>", lambda _e: lbl.configure(bg=App.ACCENT_BG_HOVER))
        lbl.bind("<Leave>", lambda _e: lbl.configure(bg=App.ACCENT_BG))
        return lbl

    def _entry(self, parent, var):
        return tk.Entry(parent, textvariable=var, font=(App.FONT, 10), bg=App.LOGBG, fg=App.TEXT,
                        insertbackground=App.TEXT, relief="flat", highlightthickness=1,
                        highlightbackground=App.BORDER, highlightcolor=App.ACCENT)

    def _text(self, parent, height):
        t = tk.Text(parent, height=height, width=10, wrap="word", font=(App.FONT, 10), bg=App.LOGBG,
                    fg=App.TEXT, insertbackground=App.TEXT, relief="flat", undo=True, padx=S(6), pady=S(4),
                    highlightthickness=1, highlightbackground=App.BORDER, highlightcolor=App.ACCENT)
        t.bind("<KeyRelease>", lambda _e: self.changed())
        for seq in ("<<Paste>>", "<<Cut>>", "<<Undo>>", "<<Redo>>"):
            t.bind(seq, lambda _e: self.after_idle(self.changed), add="+")
        return t

    def _label(self, text, parent=None):
        tk.Label(parent or self.form, text=text, font=(App.FONT, 8), fg=App.SUB, bg=App.BG,
                 anchor="w").pack(fill="x", pady=(S(8), S(2)))

    def _line(self, key, caption):
        self._label(caption)
        self.vars[key] = tk.StringVar()
        self.vars[key].trace_add("write", lambda *_: self.changed())
        self._entry(self.form, self.vars[key]).pack(fill="x", ipady=S(4))

    def _build_form(self):
        self._line("content", "Message above the embed")
        self._line("title", "Title  ({runs} and {time} work in any text)")
        self._label("Description")
        self.texts["description"] = self._text(self.form, 4)
        self.texts["description"].pack(fill="x")
        self._label("Colour")
        row = tk.Frame(self.form, bg=App.BG)
        row.pack(fill="x")
        self.vars["color"] = tk.StringVar()
        self.vars["color"].trace_add("write", lambda *_: self.changed())
        self.dots = {}
        for name in self.SWATCHES:
            dot = ScaledCanvas(row, width=24, height=24, bg=App.BG, highlightthickness=0, cursor="hand2")
            dot.pack(side="left")
            dot.bind("<Button-1>", lambda _e, n=name: self.vars["color"].set(n))
            self.dots[name] = dot
        e = self._entry(row, self.vars["color"])
        e.configure(width=9)
        e.pack(side="left", padx=(S(8), 0), ipady=S(3))

        self._label("Fields")
        self.field_box = tk.Frame(self.form, bg=App.BG)
        self.field_box.pack(fill="x")
        self._chip(self.form, "+ Add field", self.add_field).pack(anchor="w", pady=(S(6), 0))

        self._line("author", "Author name")
        self._line("author_icon", "Author icon link")
        self._line("url", "Title link")
        self._line("thumbnail", "Thumbnail link (small, top right)")
        self._line("image", "Large image link")
        self._line("footer", "Footer")
        self._line("footer_icon", "Footer icon link")
        for key, text in (("timestamp", "Show the time it was sent"),
                          ("screenshot", "Attach a screenshot (replaces the large image)")):
            self.vars[key] = tk.BooleanVar()
            tk.Checkbutton(self.form, text=text, variable=self.vars[key], command=self.changed,
                           font=(App.FONT, 9), fg=App.TEXT, bg=App.BG, selectcolor=App.LOGBG,
                           activebackground=App.BG, activeforeground=App.TEXT, anchor="w",
                           highlightthickness=0).pack(fill="x", pady=(S(6), 0))

    def _draw_fields(self):
        for w in self.field_box.winfo_children():
            w.destroy()
        for i, f in enumerate(self.fields):
            box = tk.Frame(self.field_box, bg=App.BG)
            box.pack(fill="x", pady=(0, S(8)))
            head = tk.Frame(box, bg=App.BG)
            head.pack(fill="x")
            for icon, cmd in (("trash", lambda i=i: self.remove_field(i)),
                              ("chev_down", lambda i=i: self.move_field(i, 1)),
                              ("chev_up", lambda i=i: self.move_field(i, -1))):
                block_icon_button(head, icon, 18, App.SUB, App.TEXT, App.BG, cmd).pack(
                    side="right", padx=S(2))
            tk.Checkbutton(head, text="inline", variable=f["inline"], command=self.changed,
                           font=(App.FONT, 8), fg=App.SUB, bg=App.BG, selectcolor=App.LOGBG,
                           activebackground=App.BG, highlightthickness=0).pack(side="right")
            self._entry(head, f["name"]).pack(side="left", fill="x", expand=True, ipady=S(3))
            t = self._text(box, 2)
            t.insert("1.0", f["value"])
            t.pack(fill="x", pady=(S(3), 0))
            f["widget"] = t

    def _keep_fields(self):
        for f in self.fields:
            if f.get("widget") is not None and f["widget"].winfo_exists():
                f["value"] = f["widget"].get("1.0", "end-1c")

    def _new_field(self, name="", value="", inline=True):
        f = {"name": tk.StringVar(value=name), "value": value,
             "inline": tk.BooleanVar(value=inline), "widget": None}
        f["name"].trace_add("write", lambda *_: self.changed())
        return f

    def add_field(self):
        if len(self.fields) >= EMBED_MAX_FIELDS:
            return self.say(f"An embed has at most {EMBED_MAX_FIELDS} fields.", "#fbbf24")
        self._keep_fields()
        self.fields.append(self._new_field("Name", "Value"))
        self._draw_fields()
        self.changed()

    def remove_field(self, i):
        self._keep_fields()
        del self.fields[i]
        self._draw_fields()
        self.changed()

    def move_field(self, i, d):
        if 0 <= i + d < len(self.fields):
            self._keep_fields()
            self.fields[i], self.fields[i + d] = self.fields[i + d], self.fields[i]
            self._draw_fields()
            self.changed()

    def load(self, spec):
        self._loading = True
        for key, var in self.vars.items():
            var.set(bool(spec.get(key)) if isinstance(var, tk.BooleanVar) else spec.get(key, ""))
        for key, t in self.texts.items():
            t.delete("1.0", "end")
            t.insert("1.0", spec.get(key, ""))
        self.fields = [self._new_field(*f) for f in spec.get("fields", [])]
        self._draw_fields()
        self._loading = False
        self.changed()

    def spec(self):
        """What is in the form now (empty entries left out)."""
        out = {k: (v.get() if isinstance(v, tk.BooleanVar) else v.get().strip())
               for k, v in self.vars.items()}
        out.update({k: t.get("1.0", "end-1c").strip() for k, t in self.texts.items()})
        self._keep_fields()
        out["fields"] = [[f["name"].get().strip(), f["value"].strip(), bool(f["inline"].get())]
                         for f in self.fields]
        return {k: v for k, v in out.items() if v}

    # ----- live updates -----
    def changed(self):
        if self._loading:
            return
        if self._job:
            self.after_cancel(self._job)
        self._job = self.after(40, self.refresh)
        if self._net_job:
            self.after_cancel(self._net_job)
        self._net_job = self.after(800, self._fetch)       # not while a link is still being typed

    def _fetch(self):
        self._net_job = None
        spec = self.spec()
        for key in EMBED_URL_KEYS[1:]:
            url = spec.get(key, "")
            path = guide_cache_file(url) if re.match(r"https?://\S+\.\S+", url) else None
            if path and not os.path.isfile(path):
                guide_web_start(url)

    def _poll(self):
        if self._seen_version != _guide_web["version"]:
            self._seen_version = _guide_web["version"]
            self.refresh()
        self._poll_job = self.after(250, self._poll)

    def _cleanup(self, e):
        if e.widget is self:
            for job in (self._job, self._net_job, self._poll_job, self._fade_job):
                if job:
                    try:
                        self.after_cancel(job)
                    except tk.TclError:
                        pass

    def _wheel(self, e, d):
        w = self.winfo_containing(e.x_root, e.y_root)
        if w is not None and str(w).startswith(str(self.form_cv)) and not isinstance(w, tk.Text):
            self.form_cv.yview_scroll(d * 2, "units")

    def say(self, text, colour=None):
        self.status.configure(text=text, fg=colour or App.SUB)

    def _color(self, spec):
        try:
            return "#%06x" % _discord_color(spec.get("color") or "blue")
        except MacroSyntaxError:
            return self._shown_color or "#3b82f6"

    def _fade(self, start, end, n=0):
        self._shown_color = mix_color(start, end, _ease_out(n / 8))
        self.preview.itemconfigure("accent", fill=self._shown_color)
        self._fade_job = self.after(18, self._fade, start, end, n + 1) if n < 8 else None

    def refresh(self):
        self._job = None
        spec = self.spec()
        colour = self._color(spec)
        if self._fade_job:
            self.after_cancel(self._fade_job)
            self._fade_job = None
        start = self._shown_color or colour
        if not animations_on() or start == colour:
            start = self._shown_color = colour
        for name, dot in self.dots.items():
            dot.delete("all")
            fill = "#%06x" % DISCORD_COLORS[name]
            on = fill == colour
            dot.create_oval(4, 4, 20, 20, fill=fill, outline=fill)
            if on:
                dot.create_oval(1, 1, 23, 23, outline=App.TEXT, width=2)
        self._draw_preview(spec, start)
        if start != colour:
            self._fade(start, colour)
        self._draw_meter(spec)
        try:
            check_embed_spec(spec)
            self.say("Ready.", "#4ade80")
        except MacroSyntaxError as e:
            self.say(str(e), "#fbbf24")

    def _draw_meter(self, spec):
        m, used = self.meter, embed_total(spec)
        m.delete("all")
        w = max(100, m.winfo_width()) - 150
        part = min(1.0, used / EMBED_MAX_TOTAL)
        colour = "#f87171" if used > EMBED_MAX_TOTAL else "#fbbf24" if part > 0.8 else App.ACCENT
        m.create_rectangle(0, 8, w, 14, fill=App.LOGBG, outline="")
        if used:
            m.create_rectangle(0, 8, max(4, w * part), 14, fill=colour, outline="")
        m.create_text(w + 148, 11, anchor="e", text=f"{used} / {EMBED_MAX_TOTAL} characters",
                      font=(App.FONT, 8), fill=App.SUB)

    # ----- preview -----
    def _picture(self, url, w, h, x, y, anchor="nw"):
        """Draw a web picture fitted into w x h (a placeholder while it isn't there). -> height used"""
        path = guide_cache_file(url) if url.startswith("http") else None
        img = _read_image(path) if path and os.path.isfile(path) else None
        if img is not None:
            k = min(w / img.shape[1], h / img.shape[0])
            img = cv2.resize(img, (max(1, int(img.shape[1] * k)), max(1, int(img.shape[0] * k))),
                             interpolation=cv2.INTER_AREA)
            ok, buf = cv2.imencode(".png", img)
            if ok:
                photo = tk.PhotoImage(master=self, data=base64.b64encode(buf.tobytes()))
                self._photos.append(photo)
                self.preview.create_image(x, y, image=photo, anchor=anchor)
                return img.shape[0]
        self._placeholder(x, y, w, h, "can't load" if url in _guide_web["failed"] else "picture")
        return h

    def _placeholder(self, x, y, w, h, text):
        self.preview.create_rectangle(x, y, x + w, y + h, outline=self.MUTED, dash=(3, 3))
        if w > 30:
            self.preview.create_text(x + w / 2, y + h / 2, text=text, fill=self.MUTED, font=(App.FONT, 8))

    def _write(self, x, y, text, width, size=10, colour=None, bold=False):
        """Wrapped text on the preview -> the y just under it."""
        item = self.preview.create_text(x, y, text=discord_fill(text), width=max(20, width), anchor="nw",
                                        fill=colour or self.INK,
                                        font=(App.FONT, size, "bold" if bold else "normal"))
        return self.preview.bbox(item)[3]

    def _draw_preview(self, spec, colour):
        c = self.preview
        c.delete("all")
        self._photos = []
        total = max(360, c.winfo_width())
        x0 = 62
        card_w = min(480, total - x0 - 16)
        c.create_oval(14, 14, 50, 50, fill=colour, outline="", tags="accent")
        c.create_text(32, 32, text="y", fill="#ffffff", font=(App.FONT, 14, "bold"))
        y = self._write(x0, 14, "ymir", 200, 11, "#f2f3f5", True) + 2
        c.create_text(x0 + 46, 23, text="APP   " + time.strftime("%H:%M"), anchor="w",
                      fill=self.MUTED, font=(App.FONT, 8))
        if spec.get("content"):
            y = self._write(x0, y, spec["content"], card_w) + 6
        top, y = y, y + 12
        x, inner = x0 + 16, card_w - 28
        text_w = inner - (92 if spec.get("thumbnail") else 0)
        if spec.get("author"):
            ax = x
            if spec.get("author_icon"):
                self._picture(spec["author_icon"], 22, 22, x, y)
                ax += 30
            y = max(self._write(ax, y + 2, spec["author"], text_w - 30, 9, bold=True), y + 22) + 6
        if spec.get("title"):
            y = self._write(x, y, spec["title"], text_w, 12,
                            self.LINK if spec.get("url") else "#f2f3f5", True) + 6
        if spec.get("description"):
            y = self._write(x, y, spec["description"], text_w) + 8
        if spec.get("thumbnail"):
            self._picture(spec["thumbnail"], 80, 80, x0 + card_w - 94, top + 12)
            y = max(y, top + 98)
        rows = []                           # inline fields share a row, up to three
        for f in spec.get("fields", []):
            if f[2] and rows and rows[-1][0][2] and len(rows[-1]) < 3:
                rows[-1].append(f)
            else:
                rows.append([f])
        for row in rows:
            cw = text_w / len(row)
            bottoms = []
            for i, (name, value, _inline) in enumerate(row):
                ny = self._write(x + i * cw, y, name or "(name)", cw - 8, 9, "#f2f3f5", True)
                bottoms.append(self._write(x + i * cw, ny + 2, value or "(value)", cw - 8, 9))
            y = max(bottoms) + 8
        if spec.get("screenshot"):
            self._placeholder(x, y, inner, int(inner * 9 / 16), "screenshot taken when it is sent")
            y += int(inner * 9 / 16) + 8
        elif spec.get("image"):
            y += self._picture(spec["image"], inner, 240, x, y) + 8
        foot = [spec.get("footer", "")]
        if spec.get("timestamp"):
            foot.append("Today at " + time.strftime("%H:%M"))
        foot = "  \u2022  ".join(p for p in foot if p)
        if foot:
            fx = x
            if spec.get("footer_icon") and spec.get("footer"):
                self._picture(spec["footer_icon"], 18, 18, x, y)
                fx += 26
            y = max(self._write(fx, y + 1, foot, inner - 30, 8, self.MUTED), y + 18) + 4
        bottom = y + 8
        back = c.create_rectangle(x0, top, x0 + card_w, bottom, fill=self.CARD, outline="")
        c.tag_lower(back)
        c.create_rectangle(x0, top, x0 + 4, bottom, fill=colour, outline="", tags="accent")
        c.configure(scrollregion=(0, 0, total, max(bottom + 16, c.winfo_height())))
        c.bind("<MouseWheel>", lambda e: c.yview_scroll(-2 if e.delta > 0 else 2, "units"))
        c.bind("<Button-4>", lambda _e: c.yview_scroll(-2, "units"))
        c.bind("<Button-5>", lambda _e: c.yview_scroll(2, "units"))

    # ----- actions -----
    def _checked(self):
        try:
            return check_embed_spec(self.spec())
        except MacroSyntaxError as e:
            self.say(str(e), "#f87171")
            return None

    def send_test(self):
        spec = self._checked()
        if spec is None:
            return
        if not webhook_url():
            return self.say("Discord isn't set up - add a webhook in Settings > Discord.", "#fbbf24")
        macro_discord(("discordembed", "", "", 0, False, spec, 0), test=True)
        self.say("Test sent - check Discord (tests leave the screenshot out).", "#4ade80")

    def save(self):
        spec = self._checked()
        if spec is not None:
            self.destroy()
            self.on_save(spec)


def _crash_log(text=None):
    """Documents/ymir/crash.log: a hard crash (the whole app closing) leaves its Python stack in
    here, and an error inside a callback leaves its traceback."""
    try:
        path = os.path.join(data_dir(), "crash.log")
        if text is None:
            import faulthandler
            global _crash_file
            if _crash_file is None:
                _crash_file = open(path, "a", buffering=1)
                faulthandler.enable(file=_crash_file, all_threads=True)
        else:
            with open(path, "a", encoding="utf-8") as f:
                f.write(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n{text}\n")
    except Exception:  # noqa: BLE001
        pass


_crash_file = None


def enable_file_drop(widget, callback):
    """Let files be dragged onto a window: callback(list of paths) runs in the UI thread.
    Windows: native (no extra package, works the same as a script or as a built .exe).
    Elsewhere: tkinterdnd2 when it is installed.
    Returns True when dropping works for that window."""
    _crash_log()
    if IS_WIN:
        try:
            from ctypes import wintypes
            # private handles, so the argument types set here can't affect any other ctypes call
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            shell32 = ctypes.WinDLL("shell32", use_last_error=True)
            widget.update_idletasks()
            hwnd = widget.winfo_id()          # the window that fills the client area (where files land)
            LRESULT = ctypes.c_ssize_t
            WNDPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_void_p, ctypes.c_uint,
                                         ctypes.c_size_t, ctypes.c_ssize_t)
            get = user32.GetWindowLongPtrW
            get.restype, get.argtypes = ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_int]
            put = user32.SetWindowLongPtrW
            put.restype, put.argtypes = ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
            call = user32.CallWindowProcW
            call.restype = LRESULT
            call.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
            query = shell32.DragQueryFileW
            query.restype, query.argtypes = ctypes.c_uint, [ctypes.c_void_p, ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_uint]
            finish = shell32.DragFinish
            finish.restype, finish.argtypes = None, [ctypes.c_void_p]
            accept = shell32.DragAcceptFiles
            accept.restype, accept.argtypes = None, [ctypes.c_void_p, ctypes.c_int]
            old = get(hwnd, -4)                                # GWL_WNDPROC
            if not old:
                return False

            def run(paths):
                try:
                    callback(paths)
                except Exception:  # noqa: BLE001
                    import traceback
                    _crash_log("drop callback failed:\n" + traceback.format_exc())

            def proc(h, msg, wp, lp):
                try:
                    if msg == 0x0233:                           # WM_DROPFILES
                        paths = []
                        try:
                            for i in range(query(wp, 0xFFFFFFFF, None, 0)):
                                n = query(wp, i, None, 0)
                                buf = ctypes.create_unicode_buffer(n + 1)
                                query(wp, i, buf, n + 1)
                                paths.append(buf.value)
                        finally:
                            finish(wp)
                        if paths:
                            widget.after(50, lambda: run(paths))   # never work inside the message itself
                        return 0
                except Exception:  # noqa: BLE001
                    import traceback
                    _crash_log("drop hook failed:\n" + traceback.format_exc())
                    return 0
                return call(old, h, msg, wp, lp)

            widget._drop_proc = WNDPROC(proc)                   # keep it alive as long as the window
            put(hwnd, -4, ctypes.cast(widget._drop_proc, ctypes.c_void_p))
            accept(hwnd, 1)
            try:                                                # also when the app runs as administrator
                flt = user32.ChangeWindowMessageFilterEx
                flt.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p]
                for msg in (0x0233, 0x0049, 0x004A):
                    flt(hwnd, msg, 1, None)
            except Exception:  # noqa: BLE001
                pass
            return True
        except Exception:  # noqa: BLE001
            import traceback
            _crash_log("could not enable file drop:\n" + traceback.format_exc())
            return False
    try:
        from tkinterdnd2 import TkinterDnD, DND_FILES
        root = widget.winfo_toplevel()
        TkinterDnD._require(root)
        widget.drop_target_register(DND_FILES)
        widget.dnd_bind("<<Drop>>", lambda e: callback(list(root.tk.splitlist(e.data))))
        return True
    except Exception:  # noqa: BLE001
        return False


class AddMacroDialog(tk.Toplevel):
    """The + button: create a new macro, or add a .ymir / .rec file by dropping it in here (or
    with Browse). A .ymir is stored in Custom-Macros, a .rec in Recordings, then it is picked."""

    def __init__(self, parent, app, on_create):
        super().__init__(parent)
        self.sw, self.app, self.on_create = parent, app, on_create
        self.packs, self.confirm = [], None     # packs waiting for a yes / no
        sw = parent
        self.title("Add a macro")
        try:
            self.iconbitmap(asset_path(ICON_FILE))
        except (tk.TclError, OSError):
            pass
        self.configure(bg=App.BG)
        self.resizable(False, False)
        self.transient(sw)
        self.attributes("-topmost", True)

        body = tk.Frame(self, bg=App.BG)
        body.pack(fill="both", expand=True, padx=S(18), pady=S(16))
        tk.Label(body, text="Add a macro", font=(App.FONT, 13, "bold"), fg=App.TEXT,
                 bg=App.BG, anchor="w").pack(fill="x")
        tk.Label(body, text="Make your own, or bring one in.", font=(App.FONT, 9), fg=App.SUB,
                 bg=App.BG, anchor="w").pack(fill="x", pady=(0, S(12)))

        self.make_option(body, "Create a macro",
                         "Write it as a script, or record yourself doing it once.",
                         self.create).pack(fill="x")

        tk.Label(body, text="OR ADD A FILE", font=(App.FONT, 8, "bold"), fg=App.SUB, bg=App.BG,
                 anchor="w").pack(fill="x", pady=(S(14), S(6)))
        self.zone = ScaledCanvas(body, width=380, height=120, bg=App.CARD, highlightthickness=0,
                              bd=0, cursor="hand2")
        self.zone.pack(fill="x")
        self.zone_state = "idle"
        self.zone_text = "Drop a .ymir, .rec or .ymirpack file"
        self.zone_sub = "or click to browse"
        self.zone.bind("<Configure>", lambda _e: self.draw_zone())
        self.zone.bind("<Button-1>", lambda _e: self.browse())
        self.zone.bind("<Enter>", lambda _e: self.set_zone("hover"))
        self.zone.bind("<Leave>", lambda _e: self.set_zone("idle"))
        self.files_note = tk.Label(body, text=".ymir files are saved in Documents/ymir/Custom-Macros, "
                            ".rec recordings in Documents/ymir/Recordings.",
                 font=(App.FONT, 8), fg=App.SUB, bg=App.BG, anchor="w", justify="left",
                 wraplength=S(380))
        self.files_note.pack(fill="x", pady=(S(8), 0))

        self.update_idletasks()
        w, h = S(420), self.winfo_reqheight()
        x = sw.winfo_x() + max(0, (sw.winfo_width() - w) // 2)
        y = sw.winfo_y() + 60
        self.geometry(f"{w}x{h}+{x}+{y}")
        remember_window(self, "add_macro", keep=("x", "y"))
        try:
            style_title_bar(self, App.BG)
        except Exception:  # noqa: BLE001
            pass
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.bind("<Escape>", lambda _e: self.destroy())
        if not enable_file_drop(self, self.dropped):
            self.zone_text = "Click to choose a macro file"
            self.zone_sub = "(dragging files in is not available on this system)"
        self.draw_zone()
        self.lift()
        self.focus_force()

    # ----- pieces -----
    def make_option(self, parent, title, sub, command):
        box = tk.Frame(parent, bg=App.CARD, highlightthickness=1, highlightbackground=App.FIELD_EDGE,
                       cursor="hand2")
        t = tk.Label(box, text=title, font=(App.FONT, 10, "bold"), fg=App.TEXT, bg=App.CARD,
                     anchor="w", cursor="hand2")
        t.pack(fill="x", padx=S(14), pady=(S(10), 0))
        d = tk.Label(box, text=sub, font=(App.FONT, 9), fg=App.SUB, bg=App.CARD, anchor="w",
                     justify="left", wraplength=S(350), cursor="hand2")
        d.pack(fill="x", padx=S(14), pady=(0, S(10)))

        def tint(on):
            colour = App.FIELD_HOVER if on else App.CARD
            for w in (box, t, d):
                w.configure(bg=colour)
            box.configure(highlightbackground=App.ACCENT_LINE if on else App.FIELD_EDGE)
        for w in (box, t, d):
            w.bind("<Enter>", lambda _e: tint(True))
            w.bind("<Leave>", lambda _e: tint(False))
            w.bind("<Button-1>", lambda _e: command())
        return box

    def set_zone(self, state):
        if self.zone_state in ("idle", "hover"):     # a result (ok / bad) stays until it resets
            self.zone_state = state
            self.draw_zone()

    def draw_zone(self):
        c = self.zone
        c.delete("all")
        w, h = max(c.winfo_width(), 100), max(c.winfo_height(), 60)
        hot = self.zone_state in ("hover", "ok")
        colour = App.ACCENT_LINE if hot else App.FIELD_EDGE
        if self.zone_state == "bad":
            colour = "#ef4444"
        c.create_rectangle(1, 1, w - 2, h - 2, outline=colour, dash=(5, 4), width=2,
                           fill=App.FIELD_HOVER if hot else App.CARD)
        c.create_text(w / 2, h / 2 - 10, text=self.zone_text, fill=App.TEXT,
                      font=(App.FONT, 10, "bold"), width=w - 30, justify="center")
        c.create_text(w / 2, h / 2 + 14, text=self.zone_sub, fill=App.SUB,
                      font=(App.FONT, 9), width=w - 30, justify="center")

    def flash(self, state, text, sub, then_close=False):
        self.zone_state, self.zone_text, self.zone_sub = state, text, sub
        self.draw_zone()
        if then_close:
            self.after(900, self.destroy)
        else:
            self.after(2200, self.reset_zone)

    def reset_zone(self):
        try:
            self.zone_state = "idle"
            self.zone_text = "Drop a .ymir, .rec or .ymirpack file"
            self.zone_sub = "or click to browse"
            self.draw_zone()
        except tk.TclError:
            pass

    # ----- the yes / no for a pack, in this window -----
    def ask_pack(self, path):
        self.packs.append(path)
        if self.confirm is None:
            self.next_pack()

    def next_pack(self):
        if self.confirm is not None:
            self.confirm.destroy()
            self.confirm = None
        while self.packs:
            path = self.packs[0]
            try:
                name, details, warning = self.app.pack_summary(path)
                break
            except Exception as e:  # noqa: BLE001
                self.packs.pop(0)
                self.app.add_log(f"Error: could not add {os.path.basename(path)}: {e}")
                self.flash("bad", "Nothing was added", "See the log for what went wrong.")
        else:
            self.zone.pack(fill="x", before=self.files_note)
            self.fit()
            return
        self.zone.pack_forget()
        box = self.confirm = tk.Frame(self.files_note.master, bg=App.CARD, highlightthickness=1,
                                      highlightbackground=App.ACCENT_LINE)
        box.pack(fill="x", before=self.files_note)
        for text, font, colour, gap in ((f"Add {name}?", (App.FONT, 11, "bold"), App.TEXT, 12),
                                        (details, (App.FONT, 9), App.TEXT, 4),
                                        (warning, (App.FONT, 8), App.SUB, 8)):
            tk.Label(box, text=text, font=font, fg=colour, bg=App.CARD, anchor="w", justify="left",
                     wraplength=S(350)).pack(fill="x", padx=S(14), pady=(gap, 0))
        row = tk.Frame(box, bg=App.CARD)
        row.pack(fill="x", padx=S(14), pady=S(12))
        for text, yes, bg, fg in (("Yes, add it", True, App.ACCENT_BG, App.ACCENT_TEXT),
                                  ("No", False, App.FIELD_HOVER, App.TEXT)):
            tk.Button(row, text=text, font=(App.FONT, 10, "bold"), bg=bg, fg=fg, activebackground=bg,
                      activeforeground=fg, relief="flat", bd=0, padx=S(18), pady=S(5), cursor="hand2",
                      command=lambda yes=yes: self.answer(yes)).pack(side="left", padx=(0, S(8)))
        self.fit()

    def answer(self, yes):
        if not self.packs:
            return
        path = self.packs.pop(0)
        ok = yes and self.app.add_pack_file(path)
        more = bool(self.packs)
        self.next_pack()
        if yes and ok and not more:
            self.flash("ok", "Added!", "It is picked now.", then_close=True)
        elif yes and not ok:
            self.flash("bad", "Nothing was added", "See the log for what went wrong.")

    def fit(self):
        self.update_idletasks()
        self.geometry(f"{S(420)}x{self.winfo_reqheight()}")

    # ----- actions -----
    def create(self):
        cb = self.on_create
        self.destroy()
        cb()

    def browse(self):
        paths = filedialog.askopenfilenames(
            parent=self, title="Add a macro",
            filetypes=[("Macros and recordings", "*.ymir *.rec *.ymirpack"), ("Macro", "*.ymir"),
                       ("Macro pack", "*.ymirpack"),
                       ("TinyTask recording", "*.rec"), ("All files", "*.*")])
        if paths:
            self.dropped(list(paths))

    def dropped(self, paths):
        try:
            added, bad = self.app.add_macro_files(paths)
        except Exception as e:  # noqa: BLE001
            self.flash("bad", "That didn't work", f"{type(e).__name__}: {e}")
            return
        if self.packs:          # the question is showing: stay open
            return
        if not (added or bad):
            return
        if added and not bad:
            self.flash("ok", "Added!" if added == 1 else f"Added {added} files", "It is picked now.",
                       then_close=True)
        elif added:
            self.flash("ok", f"Added {added}, skipped {bad}", "See the log for the skipped ones.",
                       then_close=True)
        else:
            self.flash("bad", "Nothing was added",
                       "See the log for what went wrong.")


def _set_macro_name(text, name):
    """The text of a .ymir with its `name:` line set to `name` (the line is added when missing)."""
    out, done = [], False
    for line in text.splitlines():
        m = MACRO_HEADER_RE.match(line.strip())
        if m and m.group(1).lower() == "name" and not done:
            out.append(f"name: {name}")
            done = True
            continue
        out.append(line)
    if not done:
        out.insert(0, f"name: {name}")
    return "\n".join(out).rstrip() + "\n"


class ManageMacrosWindow(tk.Toplevel):
    """The list button: every macro (.ymir and .rec) in one list. The name is editable right there
    (Enter or clicking away saves it), the pencil opens the macro editor, the red bin deletes it."""
    RED, RED_HOT = "#ef4444", "#ff8a8a"
    ROW_H = 50

    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.rows = []              # [{key, frame, entry, var, kind}]
        self.title("Your macros")
        try:
            self.iconbitmap(asset_path(ICON_FILE))
        except (tk.TclError, OSError):
            pass
        self.configure(bg=App.BG)
        self.transient(parent)
        self.attributes("-topmost", True)
        self.resizable(False, False)

        body = tk.Frame(self, bg=App.BG)
        body.pack(fill="both", expand=True, padx=S(16), pady=S(14))
        tk.Label(body, text="Your macros", font=(App.FONT, 13, "bold"), fg=App.TEXT, bg=App.BG,
                 anchor="w").pack(fill="x")
        tk.Label(body, text="Click a name to rename it. The pencil edits, the bin deletes.",
                 font=(App.FONT, 9), fg=App.SUB, bg=App.BG, anchor="w").pack(fill="x", pady=(0, S(10)))

        n = len(family_items())
        h = max(self.ROW_H * 2, min(self.ROW_H * max(n, 1), 360))
        wrap = tk.Frame(body, bg=App.BG)
        wrap.pack(fill="both", expand=True)
        self.cv = ScaledCanvas(wrap, width=540, height=h, bg=App.BG, highlightthickness=0, bd=0)
        self.cv.pack(side="left", fill="both", expand=True)
        self.list = tk.Frame(self.cv, bg=App.BG)
        self.cv.create_window(0, 0, window=self.list, anchor="nw", tags="inner")
        self.list.bind("<Configure>", lambda _e: self.cv.configure(scrollregion=self.cv.bbox("all")))
        self.cv.bind("<Configure>", lambda e: self.cv.itemconfigure("inner", width=e.width))
        self.cv.bind("<MouseWheel>", self.wheel)
        self.list.bind("<MouseWheel>", self.wheel)

        self.status = tk.Label(body, text="", font=(App.FONT, 9), fg=App.SUB, bg=App.BG, anchor="w",
                               wraplength=S(540), justify="left")
        self.status.pack(fill="x", pady=(S(8), 0))
        bar = tk.Frame(body, bg=App.BG)
        bar.pack(fill="x", pady=(S(10), 0))
        done = self.app_button(bar, "Done", self.destroy)
        done.pack(side="right")

        self.fill()
        self.update_idletasks()
        w, hh = S(580), self.winfo_reqheight()
        x = parent.winfo_x() + max(0, (parent.winfo_width() - w) // 2)
        y = parent.winfo_y() + 50
        self.geometry(f"{w}x{hh}+{x}+{y}")
        remember_window(self, "macro_list", keep=("x", "y"))
        try:
            style_title_bar(self, App.BG)
        except Exception:  # noqa: BLE001
            pass
        self.bind("<Escape>", lambda _e: self.destroy())
        self.lift()
        self.focus_force()

    # ----- pieces -----
    def app_button(self, parent, text, command):
        b = tk.Label(parent, text=text, font=(App.FONT, 9, "bold"), fg=App.ACCENT_TEXT, bg=App.ACCENT_BG,
                     padx=S(16), pady=S(6), cursor="hand2", highlightthickness=1,
                     highlightbackground=App.ACCENT_BG)
        b.bind("<Button-1>", lambda _e: command())
        b.bind("<Enter>", lambda _e: b.configure(bg=App.ACCENT_BG_HOVER, highlightbackground=App.ACCENT_LINE))
        b.bind("<Leave>", lambda _e: b.configure(bg=App.ACCENT_BG, highlightbackground=App.ACCENT_BG))
        return b

    def wheel(self, e):
        if self.list.winfo_reqheight() > self.cv.winfo_height():
            self.cv.yview_scroll(-1 if e.delta > 0 else 1, "units")

    def say(self, text, error=False):
        try:
            self.status.configure(text=text, fg="#ef4444" if error else App.SUB)
        except tk.TclError:                     # the window is closing
            pass

    def icon_button(self, parent, kind, color, hot, command, enabled=True):
        cv = ScaledCanvas(parent, width=34, height=30, bg=App.CARD, highlightthickness=0, bd=0,
                       cursor="hand2" if enabled else "arrow")
        scale = icon_scale(self)

        def draw(on=False):
            cv.delete("all")
            c = (hot if on else color) if enabled else App.FIELD_EDGE
            photo = glyph_icon(kind, c, round(17 * scale))
            if photo is not None:
                cv._photo = photo
                cv.create_image(17, 15, image=photo)
        draw()
        cv.bind("<Enter>", lambda _e: draw(True))
        cv.bind("<Leave>", lambda _e: draw(False))
        cv.bind("<Button-1>", lambda _e: command())
        return cv

    def fill(self):
        for w in self.list.winfo_children():
            w.destroy()
        self.rows = []
        items = [(k, n, t) for k, n, _f in list_custom_macros() for t in ("ymir",)]
        items += [(k, n, t) for k, n, _f in list_rec_macros() for t in ("rec",)]
        if not items:
            tk.Label(self.list, text="No macros yet. Press + to make or add one.",
                     font=(App.FONT, 10), fg=App.SUB, bg=App.BG, pady=S(24)).pack(fill="x")
            return
        for key, name, kind in items:
            self.add_row(key, name, kind)

    def add_row(self, key, name, kind):
        row = tk.Frame(self.list, bg=App.CARD, highlightthickness=1, highlightbackground=App.FIELD_EDGE)
        row.pack(fill="x", pady=(0, S(6)))
        # laid out like the dropdown: the file-type tag first, then the name, then the author
        shown = "fisch" if kind == "ymir" and custom_macro_is_fisch(key) else kind
        ModernDropdown.make_tag(ModernDropdown, row, shown, App.CARD, padx=(S(12), 0))
        if is_builtin(key):         # no rename / share / edit / delete
            tk.Label(row, text=name, font=(App.FONT, 10), fg=App.TEXT, bg=App.CARD).pack(
                side="left", pady=S(14), padx=(S(10), 0))
            tk.Label(row, text="built in", font=(App.FONT, 8), fg=App.SUB, bg=App.CARD).pack(
                side="left", padx=(S(8), 0))
            for w in [row] + row.winfo_children():
                w.bind("<MouseWheel>", self.wheel)
            self.rows.append({"key": key, "frame": row})
            return

        var = tk.StringVar(value=name)
        entry = tk.Entry(row, textvariable=var, font=(App.FONT, 10), fg=App.TEXT, bg=App.FIELD,
                         insertbackground=App.TEXT, relief="flat", highlightthickness=1,
                         highlightbackground=App.FIELD_EDGE, highlightcolor=App.ACCENT)
        entry.pack(side="left", fill="x", expand=True, ipady=S(4), pady=S(10), padx=(S(10), 0))
        by = custom_macro_author(key) if kind == "ymir" else ""
        if by:
            tk.Label(row, text="by " + (by if len(by) <= 16 else by[:15].rstrip() + "\u2026"),
                     font=(App.FONT, 8), fg=App.SUB, bg=App.CARD).pack(side="left", padx=(S(8), 0))

        rec = {"key": key, "frame": row, "entry": entry, "var": var, "kind": kind, "name": name}
        if kind == "ymir":
            b = self.app_button(row, "Share", lambda r=rec: self.share(r))
            b.configure(padx=S(8), pady=S(3))
            b.pack(side="left", padx=(S(6), 0))
        edit = self.icon_button(row, "edit", ModernDropdown.ACCENT, "#7fb0ff",
                                lambda r=rec: self.edit(r), enabled=(kind == "ymir"))
        edit.pack(side="left", padx=(S(2), 0))
        trash = self.icon_button(row, "trash", self.RED, self.RED_HOT, lambda r=rec: self.delete(r))
        trash.pack(side="left", padx=(0, S(8)))
        entry.bind("<Return>", lambda _e, r=rec: (self.rename(r), self.focus_set()))
        entry.bind("<FocusOut>", lambda _e, r=rec: self.rename(r))
        entry.bind("<Escape>", lambda _e, r=rec: (r["var"].set(r["name"]), self.focus_set()) and "break")
        for w in (row, entry):
            w.bind("<MouseWheel>", self.wheel)
        self.rows.append(rec)

    # ----- actions -----
    def find(self, key):
        return next((r for r in self.rows if r["key"] == key), None)

    def share(self, rec):
        dest = filedialog.asksaveasfilename(
            parent=self, title="Share macro", defaultextension=PACK_EXT,
            initialfile=os.path.splitext(custom_filename(rec["key"]))[0] + PACK_EXT,
            filetypes=[("Macro pack", "*.ymirpack")])
        if not dest:
            return
        try:
            files = export_pack(rec["key"], dest)
        except Exception as e:  # noqa: BLE001
            self.say(f"Could not share: {e}", error=True)
            return
        self.say(f"Saved {os.path.basename(dest)} with the script and {len(files)} other file(s). "
                 "Send that one file.")

    def edit(self, rec):
        if rec["kind"] != "ymir":
            self.say("Recordings can't be edited here - rename or delete them instead.")
            return
        key = rec["key"]
        self.destroy()
        self.app._open_editor(key)

    def rename(self, rec):
        new = rec["var"].get().strip()
        if not new or new == rec["name"]:
            rec["var"].set(rec["name"])
            return
        try:
            if rec["kind"] == "ymir":
                new_key = self.rename_ymir(rec, new)
            else:
                new_key = self.rename_rec(rec, new)
        except OSError as e:
            rec["var"].set(rec["name"])
            self.say(f"Could not rename: {e}", error=True)
            return
        if new_key is None:                     # refused (name already used): the message is shown
            rec["var"].set(rec["name"])
            return
        picked = settings["family"] == rec["key"]
        if new_key != rec["key"]:
            move_config_data(rec["key"], new_key)
        rec["key"], rec["name"] = new_key, new
        self.say(f"Renamed to {new}")
        self.app.macros_changed(new_key if picked else None)

    def rename_ymir(self, rec, new):
        old_key = rec["key"]
        old_path = custom_path(old_key)
        fname = safe_macro_filename(new)
        path = os.path.join(custom_dir(), fname)
        if os.path.exists(path) and os.path.abspath(path) != os.path.abspath(old_path):
            self.say(f"A macro file called {fname} already exists - pick another name.", error=True)
            return None
        with open(old_path, "r", encoding="utf-8-sig") as fh:
            text = fh.read()
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(_set_macro_name(text, new))
        os.replace(tmp, path)                   # never leaves a half-written file behind
        if os.path.abspath(path) != os.path.abspath(old_path) and os.path.isfile(old_path):
            os.remove(old_path)
        move_pack(old_path, path)
        return CUSTOM_PREFIX + fname

    def rename_rec(self, rec, new):
        old_path = rec_path(rec["key"])
        base = safe_rec_name(new)
        if not base:
            self.say("That name can't be used for a file.", error=True)
            return None
        fname = base + REC_EXT
        path = os.path.join(os.path.dirname(old_path), fname)
        if os.path.exists(path) and os.path.abspath(path) != os.path.abspath(old_path):
            self.say(f"A recording called {fname} already exists - pick another name.", error=True)
            return None
        os.replace(old_path, path)
        return REC_PREFIX + fname

    def delete(self, rec):
        name = rec["var"].get().strip() or rec["name"]
        what = ("The .ymir file (with its guide and pictures)" if rec["kind"] == "ymir"
                else "The .rec file")
        if not messagebox.askyesno("ymir", f"Delete '{name}'?\n{what} is removed for good.", parent=self):
            return
        path = custom_path(rec["key"]) if rec["kind"] == "ymir" else rec_path(rec["key"])
        try:
            os.remove(path)
            if rec["kind"] == "ymir":
                shutil.rmtree(pack_dir(rec["key"]), ignore_errors=True)
        except OSError as e:
            self.say(f"Could not delete: {e}", error=True)
            return
        was_picked = settings["family"] == rec["key"]
        move_config_data(rec["key"])
        rec["frame"].destroy()
        self.rows.remove(rec)
        self.say(f"Deleted {name}")
        if was_picked:
            items = family_items()
            self.app.macros_changed(items[0][0] if items else "")
        else:
            self.app.macros_changed()
        if not self.rows:
            self.fill()


class MacroEditorWindow(tk.Toplevel):
    """The "+" window: write a macro as a pseudo-script (or record one), check it and save it as a
    .ymir file in Documents/ymir/Custom-Macros."""
    STARTER = ""                # a new macro starts empty

    def __init__(self, settings_win, key=None):
        super().__init__(settings_win)
        prepare_window(self)
        self.sw = settings_win
        self.key = key                          # None = a new macro
        # a built in macro is only a starting point: saving makes a new file and leaves it alone
        self.builtin = key if key and is_builtin(key) else None
        self.orig_file = custom_filename(key) if key and not self.builtin else None
        self.builtin_names = set()      # names the copy may not use (filled by load)
        self.name_fade = None
        self.say_job = None
        self.rec = None
        self.indicator = None
        self.title("ymir - edit macro" if key else "ymir - new macro")
        try:
            self.iconbitmap(asset_path(ICON_FILE))
        except (tk.TclError, OSError):
            pass
        self.configure(bg=App.BG)
        self.transient(settings_win)
        self.attributes("-topmost", True)
        self.minsize(S(520), S(460))
        self.protocol("WM_DELETE_WINDOW", self.close)

        # bottom bar first, so it always stays visible
        bottom = tk.Frame(self, bg=App.BG)
        bottom.pack(side="bottom", fill="x", padx=S(18), pady=(S(8), S(14)))
        tk.Frame(self, bg=App.BORDER, height=S(1)).pack(side="bottom", fill="x", padx=S(18))
        self.note = tk.Label(self, text="", font=(App.FONT, 9), fg=App.SUB, bg=App.BG,
                             anchor="w", justify="left", wraplength=S(480))
        self.note.pack(side="bottom", fill="x", padx=S(18), pady=(0, S(2)))
        self._btn(bottom, "Save", self.save, primary=True).pack(side="right")
        if key and not self.builtin:
            self._btn(bottom, "Delete", self.delete, fg="#f87171").pack(side="right", padx=(0, S(8)))
        self._btn(bottom, "Open folder", self.open_folder).pack(side="left")

        # header card: the name and the author
        card = tk.Frame(self, bg=App.CARD, highlightthickness=1, highlightbackground=App.BORDER)
        card.pack(side="top", fill="x", padx=S(18), pady=(S(16), 0))
        top = tk.Frame(card, bg=App.CARD)
        top.pack(fill="x", padx=S(16), pady=(S(12), S(14)))
        top.columnconfigure(0, weight=3, uniform="head")
        top.columnconfigure(1, weight=1, uniform="head")
        tk.Label(top, text="NAME", font=(App.FONT, 8, "bold"), fg=App.SUB, bg=App.CARD,
                 anchor="w").grid(row=0, column=0, sticky="w")
        tk.Label(top, text="AUTHOR  (optional)", font=(App.FONT, 8, "bold"), fg=App.SUB, bg=App.CARD,
                 anchor="w").grid(row=0, column=1, sticky="w", padx=(S(16), 0))
        self.v_name = tk.StringVar()
        self.name_entry = tk.Entry(top, textvariable=self.v_name, font=(App.FONT, 12, "bold"),
                                   bg=App.LOGBG, fg=App.TEXT, insertbackground=App.TEXT, relief="flat",
                                   highlightthickness=1, highlightbackground=App.BORDER,
                                   highlightcolor=App.ACCENT)
        self.name_entry.grid(row=1, column=0, sticky="ew", ipady=S(6), pady=(S(4), 0))
        self.name_warn = tk.Label(top, text="", font=(App.FONT, 8), fg="#f87171", bg=App.CARD)
        self.name_warn.grid(row=0, column=0, sticky="e")
        self.v_name.trace_add("write", lambda *_a: self.check_name())
        self.v_author = tk.StringVar()
        author = tk.Entry(top, textvariable=self.v_author, font=(App.FONT, 12), bg=App.LOGBG,
                          fg=App.TEXT, insertbackground=App.TEXT, relief="flat", highlightthickness=1,
                          highlightbackground=App.BORDER, highlightcolor=App.ACCENT)
        author.grid(row=1, column=1, sticky="ew", ipady=S(6), pady=(S(4), 0), padx=(S(16), 0))
        hint = tk.Label(author, text="you", font=(App.FONT, 12), fg=App.SUB, bg=App.LOGBG, cursor="xterm")
        hint.place(x=6, rely=0.5, anchor="w")               # the greyed "you" while the box is empty
        hint.bind("<Button-1>", lambda _e: author.focus_set())

        def show_hint(*_):
            if self.v_author.get():
                hint.place_forget()
            else:
                hint.place(x=6, rely=0.5, anchor="w")
        self.v_author.trace_add("write", show_hint)
        tk.Label(top, text="TAG", font=(App.FONT, 8, "bold"), fg=App.SUB, bg=App.CARD,
                 anchor="w").grid(row=2, column=0, sticky="w", pady=(S(10), 0))
        self.v_tag = tk.StringVar(value="None")
        Picker(top, self.v_tag, [("None", "plain .ymir", "ymir"),
                                 ("Fisch", "made for Fisch", "fisch")]).grid(
            row=3, column=0, sticky="w", pady=(S(4), 0))

        # --- tab strip: Script | Blocks | Guide, underlined like a page header; Help on the right ---
        tab_bar = tk.Frame(self, bg=App.BG)
        tab_bar.pack(side="top", fill="x", padx=S(18), pady=(S(12), 0))
        self._active_tab = "blocks"   # start in Blocks mode
        self._tab_btns = {}
        for tid, tlabel, ticon in (("script", "Script", "tab_script"), ("blocks", "Blocks", "tab_blocks"),
                                   ("guide", "Guide", "tab_guide")):
            b = TabButton(tab_bar, tlabel, ticon, lambda t=tid: self._switch_tab(t))
            b.pack(side="left", padx=(0, S(4)))
            self._tab_btns[tid] = b
        self.help_btn = self._help_button(tab_bar)
        self.help_btn.pack(side="right", pady=(0, S(6)))
        tk.Frame(self, bg=App.BORDER, height=S(1)).pack(side="top", fill="x", padx=S(18))
        self._paint_tabs()

        # --- tool bar (script mode tools) ---
        bar = tk.Frame(self, bg=App.BG)
        bar.pack(side="top", fill="x", padx=S(18), pady=(S(6), 0))
        self._bar_frame = bar
        self.rec_btn = self._btn(bar, "Record", self.start_record)
        self.rec_btn.pack(side="left")
        self._btn(bar, "Pick click spot", self.pick_click).pack(side="left", padx=(S(8), 0))
        self._btn(bar, "Check", self.check).pack(side="left", padx=(S(8), 0))
        self._btn(bar, "Tidy", self.tidy).pack(side="left", padx=(S(8), 0))
        self._btn(bar, "Images", lambda: self.sw.open_asset_window("Macros")).pack(
            side="left", padx=(S(8), 0))

        # --- script text editor (shown in "script" tab) ---
        self._script_wrap = tk.Frame(self, bg=App.BG)
        self._script_wrap.pack(side="top", fill="both", expand=True, padx=S(18), pady=(S(4), S(6)))
        self.text = tk.Text(self._script_wrap, font=("Consolas", 10), bg=App.LOGBG, fg=App.TEXT,
                            insertbackground=App.TEXT, relief="flat", undo=True, wrap="none",
                            highlightthickness=1, highlightbackground=App.BORDER,
                            highlightcolor=App.ACCENT, padx=S(8), pady=S(6))
        sb = ttk.Scrollbar(self._script_wrap, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        for tag, opts in self.HL_STYLES.items():
            self.text.tag_configure(tag, **opts)
        self.text.tag_configure("bad", background="#3b1219")
        self.text.tag_raise("bad")
        self.hl_job = None
        self.text.bind("<KeyRelease>", self.on_key_release)
        self.text.bind("<Return>", self.on_return)
        self.text.bind("<Tab>", self.on_tab)
        for seq in ("<Shift-Tab>", "<ISO_Left_Tab>"):
            try:
                self.text.bind(seq, self.on_shift_tab)
            except tk.TclError:
                pass
        self.text.bind("<FocusIn>", self.hl_soon)
        for seq in ("<<Paste>>", "<<Cut>>", "<<Undo>>", "<<Redo>>"):
            self.text.bind(seq, self.hl_soon, add="+")

        # --- block editor panel (default tab) ---
        self._block_wrap = tk.Frame(self, bg=App.BG)
        self._build_block_panel()

        # --- guide editor + preview ---
        self._guide_wrap = tk.Frame(self, bg=App.BG)
        self._build_guide_panel()

        # Blocks is default: hide script UI, show block wrap
        self._bar_frame.pack_forget()
        self._script_wrap.pack_forget()
        self._block_wrap.pack(side="top", fill="both", expand=True, padx=S(14), pady=(S(4), S(6)))

        self.load()
        self.load_guide()
        self.highlight()
        self._populate_blocks()          # fill blocks from freshly loaded text
        self._blocks_src = self.text.get("1.0", "end-1c")
        self._snap = self._state()          # how it looked when it opened: the Close question compares to it
        self.update_idletasks()
        x, y = settings_win.winfo_x() + 30, settings_win.winfo_y() + 30
        x = max(0, min(x, self.winfo_screenwidth() - S(1084)))
        self.geometry(f"{S(1080)}x{S(760)}+{x}+{y}")
        self.minsize(S(940), S(560))
        remember_window(self, "macro_editor")
        style_title_bar(self, App.BG)
        nav_attach(self, "edit macro", settings_win.app)
        reveal_window(self)
        self.lift()
        self.focus_force()

    # ===== tab switcher =====

    def _btn(self, parent, text, command, primary=False, fg=None):
        """A quiet outlined button (a filled one for the main action) - the editor's look."""
        base = App.ACCENT if primary else App.CARD
        hover = App.ACCENT_LINE if primary else App.FIELD_HOVER
        b = tk.Label(parent, text=text, font=(App.FONT, 9, "bold"), padx=S(14), pady=S(5),
                     cursor="hand2", bg=base, fg=(App.BG if primary else (fg or App.TEXT)),
                     highlightthickness=1, highlightbackground=base if primary else App.BORDER)
        b.bind("<Enter>", lambda _e: b.configure(bg=hover))
        b.bind("<Leave>", lambda _e: b.configure(bg=base))
        b.bind("<Button-1>", lambda _e: command())
        return b

    def _help_button(self, parent):
        """The Help button: icon + text in the accent colour, so it is easy to spot."""
        f = tk.Frame(parent, bg=App.ACCENT_BG, cursor="hand2", highlightthickness=1,
                     highlightbackground=App.ACCENT_LINE)
        row = tk.Frame(f, bg=App.ACCENT_BG)
        row.pack(padx=S(14), pady=S(6))
        cv = block_icon(row, "help", 18, App.ACCENT_TEXT, App.ACCENT_BG)
        cv.pack(side="left")
        lbl = tk.Label(row, text="Help", font=(App.FONT, 10, "bold"), fg=App.ACCENT_TEXT,
                       bg=App.ACCENT_BG, padx=S(6))
        lbl.pack(side="left")

        def paint(on):
            col = App.ACCENT_BG_HOVER if on else App.ACCENT_BG
            for w in (f, row, lbl):
                w.configure(bg=col)
            cv.configure(bg=col)
        for w in (f, row, cv, lbl):
            w.configure(cursor="hand2")
            w.bind("<Button-1>", lambda _e: self.open_help())
            w.bind("<Enter>", lambda _e: paint(True))
            w.bind("<Leave>", lambda _e: paint(False))
        return f

    def _paint_tabs(self):
        for t, b in self._tab_btns.items():
            b.set_active(t == self._active_tab)

    # ===== help (guides/syntax_script.md / syntax_blocks.md) =====
    def open_help(self):
        fam = "Script help" if self._active_tab == "script" else "Block help"
        win = getattr(self, "help_win", None)
        try:
            if win is not None and win.winfo_exists():
                if self._active_tab != "guide":
                    win.set_family(fam)
                win.deiconify()
                win.lift()
                return
        except tk.TclError:
            pass
        geo = None
        try:
            self.update_idletasks()
            x = max(0, min(self.winfo_x() + self.winfo_width() - 600,
                           self.winfo_screenwidth() - 600))
            geo = f"580x700+{x}+{self.winfo_y() + 40}"      # first time: beside the editor
        except tk.TclError:
            pass
        self.help_win = HelpWindow(self.sw, fam, self, geo)

    def _help_follow_tab(self):
        win = getattr(self, "help_win", None)
        try:
            if win is not None and win.winfo_exists() and self._active_tab != "guide":
                win.set_family("Script help" if self._active_tab == "script" else "Block help")
        except tk.TclError:
            pass

    def _switch_tab(self, tid):
        if tid == self._active_tab:
            return
        # leave the old tab
        if self._active_tab == "blocks":
            self._flush_blocks_to_text()
            self._blocks_src = self.text.get("1.0", "end-1c")
            self._close_picker()
            self._block_wrap.pack_forget()
        elif self._active_tab == "script":
            self._bar_frame.pack_forget()
            self._script_wrap.pack_forget()
        else:
            self._guide_wrap.pack_forget()
        self._active_tab = tid
        # show the new one
        if tid == "script":
            self._bar_frame.pack(side="top", fill="x", padx=S(18), pady=(S(6), 0))
            self._script_wrap.pack(side="top", fill="both", expand=True, padx=S(18), pady=(S(4), S(6)))
            self.highlight()
            self.minsize(S(520), S(460))
        else:
            if tid == "blocks":
                # (only rebuilt when the script changed, so a visit to Guide keeps the undo history)
                if self.text.get("1.0", "end-1c") != self._blocks_src:
                    self._populate_blocks()
                self._block_wrap.pack(side="top", fill="both", expand=True, padx=S(14), pady=(S(4), S(6)))
            else:
                self._guide_wrap.pack(side="top", fill="both", expand=True, padx=S(18), pady=(S(6), S(6)))
                self.preview_soon()
            self.minsize(S(940), S(560))
        self._paint_tabs()
        self._help_follow_tab()

    # ===== guide tab =====
    # guide.md and pics\ live in the macro's own folder. Nothing is written before Save; pictures
    # added here wait in a temporary folder, so closing without saving leaves nothing behind.
    def _build_guide_panel(self):
        self._guide_stage = None        # temp folder holding pics\ added since the last save
        self._preview_job = None
        self._guide_view = "split"
        bar = tk.Frame(self._guide_wrap, bg=App.BG)
        bar.pack(side="top", fill="x", pady=(0, S(6)))
        for i, (label, command) in enumerate((
                ("Template", self.guide_insert_template),
                ("Add picture", self.guide_add_picture),
                ("Heading", lambda: self.guide_prefix("## ")),
                ("Bold", lambda: self.guide_surround("**")),
                ("List", lambda: self.guide_prefix("- ")))):
            self._btn(bar, label, command).pack(side="left", padx=(8 if i else 0, 0))
        self._view_btns = {}
        seg = tk.Frame(bar, bg=App.BORDER, padx=S(1), pady=S(1))
        seg.pack(side="right")
        for mode, label in (("edit", "Edit"), ("split", "Split"), ("preview", "Preview")):
            b = tk.Label(seg, text=label, font=(App.FONT, 9, "bold"), padx=S(12), pady=S(3),
                         cursor="hand2")
            b.pack(side="left")
            b.bind("<Button-1>", lambda _e, m=mode: self.set_guide_view(m))
            self._view_btns[mode] = b

        body = tk.Frame(self._guide_wrap, bg=App.BG)
        body.pack(side="top", fill="both", expand=True)
        body.rowconfigure(0, weight=1)
        self._guide_body = body
        self._guide_edit = tk.Frame(body, bg=App.BG)
        self.guide_text = tk.Text(self._guide_edit, font=("Consolas", 10), bg=App.LOGBG,
                                  fg=App.TEXT, insertbackground=App.TEXT, relief="flat",
                                  undo=True, wrap="word", width=1, highlightthickness=1,
                                  highlightbackground=App.BORDER, highlightcolor=App.ACCENT,
                                  padx=S(8), pady=S(6))
        sb = ttk.Scrollbar(self._guide_edit, orient="vertical", command=self.guide_text.yview)
        self.guide_text.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.guide_text.pack(side="left", fill="both", expand=True)
        self.guide_text.bind("<<Modified>>", lambda _e: self.preview_soon(), add="+")
        self.guide_text.bind("<KeyRelease>", lambda _e: self.preview_soon(), add="+")
        self.preview = GuidePreview(body, lambda: self.guide_text.get("1.0", "end-1c"),
                                    self.guide_folders)
        self.bind("<Destroy>", self._drop_guide_stage, add="+")
        self.set_guide_view("split")

    def set_guide_view(self, mode):
        self._guide_view = mode
        self._guide_edit.grid_forget()
        self.preview.grid_forget()
        both = mode == "split"
        self._guide_body.columnconfigure(0, weight=1, uniform="guide" if both else "")
        self._guide_body.columnconfigure(1, weight=1 if both else 0,
                                         uniform="guide" if both else "")
        if mode != "preview":
            self._guide_edit.grid(row=0, column=0, sticky="nsew", padx=(0, 5 if both else 0))
        if mode != "edit":
            self.preview.grid(row=0, column=1 if both else 0, sticky="nsew",
                              padx=(5 if both else 0, 0))
            self.preview_soon()
        for m, b in self._view_btns.items():
            b.configure(bg=App.ACCENT_BG if m == mode else App.CARD,
                        fg=App.ACCENT_TEXT if m == mode else App.SUB)

    def preview_soon(self):
        if self._preview_job:
            self.after_cancel(self._preview_job)
        self._preview_job = self.after(300, self.preview_now)

    def preview_now(self):
        self._preview_job = None
        source = self.guide_text.get("1.0", "end-1c")
        if self._active_tab == "guide" and self._guide_view != "edit":
            state = (source, self._guide_view)
            if state != getattr(self, "_previewed", None) or self._preview_dirty:
                self._previewed, self._preview_dirty = state, False
                self.preview.load()

    def guide_folders(self):
        """Where the guide's pictures can be: the ones just added, then the macro's own folder."""
        own = pack_dir(self.key) if self.key else None
        found = [f for f in (self._guide_stage, own) if f]
        return found or [os.path.join(tempfile.gettempdir(), "ymir-no-guide-folder")]

    def load_guide(self):
        self._preview_dirty = False
        md = ""
        self._guide_locked = False      # True: the file exists but can't be read, never touch it
        if self.key:
            path = os.path.join(pack_dir(self.key), "guide.md")
            if os.path.isfile(path):
                try:
                    with open(path, "r", encoding="utf-8-sig") as fh:
                        md = fh.read()
                except (OSError, UnicodeDecodeError) as e:
                    self._guide_locked = True
                    self.say(f"Could not read the guide: {e}", error=True)
        self.guide_text.insert("1.0", md)
        if self._guide_locked:
            self.guide_text.configure(state="disabled")
        self.guide_text.edit_reset()
        self.guide_text.edit_modified(False)

    def guide_insert_template(self):
        if self.guide_text.get("1.0", "end-1c").strip():
            self.say("The template is only for an empty guide.", warn=True)
            return
        self.guide_text.insert("1.0", guide_template(self.v_name.get().strip()))
        self.preview_soon()

    def guide_prefix(self, mark):
        self.guide_text.insert("insert linestart", mark)
        self.guide_text.focus_set()
        self.preview_soon()

    def guide_surround(self, mark):
        t = self.guide_text
        if str(t.cget("state")) == "disabled":
            return
        if t.tag_ranges("sel"):
            first, last = t.index("sel.first"), t.index("sel.last")
            t.insert(last, mark)
            t.insert(first, mark)
        else:
            t.insert("insert", mark + "text" + mark)
        t.focus_set()
        self.preview_soon()

    def guide_add_picture(self):
        if self._guide_locked:
            return
        src = filedialog.askopenfilename(
            parent=self, title="Add a picture to the guide",
            filetypes=[("Pictures", " ".join("*" + e for e in GUIDE_PIC_EXTS))])
        if src:
            self.add_guide_picture_file(src)

    def add_guide_picture_file(self, src):
        stem, ext = os.path.splitext(os.path.basename(src))
        ext = ext.lower()
        if ext not in GUIDE_PIC_EXTS or _read_image(src) is None:
            self.say("That is not a picture the guide can show (png, jpg, bmp, webp).", error=True)
            return
        stem = re.sub(r"[^\w\-]+", "_", stem).strip("_")[:50] or "picture"
        try:
            if self._guide_stage is None:
                self._guide_stage = tempfile.mkdtemp(prefix="ymir-guide-")
            os.makedirs(os.path.join(self._guide_stage, "pics"), exist_ok=True)
            name, n = stem + ext, 2
            while any(os.path.exists(os.path.join(f, "pics", name)) for f in self.guide_folders()):
                name, n = f"{stem}_{n}{ext}", n + 1
            shutil.copyfile(src, os.path.join(self._guide_stage, "pics", name))
        except OSError as e:
            self.say(f"Could not add the picture: {e}", error=True)
            return
        if self.guide_text.index("insert").split(".")[1] != "0":
            self.guide_text.insert("insert", "\n")
        self.guide_text.insert("insert", f"![{os.path.splitext(name)[0]}](pics/{name})\n")
        self.guide_text.see("insert")
        self._preview_dirty = True
        self.preview_soon()

    def save_guide(self, folder):
        """Write guide.md (and the pictures it uses) into the macro's folder. An emptied guide is
        removed; an untouched one is left alone. Raises OSError."""
        if self._guide_locked:
            return
        md = self.guide_text.get("1.0", "end-1c")
        path = os.path.join(folder, "guide.md")
        if not md.strip():
            if self.guide_text.edit_modified() and os.path.isfile(path):
                os.remove(path)
            return
        # pictures first: after a failed save they are still waiting
        if self._guide_stage:
            for ref in guide_picture_refs(md):
                name = os.path.basename(urllib.parse.unquote(ref).replace("\\", "/"))
                staged = os.path.join(self._guide_stage, "pics", name)
                if name and os.path.isfile(staged):
                    os.makedirs(os.path.join(folder, "pics"), exist_ok=True)
                    shutil.copyfile(staged, os.path.join(folder, "pics", name))
        if self.guide_text.edit_modified() or not os.path.isfile(path):
            os.makedirs(folder, exist_ok=True)
            with open(path + ".tmp", "w", encoding="utf-8") as fh:
                fh.write(md.rstrip() + "\n")
            os.replace(path + ".tmp", path)

    def _drop_guide_stage(self, event):
        if event.widget is self and self._guide_stage:
            shutil.rmtree(self._guide_stage, ignore_errors=True)
            self._guide_stage = None

    # ===== block panel builder =====
    # The Blocks tab: every line of the script is a card. if / repeat cards hold the cards below
    # them (down to their 'end'), pictures are picked from a dropdown with thumbnails, and every
    # change can be undone (Ctrl+Z / Ctrl+Y).

    # commands shown in the "Add block" picker, grouped
    BLOCK_PICKER = [
        ("Keyboard", ["press", "doubletap", "hold", "spam", "down", "up"]),
        ("Movement", ["moverel"]),
        ("Mouse", ["click", "spamclick", "mousedown", "mouseup", "move", "imgclick", "reel"]),
        ("Timing", ["wait", "waitgone"]),
        ("Recording", ["rec", "_recimport"]),
        ("Logic", ["initial", "step", "if", "repeat", "listen", "together", "schedule"]),
        ("Output", ["action", "loot", "log", "status", "_comment"]),
        ("Discord", ["discord", "discordshot", "discordembed", "discordgraph"]),
        ("Functions", ["stop", "addrun", "adderror", "resettime", "runsname", "errorsname"]),
    ]

    def _build_block_panel(self):
        """The Blocks tab: tool row on top, the card list below."""
        bw = self._block_wrap
        self._blocks = []
        self._drag_data = {}
        self._picker_win = None
        self._selected_block = None
        self._loading = False
        self._hist, self._hist_i = [], -1
        self._hist_job = None
        self._val_job = None
        self._floating = None
        self.bind("<Button-1>", self._close_floating, add="+")

        top = tk.Frame(bw, bg=App.BG)
        top.pack(side="top", fill="x", pady=(0, S(8)))
        add_btn = tk.Label(top, text="+  Add block", font=(App.FONT, 9, "bold"),
                           fg=App.ACCENT_TEXT, bg=App.ACCENT_BG, padx=S(14), pady=S(6), cursor="hand2")
        add_btn.pack(side="left")
        add_btn.bind("<Button-1>", lambda _e: self._show_picker())
        add_btn.bind("<Enter>", lambda _e: add_btn.configure(bg=App.ACCENT_BG_HOVER))
        add_btn.bind("<Leave>", lambda _e: add_btn.configure(bg=App.ACCENT_BG))
        self._add_action_btn = add_btn
        self._undo_btn = block_icon_button(top, "undo", 20, App.SUB, App.TEXT, App.BG,
                                           self._undo_blocks)
        self._undo_btn.pack(side="left", padx=(S(14), 0))
        self._redo_btn = block_icon_button(top, "redo", 20, App.SUB, App.TEXT, App.BG,
                                           self._redo_blocks)
        self._redo_btn.pack(side="left", padx=(S(8), 0))
        self._count_lbl = tk.Label(top, text="", font=(App.FONT, 9), fg=App.SUB, bg=App.BG)
        self._count_lbl.pack(side="left", padx=(S(14), 0))

        self._block_search_v = tk.StringVar()
        se = tk.Entry(top, textvariable=self._block_search_v, font=(App.FONT, 9),
                      bg=App.LOGBG, fg=App.TEXT, insertbackground=App.TEXT,
                      relief="flat", highlightthickness=1, highlightbackground=App.BORDER,
                      highlightcolor=App.ACCENT, width=20)
        se.pack(side="right", ipady=S(5))
        tk.Label(top, text="find", font=(App.FONT, 8), fg=App.SUB, bg=App.BG).pack(
            side="right", padx=(0, S(6)))
        self._block_search_v.trace_add("write", lambda *_: self._repack_blocks())

        main = tk.Frame(bw, bg=App.BG)
        main.pack(side="top", fill="both", expand=True)
        # the side window: block library, or the settings of the selected block
        self._side = tk.Frame(main, bg=App.CARD, width=S(350), highlightthickness=1,
                              highlightbackground=App.BORDER)
        self._side.pack(side="right", fill="y", padx=(S(10), 0))
        self._side.pack_propagate(False)
        self._side_key, self._side_row, self._side_canvas = None, None, None
        self._lib_open, self._lib_target = False, (None, None)
        self._slots = {}
        list_host = tk.Frame(main, bg=App.BG, highlightthickness=1,
                             highlightbackground=App.BORDER)
        list_host.pack(fill="both", expand=True)
        self._block_canvas = tk.Canvas(list_host, bg=App.BG, highlightthickness=0, bd=0,
                                       yscrollincrement=28)
        vsb = ttk.Scrollbar(list_host, orient="vertical", command=self._block_canvas.yview)
        self._block_canvas.configure(yscrollcommand=vsb.set)
        vsb.pack(side="right", fill="y")
        self._block_canvas.pack(side="left", fill="both", expand=True)
        self._block_inner = tk.Frame(self._block_canvas, bg=App.BG)
        self._block_canvas_win = self._block_canvas.create_window(
            (0, 0), window=self._block_inner, anchor="nw")
        self._block_inner.bind("<Configure>", self._on_block_inner_configure)
        self._block_canvas.bind("<Configure>", self._on_block_canvas_configure)
        self._block_canvas.bind("<Button-1>", lambda _e: self._select(None))
        self._drop_line = tk.Frame(self._block_inner, bg=App.ACCENT, height=S(3))

        self._empty = tk.Frame(self._block_inner, bg=App.BG)
        tk.Label(self._empty, text="No blocks yet", font=(App.FONT, 12, "bold"), fg=App.TEXT,
                 bg=App.BG).pack(pady=(0, S(4)))
        tk.Label(self._empty, text="Pick a block in the side window, or press the + below.",
                 font=(App.FONT, 9), fg=App.SUB, bg=App.BG, wraplength=S(420)).pack()

        # keyboard + wheel (the wheel has to be caught on the window: the cards are full of
        # entries that would swallow it)
        self.bind("<Control-z>", lambda _e: self._key_history(-1))
        self.bind("<Control-y>", lambda _e: self._key_history(1))
        self.bind("<Control-Z>", lambda _e: self._key_history(1))
        self.bind("<Control-d>", lambda _e: self._key_act("dup"))
        self.bind("<Delete>", lambda _e: self._key_act("del"))
        self.bind("<Alt-Up>", lambda _e: self._key_act("up"))
        self.bind("<Alt-Down>", lambda _e: self._key_act("down"))
        self.bind("<MouseWheel>", self._wheel, add="+")
        self.bind("<Button-4>", lambda e: self._wheel(e, -1), add="+")
        self.bind("<Button-5>", lambda e: self._wheel(e, 1), add="+")

    def _open_floating(self, obj):
        """Only one dropdown list is open at a time."""
        old = getattr(self, "_floating", None)
        if old is not None and old is not obj:
            try:
                old.close()
            except tk.TclError:
                pass
        self._floating = obj

    def _close_floating(self, e=None):
        """A click anywhere else closes the open dropdown list."""
        f = getattr(self, "_floating", None)
        if f is None:
            return
        if e is not None and str(e.widget).startswith(str(f)):
            return
        try:
            f.close()
        except tk.TclError:
            pass
        self._floating = None

    def _on_block_inner_configure(self, _e=None):
        cv = self._block_canvas
        self._block_inner.update_idletasks()    # an off-screen list doesn't resize by itself
        need = self._block_inner.winfo_reqheight()
        cv.configure(scrollregion=(0, 0, 1, max(need, cv.winfo_height())))
        if need <= cv.winfo_height():          # everything fits: never stay scrolled past it
            cv.yview_moveto(0)

    def _on_block_canvas_configure(self, e):
        self._block_canvas.itemconfigure(self._block_canvas_win, width=e.width)
        self._on_block_inner_configure()

    def _wheel(self, e, direction=None):
        """Scroll the card list when the mouse is over it."""
        if getattr(self, "_active_tab", "") != "blocks":
            return None
        try:
            w = self.winfo_containing(e.x_root, e.y_root)
        except (KeyError, tk.TclError):
            w = None
        d = direction if direction is not None else (-1 if e.delta > 0 else 1)
        for cv in (self._block_canvas, self._side_canvas):
            if w is not None and cv is not None and str(w).startswith(str(cv)):
                if cv.yview() != (0.0, 1.0):
                    cv.yview_scroll(d * 2, "units")
        return None

    def _typing(self):
        try:
            w = self.focus_get()
        except (KeyError, tk.TclError):
            return False
        return isinstance(w, (tk.Entry, tk.Text, ttk.Entry, ttk.Combobox))

    def _key_act(self, what):
        if self._active_tab != "blocks" or self._typing():
            return
        row = self._selected_block
        if row is None or row not in self._blocks:
            return
        if what == "dup":
            self._duplicate(row)
        elif what == "del":
            self._remove_block(row)
        elif what == "up":
            self._move(row, -1)
        elif what == "down":
            self._move(row, 1)

    def _key_history(self, d):
        if self._active_tab != "blocks":
            return
        try:
            if isinstance(self.focus_get(), tk.Text):
                return
        except (KeyError, tk.TclError):
            pass
        (self._redo_blocks if d > 0 else self._undo_blocks)()

    # ===== text <-> cards =====
    def _text_to_lines(self):
        """The script text without its header lines (name / type / author / description /
        version are owned by the boxes on top and kept by _flush_blocks_to_text)."""
        out = []
        for line in self.text.get("1.0", "end-1c").splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            m = MACRO_HEADER_RE.match(stripped)
            if m and m.group(1).lower() in ("name", "type", "author", "description", "version", "tag"):
                continue
            out.append(stripped)
        return out

    def _make_row(self, cmd, values=None, note="", enabled=True):
        return _MacroBlockRow(self, cmd, values, note, enabled)

    def _lines_to_rows(self, lines):
        """Script lines -> cards (not shown yet). Nothing is lost: a line ymir does not know
        becomes an 'Unknown line' card that keeps its text."""
        rows = []
        for raw in lines:
            text = raw.strip()
            if not text:
                continue
            enabled = True
            m = re.match(r"^#off:\s*(.*)$", text, re.I)
            if m and m.group(1).strip():
                inner = m.group(1).strip()
                body, note = block_split_note(inner)
                word = (body.split() or [""])[0].lower().rstrip("()")
                word = BLOCK_ALIASES.get(word, word)
                if word in BLOCK_SIMPLE_OFFABLE:
                    text, enabled = inner, False
            if text.startswith("#") or text.startswith("//"):
                rows.append(self._make_row("_comment", {"text": text.lstrip("#/ ").strip()}))
                continue
            body, note = block_split_note(text)
            if not body:
                continue
            call = MACRO_CALL_RE.match(body)
            if call:
                cmd, rest = call.group(1).lower(), ""
            else:
                parts = body.split(None, 1)
                cmd = parts[0].lower().rstrip("()")
                rest = parts[1] if len(parts) > 1 else ""
            cmd = BLOCK_ALIASES.get(cmd, cmd)
            known = (cmd in BLOCK_FIELDS and not cmd.startswith("_")) or cmd in MACRO_FUNCS \
                or cmd in ("else", "end")
            if not known or (cmd in ("else", "end") and rest.strip()):
                rows.append(self._make_row("_raw", {"text": text}))
                continue
            rows.append(self._make_row(cmd, block_parse_args(cmd, rest), note, enabled))
        return rows

    def _clear_rows(self):
        for b in self._blocks:
            try:
                b.destroy()
            except tk.TclError:
                pass
        self._blocks = []
        self._selected_block = None

    def _populate_blocks(self):
        self._close_picker()
        self._loading = True
        try:
            self._clear_rows()
            self._blocks = self._lines_to_rows(self._text_to_lines())
            self._repack_blocks()
        finally:
            self._loading = False
        self._hist, self._hist_i = [self._snapshot()], 0
        self._validate_all()

    def _snapshot(self):
        out = []
        for b in self._blocks:
            line = b.to_line()
            if line is not None:
                out.append(line)
        return out

    def _flush_blocks_to_text(self):
        """Cards -> the script text (indented by if / else / repeat), keeping the header lines."""
        lines, level = [], 0
        for b in self._blocks:
            line = b.to_line()
            if line is None:
                continue
            if b.cmd in ("else", "end", "also"):
                level = max(0, level - 1)
            lines.append(MACRO_INDENT * level + line)
            if b.cmd in ("step", "if", "else", "repeat", "initial", "listen", "together", "also", "schedule"):
                level += 1
        new_body = "\n".join(lines) + ("\n" if lines else "")
        old = self.text.get("1.0", "end-1c")
        header_lines = []
        for line in old.splitlines():
            stripped = line.strip()
            m = MACRO_HEADER_RE.match(stripped)
            if m and m.group(1).lower() in ("author", "description", "version"):
                header_lines.append(stripped)
        prefix = "\n".join(header_lines) + ("\n" if header_lines else "")
        self.text.edit_separator()
        self.text.delete("1.0", "end")
        self.text.insert("1.0", prefix + new_body)
        self.text.edit_separator()
        self.text.edit_modified(True)

    # ===== layout: nesting, collapsing, searching =====
    def _repack_blocks(self):
        self._drop_line.pack_forget()
        self._empty.pack_forget()
        for b in self._blocks:
            b.outer.pack_forget()
        for slot in self._slots.values():
            slot.pack_forget()
        q = self._block_search_v.get().lower().strip()
        stack, used = [], set()
        rail = lambda o: _MacroBlockRow.RAIL.get(o.cmd, "#94a3b8")    # noqa: E731
        if not self._blocks:
            self._empty.pack(fill="x", pady=(S(46), S(14)))
        for i, b in enumerate(self._blocks):
            b.problem = ""
            b.unclosed = False
            b.opener = None
            b.in_lane = any(o.cmd == "together" for o in stack)
            cmd = b.cmd
            slot_owners = None          # the containers a "+" slot above this card sits in
            if cmd in BLOCK_OPENERS:
                rails = list(stack)
                hidden = any(o.collapsed for o in stack)
                b.has_else = False
                b.lane_rows = []
                b.open_index = i
                b.span = 0
                stack.append(b)
            elif cmd in ("else", "also"):
                want = "if" if cmd == "else" else "together"
                top = stack[-1] if stack else None
                if top is not None and top.cmd == want and not (cmd == "else" and top.has_else):
                    b.opener = top
                    if cmd == "else":
                        top.has_else = True
                    else:
                        top.lane_rows.append(b)
                    rails = stack[:-1]
                    hidden = any(o.collapsed for o in stack)
                    slot_owners = list(stack)
                else:
                    if cmd == "else" and top is not None and top.cmd == "if":
                        b.problem = "This 'if' already has an 'else' - remove this one."
                    else:
                        b.problem = f"This '{cmd}' has no '{want}' above it - remove it."
                    rails = list(stack)
                    hidden = False
            elif cmd == "end":
                if stack:
                    slot_owners = list(stack)
                    op = stack.pop()
                    b.opener = op
                    op.span = i - op.open_index - 1
                    rails = list(stack)
                    hidden = any(o.collapsed for o in stack)
                else:
                    b.problem = "This 'end' has no block to close above it - remove it."
                    rails = []
                    hidden = False
            else:
                rails = list(stack)
                hidden = any(o.collapsed for o in stack)
            if slot_owners and not q and not any(o.collapsed for o in slot_owners):
                prev = self._blocks[i - 1]
                self._pack_slot(b, [rail(o) for o in slot_owners],
                                prev.cmd in BLOCK_OPENERS + ("else", "also"), slot_owners[-1])
                used.add(b)
            b.set_depth([rail(o) for o in rails])
            b.refresh_structure()
            show = (not hidden) or bool(q)
            if q and q not in b.search_text():
                show = False
            if show:
                b.outer.pack(side="top", fill="x", padx=(S(6), S(6)))
        for o in stack:
            o.unclosed = True
        if not q:
            self._pack_slot(None, [], not self._blocks, None)
            used.add(None)
        for key in [k for k in self._slots if k not in used]:
            self._slots.pop(key).destroy()
        self._on_block_inner_configure()
        self._sync_side()

    # ----- the "+" blocks -----
    def _pack_slot(self, before, colors, empty, owner):
        """A dashed '+' block: click it to add a block right above `before` (None = at the end)."""
        key_look = (tuple(colors), empty, owner.cmd if owner else "")
        slot = self._slots.get(before)
        if slot is None or slot.look != key_look:
            if slot is not None:
                slot.destroy()
            slot = self._slots[before] = self._make_slot(before, colors, empty, owner)
            slot.look = key_look
        slot.pack(side="top", fill="x", padx=(S(6), S(6)))

    def _make_slot(self, before, colors, empty, owner):
        outer = tk.Frame(self._block_inner, bg=App.BG)
        for c in colors:
            tk.Frame(outer, bg=App.BG, width=S(22)).pack(side="left", fill="y")
            tk.Frame(outer, bg=mix_color(c, App.BG, 0.35), width=S(3)).pack(side="left", fill="y")
        if colors:
            tk.Frame(outer, bg=App.BG, width=S(12)).pack(side="left", fill="y")
        accent = colors[-1] if colors else App.ACCENT
        cv = ScaledCanvas(outer, height=56 if empty else 34, width=60, bg=App.BG,
                       highlightthickness=0, bd=0, cursor="hand2")
        cv.pack(side="left", fill="x", expand=True, pady=S(3))
        if owner is None:
            text = "Add a block" if before is None else "Add a block here"
        else:
            name = {"initial": "Initial", "step": "Step", "if": "If", "repeat": "Repeat", "listen": "Listener",
                    "together": "lane"}.get(owner.cmd, "block")
            text = f"Add a block inside this {name}" if empty else "Add block"
        outer.hot = False

        def draw(_e=None):
            w, h = cv.winfo_width(), cv.winfo_height()
            cv.delete("all")
            active = self._lib_open and self._lib_target[1] is before and before is not None
            lit = outer.hot or active
            cv.create_rectangle(1, 1, w - 2, h - 2, dash=() if lit else (5, 4),
                                outline=accent if lit else mix_color(accent, App.BG, 0.5),
                                fill=mix_color(accent, App.BG, 0.86 if lit else 0.95))
            mid, cx = h / 2, 24
            cv.create_oval(cx - 11, mid - 11, cx + 11, mid + 11, outline="",
                           fill=accent if lit else mix_color(accent, App.BG, 0.45))
            for pts in ((cx - 5, mid, cx + 5, mid), (cx, mid - 5, cx, mid + 5)):
                cv.create_line(*pts, fill=App.BG, width=2, capstyle="round")
            cv.create_text(44, mid, text=text, anchor="w", font=(App.FONT, 9, "bold"),
                           fill=App.TEXT if lit else App.SUB)

        def hover(on):
            outer.hot = on
            draw()
        cv.bind("<Configure>", draw)
        cv.bind("<Enter>", lambda _e: hover(True))
        cv.bind("<Leave>", lambda _e: hover(False))
        cv.bind("<Button-1>", lambda _e: self._show_library(before=before))
        outer.redraw = draw
        return outer

    def _toggle_collapse(self, row):
        row.collapsed = not row.collapsed
        self._repack_blocks()

    def _group(self, row):
        """The cards that move / copy / go away together with `row`: just itself, or an if /
        repeat with everything down to its 'end'."""
        if row.cmd not in BLOCK_OPENERS or row not in self._blocks:
            return [row]
        i = self._blocks.index(row)
        depth, out = 0, []
        for b in self._blocks[i:]:
            out.append(b)
            if b.cmd in BLOCK_OPENERS:
                depth += 1
            elif b.cmd == "end":
                depth -= 1
                if depth == 0:
                    break
        return out

    def _opener_index(self, end_idx):
        depth = 0
        for j in range(end_idx, -1, -1):
            c = self._blocks[j].cmd
            if c == "end":
                depth += 1
            elif c in BLOCK_OPENERS:
                depth -= 1
                if depth == 0:
                    return j
        return end_idx

    # ===== selecting / editing the list =====
    def _select(self, row):
        old = self._selected_block
        if old is row and not self._lib_open:
            return
        self._lib_open, self._lib_target = False, (None, None)
        self._selected_block = row
        if old is not None:
            old.set_selected(False)
        if row is not None:
            row.set_selected(True)
        self._sync_side()
        for slot in self._slots.values():
            slot.redraw()

    def _scroll_to(self, row):
        try:
            self._block_canvas.update_idletasks()
            y = row.outer.winfo_y()
            h = row.outer.winfo_height()
            top = self._block_canvas.canvasy(0)
            bottom = top + self._block_canvas.winfo_height()
            total = max(1, self._block_inner.winfo_reqheight())
            if y < top or y + h > bottom:
                self._block_canvas.yview_moveto(max(0.0, (y - 30) / total))
        except tk.TclError:
            pass

    def _add_block_row(self, cmd, rest="", index=None):
        """Kept for older callers: add one card (at the end, or at `index`)."""
        row = self._make_row(cmd, block_parse_args(cmd, rest))
        if index is None:
            self._blocks.append(row)
        else:
            self._blocks.insert(index, row)
        self._repack_blocks()
        self._block_changed(None, now=True)
        return row

    def _insert_rows(self, index, rows, select=None):
        self._blocks[index:index] = rows
        self._repack_blocks()
        self._block_changed(None, now=True)
        if select is not None:
            self._select(select)
            self._scroll_to(select)
            select.focus_first()
            select.flash()

    def _insert_new(self, cmd, anchor=None, index=None, values=None):
        """Add a block after `anchor` (default: the selected card, else the end). After an
        if / repeat / else card that means inside it."""
        if index is None and (anchor is None or anchor not in self._blocks):
            anchor = self._selected_block if self._selected_block in self._blocks else None
        if index is None and anchor is not None and anchor.collapsed:
            anchor.collapsed = False
        if index is not None:
            idx = index
        else:
            idx = self._blocks.index(anchor) + 1 if anchor is not None else len(self._blocks)
        if values is None and cmd == "rec":                 # start with the first recording
            names = [n for _k, n, _f in list_rec_macros()]
            values = {"file": names[0] if names else ""}
        first = self._make_row(cmd, dict(values if values is not None else BLOCK_NEW.get(cmd, {})))
        rows = [first]
        if cmd == "together":                   # two lanes to start with
            rows.append(self._make_row("also", dict(BLOCK_NEW["also"])))
        if cmd in BLOCK_OPENERS:
            rows.append(self._make_row("end"))
        self._insert_rows(idx, rows, select=first)

    def _add_lane(self, row):
        """The '+ Add lane' pill of a together card: another lane, right before its 'end'."""
        grp = self._group(row)
        if row.cmd != "together" or len(grp) < 2:
            return
        if 1 + len(row.lane_rows) >= MACRO_MAX_LANES:
            self.say(f"A together block can run at most {MACRO_MAX_LANES} lanes at once.", warn=True)
            return
        new = self._make_row("also", dict(BLOCK_NEW["also"]))
        self._insert_rows(self._blocks.index(grp[-1]), [new], select=new)

    def _add_else(self, row):
        """The '+ Else' pill of an if card: an else right before the if's 'end'."""
        grp = self._group(row)
        if row.cmd != "if" or len(grp) < 2 or row.has_else:
            return
        idx = self._blocks.index(grp[-1])
        new = self._make_row("else")
        self._insert_rows(idx, [new], select=new)

    def _remove_block(self, row):
        if row.cmd == "end" or row not in self._blocks:
            return
        grp = self._group(row)
        inside = len(grp) - 2
        if row.cmd in BLOCK_OPENERS and inside > 0:
            if not messagebox.askyesno(
                    "ymir", f"Remove this {row.cmd} and the {inside} block(s) inside it?",
                    parent=self):
                return
        for g in grp:
            if g in self._blocks:
                self._blocks.remove(g)
            g.destroy()
        if self._selected_block in grp:
            self._selected_block = None
        self._repack_blocks()
        self._block_changed(None, now=True)

    def _duplicate(self, row):
        if row.cmd in ("else", "end") or row not in self._blocks:
            return
        grp = self._group(row)
        copies = [g.clone() for g in grp]
        idx = self._blocks.index(grp[-1]) + 1
        self._insert_rows(idx, copies, select=copies[0])

    def _move(self, row, d):
        """Move a card (an if / repeat with its insides) one step up or down."""
        if row.cmd in ("else", "end") or row not in self._blocks:
            return
        grp = self._group(row)
        i0 = self._blocks.index(grp[0])
        i1 = i0 + len(grp)
        rest = [b for b in self._blocks if b not in grp]
        if d < 0:
            if i0 == 0:
                return
            prev = self._blocks[i0 - 1]
            dest = self._opener_index(i0 - 1) if prev.cmd == "end" else i0 - 1
        else:
            if i1 >= len(self._blocks):
                return
            nxt = self._blocks[i1]
            end_idx = self._blocks.index(self._group(nxt)[-1]) if nxt.cmd in BLOCK_OPENERS else i1
            dest = end_idx + 1 - len(grp)
        rest[dest:dest] = grp
        self._blocks = rest
        self._repack_blocks()
        self._block_changed(None, now=True)
        self._scroll_to(row)

    # ===== history (undo / redo) and checking =====
    def _block_changed(self, row=None, now=False):
        """Called by every card when something in it changed."""
        if self._loading:
            return
        try:
            self.text.edit_modified(True)
        except tk.TclError:
            return
        for name in ("_hist_job", "_val_job"):
            job = getattr(self, name, None)
            if job:
                try:
                    self.after_cancel(job)
                except tk.TclError:
                    pass
                setattr(self, name, None)
        if now:
            self._push_history()
            self._validate_all()
        else:
            self._hist_job = self.after(700, self._push_history)
            self._val_job = self.after(220, self._validate_all)

    def _push_history(self):
        self._hist_job = None
        try:
            snap = self._snapshot()
        except tk.TclError:
            return
        if self._hist and self._hist[self._hist_i] == snap:
            return
        del self._hist[self._hist_i + 1:]
        self._hist.append(snap)
        if len(self._hist) > 200:
            del self._hist[0]
        self._hist_i = len(self._hist) - 1

    def _restore(self, lines):
        self._loading = True
        try:
            self._clear_rows()
            self._blocks = self._lines_to_rows(lines)
            self._repack_blocks()
        finally:
            self._loading = False
        try:
            self.text.edit_modified(True)
        except tk.TclError:
            return
        self._validate_all()

    def _undo_blocks(self):
        if self._hist_job:                      # an edit that is still waiting: keep it
            self._push_history()
        if self._hist_i > 0:
            self._hist_i -= 1
            self._restore(self._hist[self._hist_i])
            self.say("Undone.", good=True)

    def _redo_blocks(self):
        if self._hist_i < len(self._hist) - 1:
            self._hist_i += 1
            self._restore(self._hist[self._hist_i])
            self.say("Redone.", good=True)

    def _validate_all(self):
        """Show what is wrong (red) or missing (amber) under every card."""
        self._val_job = None
        problems = 0
        shown = 0
        try:
            self._update_timelines()
            for b in self._blocks:
                level = b.refresh_note()
                if level == "error":
                    problems += 1
                if b.cmd not in ("else", "end", "_comment"):
                    shown += 1
            text = f"{shown} block{'s' if shown != 1 else ''}"
            if problems:
                text += f"  -  {problems} to fix"
            self._count_lbl.configure(text=text, fg="#f87171" if problems else App.SUB)
        except tk.TclError:
            pass

    def _update_timelines(self):
        """Parse the cards once and hand every 'together' card the length of its lanes (the bars)
        and every 'also' card how much it overlaps the lane above."""
        owners, lines = [], []
        for b in self._blocks:
            if b.cmd == "together":
                b.set_timeline(None)
            elif b.cmd == "also":
                b.set_lane_info(None)
            line = b.to_line()
            if line is not None:
                owners.append(b)
                lines.append(line)
        if not any(b.cmd == "together" for b in owners):
            return
        try:
            _meta, program, _errors = parse_macro("\n".join(lines))
        except Exception:  # noqa: BLE001
            return

        def walk(nodes):
            for n in nodes:
                if n[0] == "together":
                    row = owners[n[-1] - 1] if 0 < n[-1] <= len(owners) else None
                    if row is not None and row.cmd == "together":
                        info = together_timeline(n)
                        row.set_timeline(info)
                        for k, also_row in enumerate(row.lane_rows):
                            if k + 1 < len(info["lanes"]):
                                above, mine = info["lanes"][k], info["lanes"][k + 1]
                                also_row.set_lane_info({
                                    "above_end": above[0] + above[1], "above_exact": above[2],
                                    "start": mine[0], "length": mine[1]})
                    for lane in n[2]:
                        walk(lane[1])
                elif n[0] == "if":
                    walk(n[2])
                    walk(n[3])
                elif n[0] in ("repeat", "listen", "step", "initial", "schedule"):
                    walk(n[2])
        walk(program)

    # ===== Add block picker =====
    def _close_picker(self):
        """Forget where the library was going to add a block."""
        self._lib_open, self._lib_target = False, (None, None)

    def _picker_where(self):
        anchor, before = self._lib_target
        if before is not None and before in self._blocks:
            op = before.opener
            if op is None:
                return "It goes at the marked spot."
            return f"It goes inside {'the lane' if op.cmd == 'together' else op.label}."
        if anchor is None or anchor not in self._blocks:
            return "It goes at the end of the macro."
        if anchor.cmd in BLOCK_OPENERS or anchor.cmd in ("else", "also"):
            return f"It goes inside {anchor.label}."
        return f"It goes after {anchor.label}."

    def _show_library(self, anchor=None, before=None):
        self._lib_open, self._lib_target = True, (anchor, before)
        if self._selected_block is not None:
            self._selected_block.set_selected(False)
            self._selected_block = None
        self._side_key = None
        self._sync_side()
        for slot in self._slots.values():
            slot.redraw()

    def _show_picker(self, anchor=None):
        self._show_library(anchor=anchor if anchor is not None else self._selected_block)

    # ----- .rec: a REC block, or the recording converted into separate blocks -----
    def open_rec_import(self):
        """'Import .rec' (Add block list): asks which recording and which of the two ways."""
        win = getattr(self, "_rec_import_win", None)
        try:
            if win is not None and win.winfo_exists():
                win.deiconify()
                win.lift()
                win.focus_force()
                return
        except tk.TclError:
            pass
        if self._lib_open:
            self._rec_target = self._lib_target
        else:
            self._rec_target = (self._selected_block, None)
        self._rec_import_win = RecImportWindow(self)

    def _rec_index(self):
        anchor, before = getattr(self, "_rec_target", (None, None))
        if before is not None and before in self._blocks:
            return self._blocks.index(before)
        if anchor is not None and anchor in self._blocks:
            anchor.collapsed = False
            return self._blocks.index(anchor) + 1
        return len(self._blocks)

    def add_rec_import(self, name, mode):
        """mode 'block' = one REC block, 'blocks' = the recording turned into separate blocks."""
        if mode == "block":
            self._insert_new("rec", index=self._rec_index(), values={"file": name})
            self.say("Added a REC block.", good=True)
        else:
            self.convert_rec(name)

    def convert_rec(self, name, replace=None):
        """Turn the recording into separate blocks. replace = the REC card they take the place of."""
        if not name:
            self.say("Choose a recording first.", warn=True)
            return
        try:
            events = read_rec_file(rec_path(REC_PREFIX + name + REC_EXT))
        except RuntimeError as e:
            self.say(str(e), error=True)
            return
        lines, info = rec_to_lines(events, name)
        if len(lines) > 300 and not messagebox.askyesno(
                "ymir", f"This recording becomes {len(lines)} blocks. That is a lot and the editor can "
                        "get slow. Convert it anyway?", parent=self):
            return
        rows = self._lines_to_rows(lines)
        if replace is not None and replace in self._blocks:
            idx = self._blocks.index(replace)
            self._blocks.remove(replace)
            if self._selected_block is replace:
                self._selected_block = None
            replace.destroy()
        else:
            idx = self._rec_index() if getattr(self, "_rec_target", None) else len(self._blocks)
        self._insert_rows(idx, rows, select=rows[0] if rows else None)
        extra = []
        if info["drags"]:
            extra.append(f"{info['drags']} drag(s) became a plain click")
        if info["middle"]:
            extra.append(f"{info['middle']} middle click(s) skipped")
        if info["skipped"]:
            extra.append(f"{len(info['skipped'])} unnamed key(s) skipped")
        self.say(f"Converted into {len(rows)} blocks" + (f" ({'; '.join(extra)})" if extra else "") + ".",
                 good=not extra, warn=bool(extra))

    def _pick(self, cmd):
        if cmd == "_recimport":
            self.open_rec_import()
            return
        anchor, before = self._lib_target
        if before is not None and before in self._blocks:
            self._insert_new(cmd, index=self._blocks.index(before))
        elif anchor is not None and anchor in self._blocks:
            self._insert_new(cmd, anchor)
        else:
            self._insert_new(cmd, index=len(self._blocks))

    def _sync_side(self):
        """Make the side window show what it should: a block's settings, else the library."""
        row = self._selected_block if self._selected_block in self._blocks else None
        if self._lib_target[0] not in self._blocks and self._lib_target[1] not in self._blocks:
            self._lib_target = (None, None)
        key = row if row is not None and not self._lib_open else ("lib", self._lib_target)
        if key == self._side_key:
            return
        self._side_key = key
        self._close_floating()
        if self._side_row is not None:
            self._side_row.drop_inspector()
            self._side_row = None
        for w in self._side.winfo_children():
            w.destroy()
        if key is row:
            self._side_row = row
            self._build_inspector(row)
        else:
            self._build_library()

    def _side_scroller(self, bg):
        host = tk.Frame(self._side, bg=bg)
        host.pack(side="top", fill="both", expand=True)
        cv = tk.Canvas(host, bg=bg, highlightthickness=0, bd=0, yscrollincrement=24)
        bar = ttk.Scrollbar(host, orient="vertical", command=cv.yview)
        cv.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        cv.pack(side="left", fill="both", expand=True)
        inner = tk.Frame(cv, bg=bg)
        win = cv.create_window(0, 0, window=inner, anchor="nw")
        inner.bind("<Configure>", lambda _e: cv.configure(
            scrollregion=(0, 0, 1, max(inner.winfo_reqheight(), cv.winfo_height()))))
        cv.bind("<Configure>", lambda e: cv.itemconfigure(win, width=e.width))
        self._side_canvas = cv
        return inner

    def _build_inspector(self, row):
        side, accent = self._side, row._accent
        tk.Frame(side, bg=accent, height=S(4)).pack(side="top", fill="x")
        head = tk.Frame(side, bg=row._bg)
        head.pack(side="top", fill="x")
        tile = tk.Frame(head, bg=accent)
        tile.pack(side="left", padx=(S(14), S(12)), pady=S(14))
        block_icon(tile, row.cmd, 28, row._bg, accent).pack(padx=S(7), pady=S(7))
        tk.Label(head, text=row.title_lbl.cget("text").title() if row.cap else row.label,
                 font=(App.FONT, 13, "bold"), fg=App.TEXT, bg=row._bg, anchor="w").pack(
            side="left", fill="x", expand=True)

        foot = tk.Frame(side, bg=App.CARD)
        foot.pack(side="bottom", fill="x", padx=S(14), pady=S(10))
        self.sw.flat_button(foot, "Done", lambda: self._select(None)).pack(side="left")
        if row.cmd != "end":
            rm = tk.Label(foot, text="Remove block", font=(App.FONT, 9, "bold"), fg="#f87171",
                          bg=App.CARD, cursor="hand2")
            rm.pack(side="right")
            rm.bind("<Button-1>", lambda _e: self._remove_block(row))

        body = self._side_scroller(App.CARD)
        hint = BLOCK_HINTS.get(row.cmd)
        if hint:
            tk.Label(body, text=hint, font=(App.FONT, 9), fg=App.SUB, bg=App.CARD, anchor="w",
                     justify="left", wraplength=S(300)).pack(fill="x", padx=S(14), pady=(S(12), 0))
        row.build_inspector(body)

    def _build_library(self):
        side = self._side
        head = tk.Frame(side, bg=App.CARD)
        head.pack(side="top", fill="x", padx=S(14), pady=(S(14), 0))
        tk.Label(head, text="Blocks", font=(App.FONT, 13, "bold"), fg=App.TEXT, bg=App.CARD,
                 anchor="w").pack(fill="x")
        tk.Label(head, text=self._picker_where(), font=(App.FONT, 9), fg=App.SUB, bg=App.CARD,
                 anchor="w").pack(fill="x")
        q_var = tk.StringVar()
        q = tk.Entry(side, textvariable=q_var, font=(App.FONT, 10), bg=App.LOGBG, fg=App.TEXT,
                     insertbackground=App.TEXT, relief="flat", highlightthickness=1,
                     highlightbackground=App.BORDER, highlightcolor=App.ACCENT)
        q.pack(side="top", fill="x", padx=S(14), pady=S(10), ipady=S(5))
        tip = tk.Label(side, text="", font=(App.FONT, 9), fg=App.SUB, bg=App.CARD, anchor="nw",
                       justify="left", wraplength=S(316), height=3)
        tip.pack(side="bottom", fill="x", padx=S(14), pady=(S(6), S(8)))
        body = self._side_scroller(App.CARD)
        first = []

        def tile(parent, cmd, col, line):
            family = _MacroBlockRow._CMD_FAMILY.get(cmd, "other")
            bg, acc = _MacroBlockRow._FAMILY_COLORS[family]
            f = tk.Frame(parent, bg=bg, highlightthickness=1, highlightbackground=bg, cursor="hand2")
            f.grid(row=line, column=col, sticky="nsew", padx=S(3), pady=S(3))
            sq = tk.Frame(f, bg=acc)
            sq.pack(side="left", padx=(S(7), S(8)), pady=S(7))
            ic = block_icon(sq, cmd, 18, bg, acc)
            ic.pack(padx=S(4), pady=S(4))
            lbl = tk.Label(f, text=BLOCK_LABELS.get(cmd, cmd), font=(App.FONT, 9, "bold"), fg=App.TEXT,
                           bg=bg, anchor="w", justify="left", wraplength=S(94))
            lbl.pack(side="left", fill="x", expand=True)

            def over(on):
                f.configure(highlightbackground=acc if on else bg)
                if on:
                    tip.configure(text=BLOCK_HINTS.get(cmd, ""))
            f.bind("<Enter>", lambda _e: over(True))
            f.bind("<Leave>", lambda _e: over(False))
            for w in (f, sq, ic, lbl):
                w.bind("<Button-1>", lambda _e: self._pick(cmd))

        def fill():
            for w in body.winfo_children():
                w.destroy()
            first.clear()
            query = q_var.get().strip().lower()
            for category, cmds in self.BLOCK_PICKER:
                found = [c for c in cmds if query in
                         f"{c} {BLOCK_LABELS.get(c, '')} {BLOCK_HINTS.get(c, '')} {category}".lower()]
                if not found:
                    continue
                first.extend(found)
                tk.Label(body, text=category, font=(App.FONT, 9, "bold"), fg=App.SUB, bg=App.CARD,
                         anchor="w").pack(fill="x", padx=S(14), pady=(S(8), S(2)))
                grid = tk.Frame(body, bg=App.CARD)
                grid.pack(fill="x", padx=S(11))
                grid.columnconfigure((0, 1), weight=1, uniform="tile")
                for n, c in enumerate(found):
                    tile(grid, c, n % 2, n // 2)
            if not first:
                tk.Label(body, text="No block matches that.", font=(App.FONT, 9), fg=App.SUB,
                         bg=App.CARD).pack(padx=S(14), pady=S(10), anchor="w")
        fill()
        q_var.trace_add("write", lambda *_: fill())
        q.bind("<Return>", lambda _e: first and self._pick(first[0]))
        q.bind("<Escape>", lambda _e: q_var.set(""))
        if self._lib_open:
            q.focus_set()

    # ===== drag to reorder (an if / repeat moves with everything inside it) =====
    def _drag_start(self, row, event):
        if row.cmd in ("else", "end") or row not in self._blocks:
            return
        grp = self._group(row)
        self._drag_data = {"row": row, "grp": grp, "insert_at": None, "last_at": None}
        for g in grp:
            g.set_dragging(True)
        self._select(row)
        self._ghost_open(row, grp, event)

    def _drag_motion(self, row, event):
        dd = self._drag_data
        if not dd.get("row"):
            return
        ry = event.y_root
        try:
            cy0 = self._block_canvas.winfo_rooty()
            ch = self._block_canvas.winfo_height()
            if ry < cy0 + 26:
                self._block_canvas.yview_scroll(-1, "units")
            elif ry > cy0 + ch - 26:
                self._block_canvas.yview_scroll(1, "units")
        except tk.TclError:
            pass
        grp = dd["grp"]
        insert_at = len(self._blocks)
        for i, b in enumerate(self._blocks):
            if b in grp:
                continue
            try:
                if not b.outer.winfo_ismapped():
                    continue
                mid = b.outer.winfo_rooty() + b.outer.winfo_height() // 2
            except tk.TclError:
                continue
            if ry < mid:
                insert_at = i
                break
        dd["insert_at"] = insert_at
        self._ghost_move(event)
        if dd.get("last_at") != insert_at:           # the line grows each time it jumps to a new gap
            dd["last_at"] = insert_at
            self._animate_drop_line(0)
        self._drop_line.pack_forget()
        if insert_at < len(self._blocks):
            self._drop_line.pack(before=self._blocks[insert_at].outer, fill="x", padx=S(6))
        else:
            self._drop_line.pack(side="top", fill="x", padx=S(6))

    # ----- the small animations of a drag -----
    def _ghost_open(self, row, grp, event):
        """A see-through copy of the card's title that follows the mouse."""
        old_ghost, self._ghost = getattr(self, "_ghost", None), None
        if old_ghost is not None:
            try:
                old_ghost.destroy()
            except tk.TclError:
                pass
        try:
            g = tk.Toplevel(self)
            g.overrideredirect(True)
            g.attributes("-topmost", True)
            g.attributes("-alpha", 0.0)
            g.configure(bg=row._accent)
            inner = tk.Frame(g, bg=row._bg)
            inner.pack(padx=S(1), pady=S(1))
            tile = tk.Frame(inner, bg=row._accent)
            tile.pack(side="left", padx=(S(6), S(8)), pady=S(5))
            block_icon(tile, row.cmd, 18, row._bg, row._accent).pack(padx=S(4), pady=S(4))
            extra = f"   +{len(grp) - 1} inside" if len(grp) > 2 else ""
            tk.Label(inner, text=row.label + extra, font=(App.FONT, 10, "bold"), fg=App.TEXT,
                     bg=row._bg).pack(side="left", padx=(0, S(14)))
            g.geometry(f"+{event.x_root + 16}+{event.y_root + 10}")
            self._ghost = g
            self._ghost_fade(0, 0.9, 4)
        except tk.TclError:
            self._ghost = None

    def _ghost_fade(self, start, end, steps, then=None, n=0):
        g = getattr(self, "_ghost", None)
        if g is None:
            return
        try:
            g.attributes("-alpha", start + (end - start) * n / steps)
            if n < steps:
                g.after(16, lambda: self._ghost_fade(start, end, steps, then, n + 1))
            elif then:
                then()
        except tk.TclError:
            pass

    def _ghost_move(self, event):
        g = getattr(self, "_ghost", None)
        if g is not None:
            try:
                g.geometry(f"+{event.x_root + 16}+{event.y_root + 10}")
            except tk.TclError:
                pass

    def _ghost_close(self):
        """Fade the ghost out and remove it."""
        g = getattr(self, "_ghost", None)
        if g is None:
            return

        def done():
            try:
                g.destroy()
            except tk.TclError:
                pass
            if getattr(self, "_ghost", None) is g:
                self._ghost = None
        self._ghost_fade(0.9, 0.0, 4, then=done)

    def _animate_drop_line(self, n):
        heights = (1, 2, 4, 5, 4)
        try:
            self._drop_line.configure(height=heights[n])
            if n + 1 < len(heights) and self._drag_data.get("row"):
                self.after(18, lambda: self._animate_drop_line(n + 1))
        except tk.TclError:
            pass

    def _drag_end(self, row, _event):
        dd, self._drag_data = self._drag_data, {}
        if not dd.get("row"):
            return
        grp = dd["grp"]
        for g in grp:
            g.set_dragging(False)
        self._drop_line.pack_forget()
        self._ghost_close()
        at = dd.get("insert_at")
        if at is None:
            return
        before = sum(1 for b in self._blocks[:at] if b in grp)
        rest = [b for b in self._blocks if b not in grp]
        dest = at - before
        new = rest[:dest] + grp + rest[dest:]
        if new != self._blocks:
            self._blocks = new
            self._repack_blocks()
            self._block_changed(None, now=True)
            self._scroll_to(row)
            for g in grp:
                g.flash()

    # ----- the Type selector -----
    HEAD_LINES = 2          # name: and type: are written on top of the file by Save / Check

    # ----- syntax highlighting -----
    HL_STYLES = {
        "hl_comment": {"foreground": "#6b7694"},
        "hl_header": {"foreground": "#fbbf24"},
        "hl_cmd": {"foreground": "#60a5fa"},
        "hl_flow": {"foreground": "#c084fc"},
        "hl_key": {"foreground": "#34d399"},
        "hl_num": {"foreground": "#fb923c"},
        "hl_text": {"foreground": "#a5b4cf"},
        "hl_img": {"foreground": "#2dd4bf"},                  # a picture that exists
        "hl_imgbad": {"foreground": "#f87171", "underline": True},   # a picture that is missing
        "hl_arg": {"foreground": "#fda4af"},                  # KEY / SECONDS ... in the docs
        "hl_desc": {"foreground": "#8b97b5"},                 # the docs' descriptions
        "hl_title": {"foreground": "#e2e8f0", "font": ("Consolas", 9, "bold"), "spacing1": 8,
                     "spacing3": 2},
    }
    HL_KEY_CMDS = ("press", "tap", "doubletap", "dtap", "down", "up", "hold", "spam")
    HL_TEXT_CMDS = ("action", "loot", "log", "status", "discord", "discordshot", "discordembed")
    HL_FLOW = ("initial", "step", "repeat", "end", "if", "else", "listen", "together", "also", "schedule")
    HL_COND = ("not", "and", "or")
    HL_CMDS = (HL_KEY_CMDS + HL_TEXT_CMDS
               + ("wait", "sleep", "click", "spamclick", "imgclick", "move", "moverel", "find", "rec", "mousedown", "mouseup", "reel")
               + MACRO_FUNCS + ("waitgone", "discordgraph", "runsname", "errorsname"))
    HL_NUM_RE = re.compile(r"^-?\d+(\.\d+)?(-\d+(\.\d+)?)?$")

    def hl_soon(self, _event=None):
        """Colour the text a moment after the last change (one pass, however fast you type)."""
        if self.hl_job:
            self.after_cancel(self.hl_job)
        self.hl_job = self.after(60, self.highlight)

    def _img_tag(self, word, cache):
        """hl_img when the picture exists, hl_imgbad when it doesn't (None: not a picture name)."""
        name = normalize_image_name(word)
        if name is None:
            return None
        if name not in cache:
            cache[name] = image_exists(name)
        return "hl_img" if cache[name] else "hl_imgbad"

    def _hl_line(self, t, ln, line, cache):
        """Colour one line of code (indentation is just spaces and is skipped)."""
        cut = len(line)
        m = re.search(r"(^|\s)(#(?![0-9a-fA-F]{6}(?:\s|$))|//)", line)    # a comment starts at # or // (after a space)
        if m:
            cut = m.start(2)
            t.tag_add("hl_comment", f"{ln}.{cut}", f"{ln}.{len(line)}")
        code = line[:cut]

        def mark(tag, a, b):
            t.tag_add(tag, f"{ln}.{a}", f"{ln}.{b}")

        h = MACRO_HEADER_RE.match(code.strip())
        if h:
            a = code.index(h.group(1))
            mark("hl_header", a, a + len(h.group(1)) + 1)       # "name:"
            if h.group(1).lower() == "type":
                v = code.index(h.group(2), a + len(h.group(1))) if h.group(2) else -1
                if v >= 0:
                    mark("hl_key" if normalize_macro_type(h.group(2)) else "hl_imgbad", v, v + len(h.group(2)))
            return
        tokens = list(re.finditer(r"\S+", code))
        if not tokens:
            return
        first = tokens[0]
        cmd = first.group().lower()
        if cmd.endswith("()"):
            cmd = cmd[:-2]                              # retry()  ->  retry
        if cmd in self.HL_FLOW:
            mark("hl_flow", first.start(), first.end())
        elif cmd in self.HL_CMDS and cmd != "find":
            mark("hl_cmd", first.start(), first.end())
        else:
            return                                      # unknown command: left plain (Check flags it)
        if cmd in self.HL_TEXT_CMDS:
            if len(tokens) > 1:
                mark("hl_text", tokens[1].start(), len(code.rstrip()))
            return
        prev = ""
        for i, tok in enumerate(tokens[1:]):
            word = tok.group().lower()
            if cmd in ("if", "listen"):
                if word in ("every", "cooldown"):
                    mark("hl_flow", tok.start(), tok.end())
                elif word == "find":
                    mark("hl_cmd", tok.start(), tok.end())
                elif prev == "find":
                    tag = self._img_tag(tok.group(), cache)
                    if tag:
                        mark(tag, tok.start(), tok.end())
                elif word in self.HL_COND:
                    mark("hl_flow", tok.start(), tok.end())
            elif i == 0 and cmd == "imgclick":
                tag = self._img_tag(tok.group(), cache)
                if tag:
                    mark(tag, tok.start(), tok.end())
            elif i == 0 and cmd in self.HL_KEY_CMDS:
                if resolve_macro_key(word):
                    mark("hl_key", tok.start(), tok.end())
            elif word in ("left", "right") and cmd in ("click", "spamclick", "imgclick"):
                mark("hl_key", tok.start(), tok.end())
            elif self.HL_NUM_RE.match(word):
                mark("hl_num", tok.start(), tok.end())
            prev = word

    def highlight(self):
        self.hl_job = None
        t = self.text
        for tag in self.HL_STYLES:
            t.tag_remove(tag, "1.0", "end")
        cache = {}
        for ln, line in enumerate(t.get("1.0", "end-1c").split("\n"), 1):
            self._hl_line(t, ln, line, cache)

    def _first_word(line):
        words = _strip_macro_comment(line).lower().split()
        return words[0] if words else ""

    def on_return(self, _event=None):
        """Enter keeps the indentation of the line above (one level deeper after if / else / repeat)."""
        t = self.text
        before = t.get("insert linestart", "insert")
        indent = re.match(r"[ \t]*", before).group()
        if self._first_word(before) in ("step", "if", "else", "repeat", "initial", "listen", "together", "also", "schedule"):
            indent += MACRO_INDENT
        t.insert("insert", "\n" + indent)
        t.see("insert")
        self.hl_soon()
        return "break"

    def on_tab(self, _event=None):
        self.text.insert("insert", MACRO_INDENT)
        self.hl_soon()
        return "break"

    def on_shift_tab(self, _event=None):
        t = self.text
        ln = t.index("insert").split(".")[0]
        line = t.get(f"{ln}.0", f"{ln}.end")
        cut = len(line) - len(line.lstrip(" "))
        cut = min(cut, len(MACRO_INDENT))
        if cut:
            t.delete(f"{ln}.0", f"{ln}.{cut}")
        self.hl_soon()
        return "break"

    def on_key_release(self, event=None):
        """Typing 'end' / 'else' at the start of an indented line pulls it back one level."""
        t = self.text
        if event is not None and event.keysym in ("d", "D", "e", "E"):
            ln = t.index("insert").split(".")[0]
            line = t.get(f"{ln}.0", f"{ln}.end")
            if (line.strip().lower() in ("end", "else", "also") and line.startswith(MACRO_INDENT)
                    and t.compare("insert", "==", f"{ln}.end")):
                t.delete(f"{ln}.0", f"{ln}.{len(MACRO_INDENT)}")
        self.hl_soon()

    def tidy(self):
        """Indent the whole script by its if / else / repeat blocks."""
        t = self.text
        pos = t.index("insert")
        level, out = 0, []
        for raw in t.get("1.0", "end-1c").split("\n"):
            word = self._first_word(raw)
            if word in ("end", "else", "also"):
                level = max(0, level - 1)
            out.append(MACRO_INDENT * level + raw.strip() if raw.strip() else "")
            if word in ("step", "if", "else", "repeat", "initial", "listen", "together", "also", "schedule"):
                level += 1
        new = "\n".join(out)
        if new != t.get("1.0", "end-1c"):
            t.edit_separator()
            t.delete("1.0", "end")
            t.insert("1.0", new)
            t.edit_separator()
        try:
            t.mark_set("insert", pos)
        except tk.TclError:
            pass
        self.highlight()
        self.say("Indentation fixed.", good=True)

    # ----- file -----
    def load(self):
        body = self.STARTER
        if not self.key:
            self.v_author.set("you")
        _pack["ui"] = pack_dir(self.key) if self.key else ""
        self.bind("<Destroy>", lambda e: _pack.update(ui=None) if e.widget is self else None, add="+")
        if self.key:
            try:
                with open(custom_path(self.key), "r", encoding="utf-8-sig") as fh:
                    raw = fh.read()
            except (OSError, UnicodeDecodeError) as e:
                raw = ""
                self.say(f"Could not read the file: {e}", error=True)
            meta, _prog, _err = parse_macro(raw)
            stem = os.path.splitext(custom_filename(self.key))[0]
            self.v_name.set(meta.get("name") or stem)
            if self.builtin:
                self.builtin_names = {safe_macro_filename(n).lower() for n in (self.v_name.get(), stem)}
                self.say("Built in macro: your changes are saved as a new macro.")
            self.v_author.set(meta.get("author") or "")
            self.v_tag.set("Fisch" if meta.get("tag", "").lower() == "fisch" else "None")
            kept, dropped, dropped_a = [], False, False
            for line in raw.splitlines():
                m = MACRO_HEADER_RE.match(line.strip())
                if m and m.group(1).lower() == "name" and not dropped:
                    dropped = True          # the Name box owns this line
                    continue
                if m and m.group(1).lower() == "author" and not dropped_a:
                    dropped_a = True        # ... and the Author box this one
                    continue
                if m and m.group(1).lower() == "tag":
                    continue                # the Tag dropdown owns this line
                if m and m.group(1).lower() == "type":
                    continue                # old "type: forever / once" - Settings > Repeat does that now
                kept.append(line)
            body = "\n".join(kept).strip("\n") + "\n"
        self.text.insert("1.0", body)
        self.text.edit_reset()
        self.text.edit_modified(False)

    def name_taken(self):
        return safe_macro_filename(self.v_name.get().strip()).lower() in self.builtin_names

    def paint_name(self, t):
        """Name box colours, t = 0 (normal) .. 1 (needs a new name)."""
        edge = mix_color(App.BORDER, "#f87171", t)
        self.name_entry.configure(highlightbackground=edge,
                                  highlightcolor=mix_color(App.ACCENT, "#f87171", t),
                                  bg=mix_color(App.LOGBG, "#f87171", 0.10 * t))

    def flag_name(self, step=1):
        self.name_warn.configure(text="Choose a new name to save a copy")
        steps = 8 if settings.get("animations") else 1
        self.paint_name(min(1.0, step / steps))
        if step < steps:
            self.name_fade = self.after(22, lambda: self.flag_name(step + 1))

    def flicker_name(self, ms=0):
        """No name yet: two soft red pulses, then the box stays red until something is typed."""
        self.name_warn.configure(text="Give the macro a name")
        total = 900
        if not settings.get("animations") or ms >= total:
            self.paint_name(1.0)
            return
        # three swells of 300 ms: the first two fade away again, the last one stays
        wave = (1 - math.cos(math.pi * (ms % 300) / 150)) / 2 if ms < 600 else \
            math.sin(math.pi / 2 * (ms - 600) / 300)
        self.paint_name(wave)
        self.name_fade = self.after(16, lambda: self.flicker_name(ms + 16))

    def check_name(self):
        """Typing a new name clears the red box."""
        if self.name_warn.cget("text") and not self.name_taken():
            if self.name_fade:
                self.after_cancel(self.name_fade)
            self.name_warn.configure(text="")
            self.paint_name(0.0)

    def build_text(self):
        name = self.v_name.get().strip()
        lines = []
        for line in self.text.get("1.0", "end-1c").splitlines():
            m = MACRO_HEADER_RE.match(line.strip())
            if m and m.group(1).lower() in ("name", "type", "author", "tag"):
                continue                    # only the Name / Author boxes set these (no type any more)
            lines.append(line)
        author = " ".join(self.v_author.get().split())
        head = f"name: {name}\n" + (f"author: {author}\n" if author else "")
        head += "tag: fisch\n" if self.v_tag.get() == "Fisch" else ""
        self.HEAD_LINES = head.count("\n")      # so error line numbers match the editor
        return name, head + "\n".join(lines).rstrip() + "\n"

    def save(self):
        if self._active_tab == "blocks":
            self._flush_blocks_to_text()
        name, text = self.build_text()
        if not name:
            self.say("Give the macro a name first.", error=True)
            if self.name_fade:
                self.after_cancel(self.name_fade)
            self.flicker_name()
            self.name_entry.focus_set()
            return
        if self.name_taken():
            if self.name_fade:
                self.after_cancel(self.name_fade)
            self.flag_name()
            self.name_entry.focus_set()
            self.name_entry.select_range(0, "end")
            return
        _meta, _prog, errors = parse_macro(text)
        if errors:
            self.show_errors(errors)
            return
        fname = safe_macro_filename(name)
        path = os.path.join(custom_dir(), fname)
        replacing = False       # another macro's file is being overwritten
        if os.path.exists(path) and fname != self.orig_file:
            if not messagebox.askyesno("ymir", f"{fname} already exists. Replace it?\n"
                                       "Its guide and pictures are replaced too.", parent=self):
                return
            old = os.path.join(custom_dir(), os.path.basename(self.orig_file or ""))
            replacing = not (self.orig_file and os.path.isfile(old) and os.path.samefile(old, path))
        try:
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.write(text)
            os.replace(tmp, path)           # never leaves a half-written file behind
            if replacing:
                shutil.rmtree(os.path.splitext(path)[0], ignore_errors=True)
            if self.orig_file and self.orig_file != fname:      # renamed: remove the old file
                old = os.path.join(custom_dir(), os.path.basename(self.orig_file))
                # (a change of capitals only is the same file on Windows)
                if os.path.isfile(old) and not os.path.samefile(old, path):
                    os.remove(old)
                move_pack(old, path)
            if self.builtin:        # bring its guide and pictures along
                source = pack_dir(self.builtin)
                if os.path.isdir(source):
                    shutil.copytree(source, os.path.splitext(path)[0], dirs_exist_ok=True)
                self.builtin, self.builtin_names = None, set()
            self.orig_file, self.key = fname, CUSTOM_PREFIX + fname     # it exists from here on
            _pack["ui"] = pack_dir(self.key)
            self.save_guide(pack_dir(self.key))
        except OSError as e:
            self.say(f"Could not save: {e}", error=True)
            return
        self.text.edit_modified(False)
        self.sw.macro_saved(CUSTOM_PREFIX + fname)
        self.sw.say(f"Saved {fname} - it is the picked config now", good=True)
        self.destroy()

    def delete(self):
        name = self.v_name.get().strip() or self.orig_file
        if not messagebox.askyesno("ymir", f"Delete '{name}'?\nThe .ymir file is removed for good.",
                                   parent=self):
            return
        try:
            os.remove(custom_path(self.key))
            shutil.rmtree(pack_dir(self.key), ignore_errors=True)
        except OSError as e:
            self.say(f"Could not delete: {e}", error=True)
            return
        self.sw.macro_deleted(self.key)
        self.sw.say(f"Deleted {name}", good=True)
        self.destroy()

    def open_folder(self):
        folder = custom_dir()
        try:
            if IS_WIN:
                os.startfile(folder)    # noqa
            else:
                subprocess.Popen(["open" if IS_MAC else "xdg-open", folder])
        except Exception:  # noqa: BLE001
            self.say(folder)

    def close(self):
        if self.rec is not None:
            return                          # recording: finish that first (the stop key)
        if self._state() != getattr(self, "_snap", None) and not messagebox.askyesno(
                "ymir", "Close without saving your changes?", parent=self):
            return
        fade_close(self)

    def _state(self):
        """Everything the user can change: name, author, the script (as lines, so indentation and
        switching tabs don't count) and the guide."""
        if self._active_tab == "blocks":
            script = [ln for ln in (b.to_line() for b in self._blocks) if ln is not None]
        else:
            script = self._text_to_lines()
        return (self.v_name.get().strip(), " ".join(self.v_author.get().split()), tuple(script),
                self.v_tag.get(), self.guide_text.get("1.0", "end-1c").strip())

    # ----- checking -----
    def show_errors(self, errors):
        if self._active_tab == "guide":
            self._switch_tab("script")          # the problem is in the script: show it
        self.text.tag_remove("bad", "1.0", "end")
        # line numbers of the file = line numbers here + HEAD_LINES (name: / type: are added on top)
        for no, _msg in errors:
            ln = no - self.HEAD_LINES
            if ln >= 1:
                self.text.tag_add("bad", f"{ln}.0", f"{ln}.end+1c")
        no, msg = errors[0]
        more = f"  (+{len(errors) - 1} more)" if len(errors) > 1 else ""
        self.say(f"Line {max(1, no - self.HEAD_LINES)}: {msg}{more}", error=True)
        self.text.see(f"{max(1, no - self.HEAD_LINES)}.0")

    def check(self):
        if self._active_tab == "blocks":
            self._flush_blocks_to_text()
        self.text.tag_remove("bad", "1.0", "end")
        _name, text = self.build_text()
        _meta, prog, errors = parse_macro(text)
        if errors:
            self.show_errors(errors)
        else:
            msg = f"Looks good - {count_macro_nodes(prog)} command(s)."
            missing = [n for n in macro_node_images(prog) if not image_exists(n)]
            if missing:
                self.say(f"{msg} Missing picture(s): {', '.join(missing)} - add them with the "
                         "Images button.", warn=True)
            else:
                self.say(msg, good=True)

    # ----- helpers for the text box -----
    def insert_lines(self, lines):
        if self.text.index("insert").split(".")[1] != "0":
            self.text.insert("insert", "\n")
        self.text.insert("insert", "\n".join(lines) + "\n")
        self.text.see("insert")
        self.highlight()

    def pick_click(self):
        def picked(x, y):
            self.insert_lines([f"click {x} {y}"])
            self.say(f"Added: click {x} {y}", good=True)
            self.deiconify()
            self.lift()
        pick_screen_spot(self, "Click the spot the macro should click   (Esc to cancel)", picked)

    # ----- recording -----
    def start_record(self):
        if running():
            self.say("Stop the macro before recording.", error=True)
            return
        if self.rec is not None:
            return
        self.rec = MacroRecorder(use_binds=False)
        try:
            self.rec.start()
        except Exception as e:  # noqa: BLE001
            self.rec = None
            self.say(f"Could not start recording: {type(e).__name__}: {e}", error=True)
            return
        self.withdraw()
        self._sw_was_shown = self.sw.state() != "withdrawn"
        self.sw.withdraw()                      # nothing of ymir in the way of the game
        ind = tk.Toplevel(self.sw.app.root)
        self.indicator = ind
        ind.overrideredirect(True)
        ind.attributes("-topmost", True)
        ind.configure(bg="#111111", highlightthickness=1, highlightbackground="#ef4444")
        self.ind_label = tk.Label(ind, text="", font=(App.FONT, 11, "bold"), fg="#ffffff",
                                  bg="#111111", padx=S(14), pady=S(8))
        self.ind_label.pack(side="left")
        stop = tk.Label(ind, text="Stop", font=(App.FONT, 10, "bold"), fg="#ffffff", bg="#ef4444",
                        padx=S(12), pady=S(8), cursor="hand2")
        stop.pack(side="left")
        stop.bind("<Button-1>", lambda _e: setattr(self.rec, "stop_requested", True))
        self.ind_label.configure(text="Recording starts in 3 ... switch to the game")
        ind.update_idletasks()
        ml, mt, mw, _mh = macro_monitor_rect(self)
        w, h = ind.winfo_reqwidth() + 60, ind.winfo_reqheight()
        x, y = ml + (mw - w) // 2, mt + 8
        ind.geometry(f"{w}x{h}{x:+d}{y:+d}")
        self.rec.ignore = (x, y, x + w, y + h)
        self.countdown(3)

    def countdown(self, n):
        if self.rec is None:
            return
        if n > 0:
            self.ind_label.configure(text=f"Recording starts in {n} ... switch to the game")
            self.after(1000, lambda: self.countdown(n - 1))
            return
        self.ind_label.configure(text=f"\u25cf REC   press {RECORD_KEY.upper()} to stop")
        self.rec.begin()
        self.poll_record()

    def poll_record(self):
        if self.rec is None:
            return
        if self.rec.stop_requested:
            self.finish_record()
            return
        self.after(80, self.poll_record)

    def finish_record(self):
        rec, self.rec = self.rec, None
        try:
            lines = rec.to_lines()
        finally:
            rec.stop()                          # also binds F8 / F6 / F7 again
        if self.indicator is not None:
            self.indicator.destroy()
            self.indicator = None
        if getattr(self, "_sw_was_shown", True):
            self.sw.deiconify()                 # (with Less windows it stays hidden under the editor)
        self.deiconify()
        self.lift()
        self.focus_force()
        self.sw.app.keep_settings_on_top()
        if not lines:
            self.say("Nothing was recorded - press some keys while it counts as recording.",
                     error=True)
            return
        self.insert_lines(["# recorded " + time.strftime("%Y-%m-%d %H:%M")] + lines)
        extra = ""
        if rec.skipped:
            extra += f" Skipped keys the macro can't press: {', '.join(sorted(rec.skipped))}."
        if not rec.mouse_ok:
            extra += " Mouse clicks can't be recorded on this system."
        self.say(f"Recorded {len(lines)} line(s). Mouse movement is not recorded - "
                 f"use moverel for camera turns.{extra}", good=True)

    def say(self, msg, error=False, good=False, warn=False):
        self.note.configure(text=msg, fg="#f87171" if error else "#34d399" if good
                            else "#fbbf24" if warn else App.SUB)
        if self.say_job:
            self.after_cancel(self.say_job)
            self.say_job = None
        if msg and not error:
            self.say_job = self.after(8000 if not warn else 14000,
                                      lambda: self.note.configure(text=""))


class _MacroBlockRow:
    """One card of the Blocks tab: icon tile, title, the fields right on the card, a note line
    for problems / hints, and small buttons (collapse, disable, copy, up, down, remove)."""

    _FAMILY_COLORS = {
        "keyboard": ("#152034", "#60a5fa"),
        "movement": ("#0f2419", "#34d399"),
        "mouse":    ("#1c1030", "#a78bfa"),
        "timing":   ("#221800", "#fbbf24"),
        "logic":    ("#1a1226", "#c084fc"),
        "loop":     ("#0c2220", "#2dd4bf"),
        "listener": ("#260f1d", "#f472b6"),
        "parallel": ("#241608", "#fb923c"),
        "discord":  ("#141a33", "#818cf8"),
        "output":   ("#0f1f10", "#86efac"),
        "function": ("#101828", "#7dd3fc"),
        "recording": ("#2a1216", "#f87171"),
        "other":    ("#141520", "#94a3b8"),
    }
    _CMD_FAMILY = {
        "press": "keyboard", "doubletap": "keyboard", "hold": "keyboard",
        "down": "keyboard", "up": "keyboard", "spam": "keyboard",
        "moverel": "movement",
        "click": "mouse", "spamclick": "mouse", "move": "mouse", "imgclick": "mouse",
        "mousedown": "mouse", "mouseup": "mouse", "reel": "mouse",
        "wait": "timing",
        "initial": "loop", "repeat": "loop", "listen": "listener", "if": "logic", "else": "logic", "end": "other",
        "together": "parallel", "also": "parallel",
        "discord": "discord", "discordshot": "discord", "discordembed": "discord",
        "log": "output", "status": "output", "_comment": "output",
        "stop": "function", "rec": "recording", "_recimport": "recording",
        "_raw": "other", "step": "logic", "waitgone": "timing", "discordgraph": "discord",
        "schedule": "loop", "addrun": "function", "adderror": "function", "resettime": "function",
        "runsname": "function", "errorsname": "function", "action": "output", "loot": "output",
    }
    RAIL = {"initial": "#60a5fa", "step": "#facc15", "if": "#c084fc", "repeat": "#2dd4bf", "together": "#fb923c",
            "listen": "#f472b6", "schedule": "#2dd4bf"}      # the coloured line left of a container's insides
    DIM = "#5b6478"

    def __init__(self, editor, cmd, values=None, note="", enabled=True):
        self.editor, self.cmd, self.note = editor, cmd, note
        self.label = BLOCK_LABELS.get(cmd, cmd)
        self.cap = cmd in ("else", "end", "also")      # cards that are not dragged on their own
        self.slim = cmd in ("else", "end")             # ... and the thin ones
        self.lane_rows = []
        self.in_lane = False
        self.timeline = None
        self.lane_info = None
        self.tl = None
        self._tl_shown = False
        self.lane_btn = None
        self.enabled = tk.BooleanVar(value=enabled)
        self.collapsed = False
        self.span = 0
        self.open_index = 0
        self.has_else = False
        self.opener = None
        self.problem = ""
        self.unclosed = False
        self.depth = 0
        self.rail_colors = ()
        self._rail_widgets = []
        self._selected = False
        self._dragging = False
        self._level = ""
        self._note_shown = False
        self._else_shown = False
        self.builder = None
        self.first_input = None
        self.fields = self.extra = self.panel_note = None   # live in the side window
        self._added_traces = []
        self._hover = False
        self._chev = None
        self._eye = None

        values = values or {}
        self.vars = {}
        for key, _cap, _kind, _w in BLOCK_FIELDS.get(cmd, []):
            self.vars[key] = tk.StringVar(value=str(values.get(key, "") or ""))
        if cmd in ("if", "listen"):
            self.vars["cond"] = tk.StringVar(value=str(values.get("cond", "") or ""))

        family = self._CMD_FAMILY.get(cmd, "other")
        bg, accent = self._FAMILY_COLORS[family]
        self._bg, self._accent = bg, accent
        cap, slim = self.cap, self.slim

        self.outer = tk.Frame(editor._block_inner, bg=App.BG)
        self.frame = tk.Frame(self.outer, bg=bg, highlightthickness=1,
                              highlightbackground=App.BORDER)
        self.frame.pack(side="left", fill="x", expand=True, pady=S(3))
        tk.Frame(self.frame, bg=accent, width=S(4)).pack(side="left", fill="y")

        # drag handle (the else / end caps are not draggable)
        hw = tk.Frame(self.frame, bg=bg, width=S(22))
        hw.pack(side="left", fill="y", padx=(S(6), 0))
        self._handle = None
        if not cap:
            self._handle = block_icon(hw, "grip", 16, "#4b5563", bg)
            self._handle.configure(cursor="fleur")
            self._handle.pack(expand=True)
            self._handle.bind("<ButtonPress-1>", lambda e: editor._drag_start(self, e))
            self._handle.bind("<B1-Motion>", lambda e: editor._drag_motion(self, e))
            self._handle.bind("<ButtonRelease-1>", lambda e: editor._drag_end(self, e))

        badge = tk.Frame(self.frame, bg=accent)
        badge.pack(side="left", padx=(S(8), S(12)), pady=4 if slim else 10)
        self._badge = badge
        self._icon = block_icon(badge, cmd, 14 if slim else 26, bg, accent)
        self._icon.pack(padx=3 if slim else 7, pady=3 if slim else 7)

        # right side: a chevron; the tool icons appear under the mouse / on the selected card
        right = tk.Frame(self.frame, bg=bg)
        right.pack(side="right", fill="y", padx=(S(4), S(10)))
        self._arrow = block_icon(right, "chev_right", 16, self.DIM, bg)
        self._actions = actions = tk.Frame(right, bg=bg)
        if not slim:
            self._arrow.pack(side="right")
        if cmd in BLOCK_SIMPLE_OFFABLE:
            self._eye = block_icon(actions, "eye_off", 18, self.DIM, bg)
            self._eye.configure(cursor="hand2")
            self._eye.pack(side="left", padx=S(3))
            self._eye.bind("<Button-1>", lambda _e: self.enabled.set(not self.enabled.get()))
        if not cap:
            for name, tip_cmd in (("copy", lambda: editor._duplicate(self)),
                                  ("chev_up", lambda: editor._move(self, -1)),
                                  ("chev_down", lambda: editor._move(self, 1))):
                block_icon_button(actions, name, 18, self.DIM, App.TEXT, bg, tip_cmd).pack(
                    side="left", padx=S(3))
        if cmd != "end":
            block_icon_button(actions, "trash", 18, self.DIM, "#f87171", bg,
                              lambda: editor._remove_block(self)).pack(side="left", padx=S(3))

        # thumbnails of the pictures this block looks for (Click picture / If / Listener / Add loot;
        # a Step only holds other blocks, so it has none)
        self._thumb_box = tk.Frame(self.frame, bg=bg)
        self._thumb_imgs = []
        self._thumb_sig = None

        col = tk.Frame(self.frame, bg=bg)
        col.pack(side="left", fill="both", expand=True, pady=2 if slim else 9)
        self._col = col
        top_line = tk.Frame(col, bg=bg)
        top_line.pack(fill="x")
        if cmd in BLOCK_OPENERS:
            self._chev = block_icon(top_line, "chev_down", 16, self.DIM, bg)
            self._chev.configure(cursor="hand2")
            self._chev.pack(side="left", padx=(0, S(6)))
            self._chev.bind("<Enter>", lambda _e: self._draw_chev(True))
            self._chev.bind("<Leave>", lambda _e: self._draw_chev(False))
            self._chev.bind("<Button-1>", lambda _e: editor._toggle_collapse(self))
        self.title_lbl = tk.Label(top_line, text=self.label, font=(App.FONT, 8 if slim else 11, "bold"),
                                  fg=accent if slim else App.TEXT, bg=bg)
        self.title_lbl.pack(side="left")
        self.span_lbl = tk.Label(top_line, text="", font=(App.FONT, 8), fg=App.SUB, bg=bg)
        self.span_lbl.pack(side="left", padx=(S(8), 0))
        self.else_btn = None
        if cmd == "if":
            self.else_btn = self._pill(top_line, "+ Else", lambda: editor._add_else(self))
        if cmd == "together":
            self.lane_btn = self._pill(top_line, "+ Add lane", lambda: editor._add_lane(self))
            self.lane_btn.pack(side="left", padx=(S(8), 0))
        self.sum_lbl = tk.Label(col, text=self.summary(), font=(App.FONT, 9), fg="#9aa4ba", bg=bg,
                                anchor="w")
        if not slim:
            self.sum_lbl.pack(fill="x", pady=(S(2), 0))
        self.note_lbl = tk.Label(col, text="", font=(App.FONT, 8), fg=App.SUB, bg=bg, anchor="w",
                                 justify="left", wraplength=S(500))

        for w in (self.frame, hw, badge, self._icon, right, self._arrow, actions, col, top_line,
                  self.title_lbl, self.span_lbl, self.sum_lbl, self.note_lbl):
            w.bind("<Button-1>", self._on_click, add="+")
        for w in (self.frame,):
            w.bind("<Enter>", lambda _e: self._set_hover(True), add="+")
            w.bind("<Leave>", self._maybe_leave, add="+")
        col.bind("<Configure>", lambda e: self.note_lbl.configure(wraplength=max(200, e.width - 8)))

        for var in self.vars.values():
            var.trace_add("write", lambda *_: self._changed())
        if cmd == "spamclick":
            self._link_click_rate()
        self.enabled.trace_add("write", lambda *_: (self._paint_enabled(), self._changed()))
        self._paint_enabled()
        self.refresh_thumbs()

    # ---------- picture thumbnails ----------
    THUMB_W, THUMB_H, THUMB_MAX = 58, 36, 3

    def refresh_thumbs(self):
        """Show a small picture of every file this card looks for (only when it changed)."""
        if self.cmd not in ("imgclick", "if", "listen", "loot"):
            return
        names = []
        for n in self.pictures():
            if n not in names:
                names.append(n)
        if tuple(names) == self._thumb_sig:
            return
        self._thumb_sig = tuple(names)
        try:
            for w in self._thumb_box.winfo_children():
                w.destroy()
            self._thumb_imgs = []
            for n in names[:self.THUMB_MAX]:
                try:
                    img = block_thumb(n, self.THUMB_W, self.THUMB_H)
                except Exception:  # noqa: BLE001 - a broken picture must not break the card
                    img = None
                if img is None:
                    continue
                self._thumb_imgs.append(img)
                lab = tk.Label(self._thumb_box, image=img, bg=App.LOGBG, bd=0, padx=S(2), pady=S(2),
                               highlightthickness=1, highlightbackground=App.BORDER)
                lab.pack(side="left", padx=(S(4), 0))
                lab.bind("<Button-1>", self._on_click, add="+")
            more = len(names) - self.THUMB_MAX
            if more > 0 and self._thumb_imgs:
                tk.Label(self._thumb_box, text=f"+{more}", font=(App.FONT, 8, "bold"), fg=App.SUB,
                         bg=self._bg).pack(side="left", padx=(S(6), 0))
            if self._thumb_imgs:
                self._thumb_box.pack(side="right", padx=(S(4), S(6)), before=self._col)
            else:
                self._thumb_box.pack_forget()
        except tk.TclError:
            pass

    # ---------- hover ----------
    def _maybe_leave(self, e):
        w = self.frame.winfo_containing(e.x_root, e.y_root)
        if w is None or not (str(w) == str(self.frame) or str(w).startswith(str(self.frame) + ".")):
            self._set_hover(False)

    def _set_hover(self, on):
        self._hover = on
        self._paint_actions()
        self._edge()

    def _paint_actions(self):
        try:
            if self._hover or self._selected:
                self._arrow.pack_forget()
                self._actions.pack(side="right")
            else:
                self._actions.pack_forget()
                if not self.slim:
                    self._arrow.pack(side="right")
        except tk.TclError:
            pass

    # ---------- the one-line summary on the card ----------
    def summary(self):
        cmd = self.cmd
        g = lambda k: str(self.vars[k].get()).strip() if k in self.vars else ""    # noqa: E731
        if cmd in ("press", "doubletap", "down", "up"):
            text = g("key")
        elif cmd == "hold":
            text = f"{g('key')} for {g('secs')} s"
        elif cmd == "spam":
            text = f"{g('key')} \u00d7 {g('secs')} s"
        elif cmd == "wait":
            text = f"{g('secs')} second{'' if g('secs') == '1' else 's'}"
        elif cmd == "spamclick":
            rate = g("cps") or rate_from_gap(g("gap"))
            spot = f"at {g('x')}, {g('y')}" if g("x") or g("y") else "at the mouse"
            text = f"{g('btn') or 'left'} button \u00d7 {g('secs')} s, {rate} CPS {spot}"
        elif cmd == "click":
            spot = f"at {g('x')}, {g('y')}" if g("x") or g("y") else "at the mouse"
            text = f"{g('btn') or 'left'} button {spot}"
        elif cmd in ("move", "moverel"):
            a, b = ("x", "y") if cmd == "move" else ("dx", "dy")
            text = f"{g(a)}, {g(b)}"
        elif cmd == "rec":
            text = g("file") or "choose a recording"
        elif cmd == "imgclick":
            text = g("img") or "choose a picture"
            if g("secs") not in ("", "0"):
                text += f", look for {g('secs')} s"
        elif cmd in ("if", "listen"):
            cond = g("cond")
            text = cond if cond.split()[-1:] not in ([], ["find"]) else "choose a picture"
            if cmd == "listen":
                text = f"{text}, every {g('every') or '1'} s"
        elif cmd == "repeat":
            text = f"{g('times')} times" if g("times") else "forever"
        elif cmd == "together":
            text = "ends with the first lane" if g("mode") == "main" else "ends when all lanes finish"
        elif cmd == "also":
            text = f"starts after {g('secs') or '0'} s"
        elif cmd == "schedule":
            what = "on the clock" if g("mode") == "interval" else "of run time"
            text = f"every {g('hours') or '1'} h, {what}"
        elif cmd == "waitgone":
            text = g("img")
        elif cmd == "discordgraph":
            text = g("msg") or "Stats report"
        elif cmd == "discordembed":
            spec = self.embed_spec()
            text = spec.get("title") or spec.get("description") or "embed design"
        elif cmd in ("discord", "discordshot", "log", "status"):
            text = g("msg")
        elif cmd == "loot":
            text = f"{g('amount') or '1'} \u00d7 {g('msg')}"
            if g("kind") == LOOT_EXTRA:
                text += f"  ({LOOT_EXTRA})"
        elif cmd in ("_comment", "_raw"):
            text = g("text")
        else:
            text = ""
        text = " ".join(text.split())
        return text if len(text) <= 62 else text[:60] + "\u2026"

    # ---------- the settings in the side window ----------
    def build_inspector(self, parent):
        before = {k: set(map(str, v.trace_info())) for k, v in self.vars.items()}
        self.fields = tk.Frame(parent, bg=App.CARD)
        self.fields.pack(fill="x", padx=S(14), pady=(S(12), 0))
        self.extra = tk.Frame(parent, bg=App.CARD)
        self.extra.pack(fill="x", padx=S(14))
        self._build_fields(App.CARD, self._accent)
        self.panel_note = tk.Label(parent, text="", font=(App.FONT, 9), fg=App.SUB, bg=App.CARD,
                                   anchor="w", justify="left", wraplength=S(300))
        self.panel_note.pack(fill="x", padx=S(14), pady=(S(8), S(12)))
        self._added_traces = [(self.vars[k], t) for k, v in self.vars.items()
                              for t in v.trace_info() if str(t) not in before[k]]
        self.set_timeline(self.timeline)
        self.refresh_note()

    def drop_inspector(self):
        """The side window moves on: unhook everything its widgets were listening to."""
        for var, (mode, name) in self._added_traces:
            try:
                var.trace_remove(mode, name)
            except (tk.TclError, ValueError):
                pass
        self._added_traces = []
        self.fields = self.extra = self.panel_note = self.tl = None
        self.builder = self.first_input = None
        self._tl_shown = False

    # ---------- building ----------
    def _pill(self, parent, text, command):
        lbl = tk.Label(parent, text=text, font=(App.FONT, 8, "bold"), fg=App.ACCENT_TEXT,
                       bg=App.ACCENT_BG, padx=S(9), pady=S(2), cursor="hand2")
        lbl.bind("<Button-1>", lambda _e: command())
        lbl.bind("<Enter>", lambda _e: lbl.configure(bg=App.ACCENT_BG_HOVER))
        lbl.bind("<Leave>", lambda _e: lbl.configure(bg=App.ACCENT_BG))
        return lbl

    def _entry(self, parent, var, width, center):
        e = tk.Entry(parent, textvariable=var, width=width, font=(App.FONT, 10), bg=App.LOGBG,
                     fg=App.TEXT, insertbackground=App.TEXT, relief="flat", highlightthickness=1,
                     highlightbackground=App.BORDER, highlightcolor=self._accent,
                     justify="center" if center else "left")
        e.bind("<FocusIn>", lambda _e: self.editor._select(self), add="+")
        return e

    def _wrap_text(self, parent, var, italic=False, tone=None):
        """A text box that wraps and grows with what is written in it (comments, messages).
        One logical line: Enter does nothing, pasted line breaks become spaces."""
        t = tk.Text(parent, wrap="word", height=1, width=10, undo=False, takefocus=1,
                    font=(App.FONT, 10, "italic" if italic else "normal"), bg=App.LOGBG,
                    fg=tone or App.TEXT, insertbackground=App.TEXT, relief="flat", padx=S(8), pady=S(5),
                    highlightthickness=1, highlightbackground=App.BORDER,
                    highlightcolor=self._accent)
        t.insert("1.0", var.get())

        def fit(_e=None):
            try:
                n = t.count("1.0", "end-1c", "displaylines")
                n = (n[0] if isinstance(n, (tuple, list)) else n) or 1
                t.configure(height=max(1, min(14, int(n))))
            except (tk.TclError, TypeError, ValueError):
                pass

        def from_text(_e=None):
            val = t.get("1.0", "end-1c")
            clean = val.replace("\n", " ")
            if clean != val:
                pos = t.index("insert")
                t.delete("1.0", "end")
                t.insert("1.0", clean)
                t.mark_set("insert", pos)
            if var.get() != clean:
                var.set(clean)
            fit()

        def next_field(_e=None):
            t.tk_focusNext().focus_set()
            return "break"
        t.bind("<KeyRelease>", from_text)
        t.bind("<<Paste>>", lambda _e: t.after_idle(from_text), add="+")
        t.bind("<Return>", lambda _e: "break")
        t.bind("<KP_Enter>", lambda _e: "break")
        t.bind("<Tab>", next_field)
        t.bind("<Configure>", lambda _e: t.after_idle(fit))
        t.bind("<FocusIn>", lambda _e: self.editor._select(self), add="+")
        return t

    def _toggle_pill(self, parent, var, text):
        """An on / off pill that keeps '1' (on) or '' (off) in var."""
        lbl = tk.Label(parent, text=text, font=(App.FONT, 9, "bold"), padx=S(10), pady=S(5),
                       cursor="hand2")

        def paint(*_a):
            try:
                on = var.get() == "1"
                lbl.configure(text=("\u2713 " if on else "") + text,
                              bg=self._accent if on else App.LOGBG, fg=self._bg if on else App.SUB)
            except tk.TclError:
                pass

        def click(_e=None):
            var.set("" if var.get() == "1" else "1")
            self.editor._select(self)
        lbl.bind("<Button-1>", click)
        var.trace_add("write", paint)
        paint()
        return lbl

    def _send_test(self):
        """The Send test pill of a Discord card: really sends it (without the screenshot)."""
        _m, prog, errs = parse_macro(block_build_line(self.cmd, self.values()))
        if errs or not prog:
            self.editor.say(errs[0][1] if errs else "Nothing to send.", error=True)
        elif not webhook_url():
            self.editor.say("Discord isn't set up - add a webhook in Settings > Discord first.",
                            warn=True)
        elif macro_discord(prog[0], test=True):
            self.editor.say("Test sent - check your Discord (tests leave the screenshot out).",
                            good=True)

    def _mode_toggle(self, parent, var):
        """together: 'all lanes finish' / 'the first lane finishes' as two pills."""
        f = tk.Frame(parent, bg=App.CARD)
        labels = {}

        def paint(*_a):
            cur = var.get() or "all"
            for val, lbl in labels.items():
                try:
                    on = cur == val
                    lbl.configure(bg=self._accent if on else App.LOGBG, fg=self._bg if on else App.SUB)
                except tk.TclError:
                    pass

        def make(val, text):
            lbl = tk.Label(f, text=text, font=(App.FONT, 9, "bold"), padx=S(10), pady=S(5), cursor="hand2")
            lbl.pack(side="top", fill="x", pady=(0, S(4)))
            labels[val] = lbl

            def click(_e=None):
                var.set(val)
                self.editor._select(self)
            lbl.bind("<Button-1>", click)
        make("all", "all lanes finish")
        make("main", "the first lane finishes")
        var.trace_add("write", paint)
        paint()
        return f

    def _build_fields(self, bg, accent):
        cmd, ed = self.cmd, self.editor
        focus = lambda: ed._select(self)    # noqa: E731
        if cmd == "if":
            self.builder = ConditionBuilder(self.fields, self.vars["cond"], ed, accent, bg,
                                            on_change=self._changed, on_focus=focus)
            self.builder.pack(anchor="w")
            return
        if cmd == "listen":
            self.builder = ConditionBuilder(self.fields, self.vars["cond"], ed, accent, bg,
                                            on_change=self._changed, on_focus=focus)
            self.builder.pack(side="top", anchor="w", pady=(0, S(6)))
        rich = cmd == "discordembed" and bool(self.vars["json"].get())
        if rich:
            self._build_embed_preview(bg)
        pair = None                         # one line shared by x + y (or dx + dy)
        for key, caption, kind, width in BLOCK_FIELDS.get(cmd, []):
            if kind == "hidden" or (rich and kind != "toggle"):
                continue
            var = self.vars[key]
            if key in ("x", "dx"):
                pair = tk.Frame(self.fields, bg=bg)
                pair.pack(side="top", fill="x")
            box = tk.Frame(pair if key in ("x", "y", "dx", "dy") else self.fields, bg=bg)
            tk.Label(box, text=caption, font=(App.FONT, 8), fg=App.SUB, bg=bg, anchor="w").pack(
                fill="x")
            if (cmd, key) in BLOCK_PRESETS:
                dd = FieldDropdown(box, var, BLOCK_PRESETS[cmd, key], ed, accent,
                                   width=min(width, 20), editable=True, on_focus=focus)
                dd.pack(anchor="w")
                w = dd.field
            elif kind == "sched":
                dd = FieldDropdown(box, var, ("interval", "clock"), ed, accent, width=width,
                                   editable=False, notes=SCHEDULE_NOTES, on_focus=focus)
                dd.pack(anchor="w")
                w = dd
            elif kind in ("key", "dir"):
                dd = FieldDropdown(
                    box, var, BLOCK_KEY_CHOICES if kind == "key" else ("left", "right", "a", "d"),
                    ed, accent, width=width, editable=True,
                    notes=BLOCK_KEY_NOTES if kind == "key" else BLOCK_DIR_NOTES, on_focus=focus)
                dd.pack(anchor="w")
                w = dd.field
            elif kind == "btn":
                dd = FieldDropdown(box, var, ("left", "right"), ed, accent, width=width,
                                   editable=False, on_focus=focus)
                dd.pack(anchor="w")
                w = dd
            elif kind == "img":
                ac = ImageAutocomplete(box, var, ed, accent, bg, width=min(width, 20),
                                       on_change=self._changed, on_focus=focus)
                ac.pack()
                w = ac.entry
            elif kind == "rec":
                dd = FieldDropdown(box, var, [n for _k, n, _f in list_rec_macros()], ed, accent,
                                   width=width, editable=True, on_focus=focus)
                dd.pack(anchor="w")
                w = dd.field
            elif kind == "lootkind":
                dd = FieldDropdown(box, var, LOOT_KINDS, ed, accent, width=width, editable=False,
                                   notes=LOOT_KIND_NOTES, on_focus=focus)
                dd.pack(anchor="w")
                w = dd
            elif kind == "mode":
                w = self._mode_toggle(box, var)
                w.pack(anchor="w")
            elif kind == "toggle":
                w = self._toggle_pill(box, var, "Mention me")
                w.pack(anchor="w")
            elif kind == "color":
                dd = FieldDropdown(box, var, BLOCK_COLOR_NAMES, ed, accent, width=width,
                                   editable=True, on_focus=focus)
                dd.pack(anchor="w")
                w = dd.field
            elif kind == "text":
                w = self._wrap_text(box, var, italic=(cmd == "_comment"),
                                    tone="#9aa6bd" if cmd == "_comment" else None)
                w.pack(fill="x")
            else:
                w = self._entry(box, var, width, True)
                w.pack(anchor="w", ipady=S(4))
            if self.first_input is None and cmd != "listen":
                self.first_input = w
            if key in ("x", "y", "dx", "dy"):
                box.pack(side="left", anchor="n", padx=(0, S(10)), pady=(0, S(10)))
            else:
                box.pack(side="top", fill="x", pady=(0, S(10)))
        buttons = tk.Frame(self.fields, bg=bg)
        buttons.pack(side="top", fill="x")
        if cmd == "discordembed":
            self._pill(buttons, "Edit design" if rich else "Open builder",
                       self._open_builder).pack(side="left", padx=(0, S(6)))
        if cmd in ("discord", "discordshot", "discordembed"):
            self._pill(buttons, "Send test", self._send_test).pack(side="left")
        if cmd in ("click", "move", "spamclick"):
            self._pill(buttons, "Pick spot", self._pick_spot).pack(side="left")
        if cmd == "rec":
            self._pill(buttons, "Convert to blocks", self._convert_rec).pack(side="left")
        if cmd == "also":
            self._pill(buttons, "With the lane above",
                       lambda: self.vars["secs"].set("0")).pack(side="left", padx=(0, S(6)))
            self._pill(buttons, "After the lane above", self._start_after_above).pack(side="left")
        if cmd == "together":
            self.tl = ScaledCanvas(self.extra, height=40, bg=bg, highlightthickness=0, bd=0)
            self.tl.bind("<Configure>", lambda _e: self._redraw_timeline())

    # ---------- embeds ----------
    def embed_spec(self):
        """This card's embed as a builder spec (simple title / text / colour cards too)."""
        v = self.values()
        if v.get("json"):
            try:
                return dict(json.loads(v["json"]))
            except (ValueError, TypeError):
                return {}
        return {"title": v.get("title", ""), "description": v.get("desc", ""),
                "color": v.get("color", "") or "blue", "timestamp": True}

    def _build_embed_preview(self, bg):
        spec = self.embed_spec()
        try:
            colour = "#%06x" % _discord_color(spec.get("color") or "blue")
        except MacroSyntaxError:
            colour = "#3b82f6"
        box = tk.Frame(self.fields, bg="#2b2d31")
        box.pack(side="top", anchor="w", fill="x", pady=(0, S(6)))
        tk.Frame(box, bg=colour, width=S(4)).pack(side="left", fill="y")
        col = tk.Frame(box, bg="#2b2d31")
        col.pack(side="left", fill="x", expand=True, padx=S(10), pady=S(6))
        title = spec.get("title") or spec.get("author") or "Embed"
        extras = [f"{len(spec.get('fields', []))} field(s)"] if spec.get("fields") else []
        extras += [k for k in ("thumbnail", "image", "screenshot", "footer") if spec.get(k)]
        for text, fg, font in ((title[:70], "#f2f3f5", (App.FONT, 10, "bold")),
                               (" ".join(spec.get("description", "").split())[:90], "#b5bac1", (App.FONT, 9)),
                               (", ".join(extras), "#949ba4", (App.FONT, 8))):
            if text:
                lbl = tk.Label(col, text=text, fg=fg, bg="#2b2d31", font=font, anchor="w", justify="left")
                lbl.pack(fill="x")
                lbl.configure(wraplength=S(260))
                lbl.bind("<Button-1>", lambda _e: self._open_builder())

    def _open_builder(self):
        EmbedBuilderWindow(self.editor, self.embed_spec(), self._apply_embed)

    def _apply_embed(self, spec):
        """Replace this card with one that holds the new design."""
        ed = self.editor
        if self not in ed._blocks:
            return
        values = {"ping": self.values().get("ping", "")}
        simple = (set(spec) <= {"title", "description", "color", "timestamp"} and spec.get("timestamp")
                  and spec.get("title") and not spec["title"].startswith('{"')
                  and not any(c in spec.get(k, "") for c in "|\n" for k in ("title", "description"))
                  and not any(BLOCK_NOTE_RE.search(" " + spec.get(k, "")) for k in ("title", "description")))
        if simple:
            values.update(title=spec["title"], desc=spec.get("description", ""), color=spec.get("color", ""))
        else:
            values["json"] = encode_embed_spec(spec)
        i = ed._blocks.index(self)
        new = ed._make_row("discordembed", values, self.note, self.enabled.get())
        ed._blocks[i] = new
        self.destroy()
        ed._selected_block = None
        ed._repack_blocks()
        ed._block_changed(None, now=True)
        ed._select(new)
        new.flash()

    # ---------- 'together' / lanes ----------
    def _start_after_above(self):
        li = self.lane_info
        if li:
            self.vars["secs"].set(f"{li['above_end']:.1f}".rstrip("0").rstrip(".") or "0")

    def _redraw_timeline(self):
        if self.tl is not None and self.timeline:
            try:
                draw_timeline(self.tl, self.timeline)
            except tk.TclError:
                pass

    def set_timeline(self, info):
        self.timeline = info
        if self.tl is None:
            return
        try:
            if info and info["lanes"]:
                if not self._tl_shown:
                    self.tl.pack(fill="x", pady=(S(8), 0))
                    self._tl_shown = True
                self._redraw_timeline()
            elif self._tl_shown:
                self.tl.pack_forget()
                self._tl_shown = False
        except tk.TclError:
            pass

    def set_lane_info(self, info):
        self.lane_info = info

    def _pick_spot(self):
        def picked(x, y):
            self.vars["x"].set(str(x))
            self.vars["y"].set(str(y))
            self.editor.deiconify()
            self.editor.lift()
        pick_screen_spot(self.editor, "Click the spot   (Esc to cancel)", picked)

    # ---------- look ----------
    def _draw_chev(self, hover):
        if self._chev is not None:
            draw_block_icon(self._chev, "chev_right" if self.collapsed else "chev_down", 18,
                            App.TEXT if hover else self.DIM)

    def _draw_eye(self, hover):
        if self._eye is not None:
            off = not self.enabled.get()
            draw_block_icon(self._eye, "eye_off", 18,
                            "#fbbf24" if off else (App.TEXT if hover else self.DIM))

    def _paint_enabled(self):
        on = self.enabled.get()
        try:
            self.title_lbl.configure(
                fg=App.TEXT if on else App.SUB,
                font=(App.FONT, 11, "bold") if on else (App.FONT, 11, "bold", "overstrike"))
            self._draw_eye(False)
        except tk.TclError:
            pass

    def _edge(self):
        try:
            if self._selected or self._dragging:
                colour = self._accent
            elif self._level == "error":
                colour = "#7f1d1d"
            elif self._hover:
                colour = mix_color(self._accent, App.BG, 0.45)
            else:
                colour = App.BORDER
            self.frame.configure(highlightbackground=colour)
        except tk.TclError:
            pass

    def set_selected(self, on):
        self._selected = on
        self._paint_actions()
        self._edge()

    def set_dragging(self, on):
        self._dragging = on
        self._edge()

    def flash(self):
        """A short glow on the card's edge that fades out (after dropping / adding a block)."""
        self._flash_gen = getattr(self, "_flash_gen", 0) + 1
        self._flash_step(self._flash_gen, 0)

    def _flash_step(self, gen, n, steps=10):
        if gen != getattr(self, "_flash_gen", 0):
            return                                  # a newer pulse took over
        try:
            if n >= steps:
                self._edge()
                return
            rest = self._accent if (self._selected or self._dragging) else App.BORDER
            start = mix_color(self._accent, "#ffffff", 0.6)
            self.frame.configure(highlightbackground=mix_color(start, rest, n / steps))
            self.frame.after(26, lambda: self._flash_step(gen, n + 1, steps))
        except tk.TclError:
            pass

    def set_depth(self, colors):
        colors = tuple(colors)
        self.depth = len(colors)
        if colors == self.rail_colors:
            return
        for w in self._rail_widgets:
            w.destroy()
        self._rail_widgets = []
        for c in colors:
            sp = tk.Frame(self.outer, bg=App.BG, width=S(22))
            rl = tk.Frame(self.outer, bg=mix_color(c, App.BG, 0.35), width=S(3))
            for w in (sp, rl):
                w.pack(side="left", fill="y", before=self.frame)
                self._rail_widgets.append(w)
        if colors:
            gap = tk.Frame(self.outer, bg=App.BG, width=S(12))
            gap.pack(side="left", fill="y", before=self.frame)
            self._rail_widgets.append(gap)
        self.rail_colors = colors

    def refresh_structure(self):
        """Called after every re-layout: collapse state, the + Else pill, END IF / END REPEAT."""
        try:
            if self.cmd in BLOCK_OPENERS:
                n = self.span
                self.span_lbl.configure(
                    text=f"{n} block{'s' if n != 1 else ''} hidden" if (self.collapsed and n) else "")
                self._draw_chev(False)
            if self.cmd == "if" and self.else_btn is not None:
                want = not self.has_else
                if want and not self._else_shown:
                    self.else_btn.pack(side="left", padx=(S(6), 0))
                    self._else_shown = True
                elif not want and self._else_shown:
                    self.else_btn.pack_forget()
                    self._else_shown = False
            if self.cmd == "end":
                self.title_lbl.configure(
                    text="End of " + (self.opener.label.lower() if self.opener else "block"))
                if self.opener is not None:
                    colour = self.RAIL.get(self.opener.cmd, self._accent)
                    self.title_lbl.configure(fg=colour)
                    self._badge.configure(bg=colour)
                    self._icon.configure(bg=colour)
            if self.cmd == "also" and self.opener is not None and self in self.opener.lane_rows:
                self.title_lbl.configure(text=f"Lane {self.opener.lane_rows.index(self) + 2}")
            if self.cmd == "together":
                self.title_lbl.configure(text=f"{self.label} ({1 + len(self.lane_rows)} lanes)")
        except tk.TclError:
            pass

    # ---------- spam click: CPS and click delay follow each other ----------
    def _link_click_rate(self):
        """Typing a CPS fills in the click delay (1 / CPS), typing a delay fills in the CPS."""
        busy = [False]

        def follow(src, dst, convert):
            def cb(*_):
                if busy[0]:
                    return
                busy[0] = True
                try:
                    text = self.vars[src].get().strip()
                    if not text:
                        self.vars[dst].set("")
                    else:
                        out = convert(text)
                        if out:
                            self.vars[dst].set(out)
                finally:
                    busy[0] = False
            return cb
        self.vars["cps"].trace_add("write", follow("cps", "gap", gap_from_rate))
        self.vars["gap"].trace_add("write", follow("gap", "cps", rate_from_gap))

    # ---------- reacting ----------
    def _on_click(self, _e=None):
        self.editor._select(self)

    def _changed(self):
        try:
            self.sum_lbl.configure(text=self.summary())
        except tk.TclError:
            pass
        self.refresh_thumbs()
        self.editor._block_changed(self)

    def focus_first(self):
        w = self.first_input
        if w is None and self.builder is not None:
            w = self.builder.first_entry
        if w is None:
            return
        try:
            w.focus_set()
            if isinstance(w, tk.Entry):
                w.select_range(0, "end")
        except tk.TclError:
            pass

    def destroy(self):
        self.outer.destroy()

    # ---------- reading ----------
    def values(self):
        return {k: v.get() for k, v in self.vars.items()}

    def to_line(self):
        cmd = self.cmd
        v = self.values()
        if cmd == "_comment":
            t = v.get("text", "").strip()
            return f"# {t}" if t else None
        if cmd == "_raw":
            return v.get("text", "").strip() or None
        line = block_build_line(cmd, v)
        if self.note:
            line += f"  # {self.note}"
        if not self.enabled.get():
            return "#off: " + line
        return line

    def clone(self):
        return self.editor._make_row(self.cmd, self.values(), self.note, self.enabled.get())

    def search_text(self):
        return " ".join([self.cmd, self.label] + [str(x) for x in self.values().values()]).lower()

    def pictures(self):
        """The picture file names this card looks for."""
        v = self.values()
        if self.cmd in ("imgclick", "loot", "waitgone"):
            n = normalize_image_name(v.get("img", "").strip())
            return [n] if n else []
        if self.cmd in ("if", "listen"):
            out = []
            for w in re.findall(r"find\s+(\S+)", v.get("cond", ""), re.I):
                n = normalize_image_name(w)
                if n:
                    out.append(n)
            return out
        return []

    def _convert_rec(self):
        """The 'Convert to blocks' pill of a REC card: this card becomes the separate blocks."""
        name = str(self.vars["file"].get()).strip()
        self.editor.after(10, lambda: self.editor.convert_rec(name, replace=self))

    def hint_text(self):
        cmd, v = self.cmd, self.values()
        g = lambda k: str(v.get(k, "") or "").strip()    # noqa: E731
        if cmd == "rec":
            if not g("file"):
                return "Choose a recording."
            try:
                ev = read_rec_file(rec_path(REC_PREFIX + g("file") + REC_EXT))
            except RuntimeError as e:
                return str(e)
            return f"{len(ev):,} events, {fmt_time(ev[-1][0] / 1000)} long. Plays back exactly as recorded."
        if cmd == "click" and not (g("x") and g("y")):
            return "No x / y: clicks wherever the mouse is."
        if cmd == "spamclick":
            try:
                cps = 1.0 / float(g("gap") or gap_from_rate(g("cps")))
                total = max(0, int(cps * float(g("secs"))))
            except (ValueError, ZeroDivisionError):
                return ""
            spot = "" if g("x") and g("y") else "  No x / y: clicks wherever the mouse is."
            return f"About {cps:.1f} clicks per second, around {total} clicks in total.{spot}"
        if cmd == "wait" and "-" in g("secs")[1:]:
            return "A random pause between those two numbers."
        if cmd == "listen":
            return ("Active from here to the end of the run. It checks during waits and between "
                    "blocks, and pauses the macro while its blocks run.")
        if cmd == "repeat" and not g("times"):
            return "Repeats forever, until you press Stop."
        if cmd == "imgclick" and g("secs") in ("", "0"):
            return "Looks once. Add 'look for (s)' to keep looking."
        if cmd == "spam" and not g("gap"):
            return "Taps every 0.1 s. Set a gap to change that."
        if cmd == "together" and self.timeline:
            tl = self.timeline
            pre = "" if tl["exact"] else "at least "
            return (f"{pre}{tl['total']:.1f} s long, {tl['overlap']:.1f} s of it with two or more "
                    "lanes running at once." + ("" if tl["exact"] else
                                                 "  (? = a lane with no fixed length)"))
        if cmd == "also" and self.lane_info:
            li = self.lane_info
            ov = max(0.0, min(li["above_end"], li["start"] + li["length"]) - li["start"])
            if li["start"] >= li["above_end"] - 1e-6:
                return "Starts after the lane above has finished - no overlap."
            return (f"Starts {li['start']:g} s in and overlaps the lane above for about {ov:.1f} s "
                    f"(that lane runs until about {li['above_end']:.1f} s).")
        return ""

    def diagnose(self):
        """-> (level, text); level is 'error', 'warn', 'hint' or ''."""
        cmd = self.cmd
        if self.problem:
            return "error", self.problem
        if cmd in ("else", "end", "_comment"):
            return "", ""
        if cmd == "_raw":
            return "error", "ymir does not know this line - fix it in the Script tab or remove it."
        if self.unclosed:
            return "error", f"This '{cmd}' is never closed - its 'end' is missing."
        if not self.enabled.get():
            return "hint", "Disabled - skipped when the macro runs."
        if cmd == "together":
            if 1 + len(self.lane_rows) < 2:
                return "warn", "Only one lane - press + Add lane to run something at the same time."
            return "hint", self.hint_text()
        if cmd == "also":
            try:
                t = str(self.values().get("secs", "")).strip()
                if t:
                    _macro_num(t, "seconds")
            except MacroSyntaxError as e:
                return "error", str(e)
            return "hint", self.hint_text()
        v = self.values()
        line = block_build_line(cmd, v)
        words = line.split()
        try:
            if cmd in MACRO_FUNCS:
                pass
            elif cmd == "if":
                _parse_condition(words[1:])
            elif cmd == "listen":
                cond, opts = split_listen_args(words[1:])
                _parse_condition(cond)
                _macro_num(opts.get("every", "1"), "every", 0.2)
                _macro_num(opts.get("cooldown", "5"), "cooldown")
            elif cmd == "step":
                if len(words) < 2:
                    raise MacroSyntaxError("Give this step a name.")
            elif cmd == "initial":
                pass
            elif cmd == "schedule":
                if len(words) < 2 or words[1].lower() not in ("interval", "clock"):
                    raise MacroSyntaxError("Choose interval or clock.")
                if len(words) > 2:
                    _macro_num(words[2], "hours", 0.01, 24)
            elif cmd == "repeat":
                t = str(v.get("times", "")).strip()
                if t:
                    _macro_int(t, "times", 1, 100000)
            else:
                _parse_macro_command(cmd, words[1:], line)
        except MacroSyntaxError as e:
            return "error", str(e)
        if cmd in ("discord", "discordshot", "discordembed") and not webhook_url():
            return "warn", ("Discord isn't set up - add a webhook in Settings > Discord. Until then "
                            "this block does nothing.")
        missing = [n for n in self.pictures() if not image_exists(n)]
        if missing:
            return "warn", ("Picture not found: " + ", ".join(missing)
                            + " - pick one from the list, or press Add to add it.")
        return "hint", self.hint_text()

    def refresh_note(self):
        level, text = self.diagnose()
        self._level = level
        colour = {"error": "#f87171", "warn": "#fbbf24"}.get(level, App.SUB)
        try:
            self.sum_lbl.configure(text=self.summary())
            if text and level in ("error", "warn"):
                self.note_lbl.configure(text=text, fg=colour)
                if not self._note_shown:
                    self.note_lbl.pack(fill="x", pady=(S(4), 0))
                    self._note_shown = True
            elif self._note_shown:
                self.note_lbl.pack_forget()
                self._note_shown = False
            if self.panel_note is not None:
                self.panel_note.configure(text=text, fg=colour)
            self._edge()
        except tk.TclError:
            pass
        return level


class MarkdownView:
    """The guide renderer. The class using it provides self.text (a tk.Text), self.folder and
    load(), and calls init_view() once the text widget exists."""

    def init_view(self):
        self.setup_tags()
        self.dividers = []          # ridge lines (# / ##) embedded in the text, stretched to the window width
        self.div_end = "1.0"
        self.photos = []            # keeps the shown pictures alive (tk drops them otherwise)
        self.tables = []            # table frames embedded in the text (destroyed on every reload)
        self.has_images = False
        self.img_w = 0              # window width the pictures were scaled for
        self.refit_job = None
        self.web_job = None         # polls the background downloads of web pictures
        self.web_seen = _guide_web["version"]
    # ----- pictures -----
    def on_resize(self):
        self.fit_dividers()
        w = self.text.winfo_width()
        if self.has_images and abs(w - self.img_w) > 24:      # re-scale the pictures to the new width
            if self.refit_job:
                self.after_cancel(self.refit_job)
            self.refit_job = self.after(200, self.refit_images)

    def refit_images(self):
        self.refit_job = None
        if not self.winfo_exists():
            return
        frac = self.text.yview()[0]
        self.load()
        self.text.yview_moveto(frac)

    def poll_web(self):
        """While web pictures are downloading: re-render the page each time one has arrived."""
        self.web_job = None
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        with _guide_web_lock:
            version, busy = _guide_web["version"], bool(_guide_web["loading"])
        if version != self.web_seen:
            self.web_seen = version
            self.refit_images()
        if busy:
            self.web_job = self.after(300, self.poll_web)

    def web_status(self, url):
        """'loading' | 'failed' for a web picture that is not in the cache (starts the download)."""
        cached = guide_cache_file(url)
        if cached and os.path.exists(cached):
            return "ok"
        with _guide_web_lock:
            if url in _guide_web["failed"]:
                return "failed"
        guide_web_start(url)
        if self.web_job is None:
            self.web_job = self.after(300, self.poll_web)
        return "loading"

    def image_path(self, rel):
        """The file behind a picture in the guide, or None."""
        if not self.folder:
            return guide_path(rel)
        root = os.path.realpath(self.folder)    # a shared guide can only show files of its own folder
        path = os.path.realpath(os.path.join(root, rel))
        return path if path.startswith(root + os.sep) else None

    def load_image(self, rel):
        """guides/<rel> or a web address -> tk.PhotoImage scaled to the window width (no PIL needed:
        cv2 decodes it). None when it is missing / still downloading / not a picture."""
        rel = urllib.parse.unquote(rel.strip()).replace("\\", "/") if not is_web_url(rel) else rel.strip()
        while rel.startswith("./"):
            rel = rel[2:]
        try:
            if is_web_url(rel):
                cached = guide_cache_file(rel)
                if not cached or not os.path.exists(cached):
                    return None
                data = np.fromfile(cached, dtype=np.uint8)
            else:
                path = self.image_path(rel)
                if not path:
                    return None
                data = np.fromfile(path, dtype=np.uint8)
            img = cv2.imdecode(data, cv2.IMREAD_UNCHANGED)
        except (OSError, ValueError):
            return None
        if img is None:
            return None
        if img.ndim == 2:
            img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        if img.shape[2] == 4:                       # transparent picture: blend onto the card colour
            try:
                c = App.CARD.lstrip("#")
                bg = np.array([int(c[4:6], 16), int(c[2:4], 16), int(c[0:2], 16)], dtype=np.float32)
            except (ValueError, IndexError, AttributeError):
                bg = np.zeros(3, dtype=np.float32)
            a = img[:, :, 3:4].astype(np.float32) / 255.0
            img = (img[:, :, :3].astype(np.float32) * a + bg * (1 - a)).astype(np.uint8)
        elif img.dtype != np.uint8:
            img = cv2.convertScaleAbs(img, alpha=255.0 / max(1, float(img.max())))
        tw = self.text.winfo_width()
        self.img_w = tw
        max_w = max(120, (tw if tw > 100 else 520) - 56)
        h, w = img.shape[:2]
        if w > max_w:
            img = cv2.resize(img, (max_w, max(1, int(h * max_w / w))), interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".png", img)
        if not ok:
            return None
        return tk.PhotoImage(data=base64.b64encode(buf.tobytes()))

    # ----- ridges between sections -----
    def fit_dividers(self):
        w = max(40, self.text.winfo_width() - 40)
        for d in self.dividers:
            d.configure(width=w)

    def divider(self, kind):
        """kind 'h1': thick accent bar under a # title. 'h2': double ridge line above a ## section."""
        t = self.text
        if kind == "h1":
            box = tk.Frame(t, height=S(3), bg=App.ACCENT)
        else:
            box = tk.Frame(t, height=S(5), bg=App.CARD)
            box.pack_propagate(False)
            tk.Frame(box, height=S(1), bg=App.BORDER).pack(side="top", fill="x")
            tk.Frame(box, height=S(1), bg=App.CARD).pack(side="top", fill="x")
            tk.Frame(box, height=S(2), bg=App.BORDER).pack(side="top", fill="x")
        box.configure(width=max(40, t.winfo_width() - 40))
        self.dividers.append(box)
        t.window_create("end", window=box, align="center")
        t.insert("end", "\n", "rule")
        self.div_end = t.index("end-1c")

    # ----- tiny markdown renderer -----
    INLINE = re.compile(r"(\*\*\*.+?\*\*\*|\*\*.+?\*\*|(?<![\w*])\*[^*\s][^*]*?\*(?![\w*])|`[^`]+`|\[[^\]]+\]\([^)]+\))")

    def inline(self, text, *tags):
        t = self.text
        pos = 0
        for m in self.INLINE.finditer(text):
            if m.start() > pos:
                t.insert("end", text[pos:m.start()], tags)
            tok = m.group(0)
            if tok.startswith("***"):
                self.inline(tok[3:-3], *(tags + ("bolditalic",)))
            elif tok.startswith("**"):
                self.inline(tok[2:-2], *(tags + ("bold",)))
            elif tok.startswith("`"):
                t.insert("end", tok[1:-1], tags + ("code",))
            elif tok.startswith("["):
                label, url = re.match(r"\[([^\]]+)\]\(([^)]+)\)", tok).groups()
                tag = f"link{len(t.tag_names())}"
                t.tag_configure(tag, foreground=self.link_color(), underline=True)
                t.tag_bind(tag, "<Button-1>", lambda _e, u=url: webbrowser.open(u))
                t.tag_bind(tag, "<Enter>", lambda _e: t.configure(cursor="hand2"))
                t.tag_bind(tag, "<Leave>", lambda _e: t.configure(cursor="arrow"))
                t.insert("end", label, tags + (tag,))
            else:
                self.inline(tok[1:-1], *(tags + ("italic",)))
            pos = m.end()
        if pos < len(text):
            t.insert("end", text[pos:], tags)

    TABLE_SEP = re.compile(r"\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*")
    LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")

    @staticmethod
    def split_row(line):
        """'| a | b |' -> ['a', 'b'] (\\| inside a cell is a literal bar)."""
        s = line.strip()
        if s.startswith("|"):
            s = s[1:]
        if s.endswith("|") and not s.endswith("\\|"):
            s = s[:-1]
        return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", s)]

    def is_table_start(self, lines, i):
        if i + 1 >= len(lines) or "|" not in lines[i]:
            return False
        if not self.TABLE_SEP.fullmatch(lines[i + 1].strip()) or "-" not in lines[i + 1]:
            return False
        return len(self.split_row(lines[i])) == len(self.split_row(lines[i + 1]))

    def table(self, header, aligns, rows):
        """A markdown table as a grid of cells (embedded in the text). Cell text is shown without
        the ** / * / ` marks; a cell holding a [link](url) turns blue and opens it when clicked."""
        t = self.text
        ncols = len(header)
        rows = [(r + [""] * ncols)[:ncols] for r in rows]

        def plain(s):
            s = self.LINK_RE.sub(lambda m: m.group(1), s)
            return re.sub(r"\*\*\*(.+?)\*\*\*|\*\*(.+?)\*\*|`([^`]+)`|(?<![\w*])\*([^*\s][^*]*?)\*(?![\w*])",
                          lambda m: next(g for g in m.groups() if g is not None), s)

        weights = []
        for c in range(ncols):
            longest = max(len(plain(x)) for x in [header[c]] + [r[c] for r in rows])
            weights.append(min(40, max(6, longest)))
        tw = t.winfo_width()
        self.img_w = tw             # a resize re-renders the page, so the table refits the new width
        self.has_images = True
        avail = max(160, (tw if tw > 100 else 520) - 70)
        wrap = [max(50, int(avail * w / sum(weights))) for w in weights]

        frame = tk.Frame(t, bg=App.FIELD_EDGE)
        anchor = {"l": "w", "c": "center", "r": "e"}
        for r, row in enumerate([header] + rows):
            is_head = r == 0
            bg = App.FIELD if is_head else (App.CARD if r % 2 else App.LOGBG)
            for c, cell in enumerate(row):
                link = self.LINK_RE.search(cell)
                whole_code = re.fullmatch(r"`[^`]+`", cell.strip()) is not None
                font = (App.FONT, 10, "bold") if is_head else ((App.MONO, 9) if whole_code else (App.FONT, 10))
                fg = App.ACCENT_TEXT if is_head else (App.ACCENT_SOFT if whole_code else App.TEXT)
                if link:
                    fg = self.link_color()
                    font = (font[0], font[1], "underline")
                lab = tk.Label(frame, text=plain(cell), font=font, fg=fg, bg=bg, wraplength=wrap[c],
                               justify={"l": "left", "c": "center", "r": "right"}[aligns[c]],
                               anchor=anchor[aligns[c]], padx=S(8), pady=S(4))
                if link:
                    url = link.group(2)
                    lab.configure(cursor="hand2")
                    lab.bind("<Button-1>", lambda _e, u=url: webbrowser.open(u))
                lab.grid(row=r, column=c, sticky="nsew", padx=(1 if c == 0 else 0, S(1)),
                         pady=(1 if r == 0 else 0, S(1)))
        for c in range(ncols):
            frame.grid_columnconfigure(c, weight=weights[c])
        self.tables.append(frame)
        t.window_create("end", window=frame, padx=0, pady=S(6))
        t.insert("end", "\n")

    def render(self, md):
        t = self.text
        in_code = False
        lines = strip_guide_comments(md.replace("\r\n", "\n")).split("\n")
        skip_to = 0                 # lines before this index were already used by a table
        for idx, raw in enumerate(lines):
            if idx < skip_to:
                continue
            line = raw.rstrip()
            if not in_code and self.is_table_start(lines, idx):
                header = self.split_row(lines[idx])
                aligns = []
                for spec in self.split_row(lines[idx + 1]):
                    left, right = spec.startswith(":"), spec.endswith(":")
                    aligns.append("c" if left and right else "r" if right else "l")
                end = idx + 2
                rows = []
                while end < len(lines) and lines[end].strip() and "|" in lines[end]:
                    rows.append(self.split_row(lines[end]))
                    end += 1
                self.table(header, aligns, rows)
                skip_to = end
                continue
            if line.strip().startswith("```"):
                in_code = not in_code
                continue
            if in_code:
                t.insert("end", (line or " ") + "\n", "codeblock")
                continue
            stripped = line.strip()
            if not stripped:
                t.insert("end", "\n", "dim")
                continue
            m = re.fullmatch(r'!\[([^\]]*)\]\(\s*([^)\s]+)(?:\s+"[^"]*")?\s*\)', stripped)
            if m:
                self.has_images = True
                src = m.group(2)
                web = is_web_url(src)
                status = self.web_status(src) if web else "ok"
                photo = self.load_image(src) if status == "ok" else None
                if photo is None and status == "loading":
                    t.insert("end", "Loading picture...\n", "dim")
                elif photo is None and web:
                    tag = f"link{len(t.tag_names())}"
                    t.tag_configure(tag, foreground=self.link_color(), underline=True)
                    t.tag_bind(tag, "<Button-1>", lambda _e, u=src: webbrowser.open(u))
                    t.tag_bind(tag, "<Enter>", lambda _e: t.configure(cursor="hand2"))
                    t.tag_bind(tag, "<Leave>", lambda _e: t.configure(cursor="arrow"))
                    t.insert("end", "Could not load the picture (no internet?) - ", "dim")
                    t.insert("end", "open it in the browser", (tag,))
                    t.insert("end", "\n")
                elif photo is None:
                    t.insert("end", f"[picture not found: {src}]\n", "dim")
                else:
                    self.photos.append(photo)
                    t.image_create("end", image=photo, padx=0, pady=S(6))
                    t.insert("end", "\n")
                continue
            m = re.match(r"(#{1,3})\s+(.*)", stripped)
            if m:
                level = len(m.group(1))
                if level == 2 and t.index("end-1c") not in ("1.0", self.div_end):
                    self.divider("h2")      # ridge marks where a new ## section starts
                self.inline(m.group(2), f"h{level}")
                t.insert("end", "\n")
                if level == 1:
                    self.divider("h1")      # bar under the # title
                continue
            if re.fullmatch(r"(-{3,}|\*{3,}|_{3,})", stripped):
                t.insert("end", "\u2500" * 48 + "\n", "rule")
                continue
            m = re.match(r"[-*+]\s+(.*)", stripped)
            if m:
                deep = (len(line) - len(line.lstrip())) >= 2
                tag = "bullet2" if deep else "bullet"
                t.insert("end", "\u25e6 " if deep else "\u2022 ", tag)
                self.inline(m.group(1), tag)
                t.insert("end", "\n")
                continue
            m = re.match(r"(\d+)[.)]\s+(.*)", stripped)
            if m:
                t.insert("end", f"{m.group(1)}. ", "bullet")
                self.inline(m.group(2), "bullet")
                t.insert("end", "\n")
                continue
            if stripped.startswith(">"):
                self.inline(stripped.lstrip("> ").strip(), "quote")
                t.insert("end", "\n")
                continue
            self.inline(stripped, )
            t.insert("end", "\n")

    @staticmethod
    def link_color():
        """Links are always blue (whatever the theme's accent is); a darker blue on light themes."""
        try:
            c = App.CARD.lstrip("#")
            lum = 0.299 * int(c[0:2], 16) + 0.587 * int(c[2:4], 16) + 0.114 * int(c[4:6], 16)
        except (ValueError, IndexError, AttributeError):
            lum = 0
        return "#1a5fd0" if lum > 150 else "#4da3ff"

    def setup_tags(self):
        t, f = self.text, App.FONT
        t.tag_configure("h1", font=(f, 16, "bold"), spacing1=10, spacing3=6)
        t.tag_configure("h2", font=(f, 13, "bold"), foreground=App.ACCENT_TEXT, spacing1=10, spacing3=4)
        t.tag_configure("h3", font=(f, 11, "bold"), spacing1=8, spacing3=2)
        t.tag_configure("bold", font=(f, 10, "bold"))
        t.tag_configure("italic", font=(f, 10, "italic"))
        t.tag_configure("bolditalic", font=(f, 10, "bold italic"))
        t.tag_configure("code", font=(App.MONO, 9), background=App.LOGBG, foreground=App.ACCENT_SOFT)
        t.tag_configure("codeblock", font=(App.MONO, 9), background=App.LOGBG, lmargin1=12,
                        lmargin2=12, spacing1=0, spacing3=0)
        t.tag_configure("quote", foreground=App.SUB, lmargin1=14, lmargin2=14)
        t.tag_configure("bullet", lmargin1=14, lmargin2=30)
        t.tag_configure("bullet2", lmargin1=36, lmargin2=52)
        t.tag_configure("rule", font=(f, 4), foreground=App.BORDER)
        t.tag_configure("dim", foreground=App.SUB)
        t.tag_configure("link", foreground=self.link_color(), underline=True)
        t.tag_bind("link", "<Enter>", lambda _e: t.configure(cursor="hand2"))
        t.tag_bind("link", "<Leave>", lambda _e: t.configure(cursor="arrow"))


class TabButton(tk.Frame):
    """A tab: icon + name, a highlighted pill and an accent line under it when active."""

    def __init__(self, parent, text, icon, command, bg=None):
        self.base = bg or App.BG
        super().__init__(parent, bg=self.base, cursor="hand2")
        self.icon, self.on, self.hot = icon, False, False
        self.body = tk.Frame(self, bg=self.base)
        self.body.pack(side="top", fill="both", expand=True)
        self.row = tk.Frame(self.body, bg=self.base)
        self.row.pack(expand=True, padx=S(16), pady=S(8))
        self.cv = block_icon(self.row, icon, 18, App.SUB, self.base)
        self.cv.pack(side="left")
        self.lbl = tk.Label(self.row, text=text, font=(App.FONT, 10, "bold"), bg=self.base,
                            fg=App.SUB, padx=S(7))
        self.lbl.pack(side="left")
        self.line = tk.Frame(self, bg=self.base, height=S(3))
        self.line.pack(side="bottom", fill="x")
        for w in (self, self.body, self.row, self.cv, self.lbl):
            w.configure(cursor="hand2")
            w.bind("<Button-1>", lambda _e: command())
            w.bind("<Enter>", lambda _e: self._hover(True))
            w.bind("<Leave>", lambda _e: self._hover(False))
        self.paint()

    def _hover(self, on):
        self.hot = on
        self.paint()

    def set_active(self, on):
        self.on = on
        self.paint()

    def paint(self):
        bg = App.ACCENT_BG if self.on else (App.FIELD_HOVER if self.hot else self.base)
        fg = App.ACCENT_TEXT if self.on else (App.TEXT if self.hot else App.SUB)
        for w in (self.body, self.row, self.lbl):
            w.configure(bg=bg)
        self.lbl.configure(fg=fg)
        self.cv.configure(bg=bg)
        draw_block_icon(self.cv, self.icon, 18, fg)
        self.line.configure(bg=App.ACCENT if self.on else self.base)


class GuideWindow(MarkdownView, tk.Toplevel):
    """Guide: shows guides/<name>.md (or build_<name>.md) of the picked config (Blood Awakening ->
    build_blood.md, Discord -> webhook.md, see GUIDE_NAMES). No tabs, just the one page.
    Markdown: # headings, **bold**, *italic*, `code`, ``` blocks, - / 1. lists, > quotes, ---, [links](url)
    (blue), | tables | (header row + --- separator row, :--- / :---: / ---: for alignment),
    and pictures on their own line: ![text](images/pic.png) - the path is inside the guides folder
    (png / jpg / webp / bmp), or a web address: ![text](https://site/pic.png) - downloaded once and
    cached. Big pictures are shrunk to fit the window width."""

    def __init__(self, settings_win, family, owner=None, geo=None):
        super().__init__(owner or settings_win)
        prepare_window(self)
        self.sw = settings_win
        self.owner = owner or settings_win      # the macro editor, for its Help window
        self.family = family
        self.folder = None          # set while a macro's own guide is shown
        self.title(self.window_title())
        try:
            self.iconbitmap(asset_path(ICON_FILE))
        except (tk.TclError, OSError):
            pass
        self.configure(bg=App.BG)
        self.transient(self.owner)
        self.attributes("-topmost", True)
        self.minsize(S(460), S(400))
        self.protocol("WM_DELETE_WINDOW", lambda: fade_close(self))

        wrap = tk.Frame(self, bg=App.CARD, highlightbackground=App.BORDER,
                        highlightthickness=App.CARD_BW)
        wrap.pack(side="top", fill="both", expand=True, padx=S(18), pady=S(16))
        self.text = tk.Text(wrap, bg=App.CARD, fg=App.TEXT, font=(App.FONT, 10), wrap="word",
                            relief="flat", bd=0, padx=S(16), pady=S(12), cursor="arrow",
                            highlightthickness=0, spacing1=2, spacing3=2)
        scroll = ttk.Scrollbar(wrap, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        self.init_view()
        self.text.bind("<Configure>", lambda _e: self.on_resize(), add="+")
        self.text.bind("<Key>", lambda e: "break" if e.state & 4 == 0 else None)   # read-only
        self.bind("<MouseWheel>", lambda e: self.text.yview_scroll(-1 if e.delta > 0 else 1, "units"))

        self.geometry(geo or f"{S(560)}x{S(640)}+{settings_win.winfo_x() + 40}+{settings_win.winfo_y() + 40}")
        remember_window(self, "help" if family.endswith(" help") else "guide")
        self.load()
        style_title_bar(self, App.BG)
        nav_attach(self, "help" if family.endswith(" help") else "guide", settings_win.app)
        reveal_window(self)
        self.lift()
        self.focus_force()

    def show_pack(self, folder, name):
        self.folder = folder
        self.title(f"ymir - guide - {name}")
        self.load()

    def window_title(self):
        if self.family.endswith(" help"):
            return "ymir - help"
        return f"ymir - guide - {self.family}"

    def set_family(self, family):
        self.folder = None
        self.family = family
        self.title(self.window_title())
        self.load()

    def load(self):
        name = GUIDE_NAMES.get(self.family, re.sub(r"\W+", "_", self.family.lower()))
        fname = f"build_{name}.md"
        if not os.path.exists(guide_path(fname)):
            fname = f"{name}.md"
        try:
            path = os.path.join(self.folder, "guide.md") if self.folder else guide_path(fname)
            with open(path, "r", encoding="utf-8-sig") as fh:
                md = fh.read()
        except (OSError, UnicodeDecodeError):
            md = None
        t = self.text
        t.configure(state="normal")
        for d in self.dividers:
            d.destroy()
        self.dividers = []
        for tb in self.tables:
            tb.destroy()
        self.tables = []
        self.photos = []
        self.has_images = False
        t.delete("1.0", "end")
        self.div_end = "1.0"
        if md is None:
            t.insert("end", f"Nothing here yet.\n", "h3")
            t.insert("end", f"Add {GUIDE_FOLDER}/{fname} next to the macro and it shows up here.", "dim")
        else:
            self.render(md)
        t.configure(state="disabled")
        t.yview_moveto(0)

class HelpWindow(GuideWindow):
    """The macro editor's Help: two tabs (Script / Blocks), each showing its own markdown file
    (guides/syntax_script.md, guides/syntax_blocks.md)."""
    TABS = (("Script help", "Script", "tab_script"), ("Block help", "Blocks", "tab_blocks"))

    def __init__(self, settings_win, family, owner, geo=None):
        super().__init__(settings_win, family, owner, geo)
        bar = tk.Frame(self, bg=App.BG)
        bar.pack(side="top", fill="x", padx=S(18), pady=(S(14), 0), before=self.text.master)
        self.tab_btns = {}
        for i, (fam, label, icon) in enumerate(self.TABS):
            bar.columnconfigure(i, weight=1, uniform="helptab")        # both tabs share the width
            b = TabButton(bar, label, icon, lambda f=fam: self.set_family(f))
            b.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 4, 0))
            self.tab_btns[fam] = b
        self.paint_tabs()

    def paint_tabs(self):
        for fam, b in getattr(self, "tab_btns", {}).items():
            b.set_active(fam == self.family)

    def set_family(self, family):
        super().set_family(family)
        self.paint_tabs()


class GuidePreview(MarkdownView, tk.Frame):
    """Live preview of the guide being written in the macro editor."""

    def __init__(self, parent, source, folders):
        super().__init__(parent, bg=App.CARD, highlightbackground=App.BORDER,
                         highlightthickness=App.CARD_BW)
        self.source = source        # () -> the markdown in the editor
        self.folders = folders      # () -> folders that can hold its pictures, first match wins
        self.folder = None
        self.text = tk.Text(self, bg=App.CARD, fg=App.TEXT, font=(App.FONT, 10), wrap="word",
                            relief="flat", bd=0, padx=S(16), pady=S(12), cursor="arrow", width=1,
                            highlightthickness=0, spacing1=2, spacing3=2)
        scroll = ttk.Scrollbar(self, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        self.init_view()
        self.text.configure(state="disabled")
        self.text.bind("<Configure>", lambda _e: self.on_resize(), add="+")

    def image_path(self, rel):
        first = None
        for folder in self.folders():
            self.folder = folder
            path = super().image_path(rel)
            first = first or path
            if path and os.path.isfile(path):
                return path
        return first

    def load(self):
        md = self.source()
        self.folder = self.folders()[0]
        t = self.text
        top = t.yview()[0]
        t.configure(state="normal")
        for w in self.dividers + self.tables:
            w.destroy()
        self.dividers, self.tables, self.photos = [], [], []
        self.has_images = False
        t.delete("1.0", "end")
        for tag in t.tag_names():
            if re.fullmatch(r"link\d+", tag):
                t.tag_delete(tag)
        self.div_end = "1.0"
        if md.strip():
            self.render(md)
        else:
            t.insert("end", "Nothing to preview yet.\n", "h3")
            t.insert("end", "Write on the left, or press 'Template'.", "dim")
        t.configure(state="disabled")
        t.update_idletasks()
        self.fit_dividers()
        t.yview_moveto(top)


def image_conf_default(filename):
    """The built-in confidence (match threshold) of a picture, before its slider was moved."""
    return CUSTOM_IMG_THRESHOLD


def image_conf(filename, default=None):
    """How well a picture has to match to count as seen: its slider in Settings > Fix image
    detection if it was moved, else `default` (or the picture's built-in value)."""
    v = settings.get("image_conf", {}).get(filename)
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(min(IMAGE_CONF_MAX, max(IMAGE_CONF_MIN, v)))
    return image_conf_default(filename) if default is None else default


def set_image_conf(filename, value):
    """Remember a slider value (a value equal to the default just forgets the override)."""
    v = round(float(min(IMAGE_CONF_MAX, max(IMAGE_CONF_MIN, value))), 2)
    store = settings.setdefault("image_conf", {})
    if abs(v - image_conf_default(filename)) < 0.005:
        store.pop(filename, None)
    else:
        store[filename] = v


def all_picture_names():
    """Every picture that has a Confidence slider: the ones your macros use."""
    return [n for n, _u in macro_picture_list()]


ASSET_LIST = ()      # (label, file name) of pictures that ship with ymir - none: every picture is yours


def clipboard_image():
    """The screenshot currently on the clipboard (Win+Shift+S, Print Screen, a copied picture) as
    a BGR array, or None. Windows only, no extra package needed."""
    if sys.platform != "win32":
        return None
    import ctypes.wintypes as wt
    u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
    u32.OpenClipboard.argtypes = [wt.HWND]
    u32.GetClipboardData.argtypes = [wt.UINT]
    u32.GetClipboardData.restype = wt.HANDLE
    k32.GlobalLock.argtypes = [wt.HANDLE]
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalUnlock.argtypes = [wt.HANDLE]
    k32.GlobalSize.argtypes = [wt.HANDLE]
    k32.GlobalSize.restype = ctypes.c_size_t
    CF_DIB = 8
    opened = False
    for _ in range(10):                       # the clipboard may be busy for a moment
        if u32.OpenClipboard(None):
            opened = True
            break
        time.sleep(0.05)
    if not opened:
        return None
    data = None
    try:
        handle = u32.GetClipboardData(CF_DIB)
        if handle:
            ptr = k32.GlobalLock(handle)
            if ptr:
                try:
                    data = ctypes.string_at(ptr, k32.GlobalSize(handle))
                finally:
                    k32.GlobalUnlock(handle)
    finally:
        u32.CloseClipboard()
    if not data or len(data) < 40:
        return None
    try:
        import struct
        hdr, = struct.unpack_from("<I", data, 0)
        bpp, = struct.unpack_from("<H", data, 14)
        comp, = struct.unpack_from("<I", data, 16)
        used, = struct.unpack_from("<I", data, 32)
        masks = 12 if (hdr == 40 and comp == 3) else 16 if (hdr == 40 and comp == 6) else 0
        palette = used * 4 if used else ((1 << bpp) * 4 if bpp <= 8 else 0)
        offset = 14 + hdr + masks + palette
        bmp = b"BM" + struct.pack("<IHHI", 14 + len(data), 0, 0, offset) + data
        return cv2.imdecode(np.frombuffer(bmp, dtype=np.uint8), cv2.IMREAD_COLOR)
    except Exception:  # noqa: BLE001
        return None


def save_override_image(img, filename):
    """Write a picture (BGR array) into asset_override under the macro's file name, as a PNG."""
    dest = os.path.join(ensure_override_dir(), filename)
    try:
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        ok, buf = cv2.imencode(".png", img)
        if not ok:
            return False
        buf.tofile(dest)
    except Exception:  # noqa: BLE001
        return False
    return True


def import_override_picture(src_path, filename):
    """Copy a picture the user picked into asset_override under the macro's file name (always a
    PNG, so jpg / bmp screenshots work too). Returns True when it worked."""
    img = _read_image(src_path)
    return img is not None and save_override_image(img, filename)


def remove_override_picture(filename):
    path = override_path(filename)
    if not path:
        return True
    try:
        os.remove(path)
        return True
    except OSError:
        return False


# ------------- asset test (Asset override window > Test) -------------
def asset_test_entries():
    """[(file name, {look: picture}, threshold, mask function, size kind)] for every picture your
    macros use, loaded the way the macro loads it. A picture that can't be loaded gets an empty dict."""
    entries = []
    for name, _users in macro_picture_list():
        try:
            tpls = {"normal": load_template(name)}
        except FileNotFoundError:
            tpls = {}
        entries.append((name, tpls, CUSTOM_IMG_THRESHOLD, None, None))
    return entries


def asset_test_scan(screen, entries, scale):
    """Look for every picture on one screenshot (already scaled to 1080p size).
    Returns {file name: True (seen) / False (not seen) / None (no picture)}."""
    relax_by = SCALE_THRESHOLD_RELAX if abs(scale - 1.0) > 0.01 else 0.0
    sources, smalls, out = {}, {}, {}
    for filename, tpls, thr, mask, kind in entries:
        if not tpls:
            out[filename] = None
            continue
        thr = image_conf(filename) - relax_by       # the Confidence slider of that picture
        sizes = None
        if mask not in sources:
            sources[mask] = mask(screen) if mask else screen
        src = sources[mask]
        seen = False
        for tpl in tpls.values():
            if sizes:
                if mask not in smalls:
                    smalls[mask] = cv2.resize(src, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
                m, _size = _any_size_match(src, smalls[mask], tpl, sizes)
                score = m[2] if m else -1.0
            else:
                th, tw = tpl.shape[:2]
                if th > src.shape[0] or tw > src.shape[1]:
                    continue
                score = cv2.minMaxLoc(cv2.matchTemplate(src, tpl, cv2.TM_CCOEFF_NORMED))[1]
            if score >= thr:
                seen = True
                break
        out[filename] = seen
    return out


class ConfSlider(ScaledCanvas):
    """A slim slider for a picture's confidence (IMAGE_CONF_MIN .. IMAGE_CONF_MAX, steps of 0.01).
    A small tick marks the default. Drag it; on_change(v) fires while dragging, on_release(v)
    when the mouse is let go. Double-click puts it back on the default (when it has one)."""
    PAD = 10

    def __init__(self, parent, value, default=None, on_change=None, on_release=None, bg=None):
        super().__init__(parent, height=24, bg=bg or App.CARD, highlightthickness=0, bd=0,
                         cursor="hand2")
        self.value = round(float(min(IMAGE_CONF_MAX, max(IMAGE_CONF_MIN, value))), 2)
        self.default = default
        self.on_change, self.on_release = on_change, on_release
        self.bind("<Configure>", lambda _e: self.redraw())
        self.bind("<Button-1>", self._drag)
        self.bind("<B1-Motion>", self._drag)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<Double-Button-1>", self._reset)

    def _x(self, v):
        w = max(self.winfo_width(), 2 * self.PAD + 10)
        return self.PAD + (w - 2 * self.PAD) * (v - IMAGE_CONF_MIN) / (IMAGE_CONF_MAX - IMAGE_CONF_MIN)

    def _value_at(self, x):
        w = max(self.winfo_width(), 2 * self.PAD + 10)
        t = (x - self.PAD) / (w - 2 * self.PAD)
        v = IMAGE_CONF_MIN + min(1.0, max(0.0, t)) * (IMAGE_CONF_MAX - IMAGE_CONF_MIN)
        return round(v, 2)

    def redraw(self):
        try:
            self.delete("all")
            w = max(self.winfo_width(), 2 * self.PAD + 10)
            y = 12
            self.create_line(self.PAD, y, w - self.PAD, y, width=4, fill=App.FIELD_EDGE,
                             capstyle="round")
            x = self._x(self.value)
            self.create_line(self.PAD, y, x, y, width=4, fill=App.ACCENT, capstyle="round")
            if self.default is not None:
                dx = self._x(self.default)
                self.create_line(dx, y - 7, dx, y + 7, width=1, fill=App.SUB)
            self.create_oval(x - 7, y - 7, x + 7, y + 7, fill=App.TEXT, outline=App.ACCENT, width=2)
        except tk.TclError:
            pass

    def set(self, value):
        """Move the knob without firing on_change."""
        self.value = round(float(min(IMAGE_CONF_MAX, max(IMAGE_CONF_MIN, value))), 2)
        self.redraw()

    def _drag(self, e):
        v = self._value_at(e.x)
        if v != self.value:
            self.value = v
            self.redraw()
            if self.on_change:
                self.on_change(v)

    def _release(self, _e):
        if self.on_release:
            self.on_release(self.value)

    def _reset(self, _e):
        if self.default is None:
            return
        self.value = round(float(self.default), 2)
        self.redraw()
        if self.on_change:
            self.on_change(self.value)
        if self.on_release:
            self.on_release(self.value)


class ImageEditorWindow(tk.Toplevel):
    """Fix image detection > Change: edit a picture - drag a box and Crop, Rotate, Undo, Reset.
    Save writes it into asset_override under the picture's name (a built-in picture becomes
    the user's own copy). Always its own window, even with 'Less windows' on."""
    MAX_ZOOM = 12

    def __init__(self, asset_win, filename, label, img, from_builtin):
        super().__init__(asset_win)
        prepare_window(self)
        self.asset, self.filename, self.label = asset_win, filename, label
        self.from_builtin = from_builtin        # the picture shown is a built-in (1080p) one
        self.orig = None if img is None else img.copy()
        self.orig_builtin = from_builtin
        self.img = None if img is None else img.copy()
        self.undo_stack = []                    # [(picture, from_builtin)]
        self.sel = None                         # (x1, y1, x2, y2) in picture pixels
        self.drag0 = None
        self.photo = None
        self.k, self.ox, self.oy = 1.0, 0, 0
        self.title("ymir - edit picture")
        try:
            self.iconbitmap(asset_path(ICON_FILE))
        except (tk.TclError, OSError):
            pass
        self.configure(bg=App.BG)
        self.transient(asset_win)
        self.attributes("-topmost", True)
        self.minsize(S(520), S(420))
        sw = asset_win.sw

        bottom = tk.Frame(self, bg=App.BG)
        bottom.pack(side="bottom", fill="x", padx=S(18), pady=(S(8), S(14)))
        sw.flat_button(bottom, "Save", self.save).pack(side="right")
        sw.flat_button(bottom, "Cancel", self.close).pack(side="right", padx=(0, S(8)))
        self.info = tk.Label(bottom, text="", font=(App.FONT, 9), fg=App.SUB, bg=App.BG,
                             anchor="w")
        self.info.pack(side="left", padx=(0, S(10)))
        sw.flat_button(bottom, "Open", self.open_file).pack(side="left")   # after the size text

        tk.Label(self, text=f"Edit: {label}", font=(App.FONT, 11, "bold"), fg=App.TEXT,
                 bg=App.BG, anchor="w").pack(side="top", fill="x", padx=S(18), pady=(S(14), 0))
        tk.Label(self, text="Drag on the picture to select an area, then press Crop. Open = pick a "
                            "picture file to use instead. "
                            + ("This is a built-in picture: Save makes your own copy of it "
                               "in asset_override." if from_builtin else
                               "Save puts your picture in asset_override."),
                 font=(App.FONT, 9), fg=App.SUB, bg=App.BG, anchor="w", justify="left",
                 wraplength=S(640)).pack(side="top", fill="x", padx=S(18), pady=(0, S(8)))
        tools = tk.Frame(self, bg=App.BG)
        tools.pack(side="top", fill="x", padx=S(18), pady=(0, S(8)))
        for text, cmd in (("Crop", self.crop), ("Undo", self.undo), ("Reset", self.reset_all)):
            sw.flat_button(tools, text, cmd).pack(side="left", padx=(0, S(6)))

        self.canvas = tk.Canvas(self, bg=App.LOGBG, highlightthickness=1,
                                highlightbackground=App.BORDER, bd=0, cursor="crosshair")
        self.canvas.pack(side="top", fill="both", expand=True, padx=S(18), pady=(0, S(4)))
        self.canvas.bind("<Configure>", lambda _e: self.redraw())
        self.canvas.bind("<Button-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._motion)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.bind("<Return>", lambda _e: self.crop())
        self.bind("<Escape>", lambda _e: self._clear_sel())
        self.bind("<Control-z>", lambda _e: self.undo())

        self.update_idletasks()
        x, y = asset_win.winfo_x() + 40, asset_win.winfo_y() + 40
        self.geometry(f"{S(720)}x{S(580)}+{x}+{y}")
        remember_window(self, "picture_editor")
        style_title_bar(self, App.BG)
        self.protocol("WM_DELETE_WINDOW", self.close)
        reveal_window(self)
        self.lift()
        self.focus_force()
        self._update_info()

    # ----- drawing -----
    def _update_info(self, note=None):
        if self.img is None:
            text = "No picture yet - press Open to pick one"
        else:
            h, w = self.img.shape[:2]
            text = f"{w} x {h} px"
        if self.sel:
            text += f"   -   selection {self.sel[2] - self.sel[0]} x {self.sel[3] - self.sel[1]}"
        if note:
            text = note
        try:
            self.info.configure(text=text)
        except tk.TclError:
            pass

    def redraw(self):
        try:
            cw, ch = self.canvas.winfo_width(), self.canvas.winfo_height()
            if cw < 40 or ch < 40:
                return
            if self.img is None:
                self.canvas.delete("all")
                self.canvas.create_text(cw // 2, ch // 2, text="No picture yet.\nPress Open to pick one.",
                                        fill=App.SUB, font=(App.FONT, 11), justify="center")
                return
            h, w = self.img.shape[:2]
            k = max(0.05, min((cw - 24) / w, (ch - 24) / h, self.MAX_ZOOM))
            dw, dh = max(1, round(w * k)), max(1, round(h * k))
            shown = cv2.resize(self.img, (dw, dh),
                               interpolation=cv2.INTER_NEAREST if k >= 1 else cv2.INTER_AREA)
            ok, buf = cv2.imencode(".png", shown)
            if not ok:
                return
            self.photo = tk.PhotoImage(data=base64.b64encode(buf.tobytes()))
            self.k, self.ox, self.oy = k, (cw - dw) // 2, (ch - dh) // 2
            self.canvas.delete("all")
            self.canvas.create_rectangle(self.ox - 1, self.oy - 1, self.ox + dw, self.oy + dh,
                                         outline=App.FIELD_EDGE)
            self.canvas.create_image(self.ox, self.oy, anchor="nw", image=self.photo)
            self._draw_sel()
        except tk.TclError:
            pass

    def _draw_sel(self):
        self.canvas.delete("sel")
        if not self.sel:
            return
        h, w = self.img.shape[:2]
        x1, y1, x2, y2 = self.sel
        cx1, cy1 = self.ox + x1 * self.k, self.oy + y1 * self.k
        cx2, cy2 = self.ox + x2 * self.k, self.oy + y2 * self.k
        L, T = self.ox, self.oy
        R, B = self.ox + w * self.k, self.oy + h * self.k
        for box in ((L, T, R, cy1), (L, cy2, R, B), (L, cy1, cx1, cy2), (cx2, cy1, R, cy2)):
            self.canvas.create_rectangle(*box, fill="#000000", stipple="gray50", outline="",
                                         tags="sel")
        self.canvas.create_rectangle(cx1, cy1, cx2, cy2, outline=App.ACCENT, width=2,
                                     dash=(4, 3), tags="sel")

    # ----- selecting -----
    def _to_img(self, cx, cy):
        if self.img is None:
            return 0, 0
        h, w = self.img.shape[:2]
        x = min(w, max(0, round((cx - self.ox) / self.k)))
        y = min(h, max(0, round((cy - self.oy) / self.k)))
        return x, y

    def _press(self, e):
        if self.img is None:
            return
        self.drag0 = self._to_img(e.x, e.y)
        self.sel = None
        self._draw_sel()

    def _motion(self, e):
        if not self.drag0:
            return
        x, y = self._to_img(e.x, e.y)
        x0, y0 = self.drag0
        self.sel = (min(x0, x), min(y0, y), max(x0, x), max(y0, y))
        self._draw_sel()
        self._update_info()

    def _release(self, _e):
        self.drag0 = None
        if self.sel and (self.sel[2] - self.sel[0] < 2 or self.sel[3] - self.sel[1] < 2):
            self.sel = None
        self._draw_sel()
        self._update_info()

    def _clear_sel(self):
        self.sel = None
        self._draw_sel()
        self._update_info()

    # ----- editing -----
    def _push(self):
        self.undo_stack.append((None if self.img is None else self.img.copy(), self.from_builtin))

    def open_file(self):
        """Open: pick a picture file; it replaces what is shown here (Undo brings it back)."""
        path = filedialog.askopenfilename(
            parent=self, title=f"Pick your picture for: {self.label}",
            filetypes=[("Pictures", "*.png *.jpg *.jpeg *.bmp"), ("All files", "*.*")])
        self.lift()
        if not path:
            return
        img = _read_image(path)
        if img is None:
            self._update_info("Could not read that picture.")
            return
        self._push()
        self.img = img
        self.from_builtin = False               # a picture from the user: already on their screen size
        self.sel = None
        self.redraw()
        self._update_info()

    def crop(self):
        if self.img is None:
            self._update_info("Press Open to pick a picture first.")
            return
        if not self.sel:
            self._update_info("Drag on the picture to select an area first.")
            return
        x1, y1, x2, y2 = self.sel
        self._push()
        self.img = self.img[y1:y2, x1:x2].copy()
        self.sel = None
        self.redraw()
        self._update_info()

    def undo(self):
        if not self.undo_stack:
            return
        self.img, self.from_builtin = self.undo_stack.pop()
        self.sel = None
        self.redraw()
        self._update_info()

    def reset_all(self):
        if self.undo_stack:
            self._push()
            self.img = None if self.orig is None else self.orig.copy()
            self.from_builtin = self.orig_builtin
            self.sel = None
            self.redraw()
            self._update_info()

    def _changed(self):
        return bool(self.undo_stack)

    # ----- leaving -----
    def save(self):
        img = self.img
        if img is None:
            self._update_info("Press Open to pick a picture first.")
            return
        if self.from_builtin:
            # a built-in picture is 1080p; the user's own pictures are scaled with the screen when
            # loaded, so scale it up first - it then matches exactly like the built-in one did
            scale = _screen_scale()
            if abs(scale - 1.0) > 0.01:
                img = cv2.resize(img, None, fx=scale, fy=scale,
                                 interpolation=cv2.INTER_CUBIC if scale > 1 else cv2.INTER_AREA)
        if not save_override_image(img, self.filename):
            self._update_info("Could not save the picture.")
            return
        try:
            self.asset.edited(self.filename, self.label)
        except tk.TclError:
            pass
        fade_close(self)

    def close(self):
        if self._changed() and not messagebox.askyesno(
                "ymir", "Throw away your edits?", parent=self):
            self.lift()
            return
        fade_close(self)


class AssetOverrideWindow(tk.Toplevel):
    """Every picture the macro looks for, with a thumbnail and a Change button. A picture chosen
    here is saved into asset_override with the right name, so the macro uses it instead of the
    built-in one (see load_template)."""
    THUMB_W, THUMB_H = 120, 44

    def __init__(self, settings_win):
        super().__init__(settings_win)
        prepare_window(self)
        self.sw = settings_win
        self.thumbs = []                  # keep the PhotoImages alive
        self.testing = False              # the Test button: look for the pictures on screen, live
        self.test_seen = {}               # file name -> True / False / None, written by the test thread
        self.test_rect = None             # where this window is (it is blacked out of the screenshot)
        self.test_dirty = False           # a picture changed: the test thread loads them again
        self.test_stop = None
        self.test_job = None
        self.indicators = {}              # file name -> the little "Seen / Not seen" label
        self.row_conf = {}                # file name -> (slider, update function) of the rows on screen
        self.editor_win = None            # the picture editor (its own window)
        self.names = all_picture_names()  # every picture with a Confidence slider
        self.title("ymir - fix image detection")
        try:
            self.iconbitmap(asset_path(ICON_FILE))
        except (tk.TclError, OSError):
            pass
        self.configure(bg=App.BG)
        self.transient(settings_win)
        self.attributes("-topmost", True)
        self.minsize(S(560), S(360))

        # bottom bar first, so it always stays visible
        bottom = tk.Frame(self, bg=App.BG)
        bottom.pack(side="bottom", fill="x", padx=S(18), pady=(S(8), S(14)))
        self.sw.flat_button(bottom, "Open folder", open_override_folder).pack(side="left")
        self.test_btn = self.sw.flat_button(bottom, "Test", self.toggle_test)
        self.test_btn.pack(side="left", padx=(S(8), 0))
        self.note = tk.Label(bottom, text="", font=(App.FONT, 9), fg=App.SUB, bg=App.BG,
                             anchor="w", justify="left", wraplength=S(250))
        self.note.pack(side="left", padx=(S(12), 0), fill="x", expand=True)

        tk.Label(self, text="Pictures the macro looks for", font=(App.FONT, 11, "bold"),
                 fg=App.TEXT, bg=App.BG, anchor="w").pack(side="top", fill="x", padx=S(18), pady=(S(14), 0))
        tk.Label(self, text="Change = edit the picture (crop it, or open a file to use instead).  "
                            "Paste = use the screenshot on your clipboard.",
                 font=(App.FONT, 9), fg=App.SUB, bg=App.BG, anchor="w", justify="left",
                 wraplength=S(580)).pack(side="top", fill="x", padx=S(18), pady=(0, S(8)))
        # toggle: show the Confidence sliders (the values stay in use while they are hidden)
        trow = tk.Frame(self, bg=App.BG)
        trow.pack(side="top", fill="x", padx=S(18), pady=(0, S(8)))
        self.v_show_conf = tk.BooleanVar(value=bool(settings.get("show_conf")))
        tsw = ToggleSwitch(trow, self.v_show_conf, self.on_show_conf, parent_bg=App.BG)
        tsw.pack(side="left")
        tlbl = tk.Label(trow, text="Show confidence sliders", font=(App.FONT, 10), fg=App.TEXT,
                        bg=App.BG, cursor="hand2")
        tlbl.pack(side="left", padx=(S(10), 0))
        tlbl.bind("<Button-1>", tsw.flip)
        self._build_master()

        # one tab: the pictures your macros use
        self.tab = "Macros"
        tabs = tk.Frame(self, bg=App.BG)
        tabs.pack(side="top", fill="x", padx=S(18), pady=(0, S(8)))
        self.tabs_frame = tabs
        self._place_master()
        self.tab_btns = {}
        for name in ("Macros",):
            lb = tk.Label(tabs, text=name, font=(App.FONT, 10, "bold"), padx=S(18), pady=S(5),
                          cursor="hand2")
            lb.pack(side="left", padx=(0, S(6)))
            lb.bind("<Button-1>", lambda _e, n=name: self.set_tab(n))
            self.tab_btns[name] = lb
        self._style_tabs()

        wrap = tk.Frame(self, bg=App.BG)
        wrap.pack(side="top", fill="both", expand=True, padx=(S(18), S(8)))
        self.canvas = tk.Canvas(wrap, bg=App.BG, highlightthickness=0, bd=0)
        self.scroll = ttk.Scrollbar(wrap, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scroll.set)
        self.scroll.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=App.BG)
        self.inner_id = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>",
                        lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>",
                         lambda e: self.canvas.itemconfigure(self.inner_id, width=e.width))
        self.bind("<MouseWheel>", self._wheel)

        self.refresh()
        self.update_idletasks()
        x, y = settings_win.winfo_x() + 30, settings_win.winfo_y() + 30
        self.geometry(f"640x640+{x}+{y}")
        remember_window(self, "pictures")
        style_title_bar(self, App.BG)
        self.protocol("WM_DELETE_WINDOW", lambda: fade_close(self))
        nav_attach(self, "images", settings_win.app)
        reveal_window(self)
        self.lift()
        self.focus_force()

    # ----- confidence sliders -----
    def _build_master(self):
        """The slider on top: moving it sets the confidence of EVERY picture to that value."""
        box = tk.Frame(self, bg=App.CARD, highlightbackground=App.BORDER,
                       highlightthickness=App.CARD_BW)
        self.master_box = box                 # packed by _place_master() while the toggle is on
        top = tk.Frame(box, bg=App.CARD)
        top.pack(fill="x", padx=S(12), pady=(S(8), 0))
        tk.Label(top, text="Confidence - all pictures", font=(App.FONT, 10, "bold"), fg=App.TEXT,
                 bg=App.CARD, anchor="w").pack(side="left")
        reset = tk.Label(top, text="Reset all", font=(App.FONT, 8), fg=App.SUB, bg=App.CARD,
                         cursor="hand2")
        reset.pack(side="right")
        reset.bind("<Button-1>", lambda _e: self.reset_all_conf())
        reset.bind("<Enter>", lambda _e: reset.configure(fg=App.TEXT))
        reset.bind("<Leave>", lambda _e: reset.configure(fg=App.SUB))
        row = tk.Frame(box, bg=App.CARD)
        row.pack(fill="x", padx=S(12), pady=(S(2), 0))
        self.master_val = tk.Label(row, text="", font=(App.FONT, 10, "bold"), fg=App.TEXT,
                                   bg=App.CARD, width=6, anchor="e")
        self.master_val.pack(side="right")
        avg, _same = self._avg_conf()
        self.master_slider = ConfSlider(row, avg, None, on_change=self._master_change,
                                        on_release=self._master_release, bg=App.CARD)
        self.master_slider.pack(side="left", fill="x", expand=True)
        tk.Label(box, text="Higher = stricter (fewer false hits). Lower = the picture is found more "
                           "easily. This one sets every picture to the same value; the tick on a "
                           "slider marks its default (double-click a slider to go back to it).",
                 font=(App.FONT, 8), fg=App.SUB, bg=App.CARD, anchor="w", justify="left",
                 wraplength=S(580)).pack(fill="x", padx=S(12), pady=(0, S(8)))
        self._update_master_label()

    def _place_master(self):
        """Show / hide the all-pictures slider according to the toggle."""
        try:
            if settings.get("show_conf"):
                self.master_box.pack(side="top", fill="x", padx=S(18), pady=(0, S(8)),
                                     before=self.tabs_frame)
            else:
                self.master_box.pack_forget()
        except tk.TclError:
            pass

    def on_show_conf(self):
        settings["show_conf"] = bool(self.v_show_conf.get())
        save_stats()
        self._place_master()
        self.refresh()                        # the rows add / drop their sliders

    def _avg_conf(self):
        vals = [image_conf(n) for n in self.names] or [CUSTOM_IMG_THRESHOLD]
        return sum(vals) / len(vals), (max(vals) - min(vals)) < 0.005

    def _update_master_label(self, move=True):
        avg, same = self._avg_conf()
        self.master_val.configure(text=f"{avg:.2f}" if same else f"~{avg:.2f}")
        if move:
            self.master_slider.set(avg)

    def _master_change(self, v):
        for n in self.names:
            set_image_conf(n, v)
        for slider, upd in self.row_conf.values():
            slider.set(v)
            upd(v)
        self.master_val.configure(text=f"{v:.2f}")

    def _master_release(self, _v):
        save_stats()
        self._update_master_label()

    def reset_all_conf(self):
        settings["image_conf"] = {}
        save_stats()
        self.note.configure(text="Every picture is back on its default confidence.", fg="#34d399")
        self.refresh()
        self._update_master_label()

    def _conf_row(self, parent, filename):
        """The Confidence slider of one picture (under its row)."""
        default = image_conf_default(filename)
        conf = tk.Frame(parent, bg=App.CARD)
        conf.pack(fill="x", padx=S(10), pady=(0, S(8)))
        tk.Label(conf, text="Confidence", font=(App.FONT, 8), fg=App.SUB,
                 bg=App.CARD).pack(side="left")
        back = tk.Label(conf, text="", font=(App.FONT, 10), fg=App.SUB, bg=App.CARD,
                        cursor="hand2", width=2)
        back.pack(side="right")
        val = tk.Label(conf, text="", font=(App.FONT, 9, "bold"), fg=App.TEXT, bg=App.CARD,
                       width=5, anchor="e")
        val.pack(side="right")

        def upd(v):
            val.configure(text=f"{v:.2f}")
            back.configure(text="\u21ba" if abs(v - default) >= 0.005 else "")

        def changed(v):
            set_image_conf(filename, v)
            upd(v)
            self._update_master_label()

        slider = ConfSlider(conf, image_conf(filename), default, on_change=changed,
                            on_release=lambda _v: save_stats(), bg=App.CARD)
        slider.pack(side="left", fill="x", expand=True, padx=S(8))
        upd(image_conf(filename))
        self.row_conf[filename] = (slider, upd)

        def back_to_default(_e=None):
            slider.set(default)
            changed(default)
            save_stats()
        back.bind("<Button-1>", back_to_default)
        return conf

    def _wheel(self, e):
        self.canvas.yview_scroll(-1 if e.delta > 0 else 1, "units")

    def _style_tabs(self):
        for name, lb in self.tab_btns.items():
            on = name == self.tab
            lb.configure(bg=App.ACCENT_BG if on else App.CARD,
                         fg="#ffffff" if on else App.SUB)

    def set_tab(self, name, force=False):
        if name == self.tab and not force:
            return
        self.tab = name
        self._style_tabs()
        self.refresh()
        self.canvas.yview_moveto(0)

    def _thumb(self, filename):
        """(PhotoImage or None, is_custom). Shows the user's picture if there is one."""
        mine = override_path(filename)
        path = picture_path(filename)
        img = _read_image(path) if path else None
        if img is None:
            return None, bool(mine)
        h, w = img.shape[:2]
        k = min(self.THUMB_W / w, self.THUMB_H / h, 3.0)
        img = cv2.resize(img, (max(1, int(w * k)), max(1, int(h * k))),
                         interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC)
        ok, buf = cv2.imencode(".png", img)
        if not ok:
            return None, bool(mine)
        return tk.PhotoImage(data=base64.b64encode(buf.tobytes())), bool(mine)

    def refresh(self):
        top = self.canvas.yview()[0]
        for child in self.inner.winfo_children():
            child.destroy()
        self.thumbs = []
        self.indicators = {}
        self.row_conf = {}
        self.names = all_picture_names()
        self.test_dirty = True            # (a picture may have changed: the test loads them again)
        if self.tab == "Macros":
            self._macro_head()
            pics = macro_picture_list()
            for name, users in pics:
                self._row(name, name, users=users)
            if not pics:
                tk.Label(self.inner, text="No macro pictures yet. Use 'find' / 'imgclick' in a custom "
                                          "macro, or press Add picture.", font=(App.FONT, 9),
                         fg=App.SUB, bg=App.BG, anchor="w", justify="left",
                         wraplength=S(440)).pack(fill="x", pady=(S(8), 0))
        else:
            for label, filename in ASSET_LIST:
                if label.startswith("Loot:") == (self.tab == "Loot"):
                    self._row(label, filename)
        self.update_idletasks()
        self.canvas.yview_moveto(top)

    def _macro_head(self):
        """Top of the Macros tab: what it is for + the buttons that add a new picture."""
        head = tk.Frame(self.inner, bg=App.BG)
        head.pack(fill="x", pady=(0, S(4)))
        tk.Label(head, text="Pictures your custom macros look for (find / imgclick). They live in "
                            "asset_override: send them along with the .ymir file, and whoever "
                            "runs the macro sees them here.",
                 font=(App.FONT, 9), fg=App.SUB, bg=App.BG, anchor="w", justify="left",
                 wraplength=S(440)).pack(fill="x", pady=(0, S(6)))
        btns = tk.Frame(head, bg=App.BG)
        btns.pack(fill="x")
        self.sw.flat_button(btns, "Add picture", self.add_image).pack(side="left")
        self.sw.flat_button(btns, "Paste as new", self.paste_new_image).pack(side="left", padx=(S(6), 0))

    def _row(self, label, filename, users=None):
        """users = None for the macro's own pictures; a list (maybe empty) of macro names for a row
        of the Macros tab."""
        photo, custom = self._thumb(filename)
        in_macro_tab = users is not None
        has_builtin = os.path.isfile(asset_path(filename))
        row = tk.Frame(self.inner, bg=App.CARD, highlightbackground=App.BORDER,
                       highlightthickness=App.CARD_BW)
        row.pack(fill="x", pady=S(3))
        top = tk.Frame(row, bg=App.CARD)
        top.pack(fill="x")
        box = tk.Frame(top, bg=App.LOGBG, width=self.THUMB_W + 8, height=self.THUMB_H + 8)
        box.pack(side="left", padx=S(8), pady=S(8))
        box.pack_propagate(False)
        if photo is not None:
            self.thumbs.append(photo)
            tk.Label(box, image=photo, bg=App.LOGBG, bd=0).pack(expand=True)
        else:
            tk.Label(box, text="no picture", font=(App.FONT, 8), fg=App.SUB,
                     bg=App.LOGBG).pack(expand=True)
        info = tk.Frame(top, bg=App.CARD)
        info.pack(side="left", fill="x", expand=True, padx=(0, S(6)))
        title = tk.Frame(info, bg=App.CARD)
        title.pack(fill="x")
        tk.Label(title, text=label, font=(App.FONT, 10), fg=App.TEXT, bg=App.CARD,
                 anchor="w").pack(side="left")
        if self.testing:                  # the live "Seen / Not seen" light, only while Test is on
            ind = tk.Label(title, text="", font=(App.FONT, 8, "bold"), bg=App.CARD, anchor="w")
            ind.pack(side="left", padx=(S(10), 0))
            self.indicators[filename] = ind
            self._paint(filename, ind)
        if in_macro_tab:
            state_txt = ("Your picture" if custom else "Built-in" if has_builtin
                         else "Missing - add your picture")
            if users:
                state_txt += "  -  used by: " + ", ".join(users)
            bad = not custom and not has_builtin
            tk.Label(info, text=state_txt, font=(App.FONT, 8), wraplength=S(230), justify="left",
                     fg="#f87171" if bad else App.ACCENT if custom else App.SUB,
                     bg=App.CARD, anchor="w").pack(fill="x")
        else:
            tk.Label(info, text="Your picture" if custom else "Built-in", font=(App.FONT, 8),
                     fg=App.ACCENT if custom else App.SUB, bg=App.CARD, anchor="w").pack(fill="x")
        btns = tk.Frame(top, bg=App.CARD)
        btns.pack(side="right", padx=S(10))
        top_btns = tk.Frame(btns, bg=App.CARD)
        top_btns.pack()
        self.sw.flat_button(top_btns, "Change",
                            lambda f=filename, l=label: self.change(f, l)).pack(side="left")
        self.sw.flat_button(top_btns, "Paste",
                            lambda f=filename, l=label: self.paste(f, l)).pack(side="left",
                                                                               padx=(S(4), 0))
        if custom:
            reset = tk.Label(btns, text="Reset" if (has_builtin or not in_macro_tab) else "Remove",
                             font=(App.FONT, 8), fg=App.SUB, bg=App.CARD, cursor="hand2")
            reset.pack(pady=(S(4), 0))
            reset.bind("<Button-1>", lambda _e, f=filename, l=label: self.reset(f, l))
            reset.bind("<Enter>", lambda _e, w=reset: w.configure(fg=App.TEXT))
            reset.bind("<Leave>", lambda _e, w=reset: w.configure(fg=App.SUB))
        conf = self._conf_row(row, filename) if settings.get("show_conf") else None
        for w in (row, top, info, box, conf):
            if w is not None:
                w.bind("<MouseWheel>", self._wheel)

    # ----- Test: is the picture on the screen right now? -----
    def _paint(self, filename, lbl):
        v = self.test_seen.get(filename, "wait")
        if v == "wait":
            lbl.configure(text="\u2026 checking", fg=App.SUB)
        elif v is None:
            lbl.configure(text="no picture", fg=App.SUB)
        elif v:
            lbl.configure(text="\u25cf Seen", fg="#34d399")
        else:
            lbl.configure(text="\u25cb Not seen", fg=App.SUB)

    def toggle_test(self):
        self.stop_test() if self.testing else self.start_test()

    def start_test(self):
        global _scale
        _scale = _screen_scale()          # your own pictures are scaled with it when they are loaded
        self.testing = True
        self.test_seen = {}
        self.test_dirty = True
        self.test_rect = (self.winfo_rootx(), self.winfo_rooty(), self.winfo_width(), self.winfo_height())
        self.test_stop = threading.Event()
        threading.Thread(target=self._test_worker, args=(self.test_stop,), daemon=True).start()
        self.test_btn.configure(text="Stop test", fg="#34d399")
        self.note.configure(text="Test is on: open the game and the lights show what the macro "
                                 "sees. Seen pictures are also printed in the log.", fg=App.SUB)
        log("Asset test: ON - looking for the pictures on your screen")
        self.refresh()                    # adds the indicators
        self.test_job = self.after(250, self._poll_test)

    def stop_test(self):
        if self.test_stop:
            self.test_stop.set()
            self.test_stop = None
        if self.test_job:
            try:
                self.after_cancel(self.test_job)
            except tk.TclError:
                pass
            self.test_job = None
        if not self.testing:
            return
        self.testing = False
        try:
            self.test_btn.configure(text="Test", fg=App.ACCENT_TEXT)
            self.note.configure(text="Test stopped.", fg=App.SUB)
            self.refresh()                # removes the indicators
        except tk.TclError:
            pass                          # the window is closing
        log("Asset test: OFF")

    def _poll_test(self):
        self.test_job = None
        if not self.testing:
            return
        try:
            self.test_rect = (self.winfo_rootx(), self.winfo_rooty(),
                              self.winfo_width(), self.winfo_height())
            for filename, lbl in list(self.indicators.items()):
                self._paint(filename, lbl)
        except tk.TclError:
            return
        self.test_job = self.after(250, self._poll_test)

    def _test_worker(self, stop):
        """Own thread + own screen grabber, so it never gets in the way of the macro. Looks at the
        screen about 3 times a second and logs \"<file> is seen\" when a picture shows up."""
        try:
            sct = mss.mss()
        except Exception as e:  # noqa: BLE001
            log(f"Asset test: could not read the screen ({e})")
            return
        try:
            mon = pick_monitor(sct.monitors)
            scale = FORCE_SCALE if FORCE_SCALE else mon["height"] / BASE_HEIGHT
            entries, was_seen = None, set()
            while not stop.is_set():
                if entries is None or self.test_dirty:
                    self.test_dirty = False
                    entries = asset_test_entries()
                img = cv2.cvtColor(np.array(sct.grab(mon)), cv2.COLOR_BGRA2BGR)
                if IS_MAC and img.shape[1] != mon["width"]:
                    img = cv2.resize(img, (mon["width"], mon["height"]), interpolation=cv2.INTER_AREA)
                rect = self.test_rect
                if rect:                  # black out this window: its thumbnails would match themselves
                    x0, y0 = max(0, rect[0] - mon["left"]), max(0, rect[1] - mon["top"])
                    x1, y1 = x0 + rect[2] + 8, y0 + rect[3] + 8
                    img[y0:y1, x0:x1] = 0
                if abs(scale - 1.0) > 0.01:
                    interp = cv2.INTER_AREA if scale > 1 else cv2.INTER_CUBIC
                    img = cv2.resize(img, None, fx=1 / scale, fy=1 / scale, interpolation=interp)
                result = asset_test_scan(img, entries, scale)
                for filename, v in result.items():
                    if v and filename not in was_seen:
                        log(f"{filename} is seen")
                was_seen = {f for f, v in result.items() if v}
                self.test_seen = result
                stop.wait(0.3)
        except Exception as e:  # noqa: BLE001
            log(f"Asset test stopped: {e}")
        finally:
            try:
                sct.close()
            except Exception:  # noqa: BLE001
                pass

    def destroy(self):
        if self.test_stop:
            self.test_stop.set()
            self.test_stop = None
        if self.test_job:
            try:
                self.after_cancel(self.test_job)
            except tk.TclError:
                pass
            self.test_job = None
        super().destroy()

    def change(self, filename, label):
        """Change = edit the picture in its own window (a built-in one is copied into asset_override
        when saved). Not part of 'Less windows': it never replaces this window."""
        win = self.editor_win
        try:
            if win is not None and win.winfo_exists():
                win.lift()
                win.focus_force()
                self.note.configure(text="Finish or close the open picture editor first.",
                                    fg="#f87171")
                return
        except tk.TclError:
            pass
        mine = override_path(filename)
        path = picture_path(filename)
        img = _read_image(path) if path else None        # None: nothing yet, the editor has Open
        if self.testing:                  # the editor shows the picture: it would match itself
            self.stop_test()
        self.editor_win = ImageEditorWindow(self, filename, label, img, from_builtin=not mine)

    def edited(self, filename, label):
        """The editor saved a picture."""
        self.note.configure(text=f"{label}: your edited picture is saved.", fg="#34d399")
        self.refresh()

    def paste(self, filename, label):
        """Use the screenshot on the clipboard (Win+Shift+S, then Paste)."""
        img = clipboard_image()
        if img is None:
            self.note.configure(text="No screenshot on the clipboard. Take one first "
                                     "(Win+Shift+S), then press Paste.", fg="#f87171")
        elif save_override_image(img, filename):
            self.note.configure(text=f"{label}: pasted from the clipboard.", fg="#34d399")
            self.refresh()
        else:
            self.note.configure(text="Could not save the picture.", fg="#f87171")

    def _ask_image_name(self, default):
        """Ask what a new macro picture is called (the name a script uses: find NAME). None = cancelled."""
        raw = simpledialog.askstring("ymir", "Name of this picture (your macro uses it like: "
                                             "find NAME).", initialvalue=default, parent=self)
        self.lift()
        if not raw:
            return None
        name = safe_image_name(raw)
        if not name:
            self.note.configure(text="That is not a usable name.", fg="#f87171")
            return None
        if name in {f for _l, f in ASSET_LIST}:
            self.note.configure(text=f"{name} is one of the macro's own pictures - pick another name.",
                                fg="#f87171")
            return None
        if override_path(name) and not messagebox.askyesno(
                "ymir", f"{name} already exists. Replace it?", parent=self):
            self.lift()
            return None
        self.lift()
        return name

    def add_image(self):
        """Macros tab > Add picture: pick a file, name it, it is saved into asset_override."""
        path = filedialog.askopenfilename(
            parent=self, title="Pick a picture for your macro",
            filetypes=[("Pictures", "*.png *.jpg *.jpeg *.bmp"), ("All files", "*.*")])
        self.lift()
        if not path:
            return
        name = self._ask_image_name(safe_image_name(os.path.basename(path)) or "picture.png")
        if not name:
            return
        if import_override_picture(path, name):
            self.note.configure(text=f"{name} added - use it as: find {name}", fg="#34d399")
            self.refresh()
        else:
            self.note.configure(text="Could not read that picture.", fg="#f87171")

    def paste_new_image(self):
        """Macros tab > Paste as new: the screenshot on the clipboard becomes a new macro picture."""
        img = clipboard_image()
        if img is None:
            self.note.configure(text="No screenshot on the clipboard. Take one first "
                                     "(Win+Shift+S), then press Paste as new.", fg="#f87171")
            return
        name = self._ask_image_name("picture.png")
        if not name:
            return
        if save_override_image(img, name):
            self.note.configure(text=f"{name} added - use it as: find {name}", fg="#34d399")
            self.refresh()
        else:
            self.note.configure(text="Could not save the picture.", fg="#f87171")

    def reset(self, filename, label):
        if remove_override_picture(filename):
            if os.path.isfile(asset_path(filename)) or not self.tab == "Macros":
                self.note.configure(text=f"{label}: back to the built-in picture.", fg="#34d399")
            else:
                self.note.configure(text=f"{label}: picture removed.", fg="#34d399")
            self.refresh()
        else:
            self.note.configure(text="Could not remove your picture.", fg="#f87171")


class DebugOverlay(tk.Toplevel):
    """Show overlay: a see-through, click-through window over the macro's monitor. Every picture the
    macro finds gets a green outline with its name and score (amber = seen, but below its
    threshold, so the macro ignored it). Only built where the OS can make a window see-through."""
    KEY = "#010203"
    OK, MISS, LABEL_BG = "#22c55e", "#f59e0b", "#0d0d14"

    def __init__(self, root):
        super().__init__(root)
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        bg = self.KEY
        if IS_WIN:
            self.attributes("-transparentcolor", self.KEY)
        else:
            self.attributes("-transparent", True)
            bg = "systemTransparent"
        self.configure(bg=bg)
        self.left, self.top, w, h = macro_monitor_rect(root)
        self.cv = tk.Canvas(self, width=w, height=h, bg=bg, highlightthickness=0, bd=0)
        self.cv.pack()
        self.geometry(f"{w}x{h}{self.left:+d}{self.top:+d}")
        self.sig = None
        self.update_idletasks()
        if IS_WIN:      # clicks go straight through, and it never takes focus
            try:
                user32 = ctypes.windll.user32
                hwnd = user32.GetParent(self.winfo_id()) or self.winfo_id()
                style = user32.GetWindowLongW(hwnd, -20)
                user32.SetWindowLongW(hwnd, -20, style | 0x00080000 | 0x00000020 | 0x08000000)
            except Exception:  # noqa: BLE001
                pass

    def refresh(self):
        now = time.time()
        with _debug_lock:
            for k in [k for k, v in _debug_hits.items() if now - v[0] > DEBUG_HIT_SECONDS]:
                del _debug_hits[k]
            hits = dict(_debug_hits)
        sig = tuple(sorted((k, v[1], v[2], round(v[5], 2), v[6]) for k, v in hits.items()))
        if sig == self.sig:
            return
        self.sig = sig
        self.cv.delete("all")
        for label, (_t, cx, cy, w, h, score, passed) in hits.items():
            x1, y1 = (cx - w / 2) * _scale, (cy - h / 2) * _scale
            x2, y2 = (cx + w / 2) * _scale, (cy + h / 2) * _scale
            colour = self.OK if passed else self.MISS
            self.cv.create_rectangle(x1, y1, x2, y2, outline=colour, width=2)
            text = f"{label}  {score:.2f}" + ("" if passed else "  (below threshold)")
            ty = y1 - 9 if y1 > 18 else y2 + 9
            t = self.cv.create_text(x1 + 4, ty, text=text, fill=colour, anchor="w",
                                    font=(App.FONT, 9, "bold"))
            bx = self.cv.bbox(t)
            if bx:
                bg = self.cv.create_rectangle(bx[0] - 3, bx[1] - 1, bx[2] + 3, bx[3] + 1,
                                              fill=self.LABEL_BG, outline="")
                self.cv.tag_lower(bg, t)

    def close(self):
        try:
            self.destroy()
        except tk.TclError:
            pass


class CountdownOverlay(tk.Toplevel):
    """The big on-screen countdown before a recording starts: a round badge in the middle of the
    screen, a ring that runs down once per second, and a number that pops in and fades out.
    show(n) plays one second for the number n, go() plays the closing 'REC' flash and removes it."""
    SIZE = 280
    KEY = "#010203"                 # the colour that is see-through on Windows
    DISC = "#0d0d14"
    RED = "#ef4444"

    def __init__(self, root):
        super().__init__(root)
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        bg = self.KEY
        try:
            if IS_WIN:
                self.attributes("-transparentcolor", self.KEY)
            elif IS_MAC:
                self.attributes("-transparent", True)
                bg = "systemTransparent"
            else:
                bg = self.DISC
        except tk.TclError:
            bg = self.DISC
        self.configure(bg=bg)
        s = self.SIZE
        self.cv = tk.Canvas(self, width=s, height=s, bg=bg, highlightthickness=0, bd=0)
        self.cv.pack()
        left, top, w, h = macro_monitor_rect(root)
        self.geometry(f"{s}x{s}{left + (w - s) // 2:+d}{top + (h - s) // 2:+d}")
        self._gen = 0
        self._label, self._mode, self._start, self._dur = "", "count", 0.0, 1.0
        self._pass_clicks()
        self.update_idletasks()

    def _pass_clicks(self):
        """Windows: clicks go through the badge to whatever is under it (and it never takes focus)."""
        if not IS_WIN:
            return
        try:
            self.update_idletasks()
            user32 = ctypes.windll.user32
            hwnd = user32.GetParent(self.winfo_id()) or self.winfo_id()
            style = user32.GetWindowLongW(hwnd, -20)
            user32.SetWindowLongW(hwnd, -20, style | 0x00080000 | 0x00000020 | 0x08000000)
        except Exception:  # noqa: BLE001
            pass

    def show(self, n):
        self._play(str(n), "count", 1.0)

    def go(self):
        self._play("REC", "go", 0.7)

    def close(self):
        self._gen += 1
        try:
            self.destroy()
        except tk.TclError:
            pass

    def _play(self, label, mode, dur):
        self._gen += 1
        self._label, self._mode, self._dur = label, mode, dur
        self._start = time.perf_counter()
        self._frame(self._gen)

    def _frame(self, gen):
        if gen != self._gen:
            return
        t = (time.perf_counter() - self._start) / self._dur
        try:
            if t >= 1.0:
                if self._mode == "go":
                    self.destroy()
                    return
                self._draw(1.0)
                return
            self._draw(t)
            self.after(16, self._frame, gen)
        except tk.TclError:
            pass

    def _draw(self, t):
        cv, s = self.cv, self.SIZE
        c = s / 2
        r = c - 26                                      # the badge
        go = self._mode == "go"
        cv.delete("all")
        if t < 0.45:                                    # a ring that spreads out and thins away
            k = t / 0.45
            width = 4.0 * (1 - k)
            if width >= 0.6:
                rr = r + 4 + 20 * _ease_out(k)
                cv.create_oval(c - rr, c - rr, c + rr, c + rr, outline=self.RED, width=width)
        cv.create_oval(c - r, c - r, c + r, c + r, fill=self.DISC, outline="#242636", width=2)
        tr = r - 14
        cv.create_oval(c - tr, c - tr, c + tr, c + tr, outline="#262839", width=7)
        extent = 359.9 if go else max(0.5, 359.9 * (1 - t))
        cv.create_arc(c - tr, c - tr, c + tr, c + tr, start=90, extent=extent, style="arc",
                      outline=self.RED, width=7)
        # the number: pops in big, settles, then shrinks a little and fades before the next one
        if t < 0.22:
            scale = 1.0 + 0.55 * (1 - _ease_out(t / 0.22))
        elif t > 0.78:
            scale = 1.0 - 0.18 * ((t - 0.78) / 0.22)
        else:
            scale = 1.0
        if go:
            scale = 1.0 + 0.2 * math.sin(min(1.0, t) * math.pi)
        fade_in = min(1.0, t / 0.12)
        fade_out = 0.0 if (go or t <= 0.78) else (t - 0.78) / 0.22
        color = mix_color(self.DISC, "#ffffff" if not go else self.RED, fade_in * (1 - fade_out))
        px = int((62 if go else 112) * scale)
        cv.create_text(c, c + (4 if go else 8), text=self._label, fill=color,
                       font=(App.FONT, -px, "bold"))
        if not go:
            cv.create_text(c, c - r + 44, text="RECORDING IN", fill="#8b8fa8",
                           font=(App.FONT, -12, "bold"))


class RecImportWindow(tk.Toplevel):
    """Add block > Import .rec: pick a recording, then one of two ways to use it:
    a REC block (one block that plays it exactly as recorded) or individual blocks (the recording
    converted into press / hold / click / move / wait blocks that can be edited)."""
    W, H = 580, 470

    def __init__(self, editor):
        super().__init__(editor)
        prepare_window(self)
        self.editor, self.key, self.ok, self._done = editor, "", False, False
        self.title("ymir - use a .rec recording")
        try:
            self.iconbitmap(asset_path(ICON_FILE))
        except (tk.TclError, OSError):
            pass
        self.configure(bg=App.BG)
        self.transient(editor)
        self.attributes("-topmost", True)
        self.resizable(False, False)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda _e: self.close())
        self.bind("1", lambda _e: self.pick("block"))
        self.bind("2", lambda _e: self.pick("blocks"))
        scale = icon_scale(self)

        head = tk.Frame(self, bg=App.BG)
        head.pack(side="top", fill="x", padx=S(24), pady=(S(22), 0))
        photo = tag_image("rec", round(34 * scale))
        if photo is not None:
            lbl = tk.Label(head, image=photo, bg=App.BG, bd=0)
            lbl.photo = photo
            lbl.pack(side="left", padx=(0, S(14)))
        titles = tk.Frame(head, bg=App.BG)
        titles.pack(side="left", fill="x", expand=True)
        tk.Label(titles, text="Use a .rec recording", font=(App.FONT, 14, "bold"), fg=App.TEXT,
                 bg=App.BG, anchor="w").pack(fill="x")
        tk.Label(titles, text="Pick the recording, then choose how to add it to your macro.",
                 font=(App.FONT, 9), fg=App.SUB, bg=App.BG, anchor="w").pack(fill="x")

        foot = tk.Frame(self, bg=App.BG)
        foot.pack(side="bottom", fill="x", padx=S(24), pady=(0, S(16)))
        tk.Frame(self, bg=App.BORDER, height=S(1)).pack(side="bottom", fill="x", padx=S(24), pady=(0, S(12)))
        tk.Label(foot, text="Esc to cancel", font=(App.FONT, 8), fg=App.SUB, bg=App.BG).pack(side="right")

        body = tk.Frame(self, bg=App.BG)
        body.pack(side="top", fill="both", expand=True, padx=S(24), pady=(S(18), 0))
        tk.Label(body, text="RECORDING", font=(App.FONT, 8, "bold"), fg=App.SUB, bg=App.BG,
                 anchor="w").pack(fill="x")
        row = tk.Frame(body, bg=App.BG)
        row.pack(fill="x", pady=(S(6), 0))
        browse = tk.Label(row, text="Browse...", font=(App.FONT, 10, "bold"), fg=App.TEXT, bg=App.FIELD,
                          padx=S(14), cursor="hand2", highlightthickness=1,
                          highlightbackground=App.FIELD_EDGE)
        browse.pack(side="right", fill="y", padx=(S(8), 0))
        browse.bind("<Enter>", lambda _e: browse.configure(bg=App.FIELD_HOVER))
        browse.bind("<Leave>", lambda _e: browse.configure(bg=App.FIELD))
        browse.bind("<Button-1>", lambda _e: self.browse())
        self.slot = tk.Frame(row, bg=App.BG)
        self.slot.pack(side="left", fill="x", expand=True)
        self.dd = None
        self.info = tk.Label(body, text="", font=(App.FONT, 9), fg=App.SUB, bg=App.BG, anchor="w")
        self.info.pack(fill="x", pady=(S(8), 0))

        cards = tk.Frame(body, bg=App.BG)
        cards.pack(fill="both", expand=True, pady=(S(14), S(14)))
        cards.columnconfigure(0, weight=1, uniform="cards")
        cards.columnconfigure(1, weight=1, uniform="cards")
        cards.rowconfigure(0, weight=1)
        self.cards = [
            self._card(cards, 0, "block", "REC block", "1",
                       "One block that plays the recording exactly as it was recorded, with every "
                       "mouse move and its exact timing. It stays linked to the .rec file."),
            self._card(cards, 1, "blocks", "Individual blocks", "2",
                       "Turns the recording into separate press, hold, click, move and wait blocks "
                       "that you can edit one by one. Mouse movement between clicks is simplified."),
        ]
        self.load_recordings(None)

        x = max(0, editor.winfo_x() + (editor.winfo_width() - self.W) // 2)
        y = max(0, editor.winfo_y() + (editor.winfo_height() - self.H) // 2)
        self.geometry(f"{self.W}x{self.H}+{x}+{y}")
        remember_window(self, "rec_import", keep=("x", "y"))
        style_title_bar(self, App.BG)
        reveal_window(self)
        self.lift()
        self.focus_force()

    # ----- the recording picker -----
    @staticmethod
    def items():
        return [(k, n, custom_badge(n), ("rec",)) for k, n, _f in list_rec_macros()]

    def load_recordings(self, pick):
        items = self.items()
        for w in self.slot.winfo_children():
            w.destroy()
        self.dd = None
        if not items:
            self.key = ""
            tk.Label(self.slot, text="No recordings yet - press Browse to add a .rec file.",
                     font=(App.FONT, 10), fg=App.SUB, bg=App.BG, anchor="w").pack(fill="x", pady=S(8))
        else:
            keys = [it[0] for it in items]
            self.key = pick if pick in keys else (self.key if self.key in keys else keys[0])
            self.dd = ModernDropdown(self.slot, items, self.key, self.on_pick_recording,
                                     provider=self.items)
            self.dd.pack(fill="x")
        self.refresh()

    def on_pick_recording(self, key):
        self.key = key
        self.refresh()

    def browse(self):
        path = filedialog.askopenfilename(
            parent=self, title="Open a .rec recording", initialdir=rec_dir(),
            filetypes=[("TinyTask recording", "*.rec"), ("All files", "*.*")])
        if not path:
            return
        try:
            fname = copy_rec_to_library(path)
        except RuntimeError as e:
            messagebox.showerror("ymir", str(e), parent=self)
            return
        self.load_recordings(REC_PREFIX + fname)

    def name(self):
        return os.path.splitext(rec_filename(self.key))[0] if self.key else ""

    def refresh(self):
        self.ok = False
        text = "Add a recording to continue."
        if self.key:
            try:
                ev = read_rec_file(rec_path(self.key))
                blocks = rec_to_lines(ev, self.name())[1]["blocks"]
                text = f"{len(ev):,} events, {fmt_time(ev[-1][0] / 1000)} long. Converted: about {blocks} blocks."
                self.ok = True
            except RuntimeError as e:
                text = str(e)
        self.info.configure(text=text, fg=App.SUB if self.ok else "#fbbf24")
        for box, widgets in self.cards:
            fill = App.FIELD
            for w in widgets:
                w.configure(bg=fill)
            box.configure(cursor="hand2" if self.ok else "arrow")

    # ----- the two ways -----
    def _card(self, parent, col, mode, title, key, text):
        bg = App.FIELD
        box = tk.Frame(parent, bg=bg, highlightthickness=1, highlightbackground=App.FIELD_EDGE,
                       cursor="hand2")
        box.grid(row=0, column=col, sticky="nsew", padx=(0, 6) if col == 0 else (6, 0))
        inner = tk.Frame(box, bg=bg)
        inner.pack(fill="both", expand=True, padx=S(14), pady=S(14))
        top = tk.Frame(inner, bg=bg)
        top.pack(fill="x")
        if mode == "block":
            scale = icon_scale(self)
            photo = tag_image("rec", round(30 * scale))
            if photo is not None:
                badge = tk.Label(top, image=photo, bg=bg, bd=0)
                badge.photo = photo
            else:
                badge = tk.Label(top, text="REC", font=(App.FONT, 11, "bold"), fg="#ffffff",
                                 bg="#ef4444", padx=S(10), pady=S(3))
        else:
            badge = block_icon(top, "stack", 28, App.ACCENT_TEXT, bg)
        badge.pack(side="left")
        key_lbl = tk.Label(top, text=key, font=(App.FONT, 9, "bold"), fg=App.SUB, bg=bg)
        key_lbl.pack(side="right")
        title_lbl = tk.Label(inner, text=title, font=(App.FONT, 12, "bold"), fg=App.TEXT, bg=bg, anchor="w")
        title_lbl.pack(fill="x", pady=(S(12), S(4)))
        text_lbl = tk.Label(inner, text=text, font=(App.FONT, 9), fg=App.SUB, bg=bg, anchor="nw",
                            justify="left", wraplength=S(210))
        text_lbl.pack(fill="x")
        widgets = [box, inner, top, badge, key_lbl, title_lbl, text_lbl]

        def paint(on):
            fill = App.FIELD_HOVER if (on and self.ok) else App.FIELD
            for w in widgets:
                w.configure(bg=fill)
            box.configure(highlightbackground=App.ACCENT_LINE if (on and self.ok) else App.FIELD_EDGE)

        def leave(_e=None):
            def check():
                try:
                    over = self.winfo_containing(*self.winfo_pointerxy())
                except (tk.TclError, KeyError):
                    over = None
                if over not in widgets:
                    paint(False)
            self.after(12, check)
        for w in widgets:
            w.bind("<Enter>", lambda _e: paint(True), add="+")
            w.bind("<Leave>", leave, add="+")
            w.bind("<Button-1>", lambda _e, m=mode: self.pick(m), add="+")
        return box, widgets

    def pick(self, mode):
        if self._done or not self.ok:
            return
        self._done = True
        name, editor = self.name(), self.editor
        self.destroy()
        editor.after(60, lambda: editor.add_rec_import(name, mode))

    def close(self):
        self._done = True
        self.destroy()


class SaveRecordingWindow(tk.Toplevel):
    """Shown when a .rec recording is stopped: name it and save it. Enter / Save keeps what is
    typed; Esc, the close button or "Use default name" keeps the dated name, so a recording is
    never lost. The result is in .result (None = default name)."""
    W, H = 500, 330

    def __init__(self, app, default, folder, events):
        super().__init__(app.root)
        prepare_window(self)
        self.app, self.default, self.folder, self.result = app, default, folder, None
        self.title("ymir - save recording")
        try:
            self.iconbitmap(asset_path(ICON_FILE))
        except (tk.TclError, OSError):
            pass
        self.configure(bg=App.BG)
        self.transient(app.root)
        self.attributes("-topmost", True)
        self.resizable(False, False)
        self.protocol("WM_DELETE_WINDOW", self.use_default)
        self.bind("<Escape>", lambda _e: self.use_default())
        scale = icon_scale(self)

        # header: tag picture + title
        head = tk.Frame(self, bg=App.BG)
        head.pack(side="top", fill="x", padx=S(24), pady=(S(22), 0))
        photo = tag_image("rec", round(34 * scale))
        if photo is not None:
            lbl = tk.Label(head, image=photo, bg=App.BG, bd=0)
            lbl.photo = photo
            lbl.pack(side="left", padx=(0, S(14)))
        titles = tk.Frame(head, bg=App.BG)
        titles.pack(side="left", fill="x", expand=True)
        tk.Label(titles, text="Save your recording", font=(App.FONT, 14, "bold"), fg=App.TEXT,
                 bg=App.BG, anchor="w").pack(fill="x")
        plural = "event" if events == 1 else "events"
        tk.Label(titles, text=f"{events:,} {plural} recorded", font=(App.FONT, 9), fg=App.SUB,
                 bg=App.BG, anchor="w").pack(fill="x")

        # footer first so it always keeps its place
        foot = tk.Frame(self, bg=App.BG)
        foot.pack(side="bottom", fill="x", padx=S(24), pady=(0, S(20)))
        tk.Frame(self, bg=App.BORDER, height=S(1)).pack(side="bottom", fill="x", padx=S(24), pady=(0, S(16)))

        body = tk.Frame(self, bg=App.BG)
        body.pack(side="top", fill="both", expand=True, padx=S(24), pady=(S(20), 0))
        tk.Label(body, text="NAME", font=(App.FONT, 8, "bold"), fg=App.SUB, bg=App.BG,
                 anchor="w").pack(fill="x")

        # name field: one bordered box holding the entry and the fixed ".rec" ending
        self.box = tk.Frame(body, bg=App.FIELD, highlightthickness=1, highlightbackground=App.FIELD_EDGE,
                            highlightcolor=App.ACCENT_LINE)
        self.box.pack(fill="x", pady=(S(6), 0))
        self.v_name = tk.StringVar(value=default)
        self.entry = tk.Entry(self.box, textvariable=self.v_name, font=(App.FONT, 12), fg=App.TEXT,
                              bg=App.FIELD, insertbackground=App.TEXT, relief="flat", bd=0,
                              highlightthickness=0, selectbackground=App.ACCENT,
                              selectforeground="#ffffff")
        self.entry.pack(side="left", fill="x", expand=True, padx=(S(12), S(4)), pady=S(10))
        tk.Label(self.box, text=REC_EXT, font=(App.FONT, 12), fg=App.SUB, bg=App.FIELD).pack(
            side="right", padx=(0, S(12)))
        self.entry.bind("<FocusIn>", lambda _e: self.box.configure(highlightbackground=App.ACCENT_LINE))
        self.entry.bind("<FocusOut>", lambda _e: self.box.configure(highlightbackground=App.FIELD_EDGE))
        self.entry.bind("<Return>", lambda _e: self.save())

        # where it goes + a live notice when the name is taken
        where = tk.Frame(body, bg=App.BG)
        where.pack(fill="x", pady=(S(14), 0))
        fold = glyph_icon("folder", App.SUB, round(16 * scale))
        if fold is not None:
            fl = tk.Label(where, image=fold, bg=App.BG, bd=0)
            fl.photo = fold
            fl.pack(side="left", padx=(0, S(8)))
        self.where_lbl = tk.Label(where, text=self._short(folder), font=(App.FONT, 9), fg=App.SUB,
                                  bg=App.BG, anchor="w", justify="left")
        self.where_lbl.pack(side="left", fill="x", expand=True)
        self.note = tk.Label(body, text="", font=(App.FONT, 9), fg="#fbbf24", bg=App.BG, anchor="w")
        self.note.pack(fill="x", pady=(S(8), 0))
        self.v_name.trace_add("write", lambda *_a: self.refresh())

        # buttons
        self._button(foot, "Save", True, self.save).pack(side="right")
        self._button(foot, "Use default name", False, self.use_default).pack(side="right", padx=(0, S(10)))
        tk.Label(foot, text="Enter to save", font=(App.FONT, 8), fg=App.SUB, bg=App.BG).pack(side="left")

        x = max(0, app.root.winfo_x() + (app.root.winfo_width() - self.W) // 2)
        y = max(0, app.root.winfo_y() + (app.root.winfo_height() - self.H) // 2)
        self.geometry(f"{self.W}x{self.H}+{x}+{y}")
        remember_window(self, "save_recording", keep=("x", "y"))
        style_title_bar(self, App.BG)
        self.refresh()
        reveal_window(self)
        self.lift()
        self.focus_force()
        self.entry.focus_set()
        self.entry.selection_range(0, "end")
        self.entry.icursor("end")
        try:
            self.grab_set()
        except tk.TclError:
            pass

    @staticmethod
    def _short(path, limit=52):
        return path if len(path) <= limit else "..." + path[-(limit - 3):]

    def _button(self, parent, text, primary, command):
        fill, hover = (App.ACCENT, mix_color(App.ACCENT, "#ffffff", 0.18)) if primary else \
            (App.FIELD, App.FIELD_HOVER)
        b = tk.Label(parent, text=text, font=(App.FONT, 10, "bold"), fg="#ffffff" if primary else App.TEXT,
                     bg=fill, padx=S(18), pady=S(8), cursor="hand2", highlightthickness=1,
                     highlightbackground=fill if primary else App.FIELD_EDGE)
        b.bind("<Enter>", lambda _e: b.configure(bg=hover))
        b.bind("<Leave>", lambda _e: b.configure(bg=fill))
        b.bind("<Button-1>", lambda _e: command())
        return b

    def final_name(self):
        return safe_rec_name(self.v_name.get())

    def refresh(self):
        name = self.final_name()
        if not name:
            self.note.configure(text="Type a name - or use the default one.", fg="#fbbf24")
        elif os.path.exists(os.path.join(self.folder, name + REC_EXT)):
            self.note.configure(text="That name is taken - it will be saved as a numbered copy.", fg="#fbbf24")
        else:
            self.note.configure(text=f"Will be saved as {name}{REC_EXT}", fg=App.SUB)

    def save(self):
        if not self.final_name():
            self.entry.focus_set()
            return
        self.result = self.v_name.get()
        self.finish()

    def use_default(self):
        self.result = None
        self.finish()

    def finish(self):
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()


class RecordChoiceWindow(tk.Toplevel):
    """Record button / F7 (or F8 with no macro picked): pick what to record. .ymir = simple steps you edit
    later with all the blocks; .rec = a TinyTask-style recording of every move, click and key. The
    footer holds the Countdown switch (5 s on-screen countdown before recording starts)."""
    W, H = 540, 380

    def __init__(self, app, on_pick):
        super().__init__(app.root)
        prepare_window(self)
        self.app, self.on_pick, self._done = app, on_pick, False
        self.title("ymir - record")
        try:
            self.iconbitmap(asset_path(ICON_FILE))
        except (tk.TclError, OSError):
            pass
        self.configure(bg=App.BG)
        self.transient(app.root)
        self.attributes("-topmost", True)
        self.resizable(False, False)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda _e: self.close())
        self.bind("1", lambda _e: self.pick("ymir"))
        if IS_WIN:
            self.bind("2", lambda _e: self.pick("rec"))

        tk.Label(self, text="What do you want to record?", font=(App.FONT, 14, "bold"), fg=App.TEXT,
                 bg=App.BG, anchor="w").pack(side="top", fill="x", padx=S(22), pady=(S(20), S(2)))
        tk.Label(self, text="Pick a format. A .rec recording asks for a name when you stop it.",
                 font=(App.FONT, 9), fg=App.SUB, bg=App.BG, anchor="w").pack(side="top", fill="x", padx=S(22))

        foot = tk.Frame(self, bg=App.BG)                # packed first so it always keeps its place
        foot.pack(side="bottom", fill="x", padx=S(22), pady=(0, S(16)))
        tk.Frame(self, bg=App.BORDER, height=S(1)).pack(side="bottom", fill="x", padx=S(22), pady=(0, S(12)))
        cards = tk.Frame(self, bg=App.BG)
        cards.pack(side="top", fill="both", expand=True, padx=S(22), pady=(S(16), S(14)))
        cards.columnconfigure(0, weight=1, uniform="cards")
        cards.columnconfigure(1, weight=1, uniform="cards")
        cards.rowconfigure(0, weight=1)
        self._card(cards, 0, "ymir", ".ymir", ("#a855f7", "#ffffff"), "Steps", "1",
                   "Simple presses, clicks and waits. Opens as a macro you can edit afterwards with "
                   "blocks, loops, pictures and more.")
        self._card(cards, 1, "rec", ".rec", ("#ef4444", "#ffffff"), "TinyTask recording", "2",
                   "Every mouse move, click and key press with its exact timing, like TinyTask. "
                   "Meant to be played back as it was recorded.",
                   enabled=IS_WIN, note="" if IS_WIN else "Windows only")

        self.v_count = tk.BooleanVar(value=bool(settings.get("rec_countdown", True)))
        ToggleSwitch(foot, self.v_count, command=self._count_changed, parent_bg=App.BG).pack(side="left")
        tk.Label(foot, text="Countdown", font=(App.FONT, 10, "bold"), fg=App.TEXT, bg=App.BG).pack(
            side="left", padx=(S(10), 0))
        self.count_note = tk.Label(foot, text="", font=(App.FONT, 9), fg=App.SUB, bg=App.BG)
        self.count_note.pack(side="left", padx=(S(8), 0))
        tk.Label(foot, text="Esc to cancel", font=(App.FONT, 8), fg=App.SUB, bg=App.BG).pack(side="right")
        self._count_changed()

        x = max(0, app.root.winfo_x() + (app.root.winfo_width() - self.W) // 2)
        y = max(0, app.root.winfo_y() + (app.root.winfo_height() - self.H) // 2)
        self.geometry(f"{self.W}x{self.H}+{x}+{y}")
        remember_window(self, "record_choice", keep=("x", "y"))
        style_title_bar(self, App.BG)
        reveal_window(self)
        self.lift()
        self.focus_force()

    def _card(self, parent, col, fmt, badge, badge_colors, title, key, text, enabled=True, note=""):
        bg = App.FIELD
        box = tk.Frame(parent, bg=bg, highlightthickness=1, highlightbackground=App.FIELD_EDGE,
                       cursor="hand2" if enabled else "arrow")
        box.grid(row=0, column=col, sticky="nsew", padx=(0, 6) if col == 0 else (6, 0))
        inner = tk.Frame(box, bg=bg)
        inner.pack(fill="both", expand=True, padx=S(14), pady=S(14))
        top = tk.Frame(inner, bg=bg)
        top.pack(fill="x")
        scale = icon_scale(self)
        photo = tag_image(fmt, round(34 * scale)) if enabled else None   # tag_rec.png / tag_ymir.png
        if photo is not None:
            badge_lbl = tk.Label(top, image=photo, bg=bg, bd=0)
            badge_lbl.photo = photo
        else:
            badge_lbl = tk.Label(top, text=badge, font=(App.FONT, 12, "bold"), fg=badge_colors[1],
                                 bg=badge_colors[0] if enabled else App.DIS_FILL, padx=S(10), pady=S(3))
        badge_lbl.pack(side="left")
        key_lbl = tk.Label(top, text=key if enabled else "", font=(App.FONT, 9, "bold"), fg=App.SUB, bg=bg)
        key_lbl.pack(side="right")
        title_lbl = tk.Label(inner, text=title, font=(App.FONT, 12, "bold"),
                             fg=App.TEXT if enabled else App.DIS_TEXT, bg=bg, anchor="w")
        title_lbl.pack(fill="x", pady=(S(12), S(4)))
        text_lbl = tk.Label(inner, text=text, font=(App.FONT, 9), fg=App.SUB, bg=bg, anchor="nw",
                            justify="left", wraplength=S(190))
        text_lbl.pack(fill="x")
        plain = [box, inner, top, key_lbl, title_lbl, text_lbl]
        if photo is not None:
            plain.append(badge_lbl)                     # transparent picture: follows the hover colour
        if note:
            plain.append(tk.Label(inner, text=note, font=(App.FONT, 9, "bold"), fg="#fbbf24", bg=bg,
                                  anchor="w"))
            plain[-1].pack(fill="x", pady=(S(8), 0))
        if not enabled:
            return
        everything = plain + [badge_lbl]

        def paint(on):
            fill = App.FIELD_HOVER if on else App.FIELD
            for w in plain:
                w.configure(bg=fill)
            box.configure(highlightbackground=App.ACCENT_LINE if on else App.FIELD_EDGE)

        def leave(_e=None):
            def check():
                try:
                    over = self.winfo_containing(*self.winfo_pointerxy())
                except (tk.TclError, KeyError):
                    over = None
                if over not in everything:
                    paint(False)
            self.after(12, check)
        for w in everything:
            w.bind("<Enter>", lambda _e: paint(True), add="+")
            w.bind("<Leave>", leave, add="+")
            w.bind("<Button-1>", lambda _e, f=fmt: self.pick(f), add="+")

    def _count_changed(self):
        on = bool(self.v_count.get())
        settings["rec_countdown"] = on
        self.count_note.configure(
            text=f"{REC_COUNTDOWN_SECONDS} s on-screen countdown before recording starts" if on
            else "recording starts right away")

    def pick(self, fmt):
        if self._done:
            return
        self._done = True
        on = bool(self.v_count.get())
        settings["rec_countdown"] = on
        self.destroy()
        self.app.root.after(80, lambda: self.on_pick(fmt, on))

    def close(self):
        self._done = True
        fade_close(self)


class ChangelogWindow(tk.Toplevel):
    """Settings footer > Changelog: change.md in a scrollable, read-only window (# / ## / ###
    headings and - bullets are styled, # and ## get a ridge line under them, **bold** and `code`
    marks are dropped)."""

    def __init__(self, app):
        super().__init__(app.root)
        prepare_window(self)
        self.title("ymir - changelog")
        try:
            self.iconbitmap(asset_path(ICON_FILE))
        except (tk.TclError, OSError):
            pass
        self.configure(bg=App.BG)
        self.transient(app.root)
        self.attributes("-topmost", True)
        self.minsize(S(380), S(300))
        self.protocol("WM_DELETE_WINDOW", lambda: fade_close(self))

        tk.Label(self, text="Changelog", font=(App.FONT, 13, "bold"), fg=App.TEXT, bg=App.BG,
                 anchor="w").pack(side="top", fill="x", padx=S(18), pady=(S(14), S(8)))
        wrap = tk.Frame(self, bg=App.BG)
        wrap.pack(side="top", fill="both", expand=True, padx=(S(18), S(8)), pady=(0, S(14)))
        self.text = tk.Text(wrap, wrap="word", bg=App.LOGBG, fg=App.TEXT, relief="flat",
                            font=(App.FONT, 10), padx=S(14), pady=S(10), bd=0, highlightthickness=1,
                            highlightbackground=App.BORDER, cursor="arrow", spacing3=2)
        sb = ttk.Scrollbar(wrap, command=self.text.yview)
        self.text.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        self.text.tag_configure("h1", font=(App.FONT, 15, "bold"), foreground=App.TEXT,
                                spacing1=4, spacing3=6)
        self.text.tag_configure("h2", font=(App.FONT, 12, "bold"), foreground=App.ACCENT_TEXT,
                                spacing1=12, spacing3=4)
        self.text.tag_configure("h3", font=(App.FONT, 10, "bold"), foreground=App.TEXT,
                                spacing1=8, spacing3=2)
        self.text.tag_configure("bullet", lmargin1=14, lmargin2=30)
        self.text.tag_configure("rule", font=(App.FONT, 2), spacing1=0, spacing3=6)
        self.rules = []          # the ridges under # and ## headings (resized with the window)
        self.text.bind("<Configure>", self._fit_rules)
        self.render(changelog_text())
        self.text.configure(state="disabled")

        x, y = app.root.winfo_x() + 30, app.root.winfo_y() + 30
        self.geometry(f"520x560+{x}+{y}")
        remember_window(self, "changelog")
        style_title_bar(self, App.BG)
        nav_attach(self, "changelog", app)
        reveal_window(self)
        self.lift()
        self.focus_force()

    def _fit_rules(self, _e=None):
        width = max(40, self.text.winfo_width() - 2 * 14 - 8)
        for rule in self.rules:
            rule.configure(width=width)

    def _add_rule(self, color):
        """A thin line under a heading (like on GitHub)."""
        rule = tk.Frame(self.text, bg=color, height=S(1), width=S(400))
        start = self.text.index("end-1c")
        self.text.window_create("end-1c", window=rule)
        self.text.insert("end-1c", "\n")
        self.text.tag_add("rule", start, "end-1c")
        self.rules.append(rule)

    def render(self, md):
        for raw in md.replace("\r\n", "\n").split("\n"):
            line = raw.rstrip()
            tag = ""
            if line.startswith("### "):
                tag, line = "h3", line[4:]
            elif line.startswith("## "):
                tag, line = "h2", line[3:]
            elif line.startswith("# "):
                tag, line = "h1", line[2:]
            elif line.lstrip().startswith(("- ", "* ")):
                tag, line = "bullet", "\u2022  " + line.lstrip()[2:]
            line = line.replace("**", "").replace("`", "")
            self.text.insert("end", line + "\n", tag)
            if tag == "h1":
                self._add_rule(App.FIELD_EDGE)
            elif tag == "h2":
                self._add_rule(App.BORDER)


def apply_theme(name):
    """Make `name` the live theme: sets the colours / radii / font every widget reads.
    (Widgets built afterwards use it; App.rebuild_ui() rebuilds the visible ones.)"""
    if name not in THEMES:
        name = DEFAULT_THEME
    P = build_palette(name)
    settings["theme"] = name
    for key, value in P.items():
        setattr(App, key, value)
    ActionTile.LOOK = {   # (fill, outline, outline_width, label_fg, badge_outline, badge_fg)
        "normal":   (P["FIELD"], P["FIELD_EDGE"], 1, P["TEXT"], P["FIELD_EDGE_HOVER"], P["BADGE_FG"]),
        "hover":    (P["FIELD_HOVER"], P["FIELD_EDGE_HOVER"], 1, "#ffffff", P["BADGE_HOVER"],
                     P["BADGE_FG_HOVER"]),
        "active":   (P["ACCENT_BG"], P["ACCENT_LINE"], 2, "#ffffff", P["ACCENT_BADGE"],
                     P["ACCENT_TEXT"]),
        "disabled": (P["DIS_FILL"], P["DIS_EDGE"], 1, P["DIS_TEXT"], P["DIS_BADGE"], P["DIS_TEXT"]),
    }
    ActionTile.OFF_ICON = P["DIS_ICON"]
    ToggleSwitch.ON, ToggleSwitch.OFF, ToggleSwitch.KNOB = P["ACCENT"], P["SWITCH_OFF"], P["KNOB"]
    KeyButton.NORMAL, KeyButton.HOVER, KeyButton.CAPTURE = (
        P["FIELD"], P["FIELD_HOVER"], P["ACCENT_BG"])
    ModernDropdown.BG, ModernDropdown.HOVER, ModernDropdown.EDGE = (
        P["FIELD"], P["FIELD_HOVER"], P["FIELD_EDGE"])
    ModernDropdown.TEXT, ModernDropdown.SUB, ModernDropdown.ACCENT = (
        P["TEXT"], P["SUB"], P["ACCENT"])
    ModernDropdown.WIP_BG, ModernDropdown.WIP_FG = P["PILLS"]["waiting"][1:]
    return name


def main():
    offer_backup_restore()  # a backup that differs from the files in use: overwrite them?
    load_stats()          # stats + settings (saved keybinds, webhook, family)
    save_backups(only_missing=True)     # first run with backups: make the first copy now
    atexit.register(save_backups)       # ... and again whenever the macro ends
    ensure_override_dir() # Documents\\ymir\\asset_override: users drop their own pictures here
    register_ymir_file_type()   # Windows: the lambda icon on .ymir files (no admin needed)
    apply_settings()
    register_hotkeys()
    bot_restart()         # Discord bot mode: start listening for !commands
    global UI_SCALE
    UI_SCALE = _screen_scale()
    if abs(UI_SCALE - settings.get("ui_scale", 1.0)) > 0.01:
        settings.pop("window", None)
        settings.pop("windows", None)
        save_windows()
    settings["ui_scale"] = UI_SCALE
    root = tk.Tk()
    apply_ui_scale(root)
    App(root)
    push_stats(save=False)  # show the saved numbers right away
    root.mainloop()


if __name__ == "__main__":
    main()