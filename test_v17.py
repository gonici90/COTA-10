"""Offline regression tests. No provider token or remote calls required."""
import unittest
from datetime import date, timedelta
from unittest.mock import patch
from fastapi.testclient import TestClient

import server
import auto_data
import backtest_engine as bt
import backtest_pro_multimarket as replay
import football_independent_live as live
import market_engine as engine

DAY = date(2026, 8, 20)
PRICES = {'goal_line': {'closing': {'line': 1.5, 'over': 1.35, 'under': 3.2}},
          '1x2': {'opening': {'home': 2.2, 'draw': 3.1, 'away': 3.5}},
          'asian_handicap': {'closing': {'line': 0, 'home': 1.8, 'away': 2.1}},
          'btts': {'closing': {'yes': 1.8, 'no': 2.1}}}


def fixture(i, home='A', away='B'):
    return dict(id=100+i, league={'id': 8, 'name': 'Test'}, teams=dict(home=home, away=away),
                kickoff=(DAY + timedelta(days=i)).isoformat()+'T18:00:00Z',
                goals=dict(home=2, away=1), odds=PRICES)


def history():
    return [fixture(-i, 'B', 'A') if i%2 else fixture(-i) for i in range(1,13)]


def simulate():
    with patch.object(replay.wf, '_load', return_value=dict(end_day=DAY, matches=history()+[fixture(0)])):
        bt.JOBS['test'] = {}
        replay.run_job('test', 1, 1.35)
        job = bt.JOBS.pop('test')
        assert job['status']=='done', job
        return job['result']


class V17(unittest.TestCase):
    def setUp(self):
        live._HISTORY.clear()
        engine._ODDS_CACHE.clear()

    def test_order_and_leakage(self):
        rows = history()+[fixture(0),fixture(1),fixture(-1,'B','A'),fixture(-300),
                          dict(fixture(-2),id=600,league={'id':9})]
        with patch.object(auto_data,'_get',return_value=rows) as get:
            later, earlier, again = [engine.analyze_fixture(fixture(i)) for i in (2,0,0)]
            self.assertEqual(get.call_count,2)
            self.assertEqual(later['model_diagnostics']['history_matches'],14)
            self.assertEqual(earlier['model_diagnostics']['history_matches'],12)
            self.assertEqual(again,earlier)
            self.assertEqual(earlier,live.analyze(engine,fixture(0),history(),PRICES))

    def test_conflicting_duplicates_and_utc_cutoff(self):
        conflict = dict(fixture(-1), goals=dict(home=3, away=1))
        boundary = dict(fixture(-2), start_time="2026-08-19T23:10:00-03:00")
        rows = [fixture(-1), conflict, boundary]
        for order in (rows, rows[::-1]):
            self.assertEqual(live.eligible_history(engine, fixture(0), order), [])

    def test_confidence(self):
        rows = history()[:6]+[fixture(-i,'C','D') for i in range(7,100)]
        r = live.analyze(engine,fixture(0),rows,PRICES)
        self.assertEqual(r['confidence'],'medie')
        self.assertEqual(r['model_diagnostics']['home_sample'],6)

    def test_settlement(self):
        for line in (-1,-.75,-.5,-.25,0,.25,.5,.75,1,1.25):
            for above in (True,False):
                masses = [(0,.25),(1,.5),(2,.25)]
                p,w,r = live._settlement(masses,line,above)
                returns = [(bt._line_return(k,line,1.8,above),m) for k,m in masses]
                self.assertAlmostEqual(w*1.8+r,sum(v*m for v,m in returns))
                self.assertAlmostEqual(p,sum(m for v,m in returns if v>1))
        out=[]
        live._append(out,'AH Home 0',(.4,.4,.3),1.8,.5,'test')
        self.assertEqual(out[0]['ev'],2)
        self.assertEqual(out[0]['fair_odds'],1.75)

    def test_snapshot(self):
        self.assertFalse(replay.archived_prices({'odds':{'1x2':{'current':{'home':2}}}}))
        self.assertEqual(replay.archived_prices(fixture(0)),PRICES)

    @patch.object(engine, 'FOOTBALL_MIN', 0.53)
    def test_parity(self):
        result = simulate()
        row = live.analyze(engine,fixture(0),history(),PRICES)
        combo,_ = engine.build_combo([row],1.35)
        self.assertEqual(len(row['markets']),9)
        leg = result['daily'][0]['leg_results'][0]
        self.assertEqual(leg['selection'],combo['matches'][0]['selection'])
        self.assertEqual(leg['model_probability'],combo['matches'][0]['ticket_probability'])
        self.assertEqual(result['summary']['calibration']['leagues']['Test']['n'],1)

    @patch.object(auto_data, "plan", return_value={"plan":"pro","bulk":True})
    def test_api(self, mock_plan):
        client = TestClient(server.app)
        self.assertEqual(client.get('/health').json()['version'],'19.0')
        self.assertIn('Estimări și rezultate',client.get('/').text)
        fs = [fixture(0),fixture(1,'Z','B'),dict(fixture(2),odds={}),dict(fixture(3),kickoff='invalid')]
        def provider(path,params):
            return history() if path.startswith('/leagues') else {}
        with patch.object(engine,'_day_fixtures',return_value=fs),patch.object(auto_data,'_get',provider):
            result = client.get('/api/analyze?day=2026-08-20').json()
            self.assertEqual([result['analyzed'],result['insufficient_history'],
                              result['without_usable_odds'],len(result['analysis_errors'])],[1,1,1,1])


if __name__ == '__main__':
    unittest.main()
