import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from guard_lab import relaying, running_api
from tests.test_http import PARTS, request


SESSION = 'evening'
SEATING = {'X': 'lead', 'B': 'harmony', 'C': 'pulse', 'Y': 'pulse'}
SOURCES = {'X': ['B', 'C'], 'B': [], 'C': [], 'Y': ['B']}


def api(base, route, expected=200, **body):
    status, result = request(base, route, body)
    if status != expected:
        raise AssertionError(f'{route}: expected {expected}, received {status}: {result}')
    return result


class GuardCase(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory(prefix='yuqiao-guard-'))
        self.center_db = Path(directory) / 'center.sqlite'
        self.portable_db = Path(directory) / 'portable.sqlite'
        self.link = self.enterContext(relaying())
        self.portable = self.enterContext(running_api(self.portable_db, '--portable'))
        self.center = self.enterContext(running_api(self.center_db, '--portable-url', self.link.url))
        self.link.route_to(self.portable)

    def prepare(self):
        parts = PARTS
        score = api(self.center, 'publish', parts=parts, first_frame=10, last_frame=11)
        api(self.center, 'listen_plan', session_id=SESSION, score_id=score['score_id'],
            seating=SEATING, sources=SOURCES)
        api(self.center, 'open', session_id=SESSION)
        portable_score = api(self.portable, 'publish', parts=parts, first_frame=10, last_frame=11)
        api(self.portable, 'listen_plan', session_id=SESSION, score_id=portable_score['score_id'],
            seating=SEATING, sources=SOURCES)
        api(self.portable, 'open', session_id=SESSION)

    def guard(self, seat='X', source='B', frame=10, lower=60, upper=90):
        return api(self.center, 'guard_start', session_id=SESSION, seat=seat, source=source,
                   frame=frame, lower=lower, upper=upper)

    def send_c(self, value=70):
        return api(self.center, 'send', session_id=SESSION, source='C', frame=10,
                   conclusion={'kind': 'sample', 'value': value})


class DisconnectedLeadTests(GuardCase):
    def test_lead_then_capture_and_reconnect(self):
        self.prepare()
        self.guard()
        self.send_c()
        self.assertEqual(api(self.center, 'listen', 202, session_id=SESSION, seat='Y', frame=10), {
            'status': 'waiting', 'frame': 10, 'reason': 'missing_sources', 'missing': ['B'],
        })
        lead = api(self.center, 'listen', session_id=SESSION, seat='X', frame=10)
        self.assertEqual(lead['value'], 127)
        self.assertEqual(lead['sources'], [
            {'source': 'B', 'kind': 'range', 'lower': 60, 'upper': 90},
            {'source': 'C', 'kind': 'sample', 'value': 70},
        ])
        self.assertGreater(lead['receipt_id'], 0)

        self.link.route_to(None)
        captured = api(self.portable, 'capture', session_id=SESSION, source='B', frame=10, value=60)
        self.assertEqual(captured, {
            'status': 'sealed', 'session_id': SESSION, 'source': 'B', 'frame': 10,
            'conclusion': {'kind': 'sample', 'value': 60},
        })
        api(self.center, 'send', 409, session_id=SESSION, source='B', frame=10,
            conclusion={'kind': 'sample', 'value': 60})
        self.link.route_to(self.portable)
        synced = api(self.center, 'guard_sync', session_id=SESSION)
        self.assertEqual(synced['conclusion'], {'kind': 'sample', 'value': 60})
        self.assertEqual(api(self.center, 'guard_sync', session_id=SESSION), synced)

        heard_y = api(self.center, 'listen', session_id=SESSION, seat='Y', frame=10)
        self.assertEqual(heard_y['value'], 60)
        self.assertEqual(heard_y['sources'], [{'source': 'B', 'kind': 'sample', 'value': 60}])
        self.assertEqual(api(self.center, 'listen', session_id=SESSION, seat='X', frame=10), lead)

        finished = api(self.center, 'finish', session_id=SESSION)
        report = api(self.center, 'report', closeout_id=finished['closeout_id'])
        self.assertEqual(report['seats']['X']['deliveries'], [lead])
        self.assertEqual(report['seats']['Y']['deliveries'], [heard_y])

    def test_unprovable_listen_waits_without_receipt(self):
        self.prepare()
        self.guard(lower=0, upper=20)
        self.send_c(-100)
        waiting = api(self.center, 'listen', 202, session_id=SESSION, seat='X', frame=10)
        self.assertEqual(waiting, {
            'status': 'waiting', 'frame': 10, 'reason': 'missing_sources', 'missing': ['B'],
        })
        self.assertNotIn('receipt_id', waiting)
        api(self.portable, 'capture', session_id=SESSION, source='B', frame=10, value=5)
        api(self.center, 'guard_sync', session_id=SESSION)
        self.assertEqual(api(self.center, 'listen', session_id=SESSION, seat='X', frame=10)['value'], -95)

    def test_other_sources_must_be_formal(self):
        self.prepare()
        self.guard()
        waiting = api(self.center, 'listen', 202, session_id=SESSION, seat='X', frame=10)
        self.assertEqual(waiting['missing'], ['C'])
        self.send_c()
        self.assertEqual(api(self.center, 'listen', session_id=SESSION, seat='X', frame=10)['value'], 127)


class RelaxationTests(GuardCase):
    def test_lead_then_relaxation_that_keeps_result(self):
        self.prepare()
        self.guard()
        self.send_c()
        lead = api(self.center, 'listen', session_id=SESSION, seat='X', frame=10)
        self.assertEqual(lead['value'], 127)
        api(self.center, 'guard_change', 409, session_id=SESSION, request_id='w50', lower=50, upper=90)
        api(self.portable, 'capture', 409, session_id=SESSION, source='B', frame=10, value=50)
        applied = api(self.center, 'guard_change', session_id=SESSION, request_id='w57', lower=57, upper=90)
        self.assertEqual(applied, {'status': 'confirmed', 'session_id': SESSION,
                                   'request_id': 'w57', 'lower': 57, 'upper': 90})
        captured = api(self.portable, 'capture', session_id=SESSION, source='B', frame=10, value=57)
        self.assertEqual(captured['conclusion'], {'kind': 'sample', 'value': 57})
        self.assertEqual(api(self.center, 'listen', session_id=SESSION, seat='X', frame=10), lead)
        api(self.center, 'guard_change', 409, session_id=SESSION, request_id='w2', lower=56, upper=90)

    def test_sealed_capture_blocks_relaxation(self):
        self.prepare()
        self.guard()
        api(self.portable, 'capture', session_id=SESSION, source='B', frame=10, value=60)
        api(self.center, 'guard_change', 409, session_id=SESSION, request_id='w57', lower=57, upper=90)
        api(self.center, 'guard_change', 409, session_id=SESSION, request_id='w57', lower=57, upper=90)

    def test_relaxation_needs_a_real_extension(self):
        self.prepare()
        self.guard()
        api(self.center, 'guard_change', 409, session_id=SESSION, request_id='same', lower=60, upper=90)
        api(self.center, 'guard_change', 409, session_id=SESSION, request_id='inside', lower=61, upper=89)
        api(self.center, 'guard_change', 409, session_id=SESSION, request_id='other', lower=55, upper=80)

    def test_one_success_per_rehearsal_and_bound_request(self):
        self.prepare()
        self.guard()
        first = api(self.center, 'guard_change', session_id=SESSION, request_id='w50', lower=50, upper=90)
        self.assertEqual(first['lower'], 50)
        api(self.center, 'guard_change', 409, session_id=SESSION, request_id='w50', lower=51, upper=90)
        api(self.center, 'guard_change', 409, session_id=SESSION, request_id='w49', lower=49, upper=90)

    def test_rejected_request_does_not_use_the_slot(self):
        self.prepare()
        self.guard()
        self.send_c()
        api(self.center, 'listen', session_id=SESSION, seat='X', frame=10)
        api(self.center, 'guard_change', 409, session_id=SESSION, request_id='w50', lower=50, upper=90)
        second = api(self.center, 'guard_change', session_id=SESSION, request_id='w57', lower=57, upper=90)
        self.assertEqual(second['request_id'], 'w57')


class LostReplyTests(GuardCase):
    def test_applied_relaxation_with_lost_answer(self):
        self.prepare()
        self.guard()
        self.send_c()
        gate = self.link.arm('after', lambda exchange: exchange[1] == '/guard_range', lose=True)
        with _running(self.client_change, 'w50', 50, 90) as pending:
            observation = gate.wait()
            self.assertEqual(observation[3][0], 200)
            gate.resume()
            pending.result(timeout=10)
        self.link.route_to(None)
        self.assertEqual(api(self.center, 'listen', 202, session_id=SESSION, seat='X', frame=10), {
            'status': 'waiting', 'frame': 10, 'reason': 'missing_sources', 'missing': ['B'],
        })
        captured = api(self.portable, 'capture', session_id=SESSION, source='B', frame=10, value=50)
        self.assertEqual(captured['conclusion'], {'kind': 'sample', 'value': 50})
        self.link.route_to(self.portable)
        resumed = api(self.center, 'guard_change', session_id=SESSION, request_id='w50', lower=50, upper=90)
        self.assertEqual(resumed, {'status': 'confirmed', 'session_id': SESSION,
                                   'request_id': 'w50', 'lower': 50, 'upper': 90})
        api(self.center, 'guard_sync', session_id=SESSION)
        lead = api(self.center, 'listen', session_id=SESSION, seat='X', frame=10)
        self.assertEqual(lead['value'], 120)
        self.assertEqual(lead['sources'], [
            {'source': 'B', 'kind': 'sample', 'value': 50},
            {'source': 'C', 'kind': 'sample', 'value': 70},
        ])
        api(self.center, 'guard_change', 409, session_id=SESSION, request_id='w50', lower=52, upper=90)

    def client_change(self, request_id, lower, upper):
        try:
            # The reply is dropped by the relay, so the call fails after the
            # portable console already took the range.
            request(self.center, 'guard_change', {'session_id': SESSION, 'request_id': request_id,
                                                  'lower': lower, 'upper': upper})
        except Exception:
            pass

    def test_pending_relaxation_is_not_a_lead_shortcut(self):
        self.prepare()
        self.guard()
        self.send_c()
        self.link.route_to(None)
        api(self.center, 'guard_change', 202, session_id=SESSION, request_id='w50', lower=50, upper=90)
        self.link.route_to(self.portable)
        waiting = api(self.center, 'listen', 202, session_id=SESSION, seat='X', frame=10)
        self.assertNotIn('receipt_id', waiting)
        self.assertEqual(api(self.center, 'guard_change', session_id=SESSION,
                             request_id='w50', lower=50, upper=90)['request_id'], 'w50')
        captured = api(self.portable, 'capture', session_id=SESSION, source='B', frame=10, value=50)
        self.assertEqual(captured['conclusion'], {'kind': 'sample', 'value': 50})
        api(self.center, 'guard_sync', session_id=SESSION)
        self.assertEqual(api(self.center, 'listen', session_id=SESSION, seat='X', frame=10)['value'], 120)


class _running:
    """Start a client call in a worker thread and expose its future."""

    def __init__(self, function, *arguments):
        from concurrent.futures import ThreadPoolExecutor

        self.executor = ThreadPoolExecutor(max_workers=1)
        self.future = self.executor.submit(function, *arguments)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        try:
            self.future.result(timeout=10)
        except Exception:
            pass
        self.executor.shutdown(wait=True)

    def result(self, timeout=10):
        return self.future.result(timeout=timeout)


class RestartTests(unittest.TestCase):
    def test_restart_keeps_guarantee_and_reopens_link(self):
        with TemporaryDirectory(prefix='yuqiao-guard-restart-') as directory:
            center_db = Path(directory) / 'center.sqlite'
            portable_db = Path(directory) / 'portable.sqlite'
            with relaying() as link, running_api(portable_db, '--portable') as portable:
                link.route_to(portable)
                with running_api(center_db, '--portable-url', link.url) as center:
                    score = api(center, 'publish', parts=PARTS, first_frame=10, last_frame=11)
                    api(center, 'listen_plan', session_id=SESSION, score_id=score['score_id'],
                        seating=SEATING, sources=SOURCES)
                    api(center, 'open', session_id=SESSION)
                    api(center, 'send', session_id=SESSION, source='C', frame=10,
                        conclusion={'kind': 'sample', 'value': 70})
                    started = api(center, 'guard_start', session_id=SESSION, seat='X', source='B',
                                  frame=10, lower=60, upper=90)
                with running_api(center_db) as center:
                    self.assertEqual(api(center, 'guard_start', session_id=SESSION, seat='X',
                                         source='B', frame=10, lower=60, upper=90), started)
                    api(center, 'guard_start', 409, session_id=SESSION, seat='X', source='B',
                        frame=10, lower=61, upper=90)
                    api(portable, 'capture', session_id=SESSION, source='B', frame=10, value=60)
                    self.assertEqual(api(center, 'guard_sync', session_id=SESSION)['conclusion'],
                                     {'kind': 'sample', 'value': 60})
                    delivered = api(center, 'listen', session_id=SESSION, seat='X', frame=10)
                    self.assertEqual(delivered['value'], 127)
                    finished = api(center, 'finish', session_id=SESSION)
                    report = api(center, 'report', closeout_id=finished['closeout_id'], seat='X')
                    self.assertEqual(report['seats']['X']['deliveries'][0]['sources'], [
                        {'source': 'B', 'kind': 'sample', 'value': 60},
                        {'source': 'C', 'kind': 'sample', 'value': 70},
                    ])


class ValidationTests(GuardCase):
    def test_guard_start_errors(self):
        self.prepare()
        api(self.center, 'guard_start', 400, session_id=SESSION, seat='X', source='B',
            frame=10, lower=90, upper=60)
        api(self.center, 'guard_start', 400, session_id=SESSION, seat='X', source='B',
            frame=9, lower=60, upper=90)
        api(self.center, 'guard_start', 400, session_id=SESSION, seat='Y', source='C',
            frame=10, lower=60, upper=90)
        api(self.center, 'guard_start', 400, session_id=SESSION, seat='B', source='X',
            frame=10, lower=60, upper=90)
        api(self.center, 'guard_start', 404, session_id='missing', seat='X', source='B',
            frame=10, lower=60, upper=90)
        api(self.center, 'guard_start', 404, session_id=SESSION, seat='Z', source='B',
            frame=10, lower=60, upper=90)
        api(self.center, 'guard_change', 400, session_id=SESSION, request_id='', lower=50, upper=90)
        api(self.center, 'guard_change', 404, session_id='missing', request_id='w', lower=50, upper=90)
        api(self.center, 'guard_change', 409, session_id=SESSION, request_id='w', lower=50, upper=90)

    def test_capture_range(self):
        self.prepare()
        self.guard()
        api(self.portable, 'capture', 409, session_id=SESSION, source='B', frame=10, value=59)
        api(self.portable, 'capture', 409, session_id=SESSION, source='B', frame=10, value=91)
        api(self.portable, 'capture', 400, session_id=SESSION, source='B', frame=10, value=True)
        api(self.portable, 'capture', 404, session_id=SESSION, source='Z', frame=10, value=60)
        api(self.portable, 'capture', 409, session_id=SESSION, source='C', frame=10, value=60)
        self.assertEqual(api(self.portable, 'capture', session_id=SESSION, source='B',
                             frame=10, value=60)['conclusion'], {'kind': 'sample', 'value': 60})
        self.assertEqual(api(self.portable, 'capture', session_id=SESSION, source='B',
                             frame=10, value=60)['conclusion'], {'kind': 'sample', 'value': 60})
        api(self.portable, 'capture', 409, session_id=SESSION, source='B', frame=10, value=61)

    def test_formal_conclusion_blocks_guard(self):
        self.prepare()
        api(self.center, 'send', session_id=SESSION, source='B', frame=10,
            conclusion={'kind': 'sample', 'value': 5})
        api(self.center, 'guard_start', 409, session_id=SESSION, seat='X', source='B',
            frame=10, lower=60, upper=90)

    def test_guard_requires_active_session(self):
        score = api(self.center, 'publish', parts=PARTS, first_frame=10, last_frame=11)
        api(self.center, 'listen_plan', session_id=SESSION, score_id=score['score_id'],
            seating=SEATING, sources=SOURCES)
        api(self.center, 'guard_start', 409, session_id=SESSION, seat='X', source='B',
            frame=10, lower=60, upper=90)

    def test_closed_session_stops_new_guards(self):
        self.prepare()
        self.guard()
        api(self.center, 'finish', session_id=SESSION)
        self.assertEqual(api(self.center, 'guard_start', session_id=SESSION, seat='X', source='B',
                             frame=10, lower=60, upper=90)['status'], 'confirmed')
        api(self.center, 'guard_start', 409, session_id=SESSION, seat='X', source='B',
            frame=10, lower=61, upper=91)
        api(self.center, 'guard_change', 409, session_id=SESSION, request_id='w50', lower=50, upper=90)
        api(self.center, 'listen', 409, session_id=SESSION, seat='X', frame=10)
        api(self.portable, 'capture', session_id=SESSION, source='B', frame=10, value=60)
        api(self.center, 'guard_sync', 202, session_id=SESSION)


class OrdinarySessionTests(GuardCase):
    def test_session_without_guarantee_is_unchanged(self):
        self.prepare()
        self.send_c()
        waiting = api(self.center, 'listen', 202, session_id=SESSION, seat='X', frame=10)
        self.assertEqual(waiting['missing'], ['B'])
        api(self.center, 'guard_sync', 202, session_id=SESSION)
        status, result = request(self.center, 'guard_change', {
            'session_id': SESSION, 'request_id': 'w', 'lower': 50, 'upper': 90,
        })
        self.assertEqual(status, 409)
        self.assertEqual(result['error'], 'conflict')


class RequestBindingTests(GuardCase):
    def test_rejected_request_stays_rejected_on_replay(self):
        self.prepare()
        self.guard()
        self.send_c()
        api(self.center, 'listen', session_id=SESSION, seat='X', frame=10)
        api(self.center, 'guard_change', 409, session_id=SESSION, request_id='w50', lower=50, upper=90)
        reused = api(self.center, 'guard_change', 409, session_id=SESSION,
                     request_id='w50', lower=50, upper=90)
        self.assertEqual(reused['error'], 'conflict')

    def test_pending_request_resumes_when_the_link_returns(self):
        self.prepare()
        self.guard()
        self.send_c()
        self.link.route_to(None)
        api(self.center, 'guard_change', 202, session_id=SESSION, request_id='w50', lower=50, upper=90)
        self.link.route_to(self.portable)
        resumed = api(self.center, 'guard_change', session_id=SESSION,
                      request_id='w50', lower=50, upper=90)
        self.assertEqual(resumed['lower'], 50)
