"""ymir: ui.settings.customize_tab."""
from tkinter import colorchooser, font as tkfont
import tkinter as tk

from ymir.control import request_stop, running
from ymir.config import MINI_POS_OPTIONS
from ymir.control import running
from ymir.preferences import MAX_LOOP_DELAY, MAX_LOOP_TIMES, loop_summary, settings
from ymir.stats_store import save_stats
from ymir.themes import ACCENT_CHOICES, FONT_CHOICES
from ymir.ui.apply_theme import apply_theme
from ymir.ui.controls import ModernDropdown
from ymir.ui.scaling import S
from ymir.vision import _debug_hits, _debug_lock


class CustomizeTab:
    """Part of SettingsWindow."""

    def build_customize(self, card):
        """The "Advanced settings" drop-down at the bottom of the THEME card."""
        from ymir.ui.app import window
        head = tk.Label(card, font=(window.App.FONT, 10), fg=window.App.TEXT, bg=window.App.CARD, anchor="w",
                        cursor="hand2")
        head.pack(fill="x", pady=(S(6), 0))
        c = tk.Frame(card, bg=window.App.CARD)          # the options, packed only while open

        def show(opened):
            self.advanced_open = opened          # kept when a choice rebuilds the window
            head.configure(text="Advanced settings  " + ("\u25b4" if opened else "\u25be"))
            if opened:
                c.pack(fill="x")
            else:
                c.pack_forget()

        head.bind("<Button-1>", lambda _e: show(not self.advanced_open))
        show(getattr(self, "advanced_open", False))
        tk.Label(c, text="Your choices stay when you switch themes.", font=(window.App.FONT, 8),
                 fg=window.App.SUB, bg=window.App.CARD, anchor="w").pack(fill="x", pady=(S(8), 0))

        def title(text):
            tk.Label(c, text=text, font=(window.App.FONT, 9), fg=window.App.TEXT, bg=window.App.CARD,
                     anchor="w").pack(fill="x", pady=(S(10), S(4)))

        def choices(key, options):
            row = tk.Frame(c, bg=window.App.BORDER, padx=S(1), pady=S(1))
            row.pack(fill="x")
            for i, (value, text) in enumerate(options):
                on = settings[key] == value
                b = tk.Label(row, text=text, font=(window.App.FONT, 9, "bold"), pady=S(5), cursor="hand2",
                             bg=window.App.ACCENT_BG if on else window.App.CARD,
                             fg=window.App.ACCENT_TEXT if on else window.App.SUB)
                row.columnconfigure(i, weight=1, uniform="choice")
                b.grid(row=0, column=i, sticky="ew")
                b.bind("<Button-1>", lambda _e, v=value, k=key: self.set_look(k, v))

        title("Accent colour")
        row = tk.Frame(c, bg=window.App.CARD)
        row.pack(fill="x")

        def swatch(text, colour, command, selected):
            b = tk.Label(row, text=text, width=2, font=(window.App.FONT, 10, "bold"), bg=colour,
                         fg="#ffffff", cursor="hand2", highlightthickness=2,
                         highlightbackground=window.App.TEXT if selected else window.App.CARD)
            b.pack(side="left", padx=(0, S(3)), ipady=S(1))
            b.bind("<Button-1>", lambda _e: command())

        current = settings["accent"]
        swatch("A", window.App.FIELD, lambda: self.set_look("accent", ""), not current)   # A = automatic
        for colour in ACCENT_CHOICES:
            swatch("", colour, lambda v=colour: self.set_look("accent", v), current == colour)
        swatch("+", window.App.FIELD, self.pick_accent, bool(current) and current not in ACCENT_CHOICES)

        title("Font")
        installed = set(tkfont.families())
        items = [(f, f or "Theme font", ("Aa", window.App.FIELD_EDGE, window.App.TEXT), None)
                 for f in ("",) + FONT_CHOICES if not f or f in installed]
        ModernDropdown(c, items, settings["font"],
                       lambda v: self.set_look("font", v)).pack(fill="x")
        title("Corners")
        choices("corners", (("theme", "Theme"), ("square", "Square"), ("soft", "Soft"),
                            ("round", "Round")))
        title("Animation speed")
        choices("anim_speed", (("fast", "Fast"), ("normal", "Normal"), ("relaxed", "Relaxed")))

    def pick_accent(self):
        from ymir.ui.app import window
        colour = colorchooser.askcolor(settings["accent"] or window.App.ACCENT, parent=self,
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

    def on_test_toggle(self):
        settings["test_overlay"] = bool(self.v_test.get())
        if running():               # a run keeps the way it started, so stop it
            request_stop()
            self.say("Macro stopped. Press Run to use the new setting.")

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
        from ymir.ui.app import window
        if not hasattr(self, "loop_seg"):
            return
        on, kind = self.v_loop_on.get(), self.v_loop_kind.get()
        for k, b in self.loop_seg.items():
            b.configure(bg=window.App.ACCENT_BG if k == kind else window.App.CARD,
                        fg=window.App.ACCENT_TEXT if k == kind else window.App.SUB)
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

    def on_animated_theme_toggle(self):
        settings["animated_theme"] = bool(self.v_anim_theme.get())
        save_stats()           # sparkle_tick picks it up on its next frame

    def on_compact_toggle(self):
        settings["compact_ui"] = bool(self.v_compact.get())
        save_stats()
        if settings["compact_ui"]:
            self.mini_box.pack(fill="x")
        else:
            self.mini_box.pack_forget()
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
