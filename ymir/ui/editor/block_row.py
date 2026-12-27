"""ymir: ui.editor.block_row."""
import re
import tkinter as tk

from ymir.discord.embeds import encode_embed_spec, split_listen_args
from ymir.discord.webhook import webhook_url
from ymir.engine import fmt_time
from ymir.macros.files import MACRO_FUNCS, REC_EXT, REC_PREFIX, rec_path
from ymir.macros.parser import parse_macro
from ymir.macros.recordings import read_rec_file
from ymir.macros.runtime import macro_discord
from ymir.macros.syntax import (
    BLOCK_NOTE_RE, MacroSyntaxError, _macro_int, _macro_num, _parse_condition,
    _parse_macro_command, image_exists, normalize_image_name)
from ymir.state import LOOT_EXTRA
from ymir.ui.editor.block_data import (
    BLOCK_FIELDS, BLOCK_LABELS, BLOCK_OPENERS, BLOCK_SIMPLE_OFFABLE, block_build_line,
    gap_from_rate, rate_from_gap)
from ymir.ui.editor.block_fields import BlockFieldsMixin
from ymir.ui.editor.block_icons import block_icon, block_icon_button, block_thumb, draw_block_icon
from ymir.ui.scaling import S


class _MacroBlockRow(BlockFieldsMixin):
    """One card of the Blocks tab: icon tile, title, the fields right on the card, a note line
    for problems / hints, and small buttons (collapse, disable, copy, up, down, remove)."""

    _FAMILY_COLORS = {
        "keyboard": ("#152034", "#60a5fa"),
        "movement": ("#0f2419", "#34d399"),
        "mouse":    ("#1c1030", "#a78bfa"),
        "timing":   ("#221800", "#fbbf24"),
        "logic":    ("#1a1226", "#c084fc"),
        "loop":     ("#0c2220", "#2dd4bf"),
        "listener": ("#260f1d", "#f472b6"),
        "parallel": ("#241608", "#fb923c"),
        "discord":  ("#141a33", "#818cf8"),
        "output":   ("#0f1f10", "#86efac"),
        "function": ("#101828", "#7dd3fc"),
        "recording": ("#2a1216", "#f87171"),
        "other":    ("#141520", "#94a3b8"),
    }

    _CMD_FAMILY = {
        "press": "keyboard", "doubletap": "keyboard", "hold": "keyboard",
        "down": "keyboard", "up": "keyboard", "spam": "keyboard",
        "moverel": "movement",
        "click": "mouse", "spamclick": "mouse", "move": "mouse", "imgclick": "mouse",
        "mousedown": "mouse", "mouseup": "mouse", "reel": "mouse",
        "wait": "timing",
        "initial": "loop", "repeat": "loop", "listen": "listener", "if": "logic", "else": "logic", "end": "other",
        "together": "parallel", "also": "parallel",
        "discord": "discord", "discordshot": "discord", "discordembed": "discord",
        "log": "output", "status": "output", "_comment": "output",
        "stop": "function", "rec": "recording", "_recimport": "recording",
        "_raw": "other", "step": "logic", "waitgone": "timing", "discordgraph": "discord",
        "schedule": "loop", "addrun": "function", "adderror": "function", "resettime": "function",
        "runsname": "function", "errorsname": "function", "action": "output", "loot": "output",
    }

    RAIL = {"initial": "#60a5fa", "step": "#facc15", "if": "#c084fc", "repeat": "#2dd4bf", "together": "#fb923c",
            "listen": "#f472b6", "schedule": "#2dd4bf"}      # the coloured line left of a container's insides

    DIM = "#5b6478"

    def __init__(self, editor, cmd, values=None, note="", enabled=True):
        from ymir.ui.app import window
        self.editor, self.cmd, self.note = editor, cmd, note
        self.label = BLOCK_LABELS.get(cmd, cmd)
        self.cap = cmd in ("else", "end", "also")      # cards that are not dragged on their own
        self.slim = cmd in ("else", "end")             # ... and the thin ones
        self.lane_rows = []
        self.in_lane = False
        self.timeline = None
        self.lane_info = None
        self.tl = None
        self._tl_shown = False
        self.lane_btn = None
        self.enabled = tk.BooleanVar(value=enabled)
        self.collapsed = False
        self.span = 0
        self.open_index = 0
        self.has_else = False
        self.opener = None
        self.problem = ""
        self.unclosed = False
        self.depth = 0
        self.rail_colors = ()
        self._rail_widgets = []
        self._selected = False
        self._dragging = False
        self._level = ""
        self._note_shown = False
        self._else_shown = False
        self.builder = None
        self.first_input = None
        self.fields = self.extra = self.panel_note = None   # live in the side window
        self._added_traces = []
        self._hover = False
        self._chev = None
        self._eye = None

        values = values or {}
        self.vars = {}
        for key, _cap, _kind, _w in BLOCK_FIELDS.get(cmd, []):
            self.vars[key] = tk.StringVar(value=str(values.get(key, "") or ""))
        if cmd in ("if", "listen"):
            self.vars["cond"] = tk.StringVar(value=str(values.get("cond", "") or ""))

        family = self._CMD_FAMILY.get(cmd, "other")
        bg, accent = self._FAMILY_COLORS[family]
        self._bg, self._accent = bg, accent
        cap, slim = self.cap, self.slim

        self.outer = tk.Frame(editor._block_inner, bg=window.App.BG)
        self.frame = tk.Frame(self.outer, bg=bg, highlightthickness=1,
                              highlightbackground=window.App.BORDER)
        self.frame.pack(side="left", fill="x", expand=True, pady=S(3))
        tk.Frame(self.frame, bg=accent, width=S(4)).pack(side="left", fill="y")

        # drag handle (the else / end caps are not draggable)
        hw = tk.Frame(self.frame, bg=bg, width=S(22))
        hw.pack(side="left", fill="y", padx=(S(6), 0))
        self._handle = None
        if not cap:
            self._handle = block_icon(hw, "grip", 16, "#4b5563", bg)
            self._handle.configure(cursor="fleur")
            self._handle.pack(expand=True)
            self._handle.bind("<ButtonPress-1>", lambda e: editor._drag_start(self, e))
            self._handle.bind("<B1-Motion>", lambda e: editor._drag_motion(self, e))
            self._handle.bind("<ButtonRelease-1>", lambda e: editor._drag_end(self, e))

        badge = tk.Frame(self.frame, bg=accent)
        badge.pack(side="left", padx=(S(8), S(12)), pady=4 if slim else 10)
        self._badge = badge
        self._icon = block_icon(badge, cmd, 14 if slim else 26, bg, accent)
        self._icon.pack(padx=3 if slim else 7, pady=3 if slim else 7)

        # right side: a chevron; the tool icons appear under the mouse / on the selected card
        right = tk.Frame(self.frame, bg=bg)
        right.pack(side="right", fill="y", padx=(S(4), S(10)))
        self._arrow = block_icon(right, "chev_right", 16, self.DIM, bg)
        self._actions = actions = tk.Frame(right, bg=bg)
        if not slim:
            self._arrow.pack(side="right")
        if cmd in BLOCK_SIMPLE_OFFABLE:
            self._eye = block_icon(actions, "eye_off", 18, self.DIM, bg)
            self._eye.configure(cursor="hand2")
            self._eye.pack(side="left", padx=S(3))
            self._eye.bind("<Button-1>", lambda _e: self.enabled.set(not self.enabled.get()))
        if not cap:
            for name, tip_cmd in (("copy", lambda: editor._duplicate(self)),
                                  ("chev_up", lambda: editor._move(self, -1)),
                                  ("chev_down", lambda: editor._move(self, 1))):
                block_icon_button(actions, name, 18, self.DIM, window.App.TEXT, bg, tip_cmd).pack(
                    side="left", padx=S(3))
        if cmd != "end":
            block_icon_button(actions, "trash", 18, self.DIM, "#f87171", bg,
                              lambda: editor._remove_block(self)).pack(side="left", padx=S(3))

        # thumbnails of the pictures this block looks for (Click picture / If / Listener / Add loot;
        # a Step only holds other blocks, so it has none)
        self._thumb_box = tk.Frame(self.frame, bg=bg)
        self._thumb_imgs = []
        self._thumb_sig = None

        col = tk.Frame(self.frame, bg=bg)
        col.pack(side="left", fill="both", expand=True, pady=2 if slim else 9)
        self._col = col
        top_line = tk.Frame(col, bg=bg)
        top_line.pack(fill="x")
        if cmd in BLOCK_OPENERS:
            self._chev = block_icon(top_line, "chev_down", 16, self.DIM, bg)
            self._chev.configure(cursor="hand2")
            self._chev.pack(side="left", padx=(0, S(6)))
            self._chev.bind("<Enter>", lambda _e: self._draw_chev(True))
            self._chev.bind("<Leave>", lambda _e: self._draw_chev(False))
            self._chev.bind("<Button-1>", lambda _e: editor._toggle_collapse(self))
        self.title_lbl = tk.Label(top_line, text=self.label, font=(window.App.FONT, 8 if slim else 11, "bold"),
                                  fg=accent if slim else window.App.TEXT, bg=bg)
        self.title_lbl.pack(side="left")
        self.span_lbl = tk.Label(top_line, text="", font=(window.App.FONT, 8), fg=window.App.SUB, bg=bg)
        self.span_lbl.pack(side="left", padx=(S(8), 0))
        self.else_btn = None
        if cmd == "if":
            self.else_btn = self._pill(top_line, "+ Else", lambda: editor._add_else(self))
        if cmd == "together":
            self.lane_btn = self._pill(top_line, "+ Add lane", lambda: editor._add_lane(self))
            self.lane_btn.pack(side="left", padx=(S(8), 0))
        self.sum_lbl = tk.Label(col, text=self.summary(), font=(window.App.FONT, 9), fg="#9aa4ba", bg=bg,
                                anchor="w")
        if not slim:
            self.sum_lbl.pack(fill="x", pady=(S(2), 0))
        self.note_lbl = tk.Label(col, text="", font=(window.App.FONT, 8), fg=window.App.SUB, bg=bg, anchor="w",
                                 justify="left", wraplength=S(500))

        for w in (self.frame, hw, badge, self._icon, right, self._arrow, actions, col, top_line,
                  self.title_lbl, self.span_lbl, self.sum_lbl, self.note_lbl):
            w.bind("<Button-1>", self._on_click, add="+")
        for w in (self.frame,):
            w.bind("<Enter>", lambda _e: self._set_hover(True), add="+")
            w.bind("<Leave>", self._maybe_leave, add="+")
        col.bind("<Configure>", lambda e: self.note_lbl.configure(wraplength=max(200, e.width - 8)))

        for var in self.vars.values():
            var.trace_add("write", lambda *_: self._changed())
        if cmd == "spamclick":
            self._link_click_rate()
        self.enabled.trace_add("write", lambda *_: (self._paint_enabled(), self._changed()))
        self._paint_enabled()
        self.refresh_thumbs()

    # ---------- picture thumbnails ----------
    THUMB_W, THUMB_H, THUMB_MAX = 58, 36, 3

    def refresh_thumbs(self):
        """Show a small picture of every file this card looks for (only when it changed)."""
        from ymir.ui.app import window
        if self.cmd not in ("imgclick", "if", "listen", "loot"):
            return
        names = []
        for n in self.pictures():
            if n not in names:
                names.append(n)
        if tuple(names) == self._thumb_sig:
            return
        self._thumb_sig = tuple(names)
        try:
            for w in self._thumb_box.winfo_children():
                w.destroy()
            self._thumb_imgs = []
            for n in names[:self.THUMB_MAX]:
                try:
                    img = block_thumb(n, self.THUMB_W, self.THUMB_H)
                except Exception:  # noqa: BLE001 - a broken picture must not break the card
                    img = None
                if img is None:
                    continue
                self._thumb_imgs.append(img)
                lab = tk.Label(self._thumb_box, image=img, bg=window.App.LOGBG, bd=0, padx=S(2), pady=S(2),
                               highlightthickness=1, highlightbackground=window.App.BORDER)
                lab.pack(side="left", padx=(S(4), 0))
                lab.bind("<Button-1>", self._on_click, add="+")
            more = len(names) - self.THUMB_MAX
            if more > 0 and self._thumb_imgs:
                tk.Label(self._thumb_box, text=f"+{more}", font=(window.App.FONT, 8, "bold"), fg=window.App.SUB,
                         bg=self._bg).pack(side="left", padx=(S(6), 0))
            if self._thumb_imgs:
                self._thumb_box.pack(side="right", padx=(S(4), S(6)), before=self._col)
            else:
                self._thumb_box.pack_forget()
        except tk.TclError:
            pass

    # ---------- hover ----------
    def _maybe_leave(self, e):
        w = self.frame.winfo_containing(e.x_root, e.y_root)
        if w is None or not (str(w) == str(self.frame) or str(w).startswith(str(self.frame) + ".")):
            self._set_hover(False)

    def _set_hover(self, on):
        self._hover = on
        self._paint_actions()
        self._edge()

    def _paint_actions(self):
        try:
            if self._hover or self._selected:
                self._arrow.pack_forget()
                self._actions.pack(side="right")
            else:
                self._actions.pack_forget()
                if not self.slim:
                    self._arrow.pack(side="right")
        except tk.TclError:
            pass

    # ---------- the one-line summary on the card ----------
    def summary(self):
        cmd = self.cmd
        g = lambda k: str(self.vars[k].get()).strip() if k in self.vars else ""    # noqa: E731
        if cmd in ("press", "doubletap", "down", "up"):
            text = g("key")
        elif cmd == "hold":
            text = f"{g('key')} for {g('secs')} s"
        elif cmd == "spam":
            text = f"{g('key')} \u00d7 {g('secs')} s"
        elif cmd == "wait":
            text = f"{g('secs')} second{'' if g('secs') == '1' else 's'}"
        elif cmd == "spamclick":
            rate = g("cps") or rate_from_gap(g("gap"))
            spot = f"at {g('x')}, {g('y')}" if g("x") or g("y") else "at the mouse"
            text = f"{g('btn') or 'left'} button \u00d7 {g('secs')} s, {rate} CPS {spot}"
        elif cmd == "click":
            spot = f"at {g('x')}, {g('y')}" if g("x") or g("y") else "at the mouse"
            text = f"{g('btn') or 'left'} button {spot}"
        elif cmd in ("move", "moverel"):
            a, b = ("x", "y") if cmd == "move" else ("dx", "dy")
            text = f"{g(a)}, {g(b)}"
        elif cmd == "rec":
            text = g("file") or "choose a recording"
        elif cmd == "imgclick":
            text = g("img") or "choose a picture"
            if g("secs") not in ("", "0"):
                text += f", look for {g('secs')} s"
        elif cmd in ("if", "listen"):
            cond = g("cond")
            text = cond if cond.split()[-1:] not in ([], ["find"]) else "choose a picture"
            if cmd == "listen":
                text = f"{text}, every {g('every') or '1'} s"
        elif cmd == "repeat":
            text = f"{g('times')} times" if g("times") else "forever"
        elif cmd == "together":
            text = "ends with the first lane" if g("mode") == "main" else "ends when all lanes finish"
        elif cmd == "also":
            text = f"starts after {g('secs') or '0'} s"
        elif cmd == "schedule":
            what = "on the clock" if g("mode") == "interval" else "of run time"
            text = f"every {g('hours') or '1'} h, {what}"
        elif cmd == "waitgone":
            text = g("img")
        elif cmd == "discordgraph":
            text = g("msg") or "Stats report"
        elif cmd == "discordembed":
            spec = self.embed_spec()
            text = spec.get("title") or spec.get("description") or "embed design"
        elif cmd in ("discord", "discordshot", "log", "status"):
            text = g("msg")
        elif cmd == "loot":
            text = f"{g('amount') or '1'} \u00d7 {g('msg')}"
            if g("kind") == LOOT_EXTRA:
                text += f"  ({LOOT_EXTRA})"
        elif cmd in ("_comment", "_raw"):
            text = g("text")
        else:
            text = ""
        text = " ".join(text.split())
        return text if len(text) <= 62 else text[:60] + "\u2026"

    # ---------- the settings in the side window ----------
    def build_inspector(self, parent):
        from ymir.ui.app import window
        before = {k: set(map(str, v.trace_info())) for k, v in self.vars.items()}
        self.fields = tk.Frame(parent, bg=window.App.CARD)
        self.fields.pack(fill="x", padx=S(14), pady=(S(12), 0))
        self.extra = tk.Frame(parent, bg=window.App.CARD)
        self.extra.pack(fill="x", padx=S(14))
        self._build_fields(window.App.CARD, self._accent)
        self.panel_note = tk.Label(parent, text="", font=(window.App.FONT, 9), fg=window.App.SUB, bg=window.App.CARD,
                                   anchor="w", justify="left", wraplength=S(300))
        self.panel_note.pack(fill="x", padx=S(14), pady=(S(8), S(12)))
        self._added_traces = [(self.vars[k], t) for k, v in self.vars.items()
                              for t in v.trace_info() if str(t) not in before[k]]
        self.set_timeline(self.timeline)
        self.refresh_note()

    def drop_inspector(self):
        """The side window moves on: unhook everything its widgets were listening to."""
        for var, (mode, name) in self._added_traces:
            try:
                var.trace_remove(mode, name)
            except (tk.TclError, ValueError):
                pass
        self._added_traces = []
        self.fields = self.extra = self.panel_note = self.tl = None
        self.builder = self.first_input = None
        self._tl_shown = False

    # ---------- building ----------
    def _pill(self, parent, text, command):
        from ymir.ui.app import window
        lbl = tk.Label(parent, text=text, font=(window.App.FONT, 8, "bold"), fg=window.App.ACCENT_TEXT,
                       bg=window.App.ACCENT_BG, padx=S(9), pady=S(2), cursor="hand2")
        lbl.bind("<Button-1>", lambda _e: command())
        lbl.bind("<Enter>", lambda _e: lbl.configure(bg=window.App.ACCENT_BG_HOVER))
        lbl.bind("<Leave>", lambda _e: lbl.configure(bg=window.App.ACCENT_BG))
        return lbl

    def _entry(self, parent, var, width, center):
        from ymir.ui.app import window
        e = tk.Entry(parent, textvariable=var, width=width, font=(window.App.FONT, 10), bg=window.App.LOGBG,
                     fg=window.App.TEXT, insertbackground=window.App.TEXT, relief="flat", highlightthickness=1,
                     highlightbackground=window.App.BORDER, highlightcolor=self._accent,
                     justify="center" if center else "left")
        e.bind("<FocusIn>", lambda _e: self.editor._select(self), add="+")
        return e

    def _wrap_text(self, parent, var, italic=False, tone=None):
        """A text box that wraps and grows with what is written in it (comments, messages).
        One logical line: Enter does nothing, pasted line breaks become spaces."""
        from ymir.ui.app import window
        t = tk.Text(parent, wrap="word", height=1, width=10, undo=False, takefocus=1,
                    font=(window.App.FONT, 10, "italic" if italic else "normal"), bg=window.App.LOGBG,
                    fg=tone or window.App.TEXT, insertbackground=window.App.TEXT, relief="flat", padx=S(8), pady=S(5),
                    highlightthickness=1, highlightbackground=window.App.BORDER,
                    highlightcolor=self._accent)
        t.insert("1.0", var.get())

        def fit(_e=None):
            try:
                n = t.count("1.0", "end-1c", "displaylines")
                n = (n[0] if isinstance(n, (tuple, list)) else n) or 1
                t.configure(height=max(1, min(14, int(n))))
            except (tk.TclError, TypeError, ValueError):
                pass

        def from_text(_e=None):
            val = t.get("1.0", "end-1c")
            clean = val.replace("\n", " ")
            if clean != val:
                pos = t.index("insert")
                t.delete("1.0", "end")
                t.insert("1.0", clean)
                t.mark_set("insert", pos)
            if var.get() != clean:
                var.set(clean)
            fit()

        def next_field(_e=None):
            t.tk_focusNext().focus_set()
            return "break"
        t.bind("<KeyRelease>", from_text)
        t.bind("<<Paste>>", lambda _e: t.after_idle(from_text), add="+")
        t.bind("<Return>", lambda _e: "break")
        t.bind("<KP_Enter>", lambda _e: "break")
        t.bind("<Tab>", next_field)
        t.bind("<Configure>", lambda _e: t.after_idle(fit))
        t.bind("<FocusIn>", lambda _e: self.editor._select(self), add="+")
        return t

    def _toggle_pill(self, parent, var, text):
        """An on / off pill that keeps '1' (on) or '' (off) in var."""
        from ymir.ui.app import window
        lbl = tk.Label(parent, text=text, font=(window.App.FONT, 9, "bold"), padx=S(10), pady=S(5),
                       cursor="hand2")

        def paint(*_a):
            try:
                on = var.get() == "1"
                lbl.configure(text=("\u2713 " if on else "") + text,
                              bg=self._accent if on else window.App.LOGBG, fg=self._bg if on else window.App.SUB)
            except tk.TclError:
                pass

        def click(_e=None):
            var.set("" if var.get() == "1" else "1")
            self.editor._select(self)
        lbl.bind("<Button-1>", click)
        var.trace_add("write", paint)
        paint()
        return lbl

    def _send_test(self):
        """The Send test pill of a Discord card: really sends it (without the screenshot)."""
        _m, prog, errs = parse_macro(block_build_line(self.cmd, self.values()))
        if errs or not prog:
            self.editor.say(errs[0][1] if errs else "Nothing to send.", error=True)
        elif not webhook_url():
            self.editor.say("Discord isn't set up - add a webhook in Settings > Discord first.",
                            warn=True)
        elif macro_discord(prog[0], test=True):
            self.editor.say("Test sent - check your Discord (tests leave the screenshot out).",
                            good=True)

    def _mode_toggle(self, parent, var):
        """together: 'all lanes finish' / 'the first lane finishes' as two pills."""
        from ymir.ui.app import window
        f = tk.Frame(parent, bg=window.App.CARD)
        labels = {}

        def paint(*_a):
            cur = var.get() or "all"
            for val, lbl in labels.items():
                try:
                    on = cur == val
                    lbl.configure(bg=self._accent if on else window.App.LOGBG, fg=self._bg if on else window.App.SUB)
                except tk.TclError:
                    pass

        def make(val, text):
            lbl = tk.Label(f, text=text, font=(window.App.FONT, 9, "bold"), padx=S(10), pady=S(5), cursor="hand2")
            lbl.pack(side="top", fill="x", pady=(0, S(4)))
            labels[val] = lbl

            def click(_e=None):
                var.set(val)
                self.editor._select(self)
            lbl.bind("<Button-1>", click)
        make("all", "all lanes finish")
        make("main", "the first lane finishes")
        var.trace_add("write", paint)
        paint()
        return f

    def _apply_embed(self, spec):
        """Replace this card with one that holds the new design."""
        ed = self.editor
        if self not in ed._blocks:
            return
        values = {"ping": self.values().get("ping", "")}
        simple = (set(spec) <= {"title", "description", "color", "timestamp"} and spec.get("timestamp")
                  and spec.get("title") and not spec["title"].startswith('{"')
                  and not any(c in spec.get(k, "") for c in "|\n" for k in ("title", "description"))
                  and not any(BLOCK_NOTE_RE.search(" " + spec.get(k, "")) for k in ("title", "description")))
        if simple:
            values.update(title=spec["title"], desc=spec.get("description", ""), color=spec.get("color", ""))
        else:
            values["json"] = encode_embed_spec(spec)
        i = ed._blocks.index(self)
        new = ed._make_row("discordembed", values, self.note, self.enabled.get())
        ed._blocks[i] = new
        self.destroy()
        ed._selected_block = None
        ed._repack_blocks()
        ed._block_changed(None, now=True)
        ed._select(new)
        new.flash()

    # ---------- 'together' / lanes ----------
    def _start_after_above(self):
        li = self.lane_info
        if li:
            self.vars["secs"].set(f"{li['above_end']:.1f}".rstrip("0").rstrip(".") or "0")

    def _redraw_timeline(self):
        from ymir.ui.editor import timeline
        if self.tl is not None and self.timeline:
            try:
                timeline.draw_timeline(self.tl, self.timeline)
            except tk.TclError:
                pass

    def set_timeline(self, info):
        self.timeline = info
        if self.tl is None:
            return
        try:
            if info and info["lanes"]:
                if not self._tl_shown:
                    self.tl.pack(fill="x", pady=(S(8), 0))
                    self._tl_shown = True
                self._redraw_timeline()
            elif self._tl_shown:
                self.tl.pack_forget()
                self._tl_shown = False
        except tk.TclError:
            pass

    def set_lane_info(self, info):
        self.lane_info = info

    def _pick_spot(self):
        from ymir.ui import spot_picker
        def picked(x, y):
            self.vars["x"].set(str(x))
            self.vars["y"].set(str(y))
            self.editor.deiconify()
            self.editor.lift()
        spot_picker.pick_screen_spot(self.editor, "Click the spot   (Esc to cancel)", picked)

    # ---------- look ----------
    def _draw_chev(self, hover):
        from ymir.ui.app import window
        if self._chev is not None:
            draw_block_icon(self._chev, "chev_right" if self.collapsed else "chev_down", 18,
                            window.App.TEXT if hover else self.DIM)

    def _draw_eye(self, hover):
        from ymir.ui.app import window
        if self._eye is not None:
            off = not self.enabled.get()
            draw_block_icon(self._eye, "eye_off", 18,
                            "#fbbf24" if off else (window.App.TEXT if hover else self.DIM))

    def _paint_enabled(self):
        from ymir.ui.app import window
        on = self.enabled.get()
        try:
            self.title_lbl.configure(
                fg=window.App.TEXT if on else window.App.SUB,
                font=(window.App.FONT, 11, "bold") if on else (window.App.FONT, 11, "bold", "overstrike"))
            self._draw_eye(False)
        except tk.TclError:
            pass

    def _edge(self):
        from ymir.ui import animation
        from ymir.ui.app import window
        try:
            if self._selected or self._dragging:
                colour = self._accent
            elif self._level == "error":
                colour = "#7f1d1d"
            elif self._hover:
                colour = animation.mix_color(self._accent, window.App.BG, 0.45)
            else:
                colour = window.App.BORDER
            self.frame.configure(highlightbackground=colour)
        except tk.TclError:
            pass

    def set_selected(self, on):
        self._selected = on
        self._paint_actions()
        self._edge()

    def set_dragging(self, on):
        self._dragging = on
        self._edge()

    def flash(self):
        """A short glow on the card's edge that fades out (after dropping / adding a block)."""
        self._flash_gen = getattr(self, "_flash_gen", 0) + 1
        self._flash_step(self._flash_gen, 0)

    def _flash_step(self, gen, n, steps=10):
        from ymir.ui import animation
        from ymir.ui.app import window
        if gen != getattr(self, "_flash_gen", 0):
            return                                  # a newer pulse took over
        try:
            if n >= steps:
                self._edge()
                return
            rest = self._accent if (self._selected or self._dragging) else window.App.BORDER
            start = animation.mix_color(self._accent, "#ffffff", 0.6)
            self.frame.configure(highlightbackground=animation.mix_color(start, rest, n / steps))
            self.frame.after(26, lambda: self._flash_step(gen, n + 1, steps))
        except tk.TclError:
            pass

    def set_depth(self, colors):
        from ymir.ui import animation
        from ymir.ui.app import window
        colors = tuple(colors)
        self.depth = len(colors)
        if colors == self.rail_colors:
            return
        for w in self._rail_widgets:
            w.destroy()
        self._rail_widgets = []
        for c in colors:
            sp = tk.Frame(self.outer, bg=window.App.BG, width=S(22))
            rl = tk.Frame(self.outer, bg=animation.mix_color(c, window.App.BG, 0.35), width=S(3))
            for w in (sp, rl):
                w.pack(side="left", fill="y", before=self.frame)
                self._rail_widgets.append(w)
        if colors:
            gap = tk.Frame(self.outer, bg=window.App.BG, width=S(12))
            gap.pack(side="left", fill="y", before=self.frame)
            self._rail_widgets.append(gap)
        self.rail_colors = colors

    def refresh_structure(self):
        """Called after every re-layout: collapse state, the + Else pill, END IF / END REPEAT."""
        try:
            if self.cmd in BLOCK_OPENERS:
                n = self.span
                self.span_lbl.configure(
                    text=f"{n} block{'s' if n != 1 else ''} hidden" if (self.collapsed and n) else "")
                self._draw_chev(False)
            if self.cmd == "if" and self.else_btn is not None:
                want = not self.has_else
                if want and not self._else_shown:
                    self.else_btn.pack(side="left", padx=(S(6), 0))
                    self._else_shown = True
                elif not want and self._else_shown:
                    self.else_btn.pack_forget()
                    self._else_shown = False
            if self.cmd == "end":
                self.title_lbl.configure(
                    text="End of " + (self.opener.label.lower() if self.opener else "block"))
                if self.opener is not None:
                    colour = self.RAIL.get(self.opener.cmd, self._accent)
                    self.title_lbl.configure(fg=colour)
                    self._badge.configure(bg=colour)
                    self._icon.configure(bg=colour)
            if self.cmd == "also" and self.opener is not None and self in self.opener.lane_rows:
                self.title_lbl.configure(text=f"Lane {self.opener.lane_rows.index(self) + 2}")
            if self.cmd == "together":
                self.title_lbl.configure(text=f"{self.label} ({1 + len(self.lane_rows)} lanes)")
        except tk.TclError:
            pass

    # ---------- spam click: CPS and click delay follow each other ----------
    def _link_click_rate(self):
        """Typing a CPS fills in the click delay (1 / CPS), typing a delay fills in the CPS."""
        busy = [False]

        def follow(src, dst, convert):
            def cb(*_):
                if busy[0]:
                    return
                busy[0] = True
                try:
                    text = self.vars[src].get().strip()
                    if not text:
                        self.vars[dst].set("")
                    else:
                        out = convert(text)
                        if out:
                            self.vars[dst].set(out)
                finally:
                    busy[0] = False
            return cb
        self.vars["cps"].trace_add("write", follow("cps", "gap", gap_from_rate))
        self.vars["gap"].trace_add("write", follow("gap", "cps", rate_from_gap))

    # ---------- reacting ----------
    def _on_click(self, _e=None):
        self.editor._select(self)

    def _changed(self):
        try:
            self.sum_lbl.configure(text=self.summary())
        except tk.TclError:
            pass
        self.refresh_thumbs()
        self.editor._block_changed(self)

    def focus_first(self):
        w = self.first_input
        if w is None and self.builder is not None:
            w = self.builder.first_entry
        if w is None:
            return
        try:
            w.focus_set()
            if isinstance(w, tk.Entry):
                w.select_range(0, "end")
        except tk.TclError:
            pass

    def destroy(self):
        self.outer.destroy()

    # ---------- reading ----------
    def values(self):
        return {k: v.get() for k, v in self.vars.items()}

    def to_line(self):
        cmd = self.cmd
        v = self.values()
        if cmd == "_comment":
            t = v.get("text", "").strip()
            return f"# {t}" if t else None
        if cmd == "_raw":
            return v.get("text", "").strip() or None
        line = block_build_line(cmd, v)
        if self.note:
            line += f"  # {self.note}"
        if not self.enabled.get():
            return "#off: " + line
        return line

    def clone(self):
        return self.editor._make_row(self.cmd, self.values(), self.note, self.enabled.get())

    def search_text(self):
        return " ".join([self.cmd, self.label] + [str(x) for x in self.values().values()]).lower()

    def pictures(self):
        """The picture file names this card looks for."""
        v = self.values()
        if self.cmd in ("imgclick", "loot", "waitgone"):
            n = normalize_image_name(v.get("img", "").strip())
            return [n] if n else []
        if self.cmd in ("if", "listen"):
            out = []
            for w in re.findall(r"find\s+(\S+)", v.get("cond", ""), re.I):
                n = normalize_image_name(w)
                if n:
                    out.append(n)
            return out
        return []

    def _convert_rec(self):
        """The 'Convert to blocks' pill of a REC card: this card becomes the separate blocks."""
        name = str(self.vars["file"].get()).strip()
        self.editor.after(10, lambda: self.editor.convert_rec(name, replace=self))

    def hint_text(self):
        cmd, v = self.cmd, self.values()
        g = lambda k: str(v.get(k, "") or "").strip()    # noqa: E731
        if cmd == "rec":
            if not g("file"):
                return "Choose a recording."
            try:
                ev = read_rec_file(rec_path(REC_PREFIX + g("file") + REC_EXT))
            except RuntimeError as e:
                return str(e)
            return f"{len(ev):,} events, {fmt_time(ev[-1][0] / 1000)} long. Plays back exactly as recorded."
        if cmd == "click" and not (g("x") and g("y")):
            return "No x / y: clicks wherever the mouse is."
        if cmd == "spamclick":
            try:
                cps = 1.0 / float(g("gap") or gap_from_rate(g("cps")))
                total = max(0, int(cps * float(g("secs"))))
            except (ValueError, ZeroDivisionError):
                return ""
            spot = "" if g("x") and g("y") else "  No x / y: clicks wherever the mouse is."
            return f"About {cps:.1f} clicks per second, around {total} clicks in total.{spot}"
        if cmd == "wait" and "-" in g("secs")[1:]:
            return "A random pause between those two numbers."
        if cmd == "listen":
            return ("Active from here to the end of the run. It checks during waits and between "
                    "blocks, and pauses the macro while its blocks run.")
        if cmd == "repeat" and not g("times"):
            return "Repeats forever, until you press Stop."
        if cmd == "imgclick" and g("secs") in ("", "0"):
            return "Looks once. Add 'look for (s)' to keep looking."
        if cmd == "spam" and not g("gap"):
            return "Taps every 0.1 s. Set a gap to change that."
        if cmd == "together" and self.timeline:
            tl = self.timeline
            pre = "" if tl["exact"] else "at least "
            return (f"{pre}{tl['total']:.1f} s long, {tl['overlap']:.1f} s of it with two or more "
                    "lanes running at once." + ("" if tl["exact"] else
                                                 "  (? = a lane with no fixed length)"))
        if cmd == "also" and self.lane_info:
            li = self.lane_info
            ov = max(0.0, min(li["above_end"], li["start"] + li["length"]) - li["start"])
            if li["start"] >= li["above_end"] - 1e-6:
                return "Starts after the lane above has finished - no overlap."
            return (f"Starts {li['start']:g} s in and overlaps the lane above for about {ov:.1f} s "
                    f"(that lane runs until about {li['above_end']:.1f} s).")
        return ""

    def diagnose(self):
        """-> (level, text); level is 'error', 'warn', 'hint' or ''."""
        cmd = self.cmd
        if self.problem:
            return "error", self.problem
        if cmd in ("else", "end", "_comment"):
            return "", ""
        if cmd == "_raw":
            return "error", "ymir does not know this line - fix it in the Script tab or remove it."
        if self.unclosed:
            return "error", f"This '{cmd}' is never closed - its 'end' is missing."
        if not self.enabled.get():
            return "hint", "Disabled - skipped when the macro runs."
        if cmd == "together":
            if 1 + len(self.lane_rows) < 2:
                return "warn", "Only one lane - press + Add lane to run something at the same time."
            return "hint", self.hint_text()
        if cmd == "also":
            try:
                t = str(self.values().get("secs", "")).strip()
                if t:
                    _macro_num(t, "seconds")
            except MacroSyntaxError as e:
                return "error", str(e)
            return "hint", self.hint_text()
        v = self.values()
        line = block_build_line(cmd, v)
        words = line.split()
        try:
            if cmd in MACRO_FUNCS:
                pass
            elif cmd == "if":
                _parse_condition(words[1:])
            elif cmd == "listen":
                cond, opts = split_listen_args(words[1:])
                _parse_condition(cond)
                _macro_num(opts.get("every", "1"), "every", 0.2)
                _macro_num(opts.get("cooldown", "5"), "cooldown")
            elif cmd == "step":
                if len(words) < 2:
                    raise MacroSyntaxError("Give this step a name.")
            elif cmd == "initial":
                pass
            elif cmd == "schedule":
                if len(words) < 2 or words[1].lower() not in ("interval", "clock"):
                    raise MacroSyntaxError("Choose interval or clock.")
                if len(words) > 2:
                    _macro_num(words[2], "hours", 0.01, 24)
            elif cmd == "repeat":
                t = str(v.get("times", "")).strip()
                if t:
                    _macro_int(t, "times", 1, 100000)
            else:
                _parse_macro_command(cmd, words[1:], line)
        except MacroSyntaxError as e:
            return "error", str(e)
        if cmd in ("discord", "discordshot", "discordembed") and not webhook_url():
            return "warn", ("Discord isn't set up - add a webhook in Settings > Discord. Until then "
                            "this block does nothing.")
        missing = [n for n in self.pictures() if not image_exists(n)]
        if missing:
            return "warn", ("Picture not found: " + ", ".join(missing)
                            + " - pick one from the list, or press Add to add it.")
        return "hint", self.hint_text()

    def refresh_note(self):
        from ymir.ui.app import window
        level, text = self.diagnose()
        self._level = level
        colour = {"error": "#f87171", "warn": "#fbbf24"}.get(level, window.App.SUB)
        try:
            self.sum_lbl.configure(text=self.summary())
            if text and level in ("error", "warn"):
                self.note_lbl.configure(text=text, fg=colour)
                if not self._note_shown:
                    self.note_lbl.pack(fill="x", pady=(S(4), 0))
                    self._note_shown = True
            elif self._note_shown:
                self.note_lbl.pack_forget()
                self._note_shown = False
            if self.panel_note is not None:
                self.panel_note.configure(text=text, fg=colour)
            self._edge()
        except tk.TclError:
            pass
        return level
