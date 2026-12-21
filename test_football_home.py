from unittest import TestCase
from unittest.mock import patch
from test_match_evidence import fixture
import football_independent_live as live
import football_hybrid_patch as hybrid
import server_v19 as server
import server_v4 as api
import auto_data
import market_engine as engine
import match_evidence

class FootballOnly(TestCase):
    def test_isolation(self):
        target=fixture(25,'A','B')
        rows=[fixture(i,'A','C',i%3,1) for i in range(24)]+[fixture(i,'D','B',1,i%3) for i in range(24)]
        with patch.object(auto_data,'plan',return_value=dict(plan='pro',bulk=True)),patch.object(auto_data,'_fixtures',return_value=[target,fixture(25,'D','C')]) as schedule,patch.object(hybrid.time,'time',return_value=1),patch.object(live,'_history',return_value=rows),patch.object(match_evidence,'enrich'),patch.object(engine,'_day_fixtures',side_effect=AssertionError),patch.object(engine,'build_combo',side_effect=AssertionError),patch.object(engine,'_odds_payload',side_effect=AssertionError),patch.object(live,'analyze',side_effect=AssertionError):
            data=api.analyze('2026-01-26','football',1,analysis_only=True,use_v29=True,team='A')
        schedule.assert_called_once_with('2026-01-26',False)
        self.assertEqual(len(data['reports']),1)
        self.assertEqual(data['analysis_errors'],[])
        verdict=data['reports'][0]['verdict']
        self.assertNotEqual(verdict['alternative'],verdict['score'])
        self.assertEqual(len(verdict['reasons']),2)
        self.assertFalse(hybrid.report_only.get())
        self.assertFalse(hybrid.team_query.get())
        self.assertIsNone(data['suggested_combo'])

    def test_other_sports(self):
        for sport in ['basketball','mix','tennis','soccer_extra']:
            with self.assertRaises(api.HTTPException):
                api.analyze('2026-01-26',sport,1)

    def test_phone_view(self):
        html=server.home().body.decode()
        for term in ('Baschet','MIX','Tenis','Fotbal+','V28'):
            self.assertNotIn(term,html)
        self.assertIn('Grilă de condiții',html)

    def test_dates(self):
        self.assertEqual(auto_data._ts('2026-03-29',True)-auto_data._ts('2026-03-29'),23*3600)
        self.assertEqual(auto_data._ts('2026-10-25',True)-auto_data._ts('2026-10-25'),25*3600)
