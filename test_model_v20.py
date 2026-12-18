import unittest
import random

import backtest_pro_walkforward as wf
import backtest_pro_multimarket as replay
import football_independent_live as live
import market_engine as engine
import league_model

def game(i,day,h,a,x,y):
    return dict(id=i, league={'id':1}, kickoff_ts=1704067200+day*86400,
                teams={'home':{'name':h},'away':{'name':a}},
                goals={'home':x,'away':y},
                odds={'1x2':{'closing':{'home':2.,'draw':3.,'away':3.5}}})

def season():
    rng=random.Random(137)
    teams=list('ABCDEFGH')
    matches=[]
    for day in range(60):
        rng.shuffle(teams)
        for h,a in zip(teams[::2],teams[1::2]):
            diff=ord(a)-ord(h)
            x=rng.randrange(3)+max(0,diff//2)
            y=rng.randrange(3)+max(0,-diff//2)
            matches.append(game(len(matches)+1,day,h,a,x,y))
    return matches

class ModelTests(unittest.TestCase):
    def test_zero_points(self):
        state=wf.State()
        for i in range(6):
            state.update(game(i,i,'A','C',0,1))
            state.update(game(i+7,i,'B','D',1,1))
        f=game(99,7,'A','B',0,0)
        first=state.predict(f)
        points=state.hist['1']['A']
        for i in range(len(points)):
            points[i]=(*points[i][:3],1)
        self.assertAlmostEqual(state.predict(f)['lh']-first['lh'],1/12)

    def test_cutoff_and_prices(self):
        data=season()
        f=data[-4]
        model,diag=live._independent_model(engine,f,data)
        changed=game(444,59,'C','B',10,0)
        self.assertEqual((model,diag),live._independent_model(engine,dict(f,goals={},odds={}),data[:-4]+[changed]))
        self.assertGreaterEqual(diag['validation_matches'],40)
        self.assertGreater(diag['league_weight'],0)
        self.assertAlmostEqual(sum(diag['predicted_1x2']),1)
        self.assertEqual(league_model.forecast(data[:20],'A','B',(1,2))[0],(1,2))

    def test_replay(self):
        data=season()
        f=data[-4]
        row=live.analyze(engine,f,data,replay.archived_prices(f))
        actual=(f['goals']['home']>f['goals']['away'],f['goals']['home']==f['goals']['away'],f['goals']['home']<f['goals']['away'])
        d=replay.replay_day(wf._day(f),[dict(f,odds={})],{'1':data},10)
        self.assertEqual(d['comparison']['n'],1)
        self.assertEqual(d['unavailable_prices'],1)
        self.assertAlmostEqual(d['comparison']['current'],sum((p-y)**2 for p,y in zip(row['model_diagnostics']['predicted_1x2'],actual)))
        day=replay.replay_day(wf._day(f),data[-4:],{'1':data},10)
        self.assertEqual(day['analyzed'],4)
        self.assertEqual(replay.summary(1,10,[day],{})['brier']['n'],4)

if __name__=='__main__':
    unittest.main()
