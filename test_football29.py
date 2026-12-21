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

    def test_engine_and_filters(self):
        from unittest.mock import patch
        import server_v4 as server
        def scan(*args):
            row=live.analyze(engine,fixture(25,'A','B'),self.rows,dict(goal_line=dict(line=4.5,under=1.31,over=3.1)))
            self.assertTrue(row['model_diagnostics']['engine29'])
            self.assertEqual(len(row['markets']),2)
            self.assertTrue(all('league_pct' in p for p in row['markets']))
            return dict(ranking=[row])
        with patch.object(engine,'analyze_period',side_effect=scan),patch.object(live,'_independent_model',side_effect=AssertionError):
            data=server.analyze('2026-01-26','football',1,20,0,0,0,0,0,True,False,False,True)
            self.assertIsNone(data['suggested_combo'])
            self.assertIsNone(data['ranking'][0]['best_market'])
            self.assertFalse(new.active.get())

    def test_no_signal(self):
        picks=[dict(market='Under 3.5',model_fraction=.9,bookmaker_odds=1.3)]
        new.compare(picks,[[.9,0,0,0,.1]],live._settlement,live._handicap)
        self.assertFalse(engine.qualifies(picks[0]))
        self.assertTrue(picks[0]['informational'])

    def test_information_only(self):
        picks=[dict(market='Under 4.5',model_fraction=.9,bookmaker_odds=1.3),
               dict(market='Under 3.5',model_fraction=.8,bookmaker_odds=1.35)]
        new.compare(picks,[[.6,0,0,0,.1,.3]],live._settlement,live._handicap)
        self.assertFalse(engine.qualifies(picks[0]))
        self.assertTrue(engine.qualifies(picks[1]))
