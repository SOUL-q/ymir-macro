"""ymir: ui.editor.block_panel."""
from tkinter import messagebox, ttk
import re
import tkinter as tk

from ymir.macros.files import (
    MACRO_CALL_RE, MACRO_FUNCS, MACRO_HEADER_RE, MACRO_INDENT, MACRO_MAX_LANES, list_rec_macros)
from ymir.ui.editor.block_data import (
    BLOCK_ALIASES, BLOCK_FIELDS, BLOCK_NEW, BLOCK_OPENERS, BLOCK_SIMPLE_OFFABLE,
    block_parse_args, block_split_note)
from ymir.ui.editor.block_icons import block_icon_button
from ymir.ui.editor.block_row import _MacroBlockRow
from ymir.ui.scaling import S, ScaledCanvas


class BlockPanelMixin:
    """Part of MacroEditorWindow."""

    def _build_block_panel(self):
        """The Blocks tab: tool row on top, the card list below."""
        from ymir.ui.app import window
        bw = self._block_wrap
        self._blocks = []
        self._drag_data = {}
        self._picker_win = None
        self._selected_block = None
        self._loading = False
        self._hist, self._hist_i = [], -1
        self._hist_job = None
        self._val_job = None
        self._floating = None
        self.bind("<Button-1>", self._close_floating, add="+")

        top = tk.Frame(bw, bg=window.App.BG)
        top.pack(side="top", fill="x", pady=(0, S(8)))
        add_btn = tk.Label(top, text="+  Add block", font=(window.App.FONT, 9, "bold"),
                           fg=window.App.ACCENT_TEXT, bg=window.App.ACCENT_BG, padx=S(14), pady=S(6), cursor="hand2")
        add_btn.pack(side="left")
        add_btn.bind("<Button-1>", lambda _e: self._show_picker())
        add_btn.bind("<Enter>", lambda _e: add_btn.configure(bg=window.App.ACCENT_BG_HOVER))
        add_btn.bind("<Leave>", lambda _e: add_btn.configure(bg=window.App.ACCENT_BG))
        self._add_action_btn = add_btn
        self._undo_btn = block_icon_button(top, "undo", 20, window.App.SUB, window.App.TEXT, window.App.BG,
                                           self._undo_blocks)
        self._undo_btn.pack(side="left", padx=(S(14), 0))
        self._redo_btn = block_icon_button(top, "redo", 20, window.App.SUB, window.App.TEXT, window.App.BG,
                                           self._redo_blocks)
        self._redo_btn.pack(side="left", padx=(S(8), 0))
        self._count_lbl = tk.Label(top, text="", font=(window.App.FONT, 9), fg=window.App.SUB, bg=window.App.BG)
        self._count_lbl.pack(side="left", padx=(S(14), 0))

        self._block_search_v = tk.StringVar()
        se = tk.Entry(top, textvariable=self._block_search_v, font=(window.App.FONT, 9),
                      bg=window.App.LOGBG, fg=window.App.TEXT, insertbackground=window.App.TEXT,
                      relief="flat", highlightthickness=1, highlightbackground=window.App.BORDER,
                      highlightcolor=window.App.ACCENT, width=20)
        se.pack(side="right", ipady=S(5))
        tk.Label(top, text="find", font=(window.App.FONT, 8), fg=window.App.SUB, bg=window.App.BG).pack(
            side="right", padx=(0, S(6)))
        self._block_search_v.trace_add("write", lambda *_: self._repack_blocks())

        main = tk.Frame(bw, bg=window.App.BG)
        main.pack(side="top", fill="both", expand=True)
        # the side window: block library, or the settings of the selected block
        self._side = tk.Frame(main, bg=window.App.CARD, width=S(350), highlightthickness=1,
                              highlightbackground=window.App.BORDER)
        self._side.pack(side="right", fill="y", padx=(S(10), 0))
        self._side.pack_propagate(False)
        self._side_key, self._side_row, self._side_canvas = None, None, None
        self._lib_open, self._lib_target = False, (None, None)
        self._slots = {}
        list_host = tk.Frame(main, bg=window.App.BG, highlightthickness=1,
                             highlightbackground=window.App.BORDER)
        list_host.pack(fill="both", expand=True)
        self._block_canvas = tk.Canvas(list_host, bg=window.App.BG, highlightthickness=0, bd=0,
                                       yscrollincrement=28)
        vsb = ttk.Scrollbar(list_host, orient="vertical", command=self._block_canvas.yview)
        self._block_canvas.configure(yscrollcommand=vsb.set)
        vsb.pack(side="right", fill="y")
        self._block_canvas.pack(side="left", fill="both", expand=True)
        self._block_inner = tk.Frame(self._block_canvas, bg=window.App.BG)
        self._block_canvas_win = self._block_canvas.create_window(
            (0, 0), window=self._block_inner, anchor="nw")
        self._block_inner.bind("<Configure>", self._on_block_inner_configure)
        self._block_canvas.bind("<Configure>", self._on_block_canvas_configure)
        self._block_canvas.bind("<Button-1>", lambda _e: self._select(None))
        self._drop_line = tk.Frame(self._block_inner, bg=window.App.ACCENT, height=S(3))

        self._empty = tk.Frame(self._block_inner, bg=window.App.BG)
        tk.Label(self._empty, text="No blocks yet", font=(window.App.FONT, 12, "bold"), fg=window.App.TEXT,
                 bg=window.App.BG).pack(pady=(0, S(4)))
        tk.Label(self._empty, text="Pick a block in the side window, or press the + below.",
                 font=(window.App.FONT, 9), fg=window.App.SUB, bg=window.App.BG, wraplength=S(420)).pack()

        # keyboard + wheel (the wheel has to be caught on the window: the cards are full of
        # entries that would swallow it)
        self.bind("<Control-z>", lambda _e: self._key_history(-1))
        self.bind("<Control-y>", lambda _e: self._key_history(1))
        self.bind("<Control-Z>", lambda _e: self._key_history(1))
        self.bind("<Control-d>", lambda _e: self._key_act("dup"))
        self.bind("<Delete>", lambda _e: self._key_act("del"))
        self.bind("<Alt-Up>", lambda _e: self._key_act("up"))
        self.bind("<Alt-Down>", lambda _e: self._key_act("down"))
        self.bind("<MouseWheel>", self._wheel, add="+")
        self.bind("<Button-4>", lambda e: self._wheel(e, -1), add="+")
        self.bind("<Button-5>", lambda e: self._wheel(e, 1), add="+")

    def _open_floating(self, obj):
        """Only one dropdown list is open at a time."""
        old = getattr(self, "_floating", None)
        if old is not None and old is not obj:
            try:
                old.close()
            except tk.TclError:
                pass
        self._floating = obj

    def _close_floating(self, e=None):
        """A click anywhere else closes the open dropdown list."""
        f = getattr(self, "_floating", None)
        if f is None:
            return
        if e is not None and str(e.widget).startswith(str(f)):
            return
        try:
            f.close()
        except tk.TclError:
            pass
        self._floating = None

    def _on_block_inner_configure(self, _e=None):
        cv = self._block_canvas
        self._block_inner.update_idletasks()    # an off-screen list doesn't resize by itself
        need = self._block_inner.winfo_reqheight()
        cv.configure(scrollregion=(0, 0, 1, max(need, cv.winfo_height())))
        if need <= cv.winfo_height():          # everything fits: never stay scrolled past it
            cv.yview_moveto(0)

    def _on_block_canvas_configure(self, e):
        self._block_canvas.itemconfigure(self._block_canvas_win, width=e.width)
        self._on_block_inner_configure()

    def _wheel(self, e, direction=None):
        """Scroll the card list when the mouse is over it."""
        if getattr(self, "_active_tab", "") != "blocks":
            return None
        try:
            w = self.winfo_containing(e.x_root, e.y_root)
        except (KeyError, tk.TclError):
            w = None
        d = direction if direction is not None else (-1 if e.delta > 0 else 1)
        for cv in (self._block_canvas, self._side_canvas):
            if w is not None and cv is not None and str(w).startswith(str(cv)):
                if cv.yview() != (0.0, 1.0):
                    cv.yview_scroll(d * 2, "units")
        return None

    def _typing(self):
        try:
            w = self.focus_get()
        except (KeyError, tk.TclError):
            return False
        return isinstance(w, (tk.Entry, tk.Text, ttk.Entry, ttk.Combobox))

    def _key_act(self, what):
        if self._active_tab != "blocks" or self._typing():
            return
        row = self._selected_block
        if row is None or row not in self._blocks:
            return
        if what == "dup":
            self._duplicate(row)
        elif what == "del":
            self._remove_block(row)
        elif what == "up":
            self._move(row, -1)
        elif what == "down":
            self._move(row, 1)

    def _key_history(self, d):
        if self._active_tab != "blocks":
            return
        try:
            if isinstance(self.focus_get(), tk.Text):
                return
        except (KeyError, tk.TclError):
            pass
        (self._redo_blocks if d > 0 else self._undo_blocks)()

    # ===== text <-> cards =====
    def _text_to_lines(self):
        """The script text without its header lines (name / type / author / description /
        version are owned by the boxes on top and kept by _flush_blocks_to_text)."""
        out = []
        for line in self.text.get("1.0", "end-1c").splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            m = MACRO_HEADER_RE.match(stripped)
            if m and m.group(1).lower() in ("name", "type", "author", "description", "version", "tag"):
                continue
            out.append(stripped)
        return out

    def _make_row(self, cmd, values=None, note="", enabled=True):
        return _MacroBlockRow(self, cmd, values, note, enabled)

    def _lines_to_rows(self, lines):
        """Script lines -> cards (not shown yet). Nothing is lost: a line ymir does not know
        becomes an 'Unknown line' card that keeps its text."""
        rows = []
        for raw in lines:
            text = raw.strip()
            if not text:
                continue
            enabled = True
            m = re.match(r"^#off:\s*(.*)$", text, re.I)
            if m and m.group(1).strip():
                inner = m.group(1).strip()
                body, note = block_split_note(inner)
                word = (body.split() or [""])[0].lower().rstrip("()")
                word = BLOCK_ALIASES.get(word, word)
                if word in BLOCK_SIMPLE_OFFABLE:
                    text, enabled = inner, False
            if text.startswith("#") or text.startswith("//"):
                rows.append(self._make_row("_comment", {"text": text.lstrip("#/ ").strip()}))
                continue
            body, note = block_split_note(text)
            if not body:
                continue
            call = MACRO_CALL_RE.match(body)
            if call:
                cmd, rest = call.group(1).lower(), ""
            else:
                parts = body.split(None, 1)
                cmd = parts[0].lower().rstrip("()")
                rest = parts[1] if len(parts) > 1 else ""
            cmd = BLOCK_ALIASES.get(cmd, cmd)
            known = (cmd in BLOCK_FIELDS and not cmd.startswith("_")) or cmd in MACRO_FUNCS \
                or cmd in ("else", "end")
            if not known or (cmd in ("else", "end") and rest.strip()):
                rows.append(self._make_row("_raw", {"text": text}))
                continue
            rows.append(self._make_row(cmd, block_parse_args(cmd, rest), note, enabled))
        return rows

    def _clear_rows(self):
        for b in self._blocks:
            try:
                b.destroy()
            except tk.TclError:
                pass
        self._blocks = []
        self._selected_block = None

    def _populate_blocks(self):
        self._close_picker()
        self._loading = True
        try:
            self._clear_rows()
            self._blocks = self._lines_to_rows(self._text_to_lines())
            self._repack_blocks()
        finally:
            self._loading = False
        self._hist, self._hist_i = [self._snapshot()], 0
        self._validate_all()

    def _snapshot(self):
        out = []
        for b in self._blocks:
            line = b.to_line()
            if line is not None:
                out.append(line)
        return out

    def _flush_blocks_to_text(self):
        """Cards -> the script text (indented by if / else / repeat), keeping the header lines."""
        lines, level = [], 0
        for b in self._blocks:
            line = b.to_line()
            if line is None:
                continue
            if b.cmd in ("else", "end", "also"):
                level = max(0, level - 1)
            lines.append(MACRO_INDENT * level + line)
            if b.cmd in ("step", "if", "else", "repeat", "initial", "listen", "together", "also", "schedule"):
                level += 1
        new_body = "\n".join(lines) + ("\n" if lines else "")
        old = self.text.get("1.0", "end-1c")
        header_lines = []
        for line in old.splitlines():
            stripped = line.strip()
            m = MACRO_HEADER_RE.match(stripped)
            if m and m.group(1).lower() in ("author", "description", "version"):
                header_lines.append(stripped)
        prefix = "\n".join(header_lines) + ("\n" if header_lines else "")
        self.text.edit_separator()
        self.text.delete("1.0", "end")
        self.text.insert("1.0", prefix + new_body)
        self.text.edit_separator()
        self.text.edit_modified(True)

    # ===== layout: nesting, collapsing, searching =====
    def _repack_blocks(self):
        self._drop_line.pack_forget()
        self._empty.pack_forget()
        for b in self._blocks:
            b.outer.pack_forget()
        for slot in self._slots.values():
            slot.pack_forget()
        q = self._block_search_v.get().lower().strip()
        stack, used = [], set()
        rail = lambda o: _MacroBlockRow.RAIL.get(o.cmd, "#94a3b8")    # noqa: E731
        if not self._blocks:
            self._empty.pack(fill="x", pady=(S(46), S(14)))
        for i, b in enumerate(self._blocks):
            b.problem = ""
            b.unclosed = False
            b.opener = None
            b.in_lane = any(o.cmd == "together" for o in stack)
            cmd = b.cmd
            slot_owners = None          # the containers a "+" slot above this card sits in
            if cmd in BLOCK_OPENERS:
                rails = list(stack)
                hidden = any(o.collapsed for o in stack)
                b.has_else = False
                b.lane_rows = []
                b.open_index = i
                b.span = 0
                stack.append(b)
            elif cmd in ("else", "also"):
                want = "if" if cmd == "else" else "together"
                top = stack[-1] if stack else None
                if top is not None and top.cmd == want and not (cmd == "else" and top.has_else):
                    b.opener = top
                    if cmd == "else":
                        top.has_else = True
                    else:
                        top.lane_rows.append(b)
                    rails = stack[:-1]
                    hidden = any(o.collapsed for o in stack)
                    slot_owners = list(stack)
                else:
                    if cmd == "else" and top is not None and top.cmd == "if":
                        b.problem = "This 'if' already has an 'else' - remove this one."
                    else:
                        b.problem = f"This '{cmd}' has no '{want}' above it - remove it."
                    rails = list(stack)
                    hidden = False
            elif cmd == "end":
                if stack:
                    slot_owners = list(stack)
                    op = stack.pop()
                    b.opener = op
                    op.span = i - op.open_index - 1
                    rails = list(stack)
                    hidden = any(o.collapsed for o in stack)
                else:
                    b.problem = "This 'end' has no block to close above it - remove it."
                    rails = []
                    hidden = False
            else:
                rails = list(stack)
                hidden = any(o.collapsed for o in stack)
            if slot_owners and not q and not any(o.collapsed for o in slot_owners):
                prev = self._blocks[i - 1]
                self._pack_slot(b, [rail(o) for o in slot_owners],
                                prev.cmd in BLOCK_OPENERS + ("else", "also"), slot_owners[-1])
                used.add(b)
            b.set_depth([rail(o) for o in rails])
            b.refresh_structure()
            show = (not hidden) or bool(q)
            if q and q not in b.search_text():
                show = False
            if show:
                b.outer.pack(side="top", fill="x", padx=(S(6), S(6)))
        for o in stack:
            o.unclosed = True
        if not q:
            self._pack_slot(None, [], not self._blocks, None)
            used.add(None)
        for key in [k for k in self._slots if k not in used]:
            self._slots.pop(key).destroy()
        self._on_block_inner_configure()
        self._sync_side()

    # ----- the "+" blocks -----
    def _pack_slot(self, before, colors, empty, owner):
        """A dashed '+' block: click it to add a block right above `before` (None = at the end)."""
        key_look = (tuple(colors), empty, owner.cmd if owner else "")
        slot = self._slots.get(before)
        if slot is None or slot.look != key_look:
            if slot is not None:
                slot.destroy()
            slot = self._slots[before] = self._make_slot(before, colors, empty, owner)
            slot.look = key_look
        slot.pack(side="top", fill="x", padx=(S(6), S(6)))

    def _make_slot(self, before, colors, empty, owner):
        from ymir.ui import animation
        from ymir.ui.app import window
        outer = tk.Frame(self._block_inner, bg=window.App.BG)
        for c in colors:
            tk.Frame(outer, bg=window.App.BG, width=S(22)).pack(side="left", fill="y")
            tk.Frame(outer, bg=animation.mix_color(c, window.App.BG, 0.35), width=S(3)).pack(side="left", fill="y")
        if colors:
            tk.Frame(outer, bg=window.App.BG, width=S(12)).pack(side="left", fill="y")
        accent = colors[-1] if colors else window.App.ACCENT
        cv = ScaledCanvas(outer, height=56 if empty else 34, width=60, bg=window.App.BG,
                       highlightthickness=0, bd=0, cursor="hand2")
        cv.pack(side="left", fill="x", expand=True, pady=S(3))
        if owner is None:
            text = "Add a block" if before is None else "Add a block here"
        else:
            name = {"initial": "Initial", "step": "Step", "if": "If", "repeat": "Repeat", "listen": "Listener",
                    "together": "lane"}.get(owner.cmd, "block")
            text = f"Add a block inside this {name}" if empty else "Add block"
        outer.hot = False

        def draw(_e=None):
            w, h = cv.winfo_width(), cv.winfo_height()
            cv.delete("all")
            active = self._lib_open and self._lib_target[1] is before and before is not None
            lit = outer.hot or active
            cv.create_rectangle(1, 1, w - 2, h - 2, dash=() if lit else (5, 4),
                                outline=accent if lit else animation.mix_color(accent, window.App.BG, 0.5),
                                fill=animation.mix_color(accent, window.App.BG, 0.86 if lit else 0.95))
            mid, cx = h / 2, 24
            cv.create_oval(cx - 11, mid - 11, cx + 11, mid + 11, outline="",
                           fill=accent if lit else animation.mix_color(accent, window.App.BG, 0.45))
            for pts in ((cx - 5, mid, cx + 5, mid), (cx, mid - 5, cx, mid + 5)):
                cv.create_line(*pts, fill=window.App.BG, width=2, capstyle="round")
            cv.create_text(44, mid, text=text, anchor="w", font=(window.App.FONT, 9, "bold"),
                           fill=window.App.TEXT if lit else window.App.SUB)

        def hover(on):
            outer.hot = on
            draw()
        cv.bind("<Configure>", draw)
        cv.bind("<Enter>", lambda _e: hover(True))
        cv.bind("<Leave>", lambda _e: hover(False))
        cv.bind("<Button-1>", lambda _e: self._show_library(before=before))
        outer.redraw = draw
        return outer

    def _toggle_collapse(self, row):
        row.collapsed = not row.collapsed
        self._repack_blocks()

    def _group(self, row):
        """The cards that move / copy / go away together with `row`: just itself, or an if /
        repeat with everything down to its 'end'."""
        if row.cmd not in BLOCK_OPENERS or row not in self._blocks:
            return [row]
        i = self._blocks.index(row)
        depth, out = 0, []
        for b in self._blocks[i:]:
            out.append(b)
            if b.cmd in BLOCK_OPENERS:
                depth += 1
            elif b.cmd == "end":
                depth -= 1
                if depth == 0:
                    break
        return out

    def _opener_index(self, end_idx):
        depth = 0
        for j in range(end_idx, -1, -1):
            c = self._blocks[j].cmd
            if c == "end":
                depth += 1
            elif c in BLOCK_OPENERS:
                depth -= 1
                if depth == 0:
                    return j
        return end_idx

    # ===== selecting / editing the list =====
    def _select(self, row):
        old = self._selected_block
        if old is row and not self._lib_open:
            return
        self._lib_open, self._lib_target = False, (None, None)
        self._selected_block = row
        if old is not None:
            old.set_selected(False)
        if row is not None:
            row.set_selected(True)
        self._sync_side()
        for slot in self._slots.values():
            slot.redraw()

    def _scroll_to(self, row):
        try:
            self._block_canvas.update_idletasks()
            y = row.outer.winfo_y()
            h = row.outer.winfo_height()
            top = self._block_canvas.canvasy(0)
            bottom = top + self._block_canvas.winfo_height()
            total = max(1, self._block_inner.winfo_reqheight())
            if y < top or y + h > bottom:
                self._block_canvas.yview_moveto(max(0.0, (y - 30) / total))
        except tk.TclError:
            pass

    def _add_block_row(self, cmd, rest="", index=None):
        """Kept for older callers: add one card (at the end, or at `index`)."""
        row = self._make_row(cmd, block_parse_args(cmd, rest))
        if index is None:
            self._blocks.append(row)
        else:
            self._blocks.insert(index, row)
        self._repack_blocks()
        self._block_changed(None, now=True)
        return row

    def _insert_rows(self, index, rows, select=None):
        self._blocks[index:index] = rows
        self._repack_blocks()
        self._block_changed(None, now=True)
        if select is not None:
            self._select(select)
            self._scroll_to(select)
            select.focus_first()
            select.flash()

    def _insert_new(self, cmd, anchor=None, index=None, values=None):
        """Add a block after `anchor` (default: the selected card, else the end). After an
        if / repeat / else card that means inside it."""
        if index is None and (anchor is None or anchor not in self._blocks):
            anchor = self._selected_block if self._selected_block in self._blocks else None
        if index is None and anchor is not None and anchor.collapsed:
            anchor.collapsed = False
        if index is not None:
            idx = index
        else:
            idx = self._blocks.index(anchor) + 1 if anchor is not None else len(self._blocks)
        if values is None and cmd == "rec":                 # start with the first recording
            names = [n for _k, n, _f in list_rec_macros()]
            values = {"file": names[0] if names else ""}
        first = self._make_row(cmd, dict(values if values is not None else BLOCK_NEW.get(cmd, {})))
        rows = [first]
        if cmd == "together":                   # two lanes to start with
            rows.append(self._make_row("also", dict(BLOCK_NEW["also"])))
        if cmd in BLOCK_OPENERS:
            rows.append(self._make_row("end"))
        self._insert_rows(idx, rows, select=first)

    def _add_lane(self, row):
        """The '+ Add lane' pill of a together card: another lane, right before its 'end'."""
        grp = self._group(row)
        if row.cmd != "together" or len(grp) < 2:
            return
        if 1 + len(row.lane_rows) >= MACRO_MAX_LANES:
            self.say(f"A together block can run at most {MACRO_MAX_LANES} lanes at once.", warn=True)
            return
        new = self._make_row("also", dict(BLOCK_NEW["also"]))
        self._insert_rows(self._blocks.index(grp[-1]), [new], select=new)

    def _add_else(self, row):
        """The '+ Else' pill of an if card: an else right before the if's 'end'."""
        grp = self._group(row)
        if row.cmd != "if" or len(grp) < 2 or row.has_else:
            return
        idx = self._blocks.index(grp[-1])
        new = self._make_row("else")
        self._insert_rows(idx, [new], select=new)

    def _remove_block(self, row):
        if row.cmd == "end" or row not in self._blocks:
            return
        grp = self._group(row)
        inside = len(grp) - 2
        if row.cmd in BLOCK_OPENERS and inside > 0:
            if not messagebox.askyesno(
                    "ymir", f"Remove this {row.cmd} and the {inside} block(s) inside it?",
                    parent=self):
                return
        for g in grp:
            if g in self._blocks:
                self._blocks.remove(g)
            g.destroy()
        if self._selected_block in grp:
            self._selected_block = None
        self._repack_blocks()
        self._block_changed(None, now=True)

    def _duplicate(self, row):
        if row.cmd in ("else", "end") or row not in self._blocks:
            return
        grp = self._group(row)
        copies = [g.clone() for g in grp]
        idx = self._blocks.index(grp[-1]) + 1
        self._insert_rows(idx, copies, select=copies[0])

    def _move(self, row, d):
        """Move a card (an if / repeat with its insides) one step up or down."""
        if row.cmd in ("else", "end") or row not in self._blocks:
            return
        grp = self._group(row)
        i0 = self._blocks.index(grp[0])
        i1 = i0 + len(grp)
        rest = [b for b in self._blocks if b not in grp]
        if d < 0:
            if i0 == 0:
                return
            prev = self._blocks[i0 - 1]
            dest = self._opener_index(i0 - 1) if prev.cmd == "end" else i0 - 1
        else:
            if i1 >= len(self._blocks):
                return
            nxt = self._blocks[i1]
            end_idx = self._blocks.index(self._group(nxt)[-1]) if nxt.cmd in BLOCK_OPENERS else i1
            dest = end_idx + 1 - len(grp)
        rest[dest:dest] = grp
        self._blocks = rest
        self._repack_blocks()
        self._block_changed(None, now=True)
        self._scroll_to(row)

    # ===== history (undo / redo) and checking =====
    def _block_changed(self, row=None, now=False):
        """Called by every card when something in it changed."""
        if self._loading:
            return
        try:
            self.text.edit_modified(True)
        except tk.TclError:
            return
        for name in ("_hist_job", "_val_job"):
            job = getattr(self, name, None)
            if job:
                try:
                    self.after_cancel(job)
                except tk.TclError:
                    pass
                setattr(self, name, None)
        if now:
            self._push_history()
            self._validate_all()
        else:
            self._hist_job = self.after(700, self._push_history)
            self._val_job = self.after(220, self._validate_all)

    def _push_history(self):
        self._hist_job = None
        try:
            snap = self._snapshot()
        except tk.TclError:
            return
        if self._hist and self._hist[self._hist_i] == snap:
            return
        del self._hist[self._hist_i + 1:]
        self._hist.append(snap)
        if len(self._hist) > 200:
            del self._hist[0]
        self._hist_i = len(self._hist) - 1

    def _restore(self, lines):
        self._loading = True
        try:
            self._clear_rows()
            self._blocks = self._lines_to_rows(lines)
            self._repack_blocks()
        finally:
            self._loading = False
        try:
            self.text.edit_modified(True)
        except tk.TclError:
            return
        self._validate_all()

    def _undo_blocks(self):
        if self._hist_job:                      # an edit that is still waiting: keep it
            self._push_history()
        if self._hist_i > 0:
            self._hist_i -= 1
            self._restore(self._hist[self._hist_i])
            self.say("Undone.", good=True)

    def _redo_blocks(self):
        if self._hist_i < len(self._hist) - 1:
            self._hist_i += 1
            self._restore(self._hist[self._hist_i])
            self.say("Redone.", good=True)
