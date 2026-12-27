"""ymir: asset_data."""
import ctypes
import cv2
import numpy as np
import os
import sys
import time

from ymir.config import SCALE_THRESHOLD_RELAX
from ymir.paths import ensure_override_dir, override_path


def image_conf_default(filename):
    """The built-in confidence (match threshold) of a picture, before its slider was moved."""
    from ymir.macros import files
    return files.CUSTOM_IMG_THRESHOLD


def image_conf(filename, default=None):
    """How well a picture has to match to count as seen: its slider in Settings > Fix image
    detection if it was moved, else `default` (or the picture's built-in value)."""
    from ymir.macros import files
    from ymir import preferences
    v = preferences.settings.get("image_conf", {}).get(filename)
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(min(files.IMAGE_CONF_MAX, max(files.IMAGE_CONF_MIN, v)))
    return image_conf_default(filename) if default is None else default


def set_image_conf(filename, value):
    """Remember a slider value (a value equal to the default just forgets the override)."""
    from ymir.macros import files
    from ymir import preferences
    v = round(float(min(files.IMAGE_CONF_MAX, max(files.IMAGE_CONF_MIN, value))), 2)
    store = preferences.settings.setdefault("image_conf", {})
    if abs(v - image_conf_default(filename)) < 0.005:
        store.pop(filename, None)
    else:
        store[filename] = v


def all_picture_names():
    """Every picture that has a Confidence slider: the ones your macros use."""
    from ymir.macros import syntax
    return [n for n, _u in syntax.macro_picture_list()]


ASSET_LIST = ()      # (label, file name) of pictures that ship with ymir - none: every picture is yours


def clipboard_image():
    """The screenshot currently on the clipboard (Win+Shift+S, Print Screen, a copied picture) as
    a BGR array, or None. Windows only, no extra package needed."""
    if sys.platform != "win32":
        return None
    import ctypes.wintypes as wt
    u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
    u32.OpenClipboard.argtypes = [wt.HWND]
    u32.GetClipboardData.argtypes = [wt.UINT]
    u32.GetClipboardData.restype = wt.HANDLE
    k32.GlobalLock.argtypes = [wt.HANDLE]
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalUnlock.argtypes = [wt.HANDLE]
    k32.GlobalSize.argtypes = [wt.HANDLE]
    k32.GlobalSize.restype = ctypes.c_size_t
    CF_DIB = 8
    opened = False
    for _ in range(10):                       # the clipboard may be busy for a moment
        if u32.OpenClipboard(None):
            opened = True
            break
        time.sleep(0.05)
    if not opened:
        return None
    data = None
    try:
        handle = u32.GetClipboardData(CF_DIB)
        if handle:
            ptr = k32.GlobalLock(handle)
            if ptr:
                try:
                    data = ctypes.string_at(ptr, k32.GlobalSize(handle))
                finally:
                    k32.GlobalUnlock(handle)
    finally:
        u32.CloseClipboard()
    if not data or len(data) < 40:
        return None
    try:
        import struct
        hdr, = struct.unpack_from("<I", data, 0)
        bpp, = struct.unpack_from("<H", data, 14)
        comp, = struct.unpack_from("<I", data, 16)
        used, = struct.unpack_from("<I", data, 32)
        masks = 12 if (hdr == 40 and comp == 3) else 16 if (hdr == 40 and comp == 6) else 0
        palette = used * 4 if used else ((1 << bpp) * 4 if bpp <= 8 else 0)
        offset = 14 + hdr + masks + palette
        bmp = b"BM" + struct.pack("<IHHI", 14 + len(data), 0, 0, offset) + data
        return cv2.imdecode(np.frombuffer(bmp, dtype=np.uint8), cv2.IMREAD_COLOR)
    except Exception:  # noqa: BLE001
        return None


def save_override_image(img, filename):
    """Write a picture (BGR array) into asset_override under the macro's file name, as a PNG."""
    dest = os.path.join(ensure_override_dir(), filename)
    try:
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        ok, buf = cv2.imencode(".png", img)
        if not ok:
            return False
        buf.tofile(dest)
    except Exception:  # noqa: BLE001
        return False
    return True


def import_override_picture(src_path, filename):
    """Copy a picture the user picked into asset_override under the macro's file name (always a
    PNG, so jpg / bmp screenshots work too). Returns True when it worked."""
    from ymir import vision
    img = vision._read_image(src_path)
    return img is not None and save_override_image(img, filename)


def remove_override_picture(filename):
    path = override_path(filename)
    if not path:
        return True
    try:
        os.remove(path)
        return True
    except OSError:
        return False


# ------------- asset test (Asset override window > Test) -------------
def asset_test_entries():
    """[(file name, {look: picture}, threshold, mask function, size kind)] for every picture your
    macros use, loaded the way the macro loads it. A picture that can't be loaded gets an empty dict."""
    from ymir.macros import files
    from ymir.macros import syntax
    from ymir import vision
    entries = []
    for name, _users in syntax.macro_picture_list():
        try:
            tpls = {"normal": vision.load_template(name)}
        except FileNotFoundError:
            tpls = {}
        entries.append((name, tpls, files.CUSTOM_IMG_THRESHOLD, None, None))
    return entries


def asset_test_scan(screen, entries, scale):
    """Look for every picture on one screenshot (already scaled to 1080p size).
    Returns {file name: True (seen) / False (not seen) / None (no picture)}."""
    from ymir import vision
    relax_by = SCALE_THRESHOLD_RELAX if abs(scale - 1.0) > 0.01 else 0.0
    sources, smalls, out = {}, {}, {}
    for filename, tpls, thr, mask, kind in entries:
        if not tpls:
            out[filename] = None
            continue
        thr = image_conf(filename) - relax_by       # the Confidence slider of that picture
        sizes = None
        if mask not in sources:
            sources[mask] = mask(screen) if mask else screen
        src = sources[mask]
        seen = False
        for tpl in tpls.values():
            if sizes:
                if mask not in smalls:
                    smalls[mask] = cv2.resize(src, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
                m, _size = vision._any_size_match(src, smalls[mask], tpl, sizes)
                score = m[2] if m else -1.0
            else:
                th, tw = tpl.shape[:2]
                if th > src.shape[0] or tw > src.shape[1]:
                    continue
                score = cv2.minMaxLoc(cv2.matchTemplate(src, tpl, cv2.TM_CCOEFF_NORMED))[1]
            if score >= thr:
                seen = True
                break
        out[filename] = seen
    return out
