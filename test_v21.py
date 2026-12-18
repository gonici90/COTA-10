import unittest
from unittest.mock import patch
from datetime import date
import ticket_calibration as cal
import backtest_pro_multimarket as replay
from test_model_v20 import season

def ticket(i, win):
    return dict(date=f'2026-10-{i:02}', status='WIN' if win else 'LOSE',
                leg_results=[dict(model_probability=70,return_factor=2 if win else 0) for _ in range(3)])

class Audit(unittest.TestCase):
    def test_strict_cutoff(self):
        prior=[ticket(i,False) for i in range(1,11)]
        day=ticket(11,True)
        cal.evaluate(day,prior[:9])
        self.assertNotIn('audit_probability',day['leg_results'][0])
        cal.evaluate(day,prior)
        q=day['leg_results'][0]['audit_probability']
        self.assertLess(q,70)
        cal.evaluate(day,prior+[day,ticket(12,True)])
        self.assertEqual(q,day['leg_results'][0]['audit_probability'])
        self.assertFalse(cal.report([day])['active'])

    def test_restart_and_windows(self):
        db={}
        def save(key,rows):
            db[key]=(0,list(rows))
            if len(rows)==30:
                raise RuntimeError('restart')
        data=season()
        meta=dict(end_day=date.fromisoformat(replay.wf._day(data[-1])),matches=data)
        with patch.object(replay.history_store,'load',side_effect=lambda key,ttl: db.get(key)),patch.object(replay.history_store,'save',side_effect=save):
            with self.assertRaisesRegex(RuntimeError,'restart'):
                replay._replay(meta,10)
            with patch.object(replay,'replay_day',wraps=replay.replay_day) as run:
                short=replay._replay(meta,10)
                long=replay._replay(meta,10,days=60)
                self.assertEqual(run.call_count,30)
                self.assertEqual(short['daily'],long['daily'][:20])
                self.assertEqual(short['summary']['brier']['n'],80)

    def test_no_provider(self):
        with patch.object(replay.history_store,'load',return_value=None),patch.object(replay.wf.fd,'_get') as api:
            self.assertIsNone(replay.wf._load(None,20,cache_only=True))
            api.assert_not_called()
