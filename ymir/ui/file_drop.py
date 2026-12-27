"""ymir: ui.file_drop."""
import ctypes
import os
import time

from ymir.config import IS_WIN
from ymir.paths import data_dir


def _crash_log(text=None):
    """Documents/ymir/crash.log: a hard crash (the whole app closing) leaves its Python stack in
    here, and an error inside a callback leaves its traceback."""
    try:
        path = os.path.join(data_dir(), "crash.log")
        if text is None:
            import faulthandler
            global _crash_file
            if _crash_file is None:
                _crash_file = open(path, "a", buffering=1)
                faulthandler.enable(file=_crash_file, all_threads=True)
        else:
            with open(path, "a", encoding="utf-8") as f:
                f.write(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n{text}\n")
    except Exception:  # noqa: BLE001
        pass


_crash_file = None


def enable_file_drop(widget, callback):
    """Let files be dragged onto a window: callback(list of paths) runs in the UI thread.
    Windows: native (no extra package, works the same as a script or as a built .exe).
    Elsewhere: tkinterdnd2 when it is installed.
    Returns True when dropping works for that window."""
    _crash_log()
    if IS_WIN:
        try:
            from ctypes import wintypes
            # private handles, so the argument types set here can't affect any other ctypes call
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            shell32 = ctypes.WinDLL("shell32", use_last_error=True)
            widget.update_idletasks()
            hwnd = widget.winfo_id()          # the window that fills the client area (where files land)
            LRESULT = ctypes.c_ssize_t
            WNDPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_void_p, ctypes.c_uint,
                                         ctypes.c_size_t, ctypes.c_ssize_t)
            get = user32.GetWindowLongPtrW
            get.restype, get.argtypes = ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_int]
            put = user32.SetWindowLongPtrW
            put.restype, put.argtypes = ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
            call = user32.CallWindowProcW
            call.restype = LRESULT
            call.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
            query = shell32.DragQueryFileW
            query.restype, query.argtypes = ctypes.c_uint, [ctypes.c_void_p, ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_uint]
            finish = shell32.DragFinish
            finish.restype, finish.argtypes = None, [ctypes.c_void_p]
            accept = shell32.DragAcceptFiles
            accept.restype, accept.argtypes = None, [ctypes.c_void_p, ctypes.c_int]
            old = get(hwnd, -4)                                # GWL_WNDPROC
            if not old:
                return False

            def run(paths):
                try:
                    callback(paths)
                except Exception:  # noqa: BLE001
                    import traceback
                    _crash_log("drop callback failed:\n" + traceback.format_exc())

            def proc(h, msg, wp, lp):
                try:
                    if msg == 0x0233:                           # WM_DROPFILES
                        paths = []
                        try:
                            for i in range(query(wp, 0xFFFFFFFF, None, 0)):
                                n = query(wp, i, None, 0)
                                buf = ctypes.create_unicode_buffer(n + 1)
                                query(wp, i, buf, n + 1)
                                paths.append(buf.value)
                        finally:
                            finish(wp)
                        if paths:
                            widget.after(50, lambda: run(paths))   # never work inside the message itself
                        return 0
                except Exception:  # noqa: BLE001
                    import traceback
                    _crash_log("drop hook failed:\n" + traceback.format_exc())
                    return 0
                return call(old, h, msg, wp, lp)

            widget._drop_proc = WNDPROC(proc)                   # keep it alive as long as the window
            put(hwnd, -4, ctypes.cast(widget._drop_proc, ctypes.c_void_p))
            accept(hwnd, 1)
            try:                                                # also when the app runs as administrator
                flt = user32.ChangeWindowMessageFilterEx
                flt.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p]
                for msg in (0x0233, 0x0049, 0x004A):
                    flt(hwnd, msg, 1, None)
            except Exception:  # noqa: BLE001
                pass
            return True
        except Exception:  # noqa: BLE001
            import traceback
            _crash_log("could not enable file drop:\n" + traceback.format_exc())
            return False
    try:
        from tkinterdnd2 import TkinterDnD, DND_FILES
        root = widget.winfo_toplevel()
        TkinterDnD._require(root)
        widget.drop_target_register(DND_FILES)
        widget.dnd_bind("<<Drop>>", lambda e: callback(list(root.tk.splitlist(e.data))))
        return True
    except Exception:  # noqa: BLE001
        return False
