"""Where files live: program folder, bundled files, Documents\\ymir."""
import ctypes
import os
import shutil
import subprocess
import sys

from ymir.config import (IS_WIN, IS_MAC, STATS_FOLDER, OLD_STATS_FOLDER, OVERRIDE_FOLDER,
    IMAGE_FOLDER, GUIDE_FOLDER)


def app_dir():
    """Folder of the .exe (when compiled) or of this script. Templates, stats and
    debug screenshots live here, so they survive between runs."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    # this file is in ymir/, the program folder is one level up
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def asset_path(filename):
    """Images are loaded from the "image" folder. One next to the .exe / script wins
    (so you can swap an image without recompiling); otherwise the copy bundled
    inside the .exe is used."""
    local = os.path.join(app_dir(), IMAGE_FOLDER, filename)
    if os.path.exists(local):
        return local
    return os.path.join(getattr(sys, "_MEIPASS", app_dir()), IMAGE_FOLDER, filename)


def guide_path(filename):
    """guides/<filename>: one next to the .exe / script wins, else the copy bundled in the .exe."""
    local = os.path.join(app_dir(), GUIDE_FOLDER, filename)
    if os.path.exists(local):
        return local
    return os.path.join(getattr(sys, "_MEIPASS", app_dir()), GUIDE_FOLDER, filename)


def documents_dir():
    """The user's real Documents folder (follows OneDrive redirection on Windows)."""
    if sys.platform == "win32":
        try:
            buf = ctypes.create_unicode_buffer(260)
            # CSIDL_PERSONAL = 5 (My Documents), SHGFP_TYPE_CURRENT = 0
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:
                return buf.value
        except Exception:  # noqa: BLE001
            pass
    return os.path.join(os.path.expanduser("~"), "Documents")


def data_dir():
    """Documents\\ymir - created if it doesn't exist yet. The json lives here."""
    path = os.path.join(documents_dir(), STATS_FOLDER)
    old = os.path.join(documents_dir(), OLD_STATS_FOLDER)
    try:
        if os.path.isdir(old) and not os.path.exists(path):
            tmp = path + ".migrating"          # a half copy is never taken for the real folder
            shutil.copytree(old, tmp, dirs_exist_ok=True)
            os.replace(tmp, path)
        os.makedirs(path, exist_ok=True)
    except OSError:
        if os.path.isdir(old):
            return old
        return app_dir()   # can't create it: fall back to next to the script
    return path


def fisch_path(name=""):
    """A file or folder in Documents\\ymir\\fisch. Older files are moved there the first time."""
    base = data_dir()
    folder = os.path.join(base, "fisch")
    try:
        os.makedirs(folder, exist_ok=True)
        old = ["aria_debug"] + [f"fisch_{n}.json{e}" for n in (
            "catches", "fish", "fish_custom", "prices", "prices_custom", "mutations", "mutations_custom")
            for e in ("", ".bad")]
        for item in old:
            source, dest = os.path.join(base, item), os.path.join(folder, item)
            if os.path.exists(source) and not os.path.exists(dest):
                shutil.move(source, dest)
    except OSError:
        pass                        # in use: it is tried again next time
    return os.path.join(folder, name) if name else folder


def override_dir():
    """Documents\\ymir\\asset_override - the user's own pictures (not created here)."""
    return os.path.join(data_dir(), OVERRIDE_FOLDER)


def ensure_override_dir():
    """Create the asset_override folder if it doesn't exist yet and return its path."""
    path = override_dir()
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        pass
    return path


def override_path(filename):
    """The user's own copy of an image (asset_override/<filename>) or None if they didn't add one.
    `filename` is relative to the image folder, e.g. "retry_text.png" or
    "low quality fix/retry_text.png"."""
    path = os.path.join(override_dir(), filename)
    return path if os.path.isfile(path) else None


def open_override_folder():
    """Open the asset_override folder in the file explorer."""
    try:
        folder = ensure_override_dir()
        if IS_WIN:
            os.startfile(folder)
        else:
            subprocess.Popen(["open" if IS_MAC else "xdg-open", folder])
    except Exception:  # noqa: BLE001
        pass
