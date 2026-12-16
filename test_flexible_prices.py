import unittest

import market_engine as engine
import ticket_constraints as custom


def pick(price, percent, name="A"):
    return dict(market=name, probability=percent, ticket_probability=percent,
                model_fraction=percent / 100, bookmaker_odds=price, quoted_price=price)


def row(*picks):
    return dict(home="Home", away="Away", fixture_id=1, markets=list(picks), model_diagnostics={})


class FlexiblePrices(unittest.TestCase):
    def test_removes_both_thresholds(self):
        for p in (pick(1.01, 98), pick(1.10, 81), pick(2.2, 45)):
            self.assertTrue(engine.qualifies(p))
            for candidates in (custom._candidate_fixtures, engine._combo_candidates):
                self.assertEqual(len(candidates([row(p)], 3)), 1)

    def test_reject_invalid_or_flagged(self):
        for p in (pick(1, 99), pick(1.1, 0), dict(pick(1.1, 88), suspicious=True)):
            self.assertFalse(engine.qualifies(p))

    def test_prices_remain_optional(self):
        rows = [row(pick(1.03, 96), pick(1.14, 86), pick(1.2, 81))]
        self.assertEqual(custom._candidate_fixtures(rows, 3)[0][0]["ticket_probability"], 96)
        opts = custom._candidate_fixtures(rows, 3, 1.10, 1.15)[0]
        self.assertEqual([x["bookmaker_odds"] for x in opts], [1.14])

    def test_probability_first(self):
        rows = [row(pick(1.10, 78, "lower"), pick(1.11, 86, "higher"))]
        for builder in (engine.build_combo, custom.build_combo):
            combo, _ = builder(rows, 1.10)
            self.assertEqual(combo["matches"][0]["selection"], "higher")

    def test_distinct_prices(self):
        rows = [row(*(pick(1.01, 99-i) for i in range(12)), pick(1.5, 65))]
        self.assertEqual(len(engine._combo_candidates(rows, 3)[0]), 2)
