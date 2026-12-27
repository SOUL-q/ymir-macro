"""ymir: discord.embeds."""
import json
import re
import time

from ymir.macros.runtime import discord_fill


DISCORD_COLORS = {"blue": 0x3B82F6, "green": 0x22C55E, "red": 0xEF4444, "yellow": 0xFBBF24,
                  "orange": 0xFB923C, "purple": 0xA855F7, "pink": 0xF472B6, "teal": 0x2DD4BF,
                  "gray": 0x94A3B8}


def _discord_color(word):
    from ymir.macros import syntax
    w = word.strip().lower()
    if w in DISCORD_COLORS:
        return DISCORD_COLORS[w]
    if re.fullmatch(r"#[0-9a-f]{6}", w):
        return int(w[1:], 16)
    raise syntax.MacroSyntaxError(f"'{word}' is not a colour - use {', '.join(DISCORD_COLORS)} or #rrggbb")


# ----- rich embeds (the Embed builder): discordembed [ping] {json} -----
EMBED_TEXT_LIMITS = {"content": 1900, "title": 256, "description": 4096, "author": 256, "footer": 2048}


EMBED_URL_KEYS = ("url", "author_icon", "footer_icon", "thumbnail", "image")


EMBED_MAX_FIELDS, EMBED_MAX_TOTAL = 25, 6000


def embed_total(spec):
    """Characters that count towards Discord's 6000 limit."""
    n = sum(len(str(spec.get(k, ""))) for k in ("title", "description", "author", "footer"))
    return n + sum(len(f[0]) + len(f[1]) for f in spec.get("fields", []))


def check_embed_spec(spec):
    """Validate / normalise an embed spec. Raises MacroSyntaxError."""
    from ymir.macros import syntax
    if not isinstance(spec, dict):
        raise syntax.MacroSyntaxError("the embed design is not valid")
    out = {}
    for key in list(EMBED_TEXT_LIMITS) + list(EMBED_URL_KEYS):
        val = str(spec.get(key) or "").strip()
        if not val:
            continue
        if key in EMBED_URL_KEYS and not re.match(r"https?://\S+$", val):
            raise syntax.MacroSyntaxError(f"embed {key.replace('_', ' ')} must be a http(s) link")
        if len(val) > EMBED_TEXT_LIMITS.get(key, 2000):
            raise syntax.MacroSyntaxError(f"embed {key} is too long (max {EMBED_TEXT_LIMITS.get(key, 2000)})")
        out[key] = val
    if spec.get("color"):
        _discord_color(str(spec["color"]))
        out["color"] = str(spec["color"]).strip().lower()
    for key in ("timestamp", "screenshot"):
        if spec.get(key):
            out[key] = True
    fields = spec.get("fields") or []
    if not isinstance(fields, list) or len(fields) > EMBED_MAX_FIELDS:
        raise syntax.MacroSyntaxError(f"an embed has at most {EMBED_MAX_FIELDS} fields")
    clean = []
    for i, f in enumerate(fields, 1):
        if not isinstance(f, list) or len(f) != 3:
            raise syntax.MacroSyntaxError(f"embed field {i} is not valid")
        name, value = str(f[0]).strip(), str(f[1]).strip()
        if not name or not value:
            raise syntax.MacroSyntaxError(f"embed field {i} needs both a name and a value")
        if len(name) > 256 or len(value) > 1024:
            raise syntax.MacroSyntaxError(f"embed field {i} is too long (name 256, value 1024)")
        clean.append([name, value, bool(f[2])])
    if clean:
        out["fields"] = clean
    if not any(out.get(k) for k in ("title", "description", "fields", "image", "thumbnail",
                                    "author", "footer", "screenshot")):
        raise syntax.MacroSyntaxError("the embed is empty - give it a title, text, a field or a picture")
    if embed_total(out) > EMBED_MAX_TOTAL:
        raise syntax.MacroSyntaxError(f"the embed has more than {EMBED_MAX_TOTAL} characters")
    return out


def encode_embed_spec(spec):
    """Spec -> one line of JSON that the script's comment / '|' rules can never cut apart."""
    text = json.dumps(spec, ensure_ascii=False, separators=(",", ":"))
    for ch in ("#", "/", "|", "\u2028", "\u2029", "\x85"):
        text = text.replace(ch, "\\u%04x" % ord(ch))
    return text


def build_embed_payload(spec):
    """Checked spec -> (message text, Discord embed dict, attach a screenshot?)."""
    def fill(key, limit):
        return discord_fill(spec.get(key, ""))[:limit]
    embed = {"color": _discord_color(spec.get("color") or "blue")}
    for key, limit in (("title", 256), ("description", 4096)):
        if spec.get(key):
            embed[key] = fill(key, limit)
    if spec.get("url"):
        embed["url"] = spec["url"]
    for key, name_key, limit in (("author", "name", 256), ("footer", "text", 2048)):
        if spec.get(key):
            embed[key] = {name_key: fill(key, limit)}
            if spec.get(key + "_icon"):
                embed[key]["icon_url"] = spec[key + "_icon"]
    for key in ("thumbnail", "image"):
        if spec.get(key):
            embed[key] = {"url": spec[key]}
    if spec.get("fields"):
        embed["fields"] = [{"name": discord_fill(n)[:256], "value": discord_fill(v)[:1024], "inline": i}
                           for n, v, i in spec["fields"]]
    if spec.get("timestamp"):
        embed["timestamp"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    return fill("content", 1900), embed, bool(spec.get("screenshot"))


def split_listen_args(args):
    """['find', 'a.png', 'every', '2'] -> (['find', 'a.png'], {'every': '2'})"""
    words, opts = list(args), {}
    while len(words) >= 2 and words[-2].lower() in ("every", "cooldown"):
        value = words.pop()
        opts[words.pop().lower()] = value
    return words, opts
