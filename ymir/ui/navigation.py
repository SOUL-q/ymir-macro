"""ymir: ui.navigation."""
from tkinter import font as tkfont
import tkinter as tk

from ymir.preferences import settings
from ymir.ui.animation import _win_pos, fade_close
from ymir.ui.app.window import App
from ymir.ui.icons import rounded_rect
from ymir.ui.scaling import S, ScaledCanvas, unS
from ymir.ui.titlebar import retitle_window
from ymir.ui import scaling


# ---- "Less windows": sub windows replace the one that opened them ---------------------------
_nav = {"stack": [], "app": None}      # [(window, label)]: settings > reconnect > images ...


def less_windows_on():
    """Settings > UI > Less windows (on by default)."""
    return bool(settings.get("less_windows", True))


def _nav_alive(win):
    try:
        return bool(win.winfo_exists())
    except tk.TclError:
        return False


def _nav_request_close(win):
    """Close a window the way its own X button does (so unsaved-changes prompts etc. still run)."""
    try:
        win._nav_xy = _win_pos(win) or getattr(win, "_nav_xy", None)
        cmd = win.protocol("WM_DELETE_WINDOW")
        if cmd:
            win.tk.call(cmd)
        else:
            fade_close(win)
    except tk.TclError:
        pass


def nav_back(win):
    _nav_request_close(win)


def nav_jump(win, idx):
    """Breadcrumb click: go back up to level idx, closing everything above it."""
    st = _nav["stack"]
    above = [w for w, _l in st[idx + 1:]]
    for w in above[:-1]:
        w._nav_quiet = True                 # these are closed too: do not flash them on the way
    for w in reversed(above):
        _nav_request_close(w)
    app = _nav.get("app")
    if app is not None:
        def clear():
            for w in above:
                if _nav_alive(w):
                    w._nav_quiet = False
        app.root.after(700, clear)


def _nav_pop(win):
    """A sub window is gone: show the one underneath again, where this one was."""
    st = _nav["stack"]
    idx = next((i for i, e in enumerate(st) if e[0] is win), -1)
    if idx < 0:
        return
    was_top = idx == len(st) - 1
    st.pop(idx)
    if not was_top or not st:
        return
    parent = st[-1][0]
    if getattr(parent, "_nav_quiet", False) or not _nav_alive(parent):
        return
    xy = getattr(win, "_nav_xy", None)
    try:
        if xy and not getattr(parent, "_has_spot", False):   # it keeps its own place
            parent.geometry(f"+{xy[0]}+{xy[1]}")
        parent.deiconify()
        retitle_window(parent)
        parent.attributes("-topmost", True)
        parent.lift()
        parent.focus_force()
    except tk.TclError:
        pass
    app = _nav.get("app")
    if app is not None:
        app.keep_settings_on_top()


class NavBackButton(ScaledCanvas):
    """The big rounded "< Back" button: accent coloured, the arrow slides left on hover."""
    H = 34

    def __init__(self, parent, command):
        self.font = tkfont.Font(family=App.FONT, size=10, weight="bold")
        self.tw = unS(self.font.measure("Back"))
        self.w = 18 + 14 + 8 + self.tw + 18
        super().__init__(parent, width=self.w, height=self.H, bg=App.BG, highlightthickness=0,
                         bd=0, cursor="hand2")
        self.command = command
        self.state = "normal"
        self.draw()
        self.bind("<Enter>", lambda _e: self.set_state("hover"))
        self.bind("<Leave>", lambda _e: self.set_state("normal"))
        self.bind("<ButtonPress-1>", lambda _e: self.set_state("down"))
        self.bind("<ButtonRelease-1>", self.on_release)

    def set_state(self, state):
        if state != self.state:
            self.state = state
            self.draw()

    def on_release(self, e):
        inside = 0 <= e.x <= self.w and 0 <= e.y <= self.H
        self.set_state("hover" if inside else "normal")
        if inside:
            self.command()

    def draw(self):
        self.delete("all")
        look = {"normal": (App.ACCENT_BG, App.ACCENT_LINE, App.ACCENT_TEXT),
                "hover": (App.ACCENT_BG_HOVER, App.ACCENT, App.TEXT),
                "down": (App.ACCENT, App.ACCENT, "#ffffff")}[self.state]
        fill, line, fg = look
        rounded_rect(self, 1, 1, self.w - 1, self.H - 1,
                     min(App.R_TILE, self.H // 2) if App.R_TILE else 8,
                     fill=fill, outline=line, width=1)
        cy = self.H / 2
        ax = 17 - (3 if self.state != "normal" else 0)          # the arrow glides left on hover
        self.create_line(ax + 7, cy - 6, ax, cy, ax + 7, cy + 6, fill=fg, width=2.4,
                         capstyle="round", joinstyle="round")
        self.create_line(ax + 1, cy, ax + 14, cy, fill=fg, width=2.4, capstyle="round")
        self.create_text(18 + 14 + 8, cy, text="Back", anchor="w", fill=fg, font=self.font)


class NavCrumbs(ScaledCanvas):
    """The path next to the Back button: settings > reconnect > images. Earlier steps are
    clickable (they jump back there), the current one is bold. Long paths shorten with an ellipsis."""
    H = 34

    def __init__(self, parent, labels, on_jump):
        super().__init__(parent, height=self.H, bg=App.BG, highlightthickness=0, bd=0)
        self.labels, self.on_jump = labels, on_jump
        self.norm = tkfont.Font(family=App.FONT, size=10)
        self.bold = tkfont.Font(family=App.FONT, size=10, weight="bold")
        self.under = tkfont.Font(family=App.FONT, size=10, underline=True)
        self.bind("<Configure>", lambda e: self.draw(e.width))

    def draw(self, width):
        self.delete("all")
        rounded_rect(self, 1, 1, width - 1, self.H - 1, min(App.R_TILE, 12) if App.R_TILE else 8,
                     fill=App.CARD, outline=App.BORDER, width=1)
        n = len(self.labels)
        shown = list(range(n))
        pad, sep = 14, 22

        def total(idx):
            t = 2 * pad
            for k, i in enumerate(idx):
                t += (1 / scaling.UI_SCALE) * (self.bold if i == n - 1 else self.norm).measure(
                    "\u2026" if i < 0 else self.labels[i]) + (sep if k else 0)
            return t
        while total(shown) > width and len([i for i in shown if i >= 0]) > 2:
            first_real = next(k for k, i in enumerate(shown) if i > 0)
            shown[first_real] = -1                      # becomes the "..." step
            while len(shown) > first_real + 1 and shown[first_real + 1] == -1:
                shown.pop(first_real + 1)
            if total(shown) <= width:
                break
            real = [k for k, i in enumerate(shown) if i > 0 and i < n - 1]
            if not real:
                break
        x, cy = pad, self.H / 2
        for k, i in enumerate(shown):
            if k:
                self.create_text(x + sep / 2, cy, text="\u203a", fill=App.SUB, font=self.bold)
                x += sep
            last = i == n - 1
            text = "\u2026" if i < 0 else self.labels[i]
            fnt = self.bold if last else self.norm
            if last:
                self.create_oval(x - 1, cy - 3, x + 5, cy + 3, fill=App.ACCENT, outline="")
                x += 11
            tid = self.create_text(x, cy, text=text, anchor="w", fill=App.TEXT if last else App.SUB,
                                   font=fnt)
            x += fnt.measure(text) / scaling.UI_SCALE
            if not last and i >= 0:
                self.tag_bind(tid, "<Enter>", lambda _e, t=tid: (
                    self.itemconfigure(t, fill=App.TEXT, font=self.under),
                    self.configure(cursor="hand2")))
                self.tag_bind(tid, "<Leave>", lambda _e, t=tid: (
                    self.itemconfigure(t, fill=App.SUB, font=self.norm),
                    self.configure(cursor="")))
                self.tag_bind(tid, "<Button-1>", lambda _e, j=i: self.on_jump(j))


def nav_attach(child, label, app):
    """Call at the end of a sub window's __init__, right before reveal_window(). With Less windows
    on: the window that opened it is hidden, this one takes its place and gets a
    "< Back   settings / macros / pictures" bar. Off: nothing happens (the old way)."""
    if not less_windows_on():
        return
    st = _nav["stack"]
    st[:] = [e for e in st if _nav_alive(e[0])]
    sw = app.settings_win
    if not st:
        if sw is None or not _nav_alive(sw) or child is sw:
            return                          # not opened from Settings (e.g. changelog from the main window)
        st.append((sw, "settings"))
    _nav["app"] = app
    parent = st[-1][0]
    pos = None if getattr(child, "_has_spot", False) else _win_pos(parent)
    st.append((child, label))
    child._nav_xy = pos
    try:
        child.transient(app.root)           # a hidden owner would hide a transient window with it
        if pos:
            x = pos[0]
            y = max(0, min(pos[1], child.winfo_screenheight() - 160))
            child.geometry(f"+{x}+{y}")
    except tk.TclError:
        pass

    head = tk.Frame(child, bg=App.BG)
    slaves = child.pack_slaves()
    if slaves:
        head.pack(side="top", fill="x", before=slaves[0])
    else:
        head.pack(side="top", fill="x")
    row = tk.Frame(head, bg=App.BG)
    row.pack(fill="x", padx=S(18), pady=(S(12), S(10)))
    NavBackButton(row, lambda: nav_back(child)).pack(side="left")
    crumbs = NavCrumbs(row, [lab for _w, lab in st],
                       lambda k: nav_jump(child, k))
    crumbs.pack(side="left", fill="x", expand=True, padx=(S(10), 0))
    tk.Frame(head, bg=App.BORDER, height=S(1)).pack(fill="x", padx=S(18))   # thin divider under the bar
    child.bind("<Alt-Left>", lambda _e: nav_back(child), add="+")
    if getattr(child, "_size", None):
        child.update_idletasks()
        w, h = child._size
        if child.winfo_reqheight() > h:
            child.geometry(f"{w}x{min(child.winfo_reqheight(), child.winfo_screenheight() - 80)}")

    def moved(e):
        if e.widget is child:
            child._nav_xy = _win_pos(child) or child._nav_xy
    child.bind("<Configure>", moved, add="+")
    child.bind("<Destroy>", lambda e: _nav_pop(child) if e.widget is child else None, add="+")
    try:
        parent.withdraw()
    except tk.TclError:
        pass
