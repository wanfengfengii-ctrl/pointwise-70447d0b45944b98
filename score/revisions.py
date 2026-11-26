import json
from dataclasses import dataclass
from sqlite3 import Connection

from score.beats import BeatRange


@dataclass(frozen=True)
class ScoreRevision:
    score_id: int
    beats: BeatRange
    parts: tuple[dict[str, str], ...]

    def as_json(self) -> dict:
        return {'score_id': self.score_id, **self.beats.as_json(), 'parts': list(self.parts)}


def store_revision(connection: Connection, beats: BeatRange, parts: tuple) -> ScoreRevision:
    cursor = connection.execute(
        'INSERT INTO scores (first_frame, last_frame, parts) VALUES (?, ?, ?)',
        (str(beats.first), str(beats.last), json.dumps(parts)),
    )
    return ScoreRevision(cursor.lastrowid, beats, parts)


def get_revision(connection: Connection, score_id: object) -> ScoreRevision:
    if type(score_id) is not int or score_id < 1:
        raise ValueError('score_id must be a positive integer')
    row = connection.execute('SELECT * FROM scores WHERE score_id = ?', (str(score_id),)).fetchone()
    if row is None:
        raise KeyError('score revision not found')
    beats = BeatRange(int(row['first_frame']), int(row['last_frame']))
    return ScoreRevision(row['score_id'], beats, tuple(json.loads(row['parts'])))
