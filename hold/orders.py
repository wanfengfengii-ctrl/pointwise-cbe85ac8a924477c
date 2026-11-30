from dataclasses import dataclass

from buffer.clock import read_program_tick
from source.ranges import SourceRange
from source.storage import ServiceError


# 全台统一口径：已预约但尚未实办的拍，也可在释回后承接补播。
HOLD_POLICY = 'on_commit'


SCHEMA = '''
CREATE TABLE IF NOT EXISTS hold_orders (
    program_id TEXT NOT NULL REFERENCES programs(program_id),
    hold_id TEXT NOT NULL,
    start INTEGER NOT NULL CHECK (start > 0),
    stop INTEGER NOT NULL CHECK (stop > start),
    status TEXT NOT NULL CHECK (status IN ('held', 'released')),
    released_tick INTEGER,
    PRIMARY KEY (program_id, hold_id),
    UNIQUE (program_id)
);
'''


@dataclass(frozen=True)
class HoldOrder:
    program_id: str
    hold_id: str
    start: int
    stop: int
    status: str
    released_tick: int | None

    @property
    def interval(self):
        return SourceRange(self.start, self.stop)

    def payload(self):
        return {
            'program_id': self.program_id,
            'hold_id': self.hold_id,
            'start': self.start,
            'stop': self.stop,
            'status': self.status,
        }

    def release_payload(self):
        return {'program_id': self.program_id, 'hold_id': self.hold_id, 'status': 'released'}


def _from_row(row):
    return HoldOrder(row['program_id'], row['hold_id'], row['start'], row['stop'],
                     row['status'], row['released_tick'])


def find_hold(db, program_id, hold_id):
    row = db.execute(
        'SELECT * FROM hold_orders WHERE program_id = ? AND hold_id = ?',
        (program_id, hold_id),
    ).fetchone()
    return _from_row(row) if row is not None else None


def get_hold(db, program_id, hold_id):
    hold = find_hold(db, program_id, hold_id)
    if hold is None:
        raise ServiceError(404, 'unknown_hold', 'hold order does not exist')
    return hold


def find_program_hold(db, program_id):
    row = db.execute(
        'SELECT * FROM hold_orders WHERE program_id = ? ORDER BY hold_id',
        (program_id,),
    ).fetchone()
    return _from_row(row) if row is not None else None


def list_program_holds(db, program_id):
    rows = db.execute(
        'SELECT * FROM hold_orders WHERE program_id = ? ORDER BY hold_id',
        (program_id,),
    )
    return tuple(_from_row(row) for row in rows)


def open_hold(db, program, hold_id, interval):
    existing = find_program_hold(db, program.program_id)
    if existing is not None:
        if existing.hold_id == hold_id:
            existing_range = existing.interval
            if existing_range != interval:
                raise ServiceError(409, 'hold_conflict', 'hold already has a different range')
            # 同号同参复领原办理结果（已释回时仍返回开单原执）。
            return existing
        raise ServiceError(409, 'hold_conflict', 'program already has another hold order')
    if program.state != 'recording':
        raise ServiceError(409, 'hold_closed', 'program no longer accepts new hold orders')
    db.execute(
        "INSERT INTO hold_orders (program_id, hold_id, start, stop, status, released_tick) "
        "VALUES (?, ?, ?, ?, 'held', NULL)",
        (program.program_id, hold_id, interval.start, interval.stop),
    )
    return get_hold(db, program.program_id, hold_id)


def release_hold(db, program, hold_id):
    hold = find_hold(db, program.program_id, hold_id)
    if hold is None:
        raise ServiceError(404, 'unknown_hold', 'hold order does not exist')
    if hold.status == 'released':
        # 同号同参复领原释回结果。
        return hold
    if program.state == 'sealed':
        raise ServiceError(409, 'hold_closed', 'a sealed program cannot release a hold')
    tick = read_program_tick(db, program.program_id)
    db.execute(
        "UPDATE hold_orders SET status = 'released', released_tick = ? "
        'WHERE program_id = ? AND hold_id = ?',
        (tick, program.program_id, hold_id),
    )
    return get_hold(db, program.program_id, hold_id)
