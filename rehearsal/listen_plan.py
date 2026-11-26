from sqlite3 import Connection

from monitor.soundcheck import check_first_frame
from rehearsal.seating import list_seats, store_seating, validate_seating
from rehearsal.session import Session, StageConflict, read_session, save_prepared_plan
from score.parts import validate_label
from score.revisions import get_revision


def _validate_sources(sources: object, seating: dict[str, str]) -> dict[str, list[str]]:
    if not isinstance(sources, dict) or sources.keys() != seating.keys():
        raise ValueError('sources must give exactly one list per seat')
    result = {}
    for seat, members in sources.items():
        if not isinstance(members, list):
            raise ValueError(f'sources for {seat} must be an array')
        distinct = {}
        for member in members:
            source = validate_label(member, 'source')
            if source == seat:
                raise ValueError(f'seat {seat} cannot listen to itself')
            if source not in seating:
                raise ValueError(f'unknown source for {seat}: {source}')
            distinct[source] = None
        result[seat] = list(distinct)
    return result


def submit_listen_plan(connection: Connection, session_id, score_id, seating, sources) -> dict:
    session = read_session(connection, session_id)
    if session is not None and session.phase != 'preparing':
        raise StageConflict('the opened plan is fixed')
    revision = get_revision(connection, score_id)
    seats = validate_seating(seating, revision)
    members = _validate_sources(sources, seats)
    soundcheck = check_first_frame(revision.beats.first, members)

    save_prepared_plan(connection, session_id, revision.score_id, soundcheck)
    store_seating(connection, session_id, seats)
    connection.executemany(
        'INSERT INTO listen_sources (session_id, seat, position, source) VALUES (?, ?, ?, ?)',
        (
            (session_id, seat, position, source)
            for seat, member_list in members.items()
            for position, source in enumerate(member_list)
        ),
    )
    return get_checked_plan(connection, read_session(connection, session_id))


def _read_sources(connection: Connection, session_id: str, seat: str) -> tuple[str, ...]:
    rows = connection.execute(
        'SELECT source FROM listen_sources WHERE session_id = ? AND seat = ? ORDER BY position',
        (session_id, seat),
    )
    return tuple(row['source'] for row in rows)


def get_checked_plan(connection: Connection, session: Session) -> dict:
    beats = session.beats or get_revision(connection, session.score_id).beats
    seating = list_seats(connection, session.session_id)
    return {
        'status': session.phase,
        'session_id': session.session_id,
        'score_id': session.score_id,
        **beats.as_json(),
        'seating': seating,
        'sources': {seat: list(_read_sources(connection, session.session_id, seat)) for seat in seating},
        'soundcheck': session.soundcheck,
    }


def get_frozen_sources(connection: Connection, session: Session, seat: str) -> tuple[str, ...]:
    if session.beats is None:
        raise StageConflict('the plan has not been opened')
    return _read_sources(connection, session.session_id, seat)
