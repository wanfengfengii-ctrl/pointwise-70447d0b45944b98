"""HTTP handoff between a center and its portable console.

Both ends run on their own local database.  The center keeps the portable URL
in its own database so that a restart with the same file keeps talking to the
same console; a restart may also name a new URL.
"""
import json
from http.client import HTTPConnection, HTTPException
from urllib.parse import urlsplit


class LinkUnavailable(Exception):
    pass


def validate_link_url(url: object) -> str:
    if not isinstance(url, str):
        raise ValueError('portable_url must be a non-empty loopback HTTP address')
    parsed = urlsplit(url)
    try:
        parsed.port
    except ValueError as error:
        raise ValueError('portable_url must be a non-empty loopback HTTP address') from error
    if (parsed.scheme != 'http' or parsed.hostname != '127.0.0.1' or not parsed.port
            or parsed.path not in ('', '/') or parsed.query or parsed.fragment):
        raise ValueError('portable_url must be a non-empty loopback HTTP address')
    return f'http://127.0.0.1:{parsed.port}'


def _deliver(url: str, route: str, body: dict) -> tuple[int, dict]:
    parsed = urlsplit(validate_link_url(url))
    payload = json.dumps(body).encode('utf-8')
    connection = HTTPConnection(parsed.hostname, parsed.port, timeout=5)
    try:
        connection.request('POST', route, payload, {'Content-Type': 'application/json'})
        with connection.getresponse() as response:
            status = response.status
            raw = response.read()
    except (OSError, HTTPException) as error:
        raise LinkUnavailable(str(error)) from error
    finally:
        connection.close()
    try:
        result = json.loads(raw.decode('utf-8'))
    except ValueError as error:
        raise LinkUnavailable('the other end replied with malformed JSON') from error
    if not isinstance(result, dict):
        raise LinkUnavailable('the other end replied with a non-object')
    return status, result


def exchange(url: str, route: str, body: dict) -> tuple[int, dict]:
    if route not in ('/capture', '/guard_state', '/guard_range'):
        raise ValueError(f'unknown link route: {route}')
    status, result = _deliver(url, route, body)
    if status in (200, 400, 404, 409):
        return status, result
    raise LinkUnavailable(f'the other end replied HTTP {status}')
