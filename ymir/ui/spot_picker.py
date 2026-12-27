"""ymir: ui.spot_picker."""
import tkinter as tk

from ymir.monitors import macro_monitor_rect
from ymir.ui.app.window import App
from ymir.ui.scaling import S


_spot_picker = {"win": None}   # the open picker overlay (only one at a time)


def pick_screen_spot(owner, prompt, on_pick):
    """Tint the screen, show the live coordinates next to the cursor and call on_pick(x, y) with
    the spot of the next click (Esc / right click cancels). Used by the macro editor."""
    if _spot_picker["win"] is not None:
        return
    ml, mt, sw, sh = macro_monitor_rect(owner)     # the monitor the macro runs on
    pk = tk.Toplevel(owner)
    _spot_picker["win"] = pk
    pk.overrideredirect(True)
    pk.attributes("-topmost", True)
    pk.attributes("-alpha", 0.55)                    # the tint
    pk.configure(bg="black", cursor="fleur")         # "fleur" = the four-arrow move cursor
    pk.geometry(f"{sw}x{sh}{ml:+d}{mt:+d}")
    tk.Label(pk, text=prompt, font=(App.FONT, 16, "bold"), fg="white", bg="black",
             cursor="fleur").pack(pady=S(40))

    # the coordinates live in their own opaque little window that follows the cursor
    tip = tk.Toplevel(pk)
    tip.overrideredirect(True)
    tip.attributes("-topmost", True)
    tip.configure(bg="#111111")
    lbl = tk.Label(tip, text="", font=("Consolas", 11, "bold"), fg="white", bg="#111111",
                   padx=S(8), pady=S(3))
    lbl.pack()

    def follow(x, y):
        lbl.configure(text=f"{x}, {y}")
        tip.update_idletasks()
        w, h = tip.winfo_reqwidth(), tip.winfo_reqheight()
        tx, ty = x + 18, y + 18                      # bottom right of the cursor
        if tx + w > ml + sw:                         # flip near the screen edges
            tx = x - 18 - w
        if ty + h > mt + sh:
            ty = y - 18 - h
        tip.geometry(f"+{tx}+{ty}")

    def close():
        _spot_picker["win"] = None
        try:
            tip.destroy()
            pk.destroy()
        except tk.TclError:
            pass
        try:
            owner.lift()
        except tk.TclError:
            pass

    def done(event):
        x, y = int(event.x_root), int(event.y_root)
        close()
        on_pick(x, y)

    pk.bind("<Motion>", lambda e: follow(int(e.x_root), int(e.y_root)))
    pk.bind("<Button-1>", done)
    pk.bind("<Escape>", lambda _e: close())
    pk.bind("<Button-3>", lambda _e: close())
    follow(pk.winfo_pointerx(), pk.winfo_pointery())
    pk.focus_force()
