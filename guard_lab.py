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


if __name__ == '__main__':
    selfcheck()
