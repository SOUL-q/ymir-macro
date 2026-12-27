<div align="center">

<img src="image/ymir_logo_app.png" alt="ymir logo" width="380">

**A macro maker and player with scripts, drag-together blocks, picture detection and Discord alerts.**

[![YouTube](https://img.shields.io/badge/YouTube-SOULisCOOL1-FF0000?style=for-the-badge&logo=youtube&logoColor=white)](https://www.youtube.com/@SOULisCOOL1)
[![Discord](https://img.shields.io/badge/Discord-ymirhub-5865F2?style=for-the-badge&logo=discord&logoColor=white)](https://discord.gg/ymirhub)
[![Patreon](https://img.shields.io/badge/Patreon-SOULvoid-000000?style=for-the-badge&logo=patreon&logoColor=white)](https://www.patreon.com/cw/SOULvoid)

</div>

---

## 📚 Guides

| Guide | What's inside |
|---|---|
| [Block guide](guides/syntax_blocks.md) | Building macros with blocks |
| [Script guide](guides/syntax_script.md) | Every script command |
| [Discord guide](guides/webhook.md) | Webhook and bot setup |

## ✨ Features

- **Two ways to make a macro:** write a short script or build it from blocks.
- **Recorder:** record your mouse and keyboard, and play TinyTask-style `.rec` files.
- **Picture detection:** wait for, react to or click things that appear on screen.
- **Discord:** run and error alerts, screenshots, embeds, scheduled stat graphs and remote control.
- **Sharing:** pack a macro, its pictures, recordings and guide into one `.ymirpack`.
- **Fisch mode:** automatic reeling and shaking, rod types, catch logging, a fish tracker and a session report.
- **Stats:** run count, errors and loot counters, plus a compact stats bar while running.
- **Custom look:** many themes, accent colours, fonts and corner styles.
- **Multi-monitor:** choose which screen the macro watches.
- **Update checker:** looks for new releases, and the Windows `.exe` can update itself.

## 🎨 Themes

Pick a theme in **Settings > UI**. Accent colour, font, corners and animation speed are under **Advanced settings** in the same section. The Christmas theme is offered from 1 December to 10 January.

Here are six of the themes:

<div align="center">
<img src="guides/images/ymir_themes.png" alt="ymir in the Default, Mono, Ocean, Gold, Christmas and Synthwave themes" width="720">
</div>

*Default, Mono, Ocean, Gold, Christmas and Synthwave.*

## 🚀 Getting started

### Windows (.exe)

1. Download the latest `.exe` from [Releases](https://github.com/SOUL-q/ymir-macro/releases/latest).
2. Run it.
3. Press **+** to make or add a macro.
4. Press **F8** to start it.

### From source

```bash
git clone https://github.com/SOUL-q/ymir-macro.git
cd ymir-macro
pip install opencv-python numpy mss keyboard pydirectinput
python main.py
```

On macOS, install `pyautogui` and `pynput` instead of `keyboard` and `pydirectinput`, and allow Accessibility and Input Monitoring. `tkinterdnd2` is optional and adds drag and drop there.

### Building the `.exe`

On Windows, run `build.bat`. It installs the build tools and puts `ymir.exe`, its checksum files and `version.txt` in `dist`. The version number comes from `ymir/version.txt`, so change it there before a release.

### Project layout

| Path | Contents |
|---|---|
| `main.py` | Starts the app |
| `ymir/` | The app's code |
| `ymir/version.txt` | Release version number |
| `ymir/fisch/` | Fisch mode: reel, Blackfairy and catch reading |
| `ymir/macros/` | Macro files, parser, runtime and recorder |
| `ymir/discord/` | Webhook, bot and reports |
| `ymir/ui/` | Windows and widgets (`app`, `settings` and `editor` have their own folders) |
| `image/` | Logo, icons and built-in pictures |
| `guides/` | Guides and their screenshots |
| `built in/` | Built-in macros |

### Default hotkeys

| Key | Action |
|---|---|
| `F8` | Start / stop |
| `F6` | Pause / resume |
| `F7` | Open the Record window / stop recording |

You can change these in **Settings**.

## 📜 Macro scripts

A script is a plain text `.ymir` file with one command per line. Lines starting with `#` or `//` are comments, and indentation is optional.

```
name: My first macro
author: you
type: forever          # or: once

step Start
    status Looking for the play button
    imgclick play.png 10
    wait 1-2           # random pause
end

step Play
    repeat 5
        press e
        hold w 1.5
        spam space 2 0.1
    end

    if find retry.png and not find menu.png
        imgclick retry.png
    else
        log No retry button
    end
end

discordshot Run finished at {time}
```

| Command | What it does |
|---|---|
| `press KEY` / `doubletap KEY` | Tap a key once or twice |
| `hold KEY SECONDS` | Hold a key for a set time |
| `down KEY` / `up KEY` | Press and release separately |
| `spam KEY SECONDS [GAP]` | Tap a key repeatedly |
| `wait SECONDS` / `wait A-B` | Fixed or random pause |
| `click [X Y] [right]` | Click here or at a position |
| `spamclick SECONDS GAP [X Y] [right]` | Click repeatedly |
| `move X Y` / `moverel DX DY` | Move the mouse to a spot, or by an amount |
| `mousedown [left/right]` / `mouseup [left/right]` | Hold and release a mouse button |
| `reel [X Y W H] [OPTIONS]` | Play the Fisch reel minigame |
| `imgclick PICTURE [SECONDS] [right]` | Find a picture and click it |
| `rec NAME` | Play a recording |
| `waitgone PICTURE` | Wait until a picture has left the screen |
| `discordgraph TITLE` | Send the stats graph |
| `log TEXT` / `status TEXT` | Write to the activity log or status card |
| `action TITLE \| DETAIL` | Set the status card text |
| `loot NAME \| AMOUNT \| PICTURE \| main/extra` | Count a drop |
| `discord [ping] TEXT` | Send a Discord message |
| `discordshot [ping] TEXT` | Send a message with a screenshot |
| `discordembed [ping] TITLE \| TEXT \| COLOR` | Send an embed |
| `stop` | Stop the macro |

### Logic and flow

Each of these blocks closes with `end`.

- `repeat [TIMES]` loops the commands inside. Leave out the number to loop forever.
- `if find PICTURE` runs commands only when a picture is visible. It supports `else`, `not`, `and` and `or`.
- `schedule interval HOURS` runs its commands on the hours of the clock. `schedule clock HOURS` runs them every so many hours of run time.
- `step NAME` groups commands and shows the progress on the status card.
- `listen find PICTURE every 1 cooldown 5` keeps checking while the macro runs, and reacts when the picture appears.
- `together` runs up to 6 lanes at once. Start each extra lane with `also [SECONDS]`.

```
listen find popup_close.png every 2 cooldown 10
    imgclick popup_close.png
end

together main          # ends when the first lane ends
    hold w 5
also 1                 # starts 1 second later
    spam space 3 0.5
end
```

See the [script guide](guides/syntax_script.md) for more.

## 🧩 Blocks

The block editor lets you build the same macros without typing commands. Press **+ Add block**, pick one and fill in its fields.

| Group | Blocks |
|---|---|
| Keyboard | Press key, Double-tap key, Hold key, Key down, Key up, Spam key |
| Mouse | Click, Spam click, Mouse down, Mouse up, Move mouse, Move relative, Click picture |
| Logic | Wait, Wait until gone, Schedule, Repeat, If / Else, Listener, At the same time (lanes), Step, Stop macro |
| Info | Action text, Add loot, Log message, Status message, Comment |
| Discord | Discord message, Discord screenshot, Discord embed, Discord graph |
| Recordings | REC block, Import `.rec` |
| Fisch | Reel minigame |

An imported recording can stay as one **REC block** or be converted into separate blocks that you can edit.

See the [block guide](guides/syntax_blocks.md) for more.

## 🎣 Fisch mode

Add `tag: fisch` to a macro's header (or set its tag to Fisch in the editor). The Macros tab then shows these options, which override the values in the script:

| Option | What it does |
|---|---|
| Rod type | Normal, Dreambreaker, Requiem, Darkheart, Pinion's Aria or Blackfairy. Type in the field to search |
| Do music minigame | Catches falling notes, on rods that have them |
| Reel / Shake detection | Standard goes by colour, Pictures matches your pictures. Blackfairy needs Pictures for its reel |
| Shake mode | Navigation presses Enter for you, Off lets you shake yourself |
| Simulation | Shows a live picture of the reel while the macro runs |
| Simulation position | Middle, Top, Left or Right of the screen |
| Auto detect / Select region / Reset | Find the reel bar, drag a box around it, or clear it |

Under **Advanced settings**:

| Option | What it does |
|---|---|
| Shake every (ms) | Time between Enter presses |
| Cast hold (s) | How long to hold the cast, if the script lets `reel` cast |
| Give up on a bite after (s) | How long to wait before trying again |
| Rod slot key | Re-equips the rod after no bite |
| Auto setup at start | Sets graphics, zoom and camera |

For Navigation shaking, press `\` in Roblox once to turn on UI navigation.

In a script, `reel` takes an optional area (`X Y W H`, in percent of the screen) and these settings:

```
reel wait=30 tol=25 shake=0 cast=0
```

`fish=` and `bar=` set the colours to look for, as `#rrggbb` (separate several with commas).

On Windows, ymir also reads the catch message, logs the fish, weight and rarity, and posts it to Discord if a webhook or bot is set up.

### Simulation overlay

Turn on **Simulation** to see what the macro is doing on the reel: the bar, the fish, your last catch and the session value. The overlay follows your theme.

<div align="center">
<img src="guides/images/ymir_overlay_themes.png" alt="Simulation overlay in six themes" width="720">
</div>

*Example overlay with made-up values.*

### Fisch report

With a Fisch macro selected on Windows, the stats graph becomes a Fisch report:

<div align="center">
<img src="guides/images/fisch_report_example.png" alt="Example Fisch report with catch rate, rarity charts, best catches and relics" width="720">
</div>

*Example graph with made-up catches.*

- Fish caught, fish per hour, catch rate and estimated sell value, based on wiki prices
- Your level and the levels gained
- Money earned this session, with the Blackfairy rod
- Catches over time and the share of each rarity, up to Divine Secret
- The best catches and totals for the session, including Mythical or better
- A fish tracker (see below)
- A Relics panel with a count for each kind

#### Fish tracker

In **Settings > Discord > Stats graph**, pick up to three things to count: a mutation, a fish, or both together. Type in a field to search. A row left as **Any + Any** is not shown. The tracker settings appear only while a Fisch macro is selected.

Every catch is saved to `fisch/fisch_catches.json` with its time, fish, weight, rarity, mutation, size, traits, text colour and level (if read). **Reset** clears this file, including the relic counts.

See [credits](credit.md) for the projects this mode draws on.

## 🖼️ Picture detection

- Add your own pictures in the app, or put them in `Documents/ymir/asset_override`.
- Pictures are scaled from a 1080p base to match other screen heights.
- Turn on the confidence sliders if a picture is missed or matched by mistake.
- Turn on the overlay to see what the macro finds, with its score.
- **Popup guard:** a picture whose file name starts with `popup` is clicked automatically when it appears.

## 💬 Discord

Set this up in **Settings > Discord**, using either a webhook or a bot. You can get:

- a message after each run or when an error happens
- an optional ping
- a stat graph every 1 to 24 hours (see below)
- embeds made with the Embed builder

### Stat graph

Turn on **Stat graph**, set **Send every** and pick the timing:

- **Clock:** on full hours, such as 14:00 and 15:00
- **Interval:** counted from when the macro starts

The graph never pings you. A last one is also sent when you stop after 15 minutes or more. With **Stat graph** off, no graph is sent on its own.

### Bot commands

With a bot, you can also control the macro from your channel:

```
!start  !pause  !resume  !stop  !screenshot  !stats  !status  !help
```

With a bot, you can also set an optional **Graph channel ID**. Stats graphs are then posted only in that channel, while other messages and commands stay in the main one. The bot needs View Channel, Send Messages, Attach Files and Embed Links there.

Only the user IDs you enter in Settings can use commands. The bot needs **Message Content Intent** turned on. Never share your webhook URL or bot token.

Full steps are in the [Discord guide](guides/webhook.md).

## 🖥️ Compact mode

Turn on **Compact mode** in **Settings > UI > Layout** to replace the window with a small stats bar while the macro runs. You can then set the **Mini bar position** to Left, Middle or Right.

## 📁 Your files

Everything is saved in `Documents/ymir`.

| Folder | Contents |
|---|---|
| `Custom-Macros` | Your `.ymir` macros |
| `Recordings` | Your `.rec` files |
| `asset_override` | Your pictures |

Fisch mode keeps its files, including `fisch_catches.json`, in the `fisch` folder.

## ⚠️ Use responsibly

Many games and services don't allow macros. Check their rules first, as you use ymir at your own risk. Only run macros and packs from people you trust.

---

<div align="center">

Made by **SOUL** · [Join the Discord](https://discord.gg/ymirhub) · [Support on Patreon](https://www.patreon.com/cw/SOULvoid)

</div>
