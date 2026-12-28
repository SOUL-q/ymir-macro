"""ymir: ui.app.window."""
from tkinter import ttk
import os
import shutil
import tkinter as tk

from ymir.config import BASE_HEIGHT, ICON_FILE, LOGO_FILE, UPDATE_CHECK_ON_START
from ymir.engine import _screen_scale
from ymir.macros.files import (
    CUSTOM_PREFIX, MACRO_EXT, MACRO_HEADER_RE, PACK_EXT, REC_EXT, REC_PREFIX, _pack, custom_dir,
    family_items, family_valid, import_pack, is_custom, pack_dir, read_pack, rec_dir,
    rec_folders, rec_path)
from ymir.macros.parser import parse_macro
from ymir.macros.recordings import read_rec_file
from ymir.macros.runtime import load_macro_program
from ymir.paths import asset_path
from ymir.preferences import loop_summary, settings
from ymir.stats_store import save_stats
from ymir.ui.app.events import EventsMixin
from ymir.ui.app.layout import LayoutMixin
from ymir.ui.app.overlay import OverlayMixin
from ymir.ui.app.recording import RecordingMixin
from ymir.ui.app.windows import WindowsMixin
from ymir.ui.apply_theme import apply_theme
from ymir.ui.controls import IconButtonGroup, ModernDropdown
from ymir.ui.file_drop import enable_file_drop
from ymir.ui.icons import _icon_cache
from ymir.ui.macro_dialogs import AddMacroDialog, ManageMacrosWindow
from ymir.ui.scaling import S
from ymir.updater import start_update_check
from ymir import state as state_mod


class App(OverlayMixin,
        RecordingMixin,
        LayoutMixin,
        EventsMixin,
        WindowsMixin):
    BG = "#0b0e14"

    CARD = "#11151e"

    BORDER = "#1a2030"

    LOGBG = "#0f121a"

    TEXT = "#e6e9f2"

    SUB = "#7a8398"

    ACCENT = "#3b82f6"

    # label, pill background, pill text/dot colour
    PILLS = {
        "idle":     ("Idle",     "#1d2230", "#9aa3b8"),
        "waiting":  ("Waiting",  "#2e2410", "#fbbf24"),
        "running":  ("Running",  "#0f2a22", "#34d399"),
        "retrying": ("Retrying", "#14243f", "#60a5fa"),
        "paused":   ("Paused",   "#251d3f", "#a78bfa"),
    }

    def idle_hint(self):
        fam = settings["family"]
        if not fam or not family_valid(fam):
            return "No macro yet. Press + above to build one from blocks, a script or a recording."
        try:
            title, _mode, _prog = load_macro_program(fam)
            how = loop_summary()
        except Exception:  # noqa: BLE001 - a hint must never break the window
            return "This macro has errors - press Edit above to fix it."
        return f"{title} {how}. Press Run Macro or {state_mod.START_KEY.upper()}."

    def __init__(self, root):
        from ymir.ui import animation
        from ymir.ui import picker
        from ymir.ui import titlebar
        self.root = root
        self.run_t0 = None
        self.run_start = None
        self.run_last = None
        self.reset_armed = False
        self.reset_job = None
        self.settings_win = None
        self.pill_key = "idle"
        self.step_idx = -1
        self.geo_job = None
        self.mini = None    # small stats bar shown instead of the window while the macro runs

        animation.prepare_window(root)    # hidden + transparent while building, so the window never flickers on open
        apply_theme(settings["theme"])
        root.title("ymir")
        try:
            root.iconbitmap(asset_path(ICON_FILE))
        except (tk.TclError, OSError):
            pass  # no icon file: keep the default window icon
        root.configure(bg=self.BG)
        root.geometry(f"{S(430)}x{S(720)}+20+20")  # top-left
        root.minsize(S(400), S(600))
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        try:
            ttk.Style(root).theme_use("clam")
        except tk.TclError:
            pass

        picker.pick_shown_macro()
        self.build_ui()
        self.set_pill("idle")
        self.set_step(-1)
        # size the window to what the content really needs (fonts get bigger with
        # Windows display scaling), so nothing is cut off when it opens
        root.update_idletasks()
        w = max(S(430), root.winfo_reqwidth())
        h = max(S(720), root.winfo_reqheight())
        min_h = max(S(520), h - S(160))
        w, h, x, y = self.restore_geometry(w, h, min_h)   # last size / spot (default: top-left)
        root.geometry(f"{w}x{h}+{x}+{y}")
        root.minsize(S(400), min_h)
        titlebar.style_title_bar(root, self.BG)
        animation.reveal_window(root)
        enable_file_drop(root, self.add_macro_files)      # drop a .ymir / .rec anywhere on the window
        root.bind("<Configure>", self.on_configure)       # remember moves / resizes
        root.bind("<FocusIn>", self.keep_settings_on_top, add="+")   # settings stays above this window
        root.bind("<ButtonPress>", self.keep_settings_on_top, add="+")
        self.pump()
        if UPDATE_CHECK_ON_START:
            root.after(1500, start_update_check)

    # ----- (re)building the window, themes -----
    def apply_styles(self):
        style = ttk.Style(self.root)
        style.configure("Vertical.TScrollbar", troughcolor=self.LOGBG,
                        background=self.SCROLL, bordercolor=self.LOGBG,
                        arrowcolor=self.SUB, lightcolor=self.SCROLL,
                        darkcolor=self.SCROLL, gripcount=0)
        style.map("Vertical.TScrollbar", background=[("active", self.SCROLL_HOVER)])
        try:    # slim, arrow-less scrollbar: just a thumb on the track
            style.layout("Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {
                "sticky": "ns", "children": [("Vertical.Scrollbar.thumb",
                                               {"expand": "1", "sticky": "nswe"})]})])
            style.configure("Vertical.TScrollbar", arrowsize=9, borderwidth=0, relief="flat")
        except tk.TclError:
            pass

    def build_ui(self):
        self.apply_styles()
        self.build_header()
        self.build_macro_bar()
        self.build_now()
        self.build_stats()      # (the loot section sits inside the stats card)
        self.build_footer()    # bottom-packed first, so these two never get cut off
        self.build_controls()
        self.build_log_pane()   # the activity log

    def set_theme(self, name):
        apply_theme(name)
        self.rebuild_ui()
        save_stats()           # the theme lives in the settings part of the json

    def finish_theme(self):
        """The theme was already applied (the settings window followed first): rebuild this window."""
        self.rebuild_ui()
        save_stats()

    def rebuild_ui(self):
        """Rebuild every widget in the new theme and put back what was on screen."""
        from ymir.ui import animation
        from ymir.ui import titlebar
        r = self.root
        self.disarm_reset()
        geo = r.geometry()      # size + position now: the theme change must not move / resize the window
        try:
            r.attributes("-alpha", 0.0)     # rebuilt unseen, then shown at once (no half-drawn flicker)
        except tk.TclError:
            pass
        self.clear_outline()        # it is redrawn in the new colours on the next tick
        self.outline_state = None
        keep = {
            "title": self.now_title.cget("text"),
            "detail": self.now_detail.cget("text"),
            "stats": {k: w.cget("text") for k, w in self.stat_labels.items()},
            "topmost": bool(self.topmost.get()),
            "log": self.log_text.dump("1.0", "end-1c", text=True, tag=True),
        }
        for child in r.winfo_children():
            if child is not self.settings_win:      # the settings window is rebuilt by itself
                child.destroy()
        had_mini, self.mini = self.mini is not None, None   # (destroyed above with the rest)
        r.configure(bg=self.BG)
        self.build_ui()
        if had_mini:
            self.show_mini()
        self.now_title.configure(text=keep["title"])
        self.now_detail.configure(text=keep["detail"])
        for k, text in keep["stats"].items():
            self.stat_labels[k].configure(text=text)
        self.topmost.set(keep["topmost"])
        self.set_pill(self.pill_key)
        self.set_step(self.step_idx)
        t = self.log_text
        t.configure(state="normal")
        active = set()
        runs = []                   # neighbouring pieces with the same tags go in as one insert
        for kind, value, _index in keep["log"]:
            if kind == "tagon":
                active.add(value)
            elif kind == "tagoff":
                active.discard(value)
            elif kind == "text":
                tags = tuple(sorted(tag for tag in active if tag in ("ts", "err", "good", "info", "warn", "loot", "step")))
                if runs and runs[-1][1] == tags:
                    runs[-1][0] += value
                else:
                    runs.append([value, tags])
        for value, tags in runs:
            t.insert("end", value, tags)
        t.configure(state="disabled")
        self.crt.refresh()
        r.update_idletasks()
        r.geometry(geo)         # same size and place as before (the log takes up any difference)
        titlebar.style_title_bar(r, self.BG)     # (this also lets Tk paint everything once, still unseen)
        try:
            r.attributes("-alpha", animation.SHOWN)
        except tk.TclError:
            pass
        self.keep_settings_on_top()      # (debounced: one single lift, no flicker)

    # ----- layout helpers -----
    def card(self, title=None, expand=False, pad=(18, 14)):
        from ymir.ui import effects
        from ymir.ui import widgets
        outer = tk.Frame(self.root, bg=self.CARD, highlightbackground=self.BORDER,
                         highlightthickness=self.CARD_BW)
        outer.pack(fill="both" if expand else "x", expand=expand, padx=S(16), pady=S(6))
        if effects.fx():
            widgets.GoldStrip(outer).pack(fill="x")
        inner = tk.Frame(outer, bg=self.CARD)
        inner.pack(fill="both", expand=True, padx=pad[0], pady=pad[1])
        if title:
            tk.Label(inner, text=title, font=(App.FONT, 8, "bold"), fg=self.SUB,
                     bg=self.CARD, anchor="w").pack(fill="x", pady=(0, S(10)))
        return inner

    def build_header(self):
        from ymir.ui import widgets
        head = tk.Frame(self.root, bg=self.BG)
        head.pack(fill="x", padx=S(18), pady=(S(16), S(8)))
        self.logo_img = None  # keep a reference, or tkinter drops the image
        try:
            logo_path = asset_path(LOGO_FILE)
            stamp = (logo_path, os.path.getmtime(logo_path))
            if _icon_cache.get("logo_stamp") != stamp or "logo" not in _icon_cache:
                _icon_cache["logo"] = tk.PhotoImage(file=logo_path)     # decoded once, not on every rebuild
                _icon_cache["logo_stamp"] = stamp
            self.logo_img = _icon_cache["logo"]
        except (tk.TclError, OSError):
            pass
        if self.logo_img:
            tk.Label(head, image=self.logo_img, bg=self.BG, bd=0).pack(side="left")
        else:
            tk.Label(head, text="ymir", font=(App.FONT, 16, "bold"),
                     fg=self.TEXT, bg=self.BG).pack(side="left")
        self.pill = widgets.Pill(head, self.BG)
        self.pill.pack(side="right")

    def build_macro_bar(self):
        """The macro picker: the one thing you do most. Dropdown + New + Edit."""
        row = tk.Frame(self.root, bg=self.BG)
        row.pack(fill="x", padx=S(16), pady=(S(2), S(6)))
        self.macro_dd = ModernDropdown(row, family_items(), settings["family"],
                                       self.on_macro_pick, provider=family_items)
        self.macro_group = IconButtonGroup(row)
        self.macro_group.pack(side="right", fill="y", padx=(S(8), 0))
        self.macro_dd.pack(side="left", fill="x", expand=True)     # packed last: it is what shrinks
        self.macro_group.add("plus", self.open_add_macro)
        self.macro_group.add("list", self.open_manage_macros)
        self.macro_edit_btn = self.macro_group.add("edit", self.edit_macro)
        self.update_macro_edit()
        self.root.after(500, self.update_outline)

    def update_macro_edit(self):
        """The pencil edits the picked macro: greyed out for recordings / when nothing is picked."""
        try:
            self.macro_edit_btn.set_enabled(is_custom(settings["family"]))
        except (tk.TclError, AttributeError):
            pass

    def open_add_macro(self, parent=None, on_create=None):
        """The + button: make a new macro, or add a .ymir / .rec file (picked or dropped)."""
        win = getattr(self, "add_win", None)
        try:
            if win is not None and win.winfo_exists():
                win.deiconify()
                win.lift()
                win.focus_force()
                return
        except tk.TclError:
            pass
        self.add_win = AddMacroDialog(parent or self.root, self, on_create or (lambda: self._open_editor(None)))

    def open_manage_macros(self, parent=None):
        """The list button: every macro in a list - rename, edit or delete each one."""
        win = getattr(self, "manage_win", None)
        try:
            if win is not None and win.winfo_exists():
                win.deiconify()
                win.lift()
                win.focus_force()
                return
        except tk.TclError:
            pass
        self.manage_win = ManageMacrosWindow(parent or self.root, self)

    def macros_changed(self, new_family=None):
        """A macro was renamed / deleted in the list: refresh the dropdowns and the picked macro."""
        from ymir.ui import picker
        if new_family is not None:
            settings["family"] = new_family
        picker.pick_shown_macro()
        save_stats()
        self.refresh_macro_bar()
        sw = self.settings_win
        if sw is not None:
            try:
                sw.v_family.set(settings["family"])
                sw.family_dd.set_items(family_items(), settings["family"])
                sw.update_edit_btn()
            except (tk.TclError, AttributeError):
                pass

    def on_macro_pick(self, key):
        if key == settings["family"]:
            return
        settings["family"] = key if family_valid(key) else ""
        save_stats()
        self.refresh_macro_bar()
        if self.settings_win is not None:
            try:
                self.settings_win.v_family.set(settings["family"])
                self.settings_win.family_dd.set_items(family_items(), settings["family"])
                self.settings_win.update_edit_btn()
            except (tk.TclError, AttributeError):
                pass

    def _open_editor(self, key):
        self.open_settings()
        sw = self.settings_win
        if sw is not None:
            sw.show_tab("family")
            sw.open_macro_editor(key)

    def new_macro(self):
        self._open_editor(None)

    def add_rec_file(self, path):
        """Make sure `path` is in a folder the dropdown reads, then pick it."""
        path = os.path.abspath(path)
        folders = [os.path.abspath(f) for f in rec_folders()]
        name = os.path.basename(path)
        if os.path.dirname(path) not in folders:
            base, ext = os.path.splitext(name)
            target, n = os.path.join(rec_dir(), name), 2
            while os.path.exists(target):
                target = os.path.join(rec_dir(), f"{base} ({n}){ext}")
                n += 1
            try:
                shutil.copyfile(path, target)
            except OSError as e:
                self.add_log(f"Error: could not copy the recording: {e}")
                return False
            name = os.path.basename(target)
        try:
            read_rec_file(rec_path(REC_PREFIX + name))
        except RuntimeError as e:
            self.add_log(f"Error: {e}")
            return False
        self.on_macro_pick(REC_PREFIX + name)
        self.refresh_macro_bar()
        self.add_log(f"Picked {name}", "good")
        return True

    def add_ymir_file(self, path):
        """Make sure a .ymir macro is in Documents/ymir/Custom-Macros (copied there when it comes
        from somewhere else, never overwriting a macro of the same name), then pick it."""
        path = os.path.abspath(path)
        name = os.path.basename(path)
        try:
            with open(path, "rb") as f:
                raw = f.read(2 * 1024 * 1024 + 1)
            if len(raw) > 2 * 1024 * 1024:
                raise OSError("the file is too big for a macro")
            text = raw.decode("utf-8-sig", errors="replace")
            if "\x00" in text:
                raise OSError("this is not a text macro")
        except OSError as e:
            self.add_log(f"Error: could not read {name}: {e}")
            return False
        if os.path.dirname(path) != os.path.abspath(custom_dir()):
            base, ext = os.path.splitext(name)
            target, n = os.path.join(custom_dir(), name), 2
            while os.path.exists(target):
                target = os.path.join(custom_dir(), f"{base} ({n}){ext}")
                n += 1
            try:
                shutil.copyfile(path, target)
            except OSError as e:
                self.add_log(f"Error: could not copy the macro: {e}")
                return False
            name = os.path.basename(target)
        try:
            before, _pack["ui"] = _pack["ui"], pack_dir(CUSTOM_PREFIX + name)
            try:
                errors = parse_macro(text)[2]
            finally:
                _pack["ui"] = before
        except Exception:  # noqa: BLE001
            errors = []
        self.on_macro_pick(CUSTOM_PREFIX + name)
        self.refresh_macro_bar()
        if errors:
            self.add_log(f"Added {name}, but line {errors[0][0]} has a problem: {errors[0][1]}", "warn")
        else:
            self.add_log(f"Added {name}", "good")
        return True

    def ask_pack(self, path):
        """Ask about a .ymirpack inside the Add a macro window (opened if needed)."""
        self.open_add_macro()
        self.add_win.ask_pack(path)

    def pack_summary(self, path):
        """What a .ymirpack contains -> (name, details, warning). Raises if it is not a pack."""
        text, manifest, names = read_pack(path)
        meta = {m.group(1).lower(): m.group(2).strip()
                for m in (MACRO_HEADER_RE.match(x.strip()) for x in text.splitlines()) if m}
        recs = sum(n.startswith("rec/") for n in names)
        details = (f"Author: {meta.get('author') or 'unknown'}\n"
                   f"Pictures: {sum(n.startswith('images/') for n in names)}    Recordings: {recs}    "
                   f"Guide: {'yes' if 'guide.md' in names else 'no'}")
        warning = ("A macro can press keys and click anywhere on your PC. Only add it if you trust "
                   "the person who sent it.")
        height = manifest.get("screen_height")
        mine = round(_screen_scale() * BASE_HEIGHT)
        if recs and height and height != mine:
            warning += (f"\n\nIts recordings were shared from a {height}p screen and yours is "
                        f"{mine}p, so their clicks may miss.")
        return meta.get("name") or os.path.basename(path), details, warning

    def add_pack_file(self, path):
        """Unpack a .ymirpack the person has agreed to."""
        try:
            name = import_pack(path)
        except Exception as e:  # noqa: BLE001
            self.add_log(f"Error: could not add {os.path.basename(path)}: {e}")
            return False
        self.on_macro_pick(CUSTOM_PREFIX + name)
        self.refresh_macro_bar()
        save_stats()
        self.add_log(f"Added {name}", "good")
        return True

    def add_macro_files(self, paths):
        """Drag and drop / Browse: a .ymir goes to Custom-Macros, a .rec to Recordings. The last
        one added is picked. Returns (how many were added, how many were not usable)."""
        added = bad = 0
        for p in paths:
            ext = os.path.splitext(str(p))[1].lower()
            if ext == MACRO_EXT:
                ok = self.add_ymir_file(p)
            elif ext == REC_EXT:
                ok = self.add_rec_file(p)
            elif ext == PACK_EXT:
                self.ask_pack(str(p))       # counted once the person answers
                continue
            else:
                self.add_log(f"Skipped {os.path.basename(str(p))}: only {MACRO_EXT}, {REC_EXT} and {PACK_EXT} files can be added")
                ok = False
            added += bool(ok)
            bad += not ok
        return added, bad

    def edit_macro(self):
        self._open_editor(settings["family"])

    GLASS, EDGE, INK, MUTED = "#10121a", "#2b3040", "#eef0f6", "#8b90a3"

    CYAN, GREEN, AMBER, PINK = "#5eead4", "#4ade80", "#fb923c", "#ff5fb8"

    LILAC = "#c4a1ff"

    PURPLE = "#a855f7"

    CLEAR = "#010203"               # see-through on Windows (rounded corners)

    # ----- mini stats bar (instead of the window while the macro runs) -----
    MINI_ITEMS = (("runs", "Runs"), ("errors", "Errors"), ("run_last", "Last run"),
                  ("run_time", "Total time"))
