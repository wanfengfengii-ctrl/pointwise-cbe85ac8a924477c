from air.cuts import read_omitted_sources
from air.ledger import read_air_events
from hold.orders import HOLD_POLICY, HoldOrder, list_program_holds
from source.ranges import SourceRange
from source.storage import ServiceError


def find_covering_hold(db, program_id, source_sequence):
    for hold in list_program_holds(db, program_id):
        if hold.interval.contains(source_sequence):
            return hold
    return None


def verify_hold_frames(db, program_id, interval: SourceRange):
    """Every frame in a new hold range must be fully ingested."""
    missing = [
        sequence
        for sequence in range(interval.start, interval.stop)
        if db.execute(
            'SELECT 1 FROM source_frames WHERE program_id = ? AND source_sequence = ?',
            (program_id, sequence),
        ).fetchone() is None
    ]
    if missing:
        raise ServiceError(404, 'missing_frame', 'hold range contains a missing frame')


def assert_hold_available(db, program_id, interval: SourceRange):
    """Frames must never have aired and must not be formally omitted."""
    aired = {event.source_sequence for event in read_air_events(db, program_id)}
    omitted = read_omitted_sources(db, program_id)
    blocked = sorted(
        sequence
        for sequence in range(interval.start, interval.stop)
        if sequence in aired or sequence in omitted
    )
    if blocked:
        raise ServiceError(409, 'hold_conflict',
                           'hold range overlaps played or formally omitted frames')


def can_replay_hold(hold: HoldOrder, delivery) -> bool:
    if hold is None or hold.status != 'released':
        return False
    if HOLD_POLICY == 'on_commit':
        return True
    if HOLD_POLICY == 'after_release_reservation':
        return delivery.planned_tick > hold.released_tick
    raise RuntimeError(f'unknown hold policy {HOLD_POLICY!r}')


def delivery_may_replay(db, program_id, delivery, source_sequence):
    hold = find_covering_hold(db, program_id, source_sequence)
    if hold is None:
        return True
    return can_replay_hold(hold, delivery)


def frame_hold_id(db, program_id, source_sequence):
    hold = find_covering_hold(db, program_id, source_sequence)
    return hold.hold_id if hold is not None else None


def hold_progress(db, program_id, hold_id):
    from hold.orders import find_hold

    hold = find_hold(db, program_id, hold_id)
    if hold is None:
        raise ServiceError(404, 'unknown_hold', 'hold order does not exist')
    events = {event.source_sequence: event for event in read_air_events(db, program_id)}
    omitted = read_omitted_sources(db, program_id)
    replayed = []
    pending = []
    omitted_in_range = []
    for sequence in range(hold.start, hold.stop):
        event = events.get(sequence)
        if event is not None:
            replayed.append({'source_sequence': sequence,
                             'listen_sequence': event.listen_sequence})
        elif sequence in omitted:
            omitted_in_range.append(sequence)
        else:
            pending.append(sequence)
    replayed.sort(key=lambda item: item['listen_sequence'])
    return hold, replayed, sorted(omitted_in_range), sorted(pending)


def describe_hold(db, program_id, hold_id):
    hold, replayed, omitted, pending = hold_progress(db, program_id, hold_id)
    return {
        'program_id': program_id,
        'hold_id': hold_id,
        'start': hold.start,
        'stop': hold.stop,
        'status': hold.status,
        'policy': HOLD_POLICY,
        'replayed': replayed,
        'omitted': omitted,
        'pending': pending,
    }


def hold_pending_frames(db, program_id):
    """Source sequences still waiting inside the program's hold order."""
    holds = list_program_holds(db, program_id)
    if not holds:
        return []
    _, _, _, pending = hold_progress(db, program_id, holds[0].hold_id)
    return pending
