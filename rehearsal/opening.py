from sqlite3 import Connection

from rehearsal.listen_plan import get_checked_plan
from rehearsal.session import StageConflict, activate_session, read_session
from score.beats import BeatRange


def open_session(connection: Connection, session_id) -> dict:
    session = read_session(connection, session_id)
    if session is None or session.phase != 'preparing':
        raise StageConflict('opening requires a checked plan in preparation')
    plan = get_checked_plan(connection, session)
    beats = BeatRange(plan['first_frame'], plan['last_frame'])
    activate_session(connection, session, beats)
    return {**plan, 'status': 'active'}
