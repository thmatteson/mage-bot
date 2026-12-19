# mage-bot

Screen-reading mage bot for a self-hosted World of Warcraft server (written for a 3.3.5a client).

An in-game addon paints player and target state as a strip of ten coloured cells in the top-left corner.
A Python script captures that corner, decodes it about 20 times a second, and presses keys.
Nothing reads game memory or network traffic.

## Setup

1. Copy `addon/MageBotState` into the client's `Interface/AddOns` folder and enable it.
   On clients other than 3.3.5a, tick "Load out of date AddOns".
2. Edit the spell, buff and debuff lists at the top of `MageBotState.lua`, and the matching lists and key bindings in `config.toml`. The order must be the same in both files.
3. Run the game windowed or borderless, with the top-left corner visible.
4. Install the Python side (Python 3.11+, Windows for real key presses):

```bash
pip install -r requirements.txt
```

## Use

Check that the strip decodes:

```bash
python -m magebot watch
```

Record a route by walking it yourself, then Ctrl+C to save:

```bash
python -m magebot record route.json
```

Run without pressing any keys, to see what it would do:

```bash
python -m magebot run --route route.json --dry-run
```

Run for real (the game window must have focus; Ctrl+C in the terminal stops it):

```bash
python -m magebot run --route route.json
```

If the strip cannot be decoded (game hidden, loading screen), the bot releases all held keys and waits.

## Tests

```bash
python -m pytest
```

The tests cover decoding from synthetic screenshots, navigation maths and rotation decisions. The addon and live key input have not been tested against a running client.
