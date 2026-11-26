import json
import unittest
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from rehearsal.http_api import create_server


PARTS = [
    {'id': 'lead', 'name': '主奏'},
    {'id': 'harmony', 'name': '和声'},
    {'id': 'pulse', 'name': '节拍'},
]
SEATING = {'A': 'lead', 'B': 'harmony', 'C': 'pulse'}
SOURCES = {'A': ['B', 'C'], 'B': ['A', 'C'], 'C': []}


@contextmanager
def running_api(database):
    with create_server(database) as server:
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01})
        thread.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}'
        finally:
            server.shutdown()
            thread.join()


def request(base, route, body=None, *, raw=None):
    data = json.dumps(body).encode() if raw is None else raw
    outgoing = Request(f'{base}/{route}', data, {'Content-Type': 'application/json'})
    try:
        response = urlopen(outgoing, timeout=8)
    except HTTPError as error:
        response = error
    with response:
        return response.code, json.load(response)


class ApiCase(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory(prefix='yuqiao-tests-'))
        self.database = Path(directory) / 'rehearsal.sqlite'
        self.server = running_api(self.database)
        self.base = self.enterContext(self.server)

    def api(self, route, expected=200, **body):
        status, result = request(self.base, route, body)
        self.assertEqual(status, expected, result)
        return result

    def publish(self, first=10, last=11, parts=None):
        return self.api('publish', parts=PARTS if parts is None else parts, first_frame=first, last_frame=last)

    def prepare(self, *, session='class', score=None, sources=None, seating=None):
        score = self.publish() if score is None else score
        return self.api(
            'listen_plan', session_id=session, score_id=score['score_id'],
            seating=SEATING if seating is None else seating,
            sources=SOURCES if sources is None else sources,
        )

    def start(self, **plan):
        checked = self.prepare(**plan)
        return self.api('open', session_id=checked['session_id'])

    def send(self, source, frame, value=None, *, expected=200, session='class'):
        conclusion = {'kind': 'silence'} if value is None else {'kind': 'sample', 'value': value}
        return self.api('send', expected, session_id=session, source=source, frame=frame, conclusion=conclusion)

    def listen(self, seat, frame, expected=200, *, session='class'):
        return self.api('listen', expected, session_id=session, seat=seat, frame=frame)


class HttpTests(ApiCase):
    def test_public_http_workflow(self):
        self.start(sources={'A': ['B'], 'B': [], 'C': []})
        sent = self.send('B', 10, -17)
        played = self.listen('A', 10)
        self.assertEqual(sent['conclusion'], {'kind': 'sample', 'value': -17})
        self.assertEqual(played['value'], -17)
        self.assertEqual(played['sources'], [{'source': 'B', 'kind': 'sample', 'value': -17}])
        finished = self.api('finish', session_id='class')
        report = self.api('report', closeout_id=finished['closeout_id'], seat='A')
        self.assertEqual(report['seats']['A']['deliveries'], [played])

    def test_invalid_requests_have_json_errors(self):
        self.assertEqual(self.api('unknown', 404)['error'], 'not_found')
        self.assertEqual(self.api('publish', 400, first_frame=10)['error'], 'invalid_request')
        for raw in (b'{', b'[]', b'{"last_frame":10,"last_frame":11}', b'{"first_frame":NaN}'):
            with self.subTest(raw=raw):
                status, body = request(self.base, 'publish', raw=raw)
                self.assertEqual(status, 400)
                self.assertEqual(body['status'], 'error')
        self.assertEqual(self.publish()['score_id'], 1)
