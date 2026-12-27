"""ymir: macros.syntax."""
import json
import os
import re

from ymir.asset_data import ASSET_LIST
from ymir.discord.embeds import DISCORD_COLORS, _discord_color, check_embed_spec
from ymir.fisch.reel import _parse_reel
from ymir.hotkeys import to_game_key
from ymir.macros.files import (
    MACRO_FUNCS, MACRO_IMG_EXTS, MACRO_MAX_SECONDS, REC_EXT, REC_PREFIX, SPAMCLICK_MIN_GAP,
    custom_path, list_custom_macros, picture_path, rec_path)
from ymir.macros.recordings import read_rec_file
from ymir.paths import override_dir
from ymir.state import LOOT_KINDS, LOOT_MAIN


# ----- the pseudo-script: parsing -----
class MacroSyntaxError(Exception):
    pass


def resolve_macro_key(word):
    """A key word of a script -> what pydirectinput presses (None = unknown key).
    Plain key names: a, space, shiftleft, ctrl, f5, enter ..."""
    n = word.strip().lower()
    key = to_game_key(n)
    if key is None and "_" in n:
        key = to_game_key(n.replace("_", " "))
    return key


def normalize_image_name(word):
    """What a script wrote after find / imgclick -> the file name in asset_override ('retry' and
    'retry.png' both give 'retry.png'). None when it can't be a picture there (folders, odd names)."""
    w = (word or "").strip()
    if (not w or w.startswith(".") or "/" in w or "\\" in w
            or not re.fullmatch(r"[\w\-.]+", w, re.UNICODE)):
        return None
    if not w.lower().endswith(MACRO_IMG_EXTS):
        w += ".png"
    return w


def safe_image_name(name):
    """A name typed in a dialog -> a file name a script can use (no spaces / folders)."""
    base = os.path.basename((name or "").replace("\\", "/"))
    stem, ext = os.path.splitext(base)
    stem = re.sub(r"[^\w\-]+", "_", stem, flags=re.UNICODE).strip("_")[:50]
    if not stem:
        return None
    ext = ext.lower()
    return stem + (ext if ext in MACRO_IMG_EXTS else ".png")


def image_exists(name):
    """Is there a picture of that name - the user's own (asset_override) or a built-in one?"""
    return picture_path(name) is not None


def _parse_condition(words):
    """The words after 'if' -> a condition tree:
    ('find', picture) | ('not', cond) | ('and', a, b) | ('or', a, b)   (and binds tighter than or)"""
    usage = "if find IMAGE.png   (also: not find ..., and, or)"
    pos = [0]

    def peek():
        return words[pos[0]].lower() if pos[0] < len(words) else None

    def take():
        pos[0] += 1
        return words[pos[0] - 1]

    def atom():
        w = peek()
        if w is None:
            raise MacroSyntaxError(f"the condition is not finished - use: {usage}")
        if w == "not":
            take()
            return ("not", atom())
        if w == "find":
            take()
            if peek() is None:
                raise MacroSyntaxError("'find' needs a picture, like: find button.png")
            raw = take()
            img = normalize_image_name(raw)
            if img is None:
                raise MacroSyntaxError(f"'{raw}' is not a picture file name (use a name like "
                                       "button.png - no spaces, no folders)")
            return ("find", img)
        raise MacroSyntaxError(f"unknown condition '{words[pos[0]]}' - use: {usage}")

    def conj():
        node = atom()
        while peek() == "and":
            take()
            node = ("and", node, atom())
        return node

    def disj():
        node = conj()
        while peek() == "or":
            take()
            node = ("or", node, conj())
        return node

    node = disj()
    if pos[0] < len(words):
        raise MacroSyntaxError(f"unexpected '{words[pos[0]]}' in the condition - use: {usage}")
    return node


def macro_node_images(nodes):
    """Every picture name a parsed script looks for (find / imgclick), sorted."""
    out = set()

    def conds(c):
        if c is None:
            return
        if c[0] == "find":
            out.add(c[1])
        elif c[0] == "not":
            conds(c[1])
        else:
            conds(c[1])
            conds(c[2])

    def walk(ns):
        for n in ns:
            if n[0] == "step":
                walk(n[2])
            if n[0] == "loot" and n[3]:
                out.add(n[3])
            if n[0] in ("imgclick", "waitgone"):
                out.add(n[1])
            elif n[0] == "if":
                conds(n[1])
                walk(n[2])
                walk(n[3])
            elif n[0] in ("repeat", "initial", "schedule"):
                walk(n[2])
            elif n[0] == "listen":
                conds(n[1])
                walk(n[2])
            elif n[0] == "together":
                for lane in n[2]:
                    walk(lane[1])
    walk(nodes)
    return sorted(out, key=str.lower)


def macro_image_usage():
    """{picture name: [names of the macros that use it]} over every .ymir in Custom-Macros. Anyone
    who gets a macro sees its pictures listed in Fix image detection > Macros (their own copy of
    each picture goes in asset_override, with the same name)."""
    used = {}
    for key, name, _fname in list_custom_macros():
        try:
            with open(custom_path(key), "r", encoding="utf-8-sig") as fh:
                text = fh.read()
        except (OSError, UnicodeDecodeError):
            continue
        for raw in text.splitlines():
            words = _strip_macro_comment(raw).split()
            if not words:
                continue
            found = []
            if words[0].lower() == "imgclick" and len(words) > 1:
                found.append(words[1])
            found += [words[i + 1] for i, w in enumerate(words[:-1]) if w.lower() == "find"]
            for w in found:
                img = normalize_image_name(w)
                if img and name not in used.setdefault(img, []):
                    used[img].append(name)
    return used


def macro_picture_list():
    """[(file name, [macros that use it])] for the Macros tab of Fix image detection: every picture
    a macro looks for, plus every picture the user dropped into asset_override that isn't one of
    the macro's own (those are on the UI / Loot tabs)."""
    builtin = {f for _label, f in ASSET_LIST}
    used = macro_image_usage()
    names = set(used)
    try:
        for f in os.listdir(override_dir()):
            if f.lower().endswith(MACRO_IMG_EXTS) and os.path.isfile(os.path.join(override_dir(), f)):
                names.add(f)
    except OSError:
        pass
    names -= builtin
    return [(n, used.get(n, [])) for n in sorted(names, key=str.lower)]


def _macro_num(word, what, lo=0.0, hi=MACRO_MAX_SECONDS):
    try:
        v = float(word)
    except ValueError:
        raise MacroSyntaxError(f"'{word}' is not a number ({what})")
    if not (lo <= v <= hi):
        raise MacroSyntaxError(f"{what} must be between {lo:g} and {hi:g}")
    return v


def _macro_int(word, what, lo=-20000, hi=20000):
    try:
        v = int(word)
    except ValueError:
        raise MacroSyntaxError(f"'{word}' is not a whole number ({what})")
    if not (lo <= v <= hi):
        raise MacroSyntaxError(f"{what} must be between {lo} and {hi}")
    return v


def _macro_key(word):
    key = resolve_macro_key(word)
    if not key:
        raise MacroSyntaxError(f"unknown key '{word}'")
    return key


def _macro_args(cmd, args, lo, hi, usage):
    if not (lo <= len(args) <= hi):
        raise MacroSyntaxError(f"'{cmd}' needs: {usage}")


# a comment starts at " #" or " //" - but " #ff0000" is a colour
BLOCK_NOTE_RE = re.compile(r"\s+(?:#(?![0-9a-fA-F]{6}(?:\s|$))|//)")


def _strip_macro_comment(s):
    s = s.strip()
    if s.startswith("#") or s.startswith("//"):
        return ""
    return BLOCK_NOTE_RE.split(s, maxsplit=1)[0].strip()


def _parse_macro_command(cmd, args, line):
    """One line -> a node tuple (op, ...)."""
    if cmd in ("press", "tap"):
        _macro_args(cmd, args, 1, 1, "press KEY")
        return ("press", _macro_key(args[0]))
    if cmd in ("doubletap", "dtap"):
        _macro_args(cmd, args, 1, 1, "doubletap KEY")
        return ("doubletap", _macro_key(args[0]))
    if cmd == "down":
        _macro_args(cmd, args, 1, 1, "down KEY")
        return ("down", _macro_key(args[0]))
    if cmd == "up":
        _macro_args(cmd, args, 1, 1, "up KEY")
        return ("up", _macro_key(args[0]))
    if cmd == "hold":
        _macro_args(cmd, args, 2, 2, "hold KEY SECONDS")
        return ("hold", _macro_key(args[0]), _macro_num(args[1], "seconds"))
    if cmd in ("wait", "sleep"):
        _macro_args(cmd, args, 1, 1, "wait SECONDS   (or a random one: wait 0.5-1.2)")
        word = args[0]
        if "-" in word[1:]:
            a, b = word.split("-", 1)
            lo, hi = _macro_num(a, "seconds"), _macro_num(b, "seconds")
            if hi < lo:
                raise MacroSyntaxError("in 'wait A-B' the second number must not be smaller")
            return ("wait", lo, hi)
        v = _macro_num(word, "seconds")
        return ("wait", v, v)
    if cmd == "spam":
        _macro_args(cmd, args, 2, 3, "spam KEY SECONDS [GAP]")
        gap = _macro_num(args[2], "gap", 0.02, 60) if len(args) == 3 else 0.1
        return ("spam", _macro_key(args[0]), _macro_num(args[1], "seconds"), gap, args[0].lower())
    if cmd == "spamclick":
        usage = ("spamclick SECONDS GAP [X Y] [right]   (GAP = seconds between two clicks, "
                 "clicks per second = 1 / GAP)")
        rest = list(args)
        button = "left"
        if rest and rest[-1].lower() in ("left", "right"):
            button = rest.pop().lower()
        if len(rest) not in (2, 4):
            raise MacroSyntaxError(f"'spamclick' needs: {usage}")
        secs = _macro_num(rest[0], "seconds")
        gap = _macro_num(rest[1], "click delay", SPAMCLICK_MIN_GAP, 60)
        x = y = None
        if len(rest) == 4:
            x, y = _macro_int(rest[2], "X", 0), _macro_int(rest[3], "Y", 0)
        return ("spamclick", secs, gap, x, y, button)
    if cmd == "click":
        button = "left"
        rest = list(args)
        if rest and rest[-1].lower() in ("left", "right"):
            button = rest.pop().lower()
        if len(rest) not in (0, 2):
            raise MacroSyntaxError("'click' needs: click   or   click X Y   (+ left / right)")
        if rest:
            return ("click", _macro_int(rest[0], "X", 0), _macro_int(rest[1], "Y", 0), button)
        return ("click", None, None, button)
    if cmd in ("mousedown", "mouseup"):
        _macro_args(cmd, args, 0, 1, f"{cmd} [left|right]")
        button = args[0].lower() if args else "left"
        if button not in ("left", "right"):
            raise MacroSyntaxError(f"'{cmd}' takes left or right")
        return (cmd, button)
    if cmd == "reel":
        return _parse_reel(args)
    if cmd == "move":
        _macro_args(cmd, args, 2, 2, "move X Y")
        return ("move", _macro_int(args[0], "X", 0), _macro_int(args[1], "Y", 0))
    if cmd == "moverel":
        _macro_args(cmd, args, 2, 2, "moverel DX DY")
        return ("moverel", _macro_int(args[0], "DX"), _macro_int(args[1], "DY"))
    if cmd == "imgclick":
        usage = "imgclick IMAGE.png [SECONDS] [right]   (SECONDS = keep looking for it that long)"
        rest = list(args)
        button = "left"
        if rest and rest[-1].lower() in ("left", "right"):
            button = rest.pop().lower()
        if not 1 <= len(rest) <= 2:
            raise MacroSyntaxError(f"'imgclick' needs: {usage}")
        img = normalize_image_name(rest[0])
        if img is None:
            raise MacroSyntaxError(f"'{rest[0]}' is not a picture file name (use a name like "
                                   "button.png - no spaces, no folders)")
        secs = _macro_num(rest[1], "seconds") if len(rest) == 2 else 0.0
        return ("imgclick", img, secs, button)
    if cmd == "rec":
        name = line.split(None, 1)[1].strip() if args else ""
        if not name:
            raise MacroSyntaxError("'rec' needs the name of a recording:  rec NAME   "
                                   "(a .rec file from Documents/ymir/Recordings)")
        fname = name if name.lower().endswith(REC_EXT) else name + REC_EXT
        path = rec_path(REC_PREFIX + fname)
        if not os.path.isfile(path):
            raise MacroSyntaxError(f"there is no recording named '{name}' - put the .rec file in "
                                   "Documents/ymir/Recordings")
        try:
            events = read_rec_file(path)
        except RuntimeError as e:
            raise MacroSyntaxError(str(e))
        return ("recplay", events, os.path.splitext(fname)[0])
    if cmd in MACRO_FUNCS:
        _macro_args(cmd, args, 0, 0, f"{cmd}()")
        return (cmd,)
    if cmd in ("retry", "trackloot", "openchest", "addwin", "addlose", "addmission", "addraid",
               "strafe", "strafefor", "dashfor", "lookdown"):
        raise MacroSyntaxError(f"'{cmd}' was a game-specific command of ymir v1 and no longer exists - "
                               "use press / spam / hold / wait / moverel / imgclick instead")
    if cmd == "waitgone":
        _macro_args(cmd, args, 1, 1, "waitgone IMAGE.png")
        img = normalize_image_name(args[0])
        if img is None:
            raise MacroSyntaxError(f"'{args[0]}' is not a picture file name")
        return (cmd, img)
    if cmd == "discordgraph":
        return (cmd, line.split(None, 1)[1].strip() if args else "Stats report")
    if cmd == "find":
        raise MacroSyntaxError("'find' only works inside a condition, like:  if find button.png")
    if cmd in ("action", "loot"):
        parts = [p.strip() for p in (line.split(None, 1)[1] if args else "").split("|")]
        if not parts[0]:
            raise MacroSyntaxError("use:  action TITLE | DETAIL    or    "
                                   "loot NAME | AMOUNT | PICTURE | " + "/".join(LOOT_KINDS))
        parts += ["", "", ""]
        if cmd == "action":
            return (cmd, parts[0], parts[1])
        amount = _macro_int(parts[1] or "1", "amount", 1, 1000000)
        kind = parts[3].lower() or LOOT_MAIN
        if kind not in LOOT_KINDS:
            raise MacroSyntaxError(f"the loot type is '{' or '.join(LOOT_KINDS)}', not '{parts[3]}'")
        return (cmd, parts[0], amount, normalize_image_name(parts[2]) if parts[2] else "", kind)
    if cmd in ("log", "status", "runsname", "errorsname"):
        text = line.split(None, 1)[1] if len(args) else ""
        return (cmd, text)
    if cmd in ("discord", "discordshot", "discordembed"):
        rest = line.split(None, 1)[1] if len(args) else ""
        ping = False
        first = rest.split(None, 1)
        if first and first[0].lower() == "ping":        # 'ping' as the first word = mention me
            ping = True
            rest = first[1] if len(first) > 1 else ""
        rest = rest.strip()
        if cmd == "discordembed" and rest.startswith('{"'):
            try:
                spec = json.loads(rest)
            except ValueError:
                raise MacroSyntaxError("the embed design is damaged - open it in the Embed builder")
            return ("discordembed", "", "", 0, ping, check_embed_spec(spec))
        if cmd == "discordembed":
            parts = [p.strip() for p in rest.split("|")]
            if not parts[0]:
                raise MacroSyntaxError("'discordembed' needs a title:  discordembed [ping] TITLE | TEXT | COLOR")
            if len(parts) > 3:
                raise MacroSyntaxError("'discordembed' has TITLE | TEXT | COLOR - one '|' too many")
            color = _discord_color(parts[2]) if len(parts) == 3 and parts[2] else DISCORD_COLORS["blue"]
            return ("discordembed", parts[0], parts[1] if len(parts) > 1 else "", color, ping, None)
        if not rest:
            raise MacroSyntaxError(f"'{cmd}' needs a message:  {cmd} [ping] TEXT")
        return (cmd, rest, ping)
    raise MacroSyntaxError(f"unknown command '{cmd}'")
