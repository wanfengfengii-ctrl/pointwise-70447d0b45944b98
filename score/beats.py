from dataclasses import dataclass


@dataclass(frozen=True)
class BeatRange:
    first: int
    last: int

    def contains(self, frame: object) -> bool:
        return type(frame) is int and self.first <= frame <= self.last

    def as_json(self) -> dict:
        return {'first_frame': self.first, 'last_frame': self.last}


def validate_beat_range(first: object, last: object) -> BeatRange:
    if type(first) is not int or type(last) is not int or first > last:
        raise ValueError('frame endpoints must form an ordered integer interval')
    return BeatRange(first, last)
