"""ymir: ui.settings.keys_tab."""
import tkinter as tk

from ymir.control import running
from ymir.events import ev
from ymir.hotkeys import register_hotkeys, unregister_hotkeys
from ymir.monitors import list_monitors
from ymir.platform_input import keyboard
from ymir.preferences import BIND_LABELS, DEFAULT_KEYBINDS, HOTKEY_BINDS, apply_settings, settings
from ymir.stats_store import save_stats
from ymir.ui.controls import KeyButton, ModernDropdown
from ymir.ui.scaling import S


class KeysTab:
    """Part of SettingsWindow."""

    # ----- keybinds tab -----
    def build_keys(self, page):
        from ymir.ui.app import window
        c = self.card(page, "HOTKEYS", "Work even while another program is focused.")
        for bind_id, (label, _default) in HOTKEY_BINDS.items():
            self.key_row(c, bind_id, label)
        reset = tk.Label(c, text="Reset all keybinds to default", font=(window.App.FONT, 9),
                         fg=window.App.SUB, bg=window.App.CARD, cursor="hand2")
        reset.pack(anchor="e", pady=(S(8), 0))
        reset.bind("<Button-1>", lambda _e: self.reset_keybinds())
        reset.bind("<Enter>", lambda _e: reset.configure(fg=window.App.TEXT))
        reset.bind("<Leave>", lambda _e: reset.configure(fg=window.App.SUB))
        self.build_monitor_card(page)

    def build_monitor_card(self, page):
        """More than one screen: pick the monitor the macro looks at and clicks on."""
        mons = list_monitors()
        c = self.card(page, "MONITOR",
                      "Using more than one screen? Pick the monitor the macro should use - it "
                      "only looks at and clicks on that one.")
        if not mons:
            self.hint(c, "Could not read your monitors.", "#f87171")
            return
        items = []
        for i, m in enumerate(mons, 1):
            label = f"Monitor {i}  \u00b7  {m['width']}\u00d7{m['height']}"
            if m["left"] == 0 and m["top"] == 0:
                label += "  \u00b7  main"
            items.append((i, label, (str(i), "#10223d", "#60a5fa"), None))
        cur = settings["monitor"] if settings["monitor"] <= len(mons) else 1
        self.monitor_dd = ModernDropdown(c, items, cur, self.on_monitor_pick)
        self.monitor_dd.pack(fill="x")
        self.hint(c, "Change it before pressing Start. Coordinates you typed in a macro "
                     "(click / move) refer to that monitor.")

    def on_monitor_pick(self, key):
        if running():
            self.say("Stop the macro before changing the monitor.", error=True)
            self.monitor_dd.value = min(settings["monitor"], len(self.monitor_dd.order))
            self.monitor_dd.render_trigger()
            return
        settings["monitor"] = int(key)
        apply_settings()
        save_stats()
        self.say(f"Monitor {key} selected", good=True)

    def key_row(self, parent, bind_id, label):
        from ymir.ui.app import window
        row = tk.Frame(parent, bg=window.App.CARD)
        row.pack(fill="x", pady=S(4))
        tk.Label(row, text=label, font=(window.App.FONT, 10), fg=window.App.TEXT,
                 bg=window.App.CARD).pack(side="left")
        btn = KeyButton(row, settings["keybinds"][bind_id],
                        lambda b=bind_id: self.start_capture(b))
        btn.pack(side="right")
        self.key_buttons[bind_id] = btn

    def refresh_key_buttons(self):
        for bind_id, btn in self.key_buttons.items():
            btn.show_key(settings["keybinds"][bind_id])

    def start_capture(self, bind_id):
        if running():
            self.say("Stop the macro before changing keybinds.", error=True)
            return
        self.cancel_capture()
        self.capturing = bind_id
        self.key_buttons[bind_id].show_capturing()
        unregister_hotkeys()    # so pressing e.g. F8 here doesn't start the macro
        self.capture_hook = keyboard.on_press(
            lambda e: ev.put(("captured", e.name, bool(getattr(e, "is_keypad", False)))))
        self.say(f"Press the new key for {BIND_LABELS[bind_id]} (Esc to cancel)")

    def cancel_capture(self):
        if self.capturing is None:
            return
        if self.capture_hook is not None:
            try:
                keyboard.unhook(self.capture_hook)
            except (KeyError, ValueError):
                pass
            self.capture_hook = None
        self.capturing = None
        self.refresh_key_buttons()
        register_hotkeys()

    def on_captured(self, name, keypad):
        """A key was pressed while a button was waiting for one."""
        bind_id = self.capturing
        if bind_id is None:
            return
        self.cancel_capture()
        name = name.lower()
        if name == "esc":
            self.say("Cancelled")
            return
        key = name
        for other, value in settings["keybinds"].items():
            if other != bind_id and value == key:
                self.say(f"{key.upper()} is already used by {BIND_LABELS[other]}.", error=True)
                return
        settings["keybinds"][bind_id] = key
        self.keybinds_changed()
        self.say(f"{BIND_LABELS[bind_id]} = {key.upper()}", good=True)

    def reset_keybinds(self):
        if running():
            self.say("Stop the macro before changing keybinds.", error=True)
            return
        self.cancel_capture()
        settings["keybinds"] = dict(DEFAULT_KEYBINDS)
        self.keybinds_changed()
        self.say("Keybinds reset to default", good=True)

    def keybinds_changed(self):
        apply_settings()
        register_hotkeys()
        save_stats()
        self.refresh_key_buttons()
        self.app.refresh_hotkeys()
