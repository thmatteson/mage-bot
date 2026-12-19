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

## Agent mode

In agent mode Claude chooses what the character does, and the local loop carries it out in real time.

- **Local loop (about 20 times a second):** walking, the combat rotation, buffs, and fighting back when attacked.
- **Claude (once per directive, every few seconds):** picks one of `go_to`, `fight`, `rest`, `press`, `wait` or `done`, from the decoded state, a shrunken screenshot, and a log of what it already tried.

Sign in to the Claude API once (or set `ANTHROPIC_API_KEY`):

```bash
ant auth login
```

Then give it an objective. `--notes` is an optional text file with quest steps or coordinates:

```bash
python -m magebot agent --goal "Kill boars near the starting camp until level 3" --notes notes.md --dry-run
```

Drop `--dry-run` to let it press keys. Settings are under `[agent]` in `config.toml`: the model, effort, whether a screenshot is sent, the named keys Claude may press, and time limits per directive. Named map positions go under `[places]`.

Each directive is a paid API call, and the screenshot is sent to the Claude API. Set `send_screenshot = false` to send only the decoded state.

Walking is a straight line with no pathfinding. When the walker reports it is stuck, Claude is told and is expected to route around.

If the strip cannot be decoded (game hidden, loading screen), the bot releases all held keys and waits.

## Tests

```bash
python -m pytest
```

The tests cover decoding from synthetic screenshots, navigation maths, rotation decisions, directive execution and the shape of the request sent to Claude. The addon, live key input and live Claude calls have not been tested against a running client.
