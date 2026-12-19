"""Command line: watch the state, record a route, run the scripted bot, or run the agent."""
from __future__ import annotations

import argparse
import json
import time
import tomllib
from pathlib import Path

from .brain import Brain
from .nav import Navigator, distance
from .protocol import decode


def load_config(path: str) -> dict:
    with open(path, "rb") as f:
        return json.loads(json.dumps(tomllib.load(f)))


def make_capture(cfg: dict):
    from .capture import Capture

    c = cfg["capture"]
    return Capture(c["left"], c["top"], c["width"], c["height"])


def cmd_watch(cfg: dict, args) -> None:
    cap, strip = make_capture(cfg), None
    while True:
        state, strip = decode(cap.grab(), strip)
        print(state if state else "strip not found (is the addon loaded and the game visible?)")
        time.sleep(0.5)


def cmd_record(cfg: dict, args) -> None:
    cap, strip, route = make_capture(cfg), None, []
    aspect = cfg["nav"]["aspect"]
    print("Walk the route by hand. Press Ctrl+C to save.")
    try:
        while True:
            state, strip = decode(cap.grab(), strip)
            if state and state.position_valid:
                if not route or distance(*route[-1], state.x, state.y, aspect) >= args.spacing:
                    route.append((state.x, state.y))
                    print(f"point {len(route)}: {state.x:.4f}, {state.y:.4f}")
            time.sleep(0.2)
    except KeyboardInterrupt:
        Path(args.route).write_text(json.dumps(route))
        print(f"saved {len(route)} points to {args.route}")


def cmd_agent(cfg: dict, args) -> None:
    from concurrent.futures import ThreadPoolExecutor

    from .agent import Director, DirectorError
    from .executor import Executor
    from .inputs import DirectInputs, DryRunInputs

    inputs = DryRunInputs() if args.dry_run else DirectInputs()
    notes = Path(args.notes).read_text() if args.notes else ""
    director = Director(cfg, args.goal, notes)
    executor = Executor(Brain(cfg), cfg)
    cap, strip = make_capture(cfg), None
    tick = cfg["loop"]["tick_seconds"]
    min_gap = cfg["loop"]["min_seconds_between_taps"]
    send_screenshot = cfg["agent"]["send_screenshot"]
    pool = ThreadPoolExecutor(max_workers=1)
    pending, history, last_tap, last_reason, retry_at = None, [], 0.0, None, 0.0
    running = None  # description of the directive in progress
    print(f"Objective: {args.goal}\nRunning. Press Ctrl+C in this window to stop.")
    try:
        while True:
            state, strip = decode(cap.grab(), strip)
            if state is None:
                inputs.release_all()
                time.sleep(0.5)
                continue
            now = time.monotonic()

            if executor.outcome is not None:
                history.append(f"{running} -> {executor.outcome}")
                print(f"  outcome: {executor.outcome}")
                executor.outcome = None

            if executor.idle and pending is None and now >= retry_at:
                png = None
                if send_screenshot:
                    from .capture import screenshot_png
                    png = screenshot_png()
                pending = pool.submit(director.next_directive, state, list(history), png)

            if pending is not None and pending.done():
                try:
                    d = pending.result()
                except DirectorError as e:
                    print(f"director: {e}; retrying in 10s")
                    retry_at = now + 10
                else:
                    running = d.describe() + (f" [{d.note}]" if d.note else "")
                    print(f"directive: {running}")
                    if d.action == "done":
                        break
                    executor.start(d)
                pending = None

            decision = executor.step(state)
            if decision.reason != last_reason:
                print(f"  {decision.reason}")
                last_reason = decision.reason
            inputs.set_held(set(decision.held))
            if decision.tap and now - last_tap >= min_gap:
                inputs.tap(decision.tap)
                executor.on_tap(decision.tap)
                last_tap = now
            time.sleep(tick)
    except KeyboardInterrupt:
        pass
    finally:
        inputs.release_all()
        pool.shutdown(wait=False, cancel_futures=True)


def cmd_run(cfg: dict, args) -> None:
    from .inputs import DirectInputs, DryRunInputs

    inputs = DryRunInputs() if args.dry_run else DirectInputs()
    nav = None
    if args.route:
        n = cfg["nav"]
        nav = Navigator(
            route=[tuple(p) for p in json.loads(Path(args.route).read_text())],
            keys=cfg["keys"], aspect=n["aspect"], arrive_distance=n["arrive_distance"], loop=n["loop"],
        )
    brain = Brain(cfg, nav)
    cap, strip = make_capture(cfg), None
    tick = cfg["loop"]["tick_seconds"]
    min_gap = cfg["loop"]["min_seconds_between_taps"]
    last_tap, last_reason = 0.0, None
    print("Running. Press Ctrl+C in this window to stop.")
    try:
        while True:
            state, strip = decode(cap.grab(), strip)
            if state is None:
                # Game hidden, loading screen or addon missing: let go of everything.
                inputs.release_all()
                time.sleep(0.5)
                continue
            d = brain.decide(state)
            if d.reason != last_reason:
                print(d.reason)
                last_reason = d.reason
            inputs.set_held(set(d.held))
            now = time.monotonic()
            if d.tap and now - last_tap >= min_gap:
                inputs.tap(d.tap)
                last_tap = now
            time.sleep(tick)
    except KeyboardInterrupt:
        pass
    finally:
        inputs.release_all()


def main() -> None:
    p = argparse.ArgumentParser(prog="magebot")
    p.add_argument("--config", default="config.toml")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("watch", help="print the decoded game state")
    r = sub.add_parser("record", help="record a waypoint route while you walk it")
    r.add_argument("route")
    r.add_argument("--spacing", type=float, default=0.005)
    run = sub.add_parser("run", help="run the bot")
    run.add_argument("--route", help="waypoint file from `record`")
    run.add_argument("--dry-run", action="store_true", help="print keys instead of pressing them")
    ag = sub.add_parser("agent", help="let Claude direct the character toward a goal")
    ag.add_argument("--goal", required=True, help="what the character should accomplish")
    ag.add_argument("--notes", help="text file with quest steps, coordinates or other knowledge")
    ag.add_argument("--dry-run", action="store_true", help="print keys instead of pressing them")
    args = p.parse_args()
    cfg = load_config(args.config)
    {"watch": cmd_watch, "record": cmd_record, "run": cmd_run, "agent": cmd_agent}[args.cmd](cfg, args)


if __name__ == "__main__":
    main()
