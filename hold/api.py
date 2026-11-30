from hold.orders import find_hold, open_hold, release_hold
from hold.state import assert_hold_available, verify_hold_frames
from source.program import get_program
from source.ranges import parse_source_range
from source.storage import ServiceError, identifier


def submit_hold(workspace, program_id, hold_id, start, stop):
    identifier(hold_id, 'hold_id')
    interval = parse_source_range(start, stop)
    with workspace.transaction(write=True) as db:
        program = get_program(db, program_id)
        existing = find_hold(db, program_id, hold_id)
        if existing is not None:
            if existing.interval != interval:
                raise ServiceError(409, 'hold_conflict', 'hold already has a different range')
            # 同号同参复领开单原执（当前状态可能已释回，但原执始终为 held）。
            return {**existing.payload(), 'status': 'held'}
        verify_hold_frames(db, program_id, interval)
        assert_hold_available(db, program_id, interval)
        hold = open_hold(db, program, hold_id, interval)
        return hold.payload()


def submit_release(workspace, program_id, hold_id):
    identifier(hold_id, 'hold_id')
    with workspace.transaction(write=True) as db:
        program = get_program(db, program_id)
        hold = release_hold(db, program, hold_id)
        return hold.release_payload()
