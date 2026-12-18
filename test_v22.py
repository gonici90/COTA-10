import unittest
from test_model_v20 import season
import backtest_pro_multimarket as replay
import forecast_comparison as fc
import market_engine as engine
import football_independent_live as live

class TestComparison(unittest.TestCase):
    def test_choice_changes_before_settlement(self):
        markets=[]
        live._append(markets,'1',.50,2.,.30,'test')
        live._append(markets,'2',.46,2.,.43,'test')
        rows=[dict(fixture_id=1,home='A',away='B',kickoff='x',model_diagnostics={},markets=markets)]
        def pick(xs):
            return engine.build_combo(xs,2)[0]['matches'][0]['selection']
        self.assertEqual(pick(fc.alternative(rows,{})),'2')
        self.assertEqual(pick(rows),'1')

    def test_prices_with_refunds(self):
        markets=[]
        live._append(markets,'Over 2',(.4,.4,.2),2.,.5,'test')
        self.assertAlmostEqual(markets[0]['reference_positive'],.4)

    def test_day_scores_cannot_change_selections(self):
        data=season()
        day=replay.wf._day(data[-1])
        def choices(history):
            record=replay.replay_day(day,history[-4:],{'1':history},10)
            return [(x['match'],x['selection']) for x in record['candidate']['leg_results']]
        first=choices(data)
        self.assertTrue(first)
        self.assertEqual(first,choices(data[:-4]+[dict(f,goals=dict(home=7,away=0)) for f in data[-4:]]))
