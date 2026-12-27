"""ymir: ui.scaling."""
import tkinter as tk


UI_SCALE = 1.0    # GUI size compared to 1080p (worked out once, when the macro starts)


def S(v):
    """A size designed for 1080p, in pixels on this screen."""
    return round(v * UI_SCALE)


def unS(v):
    return v / UI_SCALE


def icon_scale(widget):
    dpi = widget.winfo_fpixels("1i") / 96
    return max(1.0, dpi) if UI_SCALE == 1.0 else dpi


def apply_ui_scale(root):
    """Fonts are in points, so one Tk setting resizes all of them. 1080p is left untouched."""
    if UI_SCALE != 1.0:
        root.tk.call("tk", "scaling", UI_SCALE * 96 / 72)


class ScaledCanvas(tk.Canvas):
    """A canvas that is drawn in 1080p pixels and shown at UI_SCALE."""

    def __init__(self, parent, **kw):
        super().__init__(parent, **self._size(kw))

    def _size(self, kw):
        for key in ("width", "height"):
            if key in kw:
                kw[key] = S(float(kw[key]))
        if isinstance(kw.get("scrollregion"), (tuple, list)):
            kw["scrollregion"] = tuple(S(v) for v in kw["scrollregion"])
        return kw

    def configure(self, cnf=None, **kw):
        if isinstance(cnf, str):
            return super().configure(cnf)
        return super().configure(**self._size({**(cnf or {}), **kw}))

    config = configure

    def _points(self, args):
        flat = []
        for a in args:
            flat += self._points(a) if isinstance(a, (tuple, list)) else [a * UI_SCALE]
        return flat

    def _create(self, kind, args, kw):
        if args and isinstance(args[-1], dict):
            args, kw = args[:-1], {**args[-1], **kw}
        if "width" in kw:
            kw["width"] = kw["width"] * UI_SCALE
        if "height" in kw:
            kw["height"] = kw["height"] * UI_SCALE
        return super()._create(kind, self._points(args), kw)

    def coords(self, item, *args):
        if args:
            return super().coords(item, *self._points(args))
        return [unS(v) for v in super().coords(item)]

    def itemconfigure(self, item, cnf=None, **kw):
        for key in ("width", "height"):
            if key in kw:
                kw[key] = kw[key] * UI_SCALE
        return super().itemconfigure(item, cnf, **kw)

    itemconfig = itemconfigure

    def move(self, item, dx, dy):
        super().move(item, dx * UI_SCALE, dy * UI_SCALE)

    def bbox(self, *items):
        box = super().bbox(*items)
        return box and tuple(unS(v) for v in box)

    def winfo_width(self):
        return round(unS(super().winfo_width()))

    def winfo_height(self):
        return round(unS(super().winfo_height()))

    def bind(self, sequence=None, func=None, add=None):
        if not callable(func):
            return super().bind(sequence, func, add)

        def scaled(e):
            for name in ("x", "y", "width", "height"):
                v = getattr(e, name, None)
                if isinstance(v, int):
                    setattr(e, name, round(unS(v)))
            return func(e)

        return super().bind(sequence, scaled, add)
