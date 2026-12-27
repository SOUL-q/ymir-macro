"""ymir: ui.editor.block_fields."""
import json
import tkinter as tk

from ymir.discord.embeds import _discord_color
from ymir.macros.files import list_rec_macros
from ymir.macros.syntax import MacroSyntaxError
from ymir.state import LOOT_KINDS, LOOT_KIND_NOTES
from ymir.ui.editor.block_data import (
    BLOCK_COLOR_NAMES, BLOCK_DIR_NOTES, BLOCK_FIELDS, BLOCK_KEY_CHOICES, BLOCK_KEY_NOTES,
    BLOCK_PRESETS, SCHEDULE_NOTES)
from ymir.ui.scaling import S, ScaledCanvas


class BlockFieldsMixin:
    """Part of _MacroBlockRow."""

    def _build_fields(self, bg, accent):
        from ymir.ui.app import window
        from ymir.ui.editor import autocomplete
        from ymir.ui.editor import conditions
        from ymir.ui.editor import field_dropdown
        cmd, ed = self.cmd, self.editor
        focus = lambda: ed._select(self)    # noqa: E731
        if cmd == "if":
            self.builder = conditions.ConditionBuilder(self.fields, self.vars["cond"], ed, accent, bg,
                                            on_change=self._changed, on_focus=focus)
            self.builder.pack(anchor="w")
            return
        if cmd == "listen":
            self.builder = conditions.ConditionBuilder(self.fields, self.vars["cond"], ed, accent, bg,
                                            on_change=self._changed, on_focus=focus)
            self.builder.pack(side="top", anchor="w", pady=(0, S(6)))
        if cmd == "reel":
            self._build_reel_fields(bg)
            return
        rich = cmd == "discordembed" and bool(self.vars["json"].get())
        if rich:
            self._build_embed_preview(bg)
        pair = None                         # one line shared by x + y (or dx + dy)
        for key, caption, kind, width in BLOCK_FIELDS.get(cmd, []):
            if kind == "hidden" or (rich and kind != "toggle"):
                continue
            var = self.vars[key]
            if key in ("x", "dx"):
                pair = tk.Frame(self.fields, bg=bg)
                pair.pack(side="top", fill="x")
            box = tk.Frame(pair if key in ("x", "y", "dx", "dy") else self.fields, bg=bg)
            tk.Label(box, text=caption, font=(window.App.FONT, 8), fg=window.App.SUB, bg=bg, anchor="w").pack(
                fill="x")
            if (cmd, key) in BLOCK_PRESETS:
                dd = field_dropdown.FieldDropdown(box, var, BLOCK_PRESETS[cmd, key], ed, accent,
                                   width=min(width, 20), editable=True, on_focus=focus)
                dd.pack(anchor="w")
                w = dd.field
            elif kind == "sched":
                dd = field_dropdown.FieldDropdown(box, var, ("interval", "clock"), ed, accent, width=width,
                                   editable=False, notes=SCHEDULE_NOTES, on_focus=focus)
                dd.pack(anchor="w")
                w = dd
            elif kind in ("key", "dir"):
                dd = field_dropdown.FieldDropdown(
                    box, var, BLOCK_KEY_CHOICES if kind == "key" else ("left", "right", "a", "d"),
                    ed, accent, width=width, editable=True,
                    notes=BLOCK_KEY_NOTES if kind == "key" else BLOCK_DIR_NOTES, on_focus=focus)
                dd.pack(anchor="w")
                w = dd.field
            elif kind == "btn":
                dd = field_dropdown.FieldDropdown(box, var, ("left", "right"), ed, accent, width=width,
                                   editable=False, on_focus=focus)
                dd.pack(anchor="w")
                w = dd
            elif kind == "img":
                ac = autocomplete.ImageAutocomplete(box, var, ed, accent, bg, width=min(width, 20),
                                       on_change=self._changed, on_focus=focus)
                ac.pack()
                w = ac.entry
            elif kind == "rec":
                dd = field_dropdown.FieldDropdown(box, var, [n for _k, n, _f in list_rec_macros()], ed, accent,
                                   width=width, editable=True, on_focus=focus)
                dd.pack(anchor="w")
                w = dd.field
            elif kind == "lootkind":
                dd = field_dropdown.FieldDropdown(box, var, LOOT_KINDS, ed, accent, width=width, editable=False,
                                   notes=LOOT_KIND_NOTES, on_focus=focus)
                dd.pack(anchor="w")
                w = dd
            elif kind == "mode":
                w = self._mode_toggle(box, var)
                w.pack(anchor="w")
            elif kind == "toggle":
                w = self._toggle_pill(box, var, "Mention me")
                w.pack(anchor="w")
            elif kind == "color":
                dd = field_dropdown.FieldDropdown(box, var, BLOCK_COLOR_NAMES, ed, accent, width=width,
                                   editable=True, on_focus=focus)
                dd.pack(anchor="w")
                w = dd.field
            elif kind == "text":
                w = self._wrap_text(box, var, italic=(cmd == "_comment"),
                                    tone="#9aa6bd" if cmd == "_comment" else None)
                w.pack(fill="x")
            else:
                w = self._entry(box, var, width, True)
                w.pack(anchor="w", ipady=S(4))
            if self.first_input is None and cmd != "listen":
                self.first_input = w
            if key in ("x", "y", "dx", "dy"):
                box.pack(side="left", anchor="n", padx=(0, S(10)), pady=(0, S(10)))
            else:
                box.pack(side="top", fill="x", pady=(0, S(10)))
        buttons = tk.Frame(self.fields, bg=bg)
        buttons.pack(side="top", fill="x")
        if cmd == "discordembed":
            self._pill(buttons, "Edit design" if rich else "Open builder",
                       self._open_builder).pack(side="left", padx=(0, S(6)))
        if cmd in ("discord", "discordshot", "discordembed"):
            self._pill(buttons, "Send test", self._send_test).pack(side="left")
        if cmd in ("click", "move", "spamclick"):
            self._pill(buttons, "Pick spot", self._pick_spot).pack(side="left")
        if cmd == "rec":
            self._pill(buttons, "Convert to blocks", self._convert_rec).pack(side="left")
        if cmd == "also":
            self._pill(buttons, "With the lane above",
                       lambda: self.vars["secs"].set("0")).pack(side="left", padx=(0, S(6)))
            self._pill(buttons, "After the lane above", self._start_after_above).pack(side="left")
        if cmd == "together":
            self.tl = ScaledCanvas(self.extra, height=40, bg=bg, highlightthickness=0, bd=0)
            self.tl.bind("<Configure>", lambda _e: self._redraw_timeline())

    # ---------- reel ----------
    def _build_reel_fields(self, bg):
        """Area as a 2 x 2 grid; each key=value option of the script line gets its own box."""
        from ymir.ui.app import window
        def label(parent, text, size=8, colour=window.App.SUB):
            return tk.Label(parent, text=text, font=(window.App.FONT, size), fg=colour, bg=bg,
                            anchor="w", justify="left", wraplength=S(300))

        def grid(parent, cells, columns):
            table = tk.Frame(parent, bg=bg)
            table.pack(fill="x")
            for n in range(columns):
                table.columnconfigure(n, weight=1, uniform="reel")
            for n, (caption, var) in enumerate(cells):
                box = tk.Frame(table, bg=bg)
                box.grid(row=n // columns, column=n % columns, sticky="ew",
                         padx=(0 if n % columns == 0 else S(8), 0), pady=(0, S(8)))
                label(box, caption).pack(fill="x")
                entry = self._entry(box, var, 8, True)
                entry.pack(fill="x", ipady=S(4))
                if self.first_input is None:
                    self.first_input = entry

        def option(key):
            """A box bound to one key=value inside the options text (empty = not written)."""
            now = next((t.partition("=")[2] for t in self.vars["opts"].get().split()
                        if t.partition("=")[0].lower() == key), "")
            var = tk.StringVar(value=now)

            def write(*_a):
                new = "".join(var.get().split())
                words, done = [], False
                for t in self.vars["opts"].get().split():
                    if t.partition("=")[0].lower() != key:
                        words.append(t)
                    elif new and not done:
                        words.append(f"{key}={new}")
                        done = True
                if new and not done:
                    words.append(f"{key}={new}")
                self.vars["opts"].set(" ".join(words))
            var.trace_add("write", write)
            return var

        def heading(text, note):
            label(self.fields, text, 10, window.App.TEXT).pack(fill="x", pady=(S(4), 0))
            label(self.fields, note).pack(fill="x", pady=(0, S(6)))

        heading("Reel area", "Percent of the screen. Leave all four empty for the default area.")
        grid(self.fields, [(c, self.vars[k]) for k, c in
                           (("x", "Left"), ("y", "Top"), ("w", "Width"), ("h", "Height"))], 2)
        heading("Timing", "In seconds. Fisch macros use the Macro tab's values; clearing Cast hold here still turns casting off.")
        grid(self.fields, [("Cast hold", option("cast")), ("Give up after", option("wait")),
                           ("Shake every", option("shake"))], 3)

        head = label(self.fields, "", 10, window.App.TEXT)
        head.configure(cursor="hand2")
        head.pack(fill="x", pady=(S(4), S(6)))
        more = tk.Frame(self.fields, bg=bg)
        label(more, "Colours as #rrggbb. Empty uses the default.").pack(fill="x", pady=(0, S(6)))
        grid(more, [("Fish colour", option("fish")), ("Bar colour", option("bar")),
                    ("Tolerance", option("tol"))], 3)

        def show(opened):
            self.reel_colours_open = opened
            head.configure(text="Colour matching  " + ("\u25b4" if opened else "\u25be"))
            if opened:
                more.pack(fill="x", after=head)
            else:
                more.pack_forget()
        head.bind("<Button-1>", lambda _e: show(not self.reel_colours_open))
        show(getattr(self, "reel_colours_open", False))

    # ---------- embeds ----------
    def embed_spec(self):
        """This card's embed as a builder spec (simple title / text / colour cards too)."""
        v = self.values()
        if v.get("json"):
            try:
                return dict(json.loads(v["json"]))
            except (ValueError, TypeError):
                return {}
        return {"title": v.get("title", ""), "description": v.get("desc", ""),
                "color": v.get("color", "") or "blue", "timestamp": True}

    def _build_embed_preview(self, bg):
        from ymir.ui.app import window
        spec = self.embed_spec()
        try:
            colour = "#%06x" % _discord_color(spec.get("color") or "blue")
        except MacroSyntaxError:
            colour = "#3b82f6"
        box = tk.Frame(self.fields, bg="#2b2d31")
        box.pack(side="top", anchor="w", fill="x", pady=(0, S(6)))
        tk.Frame(box, bg=colour, width=S(4)).pack(side="left", fill="y")
        col = tk.Frame(box, bg="#2b2d31")
        col.pack(side="left", fill="x", expand=True, padx=S(10), pady=S(6))
        title = spec.get("title") or spec.get("author") or "Embed"
        extras = [f"{len(spec.get('fields', []))} field(s)"] if spec.get("fields") else []
        extras += [k for k in ("thumbnail", "image", "screenshot", "footer") if spec.get(k)]
        for text, fg, font in ((title[:70], "#f2f3f5", (window.App.FONT, 10, "bold")),
                               (" ".join(spec.get("description", "").split())[:90], "#b5bac1", (window.App.FONT, 9)),
                               (", ".join(extras), "#949ba4", (window.App.FONT, 8))):
            if text:
                lbl = tk.Label(col, text=text, fg=fg, bg="#2b2d31", font=font, anchor="w", justify="left")
                lbl.pack(fill="x")
                lbl.configure(wraplength=S(260))
                lbl.bind("<Button-1>", lambda _e: self._open_builder())

    def _open_builder(self):
        from ymir.ui import embed_builder
        embed_builder.EmbedBuilderWindow(self.editor, self.embed_spec(), self._apply_embed)
