"""ymir: ui.editor.block_icons."""
import base64
import cv2
import math
import numpy as np
import os
import time
import tkinter as tk

from ymir.asset_data import ASSET_LIST
from ymir.macros.files import MACRO_IMG_EXTS, picture_path
from ymir.paths import asset_path, override_dir
from ymir.ui.scaling import ScaledCanvas
from ymir.vision import _read_image


# ---- the picture list (your own pictures + the built-in ones) ----
_block_cat = {"t": 0.0, "items": []}


def block_image_catalog(force=False):
    """[{'name', 'label', 'src'}] every picture a macro can look for: yours (asset_override)
    first, then the built-in ones. Cached for a moment, so typing stays fast."""
    now = time.time()
    if not force and _block_cat["items"] and now - _block_cat["t"] < 2.0:
        return _block_cat["items"]
    labels = {f.lower(): label for label, f in ASSET_LIST}
    items, seen = [], set()
    try:
        for f in sorted(os.listdir(override_dir()), key=str.lower):
            if f.lower().endswith(MACRO_IMG_EXTS) and os.path.isfile(os.path.join(override_dir(), f)):
                items.append({"name": f, "label": labels.get(f.lower(), ""), "src": "yours"})
                seen.add(f.lower())
    except OSError:
        pass
    for label, f in ASSET_LIST:
        if f.lower() in seen or "/" in f or "\\" in f:
            continue
        if os.path.isfile(asset_path(f)):
            items.append({"name": f, "label": label, "src": "built-in"})
            seen.add(f.lower())
    _block_cat["t"], _block_cat["items"] = now, items
    return items


def _in_order(needle, hay):
    """Do the letters of needle appear in hay, in that order?"""
    it = iter(hay)
    return all(ch in it for ch in needle)


def block_image_matches(query, items):
    """Pictures matching what was typed, best first: starts with it, contains it, its label
    contains it, then the letters appear in that order. Nothing typed = all of them."""
    q = (query or "").strip().lower()
    if q.endswith(MACRO_IMG_EXTS):
        q = os.path.splitext(q)[0]
    if not q:
        return list(items)
    scored = []
    for it in items:
        name = it["name"].lower()
        stem = os.path.splitext(name)[0]
        label = (it.get("label") or "").lower()
        if stem.startswith(q):
            s = 0
        elif q in stem:
            s = 1
        elif q in label:
            s = 2
        elif len(q) >= 3 and _in_order(q, stem):
            s = 3
        else:
            continue
        scored.append((s, len(stem), name, it))
    scored.sort(key=lambda t: t[:3])
    return [t[3] for t in scored]


_block_thumbs = {}


def _read_thumb(path, bg):
    """_read_image for showing: see-through parts take the colour behind it."""
    try:
        img = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
        if img is not None and img.ndim == 3 and img.shape[2] == 4 and img.dtype == np.uint8:
            back = np.array([int(bg[i:i + 2], 16) for i in (5, 3, 1)], np.float32)
            a = img[:, :, 3:].astype(np.float32) / 255
            return (img[:, :, :3] * a + back * (1 - a)).astype(np.uint8)
    except Exception:  # noqa: BLE001
        pass
    return _read_image(path)


def block_thumb(filename, w, h, bg=None):
    """A picture as a small tk.PhotoImage (None if there is no such picture). Cached until the
    file changes."""
    from ymir.ui.app import window
    if not filename:
        return None
    path = picture_path(filename)
    if not path:
        return None
    try:
        stamp = os.path.getmtime(path)
    except OSError:
        return None
    bg = bg or window.App.CARD
    key = (filename, w, h, bg)
    hit = _block_thumbs.get(key)
    if hit and hit[0] == stamp and hit[2] == path:
        return hit[1]
    img = _read_thumb(path, bg)
    if img is None:
        return None
    ih, iw = img.shape[:2]
    k = min(w / iw, h / ih, 3.0)
    img = cv2.resize(img, (max(1, int(iw * k)), max(1, int(ih * k))),
                     interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC)
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        return None
    photo = tk.PhotoImage(data=base64.b64encode(buf.tobytes()))
    _block_thumbs[key] = (stamp, photo, path)
    return photo


# ---- drawn icons (no emoji fonts, crisp at any size) ----
def draw_block_icon(cv, name, size, fg):
    """Draw the icon `name` on the canvas `cv` (size x size px) in the colour fg."""
    cv.delete("all")
    name = {"schedule": "repeat", "waitgone": "wait", "discordgraph": "discord",
            "addrun": "action", "adderror": "action", "resettime": "wait",
            "runsname": "action", "errorsname": "action"}.get(name, name)
    s = size / 24.0
    lw = max(1.6, 1.9 * s)

    def sc(pts):
        return [p * s for p in pts]

    def L(*pts, **kw):
        cv.create_line(*sc(pts), fill=fg, width=lw, capstyle="round", joinstyle="round", **kw)

    def R(x1, y1, x2, y2, fill=""):
        cv.create_rectangle(*sc((x1, y1, x2, y2)), outline=fg, width=lw, fill=fill)

    def O(x1, y1, x2, y2, fill=""):
        cv.create_oval(*sc((x1, y1, x2, y2)), outline=fg, width=lw, fill=fill)

    def P(*pts, filled=False):
        cv.create_polygon(*sc(pts), fill=fg if filled else "", outline=fg, width=lw,
                          joinstyle="round")

    def A(x1, y1, x2, y2, start, extent):
        cv.create_arc(*sc((x1, y1, x2, y2)), start=start, extent=extent, style="arc",
                      outline=fg, width=lw)

    def head(x, y, ang, sz=4.6):
        a = math.radians(ang)
        dx, dy = math.cos(a), -math.sin(a)
        bx, by = x - dx * sz, y - dy * sz
        px, py = -dy, dx
        cv.create_polygon(*sc((x, y, bx + px * sz * 0.62, by + py * sz * 0.62,
                               bx - px * sz * 0.62, by - py * sz * 0.62)),
                          fill=fg, outline=fg, width=1)

    def arc_arrow(cx, cy, r, start, extent):
        A(cx - r, cy - r, cx + r, cy + r, start, extent)
        t = math.radians(start + extent)
        head(cx + r * math.cos(t), cy - r * math.sin(t), start + extent + 90)

    n = name
    if n in ("mousedown", "mouseup"):
        n = "click"
    if n == "reel":                                              # a fish
        P(3, 12, 6, 8, 10, 6.5, 14, 7.5, 17, 11, 21, 7, 21, 17, 17, 13, 14, 16.5, 10, 17.5, 6, 16)
        cv.create_oval(*sc((6.4, 9.9, 8.8, 12.3)), fill=fg, outline=fg)
    elif n == "press":
        R(3.5, 6, 20.5, 18)
        for x in (7.5, 12, 16.5):
            cv.create_oval(*sc((x - 1, 9, x + 1, 11)), fill=fg, outline=fg)
        L(8, 14.5, 16, 14.5)
    elif n == "doubletap":
        R(3.5, 3.5, 15, 15)
        R(9, 9, 20.5, 20.5)
    elif n == "hold":
        R(4, 3.5, 20, 12.5)
        L(12, 15, 12, 20)
        head(12, 21.5, 270, 4)
    elif n == "down":
        L(12, 4, 12, 15)
        L(7, 11, 12, 16, 17, 11)
        L(5, 20, 19, 20)
    elif n == "up":
        L(12, 20, 12, 9)
        L(7, 13, 12, 8, 17, 13)
        L(5, 4, 19, 4)
    elif n == "spam":
        P(13.5, 2.5, 5, 13.5, 11, 13.5, 10, 21.5, 19, 10, 13, 10, filled=True)
    elif n == "wait":
        O(3.5, 3.5, 20.5, 20.5)
        L(12, 7.5, 12, 12.5, 15.5, 14.5)
    elif n == "click":
        P(6, 3, 6, 18.5, 10, 14.5, 13, 21, 15.3, 20, 12.3, 13.5, 18, 13.5, filled=True)
    elif n == "spamclick":
        P(5, 8, 5, 21, 8.5, 17.8, 11, 22.5, 13, 21.6, 10.8, 17, 15.5, 17, filled=True)
        L(13, 6, 16.5, 3.5)
        L(15, 10, 20, 9)
        L(11, 4.5, 11.5, 1.5)
    elif n == "move":
        L(12, 3, 12, 21)
        L(3, 12, 21, 12)
        L(9, 6, 12, 3, 15, 6)
        L(9, 18, 12, 21, 15, 18)
        L(6, 9, 3, 12, 6, 15)
        L(18, 9, 21, 12, 18, 15)
    elif n == "moverel":
        L(6, 18, 17, 7)
        head(18.5, 5.5, 45, 5)
        cv.create_oval(*sc((3, 16, 8, 21)), fill=fg, outline=fg)
    elif n == "imgclick":
        R(3, 4, 17, 16)
        L(5, 14, 9, 9.5, 12, 12.5, 14, 10.5, 16, 13)
        P(14, 14, 14, 22, 16.2, 20, 17.8, 23, 19.2, 22.3, 17.6, 19.4, 20.5, 19.4, filled=True)
    elif n == "rec":
        O(3.5, 3.5, 20.5, 20.5)
        cv.create_oval(*sc((8, 8, 16, 16)), fill=fg, outline=fg)
    elif n == "_recimport":
        cv.create_oval(*sc((2.5, 9, 8.5, 15)), fill=fg, outline=fg)
        R(11, 3.5, 21.5, 8.5)
        R(11, 9.5, 21.5, 14.5)
        R(11, 15.5, 21.5, 20.5)
    elif n == "stack":
        R(3, 3.5, 21, 8.5)
        R(3, 9.5, 21, 14.5)
        R(3, 15.5, 21, 20.5)
    elif n == "log":
        R(5, 3, 19, 21)
        L(8, 8, 16, 8)
        L(8, 12, 16, 12)
        L(8, 16, 13, 16)
    elif n == "status":
        P(3.5, 5, 20.5, 5, 20.5, 16, 11, 16, 7, 20, 7, 16, 3.5, 16)
        L(8, 9, 16, 9)
        L(8, 12, 13, 12)
    elif n == "stop":
        R(5, 5, 19, 19)
    elif n in ("repeat", "initial"):
        arc_arrow(12, 12, 8, 25, 130)
        arc_arrow(12, 12, 8, 205, 130)
    elif n == "listen":
        cv.create_oval(*sc((9.5, 9.5, 14.5, 14.5)), fill=fg, outline=fg)
        A(6, 6, 18, 18, -55, 110)
        A(6, 6, 18, 18, 125, 110)
        A(2.5, 2.5, 21.5, 21.5, -50, 100)
        A(2.5, 2.5, 21.5, 21.5, 130, 100)
    elif n == "if":
        L(6, 12, 12, 12)
        L(12, 12, 17, 6.5)
        L(12, 12, 17, 17.5)
        cv.create_oval(*sc((3.5, 9.5, 8.5, 14.5)), fill=fg, outline=fg)
        O(15.5, 3.5, 20.5, 8.5)
        O(15.5, 15.5, 20.5, 20.5)
    elif n == "else":
        L(6, 12, 12, 12)
        L(12, 12, 17, 17.5)
        L(12, 12, 17, 6.5, dash=(2, 3))
        cv.create_oval(*sc((3.5, 9.5, 8.5, 14.5)), fill=fg, outline=fg)
        O(15.5, 3.5, 20.5, 8.5)
        cv.create_oval(*sc((15.5, 15.5, 20.5, 20.5)), fill=fg, outline=fg)
    elif n == "end":
        L(7, 5, 7, 18, 19, 18)
        L(15, 14.5, 19, 18, 15, 21.5)
    elif n == "discord":
        P(4, 7.5, 6.5, 5, 17.5, 5, 20, 7.5, 20, 16.5, 17.5, 19, 6.5, 19, 4, 16.5)
        cv.create_oval(*sc((8, 10.5, 10.6, 14)), fill=fg, outline=fg)
        cv.create_oval(*sc((13.4, 10.5, 16, 14)), fill=fg, outline=fg)
    elif n == "discordembed":
        R(3.5, 4.5, 20.5, 19.5)
        L(7, 8, 7, 16)
        L(10.5, 9, 17, 9)
        L(10.5, 12, 17, 12)
        L(10.5, 15, 14, 15)
    elif n == "discordshot":
        R(3, 7.5, 21, 19)
        P(8, 7.5, 9.5, 4.5, 14.5, 4.5, 16, 7.5)
        O(8.5, 9.5, 15.5, 16.5)
    elif n == "together":
        L(3.5, 7, 15, 7)
        L(8.5, 12, 20.5, 12)
        L(5.5, 17, 17, 17)
        for x, y in ((3.5, 7), (8.5, 12), (5.5, 17)):
            cv.create_oval(*sc((x - 1.6, y - 1.6, x + 1.6, y + 1.6)), fill=fg, outline=fg)
    elif n == "also":
        L(4, 5, 4, 19)
        L(4, 12, 17, 12)
        head(21, 12, 0, 5)
    elif n == "_comment":
        L(9.5, 4, 7.5, 20)
        L(16.5, 4, 14.5, 20)
        L(4, 9, 20, 9)
        L(3.5, 15, 19.5, 15)
    elif n == "_raw":
        L(9, 7, 4, 12, 9, 17)
        L(15, 7, 20, 12, 15, 17)
        L(13.5, 5, 10.5, 19)
    # ---- small UI icons ----
    elif n == "copy":
        R(8.5, 8.5, 20, 20)
        L(15.5, 8.5, 15.5, 4, 4, 4, 4, 15.5, 8.5, 15.5)
    elif n == "chev_up":
        L(5, 15, 12, 8, 19, 15)
    elif n == "chev_down":
        L(5, 9, 12, 16, 19, 9)
    elif n == "chev_right":
        L(9, 5, 16, 12, 9, 19)
    elif n == "trash":
        L(4, 7, 20, 7)
        L(9.5, 7, 9.5, 4, 14.5, 4, 14.5, 7)
        P(6, 7, 7, 21, 17, 21, 18, 7)
        L(10, 11, 10, 17)
        L(14, 11, 14, 17)
    elif n == "x":
        L(6.5, 6.5, 17.5, 17.5)
        L(17.5, 6.5, 6.5, 17.5)
    elif n == "plus":
        L(12, 5, 12, 19)
        L(5, 12, 19, 12)
    elif n == "undo":
        L(8, 6, 4, 10, 8, 14)
        L(4, 10, 14, 10, 19.5, 12.5, 19.5, 18)
    elif n == "redo":
        L(16, 6, 20, 10, 16, 14)
        L(20, 10, 10, 10, 4.5, 12.5, 4.5, 18)
    elif n == "pick":
        O(7, 7, 17, 17)
        L(12, 2.5, 12, 8)
        L(12, 16, 12, 21.5)
        L(2.5, 12, 8, 12)
        L(16, 12, 21.5, 12)
    elif n == "eye_off":
        O(2.5, 6.5, 21.5, 17.5)
        L(4, 20, 20, 4)
    elif n == "tab_script":                                     # </>
        L(8, 7, 3, 12, 8, 17)
        L(16, 7, 21, 12, 16, 17)
        L(13.5, 5, 10.5, 19)
    elif n == "tab_blocks":                                     # four blocks
        R(3.5, 3.5, 10.5, 10.5)
        R(13.5, 3.5, 20.5, 10.5)
        R(3.5, 13.5, 10.5, 20.5)
        R(13.5, 13.5, 20.5, 20.5, fill=fg)
    elif n == "tab_guide":                                      # an open book
        L(12, 19, 12, 7)
        L(12, 7, 6, 5.5, 3.5, 6, 3.5, 17.5, 6, 17, 12, 19)
        L(12, 7, 18, 5.5, 20.5, 6, 20.5, 17.5, 18, 17, 12, 19)
    elif n == "help":                                           # a ? in a circle
        O(3.5, 3.5, 20.5, 20.5)
        A(9, 7.5, 15, 13.5, 180, -270)
        L(12, 13.5, 12, 15)
        cv.create_oval(*sc((11.1, 17.2, 12.9, 19)), fill=fg, outline=fg)
    elif n == "grip":
        for cx in (9, 15):
            for cy in (6, 12, 18):
                cv.create_oval(*sc((cx - 1.4, cy - 1.4, cx + 1.4, cy + 1.4)), fill=fg, outline=fg)
    else:
        O(5, 5, 19, 19)


def block_icon(parent, name, size, fg, bg):
    """A small Canvas with the icon drawn on it."""
    cv = ScaledCanvas(parent, width=size, height=size, bg=bg, highlightthickness=0, bd=0)
    draw_block_icon(cv, name, size, fg)
    return cv


def block_icon_button(parent, name, size, fg, hover, bg, command, hover_bg=None):
    """A clickable icon (no frame) that lights up under the mouse."""
    cv = block_icon(parent, name, size, fg, bg)
    cv.configure(cursor="hand2")

    def enter(_e):
        if hover_bg:
            cv.configure(bg=hover_bg)
        draw_block_icon(cv, name, size, hover)

    def leave(_e):
        cv.configure(bg=bg)
        draw_block_icon(cv, name, size, fg)
    cv.bind("<Enter>", enter)
    cv.bind("<Leave>", leave)
    cv.bind("<Button-1>", lambda _e: command())
    return cv
