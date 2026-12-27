"""ymir: ui.theme."""
import time

from ymir.preferences import settings
from ymir.themes import CORNER_STYLES, DEFAULT_THEME, THEMES, _BASE_STYLE, _mix


# --- Themes (Settings > Themes). Every theme = 5 base colours (the rest is blended from


_font_names = None


def _font_or(family, fallback="Segoe UI"):
    """The font if this PC has it, otherwise the fallback (so a theme never looks broken)."""
    global _font_names
    if _font_names is None:
        try:
            from tkinter import font as tkfont
            _font_names = {f.lower() for f in tkfont.families()}
        except Exception:
            _font_names = set()
    return family if (not _font_names or family.lower() in _font_names) else fallback


_palette_cache = {}


def theme_in_season(name, today=None):
    """The Christmas theme is only offered from 1 December to 10 January; the others always."""
    t = today or time.localtime()
    return name != "Christmas" or t.tm_mon == 12 or (t.tm_mon == 1 and t.tm_mday <= 10)


def build_palette(name):
    """All colours + style values of one theme, as a dict (keys become App.<KEY>). Built once per
    theme, then reused (the theme cards ask for every theme each time the UI tab is built)."""
    custom = settings.get("accent", "")
    font, corners = settings.get("font", ""), settings.get("corners", "theme")
    cache_key = (name, custom, font, corners)
    hit = _palette_cache.get(cache_key)
    if hit is not None:
        return hit
    spec = THEMES.get(name) or THEMES[DEFAULT_THEME]
    bg, card, text, sub, accent = spec["colors"]
    accent = custom or accent
    m = _mix
    field = m(card, text, 0.05)
    acc_bg = m(card, accent, 0.22)
    soft = m(accent, "#ffffff", 0.3)
    P = {
        "BG": bg, "CARD": card, "TEXT": text, "SUB": sub, "ACCENT": accent,
        "BORDER": m(card, text, 0.07), "LOGBG": m(bg, card, 0.65),
        "FIELD": field, "FIELD_EDGE": m(card, text, 0.12), "FIELD_HOVER": m(card, text, 0.09),
        "FIELD_EDGE_HOVER": m(card, text, 0.18),
        "ACCENT_BG": acc_bg, "ACCENT_BG_HOVER": m(card, accent, 0.32),
        "ACCENT_LINE": m(accent, "#000000", 0.1), "ACCENT_BADGE": m(card, accent, 0.65),
        "ACCENT_TEXT": m(accent, "#ffffff", 0.45), "ACCENT_SOFT": soft,
        "STEP_DONE": m(card, accent, 0.75), "STEP_PENDING": m(card, text, 0.09),
        "SCROLL": m(card, text, 0.12), "SCROLL_HOVER": m(card, text, 0.2),
        "DIS_FILL": m(card, bg, 0.3), "DIS_EDGE": m(card, text, 0.08),
        "DIS_TEXT": m(card, text, 0.28), "DIS_BADGE": m(card, text, 0.1),
        "DIS_ICON": m(card, text, 0.22), "BADGE_HOVER": m(card, text, 0.25),
        "BADGE_FG": m(card, text, 0.63), "BADGE_FG_HOVER": m(card, text, 0.76),
        "LOG_TS": m(card, text, 0.35), "SWITCH_OFF": m(card, text, 0.12), "KNOB": "#ffffff",
        "PILLS": {"idle": ("Idle", field, m(card, text, 0.63)),
                  "waiting": ("Waiting", m(card, "#fbbf24", 0.16), "#fbbf24"),
                  "running": ("Running", m(card, "#34d399", 0.16), "#34d399"),
                  "retrying": ("Retrying", acc_bg, soft),
                  "paused": ("Paused", m(card, "#a78bfa", 0.16), "#a78bfa")},
    }
    for key, value in spec["over"].items():
        if custom and (key.startswith("ACCENT") or key == "STEP_DONE"):
            continue                        # these follow the chosen accent instead
        P[key] = value(P) if callable(value) else value
    P.update(_BASE_STYLE)
    P.update(spec["style"])
    P.update(CORNER_STYLES.get(corners, {}))
    P["FONT"] = _font_or(font or P["FONT"])
    P["MONO"] = _font_or(P["MONO"], "Courier New")
    _palette_cache[cache_key] = P
    return P
