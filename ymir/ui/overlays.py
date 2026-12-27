"""ymir: ui.overlays."""
import ctypes
import math
import time
import tkinter as tk

from ymir.config import IS_MAC, IS_WIN
from ymir.monitors import macro_monitor_rect
from ymir.vision import DEBUG_HIT_SECONDS, _debug_hits, _debug_lock
from ymir import events


class DebugOverlay(tk.Toplevel):
    """Show overlay: a see-through, click-through window over the macro's monitor. Every picture the
    macro finds gets a green outline with its name and score (amber = seen, but below its
    threshold, so the macro ignored it). Only built where the OS can make a window see-through."""
    KEY = "#010203"
    OK, MISS, LABEL_BG = "#22c55e", "#f59e0b", "#0d0d14"

    def __init__(self, root):
        super().__init__(root)
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        bg = self.KEY
        if IS_WIN:
            self.attributes("-transparentcolor", self.KEY)
        else:
            self.attributes("-transparent", True)
            bg = "systemTransparent"
        self.configure(bg=bg)
        self.left, self.top, w, h = macro_monitor_rect(root)
        self.cv = tk.Canvas(self, width=w, height=h, bg=bg, highlightthickness=0, bd=0)
        self.cv.pack()
        self.geometry(f"{w}x{h}{self.left:+d}{self.top:+d}")
        self.sig = None
        self.update_idletasks()
        if IS_WIN:      # clicks go straight through, and it never takes focus
            try:
                user32 = ctypes.windll.user32
                hwnd = user32.GetParent(self.winfo_id()) or self.winfo_id()
                style = user32.GetWindowLongW(hwnd, -20)
                user32.SetWindowLongW(hwnd, -20, style | 0x00080000 | 0x00000020 | 0x08000000)
                # leave the outlines out of screenshots, so they never spoil a match
                user32.SetWindowDisplayAffinity(hwnd, 0x11)
            except Exception:  # noqa: BLE001
                pass

    def refresh(self):
        from ymir.ui.app import window
        now = time.time()
        with _debug_lock:
            for k in [k for k, v in _debug_hits.items() if now - v[0] > DEBUG_HIT_SECONDS]:
                del _debug_hits[k]
            hits = dict(_debug_hits)
        sig = tuple(sorted((k, v[1], v[2], round(v[5] or 0, 2), v[6]) for k, v in hits.items()))
        if sig == self.sig:
            return
        self.sig = sig
        self.cv.delete("all")
        for label, (_t, cx, cy, w, h, score, passed) in hits.items():
            x1, y1 = (cx - w / 2) * events._scale, (cy - h / 2) * events._scale
            x2, y2 = (cx + w / 2) * events._scale, (cy + h / 2) * events._scale
            colour = self.OK if passed else self.MISS
            self.cv.create_rectangle(x1, y1, x2, y2, outline=colour, width=2)
            text = label if score is None else f"{label}  {score:.2f}"
            text += "" if passed else "  (below threshold)"
            ty = y1 - 9 if y1 > 18 else y2 + 9
            t = self.cv.create_text(x1 + 4, ty, text=text, fill=colour, anchor="w",
                                    font=(window.App.FONT, 9, "bold"))
            bx = self.cv.bbox(t)
            if bx:
                bg = self.cv.create_rectangle(bx[0] - 3, bx[1] - 1, bx[2] + 3, bx[3] + 1,
                                              fill=self.LABEL_BG, outline="")
                self.cv.tag_lower(bg, t)

    def close(self):
        try:
            self.destroy()
        except tk.TclError:
            pass


class CountdownOverlay(tk.Toplevel):
    """The big on-screen countdown before a recording starts: a round badge in the middle of the
    screen, a ring that runs down once per second, and a number that pops in and fades out.
    show(n) plays one second for the number n, go() plays the closing 'REC' flash and removes it."""
    SIZE = 280
    KEY = "#010203"                 # the colour that is see-through on Windows
    DISC = "#0d0d14"
    RED = "#ef4444"

    def __init__(self, root):
        super().__init__(root)
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        bg = self.KEY
        try:
            if IS_WIN:
                self.attributes("-transparentcolor", self.KEY)
            elif IS_MAC:
                self.attributes("-transparent", True)
                bg = "systemTransparent"
            else:
                bg = self.DISC
        except tk.TclError:
            bg = self.DISC
        self.configure(bg=bg)
        s = self.SIZE
        self.cv = tk.Canvas(self, width=s, height=s, bg=bg, highlightthickness=0, bd=0)
        self.cv.pack()
        left, top, w, h = macro_monitor_rect(root)
        self.geometry(f"{s}x{s}{left + (w - s) // 2:+d}{top + (h - s) // 2:+d}")
        self._gen = 0
        self._label, self._mode, self._start, self._dur = "", "count", 0.0, 1.0
        self._pass_clicks()
        self.update_idletasks()

    def _pass_clicks(self):
        """Windows: clicks go through the badge to whatever is under it (and it never takes focus)."""
        if not IS_WIN:
            return
        try:
            self.update_idletasks()
            user32 = ctypes.windll.user32
            hwnd = user32.GetParent(self.winfo_id()) or self.winfo_id()
            style = user32.GetWindowLongW(hwnd, -20)
            user32.SetWindowLongW(hwnd, -20, style | 0x00080000 | 0x00000020 | 0x08000000)
        except Exception:  # noqa: BLE001
            pass

    def show(self, n):
        self._play(str(n), "count", 1.0)

    def go(self):
        self._play("REC", "go", 0.7)

    def close(self):
        self._gen += 1
        try:
            self.destroy()
        except tk.TclError:
            pass

    def _play(self, label, mode, dur):
        self._gen += 1
        self._label, self._mode, self._dur = label, mode, dur
        self._start = time.perf_counter()
        self._frame(self._gen)

    def _frame(self, gen):
        if gen != self._gen:
            return
        t = (time.perf_counter() - self._start) / self._dur
        try:
            if t >= 1.0:
                if self._mode == "go":
                    self.destroy()
                    return
                self._draw(1.0)
                return
            self._draw(t)
            self.after(16, self._frame, gen)
        except tk.TclError:
            pass

    def _draw(self, t):
        from ymir.ui import animation
        from ymir.ui.app import window
        cv, s = self.cv, self.SIZE
        c = s / 2
        r = c - 26                                      # the badge
        go = self._mode == "go"
        cv.delete("all")
        if t < 0.45:                                    # a ring that spreads out and thins away
            k = t / 0.45
            width = 4.0 * (1 - k)
            if width >= 0.6:
                rr = r + 4 + 20 * animation._ease_out(k)
                cv.create_oval(c - rr, c - rr, c + rr, c + rr, outline=self.RED, width=width)
        cv.create_oval(c - r, c - r, c + r, c + r, fill=self.DISC, outline="#242636", width=2)
        tr = r - 14
        cv.create_oval(c - tr, c - tr, c + tr, c + tr, outline="#262839", width=7)
        extent = 359.9 if go else max(0.5, 359.9 * (1 - t))
        cv.create_arc(c - tr, c - tr, c + tr, c + tr, start=90, extent=extent, style="arc",
                      outline=self.RED, width=7)
        # the number: pops in big, settles, then shrinks a little and fades before the next one
        if t < 0.22:
            scale = 1.0 + 0.55 * (1 - animation._ease_out(t / 0.22))
        elif t > 0.78:
            scale = 1.0 - 0.18 * ((t - 0.78) / 0.22)
        else:
            scale = 1.0
        if go:
            scale = 1.0 + 0.2 * math.sin(min(1.0, t) * math.pi)
        fade_in = min(1.0, t / 0.12)
        fade_out = 0.0 if (go or t <= 0.78) else (t - 0.78) / 0.22
        color = animation.mix_color(self.DISC, "#ffffff" if not go else self.RED, fade_in * (1 - fade_out))
        px = int((62 if go else 112) * scale)
        cv.create_text(c, c + (4 if go else 8), text=self._label, fill=color,
                       font=(window.App.FONT, -px, "bold"))
        if not go:
            cv.create_text(c, c - r + 44, text="RECORDING IN", fill="#8b8fa8",
                           font=(window.App.FONT, -12, "bold"))
