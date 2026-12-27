"""ymir: ui.embed_builder."""
from tkinter import ttk
import base64
import cv2
import os
import re
import time
import tkinter as tk

from ymir.discord.embeds import (
    DISCORD_COLORS, EMBED_MAX_FIELDS, EMBED_MAX_TOTAL, EMBED_URL_KEYS, _discord_color,
    check_embed_spec, embed_total)
from ymir.discord.webhook import webhook_url
from ymir.guide_web import _guide_web, guide_cache_file, guide_web_start
from ymir.macros.runtime import discord_fill, macro_discord
from ymir.macros.syntax import MacroSyntaxError
from ymir.ui.animation import (
    _ease_out, animations_on, mix_color, prepare_window, remember_window, reveal_window)
from ymir.ui.app.window import App
from ymir.ui.editor.block_icons import block_icon_button
from ymir.ui.navigation import nav_attach
from ymir.ui.scaling import S, ScaledCanvas
from ymir.ui.titlebar import style_title_bar
from ymir.vision import _read_image


class EmbedBuilderWindow(tk.Toplevel):
    """Design a Discord embed: form on the left, live Discord-style preview on the right."""
    SWATCHES = ("blue", "green", "red", "yellow", "orange", "purple", "pink", "teal", "gray")
    CHAT, CARD, INK, MUTED, LINK = "#313338", "#2b2d31", "#dbdee1", "#949ba4", "#00a8fc"
    PRESETS = {
        "Run done": {"title": "Run finished", "description": "The macro completed another run.",
                     "color": "green", "fields": [["Runs", "{runs}", True], ["Time", "{time}", True]],
                     "footer": "ymir", "timestamp": True},
        "Alert": {"content": "Something needs a look", "title": "Check the game",
                  "description": "A listener saw something unexpected.", "color": "red",
                  "screenshot": True, "timestamp": True},
        "Status": {"author": "ymir", "title": "Still running", "color": "blue",
                   "fields": [["Runs so far", "{runs}", False]], "timestamp": True},
    }

    def __init__(self, editor, spec, on_save):
        super().__init__(editor)
        prepare_window(self)
        self.editor, self.on_save = editor, on_save
        self.title("ymir - embed builder")
        self.configure(bg=App.BG)
        self.transient(editor)
        self.attributes("-topmost", True)
        self.vars, self.texts, self.fields = {}, {}, []
        self._job = self._net_job = self._poll_job = self._fade_job = None
        self._shown_color = None
        self._photos, self._seen_version = [], _guide_web["version"]
        self._loading = True

        bottom = tk.Frame(self, bg=App.BG)
        bottom.pack(side="bottom", fill="x", padx=S(18), pady=(S(6), S(14)))
        sw = editor.sw
        sw.flat_button(bottom, "Use this design", self.save).pack(side="right")
        sw.flat_button(bottom, "Send test", self.send_test).pack(side="right", padx=(0, S(8)))
        sw.flat_button(bottom, "Cancel", self.destroy).pack(side="left")
        self.status = tk.Label(bottom, text="", font=(App.FONT, 9), fg=App.SUB, bg=App.BG,
                               anchor="w", wraplength=S(380), justify="left")
        self.status.pack(side="left", fill="x", expand=True, padx=S(10))
        self.meter = ScaledCanvas(self, height=22, bg=App.BG, highlightthickness=0)
        self.meter.pack(side="bottom", fill="x", padx=S(18))

        presets = tk.Frame(self, bg=App.BG)
        presets.pack(side="top", fill="x", padx=S(18), pady=(S(14), S(8)))
        tk.Label(presets, text="Start from", font=(App.FONT, 9), fg=App.SUB, bg=App.BG).pack(side="left")
        for name, preset in self.PRESETS.items():
            self._chip(presets, name, lambda p=preset: self.load(p)).pack(side="left", padx=(S(8), 0))

        body = tk.Frame(self, bg=App.BG)
        body.pack(side="top", fill="both", expand=True, padx=S(18))
        left = tk.Frame(body, bg=App.BG, width=S(400))
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        self.form_cv = tk.Canvas(left, bg=App.BG, highlightthickness=0)
        bar = ttk.Scrollbar(left, orient="vertical", command=self.form_cv.yview)
        self.form_cv.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.form_cv.pack(side="left", fill="both", expand=True)
        self.form = tk.Frame(self.form_cv, bg=App.BG)
        win = self.form_cv.create_window(0, 0, window=self.form, anchor="nw")
        self.form.bind("<Configure>", lambda _e: self.form_cv.configure(
            scrollregion=self.form_cv.bbox("all")))
        self.form_cv.bind("<Configure>", lambda e: self.form_cv.itemconfigure(win, width=e.width - 8))
        self.preview = tk.Canvas(body, bg=self.CHAT, highlightthickness=1,
                                 highlightbackground=App.BORDER, width=500)
        self.preview.pack(side="left", fill="both", expand=True, padx=(S(14), 0))
        self.preview.bind("<Configure>", lambda _e: self.refresh())
        self.bind("<MouseWheel>", lambda e: self._wheel(e, -1 if e.delta > 0 else 1))
        self.bind("<Button-4>", lambda e: self._wheel(e, -1))
        self.bind("<Button-5>", lambda e: self._wheel(e, 1))
        self.bind("<Destroy>", self._cleanup, add="+")

        self._build_form()
        self.load(spec)
        w, h = S(960), min(S(720), self.winfo_screenheight() - S(90))
        self.geometry(f"{w}x{h}+{max(0, editor.winfo_x() - 40)}+{max(0, editor.winfo_y())}")
        self.minsize(S(820), S(520))
        remember_window(self, "embed_builder")
        style_title_bar(self, App.BG)
        nav_attach(self, "embed builder", editor.sw.app)
        reveal_window(self)
        self.lift()
        self.focus_force()
        try:
            self.grab_set()         # the card being edited must not change underneath
        except tk.TclError:
            pass
        self._poll()

    # ----- form -----
    def _chip(self, parent, text, command):
        lbl = tk.Label(parent, text=text, font=(App.FONT, 8, "bold"), fg=App.ACCENT_TEXT,
                       bg=App.ACCENT_BG, padx=S(10), pady=S(3), cursor="hand2")
        lbl.bind("<Button-1>", lambda _e: command())
        lbl.bind("<Enter>", lambda _e: lbl.configure(bg=App.ACCENT_BG_HOVER))
        lbl.bind("<Leave>", lambda _e: lbl.configure(bg=App.ACCENT_BG))
        return lbl

    def _entry(self, parent, var):
        return tk.Entry(parent, textvariable=var, font=(App.FONT, 10), bg=App.LOGBG, fg=App.TEXT,
                        insertbackground=App.TEXT, relief="flat", highlightthickness=1,
                        highlightbackground=App.BORDER, highlightcolor=App.ACCENT)

    def _text(self, parent, height):
        t = tk.Text(parent, height=height, width=10, wrap="word", font=(App.FONT, 10), bg=App.LOGBG,
                    fg=App.TEXT, insertbackground=App.TEXT, relief="flat", undo=True, padx=S(6), pady=S(4),
                    highlightthickness=1, highlightbackground=App.BORDER, highlightcolor=App.ACCENT)
        t.bind("<KeyRelease>", lambda _e: self.changed())
        for seq in ("<<Paste>>", "<<Cut>>", "<<Undo>>", "<<Redo>>"):
            t.bind(seq, lambda _e: self.after_idle(self.changed), add="+")
        return t

    def _label(self, text, parent=None):
        tk.Label(parent or self.form, text=text, font=(App.FONT, 8), fg=App.SUB, bg=App.BG,
                 anchor="w").pack(fill="x", pady=(S(8), S(2)))

    def _line(self, key, caption):
        self._label(caption)
        self.vars[key] = tk.StringVar()
        self.vars[key].trace_add("write", lambda *_: self.changed())
        self._entry(self.form, self.vars[key]).pack(fill="x", ipady=S(4))

    def _build_form(self):
        self._line("content", "Message above the embed")
        self._line("title", "Title  ({runs} and {time} work in any text)")
        self._label("Description")
        self.texts["description"] = self._text(self.form, 4)
        self.texts["description"].pack(fill="x")
        self._label("Colour")
        row = tk.Frame(self.form, bg=App.BG)
        row.pack(fill="x")
        self.vars["color"] = tk.StringVar()
        self.vars["color"].trace_add("write", lambda *_: self.changed())
        self.dots = {}
        for name in self.SWATCHES:
            dot = ScaledCanvas(row, width=24, height=24, bg=App.BG, highlightthickness=0, cursor="hand2")
            dot.pack(side="left")
            dot.bind("<Button-1>", lambda _e, n=name: self.vars["color"].set(n))
            self.dots[name] = dot
        e = self._entry(row, self.vars["color"])
        e.configure(width=9)
        e.pack(side="left", padx=(S(8), 0), ipady=S(3))

        self._label("Fields")
        self.field_box = tk.Frame(self.form, bg=App.BG)
        self.field_box.pack(fill="x")
        self._chip(self.form, "+ Add field", self.add_field).pack(anchor="w", pady=(S(6), 0))

        self._line("author", "Author name")
        self._line("author_icon", "Author icon link")
        self._line("url", "Title link")
        self._line("thumbnail", "Thumbnail link (small, top right)")
        self._line("image", "Large image link")
        self._line("footer", "Footer")
        self._line("footer_icon", "Footer icon link")
        for key, text in (("timestamp", "Show the time it was sent"),
                          ("screenshot", "Attach a screenshot (replaces the large image)")):
            self.vars[key] = tk.BooleanVar()
            tk.Checkbutton(self.form, text=text, variable=self.vars[key], command=self.changed,
                           font=(App.FONT, 9), fg=App.TEXT, bg=App.BG, selectcolor=App.LOGBG,
                           activebackground=App.BG, activeforeground=App.TEXT, anchor="w",
                           highlightthickness=0).pack(fill="x", pady=(S(6), 0))

    def _draw_fields(self):
        for w in self.field_box.winfo_children():
            w.destroy()
        for i, f in enumerate(self.fields):
            box = tk.Frame(self.field_box, bg=App.BG)
            box.pack(fill="x", pady=(0, S(8)))
            head = tk.Frame(box, bg=App.BG)
            head.pack(fill="x")
            for icon, cmd in (("trash", lambda i=i: self.remove_field(i)),
                              ("chev_down", lambda i=i: self.move_field(i, 1)),
                              ("chev_up", lambda i=i: self.move_field(i, -1))):
                block_icon_button(head, icon, 18, App.SUB, App.TEXT, App.BG, cmd).pack(
                    side="right", padx=S(2))
            tk.Checkbutton(head, text="inline", variable=f["inline"], command=self.changed,
                           font=(App.FONT, 8), fg=App.SUB, bg=App.BG, selectcolor=App.LOGBG,
                           activebackground=App.BG, highlightthickness=0).pack(side="right")
            self._entry(head, f["name"]).pack(side="left", fill="x", expand=True, ipady=S(3))
            t = self._text(box, 2)
            t.insert("1.0", f["value"])
            t.pack(fill="x", pady=(S(3), 0))
            f["widget"] = t

    def _keep_fields(self):
        for f in self.fields:
            if f.get("widget") is not None and f["widget"].winfo_exists():
                f["value"] = f["widget"].get("1.0", "end-1c")

    def _new_field(self, name="", value="", inline=True):
        f = {"name": tk.StringVar(value=name), "value": value,
             "inline": tk.BooleanVar(value=inline), "widget": None}
        f["name"].trace_add("write", lambda *_: self.changed())
        return f

    def add_field(self):
        if len(self.fields) >= EMBED_MAX_FIELDS:
            return self.say(f"An embed has at most {EMBED_MAX_FIELDS} fields.", "#fbbf24")
        self._keep_fields()
        self.fields.append(self._new_field("Name", "Value"))
        self._draw_fields()
        self.changed()

    def remove_field(self, i):
        self._keep_fields()
        del self.fields[i]
        self._draw_fields()
        self.changed()

    def move_field(self, i, d):
        if 0 <= i + d < len(self.fields):
            self._keep_fields()
            self.fields[i], self.fields[i + d] = self.fields[i + d], self.fields[i]
            self._draw_fields()
            self.changed()

    def load(self, spec):
        self._loading = True
        for key, var in self.vars.items():
            var.set(bool(spec.get(key)) if isinstance(var, tk.BooleanVar) else spec.get(key, ""))
        for key, t in self.texts.items():
            t.delete("1.0", "end")
            t.insert("1.0", spec.get(key, ""))
        self.fields = [self._new_field(*f) for f in spec.get("fields", [])]
        self._draw_fields()
        self._loading = False
        self.changed()

    def spec(self):
        """What is in the form now (empty entries left out)."""
        out = {k: (v.get() if isinstance(v, tk.BooleanVar) else v.get().strip())
               for k, v in self.vars.items()}
        out.update({k: t.get("1.0", "end-1c").strip() for k, t in self.texts.items()})
        self._keep_fields()
        out["fields"] = [[f["name"].get().strip(), f["value"].strip(), bool(f["inline"].get())]
                         for f in self.fields]
        return {k: v for k, v in out.items() if v}

    # ----- live updates -----
    def changed(self):
        if self._loading:
            return
        if self._job:
            self.after_cancel(self._job)
        self._job = self.after(40, self.refresh)
        if self._net_job:
            self.after_cancel(self._net_job)
        self._net_job = self.after(800, self._fetch)       # not while a link is still being typed

    def _fetch(self):
        self._net_job = None
        spec = self.spec()
        for key in EMBED_URL_KEYS[1:]:
            url = spec.get(key, "")
            path = guide_cache_file(url) if re.match(r"https?://\S+\.\S+", url) else None
            if path and not os.path.isfile(path):
                guide_web_start(url)

    def _poll(self):
        if self._seen_version != _guide_web["version"]:
            self._seen_version = _guide_web["version"]
            self.refresh()
        self._poll_job = self.after(250, self._poll)

    def _cleanup(self, e):
        if e.widget is self:
            for job in (self._job, self._net_job, self._poll_job, self._fade_job):
                if job:
                    try:
                        self.after_cancel(job)
                    except tk.TclError:
                        pass

    def _wheel(self, e, d):
        w = self.winfo_containing(e.x_root, e.y_root)
        if w is not None and str(w).startswith(str(self.form_cv)) and not isinstance(w, tk.Text):
            self.form_cv.yview_scroll(d * 2, "units")

    def say(self, text, colour=None):
        self.status.configure(text=text, fg=colour or App.SUB)

    def _color(self, spec):
        try:
            return "#%06x" % _discord_color(spec.get("color") or "blue")
        except MacroSyntaxError:
            return self._shown_color or "#3b82f6"

    def _fade(self, start, end, n=0):
        self._shown_color = mix_color(start, end, _ease_out(n / 8))
        self.preview.itemconfigure("accent", fill=self._shown_color)
        self._fade_job = self.after(18, self._fade, start, end, n + 1) if n < 8 else None

    def refresh(self):
        self._job = None
        spec = self.spec()
        colour = self._color(spec)
        if self._fade_job:
            self.after_cancel(self._fade_job)
            self._fade_job = None
        start = self._shown_color or colour
        if not animations_on() or start == colour:
            start = self._shown_color = colour
        for name, dot in self.dots.items():
            dot.delete("all")
            fill = "#%06x" % DISCORD_COLORS[name]
            on = fill == colour
            dot.create_oval(4, 4, 20, 20, fill=fill, outline=fill)
            if on:
                dot.create_oval(1, 1, 23, 23, outline=App.TEXT, width=2)
        self._draw_preview(spec, start)
        if start != colour:
            self._fade(start, colour)
        self._draw_meter(spec)
        try:
            check_embed_spec(spec)
            self.say("Ready.", "#4ade80")
        except MacroSyntaxError as e:
            self.say(str(e), "#fbbf24")

    def _draw_meter(self, spec):
        m, used = self.meter, embed_total(spec)
        m.delete("all")
        w = max(100, m.winfo_width()) - 150
        part = min(1.0, used / EMBED_MAX_TOTAL)
        colour = "#f87171" if used > EMBED_MAX_TOTAL else "#fbbf24" if part > 0.8 else App.ACCENT
        m.create_rectangle(0, 8, w, 14, fill=App.LOGBG, outline="")
        if used:
            m.create_rectangle(0, 8, max(4, w * part), 14, fill=colour, outline="")
        m.create_text(w + 148, 11, anchor="e", text=f"{used} / {EMBED_MAX_TOTAL} characters",
                      font=(App.FONT, 8), fill=App.SUB)

    # ----- preview -----
    def _picture(self, url, w, h, x, y, anchor="nw"):
        """Draw a web picture fitted into w x h (a placeholder while it isn't there). -> height used"""
        path = guide_cache_file(url) if url.startswith("http") else None
        img = _read_image(path) if path and os.path.isfile(path) else None
        if img is not None:
            k = min(w / img.shape[1], h / img.shape[0])
            img = cv2.resize(img, (max(1, int(img.shape[1] * k)), max(1, int(img.shape[0] * k))),
                             interpolation=cv2.INTER_AREA)
            ok, buf = cv2.imencode(".png", img)
            if ok:
                photo = tk.PhotoImage(master=self, data=base64.b64encode(buf.tobytes()))
                self._photos.append(photo)
                self.preview.create_image(x, y, image=photo, anchor=anchor)
                return img.shape[0]
        self._placeholder(x, y, w, h, "can't load" if url in _guide_web["failed"] else "picture")
        return h

    def _placeholder(self, x, y, w, h, text):
        self.preview.create_rectangle(x, y, x + w, y + h, outline=self.MUTED, dash=(3, 3))
        if w > 30:
            self.preview.create_text(x + w / 2, y + h / 2, text=text, fill=self.MUTED, font=(App.FONT, 8))

    def _write(self, x, y, text, width, size=10, colour=None, bold=False):
        """Wrapped text on the preview -> the y just under it."""
        item = self.preview.create_text(x, y, text=discord_fill(text), width=max(20, width), anchor="nw",
                                        fill=colour or self.INK,
                                        font=(App.FONT, size, "bold" if bold else "normal"))
        return self.preview.bbox(item)[3]

    def _draw_preview(self, spec, colour):
        c = self.preview
        c.delete("all")
        self._photos = []
        total = max(360, c.winfo_width())
        x0 = 62
        card_w = min(480, total - x0 - 16)
        c.create_oval(14, 14, 50, 50, fill=colour, outline="", tags="accent")
        c.create_text(32, 32, text="y", fill="#ffffff", font=(App.FONT, 14, "bold"))
        y = self._write(x0, 14, "ymir", 200, 11, "#f2f3f5", True) + 2
        c.create_text(x0 + 46, 23, text="APP   " + time.strftime("%H:%M"), anchor="w",
                      fill=self.MUTED, font=(App.FONT, 8))
        if spec.get("content"):
            y = self._write(x0, y, spec["content"], card_w) + 6
        top, y = y, y + 12
        x, inner = x0 + 16, card_w - 28
        text_w = inner - (92 if spec.get("thumbnail") else 0)
        if spec.get("author"):
            ax = x
            if spec.get("author_icon"):
                self._picture(spec["author_icon"], 22, 22, x, y)
                ax += 30
            y = max(self._write(ax, y + 2, spec["author"], text_w - 30, 9, bold=True), y + 22) + 6
        if spec.get("title"):
            y = self._write(x, y, spec["title"], text_w, 12,
                            self.LINK if spec.get("url") else "#f2f3f5", True) + 6
        if spec.get("description"):
            y = self._write(x, y, spec["description"], text_w) + 8
        if spec.get("thumbnail"):
            self._picture(spec["thumbnail"], 80, 80, x0 + card_w - 94, top + 12)
            y = max(y, top + 98)
        rows = []                           # inline fields share a row, up to three
        for f in spec.get("fields", []):
            if f[2] and rows and rows[-1][0][2] and len(rows[-1]) < 3:
                rows[-1].append(f)
            else:
                rows.append([f])
        for row in rows:
            cw = text_w / len(row)
            bottoms = []
            for i, (name, value, _inline) in enumerate(row):
                ny = self._write(x + i * cw, y, name or "(name)", cw - 8, 9, "#f2f3f5", True)
                bottoms.append(self._write(x + i * cw, ny + 2, value or "(value)", cw - 8, 9))
            y = max(bottoms) + 8
        if spec.get("screenshot"):
            self._placeholder(x, y, inner, int(inner * 9 / 16), "screenshot taken when it is sent")
            y += int(inner * 9 / 16) + 8
        elif spec.get("image"):
            y += self._picture(spec["image"], inner, 240, x, y) + 8
        foot = [spec.get("footer", "")]
        if spec.get("timestamp"):
            foot.append("Today at " + time.strftime("%H:%M"))
        foot = "  \u2022  ".join(p for p in foot if p)
        if foot:
            fx = x
            if spec.get("footer_icon") and spec.get("footer"):
                self._picture(spec["footer_icon"], 18, 18, x, y)
                fx += 26
            y = max(self._write(fx, y + 1, foot, inner - 30, 8, self.MUTED), y + 18) + 4
        bottom = y + 8
        back = c.create_rectangle(x0, top, x0 + card_w, bottom, fill=self.CARD, outline="")
        c.tag_lower(back)
        c.create_rectangle(x0, top, x0 + 4, bottom, fill=colour, outline="", tags="accent")
        c.configure(scrollregion=(0, 0, total, max(bottom + 16, c.winfo_height())))
        c.bind("<MouseWheel>", lambda e: c.yview_scroll(-2 if e.delta > 0 else 2, "units"))
        c.bind("<Button-4>", lambda _e: c.yview_scroll(-2, "units"))
        c.bind("<Button-5>", lambda _e: c.yview_scroll(2, "units"))

    # ----- actions -----
    def _checked(self):
        try:
            return check_embed_spec(self.spec())
        except MacroSyntaxError as e:
            self.say(str(e), "#f87171")
            return None

    def send_test(self):
        spec = self._checked()
        if spec is None:
            return
        if not webhook_url():
            return self.say("Discord isn't set up - add a webhook in Settings > Discord.", "#fbbf24")
        macro_discord(("discordembed", "", "", 0, False, spec, 0), test=True)
        self.say("Test sent - check Discord (tests leave the screenshot out).", "#4ade80")

    def save(self):
        spec = self._checked()
        if spec is not None:
            self.destroy()
            self.on_save(spec)
