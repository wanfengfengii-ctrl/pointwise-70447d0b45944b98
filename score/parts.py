def validate_label(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{field} must be a non-empty string')
    value.encode('utf-8')
    return value


def validate_parts(parts: object) -> tuple[dict[str, str], ...]:
    if not isinstance(parts, list) or not parts:
        raise ValueError('parts must be a non-empty array')
    result = []
    part_ids = set()
    for part in parts:
        if not isinstance(part, dict) or part.keys() != {'id', 'name'}:
            raise ValueError('each part must contain an id and a name')
        part_id = validate_label(part['id'], 'part id')
        name = validate_label(part['name'], 'part name')
        if part_id in part_ids:
            raise ValueError(f'duplicate part: {part_id}')
        part_ids.add(part_id)
        result.append({'id': part_id, 'name': name})
    return tuple(result)
