"""ymir: ui.editor.field_dropdown."""
import tkinter as tk

from ymir.ui.app.window import App
from ymir.ui.controls import ModernDropdown
from ymir.ui.editor.block_icons import block_icon
from ymir.ui.scaling import S


# ---- compact modern dropdown for the fields on a card ----
class FieldDropdown(tk.Frame):
    """A flat dropdown (current value + chevron) in the look of the app's other dropdowns. The
    list opens under it with hover, a tick on the current value, an optional grey note per entry
    and a scroll wheel when it is long. editable=True: you can also type (the list narrows as you
    type, and any text is allowed - for keys like 'f5')."""
    VISIBLE = 8

    def __init__(self, parent, var, values, editor, accent, width=10, editable=False, notes=None,
                 on_focus=None):
        self.C = ModernDropdown                      # its colours follow the theme
        super().__init__(parent, bg=self.C.BG, highlightthickness=1, highlightbackground=self.C.EDGE,
                         highlightcolor=accent, takefocus=1)
        self.var, self.values, self.editor, self.accent = var, list(values), editor, accent
        self.editable, self.notes, self.on_focus = editable, notes or {}, on_focus
        self.pop = None
        self.body = None
        self.matches = []
        self.top = 0
        self.sel = -1
        self._rows = []
        if editable:
            self.field = tk.Entry(self, textvariable=var, width=width, font=(App.FONT, 10),
                                  bg=self.C.BG, fg=App.TEXT, insertbackground=App.TEXT,
                                  relief="flat", highlightthickness=0, bd=0)
            self.field.pack(side="left", fill="x", expand=True, padx=(S(8), 0), ipady=S(5))
        else:
            self.field = tk.Label(self, textvariable=var, font=(App.FONT, 10), fg=App.TEXT,
                                  bg=self.C.BG, anchor="w", width=width, padx=S(8), pady=S(5),
                                  cursor="hand2")
            self.field.pack(side="left", fill="x", expand=True)
        self.arrow = block_icon(self, "chev_down", 14, App.SUB, self.C.BG)
        self.arrow.configure(cursor="hand2")
        self.arrow.pack(side="right", padx=(S(2), S(7)))
        for w in ((self.arrow,) if editable else (self.arrow, self.field, self)):
            w.bind("<Button-1>", lambda _e: self.toggle())
        if editable:
            self.field.bind("<Button-1>", lambda _e: self.after(10, self.open_all), add="+")
            self.field.bind("<KeyRelease>", self._typed)
        for w in (self, self.field, self.arrow):
            w.bind("<Enter>", lambda _e: self._hover(True), add="+")
            w.bind("<Leave>", lambda _e: self._hover(False), add="+")
        key_target = self.field if editable else self
        key_target.bind("<KeyPress>", self._key)
        key_target.bind("<FocusIn>", lambda _e: self.on_focus() if self.on_focus else None, add="+")
        self.bind("<Destroy>", lambda e: self.close() if e.widget is self else None, add="+")

    def _hover(self, on):
        try:
            edge = self.accent if (on or self.pop is not None) else self.C.EDGE
            self.configure(highlightbackground=edge)
        except tk.TclError:
            pass

    # ----- open / close -----
    def toggle(self):
        if self.pop is not None:
            self.close()
            return
        if not self.editable:
            self.focus_set()
        self.open_all()

    def open_all(self):
        self.matches = list(self.values)
        cur = self.var.get().strip()
        self.sel = self.matches.index(cur) if cur in self.matches else -1
        self.top = max(0, min(self.sel, len(self.matches) - self.VISIBLE)) if self.sel >= 0 else 0
        self._open()
        self._render()

    def _typed(self, e):
        if e.keysym in ("Up", "Down", "Return", "KP_Enter", "Tab", "Escape", "Left", "Right",
                        "Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R"):
            return
        q = self.var.get().strip().lower()
        if not q:
            self.matches = list(self.values)
        else:
            first = [v for v in self.values if v.lower().startswith(q)]
            self.matches = first + [v for v in self.values if q in v.lower() and v not in first]
        self.top = 0
        self.sel = 0 if (self.matches and q) else -1
        if self.matches:
            self._open()
            self._render()
        else:
            self.close()

    def _open(self):
        if self.pop is not None:
            try:
                if self.pop.winfo_exists():
                    return
            except tk.TclError:
                pass
        self.editor._open_floating(self)
        pw = tk.Toplevel(self.winfo_toplevel())
        pw.withdraw()
        pw.overrideredirect(True)
        pw.attributes("-topmost", True)
        pw.configure(bg=self.accent)
        self.body = tk.Frame(pw, bg=self.C.BG)
        self.body.pack(fill="both", expand=True, padx=S(1), pady=S(1))
        pw.bind("<MouseWheel>", lambda e: self._scroll(-1 if e.delta > 0 else 1))
        pw.bind("<Button-4>", lambda _e: self._scroll(-1))
        pw.bind("<Button-5>", lambda _e: self._scroll(1))
        self.pop = pw
        self._hover(True)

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
        self._hover(False)

    def _scroll(self, d):
        if len(self.matches) > self.VISIBLE:
            self.top = max(0, min(len(self.matches) - self.VISIBLE, self.top + d))
            self._render()

    # ----- keyboard -----
    def _key(self, e):
        k = e.keysym
        if k in ("Down", "Up"):
            if self.pop is None:
                self.open_all()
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
        if k in ("Return", "KP_Enter", "space") and not (self.editable and k == "space"):
            if self.pop is None:
                if not self.editable:
                    self.open_all()
                    return "break"
                return None
            if 0 <= self.sel < len(self.matches):
                self.choose(self.matches[self.sel])
            else:
                self.close()
            return "break"
        if k == "Tab" and self.pop is not None:
            if self.editable and 0 <= self.sel < len(self.matches):
                self.choose(self.matches[self.sel])
            else:
                self.close()
            return None
        if k == "Escape" and self.pop is not None:
            self.close()
            return "break"
        return None

    # ----- the list -----
    def _render(self):
        if self.pop is None or self.body is None:
            return
        try:
            for w in self.body.winfo_children():
                w.destroy()
        except tk.TclError:
            return
        self._rows = []
        end = min(len(self.matches), self.top + self.VISIBLE)
        cur = self.var.get().strip()
        for i in range(self.top, end):
            v = self.matches[i]
            row = tk.Frame(self.body, bg=self.C.BG, cursor="hand2")
            row.pack(fill="x")
            name = tk.Label(row, text=v, font=(App.FONT, 10), fg=App.TEXT, bg=self.C.BG, anchor="w")
            name.pack(side="left", padx=(S(12), S(8)), pady=S(6))
            parts = [row, name]
            note = self.notes.get(v)
            if note:
                nl = tk.Label(row, text=note, font=(App.FONT, 8), fg=App.SUB, bg=self.C.BG)
                nl.pack(side="left")
                parts.append(nl)
            tick_lbl = tk.Label(row, text="\u2713" if v == cur else "", font=(App.FONT, 9, "bold"),
                                fg=self.accent, bg=self.C.BG, width=2)
            tick_lbl.pack(side="right", padx=(0, S(8)))
            parts.append(tick_lbl)
            for w in parts:
                w.bind("<Button-1>", lambda _e, val=v: self.choose(val))
                w.bind("<Enter>", lambda _e, k=i: self._hover_row(k))
                w.bind("<MouseWheel>", lambda e: self._scroll(-1 if e.delta > 0 else 1))
            self._rows.append((i, parts))
        if len(self.matches) > self.VISIBLE:
            tk.Label(self.body, text=f"{len(self.matches)} entries - scroll", font=(App.FONT, 7),
                     fg=App.SUB, bg=self.C.BG).pack(fill="x", pady=(0, S(3)))
        self._paint()
        self._place()

    def _hover_row(self, k):
        if self.sel != k:
            self.sel = k
            self._paint()

    def _paint(self):
        for i, parts in self._rows:
            colour = self.C.HOVER if i == self.sel else self.C.BG
            for w in parts:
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
            w = max(self.winfo_width(), 150)
            h = pw.winfo_reqheight()
            x = self.winfo_rootx()
            y = self.winfo_rooty() + self.winfo_height() + 3
            if y + h > self.winfo_screenheight() - 50:
                y = max(0, self.winfo_rooty() - h - 3)
            x = max(0, min(x, self.winfo_screenwidth() - w - 6))
            pw.geometry(f"{w}x{h}+{x}+{y}")
            pw.deiconify()
            pw.lift()
        except tk.TclError:
            pass

    def choose(self, value):
        self.close()
        self.var.set(value)
        try:
            if self.editable:
                self.field.icursor("end")
                self.field.focus_set()
            else:
                self.focus_set()
        except tk.TclError:
            pass
