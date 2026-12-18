import unittest
from datetime import date
import forecast_audit as audit
import draw_report
import stats24
from test_model_v20 import season


class DrawTests(unittest.TestCase):
    def test_ranks_and_frequency(self):
        def row(p,y):
            return 1,[(None,None,None,None,p)]*4,y
        data=draw_report.summarize([row((.4,.3,.3),1),row((.32,.36,.32),0),row((.4,.2,.4),2)])
        self.assertEqual(data['total'],(3,.86,1))
        self.assertEqual(data['ranks'],[1,1,1])
        self.assertAlmostEqual(data['brier'],(.7**2+.36**2+.2**2)/3,places=6)
        self.assertEqual(draw_report.summarize([]),{})

    def test_consistency(self):
        rows=audit.replay([stats24.compact(f) for f in season()],date(2024,3,1),stats24.game)
        data=draw_report.summarize(rows)
        old=audit.summarize(rows)['outcomes']
        self.assertEqual(data['ranks'][0],old.get('pred1',0))
        self.assertEqual(data['total'][2],old.get('actual1',0))
        self.assertEqual(sum(b[1] for b in data['bins']),len(rows))
        self.assertIn('Probabilitatea de egal',draw_report.render(data))
