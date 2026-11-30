from air.feed import FeedEntry, read_feed
from hold.state import frame_hold_id
from source.frames import get_source_frame


ReplayEntry = FeedEntry


def assemble_replay(db, program_id) -> tuple[ReplayEntry, ...]:
    entries = read_feed(db, program_id, first=1)
    for sequence, entry in enumerate(entries, start=1):
        if entry.program_id != program_id or entry.listen_sequence != sequence:
            raise RuntimeError('air ledger is not contiguous for the program')
        # 补播可使实际源序前跳或回跳；逐条核对原帧与实播依据即可。
        frame = get_source_frame(db, program_id, entry.source_sequence)
        if (frame.sample, frame.received_tick) != (entry.sample, entry.received_tick):
            raise RuntimeError('air ledger does not match the recorded source')
        if entry.hold_id != frame_hold_id(db, program_id, entry.source_sequence):
            raise RuntimeError('air ledger hold provenance does not match the hold order')
    return entries
