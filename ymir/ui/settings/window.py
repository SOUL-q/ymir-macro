"""ymir: ui.settings.window."""
from tkinter import ttk
import tkinter as tk
import webbrowser

from ymir.config import ICON_FILE, MAX_GRAPH_HOURS
from ymir.discord.bot import bot_restart
from ymir.discord.webhook import bot_ready, webhook_url
from ymir.macros.files import family_valid
from ymir.paths import asset_path
from ymir.preferences import settings
from ymir.stats_store import save_stats
from ymir.themes import ANIM_SPEEDS
from ymir.ui.asset_window import AssetOverrideWindow
from ymir.ui.guide import GuideWindow
from ymir.ui.icons import DISCORD_MASK_B64, DISCORD_URL, GITHUB_URL, PATREON_URL, tinted_icon
from ymir.ui.scaling import S, icon_scale
from ymir.ui.settings.credits_tab import CreditsTab
from ymir.ui.settings.customize_tab import CustomizeTab
from ymir.ui.settings.discord_tab import DiscordTab
from ymir.ui.settings.fisch_tab import FischTab
from ymir.ui.settings.keys_tab import KeysTab
from ymir.ui.settings.macros_tab import MacrosTab
from ymir.ui.settings.themes_tab import ThemesTab


class SettingsWindow(KeysTab,
        DiscordTab,
        MacrosTab,
        FischTab,
        CreditsTab,
        ThemesTab,
        CustomizeTab,
        tk.Toplevel):
    """Settings: Keybinds / Macros / Discord / UI. Every change is saved right away
    (into the same json as the stats)."""

    TABS = (("family", "Macros"), ("keys", "Keybinds"), ("discord", "Discord"), ("themes", "UI"),
            ("credits", "Credits"))

    UID_HELP = ("Discord > Settings > Advanced > Developer Mode on, then right-click "
                "your name > Copy User ID.")

    def __init__(self, app):
        from ymir.ui import animation
        from ymir.ui.app import window
        from ymir.ui import titlebar
        super().__init__(app.root)
        animation.prepare_window(self)    # build everything hidden, then show it once - no flicker
        self.app = app
        self.capturing = None       # bind id waiting for a key press
        self.capture_hook = None
        self.save_job = None
        self.say_job = None
        self.key_buttons = {}
        self.pages = {}
        self.tab_widgets = {}

        self.title("ymir - settings")
        try:
            self.iconbitmap(asset_path(ICON_FILE))
        except (tk.TclError, OSError):
            pass
        self.resizable(True, True)
        self.minsize(S(420), S(380))
        self.wrap_w = S(353)                   # wraplength of the notes / hints (follows the width)
        self.transient(app.root)             # owned by the main window = always drawn above it
        self.attributes("-topmost", True)    # settings always stays above everything
        self.protocol("WM_DELETE_WINDOW", self.close)

        self.build_ui("family")
        self.update_idletasks()
        x, y = app.root.winfo_x() + 40, app.root.winfo_y() + 40
        h = min(self.winfo_reqheight(), max(S(380), self.winfo_screenheight() - S(120)))
        self.geometry(f"{S(460)}x{h}+{x}+{max(0, min(y, self.winfo_screenheight() - h - 60))}")
        animation.remember_window(self, "settings")       # the pages scroll, so the height is kept too
        titlebar.style_title_bar(self, window.App.BG)
        animation.reveal_window(self)
        self.lift()
        self.attributes("-topmost", True)
        self.focus_force()

    def build_ui(self, tab):
        """(Re)build every widget - on open, and again when the theme changes."""
        from ymir.ui.app import window
        self.cancel_capture()
        for child in self.winfo_children():
            if isinstance(child, (AssetOverrideWindow, GuideWindow)):
                continue
            child.destroy()
        self.key_buttons, self.pages, self.tab_widgets = {}, {}, {}
        self.configure(bg=window.App.BG)
        self.build_tab_bar()
        # footer first, so it always stays visible when the window is made small
        foot = tk.Frame(self, bg=window.App.BG)
        foot.pack(side="bottom", fill="x", padx=S(22), pady=(S(4), S(14)))
        # the pages sit in a scrollable area: the window can be resized, a scrollbar shows when
        # the content no longer fits
        body = tk.Frame(self, bg=window.App.BG)
        body.pack(side="top", fill="both", expand=True, padx=(S(18), S(4)))
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(body, bg=window.App.BG, highlightthickness=0, bd=0)
        self.vscroll = ttk.Scrollbar(body, orient="vertical", command=self.canvas.yview)
        # the scrollbar's column keeps its width even while the bar is hidden: the pages then
        # keep the same width on every tab, so switching tabs never re-wraps / jumps the text
        body.columnconfigure(1, minsize=max(12, self.vscroll.winfo_reqwidth()))
        self.canvas.configure(yscrollcommand=self.vscroll.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.vscroll.grid(row=0, column=1, sticky="ns")
        inner = tk.Frame(self.canvas, bg=window.App.BG)
        self.inner_id = self.canvas.create_window((0, 0), window=inner, anchor="nw")
        inner.columnconfigure(0, weight=1)
        inner.rowconfigure(0, weight=1)
        inner.bind("<Configure>", lambda _e: self.on_size())
        self.canvas.bind("<Configure>", lambda e: self.on_size(e.width))
        self.bind("<MouseWheel>", self.on_wheel)
        for key, _text in self.TABS:    # all pages sit on top of each other, one is raised
            page = tk.Frame(inner, bg=window.App.BG)
            page.grid(row=0, column=0, sticky="nsew")
            self.pages[key] = page
        self.build_keys(self.pages["keys"])
        self.build_discord(self.pages["discord"])
        self.build_family(self.pages["family"])
        self.build_themes(self.pages["themes"])
        self.build_credits(self.pages["credits"])
        self.update_idletasks()
        # opens tall enough to show the whole Macros tab (capped to the screen in __init__);
        # a taller page on another tab is reached by scrolling
        try:
            shown = self.pages["family"].winfo_reqheight()
        except (KeyError, tk.TclError):
            shown = inner.winfo_reqheight()
        self.canvas.configure(height=shown)

        # footer: the status line on the left, Changelog + GitHub on the right
        self.status = tk.Label(foot, text="", font=(window.App.FONT, 9), fg=window.App.SUB, bg=window.App.BG,
                               anchor="w", wraplength=S(170), justify="left")
        self.status.pack(side="left", fill="x", expand=True)
        links = tk.Frame(foot, bg=window.App.BG)
        links.pack(side="right")
        px = max(14, round(16 * icon_scale(self)))
        pat = tk.Label(links, text="\u2665 Patreon", font=(window.App.FONT, 9, "bold"), fg="#ff7a66",
                       bg=window.App.BG, cursor="hand2")
        pat.pack(side="left", padx=(0, S(16)))
        pat.bind("<Button-1>", lambda _e: webbrowser.open(PATREON_URL))
        pat.bind("<Enter>", lambda _e: pat.configure(fg="#ffb3a6"))
        pat.bind("<Leave>", lambda _e: pat.configure(fg="#ff7a66"))
        self.dc_dim = tinted_icon(window.App.SUB, px, DISCORD_MASK_B64)
        self.dc_hi = tinted_icon(window.App.TEXT, px, DISCORD_MASK_B64)
        if self.dc_dim is not None and self.dc_hi is not None:
            dc = tk.Label(links, image=self.dc_dim, bg=window.App.BG, bd=0, cursor="hand2")
            dc.bind("<Enter>", lambda _e: dc.configure(image=self.dc_hi))
            dc.bind("<Leave>", lambda _e: dc.configure(image=self.dc_dim))
        else:
            dc = tk.Label(links, text="Discord", font=(window.App.FONT, 9), fg=window.App.SUB,
                          bg=window.App.BG, cursor="hand2")
            dc.bind("<Enter>", lambda _e: dc.configure(fg=window.App.TEXT))
            dc.bind("<Leave>", lambda _e: dc.configure(fg=window.App.SUB))
        dc.pack(side="left", padx=(0, S(16)))
        dc.bind("<Button-1>", lambda _e: webbrowser.open(DISCORD_URL))
        chg = tk.Label(links, text="\u2630  Changelog", font=(window.App.FONT, 9), fg=window.App.SUB,
                       bg=window.App.BG, cursor="hand2")
        chg.pack(side="left")
        chg.bind("<Button-1>", lambda _e: self.app.open_changelog())
        chg.bind("<Enter>", lambda _e: chg.configure(fg=window.App.TEXT))
        chg.bind("<Leave>", lambda _e: chg.configure(fg=window.App.SUB))
        # GitHub icon (opens the author's page); dim normally, bright on hover
        self.gh_dim, self.gh_hi = tinted_icon(window.App.SUB, px), tinted_icon(window.App.TEXT, px)
        if self.gh_dim is not None and self.gh_hi is not None:
            gh = tk.Label(links, image=self.gh_dim, bg=window.App.BG, bd=0, cursor="hand2")
            gh.bind("<Enter>", lambda _e: gh.configure(image=self.gh_hi))
            gh.bind("<Leave>", lambda _e: gh.configure(image=self.gh_dim))
        else:
            gh = tk.Label(links, text="GitHub", font=(window.App.FONT, 9), fg=window.App.SUB, bg=window.App.BG,
                          cursor="hand2")
            gh.bind("<Enter>", lambda _e: gh.configure(fg=window.App.TEXT))
            gh.bind("<Leave>", lambda _e: gh.configure(fg=window.App.SUB))
        gh.pack(side="left", padx=(S(16), 0))
        gh.bind("<Button-1>", lambda _e: webbrowser.open(GITHUB_URL))
        self.show_tab(tab)

    def on_size(self, width=None):
        """Keep the pages as wide as the window, wrap the notes to it, show the scrollbar only if needed."""
        try:
            inner = self.canvas.nametowidget(self.canvas.itemcget(self.inner_id, "window"))
            if width is not None:
                self.canvas.itemconfigure(self.inner_id, width=width)
                wrap = max(S(200), width - S(34))
                if wrap != self.wrap_w:
                    self.wrap_w = wrap
                    self.rewrap(inner)
            page = self.pages.get(getattr(self, "cur_tab", None))
            need = page.winfo_reqheight() if page is not None else inner.winfo_reqheight()
            self.canvas.configure(scrollregion=(0, 0, 1, need))
            if need > self.canvas.winfo_height() > 1:
                self.vscroll.grid()
            else:
                self.vscroll.grid_remove()
                self.canvas.yview_moveto(0)
        except tk.TclError:
            pass

    def rewrap(self, widget):
        for w in widget.winfo_children():
            if isinstance(w, tk.Label) and int(w.cget("wraplength") or 0) > 0:
                w.configure(wraplength=self.wrap_w)
            self.rewrap(w)

    def on_wheel(self, e):
        if self.vscroll.winfo_ismapped():
            self.canvas.yview_scroll(-1 if e.delta > 0 else 1, "units")

    def retheme(self, tab):
        """The theme changed: rebuild this window in the new look (same place, same size)."""
        from ymir.ui.app import window
        from ymir.ui import animation
        from ymir.ui import titlebar
        self.commit()
        old_w, old_h = self.winfo_width(), self.winfo_height()
        try:
            self.attributes("-alpha", 0.0)      # rebuilt unseen
        except tk.TclError:
            pass
        self.build_ui(tab)
        self.update_idletasks()
        # keep the size it had; it only grows if the new look really needs more room
        self.geometry(f"{max(old_w, self.winfo_reqwidth())}x{max(old_h, self.winfo_reqheight())}")
        titlebar.style_title_bar(self, window.App.BG)   # (this also lets Tk paint everything once, still unseen)
        try:
            self.attributes("-alpha", animation.SHOWN)
        except tk.TclError:
            pass
        self.app.keep_settings_on_top()

    # ----- look -----
    def setup_styles(self):
        pass    # nothing to style: the dropdown and theme cards are custom widgets

    def card(self, parent, title, note=None, hot=False, bar=True):
        """hot=True: a brighter, bigger title and note (for a card that must not be overlooked).
        bar=True: an accent mark beside the title and a line under the header."""
        from ymir.ui.app import window
        outer = tk.Frame(parent, bg=window.App.CARD, highlightbackground=window.App.BORDER,
                         highlightthickness=window.App.CARD_BW)
        outer.pack(fill="x", pady=S(6))
        inner = tk.Frame(outer, bg=window.App.CARD)
        inner.pack(fill="x", padx=S(16), pady=S(14))
        head = tk.Frame(inner, bg=window.App.CARD)
        head.pack(fill="x")
        if bar:                 # one accent mark as tall as the title and its note together
            tk.Frame(head, width=S(4), bg=window.App.ACCENT_LINE).pack(side="left", fill="y",
                                                                padx=(0, S(10)))
        words = tk.Frame(head, bg=window.App.CARD)
        words.pack(side="left", fill="x", expand=True)
        tk.Label(words, text=title, font=(window.App.FONT, 12, "bold"), fg=window.App.TEXT, bg=window.App.CARD,
                 anchor="w").pack(fill="x")
        if note:
            tk.Label(words, text=note, font=(window.App.FONT, 9), fg=window.App.TEXT if hot else window.App.SUB,
                     bg=window.App.CARD, anchor="w", justify="left",
                     wraplength=self.wrap_w - S(14)).pack(fill="x", pady=(S(2), 0))
        if bar:
            tk.Frame(inner, height=1, bg=window.App.BORDER).pack(fill="x", pady=(S(10), 0))
        tk.Frame(inner, height=S(8), bg=window.App.CARD).pack()

        def leave(e):           # moving onto a child also "leaves": check where the pointer is
            x, y = e.x_root - outer.winfo_rootx(), e.y_root - outer.winfo_rooty()
            if not (0 <= x < outer.winfo_width() and 0 <= y < outer.winfo_height()):
                outer.configure(highlightbackground=window.App.BORDER)

        outer.bind("<Enter>", lambda _e: outer.configure(highlightbackground=window.App.ACCENT_LINE))
        outer.bind("<Leave>", leave)
        return inner

    def divider(self, parent):
        from ymir.ui.app import window
        line = tk.Frame(parent, height=1, bg=window.App.BORDER)
        line.pack(fill="x", pady=(S(6), S(6)))
        return line

    def check(self, parent, text, var, command):
        from ymir.ui.app import window
        from ymir.ui import widgets
        return widgets.switch_row(parent, text, var, command, window.App.CARD, window.App.TEXT)

    def entry(self, parent, var, show=None):
        from ymir.ui.app import window
        e = tk.Entry(parent, textvariable=var, show=show, font=(window.App.FONT, 10),
                     bg=window.App.LOGBG, fg=window.App.TEXT, insertbackground=window.App.TEXT, relief="flat",
                     disabledbackground=window.App.DIS_FILL, disabledforeground=window.App.DIS_TEXT,
                     highlightthickness=1, highlightbackground=window.App.BORDER,
                     highlightcolor=window.App.ACCENT)
        e.pack(fill="x", ipady=S(5))
        return e

    def flat_button(self, parent, text, command):
        from ymir.ui.app import window
        b = tk.Label(parent, text=text, font=(window.App.FONT, 9, "bold"), fg=window.App.ACCENT_TEXT,
                     bg=window.App.ACCENT_BG, padx=S(14), pady=S(6), cursor="hand2",
                     highlightthickness=1, highlightbackground=window.App.ACCENT_BG,
                     highlightcolor=window.App.ACCENT_BG)
        b.bind("<ButtonPress-1>", lambda _e: b.configure(bg=window.App.ACCENT_LINE))
        b.bind("<ButtonRelease-1>", lambda _e: b.configure(bg=window.App.ACCENT_BG_HOVER))
        b.bind("<Button-1>", lambda _e: command())
        b.bind("<Enter>", lambda _e: b.configure(bg=window.App.ACCENT_BG_HOVER,
                                                 highlightbackground=window.App.ACCENT_LINE))
        b.bind("<Leave>", lambda _e: b.configure(bg=window.App.ACCENT_BG,
                                                 highlightbackground=window.App.ACCENT_BG))
        return b

    def hint(self, parent, text="", color=None):
        from ymir.ui.app import window
        lbl = tk.Label(parent, text=text, font=(window.App.FONT, 8), fg=color or window.App.SUB,
                       bg=window.App.CARD, anchor="w", justify="left", wraplength=self.wrap_w)
        lbl.pack(fill="x", pady=(S(4), 0))
        return lbl

    # ----- tabs -----
    def build_tab_bar(self):
        from ymir.ui.app import window
        bar = tk.Frame(self, bg=window.App.BG)
        bar.pack(fill="x", padx=S(22), pady=(S(16), S(10)))
        for i, (key, text) in enumerate(self.TABS):
            bar.columnconfigure(i, weight=1, uniform="tabs")    # equal widths, fill the window
            cell = tk.Frame(bar, bg=window.App.BG, cursor="hand2")
            cell.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 6, 0))
            lbl = tk.Label(cell, text=text, font=(window.App.FONT, 11, "bold"), fg=window.App.SUB,
                           bg=window.App.BG, cursor="hand2")
            lbl.pack(fill="x")
            line = tk.Frame(cell, height=S(3), bg=window.App.BG)
            line.pack(fill="x", pady=(S(5), 0))
            for w in (cell, lbl):
                w.bind("<Button-1>", lambda _e, k=key: self.show_tab(k))
            self.tab_widgets[key] = (lbl, line)

    def show_tab(self, key):
        from ymir.ui import animation
        from ymir.ui.app import window
        self.cancel_capture()
        prev = getattr(self, "cur_tab", None)
        job = getattr(self, "tab_job", None)
        if job:                              # a switch still animating: finish it at once
            try:
                self.after_cancel(job)
                self.canvas.coords(self.inner_id, 0, 0)
            except tk.TclError:
                pass
            self.tab_job = None
        animate = animation.animations_on() and prev in self.pages and prev != key
        if not animate:
            for k, (lbl, line) in self.tab_widgets.items():
                on = k == key
                lbl.configure(fg=window.App.TEXT if on else window.App.SUB)
                line.configure(bg=window.App.ACCENT if on else window.App.BG)
        self.pages[key].tkraise()
        self.cur_tab = key
        self.canvas.yview_moveto(0)          # every page starts at its top
        self.on_size()                       # scroll extent / scrollbar follow this page
        self.say("")
        if animate:
            self.animate_tab(prev, key)

    def animate_tab(self, old, new, steps=9, delay=14, dx=18):
        from ymir.ui import animation
        from ymir.ui.app import window
        delay = round(delay * ANIM_SPEEDS[settings["anim_speed"]])
        """Tab switch: the new page slides in a few pixels while the tab names / underlines
        fade between their two colours."""
        def paint(k):
            for name, (lbl, line) in self.tab_widgets.items():
                if name == new:
                    lbl.configure(fg=animation.mix_color(window.App.SUB, window.App.TEXT, k))
                    line.configure(bg=animation.mix_color(window.App.BG, window.App.ACCENT, k))
                elif name == old:
                    lbl.configure(fg=animation.mix_color(window.App.TEXT, window.App.SUB, k))
                    line.configure(bg=animation.mix_color(window.App.ACCENT, window.App.BG, k))
                else:
                    lbl.configure(fg=window.App.SUB)
                    line.configure(bg=window.App.BG)
            self.canvas.coords(self.inner_id, round(dx * (1 - k)), 0)

        def step(i=1):
            try:
                paint(animation._ease_out(min(1.0, i / steps)))
            except (tk.TclError, ValueError):
                self.tab_job = None
                return
            self.tab_job = self.after(delay, step, i + 1) if i < steps else None
        try:
            paint(0)
        except (tk.TclError, ValueError):
            return
        step()

    # ----- saving -----
    def save_soon(self):
        """Typing in a text box saves a moment after the last key."""
        if self.save_job:
            self.after_cancel(self.save_job)
        self.save_job = self.after(500, self.commit)

    def commit(self):
        from ymir.ui.app import window
        if self.save_job:
            try:
                self.after_cancel(self.save_job)
            except tk.TclError:
                pass
            self.save_job = None
        wh = settings["webhook"]
        wh["url"] = self.v_url.get().strip()
        wh["enabled"] = bool(self.v_enabled.get())
        wh["mention"] = bool(self.v_mention.get())
        wh["user_id"] = self.v_uid.get().strip()
        wh["hourly_graph"] = bool(self.v_hourly.get())
        wh["graph_on_clock"] = bool(self.v_on_clock.get())
        wh["notify_run"] = bool(self.v_mission.get())
        try:
            hours = int(self.v_hours.get())
        except ValueError:
            hours = wh["graph_hours"]      # box is empty / being typed: keep the old value
        wh["graph_hours"] = min(MAX_GRAPH_HOURS, max(1, hours))
        wh["notify_error"] = bool(self.v_error.get())
        wh["use_bot"] = bool(self.v_bot.get())
        wh["bot_token"] = self.v_token.get().strip()
        wh["channel_id"] = self.v_channel.get().strip()
        wh["graph_channel_id"] = self.v_graph_channel.get().strip()
        fam = self.v_family.get()
        settings["family"] = fam if family_valid(fam) else ""
        self.app.refresh_macro_bar()
        self.sync_loop()
        save_stats()
        bot_restart()                       # start / stop the Discord command listener if needed
        # gentle warnings (it still saves what was typed)
        bad_url = wh["enabled"] and (not wh["use_bot"]) and bool(wh["url"]) and not webhook_url()
        self.hint_url.configure(
            text="That doesn't look like a Discord webhook URL." if bad_url else "")
        bad_uid = wh["mention"] and not wh["user_id"].isdigit()
        self.hint_uid.configure(
            text="The user ID must be numbers only." if bad_uid else
                 self.UID_HELP,
            fg="#f87171" if bad_uid else window.App.SUB)
        bad_bot = wh["use_bot"] and bool(wh["bot_token"] or wh["channel_id"]) and not bot_ready()
        bad_graph = (wh["use_bot"] and bool(wh["graph_channel_id"])
                     and not wh["graph_channel_id"].isdigit())
        self.hint_bot.configure(
            text="Check the bot token and the channel ID (numbers only)." if bad_bot else
                 "The graph channel ID must be numbers only. Graphs use the main channel for now."
                 if bad_graph else "")

    def say(self, msg, error=False, good=False):
        from ymir.ui.app import window
        self.status.configure(text=msg,
                              fg="#f87171" if error else "#34d399" if good else window.App.SUB)
        if self.say_job:
            self.after_cancel(self.say_job)
            self.say_job = None
        if msg and not msg.startswith("Press the new key"):
            self.say_job = self.after(5000, lambda: self.status.configure(text=""))

    def close(self):
        from ymir.ui import animation
        self.cancel_capture()
        self.commit()
        self.app.settings_win = None
        animation.fade_close(self)
