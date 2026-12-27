"""ymir: fisch.catch_text."""
import cv2
import difflib
import json
import math
import numpy as np
import os
import re
import time
import urllib.request

from ymir.events import log
from ymir.paths import fisch_path


CATCH_TRAITS = ("shiny", "sparkling")


CATCH_SIZES = ("big", "tiny", "giant")


def _word_colour(img, box):
    """(colour name, rgb) of one word; "gradient" when the letters change colour along it."""
    from ymir.fisch import wiki
    x, y, w, h = box[:4]
    crop = img[max(0, y - 2):y + h + 2, max(0, x - 2):x + w + 2]
    colour, rgb = wiki._text_colour(crop)
    parts = [wiki._text_colour(c) for c in np.array_split(crop, 3, axis=1) if c.size]
    if any(n != "unknown" and np.abs(np.subtract(c, rgb)).max() > 70 for n, c in parts):
        colour = "gradient"
    return colour, rgb


def _name_start(img, boxes, table):
    """Index of the first word of the fish's name. The message is built as
    [Shiny/Sparkling] [Big/Tiny/Giant] [mutation] name, with the name in one colour."""
    names = [b[4].lower() for b in boxes]
    known = {k.lower() for k in table}
    for i in range(len(names)):             # a name on the wiki list wins (longest first)
        name = " ".join(names[i:]).strip(" .!,")
        if name in known:
            return i
        close = difflib.get_close_matches(name, list(known), 1, 0.85)
        if close and len(close[0].split()) == len(names) - i:    # don't swallow "Big" etc.
            return i
    start = len(boxes) - 1
    colour, rgb = _word_colour(img, boxes[start])
    while (colour != "unknown" and start > 0 and names[start - 1] not in CATCH_TRAITS + CATCH_SIZES
           and np.abs(np.subtract(_word_colour(img, boxes[start - 1])[1], rgb)).max() <= 40):
        start -= 1
    return start


# ----- sell value estimate: C$/kg x weight x mutation x 1.85 per Shiny / Sparkling -----
MUTATION_WIKI_URL = "https://fischipedia.org/wiki/Mutations"


# used when the wiki can't be downloaded or doesn't list one yet (collected December 2026)
BUILTIN_MUTATIONS = {
    # Black Fairy, Halibut Harpoon, Lullaby
    "Purgatorial": 11.2, "Otherworldly": 8, "Guiltbound": 6,
    "Hadal": 11, "Thalassic": 9, "Bathyal": 7,
    "Prismatic": 6.5, "Rainbow": 6, "Mythical": 5.5, "Serene": 8.5,
    # the other rods in the Rod type list
    "Harmonized": 4.2, "Distraught": 8.5, "Requies": 9.8, "Darkheart": 11.8,
    # other valuable ones
    "Aether": 15, "Fury": 11.7, "Hades' Curse": 11.1, "Rhythmic": 11, "Tryhard": 10,
    "Plagued": 10, "Ascended": 9.9, "Gravitas": 9.81, "Fabulous": 9.6, "Permafrost": 9.5,
    "Withered": 9.5, "Royal": 9.4, "Darkness": 9.4, "Verdant": 9.2, "Despotism": 8.9,
    "Blessed": 8.5, "Sovereign": 8.5, "Mastered": 8, "Chaotic": 8,
    # common ones
    "Abyssal": 5.5, "Greedy": 5, "Fossilized": 3.3, "Blighted": 3, "Scorched": 3,
    "Midas": 2.5, "Lunar": 2.5, "Electric": 2.1, "Silver": 1.8, "Glossy": 1.6,
    "Darkened": 1.5, "Frozen": 1.5, "Hexed": 1.5, "Mosaic": 1.5, "Negative": 1.3,
    "Translucent": 1.3, "Albino": 1.2, "Amber": 1.2,
}


def _wiki_rows(page):
    """The text of every cell, row by row."""
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S | re.I):
        cells = re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.S | re.I)
        yield [" ".join(re.sub(r"<[^>]+>", " ", c).replace("&#39;", "'").replace("&amp;", "&")
                        .replace("&#160;", " ").replace("&nbsp;", " ").split()) for c in cells]


def _wiki_prices(page):
    """{fish: C$ per kg}. The last three columns are C$/kg, average kg and average C$; a row is
    only used when they agree with each other, so a changed table gives no price, not a wrong one."""
    out = {}
    for cells in _wiki_rows(page):
        if len(cells) < 4:
            continue
        try:
            # a cell may carry a hidden sort number first: the last number is the one shown
            per_kg, kg, value = (float(re.findall(r"\d[\d,]*(?:\.\d+)?", c)[-1].replace(",", ""))
                                 for c in cells[-3:])
        except (ValueError, IndexError):
            continue
        name = " ".join(re.sub(r"rarity-[\w-]+;?", " ", cells[0]).split())
        if name and per_kg > 0 and abs(per_kg * kg - value) <= max(2.0, value * 0.1):
            out[name] = per_kg
    return out


def _wiki_mutations(page):
    """{mutation: multiplier}."""
    out = {}
    for cells in _wiki_rows(page):
        for i, cell in enumerate(cells):
            found = re.search(r"(\d+(?:\.\d+)?)\s*\u00d7", cell)
            if found:
                name = next((c for c in cells[:i] if len(c) > 1), "")
                if name and len(name) < 40:
                    out[name] = float(found.group(1))
                break
    return out


_tables = {}            # name -> (read at, table): no file reading / parsing for every catch


def cached_table(name, load):
    at, table = _tables.get(name, (0.0, None))
    if table is None or time.time() - at > 120:
        table = load()
        if table:
            _tables[name] = (time.time(), table)
    return table


def value_table(kind):
    return cached_table(kind, lambda: _load_value_table(kind))


def _load_value_table(kind):
    """'prices' or 'mutations' from the wiki, kept for a week. Your own numbers in
    fisch_prices_custom.json / fisch_mutations_custom.json win."""
    from ymir.fisch import wiki
    url, parse, least = {"prices": (wiki.FISH_WIKI_URL, _wiki_prices, 100),
                         "mutations": (MUTATION_WIKI_URL, _wiki_mutations, 30)}[kind]

    def read(path):
        try:
            with open(path, "r", encoding="utf-8-sig") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    path = fisch_path(f"fisch_{kind}.json")
    table = read(path)
    saved = fisch_path("wiki_fish.html" if kind == "prices" else "wiki_mutations.html")
    if os.path.isfile(saved) and (not table or os.path.getmtime(saved) > os.path.getmtime(path)):
        try:                        # a page saved from the browser (the wiki may refuse programs)
            with open(saved, "r", encoding="utf-8", errors="replace") as fh:
                fresh = parse(fh.read())
            if len(fresh) >= least:
                table = fresh
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump(table, fh, indent=1)
                log(f"value: {kind} read from the saved page ({len(table)})")
            else:
                log(f"value: the saved {kind} page only gave {len(fresh)} entries")
        except OSError as e:
            log(f"value: {e}")
    old = not table or time.time() - os.path.getmtime(path) > 7 * 86400
    if old and time.time() - wiki._catch.get("tried_" + kind, 0) > 600:
        wiki._catch["tried_" + kind] = time.time()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 ymir-macro"})
            with urllib.request.urlopen(req, timeout=20) as page:
                fresh = parse(page.read().decode("utf-8", "replace"))
            if len(fresh) < least:
                raise ValueError(f"only {len(fresh)} entries found on the page")
            table = fresh
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(table, fh, indent=1)
            log(f"value: {kind} updated ({len(table)})")
        except (OSError, ValueError) as e:
            log(f"value: couldn't download the {kind}: {e} - you can save the wiki page into {fisch_path()}")
    built_in = BUILTIN_MUTATIONS if kind == "mutations" else {}
    known = {name.lower() for name in table}        # the wiki's number wins, however it is spelled
    built_in = {k: v for k, v in built_in.items() if k.lower() not in known}
    return {**built_in, **table, **read(fisch_path(f"fisch_{kind}_custom.json"))}


def sell_value(fish, kg, mutation, traits, prices, mutations):
    """(estimated C$ or None, note about anything left out)."""
    def look(name, table):
        known = {k.lower(): v for k, v in table.items()}
        close = difflib.get_close_matches(name.lower().strip(" .!"), list(known), 1, 0.88)
        return known[close[0]] if close else None

    per_kg = look(fish, prices)
    if per_kg is None or kg <= 0:
        return None, "no price known for this fish"
    note, times = "", 1.0
    if mutation:
        times = look(mutation, mutations)
        if times is None:
            times, note = 1.0, f"without the unknown mutation {mutation}"
    extra = 1.85 ** sum(word in traits.lower() for word in ("shiny", "sparkling"))
    base = math.ceil(round(per_kg * kg, 6))
    return math.ceil(round(base * times * extra, 6)), note


def fix_mutation(read, table):
    """The known mutation a badly read one stands for ("aultbound" -> "Guiltbound"). Left as
    read when nothing is close, or when two names are about equally close."""
    word = read.lower().strip(" .!,")
    known = {k.lower(): k for k in table}
    if word in known:
        return known[word]
    if len(word) < 5:                   # too short to guess from
        return read
    near = sorted(((difflib.SequenceMatcher(None, word, k).ratio(), k) for k in known), reverse=True)
    if near and near[0][0] >= 0.8 and (len(near) == 1 or near[0][0] - near[1][0] >= 0.05):
        return known[near[0][1]]
    ends = [k for k in known if k.endswith(word) and len(k) - len(word) <= 3]     # start cut off
    return known[ends[0]] if len(ends) == 1 else read


def _dark_text(img):
    """For a bright background: the grey letters and dark outlines as black on white."""
    grey = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    return cv2.cvtColor(np.where(grey < 200, 0, 255).astype(np.uint8), cv2.COLOR_GRAY2BGR)


def _more_contrast(img):
    """Stretches faint differences, such as grey writing on white."""
    grey = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    return cv2.cvtColor(cv2.createCLAHE(3.0, (8, 8)).apply(grey), cv2.COLOR_GRAY2BGR)


def parse_catch(img, words, table=None):
    """What the message says, as a dict, or None."""
    from ymir.fisch import wiki
    lines = []          # words whose middles are close together are one line, at any text size
    for w in sorted(words, key=lambda w: w[1] + w[3] / 2):
        mid = w[1] + w[3] / 2
        if lines and mid - lines[-1][0] <= max(6, w[3] * 0.6):
            lines[-1][1].append(w)
            lines[-1][0] = mid
        else:
            lines.append([mid, [w]])
    words = [w for _mid, line in lines for w in sorted(line, key=lambda w: w[0])]
    text = " ".join(w[4] for w in words)
    found = wiki.CATCH_RE.search(text)
    if not found:
        return None
    first = text[:found.start(1)].count(" ")
    boxes = words[first:first + len(found.group(1).split())]
    start = _name_start(img, boxes, table or {})
    fish = " ".join(b[4] for b in boxes[start:]).strip(" .!,")
    spelled = {k.lower(): k for k in (table or {})}
    close = difflib.get_close_matches(fish.lower(), list(spelled), 1, 0.85)
    if close and len(close[0].split()) == len(fish.split()):
        fish = spelled[close[0]]
    else:
        fish = fix_mutation(fish, table or {})     # the same careful guess as for mutations
    before = [b[4] for b in boxes[:start]]
    traits = [w for w in before if w.lower() in CATCH_TRAITS]
    sizes = [w for w in before if w.lower() in CATCH_SIZES]
    mutation = [w for w in before if w.lower() not in CATCH_TRAITS + CATCH_SIZES]
    colour, rgb = _word_colour(img, boxes[-1])
    name = boxes[start:]                    # a gradient runs across the whole name
    x1, y1 = min(b[0] for b in name), min(b[1] for b in name)
    x2, y2 = max(b[0] + b[2] for b in name), max(b[1] + b[3] for b in name)
    gradient = wiki.rarity_by_gradient(img[max(0, y1 - 2):y2 + 2, max(0, x1 - 2):x2 + 2])
    return {"fish": fish, "kg": found.group(2), "colour": colour, "rgb": rgb, "gradient": gradient,
            "traits": ", ".join(traits), "size": " ".join(sizes), "mutation": " ".join(mutation)}
