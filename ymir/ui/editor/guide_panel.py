"""ymir: ui.editor.guide_panel."""
from tkinter import filedialog, ttk
import os
import re
import shutil
import tempfile
import tkinter as tk
import urllib.request

from ymir.macros.files import GUIDE_PIC_EXTS, guide_picture_refs, guide_template, pack_dir
from ymir.ui.guide import GuidePreview, HelpWindow
from ymir.ui.scaling import S
from ymir.vision import _read_image


class GuidePanelMixin:
    """Part of MacroEditorWindow."""

    def _paint_tabs(self):
        for t, b in self._tab_btns.items():
            b.set_active(t == self._active_tab)

    # ===== help (guides/syntax_script.md / syntax_blocks.md) =====
    def open_help(self):
        fam = "Script help" if self._active_tab == "script" else "Block help"
        win = getattr(self, "help_win", None)
        try:
            if win is not None and win.winfo_exists():
                if self._active_tab != "guide":
                    win.set_family(fam)
                win.deiconify()
                win.lift()
                return
        except tk.TclError:
            pass
        geo = None
        try:
            self.update_idletasks()
            x = max(0, min(self.winfo_x() + self.winfo_width() - 600,
                           self.winfo_screenwidth() - 600))
            geo = f"580x700+{x}+{self.winfo_y() + 40}"      # first time: beside the editor
        except tk.TclError:
            pass
        self.help_win = HelpWindow(self.sw, fam, self, geo)

    def _help_follow_tab(self):
        win = getattr(self, "help_win", None)
        try:
            if win is not None and win.winfo_exists() and self._active_tab != "guide":
                win.set_family("Script help" if self._active_tab == "script" else "Block help")
        except tk.TclError:
            pass

    def _switch_tab(self, tid):
        if tid == self._active_tab:
            return
        # leave the old tab
        if self._active_tab == "blocks":
            self._flush_blocks_to_text()
            self._blocks_src = self.text.get("1.0", "end-1c")
            self._close_picker()
            self._block_wrap.pack_forget()
        elif self._active_tab == "script":
            self._bar_frame.pack_forget()
            self._script_wrap.pack_forget()
        else:
            self._guide_wrap.pack_forget()
        self._active_tab = tid
        # show the new one
        if tid == "script":
            self._bar_frame.pack(side="top", fill="x", padx=S(18), pady=(S(6), 0))
            self._script_wrap.pack(side="top", fill="both", expand=True, padx=S(18), pady=(S(4), S(6)))
            self.highlight()
            self.minsize(S(520), S(460))
        else:
            if tid == "blocks":
                # (only rebuilt when the script changed, so a visit to Guide keeps the undo history)
                if self.text.get("1.0", "end-1c") != self._blocks_src:
                    self._populate_blocks()
                self._block_wrap.pack(side="top", fill="both", expand=True, padx=S(14), pady=(S(4), S(6)))
            else:
                self._guide_wrap.pack(side="top", fill="both", expand=True, padx=S(18), pady=(S(6), S(6)))
                self.preview_soon()
            self.minsize(S(940), S(560))
        self._paint_tabs()
        self._help_follow_tab()

    # ===== guide tab =====
    # guide.md and pics\ live in the macro's own folder. Nothing is written before Save; pictures
    # added here wait in a temporary folder, so closing without saving leaves nothing behind.
    def _build_guide_panel(self):
        from ymir.ui.app import window
        self._guide_stage = None        # temp folder holding pics\ added since the last save
        self._preview_job = None
        self._guide_view = "split"
        bar = tk.Frame(self._guide_wrap, bg=window.App.BG)
        bar.pack(side="top", fill="x", pady=(0, S(6)))
        for i, (label, command) in enumerate((
                ("Template", self.guide_insert_template),
                ("Add picture", self.guide_add_picture),
                ("Heading", lambda: self.guide_prefix("## ")),
                ("Bold", lambda: self.guide_surround("**")),
                ("List", lambda: self.guide_prefix("- ")))):
            self._btn(bar, label, command).pack(side="left", padx=(8 if i else 0, 0))
        self._view_btns = {}
        seg = tk.Frame(bar, bg=window.App.BORDER, padx=S(1), pady=S(1))
        seg.pack(side="right")
        for mode, label in (("edit", "Edit"), ("split", "Split"), ("preview", "Preview")):
            b = tk.Label(seg, text=label, font=(window.App.FONT, 9, "bold"), padx=S(12), pady=S(3),
                         cursor="hand2")
            b.pack(side="left")
            b.bind("<Button-1>", lambda _e, m=mode: self.set_guide_view(m))
            self._view_btns[mode] = b

        body = tk.Frame(self._guide_wrap, bg=window.App.BG)
        body.pack(side="top", fill="both", expand=True)
        body.rowconfigure(0, weight=1)
        self._guide_body = body
        self._guide_edit = tk.Frame(body, bg=window.App.BG)
        self.guide_text = tk.Text(self._guide_edit, font=("Consolas", 10), bg=window.App.LOGBG,
                                  fg=window.App.TEXT, insertbackground=window.App.TEXT, relief="flat",
                                  undo=True, wrap="word", width=1, highlightthickness=1,
                                  highlightbackground=window.App.BORDER, highlightcolor=window.App.ACCENT,
                                  padx=S(8), pady=S(6))
        sb = ttk.Scrollbar(self._guide_edit, orient="vertical", command=self.guide_text.yview)
        self.guide_text.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.guide_text.pack(side="left", fill="both", expand=True)
        self.guide_text.bind("<<Modified>>", lambda _e: self.preview_soon(), add="+")
        self.guide_text.bind("<KeyRelease>", lambda _e: self.preview_soon(), add="+")
        self.preview = GuidePreview(body, lambda: self.guide_text.get("1.0", "end-1c"),
                                    self.guide_folders)
        self.bind("<Destroy>", self._drop_guide_stage, add="+")
        self.set_guide_view("split")

    def set_guide_view(self, mode):
        from ymir.ui.app import window
        self._guide_view = mode
        self._guide_edit.grid_forget()
        self.preview.grid_forget()
        both = mode == "split"
        self._guide_body.columnconfigure(0, weight=1, uniform="guide" if both else "")
        self._guide_body.columnconfigure(1, weight=1 if both else 0,
                                         uniform="guide" if both else "")
        if mode != "preview":
            self._guide_edit.grid(row=0, column=0, sticky="nsew", padx=(0, 5 if both else 0))
        if mode != "edit":
            self.preview.grid(row=0, column=1 if both else 0, sticky="nsew",
                              padx=(5 if both else 0, 0))
            self.preview_soon()
        for m, b in self._view_btns.items():
            b.configure(bg=window.App.ACCENT_BG if m == mode else window.App.CARD,
                        fg=window.App.ACCENT_TEXT if m == mode else window.App.SUB)

    def preview_soon(self):
        if self._preview_job:
            self.after_cancel(self._preview_job)
        self._preview_job = self.after(300, self.preview_now)

    def preview_now(self):
        self._preview_job = None
        source = self.guide_text.get("1.0", "end-1c")
        if self._active_tab == "guide" and self._guide_view != "edit":
            state = (source, self._guide_view)
            if state != getattr(self, "_previewed", None) or self._preview_dirty:
                self._previewed, self._preview_dirty = state, False
                self.preview.load()

    def guide_folders(self):
        """Where the guide's pictures can be: the ones just added, then the macro's own folder."""
        own = pack_dir(self.key) if self.key else None
        found = [f for f in (self._guide_stage, own) if f]
        return found or [os.path.join(tempfile.gettempdir(), "ymir-no-guide-folder")]

    def load_guide(self):
        self._preview_dirty = False
        md = ""
        self._guide_locked = False      # True: the file exists but can't be read, never touch it
        if self.key:
            path = os.path.join(pack_dir(self.key), "guide.md")
            if os.path.isfile(path):
                try:
                    with open(path, "r", encoding="utf-8-sig") as fh:
                        md = fh.read()
                except (OSError, UnicodeDecodeError) as e:
                    self._guide_locked = True
                    self.say(f"Could not read the guide: {e}", error=True)
        self.guide_text.insert("1.0", md)
        if self._guide_locked:
            self.guide_text.configure(state="disabled")
        self.guide_text.edit_reset()
        self.guide_text.edit_modified(False)

    def guide_insert_template(self):
        if self.guide_text.get("1.0", "end-1c").strip():
            self.say("The template is only for an empty guide.", warn=True)
            return
        self.guide_text.insert("1.0", guide_template(self.v_name.get().strip()))
        self.preview_soon()

    def guide_prefix(self, mark):
        self.guide_text.insert("insert linestart", mark)
        self.guide_text.focus_set()
        self.preview_soon()

    def guide_surround(self, mark):
        t = self.guide_text
        if str(t.cget("state")) == "disabled":
            return
        if t.tag_ranges("sel"):
            first, last = t.index("sel.first"), t.index("sel.last")
            t.insert(last, mark)
            t.insert(first, mark)
        else:
            t.insert("insert", mark + "text" + mark)
        t.focus_set()
        self.preview_soon()

    def guide_add_picture(self):
        if self._guide_locked:
            return
        src = filedialog.askopenfilename(
            parent=self, title="Add a picture to the guide",
            filetypes=[("Pictures", " ".join("*" + e for e in GUIDE_PIC_EXTS))])
        if src:
            self.add_guide_picture_file(src)

    def add_guide_picture_file(self, src):
        stem, ext = os.path.splitext(os.path.basename(src))
        ext = ext.lower()
        if ext not in GUIDE_PIC_EXTS or _read_image(src) is None:
            self.say("That is not a picture the guide can show (png, jpg, bmp, webp).", error=True)
            return
        stem = re.sub(r"[^\w\-]+", "_", stem).strip("_")[:50] or "picture"
        try:
            if self._guide_stage is None:
                self._guide_stage = tempfile.mkdtemp(prefix="ymir-guide-")
            os.makedirs(os.path.join(self._guide_stage, "pics"), exist_ok=True)
            name, n = stem + ext, 2
            while any(os.path.exists(os.path.join(f, "pics", name)) for f in self.guide_folders()):
                name, n = f"{stem}_{n}{ext}", n + 1
            shutil.copyfile(src, os.path.join(self._guide_stage, "pics", name))
        except OSError as e:
            self.say(f"Could not add the picture: {e}", error=True)
            return
        if self.guide_text.index("insert").split(".")[1] != "0":
            self.guide_text.insert("insert", "\n")
        self.guide_text.insert("insert", f"![{os.path.splitext(name)[0]}](pics/{name})\n")
        self.guide_text.see("insert")
        self._preview_dirty = True
        self.preview_soon()

    def save_guide(self, folder):
        """Write guide.md (and the pictures it uses) into the macro's folder. An emptied guide is
        removed; an untouched one is left alone. Raises OSError."""
        if self._guide_locked:
            return
        md = self.guide_text.get("1.0", "end-1c")
        path = os.path.join(folder, "guide.md")
        if not md.strip():
            if self.guide_text.edit_modified() and os.path.isfile(path):
                os.remove(path)
            return
        # pictures first: after a failed save they are still waiting
        if self._guide_stage:
            for ref in guide_picture_refs(md):
                name = os.path.basename(urllib.parse.unquote(ref).replace("\\", "/"))
                staged = os.path.join(self._guide_stage, "pics", name)
                if name and os.path.isfile(staged):
                    os.makedirs(os.path.join(folder, "pics"), exist_ok=True)
                    shutil.copyfile(staged, os.path.join(folder, "pics", name))
        if self.guide_text.edit_modified() or not os.path.isfile(path):
            os.makedirs(folder, exist_ok=True)
            with open(path + ".tmp", "w", encoding="utf-8") as fh:
                fh.write(md.rstrip() + "\n")
            os.replace(path + ".tmp", path)

    def _drop_guide_stage(self, event):
        if event.widget is self and self._guide_stage:
            shutil.rmtree(self._guide_stage, ignore_errors=True)
            self._guide_stage = None
