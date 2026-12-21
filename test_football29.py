from datetime import date,timedelta
import unittest
import football29 as new
from test_match_evidence import fixture
import football_independent_live as live
import market_engine as engine
import fixture_review as review

class V29Test(unittest.TestCase):
    def setUp(self):
        self.rows=[fixture(i,'A','C',i%4,1) for i in range(24)]+[fixture(i,'D','B',1,i%3) for i in range(24)]
        self.games=sorted(review.packet(f) for f in self.rows)
        self.day='2026-01-26'

    def test_grid(self):
        m,d=new.estimate(self.games,self.day,'A','B')
        self.assertAlmostEqual(sum(map(sum,m['grid'])),1)
        self.assertAlmostEqual(sum(review.rates(m['grid'])[:3]),1)
        self.assertTrue(all(v>=0 for r in m['grid'] for v in r))
        self.assertIsNone(new.estimate(self.games,self.day,'A','Unknown')[0])
        later=self.games+[review.packet(fixture(25,'A','B',9,0))]
        self.assertEqual((m,d),new.estimate(later,self.day,'A','B'))

    def test_audit(self):
        import goal_audit as ga
        f=fixture(25,'A','B',3,2)
        html=new.audit([(self.day,'1',[.2,.4,.7,.5],ga.outcome(3,2),f['id'])],{'1':self.rows+[f]},date(2026,1,27))
        self.assertIn('Sub/peste 4,5',html)
        self.assertIn('0/1',html)
