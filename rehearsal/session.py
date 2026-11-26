import json
from dataclasses import dataclass
from sqlite3 import Connection

from score.beats import BeatRange
from score.parts import validate_label


class StageConflict(Exception):
    pass


@dataclass(frozen=True)
class Session:
    session_id: str
    phase: str
    score_id: int
    beats: BeatRange | None
    soundcheck: dict


def read_session(connection: Connection, session_id: object) -> Session | None:
    session_id = validate_label(session_id, 'session_id')
    row = connection.execute('SELECT * FROM sessions WHERE session_id = ?', (session_id,)).fetchone()
    if row is None:
        return None
    beats = None
    if row['phase'] != 'preparing':
        beats = BeatRange(int(row['first_frame']), int(row['last_frame']))
    return Session(session_id, row['phase'], row['score_id'], beats, json.loads(row['soundcheck']))


def save_prepared_plan(connection: Connection, session_id: str, score_id: int, soundcheck: dict) -> None:
    updated = connection.execute(
        '''INSERT INTO sessions (session_id, phase, score_id, soundcheck)
           VALUES (?, 'preparing', ?, ?)
           ON CONFLICT(session_id) DO UPDATE SET
               score_id = excluded.score_id, soundcheck = excluded.soundcheck
           WHERE sessions.phase = 'preparing' ''',
        (session_id, score_id, json.dumps(soundcheck)),
    )
    if updated.rowcount != 1:
        raise StageConflict('the opened plan is fixed')


def activate_session(connection: Connection, session: Session, beats: BeatRange) -> None:
    updated = connection.execute(
        '''UPDATE sessions SET phase = 'active', first_frame = ?, last_frame = ?
           WHERE session_id = ? AND phase = 'preparing' AND score_id = ?''',
        (str(beats.first), str(beats.last), session.session_id, session.score_id),
    )
    if updated.rowcount != 1:
        raise StageConflict('the checked plan could not be opened')


def close_session(connection: Connection, session: Session) -> None:
    updated = connection.execute(
        "UPDATE sessions SET phase = 'closed' WHERE session_id = ? AND phase = 'active'",
        (session.session_id,),
    )
    if updated.rowcount != 1:
        raise StageConflict('the rehearsal is not active')
