"""ymir: ui.picker."""
import tkinter as tk

from ymir.macros.files import family_items, family_valid, is_builtin
from ymir.preferences import settings
from ymir.ui.app.window import App
from ymir.ui.icons import tag_image
from ymir.ui.scaling import S


def pick_shown_macro():
    """The dropdowns show the first macro when none is picked (a first install, or the picked one
    was deleted): pick it for real, so its settings (the Fisch section) appear."""
    if not family_valid(settings["family"]):
        items = family_items()
        built_in = [i for i in items if is_builtin(i[0])]
        settings["family"] = (built_in or items)[0][0] if items else ""


class Picker(tk.Frame):
    """A themed dropdown bound to a StringVar. items = [(value, note, tag picture or None)]."""

    def __init__(self, parent, var, items, search=False, limit=None, pad=30,
                 missing="No rod type matches"):
        super().__init__(parent, bg=App.LOGBG, highlightbackground=App.BORDER,
                         highlightthickness=1, cursor="hand2")
        self.var, self.items, self.pop = var, items, None
        self.typing = self.watching = False
        self.search = search
        self.limit, self.pad, self.missing = limit, pad, missing      # limit = rows listed at once
        self.paint()
        var.trace_add("write", lambda *_a: self.paint())

    def row(self, parent, item, bg, arrow=""):
        value, note, kind = item
        row = tk.Frame(parent, bg=bg)
        pic = tag_image(kind, 18) if kind else None
        if pic:
            lbl = tk.Label(row, image=pic, bg=bg)
            lbl.image = pic
            lbl.pack(side="left", padx=(S(8), 0))
        tk.Label(row, text=value, font=(App.FONT, 10, "bold"), fg=App.TEXT, bg=bg).pack(
            side="left", padx=(S(8), 0), pady=S(6))
        tk.Label(row, text=arrow or note, font=(App.FONT, 8), fg=App.SUB, bg=bg).pack(
            side="right", padx=S(10))
        return row

    def bind_all_parts(self, widget, event, func):
        widget.bind(event, func)
        for child in widget.winfo_children():
            child.bind(event, func)

    def paint(self):
        for child in self.winfo_children():
            child.destroy()
        if callable(self.items):        # the list is only built when the dropdown opens
            item = (self.var.get(), "", None)
        else:
            item = next((i for i in self.items if i[0] == self.var.get()), self.items[0])
        row = self.row(self, item, App.LOGBG, arrow="\u25be")
        row.pack(fill="x", ipadx=S(self.pad))
        self.bind_all_parts(row, "<Button-1>", self.toggle)

    def close(self, _e=None):
        if self.pop is not None:
            self.pop.destroy()
            self.pop = None
        if self.typing:                 # put the chosen value back in the field
            self.typing = False
            self.pack_propagate(True)
            self.paint()

    def type_here(self):
        """Turn the field itself into the search box (same size, blinking cursor)."""
        self.update_idletasks()
        self.configure(width=self.winfo_width(), height=self.winfo_height())
        self.pack_propagate(False)
        for child in self.winfo_children():
            if child is not self.pop:       # the list is a child too: it stays
                child.destroy()
        self.typing = True
        arrow = tk.Label(self, text="\u25b4", font=(App.FONT, 8), fg=App.SUB, bg=App.LOGBG)
        arrow.pack(side="right", padx=S(10))
        arrow.bind("<Button-1>", self.close)
        entry = tk.Entry(self, font=(App.FONT, 10, "bold"), fg=App.TEXT, bg=App.LOGBG,
                         relief="flat", bd=0, highlightthickness=0, width=1,
                         insertbackground=App.TEXT)
        entry.pack(side="left", fill="x", expand=True, padx=(S(8), 0))
        return entry

    def watch_window(self):
        """Close the list on a click elsewhere, a scroll, or a move of the window."""
        if self.watching:
            return
        self.watching = True
        top = self.winfo_toplevel()

        def outside(e):
            if self.pop is not None and not str(e.widget).startswith(str(self) + "."):
                if e.widget is not self:
                    self.close()

        def moved(e):
            if self.pop is not None and e.widget is top and self.place_at != self.spot():
                self.close()

        top.bind("<Button-1>", outside, add="+")
        top.bind("<MouseWheel>", outside, add="+")
        top.bind("<Configure>", moved, add="+")

    def spot(self):
        return self.winfo_rootx(), self.winfo_rooty()

    def toggle(self, _e=None):
        if self.pop is not None:
            self.close()
            return
        self.pop = pop = tk.Toplevel(self)
        pop.overrideredirect(True)
        pop.attributes("-topmost", True)
        box = tk.Frame(pop, bg=App.CARD, highlightbackground=App.BORDER, highlightthickness=1)
        box.pack(fill="both", expand=True)
        entry = self.type_here() if self.search else None
        rows = tk.Frame(box, bg=App.CARD)
        rows.pack(fill="x")
        shown, at = [], [0]             # the listed items, and the one Enter would pick
        items = self.items() if callable(self.items) else self.items

        def choose(value):
            self.close()
            self.var.set(value)

        def fill(typed=""):
            for child in rows.winfo_children():
                child.destroy()
            typed = typed.strip().lower()
            found = [i for i in items if typed in i[0].lower()]
            found.sort(key=lambda i: not i[0].lower().startswith(typed))   # starts-with first
            found = found[:self.limit]
            shown[:] = found
            at[0] = 0
            if not typed:
                at[0] = next((n for n, i in enumerate(found) if i[0] == self.var.get()), 0)
            for item in found:
                row = self.row(rows, item, App.CARD)
                row.pack(fill="x")
                self.bind_all_parts(row, "<Button-1>", lambda _e, v=item[0]: choose(v))
            if not found:
                tk.Label(rows, text=self.missing, font=(App.FONT, 9), fg=App.SUB,
                         bg=App.CARD).pack(pady=S(6))
            mark()

        def mark():
            for n, row in enumerate(rows.winfo_children()[:len(shown)]):
                bg = App.ACCENT_BG if n == at[0] else App.CARD
                for w in (row, *row.winfo_children()):
                    w.configure(bg=bg)

        last = [""]                     # what was typed, without the autofilled part

        def key(e):
            if e.keysym in ("Up", "Down"):
                if shown:
                    at[0] = (at[0] + (1 if e.keysym == "Down" else -1)) % len(shown)
                    mark()
                return
            if e.keysym in ("Return", "KP_Enter"):
                if shown:
                    choose(shown[at[0]][0])
                return
            typed = entry.get()
            if typed == last[0]:        # arrows, Shift and so on: nothing new was typed
                return
            grew, last[0] = len(typed) > len(last[0]), typed
            fill(typed)
            # autofill: finish the name, with the added part selected so typing replaces it
            if (grew and typed and shown
                    and shown[0][0].lower().startswith(typed.lower())
                    and entry.index("insert") == len(typed)):
                entry.insert("end", shown[0][0][len(typed):])
                entry.select_range(len(typed), "end")
                entry.icursor(len(typed))

        fill()
        if entry is not None:
            entry.bind("<KeyRelease>", key)
        pop.update_idletasks()
        width = max(self.winfo_width(), pop.winfo_reqwidth())
        pop.geometry(f"{width}x{pop.winfo_reqheight()}+{self.winfo_rootx()}"
                     f"+{self.winfo_rooty() + self.winfo_height() + 2}")
        pop.bind("<Escape>", self.close)
        if entry is None:
            pop.bind("<FocusOut>", self.close)
            pop.focus_force()
            return
        self.place_at = self.spot()
        self.watch_window()

        def left():                     # focus went somewhere else (another window, Tab)
            if self.pop is not pop:
                return
            focus = str(self.tk.call("focus"))
            if focus.startswith(str(pop)):
                entry.focus_force()
            elif focus != str(entry):
                self.close()
        entry.bind("<Escape>", self.close)
        entry.bind("<FocusOut>", lambda _e: self.after(150, left))
        entry.focus_force()
