"""ymir: ui.clipboard. A picture from the clipboard (a snip, a Print Screen or a copied file)."""
import cv2
import numpy as np
import struct

from ymir.config import IS_WIN


def dib_to_image(data):
    """A Windows clipboard bitmap (CF_DIB) -> BGR picture, or None."""
    if len(data) < 40:
        return None
    head, width, height, _planes, bits, packed = struct.unpack_from("<IiiHHI", data, 0)
    used = struct.unpack_from("<I", data, 32)[0]
    if bits not in (24, 32) or packed not in (0, 3) or width <= 0 or not height:
        return None
    start = head + (12 if packed == 3 and head == 40 else 0) + used * 4
    stride = (width * bits + 31) // 32 * 4
    rows = abs(height)
    if len(data) < start + stride * rows:
        return None
    pix = np.frombuffer(data, np.uint8, stride * rows, start).reshape(rows, stride)
    img = pix[:, :width * bits // 8].reshape(rows, width, bits // 8)[:, :, :3]
    return (img[::-1] if height > 0 else img).copy()        # positive height = bottom row first


def _windows():
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32")
    kernel32 = ctypes.WinDLL("kernel32")
    shell32 = ctypes.WinDLL("shell32")
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.GetClipboardData.argtypes, user32.GetClipboardData.restype = [wintypes.UINT], ctypes.c_void_p
    kernel32.GlobalLock.argtypes, kernel32.GlobalLock.restype = [ctypes.c_void_p], ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalSize.argtypes, kernel32.GlobalSize.restype = [ctypes.c_void_p], ctypes.c_size_t
    shell32.DragQueryFileW.argtypes = [ctypes.c_void_p, wintypes.UINT, ctypes.c_wchar_p, wintypes.UINT]
    if not user32.OpenClipboard(None):
        return None
    try:
        handle = user32.GetClipboardData(15)            # CF_HDROP: a file copied in Explorer
        if handle:
            buf = ctypes.create_unicode_buffer(1024)
            if shell32.DragQueryFileW(handle, 0, buf, 1024):
                return cv2.imdecode(np.fromfile(buf.value, np.uint8), cv2.IMREAD_COLOR)
        handle = user32.GetClipboardData(8)             # CF_DIB
        if not handle:
            return None
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            return None
        try:
            return dib_to_image(ctypes.string_at(pointer, kernel32.GlobalSize(handle)))
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def clipboard_image():
    """BGR picture on the clipboard, or None."""
    try:
        if IS_WIN:
            return _windows()
        from PIL import ImageGrab       # elsewhere only when Pillow is installed
        got = ImageGrab.grabclipboard()
        if isinstance(got, list):
            return cv2.imread(got[0]) if got else None
        return None if got is None else cv2.cvtColor(np.array(got.convert("RGB")), cv2.COLOR_RGB2BGR)
    except Exception:  # noqa: BLE001
        return None
