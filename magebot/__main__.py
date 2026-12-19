"""Command line: watch the state, record routes or human play, run the scripted bot or the agent."""
from __future__ import annotations

import argparse
import json
import time
import tomllib
from pathlib import Path

from .brain import Brain
from .nav import Navigator, distance
from .protocol import decode
from .session import SessionLog


def load_config(path: str) -> dict:
    with open(path, "rb") as f:
        return tomllib.load(f)


def make_capture(cfg: dict):
    from .capture import Capture

    c = cfg["capture"]
    return Capture(c["left"], c["top"], c["width"], c["height"])


def make_log(cfg: dict, args, kind: str) -> SessionLog:
    if getattr(args, "no_log", False):
        return SessionLog(None)
    path = getattr(args, "log", None) or Path(cfg["log"]["dir"]) / f"{kind}-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
    print(f"Logging to {path}")
    return SessionLog(path, cfg["log"]["state_hz"])


def make_session(cfg: dict, args, kind: str):
    from .inputs import DirectInputs, DryRunInputs
    from .runtime import Session

    inputs = DryRunInputs() if args.dry_run else DirectInputs()
    return Session(cfg, make_capture(cfg), inputs, make_log(cfg, args, kind))


def finish(session) -> None:
    summary = session.close()
    print("Session summary:")
    for key, value in summary.items():
        print(f"  {key}: {value}")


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


def cmd_record_play(cfg: dict, args) -> None:
    from .humanlog import InputTap, record_keys
    from .runtime import record_play_loop

    tap = InputTap(record_keys(cfg))
    log = make_log(cfg, args, "human")
    tap.start()
    print("Recording your play. Press Ctrl+C in this window to stop.")
    try:
        record_play_loop(make_capture(cfg), tap, log, cfg["loop"]["tick_seconds"])
    except KeyboardInterrupt:
        pass
    finally:
        tap.stop()
        log.close()


def cmd_run(cfg: dict, args) -> None:
    from .runtime import run_loop

    nav = None
    if args.route:
        n = cfg["nav"]
        nav = Navigator(
            route=[tuple(p) for p in json.loads(Path(args.route).read_text())],
            keys=cfg["keys"], aspect=n["aspect"], arrive_distance=n["arrive_distance"], loop=n["loop"],
        )
    session = make_session(cfg, args, "run")
    print("Running. Press Ctrl+C in this window to stop.")
    try:
        run_loop(session, Brain(cfg, nav))
    except KeyboardInterrupt:
        pass
    finally:
        finish(session)


def cmd_agent(cfg: dict, args) -> None:
    from .agent import Director, Memory
    from .executor import Executor
    from .runtime import agent_loop

    memory = Memory(cfg["agent"]["memory_file"], frozen=args.frozen)
    notes = Path(args.notes).read_text() if args.notes else ""
    director = Director(cfg, args.goal, notes, memory)
    grab_png = None
    if cfg["agent"]["send_screenshot"]:
        from .capture import screenshot_png as grab_png
    session = make_session(cfg, args, "agent")
    session.log.write("start", goal=args.goal, frozen=args.frozen, model=cfg["agent"]["model"],
                      lessons=len(memory.lessons))
    mode = "frozen (not saving new lessons)" if args.frozen else "learning"
    print(f"Objective: {args.goal}\nMemory: {len(memory.lessons)} lessons, {mode}")
    print("Running. Press Ctrl+C in this window to stop.")
    try:
        agent_loop(session, director, Executor(Brain(cfg), cfg), memory, grab_png)
    except KeyboardInterrupt:
        pass
    finally:
        finish(session)


def main() -> None:
    p = argparse.ArgumentParser(prog="magebot")
    p.add_argument("--config", default="config.toml")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add_log_options(parser):
        parser.add_argument("--log", help="session log file (default: a new file in the log directory)")
        parser.add_argument("--no-log", action="store_true", help="do not write a session log")

    sub.add_parser("watch", help="print the decoded game state")
    r = sub.add_parser("record", help="record a waypoint route while you walk it")
    r.add_argument("route")
    r.add_argument("--spacing", type=float, default=0.005)
    rp = sub.add_parser("record-play", help="log your own play (state plus your key and mouse input)")
    add_log_options(rp)
    run = sub.add_parser("run", help="run the scripted bot")
    run.add_argument("--route", help="waypoint file from `record`")
    run.add_argument("--dry-run", action="store_true", help="print keys instead of pressing them")
    add_log_options(run)
    ag = sub.add_parser("agent", help="let Claude direct the character toward a goal")
    ag.add_argument("--goal", required=True, help="what the character should accomplish")
    ag.add_argument("--notes", help="text file with quest steps, coordinates or other knowledge")
    ag.add_argument("--frozen", action="store_true", help="use saved lessons but do not save new ones (for the live server)")
    ag.add_argument("--dry-run", action="store_true", help="print keys instead of pressing them")
    add_log_options(ag)
    args = p.parse_args()
    cfg = load_config(args.config)
    {"watch": cmd_watch, "record": cmd_record, "record-play": cmd_record_play,
     "run": cmd_run, "agent": cmd_agent}[args.cmd](cfg, args)


if __name__ == "__main__":
    main()
