"""ymir: fisch.catches."""
import cv2
import difflib
import json
import numpy as np
import os
import re
import sys
import threading
import time

from ymir.discord.reports import _kg, fisch_event
from ymir.discord.webhook import post_webhook, webhook_url
from ymir.events import log
from ymir.fisch.bar_finder import _reel_state
from ymir.fisch.catch_text import (
    CATCH_SIZES, CATCH_TRAITS, _dark_text, _more_contrast, _word_colour, fix_mutation,
    parse_catch, sell_value, value_table)
from ymir.fisch.wiki import (
    _catch, _ocr_words, fish_table, rarity_by_colour, rarity_by_gradient, rarity_by_name)
from ymir.paths import app_dir, asset_path, fisch_path
from ymir.vision import _thread_sct


# ----- relics: counted from the saved catches, so Reset stats clears them too -----
RELIC_KINDS = ("Enchanted", "Sovereign", "Exalted", "Cosmic", "Empyrean", "Crusted")


def relic_icon(name, size):
    """The relic's logo (images\\fisch\\<kind>_relic.png) as BGRA within size x size, or None."""
    kind = name.split()[0].lower()
    file = f"{'enchanted' if kind == 'enchant' else kind}_relic.png"
    places = [asset_path(os.path.join("fisch", file))]
    places += [os.path.join(base, "images", "fisch", file)
               for base in (app_dir(), getattr(sys, "_MEIPASS", app_dir()))]
    for path in places:
        if os.path.isfile(path):
            img = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_UNCHANGED)
            if img is not None and img.ndim == 3 and img.shape[2] == 4:
                g = size / max(img.shape[:2])
                return cv2.resize(img, None, fx=g, fy=g, interpolation=cv2.INTER_AREA)
    return None


def load_relics():
    """{relic name: how many are in the saved catches}."""
    with _catches_lock:
        try:
            with open(catches_path(), "r", encoding="utf-8-sig") as fh:
                catches = json.load(fh)
        except (OSError, ValueError):       # none yet, or damaged (save_catch keeps a copy)
            return {}
    counts = {}
    for e in catches if isinstance(catches, list) else []:
        if isinstance(e, dict) and e.get("rarity") == "Relic" and str(e.get("fish", "")).endswith("Relic"):
            counts[e["fish"]] = counts.get(e["fish"], 0) + 1
    return counts


def relic_name(fish):
    """'shiny exaited Relic' -> 'Exalted Relic'; None when it isn't a relic."""
    words = fish.strip(" .!").split()
    if not words or not difflib.get_close_matches(words[-1].lower(), ["relic"], 1, 0.8):
        return None
    words = [w for w in words[:-1] if w.lower() not in CATCH_TRAITS + CATCH_SIZES]
    if not words:
        return "Relic"
    kind = words[-1].capitalize()           # anything before the kind is a mutation
    known = set(RELIC_KINDS) | {n.split()[0] for n in load_relics() if " " in n}
    if kind not in known:
        kind = (difflib.get_close_matches(kind, list(known), 1, 0.85) or [kind])[0]
    return f"{kind} Relic"


# ----- every catch with its details, in a file of its own (Reset stats clears it) -----
_catches_lock = threading.Lock()


def catches_path():
    return fisch_path("fisch_catches.json")


def save_catch(entry):
    with _catches_lock:
        try:
            try:
                with open(catches_path(), "r", encoding="utf-8-sig") as fh:
                    catches = json.load(fh)
                if not isinstance(catches, list):
                    raise ValueError("not a list")
            except FileNotFoundError:
                catches = []
            except ValueError:          # damaged: keep a copy instead of writing over it
                os.replace(catches_path(), catches_path() + ".bad")
                log("catch: fisch_catches.json was damaged, kept as fisch_catches.json.bad")
                catches = []
            catches.append(entry)
            with open(catches_path() + ".tmp", "w", encoding="utf-8") as fh:
                json.dump(catches, fh, indent=1, ensure_ascii=False)
            os.replace(catches_path() + ".tmp", catches_path())
        except OSError as e:
            log(f"catch: could not save it: {e}")


def clear_catches():
    with _catches_lock:
        try:
            os.remove(catches_path())
        except FileNotFoundError:
            pass
        except OSError as e:
            log(f"catch: could not clear the saved catches: {e}")


def _text_only(img):
    """The bright letters as black on white, which hides most scenery from the text reader."""
    return cv2.cvtColor(np.where(img.max(axis=2) > 150, 0, 255).astype(np.uint8), cv2.COLOR_GRAY2BGR)


def parse_partial_catch(img, words, table):
    """For a partly covered message: a fish from the list (small reading mistakes allowed) plus
    either "caught" or a weight. Returns the same dict as parse_catch, or None."""
    words = sorted(words, key=lambda w: (round((w[1] + w[3] / 2) / max(8, w[3])), w[0]))
    plain = [w[4].lower().strip(" .!,") for w in words]
    weight = re.search(r"(\d[\d.,]*)\s*kg", " ".join(plain))
    caught = any(difflib.SequenceMatcher(None, w, "caught").ratio() >= 0.6 for w in plain)
    if not (weight or caught):
        return None
    known = {k.lower(): k for k in table}
    best = None                             # (letters, score, first word, last word + 1, name)
    for i in range(len(plain)):
        for j in range(i + 1, min(len(plain), i + 4) + 1):
            close = difflib.get_close_matches(" ".join(plain[i:j]), list(known), 1, 0.8)
            if close:
                score = difflib.SequenceMatcher(None, " ".join(plain[i:j]), close[0]).ratio()
                found = (len(close[0]), score, i, j, known[close[0]])
                best = max(best, found) if best else found
    if not best:
        return None
    _len, _score, i, j, fish = best
    before = []
    article = next((k for k in range(i - 1, max(-1, i - 5), -1) if plain[k] in ("a", "an")), None)
    if article is not None:
        before = [w[4] for w in words[article + 1:i]]
    colour, rgb = _word_colour(img, words[j - 1])
    name = words[i:j]
    x1, y1 = min(b[0] for b in name), min(b[1] for b in name)
    x2, y2 = max(b[0] + b[2] for b in name), max(b[1] + b[3] for b in name)
    return {"fish": fish, "kg": weight.group(1) if weight else "?", "colour": colour, "rgb": rgb,
            "gradient": rarity_by_gradient(img[max(0, y1 - 2):y2 + 2, max(0, x1 - 2):x2 + 2]),
            "traits": ", ".join(w for w in before if w.lower() in CATCH_TRAITS),
            "size": " ".join(w for w in before if w.lower() in CATCH_SIZES),
            "mutation": " ".join(w for w in before if w.lower() not in CATCH_TRAITS + CATCH_SIZES)}


def plausible_name(fish, table):
    """False for a reading that can't be a fish. A name in the list always passes; a new one
    must be words: at least 3 letters, and no digits or stray symbols."""
    if rarity_by_name(fish, table):
        return True
    return (sum(ch.isalpha() for ch in fish) >= 3
            and all(ch.isalpha() or ch in " '\u2019-." for ch in fish))


def read_catch(box):
    """Background thread: wait for the message, then log it and send it to Discord."""
    try:
        missed = []                         # pictures where the whole sentence was not readable
        for attempt in range(5):
            if attempt < 4:
                time.sleep(0.5)
                img = np.array(_thread_sct().grab(box))[:, :, :3].copy()
                words = _ocr_words(img)
                if parse_catch(img, words):
                    time.sleep(0.25)        # it may still be fading in: read it once more
                    later = np.array(_thread_sct().grab(box))[:, :, :3].copy()
                    again = _ocr_words(later)
                    if parse_catch(later, again):
                        img, words = later, again
                else:
                    tries = [words]
                    for prepare in (_text_only, _dark_text, _more_contrast):
                        tries.append(_ocr_words(prepare(img)))
                        if parse_catch(img, tries[-1]):
                            break
                        # the harder ones only when there is a message on screen at all
                        if not any("caught" in w[4].lower() for t in tries for w in t):
                            break
                    if not parse_catch(img, tries[-1]):
                        missed += [(img, t) for t in tries]
                        continue
                    words = tries[-1]
                table = fish_table()
                got = parse_catch(img, words, table)
            else:                           # last resort: piece a covered message together
                table = fish_table()
                got = None
                for img, words in missed:
                    part = parse_partial_catch(img, words, table)
                    if part and (not got or got["kg"] == "?"):     # prefer one with a weight
                        got = part
                if got:
                    log("catch: message partly hidden, matched by fish name")
                else:
                    break
            fish, kg, colour, rgb = (got[k] for k in ("fish", "kg", "colour", "rgb"))
            if not plausible_name(fish, table):
                log(f"catch: \"{fish}\" doesn't look like a fish name, reading again")
                continue
            key = f"{fish}|{kg}"
            if key == _catch["seen"][0] and time.time() - _catch["seen"][1] < 12:
                continue                    # the previous catch is still up: keep looking
            _catch["seen"] = (key, time.time())
            rarity = (rarity_by_name(fish, table) or got["gradient"]
                      or (colour != "gradient" and rarity_by_colour(rgb)) or "Unknown")
            if rarity == "Mythic":
                rarity = "Mythical"
            if rarity == "Divine":
                rarity = "Divine Secret"
            relic = relic_name(f"{got['mutation']} {fish}")
            if relic:
                fish, rarity = relic, "Relic"
                got["mutation"] = " ".join(w for w in got["mutation"].split()
                                           if w.lower() not in relic.lower().split())
            if got["mutation"]:
                got["mutation"] = fix_mutation(got["mutation"], value_table("mutations"))
            _reel_state.update(catch=(fish, _reel_state.get("session_value", 0)), catch_at=time.time())
            value, value_note = (None, "") if relic else sell_value(
                fish, _kg({"kg": kg}), got["mutation"], got["traits"],
                value_table("prices"), value_table("mutations"))
            worth = "value unknown" if value is None else f"~C$ {value:,}"
            if value is not None:
                _reel_state["session_value"] = _reel_state.get("session_value", 0) + value
                log(f"value: {fish} {worth} {value_note} (session ~C$ {_reel_state['session_value']:,})")
            elif not relic:
                log(f"value: {fish}: {value_note}")
            _reel_state.update(catch=(f"{fish}  {worth}", _reel_state.get("session_value", 0)),
                               catch_at=time.time())
            fisch_event("catch", fish=fish, kg=kg, rarity=rarity, mutation=got["mutation"], value=value)
            save_catch({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "fish": fish,
                        "kg": _kg({"kg": kg}), "rarity": rarity, "mutation": got["mutation"],
                        "size": got["size"], "traits": got["traits"], "value": value,
                        "colour": "#%02x%02x%02x" % tuple(rgb), "level": _catch.get("level", "")})
            _reel_state.update(result=f"Caught {fish} ({rarity}) {worth}", result_until=time.time() + 6.0)
            extra = [(label, got[key]) for label, key in
                     (("Mutation", "mutation"), ("Size", "size"), ("Special", "traits")) if got[key]]
            log("".join(f"catch: {label.lower()} {text}; " for label, text in extra) +
                f"catch: {fish}, {kg} kg, {rarity} ({colour} #{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x})")
            if webhook_url():
                embed = {"title": f"Caught: {fish}", "color": rgb[0] << 16 | rgb[1] << 8 | rgb[2],
                         "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                         "description": f"**Rarity:** {rarity}\n**Weight:** {kg} kg"}
                for label, text in extra:
                    embed["description"] += f"\n**{label}:** {text}"
                if value is not None:
                    embed["description"] += f"\n**Estimated value:** {worth} {value_note}"
                if _catch.get("level"):
                    embed["description"] += f"\n**Current level:** {_catch['level']}"
                ok, msg = post_webhook("", cv2.imencode(".png", img)[1].tobytes(), ping=False, embed=embed)
                if not ok:
                    log(f"Discord: {msg}")
            return
        fisch_event("miss")
        log("catch: no \"You just caught\" message - the fish got away, or it couldn't be read")
    except Exception as e:  # noqa: BLE001  (reading the catch must never stop the macro)
        log(f"catch: {e}")
