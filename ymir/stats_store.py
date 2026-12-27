"""ymir: stats_store."""
from tkinter import messagebox
import json
import os
import shutil
import threading
import time
import tkinter as tk

from ymir.config import STATS_FILE
from ymir.events import ev, log, stats
from ymir.fisch.catch_text import BUILTIN_MUTATIONS
from ymir.fisch.wiki import _catch
from ymir.paths import app_dir, data_dir, fisch_path
from ymir.state import STAT_NAMES, config_names, loot_store, use_config_names


def stats_path():
    return os.path.join(data_dir(), STATS_FILE)


def migrate_old_stats():
    """One time: if the json used to live next to the script, copy it into the Documents/ymir folder."""
    old = os.path.join(app_dir(), STATS_FILE)
    new = stats_path()
    if os.path.exists(old) and not os.path.exists(new) and os.path.abspath(old) != os.path.abspath(new):
        try:
            shutil.copy2(old, new)
        except OSError:
            pass


_save_lock = threading.Lock()


def rescale_windows(factor):
    """The GUI scale changed: saved sizes grow / shrink with it, places stay (restoring them
    already pulls a window back onto the screen)."""
    from ymir import preferences
    for geo in [preferences.settings.get("window")] + list(preferences.settings.get("windows", {}).values()):
        for key in ("w", "h"):
            if geo and key in geo:
                geo[key] = round(geo[key] * factor)


def full_height(win, h):
    """The height to remember: a rolled-up window keeps the one it rolls back down to."""
    st = win.__dict__.get("_col")
    return st["h"] if st and (st["on"] or st["busy"]) and "h" in st else h


TRACK_LINES = 3


def tracker_lines():
    """The saved tracker as exactly TRACK_LINES [mutation, fish] pairs."""
    from ymir import preferences
    lines = []
    for item in preferences.settings["webhook"].get("tracker") or []:
        ok = isinstance(item, list) and len(item) == 2 and all(isinstance(v, str) for v in item)
        lines.append(list(item) if ok else ["Any", "Any"])
    return (lines + [["Any", "Any"] for _ in range(TRACK_LINES)])[:TRACK_LINES]


def tracked_count(events, mutation, fish):
    want, name = mutation.lower(), fish.lower()
    return sum(e["kind"] == "catch"
               and (want == "any" or f" {want} " in f" {e.get('mutation', '').lower()} ")
               and (name == "any" or e.get("fish", "").lower() == name) for e in events)


def tracker_names(kind):
    """"Any" and every mutation / fish name known on this PC (nothing is downloaded here)."""
    names = set(BUILTIN_MUTATIONS) if kind == "mutations" else set()
    stem = "mutations" if kind == "mutations" else "fish"
    for file in (f"fisch_{stem}.json", f"fisch_{stem}_custom.json"):
        try:
            with open(fisch_path(file), "r", encoding="utf-8-sig") as fh:
                names.update(json.load(fh))
        except (OSError, ValueError, TypeError):
            pass
    lower = {n.lower(): n for n in sorted(names)           # one spelling of each
             if any(ch.isalpha() for ch in n)}             # "+35%" and the like are misreads
    return [("Any", "", None)] + [(n, "", None) for n in sorted(lower.values(), key=str.lower)]


def stats_file_settings():
    """The settings part of the stats json (window places have their own file, and so do the
    Discord secrets: they stay in the stats json only if that file could not be written)."""
    from ymir import preferences
    data = {k: v for k, v in preferences.settings.items() if k not in ("window", "windows")}
    if save_secrets():
        data["webhook"] = {k: v for k, v in data["webhook"].items() if k not in SECRET_KEYS}
    return data


SECRETS_FILE = "ymir_discord.json"     # Documents\\ymir: never send this file to anyone


SECRET_KEYS = ("url", "bot_token")


def secrets_path():
    return os.path.join(data_dir(), SECRETS_FILE)


def save_secrets():
    """Writes the webhook URL and bot token. True when they are safely on disk."""
    from ymir import preferences
    values = {k: preferences.settings["webhook"][k] for k in SECRET_KEYS}
    path = secrets_path()
    # a file that exists but can't be read is not replaced by empty boxes
    if not any(values.values()) and os.path.exists(path) and _read_json(path) is None:
        return False
    try:
        with _save_lock:
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                json.dump(values, f, indent=2)
            os.replace(path + ".tmp", path)
        return True
    except OSError as e:
        log(f"Could not save the Discord details: {e}")
        return False


def load_secrets():
    """Fills in the webhook URL and bot token. A value still in the stats json (an older
    version wrote it) wins over the secrets file."""
    from ymir import preferences
    saved = _read_json(secrets_path())
    if isinstance(saved, dict):
        for key in SECRET_KEYS:
            if not preferences.settings["webhook"][key] and isinstance(saved.get(key), str):
                preferences.settings["webhook"][key] = saved[key]


WINDOWS_FILE = "ymir_windows.json"     # Documents\\ymir: where every window was left


def windows_path():
    return os.path.join(data_dir(), WINDOWS_FILE)


def save_windows():
    from ymir import preferences
    try:
        with _save_lock:
            tmp = windows_path() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"window": preferences.settings.get("window"), "windows": preferences.settings.get("windows", {})},
                          f, indent=2)
            os.replace(tmp, windows_path())
    except OSError as e:
        log(f"Could not save the window positions: {e}")


def save_stats():
    """Writes stats AND settings (same json). Resetting stats never touches settings."""
    data = {"runs": stats["runs"], "errors": stats["errors"], "settings": stats_file_settings(),
            "loot": {k: v for k, v in loot_store.items() if v}, "counter_names": config_names}
    try:
        with _save_lock:   # the macro thread and the Settings window both save
            tmp = stats_path() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            os.replace(tmp, stats_path())  # never leaves a half-written file behind
    except OSError as e:
        log(f"Could not save stats: {e}")


BACKUP_FOLDER = "backup"         # Documents\ymir\backup: a copy of the json file


def backup_dir():
    path = os.path.join(data_dir(), BACKUP_FOLDER)
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        pass
    return path


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _backup_pairs():
    """[(file name, file in use, its backup)] for the stats json."""
    return [(name, os.path.join(data_dir(), name), os.path.join(backup_dir(), name))
            for name in (STATS_FILE,)]


def save_backups(only_missing=False):
    """Copy the json file into the backup folder. A file that can't be read (or is not valid
    json) is never copied, so a broken file can't replace a good backup."""
    for _name, live, bak in _backup_pairs():
        if only_missing and os.path.exists(bak):
            continue
        if _read_json(live) is None:
            continue
        try:
            tmp = bak + ".tmp"
            shutil.copyfile(live, tmp)
            os.replace(tmp, bak)
        except OSError:
            pass


def differing_backups():
    """Names of the json files whose backup is different from the file in use (a missing /
    unreadable file in use counts as different, a missing backup does not)."""
    out = []
    for name, live, bak in _backup_pairs():
        saved = _read_json(bak)
        if saved is not None and saved != _read_json(live):
            out.append(name)
    return out


def restore_backups(names):
    for name, live, bak in _backup_pairs():
        if name in names:
            try:
                tmp = live + ".tmp"
                shutil.copyfile(bak, tmp)
                os.replace(tmp, live)
            except OSError:
                pass


def offer_backup_restore():
    """At start: when a backup differs from the files in use (e.g. the computer shut off and a
    json was reset), ask whether the backup should overwrite them. Runs before anything is read."""
    names = differing_backups()
    if not names:
        return
    root = tk.Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", True)
    except tk.TclError:
        pass
    try:
        yes = messagebox.askyesno(
            "ymir - backup found",
            "The backup of your settings is different from the file in use:\n\n  "
            + "\n  ".join(names)
            + "\n\nThis can happen when the computer shut off and a file was reset.\n\n"
              "Overwrite the file in use with the backup?\n"
              "Yes = restore the backup.  No = keep the current file "
              "(the backup is replaced when the macro closes).",
            parent=root)
    finally:
        root.destroy()
    if yes:
        restore_backups(names)


def load_stats():
    from ymir import preferences
    migrate_old_stats()
    places = _read_json(windows_path())
    places = places if isinstance(places, dict) else None
    try:
        with open(stats_path(), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        preferences.load_settings(places)
        load_secrets()
        return  # no file yet (or unreadable): start from zero
    saved = data.get("settings")
    saved = dict(saved) if isinstance(saved, dict) else {}
    saved.update(places or {})
    preferences.load_settings(saved)
    if places is None:              # first time: move the old positions into their own file
        save_windows()
    try:
        stats["runs"] = int(data.get("runs", 0))
        stats["errors"] = int(data.get("errors", 0))
    except (TypeError, ValueError):
        pass
    try:
        for config, items in data.get("loot", {}).items():
            loot_store[config] = {name: [int(v[0]), str(v[1]), str(v[2])] for name, v in items.items()}
        for config, names in data.get("counter_names", {}).items():
            config_names[config] = {k: str(names[k]) for k in STAT_NAMES if k in names}
    except (AttributeError, TypeError, ValueError, IndexError):
        pass
    use_config_names(preferences.settings["family"])
    old = saved.get("webhook")
    move = isinstance(old, dict) and any(old.get(k) for k in SECRET_KEYS)
    load_secrets()
    if move:            # first start after the update: take them out of the stats json
        save_stats()
        save_backups()  # the backup copy still had them too


def push_stats(save=True):
    ev.put(("stats", stats["runs"], stats["errors"]))
    if save:
        save_stats()


def reset_stats():
    """Erase the counters back to 0 (every setting stays)."""
    from ymir.discord import reports
    from ymir.fisch import bar_finder
    from ymir.fisch import catches
    from ymir.fisch import levels
    from ymir import preferences
    stats.update(runs=0, errors=0)
    reports.fisch_events.clear()
    catches.clear_catches()
    bar_finder._reel_state.update(session_value=0, catch=("", 0), catch_at=0.0)
    if _catch.get("level"):
        _catch["level_start"] = levels.session_levels()[0]
    reports.report["since"] = time.time()
    ev.put(("loot_clear", preferences.settings["family"]))
    reports.report_rebase()
    push_stats()
    log("Stats reset to 0")
