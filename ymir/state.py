"""ymir: state."""


# --- Saved data ---

# --- Macro timings ---

# --- Default keys / hotkeys (changeable in Settings) ---
START_KEY = "f8"


PAUSE_KEY = "f6"


RECORD_KEY = "f7"   # opens the Record window; while recording, stops the recording


# --- Settings window ---
STEP_NAMES = ["Running macro", "Between runs"]


def step_names():
    """The steps shown on the status card."""
    return _macro_steps or STEP_NAMES


_macro_steps = []     # names of the 'step' blocks of the running macro


STAT_NAMES = {"runs": "Runs", "errors": "Errors"}


stat_names = dict(STAT_NAMES)   # what the running macro calls the two counters


loot_store = {}       # config -> {name: [amount, picture file or "", kind]}, saved with the stats


config_names = {}     # config -> what its Rename blocks called Runs / Errors


run_config = ""       # the config of the macro that is running / ran last


def loot_of(config):
    return loot_store.setdefault(config, {})


def use_config_names(config):
    stat_names.update(STAT_NAMES)
    stat_names.update(config_names.get(config, {}))


def move_config_data(old, new=None):
    """A config was renamed (new) or deleted (None): its loot and counter names go with it."""
    for table in (loot_store, config_names):
        data = table.pop(old, None)
        if new and data is not None:
            table[new] = data


# The two kinds of loot (rename them here - the words are what you type in a script):
#   main  -> shown as a counter (picture, number, name) on the stats card
#   extra -> folded away under the stats card's "Details" button
LOOT_MAIN, LOOT_EXTRA = "main", "extra"


LOOT_KINDS = (LOOT_MAIN, LOOT_EXTRA)


LOOT_KIND_NOTES = {LOOT_MAIN: "a counter on the main window", LOOT_EXTRA: "folded under Details"}


_recording = False


def collect_steps(nodes):
    out = []
    for n in nodes:
        if n[0] == "step":
            out.append(n[1])
        for part in n[1:]:
            if n[0] == "together" and part is n[2]:
                for lane in part:
                    out += collect_steps(lane[1])
            elif isinstance(part, list):
                out += collect_steps(part)
    return list(dict.fromkeys(out))
