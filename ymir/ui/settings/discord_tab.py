"""ymir: ui.settings.discord_tab."""
import cv2
import threading
import time
import tkinter as tk

from ymir.config import IS_WIN, MAX_GRAPH_HOURS
from ymir.discord.bot import BOT_COMMANDS_TEXT
from ymir.discord.embeds import DISCORD_COLORS
from ymir.discord.reports import grab_monitor, send_stats_graph
from ymir.discord.webhook import post_webhook, webhook_url
from ymir.events import ev
from ymir.fisch.wiki import fish_table
from ymir.preferences import settings
from ymir.stats_store import tracker_lines, tracker_names
from ymir.ui.icons import book_icon
from ymir.ui.scaling import S, icon_scale


class DiscordTab:
    """Part of SettingsWindow."""

    # ----- discord tab -----
    def build_discord(self, page):
        from ymir.ui.app import window
        from ymir.ui import picker
        wh = settings["webhook"]
        self.v_url = tk.StringVar(value=wh["url"])
        self.v_enabled = tk.BooleanVar(value=wh["enabled"])
        self.v_mention = tk.BooleanVar(value=wh["mention"])
        self.v_uid = tk.StringVar(value=wh["user_id"])
        self.v_hourly = tk.BooleanVar(value=wh["hourly_graph"])
        self.v_hours = tk.StringVar(value=str(wh["graph_hours"]))
        self.v_on_clock = tk.BooleanVar(value=wh["graph_on_clock"])
        self.v_mission = tk.BooleanVar(value=wh["notify_run"])
        self.v_error = tk.BooleanVar(value=wh["notify_error"])
        self.v_bot = tk.BooleanVar(value=wh["use_bot"])
        self.v_token = tk.StringVar(value=wh["bot_token"])
        self.v_channel = tk.StringVar(value=wh["channel_id"])
        self.v_graph_channel = tk.StringVar(value=wh["graph_channel_id"])
        self.v_show_token = tk.BooleanVar(value=False)

        def label(parent, text):
            row = tk.Frame(parent, bg=window.App.CARD)
            row.pack(fill="x", pady=(S(10), S(4)))
            tk.Label(row, text=text, font=(window.App.FONT, 9), fg=window.App.TEXT, bg=window.App.CARD).pack(side="left")
            return row

        def link(parent, text, command):
            lbl = tk.Label(parent, text=text, font=(window.App.FONT, 9, "bold"), fg=window.App.SUB, bg=window.App.CARD,
                           cursor="hand2")
            lbl.bind("<Button-1>", lambda _e: command())
            lbl.bind("<Enter>", lambda _e: lbl.configure(fg=window.App.TEXT))
            lbl.bind("<Leave>", lambda _e: lbl.configure(fg=window.App.SUB))
            return lbl

        def secret(parent, text, var, toggle):
            """A hidden text field with a Show / Hide link beside its name."""
            row = label(parent, text)

            def flip():
                var.set(not var.get())
                eye.configure(text="Hide" if var.get() else "Show")
                toggle()

            eye = link(row, "Show", flip)
            eye.pack(side="right")

        def option(parent, text, sub, var):
            self.check(parent, text, var, self.on_toggle)
            tk.Label(parent, text=sub, font=(window.App.FONT, 8), fg=window.App.SUB, bg=window.App.CARD, anchor="w",
                     justify="left", wraplength=self.wrap_w).pack(fill="x", pady=(0, S(6)))

        # how to connect: one choice of two
        c = self.card(page, "CONNECTION", "How messages reach your Discord.", bar=True)
        seg = tk.Frame(c, bg=window.App.BORDER, padx=S(1), pady=S(1))
        seg.pack(fill="x", pady=(S(8), 0))
        self.bot_seg = {}
        for i, (value, text) in enumerate(((False, "Webhook"), (True, "Bot"))):
            tab = tk.Label(seg, font=(window.App.FONT, 9, "bold"), text=text, pady=S(6), cursor="hand2")
            seg.columnconfigure(i, weight=1, uniform="connection")
            tab.grid(row=0, column=i, sticky="ew")
            tab.bind("<Button-1>", lambda _e, v=value: self.v_bot.get() != v and (
                self.v_bot.set(v), self.on_bot_toggle()))
            self.bot_seg[value] = tab
        self.check(c, "Discord on", self.v_enabled, self.on_toggle)
        self.bot_note = self.hint(c, "")
        # the guide: a full-width accent button, so a first-time user sees it
        self.book_img = book_icon("#ffffff", max(16, round(18 * icon_scale(self))))
        guide = tk.Label(c, text="  New here? Open the setup guide", font=(window.App.FONT, 10, "bold"),
                         fg="#ffffff", bg=window.App.ACCENT_LINE, pady=S(10), cursor="hand2")
        if self.book_img is not None:
            guide.configure(image=self.book_img, compound="left")
        # a pale accent (Mono) needs dark text and a dark icon
        r, g, b = (int(window.App.ACCENT_LINE[i:i + 2], 16) for i in (1, 3, 5))
        if 0.299 * r + 0.587 * g + 0.114 * b > 150:
            guide.configure(fg=window.App.BG)
            if self.book_img is not None:
                self.book_img = book_icon(window.App.BG, self.book_img.width())
                guide.configure(image=self.book_img)
        guide.pack(fill="x", pady=(S(10), 0))
        guide.bind("<Button-1>", lambda _e: self.open_guide_window("Discord"))
        guide.bind("<Enter>", lambda _e: guide.configure(bg=window.App.ACCENT))
        guide.bind("<Leave>", lambda _e: guide.configure(bg=window.App.ACCENT_LINE))

        c = self.card(page, "WEBHOOK", "Paste the link of the channel to post in.", bar=True)
        self.wh_outer = c.master
        self.v_show = tk.BooleanVar(value=False)
        secret(c, "Webhook URL", self.v_show, self.toggle_show)
        self.url_entry = self.entry(c, self.v_url, show="\u2022")
        self.hint_url = self.hint(c, "", "#f87171")
        self.hint(c, "Leave it empty to keep Discord off.")
        self.flat_button(c, "Send test message", self.test_webhook).pack(fill="x", pady=(S(10), 0))

        c = self.card(page, "BOT", "Your bot, its channel and who may command it.", bar=True)
        self.bot_outer = c.master
        secret(c, "Bot token", self.v_show_token, self.toggle_show_token)
        self.token_entry = self.entry(c, self.v_token, show="\u2022")
        label(c, "Channel ID")
        self.entry(c, self.v_channel)
        label(c, "Graph channel ID  (optional)")
        self.entry(c, self.v_graph_channel)
        self.hint(c, "Stats graphs are posted only there. Empty = use the channel above.")
        label(c, "Your user ID  (only you can use the commands)")
        self.entry(c, self.v_uid)
        self.hint_bot = self.hint(c, "", "#f87171")
        self.flat_button(c, "Send test message", self.test_webhook).pack(fill="x", pady=(S(6), 0))
        self.hint(c, "Commands:  " + BOT_COMMANDS_TEXT)
        steps = tk.Label(c, font=(window.App.FONT, 8), fg=window.App.SUB, bg=window.App.CARD, anchor="w",
                         justify="left", wraplength=self.wrap_w, text=(
                             "1.  discord.com/developers > New Application > Bot.\n"
                             "2.  Turn on Message Content Intent and copy the token.\n"
                             "3.  Invite the bot with View Channel, Send Messages, Attach Files "
                             "and Read Message History.\n"
                             "4.  With Developer Mode on, right-click the channel > Copy Channel ID."))

        def flip_steps():
            if steps.winfo_manager():
                steps.pack_forget()
                more.configure(text="How to set up a bot  \u25be")
            else:
                steps.pack(fill="x", pady=(S(6), 0))
                more.configure(text="How to set up a bot  \u25b4")

        more = link(c, "How to set up a bot  \u25be", flip_steps)
        more.pack(anchor="w", pady=(S(8), 0))

        c = self.card(page, "NOTIFICATIONS", "Choose which messages you get.", bar=True)
        self.msgs_outer = c.master
        option(c, "Finished runs", "Post a message after every run of the macro.", self.v_mission)
        self.divider(c)
        option(c, "Errors", "Message me when the macro hits an error.", self.v_error)
        self.divider(c)
        option(c, "Mention me", "Ping me in error messages.", self.v_mention)
        self.uid_box = tk.Frame(c, bg=window.App.CARD)          # only shown while "Mention me" is on
        label(self.uid_box, "Your user ID")
        self.uid_entry = self.entry(self.uid_box, self.v_uid)
        self.hint_uid = self.hint(self.uid_box, self.UID_HELP)

        c = self.card(page, "STATS GRAPH", "A picture of your stats, sent while the macro runs.", bar=True)
        option(c, "Stat graph", "Never pings you. A last one is also sent when you stop after 15+ minutes.",
               self.v_hourly)
        self.sched_box = tk.Frame(c, bg=window.App.CARD)        # only shown while the schedule is on
        self.hours_row = tk.Frame(self.sched_box, bg=window.App.CARD)
        self.hours_row.pack(fill="x", pady=(0, S(8)))
        tk.Label(self.hours_row, text="Send every", font=(window.App.FONT, 10), fg=window.App.TEXT,
                 bg=window.App.CARD).pack(side="left")
        self.hours_spin = tk.Spinbox(self.hours_row, from_=1, to=MAX_GRAPH_HOURS, width=4,
                                     textvariable=self.v_hours, command=self.save_soon,
                                     font=(window.App.FONT, 10), justify="center", bg=window.App.LOGBG,
                                     fg=window.App.TEXT, insertbackground=window.App.TEXT,
                                     buttonbackground=window.App.FIELD, relief="flat",
                                     highlightthickness=1, highlightbackground=window.App.BORDER,
                                     highlightcolor=window.App.ACCENT)
        self.hours_spin.pack(side="left", padx=(S(8), 0), ipady=S(3))
        tk.Label(self.hours_row, text="hour(s)", font=(window.App.FONT, 9), fg=window.App.SUB,
                 bg=window.App.CARD).pack(side="left", padx=(S(8), 0))
        mode = tk.Frame(self.hours_row, bg=window.App.BORDER, padx=S(1), pady=S(1))
        mode.pack(side="right")
        self.clock_seg = {}
        for value, text in ((True, "Clock"), (False, "Interval")):
            tab = tk.Label(mode, font=(window.App.FONT, 9, "bold"), text=text, padx=S(10), pady=S(4),
                           cursor="hand2")
            tab.pack(side="left")
            tab.bind("<Button-1>", lambda _e, v=value: self.v_on_clock.get() != v and (
                self.v_on_clock.set(v), self.commit()))
            self.clock_seg[value] = tab

        def paint_clock(*_a):
            on = bool(self.v_on_clock.get())
            for value, tab in self.clock_seg.items():
                tab.configure(bg=window.App.ACCENT_BG if value == on else window.App.CARD,
                              fg=window.App.ACCENT_TEXT if value == on else window.App.SUB)

        self.v_on_clock.trace_add("write", paint_clock)
        paint_clock()
        self.hint(self.sched_box, "Clock: sends on the hour (14:00, 15:00). "
                                  "Interval: counts run time from when the macro starts.")
        # fisch macros only (see show_fisch). The slot keeps its place under the schedule.
        self.tracker_slot = tk.Frame(c, bg=window.App.CARD, height=1)
        self.tracker_slot.pack(fill="x")
        self.tracker_box = tk.Frame(self.tracker_slot, bg=window.App.CARD)
        self.divider(self.tracker_box)
        tk.Label(self.tracker_box, text="Fish tracker", font=(window.App.FONT, 10, "bold"), fg=window.App.TEXT, bg=window.App.CARD,
                 anchor="w").pack(fill="x", pady=(S(8), 0))
        self.hint(self.tracker_box, "Fisch report only. Counts up to 3 things this session: a mutation, a fish, "
                     "or both together.")
        table = tk.Frame(self.tracker_box, bg=window.App.CARD)
        table.pack(fill="x", pady=(S(4), S(8)))
        for col, title in enumerate(("Mutation", "Fish")):
            table.columnconfigure(col + 1, weight=1, uniform="track")   # column 0: the numbers
            tk.Label(table, text=title, font=(window.App.FONT, 10, "bold"), fg=window.App.TEXT, bg=window.App.CARD,
                     anchor="w").grid(row=0, column=col + 1, sticky="ew",
                                      padx=(S(6) if col else 0, 0))
        picks = []

        def keep(*_a):
            settings["webhook"]["tracker"] = [[m.get(), f.get()] for m, f in picks]
            self.save_soon()

        for row, line in enumerate(tracker_lines(), 1):
            pair = [tk.StringVar(value=value) for value in line]
            picks.append(pair)
            tk.Label(table, text=f"{row}.", font=(window.App.FONT, 10, "bold"), fg=window.App.TEXT,
                     bg=window.App.CARD, anchor="w").grid(row=row, column=0, padx=(0, S(8)))
            for col, (var, kind) in enumerate(zip(pair, ("mutations", "fish"))):
                picker.Picker(table, var, lambda k=kind: tracker_names(k), search=True, limit=8, pad=0,
                       missing="No match").grid(row=row, column=col + 1, sticky="ew", pady=S(3),
                                                padx=(S(6) if col else 0, 0))
                var.trace_add("write", keep)
        self.tracker_vars = picks
        if IS_WIN:          # have the fish names ready for the list
            threading.Thread(target=fish_table, daemon=True).start()
        self.test_graph_btn = self.flat_button(c, "Send test graph", self.test_graph)
        self.test_graph_btn.pack(fill="x", pady=(S(4), 0))

        for var in (self.v_url, self.v_uid, self.v_hours, self.v_token, self.v_channel,
                    self.v_graph_channel):
            var.trace_add("write", lambda *_: self.save_soon())
        self.update_dependents()
        self.show_bot_cards(redraw=False)

    def toggle_show(self):
        self.url_entry.configure(show="" if self.v_show.get() else "\u2022")

    def toggle_show_token(self):
        self.token_entry.configure(show="" if self.v_show_token.get() else "\u2022")

    def show_bot_cards(self, redraw=True):
        """Bot switch on: the BOT card replaces the WEBHOOK card."""
        from ymir.ui.app import window
        on = bool(self.v_bot.get())
        self.wh_outer.pack_forget()
        self.bot_outer.pack_forget()
        (self.bot_outer if on else self.wh_outer).pack(fill="x", pady=S(6), before=self.msgs_outer)
        for value, tab in self.bot_seg.items():
            tab.configure(bg=window.App.ACCENT_BG if value == on else window.App.CARD,
                          fg=window.App.ACCENT_TEXT if value == on else window.App.SUB)
        self.bot_note.configure(text="A bot posts messages and takes commands like !start, !pause "
                                     "and !stop." if on else
                                     "The easiest way: paste one link to receive messages.")
        if redraw:
            self.on_size()

    def on_bot_toggle(self):
        self.show_bot_cards()
        self.commit()

    def update_dependents(self):
        if self.v_mention.get():
            self.uid_box.pack(fill="x")
        else:
            self.uid_box.pack_forget()
        if self.v_hourly.get():
            self.sched_box.pack(fill="x", before=self.tracker_slot)
        else:
            self.sched_box.pack_forget()

    def on_toggle(self):
        self.update_dependents()
        self.commit()

    def test_webhook(self):
        self.commit()
        if not settings["webhook"]["enabled"]:
            self.say("Turn Discord on first.", error=True)
            return
        if not webhook_url():
            self.say("Fill in the bot token and the channel ID first." if self.v_bot.get()
                     else "Paste a valid webhook URL first.", error=True)
            return
        self.say("Sending test message...")

        def work():
            try:
                png = cv2.imencode(".png", grab_monitor())[1].tobytes()
                embed = {"title": "Test message  ·  the webhook works", "color": DISCORD_COLORS["green"],
                         "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
                ok, msg = post_webhook("Test message from ymir - the webhook works.",
                                       png=png, embed=embed)
            except Exception as e:  # noqa: BLE001
                ok, msg = False, f"Could not take the screenshot: {type(e).__name__}: {e}"
            ev.put(("settings_msg", "Test message sent" if ok else msg, not ok, ok))
        threading.Thread(target=work, daemon=True).start()

    def test_graph(self):
        self.commit()
        if not settings["webhook"]["enabled"]:
            self.say("Turn Discord on first.", error=True)
            return
        if not webhook_url():
            self.say("Fill in the bot token and the channel ID first." if self.v_bot.get()
                     else "Paste a valid webhook URL first.", error=True)
            return
        self.say("Building the graph...")

        def work():
            try:
                ok, msg = send_stats_graph("Test graph", partial=True)
            except Exception as e:  # noqa: BLE001
                ok, msg = False, f"Could not build the graph: {type(e).__name__}: {e}"
            ev.put(("settings_msg", "Test graph sent" if ok else msg, not ok, ok))
        threading.Thread(target=work, daemon=True).start()
