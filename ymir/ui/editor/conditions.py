"""ymir: ui.editor.conditions."""
import tkinter as tk

from ymir.ui.app.window import App
from ymir.ui.editor.autocomplete import ImageAutocomplete
from ymir.ui.editor.block_data import cond_terms_to_text, cond_text_to_terms
from ymir.ui.editor.block_icons import block_icon_button
from ymir.ui.scaling import S


class ConditionBuilder(tk.Frame):
    """The condition of an if block as rows:  [NOT] find [picture v]   AND / OR   ...
    Every row is a picture box with the dropdown. Keeps `var` (the script text) up to date. A
    condition that is not of that shape is shown as plain text instead."""

    def __init__(self, parent, var, editor, accent, bg, on_change=None, on_focus=None):
        super().__init__(parent, bg=bg)
        self.var, self.editor, self.accent, self.bg_, self.on_change = var, editor, accent, bg, on_change
        self.on_focus = on_focus
        self.terms = []         # [{"neg": BooleanVar, "img": StringVar}]
        self.ops = []           # [StringVar "and" / "or"]
        self.raw = False
        parsed = cond_text_to_terms(var.get())
        if parsed is None:
            self.raw = True
        else:
            for neg, img in parsed[0]:
                self._new_term(neg, img)
            self.ops = [tk.StringVar(value=o) for o in parsed[1]]
            for o in self.ops:
                o.trace_add("write", lambda *_: self._sync())
        self.first_entry = None
        self.acs = []
        self._build()

    def _new_term(self, neg=False, img=""):
        t = {"neg": tk.BooleanVar(value=neg), "img": tk.StringVar(value=img)}
        t["neg"].trace_add("write", lambda *_: self._sync())
        t["img"].trace_add("write", lambda *_: self._sync())
        self.terms.append(t)

    def _sync(self):
        if self.raw:
            return
        text = cond_terms_to_text([(t["neg"].get(), t["img"].get().strip()) for t in self.terms],
                                  [o.get() for o in self.ops])
        self.var.set(text)
        if self.on_change:
            self.on_change()

    def _pill(self, parent, text, on, command, wide=False):
        lbl = tk.Label(parent, text=text, font=(App.FONT, 8, "bold"), padx=9 if wide else 7, pady=S(3),
                       cursor="hand2", bg=self.accent if on else App.LOGBG,
                       fg=App.BG if on else App.SUB, highlightthickness=1,
                       highlightbackground=self.accent if on else App.BORDER)
        lbl.bind("<Button-1>", lambda _e: command())
        return lbl

    def _build(self):
        for w in self.winfo_children():
            w.destroy()
        self.first_entry = None
        self.acs = []
        if self.raw:
            e = tk.Entry(self, textvariable=self.var, width=34, font=(App.FONT, 10), bg=App.LOGBG,
                         fg=App.TEXT, insertbackground=App.TEXT, relief="flat",
                         highlightthickness=1, highlightbackground=App.BORDER,
                         highlightcolor=self.accent)
            e.pack(anchor="w", ipady=S(4))
            e.bind("<FocusIn>", lambda _e: self.on_focus() if self.on_focus else None, add="+")
            self.first_entry = e
            tk.Label(self, text="Advanced condition - write it like:  find a.png and not find b.png",
                     font=(App.FONT, 8), fg=App.SUB, bg=self.bg_, anchor="w").pack(fill="x", pady=(S(3), 0))
            return
        for i, t in enumerate(self.terms):
            if i:
                op = self.ops[i - 1]
                line = tk.Frame(self, bg=self.bg_)
                line.pack(fill="x", pady=(S(5), S(5)))
                tk.Frame(line, bg=App.BORDER, width=S(14), height=S(1)).pack(side="left")
                lbl = self._pill(line, op.get().upper(), True,
                                 lambda o=op: o.set("or" if o.get() == "and" else "and"), wide=True)
                lbl.pack(side="left", padx=S(4))
                op.trace_add("write", lambda *_a, o=op, l=lbl: self._flip_look(o, l))
                tk.Label(line, text="click to switch AND / OR", font=(App.FONT, 7), fg=App.SUB,
                         bg=self.bg_).pack(side="left", padx=(S(4), 0))
            row = tk.Frame(self, bg=self.bg_)
            row.pack(fill="x", anchor="w")
            neg_btn = tk.Label(row, font=(App.FONT, 8, "bold"), padx=S(8), pady=S(5), cursor="hand2")
            neg_btn.pack(side="left", padx=(0, S(6)))
            self._paint_neg(neg_btn, t["neg"].get())
            neg_btn.bind("<Button-1>", lambda _e, tt=t, b=neg_btn: self._flip_neg(tt, b))
            tk.Label(row, text="find", font=(App.FONT, 9, "bold"), fg=self.accent,
                     bg=self.bg_).pack(side="left", padx=(0, S(8)))
            ac = ImageAutocomplete(row, t["img"], self.editor, self.accent, self.bg_, width=15,
                                   on_change=self.on_change, on_focus=self.on_focus)
            ac.pack(side="left")
            if self.first_entry is None:
                self.first_entry = ac.entry
            self.acs.append(ac)
            if len(self.terms) > 1:
                x = block_icon_button(row, "x", 16, App.SUB, "#f87171", self.bg_,
                                      lambda tt=t: self._remove_term(tt))
                x.pack(side="left", padx=(S(8), 0))
        add = tk.Label(self, text="+ Add condition", font=(App.FONT, 8, "bold"), fg=App.ACCENT_TEXT,
                       bg=self.bg_, cursor="hand2")
        add.pack(anchor="w", pady=(S(7), 0))
        add.bind("<Button-1>", lambda _e: self._add_term())
        add.bind("<Enter>", lambda _e: add.configure(fg=App.TEXT))
        add.bind("<Leave>", lambda _e: add.configure(fg=App.ACCENT_TEXT))

    def _flip_look(self, op, lbl):
        try:
            lbl.configure(text=op.get().upper())
        except tk.TclError:
            pass

    def _paint_neg(self, btn, on):
        btn.configure(text="NOT" if on else "IS", bg="#7f1d1d" if on else App.LOGBG,
                      fg="#fecaca" if on else App.SUB)

    def _flip_neg(self, term, btn):
        term["neg"].set(not term["neg"].get())
        self._paint_neg(btn, term["neg"].get())

    def _add_term(self):
        self._new_term()
        self.ops.append(tk.StringVar(value="and"))
        self.ops[-1].trace_add("write", lambda *_: self._sync())
        self._build()
        self._sync()
        if self.acs:
            self.acs[-1].entry.focus_set()

    def _remove_term(self, term):
        i = self.terms.index(term)
        self.terms.pop(i)
        if self.ops:
            self.ops.pop(i - 1 if i > 0 else 0)
        self._build()
        self._sync()

    def pictures(self):
        return [t["img"].get().strip() for t in self.terms if t["img"].get().strip()]
