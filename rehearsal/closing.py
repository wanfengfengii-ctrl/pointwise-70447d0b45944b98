from sqlite3 import Connection

from rehearsal.seating import list_seats
from rehearsal.session import StageConflict, close_session, read_session
from review.closeout import freeze_closeout


def finish_session(connection: Connection, session_id) -> dict:
    session = read_session(connection, session_id)
    if session is None or session.phase != 'active':
        raise StageConflict('finishing requires an active rehearsal')
    seats = list_seats(connection, session.session_id)
    closeout_id = freeze_closeout(connection, session.session_id, session.beats, seats)
    close_session(connection, session)
    return {'status': 'closed', 'session_id': session.session_id, 'closeout_id': closeout_id}
