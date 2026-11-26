from dataclasses import dataclass
from sqlite3 import Connection

from source.handoff import SourceEvidence, read_frame_evidence


@dataclass(frozen=True)
class FrameReadiness:
    evidence: tuple[SourceEvidence, ...]

    @property
    def missing(self) -> tuple[str, ...]:
        return tuple(item.source for item in self.evidence if item.conclusion is None)


def assess_readiness(connection: Connection, session_id: str, frame: int,
                     sources: tuple[str, ...]) -> FrameReadiness:
    evidence = read_frame_evidence(connection, session_id, frame, sources)
    expected = tuple((session_id, source, frame) for source in sources)
    actual = tuple((item.session_id, item.source, item.frame) for item in evidence)
    if actual != expected:
        raise RuntimeError('source evidence does not match the requested frame and members')
    return FrameReadiness(evidence)
