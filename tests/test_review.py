from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from tests.test_http import ApiCase, request, running_api


class ReviewTests(ApiCase):
    def test_close_and_reopen(self):
        self.start()
        self.send('A', 10, 80)
        self.send('C', 10, 70)
        delivered_b = self.listen('B', 10)
        self.send('B', 10, -30)
        delivered_a = self.listen('A', 10)
        self.send('B', 11)
        self.send('C', 11, 9)
        closeout = self.api('finish', session_id='class')['closeout_id']
        before = self.api('report', closeout_id=closeout)
        self.server.__exit__(None, None, None)

        with running_api(self.database) as reopened:
            self.base = reopened
            self.assertEqual(self.listen('A', 10), delivered_a)
            self.assertEqual(self.listen('B', 10), delivered_b)
            self.send('B', 10, -30, expected=409)
            self.send('A', 11, 1, expected=409)
            self.listen('A', 11, 409)
            self.listen('C', 10, 409)
            self.api('finish', 409, session_id='class')
            self.assertEqual(self.api('report', closeout_id=closeout), before)
            for seat, original, value in (('A', delivered_a, 40), ('B', delivered_b, 127)):
                result = self.api('report', closeout_id=closeout, seat=seat)['seats']
                self.assertEqual(set(result), {seat})
                self.assertEqual(result[seat]['deliveries'], [original])
                self.assertEqual(result[seat]['deliveries'][0]['value'], value)
                self.assertEqual(result[seat]['coverage'], {
                    'delivered_count': 1, 'delivered_through': 10,
                    'remaining': [{'first_frame': 11, 'last_frame': 11}],
                })
            self.assertEqual(before['seats']['C'], {
                'deliveries': [],
                'coverage': {'delivered_count': 0, 'delivered_through': None,
                             'remaining': [{'first_frame': 10, 'last_frame': 11}]},
            })
            self.api('report', 404, closeout_id=closeout, seat='X')
            self.api('report', 404, closeout_id=closeout + 1)

    def test_finish_before_open(self):
        self.prepare()
        self.api('finish', 409, session_id='class')
        self.api('report', 404, closeout_id=1)
        self.api('open', session_id='class')
        self.assertEqual(self.api('finish', session_id='class')['closeout_id'], 1)

    def test_serial_finish_and_listen(self):
        self.start(sources={'A': ['C'], 'B': [], 'C': []})
        self.send('C', 10, 2)
        self.send('C', 11, 7)
        first = self.listen('A', 10)
        gate = Barrier(2, timeout=5)

        def compete(route, **kwargs):
            gate.wait()
            return request(self.base, route, {'session_id': 'class', **kwargs})

        with ThreadPoolExecutor(max_workers=2) as workers:
            listening = workers.submit(compete, 'listen', seat='A', frame=11)
            finishing = workers.submit(compete, 'finish')
            listen_status, listened = listening.result(timeout=12)
            finish_status, finished = finishing.result(timeout=12)
        self.assertEqual(finish_status, 200, finished)
        self.assertIn(listen_status, (200, 409), listened)
        report = self.api('report', closeout_id=finished['closeout_id'])
        if listen_status == 200:
            self.assertEqual(listened['value'], 7)
            self.assertEqual(self.listen('A', 11), listened)
            expected = [first, listened]
        else:
            self.assertEqual(listened['error'], 'conflict')
            self.listen('A', 11, 409)
            expected = [first]
        self.assertEqual(report['seats']['A']['deliveries'], expected)
