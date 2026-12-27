"""ymir: macros.files."""
import ctypes
import cv2
import json
import os
import re
import shutil
import sys
import threading
import urllib.request
import zipfile

from ymir.config import BASE_HEIGHT, FILE_ICON_FILE, IS_WIN, PACK_ICON_FILE
from ymir.engine import _screen_scale
from ymir.guide_web import is_web_url
from ymir.macros.parser import parse_macro
from ymir.paths import app_dir, asset_path, data_dir, override_path
from ymir.vision import _read_image


# --------------------------- custom macros (.ymir) -------------------------
# Settings > Macros > "+" : your own macro, written as a pseudo-script or recorded. Every macro is
# ONE plain text file in Documents\ymir\Custom-Macros, so sharing it = sending the file
# (drop a received .ymir into that folder and it shows up in the dropdown).
CUSTOM_FOLDER = "Custom-Macros"


REC_FOLDER = "Recordings"          # Documents\\ymir\\Recordings: the suggested place for TinyTask-style .rec files


REC_COUNTDOWN_SECONDS = 5          # Record window > Countdown


MACRO_EXT = ".ymir"


REC_EXT = ".rec"                   # TinyTask-style recordings can be played too


REC_PREFIX = "rec:"                # settings["family"] of a recording = "rec:<file name>"


CUSTOM_PREFIX = "custom:"          # settings["family"] of a custom macro = "custom:<file name>"


CUSTOM_BADGE_COLORS = (("#14b8a6", "#04201d"), ("#a855f7", "#ffffff"), ("#f97316", "#1c0a00"),
                       ("#ec4899", "#ffffff"), ("#22c55e", "#052e12"), ("#0ea5e9", "#021824"))


BUILTIN_FOLDER = "built in"        # macros shipped with the app; build with --add-data "built in;built in"


BUILTIN_MARK = "|"                 # "custom:|<file name>" = built in (Windows file names can't hold "|")


MACRO_HEADER_RE = re.compile(r"^(name|author|description|version|type|tag)\s*:\s*(.*)$", re.I)


# "type: ..." is the run mode of the macro:
#   forever  - the macro starts again as soon as it is finished, until you press Stop (default)
#   once     - the macro runs one time and then stops
MACRO_TYPES = {
    "forever": "repeats until you press Stop (default)",
    "once": "runs one time, then stops",
}


MACRO_TYPE_ALIASES = {"loop": "forever", "repeat": "forever", "infinite": "forever", "endless": "forever",
                      "mission": "forever", "missions": "forever", "raid": "forever", "raids": "forever",
                      "single": "once", "one": "once", "one-shot": "once", "oneshot": "once", "1": "once"}


# functions a macro can call (with or without the brackets):  stop()
MACRO_FUNCS = ("stop", "addrun", "adderror", "resettime")


MACRO_CALL_RE = re.compile(r"^([A-Za-z_]+)\s*\(\s*\)$")


DEFAULT_MACRO_TYPE = "forever"             # a macro without a type: line repeats


MACRO_MAX_SECONDS = 3600.0


SPAMCLICK_MIN_GAP = 0.005          # spamclick: shortest delay between two clicks (= 200 clicks per second)


MACRO_MAX_DEPTH = 6                 # repeat / if inside repeat / if inside ...


MACRO_MAX_LANES = 6                 # 'together' blocks: how many things can run at once


MACRO_IMG_EXTS = (".png", ".jpg", ".jpeg", ".bmp")   # pictures a macro can look for (find / imgclick)


MACRO_INDENT = "    "                # one level of indentation (optional in a script, ignored when running)


IMAGE_CONF_MIN, IMAGE_CONF_MAX = 0.30, 0.99   # Fix image detection > Confidence sliders


CUSTOM_IMG_THRESHOLD = 0.85         # how well a macro picture has to match to count as seen


_custom_held = set()                # keys a macro has pressed with "down" and not released yet


_mouse_held = set()                 # mouse buttons held with "mousedown"


def custom_dir():
    """Documents\\ymir\\Custom-Macros - created if it doesn't exist yet."""
    path = os.path.join(data_dir(), CUSTOM_FOLDER)
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        pass
    return path


FILE_PROGID = "Ymir.Macro"      # the Windows file type .ymir is attached to


PACK_PROGID = "Ymir.Pack"       # ... and .ymirpack


def register_ymir_file_type():
    """Windows: give every .ymir file its own icon in Explorer (the lambda, FILE_ICON_FILE) and every
    .ymirpack the lambda with a parcel on it (PACK_ICON_FILE). Written under HKEY_CURRENT_USER, so no
    admin rights are needed, and only when something is different, so a normal start touches
    nothing. The icons are copied into Documents\\ymir first: a one-file .exe unpacks itself into a
    temp folder that is deleted again, and the registry has to point at a file that stays.
    Double-clicking a file is not changed (no open command is set).
    Never raises - a missing icon or a locked registry just means the files keep the plain icon."""
    if not IS_WIN:
        return
    try:
        import filecmp
        import winreg
        changed = False

        def stage(name):
            src = asset_path(name)
            if not os.path.isfile(src):
                return None
            dest = os.path.join(data_dir(), name)
            try:
                if not os.path.isfile(dest) or not filecmp.cmp(src, dest, shallow=False):
                    shutil.copyfile(src, dest)
            except OSError:
                dest = src                      # can't copy it: point at the bundled one
            return dest

        def put(path, name, value):
            nonlocal changed
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, path, 0,
                                    winreg.KEY_READ | winreg.KEY_WRITE) as key:
                try:
                    if winreg.QueryValueEx(key, name)[0] == value:
                        return
                except OSError:
                    pass
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
                changed = True

        classes = "Software\\Classes\\"
        icon = stage(FILE_ICON_FILE)
        if icon:
            put(classes + MACRO_EXT, "", FILE_PROGID)
            put(classes + MACRO_EXT, "Content Type", "text/plain")      # a .ymir is plain text
            put(classes + MACRO_EXT, "PerceivedType", "text")
            put(classes + FILE_PROGID, "", "Ymir macro")                # the "Type" column in Explorer
            put(classes + FILE_PROGID + "\\DefaultIcon", "", icon + ",0")
        icon = stage(PACK_ICON_FILE)
        if icon:
            put(classes + PACK_EXT, "", PACK_PROGID)
            put(classes + PACK_PROGID, "", "Ymir macro pack")
            put(classes + PACK_PROGID + "\\DefaultIcon", "", icon + ",0")
        if changed:                             # tell Explorer, so the icon shows without a restart
            ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)   # SHCNE_ASSOCCHANGED
    except Exception:  # noqa: BLE001
        pass


def is_custom(key):
    return isinstance(key, str) and key.startswith(CUSTOM_PREFIX)


def is_builtin(key):
    """A macro shipped with the app (the "built in" folder). Editing it saves a copy."""
    return is_custom(key) and key.startswith(CUSTOM_PREFIX + BUILTIN_MARK)


def builtin_dir():
    """The "built in" folder next to the .exe / script, else the copy bundled in the .exe."""
    local = os.path.join(app_dir(), BUILTIN_FOLDER)
    if os.path.isdir(local):
        return local
    return os.path.join(getattr(sys, "_MEIPASS", app_dir()), BUILTIN_FOLDER)


def custom_filename(key):
    if is_builtin(key):
        return key[len(CUSTOM_PREFIX + BUILTIN_MARK):]
    return key[len(CUSTOM_PREFIX):] if is_custom(key) else str(key)


def custom_path(key):
    """Full path of a macro; basename() so a hand-edited setting can never leave the folder."""
    folder = builtin_dir() if is_builtin(key) else custom_dir()
    return os.path.join(folder, os.path.basename(custom_filename(key)))


def is_rec(key):
    return isinstance(key, str) and key.startswith(REC_PREFIX)


def rec_filename(key):
    return key[len(REC_PREFIX):] if is_rec(key) else str(key)


def rec_dir():
    """Documents\\ymir\\Recordings - created if it doesn't exist yet."""
    path = os.path.join(data_dir(), REC_FOLDER)
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        pass
    return path


def safe_rec_name(text):
    """What the person typed -> a file name without extension ('' when nothing usable is left)."""
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "", text or "").strip().strip(".").strip()
    if name.lower().endswith(REC_EXT):
        name = name[:-len(REC_EXT)].strip()
    return name[:80]


def rec_folders():
    """Where .rec files are looked for: Recordings first, then Custom-Macros."""
    return [rec_dir(), custom_dir()]


def rec_path(key):
    """Full path of a recording; basename() so a hand-edited setting can never leave the folders."""
    name = os.path.basename(rec_filename(key))
    packed = pack_file("rec", name)
    if packed:
        return packed
    for folder in rec_folders():
        path = os.path.join(folder, name)
        if os.path.isfile(path):
            return path
    return os.path.join(rec_dir(), name)


def family_valid(key):
    """A macro (.ymir) or a recording (.rec) whose file is still there."""
    if is_rec(key):
        return os.path.isfile(rec_path(key))
    return is_custom(key) and os.path.isfile(custom_path(key))


def safe_macro_filename(name):
    base = re.sub(r"[^\w\- ]+", "", name, flags=re.UNICODE).strip().replace(" ", "_")[:60]
    return (base or "macro") + MACRO_EXT


def custom_badge(name):
    from ymir import preferences
    letter = next((ch for ch in name if ch.isalnum()), "?").upper()
    if preferences.settings.get("theme") == "Mono":         # the monochrome theme keeps every badge grey
        return (letter, "#3a3a3a", "#ededed")
    bg, fg = CUSTOM_BADGE_COLORS[sum(name.encode("utf-8")) % len(CUSTOM_BADGE_COLORS)]
    return (letter, bg, fg)


# --------------------------- macro packs (.ymirpack) -------------------------
# A macro can have a folder of its own next to it (Custom-Macros\<name>\ beside <name>.ymir):
#   guide.md, pics\ (guide pictures), images\ (pictures it looks for, 1080p), rec\ (recordings).
# Share zips the script and everything it uses into one .ymirpack; adding that file unpacks it.
PACK_EXT = ".ymirpack"


PACK_MAX_BYTES = 50 * 1024 * 1024


PACK_OK = re.compile(r"manifest\.json|macro\.ymir|guide\.md|images/[\w\-.]+\.(png|jpe?g|bmp)"
                     r"|pics/[^/\\:]+\.(png|jpe?g|bmp|webp)|rec/[^/\\:]+\.rec", re.I)


PACK_GUIDE_PIC = re.compile(r'!\[[^\]]*\]\(\s*([^)\s]+)(?:\s+"[^"]*")?\s*\)')


GUIDE_PIC_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".webp")    # pictures a macro's guide can show


# a ``` block (group 1, up to its closing fence) or an <!-- HTML comment -->
GUIDE_SKIP = re.compile(r"(^[ \t]*```.*?(?:^[ \t]*```[^\n]*$|\Z))|<!--.*?-->", re.M | re.S)


_pack = {"run": None, "ui": None}      # folder of the running macro / of the one open in the editor


def pack_dir(key):
    return os.path.splitext(custom_path(key))[0]


def guide_template(name):
    return (f"# {name or 'My macro'}\n\nWhat it does and how to set it up.\n\n"
            "## Setup\n\n1. First step\n2. Second step\n")


def strip_guide_comments(md):
    """The guide without <!-- comments --> (those inside ``` blocks stay)."""
    return GUIDE_SKIP.sub(lambda m: m.group(1) or "", md)


def guide_picture_refs(md):
    """The pictures a guide really shows: not the ones in comments, ``` blocks or `code`."""
    md = re.sub(r"`[^`\n]*`", "", GUIDE_SKIP.sub("", md))
    return PACK_GUIDE_PIC.findall(md)


def current_pack():
    """The folder to look in first. The macro thread and the windows each have their own, so
    editing one macro never changes the pictures of the one that is running."""
    from ymir import preferences
    if threading.current_thread() is not threading.main_thread():
        return _pack["run"]
    if _pack["ui"] is not None:
        return _pack["ui"] or None
    key = preferences.settings.get("family")
    return pack_dir(key) if is_custom(key) else None


# folders inside a macro's images\ folder that are also searched, only to keep it tidy
IMAGE_SUBFOLDERS = ("blackfairy", "pinions_aria")


def pack_file(sub, name):
    folder = current_pack()
    if not folder:
        return None
    subs = [sub]
    if sub == "images":     # directly in images\ first, then the tidy folders
        subs += [os.path.join(sub, s) for s in IMAGE_SUBFOLDERS]
    for s in subs:
        path = os.path.join(folder, s, name)
        if os.path.isfile(path):
            return path
    return None


def picture_path(name):
    """The user's own picture, else the macro's, else the built-in one (None if there is none)."""
    built_in = asset_path(name)
    return (override_path(name) or pack_file("images", name)
            or (built_in if os.path.isfile(built_in) else None))


def move_pack(old_path, new_path):
    """A macro file was renamed: its folder goes with it."""
    old, new = os.path.splitext(old_path)[0], os.path.splitext(new_path)[0]
    if old == new or not os.path.isdir(old):
        return
    if os.path.isdir(new) and not os.path.samefile(old, new):
        shutil.rmtree(new)          # the macro of that name was just replaced
    os.rename(old, new)


def export_pack(key, dest):
    """Write the macro and everything it uses to `dest`. Raises RuntimeError / OSError."""
    from ymir.macros import syntax
    from ymir import preferences
    with open(custom_path(key), "r", encoding="utf-8-sig") as fh:
        text = fh.read()
    folder = pack_dir(key)
    before, _pack["ui"] = _pack["ui"], folder
    try:
        _meta, program, errors = parse_macro(text)
        if errors:
            raise RuntimeError(f"fix line {errors[0][0]} first: {errors[0][1]}")
        scale = _screen_scale()
        files = {}                  # name in the zip -> bytes, or a path to copy
        conf = {}
        for name in syntax.macro_node_images(program):
            if name in preferences.settings.get("image_conf", {}):
                conf[name] = preferences.settings["image_conf"][name]
            mine, packed = override_path(name), pack_file("images", name)
            if mine:                # taken on this screen: stored at 1080p size
                img = _read_image(mine)
                if img is None:
                    raise RuntimeError(f"picture {name} could not be read")
                if abs(scale - 1.0) > 0.01:
                    img = cv2.resize(img, None, fx=1 / scale, fy=1 / scale,
                                     interpolation=cv2.INTER_AREA if scale > 1 else cv2.INTER_CUBIC)
                files[f"images/{name}"] = cv2.imencode(os.path.splitext(name)[1], img)[1].tobytes()
            elif packed:
                files[f"images/{name}"] = packed
            elif not os.path.isfile(asset_path(name)):
                raise RuntimeError(f"picture {name} is missing")
        for raw in text.splitlines():
            words = syntax._strip_macro_comment(raw).split(None, 1)
            if len(words) == 2 and words[0].lower() == "rec":
                rec = words[1].strip()
                if not rec.lower().endswith(REC_EXT):
                    rec += REC_EXT
                files[f"rec/{os.path.basename(rec)}"] = rec_path(REC_PREFIX + rec)
        guide = os.path.join(folder, "guide.md")
        if os.path.isfile(guide):
            files["guide.md"] = guide
            with open(guide, "r", encoding="utf-8-sig") as fh:
                md = fh.read()
            for ref in guide_picture_refs(md):
                if is_web_url(ref):
                    continue
                rel = urllib.parse.unquote(ref.strip()).replace("\\", "/")
                while rel.startswith("./"):
                    rel = rel[2:]
                if rel in files:
                    continue
                path = os.path.join(folder, rel)
                if not PACK_OK.fullmatch(rel) or not os.path.isfile(path):
                    raise RuntimeError(f"guide picture '{ref}' must be a file in the pics folder")
                files[rel] = path
    finally:
        _pack["ui"] = before
    manifest = {"format": 1, "screen_height": round(scale * BASE_HEIGHT), "image_conf": conf}
    tmp = dest + ".tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("macro.ymir", text)
        z.writestr("manifest.json", json.dumps(manifest))
        for arc, what in files.items():
            if isinstance(what, bytes):
                z.writestr(arc, what)
            else:
                z.write(what, arc)
    os.replace(tmp, dest)
    return sorted(files)


def read_pack(path):
    """Check a .ymirpack without writing anything -> (script text, manifest, file names)."""
    with zipfile.ZipFile(path) as z:
        items = [i for i in z.infolist() if not i.is_dir()]
        names = [i.filename for i in items]
        if any(not PACK_OK.fullmatch(n) for n in names) or "macro.ymir" not in names:
            raise RuntimeError("this is not a macro pack (unexpected or missing files)")
        if sum(i.file_size for i in items) > PACK_MAX_BYTES:
            raise RuntimeError("the pack is too big")
        text = z.read("macro.ymir").decode("utf-8-sig", errors="replace")
        manifest = json.loads(z.read("manifest.json")) if "manifest.json" in names else {}
    if not isinstance(manifest, dict):
        raise RuntimeError("the pack's manifest is damaged")
    return text, manifest, names


def import_pack(path):
    """Unpack into Custom-Macros without overwriting anything -> the new .ymir file name."""
    from ymir import preferences
    _text, manifest, names = read_pack(path)
    base = os.path.splitext(safe_macro_filename(os.path.splitext(os.path.basename(path))[0]))[0]
    name, n = base, 2
    while any(os.path.exists(os.path.join(custom_dir(), name + e)) for e in ("", MACRO_EXT)):
        name, n = f"{base}_{n}", n + 1
    folder = os.path.join(custom_dir(), name)
    try:
        with zipfile.ZipFile(path) as z:
            for item in names:
                if item not in ("macro.ymir", "manifest.json"):
                    z.extract(item, folder)
            with open(folder + MACRO_EXT, "wb") as fh:
                fh.write(z.read("macro.ymir"))
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)     # never leave half a pack behind
        raise
    conf = manifest.get("image_conf")
    if isinstance(conf, dict):
        store = preferences.settings.setdefault("image_conf", {})
        for img, value in conf.items():
            if f"images/{img}" in names and isinstance(value, (int, float)):
                store.setdefault(img, round(float(min(IMAGE_CONF_MAX, max(IMAGE_CONF_MIN, value))), 2))
    return name + MACRO_EXT


_custom_list_cache = {"sig": None, "found": []}


def list_custom_macros():
    """[(key, display name, file name)] of every .ymir in Custom-Macros, then the built in ones. The
    headers are only read again when a file was added, removed or changed."""
    sources = []        # (folder, key prefix, file name)
    sig = []
    for folder, prefix in ((custom_dir(), CUSTOM_PREFIX), (builtin_dir(), CUSTOM_PREFIX + BUILTIN_MARK)):
        try:
            files = sorted(os.listdir(folder), key=str.lower)
        except OSError:
            continue
        for fname in files:
            if not fname.lower().endswith(MACRO_EXT):
                continue
            try:
                stamp = os.path.getmtime(os.path.join(folder, fname))
            except OSError:
                stamp = 0
            sources.append((folder, prefix, fname))
            sig.append((prefix, fname, stamp))
    sig = tuple(sig)
    if _custom_list_cache["sig"] == sig:
        return list(_custom_list_cache["found"])
    found = _read_custom_macros(sources)
    _custom_list_cache["sig"], _custom_list_cache["found"] = sig, found
    return list(found)


def _read_custom_macros(sources):
    found = []
    for folder, prefix, fname in sources:
        name = os.path.splitext(fname)[0]
        try:
            with open(os.path.join(folder, fname), "r", encoding="utf-8-sig") as fh:
                for i, line in enumerate(fh):
                    m = MACRO_HEADER_RE.match(line.strip())
                    if m and m.group(1).lower() == "name" and m.group(2).strip():
                        name = m.group(2).strip()
                        break
                    if i > 40:
                        break
        except (OSError, UnicodeDecodeError):
            continue
        found.append((prefix + fname, name, fname))
    return found


def normalize_macro_type(word):
    """'Mission' / 'raid' ... -> 'mission' | 'raid'. None when it is not a known type."""
    w = (word or "").strip().lower()
    w = MACRO_TYPE_ALIASES.get(w, w)
    return w if w in MACRO_TYPES else None


_macro_type_cache = {}      # file name -> (mtime, type)


def custom_macro_type(key):
    """The type: of a custom macro ('mission' when the line is missing or unknown)."""
    from ymir.macros import syntax
    path = custom_path(key)
    try:
        stamp = os.path.getmtime(path)
    except OSError:
        return DEFAULT_MACRO_TYPE
    hit = _macro_type_cache.get(path)
    if hit and hit[0] == stamp:
        return hit[1]
    kind = DEFAULT_MACRO_TYPE
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            for i, line in enumerate(fh):
                m = MACRO_HEADER_RE.match(syntax._strip_macro_comment(line))
                if m and m.group(1).lower() == "type":
                    kind = normalize_macro_type(m.group(2)) or DEFAULT_MACRO_TYPE
                    break
                if i > 40:
                    break
    except (OSError, UnicodeDecodeError):
        pass
    _macro_type_cache[path] = (stamp, kind)
    return kind


_macro_author_cache = {}    # file path -> (mtime, author)


def custom_macro_author(key):
    """The author: line of a custom macro ('' when there is none)."""
    path = custom_path(key)
    try:
        stamp = os.path.getmtime(path)
    except OSError:
        return ""
    hit = _macro_author_cache.get(path)
    if hit and hit[0] == stamp:
        return hit[1]
    author = ""
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            for i, line in enumerate(fh):
                m = MACRO_HEADER_RE.match(line.strip())
                if m and m.group(1).lower() == "author":
                    author = m.group(2).strip()
                    break
                if i > 40:
                    break
    except (OSError, UnicodeDecodeError):
        pass
    _macro_author_cache[path] = (stamp, author)
    return author


def custom_macro_is_fisch(key):
    """True when the macro has a "tag: fisch" line."""
    from ymir.macros import syntax
    try:
        with open(custom_path(key), "r", encoding="utf-8-sig") as fh:
            for i, line in enumerate(fh):
                m = MACRO_HEADER_RE.match(syntax._strip_macro_comment(line))
                if m and m.group(1).lower() == "tag":
                    return m.group(2).strip().lower() == "fisch"
                if i > 40:
                    break
    except (OSError, UnicodeDecodeError):
        pass
    return False


def list_rec_macros():
    """[(key, display name, file name)] of every .rec in Recordings and Custom-Macros."""
    found, seen = [], set()
    for folder in rec_folders():
        try:
            files = sorted(os.listdir(folder), key=str.lower)
        except OSError:
            continue
        for fname in files:
            low = fname.lower()
            if low.endswith(REC_EXT) and low not in seen and os.path.isfile(os.path.join(folder, fname)):
                seen.add(low)
                found.append((REC_PREFIX + fname, os.path.splitext(fname)[0], fname))
    return found


def family_items():
    """Everything the macro dropdown lists (key, name, badge, tags): the .ymir macros first (tag
    'ymir'), then the .rec recordings (tag 'rec')."""
    items = []
    for key, name, _fname in list_custom_macros():
        tags = ("fisch",) if custom_macro_is_fisch(key) else ("ymir",)
        by = "built in" if is_builtin(key) else custom_macro_author(key)
        items.append((key, name, custom_badge(name), tags, by))
    for key, name, _fname in list_rec_macros():
        items.append((key, name, custom_badge(name), ("rec",)))
    return items
