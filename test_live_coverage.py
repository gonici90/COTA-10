import time
import unittest
from unittest.mock import patch
from contextlib import ExitStack
from fastapi import HTTPException
import server_v19
import server_v4
import auto_data as fd
import market_engine as engine
import football_independent_live as live
import football_hybrid_patch as scan


class Coverage(unittest.TestCase):
    def setUp(self):
        stack=ExitStack()
        self.addCleanup(stack.close)
        self.rows=[dict(id=i,home=f'Home{i}',away=f'Away{i}',league={'id':1},
                        kickoff_ts=int(time.time())+3600, _pro_bulk_odds=True,
                        odds={'1x2':{'current':{'home':2.15,'draw':3.2,'away':3.6}}})
                   for i in range(1,30)]
        stack.enter_context(patch.object(engine,'_ODDS_CACHE',{}))
        stack.enter_context(patch.object(fd,'plan',return_value={'plan':'pro','bulk':True}))
        stack.enter_context(patch.object(engine,'_day_fixtures',return_value=self.rows))
        stack.enter_context(patch.object(live,'_history',return_value=[]))
        model={'1':.46,'X':.29,'2':.25,'lh':1.4,'la':1.1}
        stack.enter_context(patch.object(live,'_independent_model',return_value=(model,dict(home_sample=8,away_sample=8))))
        self.quote={'odds':{'goal_line':{'current':{'line':2.5,'under':1.5,'over':2.2}}}}
        self.api=stack.enter_context(patch.object(fd,'_get',return_value=self.quote))

    def test_all_before_filters(self):
        tracker={}
        token=scan.progress.set(tracker)
        try:
            r=server_v4.analyze('2026-12-18','football',1,50,100,10,20,0,1.7)
        finally:
            scan.progress.reset(token)
        self.assertEqual(tracker,dict(done=29,total=29,detailed=29))
        self.assertEqual(self.api.call_count,29)
        self.assertEqual(len(r['ranking']),29)
        self.assertTrue(all(x['best_market']['market']=='Under 2.5' for x in r['ranking']))
        self.assertTrue(r['suggested_combo'])
        self.assertEqual(len(r['suggested_combo']['matches']),10)
        r=engine.analyze_period('2026-12-18',50,4)
        self.assertEqual(self.api.call_count,29)
        self.assertEqual(r['analyzed'],29)

    def test_failure_fallback_and_rate_limit(self):
        self.api.side_effect=[{},self.quote,HTTPException(429,'Limit')]
        r=engine.analyze_period('2026-12-18')
        self.assertEqual(r['hybrid']['missing'],['Home1 – Away1'])
        self.assertEqual(r['analyzed'],2)
        self.assertEqual(r['unprocessed'],27)
        self.assertEqual(r['plan_notice'],'Limit')

    def test_started(self):
        self.rows[0]['kickoff_ts']=int(time.time())-10
        r=engine.analyze_period('2026-12-18')
        self.assertEqual(r['hybrid']['started'],1)
        self.assertEqual(self.api.call_count,28)
