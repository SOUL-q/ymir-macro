# Changelog

## v1.6.1

- Fixed version manager (will be in effect for all future versions)

## v1.5.5 ~ v1.6.0

- Fixed rejoining in VIP servers.
- Added the Colossal Raid macro with rejoin compatibility.
- Made minor fixes to the Universal config.
- Added a confidence slider for every image.

### Confidence Slider
- Determines the minimum similarity percentage required for an image to be detected.
- Examples:
  - **Confidence = 1.0:** The image must match exactly, pixel by pixel.
  - **Confidence = 0.85:** The image must be at least 85% similar.
  - **Confidence = 0.45:** The image only needs to be 45% similar, which may result in false positives (e.g., a slightly yellow image could be mistakenly detected as a yellow UI button).
- This feature provides users with greater control over image detection accuracy.

- Added a cropping tool to the Fix Image Detection window, allowing users to crop existing screenshots instead of having to retake them multiple times.
- Fixed several UI bugs.
- Added UI support for macOS and Linux (hopefully!).


## v1.5.4
- Improved the UI, Optional option to have less windows pop up
- Added auto equip modifiers for rejoin feature
- Added option to join VIP server when rejoining

## v1.5.5 ~ v1.5.6

- Fixed rejoining in VIP servers.
- Added the Colossal Raid macro with rejoin compatibility.
- Made minor fixes to the Universal config.
- Added a confidence slider for every image.

### Confidence Slider
- Determines the minimum similarity percentage required for an image to be detected.
- Examples:
  - **Confidence = 1.0:** The image must match exactly, pixel by pixel.
  - **Confidence = 0.85:** The image must be at least 85% similar.
  - **Confidence = 0.45:** The image only needs to be 45% similar, which may result in false positives (e.g., a slightly yellow image could be mistakenly detected as a yellow UI button).
- This feature provides users with greater control over image detection accuracy.

- Added a cropping tool to the Fix Image Detection window, allowing users to crop existing screenshots instead of having to retake them multiple times.
- Fixed several UI bugs.
- Added UI support for macOS and Linux (hopefully!).


## v1.5.4
- Improved the UI, Optional option to have less windows pop up
- Added auto equip modifiers for rejoin feature
- Added option to join VIP server when rejoining

## Latest (v1.4.6)
- Fixed universal config again.
- Added discord option option so you can use commands
- The bot commands are `!screenshot` `!start` `!stop` `!pause`
- Hopefully fixed virus detection(?)

## v1.4.5
- Brought back the legacy UI
- Added option to change the UI to a small top UI
- Improved the GUI slightly

## v1.4.4
- Added Improved discord webhook
- Special thanks to Hemo for helping with this 

## v1.4.3 Hotfix
- Changed the exe builder to avoid false positive virus detections

## v1.4.2 Hotfix
- Fixed blood awakening macro
- Added a fix for those who have issues with shift lock at start

## v1.4.1
- Improved and fixed every configs
- Added Discord server
- Added Guides section
- Improved the GUI
- Improved discord webhook


## v1.4.0

### Female Raid
- Must have `Atomic Armageddon`, `Divine decree`, `Blood Awakening`, `15th Commander`
- Configure the macro in settings. The macro wont work unless you setup the chest button locations
- If buttons or the loots are not being detected upload your own in `settings/config/Override-Asset`

### Loot
- Serum counters (attack, armor, female, beast, colossal) for missions and raids
- Raids can track vessels
- "Details" section with fragment and serum rows
- If they dont detect upload your own in `settings/config/Override-Asset`

### UI
- Asset editor has UI and Loot tabs
- Changelog in the footer
- Four new themes: `Crimson`, `Mono`, `Gold`, `Midnight`

## v1.3.6
* Added Fast mode in edit config to speed things up
* Added option to skip the usage of order advance, Change the image of "mission_start.png" to the picture of shifting or founder's order to make the macro start with some other ability's picture

## v1.3.5

### Edit Config:
* You are now able to edit the timings of every config to your liking
* This feature will be more expanded in the future with even more customizability 
### Asset Override:
* If the images aren't being detected, you can simply upload your own screenshot
* The Macro will work with any graphics settings/resolution and even with fullscreen (with Asset Override)
### Improved Failsafe feature:
* Now you have full customizability on where the macro should aim and how long to wait for the failsafe to trigger
* This will be improved even more in the future
