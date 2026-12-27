"""ymir: control."""
import threading

from ymir.engine import macro_main
from ymir.events import ev, log, state
from ymir import events
from ymir import state as state_mod


def set_status(key):
    if key in ("waiting", "running", "retrying"):
        state["phase_status"] = key
    if not state["paused"] or key in ("idle", "paused"):
        ev.put(("status", key))


# ----------------------------- controls ---------------------------------
def running():
    return events.worker is not None and events.worker.is_alive()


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
    from ymir.discord import reports
    from ymir.fisch import bar_finder
    from ymir.macros import files
    from ymir import preferences
    if state_mod._recording:
        return
    if running():
        return
    if not preferences.settings["family"] or not files.family_valid(preferences.settings["family"]):
        log("Pick or create a macro first: Settings > Macros")
        return
    state.update(paused=False, quit=False, manual_start=manual,
                 phase_status="running", run_t0=None)
    bar_finder.reel_state_reset()
    events.worker = threading.Thread(target=macro_main, daemon=True)
    events.worker.start()
    reports.start_reporter()
    ev.put(("started",))


def hotkey_start():
    """The start key as a hotkey. With no macro picked there is nothing to run, so it opens the
    Record window instead (the UI thread opens it); otherwise it toggles the macro."""
    from ymir.macros import files
    from ymir import preferences
    if (not running() and not state_mod._recording
            and not (preferences.settings["family"] and files.family_valid(preferences.settings["family"]))):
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
            old = events.worker

            def restart():
                old.join(3.0)
                if not running():
                    start_macro()
            threading.Thread(target=restart, daemon=True).start()
    else:
        start_macro()
