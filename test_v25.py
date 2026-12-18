from datetime import date
import unittest
from test_model_v20 import season
import goal_model_v25 as v
import forecast_audit as audit
import stats24


class Trial(unittest.TestCase):
    def test_symmetry(self):
        for x,y in ((.21,4.7),(1,1),(3,.6)):
            p=v.outcomes(x,y)
            self.assertAlmostEqual(sum(p),1)
            self.assertEqual(p,v.outcomes(y,x)[::-1])
        self.assertGreater(v.outcomes(.4,.4)[1],.5)

    def test_opponent(self):
        game=dict(h='A',a='B',x=1,y=0,stats={})
        normal,strong=v.League(),v.League()
        strong.concede['B']=-.4
        for league in (normal,strong):
            league.update_day([game])
        self.assertGreater(strong.attack['A'],normal.attack['A'])
        self.assertGreater(normal.offset[0],0)

    def test_cutoff(self):
        data=[stats24.compact(f) for f in season()]
        def run():
            return audit.replay(data,date(2024,7,1),stats24.game,180)
        old=run()
        self.assertTrue(old)
        self.assertTrue(all(120<age<=180 for age,_,_ in old))
        for r in data[-4:]:
            r.update(stats={'xg':[5,0]},x=5,y=0)
        self.assertEqual([s[4][4] for _,s,_ in old],[s[4][4] for _,s,_ in run()])
        result=v.summary(old,audit.interval)
        self.assertEqual(result['n'],len(old))
        self.assertEqual(result['v24']['hits'],audit.metrics(old)[3][0])
        self.assertIn('V25',v.render([('test',result)]))
