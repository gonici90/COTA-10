import unittest
from unittest.mock import patch
import stats24 as s
from test_model_v20 import season
from datetime import date,timedelta


class TestStats(unittest.TestCase):
    def test_features(self):
        for key in s.FIELDS:
            pair = dict(home=60,away=40) if key=='possession' else dict(home=2,away=1)
            self.assertGreater(s.signal(s.features(dict(statistics={key:pair}))),0)
        self.assertIsNone(s.signal(s.features(dict(stats=dict(xg={'home':None,'away':1})))))
        self.assertEqual(s.features(dict(stats=dict(xg={'home':0,'away':0})))['xg'],(0,0))

    def test_paired(self):
        rows = [s.compact(f) for f in season()]
        day = date(2024,3,1)
        pairs = s.evaluate(rows,day)
        self.assertTrue(pairs)
        self.assertTrue(all(x==y for _,x,y in pairs))
        for r in rows:
            r['stats']={'xg':(1.7,.3)}
        altered = s.evaluate(rows,day)
        self.assertEqual(len(altered),len(pairs))
        self.assertTrue(any(x!=y for _,x,y in altered))
        before=s.predict(rows,'2024-02-01','A','B')
        for r in rows:
            if r['day']>='2024-02-01':
                r.update(x=10,y=0,stats={})
        self.assertEqual(before,s.predict(rows,'2024-02-01','A','B'))

    def test_incremental(self):
        data={}
        day=date(2024,3,1)
        with patch.object(s.db,'load',lambda k,t:data.get(k)),patch.object(s.db,'save',lambda k,r:data.update({k:(0,r)})),patch.object(s,'fetch',return_value=[s.compact(season()[0])]) as fetch:
            first=s.sync(1,day)
            self.assertEqual(s.sync(1,day),first)
            self.assertEqual(fetch.call_count,1)
            self.assertEqual(fetch.call_args.args[2]-fetch.call_args.args[1],365*86400)
            self.assertEqual(s.sync(1,day+timedelta(days=1))['rows'],first['rows'])
            self.assertEqual(fetch.call_args.args[2]-fetch.call_args.args[1],4*86400)

    def test_incomplete(self):
        with patch.object(s.fd,'_get',return_value={'data':[]}):
            with self.assertRaises(ValueError):
                s.fetch(1,0,1)
