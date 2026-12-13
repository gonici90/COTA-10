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
    live._append(picks, 'Under 7.5', prob, 1.05, .96, 'test')
    return dict(model_diagnostics={}, home='a', away='b', markets=picks, best_market=picks[0])


class Markets(unittest.TestCase):
    def test_strict_boundary(self):
        for p, qualifies in [(.98999, False), (.99, True), (.991, True)]:
            row = market_row(p)
            self.assertEqual(bool(engine._combo_candidates([row],10)),qualifies)
            self.assertEqual(bool(custom._candidate_fixtures([row],10,1.01,2)),qualifies)
            self.assertEqual(row['best_market']['ticket_probability']>=99, qualifies)
            row['best_market']['suspicious'] = True
            self.assertFalse(engine._combo_candidates([row],10))

    def test_api_does_not_fall_back(self):
        for query in ('','&ticket_odds_min=1.01&ticket_odds_max=2'):
            row = market_row(.85)
            with patch.object(engine, 'analyze_period', return_value=dict(ranking=[row],suggested_combo=None)):
                result = TestClient(server.app).get('/api/analyze?day=2026-12-13'+query).json()
            self.assertIsNone(result['suggested_combo'])
            self.assertIsNone(result['ranking'][0]['best_market'])
            self.assertEqual(result['minimum_probability'],99)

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
            self.assertFalse(any(p['market'].startswith('Corners') for p in engine._combo_candidates([row],10)[0]))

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
