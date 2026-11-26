from collections.abc import Iterable
from dataclasses import dataclass

from score.beats import BeatRange


@dataclass(frozen=True)
class SeatCoverage:
    delivered_count: int
    delivered_through: int | None
    remaining: tuple[BeatRange, ...]

    def as_json(self) -> dict:
        return {
            'delivered_count': self.delivered_count,
            'delivered_through': self.delivered_through,
            'remaining': [interval.as_json() for interval in self.remaining],
        }


def summarize_coverage(beats: BeatRange, delivered: Iterable[int]) -> SeatCoverage:
    remaining = []
    cursor = beats.first
    count = 0
    for frame in delivered:
        if not beats.contains(frame) or frame < cursor:
            raise RuntimeError('closeout frames are invalid or out of order')
        if frame > cursor:
            remaining.append(BeatRange(cursor, frame - 1))
        count += 1
        cursor = frame + 1
    if cursor <= beats.last:
        remaining.append(BeatRange(cursor, beats.last))
    through = remaining[0].first - 1 if remaining else beats.last
    return SeatCoverage(count, through if through >= beats.first else None, tuple(remaining))
