"""ymir: ui.widgets."""
import math
import random
import tkinter as tk

from ymir.themes import _mix
from ymir.ui.app.window import App
from ymir.ui.icons import rounded_rect
from ymir.ui.scaling import ScaledCanvas


class GoldStrip(ScaledCanvas):
    """The animated band along the top of a card (a foil line in Gold)."""

    def __init__(self, parent):
        from ymir.ui import effects
        super().__init__(parent, height=14, width=10, bg=App.CARD, highlightthickness=0, bd=0)
        self.seed = random.randrange(900)
        self.bind("<Configure>", lambda _e: self.draw())
        effects._sparkle_canvases.add(self)

    def draw(self):
        from ymir.ui import effects
        self.delete("all")
        w, x = self.winfo_width(), 0
        look = effects.fx()
        if not look:
            return
        dim, lit = look["dark"][0], look["bright"][0]
        while x < w:                                     # bright in the middle, dim at the ends
            t = math.sin(math.pi * x / max(1.0, w))
            self.create_rectangle(x, 5, x + 6, 8, fill=_mix(dim, lit, t), outline="",
                                  tags="back")
            x += 6


class ActionTile(ScaledCanvas):
    """
    Control tile: icon top-left, hotkey badge top-right, label bottom-left.

    States:  normal  -> clickable
             active  -> blue border + tinted background (the current mode)
             disabled-> dimmed, not clickable
    """
    # (fill, outline, outline_width, label_fg, badge_outline, badge_fg)
    LOOK = {
        "normal":   ("#1a1e29", "#2a3042", 1, "#e6e9f2", "#3a4156", "#9aa3b8"),
        "hover":    ("#212637", "#3a4156", 1, "#ffffff", "#4a5270", "#b4bcd0"),
        "active":   ("#16254a", "#3b6fe0", 2, "#ffffff", "#3b5cb0", "#9db8ff"),
        "disabled": ("#13161e", "#1b202c", 1, "#4b5264", "#232837", "#4b5264"),
    }
    OFF_ICON = "#3c4254"

    def __init__(self, parent, label, key_text, icon, icon_color, on_click,
                 parent_bg, height=66):
        from ymir.ui import effects
        super().__init__(parent, width=120, height=height, bg=parent_bg,
                         highlightthickness=0, bd=0)
        self.th = height
        self.label_text = label
        self.key_text = key_text
        self.icon = icon
        self.icon_color = icon_color
        self.on_click = on_click
        self.enabled = True
        self.active = False
        self.hovering = False
        self.pressed = False
        self.bind("<Configure>", lambda _e: self.draw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        effects._sparkle_canvases.add(self)

    # ----- drawing -----
    def draw(self):
        from ymir.ui import effects
        self.delete("all")
        w, h = max(self.winfo_width(), 60), self.th
        if not self.enabled:
            look = self.LOOK["disabled"]
        elif self.active:
            look = self.LOOK["active"]
        elif self.hovering:
            look = self.LOOK["hover"]
        else:
            look = self.LOOK["normal"]
        fill, outline, ow, label_fg, badge_line, badge_fg = look

        inset = ow / 2 + 0.5
        rounded_rect(self, inset, inset, w - inset, h - inset, App.R_TILE,
                     fill=fill, outline=outline, width=ow)
        icon = self.icon_color if self.enabled else self.OFF_ICON
        look_fx = effects.fx()
        if look_fx and self.enabled:
            solid = self.active or self.hovering
            effects.foil(self, inset + 1, inset + 1, w - inset - 1, h - inset - 1, App.R_TILE,
                 look_fx["bright"] if solid else look_fx["dark"])
            rounded_rect(self, inset, inset, w - inset, h - inset, App.R_TILE, fill="",
                         outline=look_fx["edge"], width=ow)
            if solid:                                    # readable on the bright fill
                label_fg = badge_fg = icon = look_fx["ink"]
                badge_line = look_fx["ink"]

        self.addtag_all("back")          # the theme's scenery goes between this and the label
        self._draw_icon(24, 24, icon)

        # hotkey badge
        bx2, by1, bx2_h = w - 12, 12, 18
        bx1 = bx2 - max(30, 8 * len(self.key_text) + 14)
        rounded_rect(self, bx1, by1, bx2, by1 + bx2_h, min(5, App.R_TILE),
                     fill="", outline=badge_line, width=1)
        self.create_text((bx1 + bx2) / 2, by1 + bx2_h / 2, text=self.key_text,
                         fill=badge_fg, font=(App.FONT, 8, "bold"))

        self.create_text(16, h - 15, text=self.label_text, fill=label_fg,
                         anchor="w", font=(App.FONT, 10, "bold"))

    def _draw_icon(self, cx, cy, color):
        if self.icon == "play":
            self.create_polygon(cx - 5, cy - 8, cx - 5, cy + 8, cx + 8, cy,
                                fill=color, outline=color, width=2, joinstyle="round")
        elif self.icon == "pause":
            for dx in (-6, 2):
                rounded_rect(self, cx + dx, cy - 8, cx + dx + 5, cy + 8, 1.5,
                             fill=color, outline="")
        elif self.icon == "rec":
            self.create_oval(cx - 7, cy - 7, cx + 7, cy + 7, fill=color, outline="")
        elif self.icon == "stop":
            rounded_rect(self, cx - 7, cy - 7, cx + 7, cy + 7, min(3, App.R_TILE),
                         fill=color, outline="")

    # ----- state -----
    def update_tile(self, label=None, enabled=None, active=None, key_text=None):
        if label is not None:
            self.label_text = label
        if key_text is not None:
            self.key_text = key_text
        if enabled is not None:
            self.enabled = enabled
            self.configure(cursor="hand2" if enabled else "arrow")
        if active is not None:
            self.active = active
        self.draw()

    # ----- mouse -----
    def _on_enter(self, _e):
        self.hovering = True
        self.draw()

    def _on_leave(self, _e):
        self.hovering = False
        self.pressed = False
        self.draw()

    def _on_press(self, _e):
        self.pressed = True

    def _on_release(self, e):
        was_pressed, self.pressed = self.pressed, False
        if (was_pressed and self.enabled and self.on_click
                and 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.th):
            self.on_click()


class Pill(ScaledCanvas):
    """Small rounded status badge with a coloured dot."""

    def __init__(self, parent, parent_bg, width=94, height=26):
        super().__init__(parent, width=width, height=height, bg=parent_bg,
                         highlightthickness=0, bd=0)
        self.pw, self.ph = width, height

    def update_pill(self, text, bg, fg):
        self.delete("all")
        rounded_rect(self, 1, 1, self.pw - 1, self.ph - 1,
                     self.ph // 2 if App.R_PILL is None else App.R_PILL,
                     fill=bg, outline="")
        r = 3.5
        self.create_oval(14 - r, self.ph / 2 - r, 14 + r, self.ph / 2 + r,
                         fill=fg, outline="")
        self.create_text(26, self.ph / 2, text=text, fill=fg, anchor="w",
                         font=(App.FONT, 9, "bold"))


class ToggleSwitch(ScaledCanvas):
    """Modern on/off switch bound to a BooleanVar (replaces the old tick boxes)."""
    ON, OFF, KNOB = "#3b82f6", "#272e40", "#ffffff"

    def __init__(self, parent, variable, command=None, parent_bg=None):
        super().__init__(parent, width=38, height=22, bg=parent_bg or App.CARD,
                         highlightthickness=0, bd=0, cursor="hand2")
        self.var = variable
        self.command = command
        self.locked = False
        self.var.trace_add("write", lambda *_: self.draw())
        self.bind("<Button-1>", self.flip)
        self.draw()

    def lock(self):
        """Greyed out: shown off, does not react to clicks."""
        self.locked = True
        self.configure(cursor="arrow")
        self.draw()

    def flip(self, _e=None):
        if self.locked:
            return
        self.var.set(not self.var.get())
        if self.command:
            self.command()

    def draw(self):
        from ymir.ui import effects
        try:
            self.delete("all")
            if self.locked:
                rounded_rect(self, 1, 1, 37, 21, App.R_SWITCH, fill=App.DIS_FILL,
                             outline=App.DIS_EDGE)
                rounded_rect(self, 10 - 7, 11 - 7, 10 + 7, 11 + 7, max(0, App.R_SWITCH - 3),
                             fill=App.DIS_ICON, outline="")
                return
            on = bool(self.var.get())
            rounded_rect(self, 1, 1, 37, 21, App.R_SWITCH, fill=self.ON if on else self.OFF,
                         outline="")
            if on and effects.fx():
                effects.foil(self, 1, 1, 37, 21, App.R_SWITCH, effects.fx()["bright"])
            x = 28 if on else 10
            rounded_rect(self, x - 7, 11 - 7, x + 7, 11 + 7, max(0, App.R_SWITCH - 3),
                         fill=self.KNOB, outline="")
        except tk.TclError:
            pass    # the window was closed


def switch_row(parent, text, var, command, bg, fg, sub_font=None, pady=4, locked=False):
    """Label on the left, switch on the right. Clicking the label flips it too.
    locked=True: greyed out and off (cannot be switched)."""
    row = tk.Frame(parent, bg=bg)
    row.pack(fill="x", pady=pady)
    sw = ToggleSwitch(row, var, command, parent_bg=bg)
    sw.pack(side="right")
    if locked:
        sw.lock()
        tk.Label(row, text=text, font=sub_font or (App.FONT, 10), fg=App.DIS_TEXT, bg=bg,
                 anchor="w").pack(side="left", fill="x", expand=True)
        return row
    lbl = tk.Label(row, text=text, font=sub_font or (App.FONT, 10), fg=fg, bg=bg, anchor="w",
                   cursor="hand2")
    lbl.pack(side="left", fill="x", expand=True)
    lbl.bind("<Button-1>", sw.flip)
    return row


class Stepper(ScaledCanvas):
    """A row of small segments showing which step is running."""

    def __init__(self, parent, n_segments, parent_bg, colors):
        super().__init__(parent, height=6, bg=parent_bg, highlightthickness=0, bd=0)
        self.n_segments = n_segments
        self.current = -1
        self.seg_colors = colors  # (done, current, pending)
        self.bind("<Configure>", lambda _e: self.draw())

    def set_index(self, idx):
        self.current = idx
        self.draw()

    def set_count(self, n):
        self.n_segments = n
        self.draw()

    def draw(self):
        self.delete("all")
        width = max(int(self.winfo_width()), 20)
        gap = 5
        seg = (width - gap * (self.n_segments - 1)) / self.n_segments
        done, cur, pending = self.seg_colors
        for i in range(self.n_segments):
            x1 = i * (seg + gap)
            if self.current < 0 or i > self.current:
                col = pending
            elif i < self.current:
                col = done
            else:
                col = cur
            rounded_rect(self, x1, 0, x1 + seg, 6, App.R_SEG, fill=col, outline="")
