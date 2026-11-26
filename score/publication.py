from sqlite3 import Connection

from score.beats import validate_beat_range
from score.parts import validate_parts
from score.revisions import store_revision


def publish_score(connection: Connection, parts, first_frame, last_frame) -> dict:
    roster = validate_parts(parts)
    beats = validate_beat_range(first_frame, last_frame)
    revision = store_revision(connection, beats, roster)
    return {'status': 'published', **revision.as_json()}
