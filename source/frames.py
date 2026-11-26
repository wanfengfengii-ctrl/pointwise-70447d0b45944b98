from dataclasses import dataclass
from sqlite3 import Connection

from source.silence import SourceConclusion, decode_conclusion, encode_conclusion, same_conclusion


class ConclusionConflict(Exception):
    pass


@dataclass(frozen=True)
class SourceFrame:
    session_id: str
    source: str
    frame: int
    conclusion: SourceConclusion

    def as_result(self) -> dict:
        return {
            'status': 'sealed',
            'session_id': self.session_id,
            'source': self.source,
            'frame': self.frame,
            'conclusion': self.conclusion.as_json(),
        }


def read_source_frame(connection: Connection, session_id: str, source: str, frame: int) -> SourceFrame | None:
    row = connection.execute(
        '''SELECT kind, value FROM source_frames
           WHERE session_id = ? AND source = ? AND frame = ?''',
        (session_id, source, str(frame)),
    ).fetchone()
    if row is None:
        return None
    return SourceFrame(session_id, source, frame, decode_conclusion(row['kind'], row['value']))


def record_first_conclusion(connection: Connection, submitted: SourceFrame) -> SourceFrame:
    original = read_source_frame(connection, submitted.session_id, submitted.source, submitted.frame)
    if original is not None:
        if not same_conclusion(original.conclusion, submitted.conclusion):
            raise ConclusionConflict('a different conclusion is already sealed for this source frame')
        return original
    kind, value = encode_conclusion(submitted.conclusion)
    connection.execute(
        'INSERT INTO source_frames (session_id, source, frame, kind, value) VALUES (?, ?, ?, ?, ?)',
        (submitted.session_id, submitted.source, str(submitted.frame), kind, value),
    )
    return submitted
