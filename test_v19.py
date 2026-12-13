import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient

import backtest_engine as bt
import backtest_pro_multimarket as replay
import football_independent_live as live
import football_markets as stats
import market_engine as engine
import ticket_constraints as custom
import server
from test_v17 import fixture, history, PRICES


def data():
    return [dict(f, corners={'home': 5, 'away': 4},
                 cards={'home':{'red':0,'yellow':2},'away':{'red':0,'yellow':1}})
            for f in history()]


def market_row(prob):
    picks = []
    live._append(picks, 'Under 7.5', prob, 1.15, .86, 'test')
    return dict(model_diagnostics={}, home='a', away='b', markets=picks, best_market=picks[0])


class Markets(unittest.TestCase):
    def test_strict_boundary(self):
        for p, qualifies in [(.89999, False), (.90, True), (.901, True)]:
            row = market_row(p)
            self.assertEqual(bool(engine._combo_candidates([row],10)),qualifies)
            self.assertEqual(bool(custom._candidate_fixtures([row],10,1.01,2)),qualifies)
            self.assertEqual(row['best_market']['ticket_probability']>=90, qualifies)
            row['best_market']['suspicious'] = True
            self.assertFalse(engine._combo_candidates([row],10))

    def test_api_does_not_fall_back(self):
        for query in ('','&ticket_odds_min=1.01&ticket_odds_max=2'):
            row = market_row(.85)
            with patch.object(engine, 'analyze_period', return_value=dict(ranking=[row],suggested_combo=None)):
                result = TestClient(server.app).get('/api/analyze?day=2026-12-13'+query).json()
            self.assertIsNone(result['suggested_combo'])
            self.assertIsNone(result['ranking'][0]['best_market'])
            self.assertEqual(result['minimum_probability'],90)

    def test_extended_and_archived(self):
        quote = dict(line=8.5, closing=dict(over=24.0,under=1.01))
        odds = dict(PRICES, goal_line_fixed=[quote,dict(line=1.5,opening=quote['closing']),
                    dict(line=9.5,inplay=quote['closing'])],
                    corner_line=dict(closing=dict(line=9.5,over=2,under=1.8)),
                    card_line=dict(closing=dict(line=3.5,over=2,under=1.8)))
        for prices in (odds, replay.archived_prices(dict(fixture(0), odds=odds))):
            row = live.analyze(engine,fixture(0),data(),prices)
            names = [p['market'] for p in row['markets']]
            self.assertEqual(names.count('Over 1.5'),1)
            self.assertIn('Under 8.5',names)
            self.assertNotIn('Under 9.5',names)
            self.assertIn('Cards Under 3.5',names)
            self.assertIn('Corners Over 9.5',names)
            self.assertTrue(any('Gazde' in p['label'] for p in row['stat_lines']))
            self.assertFalse(any('ofsaiduri' in p['label'] for p in row['stat_lines']))
            self.assertFalse(engine._combo_candidates([row],10))

    def test_team_perspective(self):
        fs = data()
        totals, home, away = stats.samples(fs,'A','B','corners')
        self.assertEqual(len(totals),12)
        self.assertEqual(home[:2],[4,5])
        self.assertEqual(away[:2],[5,4])
        self.assertIsNone(stats.samples(fs[:5],'A','B','corners'))
        self.assertIsNone(bt._card_values({}))
        self.assertIsNone(stats.counts({'corners':{'home':0}},'corners'))

    def test_offsides_without_prices(self):
        fs = [dict(x,statistics={'offsides':{'home':2,'away':1}}) for x in data()]
        row = live.analyze(engine,fixture(0),fs,PRICES)
        metric = next(x for x in row['stat_lines'] if 'ofsaiduri' in x['label'])
        self.assertEqual(metric['hits'],12)
        self.assertLess(metric['percent'],99)
        self.assertEqual(len(row['markets']),9)


class PriceFloor(unittest.TestCase):
    def test_exact_price_and_unrounded_thresholds(self):
        for price, probability, expected in [(1.1499,.96,False),(1.15,.89999,False),
                                             (1.15,.90,True),(1.20,.95,True)]:
            row = market_row(probability)
            row['markets'][0].update(quoted_price=price,bookmaker_odds=round(price,2))
            self.assertEqual(bool(engine.build_combo([row],1.15)[0]),expected)
            self.assertEqual(bool(custom.build_combo([row],1.15,odds_min=1.1,odds_max=1.25,
                                                     leg_odds_min=1.01)[0]),expected)

    def test_individual_and_custom_filters(self):
        for sport in ('football','mix'):
            for floor, expected in [(1.01,1.15),(1.20,1.22),(1.30,None)]:
                row = market_row(.90)
                cheap = dict(row['best_market'],model_fraction=.999,quoted_price=1.01,bookmaker_odds=1.01)
                high = dict(row['best_market'],quoted_price=1.22,bookmaker_odds=1.22)
                row['markets'] = [cheap,row['best_market'],high]
                row['best_market'] = cheap
                src = 'market_engine.analyze_period' if sport=='football' else 'odds_sports.analyze_mix'
                with patch(src, return_value=dict(ranking=[row],suggested_combo=None)):
                    res = TestClient(server.app).get('/api/analyze',params=dict(
                        day='2026-12-13', sport=sport, leg_odds_min=floor)).json()
                if expected is None:
                    self.assertFalse(res['ranking'])
                else:
                    top = res['ranking'][0]
                    self.assertEqual(top['best_market']['bookmaker_odds'],expected)
                    self.assertTrue(all(x['bookmaker_odds']>=expected for x in top['markets']))

    def test_invalid_max_before_api_request(self):
        with patch.object(engine,'analyze_period') as scan:
            res=TestClient(server.app).get('/api/analyze?day=2026-12-13&leg_odds_max=1.14')
            self.assertEqual(res.status_code,400)
            scan.assert_not_called()
