import unittest
from unittest.mock import patch,Mock
from test_match_evidence import fixture
import football_independent_live as live
import market_engine as engine
import goals28

class Ticket28(unittest.TestCase):
    def test_quarter(self):
        p=[.2,.5,.7,.54]
        pos,win,refund=live.direct_probability('Under 3.25',p)
        self.assertAlmostEqual(pos,.70)
        self.assertAlmostEqual(win,.60)
        self.assertAlmostEqual(refund,.10)
        self.assertIsNone(live.direct_probability('Under 5.5',p))
        self.assertIsNone(live.direct_probability('Corners Over 2.5',p))
        self.assertAlmostEqual(live.direct_probability('NG',p),.46)

    def test_activation(self):
        import server_v4 as server
        rows=[fixture(i,'A','C',2,1) for i in range(12)]+[fixture(i,'D','B',0,1) for i in range(12)]
        def scan(*args):
            row=live.analyze(engine,fixture(13,'A','B'),rows,{'goal_line':dict(line=2.5,under=2.,over=2.)})
            return dict(ranking=[row])
        def run(flag):
            return server.analyze('2026-01-14','football',1,1.9,2.1,1,1,0.,0.,False,False,flag)
        model=Mock()
        model.estimate.return_value=[.2,.75,.86,.51]
        with patch.object(engine,'analyze_period',side_effect=scan),patch.object(goals28,'CURRENT',model):
            on=run(True)
            self.assertEqual(on['suggested_combo']['matches'][0]['ticket_probability'],75.)
            self.assertEqual(on['v28_ticket']['covered'],1)
            self.assertIsNone(live.ticket_model.get())
            off=run(False)
            self.assertNotEqual(off['suggested_combo']['matches'][0]['ticket_probability'],75.)
            model.estimate.return_value=None
            self.assertEqual(run(True)['suggested_combo'],off['suggested_combo'])
