"""ymir: ui.app.overlay."""
from tkinter import font as tkfont
import ctypes
import math
import time
import tkinter as tk

from ymir.fisch.test_overlay import test_overlay_on
from ymir.config import BASE_HEIGHT, IS_WIN
from ymir.control import running
from ymir.engine import config_main_loot
from ymir.fisch.bar_finder import _reel_state, fisch_settings, reel_status_text, sim_spot
from ymir.fisch.blackfairy import BLACKFAIRY
from ymir.fisch.halibut import HALIBUT, mark_zone
from ymir.fisch.reel import ARIA, REEL_DEFAULT_AREA, note_zone
from ymir.macros.files import custom_macro_is_fisch, family_items, is_custom
from ymir.monitors import macro_monitor_rect
from ymir.preferences import settings
from ymir.state import LOOT_MAIN, loot_of, stat_names, use_config_names
from ymir.themes import _mix
from ymir.ui.editor.block_icons import block_icon, block_thumb
from ymir.ui.icons import rounded_rect
from ymir.ui.scaling import S


class OverlayMixin:
    """Part of App."""

    def clear_outline(self):
        for strip in getattr(self, "outline", []):
            try:
                strip.destroy()
            except tk.TclError:
                pass
        self.outline, self.outline_at = [], None
        self.outline_status = {}
        self.outline_hud = None
        self.outline_notes = None

    def overlay_colours(self):
        """The overlay's colours, taken from the live theme (status green / orange / pink stay)."""
        from ymir.ui.app import window as window_mod
        self.GLASS = _mix(window_mod.App.BG, window_mod.App.CARD, 0.6)
        self.EDGE = _mix(window_mod.App.CARD, window_mod.App.ACCENT, 0.3)
        self.INK, self.MUTED = window_mod.App.TEXT, window_mod.App.SUB
        self.PURPLE = window_mod.App.ACCENT                    # frame, corner marks, panel outline
        self.CYAN = self.LILAC = window_mod.App.ACCENT_SOFT

    def update_outline(self):
        """While a Fisch macro runs: corner marks round the reel region, a status pill (below left),
        a name pill (below right) and a live picture of the reel under them. Nothing is drawn
        inside the region, because the macro reads the screen there."""
        from ymir.ui.app import window as window_mod
        self.overlay_colours()
        cfg = fisch_settings()
        key = settings.get("family", "")
        testing = test_overlay_on()      # shows both, whatever their own switches say
        frame, sim = testing or bool(settings.get("debug")), testing or cfg["sim"] == "On"
        custom = cfg["custom_rod"] != "Off"
        saved = (None if not custom and cfg["rodtype"] == BLACKFAIRY and cfg["detect"] == "Pictures"
                 else cfg["region"])
        region = saved or _reel_state.get("region")
        frame = frame and bool(region)  # no corner marks round a spot that is only a guess
        if sim and not region:          # not found yet: place it by the usual spot
            region = list(REEL_DEFAULT_AREA)
        if not ((frame or sim) and running() and region and is_custom(key)
                and custom_macro_is_fisch(key)):
            self.clear_outline()
            return
        music = not custom and (cfg["rodtype"] == HALIBUT or (cfg["rodtype"] == ARIA and cfg["music"] == "On"))
        left, top, width, height = macro_monitor_rect(self.root)
        k = height / BASE_HEIGHT        # everything drawn here is designed for a 1080p screen
        shown = (region, music, cfg["rodtype"], frame, sim, cfg["sim_pos"], settings.get("monitor"), width, height)
        if getattr(self, "outline_at", None) == shown:
            return
        self.clear_outline()

        def n(v):
            return max(1, round(v * k))

        px, py, pw, ph = region
        x, y = left + int(width * px / 100), top + int(height * py / 100)
        w, h = max(1, int(width * pw / 100)), max(1, int(height * ph / 100))

        def window(bg, alpha):
            win = tk.Toplevel(self.root)
            win.overrideredirect(True)
            win.attributes("-topmost", True)
            win.configure(bg=bg)
            self.outline.append(win)
            try:
                win.attributes("-alpha", alpha)
                if IS_WIN and bg == self.CLEAR:
                    win.attributes("-transparentcolor", self.CLEAR)
            except tk.TclError:
                pass
            return win

        def pass_clicks(win):
            """Windows: clicks go through, and it never takes focus from the game."""
            if not IS_WIN:
                return
            try:
                win.update_idletasks()
                user32 = ctypes.windll.user32
                hwnd = user32.GetParent(win.winfo_id()) or win.winfo_id()
                style = user32.GetWindowLongW(hwnd, -20)
                user32.SetWindowLongW(hwnd, -20, style | 0x00080000 | 0x00000020 | 0x08000000)
            except Exception:  # noqa: BLE001
                pass

        def panel(pw_, ph_, gx, gy, alpha=0.94):
            """A rounded dark panel of that size at that place; returns its canvas."""
            bg = self.CLEAR if IS_WIN else self.GLASS
            win = window(bg, alpha)
            cv = tk.Canvas(win, width=pw_, height=ph_, bg=bg, highlightthickness=0, bd=0)
            cv.pack()
            rounded_rect(cv, 0, 0, pw_ - 1, ph_ - 1,
                         (ph_ // 2 if window_mod.App.R_PILL is None else n(window_mod.App.R_PILL)) if ph_ < n(30) else n(window_mod.App.R_TILE + 2),
                         fill=self.GLASS, outline=self.EDGE)
            win.geometry(f"{pw_}x{ph_}+{gx}+{gy}")
            pass_clicks(win)
            return cv

        def strip(sw, sh, sx, sy, colour, alpha):
            win = window(colour, alpha)
            win.geometry(f"{sw}x{sh}+{sx}+{sy}")
            pass_clicks(win)

        bold = tkfont.Font(root=self.root, family=window_mod.App.FONT, size=-n(12), weight="bold")
        ph_ = bold.metrics("linespace") + n(10)
        below = min(y + h + n(20), top + height - ph_ - 2)
        self.outline_status = {}
        covered = None                  # (x, y, width) of the simulation panel
        if sim:
            design = (560, 126 if music else 96)
            hud_w, hud_h = n(design[0]), n(design[1])
            hud_x, hud_y = sim_spot(cfg["sim_pos"], left, top, width, height, hud_w, hud_h, n(10))
            covered = (hud_x, hud_y, hud_w)
            if hud_y < below + ph_ and hud_y + hud_h > below:       # keep the pills above it
                below = max(y + h + 4, min(below, hud_y - ph_ - 4))
        if frame:
            # a hair-thin frame, with brighter marks on the four corners
            for sw, sh, sx, sy in ((w + 4, 1, x - 2, y - 2), (w + 4, 1, x - 2, y + h + 1),
                                   (1, h + 2, x - 2, y - 1), (1, h + 2, x + w + 1, y - 1)):
                strip(sw, sh, sx, sy, self.PURPLE, 0.55)
            arm, down = min(18, w // 4), min(8, h + 4)
            for cx, ax in ((x - 4, x - 4), (x + w + 2, x + w + 4 - arm)):
                strip(arm, 2, ax, y - 4, self.PURPLE, 1.0)
                strip(arm, 2, ax, y + h + 2, self.PURPLE, 1.0)
                strip(2, down, cx, y - 4, self.PURPLE, 1.0)
                strip(2, down, cx, y + h + 4 - down, self.PURPLE, 1.0)


            name_w = bold.measure("REEL") + n(24)
            status_w = bold.measure("Waiting for a bite") + n(40)
            status_x, name_x = x - 4, x + w + 4 - name_w
            if covered and covered[1] < below + ph_ and covered[1] + hud_h > below:    # still in the way
                status_x = min(status_x, covered[0] - status_w - 6)
                name_x = max(name_x, covered[0] + covered[2] + 6)
            name = panel(name_w, ph_, name_x, below)
            name.create_text(name_w // 2, ph_ // 2, text="REEL", fill=self.MUTED, font=bold)

            status = panel(status_w, ph_, status_x, below)
            dot = status.create_oval(n(12), ph_ // 2 - n(3), n(18), ph_ // 2 + n(3), fill=self.MUTED, outline="")
            text = status.create_text(n(26), ph_ // 2, anchor="w", text="Idle", fill=self.INK, font=bold)
            self.outline_status = {"cv": status, "dot": dot, "text": text, "bold": bold, "h": ph_, "k": k}

        def hide_from_capture(win):
            """Keep our own drawing out of the macro's screenshots (Windows 10 2004 and later)."""
            if not IS_WIN:
                return
            try:
                user32 = ctypes.windll.user32
                user32.SetWindowDisplayAffinity(user32.GetParent(win.winfo_id()) or win.winfo_id(), 0x11)
            except Exception:  # noqa: BLE001
                pass

        self.outline_hud = None
        if sim:
            self.outline_hud = panel(hud_w, hud_h, hud_x, hud_y, 0.95)
            rounded_rect(self.outline_hud, 0, 0, hud_w - 1, hud_h - 1, n(window_mod.App.R_TILE + 2), fill="",
                         outline=self.PURPLE)
            self.outline_hud.design, self.outline_hud.k = design, k
            self.outline_hud.bang = not custom and cfg["rodtype"] == HALIBUT
            self.outline_hud.addtag_all("back")
            hide_from_capture(self.outline_hud.master)

        # live marks just outside the region: what the macro takes to be the bar and the fish
        marks = []
        if frame:
            for mw, mh, colour in ((n(10), n(3), self.PURPLE), (n(10), n(3), self.PURPLE), (n(3), n(8), self.PURPLE)):
                win = window(colour, 1.0)
                win.geometry(f"{mw}x{mh}+{x}+{y - 9}")
                pass_clicks(win)
                hide_from_capture(win)
                win.withdraw()
                marks.append(win)
        self.outline_marks = (marks, x, y, w, h)
        self.hud_shown = None
        if sim:
            self.hud_tick(self.outline_hud, cfg["rodtype"] == ARIA and cfg["custom_rod"] == "Off", music)

        self.outline_notes = None
        if frame and music and IS_WIN:  # needs a see-through window
            _zx, zy, _zw, zh = (mark_zone if cfg["rodtype"] == HALIBUT else note_zone)(region)
            nh = max(1, int(height * zh / 100))
            win = window(self.CLEAR, 1.0)
            cv = tk.Canvas(win, width=w, height=nh, bg=self.CLEAR, highlightthickness=0, bd=0)
            cv.pack()
            win.geometry(f"{w}x{nh}+{x}+{top + int(height * zy / 100)}")
            pass_clicks(win)
            try:                        # keep our own drawing out of the macro's screenshots
                user32 = ctypes.windll.user32
                user32.SetWindowDisplayAffinity(user32.GetParent(win.winfo_id()) or win.winfo_id(), 0x11)
            except Exception:  # noqa: BLE001
                pass
            self.outline_notes = cv
            self.note_tick(cv)
        self.outline_at = shown

    def note_tick(self, over):
        """Moves the note boxes about 30 times a second, between the macro's own looks."""
        if over is not getattr(self, "outline_notes", None):
            return                      # the overlay was closed or rebuilt
        try:
            live = reel_status_text() in ("Minigame: reeling", "Fish bit!")
            notes = list(_reel_state.get("notes", [])) if live else []
            ow, oh = int(over.cget("width")), int(over.cget("height"))
            pool = getattr(over, "pool", None)
            if pool is None:
                pool = over.pool = []
            while len(pool) < len(notes):
                pool.append((over.create_rectangle(0, 0, 0, 0, outline=self.PINK, width=2),
                             over.create_line(0, 0, 0, 0, fill=self.PINK, width=2)))
            now = time.time()
            for i, (box, line) in enumerate(pool):
                if i >= len(notes):
                    over.itemconfigure(box, state="hidden")
                    over.itemconfigure(line, state="hidden")
                    continue
                nx, ny, nw, nh, vy, seen_at = notes[i]
                ny = min(1.0, ny + vy * min(0.25, max(0.0, now - seen_at)))   # where it is by now
                px, py = nx * ow, ny * oh
                rx, ry = nw * ow / 2 + 5, nh * oh / 2 + 5
                over.coords(box, px - rx, py - ry, px + rx, py + ry)
                over.coords(line, px, py + ry, px, oh)
                over.itemconfigure(box, state="normal")
                over.itemconfigure(line, state="normal")
            self.root.after(33, self.note_tick, over)
        except tk.TclError:
            pass

    def update_outline_status(self):
        from ymir.ui.app import window as window_mod
        status = getattr(self, "outline_status", {})
        text = reel_status_text()
        if status:
            cv = status["cv"]
            if text.startswith(("Caught", "Fish caught")):
                colour = self.GREEN
            elif text in ("Fish bit!", "Shaking", "Waiting for a bite", "Casting"):
                colour = self.AMBER
            elif text.startswith("Minigame"):
                colour = self.CYAN
            else:
                colour = self.MUTED
            if cv.itemcget(status["text"], "text") != text:
                cv.itemconfigure(status["text"], text=text)
                cv.itemconfigure(status["dot"], fill=colour)
                wide = status["bold"].measure(text) + round(40 * status["k"])    # long fish names
                if wide > int(cv.cget("width")):
                    cv.configure(width=wide)
                    cv.master.geometry(f"{wide}x{status['h']}")
                    cv.delete("back")
                    back = rounded_rect(cv, 0, 0, wide - 1, status["h"] - 1,
                                        status["h"] // 2 if window_mod.App.R_PILL is None else round(window_mod.App.R_PILL * status["k"]),
                                        fill=self.GLASS, outline=self.EDGE, tags="back")
                    cv.tag_lower(back)

    def hud_tick(self, cv, aria, music):
        """Draws the reel picture about 30 times a second, easing between the macro's frames."""
        if cv is not getattr(self, "outline_hud", None):
            return                      # the overlay was closed or rebuilt
        try:
            self.draw_hud(cv, aria, music)
        except tk.TclError:
            return                      # the window is gone
        except Exception as e:  # noqa: BLE001 - one bad frame must not stop the panel
            self.report_once("reel panel", e)
        self.root.after(33, self.hud_tick, cv, aria, music)

    def draw_hud(self, cv, aria, music):
        from ymir.ui.app import window as window_mod
        from ymir.ui import effects
        cv.delete("live")
        k = cv.k
        bw, bh = cv.design
        left, span = 16, bw - 32
        text = reel_status_text()
        live = text in ("Minigame: reeling", "Fish bit!")
        data = _reel_state.get("hud") if live else None
        small = (window_mod.App.FONT, -max(1, round(11 * k)), "bold")

        effects._sparkle_canvases.add(cv)
        if effects.fx():
            effects.foil(cv, 14, 1, bw - 14, 4, 1, effects.fx()["bright"], tags="live")

        def label(x, y, words, colour, anchor="w"):
            cv.create_text(x, y, text=words, fill=colour, font=small, anchor=anchor, tags="live")

        def capsule(x1, x2, y1, y2, ends, radius=min(9, window_mod.App.R_TILE)):
            """A rounded bar with a left-to-right gradient."""
            radius = min(radius, (x2 - x1) / 2, (y2 - y1) / 2)
            x = x1
            while x < x2:
                t = (x - x1) / max(1.0, x2 - x1)
                colour = "#%02x%02x%02x" % tuple(int(p + (q - p) * t) for p, q in zip(*ends))
                edge = min(x - x1 + 1, x2 - x, radius)
                cut = radius - math.sqrt(max(0.0, radius * radius - (radius - edge) ** 2))
                cv.create_line(x, y1 + cut, x, y2 - cut, fill=colour, width=2, tags="live")
                x += 2

        # the track, with a tick at every tenth
        track_edge = _mix(self.GLASS, window_mod.App.ACCENT, 0.3)
        rounded_rect(cv, left, 34, left + span, 54, min(10, window_mod.App.R_TILE), fill=window_mod.App.FIELD,
                     outline=track_edge, tags="live")
        for i in range(1, 10):
            tx = left + span * i / 10
            cv.create_line(tx, 41, tx, 47, fill=track_edge, tags="live")

        caught, total = _reel_state.get("catch", ("", 0))
        foot = bh - 14
        cv.create_line(16, foot - 12, bw - 16, foot - 12, fill=_mix(self.GLASS, window_mod.App.ACCENT, 0.18), tags="live")
        label(left, foot, caught or "No catch yet", self.INK if caught else self.MUTED)
        label(left + span, foot, f"Session ~C$ {total:,}", self.LILAC, "e")

        marks, rx, ry, rw, rh = self.outline_marks
        if not data:
            self.hud_shown = None
            for win in marks:
                win.withdraw()
            fresh = time.time() - _reel_state.get("catch_at", 0.0) < 10
            label(bw // 2, 17, "Caught " + _reel_state["catch"][0] if fresh else "Waiting for the reel bar",
                  self.GREEN if fresh else self.LILAC, "center")
        else:
            centre, size, fish, held = data
            old = self.hud_shown or (centre, fish)
            centre = old[0] + 0.55 * (centre - old[0])
            if fish is not None and old[1] is not None:
                fish = old[1] + 0.55 * (fish - old[1])
            self.hud_shown = (centre, fish)
            lo, hi = max(0.0, centre - size / 2), min(1.0, centre + size / 2)
            a, b = left + lo * span, left + hi * span
            on = fish is not None and lo <= fish <= hi

            light = _mix(window_mod.App.ACCENT, "#ffffff", 0.65)
            stops = (window_mod.App.ACCENT, light) if aria else (light, window_mod.App.ACCENT)
            ends = tuple(tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)) for c in stops)
            for grow, glow in ((5, _mix(self.GLASS, window_mod.App.ACCENT, 0.18)),
                               (3, _mix(self.GLASS, window_mod.App.ACCENT, 0.36))):         # soft glow while holding
                if held:
                    rounded_rect(cv, a - grow, 30 - grow, b + grow, 58 + grow, min(9, window_mod.App.R_TILE) + grow, fill=glow,
                                 outline="", tags="live")
            if effects.fx() and effects.fx()["kind"] != "rain":     # (Terminal's fill is too dark for the bar)
                effects.foil(cv, a, 30, b, 58, min(9, window_mod.App.R_TILE), effects.fx()["bright"], tags="live")
            else:
                capsule(a, b, 30, 58, ends)
            rounded_rect(cv, a, 30, b, 58, min(9, window_mod.App.R_TILE), fill="",
                         outline=window_mod.App.TEXT if held else _mix(self.GLASS, window_mod.App.ACCENT, 0.7),
                         width=2, tags="live")

            if fish is not None:
                fish_x = left + fish * span
                cv.create_line(fish_x, 27, fish_x, 61, fill=self.GLASS, width=8, capstyle="round", tags="live")
                cv.create_line(fish_x, 27, fish_x, 44, fill="#5ee7ff" if aria else self.GREEN, width=4,
                               capstyle="round", tags="live")
                cv.create_line(fish_x, 44, fish_x, 61, fill="#c48bff" if aria else self.GREEN, width=4,
                               capstyle="round", tags="live")

            label(left, 17, "Holding" if held else "Released", self.CYAN if held else self.MUTED)
            word = "Fish hidden" if fish is None else "On the fish" if on else "Off the fish"
            label(left + span, 17, word, self.GREEN if on else self.AMBER, "e")

            tall, gap = max(1, round(3 * k)), round(6 * k)
            spots = () if not marks else (
                (marks[0], rx + lo * rw, max(4, (hi - lo) * rw), tall, ry - tall - gap),
                (marks[1], rx + lo * rw, max(4, (hi - lo) * rw), tall, ry + rh + gap),
                (marks[2], None if fish is None else rx + fish * rw - 1, tall, max(1, round(8 * k)), ry + rh + gap))
            for win, mx, mw, mh, my in spots if marks else ():
                if mx is None:
                    win.withdraw()
                    continue
                win.geometry(f"{int(mw)}x{mh}+{int(mx)}+{my}")
                win.deiconify()

        if music:                       # a lane where each note sits by how close it is to landing
            cv.create_line(left, 96, left + span, 96, fill=self.PURPLE, tags="live")
            waiting = _reel_state.get("notes", []) if live else []
            bang = getattr(cv, "bang", False)      # Halibut Harpoon: "!" marks, not music notes
            blue = "#3b8cff"
            if waiting:             # ring where the next one will land
                first = left + max(waiting, key=lambda n: n[1])[0] * span
                cv.create_oval(first - 7, 91, first + 7, 101, outline=blue if bang else self.PINK, width=2, tags="live")
            for note in waiting:
                nx, ny = left + note[0] * span, 68 + 26 * max(0.0, min(1.0, note[1]))
                if bang:        # a blue circle with a dark "!", like the one in the game
                    cv.create_oval(nx - 6, ny - 6, nx + 6, ny + 6, fill=blue, outline="", tags="live")
                    cv.create_line(nx, ny - 4, nx, ny + 1, fill=self.GLASS, width=2, tags="live")
                    cv.create_rectangle(nx - 1, ny + 3, nx + 1, ny + 5, fill=self.GLASS, outline="",
                                        tags="live")
                    continue
                cv.create_oval(nx - 5, ny - 4, nx + 3, ny + 3, fill=self.PINK, outline="", tags="live")
                cv.create_line(nx + 3, ny, nx + 3, ny - 11, fill=self.PINK, width=2, tags="live")

        if k != 1:                      # drawn in 1080p units above
            cv.scale("live", 0, 0, k, k)
            for item in cv.find_withtag("live"):
                if cv.type(item) != "text":
                    cv.itemconfigure(item, width=float(cv.itemcget(item, "width")) * k)

    def show_stat_names(self):
        for key, name in stat_names.items():
            self.stat_captions[key].configure(text=name)

    def refresh_macro_bar(self):
        """The picked macro or the list of macros changed (here or in Settings)."""
        try:
            self.macro_dd.set_items(family_items(), settings["family"])
            if (settings["family"] != getattr(self, "loot_shown", None)       # or the script was edited
                    or config_main_loot(settings["family"]) != self.loot_zero):
                use_config_names(settings["family"])
                self.show_stat_names()
                self.draw_loot()
            self.update_macro_edit()
            self.update_outline()
            if not running() and self.now_title.cget("text") == "Not running":
                self.now_detail.configure(text=self.idle_hint())
        except (tk.TclError, AttributeError):
            pass

    def _loot_thumb(self, picture, size):
        """The loot picture as a small image (None without one). Kept alive: Tk drops pictures
        nobody holds on to."""
        try:
            img = block_thumb(picture, size, size) if picture else None
        except Exception:  # noqa: BLE001
            img = None
        if img is not None:
            self.loot_images.append(img)
        return img

    def draw_loot(self):
        """The loot section of the stats card. Main drops look like the Runs / Errors counters,
        with their picture in front; extra drops are listed behind the Details button."""
        from ymir.ui.app import window as window_mod
        box = self.loot_box
        for w in box.winfo_children():
            w.destroy()
        self.loot_images = []
        self.loot_shown = settings["family"]
        self.loot_zero = config_main_loot(self.loot_shown)
        loot_items = {n: [0, pic, LOOT_MAIN] for n, pic in self.loot_zero.items()}
        loot_items.update(loot_of(self.loot_shown))
        main = [(n, v) for n, v in loot_items.items() if v[2] == LOOT_MAIN]
        extra = [(n, v) for n, v in loot_items.items() if v[2] != LOOT_MAIN]
        if not (main or extra):
            box.pack_forget()
            return
        box.pack(fill="x", pady=(S(10), 0))
        tk.Frame(box, height=S(1), bg=self.BORDER).pack(fill="x", pady=(0, S(10)))

        per_row = min(4, len(main))
        for r0 in range(0, len(main), 4):
            row = tk.Frame(box, bg=self.CARD)
            row.pack(fill="x", pady=(0 if r0 == 0 else 8, 0))
            for i in range(per_row):
                row.grid_columnconfigure(i * 2, weight=1, uniform="lootcol")
            for i, (name, (amount, picture, _kind)) in enumerate(main[r0:r0 + 4]):
                if i:
                    tk.Frame(row, width=S(1), bg=self.BORDER).grid(row=0, column=i * 2 - 1, sticky="ns", pady=S(2))
                cell = tk.Frame(row, bg=self.CARD)
                cell.grid(row=0, column=i * 2)
                img = self._loot_thumb(picture, 30)
                if img is not None:
                    tk.Label(cell, image=img, bg=self.CARD, bd=0).pack(side="left", padx=(0, S(8)))
                txt = tk.Frame(cell, bg=self.CARD)
                txt.pack(side="left")
                tk.Label(txt, text=f"{amount:,}", font=(window_mod.App.FONT, 16, "bold"), fg=self.TEXT,
                         bg=self.CARD).pack()
                short = name if len(name) <= 11 else name[:10] + "\u2026"
                tk.Label(txt, text=short.upper(), font=(window_mod.App.FONT, 7, "bold"), fg=self.SUB,
                         bg=self.CARD).pack(pady=(S(1), 0))

        if not extra:
            return
        bar = tk.Frame(box, bg=self.CARD, cursor="hand2")
        bar.pack(fill="x", pady=(10 if main else 0, 0))
        lbl = tk.Label(bar, text=f"DETAILS  ({len(extra)})", font=(window_mod.App.FONT, 8, "bold"), fg=self.SUB,
                       bg=self.CARD, cursor="hand2")
        lbl.pack(side="left")
        chev = block_icon(bar, "chev_up" if self.loot_open else "chev_down", 14, self.SUB, self.CARD)
        chev.configure(cursor="hand2")
        chev.pack(side="left", padx=(S(4), 0))

        def toggle(_e=None):
            self.loot_open = not self.loot_open
            self.draw_loot()
        for w in (bar, lbl, chev):
            w.bind("<Button-1>", toggle)
        if not self.loot_open:
            return
        lst = tk.Frame(box, bg=self.LOGBG, padx=S(10), pady=S(6))
        lst.pack(fill="x", pady=(S(6), 0))
        for name, (amount, picture, _kind) in extra[:8]:
            line = tk.Frame(lst, bg=self.LOGBG)
            line.pack(fill="x", pady=S(2))
            img = self._loot_thumb(picture, 20)
            slot = tk.Frame(line, bg=self.LOGBG, width=S(24), height=S(20))
            slot.pack(side="left")
            slot.pack_propagate(False)
            if img is not None:
                tk.Label(slot, image=img, bg=self.LOGBG, bd=0).pack(expand=True)
            tk.Label(line, text=name, font=(window_mod.App.FONT, 9), fg=self.TEXT, bg=self.LOGBG,
                     anchor="w").pack(side="left", padx=(S(6), 0))
            tk.Label(line, text=f"{amount:,}", font=(window_mod.App.FONT, 9, "bold"), fg=self.TEXT,
                     bg=self.LOGBG).pack(side="right")
        if len(extra) > 8:
            tk.Label(lst, text=f"+ {len(extra) - 8} more", font=(window_mod.App.FONT, 8), fg=self.SUB,
                     bg=self.LOGBG, anchor="w").pack(fill="x", pady=(S(2), 0))
