"""ymir: ui.controls."""
import tkinter as tk

from ymir.macros.files import is_builtin
from ymir.ui.icons import book_icon, glyph_icon, rounded_rect, tag_image
from ymir.ui.scaling import S, ScaledCanvas, icon_scale
from ymir.ui.theme import build_palette


class KeyButton(tk.Label):
    """Clickable key badge: shows the current key, or 'Press a key...' while capturing."""
    NORMAL, HOVER, CAPTURE = "#1a1e29", "#212637", "#16254a"

    def __init__(self, parent, key, on_click):
        from ymir.ui.app import window
        super().__init__(parent, width=14, font=(window.App.FONT, 9, "bold"), bd=0, pady=S(5),
                         cursor="hand2", highlightthickness=1)
        self.capturing = False
        self.show_key(key)
        self.bind("<Button-1>", lambda _e: on_click())
        self.bind("<Enter>", lambda _e: None if self.capturing else self.configure(bg=self.HOVER))
        self.bind("<Leave>", lambda _e: None if self.capturing else self.configure(bg=self.NORMAL))

    def show_key(self, key):
        from ymir.ui.app import window
        self.capturing = False
        self.configure(text=key.upper(), fg=window.App.TEXT, bg=self.NORMAL,
                       highlightbackground=window.App.FIELD_EDGE, highlightcolor=window.App.FIELD_EDGE)

    def show_capturing(self):
        from ymir.ui.app import window
        self.capturing = True
        self.configure(text="Press a key...", fg=window.App.ACCENT_TEXT, bg=self.CAPTURE,
                       highlightbackground=window.App.ACCENT_LINE, highlightcolor=window.App.ACCENT_LINE)


class IconButton(ScaledCanvas):
    """One square button of the IconButtonGroup, drawn with a smooth icon:
    kind 'plus' (new macro), 'folder' (open a .rec recording) or 'edit' (a pencil)."""
    W = 42

    def __init__(self, parent, kind, command, height=38):
        super().__init__(parent, width=self.W, height=height, bg=ModernDropdown.BG, bd=0,
                         cursor="hand2", highlightthickness=0)
        self.kind, self.command, self.hot = kind, command, False
        self.enabled = True
        self.bind("<Configure>", lambda _e: self.draw())
        self.bind("<Enter>", lambda _e: self.set_hot(True))
        self.bind("<Leave>", lambda _e: self.set_hot(False))
        self.bind("<Button-1>", lambda _e: self.command() if self.enabled else None)

    def set_enabled(self, on):
        if on != self.enabled:
            self.enabled = on
            self.configure(cursor="hand2" if on else "arrow")
            self.draw()

    def set_hot(self, on):
        self.hot = on
        self.draw()

    def draw(self):
        self.delete("all")
        hot = self.hot and self.enabled
        self.configure(bg=ModernDropdown.HOVER if hot else ModernDropdown.BG)
        scale = icon_scale(self)
        color = "#7fb0ff" if hot else ModernDropdown.ACCENT
        if not self.enabled:
            color = ModernDropdown.SUB
        photo = glyph_icon(self.kind, color, round(18 * scale))
        if photo is not None:
            self._photo = photo                                   # keep it alive
            self.create_image(self.winfo_width() // 2, self.winfo_height() // 2, image=photo)


class IconButtonGroup(tk.Frame):
    """The buttons beside the macro dropdown as ONE bordered section with thin dividers
    (instead of three separate boxes). Buttons can be hidden again (the Edit button only exists
    while one of your own macros is picked)."""

    def __init__(self, parent):
        super().__init__(parent, bg=ModernDropdown.EDGE, highlightthickness=1,
                         highlightbackground=ModernDropdown.EDGE, highlightcolor=ModernDropdown.EDGE)
        self.segments = []              # [(button, divider, visible)]
        self.bind("<Enter>", lambda _e: self._edge(True))
        self.bind("<Leave>", lambda _e: self._edge(False))

    def _edge(self, on):
        colour = ModernDropdown.ACCENT if on else ModernDropdown.EDGE
        self.configure(highlightbackground=colour, highlightcolor=colour)

    def add(self, kind, command, visible=True):
        btn = IconButton(self, kind, command)
        div = tk.Frame(self, bg=ModernDropdown.EDGE, width=S(1))
        for w in (btn,):
            w.bind("<Enter>", lambda _e: self._edge(True), add="+")
            w.bind("<Leave>", lambda _e: self._edge(False), add="+")
        self.segments.append([btn, div, visible])
        self._layout()
        return btn

    def set_visible(self, btn, visible):
        for seg in self.segments:
            if seg[0] is btn and seg[2] != visible:
                seg[2] = visible
                self._layout()
                return

    def _layout(self):
        for btn, div, _v in self.segments:
            btn.pack_forget()
            div.pack_forget()
        first = True
        for btn, div, vis in self.segments:
            if not vis:
                continue
            if not first:
                div.pack(side="left", fill="y")
            btn.pack(side="left", fill="both")
            first = False


class ActionBar(tk.Frame):
    """One bordered row of equal-width buttons, each an icon with its name under it."""

    def __init__(self, parent):
        super().__init__(parent, bg=ModernDropdown.EDGE, padx=S(1), pady=S(1))
        self.count = 0

    def add(self, kind, text, command):
        col, self.count = self.count, self.count + 1
        cell = ActionCell(self, kind, text, command)
        self.columnconfigure(col, weight=1, uniform="actions")
        cell.grid(row=0, column=col, sticky="nsew", padx=(1 if col else 0, 0))   # thin divider
        return cell


class ActionCell(tk.Frame):
    def __init__(self, parent, kind, text, command):
        from ymir.ui.app import window
        super().__init__(parent, bg=ModernDropdown.BG, cursor="hand2")
        self.kind, self.command, self.enabled, self.hot = kind, command, True, False
        self.icon = tk.Label(self, bd=0)
        self.icon.pack(pady=(S(9), S(3)))
        self.text = tk.Label(self, text=text, font=(window.App.FONT, 8), bd=0)
        self.text.pack(pady=(0, S(8)))
        for w in (self, self.icon, self.text):
            w.bind("<Button-1>", lambda _e: self.command() if self.enabled else None)
            w.bind("<Enter>", lambda _e: self.set_hot(True))
            w.bind("<Leave>", lambda _e: self.set_hot(False))
        self.draw()

    def set_enabled(self, on):
        self.enabled = on
        self.configure(cursor="hand2" if on else "arrow")
        self.draw()

    def set_hot(self, on):
        self.hot = on
        self.draw()

    def draw(self):
        bg = ModernDropdown.HOVER if self.hot and self.enabled else ModernDropdown.BG
        color = ModernDropdown.ACCENT if self.enabled else ModernDropdown.SUB
        px = round((28 if self.kind.startswith("rod_") else 18) * icon_scale(self))
        photo = book_icon(color, px) if self.kind == "book" else glyph_icon(self.kind, color, px)
        self.configure(bg=bg)
        self.icon.configure(bg=bg, image=photo or "")
        self.icon.photo = photo
        self.text.configure(bg=bg, fg=ModernDropdown.TEXT if self.enabled else ModernDropdown.SUB)


class ModernDropdown(tk.Frame):
    """Flat dark dropdown. Every entry shows a round letter badge, its name and an
    optional tag (WIP / Beta). items = [(key, label, (letter, badge_bg, letter_fg), tag), ...]
    where tag is None, "WIP" or "Beta"."""
    BG, HOVER, EDGE = "#1a1e29", "#232a3d", "#2a3042"
    TEXT, SUB, ACCENT = "#e6e9f2", "#7a8398", "#3b82f6"
    WIP_BG, WIP_FG = "#2e2410", "#fbbf24"
    BETA_BG, BETA_FG = "#10223d", "#60a5fa"
    # solid tags, the same colours as the cards of the Record window: name -> (fill, text, label)
    KIND_TAGS = {"ymir": ("#a855f7", "#ffffff", ".ymir"),
                 "rec": ("#ef4444", "#ffffff", ".rec"),
                 "fisch": ("#0ea5e9", "#021824", "FISCH")}

    EMPTY_ITEM = ("", "No macros yet - press +", ("+", "#2a3042", "#9aa3b8"), None)

    def __init__(self, parent, items, value, on_change, provider=None):
        super().__init__(parent, bg=self.BG, cursor="hand2", highlightthickness=1,
                         highlightbackground=self.EDGE, highlightcolor=self.EDGE)
        items = list(items) or [self.EMPTY_ITEM]       # an empty list still shows something
        self.items = {it[0]: it for it in items}
        self.order = [it[0] for it in items]
        self.value = value if value in self.items else self.order[0]
        self.on_change = on_change
        self.provider = provider    # optional: called each time the list opens (new / deleted entries)
        self.popup = None
        self.row = None
        self.render_trigger()
        self.bind("<Configure>", lambda _e: self.fit_author())
        self.bind("<Destroy>", lambda e: self.close_popup() if e.widget is self else None)

    # ----- pieces -----
    def make_badge(self, parent, spec, bg):
        from ymir.ui.app import window
        letter, color, fg = spec
        c = ScaledCanvas(parent, width=22, height=22, bg=bg, highlightthickness=0, bd=0)
        c.create_oval(1, 1, 21, 21, fill=color, outline="")
        c.create_text(11, 11, text=letter, fill=fg, font=(window.App.FONT, 9, "bold"))
        return c

    def make_row(self, parent, key, bg, trailing):
        """One entry laid out as: [.ymir / .rec tag]  name  [Once / WIP / Beta]  ....  trailing symbol."""
        from ymir.ui.app import window
        _key, label, _badge, tag_text = self.items[key][:4]
        author = self.items[key][4] if len(self.items[key]) > 4 else ""
        row = tk.Frame(parent, bg=bg, cursor="hand2")
        parts = []
        sym = tk.Label(row, text=trailing, font=(window.App.FONT, 9), bg=bg,
                       fg=self.ACCENT if trailing == "\u2713" else self.SUB)
        sym.pack(side="right", padx=(0, S(14)))
        parts.append(sym)
        row.by_label = None
        tags = (tag_text,) if isinstance(tag_text, str) else tuple(tag_text or ())
        kind_tags = [t for t in tags if t in self.KIND_TAGS]
        status_tags = [t for t in tags if t not in self.KIND_TAGS]
        for one in kind_tags:                                   # the file type comes first ...
            parts.append(self.make_tag(row, one, bg, padx=(S(12), 0)))
        name = tk.Label(row, text=label, font=(window.App.FONT, 10), fg=self.TEXT, bg=bg)
        name.pack(side="left", padx=(10 if kind_tags else 14, 0), pady=S(11))
        parts.append(name)                                      # ... then the name
        if author:                                              # ... who made it
            if len(author) > 18:
                author = author[:17].rstrip() + "\u2026"
            by = tk.Label(row, text=author if is_builtin(key) else f"by {author}", font=(window.App.FONT, 8), fg=self.SUB, bg=bg)
            by.pack(side="left", padx=(S(8), 0))
            parts.append(by)
            row.by_label, row.name_label = by, name
        for one in status_tags:
            parts.append(self.make_tag(row, one, bg))
        return row, parts

    def make_tag(self, parent, text, bg, padx=(8, 0)):
        """One small tag after the name: '.ymir' (purple) / '.rec' (red), or WIP / Beta / Once."""
        from ymir.ui.app import window
        if text in self.KIND_TAGS:
            fill, fg, label = self.KIND_TAGS[text]
            scale = icon_scale(parent)
            photo = tag_image(text, round(22 * scale))            # tag_rec.png / tag_ymir.png
            if photo is not None:
                tag = tk.Label(parent, image=photo, bg=bg, bd=0)
                tag.photo = photo
                tag.pack(side="left", padx=padx)
                return tag                                        # not keep_bg: follows the row's hover
            tag = tk.Label(parent, text=label, font=(window.App.FONT, 8, "bold"), fg=fg, bg=fill, padx=S(7), pady=S(1))
        else:
            beta = text == "Beta"
            tag = tk.Label(parent, text=text, font=(window.App.FONT, 7, "bold"),
                           fg=self.BETA_FG if beta else self.WIP_FG,
                           bg=self.BETA_BG if beta else self.WIP_BG, padx=S(6), pady=S(1))
        tag.keep_bg = True
        tag.pack(side="left", padx=padx)
        return tag

    @staticmethod
    def paint(row, bg):
        row.configure(bg=bg)
        for w in row.winfo_children():
            if not getattr(w, "keep_bg", False):
                w.configure(bg=bg)

    # ----- closed state -----
    def render_trigger(self):
        if self.row is not None:
            self.row.destroy()
        self.row, parts = self.make_row(self, self.value, self.BG, "\u25be")
        self.row.pack(fill="x")
        self._full_width = None                 # width the row needs with the author shown
        self.after_idle(self.fit_author)
        for w in [self, self.row] + parts:
            w.bind("<Button-1>", lambda _e: self.toggle())
            w.bind("<Enter>", lambda _e: self.hover(True))
            w.bind("<Leave>", lambda _e: self.hover(False))

    def fit_author(self):
        """Show "by ..." only while the closed dropdown is wide enough for the whole row."""
        try:
            by = self.row.by_label
            if by is None or self.winfo_width() <= 1:
                return
            if self._full_width is None:
                self.update_idletasks()
                self._full_width = self.row.winfo_reqwidth()
            fits = self._full_width <= self.winfo_width() - 2      # 2 = the border
            shown = bool(by.winfo_manager())
            if fits and not shown:
                by.pack(side="left", padx=(S(8), 0), after=self.row.name_label)
            elif shown and not fits:
                by.pack_forget()
        except tk.TclError:
            pass

    def hover(self, on):
        edge = self.ACCENT if (on or self.popup) else self.EDGE
        self.configure(highlightbackground=edge, highlightcolor=edge)

    def set_items(self, items, value=None, notify=False):
        """Swap the entries. value=None keeps the pick (falls back to the first entry if it is gone)."""
        old = self.items
        items = list(items) or [self.EMPTY_ITEM]
        self.items = {it[0]: it for it in items}
        self.order = [it[0] for it in items]
        want = self.value if value is None else value
        new = want if want in self.items else self.order[0]
        changed = new != self.value
        self.value = new
        if changed or value is not None or old.get(new) != self.items.get(new):
            self.render_trigger()
        if changed and notify:
            self.on_change(new)

    # ----- open state -----
    def toggle(self):
        if self.popup is not None:
            self.close_popup()
            return
        if self.provider is not None:
            self.set_items(self.provider(), notify=True)
        self.update_idletasks()
        x = self.winfo_rootx()
        y = self.winfo_rooty() + self.winfo_height() + 4
        pop = tk.Toplevel(self)
        pop.withdraw()                         # hidden until it is sized + placed (no flicker)
        pop.overrideredirect(True)
        pop.attributes("-topmost", True)      # stays above the always-on-top settings window
        pop.attributes("-alpha", 0.0)
        pop.configure(bg=self.EDGE)
        inner = tk.Frame(pop, bg=self.BG)
        inner.pack(fill="both", expand=True, padx=S(1), pady=S(1))
        rows = []
        small = self.row.by_label is not None and not self.row.by_label.winfo_manager()
        for key in self.order:
            selected = key == self.value
            row, parts = self.make_row(inner, key, self.BG, "\u2713" if selected else "")
            row.pack(fill="x")
            rows.append(row)
            for w in [row] + parts:
                w.bind("<Button-1>", lambda _e, k=key: self.pick(k))
                w.bind("<Enter>", lambda _e, r=row: self.paint(r, self.HOVER))
                w.bind("<Leave>", lambda _e, r=row: self.paint(r, self.BG))
        pop.update_idletasks()
        for row in rows:                       # the list is as wide as the dropdown: same rule
            if row.by_label is not None and (small or row.winfo_reqwidth() > self.winfo_width() - 2):
                row.by_label.pack_forget()
        pop.geometry(f"{self.winfo_width()}x{pop.winfo_reqheight()}+{x}+{y}")
        pop.bind("<Escape>", lambda _e: self.close_popup())
        pop.bind("<FocusOut>", lambda _e: self.after(60, self.check_focus))
        self.popup = pop
        self.hover(True)
        pop.deiconify()
        pop.update_idletasks()
        pop.attributes("-alpha", 1.0)
        pop.lift()
        pop.focus_force()

    def check_focus(self):
        """Close when the user clicks anywhere outside the list."""
        pop = self.popup
        if pop is None:
            return
        try:
            f = pop.focus_get()
        except KeyError:
            f = None
        if f is None or not str(f).startswith(str(pop)):
            self.close_popup()

    def close_popup(self):
        pop, self.popup = self.popup, None
        if pop is not None:
            try:
                pop.destroy()
            except tk.TclError:
                pass
        try:
            self.hover(False)
        except tk.TclError:
            pass

    def pick(self, key):
        self.close_popup()
        if key != self.value:
            self.value = key
            self.render_trigger()
            self.on_change(key)


class ThemeCard(ScaledCanvas):
    """Clickable preview of one theme: a tiny mock of the window in that theme's look."""
    W, H = 170, 96

    def __init__(self, parent, name, selected, on_click, parent_bg):
        super().__init__(parent, width=self.W, height=self.H, bg=parent_bg,
                         highlightthickness=0, bd=0, cursor="hand2")
        self.name, self.selected, self.on_click = name, selected, on_click
        self.P = build_palette(name)
        self.hover = False
        self.bind("<Enter>", lambda _e: self.set_hover(True))
        self.bind("<Leave>", lambda _e: self.set_hover(False))
        self.bind("<Button-1>", lambda _e: self.on_click(self.name))
        self.draw()

    def set_hover(self, on):
        self.hover = on
        self.draw()

    def draw(self):
        P, W, H = self.P, self.W, self.H
        self.delete("all")
        if self.selected:
            line, lw = P["ACCENT"], 2
        elif self.hover:
            line, lw = P["FIELD_EDGE_HOVER"], 2
        else:
            line, lw = P["FIELD_EDGE"], 1
        rounded_rect(self, 1, 1, W - 1, H - 1, min(P["R_TILE"] + 2, 14),
                     fill=P["BG"], outline=line, width=lw)
        cr = min(P["R_TILE"] // 2, 6)
        # mini card: title bars + a status pill
        rounded_rect(self, 10, 10, W - 10, 40, cr, fill=P["CARD"],
                     outline=P["BORDER"] if P["CARD_BW"] else "")
        rounded_rect(self, 18, 18, 66, 24, 2, fill=P["TEXT"], outline="")
        rounded_rect(self, 18, 28, 48, 32, 2, fill=P["SUB"], outline="")
        pill_r = 7 if P["R_PILL"] is None else min(P["R_PILL"], 7)
        rounded_rect(self, W - 54, 18, W - 18, 32, pill_r, fill=P["ACCENT_BG"], outline="")
        self.create_oval(W - 48, 22, W - 42, 28, fill=P["ACCENT"], outline="")
        # three mini tiles, the first one "active"
        tw = (W - 20 - 12) / 3
        for i in range(3):
            x1 = 10 + i * (tw + 6)
            if i == 0:
                rounded_rect(self, x1, 48, x1 + tw, 64, cr, fill=P["ACCENT_BG"],
                             outline=P["ACCENT_LINE"], width=1)
            else:
                rounded_rect(self, x1, 48, x1 + tw, 64, cr, fill=P["FIELD"],
                             outline=P["FIELD_EDGE"], width=1)
        # name (in the theme's own font) + a tick when selected
        self.create_text(12, H - 16, text=self.name, fill=P["TEXT"], anchor="w",
                         font=(P["FONT"], 9, "bold"))
        if self.selected:
            self.create_oval(W - 25, H - 23, W - 11, H - 9, fill=P["ACCENT"], outline="")
            self.create_text(W - 18, H - 16, text="\u2713", fill="#ffffff",
                             font=("Segoe UI", 8, "bold"))
        else:
            self.create_oval(W - 20, H - 20, W - 12, H - 12, fill=P["ACCENT"], outline="")
