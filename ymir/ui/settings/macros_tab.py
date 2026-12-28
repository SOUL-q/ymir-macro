"""ymir: ui.settings.macros_tab."""
import os
import subprocess
import tkinter as tk

from ymir.config import IS_MAC, IS_WIN
from ymir.macros.files import custom_dir, family_items, is_custom, pack_dir, rec_dir
from ymir.paths import data_dir
from ymir.preferences import settings
from ymir.ui.asset_window import AssetOverrideWindow
from ymir.ui.controls import ActionBar, ModernDropdown
from ymir.ui.editor.window import MacroEditorWindow
from ymir.ui.guide import GuideWindow
from ymir.ui.scaling import S


class MacrosTab:
    """Part of SettingsWindow."""

    # ----- configs tab -----
    def build_family(self, page):
        # section 1: the macro that runs
        from ymir.ui.app import window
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
        c = self.card(page, "DEBUG", "See what the macro sees.")
        self.v_debug = tk.BooleanVar(value=bool(settings.get("debug", False)))
        self.check(c, "Show overlay", self.v_debug, self.on_debug_toggle)
        self.hint(c, "On: while the macro runs, every picture it recognises is outlined on screen in "
                     "real time with its match score (green = accepted, amber = seen but below its "
                     "threshold). Windows and macOS only.")
        self.reel_box = tk.Frame(c, bg=window.App.CARD)    # fisch macros only (see show_fisch)
        self.v_test = tk.BooleanVar(value=bool(settings.get("test_overlay", False)))
        self.check(self.reel_box, "Test overlay", self.v_test, self.on_test_toggle)
        self.hint(self.reel_box, "On: Run only watches. Nothing is clicked or pressed, and the overlay and "
                                 "simulation are shown. Fish by hand to check what the macro sees.")
        tk.Label(self.reel_box, text="Reel screenshots per second", font=(window.App.FONT, 10), fg=window.App.TEXT, bg=window.App.CARD,
                 anchor="w").pack(fill="x", pady=(S(10), S(4)))
        ModernDropdown(self.reel_box, [(str(n), f"{n} per second" if n else "No limit",
                            (str(n)[0] if n else "\u221e", "#2a3042", "#9aa3b8"), None)
                           for n in (0, 120, 60, 30)],
                       str(settings.get("capture_fps", 0)), self.on_capture_fps).pack(fill="x")
        self.hint(self.reel_box, "Lower uses less CPU, but the bar may follow the fish less accurately.")

        self.fisch_box = tk.Frame(page, bg=page.cget("bg"), height=S(1))
        self.fisch_box.pack(fill="x", before=c.master)     # fisch settings sit above the overlay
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
        opts = self.loop_opts = tk.Frame(r, bg=window.App.CARD)      # only shown while repeat is on
        opts.columnconfigure(0, weight=1)

        def cap(row, text):
            tk.Label(opts, text=text, font=(window.App.FONT, 10), fg=window.App.TEXT, bg=window.App.CARD,
                     anchor="w").grid(row=row, column=0, sticky="w", pady=S(5))

        def box(parent, var):
            return tk.Entry(parent, textvariable=var, width=5, justify="center", font=(window.App.FONT, 10),
                            fg=window.App.TEXT, bg=window.App.FIELD, insertbackground=window.App.TEXT, relief="flat",
                            highlightthickness=1, highlightbackground=window.App.FIELD_EDGE,
                            highlightcolor=window.App.ACCENT)

        def unit(parent, text):
            return tk.Label(parent, text=text, font=(window.App.FONT, 9), fg=window.App.SUB, bg=window.App.CARD,
                            width=7, anchor="w")

        cap(0, "How many times")
        seg = tk.Frame(opts, bg=window.App.BORDER, padx=S(1), pady=S(1))
        seg.grid(row=0, column=1, sticky="e", pady=S(5))
        self.loop_seg = {}
        for kind, label in (("forever", "Forever"), ("times", "Set number")):
            b = tk.Label(seg, text=label, font=(window.App.FONT, 9, "bold"), padx=S(12), pady=S(4), cursor="hand2")
            b.pack(side="left")
            b.bind("<Button-1>", lambda _e, k=kind: self.set_loop_kind(k))
            self.loop_seg[kind] = b

        self.loop_times_row = []                              # only shown for "Set number"
        cap(1, "Number of runs")
        self.loop_times_row.append(opts.grid_slaves(row=1, column=0)[0])
        times = tk.Frame(opts, bg=window.App.CARD)
        times.grid(row=1, column=1, sticky="e", pady=S(5))
        box(times, self.v_loop_times).pack(side="left", ipady=S(4))
        unit(times, "times").pack(side="left", padx=(S(8), 0))
        self.loop_times_row.append(times)

        cap(2, "Wait between runs")
        delay = tk.Frame(opts, bg=window.App.CARD)
        delay.grid(row=2, column=1, sticky="e", pady=S(5))
        box(delay, self.v_loop_delay).pack(side="left", ipady=S(4))
        unit(delay, "seconds").pack(side="left", padx=(S(8), 0))

        # what will happen, in one sentence
        self.loop_sum = tk.Label(r, font=(window.App.FONT, 9), fg=window.App.TEXT, bg=window.App.LOGBG, anchor="w",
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
        from ymir.ui.app import window
        one = len(text) == 1
        b = tk.Label(parent, text=text, font=(window.App.FONT, 15 if one else 9, "bold"),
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
