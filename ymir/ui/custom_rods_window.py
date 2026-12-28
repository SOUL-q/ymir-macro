"""ymir: ui.custom_rods_window. The window that makes or edits a custom rod."""
import base64
import cv2
import json
import numpy as np
import os
import tkinter as tk
from tkinter import filedialog

from ymir.fisch import custom_rods as rods
from ymir.paths import asset_path
from ymir.ui.clipboard import clipboard_image
from ymir.ui.file_drop import enable_file_drop
from ymir.ui.scaling import S


TYPES = [("Pictures", "*.png *.jpg *.jpeg *.bmp"), ("All files", "*.*")]
MARK = {"bar": "#22d3ee", "fish": "#f472b6"}
LIMIT = {"bar": rods.MAX_BAR, "fish": rods.MAX_FISH}


class CustomRodWindow(tk.Toplevel):
    def __init__(self, parent, name, on_save):
        from ymir.ui.app import window
        from ymir.ui import titlebar
        super().__init__(parent)
        A = self.A = window.App
        self.on_save, self.old_name = on_save, name
        self.title("Edit rod" if name else "New rod")
        self.configure(bg=A.BG)
        self.attributes("-topmost", True)
        try:
            self.iconbitmap(asset_path("ymir.ico"))
        except (tk.TclError, OSError):
            pass
        self.load(name)
        self.zoom, self.fitted, self.off = 1.0, 1.0, [0.0, 0.0]
        self.found, self.grab_at, self.redraw_job = None, (0, 0), None

        self.build_header(name)
        self.build_footer()                 # packed first so it is never pushed off screen
        body = tk.Frame(self, bg=A.BG)
        body.pack(fill="both", expand=True, padx=S(18))
        self.side = tk.Frame(body, bg=A.BG, width=S(290))
        self.side.pack(side="right", fill="y", padx=(S(14), 0))
        self.side.pack_propagate(False)
        self.stage = tk.Frame(body, bg=A.BG)
        self.stage.pack(side="left", fill="both", expand=True)
        self.build_colour_stage()
        self.build_picture_stage()

        w = min(S(1140), self.winfo_screenwidth() - S(60))
        h = min(S(740), self.winfo_screenheight() - S(100))
        self.geometry(f"{w}x{h}+{(self.winfo_screenwidth() - w) // 2}+{max(0, (self.winfo_screenheight() - h) // 3)}")
        self.minsize(min(w, S(880)), min(h, S(620)))
        self.bind("<Control-v>", self.on_ctrl_v)
        self.bind("<Control-V>", self.on_ctrl_v)
        self.bind("<Control-z>", lambda _e: self.undo())
        self.bind("<Escape>", lambda _e: self.destroy())
        try:
            titlebar.style_title_bar(self, A.BG)
        except Exception:  # noqa: BLE001
            pass
        enable_file_drop(self, self.dropped)
        self.show_mode()
        self.lift()
        self.focus_force()

    def load(self, name):
        data, self.shot = {}, None
        self.pics = {"bar": None, "fish": None}
        if name:
            folder = rods.rod_dir(name)
            try:
                with open(os.path.join(folder, "rod.json"), encoding="utf-8") as fh:
                    data = json.load(fh)
            except (OSError, ValueError):
                pass
            self.shot = rods.read_picture(os.path.join(folder, "shot.png"), cv2.IMREAD_COLOR)
            for kind in self.pics:
                self.pics[kind] = rods.read_picture(os.path.join(folder, kind + ".png"))
        self.points = {k: [tuple(p) for p in data.get(k + "_points", [])] for k in MARK}
        self.colors = {k: [tuple(c) for c in data.get(k, [])] for k in MARK}
        self.mode = "Pictures" if data.get("mode") == "Pictures" else "Colour"
        self.tol = int(data.get("tol", 20))
        self.kind = "bar"

    # ----- small parts -----
    def text(self, parent, value="", size=9, bold=False, sub=False, **kw):
        bg = kw.pop("bg", parent.cget("bg"))
        return tk.Label(parent, text=value, bg=bg, fg=self.A.SUB if sub else self.A.TEXT, anchor="w",
                        justify="left", font=(self.A.FONT, size, "bold") if bold else (self.A.FONT, size), **kw)

    def button(self, parent, value, command, primary=False):
        A = self.A
        base, hot = (A.ACCENT_BG, A.ACCENT_BG_HOVER) if primary else (A.CARD, A.LOGBG)
        b = tk.Label(parent, text=value, bg=base, fg=A.ACCENT_TEXT if primary else A.TEXT,
                     font=(A.FONT, 9, "bold"), padx=S(14), pady=S(7), cursor="hand2",
                     highlightthickness=1, highlightbackground=A.ACCENT_LINE if primary else A.BORDER)
        b.bind("<Button-1>", lambda _e: command())
        b.bind("<Enter>", lambda _e: b.configure(bg=hot, highlightbackground=A.ACCENT_LINE))
        b.bind("<Leave>", lambda _e: b.configure(
            bg=base, highlightbackground=A.ACCENT_LINE if primary else A.BORDER))
        return b

    def card(self, parent, **pack):
        box = tk.Frame(parent, bg=self.A.CARD, highlightthickness=1, highlightbackground=self.A.BORDER)
        box.pack(**pack)
        return box

    def photo(self, img):
        ok, data = cv2.imencode(".png", img)
        return tk.PhotoImage(master=self, data=base64.b64encode(data.tobytes())) if ok else None

    def say(self, message, good=None):
        self.status.configure(text=message, fg=self.A.SUB if good is None else "#34d399" if good else "#f87171")

    # ----- layout -----
    def build_header(self, name):
        head = tk.Frame(self, bg=self.A.BG)
        head.pack(fill="x", padx=S(18), pady=(S(14), S(12)))
        words = tk.Frame(head, bg=self.A.BG)
        words.pack(side="left")
        self.text(words, "Edit rod" if name else "New rod", 15, True).pack(fill="x")
        self.text(words, "Show the macro what this rod's reel looks like.", sub=True).pack(fill="x")
        switch = tk.Frame(head, bg=self.A.BORDER, padx=1, pady=1)
        switch.pack(side="right")
        self.tabs = {}
        for value, label in (("Colour", "Pick colours"), ("Pictures", "Use pictures")):
            tab = tk.Label(switch, text=label, font=(self.A.FONT, 9, "bold"), padx=S(14), pady=S(7),
                           cursor="hand2")
            tab.pack(side="left")
            tab.bind("<Button-1>", lambda _e, v=value: self.set_mode(v))
            self.tabs[value] = tab
        self.name_var = tk.StringVar(value=name or "")
        field = tk.Entry(head, textvariable=self.name_var, width=22, font=(self.A.FONT, 10), fg=self.A.TEXT,
                         bg=self.A.LOGBG, relief="flat", insertbackground=self.A.TEXT, highlightthickness=1,
                         highlightbackground=self.A.BORDER, highlightcolor=self.A.ACCENT)
        field.pack(side="right", ipady=S(6), padx=(S(8), S(14)))
        self.text(head, "Rod name").pack(side="right")
        if not name:
            field.focus_set()

    def build_footer(self):
        foot = tk.Frame(self, bg=self.A.BG)
        foot.pack(side="bottom", fill="x", padx=S(18), pady=S(14))
        self.button(foot, "Save rod", self.save, True).pack(side="right")
        self.button(foot, "Test detection", self.test).pack(side="right", padx=S(8))
        self.button(foot, "Cancel", self.destroy).pack(side="right")
        self.status = self.text(foot, sub=True, wraplength=S(620))
        self.status.pack(side="left", fill="x", expand=True)

    def build_colour_stage(self):
        self.color_stage = tk.Frame(self.stage, bg=self.A.BG)
        tools = tk.Frame(self.color_stage, bg=self.A.BG)
        tools.pack(fill="x", pady=(0, S(8)))
        self.button(tools, "Paste (Ctrl+V)", self.paste).pack(side="left")
        self.button(tools, "Open file", self.open_shot).pack(side="left", padx=S(8))
        self.button(tools, "Fit", self.fit).pack(side="right")
        self.button(tools, "Zoom to reel", self.zoom_reel).pack(side="right", padx=S(8))
        self.text(self.color_stage, "Scroll to zoom, right-drag to move.", sub=True).pack(side="bottom", fill="x")
        frame = self.card(self.color_stage, fill="both", expand=True)
        self.cv = tk.Canvas(frame, bg=self.A.LOGBG, highlightthickness=0, width=1, height=1)
        self.cv.pack(fill="both", expand=True)
        self.cv.bind("<Configure>", lambda _e: self.fit())
        self.cv.bind("<ButtonPress-1>", self.mark)
        self.cv.bind("<MouseWheel>", lambda e: self.zoom_at(e, 1.25 if e.delta > 0 else 0.8))
        self.cv.bind("<Button-4>", lambda e: self.zoom_at(e, 1.25))
        self.cv.bind("<Button-5>", lambda e: self.zoom_at(e, 0.8))
        for button in (2, 3):
            self.cv.bind(f"<ButtonPress-{button}>", lambda e: setattr(self, "grab_at", (e.x, e.y)))
            self.cv.bind(f"<B{button}-Motion>", self.pan)

    def build_picture_stage(self):
        self.pic_stage = tk.Frame(self.stage, bg=self.A.BG)
        self.slots, self.previews = {}, {}
        for kind, title in (("bar", "Bar picture"), ("fish", "Fish picture")):
            box = self.card(self.pic_stage, fill="both", expand=True, pady=(0, S(10)))
            head = tk.Frame(box, bg=self.A.CARD)
            head.pack(fill="x", padx=S(12), pady=S(10))
            self.text(head, title, 10, True).pack(side="left")
            self.button(head, "Open file", lambda k=kind: self.open_picture(k)).pack(side="right")
            self.button(head, "Paste", lambda k=kind: self.paste(k)).pack(side="right", padx=S(8))
            view = tk.Canvas(box, bg=self.A.LOGBG, highlightthickness=0, width=1, height=1, cursor="hand2")
            view.pack(fill="both", expand=True, padx=S(12), pady=(0, S(12)))
            view.bind("<Configure>", lambda _e, k=kind: self.show_picture(k))
            view.bind("<Button-1>", lambda _e, k=kind: self.pick_kind(k))
            self.slots[kind], self.previews[kind] = box, view

    def step(self, number, title, help_text, kind=None):
        box = self.card(self.side, fill="x", pady=(0, S(8)))
        inner = tk.Frame(box, bg=self.A.CARD)
        inner.pack(fill="x", padx=S(12), pady=S(10))
        head = tk.Frame(inner, bg=self.A.CARD)
        head.pack(fill="x")
        tk.Label(head, text=str(number), font=(self.A.FONT, 9, "bold"), width=2, bg=self.A.ACCENT_BG,
                 fg=self.A.ACCENT_TEXT).pack(side="left", padx=(0, S(8)))
        self.text(head, title, 10, True).pack(side="left")
        note = self.text(inner, help_text, sub=True, wraplength=S(255))
        note.pack(fill="x", pady=(S(4), 0))
        if kind:
            self.step_boxes[kind] = box
            for widget in (box, inner, head, note, *head.winfo_children()):
                widget.bind("<Button-1>", lambda _e: self.pick_kind(kind))
                widget.configure(cursor="hand2")
        return inner

    def build_side(self):
        for child in self.side.winfo_children():
            child.destroy()
        self.step_boxes = {}
        if self.mode == "Colour":
            self.step(1, "Add a screenshot",
                      "Take it while reeling. Press Print Screen or Win+Shift+S, then Ctrl+V here.")
            for number, kind, title, tip in (
                    (2, "bar", "Mark the bar", "Click up to 4 different colours on the bar."),
                    (3, "fish", "Mark the fish", "Click up to 2 colours on the fish marker.")):
                inner = self.step(number, title, tip, kind)
                row = tk.Frame(inner, bg=self.A.CARD)
                row.pack(fill="x", pady=(S(8), 0))
                for i in range(LIMIT[kind]):
                    chip = tk.Frame(row, width=S(30), height=S(22), highlightthickness=1, bg=self.A.LOGBG,
                                    highlightbackground=self.A.BORDER)
                    if i < len(self.colors[kind]):
                        b, g, r = self.colors[kind][i]
                        chip.configure(bg=f"#{r:02x}{g:02x}{b:02x}", highlightbackground=MARK[kind],
                                       cursor="hand2")
                        chip.bind("<Button-1>", lambda _e, k=kind, n=i: self.remove(k, n))
                    chip.pack(side="left", padx=(0, S(6)))
            self.build_tolerance()
        else:
            self.step(1, "Snip the bar", "Press Win+Shift+S and cut tightly around the bar, then Paste.")
            self.step(2, "Snip the fish", "Cut tightly around the fish marker, with as little bar as possible.")
            self.step(3, "Test it", "Use a full screenshot taken at the resolution you play at. "
                                    "A plain one-colour bar works better with Pick colours.")
        self.paint_active()

    def build_tolerance(self):
        box = self.card(self.side, fill="x")
        inner = tk.Frame(box, bg=self.A.CARD)
        inner.pack(fill="x", padx=S(12), pady=S(10))
        head = tk.Frame(inner, bg=self.A.CARD)
        head.pack(fill="x")
        self.text(head, "Colour tolerance", 10, True).pack(side="left")
        value = self.text(head, str(self.tol), 10, True)
        value.pack(side="right")
        width, height, pad = S(260), S(22), S(8)
        line = tk.Canvas(inner, width=width, height=height, bg=self.A.CARD, highlightthickness=0, cursor="hand2")
        line.pack(pady=S(4))

        def draw():
            line.delete("all")
            x, mid = pad + (width - 2 * pad) * self.tol / 80, height // 2
            line.create_line(pad, mid, width - pad, mid, fill=self.A.BORDER, width=S(4), capstyle="round")
            line.create_line(pad, mid, x, mid, fill=self.A.ACCENT, width=S(4), capstyle="round")
            line.create_oval(x - S(7), mid - S(7), x + S(7), mid + S(7), fill=self.A.ACCENT, outline="")

        def move(e):
            self.tol = int(round(max(0.0, min(1.0, (e.x - pad) / (width - 2 * pad))) * 80))
            value.configure(text=str(self.tol))
            self.found = None
            draw()

        line.bind("<Button-1>", move)
        line.bind("<B1-Motion>", move)
        draw()
        self.text(inner, "Raise it if the bar is missed. Lower it if scenery is picked up.", sub=True,
                  wraplength=S(255)).pack(fill="x")

    def paint_active(self):
        for kind, box in self.step_boxes.items():
            box.configure(highlightbackground=MARK[kind] if kind == self.kind else self.A.BORDER)
        for kind, box in self.slots.items():
            box.configure(highlightbackground=MARK[kind] if kind == self.kind else self.A.BORDER)

    def pick_kind(self, kind):
        self.kind = kind
        self.paint_active()

    def set_mode(self, mode):
        self.mode, self.found = mode, None
        self.show_mode()

    def show_mode(self):
        for value, tab in self.tabs.items():
            on = value == self.mode
            tab.configure(bg=self.A.ACCENT_BG if on else self.A.CARD,
                          fg=self.A.ACCENT_TEXT if on else self.A.SUB)
        self.color_stage.pack_forget()
        self.pic_stage.pack_forget()
        stage = self.color_stage if self.mode == "Colour" else self.pic_stage
        stage.pack(fill="both", expand=True)
        self.build_side()
        self.say("")

    # ----- getting pictures in -----
    def on_ctrl_v(self, e):
        if isinstance(e.widget, tk.Entry):
            return None                 # typing a name: paste text as usual
        self.paste()
        return "break"

    def paste(self, kind=None):
        img = clipboard_image()
        if img is None:
            return self.say("There is no picture on the clipboard. Take a snip, then paste again.", False)
        self.take(img, kind)

    def dropped(self, paths):
        img = rods.read_picture(paths[0], cv2.IMREAD_UNCHANGED if self.mode == "Pictures" else cv2.IMREAD_COLOR)
        if img is None:
            return self.say("That file is not a picture.", False)
        self.take(img)

    def ask_picture(self, flags):
        path = filedialog.askopenfilename(parent=self, filetypes=TYPES)
        if not path:
            return None
        img = rods.read_picture(path, flags)
        if img is None:
            self.say("Could not read that picture.", False)
        return img

    def open_shot(self):
        img = self.ask_picture(cv2.IMREAD_COLOR)
        if img is not None:
            self.take(img)

    def open_picture(self, kind):
        img = self.ask_picture(cv2.IMREAD_UNCHANGED)
        if img is not None:
            self.take(img, kind)

    def take(self, img, kind=None):
        """A new picture: the screenshot in colour mode, else the bar or fish picture."""
        if self.mode == "Colour":
            self.shot = img if img.ndim == 3 and img.shape[2] == 3 else cv2.cvtColor(
                img, cv2.COLOR_GRAY2BGR if img.ndim == 2 else cv2.COLOR_BGRA2BGR)
            self.clear()
            self.fit()
            return self.say("Screenshot added. Now click the bar.", True)
        kind = kind or self.kind
        if rods.too_plain(img):
            return self.say("That picture is one flat colour. Include some edge, or use Pick colours.", False)
        self.pics[kind] = img
        self.show_picture(kind)
        self.pick_kind("fish" if kind == "bar" else "bar")
        self.say(f"{kind.title()} picture added.", True)

    def show_picture(self, kind):
        view, img = self.previews[kind], self.pics[kind]
        view.delete("all")
        w, h = max(view.winfo_width(), 2), max(view.winfo_height(), 2)
        if img is None:
            view.create_text(w // 2, h // 2, fill=self.A.SUB, font=(self.A.FONT, 10),
                             text="Paste a snip or open a file")
            return
        k = min(8.0, (w - S(20)) / img.shape[1], (h - S(12)) / img.shape[0])
        if k <= 0:
            return
        size = (max(1, int(img.shape[1] * k)), max(1, int(img.shape[0] * k)))
        view.image = self.photo(cv2.resize(img, size, interpolation=cv2.INTER_NEAREST if k > 1 else cv2.INTER_AREA))
        view.create_image(w // 2, h // 2, image=view.image)

    # ----- the screenshot -----
    def view_size(self):
        return max(self.cv.winfo_width(), 2), max(self.cv.winfo_height(), 2)

    def fit(self):
        """The whole screenshot, as large as the area allows, in the middle."""
        if self.shot is not None:
            (vw, vh), (h, w) = self.view_size(), self.shot.shape[:2]
            self.zoom = self.fitted = min(vw / w, vh / h)
            self.off = [0.0, 0.0]
        self.draw()

    def keep_inside(self):
        """Centre a side that is smaller than the view; never scroll past an edge."""
        h, w = self.shot.shape[:2]
        for i, (view, size) in enumerate(zip(self.view_size(), (w, h))):
            seen = view / self.zoom
            self.off[i] = (size - seen) / 2 if seen >= size else max(0.0, min(size - seen, self.off[i]))

    def zoom_to(self, x, y, w, h):
        """Show this part of the screenshot (in pixels)."""
        vw, vh = self.view_size()
        self.zoom = max(self.fitted, min(24.0, vw / w, vh / h))
        self.off = [x + w / 2 - vw / self.zoom / 2, y + h / 2 - vh / self.zoom / 2]
        self.draw()

    def zoom_reel(self):
        if self.shot is None:
            return self.say("Add a screenshot first.", False)
        h, w = self.shot.shape[:2]
        if w / h > 4:               # already a snip of the reel
            return self.fit()
        self.zoom_to(w * 0.29, h * 0.81, w * 0.42, h * 0.09)

    def draw(self):
        self.cv.delete("all")
        vw, vh = self.view_size()
        if self.shot is None:
            self.cv.create_text(vw // 2, vh // 2 - S(14), fill=self.A.TEXT, font=(self.A.FONT, 13, "bold"),
                                text="Paste a screenshot here")
            self.cv.create_text(vw // 2, vh // 2 + S(14), fill=self.A.SUB, font=(self.A.FONT, 9),
                                text="Ctrl+V, drag a file in, or use Open file")
            self.cv.configure(cursor="arrow")
            return
        self.cv.configure(cursor="crosshair")
        self.keep_inside()
        # only the visible part is scaled, so deep zoom stays quick
        matrix = np.float32([[self.zoom, 0, -self.off[0] * self.zoom], [0, self.zoom, -self.off[1] * self.zoom]])
        back = tuple(int(self.A.LOGBG[i:i + 2], 16) for i in (5, 3, 1))
        view = cv2.warpAffine(self.shot, matrix, (vw, vh), borderValue=back,
                              flags=cv2.INTER_NEAREST if self.zoom >= 1 else cv2.INTER_AREA)
        self.image = self.photo(view)
        self.cv.create_image(0, 0, anchor="nw", image=self.image)

        def screen(px, py):
            return (px - self.off[0]) * self.zoom, (py - self.off[1]) * self.zoom

        for kind, colour in MARK.items():
            for i, (px, py) in enumerate(self.points[kind]):
                x, y = screen(px + 0.5, py + 0.5)
                self.cv.create_oval(x - S(7), y - S(7), x + S(7), y + S(7), outline=colour, width=2)
                self.cv.create_text(x, y - S(16), text=str(i + 1), fill=colour,
                                    font=(self.A.FONT, 8, "bold"))
        if self.found:
            top, bottom, left, right, fish = self.found
            for x, colour in ((left, "#34d399"), (right, "#34d399"), (fish, "#f87171")):
                self.cv.create_line(*screen(x, top - 6), *screen(x, bottom + 6), fill=colour, width=3)

    def mark(self, e):
        if self.shot is None:
            return
        x, y = int(self.off[0] + e.x / self.zoom), int(self.off[1] + e.y / self.zoom)
        h, w = self.shot.shape[:2]
        if not (0 <= x < w and 0 <= y < h):
            return
        kind = self.kind
        if len(self.colors[kind]) >= LIMIT[kind]:
            return self.say(f"All {LIMIT[kind]} {kind} colours are used. Click a swatch to remove one.", False)
        self.points[kind].append((x, y))
        self.colors[kind].append(tuple(int(v) for v in self.shot[y, x]))
        self.found = None
        if kind == "bar" and len(self.colors[kind]) == LIMIT[kind] and not self.colors["fish"]:
            self.kind = "fish"
            self.say("Bar done. Now click the fish.", True)
        self.build_side()
        self.draw()

    def remove(self, kind, index):
        del self.colors[kind][index]
        if index < len(self.points[kind]):
            del self.points[kind][index]
        self.kind, self.found = kind, None
        self.build_side()
        self.draw()

    def undo(self):
        if self.mode == "Colour" and self.colors[self.kind]:
            self.remove(self.kind, len(self.colors[self.kind]) - 1)

    def clear(self):
        self.points = {k: [] for k in MARK}
        self.colors = {k: [] for k in MARK}
        self.kind, self.found = "bar", None
        self.build_side()
        self.draw()

    def zoom_at(self, e, factor):
        if self.shot is None:
            return
        new = max(self.fitted, min(24.0, self.zoom * factor))
        for i, at in enumerate((e.x, e.y)):
            self.off[i] += at / self.zoom - at / new
        self.zoom = new
        self.draw()

    def pan(self, e):
        if self.shot is None:
            return
        for i, (now, before) in enumerate(zip((e.x, e.y), self.grab_at)):
            self.off[i] -= (now - before) / self.zoom
        self.grab_at = (e.x, e.y)
        self.draw()

    # ----- test and save -----
    def draft(self):
        rod = rods.Rod("", {"mode": "Colour", "tol": self.tol, **self.colors})
        rod.mode = self.mode
        if rod.mode == "Pictures":
            rod.pics = {k: rods.as_template(v) for k, v in self.pics.items() if v is not None}
        return rod

    def missing(self, rod):
        if rod.ready():
            return ""
        return ("Add both the bar and the fish picture first." if rod.mode == "Pictures"
                else "Mark at least one bar colour and one fish colour first.")

    def test(self):
        rod = self.draft()
        if self.missing(rod):
            return self.say(self.missing(rod), False)
        img = self.shot if self.mode == "Colour" else None
        if img is None:
            img = clipboard_image()
            if img is None or img.shape[1] < 800 or img.shape[0] < 500:
                img = self.ask_picture(cv2.IMREAD_COLOR)
        if img is None:
            return
        region = rod.find(img)
        if not region:
            return self.say("Reel not found. It needs a full screenshot; then try other colours or tolerance.", False)
        H, W = img.shape[:2]
        x, y, w, h = rod.box_area(region)
        x0, y0 = int(W * x / 100), int(H * y / 100)
        strip = img[y0:y0 + int(H * h / 100) + 1, x0:x0 + int(W * w / 100)]
        rod.reset()
        hit = rod.read(strip)
        if not hit or hit[0] is None:
            return self.say("Found the reel, but not both the bar and the fish in it.", False)
        left, right, fish = hit[1] - hit[2] / 2, hit[1] + hit[2] / 2, hit[0]
        if self.mode == "Colour":
            self.found = (y0, y0 + strip.shape[0], x0 + left, x0 + right, x0 + fish)
            self.zoom_to(x0, y0 - strip.shape[0], strip.shape[1], strip.shape[0] * 3)
        else:
            out = strip.copy()
            for at, colour in ((left, (153, 211, 52)), (right, (153, 211, 52)), (fish, (113, 113, 248))):
                cv2.line(out, (int(at), 0), (int(at), out.shape[0] - 1), colour, 2)
            k = S(760) / out.shape[1]
            show = tk.Toplevel(self)
            show.title("Test result")
            show.attributes("-topmost", True)
            show.image = self.photo(cv2.resize(out, None, fx=k, fy=k, interpolation=cv2.INTER_NEAREST))
            tk.Label(show, image=show.image, bd=0).pack()
        self.say("Found it. Green lines are the bar ends, red is the fish.", True)

    def save(self):
        name = rods.clean_name(self.name_var.get())
        rod = self.draft()
        if not name or name == rods.OFF:
            return self.say("Give the rod a name first.", False)
        if self.missing(rod):
            return self.say(self.missing(rod), False)
        taken = [n for n in rods.rod_names() if n != self.old_name]
        if name.lower() in (n.lower() for n in taken):
            return self.say("Another rod already has that name.", False)
        try:
            if self.old_name and self.old_name != name:
                os.rename(rods.rod_dir(self.old_name), rods.rod_dir(name))
                self.old_name = name
            folder = rods.rod_dir(name)
            os.makedirs(folder, exist_ok=True)
            if self.shot is not None:
                rods.write_picture(os.path.join(folder, "shot.png"), self.shot)
            for kind, img in self.pics.items():
                if img is not None:
                    rods.write_picture(os.path.join(folder, kind + ".png"), img)
            data = {"mode": rod.mode, "tol": self.tol, "bar": self.colors["bar"], "fish": self.colors["fish"],
                    "bar_points": self.points["bar"], "fish_points": self.points["fish"]}
            with open(os.path.join(folder, "rod.json"), "w", encoding="utf-8") as fh:
                json.dump(data, fh)
        except OSError as e:
            return self.say(f"Could not save: {e}", False)
        self.on_save(name)
        self.destroy()
