"""Guaranteed listening while the portable console is disconnected from the center.

The center records one guarantee per rehearsal: a listening seat, a portable
source, a frame and a closed integer range.  The portable console enforces the
range it was last handed and seals the first capture for that source frame.  A
guarantee delivery may be handed out before that capture reaches the center,
provided every value the console may still legally record (or has already
sealed but not yet handed back) mixes to the same result.
"""
from dataclasses import dataclass
from sqlite3 import Connection

from monitor.mix import mix_samples, outcome_is_fixed
from monitor.receipts import append_receipt, find_receipt
from rehearsal.listen_plan import get_frozen_sources
from rehearsal.seating import get_seat
from rehearsal.session import StageConflict, read_session
from score.parts import validate_label
from source.frames import SourceFrame, read_source_frame, record_first_conclusion
from source.silence import SourceConclusion


@dataclass(frozen=True)
class Guarantee:
    session_id: str
    seat: str
    source: str
    frame: int
    lower: int
    upper: int
    sealed: int | None
    confirmed: bool

    def originals(self) -> dict:
        return {'session_id': self.session_id, 'seat': self.seat, 'source': self.source,
                'frame': self.frame, 'lower': self.lower, 'upper': self.upper}


@dataclass(frozen=True)
class Change:
    session_id: str
    request_id: str
    lower: int
    upper: int
    result: str


def _guarantee(row) -> Guarantee:
    return Guarantee(row['session_id'], row['seat'], row['source'], int(row['frame']),
                     row['lower'], row['upper'], row['sealed_value'], bool(row['confirmed']))


def _change(row) -> Change:
    return Change(row['session_id'], row['request_id'], row['lower'], row['upper'], row['result'])


def read_guarantee(connection: Connection, session_id: str) -> Guarantee | None:
    row = connection.execute('SELECT * FROM guarantees WHERE session_id = ?', (session_id,)).fetchone()
    return None if row is None else _guarantee(row)


def read_change(connection: Connection, session_id: str, request_id: str) -> Change | None:
    row = connection.execute(
        'SELECT * FROM guard_changes WHERE session_id = ? AND request_id = ?',
        (session_id, request_id),
    ).fetchone()
    return None if row is None else _change(row)


def _change_by_result(connection: Connection, session_id: str, result: str) -> Change | None:
    row = connection.execute(
        '''SELECT * FROM guard_changes WHERE session_id = ? AND result = ?
           ORDER BY rowid LIMIT 1''',
        (session_id, result),
    ).fetchone()
    return None if row is None else _change(row)


def applied_change(connection: Connection, session_id: str) -> Change | None:
    return _change_by_result(connection, session_id, 'applied')


def pending_change(connection: Connection, session_id: str) -> Change | None:
    return _change_by_result(connection, session_id, 'pending')


def effective_range(connection: Connection, guarantee: Guarantee) -> tuple[int, int]:
    """The range the center confirmed and the portable console enforces."""
    applied = applied_change(connection, guarantee.session_id)
    return (guarantee.lower, guarantee.upper) if applied is None else (applied.lower, applied.upper)


def possible_range(connection: Connection, guarantee: Guarantee) -> tuple[int, int]:
    """Every value that might still turn out to be effective.

    A relaxation is stored as pending the moment it is certain to be accepted, so
    while it is undecided the wider pending range still has to be assumed.  The
    undecided state itself must not hold back a seat whose result is known.
    """
    pending = pending_change(connection, guarantee.session_id)
    return (pending.lower, pending.upper) if pending is not None else effective_range(connection, guarantee)


def read_capture(connection: Connection, session_id: str, source: str, frame: int) -> int | None:
    row = connection.execute(
        'SELECT value FROM captures WHERE session_id = ? AND source = ? AND frame = ?',
        (session_id, source, str(frame)),
    ).fetchone()
    return None if row is None else row['value']


def _store_capture(connection: Connection, guarantee: Guarantee, value: int) -> None:
    connection.execute(
        '''INSERT INTO captures (session_id, source, frame, value) VALUES (?, ?, ?, ?)
           ON CONFLICT(session_id, source, frame) DO NOTHING''',
        (guarantee.session_id, guarantee.source, str(guarantee.frame), value),
    )
    connection.execute(
        'UPDATE guarantees SET sealed_value = ? WHERE session_id = ? AND sealed_value IS NULL',
        (value, guarantee.session_id),
    )


def sealed_value(connection: Connection, guarantee: Guarantee) -> int | None:
    """The portable first capture the center can already vouch for."""
    if guarantee.sealed is not None:
        return guarantee.sealed
    formal = read_source_frame(connection, guarantee.session_id, guarantee.source, guarantee.frame)
    if formal is not None and formal.conclusion.kind == 'sample':
        return formal.conclusion.value
    return read_capture(connection, guarantee.session_id, guarantee.source, guarantee.frame)


# ------------------------------------------------------------------ the HTTP link


def _portable_url(connection: Connection) -> str | None:
    row = connection.execute("SELECT value FROM links WHERE name = 'portable'").fetchone()
    return None if row is None else row['value']


def set_portable_url(connection: Connection, url: str) -> None:
    connection.execute(
        '''INSERT INTO links (name, value) VALUES ('portable', ?)
           ON CONFLICT(name) DO UPDATE SET value = excluded.value''',
        (url,),
    )


def _ask_portable(connection: Connection, session_id: str, *, route: str = '/guard_state',
                  body: dict | None = None) -> tuple[int, dict] | None:
    from rehearsal.link import LinkUnavailable, exchange

    url = _portable_url(connection)
    if url is None:
        return None
    payload = {'session_id': session_id} if body is None else body
    try:
        return exchange(url, route, payload)
    except LinkUnavailable:
        return None


def push_range(connection: Connection, guarantee: Guarantee, lower: int, upper: int) -> str:
    """Hand a range to the portable console: ``ok``, ``sealed`` or ``unavailable``."""
    answer = _ask_portable(connection, guarantee.session_id, route='/guard_range', body={
        'session_id': guarantee.session_id, 'seat': guarantee.seat,
        'source': guarantee.source, 'frame': guarantee.frame,
        'lower': lower, 'upper': upper,
    })
    if answer is None:
        return 'unavailable'
    status, result = answer
    if status == 200 and result.get('status') == 'ok':
        return 'ok'
    if status == 409:
        return 'sealed'
    return 'unavailable'


def pull_state(connection: Connection, session_id: str) -> dict | None:
    answer = _ask_portable(connection, session_id, route='/guard_state')
    if answer is None:
        return None
    status, result = answer
    return result if status == 200 else None


def pull_captures(connection: Connection, session_id: str) -> list[dict] | None:
    state = pull_state(connection, session_id)
    if state is None or not isinstance(state.get('captures'), list):
        return None
    return [item for item in state['captures'] if isinstance(item, dict)]


def portable_holds_range(connection: Connection, guarantee: Guarantee, lower: int, upper: int) -> bool:
    state = pull_state(connection, guarantee.session_id)
    if state is None or not isinstance(state.get('ranges'), list):
        return False
    for item in state['ranges']:
        if (isinstance(item, dict) and item.get('session_id') == guarantee.session_id
                and item.get('source') == guarantee.source
                and item.get('frame') == guarantee.frame
                and item.get('lower') == lower and item.get('upper') == upper):
            return True
    return False


def discover_capture(connection: Connection, guarantee: Guarantee) -> int | None:
    """Record a capture the center has not seen yet, when it can be read."""
    known = sealed_value(connection, guarantee)
    if known is not None:
        return known
    captures = pull_captures(connection, guarantee.session_id)
    if captures is None:
        return None
    for item in captures:
        if (item.get('session_id', guarantee.session_id) == guarantee.session_id
                and item.get('source') == guarantee.source
                and item.get('frame') == guarantee.frame
                and type(item.get('value')) is int):
            _store_capture(connection, guarantee, item['value'])
            return item['value']
    return None


def _hand_off(connection: Connection, guarantee: Guarantee, value: int) -> None:
    if read_source_frame(connection, guarantee.session_id, guarantee.source, guarantee.frame) is not None:
        return
    record_first_conclusion(
        connection,
        SourceFrame(guarantee.session_id, guarantee.source, guarantee.frame,
                    SourceConclusion('sample', value)),
    )


# ---------------------------------------------------------------- center actions


def _validate_start(connection: Connection, session, seat, source, frame, lower, upper) -> None:
    get_seat(connection, session.session_id, seat)
    get_seat(connection, session.session_id, source)
    if source not in get_frozen_sources(connection, session, seat):
        raise ValueError(f'source {source} is not in the listening plan for seat {seat}')
    if not session.beats.contains(frame):
        raise ValueError('frame is outside the fixed score interval or is not an integer')
    if type(lower) is not int or type(upper) is not int or lower > upper:
        raise ValueError('lower and upper must form an ordered integer interval')


def guard_start(connection: Connection, session_id, seat, source, frame, lower, upper) -> dict:
    session = read_session(connection, session_id)
    if session is None:
        raise KeyError('session not found')
    seat = validate_label(seat, 'seat')
    source = validate_label(source, 'source')
    if type(frame) is not int:
        raise ValueError('frame must be an integer')
    if type(lower) is not int or type(upper) is not int or lower > upper:
        raise ValueError('lower and upper must form an ordered integer interval')
    requested = {'session_id': session.session_id, 'seat': seat, 'source': source,
                 'frame': frame, 'lower': lower, 'upper': upper}
    original = read_guarantee(connection, session.session_id)
    if original is not None:
        if original.originals() != requested:
            raise StageConflict('a different guarantee is already sealed for this rehearsal')
        if original.confirmed:
            return {'status': 'confirmed', **requested}
    if session.phase != 'active':
        raise StageConflict('a guarantee requires an active rehearsal')
    _validate_start(connection, session, seat, source, frame, lower, upper)
    if original is not None:
        if push_range(connection, original, lower, upper) == 'ok':
            connection.execute('UPDATE guarantees SET confirmed = 1 WHERE session_id = ?',
                               (session.session_id,))
            return {'status': 'confirmed', **requested}
        return {'status': 'waiting', 'frame': frame, 'reason': 'missing_sources',
                'missing': [source]}
    formal = read_source_frame(connection, session.session_id, source, frame)
    if formal is not None:
        raise StageConflict('this source frame already has a formal conclusion')
    guarantee = Guarantee(session.session_id, seat, source, frame, lower, upper, None, False)
    connection.execute(
        '''INSERT INTO guarantees
           (session_id, seat, source, frame, lower, upper, sealed_value, confirmed)
           VALUES (?, ?, ?, ?, ?, ?, NULL, 0)''',
        (session.session_id, seat, source, str(frame), lower, upper),
    )
    if push_range(connection, guarantee, lower, upper) != 'ok':
        return {'status': 'waiting', 'frame': frame, 'reason': 'missing_sources',
                'missing': [source]}
    connection.execute('UPDATE guarantees SET confirmed = 1 WHERE session_id = ?',
                       (session.session_id,))
    return {'status': 'confirmed', **requested}


def _would_change_delivery(connection: Connection, guarantee: Guarantee,
                           lower: int, upper: int) -> bool:
    """Whether any newly allowed value would alter an already delivered guarantee."""
    receipt = find_receipt(connection, guarantee.session_id, guarantee.seat, guarantee.frame)
    if receipt is None:
        return False
    others = sum(origin['value'] for origin in receipt.sources
                 if origin['kind'] == 'sample' and origin['source'] != guarantee.source)
    return (mix_samples([others, lower]) != receipt.value
            or mix_samples([others, upper]) != receipt.value)


def _confirmed(change: Change) -> dict:
    return {'status': 'confirmed', 'session_id': change.session_id,
            'request_id': change.request_id, 'lower': change.lower, 'upper': change.upper}


def _reject(connection: Connection, session_id: str, request_id: str) -> None:
    connection.execute(
        "UPDATE guard_changes SET result = 'rejected' WHERE session_id = ? AND request_id = ?",
        (session_id, request_id),
    )


def _refuse(connection: Connection, session_id: str, request_id: str,
            lower: int, upper: int, message: str) -> None:
    """Bind the request id to a definite refusal and raise the conflict."""
    connection.execute(
        '''INSERT INTO guard_changes (session_id, request_id, lower, upper, result)
           VALUES (?, ?, ?, ?, 'rejected')
           ON CONFLICT(session_id, request_id) DO UPDATE SET result = 'rejected' ''',
        (session_id, request_id, lower, upper),
    )
    raise StageConflict(message)


def guard_change(connection: Connection, session_id, request_id, lower, upper) -> dict:
    validate_label(request_id, 'request_id')
    if type(lower) is not int or type(upper) is not int or lower > upper:
        raise ValueError('lower and upper must form an ordered integer interval')
    session = read_session(connection, session_id)
    if session is None:
        raise KeyError('session not found')
    existing = read_change(connection, session.session_id, request_id)
    if existing is not None:
        if (existing.lower, existing.upper) != (lower, upper):
            raise StageConflict('this request_id is bound to different parameters')
        if existing.result == 'applied':
            return _confirmed(existing)
        if existing.result == 'rejected':
            raise StageConflict('this relaxation request was rejected')
    if session.phase != 'active':
        raise StageConflict('a guarantee requires an active rehearsal')
    guarantee = read_guarantee(connection, session.session_id)
    if guarantee is None:
        raise StageConflict('this rehearsal has no guarantee to relax')
    if existing is not None:
        # Continuing an undecided request: if the portable console already took
        # this range, the relaxation was applied even though the reply was lost.
        if portable_holds_range(connection, guarantee, existing.lower, existing.upper):
            connection.execute(
                "UPDATE guard_changes SET result = 'applied' WHERE session_id = ? AND request_id = ?",
                (session.session_id, request_id),
            )
            return _confirmed(read_change(connection, session.session_id, request_id))
    if discover_capture(connection, guarantee) is not None:
        # A portable console that already sealed its first capture forbids relaxing,
        # whichever side noticed it first.
        if existing is not None:
            _reject(connection, session.session_id, request_id)
            raise StageConflict('the portable console already sealed a first capture')
        _refuse(connection, session.session_id, request_id, lower, upper,
                'the portable console already sealed a first capture')
    if existing is None:
        if applied_change(connection, session.session_id) is not None:
            _refuse(connection, session.session_id, request_id, lower, upper,
                    'this rehearsal already used its one relaxation')
        if pending_change(connection, session.session_id) is not None:
            raise StageConflict('another relaxation is already undecided')
        lower_now, upper_now = effective_range(connection, guarantee)
        if not (lower <= lower_now and upper_now <= upper
                and (lower, upper) != (lower_now, upper_now)):
            _refuse(connection, session.session_id, request_id, lower, upper,
                    'a relaxation must truly contain the current effective range')
    if _would_change_delivery(connection, guarantee, lower, upper):
        if existing is not None:
            _reject(connection, session.session_id, request_id)
            raise StageConflict('the new range would change an already delivered guarantee')
        _refuse(connection, session.session_id, request_id, lower, upper,
                'the new range would change an already delivered guarantee')
    if existing is None:
        connection.execute(
            '''INSERT INTO guard_changes (session_id, request_id, lower, upper, result)
               VALUES (?, ?, ?, ?, 'pending')''',
            (session.session_id, request_id, lower, upper),
        )
    outcome = push_range(connection, guarantee, lower, upper)
    if outcome == 'sealed':
        _reject(connection, session.session_id, request_id)
        raise StageConflict('the portable console already sealed a first capture')
    if outcome != 'ok':
        return {'status': 'waiting', 'frame': guarantee.frame, 'reason': 'missing_sources',
                'missing': [guarantee.source]}
    connection.execute(
        "UPDATE guard_changes SET result = 'applied' WHERE session_id = ? AND request_id = ?",
        (session.session_id, request_id),
    )
    return _confirmed(read_change(connection, session.session_id, request_id))


def guard_sync(connection: Connection, session_id) -> dict:
    session = read_session(connection, session_id)
    if session is None:
        raise KeyError('session not found')
    guarantee = read_guarantee(connection, session.session_id)
    if guarantee is None:
        return _sync_waiting(None, session)
    value = discover_capture(connection, guarantee)
    if value is None or session.phase != 'active':
        return _sync_waiting(guarantee, session)
    guarantee = read_guarantee(connection, session.session_id)
    _hand_off(connection, guarantee, value)
    formal = read_source_frame(connection, session.session_id, guarantee.source, guarantee.frame)
    if formal is None:
        return _sync_waiting(guarantee, session)
    return formal.as_result()


def _sync_waiting(guarantee: Guarantee | None, session) -> dict:
    if guarantee is not None:
        frame, missing = guarantee.frame, [guarantee.source]
    else:
        frame = None if session.beats is None else session.beats.first
        missing = []
    return {'status': 'waiting', 'frame': frame, 'reason': 'missing_sources', 'missing': missing}


def send_blocked(connection: Connection, session_id: str, source: str, frame: int) -> bool:
    """The portable console owns this source frame's first conclusion."""
    guarantee = read_guarantee(connection, session_id)
    return guarantee is not None and guarantee.source == source and guarantee.frame == frame


# --------------------------------------------------------------------- listening


def guard_listen(connection: Connection, session, seat: str, frame: int,
                 members: tuple[str, ...]) -> dict | None:
    """Deliver or wait for a guaranteed seat/frame; ``None`` defers to the ordinary path."""
    guarantee = read_guarantee(connection, session.session_id)
    if (guarantee is None or guarantee.seat != seat or guarantee.frame != frame
            or guarantee.source not in members or not guarantee.confirmed):
        return None
    if read_source_frame(connection, guarantee.session_id, guarantee.source, frame) is not None:
        return None
    discover_capture(connection, guarantee)
    guarantee = read_guarantee(connection, session.session_id)
    if read_source_frame(connection, guarantee.session_id, guarantee.source, frame) is not None:
        return None
    conclusions = {}
    for source in members:
        formal = read_source_frame(connection, guarantee.session_id, source, frame)
        conclusions[source] = None if formal is None else formal.conclusion
    missing = [source for source in members
               if source != guarantee.source and conclusions[source] is None]
    if missing:
        return {'status': 'waiting', 'frame': frame, 'reason': 'missing_sources', 'missing': missing}
    others = sum(conclusion.value for conclusion in conclusions.values()
                 if conclusion is not None and conclusion.kind == 'sample')
    lower, upper = possible_range(connection, guarantee)
    sealed = sealed_value(connection, guarantee)
    if sealed is not None:
        value = mix_samples([others, sealed])
    else:
        if not outcome_is_fixed(others, lower, upper):
            return {'status': 'waiting', 'frame': frame, 'reason': 'missing_sources',
                    'missing': [guarantee.source]}
        value = mix_samples([others, lower])
    source_origin = {'source': guarantee.source, 'kind': 'range', 'lower': lower, 'upper': upper}
    origins = []
    for source in members:
        if source == guarantee.source:
            origins.append(source_origin)
        else:
            origins.append({'source': source, **conclusions[source].as_json()})
    receipt = append_receipt(connection, session.session_id, seat, frame, value, origins)
    return receipt.as_result()


# ------------------------------------------------------------------ portable side


def _portable_range_row(connection: Connection, session_id: str):
    return connection.execute(
        'SELECT * FROM portable_ranges WHERE session_id = ?', (session_id,),
    ).fetchone()


def _check_frame(connection: Connection, session, seat: str, source: str, frame: int) -> None:
    """Validate a portable-side source/frame against a known session, if any."""
    if type(frame) is not int:
        raise ValueError('frame must be an integer')
    if session is None:
        return
    get_seat(connection, session.session_id, source)
    if seat is not None:
        get_seat(connection, session.session_id, seat)
    if session.beats is not None and not session.beats.contains(frame):
        raise ValueError('frame is outside the fixed score interval')


def install_range(connection: Connection, session_id, seat, source, frame, lower, upper) -> dict:
    """Portable side of the handoff: remember the range the center has confirmed."""
    if type(lower) is not int or type(upper) is not int or lower > upper:
        raise ValueError('lower and upper must form an ordered integer interval')
    source = validate_label(source, 'source')
    session = read_session(connection, session_id)
    _check_frame(connection, session, seat, source, frame)
    stored = _portable_range_row(connection, session_id)
    if stored is not None:
        sealed = connection.execute(
            'SELECT 1 FROM portable_captures WHERE session_id = ? AND source = ? AND frame = ?',
            (session_id, stored['source'], stored['frame']),
        ).fetchone()
        if (stored['source'], int(stored['frame'])) == (source, frame):
            if (stored['lower'], stored['upper']) == (lower, upper):
                return _range_ok(session_id, seat, source, frame, lower, upper)
            if sealed is not None:
                raise StageConflict('the first capture is already sealed; the range cannot move')
        if not (lower <= stored['lower'] and stored['upper'] <= upper):
            raise StageConflict('a relaxation must truly contain the current effective range')
    connection.execute(
        '''INSERT INTO portable_ranges (session_id, source, frame, lower, upper)
           VALUES (?, ?, ?, ?, ?)
           ON CONFLICT(session_id) DO UPDATE SET
               source = excluded.source, frame = excluded.frame,
               lower = excluded.lower, upper = excluded.upper''',
        (session_id, source, str(frame), lower, upper),
    )
    return _range_ok(session_id, seat, source, frame, lower, upper)


def _range_ok(session_id, seat, source, frame, lower, upper) -> dict:
    return {'status': 'ok', 'session_id': session_id, 'seat': seat, 'source': source,
            'frame': frame, 'lower': lower, 'upper': upper}


def capture(connection: Connection, session_id, source, frame, value) -> dict:
    """Portable first capture; the value must sit inside the installed range."""
    source = validate_label(source, 'source')
    if type(frame) is not int:
        raise ValueError('frame must be an integer')
    if type(value) is not int:
        raise ValueError('value must be an integer')
    session = read_session(connection, session_id)
    _check_frame(connection, session, None, source, frame)
    stored = connection.execute(
        '''SELECT value FROM portable_captures
           WHERE session_id = ? AND source = ? AND frame = ?''',
        (session_id, source, str(frame)),
    ).fetchone()
    if stored is not None:
        if stored['value'] == value:
            return _sealed(session_id, source, frame, value)
        raise StageConflict('the first capture is already sealed with a different value')
    bounds = _portable_range_row(connection, session_id)
    if bounds is None or bounds['source'] != source or int(bounds['frame']) != frame:
        raise StageConflict('no guarantee covers this source frame')
    if not bounds['lower'] <= value <= bounds['upper']:
        raise StageConflict('the value is outside the effective guaranteed range')
    connection.execute(
        'INSERT INTO portable_captures (session_id, source, frame, value) VALUES (?, ?, ?, ?)',
        (session_id, source, str(frame), value),
    )
    return _sealed(session_id, source, frame, value)


def _sealed(session_id, source, frame, value) -> dict:
    return {'status': 'sealed', 'session_id': session_id, 'source': source,
            'frame': frame, 'conclusion': {'kind': 'sample', 'value': value}}


def portable_state(connection: Connection, session_id) -> dict:
    captures = [
        {'session_id': row['session_id'], 'source': row['source'],
         'frame': int(row['frame']), 'value': row['value']}
        for row in connection.execute(
            'SELECT * FROM portable_captures WHERE session_id = ? ORDER BY rowid', (session_id,))
    ]
    ranges = [
        {'session_id': row['session_id'], 'source': row['source'],
         'frame': int(row['frame']), 'lower': row['lower'], 'upper': row['upper']}
        for row in connection.execute(
            'SELECT * FROM portable_ranges WHERE session_id = ? ORDER BY rowid', (session_id,))
    ]
    return {'status': 'ok', 'session_id': session_id, 'captures': captures, 'ranges': ranges}
