"""ymir: fisch.levels."""
import json
import numpy as np
import re
import threading
import time

from ymir.config import IS_WIN
from ymir.events import log
from ymir.fisch.bar_finder import fisch_settings
from ymir.fisch.catches import _catches_lock, catches_path
from ymir.fisch.wiki import _catch, _ocr_words
from ymir.vision import _thread_sct
from ymir import events


LEVEL_RE = re.compile(r"level\s*[:.]?\s*(\d[\d,]*)", re.I)


MONEY_RE = re.compile(r"(?<![\d,.])(\d{1,3}(?:[,.]\d{3})+|\d{1,3})\s*C\s?[$S]", re.I)


_money_seen = []            # (time, balance) read this session; only for the Blackfairy rod


LEVEL_EVERY = 60.0          # seconds between looks at the bottom right corner


def screen_box(x, y, w, h):
    """Part of the macro's monitor, given in percent."""
    return {"left": events._monitor["left"] + int(events._monitor["width"] * x / 100),
            "top": events._monitor["top"] + int(events._monitor["height"] * y / 100),
            "width": max(1, int(events._monitor["width"] * w / 100)),
            "height": max(1, int(events._monitor["height"] * h / 100))}


def note_level(level):
    """Keeps the player's level. A drop or a big jump is usually a misread, so it has to be
    read twice before it counts, and then it is not counted as levels gained."""
    before = int(_catch.get("level", "0").replace(",", ""))
    if level == before:
        return
    if before and not 0 < level - before <= 20:
        if _catch.get("level_odd") != level:
            _catch["level_odd"] = level
            return
        _catch["level_start"] = level - max(0, before - _catch.get("level_start", before))
    _catch.setdefault("level_start", level)
    _catch["level"] = f"{level:,}"
    log(f"level: {level:,}")


def session_levels():
    """(level or None, levels gained since the start or the last reset)."""
    if not _catch.get("level"):     # not read since the app started: the one on the last catch
        saved = last_saved_level()
        return saved, 0
    level = int(_catch["level"].replace(",", ""))
    return level, max(0, level - _catch.get("level_start", level))


def last_saved_level():
    with _catches_lock:
        try:
            with open(catches_path(), "r", encoding="utf-8-sig") as fh:
                for e in reversed(json.load(fh)):
                    if e.get("level"):
                        return int(str(e["level"]).replace(",", ""))
        except (OSError, ValueError, TypeError, AttributeError):
            pass
    return None


def note_money(amount, now=None):
    """Keeps a balance reading. The first one, a drop or a big jump may be a misread, so those
    wait until the next look agrees (roughly: passive money keeps coming in between)."""
    now = time.time() if now is None else now
    last = _money_seen[-1][1] if _money_seen else None
    if last is None or not 0 <= amount - last <= max(250_000, last * 0.1):
        odd = _catch.get("money_odd")
        if not odd or abs(amount - odd[1]) > max(50_000, odd[1] * 0.02):
            _catch["money_odd"] = (now, amount)
            _catch["level_at"] = now - LEVEL_EVERY + 10     # look again soon
            return
        if last is None:
            _money_seen.append(odd)     # the session starts from the first of the two
    _catch.pop("money_odd", None)
    _money_seen.append((now, amount))


def money_gained(since):
    """(earned this session, earned after `since`), or None before the balance was read.
    It is the change in the balance, so money spent comes off."""
    seen = list(_money_seen)
    if not seen:
        return None
    then = next((a for t, a in reversed(seen) if t <= since), seen[0][1])
    return seen[-1][1] - seen[0][1], seen[-1][1] - then


def money(value):
    return f"C$ {value / 1e6:,.2f}M" if value >= 1e6 else f"C$ {value:,}"


def read_level(box):
    """Background thread: the level, and with the Blackfairy rod (it earns passive money) the
    balance under it, for the report."""
    from ymir.fisch import blackfairy
    try:
        img = np.array(_thread_sct().grab(box))[:, :, :3]
        words = " ".join(w[4] for w in _ocr_words(img))
        found = LEVEL_RE.search(words)
        if found:
            note_level(int(found.group(1).replace(",", "")))
        if fisch_settings()["rodtype"] == blackfairy.BLACKFAIRY:
            cash = MONEY_RE.search(re.sub(r"([,.])\s+(?=\d)", r"\1", words[found.end():] if found else words))
            if cash:
                note_money(int(re.sub(r"\D", "", cash.group(1))))
    except Exception as e:  # noqa: BLE001  (must never stop the macro)
        log(f"level: {e}")


def check_level():
    """Called at the start of every reel; only looks once in a while."""
    if IS_WIN and time.time() - _catch.get("level_at", 0.0) >= LEVEL_EVERY:
        _catch["level_at"] = time.time()
        threading.Thread(target=read_level, args=(screen_box(80, 75, 20, 25),), daemon=True).start()
