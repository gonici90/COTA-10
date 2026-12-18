import unittest
from datetime import date,timedelta
from unittest.mock import patch
import archive26 as a
import trial26 as t


class ArchiveTests(unittest.TestCase):
    def test_partition(self):
        day=date(2026,12,18)
        p=(.5,.3,.2)
        samples=[((day-timedelta(days=i)).isoformat(),'1',0,(p,p,[])) for i in range(365,0,-1)]
        def predict(train,test):
            self.assertLess(train[-1][0],test[0][0])
            return [p]*len(test)
        with patch.object(t,'predict',predict):
            older=t.backtest(samples,day,range(370,180,-10))
            recent=t.backtest(samples,day)
        self.assertEqual(len(recent),180)
        self.assertEqual(older[-1][0],'2026-06-20')
        self.assertEqual(recent[0][0],'2026-06-21')
        r=a.summarize(older,recent,400,samples,t.metrics)
        self.assertEqual(r['short']+r['warmup']+r['total']['n'],400)
        self.assertEqual(r['paired']['accuracy'],[0.,0.])
        self.assertEqual(r['paired']['brier'],[0.,0.])
        self.assertIn('2026-06-20',a.render(r,lambda score:''))

    def test_disagreements(self):
        p,q=(.7,.2,.1),(.2,.7,.1)
        rows=[('2026-01-02','A',k,(p,p,q)) for k in (0,1,1,2)]
        self.assertEqual(a.compare(rows),dict(gains=2,losses=1,weeks=1))
