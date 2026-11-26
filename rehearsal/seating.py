from sqlite3 import Connection

from score.parts import validate_label
from score.revisions import ScoreRevision


def validate_seating(seating: object, revision: ScoreRevision) -> dict[str, str]:
    if not isinstance(seating, dict) or not seating:
        raise ValueError('seating must name at least one seat')
    part_ids = {part['id'] for part in revision.parts}
    result = {}
    for seat, part in seating.items():
        validate_label(seat, 'seat')
        validate_label(part, 'part id')
        if part not in part_ids:
            raise ValueError(f'unknown part for seat {seat}: {part}')
        result[seat] = part
    return result


def store_seating(connection: Connection, session_id: str, seating: dict[str, str]) -> None:
    connection.execute('DELETE FROM seats WHERE session_id = ?', (session_id,))
    connection.executemany(
        'INSERT INTO seats (session_id, seat, part) VALUES (?, ?, ?)',
        ((session_id, seat, part) for seat, part in seating.items()),
    )


def list_seats(connection: Connection, session_id: str) -> dict[str, str]:
    rows = connection.execute(
        'SELECT seat, part FROM seats WHERE session_id = ? ORDER BY seat', (session_id,),
    )
    return {row['seat']: row['part'] for row in rows}


def get_seat(connection: Connection, session_id: str, seat: object) -> str:
    name = validate_label(seat, 'seat')
    row = connection.execute(
        'SELECT part FROM seats WHERE session_id = ? AND seat = ?', (session_id, name),
    ).fetchone()
    if row is None:
        raise KeyError(f'seat not found: {name}')
    return row['part']
