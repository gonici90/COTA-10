import unittest
from datetime import date,timedelta
from unittest.mock import patch
import football_independent_live as live
import match_evidence as me
import market_engine as engine


def fixture(day,h,a,x=1,y=1):
    return dict(id=str((day,h,a)),date=str(date(2026,1,1)+timedelta(days=day)),
                league={'id':1},teams={'home':{'name':h},'away':{'name':a}},goals=dict(home=x,away=y))


class EvidenceTest(unittest.TestCase):
    def test_leakage_and_price(self):
        rows=[fixture(i,'A','C',2,1) for i in range(12)]
        rows += [fixture(i,'D','B',0,1) for i in range(12)]
        rows += [fixture(12,'B','A',1,3)]
        f=fixture(13,'A','B')
        def analyze(r,price):
            return live.analyze(engine,f,r,{'goal_line':{'line':3.5,'over':2.8,'under':price}})
        x=analyze(rows,1.35)
        y=analyze(rows+[fixture(13,'A','B',12,0),fixture(14,'A','B',14,3)],1.49)
        self.assertEqual(x['model_diagnostics'],y['model_diagnostics'])
        self.assertEqual([p['model_fraction'] for p in x['markets']],[p['model_fraction'] for p in y['markets']])
        e=x['model_diagnostics']['evidence']
        self.assertEqual(e['home']['last']['gf'],11)
        self.assertEqual(e['away']['last']['form'],'VVVVÎ')
        self.assertEqual(len(e['meetings']),1)
        self.assertEqual(e['before'],e['after'])

    def test_totals(self):
        history=[fixture(i,'A','C',3,2) for i in range(6)]
        with patch.object(me,'_fit',return_value=((.5,.5),70)):
            rates,d=me.forecast(history+[fixture(7,'B','A',3,1)],'A','B',(1,1))
            self.assertGreater(sum(rates),2)
            self.assertGreater(d['direct_delta'],0)
            self.assertGreater(d['form_delta'],0)

    def test_table(self):
        t={'table':[dict(team={'id':1},position=1,points=24,played=10),
                    dict(team={'id':2},position=2,points=22,played=10)]}
        self.assertEqual(me.table_context(t,[{'id':2},{'id':1}])['trailing'],'home')
        t['table'][0]['group']='A'
        self.assertIsNone(me.table_context(t,[{'id':2},{'id':1}]))

    def test_injury(self):
        payload={'teams':[{'name':'Man Utd','id':1},{'name':'Arsenal','id':2}],
                 'elements':[dict(team=1,web_name='Player A',status='d'),dict(team=2,status='a')]}
        self.assertEqual(me.squad_context(payload,[{'name':'Manchester United'},{'name':'Arsenal'}])[0][0]['status'],'d')
        self.assertIsNone(me.squad_context(payload,[{'name':'Other'},{'name':'Arsenal'}]))

    def test_history(self):
        rows=[fixture(i,'A','B',i%3,i%4) for i in range(90)]
        model,d=live._independent_model(engine,fixture(91,'A','B'),rows)
        self.assertGreaterEqual(d['evidence']['validation'],40)
        self.assertTrue(model['lh']>0)

    def test_analysis_without_prices(self):
        import football_hybrid_patch as hybrid
        import auto_data
        from types import SimpleNamespace
        from unittest.mock import Mock
        target=fixture(13,'A','B')
        history=[fixture(i,'A','B',1,2) for i in range(10)]
        backend=SimpleNamespace(_teams=engine._teams,_grid=engine._grid,_pois=engine._pois,
            _kickoff_ts=engine._kickoff_ts, _day_fixtures=Mock(side_effect=AssertionError),_stage=engine._stage,
            build_combo=Mock(side_effect=AssertionError))
        feed=SimpleNamespace(_fixtures=Mock(return_value=[target]),plan=lambda:{'bulk':True,'plan':'pro'},BUDGET=auto_data.BUDGET,
                             _get=Mock(side_effect=AssertionError))
        hybrid.install(backend,feed)
        token=hybrid.report_only.set(True)
        try:
            with patch.object(hybrid.time,'time',return_value=1),patch.object(live,'_history',return_value=history),patch.object(me,'enrich'):
                report=backend.analyze_period(target['date'])
            self.assertEqual(report['analysis_errors'],[])
            self.assertIsNone(report['suggested_combo'])
            self.assertEqual(report['hybrid']['deep_odds_requested'],0)
            self.assertEqual(len(report['reports'][0]['scenarios']),8)
            for title,items in report['reports'][0]['scenarios'][:-1]:
                self.assertAlmostEqual(sum(x[1] for x in items),100,delta=.02)
            feed._fixtures.assert_called_once_with(target['date'],False)
            feed._get.assert_not_called()
            backend.build_combo.assert_not_called()
        finally:
            hybrid.report_only.reset(token)

    def test_change_form_same_odds(self):
        quote={'goal_line':{'line':3.5,'over':2.8,'under':1.35}}
        def run(x,y):
            history=[fixture(i,'A','C',x,y) for i in range(10)]+[fixture(i,'D','B',x,y) for i in range(10)]
            return live.analyze(engine,fixture(11,'A','B'),history,quote)
        low,high=run(1,0),run(3,2)
        def under(row):
            return next(m['model_fraction'] for m in row['markets'] if m['market']=='Under 3.5')
        self.assertGreater(under(low),under(high))
        self.assertEqual(next(m for m in high['comparisons'] if m['name']=='Under 3.5')['home'],[0,5,0])

    def test_missing_stats_and_reversed_game(self):
        history=[fixture(i,'B','A',1,3) for i in range(8)]
        history[-1]['statistics']={'shots_on_target':{'home':0,'away':6},'xg':{'home':None,'away':2}}
        result=live.analyze(engine,fixture(9,'A','B'),history,{})
        rec=result['model_diagnostics']['review']
        self.assertEqual(rec['home']['stats']['shots_on_target'],[6,0,1])
        self.assertNotIn('xg',rec['home']['stats'])
        self.assertEqual(next(m for m in result['comparisons'] if m['name']=='1')['direct'],[6,0,0])

    def test_mixed_grid_agreement(self):
        import fixture_review
        hist=[fixture(i,'A','B',i%3,i%4) for i in range(15)]
        with patch.object(fixture_review,'compare',return_value=({'weight':.3},[(4,1),(3,2)])):
            row=live.analyze(engine,fixture(17,'A','B'),hist,{'goal_line_fixed':[dict(line=3.5,over=2,under=1.6)],'btts':dict(yes=1.7,no=2)})
        probs={m['market']:m['ticket_probability'] for m in row['markets']}
        self.assertEqual(probs['Under 3.5'],row['scenarios'][6][1][0][1])
        self.assertEqual(probs['GG'],row['scenarios'][1][1][0][1])
        self.assertAlmostEqual(probs['Over 3.5']+probs['Under 3.5'],100,places=1)
