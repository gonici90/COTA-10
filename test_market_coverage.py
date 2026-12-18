from unittest import TestCase
from unittest.mock import patch
import market_coverage as mc
from backtest_pro_multimarket import archived_prices

class Coverage(TestCase):
    def test_isolate_current_and_limit_sample(self):
        odds={'1x2':{'closing':{'home':2}},'btts':{'current':{'yes':2}}}
        day='2026-12-17'
        fixtures=[dict(id=i, league={'id':i},date=day,goals=dict(home=1,away=1),odds=odds) for i in range(1,6)]
        rows,c,_=mc.coverage(fixtures+[dict(fixtures[0],date='2026-09-10')],{day},archived_prices)
        self.assertEqual(c['raw'],{'1x2':5,'btts':5})
        self.assertEqual(c['prematch'],{'1x2':5})
        with patch.object(mc.wf,'_full_odds',return_value=(odds,False)) as request:
            self.assertEqual(mc.sample(rows,archived_prices)[0]['prematch'],['1x2'])
            self.assertEqual(request.call_count,3)
