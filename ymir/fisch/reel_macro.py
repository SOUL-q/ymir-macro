"""ymir: fisch.reel_macro."""
import cv2
import numpy as np
import os
import threading
import time

from ymir.config import IS_WIN
from ymir.discord.reports import fisch_event
from ymir.engine import tick, wait
from ymir.events import detail, log
from ymir.fisch.bar_finder import _reel_state, find_any_bar, fisch_settings, reel_result
from ymir.fisch.blackfairy import (
    BLACKFAIRY, _bf_last, _bf_missing_said, _bf_pictures, _bf_sizes, _bfx,
    _reel_find_blackfairy, blackfairy_box, outline_blackfairy)
from ymir.fisch.catches import read_catch
from ymir.fisch.custom_rods import CUSTOM, selected_rod
from ymir.fisch.halibut import HALIBUT, MarkChaser, find_marks, mark_zone, read_harpoon
from ymir.fisch.levels import check_level, screen_box
from ymir.fisch.strike import StrikeWatch
from ymir.fisch.reel import (
    ARIA, BarTracker, NoteChaser, _find_notes, _look_for_shake_picture, _match_notes,
    _reel_find, _reel_find_aria, _save_later, _shake_seen, load_note_shapes, look_for_shake,
    note_zone)
from ymir.macros.actions import _macro_image
from ymir.macros.files import custom_macro_is_fisch, is_custom
from ymir.macros.syntax import image_exists
from ymir.paths import fisch_path
from ymir.platform_input import pydirectinput
from ymir.preferences import settings
from ymir.vision import _thread_sct, grab_screen
from ymir import events


class _NoInput:
    """Stands in for the mouse and keyboard while Test overlay is on."""
    def mouseDown(self, *_a, **_k):
        pass

    mouseUp = press = mouseDown


def _macro_reel(area, start_wait, fish, bars, tol, shake=0.0, cast=0.0, dry=False):
    """Wait for the bite (tapping Enter every `shake` seconds if set), then steer the bar with a
    PD controller: distance to the fish, damped by how fast the bar closes in on it."""
    pad = _NoInput() if dry else pydirectinput
    cfg = None
    if is_custom(settings.get("family", "")) and custom_macro_is_fisch(settings["family"]):
        cfg = fisch_settings()          # the Macro tab wins over the script
        if cfg["rodtype"] != BLACKFAIRY or cfg["detect"] != "Pictures":
            area = cfg["region"] or area
        start_wait = cfg["wait"]
        shake = max(10.0, cfg["shake_ms"]) / 1000.0 if cfg["nav"] == "Navigation" else 0.0
        cast = cfg["cast"] if cast else 0.0     # only if the script lets reel do the casting
    box = screen_box(*area)
    top = max(0.0, area[1] - 18)        # the "You just caught" message shows just above the region
    cbox = screen_box(20, top, 60, max(1.0, area[1] - top))

    def announce():
        if IS_WIN and not dry:      # testing: no catch is recorded or reported
            threading.Thread(target=read_catch, args=(cbox,), daemon=True).start()

    check_level()
    last_w, bar_at = box["width"] * 0.25, 0.0
    bar_x = 0.0
    width = box["width"]
    start = time.time()
    seen = prev = None              # prev = (time, bar centre, fish x)
    target, target_at, jumps = None, 0.0, 0
    bar_v = fish_v = tapped = 0.0
    found = 0
    held = False
    pressed_at = 0.0
    rodtype = cfg["rodtype"] if cfg else "Normal"
    custom = selected_rod(cfg) if cfg else None
    if custom:                  # replaces the rod type; no music minigame
        rodtype = CUSTOM
        area = cfg["region"] or area
        box = screen_box(*custom.box_area(area))
        log(f"reel: using the custom rod '{custom.name}' ({custom.mode})")
    if rodtype == BLACKFAIRY:
        box = blackfairy_box(area)
        _bf_sizes.clear()
        _bf_last.clear()
        _bf_pictures.clear()        # so a replaced picture is picked up on the next cast
        _bf_missing_said.clear()
    first_x = moved_at = dark_at = None
    changed_at = 0.0
    # no region picked (or a rod that is found by its pictures): look for the bar ourselves
    auto = bool(cfg) and (not cfg["region"] or (rodtype == BLACKFAIRY and cfg["detect"] == "Pictures"))
    hint = cfg["region"] if cfg and rodtype == BLACKFAIRY else None
    if rodtype == BLACKFAIRY:
        screen = (events._monitor["width"], events._monitor["height"])
        if _bfx.get("screen") != screen:        # sizes carry over unless the resolution changed
            _bfx.update(screen=screen, scale=None, fish_scale=None)
        _bfx.update(bar=None, h=0, fish_x=None, looks=0)
    tracker = BarTracker()
    looked_at, candidate = 0.0, None
    lost_saved, lost_saved_at = 0, 0.0
    bar_saved, bar_saved_at = 0, 0.0
    steer_logged = 0.0
    music = NoteChaser() if rodtype == ARIA and cfg["music"] == "On" else None
    if rodtype == HALIBUT:
        music = MarkChaser()        # the "!" is always caught
    zone_of = mark_zone if rodtype == HALIBUT else note_zone
    zone = screen_box(*zone_of(area)) if music else None
    shapes = load_note_shapes() if rodtype == ARIA and music and cfg["detect"] == "Pictures" else []
    note_sizes = {}
    _reel_state["notes"] = []

    def hold(want):
        nonlocal held, pressed_at
        # while holding, press again now and then in case the game missed it
        if want != held or (want and time.time() - pressed_at > 0.4):
            (pad.mouseDown if want else pad.mouseUp)(button="left")
            held, pressed_at = want, time.time()

    def steer(want):
        """hold() as the chosen rod needs it."""
        nonlocal changed_at
        if rodtype == "Dreambreaker" and ((moved_at and time.time() - moved_at >= 1.4)
                                          or time.time() - start >= 3.1):
            want = not want                     # this rod flips the controls
        if rodtype == "Requiem":                # it ignores quick clicking
            if want != held and time.time() - changed_at < 0.2:
                return
            if want != held:
                changed_at = time.time()
        hold(want)

    frame_at = 0.0
    strike = None
    if rodtype == BLACKFAIRY and cfg["sword"] == "On":      # its extra minigame, beside the reeling
        strike = StrikeWatch(pad, dry, cfg["special_key"])
        strike.start()
    try:
        if cast:
            _reel_state.update(text="Casting")
            detail("Casting")
            hold(True)
            wait(cast, scan=False)
            hold(False)
            wait(1.0, scan=False)
            start = time.time()
        _reel_state.update(text="Waiting for a bite")
        detail("Waiting for the reel bar")
        waiting_since, shake_looked = time.time(), 0.0
        while True:
            tick(scan=not dry)          # testing: the popup guard must not click
            fps = settings.get("capture_fps", 0)
            if fps:                     # the chosen limit on screenshots per second
                wait(max(0.0, frame_at + 1.0 / fps - time.time()), scan=False)
                frame_at = time.time()
            now = time.time()
            by_picture = (seen is None and cfg and cfg["detect"] == "Pictures"
                          and image_exists("shake.png"))
            if by_picture and not _shake_seen["busy"] and now - shake_looked >= 0.8:    # their own picture
                shake_looked = now
                tpl = _macro_image("shake.png")
                if tpl is not None:
                    _shake_seen["busy"] = True
                    threading.Thread(target=_look_for_shake_picture, args=(grab_screen(), tpl, now),
                                     daemon=True).start()
            elif seen is None and cfg and IS_WIN and not _shake_seen["busy"] and now - shake_looked >= 0.8:
                shake_looked, _shake_seen["busy"] = now, True
                # stops above the reel region, so our own status label is not read
                pic = np.array(_thread_sct().grab(screen_box(10, 8, 80, max(10.0, area[1] - 16))))[:, :, :3]
                threading.Thread(target=look_for_shake, args=(pic,), daemon=True).start()
            last, lost = None, False
            if seen is not None and bar_at:
                lost = now - seen > 0.3                 # out of sight for a while: search everywhere
                drift = bar_v * min(0.08, now - seen)
                last = (bar_x + drift, last_w)
            # after a first sighting, look again almost at once to confirm it
            if auto and seen is None and now - looked_at >= (0.03 if candidate else 0.1):
                looked_at = now
                whole = np.array(_thread_sct().grab(events._monitor))[:, :, :3]
                region = (custom.find(whole) if custom
                          else find_any_bar(whole, rodtype, fish, bars, tol, hint))
                if region and candidate and abs(region[1] - candidate[1]) <= 1.0:   # seen twice
                    if custom:
                        box = screen_box(*custom.box_area(region))
                        custom.reset()
                    else:
                        box = blackfairy_box(region) if rodtype == BLACKFAIRY else screen_box(*region)
                    width, last_w, auto = box["width"], box["width"] * 0.25, False
                    cbox = screen_box(20, max(0.0, region[1] - 18), 60, max(1.0, min(18.0, region[1])))
                    log("reel: found the reel bar automatically")
                    area, _reel_state["region"] = tuple(region), region
                    zone = screen_box(*zone_of(area)) if music else None
                    tracker.reset()
                candidate = region
            shot = np.array(_thread_sct().grab(box))[:, :, :3]
            if custom:
                hit = None if auto else custom.read(shot)
            elif rodtype == HALIBUT:
                hit = None if auto else read_harpoon(shot)
            elif rodtype == ARIA:
                hit = _reel_find_aria(shot, tracker, now)
                if seen is None and (hit is None or hit[0] is None):
                    tracker.reset()     # no reel yet: do not remember scenery
                if seen is not None and (hit is None or hit[0] is None) and lost_saved < 20 \
                        and now - lost_saved_at >= 0.5:     # keep a few pictures of misses
                    lost_saved, lost_saved_at = lost_saved + 1, now
                    try:
                        folder = fisch_path("aria_debug")
                        os.makedirs(folder, exist_ok=True)
                        _save_later(os.path.join(folder, f"fish_lost_{lost_saved:02d}.png"), shot.copy())
                    except Exception:  # noqa: BLE001
                        pass
            elif rodtype == BLACKFAIRY:
                hit = None if auto else _reel_find_blackfairy(shot)     # nothing until located
                if hit:
                    outline_blackfairy(box, area, hit)
            else:
                hit = _reel_find(shot, fish, bars, tol, last, lost)
            if seen is None:        # not biting yet: two good frames in a row start the reel
                if _shake_seen["at"] >= waiting_since:
                    _reel_state.update(text="Shaking" if now - _shake_seen["at"] < 3 else "Waiting for a bite")
                found = found + 1 if hit and hit[0] is not None and hit[2] else 0
                if found >= 2:
                    _reel_state.update(text="Minigame: reeling", result_until=0.0, bite_until=now + 1.0)
                    detail("Reeling")
                    seen = start = now
                    steer(True)         # click at once; steering takes over on the next frame
                # only trusted once the button has been read at least once since the program started
                elif dry and not found and now - start > 5:
                    return                  # testing: start over, so changed settings are used
                elif (not dry and _shake_seen["readable"] and not found
                      and now - max(_shake_seen["at"], waiting_since) > 7.0):
                    reel_result("Cast failed")
                    log("reel: no shake button and no reel bar - casting again")
                    if cfg["rod"].strip():
                        for _ in range(2):
                            pad.press(cfg["rod"].strip().lower())
                            wait(0.4, scan=False)
                    return
                elif not dry and now - start > start_wait:
                    _bf_sizes.clear()       # in case a remembered picture size is wrong
                    reel_result("No bite")
                    fisch_event("nobite")
                    log("reel: no bite - check the reel region if this keeps happening")
                    if cfg and cfg["rod"].strip():      # unstick: put the rod away and back
                        for _ in range(2):
                            pad.press(cfg["rod"].strip().lower())
                            wait(0.4, scan=False)
                    return
                elif shake and not found and now - tapped >= shake:
                    pad.press("enter")
                    tapped = now
            elif hit is None:
                if rodtype == "Darkheart" and (np.array(_thread_sct().grab(box))[:, :, :3].mean(axis=2)
                                               < 40).mean() >= 0.85:
                    dark_at = dark_at or now
                    if now - dark_at < 4:       # a black flash, not the end of the reel
                        seen = now
                        wait(0.004, scan=False)
                        continue
                gone = now - seen
                if gone > 0.15:
                    hold(False)         # never keep holding blind
                    prev = None
                if gone > 0.3:          # the bar has left: do not keep drawing its last look
                    _reel_state.update(hud=None, notes=[])
                if gone > 3:
                    reel_result("Reel finished")
                    log("reel: finished")
                    announce()
                    return
            else:
                seen = now
                dark_at = None
                raw, centre, bar_w = hit
                bar_w = bar_w or last_w
                last_w = bar_w if not bar_at else 0.9 * last_w + 0.1 * bar_w
                bar_x, bar_at = centre, now
                first_x = centre if first_x is None else first_x
                if not moved_at and abs(centre - first_x) > max(6, width * 0.02):
                    moved_at = now
                _reel_state["hud"] = (centre / width, bar_w / width,
                                      raw / width if raw is not None else target / width
                                      if target is not None and now - target_at < 0.7 else None, held)
                if rodtype == ARIA and bar_saved < 40 and now - bar_saved_at >= 0.5:
                    bar_saved, bar_saved_at = bar_saved + 1, now   # debug: what is seen as the bar
                    try:
                        folder = fisch_path("aria_debug")
                        os.makedirs(folder, exist_ok=True)
                        marked = np.ascontiguousarray(shot).copy()
                        for x, colour in ((centre - bar_w / 2, (0, 255, 0)), (centre + bar_w / 2, (0, 255, 0)),
                                          (raw, (0, 0, 255))):
                            if x is not None:
                                x = max(0, min(marked.shape[1] - 1, int(x)))
                                cv2.line(marked, (x, 0), (x, marked.shape[0] - 1), colour, 2)
                        _save_later(os.path.join(folder, f"bar_{bar_saved:02d}.png"), np.vstack((shot, marked)))
                        log(f"reel debug {bar_saved:02d}: bar {centre / width:.2f} size {bar_w / width:.2f} "
                            f"fish {'-' if raw is None else round(raw / width, 2)} held {held}")
                    except Exception as e:  # noqa: BLE001
                        log(f"reel debug: {e}")
                if raw is not None:
                    # ignore a one or two frame jump of the fish line (flashes, particles)
                    if target is not None and abs(raw - target) > width * 0.25 and jumps < 2:
                        jumps += 1
                    else:
                        if prev and abs(raw - prev[2]) > width * 0.15:
                            prev, fish_v = (prev[0], prev[1], raw), 0.0
                        target, target_at, jumps = raw, now, 0
                if target is not None and now - target_at < 0.45:     # remember a hidden fish briefly
                    aim = target
                    if music:
                        music.judge(now, centre, bar_w, zone["height"])
                        if now - music.looked_at >= 0.012:
                            music.looked_at = now
                            pic = np.array(_thread_sct().grab(zone))[:, :, :3]
                            # Pictures mode (with note pictures there), else by colour
                            found_notes = (find_marks(pic) if rodtype == HALIBUT else
                                           _match_notes(pic, shapes, note_sizes) if shapes else _find_notes(pic))
                            music.snapshot(pic, found_notes, now)
                            # in the reel's own pixels (the "!" zone is a bit wider than the reel)
                            off = box["left"] - zone["left"]
                            found_notes = [(x - off, y, w, h) for x, y, w, h in found_notes]
                            music.update(found_notes, now, width, zone["height"], target)
                            _reel_state["notes"] = [
                                (t["x"] / width, t["y"] / zone["height"], t["w"] / width,
                                 t["h"] / zone["height"], t["vy"] / zone["height"], t["t"])
                                for t in music.shown(now, width, zone["height"])]
                        aim = music.aim(now, target, bar_w, width, zone["height"])
                    if prev and now > prev[0]:
                        dt, limit = now - prev[0], width * 2.5
                        bar_v += 0.6 * (max(-limit, min(limit, (centre - prev[1]) / dt)) - bar_v)
                        fish_v += 0.6 * (max(-limit, min(limit, (target - prev[2]) / dt)) - fish_v)
                    prev = (now, centre, target)
                    if aim < bar_w / 2:                  # fish at an end: just pin the bar there
                        steer(False)
                    elif aim > width - bar_w / 2:
                        steer(True)
                    else:
                        control = 0.5 * (aim - centre) - 0.28 * (bar_v - (fish_v if aim == target else 0.0))
                        dead = max(2.0, width * 0.005)
                        # on target: tap quickly so the bar hovers instead of drifting
                        steer(control > 0 if abs(control) > dead else now % 0.06 < 0.03)
                    if rodtype == ARIA and now - steer_logged >= 0.2:     # debug: what it decided
                        steer_logged = now
                        side = ("left end" if aim < bar_w / 2 else
                                "right end" if aim > width - bar_w / 2 else "follow")
                        log(f"reel steer: aim {aim / width:.2f} fish {target / width:.2f} "
                            f"bar {centre / width:.2f} size {bar_w / width:.2f} "
                            f"speed {bar_v / width:.2f} {side} held {held}")
                else:
                    hold(False)
                    prev = None
                    _reel_state["notes"] = []
            if seen is not None and now - start > 120:
                reel_result("Gave up (too long)")
                log("reel: gave up after too long")
                return
            wait(0.004, scan=False)
    finally:
        if strike:
            strike.stop()
            strike.join(1.0)
        if held:
            pad.mouseUp(button="left")
