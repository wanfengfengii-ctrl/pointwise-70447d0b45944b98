from sqlite3 import Connection

from rehearsal.guards import send_blocked
from rehearsal.seating import get_seat
from rehearsal.session import StageConflict, read_session
from source.frames import SourceFrame, record_first_conclusion
from source.silence import parse_source_conclusion


def send_frame(connection: Connection, session_id, source, frame, conclusion) -> dict:
    session = read_session(connection, session_id)
    if session is None:
        raise KeyError('session not found')
    if session.phase != 'active':
        raise StageConflict('sending requires an active rehearsal')
    get_seat(connection, session.session_id, source)
    if not session.beats.contains(frame):
        raise ValueError('frame is outside the fixed score interval or is not an integer')
    formal = parse_source_conclusion(conclusion)
    if send_blocked(connection, session.session_id, source, frame):
        raise StageConflict('this source frame is reserved for the guaranteed first capture')
    original = record_first_conclusion(connection, SourceFrame(session.session_id, source, frame, formal))
    return original.as_result()
