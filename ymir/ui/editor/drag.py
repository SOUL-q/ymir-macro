"""ymir: ui.editor.drag."""
import tkinter as tk

from ymir.ui.editor.block_icons import block_icon
from ymir.ui.scaling import S


class DragMixin:
    """Part of MacroEditorWindow."""

    # ===== drag to reorder (an if / repeat moves with everything inside it) =====
    def _drag_start(self, row, event):
        if row.cmd in ("else", "end") or row not in self._blocks:
            return
        grp = self._group(row)
        self._drag_data = {"row": row, "grp": grp, "insert_at": None, "last_at": None}
        for g in grp:
            g.set_dragging(True)
        self._select(row)
        self._ghost_open(row, grp, event)

    def _drag_motion(self, row, event):
        dd = self._drag_data
        if not dd.get("row"):
            return
        ry = event.y_root
        try:
            cy0 = self._block_canvas.winfo_rooty()
            ch = self._block_canvas.winfo_height()
            if ry < cy0 + 26:
                self._block_canvas.yview_scroll(-1, "units")
            elif ry > cy0 + ch - 26:
                self._block_canvas.yview_scroll(1, "units")
        except tk.TclError:
            pass
        grp = dd["grp"]
        insert_at = len(self._blocks)
        for i, b in enumerate(self._blocks):
            if b in grp:
                continue
            try:
                if not b.outer.winfo_ismapped():
                    continue
                mid = b.outer.winfo_rooty() + b.outer.winfo_height() // 2
            except tk.TclError:
                continue
            if ry < mid:
                insert_at = i
                break
        dd["insert_at"] = insert_at
        self._ghost_move(event)
        if dd.get("last_at") != insert_at:           # the line grows each time it jumps to a new gap
            dd["last_at"] = insert_at
            self._animate_drop_line(0)
        self._drop_line.pack_forget()
        if insert_at < len(self._blocks):
            self._drop_line.pack(before=self._blocks[insert_at].outer, fill="x", padx=S(6))
        else:
            self._drop_line.pack(side="top", fill="x", padx=S(6))

    # ----- the small animations of a drag -----
    def _ghost_open(self, row, grp, event):
        """A see-through copy of the card's title that follows the mouse."""
        from ymir.ui.app import window
        old_ghost, self._ghost = getattr(self, "_ghost", None), None
        if old_ghost is not None:
            try:
                old_ghost.destroy()
            except tk.TclError:
                pass
        try:
            g = tk.Toplevel(self)
            g.overrideredirect(True)
            g.attributes("-topmost", True)
            g.attributes("-alpha", 0.0)
            g.configure(bg=row._accent)
            inner = tk.Frame(g, bg=row._bg)
            inner.pack(padx=S(1), pady=S(1))
            tile = tk.Frame(inner, bg=row._accent)
            tile.pack(side="left", padx=(S(6), S(8)), pady=S(5))
            block_icon(tile, row.cmd, 18, row._bg, row._accent).pack(padx=S(4), pady=S(4))
            extra = f"   +{len(grp) - 1} inside" if len(grp) > 2 else ""
            tk.Label(inner, text=row.label + extra, font=(window.App.FONT, 10, "bold"), fg=window.App.TEXT,
                     bg=row._bg).pack(side="left", padx=(0, S(14)))
            g.geometry(f"+{event.x_root + 16}+{event.y_root + 10}")
            self._ghost = g
            self._ghost_fade(0, 0.9, 4)
        except tk.TclError:
            self._ghost = None

    def _ghost_fade(self, start, end, steps, then=None, n=0):
        g = getattr(self, "_ghost", None)
        if g is None:
            return
        try:
            g.attributes("-alpha", start + (end - start) * n / steps)
            if n < steps:
                g.after(16, lambda: self._ghost_fade(start, end, steps, then, n + 1))
            elif then:
                then()
        except tk.TclError:
            pass

    def _ghost_move(self, event):
        g = getattr(self, "_ghost", None)
        if g is not None:
            try:
                g.geometry(f"+{event.x_root + 16}+{event.y_root + 10}")
            except tk.TclError:
                pass

    def _ghost_close(self):
        """Fade the ghost out and remove it."""
        g = getattr(self, "_ghost", None)
        if g is None:
            return

        def done():
            try:
                g.destroy()
            except tk.TclError:
                pass
            if getattr(self, "_ghost", None) is g:
                self._ghost = None
        self._ghost_fade(0.9, 0.0, 4, then=done)

    def _animate_drop_line(self, n):
        heights = (1, 2, 4, 5, 4)
        try:
            self._drop_line.configure(height=heights[n])
            if n + 1 < len(heights) and self._drag_data.get("row"):
                self.after(18, lambda: self._animate_drop_line(n + 1))
        except tk.TclError:
            pass

    def _drag_end(self, row, _event):
        dd, self._drag_data = self._drag_data, {}
        if not dd.get("row"):
            return
        grp = dd["grp"]
        for g in grp:
            g.set_dragging(False)
        self._drop_line.pack_forget()
        self._ghost_close()
        at = dd.get("insert_at")
        if at is None:
            return
        before = sum(1 for b in self._blocks[:at] if b in grp)
        rest = [b for b in self._blocks if b not in grp]
        dest = at - before
        new = rest[:dest] + grp + rest[dest:]
        if new != self._blocks:
            self._blocks = new
            self._repack_blocks()
            self._block_changed(None, now=True)
            self._scroll_to(row)
            for g in grp:
                g.flash()
