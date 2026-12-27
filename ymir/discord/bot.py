"""ymir: discord.bot."""
import cv2
import json
import re
import threading
import urllib.request

from ymir.config import WEBHOOK_TIMEOUT
from ymir.control import request_start, request_stop, running, toggle_pause
from ymir.discord.reports import grab_monitor, send_stats_graph
from ymir.discord.webhook import DISCORD_API, bot_ready, graph_channel_id, post_webhook
from ymir.events import log, state, stats
from ymir.preferences import settings


# ------------------------- Discord bot: !commands -------------------------
# The bot reads the channel with plain HTTPS requests (no extra library): every BOT_POLL_SECONDS it
# asks for the messages that are newer than the last one it has seen. Needs "Message Content Intent"
# turned on for the bot in the Discord developer portal. Only the user IDs typed in Settings may use it.
BOT_PREFIX = "!"


BOT_POLL_SECONDS = 2.0


BOT_COMMANDS_TEXT = "!start  !pause  !resume  !stop  !screenshot  !stats  !status  !help"


_bot = {"stop": None, "sig": None}


def bot_allowed_ids():
    """The Discord user IDs that may give commands (the User ID box; several separated by commas)."""
    raw = settings["webhook"]["user_id"]
    return {p for p in re.split(r"[,\s]+", raw.strip()) if p.isdigit()}


def _bot_api_get(path, token):
    req = urllib.request.Request(DISCORD_API + path, method="GET", headers={
        "Authorization": "Bot " + token, "User-Agent": "ymir-macro/1.0"})
    with urllib.request.urlopen(req, timeout=WEBHOOK_TIMEOUT) as r:
        return json.loads(r.read().decode("utf-8") or "[]")


def _bot_say(text, png=None, title="ymir"):
    ok, msg = post_webhook(text, png=png, ping=False, title=title)
    if not ok:
        log(f"Discord bot: {msg}")


def _bot_status_text():
    if not running():
        phase = "Not running"
    elif state["quit"]:
        phase = "Stopping"
    elif state["paused"]:
        phase = "Paused"
    else:
        phase = str(state["phase_status"]).capitalize()
    return f"{phase}  -  runs: {stats['runs']}, errors: {stats['errors']}"


def _bot_run(cmd):
    """Run one command (in its own thread, so a slow screenshot never blocks the listener)."""
    try:
        if cmd == "start":
            if running() and not state["quit"]:
                request_start()
                _bot_say("The macro is already running. " + _bot_status_text())
            else:
                request_start()
                _bot_say("Starting the macro...")
        elif cmd == "pause":
            if not running():
                _bot_say("The macro isn't running.")
            else:
                toggle_pause()
                _bot_say("Paused." if state["paused"] else "Resumed.")
        elif cmd == "resume":
            if running() and state["paused"]:
                toggle_pause()
                _bot_say("Resumed.")
            else:
                _bot_say("The macro isn't paused.")
        elif cmd == "stop":
            if running():
                request_stop()
                _bot_say("Stopping the macro...")
            else:
                _bot_say("The macro isn't running.")
        elif cmd in ("screenshot", "ss", "screen"):
            png = cv2.imencode(".png", grab_monitor())[1].tobytes()
            _bot_say("", png=png, title="Screenshot")
        elif cmd in ("stats", "graph"):
            ok, msg = send_stats_graph("Stats", partial=True)
            other = graph_channel_id()
            if not ok:
                _bot_say(f"Could not send the stats: {msg}")
            elif other and other != settings["webhook"]["channel_id"].strip():
                _bot_say(f"Stats posted in <#{other}>")
        elif cmd == "status":
            _bot_say(_bot_status_text())
        elif cmd in ("help", "commands"):
            _bot_say("Commands: " + BOT_COMMANDS_TEXT)
    except Exception as e:  # noqa: BLE001
        log(f"Discord bot: command '{cmd}' failed: {type(e).__name__}: {e}")


def _bot_handle(msg, warned):
    author = msg.get("author") or {}
    if author.get("bot"):
        return
    text = (msg.get("content") or "").strip()
    if not text:
        if not warned.get("empty") and not msg.get("attachments") and not msg.get("embeds"):
            warned["empty"] = True
            log("Discord bot: the messages arrive empty - turn on 'Message Content Intent' "
                "for the bot in the Discord developer portal")
        return
    if not text.startswith(BOT_PREFIX):
        return
    parts = text[len(BOT_PREFIX):].split()
    if not parts:
        return
    cmd = parts[0].lower()
    allowed = bot_allowed_ids()
    if str(author.get("id")) not in allowed:
        if not allowed and not warned.get("noid"):
            warned["noid"] = True
            _bot_say("Commands are off: type your Discord user ID in ymir > Settings > Discord first.")
        return
    threading.Thread(target=_bot_run, args=(cmd,), daemon=True).start()


def _bot_loop(stop, token, channel):
    last, warned, down = None, {}, False
    while not stop.is_set():
        wait_s = BOT_POLL_SECONDS
        try:
            if last is None:     # first look: remember the newest message, don't run old commands
                first = _bot_api_get(f"/channels/{channel}/messages?limit=1", token)
                last = max((int(m["id"]) for m in first), default=0)
                log(f"Discord bot: listening for commands ({BOT_COMMANDS_TEXT})")
            else:
                msgs = _bot_api_get(f"/channels/{channel}/messages?after={last}&limit=20", token)
                for m in sorted(msgs, key=lambda m: int(m["id"])):
                    last = max(last, int(m["id"]))
                    _bot_handle(m, warned)
            down = False
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 404):
                why = {401: "the token was rejected (401)",
                       403: "the bot can't read that channel (403): give it View Channel + Read Message History",
                       404: "channel not found (404)"}[e.code]
                log(f"Discord bot: {why} - check Settings > Discord")
                return
            if e.code == 429:
                try:
                    wait_s = min(30.0, float(json.loads(e.read().decode("utf-8")).get("retry_after", 5)))
                except Exception:  # noqa: BLE001
                    wait_s = 5.0
            elif not down:
                down = True
                log(f"Discord bot: Discord answered {e.code} {e.reason}")
        except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError) as e:
            if not down:
                down = True
                log(f"Discord bot: could not reach Discord ({e})")
        stop.wait(wait_s)


def bot_restart():
    """Start / stop / restart the command listener so it matches the Discord settings."""
    wh = settings["webhook"]
    sig = (bool(wh["use_bot"]), wh["bot_token"].strip(), wh["channel_id"].strip(), wh["enabled"])
    if sig == _bot["sig"]:
        return
    _bot["sig"] = sig
    if _bot["stop"] is not None:
        _bot["stop"].set()
        _bot["stop"] = None
    if wh["enabled"] and bot_ready():
        stop = threading.Event()
        _bot["stop"] = stop
        threading.Thread(target=_bot_loop, args=(stop, sig[1], sig[2]), daemon=True).start()
