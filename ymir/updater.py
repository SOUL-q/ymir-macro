"""ymir: updater."""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import urllib.request

from ymir.config import IS_WIN, UPDATE_REPO, UPDATE_TIMEOUT
from ymir.events import ev, log


# ------------------------------- updater --------------------------------
_update = {"busy": False}


def parse_version(text):
    """'v1.1.2' -> (1, 1, 2, 0) so versions can be compared."""
    nums = [int(n) for n in re.findall(r"\d+", str(text))][:4]
    return tuple(nums + [0] * (4 - len(nums)))


def update_repo_ok():
    return bool(re.fullmatch(r"[\w.-]+/[\w.-]+", UPDATE_REPO)) and "REPO_NAME" not in UPDATE_REPO


def fetch_latest_release():
    """Ask GitHub for the latest (non-draft, non-prerelease) release of UPDATE_REPO."""
    req = urllib.request.Request(
        f"https://api.github.com/repos/{UPDATE_REPO}/releases/latest",
        headers={"User-Agent": "ymir-macro-updater", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=UPDATE_TIMEOUT) as r:
        data = json.loads(r.read().decode("utf-8"))
    info = {"tag": str(data.get("tag_name", "")),
            "page": data.get("html_url") or f"https://github.com/{UPDATE_REPO}/releases",
            "url": None, "size": None, "digest": None}
    prefix = f"https://github.com/{UPDATE_REPO}/releases/download/"
    for a in data.get("assets", []):
        url = a.get("browser_download_url", "")
        if IS_WIN and a.get("name", "").lower().endswith(".exe") and url.startswith(prefix):
            info.update(url=url, size=a.get("size"), digest=a.get("digest"))
            break
    return info


def _update_check_worker(manual):
    info, error = None, None
    try:
        info = fetch_latest_release()
    except urllib.error.HTTPError as e:
        error = "no release found on GitHub" if e.code == 404 else f"GitHub answered {e.code}"
    except Exception as e:  # noqa: BLE001  (no internet, timeout, bad json ...)
        error = f"{type(e).__name__}: {e}"
    ev.put(("update_result", manual, info, error))


def start_update_check(manual=False):
    if _update["busy"]:
        return
    if not update_repo_ok():
        if manual:
            log("Error: update checker - set UPDATE_REPO (owner/repo) at the top of the script")
        return
    _update["busy"] = True
    log("Checking for updates...")
    threading.Thread(target=_update_check_worker, args=(manual,), daemon=True).start()


def _install_update_worker(info):
    """Download the new .exe next to the running one, check it, then hand over to a small .bat
    that waits for this program to close, swaps the files and starts the new version."""
    exe = sys.executable
    new_path = exe + ".new"
    try:
        log(f"Downloading {info['tag']}...")
        req = urllib.request.Request(info["url"], headers={"User-Agent": "ymir-macro-updater"})
        sha = hashlib.sha256()
        done, last_pct = 0, -1
        with urllib.request.urlopen(req, timeout=UPDATE_TIMEOUT) as r, open(new_path, "wb") as f:
            total = int(r.headers.get("Content-Length") or info.get("size") or 0)
            while True:
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                f.write(chunk)
                sha.update(chunk)
                done += len(chunk)
                if total:
                    pct = done * 100 // total // 20 * 20
                    if pct != last_pct:
                        last_pct = pct
                        log(f"Downloading update... {pct}%")
        # make sure it is the whole, real file
        if info.get("size") and done != info["size"]:
            raise RuntimeError(f"incomplete download ({done} of {info['size']} bytes)")
        with open(new_path, "rb") as f:
            if f.read(2) != b"MZ":
                raise RuntimeError("the downloaded file is not a Windows program")
        digest = str(info.get("digest") or "")
        if digest.startswith("sha256:") and digest[7:].lower() != sha.hexdigest():
            raise RuntimeError("the download does not match GitHub's checksum")

        q = lambda path: path.replace("%", "%%")      # % is special inside a .bat
        bat = os.path.join(tempfile.gettempdir(), "ymir_update.bat")
        with open(bat, "w", encoding="mbcs", errors="replace", newline="\r\n") as f:
            f.write("\n".join([
                "@echo off",
                "set _MEIPASS2=",
                "set PYINSTALLER_RESET_ENVIRONMENT=1",
                f'cd /d "{q(os.path.dirname(exe))}"',
                "set /a n=0",
                ":wait",
                "set /a n+=1",
                f'move /y "{q(new_path)}" "{q(exe)}" >nul 2>&1',
                "if not errorlevel 1 goto done",
                "if %n% geq 60 goto end",
                "ping -n 2 127.0.0.1 >nul",
                "goto wait",
                ":done",
                f'start "" "{q(exe)}"',
                ":end",
                '(goto) 2>nul & del "%~f0"',
            ]) + "\n")
        env = {k: v for k, v in os.environ.items() if k != "_MEIPASS2"}
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        subprocess.Popen(["cmd", "/c", bat], env=env, close_fds=True,
                         creationflags=0x08000000 | 0x00000008)   # no window, detached
        log("Update downloaded - restarting...")
        ev.put(("update_ready",))
    except Exception as e:  # noqa: BLE001
        log(f"Error: update failed - {type(e).__name__}: {e}")
        try:
            os.remove(new_path)
        except OSError:
            pass
        _update["busy"] = False


def install_update(info):
    threading.Thread(target=_install_update_worker, args=(info,), daemon=True).start()
