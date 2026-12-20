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
