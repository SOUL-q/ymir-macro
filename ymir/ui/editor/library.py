"""ymir: ui.editor.library."""
from tkinter import messagebox, ttk
import tkinter as tk

from ymir.macros.files import REC_EXT, REC_PREFIX, rec_path
from ymir.macros.parser import parse_macro, together_timeline
from ymir.macros.recordings import read_rec_file, rec_to_lines
from ymir.ui.editor.block_data import BLOCK_HINTS, BLOCK_LABELS, BLOCK_OPENERS
from ymir.ui.editor.block_icons import block_icon
from ymir.ui.editor.block_row import _MacroBlockRow
from ymir.ui.recording_windows import RecImportWindow
from ymir.ui.scaling import S


class LibraryMixin:
    """Part of MacroEditorWindow."""

    def _validate_all(self):
        """Show what is wrong (red) or missing (amber) under every card."""
        from ymir.ui.app import window
        self._val_job = None
        problems = 0
        shown = 0
        try:
            self._update_timelines()
            for b in self._blocks:
                level = b.refresh_note()
                if level == "error":
                    problems += 1
                if b.cmd not in ("else", "end", "_comment"):
                    shown += 1
            text = f"{shown} block{'s' if shown != 1 else ''}"
            if problems:
                text += f"  -  {problems} to fix"
            self._count_lbl.configure(text=text, fg="#f87171" if problems else window.App.SUB)
        except tk.TclError:
            pass

    def _update_timelines(self):
        """Parse the cards once and hand every 'together' card the length of its lanes (the bars)
        and every 'also' card how much it overlaps the lane above."""
        owners, lines = [], []
        for b in self._blocks:
            if b.cmd == "together":
                b.set_timeline(None)
            elif b.cmd == "also":
                b.set_lane_info(None)
            line = b.to_line()
            if line is not None:
                owners.append(b)
                lines.append(line)
        if not any(b.cmd == "together" for b in owners):
            return
        try:
            _meta, program, _errors = parse_macro("\n".join(lines))
        except Exception:  # noqa: BLE001
            return

        def walk(nodes):
            for n in nodes:
                if n[0] == "together":
                    row = owners[n[-1] - 1] if 0 < n[-1] <= len(owners) else None
                    if row is not None and row.cmd == "together":
                        info = together_timeline(n)
                        row.set_timeline(info)
                        for k, also_row in enumerate(row.lane_rows):
                            if k + 1 < len(info["lanes"]):
                                above, mine = info["lanes"][k], info["lanes"][k + 1]
                                also_row.set_lane_info({
                                    "above_end": above[0] + above[1], "above_exact": above[2],
                                    "start": mine[0], "length": mine[1]})
                    for lane in n[2]:
                        walk(lane[1])
                elif n[0] == "if":
                    walk(n[2])
                    walk(n[3])
                elif n[0] in ("repeat", "listen", "step", "initial", "schedule"):
                    walk(n[2])
        walk(program)

    # ===== Add block picker =====
    def _close_picker(self):
        """Forget where the library was going to add a block."""
        self._lib_open, self._lib_target = False, (None, None)

    def _picker_where(self):
        anchor, before = self._lib_target
        if before is not None and before in self._blocks:
            op = before.opener
            if op is None:
                return "It goes at the marked spot."
            return f"It goes inside {'the lane' if op.cmd == 'together' else op.label}."
        if anchor is None or anchor not in self._blocks:
            return "It goes at the end of the macro."
        if anchor.cmd in BLOCK_OPENERS or anchor.cmd in ("else", "also"):
            return f"It goes inside {anchor.label}."
        return f"It goes after {anchor.label}."

    def _show_library(self, anchor=None, before=None):
        self._lib_open, self._lib_target = True, (anchor, before)
        if self._selected_block is not None:
            self._selected_block.set_selected(False)
            self._selected_block = None
        self._side_key = None
        self._sync_side()
        for slot in self._slots.values():
            slot.redraw()

    def _show_picker(self, anchor=None):
        self._show_library(anchor=anchor if anchor is not None else self._selected_block)

    # ----- .rec: a REC block, or the recording converted into separate blocks -----
    def open_rec_import(self):
        """'Import .rec' (Add block list): asks which recording and which of the two ways."""
        win = getattr(self, "_rec_import_win", None)
        try:
            if win is not None and win.winfo_exists():
                win.deiconify()
                win.lift()
                win.focus_force()
                return
        except tk.TclError:
            pass
        if self._lib_open:
            self._rec_target = self._lib_target
        else:
            self._rec_target = (self._selected_block, None)
        self._rec_import_win = RecImportWindow(self)

    def _rec_index(self):
        anchor, before = getattr(self, "_rec_target", (None, None))
        if before is not None and before in self._blocks:
            return self._blocks.index(before)
        if anchor is not None and anchor in self._blocks:
            anchor.collapsed = False
            return self._blocks.index(anchor) + 1
        return len(self._blocks)

    def add_rec_import(self, name, mode):
        """mode 'block' = one REC block, 'blocks' = the recording turned into separate blocks."""
        if mode == "block":
            self._insert_new("rec", index=self._rec_index(), values={"file": name})
            self.say("Added a REC block.", good=True)
        else:
            self.convert_rec(name)

    def convert_rec(self, name, replace=None):
        """Turn the recording into separate blocks. replace = the REC card they take the place of."""
        if not name:
            self.say("Choose a recording first.", warn=True)
            return
        try:
            events = read_rec_file(rec_path(REC_PREFIX + name + REC_EXT))
        except RuntimeError as e:
            self.say(str(e), error=True)
            return
        lines, info = rec_to_lines(events, name)
        if len(lines) > 300 and not messagebox.askyesno(
                "ymir", f"This recording becomes {len(lines)} blocks. That is a lot and the editor can "
                        "get slow. Convert it anyway?", parent=self):
            return
        rows = self._lines_to_rows(lines)
        if replace is not None and replace in self._blocks:
            idx = self._blocks.index(replace)
            self._blocks.remove(replace)
            if self._selected_block is replace:
                self._selected_block = None
            replace.destroy()
        else:
            idx = self._rec_index() if getattr(self, "_rec_target", None) else len(self._blocks)
        self._insert_rows(idx, rows, select=rows[0] if rows else None)
        extra = []
        if info["drags"]:
            extra.append(f"{info['drags']} drag(s) became a plain click")
        if info["middle"]:
            extra.append(f"{info['middle']} middle click(s) skipped")
        if info["skipped"]:
            extra.append(f"{len(info['skipped'])} unnamed key(s) skipped")
        self.say(f"Converted into {len(rows)} blocks" + (f" ({'; '.join(extra)})" if extra else "") + ".",
                 good=not extra, warn=bool(extra))

    def _pick(self, cmd):
        if cmd == "_recimport":
            self.open_rec_import()
            return
        anchor, before = self._lib_target
        if before is not None and before in self._blocks:
            self._insert_new(cmd, index=self._blocks.index(before))
        elif anchor is not None and anchor in self._blocks:
            self._insert_new(cmd, anchor)
        else:
            self._insert_new(cmd, index=len(self._blocks))

    def _sync_side(self):
        """Make the side window show what it should: a block's settings, else the library."""
        row = self._selected_block if self._selected_block in self._blocks else None
        if self._lib_target[0] not in self._blocks and self._lib_target[1] not in self._blocks:
            self._lib_target = (None, None)
        key = row if row is not None and not self._lib_open else ("lib", self._lib_target)
        if key == self._side_key:
            return
        self._side_key = key
        self._close_floating()
        if self._side_row is not None:
            self._side_row.drop_inspector()
            self._side_row = None
        for w in self._side.winfo_children():
            w.destroy()
        if key is row:
            self._side_row = row
            self._build_inspector(row)
        else:
            self._build_library()

    def _side_scroller(self, bg):
        host = tk.Frame(self._side, bg=bg)
        host.pack(side="top", fill="both", expand=True)
        cv = tk.Canvas(host, bg=bg, highlightthickness=0, bd=0, yscrollincrement=24)
        bar = ttk.Scrollbar(host, orient="vertical", command=cv.yview)
        cv.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        cv.pack(side="left", fill="both", expand=True)
        inner = tk.Frame(cv, bg=bg)
        win = cv.create_window(0, 0, window=inner, anchor="nw")
        inner.bind("<Configure>", lambda _e: cv.configure(
            scrollregion=(0, 0, 1, max(inner.winfo_reqheight(), cv.winfo_height()))))
        cv.bind("<Configure>", lambda e: cv.itemconfigure(win, width=e.width))
        self._side_canvas = cv
        return inner

    def _build_inspector(self, row):
        from ymir.ui.app import window
        side, accent = self._side, row._accent
        tk.Frame(side, bg=accent, height=S(4)).pack(side="top", fill="x")
        head = tk.Frame(side, bg=row._bg)
        head.pack(side="top", fill="x")
        tile = tk.Frame(head, bg=accent)
        tile.pack(side="left", padx=(S(14), S(12)), pady=S(14))
        block_icon(tile, row.cmd, 28, row._bg, accent).pack(padx=S(7), pady=S(7))
        tk.Label(head, text=row.title_lbl.cget("text").title() if row.cap else row.label,
                 font=(window.App.FONT, 13, "bold"), fg=window.App.TEXT, bg=row._bg, anchor="w").pack(
            side="left", fill="x", expand=True)

        foot = tk.Frame(side, bg=window.App.CARD)
        foot.pack(side="bottom", fill="x", padx=S(14), pady=S(10))
        self.sw.flat_button(foot, "Done", lambda: self._select(None)).pack(side="left")
        if row.cmd != "end":
            rm = tk.Label(foot, text="Remove block", font=(window.App.FONT, 9, "bold"), fg="#f87171",
                          bg=window.App.CARD, cursor="hand2")
            rm.pack(side="right")
            rm.bind("<Button-1>", lambda _e: self._remove_block(row))

        body = self._side_scroller(window.App.CARD)
        hint = BLOCK_HINTS.get(row.cmd)
        if hint:
            tk.Label(body, text=hint, font=(window.App.FONT, 9), fg=window.App.SUB, bg=window.App.CARD, anchor="w",
                     justify="left", wraplength=S(300)).pack(fill="x", padx=S(14), pady=(S(12), 0))
        row.build_inspector(body)

    def _build_library(self):
        from ymir.ui.app import window
        side = self._side
        head = tk.Frame(side, bg=window.App.CARD)
        head.pack(side="top", fill="x", padx=S(14), pady=(S(14), 0))
        tk.Label(head, text="Blocks", font=(window.App.FONT, 13, "bold"), fg=window.App.TEXT, bg=window.App.CARD,
                 anchor="w").pack(fill="x")
        tk.Label(head, text=self._picker_where(), font=(window.App.FONT, 9), fg=window.App.SUB, bg=window.App.CARD,
                 anchor="w").pack(fill="x")
        q_var = tk.StringVar()
        q = tk.Entry(side, textvariable=q_var, font=(window.App.FONT, 10), bg=window.App.LOGBG, fg=window.App.TEXT,
                     insertbackground=window.App.TEXT, relief="flat", highlightthickness=1,
                     highlightbackground=window.App.BORDER, highlightcolor=window.App.ACCENT)
        q.pack(side="top", fill="x", padx=S(14), pady=S(10), ipady=S(5))
        tip = tk.Label(side, text="", font=(window.App.FONT, 9), fg=window.App.SUB, bg=window.App.CARD, anchor="nw",
                       justify="left", wraplength=S(316), height=3)
        tip.pack(side="bottom", fill="x", padx=S(14), pady=(S(6), S(8)))
        body = self._side_scroller(window.App.CARD)
        first = []

        def tile(parent, cmd, col, line):
            family = _MacroBlockRow._CMD_FAMILY.get(cmd, "other")
            bg, acc = _MacroBlockRow._FAMILY_COLORS[family]
            f = tk.Frame(parent, bg=bg, highlightthickness=1, highlightbackground=bg, cursor="hand2")
            f.grid(row=line, column=col, sticky="nsew", padx=S(3), pady=S(3))
            sq = tk.Frame(f, bg=acc)
            sq.pack(side="left", padx=(S(7), S(8)), pady=S(7))
            ic = block_icon(sq, cmd, 18, bg, acc)
            ic.pack(padx=S(4), pady=S(4))
            lbl = tk.Label(f, text=BLOCK_LABELS.get(cmd, cmd), font=(window.App.FONT, 9, "bold"), fg=window.App.TEXT,
                           bg=bg, anchor="w", justify="left", wraplength=S(94))
            lbl.pack(side="left", fill="x", expand=True)

            def over(on):
                f.configure(highlightbackground=acc if on else bg)
                if on:
                    tip.configure(text=BLOCK_HINTS.get(cmd, ""))
            f.bind("<Enter>", lambda _e: over(True))
            f.bind("<Leave>", lambda _e: over(False))
            for w in (f, sq, ic, lbl):
                w.bind("<Button-1>", lambda _e: self._pick(cmd))

        def fill():
            for w in body.winfo_children():
                w.destroy()
            first.clear()
            query = q_var.get().strip().lower()
            for category, cmds in self.BLOCK_PICKER:
                found = [c for c in cmds if query in
                         f"{c} {BLOCK_LABELS.get(c, '')} {BLOCK_HINTS.get(c, '')} {category}".lower()]
                if not found:
                    continue
                first.extend(found)
                tk.Label(body, text=category, font=(window.App.FONT, 9, "bold"), fg=window.App.SUB, bg=window.App.CARD,
                         anchor="w").pack(fill="x", padx=S(14), pady=(S(8), S(2)))
                grid = tk.Frame(body, bg=window.App.CARD)
                grid.pack(fill="x", padx=S(11))
                grid.columnconfigure((0, 1), weight=1, uniform="tile")
                for n, c in enumerate(found):
                    tile(grid, c, n % 2, n // 2)
            if not first:
                tk.Label(body, text="No block matches that.", font=(window.App.FONT, 9), fg=window.App.SUB,
                         bg=window.App.CARD).pack(padx=S(14), pady=S(10), anchor="w")
        fill()
        q_var.trace_add("write", lambda *_: fill())
        q.bind("<Return>", lambda _e: first and self._pick(first[0]))
        q.bind("<Escape>", lambda _e: q_var.set(""))
        if self._lib_open:
            q.focus_set()
