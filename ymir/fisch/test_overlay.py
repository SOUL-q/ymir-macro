"""ymir: fisch.test_overlay. Debug > Test overlay: watch the reel and draw what is seen, without
ever clicking or pressing a key. The macro's script is not run at all."""
from ymir.engine import tick, wait
from ymir.events import log, show
from ymir.macros.files import custom_macro_is_fisch, is_custom
from ymir.preferences import settings


def test_overlay_on():
    family = settings.get("family", "")
    return bool(settings.get("test_overlay") and is_custom(family) and custom_macro_is_fisch(family))


def _reel_args(nodes):
    """The arguments of the script's first reel block, or None."""
    for node in nodes:
        if not isinstance(node, (list, tuple)) or not node:
            continue
        if node[0] == "reel":
            return list(node[1:-1])         # the last item is the line number
        for part in node[1:]:
            if isinstance(part, list):
                found = _reel_args(part)
                if found is not None:
                    return found
    return None


def run_test_overlay(program):
    """Until Stop is pressed."""
    from ymir.fisch import reel_macro
    from ymir.fisch.reel import REEL_DEFAULT_AREA
    args = _reel_args(program) or [REEL_DEFAULT_AREA, 60.0, [], [], 25]
    args = args[:5]                         # no shake or cast times from the script
    log("Test overlay is on: nothing is clicked or pressed. Fish by hand and watch the overlay")
    show("Test overlay", "Watching only")
    while True:
        tick(scan=False)                    # no popup clicking either
        reel_macro._macro_reel(*args, dry=True)
        wait(0.1, scan=False)
