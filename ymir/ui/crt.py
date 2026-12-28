"""ymir: ui.crt."""
from tkinter import font as tkfont
import base64
import cv2
import numpy as np
import tkinter as tk

from ymir.config import IS_MAC
from ymir.themes import _mix
from ymir.ui.app.window import App
from ymir.ui.scaling import S, ScaledCanvas, unS
from ymir import state as state_mod
from ymir.ui import scaling


def crt_glass(master, w, h, screen, radius):
    """A w x h picture of an old monitor's glass: scanlines, dark edges, a little glare and a thin
    rim. *radius* rounds the corners (0 = square)."""
    def bgr(colour):
        return np.array([int(colour[i:i + 2], 16) for i in (5, 3, 1)], np.float32)

    # the shading is smooth, so it is worked out small and stretched (quick at any window size)
    sw, sh = min(w, 160), min(h, 160)
    nx = (np.arange(sw, dtype=np.float32) + 0.5) / sw * 2 - 1
    ny = ((np.arange(sh, dtype=np.float32) + 0.5) / sh * 2 - 1)[:, None]
    light = 1.22 - 0.30 * nx ** 4 - 0.30 * ny ** 4 - 0.12 * (nx ** 2 + ny ** 2)
    glare = 7 * np.clip(1 - (nx + 0.45) ** 2 - ((ny + 1) * 1.5) ** 2, 0, 1)
    img = cv2.resize(bgr(screen) * light[..., None], (w, h))
    img[::3] *= 0.72                                                   # scanlines
    img += cv2.resize(glare, (w, h))[..., None]

    # the rim and rounded corners: signed distance to the outline, only along the four edges
    r = min(radius, w // 2, h // 2)
    rim, outside = bgr(_mix(screen, App.TEXT, 0.16)), bgr(App.CARD)
    m = min(r + 3, (h + 1) // 2, (w + 1) // 2)
    for y0, y1, x0, x1 in ((0, m, 0, w), (h - m, h, 0, w), (m, h - m, 0, m), (m, h - m, w - m, w)):
        if y1 <= y0 or x1 <= x0:
            continue
        qx = np.abs(np.arange(x0, x1, dtype=np.float32) - (w - 1) / 2) - ((w - 1) / 2 - r)
        qy = np.abs(np.arange(y0, y1, dtype=np.float32)[:, None] - (h - 1) / 2) - ((h - 1) / 2 - r)
        dist = np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - r
        edge = np.clip(1 - np.abs(dist + (1 if r else 0)), 0, 1)[..., None]
        part = img[y0:y1, x0:x1]
        part[:] = part * (1 - edge) + rim * edge
        if r:
            inside = np.clip(0.5 - dist, 0, 1)[..., None]
            part[:] = part * inside + outside * (1 - inside)
    png = cv2.imencode(".png", np.clip(img, 0, 255).astype(np.uint8), [cv2.IMWRITE_PNG_COMPRESSION, 1])[1]
    return tk.PhotoImage(master=master, data=base64.b64encode(png.tobytes()))


class CrtScreen(ScaledCanvas):
    """The activity log drawn like an old monitor: scanlines, dark edges, a soft glow and a
    blinking cursor. *source* is a Text widget (never shown) that holds the lines and colours."""
    PAD_X, PAD_Y, RADIUS, BLINK_MS = 14, 11, 4, 530

    def __init__(self, parent, source):
        self.font = tkfont.Font(family=App.MONO, size=9)
        self.bold = tkfont.Font(family=App.MONO, size=9, weight="bold")
        self.line_h = round(unS(self.font.metrics("linespace"))) + 3
        super().__init__(parent, width=1, height=8 * self.line_h + 2 * self.PAD_Y, bg=App.CARD,
                         highlightthickness=0, bd=0)
        self.source = source
        self.screen = _mix(App.LOGBG, App.ACCENT, 0.035)      # a faint "phosphor" tint
        self.offset = 0                 # rows scrolled up from the newest one
        self.max_offset = 0
        self.back = self.cursor = self.job = self.blink_job = None
        self.glass_size = self.resize_job = None
        self.cursor_on = True
        self.drag_y = 0
        self.bind("<Configure>", lambda _e: self._resize_soon())
        self.bind("<MouseWheel>", lambda e: self.scroll(3 if e.delta > 0 else -3))
        self.bind("<Button-4>", lambda _e: self.scroll(3))
        self.bind("<Button-5>", lambda _e: self.scroll(-3))
        self.bind("<Button-1>", lambda e: setattr(self, "drag_y", e.y))
        self.bind("<B1-Motion>", self._drag)
        self.bind("<Button-2>" if IS_MAC else "<Button-3>", lambda _e: self._copy())
        self.bind("<Destroy>", lambda _e: self._stop())
        self._blink()

    def refresh(self):
        """The log changed: jump to the newest line and redraw (once, however many lines came)."""
        self.offset = 0
        self._schedule()

    def scroll(self, rows):
        offset = max(0, min(self.max_offset, self.offset + rows))
        if offset != self.offset:
            self.offset = offset
            self._schedule()

    def _drag(self, e):
        rows = int((e.y - self.drag_y) / self.line_h)
        if rows:
            self.drag_y += rows * self.line_h
            self.scroll(rows)

    def _copy(self):
        self.clipboard_clear()
        self.clipboard_append(self.source.get("1.0", "end-1c"))

    def _schedule(self):
        if self.job is None:
            self.job = self.after_idle(self._draw)

    def _stop(self):
        for job in (self.job, self.blink_job, self.resize_job):
            if job:
                self.after_cancel(job)
        self.job = self.blink_job = self.resize_job = None

    def _blink(self):
        self.cursor_on = not self.cursor_on
        if self.cursor:
            self.itemconfigure(self.cursor, state="normal" if self.cursor_on else "hidden")
        self.blink_job = self.after(self.BLINK_MS, self._blink)

    def _resize_soon(self):
        """While an edge is being dragged, wait for a pause before painting the glass again."""
        if self.back is None:
            self._resize()
            return
        if self.resize_job:
            self.after_cancel(self.resize_job)
        self.resize_job = self.after(40, self._resize)

    def _resize(self):
        """Paint the glass (only when the size changes)."""
        self.resize_job = None
        w, h = self.winfo_width(), self.winfo_height()
        if w < 8 or h < 8 or (w, h) == self.glass_size:
            return                      # only moved, or shown again: keep the picture
        self.glass_size = (w, h)
        self.back = crt_glass(self, S(w), S(h), self.screen, S(self.RADIUS))
        self._schedule()

    def _rows(self, width):
        """The log as screen rows: each a list of (column, text, tag), long lines wrapped."""
        lines, line, tags = [], [], set()
        for kind, value, _index in self.source.dump("1.0", "end-1c", text=True, tag=True):
            if kind == "tagon":
                tags.add(value)
            elif kind == "tagoff":
                tags.discard(value)
            elif kind == "text":
                tag = next((t for t in tags if t != "sel"), "")
                for i, part in enumerate(value.split("\n")):
                    if i:
                        lines.append(line)
                        line = []
                    line.extend((ch, tag) for ch in part)
        if line:
            lines.append(line)
        rows = []
        for line in lines:
            while True:
                cut = len(line)
                if cut > width:
                    space = "".join(c for c, _t in line[:width + 1]).rfind(" ")
                    cut = space + 1 if space > width // 2 else width
                row, col = [], 0
                for ch, tag in line[:cut]:
                    if row and row[-1][2] == tag:
                        row[-1][1] += ch
                    else:
                        row.append([col, ch, tag])
                    col += 1
                rows.append(row)
                line = line[cut:]
                if not line:
                    break
        return rows

    def _glow(self, x, y, text, colour, font, **kw):
        halo = _mix(self.screen, colour, 0.28)
        for dx, dy in ((-1, 0), (1, 0), (0, 1)):
            self.create_text(x + dx, y + dy, text=text, fill=halo, font=font, **kw)
        self.create_text(x, y, text=text, fill=colour, font=font, **kw)

    def _draw(self):
        self.job = None
        if self.back is None:
            return
        self.delete("all")
        self.cursor = None
        w, h = self.winfo_width(), self.winfo_height()
        self.create_image(0, 0, anchor="nw", image=self.back)
        char_w = max(1, self.font.measure("0") / scaling.UI_SCALE)
        rows = self._rows(max(10, int((w - 2 * self.PAD_X) // char_w)))
        if not rows:
            self._glow(w // 2, h // 2, f"No activity yet\nPress {state_mod.START_KEY.upper()} to run your macro",
                       _mix(self.screen, App.TEXT, 0.5), self.font, justify="center")
            x, y = self.PAD_X, self.PAD_Y
        else:
            visible = max(1, (h - 2 * self.PAD_Y) // self.line_h)
            total = len(rows) + 1                            # +1: the cursor's own row
            self.max_offset = max(0, total - visible)
            self.offset = min(self.offset, self.max_offset)
            start = max(0, total - visible - self.offset)
            y = self.PAD_Y
            for row in rows[start:start + visible]:
                for col, text, tag in row:
                    colour = (self.source.tag_cget(tag, "foreground") if tag else "") or App.TEXT
                    self._glow(self.PAD_X + col * char_w, y, text, colour,
                               self.bold if tag == "warn" else self.font, anchor="nw")
                y += self.line_h
            if self.max_offset:                              # thin scroll position marker
                track = h - 2 * self.RADIUS
                size = max(16, track * visible / total)
                top = self.RADIUS + (track - size) * start / self.max_offset
                self.create_rectangle(w - 7, top, w - 4, top + size, outline="",
                                      fill=_mix(self.screen, App.TEXT, 0.28))
            x = self.PAD_X
            if self.offset:
                return
        self.cursor = self.create_rectangle(
            x, y + 1, x + char_w, y + self.line_h - 3, outline="",
            fill=_mix(self.screen, App.TEXT, 0.7), state="normal" if self.cursor_on else "hidden")
