"""ymir: events."""
import queue
import threading


# ------------------- shared state + events to the window ----------------
ev = queue.Queue()  # macro thread -> window


state = {"paused": False, "quit": False, "manual_start": False,
         "phase_status": "waiting",
         "run_t0": None}            # when the current run of the macro began (None = between runs)


stats = {"runs": 0, "errors": 0}


worker = None


_sct = None


_sct_lock = threading.Lock()   # guards _sct re-creation when the monitor turns off/on


_monitor = None


_scale = 1.0     # real screen height / BASE_HEIGHT (set when the macro starts)


def log(msg):
    ev.put(("log", msg))


def show(title, detail_text=""):
    ev.put(("now", title, detail_text))


def detail(text):
    ev.put(("detail", text))


def set_step(i):
    ev.put(("step", i))
