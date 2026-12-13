"""Compare forecast probabilities, refunds and returns to settled scorelines."""
import unittest
from unittest.mock import patch

import backtest_engine as bt
import football_independent_live as live
import market_engine as engine
from test_v17 import fixture


def markets(line):
    odds = {'asian_handicap': {'closing': {'home': 1.94, 'away': 1.93, 'line': line}}}
    model = {'lh': 1.29, 'la': 1.75}
    diag = dict(home_sample=9, away_sample=8)
    with patch.object(live, '_independent_model', return_value=(model, diag)):
        result = live.analyze(engine, fixture(0), [], odds)
    return {p['market']: p for p in result['markets']}


class Handicap(unittest.TestCase):
    def test_bayern_minus_half(self):
        picks = markets(.5)
        self.assertEqual(picks['AH Away -0.5']['ticket_probability'], 48.25)
        self.assertEqual(picks['AH Home +0.5']['ticket_probability'], 51.75)

    def test_every_line_against_settled_scores(self):
        grid = engine._grid(1.29, 1.75)
        for quarter in range(-12, 13):
            picks = markets(quarter / 4)
            self.assertEqual(len(picks), 2)
            for name, pick in picks.items():
                with self.subTest(market=name):
                    positive = returned = refund = 0.
                    odd = pick['bookmaker_odds']
                    for h, row in enumerate(grid):
                        for a, mass in enumerate(row):
                            f = {'goals': {'home': h, 'away': a}}
                            factor = bt._settle_selection(name, odd, f)
                            positive += mass * (factor > 1)
                            returned += mass * factor
                            if factor == 1:
                                refund += mass
                            elif factor not in (0, odd):
                                refund += mass / 2
                    self.assertEqual(pick['ticket_probability'], round(positive * 100, 2))
                    self.assertEqual(pick['refunded_stake_pct'], round(refund * 100, 2))
                    self.assertEqual(pick['ev'], round((returned - 1) * 100, 1))

    def test_quarter_goal_settlement(self):
        one_goal = {'goals': {'home': 1, 'away': 2}}
        self.assertEqual(bt._settle_selection('AH Away -0.75', 1.98, one_goal), 1.49)
        self.assertEqual(bt._settle_selection('AH Home +0.75', 1.98, one_goal), .5)
        self.assertEqual(bt._settle_selection('AH Away -1', 1.98, one_goal), 1.)
