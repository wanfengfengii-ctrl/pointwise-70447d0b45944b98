from dataclasses import dataclass
from sqlite3 import Connection

from source.frames import read_source_frame
from source.silence import SourceConclusion


@dataclass(frozen=True)
class SourceEvidence:
    session_id: str
    source: str
    frame: int
    conclusion: SourceConclusion | None

    def as_origin(self) -> dict:
        if self.conclusion is None:
            raise RuntimeError('absent source has no formal origin')
        return {'source': self.source, **self.conclusion.as_json()}


def read_frame_evidence(connection: Connection, session_id: str, frame: int,
                        sources: tuple[str, ...]) -> tuple[SourceEvidence, ...]:
    evidence = []
    for source in sources:
        original = read_source_frame(connection, session_id, source, frame)
        if original is None:
            item = SourceEvidence(session_id, source, frame, None)
        else:
            item = SourceEvidence(original.session_id, original.source, original.frame, original.conclusion)
        evidence.append(item)
    return tuple(evidence)
