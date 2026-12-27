"""ymir: ui.editor.block_data."""

from ymir.state import LOOT_MAIN


# ============================ macro editor: block helpers ============================
# Everything the Blocks tab needs that is not a window: how a block's fields are read from /
# written to a script line, the picture list, the drawn icons, the picture dropdown (thumbnails,
# autofill, "Add") and the if-condition builder.

BLOCK_KEY_CHOICES = ("space", "enter", "tab", "esc", "shiftleft", "ctrlleft", "altleft",
                     "up", "down", "left", "right", "a", "d", "e", "f", "q", "r", "w", "s",
                     "1", "2", "3", "4", "5", "f1", "f2", "f3", "f4", "f5")


BLOCK_ALIASES = {"tap": "press", "dtap": "doubletap", "sleep": "wait"}


# cmd -> [(field, caption, kind, width)]    kinds: key btn img num int wait text
BLOCK_FIELDS = {
    "runsname": [("msg", "new name", "text", 14)],
    "errorsname": [("msg", "new name", "text", 14)],
    "resettime": [],
    "step": [("msg", "step name", "text", 30)],
    "action": [("msg", "title", "text", 26), ("desc", "detail", "text", 30)],
    "loot": [("msg", "item", "text", 22), ("amount", "amount", "int", 6),
             ("img", "picture (optional)", "img", 24), ("kind", "type", "lootkind", 8)],
    "press": [("key", "key", "key", 11)],
    "doubletap": [("key", "key", "key", 11)],
    "hold": [("key", "key", "key", 11), ("secs", "for (s)", "num", 6)],
    "down": [("key", "key", "key", 11)],
    "up": [("key", "key", "key", 11)],
    "spam": [("key", "key", "key", 11), ("secs", "for (s)", "num", 6), ("gap", "gap (s)", "num", 6)],
    "wait": [("secs", "seconds", "wait", 9)],
    "click": [("x", "x", "int", 6), ("y", "y", "int", 6), ("btn", "button", "btn", 6)],
    "spamclick": [("secs", "for (s)", "num", 6), ("cps", "clicks / s (CPS)", "num", 7),
                  ("gap", "click delay (s)", "num", 7), ("x", "x", "int", 6), ("y", "y", "int", 6),
                  ("btn", "button", "btn", 6)],
    "move": [("x", "x", "int", 6), ("y", "y", "int", 6)],
    "moverel": [("dx", "\u0394x", "int", 6), ("dy", "\u0394y", "int", 6)],
    "imgclick": [("img", "picture", "img", 24), ("secs", "look for (s)", "num", 6),
                 ("btn", "button", "btn", 6)],
    "rec": [("file", "recording", "rec", 30)],
    "mousedown": [("btn", "button", "btn", 6)], "mouseup": [("btn", "button", "btn", 6)],
    "reel": [("x", "left %", "num", 6), ("y", "top %", "num", 6), ("w", "width %", "num", 6),
             ("h", "height %", "num", 6), ("opts", "options (fish= bar= tol= wait=)", "text", 30)],
    "log": [("msg", "message", "text", 38)],
    "status": [("msg", "message", "text", 38)],
    "initial": [],
    "repeat": [("times", "times  (blank = forever, until you press Stop)", "int", 8)],
    "if": [],                       # the condition builder
    "listen": [("every", "check every (s)", "num", 6), ("cooldown", "then rest (s)", "num", 6)],
    "discord": [("msg", "message   ({runs} {time})", "text", 38),
                ("ping", "", "toggle", 0)],
    "discordshot": [("msg", "message   ({runs} {time})", "text", 38),
                    ("ping", "", "toggle", 0)],
    "discordembed": [("title", "title", "text", 26), ("desc", "text", "text", 30),
                     ("color", "colour", "color", 9), ("ping", "", "toggle", 0),
                     ("json", "", "hidden", 0)],
    "together": [("mode", "the block is done when", "mode", 0)],
    "also": [("secs", "starts after (s)", "num", 7)],
    "waitgone": [("img", "picture", "img", 24)],
    "discordgraph": [("msg", "title", "text", 38)],
    "schedule": [("mode", "timing", "sched", 10), ("hours", "every (hours)", "num", 6)],
    "_comment": [("text", "note", "text", 44)],
    "_raw": [("text", "line", "text", 44)],
}


SCHEDULE_NOTES = {"interval": "on the hours of the clock", "clock": "every N hours of run time"}


# (block, field) -> values offered in a dropdown (anything else can still be typed)
BLOCK_PRESETS = {
    ("wait", "secs"): ("0.1", "0.5", "1", "1.5", "2", "3", "5", "0.5-1.2"),
    ("imgclick", "secs"): ("0", "2", "5", "10", "30"),
    ("listen", "every"): ("0.5", "1", "2", "5"),
    ("listen", "cooldown"): ("1", "5", "10", "30"),
    ("repeat", "times"): ("", "2", "5", "10", "100"),
    ("schedule", "hours"): ("0.5", "1", "2", "3", "6", "12", "24"),
    ("discordgraph", "msg"): ("Hourly report", "Stats report"),
}


# what a freshly added block starts with (so it is valid at once)
BLOCK_NEW = {
    "runsname": {"msg": "Win"}, "errorsname": {"msg": "Loss"},
    "waitgone": {}, "discordgraph": {"msg": "Hourly report"}, "schedule": {"mode": "interval", "hours": "1"},
    "mousedown": {"btn": "left"}, "mouseup": {"btn": "left"},
    "reel": {"x": "", "y": "", "w": "", "h": "", "opts": ""},
    "step": {"msg": "Step 1"}, "action": {"msg": "Working", "desc": ""},
    "loot": {"msg": "Item", "amount": "1", "kind": LOOT_MAIN},
    "press": {"key": "space"}, "doubletap": {"key": "space"},
    "hold": {"key": "space", "secs": "1"}, "down": {"key": "shiftleft"},
    "up": {"key": "shiftleft"}, "spam": {"key": "space", "secs": "3", "gap": "0.1"},
    "wait": {"secs": "1"}, "click": {"btn": "left"}, "move": {"x": "960", "y": "540"},
    "spamclick": {"secs": "5", "cps": "10", "gap": "0.1", "btn": "left"},
    "moverel": {"dx": "0", "dy": "50"}, "imgclick": {"secs": "5", "btn": "left"},
    "log": {"msg": "Hello"}, "status": {"msg": "Working..."}, "repeat": {"times": "3"}, "initial": {},
    "if": {"cond": "find "}, "listen": {"cond": "find ", "every": "1", "cooldown": "5"}, "_comment": {"text": "note"},
    "together": {"mode": "all"}, "also": {"secs": "0"},
    "discord": {"msg": "Hello from ymir"}, "discordshot": {"msg": "Screenshot"},
    "discordembed": {"title": "Run done", "desc": "{runs} runs so far", "color": "green"},
}


BLOCK_LABELS = {
    "waitgone": "Wait until gone", "discordgraph": "Discord graph", "schedule": "Schedule",
    "addrun": "Add run count", "adderror": "Add error count", "resettime": "Reset run time",
    "runsname": "Rename Runs", "errorsname": "Rename Errors",
    "mousedown": "Mouse down", "mouseup": "Mouse up", "reel": "Reel minigame",
    "step": "Step", "action": "Action text", "loot": "Add loot",
    "press": "Press key", "doubletap": "Double-tap key", "hold": "Hold key", "down": "Key down",
    "up": "Key up", "spam": "Spam key", "wait": "Wait", "click": "Click", "spamclick": "Spam click",
    "move": "Move mouse", "moverel": "Move relative", "imgclick": "Click picture",
    "rec": "REC block", "_recimport": "Import .rec",
    "log": "Log message", "status": "Status message", "stop": "Stop macro",
    "initial": "Initial", "repeat": "Repeat", "listen": "Listener", "if": "If", "else": "Else", "end": "End",
    "together": "At the same time", "also": "Lane",
    "discord": "Discord message", "discordshot": "Discord screenshot",
    "discordembed": "Discord embed",
    "_comment": "Comment", "_raw": "Unknown line",
}


BLOCK_HINTS = {
    "resettime": "Set the Last run timer back to 0. Total time keeps going.",
    "runsname": "Change the name shown for the Runs counter.",
    "errorsname": "Change the name shown for the Errors counter.",
    "mousedown": "Hold a mouse button until Mouse up.",
    "mouseup": "Release a held mouse button.",
    "reel": "Hold and release the mouse so the bar follows the fish. Area is in % of the screen.",
    "step": "Put blocks inside: they belong to this step on the status card.",
    "action": "Set the title and detail text of the status card.",
    "loot": "Count a drop. Main drops show as counters on the main window, extra drops are folded under Details.",
    "press": "Tap a key once.", "doubletap": "Tap a key twice quickly.",
    "hold": "Hold a key down for a set time.", "down": "Press a key and keep it held until 'Key up'.",
    "up": "Release a key held with 'Key down'.", "spam": "Tap a key over and over for a set time.",
    "wait": "Pause the macro (a range like 0.5-1.2 is a random pause).",
    "click": "Click a mouse button, at a spot or wherever the mouse is.",
    "spamclick": "Click over and over for a set time, at a spot or wherever the mouse is.",
    "move": "Move the mouse to a spot on the screen.",
    "moverel": "Move the mouse by pixels (turns the camera in many games).",
    "imgclick": "Find a picture on the screen and click it.",
    "rec": "Play a .rec recording exactly as it was recorded: every mouse move and key press with its timing.",
    "_recimport": "Pick a .rec file, then add it as one REC block or convert it into separate blocks you can edit.",
    "log": "Write a message in the activity log.", "status": "Show a message on the status card.",
    "waitgone": "Wait until a picture is no longer on the screen.",
    "discordgraph": "Send the stats graph to Discord.",
    "schedule": "interval: on the hours of the clock. clock: every N hours of run time.",
    "addrun": "Add one to Runs.", "adderror": "Add one to Errors.",
    "stop": "Stop the whole macro right here (like pressing the Start / stop hotkey).",
    "initial": "Run the blocks inside once, on the first loop only.",
    "repeat": "Run the blocks inside N times (blank = forever).",
    "if": "Run the blocks inside only when the picture(s) are on screen.",
    "listen": "Watch the screen in the background; run the blocks inside whenever the picture shows up.",
    "_comment": "A note for yourself - the macro ignores it.",
    "discord": "Send a message to your Discord webhook (or bot).",
    "discordshot": "Send a message with a screenshot of the screen.",
    "discordembed": "Send a coloured card with a title and text.",
    "together": "Run several lanes at once - e.g. keep clicking while keys are pressed.",
    "also": "Another lane. It starts N seconds after the block started (the overlap).",
}


BLOCK_KEY_NOTES = {}


BLOCK_DIR_NOTES = {}


BLOCK_OPENERS = ("initial", "step", "if", "repeat", "together", "listen", "schedule")


BLOCK_COLOR_NAMES = ("blue", "green", "red", "yellow", "orange", "purple", "pink", "teal", "gray")


BLOCK_SIMPLE_OFFABLE = (
    "press", "doubletap", "hold", "down", "up", "spam", "wait", "click", "spamclick", "move",
    "moverel", "action", "loot", "imgclick", "rec", "log", "status", "stop", "discord", "discordshot",
    "discordembed", "mousedown", "mouseup", "reel", "waitgone", "discordgraph", "addrun", "adderror",
    "resettime", "runsname", "errorsname")


def _fmt_num(v, digits):
    return f"{v:.{digits}g}"


def rate_from_gap(text):
    """Click delay in seconds -> clicks per second, as text ('' when the delay is not a number)."""
    try:
        v = float(str(text).strip())
    except ValueError:
        return ""
    return _fmt_num(1.0 / v, 4) if v > 0 else ""


def gap_from_rate(text):
    """Clicks per second -> click delay in seconds, as text ('' when the rate is not a number)."""
    try:
        v = float(str(text).strip())
    except ValueError:
        return ""
    return _fmt_num(1.0 / v, 6) if v > 0 else ""


def block_split_note(line):
    """'press a   # my note' -> ('press a', 'my note')   (same rule the macro uses for comments)"""
    from ymir.macros import syntax
    m = syntax.BLOCK_NOTE_RE.search(line)
    if not m:
        return line.strip(), ""
    return line[:m.start()].strip(), line[m.end():].strip()


def block_parse_args(cmd, rest):
    """The text after a command word -> {field: text}. Never loses a word: multi-word log /
    status text and whole if conditions stay in one field."""
    from ymir.discord import embeds
    words = rest.split()

    def w(i):
        return words[i] if i < len(words) else ""
    d = {}
    if cmd in ("press", "doubletap", "down", "up"):
        d["key"] = w(0)
    elif cmd == "hold":
        d.update(key=w(0), secs=w(1))
    elif cmd == "spam":
        d.update(key=w(0), secs=w(1), gap=w(2))
    elif cmd == "wait":
        d["secs"] = w(0)
    elif cmd == "click":
        btn = words.pop().lower() if words and words[-1].lower() in ("left", "right") else "left"
        d.update(x=w(0), y=w(1), btn=btn)
    elif cmd == "spamclick":
        btn = words.pop().lower() if words and words[-1].lower() in ("left", "right") else "left"
        d.update(secs=w(0), gap=w(1), cps=rate_from_gap(w(1)), x=w(2), y=w(3), btn=btn)
    elif cmd == "move":
        d.update(x=w(0), y=w(1))
    elif cmd == "moverel":
        d.update(dx=w(0), dy=w(1))
    elif cmd == "imgclick":
        btn = words.pop().lower() if words and words[-1].lower() in ("left", "right") else "left"
        d.update(img=w(0), secs=w(1), btn=btn)
    elif cmd == "waitgone":
        d["img"] = w(0)
    elif cmd == "discordgraph":
        d["msg"] = rest.strip()
    elif cmd == "schedule":
        d.update(mode=w(0), hours=w(1))
    elif cmd in ("mousedown", "mouseup"):
        d["btn"] = w(0).lower() or "left"
    elif cmd == "reel":
        nums = [a for a in words if "=" not in a]
        d.update(zip(("x", "y", "w", "h"), nums))
        d["opts"] = " ".join(a for a in words if "=" in a)
    elif cmd == "rec":
        d["file"] = rest.strip()
    elif cmd in ("step", "action", "loot"):
        p = [x.strip() for x in rest.split("|")] + ["", "", ""]
        d["msg"] = p[0] if cmd != "step" else rest.strip()
        if cmd == "action":
            d["desc"] = p[1]
        elif cmd == "loot":
            d.update(amount=p[1], img=p[2], kind=p[3].lower() or LOOT_MAIN)
    elif cmd in ("log", "status", "runsname", "errorsname"):
        d["msg"] = rest.strip()
    elif cmd == "repeat":
        d["times"] = w(0)
    elif cmd == "if":
        d["cond"] = rest.strip()
    elif cmd == "listen":
        cond, opts = embeds.split_listen_args(words)
        d.update(cond=" ".join(cond), every=opts.get("every", ""), cooldown=opts.get("cooldown", ""))
    elif cmd in ("discord", "discordshot", "discordembed"):
        msg = rest.strip()
        ping = bool(words) and words[0].lower() == "ping"
        if ping:
            parts = msg.split(None, 1)
            msg = parts[1] if len(parts) > 1 else ""
        d["ping"] = "1" if ping else ""
        if cmd == "discordembed" and msg.startswith('{"'):
            d["json"] = msg
        elif cmd == "discordembed":
            bits = [p.strip() for p in msg.split("|")]
            d.update(title=bits[0], desc=bits[1] if len(bits) > 1 else "",
                     color=bits[2] if len(bits) > 2 else "")
        else:
            d["msg"] = msg
    elif cmd == "together":
        d["mode"] = w(0).lower() if w(0).lower() in ("all", "main") else "all"
    elif cmd == "also":
        d["secs"] = w(0)
    return d


def block_build_line(cmd, v):
    """cmd + {field: text} -> the script line (the opposite of block_parse_args)."""
    from ymir.macros import files
    def g(k):
        return str(v.get(k, "") or "").strip()
    if cmd in files.MACRO_FUNCS:
        return f"{cmd}()"
    if cmd in ("else", "end"):
        return cmd
    parts = [cmd]
    if cmd in ("press", "doubletap", "down", "up"):
        parts += [g("key")]
    elif cmd == "hold":
        parts += [g("key"), g("secs")]
    elif cmd == "spam":
        parts += [g("key"), g("secs")] + ([g("gap")] if g("gap") else [])
    elif cmd == "wait":
        parts += [g("secs")]
    elif cmd == "click":
        if g("x") and g("y"):
            parts += [g("x"), g("y")]
        elif g("x") or g("y"):
            parts += [g("x") or "0", g("y") or "0"]
        if g("btn") == "right":
            parts += ["right"]
    elif cmd == "spamclick":
        gap = g("gap") or gap_from_rate(g("cps"))
        parts += [g("secs"), gap]
        if g("x") or g("y"):
            parts += [g("x") or "0", g("y") or "0"]
        if g("btn") == "right":
            parts += ["right"]
    elif cmd == "move":
        parts += [g("x"), g("y")]
    elif cmd == "moverel":
        parts += [g("dx"), g("dy")]
    elif cmd in ("mousedown", "mouseup"):
        parts += [g("btn") or "left"]
    elif cmd == "reel":
        parts += [v for v in (g("x"), g("y"), g("w"), g("h"), g("opts")) if v]
    elif cmd == "imgclick":
        parts += [g("img")]
        if g("secs"):
            parts += [g("secs")]
        if g("btn") == "right":
            parts += ["right"]
    elif cmd == "rec":
        parts += [g("file")]
    elif cmd == "step":
        parts += [g("msg")]
    elif cmd in ("action", "loot"):
        vals = [g(k).replace("|", "/") for k in
                (("msg", "desc") if cmd == "action" else ("msg", "amount", "img", "kind"))]
        if cmd == "loot" and vals[3] == LOOT_MAIN:
            vals[3] = ""                    # 'main' is the default: keep the script line short
        while len(vals) > 1 and not vals[-1]:
            vals.pop()
        parts += [" | ".join(vals)]
    elif cmd in ("log", "status", "runsname", "errorsname"):
        parts += [g("msg")]
    elif cmd == "repeat":
        parts += [g("times")]
    elif cmd == "waitgone":
        parts += [g("img")]
    elif cmd == "discordgraph":
        parts += [g("msg")]
    elif cmd == "schedule":
        parts += [g("mode"), g("hours")]
    elif cmd == "if":
        parts += [g("cond")]
    elif cmd == "listen":
        parts += [g("cond")]
        for k in ("every", "cooldown"):
            if g(k):
                parts += [k, g(k)]
    elif cmd in ("discord", "discordshot", "discordembed"):
        if g("ping"):
            parts += ["ping"]
        if cmd == "discordembed" and g("json"):
            parts += [g("json")]
        elif cmd == "discordembed":
            text = g("title").replace("|", "/")
            if g("desc") or g("color"):
                text += " | " + g("desc").replace("|", "/")
            if g("color"):
                text += " | " + g("color")
            parts += [text]
        else:
            parts += [g("msg").replace("|", "/")]
    elif cmd == "together":
        if g("mode") == "main":
            parts += ["main"]
    elif cmd == "also":
        parts += [g("secs")]
    return " ".join(p for p in parts if p != "")


def cond_text_to_terms(text):
    """'find a.png and not find b.png or find c' -> ([(neg, picture), ...], ['and', 'or']) or None
    when the condition is not that simple shape (then the editor shows it as plain text)."""
    words = text.split()
    terms, ops, i = [], [], 0
    while True:
        neg = False
        if i < len(words) and words[i].lower() == "not":
            neg = True
            i += 1
        if i >= len(words):
            if not terms and not neg:
                return [(False, "")], []          # an empty condition: one empty row
            return None
        if words[i].lower() != "find":
            return None
        i += 1
        img = ""
        if i < len(words) and words[i].lower() not in ("and", "or", "not", "find"):
            img = words[i]
            i += 1
        terms.append((neg, img))
        if i >= len(words):
            return terms, ops
        if words[i].lower() in ("and", "or"):
            ops.append(words[i].lower())
            i += 1
            continue
        return None


def cond_terms_to_text(terms, ops):
    out = []
    for i, (neg, img) in enumerate(terms):
        if i:
            out.append(ops[i - 1])
        out.append(("not " if neg else "") + "find" + (" " + img if img else ""))
    return " ".join(out)
