"""ymir: guide_web."""
import cv2
import hashlib
import numpy as np
import os
import re
import threading
import urllib.request

from ymir.paths import data_dir


# ----- pictures from the web inside a guide: ![text](https://...) -----
# They are downloaded once into Documents\\ymir\\guide_cache (so they also show offline afterwards).
GUIDE_CACHE_FOLDER = "guide_cache"


GUIDE_WEB_TIMEOUT = 10.0


GUIDE_WEB_MAX_BYTES = 12 * 1024 * 1024


_guide_web = {"loading": set(), "failed": set(), "version": 0}     # shared by every Guide window


_guide_web_lock = threading.Lock()


def is_web_url(text):
    return re.match(r"https?://", text.strip(), re.IGNORECASE) is not None


def guide_cache_file(url):
    """Where the downloaded copy of a web picture lives (None if the folder can't be made)."""
    path = os.path.join(data_dir(), GUIDE_CACHE_FOLDER)
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        return None
    return os.path.join(path, hashlib.sha1(url.encode("utf-8")).hexdigest()[:24] + ".img")


def guide_web_download(url):
    """Thread: download one web picture into the cache. Marks it failed if it can't be read as a picture."""
    ok = False
    try:
        dest = guide_cache_file(url)
        if dest is not None:
            req = urllib.request.Request(url, headers={
                "User-Agent": "Mozilla/5.0 (compatible; ymir-macro guide)", "Accept": "image/*,*/*;q=0.5"})
            with urllib.request.urlopen(req, timeout=GUIDE_WEB_TIMEOUT) as r:
                data = r.read(GUIDE_WEB_MAX_BYTES + 1)
            if 0 < len(data) <= GUIDE_WEB_MAX_BYTES and \
                    cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_UNCHANGED) is not None:
                tmp = dest + ".part"
                with open(tmp, "wb") as fh:
                    fh.write(data)
                os.replace(tmp, dest)
                ok = True
    except Exception:  # noqa: BLE001 - offline, 404, not a picture ... all just "failed"
        ok = False
    with _guide_web_lock:
        _guide_web["loading"].discard(url)
        if not ok:
            _guide_web["failed"].add(url)
        _guide_web["version"] += 1


def guide_web_start(url):
    with _guide_web_lock:
        if url in _guide_web["loading"] or url in _guide_web["failed"]:
            return
        _guide_web["loading"].add(url)
    threading.Thread(target=guide_web_download, args=(url,), daemon=True).start()
