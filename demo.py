import json
import sqlite3
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from rehearsal.http_api import create_server


class ScenarioMismatch(Exception):
    pass


class DemoExecutionError(Exception):
    pass


def expect(label, actual, expected) -> None:
    if actual != expected:
        raise ScenarioMismatch(f'{label}: expected {expected!r}, received {actual!r}')


def invoke(base, route, body, status=200):
    request = Request(
        f'{base}/{route}', json.dumps(body).encode(), {'Content-Type': 'application/json'},
    )
    try:
        response = urlopen(request, timeout=5)
    except HTTPError as error:
        response = error
    with response:
        actual_status = response.code
        if actual_status >= 500:
            raise DemoExecutionError(f'{route} returned HTTP {actual_status}')
        payload = json.load(response)
    expect(f'{route} HTTP status', actual_status, status)
    return payload


def rehearse(base, sample) -> None:
    def call(route, **body):
        return invoke(base, route, body)

    plan = sample['plan']
    session = {'session_id': plan['session_id']}
    score = call('publish', **sample['score'])
    checked = call('listen_plan', score_id=score['score_id'], **plan)
    expect('soundcheck', checked['soundcheck']['values'], {'A': 5, 'B': 4, 'C': 0})
    opened = call('open', **session)
    expect('fixed arrangement', opened['sources'], plan['sources'])
    for frame in sample['early']:
        call('send', **session, **frame)

    first_b = call('listen', **session, seat='B', frame=10)
    waiting_a = invoke(base, 'listen', {**session, 'seat': 'A', 'frame': 10}, status=202)
    early_a = invoke(base, 'listen', {**session, 'seat': 'A', 'frame': 11}, status=202)
    expect('A waiting for B', waiting_a, {
        'status': 'waiting', 'frame': 10, 'reason': 'missing_sources', 'missing': ['B'],
    })
    expect('A cannot skip frame 10', early_a, {'status': 'waiting', 'frame': 10, 'reason': 'earlier_frame'})
    call('send', **session, **sample['late'])
    first_a = call('listen', **session, seat='A', frame=10)
    again_b = call('listen', **session, seat='B', frame=10)
    actual = {
        'B_first': first_b['value'], 'A_waiting_frame': waiting_a['frame'],
        'A_has_waiting_receipt': 'receipt_id' in waiting_a, 'A_after': first_a['value'],
        'B_replayed': first_b == again_b,
    }
    expected = {
        'B_first': 127, 'A_waiting_frame': 10, 'A_has_waiting_receipt': False,
        'A_after': 40, 'B_replayed': True,
    }
    expect('frame 10 results', actual, expected)
    expect('A source conclusions', first_a['sources'], [
        {'source': 'B', 'kind': 'sample', 'value': -30}, {'source': 'C', 'kind': 'sample', 'value': 70},
    ])
    expect('B source conclusions', first_b['sources'], [
        {'source': 'A', 'kind': 'sample', 'value': 80}, {'source': 'C', 'kind': 'sample', 'value': 70},
    ])

    finished = call('finish', **session)
    report = call('report', closeout_id=finished['closeout_id'])
    expect('thoroughly frozen deliveries', {
        seat: entry['deliveries'] for seat, entry in report['seats'].items()
    }, {'A': [first_a], 'B': [first_b], 'C': []})
    downstream_actual = {
        seat: {
            'values': [receipt['value'] for receipt in entry['deliveries']],
            'remaining': entry['coverage']['remaining'],
        }
        for seat, entry in report['seats'].items()
    }
    downstream_expected = {
        'A': {'values': [40], 'remaining': [{'first_frame': 11, 'last_frame': 11}]},
        'B': {'values': [127], 'remaining': [{'first_frame': 11, 'last_frame': 11}]},
        'C': {'values': [], 'remaining': [{'first_frame': 10, 'last_frame': 11}]},
    }
    expect('closeout coverage', downstream_actual, downstream_expected)
    print('POINTWISE_SCENARIO ' + json.dumps({
        'case_id': 'v4', 'input': sample, 'expected': expected, 'actual': actual,
        'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
        'code_paths': ['source/handoff.py', 'monitor/readiness.py', 'monitor/delivery.py', 'review/closeout.py'],
        'oracle': 'B hears A and C, 80 + 70 clamps once to 127. A awaits B, then -30 + 70 is 40. Only successful listens count in coverage.',
    }, ensure_ascii=False, separators=(',', ':')))


def main() -> int:
    try:
        path = Path(__file__).with_name('samples') / 'rehearsal.json'
        sample = json.loads(path.read_text(encoding='utf-8'))
        with TemporaryDirectory(prefix='yuqiao-demo-') as directory:
            with create_server(Path(directory) / 'demo.sqlite') as server:
                thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01})
                thread.start()
                try:
                    rehearse(f'http://127.0.0.1:{server.server_port}', sample)
                finally:
                    server.shutdown()
                    thread.join()
    except ScenarioMismatch as error:
        print(f'Business assertion failed: {error}', file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, sqlite3.Error, RuntimeError, DemoExecutionError) as error:
        print(f'Demo execution failed: {error}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
