"""Theme data (Settings > Themes)."""

# them) + optional hand-picked overrides + style (font, corner radius, card outline).
DEFAULT_THEME = "Mono"
_BASE_STYLE = dict(FONT="Segoe UI", MONO="Consolas",
                   R_TILE=10,      # corner radius of the buttons / tiles
                   R_PILL=None,    # corner radius of the status pill (None = fully round)
                   R_SEG=3,        # corner radius of the step bar
                   R_SWITCH=10,    # roundness of the on/off switches (10 = fully round)
                   CARD_BW=1)      # card outline: 1 = thin line, 0 = borderless
ACCENT_CHOICES = ("#3b82f6", "#8b5cf6", "#f472b6", "#ef4444", "#f97316", "#eab308",
                  "#22c55e", "#06b6d4")
FONT_CHOICES = ("Segoe UI", "Bahnschrift", "Calibri", "Verdana", "Trebuchet MS", "Arial",
                "Helvetica Neue", "Consolas")
CORNER_STYLES = {      # "theme" (not listed) keeps the theme's own shapes
    "square": dict(R_TILE=2, R_PILL=2, R_SEG=0, R_SWITCH=2),
    "soft": dict(R_TILE=8, R_PILL=8, R_SEG=2, R_SWITCH=7),
    "round": dict(R_TILE=14, R_PILL=None, R_SEG=3, R_SWITCH=10),
}
ANIM_SPEEDS = {"fast": 0.6, "normal": 1.0, "relaxed": 1.6}
THEMES = {
    "Nord": dict(colors=("#242933", "#2e3440", "#eceff4", "#9aa5b8", "#88c0d0"), over={},
                 style=dict(R_TILE=8)),
    "Forest": dict(colors=("#0c120e", "#131c16", "#e8f0e6", "#8a9d8c", "#84cc16"), over={},
                   style=dict(R_TILE=12)),
    "Synthwave": dict(colors=("#120b1f", "#1c1230", "#f5eaff", "#9d86bd", "#ff4fd8"), over={},
                      style=dict(FONT="Bahnschrift", R_TILE=6)),
    "Slate": dict(colors=("#15181d", "#1e232a", "#e8ebef", "#929cab", "#5eead4"), over={},
                  style=dict(R_TILE=8, CARD_BW=0)),
    "Default": dict(
        colors=("#0b0e14", "#11151e", "#e6e9f2", "#7a8398", "#3b82f6"),   # bg, card, text, sub, accent
        over={
            "BORDER": "#1a2030", "LOGBG": "#0f121a", "FIELD": "#1a1e29", "FIELD_EDGE": "#2a3042",
            "FIELD_HOVER": "#212637", "FIELD_EDGE_HOVER": "#3a4156", "ACCENT_BG": "#16254a",
            "ACCENT_BG_HOVER": "#1d3266", "ACCENT_LINE": "#3b6fe0", "ACCENT_BADGE": "#3b5cb0",
            "ACCENT_TEXT": "#9db8ff", "ACCENT_SOFT": "#7aa7ff", "STEP_DONE": "#2f55b8",
            "STEP_PENDING": "#232a3b", "SCROLL": "#262c3d", "SCROLL_HOVER": "#323a52",
            "DIS_FILL": "#13161e", "DIS_EDGE": "#1b202c", "DIS_TEXT": "#4b5264",
            "DIS_BADGE": "#232837", "DIS_ICON": "#3c4254", "BADGE_HOVER": "#4a5270",
            "BADGE_FG": "#9aa3b8", "BADGE_FG_HOVER": "#b4bcd0", "LOG_TS": "#586073",
            "SWITCH_OFF": "#272e40",
            "PILLS": {"idle": ("Idle", "#1d2230", "#9aa3b8"),
                      "waiting": ("Waiting", "#2e2410", "#fbbf24"),
                      "running": ("Running", "#0f2a22", "#34d399"),
                      "retrying": ("Retrying", "#14243f", "#60a5fa"),
                      "paused": ("Paused", "#251d3f", "#a78bfa")},
        },
        style={}),
    "Violet": dict(
        colors=("#0e0b17", "#161225", "#ece8f8", "#8a82a8", "#8b5cf6"),
        over={}, style=dict(R_TILE=12)),
    "Rose": dict(
        colors=("#140c10", "#1f1319", "#f7e9ee", "#a88994", "#f472b6"),
        over={}, style=dict(R_TILE=16, CARD_BW=0)),
    "Ember": dict(
        colors=("#12100d", "#1b1814", "#f1ebe2", "#9a8f80", "#f97316"),
        over={}, style=dict(FONT="Bahnschrift", R_TILE=6, R_SEG=1, R_SWITCH=6)),
    "Terminal": dict(
        colors=("#050806", "#0a110c", "#c7f9d4", "#5f8f6f", "#22c55e"),
        over={"BORDER": lambda P: _mix(P["CARD"], P["ACCENT"], 0.35),
              "FIELD_EDGE": lambda P: _mix(P["CARD"], P["ACCENT"], 0.3)},
        style=dict(FONT="Consolas", R_TILE=2, R_PILL=2, R_SEG=0, R_SWITCH=2)),
    "Ocean": dict(
        colors=("#020d1f", "#061a33", "#eafcff", "#7ea6c4", "#38d6ee"),   # deep reef
        over={"BORDER": lambda P: _mix(P["CARD"], "#38d6ee", 0.25),
              "FIELD_EDGE": lambda P: _mix(P["CARD"], "#38d6ee", 0.3),
              "FIELD_EDGE_HOVER": lambda P: _mix(P["CARD"], "#38d6ee", 0.7)},
        style=dict(R_TILE=16, CARD_BW=1)),
    "Crimson": dict(
        colors=("#110a0b", "#1a1012", "#f5e8e9", "#a38588", "#ef4444"),
        over={}, style=dict(R_TILE=8, R_SEG=2)),
    "Gold": dict(
        colors=("#0d0a07", "#18120a", "#f7eedc", "#ab9873", "#d4a73c"),   # black and antique gold
        over={"BORDER": lambda P: _mix(P["CARD"], P["ACCENT"], 0.24),         # soft gold outlines
              "FIELD": lambda P: _mix(P["CARD"], P["ACCENT"], 0.05),
              "FIELD_EDGE": lambda P: _mix(P["CARD"], P["ACCENT"], 0.34),
              "FIELD_HOVER": lambda P: _mix(P["CARD"], P["ACCENT"], 0.11),
              "FIELD_EDGE_HOVER": lambda P: _mix(P["CARD"], P["ACCENT"], 0.8),
              "SWITCH_OFF": lambda P: _mix(P["CARD"], P["ACCENT"], 0.18),
              "SCROLL": lambda P: _mix(P["CARD"], P["ACCENT"], 0.24),
              "SCROLL_HOVER": lambda P: _mix(P["CARD"], P["ACCENT"], 0.4),
              "ACCENT_TEXT": "#fbe5a8", "ACCENT_SOFT": "#e6c063"},
        style=dict(R_TILE=10, R_SEG=3, CARD_BW=1)),
    "Midnight": dict(
        colors=("#000003", "#05050c", "#d8dbee", "#6c7194", "#8c96f8"),   # almost black, cold indigo
        over={"BORDER": "#121328", "FIELD": "#090a15", "FIELD_EDGE": "#1a1c38",
              "FIELD_HOVER": "#0e1020", "FIELD_EDGE_HOVER": "#353a70"},
        style=dict(R_TILE=8, CARD_BW=1, R_SEG=2)),
    "Christmas": dict(
        colors=("#06170e", "#0c2718", "#f4fff2", "#9dc0a6", "#f0c25a"),   # deep fir green + candle gold
        over={"BORDER": lambda P: _mix(P["CARD"], "#46b072", 0.3),
              "FIELD_EDGE": lambda P: _mix(P["CARD"], "#46b072", 0.4),
              "FIELD_EDGE_HOVER": lambda P: _mix(P["CARD"], "#f0c25a", 0.7)},
        style=dict(R_TILE=10)),
    "Snow": dict(
        colors=("#141d26", "#1f2b37", "#f6fbfe", "#a6bac8", "#a9e7f6"),   # winter slate + glacier ice
        over={"BORDER": lambda P: _mix(P["CARD"], "#a9e7f6", 0.22),
              "FIELD_EDGE": lambda P: _mix(P["CARD"], "#a9e7f6", 0.32),
              "FIELD_EDGE_HOVER": lambda P: _mix(P["CARD"], "#a9e7f6", 0.75)},
        style=dict(R_TILE=14, CARD_BW=1)),
    "Mono": dict(
        colors=("#0a0a0a", "#141414", "#ededed", "#8a8a8a", "#d4d4d4"),
        over={}, style=dict(FONT="Bahnschrift", R_TILE=4, R_SEG=1, R_SWITCH=4)),
}


def _mix(a, b, t):
    """Blend colour a towards colour b by t (0..1). Colours are '#rrggbb'."""
    ca = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip(ca, cb))
