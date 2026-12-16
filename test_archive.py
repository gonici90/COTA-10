import sqlite3
import unittest
from unittest.mock import patch
from datetime import datetime,timedelta
from fastapi.testclient import TestClient
import football_archive as ar
import server

NOW = datetime(2026,12,16,13,tzinfo=ar.RO)
ROWS = [[(NOW-timedelta(days=i)).isoformat(),'A','B',[2,1]] for i in range(1,8)]
ROWS += [[NOW.isoformat(),'A','B',[3,1]],['2026-12-17','A','B',None]]


class ArchiveTests(unittest.TestCase):
    def test_calendar(self):
        data=ar.calendar('eng.1',ROWS,NOW)
        self.assertEqual(data['results'],7)
        self.assertEqual(data['games'][0]['samples'],[7,7])
        self.assertTrue(data['games'][0]['goals'])
        self.assertIsNone(ar.calendar('eng.1',ROWS[-2:],NOW)['games'][0]['goals'])

    def test_outage(self):
        with sqlite3.connect(':memory:') as db, patch.object(ar,'espn',side_effect=TimeoutError), patch.object(ar,'openfootball',return_value=ROWS) as alt:
            def read(): return ar.snapshot(db,'eng.1',NOW.date())
            self.assertEqual(read()[1],'OpenFootball')
            read()
            alt.assert_called_once()
            db.execute('UPDATE feeds SET updated=0')
            alt.side_effect=TimeoutError
            self.assertTrue(read()[3])

    def test_route(self):
        client=TestClient(server.app)
        self.assertIn('archiveLoad',client.get('/').text)
        self.assertEqual(client.get('/api/calendar/unknown').status_code,404)
        with patch.object(ar,'snapshot',return_value=(0,'ESPN',[],False)):
            self.assertEqual(client.get('/api/calendar/eng.league_cup').json()['games'],[])

    def test_espn(self):
        event=dict(id='a',date='2026-12-16T22:30Z',competitions=[dict(
            status=dict(type=dict(name='STATUS_SCHEDULED')),competitors=[
                dict(homeAway=s,team=dict(displayName=s)) for s in ['away','home']])])
        with patch.object(ar,'download',return_value={'events':[event,event]}):
            self.assertEqual(ar.espn('eng.1',NOW,set()),[['2026-12-17T00:30:00+02:00','home','away',None]])

    def test_matchdays(self):
        def source(key,day,dates):
            dates.update((NOW-timedelta(days=i)).date() for i in range(1,8))
            return [r for r in ROWS if r[0][:10]==day.isoformat()]
        with sqlite3.connect(':memory:') as db, patch.object(ar,'espn',side_effect=source) as feed:
            for count in (14,8):
                rows=ar.snapshot(db,'eng.1',NOW.date())[2]
                self.assertEqual(ar.calendar('eng.1',rows,NOW)['results'],7)
                self.assertEqual(feed.call_count,count)
                db.execute('UPDATE feeds SET updated=0')
                feed.reset_mock()
