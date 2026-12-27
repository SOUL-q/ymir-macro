"""ymir: ui.effects."""
import math
import random
import tkinter as tk
import weakref

from ymir.preferences import settings
from ymir.themes import _mix
from ymir.ui.widgets import GoldStrip


# --- Theme effects: gradients, brushed texture and little animated scenes ---------------------
FOIL = ("#fff4c9", "#f1d27a", "#cf9f38", "#a87a1f", "#d9b04c", "#f6dc8c", "#9a6d18")


FX = {  # theme: bright = hovered/active button, dark = resting button, edge, ink = text on bright
    "Gold": dict(bright=FOIL, dark=("#3b2d14", "#231a0c", "#181208", "#2b200e"),
                 edge="#b08a34", ink="#211602", kind="spark"),
    "Midnight": dict(bright=("#363b88", "#1f2257", "#101236"), dark=("#0b0c1a", "#06060e", "#020207"),
                     edge="#383d78", ink="#ffffff", kind="skyline"),
    "Synthwave": dict(bright=("#ff6ad5", "#c13bd0", "#5b2a9e"), dark=("#24103f", "#1a0d30", "#3a1248"),
                      edge="#ff4fd8", ink="#ffffff", kind="grid"),
    "Ocean": dict(bright=("#8af3ff", "#22c7e8", "#0e6fb0"), dark=("#0a2c50", "#071f3c", "#04132a"),
                  edge="#2fb8e0", ink="#021528", kind="sea"),
    "Ember": dict(bright=("#ffb347", "#ea6a12", "#8f2d05"), dark=("#241a12", "#1d130c", "#3a1a08"),
                  edge="#c25a14", ink="#ffffff", kind="embers"),
    "Terminal": dict(bright=("#14532d", "#0c3a1f", "#072414"), dark=("#0b140e", "#070d09", "#040805"),
                     edge="#22c55e", ink="#eafff0", kind="rain"),
    "Nord": dict(bright=("#b7e0ea", "#88c0d0", "#5e81ac"), dark=("#3b4252", "#323845", "#2b303b"),
                 edge="#81a1c1", ink="#1b212c", kind="snow"),
    "Forest": dict(bright=("#bef264", "#84cc16", "#4d7c0f"), dark=("#1b2a1d", "#132016", "#0c150e"),
                   edge="#65a30d", ink="#0f1d03", kind="fireflies"),
    "Slate": dict(bright=("#99f6e4", "#5eead4", "#2a9d8f"), dark=("#2b323c", "#222831", "#1a1f26"),
                  edge="#4fb8aa", ink="#08211d", kind="sheen"),
    "Default": dict(bright=("#4f8ff7", "#2f6be0", "#1e469c"), dark=("#1c2233", "#161b28", "#10141e"),
                    edge="#3b6fe0", ink="#ffffff", kind="network"),
    "Violet": dict(bright=("#a78bfa", "#7c4ddb", "#4c2a96"), dark=("#251d40", "#1b1530", "#120e21"),
                   edge="#8b5cf6", ink="#ffffff", kind="orbs"),
    "Rose": dict(bright=("#fbcfe8", "#f472b6", "#be3f80"), dark=("#331d27", "#27161e", "#1b0f15"),
                 edge="#e566a5", ink="#2b0718", kind="petals"),
    "Crimson": dict(bright=("#f25555", "#c82b2b", "#7f1414"), dark=("#2d1619", "#221013", "#170b0d"),
                    edge="#d43c3c", ink="#ffffff", kind="pulse"),
    "Mono": dict(bright=("#fafafa", "#d4d4d4", "#a3a3a3"), dark=("#232323", "#1a1a1a", "#121212"),
                 edge="#6b6b6b", ink="#0a0a0a", kind="scan"),
    "Christmas": dict(bright=("#ffe3a1", "#f0c25a", "#b98a1f"), dark=("#185534", "#103f26", "#0a2b1a"),
                      edge="#46b072", ink="#0b2414", kind="xmas"),
    "Snow": dict(bright=("#ffffff", "#d6f2fa", "#97d0e2"), dark=("#354a5c", "#293b4b", "#1f2d3b"),
                 edge="#9fd8ea", ink="#0e2430", kind="frost"),
}


_sparkle_canvases = weakref.WeakSet()


def fx():
    """The live theme's effects, or None (plain theme, or a custom accent is picked)."""
    return None if settings.get("accent") else FX.get(settings.get("theme"))


def foil(c, x1, y1, x2, y2, r, stops=FOIL, tags=()):
    """A rounded rectangle filled with a top-to-bottom gradient and a fine brushed grain."""
    r = max(0.0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    y = y1
    while y < y2:
        t = (y - y1) / max(1.0, y2 - y1) * (len(stops) - 1)
        i = min(int(t), len(stops) - 2)
        colour = _mix(stops[i], stops[i + 1], t - i)
        grain = (int(y * 7) % 5 - 2) * 0.025
        colour = _mix(colour, "#ffffff" if grain > 0 else "#000000", abs(grain))
        edge = min(y - y1 + 0.5, y2 - y, r)
        cut = r - math.sqrt(max(0.0, r * r - (r - edge) ** 2))
        c.create_line(x1 + cut, y, x2 - cut, y, fill=colour, width=1.5, tags=tags)
        y += 1


def star(c, x, y, size, colour="#fffbe8"):
    thin = size * 0.18
    c.create_polygon(x, y - size, x + thin, y - thin, x + size, y, x + thin, y + thin,
                     x, y + size, x - thin, y + thin, x - size, y, x - thin, y - thin,
                     fill=colour, outline="", tags="spark")


def scene(c, kind, w, h, frame):
    """One animation frame of a theme's scene on a canvas of w x h (all tagged "spark")."""
    seed = id(c) // 16
    rnd = random.Random(seed)

    def dot(x, y, r, colour, outline=""):
        c.create_oval(x - r, y - r, x + r, y + r, fill=colour, outline=outline, tags="spark")

    def line(*pts, colour, width=1, **kw):
        c.create_line(*pts, fill=colour, width=width, tags="spark", **kw)

    def poly(pts, colour, **kw):
        c.create_polygon(*pts, fill=colour, outline="", tags="spark", **kw)

    many = max(4, int(w / 24))                      # particles for a canvas this wide

    if kind == "spark":
        for _ in range(many):                       # drifting gold dust
            x, speed = rnd.uniform(3, w - 3), rnd.uniform(0.1, 0.35)
            y = (rnd.uniform(0, h) - frame * speed) % h
            dot(x + 2 * math.sin(frame / 15 + x), y, 0.7, "#c9a045")
        for k in range(3):                          # each star grows, fades, then moves
            age = (frame + k * 7 + seed) % 22
            if age < 10:
                spot = random.Random(seed + k * 977 + (frame + k * 7) // 22)
                star(c, spot.uniform(8, max(9, w - 8)), spot.uniform(5, max(6, h - 5)),
                     1 + 4 * math.sin(math.pi * age / 10))
    elif kind == "skyline":                         # a sleeping city under a thin moon
        r = max(3.0, min(9.0, h * 0.13))
        mx, my = w * 0.84, max(r + 2, h * 0.3)
        dot(mx, my, r, "#c9ccf0")
        dot(mx + r * 0.55, my - r * 0.3, r * 0.9, "#06060f")    # the bite that makes it a crescent
        for _ in range(many):                       # faint, slow stars
            x, y, p = rnd.uniform(2, w - 2), rnd.uniform(2, h * 0.55), rnd.uniform(0, 6)
            dot(x, y, 0.6, _mix("#151730", "#aeb4e8", 0.5 + 0.5 * math.sin(frame / 22 + p)))
        x, n = 0.0, 0
        while x < w:                                # dark buildings, a few windows still lit
            wide, tall = rnd.uniform(12, 26), rnd.uniform(0.14, 0.38) * min(h, 90)
            c.create_rectangle(x, h - tall, x + wide, h, fill=("#0d0e22", "#121330")[n % 2],
                               outline="", tags="spark")
            for col in range(int((wide - 4) / 6)):
                for row in range(int((tall - 4) / 7)):
                    pick = random.Random(seed + n * 101 + col * 11 + row + (frame + n * 17) // 90)
                    if pick.random() < 0.16:
                        wx, wy = x + 3 + col * 6, h - tall + 3 + row * 7
                        c.create_rectangle(wx, wy, wx + 2, wy + 3, fill="#d9b765", outline="",
                                           tags="spark")
            x, n = x + wide + 1, n + 1
    elif kind == "grid":                            # neon sunset over a rushing horizon
        horizon = h * 0.6
        r = min(h * 0.28, w * 0.15)
        sx = w * 0.48
        for i in range(int(r)):                     # striped sun, gaps widening downwards
            yy = horizon - r + i
            if i > r * 0.5 and (i + frame // 3) % 4 == 0:
                continue
            half = math.sqrt(max(0.0, r * r - (r - i) ** 2))
            line(sx - half, yy, sx + half, yy, colour=_mix("#ffd166", "#ff2e97", i / r))
        line(0, horizon, w, horizon, colour="#ff4fd8")
        for k in range(3):
            t = ((frame * 0.035 + k / 3) % 1) ** 2
            y = horizon + t * (h - horizon)
            line(0, y, w, y, colour=_mix("#4a1c70", "#38e8ff", t))
        for k in range(-4, 5):
            line(w / 2 + k * w / 14, horizon, w / 2 + k * w / 5, h, colour="#7a2f9e")
    elif kind == "sea":                             # deep reef: jellyfish, kelp, a school of fish
        for k in range(3):                          # soft beams from the surface
            x = w * (0.15 + 0.32 * k) + 8 * math.sin(frame / 26 + k * 2)
            poly((x, 0, x + 9, 0, x - h * 0.25 + 16, h, x - h * 0.25 - 6, h), "#0d3a5c", stipple="gray25")
        floor = min(9.0, h * 0.13)
        sand = [0, h]
        for i in range(int(w / 14) + 2):            # rippled sea bed
            x = min(w, i * 14)
            sand += [x, h - floor * (0.7 + 0.3 * math.sin(x / 23))]
        poly(sand + [w, h], "#2b4a5c")
        for _ in range(max(3, int(w / 45))):        # branching coral
            x, tall = rnd.uniform(6, w - 6), rnd.uniform(0.14, 0.24) * min(h, 90)
            colour = rnd.choice(("#e0708a", "#e8955a", "#a873c9"))
            for side in (-0.7, 0.0, 0.7):
                line(x, h - 2, x + side * tall * 0.4, h - tall * 0.6,
                     x + side * tall * 0.7, h - tall * (1.0 - abs(side) * 0.3),
                     colour=colour, width=2, capstyle="round")
        for _ in range(max(2, int(w / 90))):        # starfish and pebbles
            x = rnd.uniform(6, w - 6)
            star(c, x, h - floor * 0.45, min(3.5, floor * 0.45), "#ffb36b")
            dot(x + 14, h - 3, 1.8, "#547487")
        for _ in range(max(6, int(w / 22))):        # rising bubbles
            x, speed, r = rnd.uniform(3, w - 3), rnd.uniform(0.35, 0.9), rnd.uniform(0.8, 2.4)
            y = h - (frame * speed + rnd.uniform(0, h)) % h
            dot(x + 2 * math.sin(frame / 9 + x), y, r, "", "#6fd3ec")
        for i in range(max(3, int(w / 24))):        # kelp swaying on the floor
            x, tall = rnd.uniform(3, w - 3), rnd.uniform(0.18, 0.4) * min(h, 90)
            pts = []
            for k in range(5):
                pts += [x + math.sin(frame / 14 + i + k * 0.9) * k * 1.1, h - 2 - tall * k / 4]
            line(*pts, colour=("#127a6b", "#0f5e63")[i % 2], width=2, smooth=True)
        for k in range(max(1, int(w / 150))):       # jellyfish pulsing slowly upwards
            p = rnd.uniform(0, 6)
            x = w * (k + 0.72) / max(1, int(w / 150)) + 7 * math.sin(frame / 31 + p)
            r = max(3.0, min(9.0, h * 0.11)) * (1 + 0.12 * math.sin(frame / 6 + p))
            y = h - (frame * 0.3 + rnd.uniform(0, h)) % (h + 30) + 12
            for t in (-0.6, 0.0, 0.6):              # tentacles
                line(x + t * r, y, x + t * r + 2 * math.sin(frame / 6 + t * 4), y + r * 0.9,
                     x + t * r - 2 * math.sin(frame / 7 + t * 4), y + r * 1.8, colour="#b9679b", smooth=True)
            poly((x - r, y, x - r * 0.9, y - r * 0.7, x, y - r, x + r * 0.9, y - r * 0.7, x + r, y),
                 "#f291c4", smooth=True)
            dot(x - r * 0.3, y - r * 0.55, 1.0, "#ffe3f2")
        if h >= 30:                                 # a school of small fish crossing
            lead = (frame * 1.1 + seed * 37 % 997) % (w + 140) - 40
            for i, (dx, dy) in enumerate(((0, 0), (-13, -6), (-15, 7), (-27, 1), (-38, -5))):
                x, y = lead + dx, h * 0.34 + dy + 2 * math.sin(frame / 8 + i)
                flick = 1.2 * math.sin(frame * 0.9 + i)
                poly((x - 3, y, x - 7, y - 2.5 + flick, x - 7, y + 2.5 + flick), "#ffb27a")
                c.create_oval(x - 4, y - 2, x + 4, y + 2, fill="#ffc998", outline="", tags="spark")
        if h >= 30:                                 # a blue school swimming the other way
            lead = w + 40 - (frame * 0.7 + seed * 53 % 991) % (w + 140)
            for i, (dx, dy) in enumerate(((0, 0), (10, -5), (12, 5), (21, -1), (30, 6), (33, -6))):
                x, y = lead + dx, h * 0.62 + dy * min(1.0, h / 60) + 1.5 * math.sin(frame / 7 + i)
                flick = math.sin(frame * 0.8 + i)
                poly((x + 2, y, x + 5, y - 2 + flick, x + 5, y + 2 + flick), "#4fb8e8")
                c.create_oval(x - 3, y - 1.5, x + 3, y + 1.5, fill="#86d8ff", outline="", tags="spark")
        for _ in range(max(3, int(w / 50))):        # glowing plankton
            x, y, p = rnd.uniform(3, w - 3), rnd.uniform(3, h - 3), rnd.uniform(0, 6)
            glow = 0.5 + 0.5 * math.sin(frame / 8 + p)
            dot(x + 3 * math.sin(frame / 20 + p), y, 0.5 + glow, _mix("#1c5a72", "#9ffcff", glow))
    elif kind == "embers":
        flames = []
        for i in range(int(w / 9) + 2):             # a low flickering fire along the bottom
            x = min(w, i * 9)
            flames += [x, h - 3 - abs(math.sin(x * 0.31 + frame * 0.4)) * min(7, h * 0.14) * (i % 2)]
        poly(flames + [w, h, 0, h], "#a53a08")
        for _ in range(max(7, int(w / 24))):
            x, speed = rnd.uniform(4, w - 4), rnd.uniform(0.4, 1.3)
            rise = ((frame * speed + rnd.uniform(0, h)) % h) / h
            x += 3 * math.sin(frame / 7 + x)
            dot(x, h - rise * h, 2.2 * (1 - rise) + 0.4, _mix("#ffd27a", "#a3290a", rise))
    elif kind == "rain":
        for _ in range(max(5, int(w / 22))):
            x, speed = rnd.uniform(4, w - 4), rnd.uniform(0.5, 1.6)
            y = (frame * speed * 1.6 + rnd.uniform(0, h + 30)) % (h + 30) - 8
            for k, colour in enumerate(("#d9ffe4", "#22c55e", "#15803d", "#0f4a25")):
                line(x, y - k * 5, x, y - k * 5 - 3, colour=colour, width=1.5)
    elif kind == "xmas":                            # pine garland, hanging baubles, presents
        for _ in range(many):                       # gentle snow behind everything
            x, depth = rnd.uniform(0, w), rnd.uniform(0.2, 1.0)
            y = (frame * (0.2 + depth * 0.5) + rnd.uniform(0, h)) % h
            dot(x + 3 * math.sin(frame / 18 + x), y, 0.4 + depth, _mix("#4d7a5e", "#f4fff2", depth))
        tall = max(3.0, min(8.0, h * 0.1))
        def sag(x):
            return 2 + tall * math.sin(math.pi * (x % 60) / 60)
        for x in range(0, int(w) + 1, 4):           # needles along the swags
            y = sag(x)
            for dx, dy, colour in ((-4, 3, "#1f6b43"), (4, 3, "#2c8a56"), (0, 5, "#17533a")):
                line(x, y, x + dx, y + dy, colour=colour, width=1.5)
        for i in range(int(w / 30) + 1):            # warm bulbs that breathe
            x = 15 + i * 30
            glow = 0.5 + 0.5 * math.sin(frame / 7 + i * 1.7)
            dot(x, sag(x) + 4, 2 + glow * 0.6, _mix("#8a5a1c", "#ffe08a", glow))
        for x in range(0, int(w) + 1, 60):          # a red bow where two swags meet
            poly((x, 3, x - 6, 0, x - 6, 7), "#d93a40")
            poly((x, 3, x + 6, 0, x + 6, 7), "#d93a40")
            dot(x, 3, 1.8, "#ff6b6f")
        if h >= 30:
            for k in range(int(w / 120) + 1):       # baubles swinging on their threads
                x = 45 + k * 120
                swing = 3 * math.sin(frame / 13 + k * 2)
                drop, r = sag(x) + min(16, h * 0.22), min(5.0, h * 0.08)
                line(x, sag(x), x + swing, drop, colour="#b98a3c")
                dot(x + swing, drop + r, r, ("#d93a40", "#e8b445")[k % 2])
                dot(x + swing - r * 0.35, drop + r * 0.65, r * 0.25, "#fff4e4")
            size = min(14.0, h * 0.18)
            for x, mult, box, ribbon in ((w - 30, 1.0, "#c22f37", "#f0b84c"), (w - 46, 0.7, "#24704a", "#fff4e4")):
                side, floor = size * mult, h - 4
                c.create_rectangle(x, floor - side, x + side, floor, fill=box, outline="", tags="spark")
                line(x + side / 2, floor - side, x + side / 2, floor, colour=ribbon, width=2)
                line(x, floor - side * 0.6, x + side, floor - side * 0.6, colour=ribbon, width=2)
                for d in (-1, 1):
                    dot(x + side / 2 + d * side * 0.16, floor - side - 1.5, side * 0.13, "", ribbon)
    elif kind == "frost":                           # big snowflakes, soft drifts, a snowman
        def flake(x, y, r, turn, colour):
            for arm in range(6):
                a = turn + arm * math.pi / 3
                ux, uy = math.cos(a), math.sin(a)
                line(x, y, x + ux * r, y + uy * r, colour=colour)
                bx, by = x + ux * r * 0.58, y + uy * r * 0.58
                for side in (-0.8, 0.8):
                    line(bx, by, bx + math.cos(a + side) * r * 0.35,
                         by + math.sin(a + side) * r * 0.35, colour=colour)

        for _ in range(many):                       # fine snow in the distance
            x, y, speed = rnd.uniform(0, w), rnd.uniform(0, h), rnd.uniform(0.15, 0.4)
            dot(x + 2 * math.sin(frame / 20 + x), (y + frame * speed) % h, 0.7, "#7f99ab")
        for k in range(max(3, int(w / 55))):        # large flakes turning as they fall
            x, speed, r = rnd.uniform(6, w - 6), rnd.uniform(0.25, 0.6), rnd.uniform(3.5, 6.5)
            y = (frame * speed + rnd.uniform(0, h + 16)) % (h + 16) - 8
            flake(x + 5 * math.sin(frame / 24 + k), y, min(r, h * 0.3), frame / 30 + k, "#e8f8ff")
        deep = min(12.0, h * 0.18)
        for lift, colour, phase in ((1.0, "#8fb4c6", 0.0), (0.6, "#e4f4fa", 2.4)):   # two drifts
            pts = [0, h]
            for i in range(int(w / 12) + 2):
                x = min(w, i * 12)
                pts += [x, h - deep * lift * (0.7 + 0.3 * math.sin(x / 37 + phase))]
            c.create_polygon(*pts, w, h, fill=colour, outline="", smooth=False, tags="spark")
        if h >= 40 and w >= 120:
            x, base = w - 24, h - deep * 0.4
            for dy, rr in ((5, 6), (14, 4.5), (21, 3)):
                dot(x, base - dy, rr, "#ffffff")
            line(x - 3, base - 18, x + 3, base - 18, colour="#d94f57", width=2)    # scarf
            for ex in (-1.2, 1.2):
                dot(x + ex, base - 22, 0.6, "#1c2a35")
            poly((x, base - 21, x + 5, base - 20, x, base - 19.5), "#f29a3a")      # carrot
    elif kind == "snow":
        for n, colour in enumerate(("#4c6a86", "#5e9c9a")):   # soft aurora ribbons
            pts = []
            for i in range(int(w / 10) + 2):
                x = min(w, i * 10)
                pts += [x, h * (0.22 + 0.14 * n) + min(6, h * 0.12) * math.sin(x / 31 + frame / 14 + n * 2)]
            line(*pts, colour=colour, width=2, smooth=True)
        for _ in range(many):
            x, speed, r = rnd.uniform(0, w), rnd.uniform(0.2, 0.7), rnd.uniform(0.7, 1.9)
            y = (frame * speed + rnd.uniform(0, h)) % h
            dot(x + 4 * math.sin(frame / 18 + x), y, r, "#e5f4fa")
    elif kind == "fireflies":
        for i in range(int(w / 9)):                 # grass swaying
            x = 4 + i * 9 + rnd.uniform(-2, 2)
            tall = rnd.uniform(0.08, 0.2) * min(h, 60)
            line(x, h, x + 2.5 * math.sin(frame / 13 + i * 0.6), h - tall, colour="#3f6212", width=1.2)
        for _ in range(max(4, int(w / 34))):
            x, y, p = rnd.uniform(8, w - 8), rnd.uniform(5, h - 6), rnd.uniform(0, 6)
            x += 9 * math.sin(frame / 26 + p)
            y += 5 * math.sin(frame / 17 + p * 2)
            glow = 0.5 + 0.5 * math.sin(frame / 5 + p * 3)
            if glow > 0.55:
                dot(x, y, 3.5 * glow, "", "#4d7c0f")
            dot(x, y, 1.3, _mix("#4d6b14", "#f7fee7", glow))
    elif kind == "sheen":
        x = (frame * 6 + seed % 200) % (w * 2 + 80) - 40     # a band of light sweeping across
        for dx, colour in ((0, "#33544f"), (7, "#5eead4"), (14, "#33544f")):
            line(x + dx, 0, x + dx - h * 0.5, h, colour=colour, width=2)
        for _ in range(max(3, int(w / 50))):
            px, py, p = rnd.uniform(5, w - 5), rnd.uniform(4, h - 4), rnd.uniform(0, 6)
            glow = max(0.0, math.sin(frame / 9 + p))
            if glow > 0.3:
                star(c, px, py, 3 * glow, "#ccfbf1")
    elif kind == "network":
        nodes = []
        for _ in range(max(5, int(w / 28))):        # drifting points, linked when close
            x, y, p = rnd.uniform(0, w), rnd.uniform(3, h - 3), rnd.uniform(0, 6)
            nodes.append((x + 8 * math.sin(frame / 28 + p), y + 6 * math.cos(frame / 33 + p)))
        for i, (x, y) in enumerate(nodes):
            for x2, y2 in nodes[i + 1:]:
                if (x - x2) ** 2 + (y - y2) ** 2 < 38 ** 2:
                    line(x, y, x2, y2, colour="#2a4680")
            dot(x, y, 1.4, "#7aa7ff")
    elif kind == "orbs":
        for _ in range(max(3, int(w / 45))):        # slow glowing bubbles of light
            x, y, p = rnd.uniform(0, w), rnd.uniform(0, h), rnd.uniform(0, 6)
            r = rnd.uniform(3, 7) * (1 + 0.2 * math.sin(frame / 11 + p))
            x += 12 * math.sin(frame / 34 + p)
            y += 7 * math.cos(frame / 27 + p)
            dot(x, y, r, "", "#5b3fa8")
            dot(x, y, r * 0.55, "", "#8b5cf6")
            dot(x, y, 1.2, "#ede9fe")
    elif kind == "petals":
        for _ in range(max(4, int(w / 30))):        # falling, tumbling petals
            x, speed, p = rnd.uniform(0, w), rnd.uniform(0.3, 0.8), rnd.uniform(0, 6)
            y = (frame * speed + rnd.uniform(0, h)) % h
            x = (x + frame * 0.25 + 6 * math.sin(frame / 12 + p)) % w
            a = frame / 9 + p
            ux, uy = math.cos(a), math.sin(a)
            wide = 0.8 + 1.8 * abs(math.sin(frame / 7 + p))
            poly((x + 4 * ux, y + 4 * uy, x - wide * uy, y + wide * ux,
                  x - 4 * ux, y - 4 * uy, x + wide * uy, y - wide * ux),
                 _mix("#f9a8d4", "#db5c97", p / 6), smooth=True)
    elif kind == "pulse":                           # a heartbeat running along the bottom
        base, tall = h * 0.82, min(14, h * 0.26)
        head = (frame * 5 + seed % 100) % (w + 60)
        def beat(x):
            k = x % 70
            shape = {28: -0.2, 32: 0.3, 36: -1.0, 40: 0.55, 44: 0.0}
            return base + tall * shape.get(int(k - k % 4), 0.0)
        pts = [(x, beat(x)) for x in range(0, int(w) + 1, 4)]
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            age = head - x2
            colour = _mix("#ff8a8a", "#4a1c20", min(1.0, age / 70)) if age >= 0 else "#4a1c20"
            line(x1, y1, x2, y2, colour=colour, width=1.5)
    elif kind == "scan":
        y = (frame * 1.5 + seed % 40) % (h + 20) - 10        # scan line with a short tail
        for k, colour in enumerate(("#6e6e6e", "#444444", "#2c2c2c")):
            line(0, y - k * 3, w, y - k * 3, colour=colour)
        for _ in range(many):
            x, speed = rnd.uniform(0, w), rnd.uniform(0.15, 0.5)
            py = (rnd.uniform(0, h) - frame * speed) % h
            c.create_rectangle(x, py, x + 1.5, py + 1.5, fill="#8a8a8a", outline="", tags="spark")


def sparkle_tick(root, frame=0):
    """One shared timer: animates every registered canvas of a theme with effects."""
    try:
        look = fx() if settings.get("animated_theme", True) else None
        for c in list(_sparkle_canvases):
            try:
                c.delete("spark")
                if not look or not c.winfo_viewable():
                    continue
                # a ScaledCanvas already answers in 1080p units; a plain one draws in real pixels
                w, h = c.winfo_width(), c.winfo_height()
                scene(c, look["kind"], w, h, frame)
                c.tag_raise("!back&&!spark")            # text and icons stay above the scenery
                if look["kind"] == "spark" and isinstance(c, GoldStrip):   # a glint along the gold line
                    x = (frame * 9 + c.seed) % (w * 3 + 1)
                    if x < w:
                        line_y = h / 2
                        c.create_line(x - 22, line_y, x + 22, line_y, fill="#fffbe8", width=3,
                                      tags="spark")
                        star(c, x, line_y, 5)
            except tk.TclError:
                _sparkle_canvases.discard(c)
    finally:
        root.after(80, sparkle_tick, root, frame + 1)
