import unittest
from datetime import date,timedelta
from unittest.mock import patch
import stats24
import trial26 as t
from test_model_v20 import season


class Trial26Tests(unittest.TestCase):
    def setUp(self):
        self.rows=[stats24.compact(f) for f in season()]
        self.today=date(2024,3,1)
        self.data={'1':dict(rows=self.rows)}

    def samples(self):
        return t.examples(self.data,stats24.game,self.today)

    def test_past_only(self):
        rows,_=self.samples()
        for r in self.rows[-4:]:
            r.update(x=7,y=7,stats={'xg':[2.,3.]})
        changed,_=self.samples()
        self.assertEqual(t.json.dumps([r[3] for r in rows]),t.json.dumps([r[3] for r in changed]))
        self.assertEqual(t.predict(rows[:-4],rows[-4:]),t.predict(changed[:-4],changed[-4:]))
        with self.assertRaises(ValueError):
            t.predict(rows,rows[-4:])

    def test_predictions(self):
        samples,history=self.samples()
        rows=t.backtest(samples,self.today)
        self.assertTrue(rows)
        for day,lid,y,models in rows:
            for p in models:
                self.assertAlmostEqual(sum(p),1,places=5)
        score=t.metrics(rows)
        self.assertEqual(score['n'],len(rows))
        self.assertTrue(0<=score['v26'][1]<=2)
        self.assertEqual(t.metrics([]),{'n':0})

    def test_schedule(self):
        samples,history=self.samples()
        f=season()[0]
        f['kickoff_ts']+=60*86400
        with patch.object(t.time,'time',return_value=f['kickoff_ts']-120):
            self.assertEqual(len(t.scheduled([f],history,samples,self.today.isoformat())),1)
        with patch.object(t.time,'time',return_value=f['kickoff_ts']):
            self.assertEqual(t.scheduled([f],history,samples,self.today.isoformat()),[])

    def test_report(self):
        with patch.object(t,'forward',return_value=(2,{'n':0})),patch.object(t,'report',None):
            t.run([dict(id=1,name='<test>')],self.data,self.today,stats24.game)
            self.assertIn('&lt;test&gt;',t.page())
            self.assertIn('2 salvate',t.page())
