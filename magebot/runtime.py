"""The control loops, with capture, input, logging and metrics injected."""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor

from .brain import Brain, Decision
from .protocol import State, decode
from .session import Metrics, SessionLog


class Session:
    """Plumbing shared by every loop: read the screen, press keys, keep records."""

    def __init__(self, cfg: dict, capture, inputs, log: SessionLog | None = None,
                 sleep=time.sleep, clock=time.monotonic):
        self.capture, self.inputs = capture, inputs
        self.log = log or SessionLog(None)
        self.metrics = Metrics(clock)
        self.sleep, self.clock = sleep, clock
        self.tick = cfg["loop"]["tick_seconds"]
        self.min_gap = cfg["loop"]["min_seconds_between_taps"]
        self.strip = None
        self.last_tap = -1e9
        self.last_reason = None

    def read(self) -> State | None:
        state, self.strip = decode(self.capture.grab(), self.strip)
        if state is None:
            # Game hidden, loading screen or addon missing: let go of everything.
            self.inputs.release_all()
            self.sleep(0.5)
            return None
        self.metrics.observe(state)
        self.log.state(state)
        return state

    def act(self, decision: Decision) -> str | None:
        """Apply a decision and sleep one tick. Returns the key tapped, if any."""
        if decision.reason != self.last_reason:
            print(f"  {decision.reason}")
            self.last_reason = decision.reason
        held = set(decision.held)
        if held != self.inputs.held:
            self.log.write("held", keys=sorted(held))
        self.inputs.set_held(held)
        tapped, now = None, self.clock()
        if decision.tap and now - self.last_tap >= self.min_gap:
            self.inputs.tap(decision.tap)
            self.log.write("tap", key=decision.tap, reason=decision.reason)
            self.last_tap, tapped = now, decision.tap
        self.sleep(self.tick)
        return tapped

    def close(self) -> dict:
        self.inputs.release_all()
        summary = self.metrics.summary()
        self.log.write("summary", **summary)
        self.log.close()
        return summary


def run_loop(session: Session, brain: Brain, max_ticks: int | None = None) -> None:
    """Scripted mode: the Brain alone decides."""
    ticks = 0
    while max_ticks is None or ticks < max_ticks:
        ticks += 1
        state = session.read()
        if state is not None:
            session.act(brain.decide(state))


def agent_loop(session: Session, director, executor, memory, grab_png=None,
               retry_seconds: float = 10, max_ticks: int | None = None) -> bool:
    """Agent mode: the director picks directives, the executor carries them out.

    Returns True when the director declared the objective done.
    """
    def timed_call(state, history, png):
        start = time.monotonic()
        return director.next_directive(state, history, png), time.monotonic() - start

    pool = ThreadPoolExecutor(max_workers=1)
    pending, history, running, retry_at, ticks = None, [], None, -1e9, 0
    try:
        while max_ticks is None or ticks < max_ticks:
            ticks += 1
            state = session.read()
            if state is None:
                continue
            now = session.clock()

            if executor.outcome is not None:
                history.append(f"{running} -> {executor.outcome}")
                print(f"  outcome: {executor.outcome}")
                session.log.write("outcome", directive=running, outcome=executor.outcome)
                session.metrics.directive_finished(executor.outcome)
                executor.outcome = None

            if executor.idle and pending is None and now >= retry_at:
                png = grab_png() if grab_png else None
                pending = pool.submit(timed_call, state, list(history), png)

            if pending is not None and pending.done():
                try:
                    d, seconds = pending.result()
                except Exception as e:  # DirectorError, or anything unexpected from the call
                    print(f"director: {e}; retrying in {retry_seconds:.0f}s")
                    session.log.write("director_error", error=str(e))
                    retry_at = now + retry_seconds
                else:
                    session.metrics.director_call(seconds)
                    running = d.describe() + (f" [{d.note}]" if d.note else "")
                    print(f"directive: {running} ({seconds:.1f}s)")
                    saved = memory.add(d.remember) if d.remember else False
                    if saved:
                        print(f"  remembered: {d.remember}")
                    session.log.write("directive", action=d.action, x=d.x, y=d.y, key=d.key,
                                      seconds=d.seconds, note=d.note, remember=d.remember,
                                      remembered=saved, call_seconds=round(seconds, 2))
                    if d.action == "done":
                        return True
                    executor.start(d)
                pending = None

            tapped = session.act(executor.step(state))
            if tapped:
                executor.on_tap(tapped)
        return False
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def record_play_loop(capture, tap, log: SessionLog, tick: float, sleep=time.sleep,
                     max_ticks: int | None = None) -> int:
    """Log a human's play: state and their input each tick. Returns ticks recorded."""
    strip, ticks, recorded = None, 0, 0
    while max_ticks is None or ticks < max_ticks:
        ticks += 1
        state, strip = decode(capture.grab(), strip)
        inputs = tap.drain()
        if state is None:
            sleep(0.5)  # game not visible: input from this period is discarded
            continue
        log.state(state)
        if inputs["keys"] or inputs["buttons"] or inputs["mouse_dx"] or inputs["mouse_dy"] or inputs["scroll"]:
            log.write("human", **inputs)
        recorded += 1
        sleep(tick)
    return recorded
