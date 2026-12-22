# Script help

A script is plain text: **one command per line**. Everything after a `#` is a comment the macro ignores. Indenting is optional (Tab adds 4 spaces, **Tidy** fixes the whole script) - the macro only reads the words.

## Header lines

| Line | What it does |
|:--|:--|
| `name:` | the macro's name (set by the Name box at the top) |
| `author:` | who made it (set by the Author box, optional) - shown next to the macro in the dropdowns |
| `description:` | a short note about the macro |

How often a macro repeats is **not** part of the script any more: Settings > Macros > **Repeat** sets it (forever or a number of times, and the delay between runs) for every macro and recording. An old `type:` line is ignored.

## Keyboard

| Command | What it does |
|:--|:--|
| `press KEY` | tap a key once |
| `doubletap KEY` | tap it twice, quickly |
| `hold KEY SECONDS` | hold a key down for a while |
| `down KEY` / `up KEY` | press / release a key. Don't forget the `up` |
| `spam KEY SECONDS [GAP]` | tap over and over. GAP = seconds between taps (default 0.1) |

Key names: `a`  `2`  `space`  `enter`  `f1`  `shiftleft`  `ctrlleft`  `up`  `down` ...

## Mouse

| Command | What it does |
|:--|:--|
| `click [X Y] [right]` | click where the mouse is, or at a screen spot |
| `spamclick SECONDS GAP [X Y] [right]` | click over and over. Clicks per second = 1 / GAP |
| `imgclick IMAGE [SECONDS] [right]` | find the picture on screen and click it. SECONDS = keep looking that long. Not found = skipped |
| `move X Y` | move the mouse to a screen spot |
| `moverel DX DY` | move the mouse by pixels (turns the camera in many games) |

**Pick click spot** in the toolbar fills in X and Y for you.

## Timing and recordings

| Command | What it does |
|:--|:--|
| `wait SECONDS` | pause. `wait 0.5-1.2` is a random pause between the two numbers |
| `rec NAME` | play a `.rec` recording (from Documents/ymir/Recordings) exactly as it was recorded |

## Messages

| Command | What it does |
|:--|:--|
| `status TEXT` | show TEXT on the status card |
| `log TEXT` | write TEXT in the log |
| `stop()` | stop the whole macro right there |
| `discord [ping] TEXT` | send a message to your Discord webhook. `ping` mentions you. `{runs}` and `{time}` are filled in |
| `discordshot [ping] TEXT` | the same, with a screenshot attached |
| `discordembed [ping] TITLE \| TEXT \| COLOR` | a coloured card. COLOR (optional): blue green red yellow orange purple pink teal gray or `#rrggbb` |

## Logic

```
if CONDITION
    ...runs when the condition is true
else
    ...runs when it is not (optional)
end
```

```
repeat 5
    ...runs 5 times (no number = forever, until you press Stop)
end
```

### Conditions

| Condition | Meaning |
|:--|:--|
| `find IMAGE` | the picture is on screen right now |
| `not find IMAGE` | it is not |
| `a and b` / `a or b` | combine two. `and` goes first |

## Doing things at the same time

```
together
    spamclick 10 0.1
also 2
    press e
end
```

Each `also` starts a new lane. The number after it is how many seconds after the block started that lane begins. The block is done when **every** lane is done. Write `together main` and it is done when the first lane is done (the others are cancelled). At most 6 lanes.

## Listeners

```
listen find accept.png every 1 cooldown 5
    imgclick accept.png
end
```

From this line until the run ends, ymir checks every S seconds (default 1). When the condition is true it runs the lines inside, then rests (default 5 seconds). The macro pauses while they run. A listener can't be inside another `listen` or a `together`.

## Pictures

`IMAGE` is a file name like `accept.png`. Add pictures with the **Images** button, or drop them in `asset_override`. Every picture a macro uses is listed in Settings > Macros > Pictures. Send the picture files along with your `.ymir` - whoever gets it needs them too. A missing picture shows red in the editor.

## Example

```
if find accept.png
    imgclick accept.png 2
else
    press space
    wait 0.5-1.2
end
wait 5
```

## Toolbar

- **Record** - do it once yourself and ymir writes the script
- **Check** - finds mistakes before you save
- **Tidy** - indents the whole script
- Blocks can be nested at most 6 deep.