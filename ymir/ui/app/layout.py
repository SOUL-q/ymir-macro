"""ymir: ui.app.layout."""
import tkinter as tk

from ymir.config import VERSION
from ymir.control import toggle_macro, toggle_pause
from ymir.preferences import settings
from ymir.state import stat_names, step_names
from ymir.stats_store import reset_stats, save_stats
from ymir.ui.icons import trash_icon
from ymir.ui.scaling import S, icon_scale
from ymir.updater import start_update_check
from ymir import state as state_mod


class LayoutMixin:
    """Part of App."""

    def build_controls(self):
        from ymir.ui import widgets
        row = tk.Frame(self.root, bg=self.BG)
        row.pack(side="bottom", fill="x", padx=S(16), pady=(S(5), S(5)))
        for col in range(3):
            row.columnconfigure(col, weight=1, uniform="tiles")

        self.btn_start = widgets.ActionTile(row, "Run Macro", state_mod.START_KEY.upper(), "play",
                                    self.ACCENT, toggle_macro, self.BG)
        self.btn_pause = widgets.ActionTile(row, "Pause", state_mod.PAUSE_KEY.upper(), "pause",
                                    "#f5b942", toggle_pause, self.BG)
        self.btn_record = widgets.ActionTile(row, "Record", state_mod.RECORD_KEY.upper(), "rec", "#ef4444",
                                     self.toggle_record, self.BG)
        for col, tile in enumerate((self.btn_start, self.btn_pause, self.btn_record)):
            tile.grid(row=0, column=col, sticky="ew",
                      padx=(0 if col == 0 else 4, 0 if col == 2 else 4))

    def build_now(self):
        from ymir.ui.app import window
        from ymir.ui import widgets
        self.overview = self.card()
        c = self.now_box = tk.Frame(self.overview, bg=self.CARD)
        c.pack(fill="x")
        top = tk.Frame(c, bg=self.CARD)
        top.pack(fill="x")
        self.now_title = tk.Label(top, text="Not running", font=(window.App.FONT, 16, "bold"),
                                  fg=self.TEXT, bg=self.CARD, anchor="w")
        self.now_title.pack(side="left")
        self.step_count = tk.Label(top, text="", font=(window.App.FONT, 9),
                                   fg=self.SUB, bg=self.CARD)
        self.step_count.pack(side="right")
        self.now_detail = tk.Label(c, text=self.idle_hint(), font=(window.App.FONT, 10),
                                   fg=self.SUB, bg=self.CARD, anchor="w",
                                   justify="left", wraplength=S(380))
        self.now_detail.pack(fill="x", pady=(S(2), S(12)))
        self.now_detail.bind("<Configure>", lambda e: self.now_detail.configure(wraplength=max(200, e.width - 4)))
        self.stepper = widgets.Stepper(c, len(step_names()), self.CARD,
                               (self.STEP_DONE, self.ACCENT_SOFT, self.STEP_PENDING))
        self.stepper.pack(fill="x")

    def build_stats(self):
        from ymir.ui.app import window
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
                                  fg=self.SUB, font=(window.App.FONT, 12))
        self.reset_btn.pack(side="right", padx=(S(6), 0))
        self.reset_btn.bind("<Button-1>", self.on_reset_click)
        self.reset_btn.bind("<Enter>", lambda _e: self._paint_reset(True))
        self.reset_btn.bind("<Leave>", lambda _e: self._paint_reset(False))
        colors = {"errors": self.SUB}      # turns red when there is an error
        for i, (key, caption) in enumerate(items):
            box = tk.Frame(row, bg=self.CARD)
            box.pack(side="left", expand=True, fill="x")
            val = tk.Label(box, text="--:--" if key in ("run_last", "run_time") else "0",
                           font=(window.App.FONT, 16, "bold"),
                           fg=colors.get(key, self.TEXT), bg=self.CARD)
            val.pack()
            cap = tk.Label(box, text=stat_names.get(key, caption), font=(window.App.FONT, 8), fg=self.SUB,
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
        from ymir.ui.app import window
        from ymir.ui import crt
        if parent is None:
            c = self.card("ACTIVITY", expand=True)
        else:
            c = tk.Frame(parent, bg=self.CARD)
            c.pack(fill="both", expand=True, padx=S(18), pady=(S(10), S(10)))
            head = tk.Frame(c, bg=self.CARD)
            head.pack(fill="x", pady=(0, S(8)))
            tk.Label(head, text="Activity", font=(window.App.FONT, 9, "bold"), fg=self.TEXT,
                     bg=self.CARD).pack(side="left")
            clear = tk.Label(head, text="Clear", font=(window.App.FONT, 8), fg=self.SUB, bg=self.CARD,
                             cursor="hand2")
            clear.pack(side="right")
            clear.bind("<Button-1>", lambda _e: self.clear_log())
            clear.bind("<Enter>", lambda _e: clear.configure(fg=self.TEXT))
            clear.bind("<Leave>", lambda _e: clear.configure(fg=self.SUB))
        # the Text only stores the lines and their colours; CrtScreen is what you see
        self.log_text = tk.Text(c, state="disabled")
        self.crt = crt.CrtScreen(c, self.log_text)
        self.crt.pack(fill="both", expand=True)
        self.log_text.tag_configure("ts", foreground=self.LOG_TS)
        self.log_text.tag_configure("err", foreground="#f87171")
        self.log_text.tag_configure("good", foreground="#34d399")
        self.log_text.tag_configure("info", foreground=self.ACCENT_SOFT)
        self.log_text.tag_configure("loot", foreground="#fb923c")
        self.log_text.tag_configure("step", foreground="#c084fc")
        self.log_text.tag_configure("warn", foreground="#facc15", font=(window.App.MONO, 9, "bold"))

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
        from ymir.ui.app import window
        from ymir.ui import widgets
        foot = tk.Frame(self.root, bg=self.BG)
        foot.pack(side="bottom", fill="x", padx=S(18), pady=(S(8), S(12)))
        tk.Frame(self.root, height=S(1), bg=self.BORDER).pack(side="bottom", fill="x", padx=S(16))
        self.topmost = tk.BooleanVar(value=bool(settings.get("always_on_top")))
        self.root.attributes("-topmost", self.topmost.get())     # restore the saved state
        left = tk.Frame(foot, bg=self.BG)
        left.pack(side="left")
        sw = widgets.ToggleSwitch(left, self.topmost, self.on_topmost_toggle, parent_bg=self.BG)
        sw.pack(side="left")
        lbl = tk.Label(left, text="Always on top", font=(window.App.FONT, 9), fg=self.SUB,
                       bg=self.BG, cursor="hand2")
        lbl.pack(side="left", padx=(S(8), 0))
        lbl.bind("<Button-1>", sw.flip)
        tk.Label(left, text=VERSION, font=(window.App.FONT, 9), fg=self.SUB,
                 bg=self.BG).pack(side="left", padx=(S(14), 0))
        upd = tk.Label(left, text="\u21bb  Updates", font=(window.App.FONT, 9), fg=self.SUB,
                       bg=self.BG, cursor="hand2")
        upd.pack(side="left", padx=(S(14), 0))
        upd.bind("<Button-1>", lambda _e: start_update_check(manual=True))
        upd.bind("<Enter>", lambda _e: upd.configure(fg=self.TEXT))
        upd.bind("<Leave>", lambda _e: upd.configure(fg=self.SUB))

        self.settings_btn = tk.Label(foot, text="\u2699  Settings", font=(window.App.FONT, 9),
                                     fg=self.SUB, bg=self.BG, cursor="hand2")
        self.settings_btn.pack(side="right")
        self.settings_btn.bind("<Button-1>", lambda _e: self.open_settings())
        self.settings_btn.bind("<Enter>", lambda _e: self.settings_btn.configure(fg=self.TEXT))
        self.settings_btn.bind("<Leave>", lambda _e: self.settings_btn.configure(fg=self.SUB))
