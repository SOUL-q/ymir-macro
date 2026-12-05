![image](image/ymir_logo_app.png)

AOT:R macro with a clean status window. Uses external keyboard/mouse input only. Farms **Outskirts : Skirmish** missions (must have Colossal serum) and the **Female Raid** and **Colossal Raid**, and lets you write or record your own macros.
Made with love and passion. Watch the Explanation [here](https://www.youtube.com/watch?v=PebrFqLHBug).

[![YouTube](https://img.shields.io/badge/YouTube-Subscribe-FF0000?logo=youtube&logoColor=white)](https://www.youtube.com/@SOULisCOOL1)
[![Support me on Patreon](https://img.shields.io/badge/Patreon-Support%20SOULvoid-f96854?logo=patreon&logoColor=white)](https://www.patreon.com/cw/SOULvoid)
[![Discord](https://img.shields.io/badge/Discord-Join%20the%20server-5865F2?logo=discord&logoColor=white)](https://discord.gg/ymirhub)
## Features

### Macro
- **5 built-in configs:** **Shiki**, **Universal**, **Blood Awakening** (missions) and **Female Raid**, **Colossal Raid** (raids)
- **Custom macros:** write your own script or record one, saved as a single `.ymir` file you can share (see [Custom macros](#custom-macros))
- Automatic routine (abilities, dashes, strafes, shift) with **RETRY** detection
- **Edit configs:** every timing and click spot can be changed, plus a fast mode for quicker scans
- Rebindable hotkeys and in-game keys in Settings

### Detection
- Detects the mission start, the **COMPLETED / FAILED** result, **loot** (scrolls, vessels, fragments and serums) and being **grabbed** (presses your escape key)
- Scales automatically to non-1080p screens, picks the monitor to watch, and has **low quality graphics** pictures
- **Fix image detection:** replace any picture with your own, paste a screenshot as a new picture, crop it and set its confidence

### Recovery
- **Failsafe:** rescues a mission that gets stuck after a set time, with its own click spot and a test button
- **Reconnect:** closes Roblox and rejoins the game when you get disconnected. Set up separately for Missions, Female Raid and Colossal Raid, with optional **Join VIP server** (paste your code)
- **Modifiers:** picks them for you when it rejoins (Oddball, Injury prone, Chronic injuries, Fog, Time trial; Simple, Boring, Evolution, Fatigue for the Colossal Raid)

### Stats and Discord
- Tracks missions, raids, completed / failed and loot, saved between runs
- **Mini stats bar** on top of Roblox (left, middle or right)
- **Discord**, using a webhook or a bot: stats and a screenshot after every mission or raid, a stats graph every few hours, and error pings
- **Bot commands** to control ymir from Discord: `!start` `!pause` `!resume` `!stop` `!reconnect` `!screenshot` `!stats` `!status` `!help`

### App
- Built-in **Guide** window for every config, plus a **Changelog**
- **Update checker:** looks for a new release on GitHub and installs it for you (footer > Updates)
- Settings are backed up automatically, and ymir offers to restore them if they differ
- Always on top, a collapsible window, GUI animations and **10 themes**: Default, Violet, Rose, Ember, Terminal, Ocean, Crimson, Gold, Midnight and Mono

### Supports various themes
![image](documentation/themes.png)

## Builds/layout (Important)

Every build has a full guide in the [`guides`](guides) folder, and the same guides open inside ymir from the **Guide** button.

| Config | Type | Full guide |
|---|---|---|
| Shiki | Mission | [build_shiki.md](guides/build_shiki.md) |
| Universal | Mission | [build_universal.md](guides/build_universal.md) |
| Blood Awakening | Mission | [build_blood.md](guides/build_blood.md) |
| Female Raid | Raid | [build_female.md](guides/build_female.md) |
| Colossal Raid | Raid | [build_colossal.md](guides/build_colossal.md) |

### Universal :
![image](documentation/layout_all.png)

- Founder's Blessing and Godforged required
- Works with every family but works better with `Reiss` and `Fritz`
- Dont unlock skill tree for `Fritz`
- Use cloak artifact
- Apotheosis and Afterimages helps
- Full details in [build_universal.md](guides/build_universal.md)

### Blood awakening:
![image](documentation/layout_blood.png)

- Not a lot of requirements for it but try to avoid using `Fritz`/`Yeager`.
- Use your best Shifter Build for colossal titan. Avoid Tatsujin/Flashsteps/Wings of freedom
- If you use wings of freedom select that in config
- Full details in [build_blood.md](guides/build_blood.md)

### Shiki:
![image](documentation/layout_shiki.png)

- Recommended to use <img src="documentation/divine.webp" width="20" height="20"> <img src="documentation/godforged.svg" height="18" alt="GODFORGED"> ; Can use artifacts with TS stats too
- Must have Founder's blessing ; better if you have avatar of ymir
- Recommended to use cloak (not scorched cloak)
- in config select Shiki on both Movement and Abilities
- Recommended to use Afterimages
- Full details in [build_Shiki.md](guides/build_shiki.md)

### Female Raid:
![image](documentation/layout_female.png)
- `Fritz` family, skill tree right - right - left, with Capstone - Capstone - no Capstone
- Perks (all required): Stormwrath, Avatar of Ymir, 15th Commander, Immortal, Adaptation, Font of Inspiration
- Artifacts: `Colossal Scars` and `Scorched Cloak`, both with `Shifter Dmg%`
- Memories (all required): Blood Awakening, Divine Decree, Sparks of Black, Shatterpoint, Elementalist/Tactician
- Full details in [build_female.md](guides/build_female.md)

### Colossal Raid:
![image](documentation/layout_colossal.png)
- `Fritz` family, skill tree right - left - left, with Capstone - Capstone - no Capstone
- Serum: Beast. Vessel: Impure Saviour (required)
- Perks (all required): Stormwrath, Flame Rhapsody (Legendary), 15th Commander, Immortal, Font of Vitality > Adaptation, Font of Inspiration
- Artifacts: `Bicorn` > `Crown` and `Crystal Necklace`, both with max `Crit Dmg%`
- Memories (all required): Blood Awakening, Divine Decree, Sparks of Black, Shatterpoint, Elementalist
- Full details in [build_colossal.md](guides/build_colossal.md)

## Custom macros

Click **+** in Settings > Configs to make your own macro. Write it as a small script or record it with the recorder. Every macro is one plain-text `.ymir` file in `Documents\Ymir Macro\Custom-Macros`, so sharing one means sending the file. Drop a received `.ymir` into that folder and it shows up in the dropdown.

- Commands include `press`, `doubletap`, `hold`, `down` / `up`, `wait`, `strafe`, `spam`, `click`, `move`, `find` and `imgclick`, with `repeat`, `if` / `else` for loops and conditions
- Macros can look for your own pictures (add them in the Macros tab of Fix image detection)
- Functions such as `retry()`, `trackloot()` and `openchest()` hook into the normal stats and Discord reports
- Add a `type:` line (`mission` or `raid`) so your runs are counted correctly

## Discord

ymir can post to Discord with a **webhook** (about 2 minutes to set up) or a **bot** (about 10 minutes, and it also lets you control ymir with commands). Step by step: [webhook.md](guides/webhook.md).

> Keep your webhook URL and bot token secret. Anyone with them can post as you.

## Requirements
- Windows, Python 3.10+ (macOS is supported as well and needs the Accessibility / Input Monitoring permission)
- Roblox in windowed / borderless mode

```
pip install -r requirements.txt
```

## Download
Get the latest `ymir.exe` from the [Releases](https://github.com/SOUL-q/ymir-macro/releases) page. After that, ymir can update itself from the footer.

## Run
```
python main.py
```
Default hotkeys: `F8` start, `F6` pause / resume, `F7` stop (changeable in Settings).

Keep the template images (`retry_text.png`, `mission_start.png`, `result_*.png`,
`loot_*.png`, `grabbed_text.png`, `ymir_logo_app.png`, `ymir.ico`) in the `image` folder next to `main.py`.

## Build an exe
Double-click `build.bat`. The result is `dist\ymir.exe`.

## Support
If ymir saves you time, you can support its development on Patreon:

**[patreon.com/cw/SOULvoid](https://www.patreon.com/cw/SOULvoid)**

## Notes
- Settings and stats are saved in `aotr_stats.json` in `Documents\Ymir Macro`. It can hold
  your webhook URL, so it is in `.gitignore` - don't share it.
- Slamming the mouse into a screen corner aborts the macro (pydirectinput failsafe).
- Use at your own risk; macros can break a game's rules.
