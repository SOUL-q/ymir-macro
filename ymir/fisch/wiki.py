"""ymir: fisch.wiki."""
import base64
import cv2
import difflib
import json
import numpy as np
import os
import queue
import re
import subprocess
import tempfile
import threading
import time
import urllib.request

from ymir.config import IS_WIN
from ymir.events import log
from ymir.fisch.catch_text import cached_table
from ymir.paths import fisch_path


# ----- reading the "You just caught a ..." message (screen only) -----
CATCH_RE = re.compile(r"caught\s+an?\s+(.+?)\s+at\s+([\d.,]+)\s*kg", re.I)


# Rarity is looked up by fish name (a list from the Fisch wiki). The letter colours are only the
# backup: the flat colours, plus the Exotic / Secret / Divine Secret gradients by their mix.
FISH_WIKI_URL = "https://fischipedia.org/wiki/Fish"


CATCH_COLOURS = {"#909090": "Trash", "#8bb7bb": "Common", "#a0fea8": "Uncommon", "#c087c6": "Unusual",
                 "#746ab1": "Rare", "#edb36b": "Legendary", "#f93c75": "Mythical", "#4963d7": "Limited",
                 "#75f9b2": "Relic", "#f93d04": "Fragment", "#abfa2e": "Seed", "#a938fb": "Gemstone",
                 "#fa0000": "Apex", "#faafaf": "Extinct"}


_catch = {"last": "", "seen": ("", 0.0)}


# The OCR built into Windows 10 / 11, so nothing has to be installed. Prints x|y|w|h|word.
OCR_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$as = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, $type) { $task = $as.MakeGenericMethod($type).Invoke($null, @($op)); $task.Wait(-1) | Out-Null; $task.Result }
[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics,ContentType=WindowsRuntime] | Out-Null
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('@PATH@')) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$dec = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bmp = Await ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
$result = Await ($engine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
foreach ($line in $result.Lines) { foreach ($word in $line.Words) { $r = $word.BoundingRect; '{0}|{1}|{2}|{3}|{4}' -f [int]$r.X, [int]$r.Y, [int]$r.Width, [int]$r.Height, $word.Text } }
$stream.Dispose()
"""


class _OcrServer:
    """One PowerShell that stays open and reads picture after picture. Starting a new one for
    every read cost far more than the reading itself."""

    def __init__(self):
        self.lock = threading.Lock()
        self.proc = self.lines = None
        self.failed = False             # it did not work here: read the old way from then on
        self.proven = False             # it has read some text at least once

    def command(self):
        head, body = OCR_SCRIPT.split("$file = ", 1)        # one-time setup / per picture
        body = ("$file = " + body).replace("'@PATH@'", "$path").replace(
            "{ $r = $word.BoundingRect; ", "{ $r = $word.BoundingRect; [Console]::WriteLine(").replace(
            "$word.Text }", "$word.Text) }")
        script = ("$ProgressPreference = 'SilentlyContinue'\n" + head
                  + "while ($null -ne ($path = [Console]::In.ReadLine())) {\ntry {\n" + body
                  + "\n$bmp.Dispose()\n} catch { }\n[Console]::WriteLine('#END')\n}\n")
        return ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand",
                base64.b64encode(script.encode("utf-16-le")).decode("ascii")]

    def start(self):
        self.proc = subprocess.Popen(                   # no window, below normal priority
            self.command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=(0x08000000 | 0x00004000) if IS_WIN else 0)
        self.lines = queue.Queue()

        def pump(out, lines):
            for line in out:
                lines.put(line.decode("utf-8", "replace").strip())
            lines.put(None)
        threading.Thread(target=pump, args=(self.proc.stdout, self.lines), daemon=True).start()

    def read(self, path):
        """The output lines for one picture, or None when the server can't be used. The path
        must be plain: it goes down a pipe in the console's own code page."""
        with self.lock:
            if self.failed or not path.isascii():
                return None
            try:
                if self.proc is None or self.proc.poll() is not None:
                    self.start()
                self.proc.stdin.write((path + "\n").encode("ascii"))
                self.proc.stdin.flush()
                got, end = [], time.time() + 20.0
                while True:
                    line = self.lines.get(timeout=max(0.1, end - time.time()))
                    if line is None:
                        raise OSError("the text reader closed")
                    if line == "#END":
                        return got
                    got.append(line)
            except (OSError, ValueError, queue.Empty) as e:
                self.failed = True
                if self.proc is not None:
                    self.proc.kill()
                log(f"text reading: using the slower way ({type(e).__name__})")
                return None


_ocr_server = _OcrServer()


def _ocr_words(img):
    """[(x, y, w, h, word)] in the picture's own pixels."""
    grow = min(2.0, 2500.0 / max(img.shape[:2]))         # the Windows reader has a size limit
    ok, png = cv2.imencode(".png", cv2.resize(img, None, fx=grow, fy=grow, interpolation=cv2.INTER_CUBIC))
    fd, path = tempfile.mkstemp(suffix=".png")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(png.tobytes())
        def parse(lines):
            found = []
            for line in lines:
                part = line.strip().split("|", 4)
                if len(part) == 5 and all(v.lstrip("-").isdigit() for v in part[:4]):
                    found.append((*(int(int(v) / grow) for v in part[:4]), part[4]))
            return found

        words = parse(_ocr_server.read(path) or [])
        if not words:           # nothing from the server: check the old way, which reports errors
            if _ocr_server.failed or not path.isascii() or not _ocr_server.proven:
                script = OCR_SCRIPT.replace("@PATH@", path.replace("'", "''"))
                run = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", "-"],
                                     input=script.replace("\n\n", "\n").encode("utf-8"),
                                     capture_output=True, timeout=20,
                                     creationflags=0x08000000)     # no console window
                words = parse(run.stdout.decode("utf-8", "replace").splitlines())
                if words and not _ocr_server.proven and not _ocr_server.failed:
                    _ocr_server.failed = True       # it reads nothing where the old way does
                if not words and run.stderr:
                    log("catch: text reading failed: " + run.stderr.decode("utf-8", "replace").strip()[:200])
        else:
            _ocr_server.proven = True
        return words
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def _text_colour(img):
    """(name, (r, g, b)) of the letters in a word's box: the commonest bright colour next to the
    dark outline, so the scenery behind the text is mostly ignored."""
    dark = (img.max(axis=2) < 80).astype(np.uint8)
    near = cv2.dilate(dark, np.ones((5, 5), np.uint8)) > 0
    pix = img[near & (img.max(axis=2) > 140)]
    if not len(pix):
        return "unknown", (128, 128, 128)
    keys, counts = np.unique(pix >> 5, axis=0, return_counts=True)
    b, g, r = (int(v) for v in pix[((pix >> 5) == keys[counts.argmax()]).all(axis=1)].mean(axis=0))
    h, sat, _v = (int(v) for v in cv2.cvtColor(np.uint8([[[b, g, r]]]), cv2.COLOR_BGR2HSV)[0, 0])
    if sat < 50:
        name = "white"
    else:
        name = next((n for top, n in ((8, "red"), (23, "orange"), (35, "yellow"), (85, "green"),
                                      (130, "blue"), (155, "purple"), (173, "pink")) if h < top), "red")
    return name, (r, g, b)


def _wiki_fish(page):
    """{fish name: rarity} from the rows of the wiki's fish table."""
    out = {}
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S | re.I):
        cell = re.search(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.S | re.I)
        rarity = re.search(r"rarity-([a-z]+(?:[-_](?:secret|plus))?)", row, re.I)
        if not (cell and rarity):
            continue
        name = re.sub(r"<[^>]+>", " ", cell.group(1))
        name = re.sub(r"rarity-[\w-]+;?", " ", name.replace("&#39;", "'").replace("&amp;", "&"))
        name = " ".join(name.split())
        # the page has other tables too: a "name" without letters ("+35%") is not a fish
        if name and len(name) < 50 and any(ch.isalpha() for ch in name):
            out[name] = rarity.group(1).replace("-", " ").replace("_", " ").title()
    return out


def fish_table():
    return cached_table("fish", _load_fish_table)


def _load_fish_table():
    """The wiki list (kept for a week) plus the user's own fixes in fisch_fish_custom.json."""
    def read(path):
        try:
            with open(path, "r", encoding="utf-8-sig") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    path = fisch_path("fisch_fish.json")
    table = read(path)
    old = not table or time.time() - os.path.getmtime(path) > 7 * 86400
    if old and time.time() - _catch.get("tried", 0) > 600:
        _catch["tried"] = time.time()
        try:
            req = urllib.request.Request(FISH_WIKI_URL, headers={"User-Agent": "Mozilla/5.0 ymir-macro"})
            with urllib.request.urlopen(req, timeout=20) as page:
                fresh = _wiki_fish(page.read().decode("utf-8", "replace"))
            if len(fresh) < 100:
                raise ValueError(f"only {len(fresh)} fish found on the page")
            table = fresh
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(table, fh, indent=1)
            log(f"catch: fish list updated ({len(table)} fish)")
        except (OSError, ValueError) as e:
            log(f"catch: couldn't get the fish list: {e}")
    return {**table, **read(fisch_path("fisch_fish_custom.json"))}


def rarity_by_name(fish, table):
    """Rarity for a name as read, or None. Mutations come first ("Shiny Big Floppy"), so the
    longest ending of the name that is in the list wins; small reading mistakes are forgiven."""
    known = {k.lower(): v for k, v in table.items()}
    words = fish.lower().split()
    for i in range(len(words)):
        name = " ".join(words[i:])
        if name in known:
            return known[name]
    for i in range(len(words)):
        close = difflib.get_close_matches(" ".join(words[i:]), list(known), 1, 0.88)
        if close:
            return known[close[0]]
    return None


def rarity_by_gradient(img):
    """Exotic / Secret / Divine Secret from the mix of letter colours in a name, or None."""
    dark = (img.max(axis=2) < 80).astype(np.uint8)
    near = cv2.dilate(dark, np.ones((5, 5), np.uint8)) > 0
    pix = img[near & (img.max(axis=2) > 140)]
    if len(pix) < 40:
        return None
    hue, sat, val = cv2.cvtColor(pix.reshape(-1, 1, 3), cv2.COLOR_BGR2HSV)[:, 0].astype(int).T
    colourful = sat >= 60
    if colourful.mean() > 0.6:
        h = hue[colourful]
        warm = ((h < 25) | (h >= 170)).mean()
        green = ((h >= 35) & (h < 80)).mean()
        cool = ((h >= 80) & (h < 130)).mean()
        if min(warm, green, cool) >= 0.1:                   # rainbow
            return "Exotic"
        if (((h >= 112) & (h < 160)).mean() > 0.85 and np.percentile(val, 75) > 225
                and np.percentile(h, 90) - np.percentile(h, 10) >= 8):     # blue to lilac shimmer
            return "Divine Secret"
    elif (sat < 40).mean() > 0.9:                           # white to grey shimmer
        if (val > 205).mean() >= 0.15 and ((val > 140) & (val < 185)).mean() >= 0.15:
            return "Secret"
    return None


def rarity_by_colour(rgb):
    """Nearest flat rarity colour, or None if none is close."""
    def lab(c):
        return cv2.cvtColor(np.float32([[c]]) / 255, cv2.COLOR_RGB2LAB)[0, 0]

    seen = lab(rgb)
    dist, name = min((float(np.linalg.norm(seen - lab([int(k[i:i + 2], 16) for i in (1, 3, 5)]))), v)
                     for k, v in CATCH_COLOURS.items())
    return name if dist < 18 else None
