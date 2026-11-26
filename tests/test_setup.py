from tests.test_http import ApiCase, PARTS, SEATING, SOURCES


class SetupTests(ApiCase):
    def test_publish_and_open(self):
        score = self.publish()
        self.assertEqual(score['parts'], PARTS)
        self.assertEqual((score['first_frame'], score['last_frame']), (10, 11))
        checked = self.prepare(score=score)
        self.assertEqual(checked['status'], 'preparing')
        self.assertEqual(checked['soundcheck'], {
            'frame': 10, 'source_samples': {'A': 1, 'B': 2, 'C': 3},
            'values': {'A': 5, 'B': 4, 'C': 0},
        })
        opened = self.api('open', session_id='class')
        self.assertEqual(opened, {**checked, 'status': 'active'})
        self.assertEqual(opened['seating'], SEATING)
        self.assertEqual(opened['sources'], SOURCES)
        self.assertEqual(self.listen('A', 10, 202)['missing'], ['B', 'C'])

    def test_fixed_revision(self):
        first = self.publish()
        self.prepare(score=first)
        second = self.publish(20, 21)
        self.assertNotEqual(first['score_id'], second['score_id'])
        opened = self.api('open', session_id='class')
        self.assertEqual(opened['score_id'], first['score_id'])
        self.assertEqual((opened['first_frame'], opened['last_frame']), (10, 11))
        self.assertEqual(self.start(session='later', score=second)['first_frame'], 20)
        self.listen('A', 20, 400)

    def test_invalid_score(self):
        for parts, first, last in ((PARTS, 11, 10), (PARTS, True, 10), (PARTS, 10, 10.0),
                                   ([PARTS[0], PARTS[0]], 10, 11), ([], 10, 11)):
            with self.subTest(parts=parts, first=first, last=last):
                self.api('publish', 400, parts=parts, first_frame=first, last_frame=last)
        single = self.publish(10, 10)
        self.assertEqual(single['score_id'], 1)
        self.assertEqual(single['first_frame'], single['last_frame'])

    def test_unknown_source_rejected(self):
        checked = self.prepare()
        newer = self.publish(20, 21)
        invalid = self.api(
            'listen_plan', 400, session_id='class', score_id=newer['score_id'],
            seating={**SEATING, 'D': 'pulse'}, sources={**SOURCES, 'A': ['D', 'unknown'], 'D': []},
        )
        self.assertIn('unknown source', invalid['message'])
        self.assertEqual(self.api('open', session_id='class'), {**checked, 'status': 'active'})

    def test_self_source_and_fixed_plan(self):
        score = self.publish()
        self.api('listen_plan', 400, session_id='class', score_id=score['score_id'],
                 seating=SEATING, sources={**SOURCES, 'A': ['A']})
        self.api('open', 409, session_id='class')
        checked = self.prepare(score=score, sources={**SOURCES, 'A': ['B', 'C', 'B']})
        self.assertEqual(checked['sources']['A'], ['B', 'C'])
        self.api('open', session_id='class')
        self.api('listen_plan', 409, session_id='class', score_id=score['score_id'],
                 seating=SEATING, sources={**SOURCES, 'A': []})
        self.api('open', 409, session_id='class')
        self.assertEqual(self.listen('A', 10, 202)['missing'], ['B', 'C'])

    def test_not_ready_to_open(self):
        self.assertEqual(self.api('open', 409, session_id='class')['error'], 'conflict')
        self.assertEqual(self.start()['first_frame'], 10)
