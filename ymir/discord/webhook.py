"""ymir: discord.webhook."""
import json
import threading
import time
import urllib.request
import uuid

from ymir.config import WEBHOOK_TIMEOUT
from ymir.events import log


# --------------------------- Discord webhook ----------------------------
DISCORD_API = "https://discord.com/api/v10"


def bot_ready():
    """True when bot mode is on and the token / channel ID look usable."""
    from ymir import preferences
    wh = preferences.settings["webhook"]
    return bool(wh["use_bot"] and len(wh["bot_token"].strip()) >= 30
                and wh["channel_id"].strip().isdigit())


def webhook_url():
    """Where messages are sent: the bot's channel (bot mode) or the webhook URL. '' = Discord is off.
    (The name is kept: every "is Discord on?" check in the macro uses it.)"""
    from ymir import preferences
    wh = preferences.settings["webhook"]
    if not wh["enabled"]:
        return ""
    if wh["use_bot"]:
        return f"{DISCORD_API}/channels/{wh['channel_id'].strip()}/messages" if bot_ready() else ""
    url = wh["url"].strip()
    return url if url.startswith("https://") and "/api/webhooks/" in url else ""


def graph_channel_id():
    """The bot's separate channel for stats graphs. '' = none (webhook mode, empty or not a number)."""
    from ymir import preferences
    wh = preferences.settings["webhook"]
    cid = wh["graph_channel_id"].strip()
    return cid if wh["use_bot"] and cid.isdigit() else ""


def mention_id():
    from ymir import preferences
    wh = preferences.settings["webhook"]
    uid = wh["user_id"].strip()
    return uid if wh["mention"] and uid.isdigit() else ""


def post_webhook(text, png=None, ping=True, title="ymir", embed=None, channel=""):
    """Send one message (optionally with a PNG picture). Blocks; returns (ok, message).
    channel = bot mode only: post in this channel ID instead of the main one."""
    from ymir import preferences
    url = webhook_url()
    if url and channel and preferences.settings["webhook"]["use_bot"]:
        url = f"{DISCORD_API}/channels/{channel}/messages"
    if not url:
        if not preferences.settings["webhook"]["enabled"]:
            return False, "Discord is turned off"
        if preferences.settings["webhook"]["use_bot"]:
            return False, "The bot token or the channel ID is missing / not valid"
        return False, "No valid webhook URL (it starts with https://discord.com/api/webhooks/)"
    uid = mention_id() if ping else ""
    payload = {"content": f"<@{uid}> {text}" if uid else text,
               "allowed_mentions": {"users": [uid]} if uid else {"parse": []}}
    if embed is not None:
        payload["embeds"] = [embed]
    if png is None:
        body = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json"}
    else:
        base = embed if embed is not None else {
            "title": title, "color": 0x3B82F6,
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        payload["embeds"] = [dict(base, image={"url": "attachment://stats.png"})]
        boundary = uuid.uuid4().hex
        body = b"".join([
            (f"--{boundary}\r\n"
             'Content-Disposition: form-data; name="payload_json"\r\n'
             "Content-Type: application/json\r\n\r\n").encode(),
            json.dumps(payload).encode("utf-8"), b"\r\n",
            (f"--{boundary}\r\n"
             'Content-Disposition: form-data; name="files[0]"; filename="stats.png"\r\n'
             "Content-Type: image/png\r\n\r\n").encode(),
            png, b"\r\n",
            f"--{boundary}--\r\n".encode(),
        ])
        headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
    headers["User-Agent"] = "ymir-macro/1.0"   # Discord rejects the default python user agent
    if preferences.settings["webhook"]["use_bot"]:
        headers["Authorization"] = "Bot " + preferences.settings["webhook"]["bot_token"].strip()
    try:
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=WEBHOOK_TIMEOUT):
            return True, "Sent"
    except urllib.error.HTTPError as e:
        if preferences.settings["webhook"]["use_bot"] and e.code in (401, 403, 404):
            where = "graph channel" if channel else "channel"
            return False, {401: "Discord rejected the bot token (401)",
                           403: f"The bot can't write in that {where} (403): give it View Channel, "
                                "Send Messages and Attach Files",
                           404: f"The {where} was not found (404): check its ID"}[e.code]
        return False, f"Discord answered {e.code} {e.reason}"
    except (urllib.error.URLError, OSError, ValueError) as e:
        return False, f"Could not reach Discord: {e}"


def notify_async(text):
    """Send a webhook message in the background (never slows the macro down)."""
    if not webhook_url():
        return

    def work():
        ok, msg = post_webhook(text)
        if not ok:
            log(f"Discord: {msg}")
    threading.Thread(target=work, daemon=True).start()
