"""ymir: ui.editor.file_actions."""
from tkinter import messagebox
import math
import os
import shutil
import subprocess
import time
import tkinter as tk

from ymir.config import IS_MAC, IS_WIN
from ymir.control import running
from ymir.macros.files import (
    CUSTOM_PREFIX, MACRO_HEADER_RE, _pack, custom_dir, custom_filename, custom_path, move_pack,
    pack_dir, safe_macro_filename)
from ymir.macros.parser import count_macro_nodes, parse_macro
from ymir.macros.recorder import MacroRecorder
from ymir.macros.syntax import image_exists, macro_node_images
from ymir.monitors import macro_monitor_rect
from ymir.preferences import settings
from ymir.ui.scaling import S
from ymir import state as state_mod


class FilesMixin:
    """Part of MacroEditorWindow."""

    # ----- file -----
    def load(self):
        body = self.STARTER
        if not self.key:
            self.v_author.set("you")
        _pack["ui"] = pack_dir(self.key) if self.key else ""
        self.bind("<Destroy>", lambda e: _pack.update(ui=None) if e.widget is self else None, add="+")
        if self.key:
            try:
                with open(custom_path(self.key), "r", encoding="utf-8-sig") as fh:
                    raw = fh.read()
            except (OSError, UnicodeDecodeError) as e:
                raw = ""
                self.say(f"Could not read the file: {e}", error=True)
            meta, _prog, _err = parse_macro(raw)
            stem = os.path.splitext(custom_filename(self.key))[0]
            self.v_name.set(meta.get("name") or stem)
            if self.builtin:
                self.builtin_names = {safe_macro_filename(n).lower() for n in (self.v_name.get(), stem)}
                self.say("Built in macro: your changes are saved as a new macro.")
            self.v_author.set(meta.get("author") or "")
            self.v_tag.set("Fisch" if meta.get("tag", "").lower() == "fisch" else "None")
            kept, dropped, dropped_a = [], False, False
            for line in raw.splitlines():
                m = MACRO_HEADER_RE.match(line.strip())
                if m and m.group(1).lower() == "name" and not dropped:
                    dropped = True          # the Name box owns this line
                    continue
                if m and m.group(1).lower() == "author" and not dropped_a:
                    dropped_a = True        # ... and the Author box this one
                    continue
                if m and m.group(1).lower() == "tag":
                    continue                # the Tag dropdown owns this line
                if m and m.group(1).lower() == "type":
                    continue                # old "type: forever / once" - Settings > Repeat does that now
                kept.append(line)
            body = "\n".join(kept).strip("\n") + "\n"
        self.text.insert("1.0", body)
        self.text.edit_reset()
        self.text.edit_modified(False)

    def name_taken(self):
        return safe_macro_filename(self.v_name.get().strip()).lower() in self.builtin_names

    def paint_name(self, t):
        """Name box colours, t = 0 (normal) .. 1 (needs a new name)."""
        from ymir.ui import animation
        from ymir.ui.app import window
        edge = animation.mix_color(window.App.BORDER, "#f87171", t)
        self.name_entry.configure(highlightbackground=edge,
                                  highlightcolor=animation.mix_color(window.App.ACCENT, "#f87171", t),
                                  bg=animation.mix_color(window.App.LOGBG, "#f87171", 0.10 * t))

    def flag_name(self, step=1):
        self.name_warn.configure(text="Choose a new name to save a copy")
        steps = 8 if settings.get("animations") else 1
        self.paint_name(min(1.0, step / steps))
        if step < steps:
            self.name_fade = self.after(22, lambda: self.flag_name(step + 1))

    def flicker_name(self, ms=0):
        """No name yet: two soft red pulses, then the box stays red until something is typed."""
        self.name_warn.configure(text="Give the macro a name")
        total = 900
        if not settings.get("animations") or ms >= total:
            self.paint_name(1.0)
            return
        # three swells of 300 ms: the first two fade away again, the last one stays
        wave = (1 - math.cos(math.pi * (ms % 300) / 150)) / 2 if ms < 600 else \
            math.sin(math.pi / 2 * (ms - 600) / 300)
        self.paint_name(wave)
        self.name_fade = self.after(16, lambda: self.flicker_name(ms + 16))

    def check_name(self):
        """Typing a new name clears the red box."""
        if self.name_warn.cget("text") and not self.name_taken():
            if self.name_fade:
                self.after_cancel(self.name_fade)
            self.name_warn.configure(text="")
            self.paint_name(0.0)

    def build_text(self):
        name = self.v_name.get().strip()
        lines = []
        for line in self.text.get("1.0", "end-1c").splitlines():
            m = MACRO_HEADER_RE.match(line.strip())
            if m and m.group(1).lower() in ("name", "type", "author", "tag"):
                continue                    # only the Name / Author boxes set these (no type any more)
            lines.append(line)
        author = " ".join(self.v_author.get().split())
        head = f"name: {name}\n" + (f"author: {author}\n" if author else "")
        head += "tag: fisch\n" if self.v_tag.get() == "Fisch" else ""
        self.HEAD_LINES = head.count("\n")      # so error line numbers match the editor
        return name, head + "\n".join(lines).rstrip() + "\n"

    def save(self):
        if self._active_tab == "blocks":
            self._flush_blocks_to_text()
        name, text = self.build_text()
        if not name:
            self.say("Give the macro a name first.", error=True)
            if self.name_fade:
                self.after_cancel(self.name_fade)
            self.flicker_name()
            self.name_entry.focus_set()
            return
        if self.name_taken():
            if self.name_fade:
                self.after_cancel(self.name_fade)
            self.flag_name()
            self.name_entry.focus_set()
            self.name_entry.select_range(0, "end")
            return
        _meta, _prog, errors = parse_macro(text)
        if errors:
            self.show_errors(errors)
            return
        fname = safe_macro_filename(name)
        path = os.path.join(custom_dir(), fname)
        replacing = False       # another macro's file is being overwritten
        if os.path.exists(path) and fname != self.orig_file:
            if not messagebox.askyesno("ymir", f"{fname} already exists. Replace it?\n"
                                       "Its guide and pictures are replaced too.", parent=self):
                return
            old = os.path.join(custom_dir(), os.path.basename(self.orig_file or ""))
            replacing = not (self.orig_file and os.path.isfile(old) and os.path.samefile(old, path))
        try:
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.write(text)
            os.replace(tmp, path)           # never leaves a half-written file behind
            if replacing:
                shutil.rmtree(os.path.splitext(path)[0], ignore_errors=True)
            if self.orig_file and self.orig_file != fname:      # renamed: remove the old file
                old = os.path.join(custom_dir(), os.path.basename(self.orig_file))
                # (a change of capitals only is the same file on Windows)
                if os.path.isfile(old) and not os.path.samefile(old, path):
                    os.remove(old)
                move_pack(old, path)
            if self.builtin:        # bring its guide and pictures along
                source = pack_dir(self.builtin)
                if os.path.isdir(source):
                    shutil.copytree(source, os.path.splitext(path)[0], dirs_exist_ok=True)
                self.builtin, self.builtin_names = None, set()
            self.orig_file, self.key = fname, CUSTOM_PREFIX + fname     # it exists from here on
            _pack["ui"] = pack_dir(self.key)
            self.save_guide(pack_dir(self.key))
        except OSError as e:
            self.say(f"Could not save: {e}", error=True)
            return
        self.text.edit_modified(False)
        self.sw.macro_saved(CUSTOM_PREFIX + fname)
        self.sw.say(f"Saved {fname} - it is the picked config now", good=True)
        self.destroy()

    def delete(self):
        name = self.v_name.get().strip() or self.orig_file
        if not messagebox.askyesno("ymir", f"Delete '{name}'?\nThe .ymir file is removed for good.",
                                   parent=self):
            return
        try:
            os.remove(custom_path(self.key))
            shutil.rmtree(pack_dir(self.key), ignore_errors=True)
        except OSError as e:
            self.say(f"Could not delete: {e}", error=True)
            return
        self.sw.macro_deleted(self.key)
        self.sw.say(f"Deleted {name}", good=True)
        self.destroy()

    def open_folder(self):
        folder = custom_dir()
        try:
            if IS_WIN:
                os.startfile(folder)    # noqa
            else:
                subprocess.Popen(["open" if IS_MAC else "xdg-open", folder])
        except Exception:  # noqa: BLE001
            self.say(folder)

    def close(self):
        from ymir.ui import animation
        if self.rec is not None:
            return                          # recording: finish that first (the stop key)
        if self._state() != getattr(self, "_snap", None) and not messagebox.askyesno(
                "ymir", "Close without saving your changes?", parent=self):
            return
        animation.fade_close(self)

    def _state(self):
        """Everything the user can change: name, author, the script (as lines, so indentation and
        switching tabs don't count) and the guide."""
        if self._active_tab == "blocks":
            script = [ln for ln in (b.to_line() for b in self._blocks) if ln is not None]
        else:
            script = self._text_to_lines()
        return (self.v_name.get().strip(), " ".join(self.v_author.get().split()), tuple(script),
                self.v_tag.get(), self.guide_text.get("1.0", "end-1c").strip())

    # ----- checking -----
    def show_errors(self, errors):
        if self._active_tab == "guide":
            self._switch_tab("script")          # the problem is in the script: show it
        self.text.tag_remove("bad", "1.0", "end")
        # line numbers of the file = line numbers here + HEAD_LINES (name: / type: are added on top)
        for no, _msg in errors:
            ln = no - self.HEAD_LINES
            if ln >= 1:
                self.text.tag_add("bad", f"{ln}.0", f"{ln}.end+1c")
        no, msg = errors[0]
        more = f"  (+{len(errors) - 1} more)" if len(errors) > 1 else ""
        self.say(f"Line {max(1, no - self.HEAD_LINES)}: {msg}{more}", error=True)
        self.text.see(f"{max(1, no - self.HEAD_LINES)}.0")

    def check(self):
        if self._active_tab == "blocks":
            self._flush_blocks_to_text()
        self.text.tag_remove("bad", "1.0", "end")
        _name, text = self.build_text()
        _meta, prog, errors = parse_macro(text)
        if errors:
            self.show_errors(errors)
        else:
            msg = f"Looks good - {count_macro_nodes(prog)} command(s)."
            missing = [n for n in macro_node_images(prog) if not image_exists(n)]
            if missing:
                self.say(f"{msg} Missing picture(s): {', '.join(missing)} - add them with the "
                         "Images button.", warn=True)
            else:
                self.say(msg, good=True)

    # ----- helpers for the text box -----
    def insert_lines(self, lines):
        if self.text.index("insert").split(".")[1] != "0":
            self.text.insert("insert", "\n")
        self.text.insert("insert", "\n".join(lines) + "\n")
        self.text.see("insert")
        self.highlight()

    def pick_click(self):
        from ymir.ui import spot_picker
        def picked(x, y):
            self.insert_lines([f"click {x} {y}"])
            self.say(f"Added: click {x} {y}", good=True)
            self.deiconify()
            self.lift()
        spot_picker.pick_screen_spot(self, "Click the spot the macro should click   (Esc to cancel)", picked)

    # ----- recording -----
    def start_record(self):
        from ymir.ui.app import window
        if running():
            self.say("Stop the macro before recording.", error=True)
            return
        if self.rec is not None:
            return
        self.rec = MacroRecorder(use_binds=False)
        try:
            self.rec.start()
        except Exception as e:  # noqa: BLE001
            self.rec = None
            self.say(f"Could not start recording: {type(e).__name__}: {e}", error=True)
            return
        self.withdraw()
        self._sw_was_shown = self.sw.state() != "withdrawn"
        self.sw.withdraw()                      # nothing of ymir in the way of the game
        ind = tk.Toplevel(self.sw.app.root)
        self.indicator = ind
        ind.overrideredirect(True)
        ind.attributes("-topmost", True)
        ind.configure(bg="#111111", highlightthickness=1, highlightbackground="#ef4444")
        self.ind_label = tk.Label(ind, text="", font=(window.App.FONT, 11, "bold"), fg="#ffffff",
                                  bg="#111111", padx=S(14), pady=S(8))
        self.ind_label.pack(side="left")
        stop = tk.Label(ind, text="Stop", font=(window.App.FONT, 10, "bold"), fg="#ffffff", bg="#ef4444",
                        padx=S(12), pady=S(8), cursor="hand2")
        stop.pack(side="left")
        stop.bind("<Button-1>", lambda _e: setattr(self.rec, "stop_requested", True))
        self.ind_label.configure(text="Recording starts in 3 ... switch to the game")
        ind.update_idletasks()
        ml, mt, mw, _mh = macro_monitor_rect(self)
        w, h = ind.winfo_reqwidth() + 60, ind.winfo_reqheight()
        x, y = ml + (mw - w) // 2, mt + 8
        ind.geometry(f"{w}x{h}{x:+d}{y:+d}")
        self.rec.ignore = (x, y, x + w, y + h)
        self.countdown(3)

    def countdown(self, n):
        if self.rec is None:
            return
        if n > 0:
            self.ind_label.configure(text=f"Recording starts in {n} ... switch to the game")
            self.after(1000, lambda: self.countdown(n - 1))
            return
        self.ind_label.configure(text=f"\u25cf REC   press {state_mod.RECORD_KEY.upper()} to stop")
        self.rec.begin()
        self.poll_record()

    def poll_record(self):
        if self.rec is None:
            return
        if self.rec.stop_requested:
            self.finish_record()
            return
        self.after(80, self.poll_record)

    def finish_record(self):
        rec, self.rec = self.rec, None
        try:
            lines = rec.to_lines()
        finally:
            rec.stop()                          # also binds F8 / F6 / F7 again
        if self.indicator is not None:
            self.indicator.destroy()
            self.indicator = None
        if getattr(self, "_sw_was_shown", True):
            self.sw.deiconify()                 # (with Less windows it stays hidden under the editor)
        self.deiconify()
        self.lift()
        self.focus_force()
        self.sw.app.keep_settings_on_top()
        if not lines:
            self.say("Nothing was recorded - press some keys while it counts as recording.",
                     error=True)
            return
        self.insert_lines(["# recorded " + time.strftime("%Y-%m-%d %H:%M")] + lines)
        extra = ""
        if rec.skipped:
            extra += f" Skipped keys the macro can't press: {', '.join(sorted(rec.skipped))}."
        if not rec.mouse_ok:
            extra += " Mouse clicks can't be recorded on this system."
        self.say(f"Recorded {len(lines)} line(s). Mouse movement is not recorded - "
                 f"use moverel for camera turns.{extra}", good=True)

    def say(self, msg, error=False, good=False, warn=False):
        from ymir.ui.app import window
        self.note.configure(text=msg, fg="#f87171" if error else "#34d399" if good
                            else "#fbbf24" if warn else window.App.SUB)
        if self.say_job:
            self.after_cancel(self.say_job)
            self.say_job = None
        if msg and not error:
            self.say_job = self.after(8000 if not warn else 14000,
                                      lambda: self.note.configure(text=""))
