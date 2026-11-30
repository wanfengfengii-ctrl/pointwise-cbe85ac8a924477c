from air.cuts import read_omitted_sources
from air.ledger import read_air_events
from buffer.readiness import Readiness, assess_readiness
from hold.orders import list_program_holds


def read_air_exclusions(db, program_id):
    aired = {event.source_sequence for event in read_air_events(db, program_id)}
    return aired, read_omitted_sources(db, program_id)


def read_hold_sources(db, program_id):
    """Return (all held-range sources, sources still detained by an open hold)."""
    held = set()
    detained = set()
    for hold in list_program_holds(db, program_id):
        sources = range(hold.start, hold.stop)
        held.update(sources)
        if hold.status == 'held':
            detained.update(sources)
    return held, detained


def select_air_candidate(db, program, delivery, *, for_reservation=False):
    if program.state == 'sealed':
        return Readiness(None, None)
    aired, omitted = read_air_exclusions(db, program.program_id)
    held, detained = read_hold_sources(db, program.program_id)
    if for_reservation:
        # 预约只判断普通帧，是否承接补播留到首次实办按口径决定。
        return assess_readiness(db, program, delivery.planned_tick, aired, omitted,
                                held=held, detained=detained)
    return assess_readiness(db, program, delivery.planned_tick, aired, omitted,
                            held=held, detained=detained, delivery=delivery)
