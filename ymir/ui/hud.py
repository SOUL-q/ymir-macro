"""ymir: ui.hud."""
from tkinter import font as tkfont
import tkinter as tk

from ymir.macros.runtime import MINI_MAX_SEGMENTS
from ymir.state import stat_names
from ymir.themes import _mix
from ymir.ui.app.window import App
from ymir.ui.crt import crt_glass
from ymir.ui.editor.block_icons import block_thumb
from ymir.ui.icons import tag_image
from ymir.ui.scaling import icon_scale


class MiniHud(tk.Canvas):
    """The compact bar, drawn as a small screen: what is running and its state on top, the four
    numbers, then the progress (one segment per block, or one continuous bar)."""
    W, H = 300, 116

    def __init__(self, parent, name, kind, values):
        self.s = icon_scale(parent)
        self.extra = 38 if kind == "fisch" else 0       # room for the last catch
        self.caught = ("", 0)
        w, h = self.px(self.W), self.px(self.H + self.extra)
        super().__init__(parent, width=w, height=h, bg=App.CARD, highlightthickness=0, bd=0)
        self.name, self.kind, self.values = name, kind, dict(values)
        self.status, self.state = "running", (0, 0, 0.0, "Starting")
        self.screen = _mix(App.LOGBG, App.ACCENT, 0.035)
        self.back = crt_glass(self, w, h, self.screen, 0)
        self.tag_photo = tag_image(kind, self.px(17)) if kind else None
        self.loot = []
        self.draw()

    def set_loot(self, items):
        """Main drops as (name, amount, picture): up to four a row, under the four numbers."""
        if items == self.loot:
            return
        rows = (len(items) + 3) // 4
        grew = rows != (len(self.loot) + 3) // 4
        self.loot = items
        if grew:
            w, h = self.px(self.W), self.px(self.H + self.extra + 26 * rows)
            self.configure(height=h)
            self.back = crt_glass(self, w, h, self.screen, 0)
        self.draw()

    def px(self, v):
        return round(v * self.s)

    def set_value(self, key, text):
        if self.values.get(key) != text:
            self.values[key] = text
            self.draw()

    def set_catch(self, caught):
        if self.extra and caught != self.caught:
            self.caught = caught
            self.draw()

    def set_status(self, key):
        if key != self.status:
            self.status = key
            self.draw()

    def show(self, total, index, fraction, text):
        self.state = (total, index, fraction, text)
        self.draw()

    def _text(self, x, y, text, colour, size, bold=False, anchor="w", glow=True):
        font = (App.FONT, size, "bold" if bold else "normal")
        if glow:
            halo = _mix(self.screen, colour, 0.25)
            for dx, dy in ((-1, 0), (1, 0), (0, 1)):
                self.create_text(x + dx, y + dy, text=text, fill=halo, font=font, anchor=anchor)
        return self.create_text(x, y, text=text, fill=colour, font=font, anchor=anchor)

    def _fit(self, text, width, size, bold=False):
        font = tkfont.Font(family=App.FONT, size=size, weight="bold" if bold else "normal")
        if font.measure(text) <= width:
            return text
        while text and font.measure(text + "\u2026") > width:
            text = text[:-1]
        return text.rstrip() + "\u2026"

    def draw(self):
        px, dim = self.px, _mix(self.screen, App.TEXT, 0.5)
        left, right = px(14), px(self.W - 14)
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=self.back)

        # header: tag + name on the left, state on the right
        label, _bg, colour = App.PILLS.get(self.status, App.PILLS["running"])
        y = px(18)
        state = self._text(right, y, label, colour, 8, True, "e")
        dot = self.bbox(state)[0] - px(9)
        self.create_oval(dot - px(3), y - px(3), dot + px(3), y + px(3), fill=colour, outline="")
        x = left
        if self.tag_photo is not None:
            self.create_image(x, y, anchor="w", image=self.tag_photo)
            x += self.tag_photo.width() + px(8)
        if self.name:
            self._text(x, y, self._fit(self.name, dot - px(12) - x, 10, True), App.TEXT, 10, True)
        rule = _mix(self.screen, App.TEXT, 0.12)
        self.create_line(left, px(34), right, px(34), fill=rule)

        # the four numbers, in equal columns
        col = (right - left) / len(App.MINI_ITEMS)
        for i, (key, caption) in enumerate(App.MINI_ITEMS):
            cx = left + col * (i + 0.5)
            value = self.values.get(key, "0")
            colour = App.TEXT
            if key == "errors":
                colour = dim if value == "0" else "#f87171"
            size = 14
            while size > 9 and tkfont.Font(family=App.FONT, size=size,
                                           weight="bold").measure(value) > col - px(4):
                size -= 1
            self._text(cx, px(52), value, colour, size, True, "center")
            self._text(cx, px(70), stat_names.get(key, caption), dim, 7, anchor="center", glow=False)

        # main loot
        col = (right - left) / 4
        for i, (name, amount, picture) in enumerate(self.loot):
            x, y = left + col * (i % 4) + px(6), px(89 + 26 * (i // 4))
            img = block_thumb(picture, px(20), px(20), self.screen)
            if img is not None:
                self.create_image(x, y, anchor="w", image=img)
                self._text(x + px(24), y, f"{amount:,}", App.TEXT, 10, True)
            else:
                self._text(x, y, self._fit(f"{amount:,} {name}", col - px(8), 8), App.TEXT, 8)
        drop = px(26 * ((len(self.loot) + 3) // 4))

        # progress
        total, index, fraction, text = self.state
        live = App.PILLS["paused"][2] if self.status == "paused" else App.ACCENT
        empty = _mix(self.screen, App.TEXT, 0.13)
        done = _mix(self.screen, live, 0.55)
        top, bottom = px(83) + drop, px(88) + drop
        if 0 < total <= MINI_MAX_SEGMENTS:
            gap = px(3 if total <= 14 else 2)
            seg = (right - left - gap * (total - 1)) / total
            for i in range(total):
                x = left + i * (seg + gap)
                fill = done if i < index else live if i == index else empty
                self.create_rectangle(x, top, x + seg, bottom, fill=fill, outline="")
        else:
            self.create_rectangle(left, top, right, bottom, fill=empty, outline="")
            if fraction > 0:
                end = left + max(px(6), (right - left) * min(1.0, fraction))
                self.create_rectangle(left, top, end, bottom, fill=live, outline="")
        percent = self._text(right, px(102) + drop, f"{int(fraction * 100)}%", App.TEXT, 8, True, "e")
        room = self.bbox(percent)[0] - px(8) - left
        self._text(left, px(102) + drop, self._fit(text, room, 8), dim, 8, glow=False)
        if self.extra:
            name, total = self.caught
            self.create_line(left, px(114) + drop, right, px(114) + drop, fill=empty)
            self._text(left, px(126) + drop, self._fit(name or "No catch yet", right - left, 8, True),
                       App.TEXT if name else dim, 8, True, glow=False)
            self._text(left, px(141) + drop, f"Session ~C$ {total:,}", dim, 8, glow=False)
