"""ymir: ui.app.events."""
import ctypes
import queue
import sys
import time
import tkinter as tk

from ymir.fisch.test_overlay import test_overlay_on
from ymir.config import IS_MAC, IS_WIN
from ymir.control import running
from ymir.engine import fmt_time
from ymir.events import ev
from ymir.fisch.bar_finder import _reel_state, fisch_settings
from ymir.preferences import settings
from ymir.state import LOOT_MAIN, _macro_steps, config_names, loot_of, stat_names, step_names
from ymir.stats_store import save_stats
from ymir.ui.overlays import DebugOverlay
from ymir.vision import _debug_hits, _debug_lock
from ymir import state as state_mod


class EventsMixin:
    """Part of App."""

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
            config_names[state_mod.run_config] = dict(stat_names)
            self.show_stat_names()
        elif kind == "loot_seed":
            self.loot_seed = e[1]
        elif kind == "loot_clear":
            loot_of(e[1]).clear()
            self.draw_loot()
            save_stats()
        elif kind == "loot":
            item = loot_of(state_mod.run_config).setdefault(e[1], [0, "", LOOT_MAIN])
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

    def report_once(self, what, error):
        """Put a UI error in the terminal once, instead of 30 times a second."""
        seen = self.__dict__.setdefault("_reported", set())
        key = (what, type(error).__name__, str(error))
        if key not in seen:
            seen.add(key)
            print(f"[{what}] {type(error).__name__}: {error}", file=sys.stderr)

    def keep_overlay_on_top(self):
        """Games going borderless can cover topmost windows: put ours back, without taking focus."""
        if not IS_WIN or time.time() - getattr(self, "lifted_at", 0.0) < 1.0:
            return
        self.lifted_at = time.time()
        wins = list(getattr(self, "outline", []))
        if getattr(self, "debug_overlay", None) is not None:
            wins.append(self.debug_overlay)
        try:
            user32 = ctypes.WinDLL("user32")        # own handle: no argtypes set elsewhere
            for win in wins:
                hwnd = user32.GetParent(win.winfo_id()) or win.winfo_id()
                # HWND_TOPMOST; NOSIZE | NOMOVE | NOACTIVATE
                user32.SetWindowPos(ctypes.c_void_p(hwnd), ctypes.c_void_p(-1), 0, 0, 0, 0, 0x13)
        except Exception as e:  # noqa: BLE001
            self.report_once("overlay", e)

    def debug_tick(self):
        """Show overlay: show / update / remove the outlines overlay (called from pump)."""
        state = (bool(settings.get("debug")), settings.get("family"), running(), str(fisch_settings()),
                 str(_reel_state.get("region")), settings.get("monitor"), settings.get("test_overlay"))
        try:
            if state != getattr(self, "outline_state", None):
                self.update_outline()
                self.outline_state = state      # only once it worked, so a failure is retried
            self.update_outline_status()
        except Exception as e:  # noqa: BLE001
            self.report_once("overlay", e)
            self.clear_outline()                # no half-built overlay left on screen
            self.outline_state = state          # try again at the next change
        self.keep_overlay_on_top()
        want = (bool(settings.get("debug")) or test_overlay_on()) and running() and (IS_WIN or IS_MAC)
        ov = getattr(self, "debug_overlay", None)
        if ov is not None:
            try:
                alive = bool(ov.winfo_exists())
            except tk.TclError:
                alive = False
            if not alive:           # a theme change destroyed it: make a new one
                ov = self.debug_overlay = None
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
            self.pump_once()
        except Exception as e:  # noqa: BLE001 - the window must keep updating
            self.report_once("ui", e)
        finally:
            self.root.after(100, self.pump)

    def pump_once(self):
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
            shown.update({n: (n, v[0], v[1]) for n, v in loot_of(state_mod.run_config).items() if v[2] == LOOT_MAIN})
            self.mini_bar.set_loot(list(shown.values()))
            self.mini_bar.set_catch(_reel_state.get("catch", ("", 0)))
