import unittest
from unittest.mock import Mock
import prospective26 as audit
from trial26 import metrics


class CheckpointTests(unittest.TestCase):
    def test_partial_and_full(self):
        for n in (0,37,299,300,320):
            rows=[('2026-12-19','1',i%3,[[.5,.3,.2],[.4,.4,.2],[.2,.7,.1]]) for i in range(min(n,300))]
            db=Mock()
            db._query.return_value=(n+4,n,rows)
            live=audit.read(db,metrics)
            self.assertEqual(live[1]['n'],len(rows))
            html=audit.render(live,lambda _: '')
            self.assertIn('4 fără rezultat',html)
            self.assertEqual('Evaluare la 300' in html,n>=300)
            if n==300:
                self.assertEqual(live[1]['calibration']['V26'],[(70,300,70.,33.33)])
                self.assertEqual(live[1]['v24'][0],100)

    def test_incomplete(self):
        db=Mock()
        db._query.return_value=(310,300,[])
        with self.assertRaises(ValueError):
            audit.read(db,metrics)
