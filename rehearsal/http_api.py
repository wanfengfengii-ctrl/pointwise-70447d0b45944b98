import argparse
import inspect
import json
import sqlite3
import sys
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from monitor.delivery import listen_frame
from rehearsal.closing import finish_session
from rehearsal.database import initialize_database, open_database, write_transaction
from rehearsal.listen_plan import submit_listen_plan
from rehearsal.opening import open_session
from rehearsal.session import StageConflict
from review.closeout import report_closeout
from score.publication import publish_score
from source.frames import ConclusionConflict
from source.intake import send_frame


_OPERATIONS = {
    '/publish': publish_score,
    '/listen_plan': submit_listen_plan,
    '/open': open_session,
    '/send': send_frame,
    '/listen': listen_frame,
    '/finish': finish_session,
    '/report': report_closeout,
}
_MAX_BODY = 1024 * 1024


def _unique_object(pairs: list) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'duplicate JSON key: {key}')
        result[key] = value
    return result


def _reject_constant(value: str):
    raise ValueError(f'{value} is not a JSON number')


class RehearsalRequestHandler(BaseHTTPRequestHandler):
    def _reply(self, status: int, result: dict) -> None:
        data = json.dumps(result).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _error(self, status: int, code: str, message: str) -> None:
        self._reply(status, {'status': 'error', 'error': code, 'message': message})

    def _read_body(self) -> dict:
        if self.headers.get_content_type() != 'application/json':
            raise ValueError('Content-Type must be application/json')
        length = int(self.headers.get('Content-Length', '0'))
        if not 0 < length <= _MAX_BODY:
            raise ValueError('expected a JSON body of at most 1 MiB')
        raw = self.rfile.read(length)
        if len(raw) != length:
            raise ValueError('incomplete request body')
        body = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_object, parse_constant=_reject_constant)
        if not isinstance(body, dict):
            raise ValueError('request body must be a JSON object')
        return body

    def do_POST(self) -> None:
        operation = _OPERATIONS.get(self.path)
        if operation is None:
            self._error(404, 'not_found', 'operation not found')
            return
        try:
            body = self._read_body()
            try:
                inspect.signature(operation).bind(None, **body)
            except TypeError as error:
                raise ValueError(str(error)) from error
            with closing(open_database(self.server.database)) as connection:
                if operation is report_closeout:
                    result = operation(connection, **body)
                else:
                    with write_transaction(connection):
                        result = operation(connection, **body)
        except ValueError as error:
            self._error(400, 'invalid_request', str(error))
        except KeyError as error:
            self._error(404, 'not_found', str(error.args[0]))
        except (StageConflict, ConclusionConflict) as error:
            self._error(409, 'conflict', str(error))
        except (sqlite3.Error, RuntimeError) as error:
            self.log_error('%s', error)
            self._error(500, 'service_error', 'failed to complete operation')
        else:
            self._reply(202 if result['status'] == 'waiting' else 200, result)

    def log_request(self, code='-', size='-') -> None:
        if str(code).startswith('5'):
            super().log_request(code, size)


class RehearsalHTTPServer(ThreadingHTTPServer):
    def __init__(self, database: Path, port: int):
        self.database = database
        super().__init__(('127.0.0.1', port), RehearsalRequestHandler)

    def get_request(self):
        request, address = super().get_request()
        request.settimeout(10)
        return request, address


def create_server(database: str | Path, port: int = 0) -> RehearsalHTTPServer:
    path = Path(database).resolve()
    initialize_database(path)
    return RehearsalHTTPServer(path, port)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Serve a local rehearsal database')
    parser.add_argument('--db', type=Path, required=True)
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error('--port must be between 0 and 65535')
    try:
        with create_server(args.db, args.port) as server:
            print(f'http://127.0.0.1:{server.server_port}', flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        return 0
    except (OSError, sqlite3.Error, RuntimeError) as error:
        print(f'rehearsal startup failed: {error}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
