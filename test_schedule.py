import unittest
from datetime import date
from types import SimpleNamespace
from fastapi import HTTPException
import cup_schedule
import football_pro_patch

class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.bulk = True
        self.prices = [{"fixture_id":"2","odds":{"price":1.5}}]
        def fetch(day, odds):
            self.calls.append(odds)
            if odds and self.prices is None:
                raise HTTPException(502)
            return self.prices if odds else [{"id":1},{"id":2},{"id":2}]
        fd = SimpleNamespace(plan=lambda:dict(bulk=self.bulk), _fixtures=fetch, ScanLimit=RuntimeError)
        self.engine = SimpleNamespace(_odds_payload=lambda f:{}, _normalize_odds=lambda x:x,
                                      _has_prices=lambda x:"price" in x, _teams=lambda f:({},{}))
        football_pro_patch.install(self.engine, fd)

    def test_schedule(self):
        one,two = self.engine._day_fixtures('2026-12-16')
        self.assertEqual(self.calls,[False,True])
        self.assertEqual(self.engine._odds_payload(one),{})
        self.assertEqual(self.engine._odds_payload(two),{"price":1.5})

    def test_failure(self):
        self.prices = None
        games = self.engine._day_fixtures('2026-12-16')
        self.assertEqual(len(games),2)
        self.assertTrue(all(x["_bulk_failed"] for x in games))

    def test_free(self):
        self.bulk = False
        self.engine._day_fixtures('2026-12-16')
        self.assertEqual(self.calls,[False])

    def test_calendar(self):
        data = cup_schedule.calendar(date(2026,12,16))["cups"]
        self.assertEqual([len(data[k]) for k in ("Copa del Rey","EFL Cup")],[7,2])
