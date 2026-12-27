"""ymir: ui.changelog."""
from tkinter import ttk
import tkinter as tk

from ymir.config import ICON_FILE
from ymir.docs import changelog_text
from ymir.paths import asset_path
from ymir.ui.scaling import S


class ChangelogWindow(tk.Toplevel):
    """Settings footer > Changelog: change.md in a scrollable, read-only window (# / ## / ###
    headings and - bullets are styled, # and ## get a ridge line under them, **bold** and `code`
    marks are dropped)."""

    def __init__(self, app):
        from ymir.ui import animation
        from ymir.ui.app import window
        from ymir.ui import navigation
        from ymir.ui import titlebar
        super().__init__(app.root)
        animation.prepare_window(self)
        self.title("ymir - changelog")
        try:
            self.iconbitmap(asset_path(ICON_FILE))
        except (tk.TclError, OSError):
            pass
        self.configure(bg=window.App.BG)
        self.transient(app.root)
        self.attributes("-topmost", True)
        self.minsize(S(380), S(300))
        self.protocol("WM_DELETE_WINDOW", lambda: animation.fade_close(self))

        tk.Label(self, text="Changelog", font=(window.App.FONT, 13, "bold"), fg=window.App.TEXT, bg=window.App.BG,
                 anchor="w").pack(side="top", fill="x", padx=S(18), pady=(S(14), S(8)))
        wrap = tk.Frame(self, bg=window.App.BG)
        wrap.pack(side="top", fill="both", expand=True, padx=(S(18), S(8)), pady=(0, S(14)))
        self.text = tk.Text(wrap, wrap="word", bg=window.App.LOGBG, fg=window.App.TEXT, relief="flat",
                            font=(window.App.FONT, 10), padx=S(14), pady=S(10), bd=0, highlightthickness=1,
                            highlightbackground=window.App.BORDER, cursor="arrow", spacing3=2)
        sb = ttk.Scrollbar(wrap, command=self.text.yview)
        self.text.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        self.text.tag_configure("h1", font=(window.App.FONT, 15, "bold"), foreground=window.App.TEXT,
                                spacing1=4, spacing3=6)
        self.text.tag_configure("h2", font=(window.App.FONT, 12, "bold"), foreground=window.App.ACCENT_TEXT,
                                spacing1=12, spacing3=4)
        self.text.tag_configure("h3", font=(window.App.FONT, 10, "bold"), foreground=window.App.TEXT,
                                spacing1=8, spacing3=2)
        self.text.tag_configure("bullet", lmargin1=14, lmargin2=30)
        self.text.tag_configure("rule", font=(window.App.FONT, 2), spacing1=0, spacing3=6)
        self.rules = []          # the ridges under # and ## headings (resized with the window)
        self.text.bind("<Configure>", self._fit_rules)
        self.render(changelog_text())
        self.text.configure(state="disabled")

        x, y = app.root.winfo_x() + 30, app.root.winfo_y() + 30
        self.geometry(f"{S(520)}x{min(S(560), self.winfo_screenheight() - 80)}+{x}+{y}")
        animation.remember_window(self, "changelog")
        titlebar.style_title_bar(self, window.App.BG)
        navigation.nav_attach(self, "changelog", app)
        animation.reveal_window(self)
        self.lift()
        self.focus_force()

    def _fit_rules(self, _e=None):
        width = max(40, self.text.winfo_width() - 2 * 14 - 8)
        for rule in self.rules:
            rule.configure(width=width)

    def _add_rule(self, color):
        """A thin line under a heading (like on GitHub)."""
        rule = tk.Frame(self.text, bg=color, height=S(1), width=S(400))
        start = self.text.index("end-1c")
        self.text.window_create("end-1c", window=rule)
        self.text.insert("end-1c", "\n")
        self.text.tag_add("rule", start, "end-1c")
        self.rules.append(rule)

    def render(self, md):
        from ymir.ui.app import window
        for raw in md.replace("\r\n", "\n").split("\n"):
            line = raw.rstrip()
            tag = ""
            if line.startswith("### "):
                tag, line = "h3", line[4:]
            elif line.startswith("## "):
                tag, line = "h2", line[3:]
            elif line.startswith("# "):
                tag, line = "h1", line[2:]
            elif line.lstrip().startswith(("- ", "* ")):
                tag, line = "bullet", "\u2022  " + line.lstrip()[2:]
            line = line.replace("**", "").replace("`", "")
            self.text.insert("end", line + "\n", tag)
            if tag == "h1":
                self._add_rule(window.App.FIELD_EDGE)
            elif tag == "h2":
                self._add_rule(window.App.BORDER)
