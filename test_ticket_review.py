import unittest
from ticket_review import review

class Review(unittest.TestCase):
    def test_reconcile(self):
        f=dict(date='2026-10-10',league=dict(name='L'),home='A',away='B',goals=dict(home=1,away=0))
        leg=dict(match='A – B',league='L',score='1-0',selection='1',odds=2,model_probability=60,return_factor=2)
        d=dict(date=f['date'],legs=1,leg_results=[leg],profit=100,status='WIN',estimated_probability=60)
        result=review([d],[f])
        self.assertEqual(result['groups']['1X2']['hits'],1)
        self.assertFalse(any(v for k,v in result.items() if k.endswith('errors') or k=='unmatched'))
        self.assertEqual(review([d],[f,f])['unmatched'],1)
        leg.update(score='0-1',return_factor=0,model_probability=30)
        r=review([d],[f])
        for k in ('score_errors','settlement_errors','joint_errors','total_errors'):
            self.assertEqual(r[k],1)
