# Changelog

## v2.2.5

### Fisch mode
- **Blackfairy** now plays its extra sword minigame, pressing F at the middle hole
- Added **Special move Keybind**: choose which key the sword minigame presses (F by default)
- **Do music minigame** is now On by default
- **Test overlay** (Debug section): watches the reel and shows the overlay and simulation without clicking
- The Overlay section is now called **Debug**
- Added the **Halibut Harpoon** rod type: reads the reel by colour and catches the "!" marks
- Added **Custom rods** (Advanced settings): teach a rod by picking colours or using pictures
- The Fisch settings are split into clearer sections and sit above Overlay
- New order in the Rod type list; Dreambreaker, Requiem and Darkheart are marked "Untested"

## v2.2.4

### Fisch mode
- Added the **Blackfairy** rod type (minigame will be added soon)
- Lots of improvements to Blackfairy
- Added a fish tracker: count up to 3 mutations, fish or both (find in discord->stat-graphs)
- Simulation settings moved just above Advanced settings
- Longer names now fit in the report's fish tracker

### Discord
- "Send on a schedule" is now "Stat graph"; when off, the final graph on stop is not sent either
- "On the clock" is now a Clock / Interval choice on the same line as "Send every"

### App
- Dropdown search: type in the field itself, with autofill
- New section headers on all Settings tabs + Improved visuals
- "Customize" is now "Advanced settings" inside the Theme section
- "Mini bar position" moved under Compact mode and only shows while it is on

## Coming soon
- **Lullaby** rod type macro

## v2.2.3

### Themes
- New themes: Christmas and Snow
- Added moving scenery to themes, with an "Animated theme" switch in Settings > UI

### Overlay
- Redesigned the Fisch overlay to follow your theme, with status and reel labels
- Added Simulation: a live picture of the reel, with your last catch and the session value

### Fisch mode
- Added estimated sell value (C$) to the report and Discord catch messages
- The report shows your level and levels gained
- The compact stats bar shows your latest catch
- Improved Pinion's Aria bar tracking and note catching
- Improved reel bar auto detect
- Improved fish name and level reading
- Fisch files now live in `Documents/ymir/fisch` (older files are moved there automatically)

## v2.2.2

### Base Macro
- Added Schedule block and Improved the UI
- The UI now scales with your resolution
- Improved previous blocks logic and UI
- Fixed built-in configs not working
- Built-in configs can now be edited (saved as a new config)

### Fisch mode
- Improved the Graphs and rarity detection for webhooks
- Added auto detect for region/reel bar
- Added Pinion's Aria rod type : Even does the minigame
- Every catch is saved with its details to `fisch_catches.json` (Reset clears it, relic counts included)
- The report shows "Mythical or better" instead of total weight

### Discord
- Optional graph channel for bots: stats graphs are posted only there
- New "On the clock" option: send stats graphs on full hours instead of counting from the start

## v2.2.1

### Fisch mode
- Tag a macro with `tag: fisch` to get Fisch options in the Macros tab
- `reel` command and Reel minigame block that play the reel bar for you
- Rod types: Normal, Dreambreaker, Requiem and Darkheart
- Navigation shaking, reel region selection and auto setup at start
- Catch logging with rarity, sent to your Discord webhook (Windows)

### Macros
- `mousedown` / `mouseup` commands and Mouse down / Mouse up blocks

### App
- New Fisch Discord report: catch rate, fish per hour, rarity charts and best catches (Windows)
- Cleaner Credits tab with blue, clickable links

## v2.2.0

First changelog entry. This is what ymir can do in this version.

### Macros
- Write macros as `.ymir` scripts or build them with blocks
- Logic with `repeat`, `if` / `else`, `step`, `listen` and `together`
- Record your input and play `.rec` files
- Share macros as `.ymirpack` files

### Picture detection
- Find and click pictures on screen
- Add your own pictures and adjust their confidence
- Popup guard and detection overlay

### Discord
- Webhook or bot support
- Messages, screenshots, embeds and stats graphs
- Bot commands to control the macro remotely

### App
- Themes and UI customization
- Stats and loot counters with a compact stats bar
- Multi-monitor support and custom hotkeys
- Update checker