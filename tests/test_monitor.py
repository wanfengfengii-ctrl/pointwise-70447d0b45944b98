from tests.test_http import ApiCase, SEATING


class MonitorTests(ApiCase):
    def test_signed_sum(self):
        self.start(
            seating={**SEATING, 'D': 'pulse'},
            sources={'A': ['B', 'C', 'D'], 'B': [], 'C': [], 'D': []},
        )
        samples = {'B': 100, 'C': 80, 'D': -70}
        for frame, arrival in ((10, 'BCD'), (11, 'DCB')):
            for source in arrival:
                self.send(source, frame, samples[source])
            receipt = self.listen('A', frame)
            self.assertEqual(receipt['value'], 110)
            self.assertEqual(receipt['sources'], [
                {'source': 'B', 'kind': 'sample', 'value': 100},
                {'source': 'C', 'kind': 'sample', 'value': 80},
                {'source': 'D', 'kind': 'sample', 'value': -70},
            ])
            self.assertEqual(self.listen('A', frame), receipt)

    def test_signed_clamp_and_wide_integer_cancellation(self):
        first = 10**30
        self.start(score=self.publish(first, first + 1))
        self.send('B', first, 10**80)
        self.send('C', first, -10**80 + 23)
        self.assertEqual(self.listen('A', first)['value'], 23)
        self.send('B', first + 1, -100)
        self.send('C', first + 1, -70)
        self.assertEqual(self.listen('A', first + 1)['value'], -128)

    def test_seat_relative_readiness(self):
        self.start()
        self.send('A', 10, 80)
        self.send('C', 10, 70)
        first_b = self.listen('B', 10)
        self.assertEqual(first_b['value'], 127)
        self.assertGreater(first_b['receipt_id'], 0)
        self.assertEqual(first_b['sources'], [
            {'source': 'A', 'kind': 'sample', 'value': 80}, {'source': 'C', 'kind': 'sample', 'value': 70},
        ])
        waiting = self.listen('A', 10, 202)
        self.assertEqual(waiting, {'status': 'waiting', 'frame': 10, 'reason': 'missing_sources', 'missing': ['B']})
        self.send('B', 10, -30)
        first_a = self.listen('A', 10)
        self.assertEqual(first_a['value'], 40)
        self.assertEqual(first_a['sources'], [
            {'source': 'B', 'kind': 'sample', 'value': -30}, {'source': 'C', 'kind': 'sample', 'value': 70},
        ])
        self.assertNotEqual(first_a['receipt_id'], first_b['receipt_id'])
        self.assertEqual(self.listen('B', 10), first_b)

    def test_missing_predecessor(self):
        self.start()
        self.send('A', 10, 80)
        self.send('C', 10, 70)
        self.send('A', 11, 5)
        self.send('B', 11, 3)
        self.send('C', 11, 1)
        self.assertEqual(self.listen('A', 11, 202), {'status': 'waiting', 'frame': 10, 'reason': 'earlier_frame'})
        self.assertEqual(self.listen('A', 10, 202)['missing'], ['B'])
        self.assertEqual(self.listen('B', 10)['value'], 127)
        self.assertEqual(self.listen('B', 11)['value'], 6)
        self.send('B', 10)
        self.assertEqual(self.listen('A', 11, 202)['frame'], 10)
        a10 = self.listen('A', 10)
        a11 = self.listen('A', 11)
        self.assertEqual((a10['value'], a11['value']), (70, 4))
        self.assertEqual(a10['sources'], [
            {'source': 'B', 'kind': 'silence'}, {'source': 'C', 'kind': 'sample', 'value': 70},
        ])
        self.assertLess(a10['receipt_id'], a11['receipt_id'])
        finished = self.api('finish', session_id='class')
        actual = self.api('report', closeout_id=finished['closeout_id'], seat='A')['seats']['A']
        self.assertEqual(actual['deliveries'], [a10, a11])
        self.assertEqual(actual['coverage'], {'delivered_count': 2, 'delivered_through': 11, 'remaining': []})

    def test_empty_listening_plan(self):
        self.start()
        self.assertEqual(self.listen('C', 11, 202), {'status': 'waiting', 'frame': 10, 'reason': 'earlier_frame'})
        first = self.listen('C', 10)
        second = self.listen('C', 11)
        for frame, receipt in ((10, first), (11, second)):
            self.assertEqual((receipt['frame'], receipt['value'], receipt['sources']), (frame, 0, []))
            self.assertEqual(self.listen('C', frame), receipt)
        self.assertNotEqual(first['receipt_id'], second['receipt_id'])
