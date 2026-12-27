"""ymir: docs."""
import os
import sys

from ymir.config import CHANGELOG_FILE, CREDITS_FILE
from ymir.paths import app_dir


def changelog_text():
    """The text of change.md: bundled inside the .exe (PyInstaller --add-data), or next to the script."""
    for base in (getattr(sys, "_MEIPASS", None), app_dir()):
        if not base:
            continue
        path = os.path.join(base, CHANGELOG_FILE)
        try:
            with open(path, "r", encoding="utf-8") as f:
                return f.read()
        except OSError:
            continue
    return f"# Changelog\n\n{CHANGELOG_FILE} was not found next to the macro."


CREDITS_FALLBACK = """# Credits

## ymir by SOUL
- Main UI and design
- Base macro and custom macros
https://github.com/SOUL-q/ymir-macro
https://www.youtube.com/@SOULisCOOL1

## Helping with the Fisch macro
- .7ith. (oreo) for the main idea
- FreakyJuice for providing their account

## DeepFish by Yato
Parts of ymir's Fisch mode are adapted from DeepFish BETA, Copyright (c) 2026 Yato:
- Auto setup at start (graphics, zoom, camera)
- Rod modes for Dreambreaker, Requiem and Darkheart
- Reel control ideas
- The live reel bar in the overlay
https://github.com/yatonomacro/DeepFish
https://www.youtube.com/@yatoark

## IRUS by AsphaltCake
DeepFish's Precision / Lines control method, which ymir's reel control draws ideas from, is adapted from IRUS IDIOTPROOF and IRUS COMET by AsphaltCake.
https://www.youtube.com/@AsphaltCake
"""


def credits_text():
    """credit.md: next to the macro, or bundled in the .exe. The built-in copy is used without it,
    so the credits are never missing."""
    for base in (app_dir(), getattr(sys, "_MEIPASS", None)):
        if not base:
            continue
        try:
            with open(os.path.join(base, CREDITS_FILE), "r", encoding="utf-8-sig") as f:
                return f.read()
        except (OSError, UnicodeDecodeError):
            continue
    return CREDITS_FALLBACK
