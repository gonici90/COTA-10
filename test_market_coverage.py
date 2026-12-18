from unittest import TestCase
from unittest.mock import patch
import market_coverage as mc
from backtest_pro_multimarket import archived_prices

class Coverage(TestCase):
    def test_isolate_current_and_count(self):
        odds={'1x2':{'closing':{'home':2}},'btts':{'current':{'yes':2}}}
        day='2026-12-17'
        fixtures=[dict(id=i, league={'id':i},date=day,goals=dict(home=1,away=1),odds=odds) for i in range(1,6)]
        rows,c,_=mc.coverage(fixtures+[dict(fixtures[0],date='2026-09-10')],{day},archived_prices)
        self.assertEqual(c['raw'],{'1x2':5,'btts':5})
        self.assertEqual(c['prematch'],{'1x2':5})

    def test_details_reused(self):
        from datetime import date
        import detailed_replay as det
        from test_model_v20 import season
        data=season()
        meta=dict(end_day=date.fromisoformat(mc.wf._day(data[-1])),matches=data)
        db={}
        full={'btts':{'closing':{'yes':2.15,'no':1.85}},'goal_line':{'closing':{'line':2.5,'over':2.15,'under':1.85}},'card_line':{'inplay':{'over':2}}}
        with patch.dict(det.bt.JOBS,{'test':{}}),patch.object(det.db,'load',side_effect=lambda key,t: db.get(key)),patch.object(det.db,'save',side_effect=lambda key,v:db.update({key:(0,v)})),patch.object(det.wf,'_full_odds',return_value=(full,False)) as api:
            r=det.run(meta,10,'test',20)
            self.assertEqual(r['summary']['market_coverage']['prematch'],{'1x2':80,'btts':80,'goal_line':80})
            self.assertEqual(api.call_count,80)
            det.run(meta,5,'test',20)
            self.assertEqual(api.call_count,80)
            self.assertTrue(any(x['selection'].startswith(('GG','NG','Over','Under')) for d in r['daily'] for x in d['leg_results']))

    def test_resume_after_error(self):
        import detailed_replay as det
        from test_model_v20 import season
        data=season()[:2]
        saved={}
        price={'btts':{'opening':{'yes':2,'no':1.9}}}
        with patch.object(det.db,'load',side_effect=lambda key,t:saved.get(key)),patch.object(det.db,'save',side_effect=lambda key,v:saved.update({key:(0,v)})),patch.object(det.wf,'_full_odds',side_effect=[(price,False),TimeoutError(),(price,False)]) as api:
            with self.assertRaises(TimeoutError):
                det.enrich(data,'day',lambda *a:None)
            result=det.enrich(data,'day',lambda *a:None)
            self.assertEqual(api.call_count,3)
            self.assertTrue(all('btts' in f['odds'] for f in result))
