"""ymir: engine."""
import ctypes
import mss
import os
import random
import threading
import time

from ymir.config import BASE_HEIGHT, DOUBLE_TAP_GAP, FORCE_SCALE, IS_WIN
from ymir.discord.webhook import notify_async, post_webhook, webhook_url
from ymir.events import _sct_lock, detail, ev, log, set_step, show, state, stats
from ymir.monitors import pick_monitor
from ymir.paths import ensure_override_dir
from ymir.platform_input import pydirectinput
from ymir.state import LOOT_MAIN, STAT_NAMES, _macro_steps, collect_steps, stat_names
from ymir.stats_store import push_stats
from ymir import events
from ymir import state as state_mod


def notify_run_async(title, seconds, run_no):
    """Discord: one small embed per finished run (if the webhook / bot is set up and it is switched on)."""
    from ymir.discord import embeds
    from ymir.macros import files as files_mod
    from ymir import preferences
    if not webhook_url() or not preferences.settings["webhook"]["notify_run"]:
        return
    family = preferences.settings.get("family", "")
    if files_mod.is_custom(family) and files_mod.custom_macro_is_fisch(family):
        return                          # Fisch macros only post the "Caught" embeds
    embed = {"title": f"{title} - run {run_no} finished", "color": embeds.DISCORD_COLORS["green"],
             "description": f"Took {fmt_time(seconds)}  |  {stats['runs']} runs so far",
             "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}

    def work():
        ok, msg = post_webhook("", ping=False, embed=embed)
        if not ok:
            log(f"Discord: {msg}")
    threading.Thread(target=work, daemon=True).start()


def tick(scan=True):
    """Called constantly while the macro runs: handles stop, pause and the popup guard."""
    from ymir.macros import runtime
    if getattr(runtime._lane, "abort", None) is not None:      # a lane of a 'together' block
        runtime.lane_tick()
        return
    if state["quit"]:
        raise SystemExit
    while state["paused"]:
        if state["quit"]:
            raise SystemExit
        time.sleep(0.1)
    if scan:
        runtime.popup_guard()
        return runtime.listener_check()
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
    from ymir.macros import files as files_mod
    from ymir.macros import parser
    for key in list(_pressed_keys | files_mod._custom_held):
        try:
            pydirectinput.keyUp(key)
        except Exception:  # noqa: BLE001
            pass
    _pressed_keys.clear()
    files_mod._custom_held.clear()
    parser._release_mouse()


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
    from ymir.macros import actions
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
    centre = (events._monitor["left"] + events._monitor["width"] // 2, events._monitor["top"] + events._monitor["height"] // 2)
    pydirectinput.moveTo(*centre)
    try:
        if "f10" not in (state_mod.START_KEY.lower(), state_mod.PAUSE_KEY.lower(), state_mod.RECORD_KEY.lower()):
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
            actions._macro_mouse_rel(0, 1000)
            wait(0.02, scan=False)
        wait(0.2, scan=False)
    finally:
        pydirectinput.keyUp("shift")
        pydirectinput.mouseUp(button="right")
    pydirectinput.moveTo(*centre)
    wait(0.5, scan=False)


def config_main_loot(config):
    """{name: picture} of the main drops in a config's script, also before it has ever run."""
    from ymir.macros import files as files_mod
    from ymir.macros import parser
    if not (files_mod.is_custom(config) and files_mod.family_valid(config)):
        return {}
    try:
        with open(files_mod.custom_path(config), "r", encoding="utf-8-sig") as fh:
            return main_loot_of(parser.parse_macro(fh.read())[1])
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
    from ymir import control
    from ymir.fisch import bar_finder
    from ymir.fisch.test_overlay import run_test_overlay, test_overlay_on
    from ymir.macros import files as files_mod
    from ymir.macros import runtime
    from ymir import preferences
    try:
        state_mod.run_config = preferences.settings["family"]
        events._scale = _screen_scale()     # pictures you added are scaled with it
        _log_overrides()
        runtime._listen_rest.clear()
        title, _mode, program = runtime.load_macro_program(preferences.settings["family"])
        log(f"Started '{title}' ({preferences.loop_summary()})")
        stat_names.update(STAT_NAMES)
        ev.put(("stat_names",))
        ev.put(("loot_seed", main_loot_of(program)))
        done = 0                         # runs finished since Start
        runtime._initial_ran.clear()

        # Initialise mss manually so _reinit_mss() can replace it while running.
        try:
            events._sct = mss.mss()
            events._monitor = pick_monitor(events._sct.monitors)
            events._scale = FORCE_SCALE if FORCE_SCALE else events._monitor["height"] / BASE_HEIGHT
            if abs(events._scale - 1.0) > 0.01:
                log(f"Screen is {events._monitor['width']}x{events._monitor['height']}: scaling the picture "
                    f"to 1080p size (x{1 / events._scale:.2f}) so the images match")
            control.set_status("running")
            family = preferences.settings["family"]
            if test_overlay_on():           # before anything that could click: setup and script
                run_test_overlay(program)
            if files_mod.is_custom(family) and files_mod.custom_macro_is_fisch(family) and bar_finder.fisch_settings()["setup"] == "On":
                fisch_auto_setup()
            while True:
                state["run_t0"] = time.time()
                ev.put(("run_started",))
                _macro_steps[:] = collect_steps(program)
                ev.put(("steps",))
                if not _macro_steps:
                    set_step(0)
                lp = preferences.settings["loop"]
                show(title, f"Run {done + 1}" + (f" of {lp['times']}" if lp["mode"] == "times" else ""))
                log(f"Run {stats['runs'] + 1} started")
                runtime.run_macro_once(title, program)
                took = time.time() - state["run_t0"]
                state["run_t0"] = None
                stats["runs"] += 1
                ev.put(("run_ended",))
                push_stats()
                log(f"Run {stats['runs']} finished in {fmt_time(took)}")
                notify_run_async(title, took, stats["runs"])
                done += 1
                lp = preferences.settings["loop"]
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
                    if events._sct is not None:
                        events._sct.close()
                except Exception:  # noqa: BLE001
                    pass
    except SystemExit:
        log("Stopped")
    except Exception as e:  # noqa: BLE001 - show any error in the window
        stats["errors"] += 1
        push_stats()
        log(f"Error: {type(e).__name__}: {e}")
        if preferences.settings["webhook"]["notify_error"]:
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
