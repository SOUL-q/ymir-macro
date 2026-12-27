"""ymir: ui.editor.autocomplete."""
from tkinter import filedialog
import os
import tkinter as tk

from ymir.asset_data import clipboard_image, import_override_picture, save_override_image
from ymir.macros.syntax import image_exists, normalize_image_name, safe_image_name
from ymir.ui.app.window import App
from ymir.ui.editor.block_icons import (
    block_icon_button, block_image_catalog, block_image_matches, block_thumb)
from ymir.ui.scaling import S


# ---- the picture box: type a name, pick it from a dropdown with thumbnails ----
class ImageAutocomplete(tk.Frame):
    """[thumbnail] [name box v]   Typing narrows the dropdown (every matching picture with its
    thumbnail), fills in the rest of the first match, Up / Down / Enter / Tab pick one. When
    nothing matches, an Add button under the box adds that picture (a file, or a screenshot from
    the clipboard) to asset_override under the typed name."""
    VISIBLE = 6
    NAV_KEYS = {"Up", "Down", "Left", "Right", "Return", "KP_Enter", "Tab", "ISO_Left_Tab", "Escape",
                "Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R", "Home", "End",
                "Caps_Lock", "Prior", "Next"}

    def __init__(self, parent, var, editor, accent, bg, width=24, on_change=None, on_focus=None):
        super().__init__(parent, bg=bg)
        self.var, self.editor, self.accent, self.on_change = var, editor, accent, on_change
        self.on_focus = on_focus
        self.pop = None
        self.body = None
        self.matches = []
        self.top = 0
        self.sel = -1
        self._busy = False
        self._close_job = None
        self._photo = None
        self._thumbs = []
        self._rows = []

        box = tk.Frame(self, bg=App.LOGBG, width=S(52), height=S(32), highlightthickness=1,
                       highlightbackground=App.BORDER)
        box.pack(side="left", padx=(0, S(6)))
        box.pack_propagate(False)
        self.preview = tk.Label(box, bg=App.LOGBG, fg=App.SUB, font=(App.FONT, 10, "bold"))
        self.preview.pack(expand=True)
        self.box = box

        self.entry = tk.Entry(self, textvariable=var, width=width, font=(App.FONT, 10),
                              bg=App.LOGBG, fg=App.TEXT, insertbackground=App.TEXT, relief="flat",
                              highlightthickness=1, highlightbackground=App.BORDER,
                              highlightcolor=accent)
        self.entry.pack(side="left", ipady=S(5))
        arrow = block_icon_button(self, "chev_down", 18, App.SUB, App.TEXT, bg, self.toggle)
        arrow.pack(side="left", padx=(S(4), 0))

        self.entry.bind("<KeyPress>", self._key_press)
        self.entry.bind("<KeyRelease>", self._key_release)
        self.entry.bind("<Button-1>", lambda _e: self.after(10, self.show), add="+")
        self.entry.bind("<FocusOut>", self._focus_out)
        self.entry.bind("<FocusIn>", lambda _e: self.on_focus() if self.on_focus else None, add="+")
        self.bind("<Destroy>", lambda _e: self.close(), add="+")
        self.var.trace_add("write", lambda *_: self._state())
        self._state()

    # ---- state: thumbnail + red / green edge ----
    def current_name(self):
        text = self.var.get().strip()
        return normalize_image_name(text) if text else None

    def _state(self):
        try:
            text = self.var.get().strip()
            name = self.current_name()
            ok = bool(name and image_exists(name))
            colour = App.BORDER if not text else ("#2dd4bf" if ok else "#f87171")
            self.entry.configure(highlightbackground=colour)
            self.box.configure(highlightbackground=colour)
            photo = block_thumb(name, 48, 28) if ok else None
            self._photo = photo
            if photo is not None:
                self.preview.configure(image=photo, text="")
            else:
                self.preview.configure(image="", text="?" if text else "")
        except tk.TclError:
            pass

    # ---- keyboard ----
    def _key_press(self, e):
        k = e.keysym
        if k in ("Down", "Up"):
            if self.pop is None:
                self.show()
                return "break"
            n = len(self.matches)
            if n:
                if self.sel < 0:
                    self.sel = 0 if k == "Down" else n - 1
                else:
                    self.sel = (self.sel + (1 if k == "Down" else -1)) % n
                if self.sel < self.top:
                    self.top = self.sel
                elif self.sel >= self.top + self.VISIBLE:
                    self.top = self.sel - self.VISIBLE + 1
                self._render()
            return "break"
        if k in ("Return", "KP_Enter"):
            if self.pop is not None:
                if 0 <= self.sel < len(self.matches):
                    self.choose(self.matches[self.sel])
                else:
                    self._accept()
                return "break"
            return None
        if k == "Tab":
            if self.pop is not None and 0 <= self.sel < len(self.matches):
                self.choose(self.matches[self.sel])
            else:
                self._accept()
            return None
        if k == "Escape":
            if self.pop is not None:
                self.close()
                return "break"
        return None

    def _accept(self):
        try:
            self.entry.selection_clear()
            self.entry.icursor("end")
        except tk.TclError:
            pass
        self.close()

    def _key_release(self, e):
        if e.keysym in self.NAV_KEYS:
            return
        text = self.var.get()
        typed = text
        try:
            if self.entry.selection_present():
                typed = text[:self.entry.index("sel.first")]
        except tk.TclError:
            pass
        self._refresh(typed, fill=e.keysym not in ("BackSpace", "Delete") and bool(typed.strip()))

    def _refresh(self, typed, fill):
        items = block_image_catalog()
        self.matches = block_image_matches(typed, items)
        self.top = 0
        self.sel = 0 if (self.matches and typed.strip()) else -1
        if fill and self.matches:
            first = self.matches[0]["name"]
            if first.lower().startswith(typed.lower()) and len(first) > len(typed):
                full = typed + first[len(typed):]
                self._busy = True
                try:
                    self.entry.delete(0, "end")
                    self.entry.insert(0, full)
                    self.entry.selection_range(len(typed), "end")
                    self.entry.icursor(len(typed))
                finally:
                    self._busy = False
        self._open()
        self._render()

    # ---- opening / closing ----
    def toggle(self):
        if self.pop is not None:
            self.close()
        else:
            self.entry.focus_set()
            self.show()

    def show(self):
        text = self.var.get()
        typed = text
        try:
            if self.entry.selection_present():
                typed = text[:self.entry.index("sel.first")]
        except tk.TclError:
            pass
        self.matches = block_image_matches(typed if not self.current_exact() else "",
                                           block_image_catalog(force=True))
        self.top = 0
        self.sel = -1
        if self.current_exact():
            names = [m["name"] for m in self.matches]
            cur = self.current_name()
            if cur in names:
                self.sel = names.index(cur)
                self.top = max(0, min(self.sel, len(names) - self.VISIBLE))
        self._open()
        self._render()

    def current_exact(self):
        name = self.current_name()
        return bool(name and image_exists(name))

    def _open(self):
        if self._close_job:
            try:
                self.after_cancel(self._close_job)
            except tk.TclError:
                pass
            self._close_job = None
        if self.pop is not None:
            try:
                if self.pop.winfo_exists():
                    return
            except tk.TclError:
                pass
        self.editor._open_floating(self)
        pw = tk.Toplevel(self.winfo_toplevel())
        pw.overrideredirect(True)
        pw.attributes("-topmost", True)
        pw.configure(bg=self.accent, highlightthickness=0)
        self.body = tk.Frame(pw, bg=App.CARD)
        self.body.pack(fill="both", expand=True, padx=S(1), pady=S(1))
        pw.bind("<MouseWheel>", self._wheel)
        pw.bind("<Button-4>", lambda _e: self._scroll(-1))
        pw.bind("<Button-5>", lambda _e: self._scroll(1))
        self.pop = pw
        self.entry.focus_set()
        self.after(30, self._refocus)

    def _refocus(self):
        try:
            if self.pop is not None:
                self.entry.focus_force()
        except tk.TclError:
            pass

    def close(self):
        pw, self.pop, self.body = self.pop, None, None
        self._rows = []
        if pw is not None:
            try:
                pw.destroy()
            except tk.TclError:
                pass
        if getattr(self.editor, "_floating", None) is self:
            self.editor._floating = None

    def _focus_out(self, _e=None):
        if self._close_job:
            return
        self._close_job = self.after(180, self._close_if_away)

    def _close_if_away(self):
        self._close_job = None
        try:
            if self.focus_get() is self.entry:
                return
        except (tk.TclError, KeyError):
            pass
        self.close()

    def _wheel(self, e):
        self._scroll(-1 if e.delta > 0 else 1)

    def _scroll(self, d):
        if len(self.matches) <= self.VISIBLE:
            return
        self.top = max(0, min(len(self.matches) - self.VISIBLE, self.top + d))
        self._render()

    # ---- the dropdown ----
    def _render(self):
        if self.pop is None or self.body is None:
            return
        try:
            for w in self.body.winfo_children():
                w.destroy()
        except tk.TclError:
            return
        self._rows, self._thumbs = [], []
        typed = self.var.get().strip()
        if self.entry.selection_present():
            try:
                typed = self.var.get()[:self.entry.index("sel.first")].strip()
            except tk.TclError:
                pass
        if not self.matches:
            self._render_empty(typed)
        else:
            end = min(len(self.matches), self.top + self.VISIBLE)
            for i in range(self.top, end):
                self._row(i, self.matches[i])
            foot = tk.Frame(self.body, bg=App.CARD)
            foot.pack(fill="x")
            more = len(self.matches) - end
            tip = f"{len(self.matches)} pictures" + (f"  -  scroll for {more} more" if more > 0 else "")
            tk.Label(foot, text=tip, font=(App.FONT, 8), fg=App.SUB, bg=App.CARD,
                     anchor="w").pack(side="left", padx=S(10), pady=(S(3), S(4)))
            add = tk.Label(foot, text="+ Add a new picture", font=(App.FONT, 8, "bold"),
                           fg=App.ACCENT_TEXT, bg=App.CARD, cursor="hand2")
            add.pack(side="right", padx=S(10))
            add.bind("<Button-1>", lambda e, t=typed: self._add_menu(t, e))
        self._paint()
        self._place()

    def _render_empty(self, typed):
        box = tk.Frame(self.body, bg=App.CARD)
        box.pack(fill="x", padx=S(12), pady=(S(10), S(10)))
        if typed:
            tk.Label(box, text=f"No picture matches \u201c{typed}\u201d", font=(App.FONT, 9),
                     fg=App.TEXT, bg=App.CARD, anchor="w").pack(fill="x")
        else:
            tk.Label(box, text="No pictures yet", font=(App.FONT, 9), fg=App.TEXT, bg=App.CARD,
                     anchor="w").pack(fill="x")
        add = tk.Label(box, text="+  Add this picture" if typed else "+  Add a picture",
                       font=(App.FONT, 10, "bold"), fg=App.ACCENT_TEXT, bg=App.ACCENT_BG,
                       padx=S(14), pady=S(7), cursor="hand2")
        add.pack(fill="x", pady=(S(8), 0))
        add.bind("<Button-1>", lambda e, t=typed: self._add_menu(t, e))
        add.bind("<Enter>", lambda _e: add.configure(bg=App.ACCENT_BG_HOVER))
        add.bind("<Leave>", lambda _e: add.configure(bg=App.ACCENT_BG))
        sub = (f"Saved as {safe_image_name(typed)} - a file or a screenshot you copied."
               if typed and safe_image_name(typed) else "A file, or a screenshot you copied.")
        tk.Label(box, text=sub, font=(App.FONT, 8), fg=App.SUB, bg=App.CARD, anchor="w",
                 justify="left", wraplength=S(300)).pack(fill="x", pady=(S(5), 0))

    def _row(self, i, it):
        row = tk.Frame(self.body, bg=App.CARD, cursor="hand2")
        row.pack(fill="x")
        tb = tk.Frame(row, bg=App.LOGBG, width=S(60), height=S(38))
        tb.pack(side="left", padx=(S(8), S(10)), pady=S(4))
        tb.pack_propagate(False)
        photo = block_thumb(it["name"], 56, 34)
        self._thumbs.append(photo)
        im = tk.Label(tb, bg=App.LOGBG, fg=App.SUB, font=(App.FONT, 8))
        if photo is not None:
            im.configure(image=photo)
        else:
            im.configure(text="no\npreview")
        im.pack(expand=True)
        col = tk.Frame(row, bg=App.CARD)
        col.pack(side="left", fill="x", expand=True)
        name = tk.Label(col, text=it["name"], font=(App.FONT, 10, "bold"), fg=App.TEXT, bg=App.CARD,
                        anchor="w")
        name.pack(fill="x")
        sub_text = it["label"] or ("your picture" if it["src"] == "yours" else "built-in")
        sub = tk.Label(col, text=sub_text, font=(App.FONT, 8), fg=App.SUB, bg=App.CARD, anchor="w")
        sub.pack(fill="x")
        tag = tk.Label(row, text="YOURS" if it["src"] == "yours" else "BUILT-IN",
                       font=(App.FONT, 7, "bold"), fg="#2dd4bf" if it["src"] == "yours" else App.SUB,
                       bg=App.CARD)
        tag.pack(side="right", padx=S(10))
        follow = [row, col, name, sub, tag]
        for wdg in (row, tb, im, col, name, sub, tag):
            wdg.bind("<Button-1>", lambda _e, item=it: self.choose(item))
            wdg.bind("<Enter>", lambda _e, k=i: self._hover(k))
            wdg.bind("<MouseWheel>", self._wheel)
        self._rows.append((i, follow))

    def _hover(self, k):
        if self.sel != k:
            self.sel = k
            self._paint()

    def _paint(self):
        for i, widgets in self._rows:
            colour = App.ACCENT_BG if i == self.sel else App.CARD
            for w in widgets:
                try:
                    w.configure(bg=colour)
                except tk.TclError:
                    pass

    def _place(self):
        pw = self.pop
        if pw is None:
            return
        try:
            pw.update_idletasks()
            w = max(self.winfo_width() + 40, 330)
            h = pw.winfo_reqheight()
            x = self.winfo_rootx()
            y = self.winfo_rooty() + self.winfo_height() + 2
            if y + h > self.winfo_screenheight() - 50:
                y = max(0, self.winfo_rooty() - h - 2)
            x = max(0, min(x, self.winfo_screenwidth() - w - 6))
            pw.geometry(f"{w}x{h}+{x}+{y}")
        except tk.TclError:
            pass

    # ---- picking / adding ----
    def choose(self, item):
        self.close()
        self.set_name(item["name"])

    def set_name(self, name):
        self._busy = True
        try:
            self.var.set(name)
        finally:
            self._busy = False
        try:
            self.entry.selection_clear()
            self.entry.icursor("end")
            self.entry.focus_set()
        except tk.TclError:
            pass
        self._state()
        if self.on_change:
            self.on_change()

    def _add_menu(self, typed, event):
        x, y = event.x_root, event.y_root
        self.close()
        m = tk.Menu(self, tearoff=0, bg=App.CARD, fg=App.TEXT, activebackground=App.ACCENT_BG,
                    activeforeground=App.ACCENT_TEXT, bd=0, font=(App.FONT, 9))
        m.add_command(label="Choose a picture file...", command=lambda: self._add_file(typed))
        m.add_command(label="Paste a screenshot (Win+Shift+S first)",
                      command=lambda: self._add_paste(typed))
        try:
            m.tk_popup(x, y)
        finally:
            m.grab_release()

    def _target_name(self, typed, fallback=""):
        return (safe_image_name(typed) if typed else None) or safe_image_name(fallback) \
            or "picture.png"

    def _add_file(self, typed):
        top = self.winfo_toplevel()
        path = filedialog.askopenfilename(
            parent=top, title="Pick the picture to look for",
            filetypes=[("Pictures", "*.png *.jpg *.jpeg *.bmp"), ("All files", "*.*")])
        try:
            top.lift()
        except tk.TclError:
            pass
        if not path:
            return
        name = self._target_name(typed, os.path.basename(path))
        if import_override_picture(path, name):
            block_image_catalog(force=True)
            self.set_name(name)
            self.editor.say(f"{name} added - it is in asset_override now.", good=True)
        else:
            self.editor.say("Could not read that picture.", error=True)

    def _add_paste(self, typed):
        img = clipboard_image()
        if img is None:
            self.editor.say("No screenshot on the clipboard. Take one first (Win+Shift+S), "
                            "then press Add again.", error=True)
            return
        name = self._target_name(typed)
        if save_override_image(img, name):
            block_image_catalog(force=True)
            self.set_name(name)
            self.editor.say(f"{name} added - it is in asset_override now.", good=True)
        else:
            self.editor.say("Could not save the picture.", error=True)
