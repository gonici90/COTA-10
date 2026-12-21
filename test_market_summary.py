import unittest
from unittest.mock import patch
import server_v4 as server

class SummaryTest(unittest.TestCase):
    def analyze(self,minimum=0,maximum=0):
        def pick(name,odds,p):
            return dict(market=name,bookmaker_odds=odds,ticket_probability=p,probability=p,model_fraction=p/100)
        rows=[dict(home='A',away='B',markets=[pick('Under 7.5',1.002,98.71),pick('Over 0.5',1.005,97),pick('1',1.15,78),pick('GG',1.82,55),pick('X',3,20)]),dict(home='C',away='D',markets=[pick('Under 8.5',1.002,98.26)])]
        result=dict(ranking=rows,suggested_combo={'matches':[]})
        with patch.object(server.market_engine,'analyze_period',return_value=result),patch.object(server.ticket_constraints,'apply',side_effect=lambda r,*a,**kw:r),patch.object(server.ticket_calibration,'attach'):
            return server.analyze('2026-12-21','football',1,20,0,0,0,minimum,maximum)
    def test_summary(self):
        r=self.analyze()
        a,b=r['ranking']
        self.assertEqual([p['market'] for p in a['summary_markets']],['1','GG'])
        self.assertEqual(a['best_market']['bookmaker_odds'],1.15)
        self.assertEqual(len(a['markets']),5)
        self.assertIsNone(b['best_market'])
        self.assertEqual(len(b['markets']),1)
    def test_override(self):
        self.assertEqual(self.analyze(1.002)['ranking'][0]['best_market']['bookmaker_odds'],1.002)
        self.assertEqual(self.analyze(1.5,2)['ranking'][0]['best_market']['market'],'GG')
