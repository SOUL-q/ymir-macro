"""ymir: preferences."""
import re

from ymir.config import DEFAULT_LOOP_DELAY, DEFAULT_MINI_POS, MAX_GRAPH_HOURS, MINI_POS_OPTIONS
from ymir.macros.files import IMAGE_CONF_MAX, IMAGE_CONF_MIN, family_valid
from ymir.themes import ANIM_SPEEDS, CORNER_STYLES, DEFAULT_THEME, FONT_CHOICES, THEMES
from ymir import platform_input
from ymir import state as state_mod


# ------------------------------ settings --------------------------------
# bind id -> (label shown in the Settings window, default key)
HOTKEY_BINDS = {
    "start": ("Start / stop (toggle)", state_mod.START_KEY),
    "pause": ("Pause / resume", state_mod.PAUSE_KEY),
    "record": ("Record", state_mod.RECORD_KEY),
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
    "tracker": [],          # up to 3 [mutation, fish] pairs counted in the Fisch report ("Any" = either)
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
    "accent": "",           # Settings > UI > Theme > Advanced settings: "" = the theme's own colour
    "font": "",             # "" = the theme's own font
    "corners": "theme",     # theme / square / soft / round
    "anim_speed": "normal", # fast / normal / relaxed
    "mini_pos": DEFAULT_MINI_POS,   # Settings > UI: Left / Middle / Right edge of the screen
    "animations": True,     # Settings > UI > "GUI animations"
    "animated_theme": True, # Settings > UI > "Animated theme": moving scenes of the theme
    "less_windows": True,   # Settings > UI > "Less windows": a window opened from Settings replaces it
    "rec_countdown": True,  # Record window > Countdown: wait 5 s (with an on-screen countdown) before recording
    "show_conf": False,     # Fix image detection: show the Confidence sliders
    "debug": False,         # Settings > Macros > Show overlay: outline every picture the macro finds, with its score
    "test_overlay": False,  # Settings > Macros > Debug: watch only; never saved as on after a restart
    "capture_fps": 0,       # Settings > Macros > Debug: reel screenshots per second (0 = no limit)
    "image_conf": {},       # {picture file name: confidence} (only the sliders that were moved)
    "monitor": 1,           # Settings > Keybinds > Monitor: 1 = first monitor, 2 = second, ...
    "window": None,         # {"x", "y", "w", "h"} of the main window (None = never moved/resized)
    "windows": {},          # {window name: {"x", "y", "w", "h"}} - where every other window was left
}


def apply_settings():
    """Copy the saved keybinds into the key variables the macro uses."""
    kb = settings["keybinds"]
    state_mod.START_KEY, state_mod.PAUSE_KEY, state_mod.RECORD_KEY = kb["start"], kb["pause"], kb["record"]
    platform_input.MONITOR_INDEX = max(1, int(settings["monitor"]))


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
    from ymir.ui import theme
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
    if saved.get("theme") in THEMES and theme.theme_in_season(saved["theme"]):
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
    if isinstance(saved.get("animated_theme"), bool):
        settings["animated_theme"] = saved["animated_theme"]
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
