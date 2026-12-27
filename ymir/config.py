"""Fixed settings and constants."""
import os
import sys

IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"
# release version tag (shown in the footer), kept in ymir/version.txt
with open(os.path.join(os.path.dirname(__file__), "version.txt"), encoding="utf-8-sig") as _f:
    VERSION = _f.read().strip()
UPDATE_REPO = "SOUL-q/ymir-macro"   # GitHub "owner/repo" (public) the releases are read from
UPDATE_CHECK_ON_START = True
UPDATE_TIMEOUT = 15
LOGO_FILE = "ymir_logo_app.png"
ICON_FILE = "ymir.ico"
FILE_ICON_FILE = "ymir_file.ico"   # icon of the .ymir files in Explorer
PACK_ICON_FILE = "ymirpack_file.ico"   # icon of the .ymirpack files in Explorer
SCALES = [1.0]            # extra template sizes tried on top of the automatic resolution scaling
BASE_HEIGHT = 1080        # pictures are expected to be taken at this screen height (1080p)
FORCE_SCALE = None        # None = automatic (screen height / 1080)
SCALE_THRESHOLD_RELAX = 0.05   # on a non-1080p screen every match threshold is lowered by this much
STATS_FILE = "ymir_stats.json"   # saved in Documents\ymir
STATS_FOLDER = "ymir"
OLD_STATS_FOLDER = "Ymir Macro"
OVERRIDE_FOLDER = "asset_override"   # inside Documents\ymir: your own pictures live here
IMAGE_FOLDER = "image"               # logo / icons, next to this script
DOUBLE_TAP_GAP = (0.06, 0.12)    # seconds between the two presses of a double-tap
DEFAULT_LOOP_DELAY = 0.0         # pause between two runs of a macro
MINI_POS_OPTIONS = ("Left", "Middle", "Right")      # where the mini stats bar sits on the screen
DEFAULT_MINI_POS = "Middle"
MINI_POS_BADGES = {
    "Left":   ("L", "#3b82f6", "#ffffff"),
    "Middle": ("M", "#a855f7", "#ffffff"),
    "Right":  ("R", "#14b8a6", "#ffffff"),
}
MAX_GRAPH_HOURS = 24             # the stats graph interval can be 1 .. this many hours
WEBHOOK_TIMEOUT = 15             # seconds before a Discord request is given up
CHANGELOG_FILE = "change.md"     # shown by footer > Changelog; add it to the build: --add-data "change.md;."
CREDITS_FILE = "credit.md"       # Settings > Credits; add it to the build: --add-data "credit.md;."
GUIDE_FOLDER = "guides"     # the Guide window reads <name>.md (or build_<name>.md) from here
GUIDE_NAMES = {"Macros": "macros", "Discord": "webhook",
               "Script help": "syntax_script", "Block help": "syntax_blocks"}      # family -> the <name> part of the md file names
