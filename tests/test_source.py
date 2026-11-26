from tests.test_http import ApiCase


class SourceTests(ApiCase):
    def test_first_conclusion_wins(self):
        self.start(sources={'A': ['B'], 'B': [], 'C': []})
        self.assertEqual(self.listen('A', 10, 202)['missing'], ['B'])
        sealed = self.send('B', 10)
        self.assertEqual(sealed, {
            'status': 'sealed', 'session_id': 'class', 'source': 'B', 'frame': 10,
            'conclusion': {'kind': 'silence'},
        })
        self.assertEqual(self.send('B', 10), sealed)
        self.assertEqual(self.send('B', 10, 23, expected=409)['error'], 'conflict')
        self.assertEqual(self.send('B', 10), sealed)
        heard = self.listen('A', 10)
        self.assertEqual(heard['value'], 0)
        self.assertEqual(heard['sources'], [{'source': 'B', 'kind': 'silence'}])

    def test_zero_is_sample(self):
        self.start(sources={'A': ['B'], 'B': [], 'C': []})
        self.send('B', 10, 0)
        self.send('B', 10, expected=409)
        self.send('B', 11)
        self.assertEqual(self.listen('A', 10)['sources'], [{'source': 'B', 'kind': 'sample', 'value': 0}])
        self.assertEqual(self.listen('A', 11)['sources'], [{'source': 'B', 'kind': 'silence'}])

    def test_wrong_key(self):
        sources = {'A': ['B'], 'B': [], 'C': []}
        self.start(sources=sources)
        self.start(session='second', sources=sources)
        self.send('X', 10, 9, expected=404)
        self.send('B', 9, 9, expected=400)
        self.send('B', 12, 9, expected=400)
        self.send('B', True, 9, expected=400)
        self.send('B', 10, False, expected=400)
        self.send('B', 10, 9, session='second')
        self.send('B', 11, 5)
        self.assertEqual(self.listen('A', 10, 202)['missing'], ['B'])
        self.assertEqual(self.listen('A', 10, session='second')['value'], 9)
        self.send('B', 10, 4)
        self.assertEqual(self.listen('A', 10)['value'], 4)
        self.assertEqual(self.listen('A', 11)['value'], 5)
