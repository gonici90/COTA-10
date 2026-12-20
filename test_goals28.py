import unittest
from unittest.mock import patch
from datetime import date,timedelta
import goals28 as g
import goal_audit as ga

class Test28(unittest.TestCase):
    def setUp(self):
        self.today=date(2026,12,20)
        self.rows=[dict(id=str(i),day=str(self.today-timedelta(days=365-i)),h='H',a='A',x=i%4,y=i%3,stats={'shots_on_target':[3,5]}) for i in range(365)]
        self.archive={'1':dict(rows=self.rows)}

    def test_future(self):
        m=g.Model(self.archive,self.today)
        self.assertIsNone(m.estimate('1',self.rows[-1]['day'],'H','A'))
        self.assertIsNone(m.estimate('1',str(self.today),'other','A'))
        p=m.estimate('1',str(self.today),'H','A')
        self.assertTrue(0<p[0]<=p[1]<=p[2]<1)
        with self.assertRaises(ValueError):
            m.leagues['1'].vector(self.rows[-1]['day'],'H','A')

    def test_ids(self):
        r=self.rows[-1]
        ids=[]
        with patch.object(ga.db,'_query',return_value=None),patch.object(ga,'prediction',return_value=[.2,.4,.7,.5]):
            ga.replay('1',[r],self.today,ids)
        self.assertEqual(ids[0][-1],r['id'])
        m=g.Model(self.archive,self.today)
        self.assertEqual(len(m.test(ids+[(r['day'],'1',ids[0][2],ids[0][3],'wrong')],self.today)),1)

    def test_same_day(self):
        first=g.Model(self.archive,self.today)
        self.rows[-1]['x']+=10
        second=g.Model(self.archive,self.today)
        self.assertEqual(first.samples[-1][2],second.samples[-1][2])
        self.assertNotEqual(first.samples[-1][3],second.samples[-1][3])

    def test_report(self):
        paired=[(r['day'],'1',[.2,.5,.75,.5],ga.outcome(r['x'],r['y']),r['id']) for r in self.rows[-120:]]
        with patch.object(ga,'prospective',return_value=(0,[])),patch.object(g,'CURRENT',None):
            html=g.run(self.archive,self.today,paired,{})
        self.assertEqual(html.count('/60 corecte'),2)
        self.assertIn('Brier V28',html)
