"""ymir: ui.titlebar."""
from tkinter import font as tkfont
import ctypes
import tkinter as tk

from ymir.config import IS_MAC, IS_WIN
from ymir.events import log
from ymir.ui.app.window import App
from ymir.ui.scaling import S, ScaledCanvas
from ymir.ui import scaling


# ---- collapsing a window to its title bar ------------------------------------------------
COLLAPSED_H = 56          # height of the strip that stays visible when a window is collapsed


def _animate_height(win, h0, h1, done=None):
    """Smoothly change the window height (width and place stay) from h0 to h1."""
    from ymir.ui import animation
    try:
        w = win.winfo_width()
        if not animation.animations_on():          # animations off: jump straight to the end size
            win.geometry(f"{w}x{max(1, h1)}")
            win.update_idletasks()
            if done:
                done()
            return
    except tk.TclError:
        return

    def frame(t):
        # eases in and out, so it does not start with a jump
        k = t * t * (3 - 2 * t)
        win.geometry(f"{w}x{max(1, round(h0 + (h1 - h0) * k))}")
    animation.tween(win, 200 * animation.speed(), frame, done)


def toggle_collapse(win):
    """Minimize <-> restore: the window rolls up to a slim bar under its title bar (with the
    title in big text) and rolls back down to the size it had. The bar covers the whole window
    for the entire animation, so the real content is never seen re-laying itself out (that was
    the flicker). Never raises: if anything goes wrong the window is simply left as it is."""
    try:
        if not win.winfo_exists():
            return
        st = win.__dict__.setdefault("_col", {"on": False, "busy": False})
        if st["busy"]:
            return
        st["busy"] = True
        if not st["on"]:
            st.update(h=win.winfo_height(), min=win.minsize(), max=win.maxsize(),
                      title=win.title())
            win.minsize(st["min"][0], S(1))             # lift the minimum height while collapsed
            _build_collapsed_strip(win, st)          # covers the content before it shrinks
            win.update_idletasks()

            def collapsed():
                try:
                    win.title("ymir")                # the big text says which window it is
                    win.maxsize(st["max"][0], COLLAPSED_H)    # can't be dragged taller
                    st["on"] = True
                except Exception as e:  # noqa: BLE001
                    log(f"Error: collapse - {type(e).__name__}: {e}")
                finally:
                    st["busy"] = False
            _animate_height(win, st["h"], COLLAPSED_H, collapsed)
        else:
            win.title(st["title"])
            win.maxsize(*st["max"])                  # so the window is allowed to grow again

            def expanded():
                try:
                    win.minsize(*st["min"])
                    win.update_idletasks()           # the content is laid out under the cover
                    st["strip"].destroy()            # one clean swap at the very end
                except Exception:  # noqa: BLE001
                    pass
                st["on"] = False
                st["busy"] = False
            _animate_height(win, win.winfo_height(), st["h"], expanded)
    except Exception as e:  # noqa: BLE001
        try:
            win.__dict__["_col"]["busy"] = False
        except Exception:  # noqa: BLE001
            pass
        log(f"Error: collapse - {type(e).__name__}: {e}")


def expand_if_collapsed(win):
    """Roll a collapsed window back down (does nothing when it is not collapsed)."""
    try:
        st = win.__dict__.get("_col")
        if st and st.get("on") and win.winfo_exists():
            toggle_collapse(win)
    except Exception:  # noqa: BLE001
        pass


def _round_rect(cv, x1, y1, x2, y2, r, **kw):
    """A rounded rectangle on a canvas (smoothed polygon)."""
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2,
           x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return cv.create_polygon(pts, smooth=True, **kw)


def _build_collapsed_strip(win, st):
    """The cover / bar of a collapsed window. Everything is drawn on ONE canvas (no stacked
    widgets, so nothing flickers while the window rolls): accent stripe on the left, a small
    window icon in a rounded chip, the window name in big bold text with a 'Minimized' hint
    under it, and an 'Expand' pill on the right. It lights up under the mouse; a click
    anywhere on it expands the window. Below the bar (while the window is still tall) it is
    just the window's own background."""
    from ymir.ui import animation
    name = st["title"].split(" - ", 1)[-1]
    name = name[:1].upper() + name[1:]
    H = COLLAPSED_H
    accent = getattr(App, "ACCENT", "#3b82f6")
    card = getattr(App, "CARD", "#11151e")
    text = getattr(App, "TEXT", "#e6e9f2")
    sub = getattr(App, "SUB", "#7a8398")
    win_bg = getattr(App, "BG", "#0b0e14")
    bg_idle = animation.mix_color(card, accent, 0.10)
    bg_hover = animation.mix_color(card, accent, 0.20)
    chip_idle = animation.mix_color(card, accent, 0.30)
    chip_hover = animation.mix_color(card, accent, 0.45)
    pill_idle = accent
    pill_hover = animation.mix_color(accent, "#ffffff", 0.22)
    pill_font = (App.FONT, 9, "bold")
    pill_text = "Expand  \u25be"
    pill_w = tkfont.Font(font=pill_font).measure(pill_text) / scaling.UI_SCALE + 30
    hov = {"on": False}

    strip = tk.Frame(win, bg=win_bg)
    strip.place(x=0, y=0, relwidth=1, relheight=1)
    cv = ScaledCanvas(strip, height=H, bg=bg_idle, highlightthickness=0, bd=0, cursor="hand2")
    cv.place(x=0, y=0, relwidth=1, height=H)

    def draw(_e=None):
        try:
            w = max(cv.winfo_width(), 120)
            on = hov["on"]
            cv.delete("all")
            cv.configure(bg=bg_hover if on else bg_idle)
            cv.create_rectangle(0, 0, 5, H, fill=accent, outline="")             # left stripe
            cv.create_rectangle(0, H - 2, w, H, fill=accent, outline="")         # bottom edge
            _round_rect(cv, 20, 11, 52, 43, 8, fill=chip_hover if on else chip_idle,
                        outline=accent)                                          # icon chip
            cv.create_rectangle(27, 19, 45, 35, outline=accent, width=2)         # tiny window
            cv.create_line(27, 24, 45, 24, fill=accent, width=2)                 # ... title bar
            cv.create_text(66, 21, text=name, anchor="w", fill=text,
                           font=(App.FONT, 14, "bold"))
            cv.create_text(67, 40, text="Minimized  \u00b7  click to expand", anchor="w",
                           fill=sub, font=(App.FONT, 8))
            x2 = w - 16
            _round_rect(cv, x2 - pill_w, 12, x2, 42, 14,
                        fill=pill_hover if on else pill_idle, outline="")        # Expand pill
            cv.create_text(x2 - pill_w / 2, 27, text=pill_text, fill="#ffffff", font=pill_font)
        except tk.TclError:
            pass

    def hover(on):
        hov["on"] = on
        draw()

    cv.bind("<Configure>", draw)
    cv.bind("<Enter>", lambda _e: hover(True))
    cv.bind("<Leave>", lambda _e: hover(False))
    cv.bind("<Button-1>", lambda _e: toggle_collapse(win))
    strip.bind("<Button-1>", lambda _e: toggle_collapse(win))
    draw()
    st["strip"] = strip


def _unminimize(win):
    """The minimize button was pressed: bring the window straight back and collapse it."""
    try:
        if not (win.winfo_exists() and win.state() == "iconic"):
            return
        from ymir.ui import animation
        win.attributes("-alpha", 0.0)       # restored unseen, so the full window never flashes up
        try:
            win.deiconify()
            toggle_collapse(win)            # puts the cover on
            win.update_idletasks()
        finally:
            win.attributes("-alpha", animation.SHOWN)
    except Exception:  # noqa: BLE001
        pass


if IS_WIN:
    from ctypes import wintypes
    _U32 = ctypes.WinDLL("user32")
    _U32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    _U32.GetWindowLongW.restype = ctypes.c_long
    _U32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
    _U32.SetWindowLongW.restype = ctypes.c_long
    _U32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                  ctypes.c_int, ctypes.c_int, wintypes.UINT]


def _no_transitions(win):
    """No Windows minimize / maximize animation: it stretches a picture of the window while Tk
    is still redrawing it, which looks like flicker."""
    hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
    if hwnd:
        off = ctypes.c_int(1)           # 3 = DWMWA_TRANSITIONS_FORCEDISABLED
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 3, ctypes.byref(off), ctypes.sizeof(off))


def _enable_collapse(win):
    """Give a sub window a minimize button (Windows) - pressing it collapses / restores the
    window instead of sending it to the taskbar. No window-procedure hooks are used: the button
    is switched on with a style flag and the resulting minimize is turned into a collapse.
    macOS: Cmd+M does the same."""
    try:
        if IS_MAC:
            win.bind("<Command-m>", lambda _e: (toggle_collapse(win), "break")[1])
            return
        if not IS_WIN:
            return
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        if hwnd:
            style = _U32.GetWindowLongW(hwnd, -16)
            if not style & 0x20000:                   # WS_MINIMIZEBOX
                _U32.SetWindowLongW(hwnd, -16, style | 0x20000)
                _U32.SetWindowPos(hwnd, None, 0, 0, 0, 0, 0x37)   # redraw the frame
        if not win.__dict__.get("_min_bound"):
            win.__dict__["_min_bound"] = True

            def on_unmap(e):
                try:
                    if e.widget is win and win.state() == "iconic":
                        win.after(0, _unminimize, win)
                except Exception:  # noqa: BLE001
                    pass
            win.bind("<Unmap>", on_unmap, add="+")
    except Exception:  # noqa: BLE001  (no minimize button - everything else still works)
        pass


def _dwm_title_colors(win, bg_hex):
    """Paint the title bar of one window dark (Windows 10/11 DWM attributes). Raises on failure."""
    hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
    if not hwnd:
        return
    dwm = ctypes.windll.dwmapi
    on = ctypes.c_int(1)
    for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (new / old id)
        dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(on), ctypes.sizeof(on))
    r, g, b = (int(bg_hex[i:i + 2], 16) for i in (1, 3, 5))
    color = ctypes.c_int(b << 16 | g << 8 | r)  # COLORREF 0x00BBGGRR
    dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(color), ctypes.sizeof(color))   # caption
    dwm.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(color), ctypes.sizeof(color))   # border (Win 11)
    txt = App.TEXT
    tr, tg, tb = (int(txt[i:i + 2], 16) for i in (1, 3, 5))
    tcolor = ctypes.c_int(tb << 16 | tg << 8 | tr)
    dwm.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(tcolor), ctypes.sizeof(tcolor))  # caption text


def retitle_window(win):
    """Paint the title bar again (colours of the live theme). Windows forgets it when a window is
    hidden and shown again, or when Tk re-creates the frame (transient / nav bar) - that was the
    white strip on top of a sub window."""
    if not IS_WIN:
        return
    try:
        _dwm_title_colors(win, App.BG)
    except Exception:  # noqa: BLE001
        pass


def _on_title_map(event, win):
    if event.widget is win:
        retitle_window(win)                         # right away, before the first paint ...
        try:
            win.after_idle(retitle_window, win)     # ... and once more when Tk has settled
        except tk.TclError:
            pass


def style_title_bar(root, bg_hex):
    """Dark title bar on Windows 10/11 (silently skipped if unsupported / on macOS). The window
    repaints its title bar every time it is shown again."""
    if not IS_WIN:
        if isinstance(root, tk.Toplevel):
            _enable_collapse(root)
        return
    try:
        root.update()
        _dwm_title_colors(root, bg_hex)
        _no_transitions(root)
    except Exception:
        pass
    try:
        if not root.__dict__.get("_tb_bound"):
            root.__dict__["_tb_bound"] = True
            root.bind("<Map>", lambda e, w=root: _on_title_map(e, w), add="+")
    except Exception:  # noqa: BLE001
        pass
    if isinstance(root, tk.Toplevel):
        _enable_collapse(root)      # minimize button = collapse to the title bar
