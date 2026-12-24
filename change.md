# Changelog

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