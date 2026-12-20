import unittest
from unittest.mock import patch
from datetime import date,timedelta
from random import Random

import goal_audit as ga


class GoalAuditTest(unittest.TestCase):
    def test_strict_day(self):
        day='2026-03-01'
        sample=(day,'1',[.2,.4,.7,.5],[1,1,1,1])
        learner,rows=ga.evaluate([sample]*30,day)
        for row in rows:
            self.assertAlmostEqual(row[3][2],.7)
        self.assertGreater(learner.predict('1',sample[2])[2],.7)

    def test_complements(self):
        self.assertEqual(ga.outcome(1,2),[0,0,1,1])
        self.assertEqual(ga.outcome(4,0),[0,0,0,0])
        self.assertEqual(ga.outcome(0,0),[1,1,1,0])
        self.assertEqual(ga.probabilities(dict(grid=[[0,0,0],[0,0,1],[0,0,0]])),[0,0,1,1])

    def test_monotonic(self):
        learner=ga.Calibrator()
        p=[.3,.55,.72,.44]
        for _ in range(500):
            learner.update('1',p,[0,0,0,1])
        q=learner.predict('1',p)
        self.assertTrue(0<q[0]<=q[1]<=q[2]<1)
        self.assertLess(q[2],p[2])

    def test_replay(self):
        today=date(2026,12,20)
        rng=Random(27)
        rows=[dict(day=str(today-timedelta(days=5*i)),h='A',a='B',x=rng.randrange(4),
                   y=rng.randrange(3),id=str(i),stats={}) for i in range(44,0,-1)]
        with patch.object(ga.db,'_query',return_value=None):
            examples,hist=ga.replay('10',rows,today)
        _,scored=ga.evaluate(examples,'2026-10-21')
        self.assertEqual(len(scored),12)
        self.assertEqual(ga.stats(scored,2,2)['n'],12)
        self.assertIn('Sub 3,5',ga.render(scored,{'10':'Liga'},0,[],'2026-10-21',today,12))

    def test_reference_bins(self):
        day='2026-03-01'
        sample=(day,'1',[.2,.4,.73,.5],None,[0,0,1,1])
        bins=ga.reference_bins([sample]*3)
        row=dict(comparisons=[dict(name='Under 3.5',pct=79),dict(name='Over 3.5',pct=27)])
        with patch.object(ga,'CURRENT',(day,{'1'},bins)):
            ga.annotate(row,'1','2026-02-28')
            self.assertNotIn('reference_bin',row['comparisons'][0])
            ga.annotate(row,'1',day)
            self.assertEqual([x['reference_bin']['hits'] for x in row['comparisons']],[3,0])
