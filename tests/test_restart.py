import subprocess
import sys
import unittest
from contextlib import contextmanager
from pathlib import Path
from queue import Empty, Queue
from tempfile import TemporaryDirectory
from threading import Thread

from tests.test_http import PARTS, SEATING, SOURCES, request


@contextmanager
def cli_server(database):
    command = [sys.executable, '-B', '-m', 'rehearsal.http_api', '--db', str(database), '--port', '0']
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as child:
        lines = Queue()
        reader = Thread(target=lambda: lines.put(child.stdout.readline()), daemon=True)
        reader.start()
        try:
            try:
                address = lines.get(timeout=10).strip()
            except Empty as error:
                raise RuntimeError('timed out waiting for HTTP server startup') from error
            if not address.startswith('http://127.0.0.1:'):
                raise RuntimeError(f'HTTP server did not publish an address: {address!r}')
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


class RestartTests(unittest.TestCase):
    def test_restart_preserves_data_and_prepared_replacement(self):
        with TemporaryDirectory(prefix='yuqiao-restart-') as directory:
            database = Path(directory) / 'persistent.sqlite'

            def call(route, expected=200, **body):
                status, result = request(address, route, body)
                self.assertEqual(status, expected, result)
                return result

            with cli_server(database) as address:
                score = call('publish', parts=PARTS, first_frame=10, last_frame=11)['score_id']
                second_score = call('publish', parts=PARTS, first_frame=20, last_frame=21)['score_id']
                call('listen_plan', session_id='finished', score_id=score, seating=SEATING, sources=SOURCES)
                call('open', session_id='finished')
                call('send', session_id='finished', source='B', frame=10, conclusion={'kind': 'silence'})
                call('send', session_id='finished', source='C', frame=10, conclusion={'kind': 'sample', 'value': 12})
                delivered = call('listen', session_id='finished', seat='A', frame=10)
                self.assertEqual(delivered['value'], 12)
                closeout_id = call('finish', session_id='finished')['closeout_id']
                report = call('report', closeout_id=closeout_id)
                call('listen_plan', session_id='draft', score_id=score, seating=SEATING, sources=SOURCES)
                modified = call(
                    'listen_plan', session_id='draft', score_id=second_score,
                    seating=SEATING, sources={**SOURCES, 'A': ['C']},
                )
                call('listen_plan', session_id='ongoing', score_id=score, seating=SEATING, sources=SOURCES)
                call('open', session_id='ongoing')
                original_send = call('send', session_id='ongoing', source='B', frame=10,
                                     conclusion={'kind': 'sample', 'value': 0})

            with cli_server(database) as address:
                self.assertEqual(call('report', closeout_id=closeout_id), report)
                self.assertEqual(call('listen', session_id='finished', seat='A', frame=10), delivered)
                self.assertEqual(delivered['sources'], [
                    {'source': 'B', 'kind': 'silence'}, {'source': 'C', 'kind': 'sample', 'value': 12},
                ])
                call('listen', 409, session_id='finished', seat='A', frame=11)
                call('send', 409, session_id='finished', source='A', frame=11, conclusion={'kind': 'silence'})
                self.assertEqual(call('open', session_id='draft'), {**modified, 'status': 'active'})
                self.assertEqual(call('send', session_id='ongoing', source='B', frame=10,
                                      conclusion={'kind': 'sample', 'value': 0}), original_send)
                call('send', 409, session_id='ongoing', source='B', frame=10, conclusion={'kind': 'silence'})
                waiting = call('listen', 202, session_id='ongoing', seat='A', frame=10)
                self.assertEqual(waiting['missing'], ['C'])
