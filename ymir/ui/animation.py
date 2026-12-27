"""ymir: ui.animation."""
import re
import tkinter as tk

from ymir.preferences import settings
from ymir.stats_store import full_height, save_windows
from ymir.themes import ANIM_SPEEDS
from ymir.ui.scaling import S
from ymir.ui.titlebar import retitle_window


def prepare_window(win):
    """First line of a window's __init__: invisible AND hidden while it is being built, so nothing
    of it can show (the default white window background, a half-built layout, the light title
    bar) before it is finished."""
    try:
        win.attributes("-alpha", 0.0)
    except tk.TclError:
        pass
    win.withdraw()


def _ease_out(t):
    return 1 - (1 - t) ** 3


def animations_on():
    """Settings > UI > GUI animations (off by default)."""
    return bool(settings.get("animations"))


def mix_color(c1, c2, t):
    """Colour t (0..1) of the way from c1 to c2 (both '#rrggbb')."""
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def _win_pos(win):
    """(x, y) of the window's top-left corner as wm geometry reports it, or None."""
    m = re.search(r"([+-]-?\d+)([+-]-?\d+)$", win.geometry())
    if not m:
        return None
    return int(m.group(1).replace("+-", "-")), int(m.group(2).replace("+-", "-"))


def reveal_window(win, steps=9, delay=14, rise=14):
    """Show a window that is completely built. It is mapped while still fully transparent, Tk lays
    it out and paints it (all the <Configure> re-wrapping happens now, unseen), and only then it
    fades in - so it appears finished instead of flashing white / jumping into place.
    Sub windows also glide up `rise` pixels while they fade in (the main window only fades)."""
    try:
        win.attributes("-alpha", 0.0)
        win.deiconify()
        win.update()
    except tk.TclError:
        return
    if win.__dict__.get("_tb_bound"):
        retitle_window(win)              # the frame exists now: dark title bar before it fades in
    anim = animations_on()
    if not anim:                         # animations off: the plain quick fade, no gliding
        steps, delay, rise = 6, 12, 0
    else:
        delay = round(delay * ANIM_SPEEDS[settings["anim_speed"]])
    pos = _win_pos(win) if isinstance(win, tk.Toplevel) and rise else None

    def step(i=1):
        try:
            if not win.winfo_exists():
                return
            k = _ease_out(min(1.0, i / steps)) if anim else min(1.0, i / steps)
            win.attributes("-alpha", k)
            if pos:
                win.geometry(f"+{pos[0]}+{pos[1] + round(rise * (1 - k))}")
        except tk.TclError:
            return
        if i < steps:
            win.after(delay, step, i + 1)
    step()


def size_window(win, w, h, x, y):
    """Give a popup its size (w, h designed for 1080p): scaled to this screen, never smaller than
    its content, never bigger than the screen, and resizable."""
    win.update_idletasks()
    max_w, max_h = win.winfo_screenwidth() - 40, win.winfo_screenheight() - 80
    w = min(max(S(w), win.winfo_reqwidth()), max_w)
    h = min(max(S(h), win.winfo_reqheight()), max_h)
    win.resizable(True, True)
    win.minsize(w, h)
    win._size = (w, h)
    win.geometry(f"{w}x{h}+{x}+{y}")


def remember_window(win, key, keep=("x", "y", "w", "h")):
    """Give the window back the place / size it was left at (settings['windows'][key]) and keep
    that up to date while it is moved or resized. Call it once the window has its first geometry
    (the default) and before it is shown. keep = which of x / y / w / h to remember (a window that
    sizes itself, or can't be resized, only keeps its place). A window that is minimized or hidden
    is not recorded, and a saved place that is off every screen is pulled back in."""
    mem = settings.setdefault("windows", {})
    pat = r"(\d+)x(\d+)([+-])(-?\d+)([+-])(-?\d+)$"

    def parse(geo):
        m = re.match(pat, geo)
        if not m:
            return None
        return {"w": int(m.group(1)), "h": int(m.group(2)),
                "x": int(m.group(4)) * (1 if m.group(3) == "+" else -1),
                "y": int(m.group(6)) * (1 if m.group(5) == "+" else -1)}
    # Don't read the current geometry here: a window that was never shown still reports a
    # placeholder size (1x1 / 200x200), and applying it shrinks the window. Apply saved values only.
    try:
        saved = mem.get(key) or {}
        have = {k for k in keep if isinstance(saved.get(k), int)}
        vx, vy = win.winfo_vrootx(), win.winfo_vrooty()
        vw = max(win.winfo_vrootwidth(), win.winfo_screenwidth())
        vh = max(win.winfo_vrootheight(), win.winfo_screenheight())
        mw, mh = win.minsize()
        geo, w = "", max(mw, win.winfo_reqwidth())
        if {"w", "h"} <= have:
            w, h = max(mw, min(saved["w"], vw)), max(mh, min(saved["h"], vh))
            geo = f"{w}x{h}"
        if {"x", "y"} <= have:
            x = min(max(saved["x"], vx - w + 120), vx + vw - 120)
            y = min(max(saved["y"], vy), vy + vh - 80)
            geo += f"+{x}+{y}"
        if geo:
            win.geometry(geo)
    except tk.TclError:
        pass
    win._has_spot = isinstance((mem.get(key) or {}).get("x"), int)
    last = {"geo": None, "job": None}

    def save_now():
        last["job"] = None
        geo = last["geo"]
        if not geo:
            return
        new = {k: geo[k] for k in keep}
        if new != mem.get(key):
            mem[key] = new
            win._has_spot = True
            save_windows()

    def on_configure(e):
        if e.widget is not win:
            return
        try:
            if win.state() != "normal":
                return
            geo = parse(win.geometry())
            if geo:
                geo["h"] = full_height(win, geo["h"])
                last["geo"] = geo
            if last["job"]:
                win.after_cancel(last["job"])
            last["job"] = win.after(700, save_now)
        except tk.TclError:
            pass

    def on_destroy(e):
        if e.widget is win and last["job"]:
            save_now()
    win.bind("<Configure>", on_configure, add="+")
    win.bind("<Destroy>", on_destroy, add="+")


def fade_close(win, steps=5, delay=12):
    """Fade a window out, then destroy it (use instead of win.destroy() for a close button)."""
    if getattr(win, "_closing", False):
        return
    win._closing = True
    if not animations_on():              # animations off: close right away
        try:
            win.destroy()
        except tk.TclError:
            pass
        return

    def step(i=1):
        try:
            if not win.winfo_exists():
                return
            win.attributes("-alpha", max(0.0, 1 - i / steps))
        except tk.TclError:
            return
        if i < steps:
            win.after(delay, step, i + 1)
        else:
            try:
                win.destroy()
            except tk.TclError:
                pass
    step()
