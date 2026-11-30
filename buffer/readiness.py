from dataclasses import dataclass

from buffer.window import read_delay_window
from hold.state import delivery_may_replay, frame_hold_id
from source.frames import SourceFrame


@dataclass(frozen=True)
class Readiness:
    candidate: SourceFrame | None
    next_due_tick: int | None
    hold_id: str | None = None


def assess_readiness(db, program, tick, aired, omitted, held=(), detained=(), delivery=None):
    """Pick the frame for a tick.

    ``held`` covers every frame inside a hold interval (released or not);
    ``detained`` is the subset still locked by an unreleased hold. A detained
    frame never airs. After release, a delivery eligible for catch-up first
    takes the smallest due held source; an ineligible delivery (or a plain
    reservation) skips held frames and uses the ordinary source-order rule.
    """
    window = read_delay_window(db, program, tick)
    held_ranges = set(held)
    locked = set(detained)
    replayable = []
    ordinary = []
    for frame in window.due:
        sequence = frame.source_sequence
        if sequence in aired or sequence in omitted or sequence in locked:
            continue
        if sequence in held_ranges:
            if delivery is not None and delivery_may_replay(db, program.program_id, delivery, sequence):
                replayable.append(frame)
            continue
        ordinary.append(frame)
    replayable.sort(key=lambda frame: frame.source_sequence)
    ordinary.sort(key=lambda frame: frame.source_sequence)
    if replayable:
        chosen = replayable[0]
        return Readiness(chosen, None, frame_hold_id(db, program.program_id, chosen.source_sequence))
    if ordinary:
        chosen = ordinary[0]
        return Readiness(chosen, None, frame_hold_id(db, program.program_id, chosen.source_sequence))
    excluded = aired | omitted
    next_due = min(
        (due_tick for due_tick, frame in window.upcoming if frame.source_sequence not in excluded),
        default=None,
    )
    return Readiness(None, next_due)
