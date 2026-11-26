from dataclasses import dataclass


@dataclass(frozen=True)
class SourceConclusion:
    kind: str
    value: int | None = None
    lower: int | None = None
    upper: int | None = None

    def as_json(self) -> dict:
        if self.kind == 'sample':
            return {'kind': 'sample', 'value': self.value}
        if self.kind == 'range':
            return {'kind': 'range', 'lower': self.lower, 'upper': self.upper}
        return {'kind': 'silence'}


def parse_source_conclusion(body: object) -> SourceConclusion:
    if isinstance(body, dict):
        if body == {'kind': 'silence'}:
            return SourceConclusion('silence')
        if body.keys() == {'kind', 'value'} and body['kind'] == 'sample' and type(body['value']) is int:
            return SourceConclusion('sample', body['value'])
    raise ValueError('conclusion must be an integer sample or explicit silence')


def encode_conclusion(conclusion: SourceConclusion) -> tuple[str, str | None]:
    value = None if conclusion.value is None else str(conclusion.value)
    return conclusion.kind, value


def decode_conclusion(kind: str, value: str | None) -> SourceConclusion:
    if kind == 'silence' and value is None:
        return SourceConclusion('silence')
    if kind == 'sample' and value is not None:
        try:
            return SourceConclusion('sample', int(value))
        except ValueError as error:
            raise RuntimeError('invalid stored sample') from error
    raise RuntimeError('invalid stored source conclusion')


def same_conclusion(left: SourceConclusion, right: SourceConclusion) -> bool:
    return left == right
