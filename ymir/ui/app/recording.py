"""ymir: ui.app.recording."""
import os
import time
import tkinter as tk

from ymir.control import running
from ymir.macros.files import (
    CUSTOM_PREFIX, MACRO_EXT, REC_COUNTDOWN_SECONDS, REC_EXT, custom_dir, rec_dir, safe_rec_name)
from ymir.macros.recorder import MacroRecorder, TinyTaskRecorder
from ymir.monitors import macro_monitor_rect
from ymir.stats_store import save_stats
from ymir.ui.overlays import CountdownOverlay
from ymir.ui.recording_windows import RecordChoiceWindow, SaveRecordingWindow
from ymir.ui.scaling import S
from ymir import state as state_mod


class RecordingMixin:
    """Part of App."""

    def toggle_record(self):
        """Record button (or F8 while no macro is picked): ask which format, then record."""
        if running() or state_mod._recording:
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
        from ymir.ui.app import window
        if running() or state_mod._recording:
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
        label = tk.Label(ind, font=(window.App.FONT, 11, "bold"), fg="#ffffff", bg="#111111", padx=S(14), pady=S(8), width=34)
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
        live_text = f"\u25cf REC {'.rec' if fmt == 'rec' else '.ymir'}   press {state_mod.RECORD_KEY.upper()} to stop"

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
