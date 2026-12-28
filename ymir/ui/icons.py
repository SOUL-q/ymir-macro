"""ymir: ui.icons."""
import base64
import cv2
import numpy as np
import os
import sys
import tkinter as tk

from ymir.paths import app_dir, asset_path


GITHUB_URL = "https://github.com/SOUL-q/ymir-macro"


DISCORD_URL = "https://discord.gg/dFfFXEtRr9"     # Settings footer > Discord (invite link)


PATREON_URL = "https://www.patreon.com/"          # Settings footer > Patreon  <-- put your Patreon page here


# 64x64 alpha mask of the GitHub mark; it is tinted + resized at runtime (any theme colour, any DPI)
GITHUB_MASK_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAAAAACPAi4CAAADt0lEQVR42pVXW2yMQRT+dnbpUvRCU3Vp1a0Xl7RItEE9IAgSkVQkLiVUCNEiooQEaUKppCX60gfx5E5F4vZC0jTufRGqoi5NpFRbLVva0j0edv+d88/+u//seZoz53zfP//MnMs4EEJScrPTUhNj3OjpbP3QWP+kGRGIyDvTRIq8r5zn0IQPL/lIlvKhZLgOvNxDIcVzMt4G7ir+QWGlY5czHH7Kc7KVpxmh8Vt+k4Z0bwq1/CrSlLOWvzHoNmnLLbcF/gFFIPeDGFy3KSKpUf+iiiKUSmX/KWLZwPGZgfNbNmPthZ+hML8vFWRndRu3Mo1tQOD+vAaAocUtVvAfh+MB4KahPxYA4AKAnbMMqocA8KuiumRfFLoamr62ERCblJo5At7qQ20AgEcr/b45288Z8SPv/3aDKaMwjUdv8rq5xnBBwLndiKxTcpmr7MN1mvQ+7l+AJyKCKdL7ZxwggK3R0ppgT5Aoh0O3AAKikFmn2xNwl60OAHn8qF7ZE1zj/rkAzjDdu1xjBd0McBoAz79VOkm3iAHeAuOY2qWTdeFqZJDRYjYzXWjXIfjHAzFXzGDaRb3CcaVfjrNFulQ8z/QI2thZpYsUqTT0a9au13I4ToyUyjfd2tkihyNFjFT6dAmYY4yIkspAXQLmOEiw+VhdAuZIolcqSboEo+WwR3SypiRKk2CyHHYKtvWuLM0OZDw7EPGZWRbqESxg2fKTaGCW1XoE+WzcgDU8P8zTwSf3EU+iKZygVqcRO88Ro4D3XN9pj1/iZf5vAFRygt5FdvipHdy/HMB8c/3MD4+f02pyzwEgzG2ltzpMXosu/WtyfusAgANERNR45FitPzOWTbSGjzr4VSnYe1hpuyWAxcb6XpatTBUm8NilR+v+qQW/y58LThIR0b1kIKNdWutYZDhuWDYcpcbd9m3slxRgRcDYN5kvIMGqA/4eCOtd/ibWxW7JZfP/l1sQbAtYnU99M7sB9x2/db2ZIC8YX8d2Kd1X7zqGAc6iZiLyXFWyS2xw62/6x42+ySIAcEyamTEg6Ax7VQJlib4a3RK6wehW8BWK3VlDRETPQuZF5SVwI6hhd9/zdV6HJgAABquB/ceEv2uRPt1GB/m9/kX9F+9gxdzD8dct06+zgvtEh9nEilDvpg2s4RuiljP55CkIk/DrAm7DFFMgjp+khX2zbmvz+6l1zh+K7TucdnWvtIuIiNS00k9E9OtEnEbWjdn7jqhZ/dAboqb9cZq1z5G7eYw6l7R5vu7jOzL5D54ffEhC1T+eAAAAAElFTkSuQmCC"
)


DISCORD_MASK_B64 = (     # 64x64 alpha mask of the Discord mark (same use as the GitHub one)
    "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAAAAACPAi4CAAADKUlEQVRYCaXBf2iUdRzA8ffnca5Mc3rZEVuxCik2c3Yz7YcQ5sjZls2MsCEUShmSsfAH6JwLF2tROiSJ3NZqMBhLZH/UUqozzITM0igXcYxWWxbr0DvB9sNt19PdPc+z+z43Cu/5vl6CJkGToEnQJGgSNAmaBE3CFLPK1pTMrGrFrbTDONnVfYl0gpv/yTUrsoGxB75HldszFxg/c6T7FxOVoCgsf2qJgeX33WdGcWQtqluA7XzXJ9+SIjiMzS8VcG0GmhtHsAmOt1/m2n20NoZFsK08ZpCBF5uxCJbrfryLTFwqDJMkWPbUkZm2DSQJSQXnricz/5QGSRCSgiVkKlQ0RpyQUNlB5mrqiRPifD/7ydxIIAQIcU2b8CL4KCDAg19Nw5PKThDI/roYb/4oiiCw4028OrQZ4caBOXg1cXefsK4T76obhL21ePfhM8KBKtKEPg/fXnYLbpePhnKWF5PmWJlw+Glchra0x2BGdbWBonVHFOSxD/y4nL1P+PhxVFdXnSBpy0FSGrebJBSc8qH69U7hu8Wo6l7F1l2O43zxBJbn2lBFfULvfBSjuVFsy07heLYdW1bfbShMnxCZi+KLEhxZgzdhieWGcbQ8jypfciIGipZNTDpbjCXij+HY2YBqmeRdQPXeC0w6F8AS8cdw7Hod1Xq5/zSqE4/gmD7owxK7dRBH60ZU9bKuE9VoXgTbw1/i2NCGLeu3PFS9srcWl/oaLHJ0FY6fAuNYNrbiJj0LcBkrD5K0dT8pB6tMEhaenIObmKQZeeX9CZhVu81A0b71IhgVzfNIIyZT9AXDd6y8Gbcrn4VmL7+HKcREj5joERM9YqJHTPSIiR4ZnoEWuaFi10K8Gmg8ImBU1N6LF3+9dWgIIU5W715KSl/vEh9TDX0zc6kw6cK+lmFASJLSNxZh66ocmx4oLQnMJmW45/inp6+yswHbxdeaR0kQbMbaPUUkDBZGScr1zcvLzp/WP95/OdqP5fgKEsL73v0bizDJeKJmMbC+g/+W/0MO/Lm/aQiHoJCybQ+9s93kf6xuu9J0YIQUQZOgSdAkaBI0CZoETYImQdO/36PgccbCGAwAAAAASUVORK5CYII="
)


_icon_cache = {}      # (kind, ...) -> tk.PhotoImage, kept alive here


def tinted_icon(color_hex, px, mask_b64=None):
    """The GitHub mark (or the mask given) in one colour, px x px, as a tk.PhotoImage (None if it
    can't be made). Cached: a theme change rebuilds the windows, the icons stay the same."""
    key = ("tint", color_hex, px, mask_b64)
    if key in _icon_cache:
        return _icon_cache[key]
    try:
        raw = base64.b64decode(mask_b64 or GITHUB_MASK_B64)
        mask = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_GRAYSCALE)
        mask = cv2.resize(mask, (px, px), interpolation=cv2.INTER_AREA)
        r, g, b = (int(color_hex[i:i + 2], 16) for i in (1, 3, 5))
        img = np.zeros((px, px, 4), np.uint8)
        img[..., 0], img[..., 1], img[..., 2], img[..., 3] = b, g, r, mask
        ok, buf = cv2.imencode(".png", img)
        photo = tk.PhotoImage(data=base64.b64encode(buf.tobytes())) if ok else None
        if photo is not None:
            _icon_cache[key] = photo
        return photo
    except Exception:
        return None


def trash_icon(color_hex, px):
    """A dustbin, px x px, as a tk.PhotoImage (None if it can't be made). Drawn here so it stays
    a real icon on Windows, where a trash emoji in a label is a missing-glyph box."""
    key = ("trash", color_hex, px)
    if key in _icon_cache:
        return _icon_cache[key]
    try:
        s = 8
        n = px * s
        mask = np.zeros((n, n), np.uint8)
        u = n / 16.0

        def pt(x, y):
            return (int(round(x * u)), int(round(y * u)))

        cv2.rectangle(mask, pt(6.3, 1.5), pt(9.7, 3.1), 255, -1)          # handle
        cv2.rectangle(mask, pt(2.0, 3.3), pt(14.0, 5.2), 255, -1)         # lid
        body = np.array([pt(3.4, 6.2), pt(12.6, 6.2), pt(11.5, 14.6), pt(4.5, 14.6)], np.int32)
        cv2.fillPoly(mask, [body], 255)
        thick = max(1, int(0.85 * u))
        cv2.line(mask, pt(6.3, 7.8), pt(6.8, 12.8), 0, thick)
        cv2.line(mask, pt(8.0, 7.6), pt(8.0, 12.8), 0, thick)
        cv2.line(mask, pt(9.7, 7.8), pt(9.2, 12.8), 0, thick)
        mask = cv2.resize(mask, (px, px), interpolation=cv2.INTER_AREA)
        r, g, b = (int(color_hex[i:i + 2], 16) for i in (1, 3, 5))
        img = np.zeros((px, px, 4), np.uint8)
        img[..., 0], img[..., 1], img[..., 2], img[..., 3] = b, g, r, mask
        ok, buf = cv2.imencode(".png", img)
        photo = tk.PhotoImage(data=base64.b64encode(buf.tobytes())) if ok else None
        if photo is not None:
            _icon_cache[key] = photo
        return photo
    except Exception:
        return None


def book_icon(color_hex, px):
    """An open book in one colour, px x px, as a tk.PhotoImage (None if it can't be made). Drawn
    here because the book emoji doesn't render in tkinter labels."""
    key = ("book", color_hex, px)
    if key in _icon_cache:
        return _icon_cache[key]
    try:
        s = 8                                   # draw big, shrink = smooth edges
        n = px * s
        mask = np.zeros((n, n), np.uint8)
        u = n / 16.0
        def pt(x, y):
            return [int(x * u), int(y * u)]
        # two pages (slightly curved tops meeting at the spine) ...
        left = np.array([pt(1, 3.2), pt(7.5, 4.4), pt(7.5, 13.6), pt(1, 12.4)], np.int32)
        right = np.array([pt(15, 3.2), pt(8.5, 4.4), pt(8.5, 13.6), pt(15, 12.4)], np.int32)
        cv2.fillPoly(mask, [left, right], 255)
        # ... and a few text lines cut out of the pages
        for y in (6.6, 8.6, 10.6):
            cv2.line(mask, tuple(pt(2.6, y)), tuple(pt(6.2, y + 0.5)), 0, max(1, int(0.7 * u)))
            cv2.line(mask, tuple(pt(9.8, y + 0.5)), tuple(pt(13.4, y)), 0, max(1, int(0.7 * u)))
        mask = cv2.resize(mask, (px, px), interpolation=cv2.INTER_AREA)
        r, g, b = (int(color_hex[i:i + 2], 16) for i in (1, 3, 5))
        img = np.zeros((px, px, 4), np.uint8)
        img[..., 0], img[..., 1], img[..., 2], img[..., 3] = b, g, r, mask
        ok, buf = cv2.imencode(".png", img)
        photo = tk.PhotoImage(data=base64.b64encode(buf.tobytes())) if ok else None
        if photo is not None:
            _icon_cache[key] = photo
        return photo
    except Exception:
        return None


def tag_image(kind, height):
    """tag_rec.png / tag_ymir.png from the image folder, scaled to `height` px tall, as a
    tk.PhotoImage (None when the picture is missing - the callers then draw a plain tag instead).
    Transparent edges are trimmed so the tag lines up like normal text."""
    key = ("tagimg", kind, height)
    if key in _icon_cache:
        return _icon_cache[key]
    photo = None
    try:
        path = asset_path(f"tag_{kind}.png")
        if not os.path.isfile(path):        # also accept a folder called "images"
            path = os.path.join(getattr(sys, "_MEIPASS", app_dir()), "images", f"tag_{kind}.png")
        if os.path.isfile(path):
            img = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_UNCHANGED)
            if img is not None:
                if img.ndim == 2:
                    img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGRA)
                elif img.shape[2] == 3:
                    img = cv2.cvtColor(img, cv2.COLOR_BGR2BGRA)
                ys, xs = np.where(img[..., 3] > 6)
                if len(xs):
                    img = img[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
                h, w = img.shape[:2]
                new_w = max(1, round(w * height / h))
                f = img.astype(np.float32)
                f[..., :3] *= f[..., 3:4] / 255.0                # premultiply: no dark fringes
                f = cv2.resize(f, (new_w, height), interpolation=cv2.INTER_AREA)
                a = f[..., 3:4]
                f[..., :3] = np.where(a > 0, f[..., :3] * 255.0 / np.maximum(a, 1e-3), 0)
                out = np.clip(f, 0, 255).astype(np.uint8)
                ok, buf = cv2.imencode(".png", out)
                if ok:
                    photo = tk.PhotoImage(data=base64.b64encode(buf.tobytes()))
    except Exception:
        photo = None
    if photo is not None:
        _icon_cache[key] = photo
    return photo


def glyph_icon(kind, color_hex, px):
    """Line icons for the macro buttons ('plus', 'folder', 'edit'), px x px, drawn big and shrunk
    so the edges are smooth. Returns a tk.PhotoImage (None if it can't be made)."""
    key = ("glyph", kind, color_hex, px)
    if key in _icon_cache:
        return _icon_cache[key]
    try:
        s = 8
        n = px * s
        mask = np.zeros((n, n), np.uint8)
        u = n / 24.0
        thick = max(2, int(round(1.9 * u)))

        def P(x, y):
            return (int(round(x * u)), int(round(y * u)))

        def stroke(pts, closed=False):
            pts = [P(*p) for p in pts]
            cv2.polylines(mask, [np.array(pts, np.int32)], closed, 255, thick, cv2.LINE_AA)
            for p in pts:                                         # round joins and caps
                cv2.circle(mask, p, thick // 2, 255, -1, cv2.LINE_AA)

        if kind == "plus":
            stroke([(12, 5), (12, 19)])
            stroke([(5, 12), (19, 12)])
        elif kind == "star":                                      # four points, curved-in sides
            t = np.linspace(0, 2 * np.pi, 64, endpoint=False)
            stroke([(12 + 9 * np.cos(a) ** 3, 12 + 9 * np.sin(a) ** 3) for a in t], True)
        elif kind == "folder":
            stroke([(3.2, 6.0), (9.2, 6.0), (11.2, 8.4), (20.8, 8.4), (20.8, 19.2), (3.2, 19.2)], True)
        elif kind == "trash":                                     # a bin: lid, handle, body, two slats
            stroke([(4, 7), (20, 7)])
            stroke([(9.5, 7), (9.5, 4), (14.5, 4), (14.5, 7)])
            stroke([(6, 7), (7.2, 20), (16.8, 20), (18, 7)])
            stroke([(10.2, 11), (10.2, 16)])
            stroke([(13.8, 11), (13.8, 16)])
        elif kind.startswith("rod_"):                             # a fishing rod with a small badge
            stroke([(2.5, 21.5), (19, 3)])                          # the rod
            cv2.line(mask, P(2.5, 21.5), P(6, 17.6), 255, int(thick * 1.7), cv2.LINE_AA)   # grip
            cv2.circle(mask, P(9.2, 17.2), int(2.1 * u), 255, int(thick * 0.8), cv2.LINE_AA)  # reel
            stroke([(19, 3), (20.5, 9.5), (20.5, 10.5), (19.4, 11.7), (18.1, 10.8)])        # line, hook
            if kind != "rod_delete":
                cv2.circle(mask, P(17.5, 17.8), int(6.2 * u), 0, -1, cv2.LINE_AA)     # room for the badge
            if kind == "rod_new":
                stroke([(17.5, 14), (17.5, 21.6)])
                stroke([(13.7, 17.8), (21.3, 17.8)])
            elif kind == "rod_edit":                                # a little pencil
                stroke([(13.4, 22), (14.2, 18.8), (20, 13), (22.5, 15.5), (16.7, 21.3)], True)
                stroke([(18.3, 14.7), (20.8, 17.2)])
        elif kind == "list":                                      # three rows, each with a dot
            for y in (6.5, 12, 17.5):
                stroke([(4.5, y), (4.6, y)])
                stroke([(9, y), (20, y)])
        else:                                                     # 'edit': a pencil, tip bottom-left
            d = np.array([1.0, -1.0]) / np.sqrt(2)
            p = np.array([1.0, 1.0]) / np.sqrt(2)
            w = 2.7
            tip = np.array([4.0, 20.0])
            shoulder, end = tip + d * 5.4, tip + d * 20.5
            band = end - d * 3.6
            stroke([tip, shoulder + p * w, end + p * w, end - p * w, shoulder - p * w], True)
            stroke([band + p * w, band - p * w])
        cross = None
        if kind == "rod_delete":                                    # a red X over the rod
            cross = np.zeros_like(mask)
            for a, z in (((8, 7), (17, 16)), ((17, 7), (8, 16))):
                cv2.line(cross, P(*a), P(*z), 255, int(thick * 1.1), cv2.LINE_AA)
            mask[cv2.dilate(cross, np.ones((int(2 * u) | 1,) * 2, np.uint8)) > 0] = 0
            cross = cv2.resize(cross, (px, px), interpolation=cv2.INTER_AREA)
        mask = cv2.resize(mask, (px, px), interpolation=cv2.INTER_AREA)
        r, g, b = (int(color_hex[i:i + 2], 16) for i in (1, 3, 5))
        img = np.zeros((px, px, 4), np.uint8)
        img[..., 0], img[..., 1], img[..., 2], img[..., 3] = b, g, r, mask
        if cross is not None:
            red = cross > mask
            img[red, :3] = (113, 113, 248)
            img[..., 3] = np.maximum(mask, cross)
        ok, buf = cv2.imencode(".png", img)
        photo = tk.PhotoImage(data=base64.b64encode(buf.tobytes())) if ok else None
        if photo is not None:
            _icon_cache[key] = photo
        return photo
    except Exception:
        return None


def rounded_rect(c, x1, y1, x2, y2, r, **kw):
    """Draw a rounded rectangle on a canvas (a plain rectangle when the corners are ~square)."""
    if r < 2.5:
        return c.create_rectangle(x1, y1, x2, y2, **kw)
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
           x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
           x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return c.create_polygon(pts, smooth=True, **kw)
