"""ymir: ui.asset_window."""
from tkinter import filedialog, messagebox, simpledialog, ttk
import base64
import cv2
import mss
import numpy as np
import os
import threading
import tkinter as tk

from ymir.asset_data import (
    ASSET_LIST, all_picture_names, asset_test_entries, asset_test_scan, clipboard_image,
    image_conf, image_conf_default, import_override_picture, remove_override_picture,
    save_override_image, set_image_conf)
from ymir.config import BASE_HEIGHT, FORCE_SCALE, ICON_FILE, IS_MAC
from ymir.engine import _screen_scale
from ymir.events import log
from ymir.macros.files import CUSTOM_IMG_THRESHOLD, picture_path
from ymir.macros.syntax import macro_picture_list, safe_image_name
from ymir.monitors import pick_monitor
from ymir.paths import asset_path, open_override_folder, override_path
from ymir.preferences import settings
from ymir.stats_store import save_stats
from ymir.ui.scaling import S
from ymir.vision import _read_image
from ymir import events


class AssetOverrideWindow(tk.Toplevel):
    """Every picture the macro looks for, with a thumbnail and a Change button. A picture chosen
    here is saved into asset_override with the right name, so the macro uses it instead of the
    built-in one (see load_template)."""
    THUMB_W, THUMB_H = 120, 44

    def __init__(self, settings_win):
        from ymir.ui import animation
        from ymir.ui.app import window
        from ymir.ui import navigation
        from ymir.ui import titlebar
        from ymir.ui import widgets
        super().__init__(settings_win)
        animation.prepare_window(self)
        self.sw = settings_win
        self.thumbs = []                  # keep the PhotoImages alive
        self.testing = False              # the Test button: look for the pictures on screen, live
        self.test_seen = {}               # file name -> True / False / None, written by the test thread
        self.test_rect = None             # where this window is (it is blacked out of the screenshot)
        self.test_dirty = False           # a picture changed: the test thread loads them again
        self.test_stop = None
        self.test_job = None
        self.indicators = {}              # file name -> the little "Seen / Not seen" label
        self.row_conf = {}                # file name -> (slider, update function) of the rows on screen
        self.editor_win = None            # the picture editor (its own window)
        self.names = all_picture_names()  # every picture with a Confidence slider
        self.title("ymir - fix image detection")
        try:
            self.iconbitmap(asset_path(ICON_FILE))
        except (tk.TclError, OSError):
            pass
        self.configure(bg=window.App.BG)
        self.transient(settings_win)
        self.attributes("-topmost", True)
        self.minsize(S(560), S(360))

        # bottom bar first, so it always stays visible
        bottom = tk.Frame(self, bg=window.App.BG)
        bottom.pack(side="bottom", fill="x", padx=S(18), pady=(S(8), S(14)))
        self.sw.flat_button(bottom, "Open folder", open_override_folder).pack(side="left")
        self.test_btn = self.sw.flat_button(bottom, "Test", self.toggle_test)
        self.test_btn.pack(side="left", padx=(S(8), 0))
        self.note = tk.Label(bottom, text="", font=(window.App.FONT, 9), fg=window.App.SUB, bg=window.App.BG,
                             anchor="w", justify="left", wraplength=S(250))
        self.note.pack(side="left", padx=(S(12), 0), fill="x", expand=True)

        tk.Label(self, text="Pictures the macro looks for", font=(window.App.FONT, 11, "bold"),
                 fg=window.App.TEXT, bg=window.App.BG, anchor="w").pack(side="top", fill="x", padx=S(18), pady=(S(14), 0))
        tk.Label(self, text="Change = edit the picture (crop it, or open a file to use instead).  "
                            "Paste = use the screenshot on your clipboard.",
                 font=(window.App.FONT, 9), fg=window.App.SUB, bg=window.App.BG, anchor="w", justify="left",
                 wraplength=S(580)).pack(side="top", fill="x", padx=S(18), pady=(0, S(8)))
        # toggle: show the Confidence sliders (the values stay in use while they are hidden)
        trow = tk.Frame(self, bg=window.App.BG)
        trow.pack(side="top", fill="x", padx=S(18), pady=(0, S(8)))
        self.v_show_conf = tk.BooleanVar(value=bool(settings.get("show_conf")))
        tsw = widgets.ToggleSwitch(trow, self.v_show_conf, self.on_show_conf, parent_bg=window.App.BG)
        tsw.pack(side="left")
        tlbl = tk.Label(trow, text="Show confidence sliders", font=(window.App.FONT, 10), fg=window.App.TEXT,
                        bg=window.App.BG, cursor="hand2")
        tlbl.pack(side="left", padx=(S(10), 0))
        tlbl.bind("<Button-1>", tsw.flip)
        self._build_master()

        # one tab: the pictures your macros use
        self.tab = "Macros"
        tabs = tk.Frame(self, bg=window.App.BG)
        tabs.pack(side="top", fill="x", padx=S(18), pady=(0, S(8)))
        self.tabs_frame = tabs
        self._place_master()
        self.tab_btns = {}
        for name in ("Macros",):
            lb = tk.Label(tabs, text=name, font=(window.App.FONT, 10, "bold"), padx=S(18), pady=S(5),
                          cursor="hand2")
            lb.pack(side="left", padx=(0, S(6)))
            lb.bind("<Button-1>", lambda _e, n=name: self.set_tab(n))
            self.tab_btns[name] = lb
        self._style_tabs()

        wrap = tk.Frame(self, bg=window.App.BG)
        wrap.pack(side="top", fill="both", expand=True, padx=(S(18), S(8)))
        self.canvas = tk.Canvas(wrap, bg=window.App.BG, highlightthickness=0, bd=0)
        self.scroll = ttk.Scrollbar(wrap, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scroll.set)
        self.scroll.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=window.App.BG)
        self.inner_id = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>",
                        lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>",
                         lambda e: self.canvas.itemconfigure(self.inner_id, width=e.width))
        self.bind("<MouseWheel>", self._wheel)

        self.refresh()
        self.update_idletasks()
        x, y = settings_win.winfo_x() + 30, settings_win.winfo_y() + 30
        self.geometry(f"{S(640)}x{min(S(640), self.winfo_screenheight() - 80)}+{x}+{y}")
        animation.remember_window(self, "pictures")
        titlebar.style_title_bar(self, window.App.BG)
        self.protocol("WM_DELETE_WINDOW", lambda: animation.fade_close(self))
        navigation.nav_attach(self, "images", settings_win.app)
        animation.reveal_window(self)
        self.lift()
        self.focus_force()

    # ----- confidence sliders -----
    def _build_master(self):
        """The slider on top: moving it sets the confidence of EVERY picture to that value."""
        from ymir.ui.app import window
        from ymir.ui import image_editor
        box = tk.Frame(self, bg=window.App.CARD, highlightbackground=window.App.BORDER,
                       highlightthickness=window.App.CARD_BW)
        self.master_box = box                 # packed by _place_master() while the toggle is on
        top = tk.Frame(box, bg=window.App.CARD)
        top.pack(fill="x", padx=S(12), pady=(S(8), 0))
        tk.Label(top, text="Confidence - all pictures", font=(window.App.FONT, 10, "bold"), fg=window.App.TEXT,
                 bg=window.App.CARD, anchor="w").pack(side="left")
        reset = tk.Label(top, text="Reset all", font=(window.App.FONT, 8), fg=window.App.SUB, bg=window.App.CARD,
                         cursor="hand2")
        reset.pack(side="right")
        reset.bind("<Button-1>", lambda _e: self.reset_all_conf())
        reset.bind("<Enter>", lambda _e: reset.configure(fg=window.App.TEXT))
        reset.bind("<Leave>", lambda _e: reset.configure(fg=window.App.SUB))
        row = tk.Frame(box, bg=window.App.CARD)
        row.pack(fill="x", padx=S(12), pady=(S(2), 0))
        self.master_val = tk.Label(row, text="", font=(window.App.FONT, 10, "bold"), fg=window.App.TEXT,
                                   bg=window.App.CARD, width=6, anchor="e")
        self.master_val.pack(side="right")
        avg, _same = self._avg_conf()
        self.master_slider = image_editor.ConfSlider(row, avg, None, on_change=self._master_change,
                                        on_release=self._master_release, bg=window.App.CARD)
        self.master_slider.pack(side="left", fill="x", expand=True)
        tk.Label(box, text="Higher = stricter (fewer false hits). Lower = the picture is found more "
                           "easily. This one sets every picture to the same value; the tick on a "
                           "slider marks its default (double-click a slider to go back to it).",
                 font=(window.App.FONT, 8), fg=window.App.SUB, bg=window.App.CARD, anchor="w", justify="left",
                 wraplength=S(580)).pack(fill="x", padx=S(12), pady=(0, S(8)))
        self._update_master_label()

    def _place_master(self):
        """Show / hide the all-pictures slider according to the toggle."""
        try:
            if settings.get("show_conf"):
                self.master_box.pack(side="top", fill="x", padx=S(18), pady=(0, S(8)),
                                     before=self.tabs_frame)
            else:
                self.master_box.pack_forget()
        except tk.TclError:
            pass

    def on_show_conf(self):
        settings["show_conf"] = bool(self.v_show_conf.get())
        save_stats()
        self._place_master()
        self.refresh()                        # the rows add / drop their sliders

    def _avg_conf(self):
        vals = [image_conf(n) for n in self.names] or [CUSTOM_IMG_THRESHOLD]
        return sum(vals) / len(vals), (max(vals) - min(vals)) < 0.005

    def _update_master_label(self, move=True):
        avg, same = self._avg_conf()
        self.master_val.configure(text=f"{avg:.2f}" if same else f"~{avg:.2f}")
        if move:
            self.master_slider.set(avg)

    def _master_change(self, v):
        for n in self.names:
            set_image_conf(n, v)
        for slider, upd in self.row_conf.values():
            slider.set(v)
            upd(v)
        self.master_val.configure(text=f"{v:.2f}")

    def _master_release(self, _v):
        save_stats()
        self._update_master_label()

    def reset_all_conf(self):
        settings["image_conf"] = {}
        save_stats()
        self.note.configure(text="Every picture is back on its default confidence.", fg="#34d399")
        self.refresh()
        self._update_master_label()

    def _conf_row(self, parent, filename):
        """The Confidence slider of one picture (under its row)."""
        from ymir.ui.app import window
        from ymir.ui import image_editor
        default = image_conf_default(filename)
        conf = tk.Frame(parent, bg=window.App.CARD)
        conf.pack(fill="x", padx=S(10), pady=(0, S(8)))
        tk.Label(conf, text="Confidence", font=(window.App.FONT, 8), fg=window.App.SUB,
                 bg=window.App.CARD).pack(side="left")
        back = tk.Label(conf, text="", font=(window.App.FONT, 10), fg=window.App.SUB, bg=window.App.CARD,
                        cursor="hand2", width=2)
        back.pack(side="right")
        val = tk.Label(conf, text="", font=(window.App.FONT, 9, "bold"), fg=window.App.TEXT, bg=window.App.CARD,
                       width=5, anchor="e")
        val.pack(side="right")

        def upd(v):
            val.configure(text=f"{v:.2f}")
            back.configure(text="\u21ba" if abs(v - default) >= 0.005 else "")

        def changed(v):
            set_image_conf(filename, v)
            upd(v)
            self._update_master_label()

        slider = image_editor.ConfSlider(conf, image_conf(filename), default, on_change=changed,
                            on_release=lambda _v: save_stats(), bg=window.App.CARD)
        slider.pack(side="left", fill="x", expand=True, padx=S(8))
        upd(image_conf(filename))
        self.row_conf[filename] = (slider, upd)

        def back_to_default(_e=None):
            slider.set(default)
            changed(default)
            save_stats()
        back.bind("<Button-1>", back_to_default)
        return conf

    def _wheel(self, e):
        self.canvas.yview_scroll(-1 if e.delta > 0 else 1, "units")

    def _style_tabs(self):
        from ymir.ui.app import window
        for name, lb in self.tab_btns.items():
            on = name == self.tab
            lb.configure(bg=window.App.ACCENT_BG if on else window.App.CARD,
                         fg="#ffffff" if on else window.App.SUB)

    def set_tab(self, name, force=False):
        if name == self.tab and not force:
            return
        self.tab = name
        self._style_tabs()
        self.refresh()
        self.canvas.yview_moveto(0)

    def _thumb(self, filename):
        """(PhotoImage or None, is_custom). Shows the user's picture if there is one."""
        mine = override_path(filename)
        path = picture_path(filename)
        img = _read_image(path) if path else None
        if img is None:
            return None, bool(mine)
        h, w = img.shape[:2]
        k = min(self.THUMB_W / w, self.THUMB_H / h, 3.0)
        img = cv2.resize(img, (max(1, int(w * k)), max(1, int(h * k))),
                         interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC)
        ok, buf = cv2.imencode(".png", img)
        if not ok:
            return None, bool(mine)
        return tk.PhotoImage(data=base64.b64encode(buf.tobytes())), bool(mine)

    def refresh(self):
        from ymir.ui.app import window
        top = self.canvas.yview()[0]
        for child in self.inner.winfo_children():
            child.destroy()
        self.thumbs = []
        self.indicators = {}
        self.row_conf = {}
        self.names = all_picture_names()
        self.test_dirty = True            # (a picture may have changed: the test loads them again)
        if self.tab == "Macros":
            self._macro_head()
            pics = macro_picture_list()
            for name, users in pics:
                self._row(name, name, users=users)
            if not pics:
                tk.Label(self.inner, text="No macro pictures yet. Use 'find' / 'imgclick' in a custom "
                                          "macro, or press Add picture.", font=(window.App.FONT, 9),
                         fg=window.App.SUB, bg=window.App.BG, anchor="w", justify="left",
                         wraplength=S(440)).pack(fill="x", pady=(S(8), 0))
        else:
            for label, filename in ASSET_LIST:
                if label.startswith("Loot:") == (self.tab == "Loot"):
                    self._row(label, filename)
        self.update_idletasks()
        self.canvas.yview_moveto(top)

    def _macro_head(self):
        """Top of the Macros tab: what it is for + the buttons that add a new picture."""
        from ymir.ui.app import window
        head = tk.Frame(self.inner, bg=window.App.BG)
        head.pack(fill="x", pady=(0, S(4)))
        tk.Label(head, text="Pictures your custom macros look for (find / imgclick). They live in "
                            "asset_override: send them along with the .ymir file, and whoever "
                            "runs the macro sees them here.",
                 font=(window.App.FONT, 9), fg=window.App.SUB, bg=window.App.BG, anchor="w", justify="left",
                 wraplength=S(440)).pack(fill="x", pady=(0, S(6)))
        btns = tk.Frame(head, bg=window.App.BG)
        btns.pack(fill="x")
        self.sw.flat_button(btns, "Add picture", self.add_image).pack(side="left")
        self.sw.flat_button(btns, "Paste as new", self.paste_new_image).pack(side="left", padx=(S(6), 0))

    def _row(self, label, filename, users=None):
        """users = None for the macro's own pictures; a list (maybe empty) of macro names for a row
        of the Macros tab."""
        from ymir.ui.app import window
        photo, custom = self._thumb(filename)
        in_macro_tab = users is not None
        has_builtin = os.path.isfile(asset_path(filename))
        row = tk.Frame(self.inner, bg=window.App.CARD, highlightbackground=window.App.BORDER,
                       highlightthickness=window.App.CARD_BW)
        row.pack(fill="x", pady=S(3))
        top = tk.Frame(row, bg=window.App.CARD)
        top.pack(fill="x")
        box = tk.Frame(top, bg=window.App.LOGBG, width=self.THUMB_W + 8, height=self.THUMB_H + 8)
        box.pack(side="left", padx=S(8), pady=S(8))
        box.pack_propagate(False)
        if photo is not None:
            self.thumbs.append(photo)
            tk.Label(box, image=photo, bg=window.App.LOGBG, bd=0).pack(expand=True)
        else:
            tk.Label(box, text="no picture", font=(window.App.FONT, 8), fg=window.App.SUB,
                     bg=window.App.LOGBG).pack(expand=True)
        info = tk.Frame(top, bg=window.App.CARD)
        info.pack(side="left", fill="x", expand=True, padx=(0, S(6)))
        title = tk.Frame(info, bg=window.App.CARD)
        title.pack(fill="x")
        tk.Label(title, text=label, font=(window.App.FONT, 10), fg=window.App.TEXT, bg=window.App.CARD,
                 anchor="w").pack(side="left")
        if self.testing:                  # the live "Seen / Not seen" light, only while Test is on
            ind = tk.Label(title, text="", font=(window.App.FONT, 8, "bold"), bg=window.App.CARD, anchor="w")
            ind.pack(side="left", padx=(S(10), 0))
            self.indicators[filename] = ind
            self._paint(filename, ind)
        if in_macro_tab:
            state_txt = ("Your picture" if custom else "Built-in" if has_builtin
                         else "Missing - add your picture")
            if users:
                state_txt += "  -  used by: " + ", ".join(users)
            bad = not custom and not has_builtin
            tk.Label(info, text=state_txt, font=(window.App.FONT, 8), wraplength=S(230), justify="left",
                     fg="#f87171" if bad else window.App.ACCENT if custom else window.App.SUB,
                     bg=window.App.CARD, anchor="w").pack(fill="x")
        else:
            tk.Label(info, text="Your picture" if custom else "Built-in", font=(window.App.FONT, 8),
                     fg=window.App.ACCENT if custom else window.App.SUB, bg=window.App.CARD, anchor="w").pack(fill="x")
        btns = tk.Frame(top, bg=window.App.CARD)
        btns.pack(side="right", padx=S(10))
        top_btns = tk.Frame(btns, bg=window.App.CARD)
        top_btns.pack()
        self.sw.flat_button(top_btns, "Change",
                            lambda f=filename, l=label: self.change(f, l)).pack(side="left")
        self.sw.flat_button(top_btns, "Paste",
                            lambda f=filename, l=label: self.paste(f, l)).pack(side="left",
                                                                               padx=(S(4), 0))
        if custom:
            reset = tk.Label(btns, text="Reset" if (has_builtin or not in_macro_tab) else "Remove",
                             font=(window.App.FONT, 8), fg=window.App.SUB, bg=window.App.CARD, cursor="hand2")
            reset.pack(pady=(S(4), 0))
            reset.bind("<Button-1>", lambda _e, f=filename, l=label: self.reset(f, l))
            reset.bind("<Enter>", lambda _e, w=reset: w.configure(fg=window.App.TEXT))
            reset.bind("<Leave>", lambda _e, w=reset: w.configure(fg=window.App.SUB))
        conf = self._conf_row(row, filename) if settings.get("show_conf") else None
        for w in (row, top, info, box, conf):
            if w is not None:
                w.bind("<MouseWheel>", self._wheel)

    # ----- Test: is the picture on the screen right now? -----
    def _paint(self, filename, lbl):
        from ymir.ui.app import window
        v = self.test_seen.get(filename, "wait")
        if v == "wait":
            lbl.configure(text="\u2026 checking", fg=window.App.SUB)
        elif v is None:
            lbl.configure(text="no picture", fg=window.App.SUB)
        elif v:
            lbl.configure(text="\u25cf Seen", fg="#34d399")
        else:
            lbl.configure(text="\u25cb Not seen", fg=window.App.SUB)

    def toggle_test(self):
        self.stop_test() if self.testing else self.start_test()

    def start_test(self):
        from ymir.ui.app import window
        events._scale = _screen_scale()          # your own pictures are scaled with it when they are loaded
        self.testing = True
        self.test_seen = {}
        self.test_dirty = True
        self.test_rect = (self.winfo_rootx(), self.winfo_rooty(), self.winfo_width(), self.winfo_height())
        self.test_stop = threading.Event()
        threading.Thread(target=self._test_worker, args=(self.test_stop,), daemon=True).start()
        self.test_btn.configure(text="Stop test", fg="#34d399")
        self.note.configure(text="Test is on: open the game and the lights show what the macro "
                                 "sees. Seen pictures are also printed in the log.", fg=window.App.SUB)
        log("Asset test: ON - looking for the pictures on your screen")
        self.refresh()                    # adds the indicators
        self.test_job = self.after(250, self._poll_test)

    def stop_test(self):
        from ymir.ui.app import window
        if self.test_stop:
            self.test_stop.set()
            self.test_stop = None
        if self.test_job:
            try:
                self.after_cancel(self.test_job)
            except tk.TclError:
                pass
            self.test_job = None
        if not self.testing:
            return
        self.testing = False
        try:
            self.test_btn.configure(text="Test", fg=window.App.ACCENT_TEXT)
            self.note.configure(text="Test stopped.", fg=window.App.SUB)
            self.refresh()                # removes the indicators
        except tk.TclError:
            pass                          # the window is closing
        log("Asset test: OFF")

    def _poll_test(self):
        self.test_job = None
        if not self.testing:
            return
        try:
            self.test_rect = (self.winfo_rootx(), self.winfo_rooty(),
                              self.winfo_width(), self.winfo_height())
            for filename, lbl in list(self.indicators.items()):
                self._paint(filename, lbl)
        except tk.TclError:
            return
        self.test_job = self.after(250, self._poll_test)

    def _test_worker(self, stop):
        """Own thread + own screen grabber, so it never gets in the way of the macro. Looks at the
        screen about 3 times a second and logs \"<file> is seen\" when a picture shows up."""
        try:
            sct = mss.mss()
        except Exception as e:  # noqa: BLE001
            log(f"Asset test: could not read the screen ({e})")
            return
        try:
            mon = pick_monitor(sct.monitors)
            scale = FORCE_SCALE if FORCE_SCALE else mon["height"] / BASE_HEIGHT
            entries, was_seen = None, set()
            while not stop.is_set():
                if entries is None or self.test_dirty:
                    self.test_dirty = False
                    entries = asset_test_entries()
                img = cv2.cvtColor(np.array(sct.grab(mon)), cv2.COLOR_BGRA2BGR)
                if IS_MAC and img.shape[1] != mon["width"]:
                    img = cv2.resize(img, (mon["width"], mon["height"]), interpolation=cv2.INTER_AREA)
                rect = self.test_rect
                if rect:                  # black out this window: its thumbnails would match themselves
                    x0, y0 = max(0, rect[0] - mon["left"]), max(0, rect[1] - mon["top"])
                    x1, y1 = x0 + rect[2] + 8, y0 + rect[3] + 8
                    img[y0:y1, x0:x1] = 0
                if abs(scale - 1.0) > 0.01:
                    interp = cv2.INTER_AREA if scale > 1 else cv2.INTER_CUBIC
                    img = cv2.resize(img, None, fx=1 / scale, fy=1 / scale, interpolation=interp)
                result = asset_test_scan(img, entries, scale)
                for filename, v in result.items():
                    if v and filename not in was_seen:
                        log(f"{filename} is seen")
                was_seen = {f for f, v in result.items() if v}
                self.test_seen = result
                stop.wait(0.3)
        except Exception as e:  # noqa: BLE001
            log(f"Asset test stopped: {e}")
        finally:
            try:
                sct.close()
            except Exception:  # noqa: BLE001
                pass

    def destroy(self):
        if self.test_stop:
            self.test_stop.set()
            self.test_stop = None
        if self.test_job:
            try:
                self.after_cancel(self.test_job)
            except tk.TclError:
                pass
            self.test_job = None
        super().destroy()

    def change(self, filename, label):
        """Change = edit the picture in its own window (a built-in one is copied into asset_override
        when saved). Not part of 'Less windows': it never replaces this window."""
        from ymir.ui import image_editor
        win = self.editor_win
        try:
            if win is not None and win.winfo_exists():
                win.lift()
                win.focus_force()
                self.note.configure(text="Finish or close the open picture editor first.",
                                    fg="#f87171")
                return
        except tk.TclError:
            pass
        mine = override_path(filename)
        path = picture_path(filename)
        img = _read_image(path) if path else None        # None: nothing yet, the editor has Open
        if self.testing:                  # the editor shows the picture: it would match itself
            self.stop_test()
        self.editor_win = image_editor.ImageEditorWindow(self, filename, label, img, from_builtin=not mine)

    def edited(self, filename, label):
        """The editor saved a picture."""
        self.note.configure(text=f"{label}: your edited picture is saved.", fg="#34d399")
        self.refresh()

    def paste(self, filename, label):
        """Use the screenshot on the clipboard (Win+Shift+S, then Paste)."""
        img = clipboard_image()
        if img is None:
            self.note.configure(text="No screenshot on the clipboard. Take one first "
                                     "(Win+Shift+S), then press Paste.", fg="#f87171")
        elif save_override_image(img, filename):
            self.note.configure(text=f"{label}: pasted from the clipboard.", fg="#34d399")
            self.refresh()
        else:
            self.note.configure(text="Could not save the picture.", fg="#f87171")

    def _ask_image_name(self, default):
        """Ask what a new macro picture is called (the name a script uses: find NAME). None = cancelled."""
        raw = simpledialog.askstring("ymir", "Name of this picture (your macro uses it like: "
                                             "find NAME).", initialvalue=default, parent=self)
        self.lift()
        if not raw:
            return None
        name = safe_image_name(raw)
        if not name:
            self.note.configure(text="That is not a usable name.", fg="#f87171")
            return None
        if name in {f for _l, f in ASSET_LIST}:
            self.note.configure(text=f"{name} is one of the macro's own pictures - pick another name.",
                                fg="#f87171")
            return None
        if override_path(name) and not messagebox.askyesno(
                "ymir", f"{name} already exists. Replace it?", parent=self):
            self.lift()
            return None
        self.lift()
        return name

    def add_image(self):
        """Macros tab > Add picture: pick a file, name it, it is saved into asset_override."""
        path = filedialog.askopenfilename(
            parent=self, title="Pick a picture for your macro",
            filetypes=[("Pictures", "*.png *.jpg *.jpeg *.bmp"), ("All files", "*.*")])
        self.lift()
        if not path:
            return
        name = self._ask_image_name(safe_image_name(os.path.basename(path)) or "picture.png")
        if not name:
            return
        if import_override_picture(path, name):
            self.note.configure(text=f"{name} added - use it as: find {name}", fg="#34d399")
            self.refresh()
        else:
            self.note.configure(text="Could not read that picture.", fg="#f87171")

    def paste_new_image(self):
        """Macros tab > Paste as new: the screenshot on the clipboard becomes a new macro picture."""
        img = clipboard_image()
        if img is None:
            self.note.configure(text="No screenshot on the clipboard. Take one first "
                                     "(Win+Shift+S), then press Paste as new.", fg="#f87171")
            return
        name = self._ask_image_name("picture.png")
        if not name:
            return
        if save_override_image(img, name):
            self.note.configure(text=f"{name} added - use it as: find {name}", fg="#34d399")
            self.refresh()
        else:
            self.note.configure(text="Could not save the picture.", fg="#f87171")

    def reset(self, filename, label):
        if remove_override_picture(filename):
            if os.path.isfile(asset_path(filename)) or not self.tab == "Macros":
                self.note.configure(text=f"{label}: back to the built-in picture.", fg="#34d399")
            else:
                self.note.configure(text=f"{label}: picture removed.", fg="#34d399")
            self.refresh()
        else:
            self.note.configure(text="Could not remove your picture.", fg="#f87171")
