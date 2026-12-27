"""ymir: ui.macro_dialogs."""
from tkinter import filedialog, messagebox
import os
import shutil
import tkinter as tk

from ymir.config import ICON_FILE
from ymir.macros.files import (
    CUSTOM_PREFIX, MACRO_HEADER_RE, PACK_EXT, REC_EXT, REC_PREFIX, custom_dir, custom_filename,
    custom_macro_author, custom_macro_is_fisch, custom_path, export_pack, family_items,
    is_builtin, list_custom_macros, list_rec_macros, move_pack, pack_dir, rec_path,
    safe_macro_filename, safe_rec_name)
from ymir.paths import asset_path
from ymir.preferences import settings
from ymir.state import move_config_data
from ymir.ui.controls import ModernDropdown
from ymir.ui.file_drop import enable_file_drop
from ymir.ui.icons import glyph_icon
from ymir.ui.scaling import S, ScaledCanvas, icon_scale


class AddMacroDialog(tk.Toplevel):
    """The + button: create a new macro, or add a .ymir / .rec file by dropping it in here (or
    with Browse). A .ymir is stored in Custom-Macros, a .rec in Recordings, then it is picked."""

    def __init__(self, parent, app, on_create):
        from ymir.ui import animation
        from ymir.ui.app import window
        from ymir.ui import titlebar
        super().__init__(parent)
        self.sw, self.app, self.on_create = parent, app, on_create
        self.packs, self.confirm = [], None     # packs waiting for a yes / no
        sw = parent
        self.title("Add a macro")
        try:
            self.iconbitmap(asset_path(ICON_FILE))
        except (tk.TclError, OSError):
            pass
        self.configure(bg=window.App.BG)
        self.transient(sw)
        self.attributes("-topmost", True)

        body = tk.Frame(self, bg=window.App.BG)
        body.pack(fill="both", expand=True, padx=S(18), pady=S(16))
        tk.Label(body, text="Add a macro", font=(window.App.FONT, 13, "bold"), fg=window.App.TEXT,
                 bg=window.App.BG, anchor="w").pack(fill="x")
        tk.Label(body, text="Make your own, or bring one in.", font=(window.App.FONT, 9), fg=window.App.SUB,
                 bg=window.App.BG, anchor="w").pack(fill="x", pady=(0, S(12)))

        self.make_option(body, "Create a macro",
                         "Write it as a script, or record yourself doing it once.",
                         self.create).pack(fill="x")

        tk.Label(body, text="OR ADD A FILE", font=(window.App.FONT, 8, "bold"), fg=window.App.SUB, bg=window.App.BG,
                 anchor="w").pack(fill="x", pady=(S(14), S(6)))
        self.zone = ScaledCanvas(body, width=380, height=120, bg=window.App.CARD, highlightthickness=0,
                              bd=0, cursor="hand2")
        self.zone.pack(fill="x")
        self.zone_state = "idle"
        self.zone_text = "Drop a .ymir, .rec or .ymirpack file"
        self.zone_sub = "or click to browse"
        self.zone.bind("<Configure>", lambda _e: self.draw_zone())
        self.zone.bind("<Button-1>", lambda _e: self.browse())
        self.zone.bind("<Enter>", lambda _e: self.set_zone("hover"))
        self.zone.bind("<Leave>", lambda _e: self.set_zone("idle"))
        self.files_note = tk.Label(body, text=".ymir files are saved in Documents/ymir/Custom-Macros, "
                            ".rec recordings in Documents/ymir/Recordings.",
                 font=(window.App.FONT, 8), fg=window.App.SUB, bg=window.App.BG, anchor="w", justify="left",
                 wraplength=S(380))
        self.files_note.pack(fill="x", pady=(S(8), 0))

        self.update_idletasks()
        w, h = S(420), self.winfo_reqheight()
        x = sw.winfo_x() + max(0, (sw.winfo_width() - w) // 2)
        y = sw.winfo_y() + 60
        self.resizable(True, True)
        self.minsize(w, h)
        self.geometry(f"{w}x{h}+{x}+{y}")
        animation.remember_window(self, "add_macro", keep=("x", "y"))
        try:
            titlebar.style_title_bar(self, window.App.BG)
        except Exception:  # noqa: BLE001
            pass
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.bind("<Escape>", lambda _e: self.destroy())
        if not enable_file_drop(self, self.dropped):
            self.zone_text = "Click to choose a macro file"
            self.zone_sub = "(dragging files in is not available on this system)"
        self.draw_zone()
        self.lift()
        self.focus_force()

    # ----- pieces -----
    def make_option(self, parent, title, sub, command):
        from ymir.ui.app import window
        box = tk.Frame(parent, bg=window.App.CARD, highlightthickness=1, highlightbackground=window.App.FIELD_EDGE,
                       cursor="hand2")
        t = tk.Label(box, text=title, font=(window.App.FONT, 10, "bold"), fg=window.App.TEXT, bg=window.App.CARD,
                     anchor="w", cursor="hand2")
        t.pack(fill="x", padx=S(14), pady=(S(10), 0))
        d = tk.Label(box, text=sub, font=(window.App.FONT, 9), fg=window.App.SUB, bg=window.App.CARD, anchor="w",
                     justify="left", wraplength=S(350), cursor="hand2")
        d.pack(fill="x", padx=S(14), pady=(0, S(10)))

        def tint(on):
            colour = window.App.FIELD_HOVER if on else window.App.CARD
            for w in (box, t, d):
                w.configure(bg=colour)
            box.configure(highlightbackground=window.App.ACCENT_LINE if on else window.App.FIELD_EDGE)
        for w in (box, t, d):
            w.bind("<Enter>", lambda _e: tint(True))
            w.bind("<Leave>", lambda _e: tint(False))
            w.bind("<Button-1>", lambda _e: command())
        return box

    def set_zone(self, state):
        if self.zone_state in ("idle", "hover"):     # a result (ok / bad) stays until it resets
            self.zone_state = state
            self.draw_zone()

    def draw_zone(self):
        from ymir.ui.app import window
        c = self.zone
        c.delete("all")
        w, h = max(c.winfo_width(), 100), max(c.winfo_height(), 60)
        hot = self.zone_state in ("hover", "ok")
        colour = window.App.ACCENT_LINE if hot else window.App.FIELD_EDGE
        if self.zone_state == "bad":
            colour = "#ef4444"
        c.create_rectangle(1, 1, w - 2, h - 2, outline=colour, dash=(5, 4), width=2,
                           fill=window.App.FIELD_HOVER if hot else window.App.CARD)
        c.create_text(w / 2, h / 2 - 10, text=self.zone_text, fill=window.App.TEXT,
                      font=(window.App.FONT, 10, "bold"), width=w - 30, justify="center")
        c.create_text(w / 2, h / 2 + 14, text=self.zone_sub, fill=window.App.SUB,
                      font=(window.App.FONT, 9), width=w - 30, justify="center")

    def flash(self, state, text, sub, then_close=False):
        self.zone_state, self.zone_text, self.zone_sub = state, text, sub
        self.draw_zone()
        if then_close:
            self.after(900, self.destroy)
        else:
            self.after(2200, self.reset_zone)

    def reset_zone(self):
        try:
            self.zone_state = "idle"
            self.zone_text = "Drop a .ymir, .rec or .ymirpack file"
            self.zone_sub = "or click to browse"
            self.draw_zone()
        except tk.TclError:
            pass

    # ----- the yes / no for a pack, in this window -----
    def ask_pack(self, path):
        self.packs.append(path)
        if self.confirm is None:
            self.next_pack()

    def next_pack(self):
        from ymir.ui.app import window
        if self.confirm is not None:
            self.confirm.destroy()
            self.confirm = None
        while self.packs:
            path = self.packs[0]
            try:
                name, details, warning = self.app.pack_summary(path)
                break
            except Exception as e:  # noqa: BLE001
                self.packs.pop(0)
                self.app.add_log(f"Error: could not add {os.path.basename(path)}: {e}")
                self.flash("bad", "Nothing was added", "See the log for what went wrong.")
        else:
            self.zone.pack(fill="x", before=self.files_note)
            self.fit()
            return
        self.zone.pack_forget()
        box = self.confirm = tk.Frame(self.files_note.master, bg=window.App.CARD, highlightthickness=1,
                                      highlightbackground=window.App.ACCENT_LINE)
        box.pack(fill="x", before=self.files_note)
        for text, font, colour, gap in ((f"Add {name}?", (window.App.FONT, 11, "bold"), window.App.TEXT, 12),
                                        (details, (window.App.FONT, 9), window.App.TEXT, 4),
                                        (warning, (window.App.FONT, 8), window.App.SUB, 8)):
            tk.Label(box, text=text, font=font, fg=colour, bg=window.App.CARD, anchor="w", justify="left",
                     wraplength=S(350)).pack(fill="x", padx=S(14), pady=(gap, 0))
        row = tk.Frame(box, bg=window.App.CARD)
        row.pack(fill="x", padx=S(14), pady=S(12))
        for text, yes, bg, fg in (("Yes, add it", True, window.App.ACCENT_BG, window.App.ACCENT_TEXT),
                                  ("No", False, window.App.FIELD_HOVER, window.App.TEXT)):
            tk.Button(row, text=text, font=(window.App.FONT, 10, "bold"), bg=bg, fg=fg, activebackground=bg,
                      activeforeground=fg, relief="flat", bd=0, padx=S(18), pady=S(5), cursor="hand2",
                      command=lambda yes=yes: self.answer(yes)).pack(side="left", padx=(0, S(8)))
        self.fit()

    def answer(self, yes):
        if not self.packs:
            return
        path = self.packs.pop(0)
        ok = yes and self.app.add_pack_file(path)
        more = bool(self.packs)
        self.next_pack()
        if yes and ok and not more:
            self.flash("ok", "Added!", "It is picked now.", then_close=True)
        elif yes and not ok:
            self.flash("bad", "Nothing was added", "See the log for what went wrong.")

    def fit(self):
        self.update_idletasks()
        w, h = max(S(420), self.winfo_width()), self.winfo_reqheight()
        self.minsize(S(420), h)
        self.geometry(f"{w}x{h}")

    # ----- actions -----
    def create(self):
        cb = self.on_create
        self.destroy()
        cb()

    def browse(self):
        paths = filedialog.askopenfilenames(
            parent=self, title="Add a macro",
            filetypes=[("Macros and recordings", "*.ymir *.rec *.ymirpack"), ("Macro", "*.ymir"),
                       ("Macro pack", "*.ymirpack"),
                       ("TinyTask recording", "*.rec"), ("All files", "*.*")])
        if paths:
            self.dropped(list(paths))

    def dropped(self, paths):
        try:
            added, bad = self.app.add_macro_files(paths)
        except Exception as e:  # noqa: BLE001
            self.flash("bad", "That didn't work", f"{type(e).__name__}: {e}")
            return
        if self.packs:          # the question is showing: stay open
            return
        if not (added or bad):
            return
        if added and not bad:
            self.flash("ok", "Added!" if added == 1 else f"Added {added} files", "It is picked now.",
                       then_close=True)
        elif added:
            self.flash("ok", f"Added {added}, skipped {bad}", "See the log for the skipped ones.",
                       then_close=True)
        else:
            self.flash("bad", "Nothing was added",
                       "See the log for what went wrong.")


def _set_macro_name(text, name):
    """The text of a .ymir with its `name:` line set to `name` (the line is added when missing)."""
    out, done = [], False
    for line in text.splitlines():
        m = MACRO_HEADER_RE.match(line.strip())
        if m and m.group(1).lower() == "name" and not done:
            out.append(f"name: {name}")
            done = True
            continue
        out.append(line)
    if not done:
        out.insert(0, f"name: {name}")
    return "\n".join(out).rstrip() + "\n"


class ManageMacrosWindow(tk.Toplevel):
    """The list button: every macro (.ymir and .rec) in one list. The name is editable right there
    (Enter or clicking away saves it), the pencil opens the macro editor, the red bin deletes it."""
    RED, RED_HOT = "#ef4444", "#ff8a8a"
    ROW_H = 50

    def __init__(self, parent, app):
        from ymir.ui import animation
        from ymir.ui.app import window
        from ymir.ui import titlebar
        super().__init__(parent)
        self.app = app
        self.rows = []              # [{key, frame, entry, var, kind}]
        self.title("Your macros")
        try:
            self.iconbitmap(asset_path(ICON_FILE))
        except (tk.TclError, OSError):
            pass
        self.configure(bg=window.App.BG)
        self.transient(parent)
        self.attributes("-topmost", True)

        body = tk.Frame(self, bg=window.App.BG)
        body.pack(fill="both", expand=True, padx=S(16), pady=S(14))
        tk.Label(body, text="Your macros", font=(window.App.FONT, 13, "bold"), fg=window.App.TEXT, bg=window.App.BG,
                 anchor="w").pack(fill="x")
        tk.Label(body, text="Click a name to rename it. The pencil edits, the bin deletes.",
                 font=(window.App.FONT, 9), fg=window.App.SUB, bg=window.App.BG, anchor="w").pack(fill="x", pady=(0, S(10)))

        n = len(family_items())
        h = max(self.ROW_H * 2, min(self.ROW_H * max(n, 1), 360))
        wrap = tk.Frame(body, bg=window.App.BG)
        wrap.pack(fill="both", expand=True)
        self.cv = ScaledCanvas(wrap, width=540, height=h, bg=window.App.BG, highlightthickness=0, bd=0)
        self.cv.pack(side="left", fill="both", expand=True)
        self.list = tk.Frame(self.cv, bg=window.App.BG)
        self.cv.create_window(0, 0, window=self.list, anchor="nw", tags="inner")
        self.list.bind("<Configure>", lambda _e: self.cv.configure(scrollregion=self.cv.bbox("all")))
        self.cv.bind("<Configure>", lambda e: self.cv.itemconfigure("inner", width=e.width))
        self.cv.bind("<MouseWheel>", self.wheel)
        self.list.bind("<MouseWheel>", self.wheel)

        self.status = tk.Label(body, text="", font=(window.App.FONT, 9), fg=window.App.SUB, bg=window.App.BG, anchor="w",
                               wraplength=S(540), justify="left")
        self.status.pack(fill="x", pady=(S(8), 0))
        bar = tk.Frame(body, bg=window.App.BG)
        bar.pack(fill="x", pady=(S(10), 0))
        done = self.app_button(bar, "Done", self.destroy)
        done.pack(side="right")

        self.fill()
        self.update_idletasks()
        w, hh = S(580), self.winfo_reqheight()
        x = parent.winfo_x() + max(0, (parent.winfo_width() - w) // 2)
        y = parent.winfo_y() + 50
        self.resizable(True, True)
        self.minsize(w, hh)
        self.geometry(f"{w}x{hh}+{x}+{y}")
        animation.remember_window(self, "macro_list")
        try:
            titlebar.style_title_bar(self, window.App.BG)
        except Exception:  # noqa: BLE001
            pass
        self.bind("<Escape>", lambda _e: self.destroy())
        self.lift()
        self.focus_force()

    # ----- pieces -----
    def app_button(self, parent, text, command):
        from ymir.ui.app import window
        b = tk.Label(parent, text=text, font=(window.App.FONT, 9, "bold"), fg=window.App.ACCENT_TEXT, bg=window.App.ACCENT_BG,
                     padx=S(16), pady=S(6), cursor="hand2", highlightthickness=1,
                     highlightbackground=window.App.ACCENT_BG)
        b.bind("<Button-1>", lambda _e: command())
        b.bind("<Enter>", lambda _e: b.configure(bg=window.App.ACCENT_BG_HOVER, highlightbackground=window.App.ACCENT_LINE))
        b.bind("<Leave>", lambda _e: b.configure(bg=window.App.ACCENT_BG, highlightbackground=window.App.ACCENT_BG))
        return b

    def wheel(self, e):
        if self.list.winfo_reqheight() > self.cv.winfo_height():
            self.cv.yview_scroll(-1 if e.delta > 0 else 1, "units")

    def say(self, text, error=False):
        from ymir.ui.app import window
        try:
            self.status.configure(text=text, fg="#ef4444" if error else window.App.SUB)
        except tk.TclError:                     # the window is closing
            pass

    def icon_button(self, parent, kind, color, hot, command, enabled=True):
        from ymir.ui.app import window
        cv = ScaledCanvas(parent, width=34, height=30, bg=window.App.CARD, highlightthickness=0, bd=0,
                       cursor="hand2" if enabled else "arrow")
        scale = icon_scale(self)

        def draw(on=False):
            cv.delete("all")
            c = (hot if on else color) if enabled else window.App.FIELD_EDGE
            photo = glyph_icon(kind, c, round(17 * scale))
            if photo is not None:
                cv._photo = photo
                cv.create_image(17, 15, image=photo)
        draw()
        cv.bind("<Enter>", lambda _e: draw(True))
        cv.bind("<Leave>", lambda _e: draw(False))
        cv.bind("<Button-1>", lambda _e: command())
        return cv

    def fill(self):
        from ymir.ui.app import window
        for w in self.list.winfo_children():
            w.destroy()
        self.rows = []
        items = [(k, n, t) for k, n, _f in list_custom_macros() for t in ("ymir",)]
        items += [(k, n, t) for k, n, _f in list_rec_macros() for t in ("rec",)]
        if not items:
            tk.Label(self.list, text="No macros yet. Press + to make or add one.",
                     font=(window.App.FONT, 10), fg=window.App.SUB, bg=window.App.BG, pady=S(24)).pack(fill="x")
            return
        for key, name, kind in items:
            self.add_row(key, name, kind)

    def add_row(self, key, name, kind):
        from ymir.ui.app import window
        row = tk.Frame(self.list, bg=window.App.CARD, highlightthickness=1, highlightbackground=window.App.FIELD_EDGE)
        row.pack(fill="x", pady=(0, S(6)))
        # laid out like the dropdown: the file-type tag first, then the name, then the author
        shown = "fisch" if kind == "ymir" and custom_macro_is_fisch(key) else kind
        ModernDropdown.make_tag(ModernDropdown, row, shown, window.App.CARD, padx=(S(12), 0))
        if is_builtin(key):         # no rename / share / edit / delete
            tk.Label(row, text=name, font=(window.App.FONT, 10), fg=window.App.TEXT, bg=window.App.CARD).pack(
                side="left", pady=S(14), padx=(S(10), 0))
            tk.Label(row, text="built in", font=(window.App.FONT, 8), fg=window.App.SUB, bg=window.App.CARD).pack(
                side="left", padx=(S(8), 0))
            for w in [row] + row.winfo_children():
                w.bind("<MouseWheel>", self.wheel)
            self.rows.append({"key": key, "frame": row})
            return

        var = tk.StringVar(value=name)
        entry = tk.Entry(row, textvariable=var, font=(window.App.FONT, 10), fg=window.App.TEXT, bg=window.App.FIELD,
                         insertbackground=window.App.TEXT, relief="flat", highlightthickness=1,
                         highlightbackground=window.App.FIELD_EDGE, highlightcolor=window.App.ACCENT)
        entry.pack(side="left", fill="x", expand=True, ipady=S(4), pady=S(10), padx=(S(10), 0))
        by = custom_macro_author(key) if kind == "ymir" else ""
        if by:
            tk.Label(row, text="by " + (by if len(by) <= 16 else by[:15].rstrip() + "\u2026"),
                     font=(window.App.FONT, 8), fg=window.App.SUB, bg=window.App.CARD).pack(side="left", padx=(S(8), 0))

        rec = {"key": key, "frame": row, "entry": entry, "var": var, "kind": kind, "name": name}
        if kind == "ymir":
            b = self.app_button(row, "Share", lambda r=rec: self.share(r))
            b.configure(padx=S(8), pady=S(3))
            b.pack(side="left", padx=(S(6), 0))
        edit = self.icon_button(row, "edit", ModernDropdown.ACCENT, "#7fb0ff",
                                lambda r=rec: self.edit(r), enabled=(kind == "ymir"))
        edit.pack(side="left", padx=(S(2), 0))
        trash = self.icon_button(row, "trash", self.RED, self.RED_HOT, lambda r=rec: self.delete(r))
        trash.pack(side="left", padx=(0, S(8)))
        entry.bind("<Return>", lambda _e, r=rec: (self.rename(r), self.focus_set()))
        entry.bind("<FocusOut>", lambda _e, r=rec: self.rename(r))
        entry.bind("<Escape>", lambda _e, r=rec: (r["var"].set(r["name"]), self.focus_set()) and "break")
        for w in (row, entry):
            w.bind("<MouseWheel>", self.wheel)
        self.rows.append(rec)

    # ----- actions -----
    def find(self, key):
        return next((r for r in self.rows if r["key"] == key), None)

    def share(self, rec):
        dest = filedialog.asksaveasfilename(
            parent=self, title="Share macro", defaultextension=PACK_EXT,
            initialfile=os.path.splitext(custom_filename(rec["key"]))[0] + PACK_EXT,
            filetypes=[("Macro pack", "*.ymirpack")])
        if not dest:
            return
        try:
            files = export_pack(rec["key"], dest)
        except Exception as e:  # noqa: BLE001
            self.say(f"Could not share: {e}", error=True)
            return
        self.say(f"Saved {os.path.basename(dest)} with the script and {len(files)} other file(s). "
                 "Send that one file.")

    def edit(self, rec):
        if rec["kind"] != "ymir":
            self.say("Recordings can't be edited here - rename or delete them instead.")
            return
        key = rec["key"]
        self.destroy()
        self.app._open_editor(key)

    def rename(self, rec):
        new = rec["var"].get().strip()
        if not new or new == rec["name"]:
            rec["var"].set(rec["name"])
            return
        try:
            if rec["kind"] == "ymir":
                new_key = self.rename_ymir(rec, new)
            else:
                new_key = self.rename_rec(rec, new)
        except OSError as e:
            rec["var"].set(rec["name"])
            self.say(f"Could not rename: {e}", error=True)
            return
        if new_key is None:                     # refused (name already used): the message is shown
            rec["var"].set(rec["name"])
            return
        picked = settings["family"] == rec["key"]
        if new_key != rec["key"]:
            move_config_data(rec["key"], new_key)
        rec["key"], rec["name"] = new_key, new
        self.say(f"Renamed to {new}")
        self.app.macros_changed(new_key if picked else None)

    def rename_ymir(self, rec, new):
        old_key = rec["key"]
        old_path = custom_path(old_key)
        fname = safe_macro_filename(new)
        path = os.path.join(custom_dir(), fname)
        if os.path.exists(path) and os.path.abspath(path) != os.path.abspath(old_path):
            self.say(f"A macro file called {fname} already exists - pick another name.", error=True)
            return None
        with open(old_path, "r", encoding="utf-8-sig") as fh:
            text = fh.read()
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(_set_macro_name(text, new))
        os.replace(tmp, path)                   # never leaves a half-written file behind
        if os.path.abspath(path) != os.path.abspath(old_path) and os.path.isfile(old_path):
            os.remove(old_path)
        move_pack(old_path, path)
        return CUSTOM_PREFIX + fname

    def rename_rec(self, rec, new):
        old_path = rec_path(rec["key"])
        base = safe_rec_name(new)
        if not base:
            self.say("That name can't be used for a file.", error=True)
            return None
        fname = base + REC_EXT
        path = os.path.join(os.path.dirname(old_path), fname)
        if os.path.exists(path) and os.path.abspath(path) != os.path.abspath(old_path):
            self.say(f"A recording called {fname} already exists - pick another name.", error=True)
            return None
        os.replace(old_path, path)
        return REC_PREFIX + fname

    def delete(self, rec):
        name = rec["var"].get().strip() or rec["name"]
        what = ("The .ymir file (with its guide and pictures)" if rec["kind"] == "ymir"
                else "The .rec file")
        if not messagebox.askyesno("ymir", f"Delete '{name}'?\n{what} is removed for good.", parent=self):
            return
        path = custom_path(rec["key"]) if rec["kind"] == "ymir" else rec_path(rec["key"])
        try:
            os.remove(path)
            if rec["kind"] == "ymir":
                shutil.rmtree(pack_dir(rec["key"]), ignore_errors=True)
        except OSError as e:
            self.say(f"Could not delete: {e}", error=True)
            return
        was_picked = settings["family"] == rec["key"]
        move_config_data(rec["key"])
        rec["frame"].destroy()
        self.rows.remove(rec)
        self.say(f"Deleted {name}")
        if was_picked:
            items = family_items()
            self.app.macros_changed(items[0][0] if items else "")
        else:
            self.app.macros_changed()
        if not self.rows:
            self.fill()
