# Block help

Blocks are the same macro as the script, drawn as cards. Whatever you do here is written to the script, and the other way round - switch tabs any time.

## Building

- **+ Add block** opens the block library on the right. Click a block to add it (after the selected one), or search by name.
- **Click a card** to select it. Its settings open in the side window. Press **Done** to go back to the library.
- **Drag a card** by its grip to move it. A block with things inside it (If, Repeat ...) moves together with everything inside.
- The arrow on a block that holds others folds it up.
- The eye hides a block: it stays in the macro but is skipped (shown struck through). It is saved as `#off:` in the script.

## Keyboard

| Keys | Action |
|:--|:--|
| Ctrl+Z / Ctrl+Y | undo / redo |
| Ctrl+D | duplicate the selected block |
| Delete | remove the selected block |
| Alt+Up / Alt+Down | move the selected block |

The shortcuts don't fire while you are typing in a box.

## The blocks

### Keyboard

| Block | What it does |
|:--|:--|
| Press key | tap a key once |
| Double-tap key | tap it twice, quickly |
| Hold key | hold it down for a set time |
| Spam key | tap over and over for a set time (gap = seconds between taps) |
| Key down / Key up | hold a key until you add the matching *Key up* |

### Mouse and movement

| Block | What it does |
|:--|:--|
| Click | click a button, at a spot or wherever the mouse is |
| Spam click | click over and over. Set clicks per second **or** the click delay - they follow each other |
| Move mouse | move to a screen spot |
| Move relative | move by pixels (turns the camera in many games) |
| Click picture | find a picture on screen and click it. "look for" = how long to keep searching |

### Timing and recordings

| Block | What it does |
|:--|:--|
| Wait | pause. A range like `0.5-1.2` is a random pause |
| REC block | play a `.rec` recording exactly as recorded |
| Import .rec | add a recording as one REC block, or convert it into separate blocks you can edit |

### Logic

| Block | What it does |
|:--|:--|
| Step | a named group. Blocks inside belong to this step on the status card |
| If | run the blocks inside only when the picture condition is true. **+ Else** adds the other branch |
| Repeat | run the blocks inside N times (blank = forever, until Stop) |
| Listener | watch the screen in the background and run the blocks inside whenever the picture shows up |
| At the same time | run several lanes at once. **+ Add lane** adds one |

Each of these ends with an **End** card - don't remove it, a block without its End shows an error.

### Conditions

An If or Listener condition is rows of `[not] find [picture]`. Click the **AND / OR** pill between two rows to switch it. A condition written in some other shape shows as plain text.

### Lanes

A lane starts **N seconds after the block started**. 0 means together with the first lane, 2 means it starts when the first has been running for 2 seconds. Set the block to finish when *all* lanes are done or when the *main* (first) lane is - the others are then cancelled.

### Output

| Block | What it does |
|:--|:--|
| Action text | title and detail shown on the status card |
| Add loot | count a drop. Main drops are counters on the main window, extras fold under Details |
| Log message | write in the activity log |
| Status message | show text on the status card |
| Comment | a note for yourself - the macro ignores it |

### Discord

| Block | What it does |
|:--|:--|
| Discord message | send text to your webhook. `{runs}` and `{time}` are filled in. The ping switch mentions you |
| Discord screenshot | the same, with a screenshot |
| Discord embed | a coloured card with a title and text. Needs a webhook in Settings > Discord, otherwise it does nothing |

### Stop macro

Stops the whole macro right there, like pressing the start / stop hotkey.

## Colours on the cards

| Colour of the note under a block | Meaning |
|:--|:--|
| red | an error: the macro can't run this. Fix it or remove the block |
| yellow | a warning: it will run, but something is off (a picture is missing, Discord isn't set up) |
| grey | just a hint |

An **Unknown line** card is something the Blocks tab doesn't understand. Fix it in the Script tab.

## Pictures

Pictures come from the dropdown in the block, or press **Add** to add a new file. Send the picture files along with the `.ymir` when you share it.
