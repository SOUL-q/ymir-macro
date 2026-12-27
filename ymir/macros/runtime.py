"""ymir: macros.runtime."""
import cv2
import os
import random
import threading
import time

from ymir.control import request_stop
from ymir.discord.reports import report, send_stats_graph
from ymir.discord.webhook import post_webhook, webhook_url
from ymir.engine import double_tap, spam_key_for, tap, tick, wait
from ymir.events import detail, ev, log, set_step, show, state, stats
from ymir.macros.recordings import play_rec, read_rec_file
from ymir.paths import override_dir
from ymir.platform_input import pydirectinput
from ymir.state import STAT_NAMES, _macro_steps, stat_names
from ymir.stats_store import push_stats
from ymir.ui.editor.block_data import BLOCK_LABELS
from ymir.vision import grab_screen, outline_loot
from ymir import events as events_mod


# ----- popup guard: rare "are you still playing?" style windows -----
# Any picture in asset_override whose name starts with "popup" (popup_afk.png, popup_ok.png ...) is
# the button of such a window. Whenever it is on screen - during any macro, built-in or your own -
# the macro clicks it and carries on. It runs inside tick() (the macro thread), so it never sends
# input at the same time as the macro does, and it costs nothing when you added no popup pictures.
POPUP_PREFIX = "popup"


POPUP_CHECK_INTERVAL = 1.5      # seconds between two looks at the screen


POPUP_COOLDOWN = 5.0            # the same popup is not clicked again for this long


_popup = {"next": 0.0, "busy": False, "list": [], "list_t": 0.0, "clicked": {}}


def popup_names():
    """The popup pictures in asset_override (re-read every few seconds)."""
    from ymir.macros import files
    now = time.time()
    if now - _popup["list_t"] > 3.0:
        _popup["list_t"] = now
        names = []
        try:
            for f in sorted(os.listdir(override_dir()), key=str.lower):
                if (f.lower().startswith(POPUP_PREFIX) and f.lower().endswith(files.MACRO_IMG_EXTS)
                        and os.path.isfile(os.path.join(override_dir(), f))):
                    names.append(f)
        except OSError:
            pass
        _popup["list"] = names
    return _popup["list"]


def popup_guard():
    """Look for a popup button now and then and click it. Called from tick()."""
    from ymir.macros import actions
    if _popup["busy"]:
        return
    now = time.time()
    if now < _popup["next"]:
        return
    _popup["next"] = now + POPUP_CHECK_INTERVAL
    names = popup_names()
    if not names:
        return
    _popup["busy"] = True
    try:
        screen = grab_screen()
        for name in names:
            if now - _popup["clicked"].get(name, 0.0) < POPUP_COOLDOWN:
                continue
            hit = actions._macro_find(name, screen)
            if not hit:
                continue
            cx, cy, _score, tw, th = hit
            jit = max(1, int(min(tw, th) * events_mod._scale)) // 6
            x = events_mod._monitor["left"] + int(cx * events_mod._scale) + random.randint(-jit, jit)
            y = events_mod._monitor["top"] + int(cy * events_mod._scale) + random.randint(-jit, jit)
            _popup["clicked"][name] = time.time()
            log(f"Popup guard: {name} is on screen - clicking it")
            actions._macro_click(x, y, "left")
            time.sleep(0.15)
            actions._macro_click(x, y, "left")      # a second click, in case the first only focused the window
            break
    finally:
        _popup["busy"] = False


# ----- listeners: 'listen find x.png' ... 'end' -----
_listeners = {}                 # script line -> listener, active until the current run ends


_listen = {"busy": False}       # True while a listener body or a 'together' block runs


_listen_rest = {}               # script line -> time before which it stays quiet (across runs)


def add_listener(node):
    _op, cond, body, every, cooldown, line = node
    if line not in _listeners:
        _listeners[line] = {"cond": cond, "body": body, "every": every, "cooldown": cooldown,
                            "next": _listen_rest.get(line, 0.0)}
        log(f"Listener on line {line} is on")


def listener_check():
    """Run the body of every listener whose condition is true. Macro thread only (from tick()),
    so it never sends input at the same time as the macro. Returns the seconds the bodies took."""
    from ymir.macros import actions
    if _listen["busy"] or not _listeners:
        return 0.0
    spent, shot = 0.0, [None]
    for line, item in list(_listeners.items()):
        now = time.time()
        if now < item["next"]:
            continue
        item["next"] = now + item["every"]
        _listen["busy"] = True
        try:
            if not actions._macro_eval(item["cond"], shot):
                continue
            log(f"Listener on line {line} triggered")
            run_macro_nodes(item["body"])
            shot = [None]               # the screen has changed
            item["next"] = _listen_rest[line] = time.time() + max(item["cooldown"], item["every"])
            spent += time.time() - now
        finally:
            _listen["busy"] = False
    return spent


_discord_gate = threading.Lock()    # one Discord message at a time, a little apart (rate limit)


_discord_last = [0.0]


_discord_warned = [False]


def discord_fill(text):
    """{runs} {time} in a Discord block's text."""
    values = {"{time}": time.strftime("%H:%M"), "{runs}": stats["runs"], "{errors}": stats["errors"]}
    for k, v in values.items():
        text = text.replace(k, str(v))
    return text


def macro_discord(node, test=False):
    """discord / discordshot / discordembed: send it in the background through the webhook (or bot)
    from Settings. Never slows the macro down; if Discord is not set up it logs that once."""
    from ymir.discord import embeds
    if not webhook_url():
        if test or not _discord_warned[0]:
            _discord_warned[0] = True
            log("Discord block skipped: no webhook (or bot) is set up in Settings > Discord")
        return False
    op = node[0]
    ping = bool(node[4] if op == "discordembed" else node[2])   # (the line number is appended after them)
    text, embed, png = "", None, None
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    want_shot = False
    if op == "discordembed" and node[5]:
        text, embed, want_shot = embeds.build_embed_payload(node[5])
        if test and want_shot and len(embed) <= 2:     # nothing else to show in a test
            embed["description"] = "(the screenshot goes here)"
    elif op == "discordembed":
        embed = {"title": discord_fill(node[1])[:250], "color": node[3], "timestamp": stamp}
        if node[2]:
            embed["description"] = discord_fill(node[2])[:3900]
    elif op == "discordshot":
        embed = {"description": discord_fill(node[1])[:3900], "color": embeds.DISCORD_COLORS["blue"],
                 "timestamp": stamp}
        want_shot = True
    else:
        text = discord_fill(node[1])[:1900]
    if want_shot and not test:
        try:
            png = cv2.imencode(".png", grab_screen())[1].tobytes()
        except Exception as e:  # noqa: BLE001
            log(f"Discord: no screenshot ({type(e).__name__}: {e})")

    def work():
        with _discord_gate:
            gap = 0.7 - (time.time() - _discord_last[0])
            if gap > 0:
                time.sleep(gap)
            ok, msg = post_webhook(text, png=png, ping=ping, embed=embed)
            _discord_last[0] = time.time()
        if not ok:
            log(f"Discord: {msg}")
    threading.Thread(target=work, daemon=True).start()
    return True


_lane = threading.local()           # .abort = the Event of a lane thread (set only inside 'together')


_lane_sct = threading.local()       # a lane's own screen grabber (mss is not shared between threads)


_input_lock = threading.RLock()     # mouse actions of different lanes never interleave


def lane_tick():
    """tick() for a lane thread: only stop / pause / 'the block was cancelled'. Everything else
    (retry button, failsafe, popups) stays with the macro thread, which is waiting for the lanes."""
    if state["quit"]:
        raise SystemExit
    while state["paused"]:
        if state["quit"]:
            raise SystemExit
        time.sleep(0.1)
    ev = getattr(_lane, "abort", None)
    if ev is not None and ev.is_set():
        raise SystemExit


def run_together(mode, lanes):
    """Run the lanes of a 'together' block at the same time. Lane N starts `delay` seconds after
    the block started (how much the lanes overlap). mode 'all' = done when every lane is done,
    'main' = done when the first lane is (the others are cancelled)."""
    abort = threading.Event()
    errors = []

    def lane_main(delay, body):
        _lane.abort = abort
        try:
            if delay > 0:
                wait(delay, scan=False)
            run_macro_nodes(body)
        except SystemExit:
            pass
        except BaseException as e:  # noqa: BLE001
            errors.append(e)
            abort.set()
        finally:
            sct = getattr(_lane_sct, "s", None)
            if sct is not None:
                try:
                    sct.close()
                except Exception:  # noqa: BLE001
                    pass
                _lane_sct.s = None

    threads = [threading.Thread(target=lane_main, args=(lane[0], lane[1]), daemon=True)
               for lane in lanes]
    log(f"Macro: running {len(threads)} lanes together" + (" (ends with the first lane)" if mode == "main" else ""))
    was_busy, _listen["busy"] = _listen["busy"], True    # listeners wait while lanes send input
    for t in threads:
        t.start()
    try:
        while True:
            done = (not threads[0].is_alive()) if mode == "main" else not any(t.is_alive() for t in threads)
            if done:
                break
            tick()                          # stop / pause / retry button / failsafe, on the macro thread
            time.sleep(0.03)
    except BaseException:
        abort.set()
        for t in threads:
            t.join(3.0)
        raise
    finally:
        _listen["busy"] = was_busy
    abort.set()
    for t in threads:
        t.join(3.0)
    if state["quit"]:
        raise SystemExit
    if errors:
        raise errors[0]


MINI_MAX_SEGMENTS = 24      # more blocks than this: the mini bar becomes one continuous bar


_progress = {"nodes": None, "total": 0, "rec": False, "sent": 0.0}


def progress_start(program):
    """Pick what the mini bar follows: the macro's blocks (looking inside a lone repeat / step
    around everything), or the playing time of a recording."""
    nodes = program
    while True:
        blocks = [n for n in nodes if n[0] != "listen"]
        if len(blocks) != 1 or blocks[0][0] not in ("repeat", "step"):
            break
        nodes = blocks[0][2]
    rec = len(blocks) == 1 and blocks[0][0] == "recplay"
    _progress.update(nodes=None if rec else nodes, total=0 if rec else len(blocks), rec=rec, sent=0.0)
    ev.put(("progress", (0 if rec else len(blocks), 0, 0.0,
                         "Recording" if rec else "Starting")))


def progress_block(index, op):
    total = _progress["total"]
    name = BLOCK_LABELS.get("rec" if op == "recplay" else op, op)
    ev.put(("progress", (total, index, index / total, f"Block {index + 1} of {total}  -  {name}")))


def progress_rec(fraction):
    now = time.perf_counter()
    if _progress["rec"] and now - _progress["sent"] >= 0.08:
        _progress["sent"] = now
        ev.put(("progress", (0, 0, min(1.0, fraction), "Recording")))


_initial_ran = set()        # line numbers of "initial" blocks already played since Start


_schedules = {}             # line of a "schedule" block -> (Start time, when it is next due)


def schedule_due(mode, hours, line):
    """interval: on the hours of the wall clock.  clock: every N hours of run time."""
    now, step = time.time(), hours * 3600.0
    born = report["t0"]
    seen = _schedules.get(line)
    local = now + time.localtime(now).tm_gmtoff
    if seen is None or seen[0] != born:
        due = (local // step + 1) * step - (local - now) if mode == "interval" else (born or now) + step
        _schedules[line] = (born, due)
        return False
    due = seen[1]
    if now < due:
        return False
    while due <= now:
        due += step
    _schedules[line] = (born, due)
    return True


def macro_wait_gone(name):
    """Wait until the picture has been off the screen for three looks in a row."""
    from ymir.macros import actions
    misses = 0
    while misses < 3:
        wait(0.5)
        misses = 0 if actions._macro_find(name, grab_screen()) else misses + 1


def macro_graph(title):
    if not webhook_url():
        log("Discord graph skipped: no webhook (or bot) is set up in Settings > Discord")
        return

    def work():
        try:
            ok, msg = send_stats_graph(title, partial=True)
            log("Discord: stats graph sent" if ok else f"Discord: {msg}")
        except Exception as e:  # noqa: BLE001
            log(f"Discord: could not build the graph: {type(e).__name__}: {e}")
    threading.Thread(target=work, daemon=True).start()


def run_macro_nodes(nodes):
    from ymir.fisch import reel_macro
    from ymir.macros import actions
    from ymir.macros import files
    tracked = nodes is _progress["nodes"]
    index = 0
    for node in nodes:
        if _listeners:
            tick()
        op = node[0]
        if tracked and op != "listen":
            progress_block(index, op)
            index += 1
        if op == "listen":
            add_listener(node)
        elif op == "press":
            tap(node[1])
        elif op == "doubletap":
            double_tap(node[1])
        elif op == "down":
            pydirectinput.keyDown(node[1])
            files._custom_held.add(node[1])
        elif op == "up":
            pydirectinput.keyUp(node[1])
            files._custom_held.discard(node[1])
        elif op == "hold":
            pydirectinput.keyDown(node[1])
            try:
                wait(node[2])
            finally:
                pydirectinput.keyUp(node[1])
        elif op == "wait":
            secs = random.uniform(node[1], node[2]) if node[2] > node[1] else node[1]
            detail(f"Waiting {secs:.1f}s")
            wait(secs)
        elif op == "spam":
            spam_key_for(node[1], node[2], node[3], node[4])
        elif op == "click":
            actions._macro_click(node[1], node[2], node[3])
        elif op == "spamclick":
            actions._macro_spamclick(node[1], node[2], node[3], node[4], node[5])
        elif op == "imgclick":
            actions._macro_imgclick(node[1], node[2], node[3])
        elif op == "mousedown":
            pydirectinput.mouseDown(button=node[1])
            files._mouse_held.add(node[1])
        elif op == "mouseup":
            pydirectinput.mouseUp(button=node[1])
            files._mouse_held.discard(node[1])
        elif op == "reel":
            reel_macro._macro_reel(*node[1:-1])        # the last item is the line number
        elif op == "if":
            tick()                              # stop / pause work even in a tight loop of ifs
            run_macro_nodes(node[2] if actions._macro_eval(node[1], [None]) else node[3])
        elif op == "stop":
            log("Macro: stop() - stopping")
            request_stop()
            raise SystemExit
        elif op in ("addrun", "adderror"):
            stats["runs" if op == "addrun" else "errors"] += 1
            push_stats()
        elif op == "resettime":
            ev.put(("run_started",))           # "Last run" counts from 0 again
        elif op in ("runsname", "errorsname"):
            key = "runs" if op == "runsname" else "errors"
            stat_names[key] = node[1].strip()[:12] or STAT_NAMES[key]
            ev.put(("stat_names",))
        elif op == "schedule":
            if schedule_due(node[1], node[3], node[4]):
                run_macro_nodes(node[2])
        elif op == "waitgone":
            macro_wait_gone(node[1])
        elif op == "discordgraph":
            macro_graph(node[1])
        elif op == "move":
            pydirectinput.moveTo(node[1], node[2])
        elif op == "moverel":
            actions._macro_mouse_rel(node[1], node[2])
        elif op == "log":
            log(node[1])
        elif op == "step":
            if node[1] in _macro_steps:
                set_step(_macro_steps.index(node[1]))
            log(f"Step: {node[1]}")
            run_macro_nodes(node[2])
        elif op == "action":
            show(node[1], node[2])
        elif op == "loot":
            ev.put(("loot", node[1], node[2], node[3], node[4]))
            outline_loot(node[1], node[3])
        elif op == "status":
            show(node[1])
        elif op in ("discord", "discordshot", "discordembed"):
            macro_discord(node)
        elif op == "together":
            run_together(node[1], node[2])
        elif op == "recplay":
            play_rec(node[1], node[2])
        elif op == "initial":
            if node[3] not in _initial_ran:
                run_macro_nodes(node[2])
                _initial_ran.add(node[3])
        elif op == "repeat":
            if node[1] is None:             # no number: forever (until you press Stop)
                while True:
                    run_macro_nodes(node[2])
                    wait(0.02)              # never a hot loop, even with an empty body
            else:
                for _ in range(node[1]):
                    run_macro_nodes(node[2])


def load_macro_program(key):
    """Read + parse the picked macro. Returns (title, run mode, program). Raises RuntimeError."""
    from ymir.macros import files
    from ymir.macros import parser
    files._pack["run"] = files.pack_dir(key) if files.is_custom(key) else None
    if files.is_rec(key):                     # a .rec recording: one 'recplay' block
        title = os.path.splitext(files.rec_filename(key))[0]
        events = read_rec_file(files.rec_path(key))
        return title, files.DEFAULT_MACRO_TYPE, [("recplay", events, title)]
    try:
        with open(files.custom_path(key), "r", encoding="utf-8-sig") as fh:
            text = fh.read()
    except (OSError, UnicodeDecodeError) as e:
        raise RuntimeError(f"macro '{files.custom_filename(key)}' could not be read: {e}")
    meta, program, errors = parser.parse_macro(text)
    title = meta.get("name") or os.path.splitext(files.custom_filename(key))[0]
    if errors:
        for no, msg in errors[:8]:
            log(f"{title}: line {no}: {msg}")
        raise RuntimeError(f"macro '{title}' has {len(errors)} error(s) - fix it in "
                           "Settings > Macros (the Edit button next to the dropdown)")
    mode = files.normalize_macro_type(meta.get("type")) or files.DEFAULT_MACRO_TYPE
    return title, mode, program


def run_macro_once(title, program):
    """One run of the macro. Keys it left pressed with "down" are released afterwards."""
    from ymir.macros import actions
    from ymir.macros import files
    from ymir.macros import parser
    actions._macro_img_cache.clear()
    actions._macro_img_warned.clear()
    _listeners.clear()
    _listen["busy"] = False
    progress_start(program)
    try:
        run_macro_nodes(program)
        total = _progress["total"]
        ev.put(("progress", (total, total, 1.0, "Run finished")))
    finally:
        _listeners.clear()
        for k in list(files._custom_held):        # a macro that pressed "down" and never "up"
            try:
                pydirectinput.keyUp(k)
            except Exception:  # noqa: BLE001
                pass
        files._custom_held.clear()
        parser._release_mouse()
