from sqlite3 import Connection

from monitor.mix import mix_samples
from monitor.readiness import assess_readiness
from monitor.receipts import append_receipt, find_receipt, last_delivered_frame
from rehearsal.guards import guard_listen
from rehearsal.listen_plan import get_frozen_sources
from rehearsal.seating import get_seat
from rehearsal.session import StageConflict, read_session


def listen_frame(connection: Connection, session_id, seat, frame) -> dict:
    session = read_session(connection, session_id)
    if session is None:
        raise KeyError('session not found')
    get_seat(connection, session.session_id, seat)
    if type(frame) is not int:
        raise ValueError('frame must be an integer')
    prior = find_receipt(connection, session.session_id, seat, frame)
    if prior is not None:
        return prior.as_result()
    if session.phase != 'active':
        raise StageConflict('new deliveries require an active rehearsal')
    if not session.beats.contains(frame):
        raise ValueError('frame is outside the fixed score interval')

    previous = last_delivered_frame(connection, session.session_id, seat)
    frontier = session.beats.first if previous is None else previous + 1
    if frame < frontier:
        raise RuntimeError('a receipt is missing inside the delivered prefix')
    if frame > frontier:
        return {'status': 'waiting', 'frame': frontier, 'reason': 'earlier_frame'}

    members = get_frozen_sources(connection, session, seat)
    guaranteed = guard_listen(connection, session, seat, frame, members)
    if guaranteed is not None:
        return guaranteed

    readiness = assess_readiness(connection, session.session_id, frame, members)
    missing = readiness.missing
    if missing:
        return {'status': 'waiting', 'frame': frame, 'reason': 'missing_sources', 'missing': list(missing)}

    origins = [item.as_origin() for item in readiness.evidence]
    value = mix_samples(origin['value'] for origin in origins if origin['kind'] == 'sample')
    receipt = append_receipt(connection, session.session_id, seat, frame, value, origins)
    return receipt.as_result()
