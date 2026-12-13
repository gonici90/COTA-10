"""Plan changes, real application routes and quota behavior without network calls."""
import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from fastapi.testclient import TestClient
import server
import auto_data as fd
import football_independent_live as live
from test_v17 import fixture, PRICES


class Reply:
    headers = {'X-RateLimit-Limit': '60', 'X-RateLimit-Remaining': '41'}

    def __init__(self, value):
        self.value = value

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def read(self):
        return json.dumps(dict(success=1, data=self.value)).encode()


class Plans(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(server.app)
        self.name = 'free'
        self.day = datetime.now(timezone.utc).date()
        self.calls = []
        self.games = 1
        self.short = False
        for key, value in [('_PLAN', {}), ('_PLAN_UNTIL', 0), ('_CACHE', {}),
                           ('_LAST_RATE', {}), ('_BLOCKED_UNTIL', 0)]:
            self.enterContext(patch.object(fd, key, value))
        self.enterContext(patch.object(live, '_HISTORY', {}))
        self.enterContext(patch.object(fd, '_pace'))
        self.enterContext(patch.object(fd, '_key', return_value='offline'))
        self.enterContext(patch.object(fd, 'urlopen', side_effect=self.provider))

    def provider(self, req, **kwargs):
        u = req.full_url.split('/v1')[1]
        self.calls.append(u)
        if u == '/status':
            return Reply(dict(plan=self.name, key={'prefix':'private'}, limits={'rate_limit':60}))
        if u.startswith('/fixtures?'):
            return Reply([dict(fixture(i), kickoff=(self.day+timedelta(days=1)).isoformat()+'T19:00:00Z',
                               odds=None) for i in range(self.games)])
        if u.startswith('/leagues/'):
            return Reply([dict(fixture(-i), kickoff=(self.day-timedelta(days=i)).isoformat())
                          for i in range(1, 4 if self.short else 13)])
        return Reply({'bookmakers':[{'slug':'bet365','odds':PRICES}]})

    def scan(self):
        result = self.client.get('/api/analyze',params={'day':str(self.day+timedelta(days=1))})
        self.assertEqual(result.status_code,200,result.text[:150])
        return result.json()

    def test_free(self):
        result = self.scan()
        self.assertEqual(result['analyzed'],1,result['analysis_errors'])
        self.assertEqual(len(result['ranking'][0]['markets']),9)
        self.assertEqual(len(self.calls),4)
        self.assertFalse(any('include=odds' in url for url in self.calls))
        self.assertIn('/fixtures/100/odds',self.calls[-1])
        self.scan()
        self.assertEqual(len(self.calls),4)
        status = self.client.get('/api/data/status')
        self.assertNotIn('private',status.text)
        self.assertEqual(status.json()['rate']['remaining'],'41')
        self.assertEqual(self.client.get('/api/backtest/start?days=20').status_code,403)

    def test_upgrade(self):
        self.assertFalse(fd.plan()['bulk'])
        self.name = 'pro'
        fd._PLAN_UNTIL = 0
        self.assertTrue(fd.plan()['bulk'])
        fd._fixtures(str(self.day))
        self.assertIn('include=odds',self.calls[-1])

    def test_budget_and_resume(self):
        self.games = 18
        result = self.scan()
        self.assertEqual(result['unprocessed'],5)
        self.assertEqual(len(self.calls),16)
        self.assertEqual(self.scan()['analyzed'],18)
        self.assertEqual(len(self.calls),21)

    def test_short_history(self):
        self.short = True
        self.assertEqual(self.scan()['insufficient_history'],1)
        self.assertFalse(any('/odds?' in u for u in self.calls))

    def test_quota(self):
        from urllib.error import HTTPError
        with patch.object(fd,'urlopen',side_effect=HTTPError('test',429,'limit',{},None)) as get:
            self.assertEqual(self.client.get('/api/data/status').status_code,429)
            self.assertEqual(get.call_count,1)
