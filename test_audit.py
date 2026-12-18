import unittest
from datetime import date
import forecast_audit as audit
import stats24
from test_model_v20 import season


class AuditTests(unittest.TestCase):
    def test_equivalence_and_cutoff(self):
        rows=[stats24.compact(f) for f in season()]
        for r in rows:
            r['stats']={'xg':(1.7,.3)}
        end=date(2024,3,1)
        replay=audit.replay(rows,end,stats24.game)
        self.assertEqual([(age,s[0][:2],s[3][:2]) for age,s,_ in replay],
                         stats24.evaluate(rows,end))
        self.assertEqual(audit.metrics(replay)[:2],audit.metrics(replay)[2:])
        self.assertEqual(sum(r[1] for r in audit.summarize(replay)['bins']),len(replay))
        for r in rows[-4:]:
            r['stats']={}
        self.assertEqual(replay,audit.replay(rows,end,stats24.game))
        self.assertTrue(all(age>60 for age,_,_ in audit.replay(rows,date(2024,4,30),stats24.game)))

    def test_no_stats(self):
        rows=[stats24.compact(f) for f in season()]
        sample=audit.replay(rows,date(2024,3,1),stats24.game)
        self.assertEqual(audit.interval(sample),[[0,0],[0,0]])
        self.assertEqual(audit.summarize([])['bins'],[])
