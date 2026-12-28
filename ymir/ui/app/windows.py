"""ymir: ui.app.windows."""
from tkinter import messagebox
import os
import re
import sys
import threading
import tkinter as tk
import webbrowser

from ymir.config import DEFAULT_MINI_POS, VERSION
from ymir.control import request_stop, running
from ymir.discord.reports import final_report, report
from ymir.events import log
from ymir.macros.files import (
    custom_filename, custom_macro_is_fisch, family_items, family_valid, is_rec, rec_filename)
from ymir.platform_input import keyboard
from ymir.preferences import settings
from ymir.stats_store import full_height, save_backups, save_stats, save_windows
from ymir.ui.changelog import ChangelogWindow
from ymir.ui.scaling import S
from ymir.ui.settings.window import SettingsWindow
from ymir.updater import _update, install_update, parse_version
from ymir import state as state_mod


class WindowsMixin:
    """Part of App."""

    def show_mini(self):
        """Hide the window and show a small always-on-top stats bar in the top-right corner.
        It goes away (and the window comes back) when the macro stops."""
        from ymir.ui import hud
        if self.mini is not None or not settings.get("compact_ui", False):
            return
        m = self.mini = tk.Toplevel(self.root, bg=self.CARD)
        m.withdraw()                        # built + placed unseen, shown at the end
        m.overrideredirect(True)            # no title bar / taskbar button
        m.attributes("-topmost", True)
        name, kind = self.mini_config()     # which macro is running
        values = {key: self.stat_labels[key].cget("text") for key, _c in self.MINI_ITEMS}
        self.mini_bar = hud.MiniHud(m, name, kind, values)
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
        from ymir.ui import animation
        if self.mini is None:
            return
        self.mini.destroy()
        self.mini = None
        animation.reveal_window(self.root)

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
        from ymir.ui import titlebar
        if self.settings_win is not None:
            self.settings_win.deiconify()
            titlebar.expand_if_collapsed(self.settings_win)       # rolled up to its bar: roll it back down
            self.settings_win.attributes("-topmost", True)
            self.settings_win.lift()
            self.settings_win.focus_force()
            return
        self.settings_win = SettingsWindow(self)

    def refresh_hotkeys(self):
        """Hotkeys were changed in Settings: update the tile badges and the hint."""
        self.btn_start.update_tile(key_text=state_mod.START_KEY.upper())
        self.btn_pause.update_tile(key_text=state_mod.PAUSE_KEY.upper())
        self.btn_record.update_tile(key_text=state_mod.RECORD_KEY.upper())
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
        from ymir.ui import animation
        state = self.root.state()
        if {state, getattr(self, "win_state", "normal")} == {"normal", "zoomed"}:
            animation.cover_redraw(self.root)  # maximized or restored
        self.win_state = state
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
        new = {"x": x, "y": y, "w": w, "h": full_height(r, h)}
        if new != settings.get("window"):
            settings["window"] = new
            save_windows()

    def on_close(self):
        if self.geo_job:
            self.root.after_cancel(self.geo_job)
        self.save_window()
        if self.settings_win is not None:
            self.settings_win.close()
        was_running = running()
        request_stop()
        if was_running:             # the app is closing: send the report before it is gone
            self.root.withdraw()
            sender = threading.Thread(target=final_report, args=(report["run"],), daemon=True)
            sender.start()
            sender.join(15)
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
