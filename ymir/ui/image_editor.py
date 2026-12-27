"""ymir: ui.image_editor."""
from tkinter import filedialog, messagebox
import base64
import cv2
import tkinter as tk

from ymir.asset_data import save_override_image
from ymir.config import ICON_FILE
from ymir.engine import _screen_scale
from ymir.macros.files import IMAGE_CONF_MAX, IMAGE_CONF_MIN
from ymir.paths import asset_path
from ymir.ui.animation import fade_close, prepare_window, remember_window, reveal_window
from ymir.ui.app.window import App
from ymir.ui.scaling import S, ScaledCanvas
from ymir.ui.titlebar import style_title_bar
from ymir.vision import _read_image


class ConfSlider(ScaledCanvas):
    """A slim slider for a picture's confidence (IMAGE_CONF_MIN .. IMAGE_CONF_MAX, steps of 0.01).
    A small tick marks the default. Drag it; on_change(v) fires while dragging, on_release(v)
    when the mouse is let go. Double-click puts it back on the default (when it has one)."""
    PAD = 10

    def __init__(self, parent, value, default=None, on_change=None, on_release=None, bg=None):
        super().__init__(parent, height=24, bg=bg or App.CARD, highlightthickness=0, bd=0,
                         cursor="hand2")
        self.value = round(float(min(IMAGE_CONF_MAX, max(IMAGE_CONF_MIN, value))), 2)
        self.default = default
        self.on_change, self.on_release = on_change, on_release
        self.bind("<Configure>", lambda _e: self.redraw())
        self.bind("<Button-1>", self._drag)
        self.bind("<B1-Motion>", self._drag)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<Double-Button-1>", self._reset)

    def _x(self, v):
        w = max(self.winfo_width(), 2 * self.PAD + 10)
        return self.PAD + (w - 2 * self.PAD) * (v - IMAGE_CONF_MIN) / (IMAGE_CONF_MAX - IMAGE_CONF_MIN)

    def _value_at(self, x):
        w = max(self.winfo_width(), 2 * self.PAD + 10)
        t = (x - self.PAD) / (w - 2 * self.PAD)
        v = IMAGE_CONF_MIN + min(1.0, max(0.0, t)) * (IMAGE_CONF_MAX - IMAGE_CONF_MIN)
        return round(v, 2)

    def redraw(self):
        try:
            self.delete("all")
            w = max(self.winfo_width(), 2 * self.PAD + 10)
            y = 12
            self.create_line(self.PAD, y, w - self.PAD, y, width=4, fill=App.FIELD_EDGE,
                             capstyle="round")
            x = self._x(self.value)
            self.create_line(self.PAD, y, x, y, width=4, fill=App.ACCENT, capstyle="round")
            if self.default is not None:
                dx = self._x(self.default)
                self.create_line(dx, y - 7, dx, y + 7, width=1, fill=App.SUB)
            self.create_oval(x - 7, y - 7, x + 7, y + 7, fill=App.TEXT, outline=App.ACCENT, width=2)
        except tk.TclError:
            pass

    def set(self, value):
        """Move the knob without firing on_change."""
        self.value = round(float(min(IMAGE_CONF_MAX, max(IMAGE_CONF_MIN, value))), 2)
        self.redraw()

    def _drag(self, e):
        v = self._value_at(e.x)
        if v != self.value:
            self.value = v
            self.redraw()
            if self.on_change:
                self.on_change(v)

    def _release(self, _e):
        if self.on_release:
            self.on_release(self.value)

    def _reset(self, _e):
        if self.default is None:
            return
        self.value = round(float(self.default), 2)
        self.redraw()
        if self.on_change:
            self.on_change(self.value)
        if self.on_release:
            self.on_release(self.value)


class ImageEditorWindow(tk.Toplevel):
    """Fix image detection > Change: edit a picture - drag a box and Crop, Rotate, Undo, Reset.
    Save writes it into asset_override under the picture's name (a built-in picture becomes
    the user's own copy). Always its own window, even with 'Less windows' on."""
    MAX_ZOOM = 12

    def __init__(self, asset_win, filename, label, img, from_builtin):
        super().__init__(asset_win)
        prepare_window(self)
        self.asset, self.filename, self.label = asset_win, filename, label
        self.from_builtin = from_builtin        # the picture shown is a built-in (1080p) one
        self.orig = None if img is None else img.copy()
        self.orig_builtin = from_builtin
        self.img = None if img is None else img.copy()
        self.undo_stack = []                    # [(picture, from_builtin)]
        self.sel = None                         # (x1, y1, x2, y2) in picture pixels
        self.drag0 = None
        self.photo = None
        self.k, self.ox, self.oy = 1.0, 0, 0
        self.title("ymir - edit picture")
        try:
            self.iconbitmap(asset_path(ICON_FILE))
        except (tk.TclError, OSError):
            pass
        self.configure(bg=App.BG)
        self.transient(asset_win)
        self.attributes("-topmost", True)
        self.minsize(S(520), S(420))
        sw = asset_win.sw

        bottom = tk.Frame(self, bg=App.BG)
        bottom.pack(side="bottom", fill="x", padx=S(18), pady=(S(8), S(14)))
        sw.flat_button(bottom, "Save", self.save).pack(side="right")
        sw.flat_button(bottom, "Cancel", self.close).pack(side="right", padx=(0, S(8)))
        self.info = tk.Label(bottom, text="", font=(App.FONT, 9), fg=App.SUB, bg=App.BG,
                             anchor="w")
        self.info.pack(side="left", padx=(0, S(10)))
        sw.flat_button(bottom, "Open", self.open_file).pack(side="left")   # after the size text

        tk.Label(self, text=f"Edit: {label}", font=(App.FONT, 11, "bold"), fg=App.TEXT,
                 bg=App.BG, anchor="w").pack(side="top", fill="x", padx=S(18), pady=(S(14), 0))
        tk.Label(self, text="Drag on the picture to select an area, then press Crop. Open = pick a "
                            "picture file to use instead. "
                            + ("This is a built-in picture: Save makes your own copy of it "
                               "in asset_override." if from_builtin else
                               "Save puts your picture in asset_override."),
                 font=(App.FONT, 9), fg=App.SUB, bg=App.BG, anchor="w", justify="left",
                 wraplength=S(640)).pack(side="top", fill="x", padx=S(18), pady=(0, S(8)))
        tools = tk.Frame(self, bg=App.BG)
        tools.pack(side="top", fill="x", padx=S(18), pady=(0, S(8)))
        for text, cmd in (("Crop", self.crop), ("Undo", self.undo), ("Reset", self.reset_all)):
            sw.flat_button(tools, text, cmd).pack(side="left", padx=(0, S(6)))

        self.canvas = tk.Canvas(self, bg=App.LOGBG, highlightthickness=1,
                                highlightbackground=App.BORDER, bd=0, cursor="crosshair")
        self.canvas.pack(side="top", fill="both", expand=True, padx=S(18), pady=(0, S(4)))
        self.canvas.bind("<Configure>", lambda _e: self.redraw())
        self.canvas.bind("<Button-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._motion)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.bind("<Return>", lambda _e: self.crop())
        self.bind("<Escape>", lambda _e: self._clear_sel())
        self.bind("<Control-z>", lambda _e: self.undo())

        self.update_idletasks()
        x, y = asset_win.winfo_x() + 40, asset_win.winfo_y() + 40
        self.geometry(f"{S(720)}x{S(580)}+{x}+{y}")
        remember_window(self, "picture_editor")
        style_title_bar(self, App.BG)
        self.protocol("WM_DELETE_WINDOW", self.close)
        reveal_window(self)
        self.lift()
        self.focus_force()
        self._update_info()

    # ----- drawing -----
    def _update_info(self, note=None):
        if self.img is None:
            text = "No picture yet - press Open to pick one"
        else:
            h, w = self.img.shape[:2]
            text = f"{w} x {h} px"
        if self.sel:
            text += f"   -   selection {self.sel[2] - self.sel[0]} x {self.sel[3] - self.sel[1]}"
        if note:
            text = note
        try:
            self.info.configure(text=text)
        except tk.TclError:
            pass

    def redraw(self):
        try:
            cw, ch = self.canvas.winfo_width(), self.canvas.winfo_height()
            if cw < 40 or ch < 40:
                return
            if self.img is None:
                self.canvas.delete("all")
                self.canvas.create_text(cw // 2, ch // 2, text="No picture yet.\nPress Open to pick one.",
                                        fill=App.SUB, font=(App.FONT, 11), justify="center")
                return
            h, w = self.img.shape[:2]
            k = max(0.05, min((cw - 24) / w, (ch - 24) / h, self.MAX_ZOOM))
            dw, dh = max(1, round(w * k)), max(1, round(h * k))
            shown = cv2.resize(self.img, (dw, dh),
                               interpolation=cv2.INTER_NEAREST if k >= 1 else cv2.INTER_AREA)
            ok, buf = cv2.imencode(".png", shown)
            if not ok:
                return
            self.photo = tk.PhotoImage(data=base64.b64encode(buf.tobytes()))
            self.k, self.ox, self.oy = k, (cw - dw) // 2, (ch - dh) // 2
            self.canvas.delete("all")
            self.canvas.create_rectangle(self.ox - 1, self.oy - 1, self.ox + dw, self.oy + dh,
                                         outline=App.FIELD_EDGE)
            self.canvas.create_image(self.ox, self.oy, anchor="nw", image=self.photo)
            self._draw_sel()
        except tk.TclError:
            pass

    def _draw_sel(self):
        self.canvas.delete("sel")
        if not self.sel:
            return
        h, w = self.img.shape[:2]
        x1, y1, x2, y2 = self.sel
        cx1, cy1 = self.ox + x1 * self.k, self.oy + y1 * self.k
        cx2, cy2 = self.ox + x2 * self.k, self.oy + y2 * self.k
        L, T = self.ox, self.oy
        R, B = self.ox + w * self.k, self.oy + h * self.k
        for box in ((L, T, R, cy1), (L, cy2, R, B), (L, cy1, cx1, cy2), (cx2, cy1, R, cy2)):
            self.canvas.create_rectangle(*box, fill="#000000", stipple="gray50", outline="",
                                         tags="sel")
        self.canvas.create_rectangle(cx1, cy1, cx2, cy2, outline=App.ACCENT, width=2,
                                     dash=(4, 3), tags="sel")

    # ----- selecting -----
    def _to_img(self, cx, cy):
        if self.img is None:
            return 0, 0
        h, w = self.img.shape[:2]
        x = min(w, max(0, round((cx - self.ox) / self.k)))
        y = min(h, max(0, round((cy - self.oy) / self.k)))
        return x, y

    def _press(self, e):
        if self.img is None:
            return
        self.drag0 = self._to_img(e.x, e.y)
        self.sel = None
        self._draw_sel()

    def _motion(self, e):
        if not self.drag0:
            return
        x, y = self._to_img(e.x, e.y)
        x0, y0 = self.drag0
        self.sel = (min(x0, x), min(y0, y), max(x0, x), max(y0, y))
        self._draw_sel()
        self._update_info()

    def _release(self, _e):
        self.drag0 = None
        if self.sel and (self.sel[2] - self.sel[0] < 2 or self.sel[3] - self.sel[1] < 2):
            self.sel = None
        self._draw_sel()
        self._update_info()

    def _clear_sel(self):
        self.sel = None
        self._draw_sel()
        self._update_info()

    # ----- editing -----
    def _push(self):
        self.undo_stack.append((None if self.img is None else self.img.copy(), self.from_builtin))

    def open_file(self):
        """Open: pick a picture file; it replaces what is shown here (Undo brings it back)."""
        path = filedialog.askopenfilename(
            parent=self, title=f"Pick your picture for: {self.label}",
            filetypes=[("Pictures", "*.png *.jpg *.jpeg *.bmp"), ("All files", "*.*")])
        self.lift()
        if not path:
            return
        img = _read_image(path)
        if img is None:
            self._update_info("Could not read that picture.")
            return
        self._push()
        self.img = img
        self.from_builtin = False               # a picture from the user: already on their screen size
        self.sel = None
        self.redraw()
        self._update_info()

    def crop(self):
        if self.img is None:
            self._update_info("Press Open to pick a picture first.")
            return
        if not self.sel:
            self._update_info("Drag on the picture to select an area first.")
            return
        x1, y1, x2, y2 = self.sel
        self._push()
        self.img = self.img[y1:y2, x1:x2].copy()
        self.sel = None
        self.redraw()
        self._update_info()

    def undo(self):
        if not self.undo_stack:
            return
        self.img, self.from_builtin = self.undo_stack.pop()
        self.sel = None
        self.redraw()
        self._update_info()

    def reset_all(self):
        if self.undo_stack:
            self._push()
            self.img = None if self.orig is None else self.orig.copy()
            self.from_builtin = self.orig_builtin
            self.sel = None
            self.redraw()
            self._update_info()

    def _changed(self):
        return bool(self.undo_stack)

    # ----- leaving -----
    def save(self):
        img = self.img
        if img is None:
            self._update_info("Press Open to pick a picture first.")
            return
        if self.from_builtin:
            # a built-in picture is 1080p; the user's own pictures are scaled with the screen when
            # loaded, so scale it up first - it then matches exactly like the built-in one did
            scale = _screen_scale()
            if abs(scale - 1.0) > 0.01:
                img = cv2.resize(img, None, fx=scale, fy=scale,
                                 interpolation=cv2.INTER_CUBIC if scale > 1 else cv2.INTER_AREA)
        if not save_override_image(img, self.filename):
            self._update_info("Could not save the picture.")
            return
        try:
            self.asset.edited(self.filename, self.label)
        except tk.TclError:
            pass
        fade_close(self)

    def close(self):
        if self._changed() and not messagebox.askyesno(
                "ymir", "Throw away your edits?", parent=self):
            self.lift()
            return
        fade_close(self)
