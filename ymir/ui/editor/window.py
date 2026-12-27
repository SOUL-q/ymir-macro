"""ymir: ui.editor.window."""
from tkinter import ttk
import re
import tkinter as tk

from ymir.config import ICON_FILE
from ymir.macros.files import MACRO_FUNCS, custom_filename, is_builtin
from ymir.paths import asset_path
from ymir.ui.editor.block_icons import block_icon
from ymir.ui.editor.block_panel import BlockPanelMixin
from ymir.ui.editor.drag import DragMixin
from ymir.ui.editor.file_actions import FilesMixin
from ymir.ui.editor.guide_panel import GuidePanelMixin
from ymir.ui.editor.library import LibraryMixin
from ymir.ui.editor.text_editing import TextMixin
from ymir.ui.guide import TabButton
from ymir.ui.scaling import S


class MacroEditorWindow(GuidePanelMixin,
        BlockPanelMixin,
        LibraryMixin,
        DragMixin,
        TextMixin,
        FilesMixin,
        tk.Toplevel):
    """The "+" window: write a macro as a pseudo-script (or record one), check it and save it as a
    .ymir file in Documents/ymir/Custom-Macros."""

    STARTER = ""                # a new macro starts empty

    def __init__(self, settings_win, key=None):
        from ymir.ui import animation
        from ymir.ui.app import window
        from ymir.ui import navigation
        from ymir.ui import picker
        from ymir.ui import titlebar
        super().__init__(settings_win)
        animation.prepare_window(self)
        self.sw = settings_win
        self.key = key                          # None = a new macro
        # a built in macro is only a starting point: saving makes a new file and leaves it alone
        self.builtin = key if key and is_builtin(key) else None
        self.orig_file = custom_filename(key) if key and not self.builtin else None
        self.builtin_names = set()      # names the copy may not use (filled by load)
        self.name_fade = None
        self.say_job = None
        self.rec = None
        self.indicator = None
        self.title("ymir - edit macro" if key else "ymir - new macro")
        try:
            self.iconbitmap(asset_path(ICON_FILE))
        except (tk.TclError, OSError):
            pass
        self.configure(bg=window.App.BG)
        self.transient(settings_win)
        self.attributes("-topmost", True)
        self.minsize(S(520), S(460))
        self.protocol("WM_DELETE_WINDOW", self.close)

        # bottom bar first, so it always stays visible
        bottom = tk.Frame(self, bg=window.App.BG)
        bottom.pack(side="bottom", fill="x", padx=S(18), pady=(S(8), S(14)))
        tk.Frame(self, bg=window.App.BORDER, height=S(1)).pack(side="bottom", fill="x", padx=S(18))
        self.note = tk.Label(self, text="", font=(window.App.FONT, 9), fg=window.App.SUB, bg=window.App.BG,
                             anchor="w", justify="left", wraplength=S(480))
        self.note.pack(side="bottom", fill="x", padx=S(18), pady=(0, S(2)))
        self._btn(bottom, "Save", self.save, primary=True).pack(side="right")
        if key and not self.builtin:
            self._btn(bottom, "Delete", self.delete, fg="#f87171").pack(side="right", padx=(0, S(8)))
        self._btn(bottom, "Open folder", self.open_folder).pack(side="left")

        # header card: the name and the author
        card = tk.Frame(self, bg=window.App.CARD, highlightthickness=1, highlightbackground=window.App.BORDER)
        card.pack(side="top", fill="x", padx=S(18), pady=(S(16), 0))
        top = tk.Frame(card, bg=window.App.CARD)
        top.pack(fill="x", padx=S(16), pady=(S(12), S(14)))
        top.columnconfigure(0, weight=3, uniform="head")
        top.columnconfigure(1, weight=1, uniform="head")
        tk.Label(top, text="NAME", font=(window.App.FONT, 8, "bold"), fg=window.App.SUB, bg=window.App.CARD,
                 anchor="w").grid(row=0, column=0, sticky="w")
        tk.Label(top, text="AUTHOR  (optional)", font=(window.App.FONT, 8, "bold"), fg=window.App.SUB, bg=window.App.CARD,
                 anchor="w").grid(row=0, column=1, sticky="w", padx=(S(16), 0))
        self.v_name = tk.StringVar()
        self.name_entry = tk.Entry(top, textvariable=self.v_name, font=(window.App.FONT, 12, "bold"),
                                   bg=window.App.LOGBG, fg=window.App.TEXT, insertbackground=window.App.TEXT, relief="flat",
                                   highlightthickness=1, highlightbackground=window.App.BORDER,
                                   highlightcolor=window.App.ACCENT)
        self.name_entry.grid(row=1, column=0, sticky="ew", ipady=S(6), pady=(S(4), 0))
        self.name_warn = tk.Label(top, text="", font=(window.App.FONT, 8), fg="#f87171", bg=window.App.CARD)
        self.name_warn.grid(row=0, column=0, sticky="e")
        self.v_name.trace_add("write", lambda *_a: self.check_name())
        self.v_author = tk.StringVar()
        author = tk.Entry(top, textvariable=self.v_author, font=(window.App.FONT, 12), bg=window.App.LOGBG,
                          fg=window.App.TEXT, insertbackground=window.App.TEXT, relief="flat", highlightthickness=1,
                          highlightbackground=window.App.BORDER, highlightcolor=window.App.ACCENT)
        author.grid(row=1, column=1, sticky="ew", ipady=S(6), pady=(S(4), 0), padx=(S(16), 0))
        hint = tk.Label(author, text="you", font=(window.App.FONT, 12), fg=window.App.SUB, bg=window.App.LOGBG, cursor="xterm")
        hint.place(x=6, rely=0.5, anchor="w")               # the greyed "you" while the box is empty
        hint.bind("<Button-1>", lambda _e: author.focus_set())

        def show_hint(*_):
            if self.v_author.get():
                hint.place_forget()
            else:
                hint.place(x=6, rely=0.5, anchor="w")
        self.v_author.trace_add("write", show_hint)
        tk.Label(top, text="TAG", font=(window.App.FONT, 8, "bold"), fg=window.App.SUB, bg=window.App.CARD,
                 anchor="w").grid(row=2, column=0, sticky="w", pady=(S(10), 0))
        self.v_tag = tk.StringVar(value="None")
        picker.Picker(top, self.v_tag, [("None", "plain .ymir", "ymir"),
                                 ("Fisch", "made for Fisch", "fisch")]).grid(
            row=3, column=0, sticky="w", pady=(S(4), 0))

        # --- tab strip: Script | Blocks | Guide, underlined like a page header; Help on the right ---
        tab_bar = tk.Frame(self, bg=window.App.BG)
        tab_bar.pack(side="top", fill="x", padx=S(18), pady=(S(12), 0))
        self._active_tab = "blocks"   # start in Blocks mode
        self._tab_btns = {}
        for tid, tlabel, ticon in (("script", "Script", "tab_script"), ("blocks", "Blocks", "tab_blocks"),
                                   ("guide", "Guide", "tab_guide")):
            b = TabButton(tab_bar, tlabel, ticon, lambda t=tid: self._switch_tab(t))
            b.pack(side="left", padx=(0, S(4)))
            self._tab_btns[tid] = b
        self.help_btn = self._help_button(tab_bar)
        self.help_btn.pack(side="right", pady=(0, S(6)))
        tk.Frame(self, bg=window.App.BORDER, height=S(1)).pack(side="top", fill="x", padx=S(18))
        self._paint_tabs()

        # --- tool bar (script mode tools) ---
        bar = tk.Frame(self, bg=window.App.BG)
        bar.pack(side="top", fill="x", padx=S(18), pady=(S(6), 0))
        self._bar_frame = bar
        self.rec_btn = self._btn(bar, "Record", self.start_record)
        self.rec_btn.pack(side="left")
        self._btn(bar, "Pick click spot", self.pick_click).pack(side="left", padx=(S(8), 0))
        self._btn(bar, "Check", self.check).pack(side="left", padx=(S(8), 0))
        self._btn(bar, "Tidy", self.tidy).pack(side="left", padx=(S(8), 0))
        self._btn(bar, "Images", lambda: self.sw.open_asset_window("Macros")).pack(
            side="left", padx=(S(8), 0))

        # --- script text editor (shown in "script" tab) ---
        self._script_wrap = tk.Frame(self, bg=window.App.BG)
        self._script_wrap.pack(side="top", fill="both", expand=True, padx=S(18), pady=(S(4), S(6)))
        self.text = tk.Text(self._script_wrap, font=("Consolas", 10), bg=window.App.LOGBG, fg=window.App.TEXT,
                            insertbackground=window.App.TEXT, relief="flat", undo=True, wrap="none",
                            highlightthickness=1, highlightbackground=window.App.BORDER,
                            highlightcolor=window.App.ACCENT, padx=S(8), pady=S(6))
        sb = ttk.Scrollbar(self._script_wrap, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        for tag, opts in self.HL_STYLES.items():
            self.text.tag_configure(tag, **opts)
        self.text.tag_configure("bad", background="#3b1219")
        self.text.tag_raise("bad")
        self.hl_job = None
        self.text.bind("<KeyRelease>", self.on_key_release)
        self.text.bind("<Return>", self.on_return)
        self.text.bind("<Tab>", self.on_tab)
        for seq in ("<Shift-Tab>", "<ISO_Left_Tab>"):
            try:
                self.text.bind(seq, self.on_shift_tab)
            except tk.TclError:
                pass
        self.text.bind("<FocusIn>", self.hl_soon)
        for seq in ("<<Paste>>", "<<Cut>>", "<<Undo>>", "<<Redo>>"):
            self.text.bind(seq, self.hl_soon, add="+")

        # --- block editor panel (default tab) ---
        self._block_wrap = tk.Frame(self, bg=window.App.BG)
        self._build_block_panel()

        # --- guide editor + preview ---
        self._guide_wrap = tk.Frame(self, bg=window.App.BG)
        self._build_guide_panel()

        # Blocks is default: hide script UI, show block wrap
        self._bar_frame.pack_forget()
        self._script_wrap.pack_forget()
        self._block_wrap.pack(side="top", fill="both", expand=True, padx=S(14), pady=(S(4), S(6)))

        self.load()
        self.load_guide()
        self.highlight()
        self._populate_blocks()          # fill blocks from freshly loaded text
        self._blocks_src = self.text.get("1.0", "end-1c")
        self._snap = self._state()          # how it looked when it opened: the Close question compares to it
        self.update_idletasks()
        x, y = settings_win.winfo_x() + 30, settings_win.winfo_y() + 30
        x = max(0, min(x, self.winfo_screenwidth() - S(1084)))
        self.geometry(f"{S(1080)}x{S(760)}+{x}+{y}")
        self.minsize(S(940), S(560))
        animation.remember_window(self, "macro_editor")
        titlebar.style_title_bar(self, window.App.BG)
        navigation.nav_attach(self, "edit macro", settings_win.app)
        animation.reveal_window(self)
        self.lift()
        self.focus_force()

    # ===== tab switcher =====

    def _btn(self, parent, text, command, primary=False, fg=None):
        """A quiet outlined button (a filled one for the main action) - the editor's look."""
        from ymir.ui.app import window
        base = window.App.ACCENT if primary else window.App.CARD
        hover = window.App.ACCENT_LINE if primary else window.App.FIELD_HOVER
        b = tk.Label(parent, text=text, font=(window.App.FONT, 9, "bold"), padx=S(14), pady=S(5),
                     cursor="hand2", bg=base, fg=(window.App.BG if primary else (fg or window.App.TEXT)),
                     highlightthickness=1, highlightbackground=base if primary else window.App.BORDER)
        b.bind("<Enter>", lambda _e: b.configure(bg=hover))
        b.bind("<Leave>", lambda _e: b.configure(bg=base))
        b.bind("<Button-1>", lambda _e: command())
        return b

    def _help_button(self, parent):
        """The Help button: icon + text in the accent colour, so it is easy to spot."""
        from ymir.ui.app import window
        f = tk.Frame(parent, bg=window.App.ACCENT_BG, cursor="hand2", highlightthickness=1,
                     highlightbackground=window.App.ACCENT_LINE)
        row = tk.Frame(f, bg=window.App.ACCENT_BG)
        row.pack(padx=S(14), pady=S(6))
        cv = block_icon(row, "help", 18, window.App.ACCENT_TEXT, window.App.ACCENT_BG)
        cv.pack(side="left")
        lbl = tk.Label(row, text="Help", font=(window.App.FONT, 10, "bold"), fg=window.App.ACCENT_TEXT,
                       bg=window.App.ACCENT_BG, padx=S(6))
        lbl.pack(side="left")

        def paint(on):
            col = window.App.ACCENT_BG_HOVER if on else window.App.ACCENT_BG
            for w in (f, row, lbl):
                w.configure(bg=col)
            cv.configure(bg=col)
        for w in (f, row, cv, lbl):
            w.configure(cursor="hand2")
            w.bind("<Button-1>", lambda _e: self.open_help())
            w.bind("<Enter>", lambda _e: paint(True))
            w.bind("<Leave>", lambda _e: paint(False))
        return f

    # ===== block panel builder =====
    # The Blocks tab: every line of the script is a card. if / repeat cards hold the cards below
    # them (down to their 'end'), pictures are picked from a dropdown with thumbnails, and every
    # change can be undone (Ctrl+Z / Ctrl+Y).

    # commands shown in the "Add block" picker, grouped
    BLOCK_PICKER = [
        ("Keyboard", ["press", "doubletap", "hold", "spam", "down", "up"]),
        ("Movement", ["moverel"]),
        ("Mouse", ["click", "spamclick", "mousedown", "mouseup", "move", "imgclick", "reel"]),
        ("Timing", ["wait", "waitgone"]),
        ("Recording", ["rec", "_recimport"]),
        ("Logic", ["initial", "step", "if", "repeat", "listen", "together", "schedule"]),
        ("Output", ["action", "loot", "log", "status", "_comment"]),
        ("Discord", ["discord", "discordshot", "discordembed", "discordgraph"]),
        ("Functions", ["stop", "addrun", "adderror", "resettime", "runsname", "errorsname"]),
    ]

    # ----- the Type selector -----
    HEAD_LINES = 2          # name: and type: are written on top of the file by Save / Check

    # ----- syntax highlighting -----
    HL_STYLES = {
        "hl_comment": {"foreground": "#6b7694"},
        "hl_header": {"foreground": "#fbbf24"},
        "hl_cmd": {"foreground": "#60a5fa"},
        "hl_flow": {"foreground": "#c084fc"},
        "hl_key": {"foreground": "#34d399"},
        "hl_num": {"foreground": "#fb923c"},
        "hl_text": {"foreground": "#a5b4cf"},
        "hl_img": {"foreground": "#2dd4bf"},                  # a picture that exists
        "hl_imgbad": {"foreground": "#f87171", "underline": True},   # a picture that is missing
        "hl_arg": {"foreground": "#fda4af"},                  # KEY / SECONDS ... in the docs
        "hl_desc": {"foreground": "#8b97b5"},                 # the docs' descriptions
        "hl_title": {"foreground": "#e2e8f0", "font": ("Consolas", 9, "bold"), "spacing1": 8,
                     "spacing3": 2},
    }

    HL_KEY_CMDS = ("press", "tap", "doubletap", "dtap", "down", "up", "hold", "spam")

    HL_TEXT_CMDS = ("action", "loot", "log", "status", "discord", "discordshot", "discordembed")

    HL_FLOW = ("initial", "step", "repeat", "end", "if", "else", "listen", "together", "also", "schedule")

    HL_COND = ("not", "and", "or")

    HL_CMDS = (HL_KEY_CMDS + HL_TEXT_CMDS
               + ("wait", "sleep", "click", "spamclick", "imgclick", "move", "moverel", "find", "rec", "mousedown", "mouseup", "reel")
               + MACRO_FUNCS + ("waitgone", "discordgraph", "runsname", "errorsname"))

    HL_NUM_RE = re.compile(r"^-?\d+(\.\d+)?(-\d+(\.\d+)?)?$")
