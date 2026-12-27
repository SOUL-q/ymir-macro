"""ymir: discord.reports."""
import cv2
import mss
import numpy as np
import threading
import time

from ymir.config import IS_WIN
from ymir.control import running
from ymir.discord.webhook import graph_channel_id, post_webhook, webhook_url
from ymir.engine import fmt_time
from ymir.events import log, stats
from ymir.fisch.wiki import _catch
from ymir.monitors import pick_monitor
from ymir.state import stat_names
from ymir.stats_store import tracked_count, tracker_lines


def grab_monitor():
    """BGR screenshot of the chosen monitor, at most 1080 tall (Discord upload limit). Uses its own
    mss instance, so it works from any thread and when the macro isn't running."""
    with mss.mss() as sct:
        area = pick_monitor(sct.monitors)
        shot = cv2.cvtColor(np.array(sct.grab(area)), cv2.COLOR_BGRA2BGR)
    if shot.shape[0] > 1080:
        f = 1080 / shot.shape[0]
        shot = cv2.resize(shot, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
    return shot


# ------------------------- hourly stats graph ---------------------------
report = {"run": 0, "base": None, "hourly": [], "t0": 0.0}


def snapshot():
    return {"runs": stats["runs"], "errors": stats["errors"]}


def report_rebase():
    """Call after the stats were reset, so the next hour doesn't count negative."""
    report["base"] = snapshot()


def render_graph(hourly, totals, run_seconds, hours=1):
    """Draw the report picture (bars per hour + totals) and return it as PNG bytes."""
    W, H = 960, 560
    BG, CARD, GRID = (23, 16, 13), (34, 23, 19), (56, 40, 34)       # BGR colours
    TEXT, SUB = (242, 233, 230), (152, 131, 122)
    GREEN, RED = (153, 211, 52), (113, 113, 248)
    font = cv2.FONT_HERSHEY_SIMPLEX
    img = np.full((H, W, 3), BG, np.uint8)

    def text(s, x, y, scale=0.55, color=TEXT, thick=1, anchor="l"):
        (tw, _), _ = cv2.getTextSize(s, font, scale, thick)
        if anchor == "c":
            x -= tw // 2
        elif anchor == "r":
            x -= tw
        cv2.putText(img, s, (int(x), int(y)), font, scale, color, thick, cv2.LINE_AA)

    text("ymir  |  stats report", 30, 48, 0.9, TEXT, 2)
    text(time.strftime("%Y-%m-%d %H:%M"), W - 30, 48, 0.55, SUB, 1, "r")
    cv2.rectangle(img, (660, 70), (940, 540), CARD, -1)

    def bar_chart(y1, y2, title, series, empty_text):
        """One panel of bars per interval. series = [(label, key, colour)], one bar each per slot."""
        cv2.rectangle(img, (20, y1), (640, y2), CARD, -1)
        text(title, 40, y1 + 32, 0.6, SUB)
        x = 620                                     # legend, right aligned
        for label, _key, color in reversed(series):
            (tw, _), _ = cv2.getTextSize(label, font, 0.45, 1)
            x -= tw
            text(label, x, y1 + 32, 0.45)
            x -= 18
            cv2.rectangle(img, (x, y1 + 20), (x + 12, y1 + 32), color, -1)
            x -= 16
        bars = hourly[-12:]
        left, right, top_y, bottom_y = 70, 620, y1 + 65, y2 - 50
        peak = max([1] + [h.get(key, 0) for h in bars for _l, key, _c in series])
        step = max(1, -(-peak // 5))
        top = step * -(-peak // step)
        for v in range(0, top + 1, step):
            y = bottom_y - (bottom_y - top_y) * v // top
            cv2.line(img, (left, y), (right, y), GRID, 1)
            text(str(v), left - 10, y + 5, 0.45, SUB, 1, "r")
        if not bars:
            text(empty_text, (left + right) // 2, (top_y + bottom_y) // 2, 0.6, SUB, 1, "c")
            return
        n = len(series)
        slot = (right - left) / len(bars)
        bar_w = int(min(36, slot * 0.8 / n))
        total_w = n * bar_w + (n - 1) * 2
        for i, h in enumerate(bars):
            cx = int(left + slot * (i + 0.5))
            for j, (_label, key, color) in enumerate(series):
                v = h.get(key, 0)
                if v:
                    x1 = cx - total_w // 2 + j * (bar_w + 2)
                    y1b = bottom_y - (bottom_y - top_y) * v // top
                    cv2.rectangle(img, (x1, y1b), (x1 + bar_w, bottom_y), color, -1)
                    text(str(v), x1 + bar_w // 2, y1b - 6, 0.45, TEXT, 1, "c")
            text(time.strftime("%H:%M", time.localtime(h["t"])), cx, bottom_y + 24, 0.45, SUB, 1, "c")

    per = "per hour" if hours == 1 else f"per {hours} hours"
    bar_chart(70, 540, f"{stat_names['runs']} {per}",
              [(stat_names["runs"], "runs", GREEN), (stat_names["errors"], "errors", RED)],
              "No full hour recorded yet")

    text("Totals (since reset)", 680, 102, 0.6, SUB)
    rows = ((stat_names["runs"], totals["runs"], GREEN), (stat_names["errors"], totals["errors"], RED),
            ("Run time", fmt_time(run_seconds), TEXT))
    y = 144
    for label, value, color in rows:
        text(label, 680, y, 0.55, SUB)
        text(str(value), 920, y, 0.7, color, 2, "r")
        y += 40
    ok, buf = cv2.imencode(".png", img)
    return buf.tobytes()


# ----- Fisch report: what was caught, not just how many runs -----
fisch_events = []     # {"t", "kind": "catch" / "miss" / "nobite", fish, kg, rarity, mutation}


RARITY_ORDER = ("Trash", "Common", "Uncommon", "Unusual", "Rare", "Legendary", "Relic",
                "Limited", "Mythical", "Exotic", "Secret", "Divine Secret")


RARITY_ORDER = ("Unknown",) + RARITY_ORDER         # unread ones rank below everything


RARITY_BGR = ((140, 120, 110), (110, 110, 110), (190, 190, 190), (120, 200, 110), (200, 190, 70), (235, 140, 70),
              (50, 180, 250), (178, 249, 117), (215, 99, 73), (200, 90, 220), (90, 90, 245), (245, 245, 245),
              (252, 160, 185))


def fisch_event(kind, **info):
    fisch_events.append({"t": time.time(), "kind": kind, **info})


def _kg(e):
    try:
        return float(str(e.get("kg", 0)).replace(",", ""))
    except ValueError:
        return 0.0


def _rarity_index(name):
    return RARITY_ORDER.index(name) if name in RARITY_ORDER else 0


def _top_tier(e):
    return e["rarity"] in ("Mythical", "Exotic", "Secret", "Divine Secret")


def render_fisch_graph(events, start, end, totals, run_seconds, since=None, recent_name="this hour"):
    """Fisch report for the session start..end, as PNG bytes. `since` = where the latest
    interval began, for the "+... this hour" numbers."""
    from ymir.fisch import catches
    from ymir.fisch import levels
    since = start if since is None else since
    BG, CARD, GRID = (23, 16, 13), (34, 23, 19), (56, 40, 34)       # BGR colours
    TEXT, SUB, BLUE = (242, 233, 230), (152, 131, 122), (255, 161, 78)
    font = cv2.FONT_HERSHEY_SIMPLEX
    every_kind = {f"{kind} Relic": 0 for kind in catches.RELIC_KINDS}     # listed even when none were caught
    relics = sorted({**every_kind, **catches.load_relics()}.items(), key=lambda kv: (-kv[1], kv[0]))
    relic_rows = (min(len(relics), 16) + 1) // 2
    tracked = [(m, f) for m, f in tracker_lines() if (m, f) != ("Any", "Any")]
    shift = 56 + 28 * len(tracked) if tracked else 0      # room for the tracker under Rarity
    height = 720 + shift + (68 + relic_rows * 52 if relics else 0)
    img = np.full((height, 960, 3), BG, np.uint8)

    def text(s, x, y, scale=0.5, color=TEXT, thick=1, anchor="l"):
        s = str(s).replace("\u2019", "'").encode("ascii", "replace").decode()
        tw = cv2.getTextSize(s, font, scale, thick)[0][0]
        x -= tw if anchor == "r" else tw // 2 if anchor == "c" else 0
        cv2.putText(img, s, (int(x), int(y)), font, scale, color, thick, cv2.LINE_AA)

    def card(x1, y1, x2, y2, title=""):
        cv2.rectangle(img, (x1, y1), (x2, y2), CARD, -1)
        if title:
            text(title, x1 + 18, y1 + 28, 0.55, SUB)

    now = [e for e in events if start <= e["t"] <= end]
    got = [e for e in now if e["kind"] == "catch"]
    every = [e for e in events if e["kind"] == "catch" and e["t"] <= end]
    span = max(60.0, end - start)
    latest = [e for e in got if e["t"] >= since]
    tries = len(now)

    text("ymir  |  Fisch report", 20, 40, 0.85, TEXT, 2)
    period = (time.strftime("%H:%M", time.localtime(start)) + " - "
              + time.strftime("%H:%M", time.localtime(end)))
    level, gained = levels.session_levels()
    if level is None:
        text(period, 940, 40, 0.55, SUB, 1, "r")
    else:                           # level chip on the right, the time moves beside the title
        def wide(words, scale, thick):
            return cv2.getTextSize(words, font, scale, thick)[0][0]
        number, plus = f"{level:,}", f"+{gained}" if gained else ""
        w = 16 + wide("Level", 0.5, 1) + 10 + wide(number, 0.72, 2) + 16
        w += wide(plus, 0.55, 1) + 12 if plus else 0
        x = 940 - w
        card(x, 14, 940, 48)
        text("Level", x + 16, 37, 0.5, SUB)
        x += 16 + wide("Level", 0.5, 1) + 10
        text(number, x, 39, 0.72, TEXT, 2)
        if plus:
            text(plus, x + wide(number, 0.72, 2) + 12, 38, 0.55, (128, 222, 74))
        text(period, 940 - w - 18, 38, 0.5, SUB, 1, "r")

    worth = sum(e.get("value") or 0 for e in got)
    unpriced = sum(e.get("value") is None and e["rarity"] != "Relic" for e in got)
    extra = sum(e.get("value") or 0 for e in latest)
    tiles = (("Fish caught", len(got), f"+{len(latest)} {recent_name}"),
             ("Fish per hour", f"{len(got) * 3600 / span:.0f}", "session average"),
             ("Catch rate", f"{100 * len(got) / tries:.0f}%" if tries else "-",
              f"{len(got)} of {tries} casts"),
             ("Estimated value", levels.money(worth) if worth or not unpriced else "-",
              f"+{levels.money(extra)} {recent_name}" + (f", {unpriced} unpriced" if unpriced else "")))
    for i, (label, value, note) in enumerate(tiles):
        x = 20 + i * 232
        card(x, 58, x + 224, 158, label)
        size = 1.05
        while size > 0.6 and cv2.getTextSize(str(value), font, size, 2)[0][0] > 190:
            size -= 0.05                # long amounts shrink to stay inside the tile
        text(value, x + 18, 122, size, (110, 210, 255) if label == "Estimated value" else TEXT, 2)
        small = 0.45
        while small > 0.32 and cv2.getTextSize(note, font, small, 1)[0][0] > 196:
            small -= 0.01
        text(note, x + 18, 146, small, SUB)

    # timeline: 12 slices of the period, each bar stacked by rarity
    card(20, 170, 610, 440, "Catches over time, by rarity")
    bins = [[] for _ in range(12)]
    for e in got:
        bins[min(11, int((e["t"] - start) / span * 12))].append(_rarity_index(e["rarity"]))
    top = max(4, -(-max(map(len, bins)) // 4) * 4)
    for k in range(5):
        y = 405 - 180 * k // 4
        cv2.line(img, (65, y), (590, y), GRID, 1)
        text(top * k // 4, 55, y + 4, 0.4, SUB, 1, "r")
    for i, b in enumerate(bins):
        x, done = 70 + i * 43, 0
        for r in sorted(b):
            y1, y2 = 405 - 180 * (done + 1) // top, 405 - 180 * done // top
            cv2.rectangle(img, (x, y1), (x + 32, y2), RARITY_BGR[r], -1)
            done += 1
        if i % 3 == 0:
            text(time.strftime("%H:%M", time.localtime(start + span * i / 12)), x, 426, 0.4, SUB)

    # donut: rarity share
    card(620, 170, 940, 440, "Rarity")
    counts = [0] * len(RARITY_ORDER)
    for e in got:
        counts[_rarity_index(e["rarity"])] += 1
    angle = -90.0
    for r, n in enumerate(counts):
        if n:
            sweep = 360 * n / len(got)
            cv2.ellipse(img, (710, 305), (70, 70), 0, angle, angle + sweep, RARITY_BGR[r], -1,
                        cv2.LINE_AA)
            angle += sweep
    cv2.circle(img, (710, 305), 70 if not got else 44, GRID if not got else CARD, -1, cv2.LINE_AA)
    text(len(got), 710, 313, 0.75, TEXT, 2, "c")
    y = 220
    row_h = min(22, 210 // max(1, sum(map(bool, counts))))     # keep a long legend inside the card
    for r, n in reversed(list(enumerate(counts))):
        if n:
            cv2.rectangle(img, (800, y - 10), (810, y), RARITY_BGR[r], -1)
            text(RARITY_ORDER[r], 818, y, 0.4)
            text(n, 928, y, 0.4, SUB, 1, "r")
            y += row_h

    card(20, 452, 610, 700 + shift, "Best catches this session")
    best = sorted(got, key=lambda e: (_rarity_index(e["rarity"]), e.get("value") or 0), reverse=True)[:5 + shift // 40]
    for i, e in enumerate(best):
        y = 516 + i * 40
        r = _rarity_index(e["rarity"])
        cv2.rectangle(img, (38, y - 16), (44, y + 6), RARITY_BGR[r], -1)
        text(f"{e.get('mutation', '')} {e['fish']}".strip()[:26], 56, y, 0.52)
        text(RARITY_ORDER[r], 310, y, 0.43, RARITY_BGR[r])
        if e.get("value") is not None:
            text(levels.money(e["value"]), 500, y, 0.48, (110, 210, 255), 1, "r")
        text(f"{_kg(e):,.1f} kg", 592, y, 0.5, TEXT, 1, "r")
    if not best:
        text("No catches read yet", 315, 580, 0.55, SUB, 1, "c")

    if tracked:
        card(620, 452, 940, 440 + shift, "Fish tracker")
        for i, (mutation, fish) in enumerate(tracked):
            y = 506 + i * 28
            label = " ".join(v for v in (mutation, fish) if v != "Any")
            text(label if len(label) <= 24 else label[:22] + "..", 638, y, 0.45, SUB)
            text(tracked_count(got, mutation, fish), 866, y, 0.55, BLUE, 1, "r")
            new = tracked_count(latest, mutation, fish)
            text(f"+{new}", 922, y, 0.45, (128, 222, 74) if new else SUB, 1, "r")
    card(620, 452 + shift, 940, 700 + shift, "This session")
    rows = (("Fish caught", len(every)), ("Mutated fish", sum(1 for e in every if e.get("mutation"))),
            ("Mythical or better", sum(map(_top_tier, every))),
            ("No bite", sum(e["kind"] == "nobite" for e in now)),
            ("Not caught / unread", sum(e["kind"] == "miss" for e in now)),
            ("Errors", totals["errors"]), ("Run time", fmt_time(run_seconds)))
    for i, (label, value) in enumerate(rows):
        y = 506 + shift + i * 28
        text(label, 638, y, 0.48, SUB)
        text(value, 922, y, 0.55, BLUE, 1, "r")

    if relics:
        card(20, 712 + shift, 940, height - 20, f"Relics: {sum(n for _k, n in relics)} caught since reset")
        if len(relics) > 16:
            text(f"+{len(relics) - 16} more kinds", 922, 740 + shift, 0.45, SUB, 1, "r")
        recent = [e["fish"] for e in latest if e["rarity"] == "Relic"]
        for i, (name, count) in enumerate(relics[:16]):
            x, y = 38 + (i % 2) * 460, 782 + shift + (i // 2) * 52
            fade = 1.0 if count else 0.3       # none caught: the whole row is faded

            def faded(colour):
                return tuple(int(c * fade + bg * (1 - fade)) for c, bg in zip(colour, CARD))

            cv2.circle(img, (x + 23, y - 6), 25, faded((96, 84, 76)), -1, cv2.LINE_AA)    # lifts dark logos
            icon = catches.relic_icon(name, 46)
            if icon is not None:            # blended onto the card by its transparency
                h, w = icon.shape[:2]
                top, left = y - 6 - h // 2, x + (46 - w) // 2
                alpha = icon[:, :, 3:] / 255.0 * fade
                under = img[top:top + h, left:left + w]
                under[:] = (icon[:, :, :3] * alpha + under * (1 - alpha)).astype(np.uint8)
            text(name[:28], x + 58, y, 0.5, faded(TEXT))
            if name in recent:
                text(f"+{recent.count(name)} {recent_name}", x + 360, y, 0.4, SUB, 1, "r")
            text(count, x + 420, y, 0.55, faded(BLUE), 1, "r")
    cash = levels.money_gained(since)
    if cash:                        # Blackfairy: its own strip under the tiles
        def signed(v):
            return ("-" if v < 0 else "+") + levels.money(abs(v))
        whole, lower = img, img[164:].copy()
        img = np.full((76, 960, 3), BG, np.uint8)     # text() and card() now draw on the strip
        card(20, 6, 940, 70)
        text("Money earned this session", 38, 44, 0.55, SUB)
        total = ("-" if cash[0] < 0 else "") + levels.money(abs(cash[0]))
        text(total, 300, 48, 1.0, (110, 210, 255), 2)
        text(f"{signed(cash[1])} {recent_name}", 922, 45, 0.65,
             (128, 222, 74) if cash[1] >= 0 else (113, 113, 248), 2, "r")
        img = np.vstack((whole[:164], img, lower))
    return cv2.imencode(".png", img)[1].tobytes()


def current_entry():
    """What happened since the last report (or all-time numbers if nothing is running yet)."""
    now, base = snapshot(), report["base"]
    entry = {"t": time.time()}
    entry.update(now if base is None else {k: max(0, now[k] - base[k]) for k in now})
    return entry


def send_stats_graph(label, partial=False, final=False):
    """Draw the graph and post it. partial=True adds the interval that is still running
    (used by the test button). Blocks; returns (ok, message)."""
    from ymir.macros import files
    from ymir import preferences
    hours = preferences.settings["webhook"]["graph_hours"]
    entries = list(report["hourly"])
    if partial:
        entries.append(current_entry())
    run = time.time() - report["t0"] if report["t0"] and (running() or final) else 0
    family = preferences.settings.get("family", "")
    if IS_WIN and files.is_custom(family) and files.custom_macro_is_fisch(family):   # catches are read on Windows only
        since, end = ((report.get("since", time.time()), time.time()) if partial
                      else report["window"])
        png = render_fisch_graph(list(fisch_events), report.get("t0") or since, end, snapshot(), run,
                                 since, "since the last report" if final else
                                 "this hour" if hours == 1 else f"in the last {hours} h")
    else:
        png = render_graph(entries, snapshot(), run, hours)
    return post_webhook(label, png=png, ping=False, title="Stats report",
                        channel=graph_channel_id())


def next_clock_mark(after, hours):
    """The next full hour after `after` that is a multiple of `hours` (local time, restarts at midnight)."""
    t = time.localtime(after)
    hour = min(24, (t.tm_hour // hours + 1) * hours)
    mark = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, hour, 0, 0, 0, 0, -1))
    while mark <= after:        # the repeated hour when the clocks go back
        mark += 3600
    return mark


FINAL_REPORT_AFTER = 15 * 60        # shorter runs get no report when they are stopped


_final_lock = threading.Lock()


def final_report(run_id):
    """The report sent when the macro stops. Once per run."""
    from ymir import preferences
    with _final_lock:
        if (report["run"] != run_id or report.get("final") == run_id or not webhook_url()
                or not preferences.settings["webhook"]["hourly_graph"]
                or not report["t0"] or time.time() - report["t0"] < FINAL_REPORT_AFTER):
            return
        report["final"] = run_id
        try:
            ok, msg = send_stats_graph("Macro stopped", partial=True, final=True)
            log("Discord: final stats graph sent" if ok else f"Discord: {msg}")
        except Exception as e:  # noqa: BLE001
            log(f"Discord: could not build the graph: {type(e).__name__}: {e}")


def reporter_main(run_id):
    """Background timer: every N hours (Settings) while the macro runs, record that interval
    and (if turned on) send the graph to Discord."""
    from ymir import preferences
    last = time.time()
    plan, due = None, 0.0
    while report["run"] == run_id and running():
        time.sleep(1)
        wh = preferences.settings["webhook"]
        wanted = (wh["graph_on_clock"], wh["graph_hours"])
        if wanted != plan:          # first pass, after a report, or the setting was changed
            plan = wanted
            on_clock, hours = plan
            due = next_clock_mark(time.time(), hours) if on_clock else last + 3600 * hours
        if time.time() < due:
            continue
        plan = None
        last = time.time()
        report["window"] = (report["since"], last)
        report["since"] = last
        entry = current_entry()
        report["base"] = snapshot()
        report["hourly"].append(entry)
        del report["hourly"][:-24]
        if preferences.settings["webhook"]["hourly_graph"] and webhook_url():
            try:
                ok, msg = send_stats_graph("Stats report")
                log("Discord: stats graph sent" if ok else f"Discord: {msg}")
            except Exception as e:  # noqa: BLE001 - never kill the timer
                log(f"Discord: could not build the graph: {type(e).__name__}: {e}")
    time.sleep(3)                   # a catch may still be being read
    final_report(run_id)


def start_reporter():
    from ymir.fisch import levels
    report["run"] += 1
    fisch_events.clear()
    levels._money_seen.clear()
    _catch.pop("money_odd", None)
    _catch.pop("level_at", None)        # read level and money at the first reel
    report.update(base=snapshot(), hourly=[], t0=time.time(), since=time.time())
    threading.Thread(target=reporter_main, args=(report["run"],), daemon=True).start()
