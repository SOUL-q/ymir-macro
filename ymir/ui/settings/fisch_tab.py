"""ymir: ui.settings.fisch_tab."""
import mss
import numpy as np
import time
import tkinter as tk
from tkinter import messagebox

from ymir.events import log
from ymir.fisch.bar_finder import find_any_bar, fisch_settings
from ymir.fisch.blackfairy import BLACKFAIRY
from ymir.fisch import custom_rods
from ymir.fisch.halibut import HALIBUT
from ymir.fisch.reel import ARIA, _parse_reel
from ymir.fisch.strike import SPECIAL_KEYS
from ymir.macros.files import custom_macro_is_fisch, is_custom
from ymir.monitors import macro_monitor_rect
from ymir.preferences import settings
from ymir.stats_store import save_stats
from ymir.ui.controls import ActionBar
from ymir.ui.scaling import S
from ymir import events


class FischTab:
    """Part of SettingsWindow."""

    def build_fisch(self):
        from ymir.ui.app import window
        from ymir.ui import picker
        from ymir.ui import widgets
        self.fisch_inner = tk.Frame(self.fisch_box, bg=self.fisch_box.cget("bg"))
        c = self.card(self.fisch_inner, "FISCH", "Reel, rod and shake settings.")
        cfg = fisch_settings()
        self.rod_note = None
        self.section(c, "Basic settings", first=True)
        grid = tk.Frame(c, bg=window.App.CARD)
        grid.pack(fill="x", pady=(S(8), S(8)))
        look = dict(font=(window.App.FONT, 10), fg=window.App.TEXT, bg=window.App.LOGBG, relief="flat",
                    highlightthickness=1, highlightbackground=window.App.BORDER)
        self.fisch_vars = {}
        rows = (("rodtype", "Rod type"), ("music", "Do music minigame"), ("detect", "Notes / SHAKE detection"), ("nav", "Shake mode"), ("sword", "Enable sword minigame"),
                ("special_key", "Special move Keybind"), ("shake_ms", "Shake every (ms)"), ("cast", "Cast hold (s)"),
                ("wait", "Give up on a bite after (s)"), ("rod", "Rod slot key (to unstick)"),
                ("setup", "Auto setup at start"))
        self.music_row = []
        self.sword_row = []
        self.detect_title = None
        self.sim_var = tk.BooleanVar(value=cfg["sim"] == "On")
        widgets.switch_row(c, "Simulation (live picture of the reel)", self.sim_var,
                   lambda *_a: self.save_fisch(sim="On" if self.sim_var.get() else "Off"),
                   window.App.CARD, window.App.TEXT)
        place = tk.Frame(c, bg=window.App.CARD)
        place.pack(fill="x", pady=(S(4), 0))
        tk.Label(place, text="Simulation position", font=(window.App.FONT, 9), fg=window.App.TEXT,
                 bg=window.App.CARD).pack(side="left")
        self.sim_pos_var = tk.StringVar(value=cfg["sim_pos"])
        picker.Picker(place, self.sim_pos_var, [("Middle", "bottom centre", None), ("Top", "top centre", None),
                                         ("Left", "left edge", None), ("Right", "right edge", None)]
               ).pack(side="right")
        self.sim_pos_var.trace_add("write", lambda *_a: self.save_fisch(sim_pos=self.sim_pos_var.get()))
        tk.Frame(c, height=1, bg=window.App.BORDER).pack(fill="x", pady=(S(12), 0))
        head = tk.Label(c, font=(window.App.FONT, 11, "bold"), fg=window.App.TEXT, bg=window.App.CARD, anchor="w",
                        cursor="hand2")
        head.pack(fill="x", pady=(S(10), S(6)))
        more = tk.Frame(c, bg=window.App.CARD)             # the advanced rows, packed only while open
        advanced = ("shake_ms", "cast", "wait", "rod", "setup")
        titles = []

        def show(opened):
            self.fisch_advanced = opened            # kept when the window is rebuilt
            head.configure(text="Advanced settings  " + ("\u25b4" if opened else "\u25be"))
            if opened:
                more.pack(fill="x", pady=(0, S(8)), after=head)
            else:
                more.pack_forget()

        head.bind("<Button-1>", lambda _e: show(not self.fisch_advanced))
        for i, (key, label) in enumerate(rows):
            box = more if key in advanced else grid
            title = tk.Label(box, text=label, font=(window.App.FONT, 9), fg=window.App.TEXT, bg=window.App.CARD)
            title.grid(row=i, column=0, sticky="w", pady=S(3), padx=(0, S(12)))
            titles.append(title)
            if key == "detect":
                self.detect_title = title
            value = cfg[key]
            var = self.fisch_vars[key] = tk.StringVar(
                value=value if isinstance(value, str) else f"{value:g}")
            if key == "nav":
                field = picker.Picker(box, var, [("Navigation", "taps Enter for you", None),
                                           ("Off", "you shake yourself", None)])
            elif key == "sword":
                field = picker.Picker(box, var, [("On", "press your key on the sword", None),
                                           ("Off", "only do the reeling", None)])
            elif key == "special_key":
                field = picker.Picker(box, var, [(name, "", None) for name in SPECIAL_KEYS])
            elif key == "music":
                field = picker.Picker(box, var, [("Off", "just catch the fish", None),
                                           ("On", "catch some falling notes", None)])
            elif key == "detect":
                field = picker.Picker(box, var, [("Standard", "colour, reads SHAKE", None),
                                           ("Pictures", "match your pictures", None)])
            elif key == "setup":
                field = picker.Picker(box, var, [("On", "graphics, zoom, look down", None),
                                           ("Off", "leave the camera alone", None)])
            elif key == "rodtype":
                field = picker.Picker(box, var, [("Normal", "most rods", None),
                                           (ARIA, "glowing pastel bar", None),
                                           (HALIBUT, "catches the ! marks", None),
                                           (BLACKFAIRY, "sword bar", None),
                                           ("Dreambreaker", "Untested", None),
                                           ("Requiem", "Untested", None),
                                           ("Darkheart", "Untested", None)], search=True)
            else:
                field = tk.Entry(box, textvariable=var, width=14, insertbackground=window.App.TEXT, **look)
            field.grid(row=i, column=1, sticky="ew", pady=S(3))
            if key == "detect":
                self.detect_field, self.detect_items = field, field.items
            var.trace_add("write", lambda *_a: self.save_fisch())
            if key == "music":
                self.music_row = [title, field]
            if key == "sword":
                self.sword_row = [title, field]
            if key == "special_key":
                self.sword_row += [title, field]
        custom = tk.Frame(more, bg=window.App.CARD)         # its own section under the advanced rows
        custom.grid(row=len(rows), column=0, columnspan=2, sticky="ew")
        self.section(custom, "Custom rods", "Teach the macro a rod it doesn't know.")
        var = self.fisch_vars["custom_rod"] = tk.StringVar(
            value=cfg["custom_rod"] if cfg["custom_rod"] in custom_rods.rod_names() else custom_rods.OFF)
        picker.Picker(custom, var, lambda: [(custom_rods.OFF, "use the rod type", None)] +
                      [(n, "your rod", None) for n in custom_rods.rod_names()]).pack(fill="x")
        self.rod_note = self.hint(custom)
        tools = ActionBar(custom)
        tools.pack(fill="x", pady=(S(8), 0))
        tools.add("rod_new", "New rod", lambda: self.edit_rod(None))
        self.rod_buttons = (tools.add("rod_edit", "Edit rod", self.edit_picked_rod),
                            tools.add("rod_delete", "Delete rod", self.delete_picked_rod))
        var.trace_add("write", lambda *_a: self.save_fisch())
        widest = max(t.winfo_reqwidth() for t in titles) + S(12)
        for box in (grid, more):                    # so the fields line up in both
            box.columnconfigure(0, minsize=widest)
            box.columnconfigure(1, weight=1)
        show(getattr(self, "fisch_advanced", False))
        self.section(c, "Reel region")
        self.fisch_region = tk.Label(c, font=(window.App.FONT, 9), fg=window.App.SUB, bg=window.App.CARD, anchor="w")
        self.fisch_region.pack(fill="x", pady=(0, S(6)))
        bar = ActionBar(c)
        bar.pack(fill="x")
        bar.add("star", "Auto detect", self.auto_region)
        bar.add("edit", "Select region", self.pick_region)
        bar.add("folder", "Reset", lambda: self.save_fisch(region=None))
        self.hint(c, "For Navigation shake, press \\ in Roblox once. The reel region is found "
                     "automatically; Auto detect saves it (start a reel within 20 seconds).")
        self.save_fisch()

    def section(self, parent, title, note=None, first=False):
        """A heading that starts a new group, with a line above it."""
        from ymir.ui.app import window
        if not first:
            tk.Frame(parent, height=1, bg=window.App.BORDER).pack(fill="x", pady=(S(12), 0))
        tk.Label(parent, text=title, font=(window.App.FONT, 11, "bold"), fg=window.App.TEXT, bg=window.App.CARD,
                 anchor="w").pack(fill="x", pady=(S(10), S(0 if note else 4)))
        if note:
            tk.Label(parent, text=note, font=(window.App.FONT, 8), fg=window.App.SUB, bg=window.App.CARD,
                     anchor="w").pack(fill="x", pady=(0, S(6)))

    def show_fisch(self):
        key = self.v_family.get()
        if is_custom(key) and custom_macro_is_fisch(key):
            self.reel_box.pack(fill="x")
            self.fisch_inner.pack(fill="x")
            self.tracker_box.pack(fill="x")
        else:
            self.reel_box.pack_forget()
            self.fisch_inner.pack_forget()
            self.fisch_box.configure(height=1)
            self.tracker_box.pack_forget()
            self.tracker_slot.configure(height=1)

    def save_fisch(self, **change):
        rod, detect = self.fisch_vars.get("rodtype"), self.fisch_vars.get("detect")
        if rod is not None and detect is not None:
            locked = rod.get() == BLACKFAIRY
            self.detect_field.items = [i for i in self.detect_items if not locked or i[0] == "Pictures"]
            if locked and detect.get() != "Pictures":
                detect.set("Pictures")          # this calls save_fisch again
                if not change:
                    return
        cfg = fisch_settings()
        for key, var in self.fisch_vars.items():
            text = var.get().strip()
            if key in ("nav", "rod", "setup", "rodtype", "music", "sword", "special_key", "detect", "custom_rod"):
                cfg[key] = text
                continue
            try:
                cfg[key] = min(600.0, max(0.0, float(text)))
            except ValueError:
                pass                        # half typed: keep the last good number
        cfg.update(change)
        if self.detect_title is not None:
            self.detect_title.configure(text="Reel / Shake detection" if cfg["rodtype"] == BLACKFAIRY
                                        else "Notes / SHAKE detection")
        for widget in self.music_row:       # only Pinion's Aria has this one
            widget.grid() if cfg["rodtype"] == ARIA and cfg["custom_rod"] == "Off" else widget.grid_remove()
        for widget in self.sword_row:       # only Blackfairy has this one
            widget.grid() if cfg["rodtype"] == BLACKFAIRY and cfg["custom_rod"] == "Off" else widget.grid_remove()
        self.fisch_region.configure(
            text="Reel region: {}".format(
                "selected" if cfg["region"] else "automatic"))
        if self.rod_note is not None:
            name = cfg["custom_rod"]
            on = name != custom_rods.OFF
            self.rod_note.configure(text=f"'{name}' is in use, so Rod type above is ignored." if on
                                    else "Off. Pick a rod, or make one with New rod.")
            for button in self.rod_buttons:
                button.set_enabled(on)
        if cfg != settings.get("fisch"):
            settings["fisch"] = cfg
            save_stats()
            self.app.update_outline()

    def edit_rod(self, name):
        from ymir.ui.custom_rods_window import CustomRodWindow

        def saved(new):
            self.fisch_vars["custom_rod"].set(new)
            self.say("Custom rod saved", good=True)

        CustomRodWindow(self, name, saved)

    def edit_picked_rod(self):
        name = self.fisch_vars["custom_rod"].get()
        if name not in custom_rods.rod_names():
            return self.say("Pick a custom rod first.")
        self.edit_rod(name)

    def delete_picked_rod(self):
        name = self.fisch_vars["custom_rod"].get()
        if name not in custom_rods.rod_names():
            return self.say("Pick a custom rod first.")
        if messagebox.askyesno("Delete rod", f"Delete the custom rod '{name}'?", parent=self):
            custom_rods.delete_rod(name)
            self.fisch_vars["custom_rod"].set(custom_rods.OFF)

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
            if events._monitor is None:
                events._monitor = area
            try:
                region = find_any_bar(np.array(sct.grab(area))[:, :, :3],
                                      fisch_settings()["rodtype"], fish, bars, tol,
                                      fisch_settings()["region"])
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
        from ymir.ui.app import window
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
        cv.create_text(width // 2, height // 3, fill="white", font=(window.App.FONT, 18),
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
