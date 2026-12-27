"""ymir: ui.guide."""
from tkinter import ttk
import os
import re
import tkinter as tk

from ymir.config import GUIDE_FOLDER, GUIDE_NAMES, ICON_FILE
from ymir.paths import asset_path, guide_path
from ymir.ui.editor.block_icons import block_icon, draw_block_icon
from ymir.ui.markdown import MarkdownView
from ymir.ui.scaling import S


class TabButton(tk.Frame):
    """A tab: icon + name, a highlighted pill and an accent line under it when active."""

    def __init__(self, parent, text, icon, command, bg=None):
        from ymir.ui.app import window
        self.base = bg or window.App.BG
        super().__init__(parent, bg=self.base, cursor="hand2")
        self.icon, self.on, self.hot = icon, False, False
        self.body = tk.Frame(self, bg=self.base)
        self.body.pack(side="top", fill="both", expand=True)
        self.row = tk.Frame(self.body, bg=self.base)
        self.row.pack(expand=True, padx=S(16), pady=S(8))
        self.cv = block_icon(self.row, icon, 18, window.App.SUB, self.base)
        self.cv.pack(side="left")
        self.lbl = tk.Label(self.row, text=text, font=(window.App.FONT, 10, "bold"), bg=self.base,
                            fg=window.App.SUB, padx=S(7))
        self.lbl.pack(side="left")
        self.line = tk.Frame(self, bg=self.base, height=S(3))
        self.line.pack(side="bottom", fill="x")
        for w in (self, self.body, self.row, self.cv, self.lbl):
            w.configure(cursor="hand2")
            w.bind("<Button-1>", lambda _e: command())
            w.bind("<Enter>", lambda _e: self._hover(True))
            w.bind("<Leave>", lambda _e: self._hover(False))
        self.paint()

    def _hover(self, on):
        self.hot = on
        self.paint()

    def set_active(self, on):
        self.on = on
        self.paint()

    def paint(self):
        from ymir.ui.app import window
        bg = window.App.ACCENT_BG if self.on else (window.App.FIELD_HOVER if self.hot else self.base)
        fg = window.App.ACCENT_TEXT if self.on else (window.App.TEXT if self.hot else window.App.SUB)
        for w in (self.body, self.row, self.lbl):
            w.configure(bg=bg)
        self.lbl.configure(fg=fg)
        self.cv.configure(bg=bg)
        draw_block_icon(self.cv, self.icon, 18, fg)
        self.line.configure(bg=window.App.ACCENT if self.on else self.base)


class GuideWindow(MarkdownView, tk.Toplevel):
    """Guide: shows guides/<name>.md (or build_<name>.md) of the picked config (Blood Awakening ->
    build_blood.md, Discord -> webhook.md, see GUIDE_NAMES). No tabs, just the one page.
    Markdown: # headings, **bold**, *italic*, `code`, ``` blocks, - / 1. lists, > quotes, ---, [links](url)
    (blue), | tables | (header row + --- separator row, :--- / :---: / ---: for alignment),
    and pictures on their own line: ![text](images/pic.png) - the path is inside the guides folder
    (png / jpg / webp / bmp), or a web address: ![text](https://site/pic.png) - downloaded once and
    cached. Big pictures are shrunk to fit the window width."""

    def __init__(self, settings_win, family, owner=None, geo=None):
        from ymir.ui import animation
        from ymir.ui.app import window
        from ymir.ui import navigation
        from ymir.ui import titlebar
        super().__init__(owner or settings_win)
        animation.prepare_window(self)
        self.sw = settings_win
        self.owner = owner or settings_win      # the macro editor, for its Help window
        self.family = family
        self.folder = None          # set while a macro's own guide is shown
        self.title(self.window_title())
        try:
            self.iconbitmap(asset_path(ICON_FILE))
        except (tk.TclError, OSError):
            pass
        self.configure(bg=window.App.BG)
        self.transient(self.owner)
        self.attributes("-topmost", True)
        self.minsize(S(460), S(400))
        self.protocol("WM_DELETE_WINDOW", lambda: animation.fade_close(self))

        wrap = tk.Frame(self, bg=window.App.CARD, highlightbackground=window.App.BORDER,
                        highlightthickness=window.App.CARD_BW)
        wrap.pack(side="top", fill="both", expand=True, padx=S(18), pady=S(16))
        self.text = tk.Text(wrap, bg=window.App.CARD, fg=window.App.TEXT, font=(window.App.FONT, 10), wrap="word",
                            relief="flat", bd=0, padx=S(16), pady=S(12), cursor="arrow",
                            highlightthickness=0, spacing1=2, spacing3=2)
        scroll = ttk.Scrollbar(wrap, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        self.init_view()
        self.text.bind("<Configure>", lambda _e: self.on_resize(), add="+")
        self.text.bind("<Key>", lambda e: "break" if e.state & 4 == 0 else None)   # read-only
        self.bind("<MouseWheel>", lambda e: self.text.yview_scroll(-1 if e.delta > 0 else 1, "units"))

        self.geometry(geo or f"{S(560)}x{S(640)}+{settings_win.winfo_x() + 40}+{settings_win.winfo_y() + 40}")
        animation.remember_window(self, "help" if family.endswith(" help") else "guide")
        self.load()
        titlebar.style_title_bar(self, window.App.BG)
        navigation.nav_attach(self, "help" if family.endswith(" help") else "guide", settings_win.app)
        animation.reveal_window(self)
        self.lift()
        self.focus_force()

    def show_pack(self, folder, name):
        self.folder = folder
        self.title(f"ymir - guide - {name}")
        self.load()

    def window_title(self):
        if self.family.endswith(" help"):
            return "ymir - help"
        return f"ymir - guide - {self.family}"

    def set_family(self, family):
        self.folder = None
        self.family = family
        self.title(self.window_title())
        self.load()

    def load(self):
        name = GUIDE_NAMES.get(self.family, re.sub(r"\W+", "_", self.family.lower()))
        fname = f"build_{name}.md"
        if not os.path.exists(guide_path(fname)):
            fname = f"{name}.md"
        try:
            path = os.path.join(self.folder, "guide.md") if self.folder else guide_path(fname)
            with open(path, "r", encoding="utf-8-sig") as fh:
                md = fh.read()
        except (OSError, UnicodeDecodeError):
            md = None
        t = self.text
        t.configure(state="normal")
        for d in self.dividers:
            d.destroy()
        self.dividers = []
        for tb in self.tables:
            tb.destroy()
        self.tables = []
        self.photos = []
        self.has_images = False
        t.delete("1.0", "end")
        self.div_end = "1.0"
        if md is None:
            t.insert("end", f"Nothing here yet.\n", "h3")
            t.insert("end", f"Add {GUIDE_FOLDER}/{fname} next to the macro and it shows up here.", "dim")
        else:
            self.render(md)
        t.configure(state="disabled")
        t.yview_moveto(0)


class HelpWindow(GuideWindow):
    """The macro editor's Help: two tabs (Script / Blocks), each showing its own markdown file
    (guides/syntax_script.md, guides/syntax_blocks.md)."""
    TABS = (("Script help", "Script", "tab_script"), ("Block help", "Blocks", "tab_blocks"))

    def __init__(self, settings_win, family, owner, geo=None):
        from ymir.ui.app import window
        super().__init__(settings_win, family, owner, geo)
        bar = tk.Frame(self, bg=window.App.BG)
        bar.pack(side="top", fill="x", padx=S(18), pady=(S(14), 0), before=self.text.master)
        self.tab_btns = {}
        for i, (fam, label, icon) in enumerate(self.TABS):
            bar.columnconfigure(i, weight=1, uniform="helptab")        # both tabs share the width
            b = TabButton(bar, label, icon, lambda f=fam: self.set_family(f))
            b.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 4, 0))
            self.tab_btns[fam] = b
        self.paint_tabs()

    def paint_tabs(self):
        for fam, b in getattr(self, "tab_btns", {}).items():
            b.set_active(fam == self.family)

    def set_family(self, family):
        super().set_family(family)
        self.paint_tabs()


class GuidePreview(MarkdownView, tk.Frame):
    """Live preview of the guide being written in the macro editor."""

    def __init__(self, parent, source, folders):
        from ymir.ui.app import window
        super().__init__(parent, bg=window.App.CARD, highlightbackground=window.App.BORDER,
                         highlightthickness=window.App.CARD_BW)
        self.source = source        # () -> the markdown in the editor
        self.folders = folders      # () -> folders that can hold its pictures, first match wins
        self.folder = None
        self.text = tk.Text(self, bg=window.App.CARD, fg=window.App.TEXT, font=(window.App.FONT, 10), wrap="word",
                            relief="flat", bd=0, padx=S(16), pady=S(12), cursor="arrow", width=1,
                            highlightthickness=0, spacing1=2, spacing3=2)
        scroll = ttk.Scrollbar(self, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        self.init_view()
        self.text.configure(state="disabled")
        self.text.bind("<Configure>", lambda _e: self.on_resize(), add="+")

    def image_path(self, rel):
        first = None
        for folder in self.folders():
            self.folder = folder
            path = super().image_path(rel)
            first = first or path
            if path and os.path.isfile(path):
                return path
        return first

    def load(self):
        md = self.source()
        self.folder = self.folders()[0]
        t = self.text
        top = t.yview()[0]
        t.configure(state="normal")
        for w in self.dividers + self.tables:
            w.destroy()
        self.dividers, self.tables, self.photos = [], [], []
        self.has_images = False
        t.delete("1.0", "end")
        for tag in t.tag_names():
            if re.fullmatch(r"link\d+", tag):
                t.tag_delete(tag)
        self.div_end = "1.0"
        if md.strip():
            self.render(md)
        else:
            t.insert("end", "Nothing to preview yet.\n", "h3")
            t.insert("end", "Write on the left, or press 'Template'.", "dim")
        t.configure(state="disabled")
        t.update_idletasks()
        self.fit_dividers()
        t.yview_moveto(top)
