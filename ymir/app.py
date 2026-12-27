"""ymir: app."""
import atexit
import tkinter as tk

from ymir.discord.bot import bot_restart
from ymir.engine import _screen_scale
from ymir.hotkeys import register_hotkeys
from ymir.macros.files import register_ymir_file_type
from ymir.paths import ensure_override_dir
from ymir.preferences import apply_settings, settings
from ymir.stats_store import (
    load_stats, offer_backup_restore, push_stats, rescale_windows, save_backups, save_stats,
    save_windows)
from ymir.ui.app.window import App
from ymir.ui.effects import sparkle_tick
from ymir.ui.scaling import apply_ui_scale
from ymir.ui import scaling


def main():
    offer_backup_restore()  # a backup that differs from the files in use: overwrite them?
    load_stats()          # stats + settings (saved keybinds, webhook, family)
    save_backups(only_missing=True)     # first run with backups: make the first copy now
    atexit.register(save_backups)       # ... and again whenever the macro ends
    ensure_override_dir() # Documents\\ymir\\asset_override: users drop their own pictures here
    register_ymir_file_type()   # Windows: the lambda icon on .ymir files (no admin needed)
    apply_settings()
    register_hotkeys()
    bot_restart()         # Discord bot mode: start listening for !commands
    scaling.UI_SCALE = _screen_scale()
    if abs(scaling.UI_SCALE - settings.get("ui_scale", 1.0)) > 0.01:
        rescale_windows(scaling.UI_SCALE / (settings.get("ui_scale") or 1.0))
        save_windows()
    settings["ui_scale"] = scaling.UI_SCALE
    save_stats()        # now, so a macro that is killed still knows its scale next time
    root = tk.Tk()
    apply_ui_scale(root)
    App(root)
    push_stats(save=False)  # show the saved numbers right away
    sparkle_tick(root)          # Gold theme twinkles (does nothing in other themes)
    root.mainloop()


if __name__ == "__main__":
    main()
