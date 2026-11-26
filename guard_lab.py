import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException, RemoteDisconnected
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from queue import Empty, Queue
from tempfile import TemporaryDirectory
from threading import Event, Lock, Thread
from urllib.parse import urlsplit


def endpoint(url):
    parsed = urlsplit(url)
    if (parsed.scheme != 'http' or parsed.hostname != '127.0.0.1' or not parsed.port
            or parsed.path not in ('', '/') or parsed.query or parsed.fragment):
        raise ValueError(f'expected a local HTTP service address, got {url!r}')
    return parsed


@contextmanager
def running_api(database, *options):
    command = [sys.executable, '-B', '-m', 'rehearsal.http_api', '--db', str(database),
               '--port', '0', *options]
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as child:
        lines = Queue()
        reader = Thread(target=lambda: lines.put(child.stdout.readline()), daemon=True)
        reader.start()
        try:
            try:
                address = lines.get(timeout=10).strip()
            except Empty as error:
                raise RuntimeError('service startup timed out') from error
            endpoint(address)
            yield address
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=5)
            reader.join(timeout=5)


class Gate:
    def __init__(self, stage, match, lose):
        self.stage = stage
        self.match = match
        self.lose = lose
        self.reached = Event()
        self.release = Event()
        self.observation = None

    def wait(self, timeout=5):
        if not self.reached.wait(timeout):
            raise TimeoutError(f'no matching exchange at {self.stage} checkpoint')
        return self.observation

    def resume(self):
        self.release.set()


class Link:
    def __init__(self, url):
        self.url = url
        self._lock = Lock()
        self._target = None
        self._gates = []

    def route_to(self, url):
        destination = endpoint(url) if url is not None else None
        with self._lock:
            self._target = destination

    def target(self):
        with self._lock:
            return self._target

    def arm(self, stage, match, *, lose=False):
        if stage not in ('before', 'after'):
            raise ValueError('checkpoint must be before or after forwarding')
        gate = Gate(stage, match, lose)
        with self._lock:
            self._gates.append(gate)
        return gate

    def checkpoint(self, stage, observation):
        with self._lock:
            gate = next((g for g in self._gates if g.stage == stage and g.match(observation)), None)
            if gate is not None:
                self._gates.remove(gate)
        if gate is None:
            return True
        gate.observation = observation
        gate.reached.set()
        return gate.release.wait(timeout=10) and not gate.lose


class RelayHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def reply(self, status, content_type, payload):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def unavailable(self):
        self.reply(503, 'application/json', b'{"status":"unavailable"}')

    def forward(self):
        link = self.server.link
        body = self.rfile.read(int(self.headers.get('Content-Length', '0')))
        exchange = (self.command, self.path, body)
        if not link.checkpoint('before', (*exchange, None)):
            return
        target = link.target()
        if target is None:
            self.unavailable()
            return
        upstream = HTTPConnection(target.hostname, target.port, timeout=7)
        try:
            headers = {'Content-Type': self.headers.get('Content-Type', 'application/json')}
            upstream.request(self.command, self.path, body, headers)
            with upstream.getresponse() as response:
                reply = (response.status, response.getheader('Content-Type', 'application/json'), response.read())
        except (OSError, HTTPException):
            self.unavailable()
            return
        finally:
            upstream.close()
        if link.checkpoint('after', (*exchange, reply)):
            self.reply(*reply)

    do_GET = forward
    do_POST = forward


@contextmanager
def relaying():
    with ThreadingHTTPServer(('127.0.0.1', 0), RelayHandler) as server:
        server.link = Link(f'http://127.0.0.1:{server.server_port}')
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01})
        thread.start()
        try:
            yield server.link
        finally:
            server.shutdown()
            thread.join()


def selfcheck():
    from tests.test_http import request

    sample = json.loads((Path(__file__).parent / 'samples' / 'rehearsal.json').read_text(encoding='utf-8'))

    def publish(base):
        return request(base, 'publish', sample['score'])

    def is_publish(exchange):
        return exchange[:2] == ('POST', '/publish')

    def expect_score(response, number):
        code, result = response
        if code != 200 or result.get('score_id') != number:
            raise AssertionError(f'expected published score {number}, got {response!r}')

    with TemporaryDirectory(prefix='yuqiao-guard-lab-') as directory:
        center_db = Path(directory) / 'center.sqlite'
        portable_db = Path(directory) / 'portable.sqlite'
        with running_api(center_db) as center, running_api(portable_db) as portable, relaying() as link:
            link.route_to(portable)
            expect_score(publish(center), 1)
            with ThreadPoolExecutor(max_workers=1) as executor:
                held = link.arm('before', is_publish)
                first = executor.submit(publish, link.url)
                try:
                    held.wait()
                    expect_score(publish(portable), 1)
                finally:
                    held.resume()
                expect_score(first.result(timeout=8), 2)

                lost = link.arm('after', is_publish, lose=True)
                second = executor.submit(publish, link.url)
                try:
                    _, _, _, reply = lost.wait()
                    expect_score((reply[0], json.loads(reply[2])), 3)
                    link.route_to(None)
                finally:
                    lost.resume()
                try:
                    second.result(timeout=8)
                except RemoteDisconnected:
                    pass
                else:
                    raise AssertionError('paused reply should have been lost')
            if publish(link.url)[0] != 503:
                raise AssertionError('disconnected link forwarded a request')
            expect_score(publish(portable), 4)

        with running_api(center_db) as center, running_api(portable_db) as portable:
            expect_score(publish(center), 2)
            status, plan = request(portable, 'listen_plan', {**sample['plan'], 'score_id': 3})
            if status != 200 or plan.get('score_id') != 3:
                raise AssertionError(f'lost-reply publication was not durable: {status}, {plan!r}')
            expect_score(publish(portable), 5)
    print('GUARD_LAB center_next=2 portable_recovered=3 portable_next=5')



PARTS = [
    {'id': 'lead', 'name': '主奏'},
    {'id': 'harmony', 'name': '和声'},
    {'id': 'pulse', 'name': '节拍'},
]
GUARD_SEATING = {'X': 'lead', 'B': 'harmony', 'C': 'pulse', 'Y': 'pulse'}
GUARD_SOURCES = {'X': ['B', 'C'], 'B': [], 'C': [], 'Y': ['B']}


def _call(base, route, body, status=200):
    from tests.test_http import request

    code, result = request(base, route, body)
    if code != status:
        raise AssertionError(f'{route}: expected HTTP {status}, received {code}: {result!r}')
    return result


def _prepare_pair(center, portable, session):
    plan = {'session_id': session, 'seating': GUARD_SEATING, 'sources': GUARD_SOURCES}
    for base in (center, portable):
        score = _call(base, 'publish', {'parts': PARTS, 'first_frame': 10, 'last_frame': 11})
        _call(base, 'listen_plan', {**plan, 'score_id': score['score_id']})
        _call(base, 'open', {'session_id': session})


def _expect_business(condition, message):
    if not condition:
        raise AssertionError(message)


def guard_business():
    """Exercise the real two-process HTTP business, both orderings, and print facts."""
    from concurrent.futures import ThreadPoolExecutor
    from tests.test_http import request

    summary = {}
    with TemporaryDirectory(prefix='yuqiao-guard-business-') as directory:
        center_db = Path(directory) / 'center.sqlite'
        portable_db = Path(directory) / 'portable.sqlite'
        with relaying() as link, running_api(portable_db, '--portable') as portable:
            with running_api(center_db, '--portable-url', link.url) as center:
                link.route_to(portable)

                # Ordering one: the seat leads first, then the teacher relaxes.
                _prepare_pair(center, portable, 'evening')
                _call(center, 'send', {'session_id': 'evening', 'source': 'C', 'frame': 10,
                                       'conclusion': {'kind': 'sample', 'value': 70}})
                _call(center, 'guard_start', {'session_id': 'evening', 'seat': 'X', 'source': 'B',
                                              'frame': 10, 'lower': 60, 'upper': 90})
                waiting_y = _call(center, 'listen', {'session_id': 'evening', 'seat': 'Y', 'frame': 10}, 202)
                _expect_business(waiting_y.get('missing') == ['B'], f'Y should wait for B: {waiting_y!r}')
                lead = _call(center, 'listen', {'session_id': 'evening', 'seat': 'X', 'frame': 10})
                _expect_business(lead['value'] == 127, f'first guarantee lead should clamp to 127: {lead!r}')
                _expect_business(lead['sources'][0] == {'source': 'B', 'kind': 'range',
                                                        'lower': 60, 'upper': 90},
                                 f'first lead should keep its range evidence: {lead!r}')
                _call(center, 'guard_change', {'session_id': 'evening', 'request_id': 'w50',
                                               'lower': 50, 'upper': 90}, 409)
                _call(portable, 'capture', {'session_id': 'evening', 'source': 'B',
                                            'frame': 10, 'value': 50}, 409)
                _call(center, 'guard_change', {'session_id': 'evening', 'request_id': 'w57',
                                               'lower': 57, 'upper': 90})
                _call(portable, 'capture', {'session_id': 'evening', 'source': 'B',
                                            'frame': 10, 'value': 57})
                replay = _call(center, 'listen', {'session_id': 'evening', 'seat': 'X', 'frame': 10})
                _expect_business(replay == lead, 'a relaxation must not change the first lead')

                # Ordering two: the relaxation is settled first, with a lost answer.
                _prepare_pair(center, portable, 'night')
                _call(center, 'send', {'session_id': 'night', 'source': 'C', 'frame': 10,
                                       'conclusion': {'kind': 'sample', 'value': 70}})
                _call(center, 'guard_start', {'session_id': 'night', 'seat': 'X', 'source': 'B',
                                              'frame': 10, 'lower': 60, 'upper': 90})
                gate = link.arm('after', lambda exchange: exchange[1] == '/guard_range', lose=True)
                with ThreadPoolExecutor(max_workers=1) as workers:
                    pending = workers.submit(
                        request, center, 'guard_change',
                        {'session_id': 'night', 'request_id': 'w50', 'lower': 50, 'upper': 90},
                    )
                    observation = gate.wait()
                    _expect_business(observation[3][0] == 200,
                                     f'the portable console should take the range: {observation!r}')
                    gate.resume()
                    try:
                        pending.result(timeout=10)
                    except Exception:
                        pass
                link.route_to(None)
                pending_lead = _call(center, 'listen', {'session_id': 'night', 'seat': 'X', 'frame': 10}, 202)
                _expect_business('receipt_id' not in pending_lead,
                                 f'an undecided relaxation must not hand out a receipt: {pending_lead!r}')
                _call(portable, 'capture', {'session_id': 'night', 'source': 'B',
                                            'frame': 10, 'value': 50})
                link.route_to(portable)
                resumed = _call(center, 'guard_change', {'session_id': 'night', 'request_id': 'w50',
                                                         'lower': 50, 'upper': 90})
                _expect_business(resumed['status'] == 'confirmed', f'resuming w50 failed: {resumed!r}')
                _call(center, 'guard_sync', {'session_id': 'night'})
                lead_night = _call(center, 'listen', {'session_id': 'night', 'seat': 'X', 'frame': 10})
                _expect_business(lead_night['value'] == 120,
                                 f'the relaxed lead should be 120: {lead_night!r}')
                _call(center, 'guard_change', {'session_id': 'night', 'request_id': 'w50',
                                               'lower': 52, 'upper': 90}, 409)
                finished = _call(center, 'finish', {'session_id': 'night'})
                report = _call(center, 'report', {'closeout_id': finished['closeout_id'], 'seat': 'X'})
                _expect_business(report['seats']['X']['deliveries'] == [lead_night],
                                 f'the report should keep the first lead: {report!r}')
                summary['lead_first'] = lead
                summary['relax_first'] = lead_night
    print('GUARD_BUSINESS ' + json.dumps(summary, ensure_ascii=False, sort_keys=True))
    return summary


def verify():
    """Whole verification entry: the relay self-check plus the real business."""
    selfcheck()
    guard_business()
    print('GUARD_VERIFY result=PASS')


if __name__ == '__main__':
    import sys

    selfcheck()
    if '--business' in sys.argv[1:]:
        guard_business()
