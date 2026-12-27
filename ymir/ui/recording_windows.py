"""ymir: ui.recording_windows."""
from tkinter import filedialog, messagebox
import os
import tkinter as tk

from ymir.config import ICON_FILE, IS_WIN
from ymir.engine import fmt_time
from ymir.macros.files import (
    REC_COUNTDOWN_SECONDS, REC_EXT, REC_PREFIX, custom_badge, list_rec_macros, rec_dir,
    rec_filename, rec_path, safe_rec_name)
from ymir.macros.recordings import copy_rec_to_library, read_rec_file, rec_to_lines
from ymir.paths import asset_path
from ymir.preferences import settings
from ymir.ui.controls import ModernDropdown
from ymir.ui.editor.block_icons import block_icon
from ymir.ui.icons import glyph_icon, tag_image
from ymir.ui.scaling import S, icon_scale


class RecImportWindow(tk.Toplevel):
    """Add block > Import .rec: pick a recording, then one of two ways to use it:
    a REC block (one block that plays it exactly as recorded) or individual blocks (the recording
    converted into press / hold / click / move / wait blocks that can be edited)."""
    W, H = 580, 470

    def __init__(self, editor):
        from ymir.ui import animation
        from ymir.ui.app import window
        from ymir.ui import titlebar
        super().__init__(editor)
        animation.prepare_window(self)
        self.editor, self.key, self.ok, self._done = editor, "", False, False
        self.title("ymir - use a .rec recording")
        try:
            self.iconbitmap(asset_path(ICON_FILE))
        except (tk.TclError, OSError):
            pass
        self.configure(bg=window.App.BG)
        self.transient(editor)
        self.attributes("-topmost", True)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda _e: self.close())
        self.bind("1", lambda _e: self.pick("block"))
        self.bind("2", lambda _e: self.pick("blocks"))
        scale = icon_scale(self)

        head = tk.Frame(self, bg=window.App.BG)
        head.pack(side="top", fill="x", padx=S(24), pady=(S(22), 0))
        photo = tag_image("rec", round(34 * scale))
        if photo is not None:
            lbl = tk.Label(head, image=photo, bg=window.App.BG, bd=0)
            lbl.photo = photo
            lbl.pack(side="left", padx=(0, S(14)))
        titles = tk.Frame(head, bg=window.App.BG)
        titles.pack(side="left", fill="x", expand=True)
        tk.Label(titles, text="Use a .rec recording", font=(window.App.FONT, 14, "bold"), fg=window.App.TEXT,
                 bg=window.App.BG, anchor="w").pack(fill="x")
        tk.Label(titles, text="Pick the recording, then choose how to add it to your macro.",
                 font=(window.App.FONT, 9), fg=window.App.SUB, bg=window.App.BG, anchor="w").pack(fill="x")

        foot = tk.Frame(self, bg=window.App.BG)
        foot.pack(side="bottom", fill="x", padx=S(24), pady=(0, S(16)))
        tk.Frame(self, bg=window.App.BORDER, height=S(1)).pack(side="bottom", fill="x", padx=S(24), pady=(0, S(12)))
        tk.Label(foot, text="Esc to cancel", font=(window.App.FONT, 8), fg=window.App.SUB, bg=window.App.BG).pack(side="right")

        body = tk.Frame(self, bg=window.App.BG)
        body.pack(side="top", fill="both", expand=True, padx=S(24), pady=(S(18), 0))
        tk.Label(body, text="RECORDING", font=(window.App.FONT, 8, "bold"), fg=window.App.SUB, bg=window.App.BG,
                 anchor="w").pack(fill="x")
        row = tk.Frame(body, bg=window.App.BG)
        row.pack(fill="x", pady=(S(6), 0))
        browse = tk.Label(row, text="Browse...", font=(window.App.FONT, 10, "bold"), fg=window.App.TEXT, bg=window.App.FIELD,
                          padx=S(14), cursor="hand2", highlightthickness=1,
                          highlightbackground=window.App.FIELD_EDGE)
        browse.pack(side="right", fill="y", padx=(S(8), 0))
        browse.bind("<Enter>", lambda _e: browse.configure(bg=window.App.FIELD_HOVER))
        browse.bind("<Leave>", lambda _e: browse.configure(bg=window.App.FIELD))
        browse.bind("<Button-1>", lambda _e: self.browse())
        self.slot = tk.Frame(row, bg=window.App.BG)
        self.slot.pack(side="left", fill="x", expand=True)
        self.dd = None
        self.info = tk.Label(body, text="", font=(window.App.FONT, 9), fg=window.App.SUB, bg=window.App.BG, anchor="w")
        self.info.pack(fill="x", pady=(S(8), 0))

        cards = tk.Frame(body, bg=window.App.BG)
        cards.pack(fill="both", expand=True, pady=(S(14), S(14)))
        cards.columnconfigure(0, weight=1, uniform="cards")
        cards.columnconfigure(1, weight=1, uniform="cards")
        cards.rowconfigure(0, weight=1)
        self.cards = [
            self._card(cards, 0, "block", "REC block", "1",
                       "One block that plays the recording exactly as it was recorded, with every "
                       "mouse move and its exact timing. It stays linked to the .rec file."),
            self._card(cards, 1, "blocks", "Individual blocks", "2",
                       "Turns the recording into separate press, hold, click, move and wait blocks "
                       "that you can edit one by one. Mouse movement between clicks is simplified."),
        ]
        self.load_recordings(None)

        x = max(0, editor.winfo_x() + (editor.winfo_width() - S(self.W)) // 2)
        y = max(0, editor.winfo_y() + (editor.winfo_height() - S(self.H)) // 2)
        animation.size_window(self, self.W, self.H, x, y)
        animation.remember_window(self, "rec_import")
        titlebar.style_title_bar(self, window.App.BG)
        animation.reveal_window(self)
        self.lift()
        self.focus_force()

    # ----- the recording picker -----
    @staticmethod
    def items():
        return [(k, n, custom_badge(n), ("rec",)) for k, n, _f in list_rec_macros()]

    def load_recordings(self, pick):
        from ymir.ui.app import window
        items = self.items()
        for w in self.slot.winfo_children():
            w.destroy()
        self.dd = None
        if not items:
            self.key = ""
            tk.Label(self.slot, text="No recordings yet - press Browse to add a .rec file.",
                     font=(window.App.FONT, 10), fg=window.App.SUB, bg=window.App.BG, anchor="w").pack(fill="x", pady=S(8))
        else:
            keys = [it[0] for it in items]
            self.key = pick if pick in keys else (self.key if self.key in keys else keys[0])
            self.dd = ModernDropdown(self.slot, items, self.key, self.on_pick_recording,
                                     provider=self.items)
            self.dd.pack(fill="x")
        self.refresh()

    def on_pick_recording(self, key):
        self.key = key
        self.refresh()

    def browse(self):
        path = filedialog.askopenfilename(
            parent=self, title="Open a .rec recording", initialdir=rec_dir(),
            filetypes=[("TinyTask recording", "*.rec"), ("All files", "*.*")])
        if not path:
            return
        try:
            fname = copy_rec_to_library(path)
        except RuntimeError as e:
            messagebox.showerror("ymir", str(e), parent=self)
            return
        self.load_recordings(REC_PREFIX + fname)

    def name(self):
        return os.path.splitext(rec_filename(self.key))[0] if self.key else ""

    def refresh(self):
        from ymir.ui.app import window
        self.ok = False
        text = "Add a recording to continue."
        if self.key:
            try:
                ev = read_rec_file(rec_path(self.key))
                blocks = rec_to_lines(ev, self.name())[1]["blocks"]
                text = f"{len(ev):,} events, {fmt_time(ev[-1][0] / 1000)} long. Converted: about {blocks} blocks."
                self.ok = True
            except RuntimeError as e:
                text = str(e)
        self.info.configure(text=text, fg=window.App.SUB if self.ok else "#fbbf24")
        for box, widgets in self.cards:
            fill = window.App.FIELD
            for w in widgets:
                w.configure(bg=fill)
            box.configure(cursor="hand2" if self.ok else "arrow")

    # ----- the two ways -----
    def _card(self, parent, col, mode, title, key, text):
        from ymir.ui.app import window
        bg = window.App.FIELD
        box = tk.Frame(parent, bg=bg, highlightthickness=1, highlightbackground=window.App.FIELD_EDGE,
                       cursor="hand2")
        box.grid(row=0, column=col, sticky="nsew", padx=(0, 6) if col == 0 else (6, 0))
        inner = tk.Frame(box, bg=bg)
        inner.pack(fill="both", expand=True, padx=S(14), pady=S(14))
        top = tk.Frame(inner, bg=bg)
        top.pack(fill="x")
        if mode == "block":
            scale = icon_scale(self)
            photo = tag_image("rec", round(30 * scale))
            if photo is not None:
                badge = tk.Label(top, image=photo, bg=bg, bd=0)
                badge.photo = photo
            else:
                badge = tk.Label(top, text="REC", font=(window.App.FONT, 11, "bold"), fg="#ffffff",
                                 bg="#ef4444", padx=S(10), pady=S(3))
        else:
            badge = block_icon(top, "stack", 28, window.App.ACCENT_TEXT, bg)
        badge.pack(side="left")
        key_lbl = tk.Label(top, text=key, font=(window.App.FONT, 9, "bold"), fg=window.App.SUB, bg=bg)
        key_lbl.pack(side="right")
        title_lbl = tk.Label(inner, text=title, font=(window.App.FONT, 12, "bold"), fg=window.App.TEXT, bg=bg, anchor="w")
        title_lbl.pack(fill="x", pady=(S(12), S(4)))
        text_lbl = tk.Label(inner, text=text, font=(window.App.FONT, 9), fg=window.App.SUB, bg=bg, anchor="nw",
                            justify="left", wraplength=S(210))
        text_lbl.pack(fill="x")
        widgets = [box, inner, top, badge, key_lbl, title_lbl, text_lbl]

        def paint(on):
            fill = window.App.FIELD_HOVER if (on and self.ok) else window.App.FIELD
            for w in widgets:
                w.configure(bg=fill)
            box.configure(highlightbackground=window.App.ACCENT_LINE if (on and self.ok) else window.App.FIELD_EDGE)

        def leave(_e=None):
            def check():
                try:
                    over = self.winfo_containing(*self.winfo_pointerxy())
                except (tk.TclError, KeyError):
                    over = None
                if over not in widgets:
                    paint(False)
            self.after(12, check)
        for w in widgets:
            w.bind("<Enter>", lambda _e: paint(True), add="+")
            w.bind("<Leave>", leave, add="+")
            w.bind("<Button-1>", lambda _e, m=mode: self.pick(m), add="+")
        return box, widgets

    def pick(self, mode):
        if self._done or not self.ok:
            return
        self._done = True
        name, editor = self.name(), self.editor
        self.destroy()
        editor.after(60, lambda: editor.add_rec_import(name, mode))

    def close(self):
        self._done = True
        self.destroy()


class SaveRecordingWindow(tk.Toplevel):
    """Shown when a .rec recording is stopped: name it and save it. Enter / Save keeps what is
    typed; Esc, the close button or "Use default name" keeps the dated name, so a recording is
    never lost. The result is in .result (None = default name)."""
    W, H = 500, 330

    def __init__(self, app, default, folder, events):
        from ymir.ui import animation
        from ymir.ui.app import window
        from ymir.ui import titlebar
        super().__init__(app.root)
        animation.prepare_window(self)
        self.app, self.default, self.folder, self.result = app, default, folder, None
        self.title("ymir - save recording")
        try:
            self.iconbitmap(asset_path(ICON_FILE))
        except (tk.TclError, OSError):
            pass
        self.configure(bg=window.App.BG)
        self.transient(app.root)
        self.attributes("-topmost", True)
        self.protocol("WM_DELETE_WINDOW", self.use_default)
        self.bind("<Escape>", lambda _e: self.use_default())
        scale = icon_scale(self)

        # header: tag picture + title
        head = tk.Frame(self, bg=window.App.BG)
        head.pack(side="top", fill="x", padx=S(24), pady=(S(22), 0))
        photo = tag_image("rec", round(34 * scale))
        if photo is not None:
            lbl = tk.Label(head, image=photo, bg=window.App.BG, bd=0)
            lbl.photo = photo
            lbl.pack(side="left", padx=(0, S(14)))
        titles = tk.Frame(head, bg=window.App.BG)
        titles.pack(side="left", fill="x", expand=True)
        tk.Label(titles, text="Save your recording", font=(window.App.FONT, 14, "bold"), fg=window.App.TEXT,
                 bg=window.App.BG, anchor="w").pack(fill="x")
        plural = "event" if events == 1 else "events"
        tk.Label(titles, text=f"{events:,} {plural} recorded", font=(window.App.FONT, 9), fg=window.App.SUB,
                 bg=window.App.BG, anchor="w").pack(fill="x")

        # footer first so it always keeps its place
        foot = tk.Frame(self, bg=window.App.BG)
        foot.pack(side="bottom", fill="x", padx=S(24), pady=(0, S(20)))
        tk.Frame(self, bg=window.App.BORDER, height=S(1)).pack(side="bottom", fill="x", padx=S(24), pady=(0, S(16)))

        body = tk.Frame(self, bg=window.App.BG)
        body.pack(side="top", fill="both", expand=True, padx=S(24), pady=(S(20), 0))
        tk.Label(body, text="NAME", font=(window.App.FONT, 8, "bold"), fg=window.App.SUB, bg=window.App.BG,
                 anchor="w").pack(fill="x")

        # name field: one bordered box holding the entry and the fixed ".rec" ending
        self.box = tk.Frame(body, bg=window.App.FIELD, highlightthickness=1, highlightbackground=window.App.FIELD_EDGE,
                            highlightcolor=window.App.ACCENT_LINE)
        self.box.pack(fill="x", pady=(S(6), 0))
        self.v_name = tk.StringVar(value=default)
        self.entry = tk.Entry(self.box, textvariable=self.v_name, font=(window.App.FONT, 12), fg=window.App.TEXT,
                              bg=window.App.FIELD, insertbackground=window.App.TEXT, relief="flat", bd=0,
                              highlightthickness=0, selectbackground=window.App.ACCENT,
                              selectforeground="#ffffff")
        self.entry.pack(side="left", fill="x", expand=True, padx=(S(12), S(4)), pady=S(10))
        tk.Label(self.box, text=REC_EXT, font=(window.App.FONT, 12), fg=window.App.SUB, bg=window.App.FIELD).pack(
            side="right", padx=(0, S(12)))
        self.entry.bind("<FocusIn>", lambda _e: self.box.configure(highlightbackground=window.App.ACCENT_LINE))
        self.entry.bind("<FocusOut>", lambda _e: self.box.configure(highlightbackground=window.App.FIELD_EDGE))
        self.entry.bind("<Return>", lambda _e: self.save())

        # where it goes + a live notice when the name is taken
        where = tk.Frame(body, bg=window.App.BG)
        where.pack(fill="x", pady=(S(14), 0))
        fold = glyph_icon("folder", window.App.SUB, round(16 * scale))
        if fold is not None:
            fl = tk.Label(where, image=fold, bg=window.App.BG, bd=0)
            fl.photo = fold
            fl.pack(side="left", padx=(0, S(8)))
        self.where_lbl = tk.Label(where, text=self._short(folder), font=(window.App.FONT, 9), fg=window.App.SUB,
                                  bg=window.App.BG, anchor="w", justify="left")
        self.where_lbl.pack(side="left", fill="x", expand=True)
        self.note = tk.Label(body, text="", font=(window.App.FONT, 9), fg="#fbbf24", bg=window.App.BG, anchor="w")
        self.note.pack(fill="x", pady=(S(8), 0))
        self.v_name.trace_add("write", lambda *_a: self.refresh())

        # buttons
        self._button(foot, "Save", True, self.save).pack(side="right")
        self._button(foot, "Use default name", False, self.use_default).pack(side="right", padx=(0, S(10)))
        tk.Label(foot, text="Enter to save", font=(window.App.FONT, 8), fg=window.App.SUB, bg=window.App.BG).pack(side="left")

        x = max(0, app.root.winfo_x() + (app.root.winfo_width() - S(self.W)) // 2)
        y = max(0, app.root.winfo_y() + (app.root.winfo_height() - S(self.H)) // 2)
        animation.size_window(self, self.W, self.H, x, y)
        animation.remember_window(self, "save_recording")
        titlebar.style_title_bar(self, window.App.BG)
        self.refresh()
        animation.reveal_window(self)
        self.lift()
        self.focus_force()
        self.entry.focus_set()
        self.entry.selection_range(0, "end")
        self.entry.icursor("end")
        try:
            self.grab_set()
        except tk.TclError:
            pass

    @staticmethod
    def _short(path, limit=52):
        return path if len(path) <= limit else "..." + path[-(limit - 3):]

    def _button(self, parent, text, primary, command):
        from ymir.ui import animation
        from ymir.ui.app import window
        fill, hover = (window.App.ACCENT, animation.mix_color(window.App.ACCENT, "#ffffff", 0.18)) if primary else \
            (window.App.FIELD, window.App.FIELD_HOVER)
        b = tk.Label(parent, text=text, font=(window.App.FONT, 10, "bold"), fg="#ffffff" if primary else window.App.TEXT,
                     bg=fill, padx=S(18), pady=S(8), cursor="hand2", highlightthickness=1,
                     highlightbackground=fill if primary else window.App.FIELD_EDGE)
        b.bind("<Enter>", lambda _e: b.configure(bg=hover))
        b.bind("<Leave>", lambda _e: b.configure(bg=fill))
        b.bind("<Button-1>", lambda _e: command())
        return b

    def final_name(self):
        return safe_rec_name(self.v_name.get())

    def refresh(self):
        from ymir.ui.app import window
        name = self.final_name()
        if not name:
            self.note.configure(text="Type a name - or use the default one.", fg="#fbbf24")
        elif os.path.exists(os.path.join(self.folder, name + REC_EXT)):
            self.note.configure(text="That name is taken - it will be saved as a numbered copy.", fg="#fbbf24")
        else:
            self.note.configure(text=f"Will be saved as {name}{REC_EXT}", fg=window.App.SUB)

    def save(self):
        if not self.final_name():
            self.entry.focus_set()
            return
        self.result = self.v_name.get()
        self.finish()

    def use_default(self):
        self.result = None
        self.finish()

    def finish(self):
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()


class RecordChoiceWindow(tk.Toplevel):
    """Record button / F7 (or F8 with no macro picked): pick what to record. .ymir = simple steps you edit
    later with all the blocks; .rec = a TinyTask-style recording of every move, click and key. The
    footer holds the Countdown switch (5 s on-screen countdown before recording starts)."""
    W, H = 540, 380

    def __init__(self, app, on_pick):
        from ymir.ui import animation
        from ymir.ui.app import window
        from ymir.ui import titlebar
        from ymir.ui import widgets as widgets_mod
        super().__init__(app.root)
        animation.prepare_window(self)
        self.app, self.on_pick, self._done = app, on_pick, False
        self.title("ymir - record")
        try:
            self.iconbitmap(asset_path(ICON_FILE))
        except (tk.TclError, OSError):
            pass
        self.configure(bg=window.App.BG)
        self.transient(app.root)
        self.attributes("-topmost", True)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda _e: self.close())
        self.bind("1", lambda _e: self.pick("ymir"))
        if IS_WIN:
            self.bind("2", lambda _e: self.pick("rec"))

        tk.Label(self, text="What do you want to record?", font=(window.App.FONT, 14, "bold"), fg=window.App.TEXT,
                 bg=window.App.BG, anchor="w").pack(side="top", fill="x", padx=S(22), pady=(S(20), S(2)))
        tk.Label(self, text="Pick a format. A .rec recording asks for a name when you stop it.",
                 font=(window.App.FONT, 9), fg=window.App.SUB, bg=window.App.BG, anchor="w").pack(side="top", fill="x", padx=S(22))

        foot = tk.Frame(self, bg=window.App.BG)                # packed first so it always keeps its place
        foot.pack(side="bottom", fill="x", padx=S(22), pady=(0, S(16)))
        tk.Frame(self, bg=window.App.BORDER, height=S(1)).pack(side="bottom", fill="x", padx=S(22), pady=(0, S(12)))
        cards = tk.Frame(self, bg=window.App.BG)
        cards.pack(side="top", fill="both", expand=True, padx=S(22), pady=(S(16), S(14)))
        cards.columnconfigure(0, weight=1, uniform="cards")
        cards.columnconfigure(1, weight=1, uniform="cards")
        cards.rowconfigure(0, weight=1)
        self._card(cards, 0, "ymir", ".ymir", ("#a855f7", "#ffffff"), "Steps", "1",
                   "Simple presses, clicks and waits. Opens as a macro you can edit afterwards with "
                   "blocks, loops, pictures and more.")
        self._card(cards, 1, "rec", ".rec", ("#ef4444", "#ffffff"), "TinyTask recording", "2",
                   "Every mouse move, click and key press with its exact timing, like TinyTask. "
                   "Meant to be played back as it was recorded.",
                   enabled=IS_WIN, note="" if IS_WIN else "Windows only")

        self.v_count = tk.BooleanVar(value=bool(settings.get("rec_countdown", True)))
        widgets_mod.ToggleSwitch(foot, self.v_count, command=self._count_changed, parent_bg=window.App.BG).pack(side="left")
        tk.Label(foot, text="Countdown", font=(window.App.FONT, 10, "bold"), fg=window.App.TEXT, bg=window.App.BG).pack(
            side="left", padx=(S(10), 0))
        self.count_note = tk.Label(foot, text="", font=(window.App.FONT, 9), fg=window.App.SUB, bg=window.App.BG)
        self.count_note.pack(side="left", padx=(S(8), 0))
        tk.Label(foot, text="Esc to cancel", font=(window.App.FONT, 8), fg=window.App.SUB, bg=window.App.BG).pack(side="right")
        self._count_changed()

        x = max(0, app.root.winfo_x() + (app.root.winfo_width() - S(self.W)) // 2)
        y = max(0, app.root.winfo_y() + (app.root.winfo_height() - S(self.H)) // 2)
        animation.size_window(self, self.W, self.H, x, y)
        animation.remember_window(self, "record_choice")
        titlebar.style_title_bar(self, window.App.BG)
        animation.reveal_window(self)
        self.lift()
        self.focus_force()

    def _card(self, parent, col, fmt, badge, badge_colors, title, key, text, enabled=True, note=""):
        from ymir.ui.app import window
        bg = window.App.FIELD
        box = tk.Frame(parent, bg=bg, highlightthickness=1, highlightbackground=window.App.FIELD_EDGE,
                       cursor="hand2" if enabled else "arrow")
        box.grid(row=0, column=col, sticky="nsew", padx=(0, 6) if col == 0 else (6, 0))
        inner = tk.Frame(box, bg=bg)
        inner.pack(fill="both", expand=True, padx=S(14), pady=S(14))
        top = tk.Frame(inner, bg=bg)
        top.pack(fill="x")
        scale = icon_scale(self)
        photo = tag_image(fmt, round(34 * scale)) if enabled else None   # tag_rec.png / tag_ymir.png
        if photo is not None:
            badge_lbl = tk.Label(top, image=photo, bg=bg, bd=0)
            badge_lbl.photo = photo
        else:
            badge_lbl = tk.Label(top, text=badge, font=(window.App.FONT, 12, "bold"), fg=badge_colors[1],
                                 bg=badge_colors[0] if enabled else window.App.DIS_FILL, padx=S(10), pady=S(3))
        badge_lbl.pack(side="left")
        key_lbl = tk.Label(top, text=key if enabled else "", font=(window.App.FONT, 9, "bold"), fg=window.App.SUB, bg=bg)
        key_lbl.pack(side="right")
        title_lbl = tk.Label(inner, text=title, font=(window.App.FONT, 12, "bold"),
                             fg=window.App.TEXT if enabled else window.App.DIS_TEXT, bg=bg, anchor="w")
        title_lbl.pack(fill="x", pady=(S(12), S(4)))
        text_lbl = tk.Label(inner, text=text, font=(window.App.FONT, 9), fg=window.App.SUB, bg=bg, anchor="nw",
                            justify="left", wraplength=S(190))
        text_lbl.pack(fill="x")
        plain = [box, inner, top, key_lbl, title_lbl, text_lbl]
        if photo is not None:
            plain.append(badge_lbl)                     # transparent picture: follows the hover colour
        if note:
            plain.append(tk.Label(inner, text=note, font=(window.App.FONT, 9, "bold"), fg="#fbbf24", bg=bg,
                                  anchor="w"))
            plain[-1].pack(fill="x", pady=(S(8), 0))
        if not enabled:
            return
        everything = plain + [badge_lbl]

        def paint(on):
            fill = window.App.FIELD_HOVER if on else window.App.FIELD
            for w in plain:
                w.configure(bg=fill)
            box.configure(highlightbackground=window.App.ACCENT_LINE if on else window.App.FIELD_EDGE)

        def leave(_e=None):
            def check():
                try:
                    over = self.winfo_containing(*self.winfo_pointerxy())
                except (tk.TclError, KeyError):
                    over = None
                if over not in everything:
                    paint(False)
            self.after(12, check)
        for w in everything:
            w.bind("<Enter>", lambda _e: paint(True), add="+")
            w.bind("<Leave>", leave, add="+")
            w.bind("<Button-1>", lambda _e, f=fmt: self.pick(f), add="+")

    def _count_changed(self):
        on = bool(self.v_count.get())
        settings["rec_countdown"] = on
        self.count_note.configure(
            text=f"{REC_COUNTDOWN_SECONDS} s on-screen countdown before recording starts" if on
            else "recording starts right away")

    def pick(self, fmt):
        if self._done:
            return
        self._done = True
        on = bool(self.v_count.get())
        settings["rec_countdown"] = on
        self.destroy()
        self.app.root.after(80, lambda: self.on_pick(fmt, on))

    def close(self):
        from ymir.ui import animation
        self._done = True
        animation.fade_close(self)
