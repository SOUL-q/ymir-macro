"""ymir: ui.editor.text_editing."""
import re
import tkinter as tk

from ymir.macros.files import MACRO_HEADER_RE, MACRO_INDENT, normalize_macro_type
from ymir.macros.syntax import (
    _strip_macro_comment, image_exists, normalize_image_name, resolve_macro_key)


class TextMixin:
    """Part of MacroEditorWindow."""

    def hl_soon(self, _event=None):
        """Colour the text a moment after the last change (one pass, however fast you type)."""
        if self.hl_job:
            self.after_cancel(self.hl_job)
        self.hl_job = self.after(60, self.highlight)

    def _img_tag(self, word, cache):
        """hl_img when the picture exists, hl_imgbad when it doesn't (None: not a picture name)."""
        name = normalize_image_name(word)
        if name is None:
            return None
        if name not in cache:
            cache[name] = image_exists(name)
        return "hl_img" if cache[name] else "hl_imgbad"

    def _hl_line(self, t, ln, line, cache):
        """Colour one line of code (indentation is just spaces and is skipped)."""
        cut = len(line)
        m = re.search(r"(^|\s)(#(?![0-9a-fA-F]{6}(?:\s|$))|//)", line)    # a comment starts at # or // (after a space)
        if m:
            cut = m.start(2)
            t.tag_add("hl_comment", f"{ln}.{cut}", f"{ln}.{len(line)}")
        code = line[:cut]

        def mark(tag, a, b):
            t.tag_add(tag, f"{ln}.{a}", f"{ln}.{b}")

        h = MACRO_HEADER_RE.match(code.strip())
        if h:
            a = code.index(h.group(1))
            mark("hl_header", a, a + len(h.group(1)) + 1)       # "name:"
            if h.group(1).lower() == "type":
                v = code.index(h.group(2), a + len(h.group(1))) if h.group(2) else -1
                if v >= 0:
                    mark("hl_key" if normalize_macro_type(h.group(2)) else "hl_imgbad", v, v + len(h.group(2)))
            return
        tokens = list(re.finditer(r"\S+", code))
        if not tokens:
            return
        first = tokens[0]
        cmd = first.group().lower()
        if cmd.endswith("()"):
            cmd = cmd[:-2]                              # retry()  ->  retry
        if cmd in self.HL_FLOW:
            mark("hl_flow", first.start(), first.end())
        elif cmd in self.HL_CMDS and cmd != "find":
            mark("hl_cmd", first.start(), first.end())
        else:
            return                                      # unknown command: left plain (Check flags it)
        if cmd in self.HL_TEXT_CMDS:
            if len(tokens) > 1:
                mark("hl_text", tokens[1].start(), len(code.rstrip()))
            return
        prev = ""
        for i, tok in enumerate(tokens[1:]):
            word = tok.group().lower()
            if cmd in ("if", "listen"):
                if word in ("every", "cooldown"):
                    mark("hl_flow", tok.start(), tok.end())
                elif word == "find":
                    mark("hl_cmd", tok.start(), tok.end())
                elif prev == "find":
                    tag = self._img_tag(tok.group(), cache)
                    if tag:
                        mark(tag, tok.start(), tok.end())
                elif word in self.HL_COND:
                    mark("hl_flow", tok.start(), tok.end())
            elif i == 0 and cmd == "imgclick":
                tag = self._img_tag(tok.group(), cache)
                if tag:
                    mark(tag, tok.start(), tok.end())
            elif i == 0 and cmd in self.HL_KEY_CMDS:
                if resolve_macro_key(word):
                    mark("hl_key", tok.start(), tok.end())
            elif word in ("left", "right") and cmd in ("click", "spamclick", "imgclick"):
                mark("hl_key", tok.start(), tok.end())
            elif self.HL_NUM_RE.match(word):
                mark("hl_num", tok.start(), tok.end())
            prev = word

    def highlight(self):
        self.hl_job = None
        t = self.text
        for tag in self.HL_STYLES:
            t.tag_remove(tag, "1.0", "end")
        cache = {}
        for ln, line in enumerate(t.get("1.0", "end-1c").split("\n"), 1):
            self._hl_line(t, ln, line, cache)

    def _first_word(line):
        words = _strip_macro_comment(line).lower().split()
        return words[0] if words else ""

    def on_return(self, _event=None):
        """Enter keeps the indentation of the line above (one level deeper after if / else / repeat)."""
        t = self.text
        before = t.get("insert linestart", "insert")
        indent = re.match(r"[ \t]*", before).group()
        if self._first_word(before) in ("step", "if", "else", "repeat", "initial", "listen", "together", "also", "schedule"):
            indent += MACRO_INDENT
        t.insert("insert", "\n" + indent)
        t.see("insert")
        self.hl_soon()
        return "break"

    def on_tab(self, _event=None):
        self.text.insert("insert", MACRO_INDENT)
        self.hl_soon()
        return "break"

    def on_shift_tab(self, _event=None):
        t = self.text
        ln = t.index("insert").split(".")[0]
        line = t.get(f"{ln}.0", f"{ln}.end")
        cut = len(line) - len(line.lstrip(" "))
        cut = min(cut, len(MACRO_INDENT))
        if cut:
            t.delete(f"{ln}.0", f"{ln}.{cut}")
        self.hl_soon()
        return "break"

    def on_key_release(self, event=None):
        """Typing 'end' / 'else' at the start of an indented line pulls it back one level."""
        t = self.text
        if event is not None and event.keysym in ("d", "D", "e", "E"):
            ln = t.index("insert").split(".")[0]
            line = t.get(f"{ln}.0", f"{ln}.end")
            if (line.strip().lower() in ("end", "else", "also") and line.startswith(MACRO_INDENT)
                    and t.compare("insert", "==", f"{ln}.end")):
                t.delete(f"{ln}.0", f"{ln}.{len(MACRO_INDENT)}")
        self.hl_soon()

    def tidy(self):
        """Indent the whole script by its if / else / repeat blocks."""
        t = self.text
        pos = t.index("insert")
        level, out = 0, []
        for raw in t.get("1.0", "end-1c").split("\n"):
            word = self._first_word(raw)
            if word in ("end", "else", "also"):
                level = max(0, level - 1)
            out.append(MACRO_INDENT * level + raw.strip() if raw.strip() else "")
            if word in ("step", "if", "else", "repeat", "initial", "listen", "together", "also", "schedule"):
                level += 1
        new = "\n".join(out)
        if new != t.get("1.0", "end-1c"):
            t.edit_separator()
            t.delete("1.0", "end")
            t.insert("1.0", new)
            t.edit_separator()
        try:
            t.mark_set("insert", pos)
        except tk.TclError:
            pass
        self.highlight()
        self.say("Indentation fixed.", good=True)
