"""ymir: ui.markdown."""
import base64
import cv2
import numpy as np
import os
import re
import tkinter as tk
import urllib.request
import webbrowser

from ymir.guide_web import (
    _guide_web, _guide_web_lock, guide_cache_file, guide_web_start, is_web_url)
from ymir.macros.files import strip_guide_comments
from ymir.paths import guide_path
from ymir.ui.scaling import S


class MarkdownView:
    """The guide renderer. The class using it provides self.text (a tk.Text), self.folder and
    load(), and calls init_view() once the text widget exists."""

    def init_view(self):
        self.setup_tags()
        self.dividers = []          # ridge lines (# / ##) embedded in the text, stretched to the window width
        self.div_end = "1.0"
        self.photos = []            # keeps the shown pictures alive (tk drops them otherwise)
        self.tables = []            # table frames embedded in the text (destroyed on every reload)
        self.has_images = False
        self.img_w = 0              # window width the pictures were scaled for
        self.refit_job = None
        self.web_job = None         # polls the background downloads of web pictures
        self.web_seen = _guide_web["version"]
    # ----- pictures -----
    def on_resize(self):
        self.fit_dividers()
        w = self.text.winfo_width()
        if self.has_images and abs(w - self.img_w) > 24:      # re-scale the pictures to the new width
            if self.refit_job:
                self.after_cancel(self.refit_job)
            self.refit_job = self.after(200, self.refit_images)

    def refit_images(self):
        self.refit_job = None
        if not self.winfo_exists():
            return
        frac = self.text.yview()[0]
        self.load()
        self.text.yview_moveto(frac)

    def poll_web(self):
        """While web pictures are downloading: re-render the page each time one has arrived."""
        self.web_job = None
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        with _guide_web_lock:
            version, busy = _guide_web["version"], bool(_guide_web["loading"])
        if version != self.web_seen:
            self.web_seen = version
            self.refit_images()
        if busy:
            self.web_job = self.after(300, self.poll_web)

    def web_status(self, url):
        """'loading' | 'failed' for a web picture that is not in the cache (starts the download)."""
        cached = guide_cache_file(url)
        if cached and os.path.exists(cached):
            return "ok"
        with _guide_web_lock:
            if url in _guide_web["failed"]:
                return "failed"
        guide_web_start(url)
        if self.web_job is None:
            self.web_job = self.after(300, self.poll_web)
        return "loading"

    def image_path(self, rel):
        """The file behind a picture in the guide, or None."""
        if not self.folder:
            return guide_path(rel)
        root = os.path.realpath(self.folder)    # a shared guide can only show files of its own folder
        path = os.path.realpath(os.path.join(root, rel))
        return path if path.startswith(root + os.sep) else None

    def load_image(self, rel):
        """guides/<rel> or a web address -> tk.PhotoImage scaled to the window width (no PIL needed:
        cv2 decodes it). None when it is missing / still downloading / not a picture."""
        from ymir.ui.app import window
        rel = urllib.parse.unquote(rel.strip()).replace("\\", "/") if not is_web_url(rel) else rel.strip()
        while rel.startswith("./"):
            rel = rel[2:]
        try:
            if is_web_url(rel):
                cached = guide_cache_file(rel)
                if not cached or not os.path.exists(cached):
                    return None
                data = np.fromfile(cached, dtype=np.uint8)
            else:
                path = self.image_path(rel)
                if not path:
                    return None
                data = np.fromfile(path, dtype=np.uint8)
            img = cv2.imdecode(data, cv2.IMREAD_UNCHANGED)
        except (OSError, ValueError):
            return None
        if img is None:
            return None
        if img.ndim == 2:
            img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        if img.shape[2] == 4:                       # transparent picture: blend onto the card colour
            try:
                c = window.App.CARD.lstrip("#")
                bg = np.array([int(c[4:6], 16), int(c[2:4], 16), int(c[0:2], 16)], dtype=np.float32)
            except (ValueError, IndexError, AttributeError):
                bg = np.zeros(3, dtype=np.float32)
            a = img[:, :, 3:4].astype(np.float32) / 255.0
            img = (img[:, :, :3].astype(np.float32) * a + bg * (1 - a)).astype(np.uint8)
        elif img.dtype != np.uint8:
            img = cv2.convertScaleAbs(img, alpha=255.0 / max(1, float(img.max())))
        tw = self.text.winfo_width()
        self.img_w = tw
        max_w = max(120, (tw if tw > 100 else 520) - 56)
        h, w = img.shape[:2]
        if w > max_w:
            img = cv2.resize(img, (max_w, max(1, int(h * max_w / w))), interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".png", img)
        if not ok:
            return None
        return tk.PhotoImage(data=base64.b64encode(buf.tobytes()))

    # ----- ridges between sections -----
    def fit_dividers(self):
        w = max(40, self.text.winfo_width() - 40)
        for d in self.dividers:
            d.configure(width=w)

    def divider(self, kind):
        """kind 'h1': thick accent bar under a # title. 'h2': double ridge line above a ## section."""
        from ymir.ui.app import window
        t = self.text
        if kind == "h1":
            box = tk.Frame(t, height=S(3), bg=window.App.ACCENT)
        else:
            box = tk.Frame(t, height=S(5), bg=window.App.CARD)
            box.pack_propagate(False)
            tk.Frame(box, height=S(1), bg=window.App.BORDER).pack(side="top", fill="x")
            tk.Frame(box, height=S(1), bg=window.App.CARD).pack(side="top", fill="x")
            tk.Frame(box, height=S(2), bg=window.App.BORDER).pack(side="top", fill="x")
        box.configure(width=max(40, t.winfo_width() - 40))
        self.dividers.append(box)
        t.window_create("end", window=box, align="center")
        t.insert("end", "\n", "rule")
        self.div_end = t.index("end-1c")

    # ----- tiny markdown renderer -----
    INLINE = re.compile(r"(\*\*\*.+?\*\*\*|\*\*.+?\*\*|(?<![\w*])\*[^*\s][^*]*?\*(?![\w*])|`[^`]+`|\[[^\]]+\]\([^)]+\))")

    def inline(self, text, *tags):
        t = self.text
        pos = 0
        for m in self.INLINE.finditer(text):
            if m.start() > pos:
                t.insert("end", text[pos:m.start()], tags)
            tok = m.group(0)
            if tok.startswith("***"):
                self.inline(tok[3:-3], *(tags + ("bolditalic",)))
            elif tok.startswith("**"):
                self.inline(tok[2:-2], *(tags + ("bold",)))
            elif tok.startswith("`"):
                t.insert("end", tok[1:-1], tags + ("code",))
            elif tok.startswith("["):
                label, url = re.match(r"\[([^\]]+)\]\(([^)]+)\)", tok).groups()
                tag = f"link{len(t.tag_names())}"
                t.tag_configure(tag, foreground=self.link_color(), underline=True)
                t.tag_bind(tag, "<Button-1>", lambda _e, u=url: webbrowser.open(u))
                t.tag_bind(tag, "<Enter>", lambda _e: t.configure(cursor="hand2"))
                t.tag_bind(tag, "<Leave>", lambda _e: t.configure(cursor="arrow"))
                t.insert("end", label, tags + (tag,))
            else:
                self.inline(tok[1:-1], *(tags + ("italic",)))
            pos = m.end()
        if pos < len(text):
            t.insert("end", text[pos:], tags)

    TABLE_SEP = re.compile(r"\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*")
    LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")

    @staticmethod
    def split_row(line):
        """'| a | b |' -> ['a', 'b'] (\\| inside a cell is a literal bar)."""
        s = line.strip()
        if s.startswith("|"):
            s = s[1:]
        if s.endswith("|") and not s.endswith("\\|"):
            s = s[:-1]
        return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", s)]

    def is_table_start(self, lines, i):
        if i + 1 >= len(lines) or "|" not in lines[i]:
            return False
        if not self.TABLE_SEP.fullmatch(lines[i + 1].strip()) or "-" not in lines[i + 1]:
            return False
        return len(self.split_row(lines[i])) == len(self.split_row(lines[i + 1]))

    def table(self, header, aligns, rows):
        """A markdown table as a grid of cells (embedded in the text). Cell text is shown without
        the ** / * / ` marks; a cell holding a [link](url) turns blue and opens it when clicked."""
        from ymir.ui.app import window
        t = self.text
        ncols = len(header)
        rows = [(r + [""] * ncols)[:ncols] for r in rows]

        def plain(s):
            s = self.LINK_RE.sub(lambda m: m.group(1), s)
            return re.sub(r"\*\*\*(.+?)\*\*\*|\*\*(.+?)\*\*|`([^`]+)`|(?<![\w*])\*([^*\s][^*]*?)\*(?![\w*])",
                          lambda m: next(g for g in m.groups() if g is not None), s)

        weights = []
        for c in range(ncols):
            longest = max(len(plain(x)) for x in [header[c]] + [r[c] for r in rows])
            weights.append(min(40, max(6, longest)))
        tw = t.winfo_width()
        self.img_w = tw             # a resize re-renders the page, so the table refits the new width
        self.has_images = True
        avail = max(160, (tw if tw > 100 else 520) - 70)
        wrap = [max(50, int(avail * w / sum(weights))) for w in weights]

        frame = tk.Frame(t, bg=window.App.FIELD_EDGE)
        anchor = {"l": "w", "c": "center", "r": "e"}
        for r, row in enumerate([header] + rows):
            is_head = r == 0
            bg = window.App.FIELD if is_head else (window.App.CARD if r % 2 else window.App.LOGBG)
            for c, cell in enumerate(row):
                link = self.LINK_RE.search(cell)
                whole_code = re.fullmatch(r"`[^`]+`", cell.strip()) is not None
                font = (window.App.FONT, 10, "bold") if is_head else ((window.App.MONO, 9) if whole_code else (window.App.FONT, 10))
                fg = window.App.ACCENT_TEXT if is_head else (window.App.ACCENT_SOFT if whole_code else window.App.TEXT)
                if link:
                    fg = self.link_color()
                    font = (font[0], font[1], "underline")
                lab = tk.Label(frame, text=plain(cell), font=font, fg=fg, bg=bg, wraplength=wrap[c],
                               justify={"l": "left", "c": "center", "r": "right"}[aligns[c]],
                               anchor=anchor[aligns[c]], padx=S(8), pady=S(4))
                if link:
                    url = link.group(2)
                    lab.configure(cursor="hand2")
                    lab.bind("<Button-1>", lambda _e, u=url: webbrowser.open(u))
                lab.grid(row=r, column=c, sticky="nsew", padx=(1 if c == 0 else 0, S(1)),
                         pady=(1 if r == 0 else 0, S(1)))
        for c in range(ncols):
            frame.grid_columnconfigure(c, weight=weights[c])
        self.tables.append(frame)
        t.window_create("end", window=frame, padx=0, pady=S(6))
        t.insert("end", "\n")

    def render(self, md):
        t = self.text
        in_code = False
        lines = strip_guide_comments(md.replace("\r\n", "\n")).split("\n")
        skip_to = 0                 # lines before this index were already used by a table
        for idx, raw in enumerate(lines):
            if idx < skip_to:
                continue
            line = raw.rstrip()
            if not in_code and self.is_table_start(lines, idx):
                header = self.split_row(lines[idx])
                aligns = []
                for spec in self.split_row(lines[idx + 1]):
                    left, right = spec.startswith(":"), spec.endswith(":")
                    aligns.append("c" if left and right else "r" if right else "l")
                end = idx + 2
                rows = []
                while end < len(lines) and lines[end].strip() and "|" in lines[end]:
                    rows.append(self.split_row(lines[end]))
                    end += 1
                self.table(header, aligns, rows)
                skip_to = end
                continue
            if line.strip().startswith("```"):
                in_code = not in_code
                continue
            if in_code:
                t.insert("end", (line or " ") + "\n", "codeblock")
                continue
            stripped = line.strip()
            if not stripped:
                t.insert("end", "\n", "dim")
                continue
            m = re.fullmatch(r'!\[([^\]]*)\]\(\s*([^)\s]+)(?:\s+"[^"]*")?\s*\)', stripped)
            if m:
                self.has_images = True
                src = m.group(2)
                web = is_web_url(src)
                status = self.web_status(src) if web else "ok"
                photo = self.load_image(src) if status == "ok" else None
                if photo is None and status == "loading":
                    t.insert("end", "Loading picture...\n", "dim")
                elif photo is None and web:
                    tag = f"link{len(t.tag_names())}"
                    t.tag_configure(tag, foreground=self.link_color(), underline=True)
                    t.tag_bind(tag, "<Button-1>", lambda _e, u=src: webbrowser.open(u))
                    t.tag_bind(tag, "<Enter>", lambda _e: t.configure(cursor="hand2"))
                    t.tag_bind(tag, "<Leave>", lambda _e: t.configure(cursor="arrow"))
                    t.insert("end", "Could not load the picture (no internet?) - ", "dim")
                    t.insert("end", "open it in the browser", (tag,))
                    t.insert("end", "\n")
                elif photo is None:
                    t.insert("end", f"[picture not found: {src}]\n", "dim")
                else:
                    self.photos.append(photo)
                    t.image_create("end", image=photo, padx=0, pady=S(6))
                    t.insert("end", "\n")
                continue
            m = re.match(r"(#{1,3})\s+(.*)", stripped)
            if m:
                level = len(m.group(1))
                if level == 2 and t.index("end-1c") not in ("1.0", self.div_end):
                    self.divider("h2")      # ridge marks where a new ## section starts
                self.inline(m.group(2), f"h{level}")
                t.insert("end", "\n")
                if level == 1:
                    self.divider("h1")      # bar under the # title
                continue
            if re.fullmatch(r"(-{3,}|\*{3,}|_{3,})", stripped):
                t.insert("end", "\u2500" * 48 + "\n", "rule")
                continue
            m = re.match(r"[-*+]\s+(.*)", stripped)
            if m:
                deep = (len(line) - len(line.lstrip())) >= 2
                tag = "bullet2" if deep else "bullet"
                t.insert("end", "\u25e6 " if deep else "\u2022 ", tag)
                self.inline(m.group(1), tag)
                t.insert("end", "\n")
                continue
            m = re.match(r"(\d+)[.)]\s+(.*)", stripped)
            if m:
                t.insert("end", f"{m.group(1)}. ", "bullet")
                self.inline(m.group(2), "bullet")
                t.insert("end", "\n")
                continue
            if stripped.startswith(">"):
                self.inline(stripped.lstrip("> ").strip(), "quote")
                t.insert("end", "\n")
                continue
            self.inline(stripped, )
            t.insert("end", "\n")

    @staticmethod
    def link_color():
        """Links are always blue (whatever the theme's accent is); a darker blue on light themes."""
        from ymir.ui.app import window
        try:
            c = window.App.CARD.lstrip("#")
            lum = 0.299 * int(c[0:2], 16) + 0.587 * int(c[2:4], 16) + 0.114 * int(c[4:6], 16)
        except (ValueError, IndexError, AttributeError):
            lum = 0
        return "#1a5fd0" if lum > 150 else "#4da3ff"

    def setup_tags(self):
        from ymir.ui.app import window
        t, f = self.text, window.App.FONT
        t.tag_configure("h1", font=(f, 16, "bold"), spacing1=10, spacing3=6)
        t.tag_configure("h2", font=(f, 13, "bold"), foreground=window.App.ACCENT_TEXT, spacing1=10, spacing3=4)
        t.tag_configure("h3", font=(f, 11, "bold"), spacing1=8, spacing3=2)
        t.tag_configure("bold", font=(f, 10, "bold"))
        t.tag_configure("italic", font=(f, 10, "italic"))
        t.tag_configure("bolditalic", font=(f, 10, "bold italic"))
        t.tag_configure("code", font=(window.App.MONO, 9), background=window.App.LOGBG, foreground=window.App.ACCENT_SOFT)
        t.tag_configure("codeblock", font=(window.App.MONO, 9), background=window.App.LOGBG, lmargin1=12,
                        lmargin2=12, spacing1=0, spacing3=0)
        t.tag_configure("quote", foreground=window.App.SUB, lmargin1=14, lmargin2=14)
        t.tag_configure("bullet", lmargin1=14, lmargin2=30)
        t.tag_configure("bullet2", lmargin1=36, lmargin2=52)
        t.tag_configure("rule", font=(f, 4), foreground=window.App.BORDER)
        t.tag_configure("dim", foreground=window.App.SUB)
        t.tag_configure("link", foreground=self.link_color(), underline=True)
        t.tag_bind("link", "<Enter>", lambda _e: t.configure(cursor="hand2"))
        t.tag_bind("link", "<Leave>", lambda _e: t.configure(cursor="arrow"))
