"""Direct regularized binary forecasts. The live ticket engine remains independent."""
from collections import defaultdict, deque
from datetime import date,timedelta
from itertools import groupby
import numpy as np
import goal_audit as ga

VERSION='v28.0'
CURRENT=None


class League:
    def __init__(self):
        self.teams=defaultdict(list)
        self.recent=deque(maxlen=150)
        self.last=''

    def add(self,r):
        self.last=max(self.last,r['day'])
        self.recent.append(r['x']+r['y'])
        for side,t in enumerate((r['h'],r['a'])):
            other=r['a'] if not side else r['h']
            stats=[(r['x'],r['y'])]+[r['stats'].get(k) for k in ('shots_on_target','dangerous_attacks')]
            self.teams[t].append((r['day'],side,other,[(v[side],v[1-side]) if v else None for v in stats]))

    def vector(self,day,h,a):
        if self.last>=day:
            raise ValueError('future result')
        floor=(date.fromisoformat(day)-timedelta(days=ga.live.HISTORY_DAYS)).isoformat()
        teams=[[r for r in self.teams.get(t,()) if r[0]>=floor] for t in (h,a)]
        if min(map(len,teams))<6:
            return None
        base=(sum(self.recent)+40*2.7)/(len(self.recent)+40)
        out=[base]
        for j,prior in enumerate((base/2,4.4,48)):
            sides=[]
            for team in teams:
                pairs=[r[3][j] for r in team[-16:] if r[3][j]]
                sides.append([(sum(p[k] for p in pairs)+prior*6)/(6+len(pairs)) for k in (0,1)])
            # Match the attack of each team to the opposing defence.
            x,y=sides[0][0]+sides[1][1],sides[1][0]+sides[0][1]
            out.extend([(x+y)/2,abs(x-y)])
        for venue in (False,True):
            games=[([r for r in team if r[1]==i][-8:] if venue else team[-5:]) for i,team in enumerate(teams)]
            out.append(sum((sum(sum(r[3][0]) for r in g)+4*base)/(4+len(g)) for g in games)/2)
        direct=[r for r in teams[0] if r[2]==a][-4:]
        out.append(sum(sum(r[3][0])-base for r in direct)/(8+len(direct)))
        out.append(sum(sum(min(r[3][0])>0 for r in team[-12:])/(2*len(team[-12:])) for team in teams))
        return out


class Fit:
    def __init__(self,train):
        self.end=max(r[0] for r in train)
        x=np.array([r[2] for r in train],float)
        y=np.array([r[3] for r in train],float)
        self.mean=x.mean(axis=0)
        self.scale=x.std(axis=0).clip(.01)
        x=self.transform(x)
        penalty=np.diag([.01]+[180.]*(x.shape[1]-1))
        self.w=np.zeros((x.shape[1],4))
        for _ in range(7):
            p=self.sigmoid(x@self.w)
            for i in range(4):
                z=p[:,i]
                h=x.T@(x*(z*(1-z))[:,None])+penalty
                self.w[:,i]+=np.linalg.solve(h,x.T@(y[:,i]-z)-penalty@self.w[:,i])

    def transform(self,x):
        return np.column_stack((np.ones(len(x)),((x-self.mean)/self.scale).clip(-4,4)))

    @staticmethod
    def sigmoid(x):
        return 1/(1+np.exp(-x.clip(-15,15)))

    def predict(self,day,v):
        if day<=self.end:
            raise ValueError('training overlap')
        p=self.sigmoid(self.transform(np.array([v]))@self.w)[0]
        p[:3]=np.maximum.accumulate(p[:3])
        return p.tolist()


class Model:
    def __init__(self,archives,today):
        self.leagues={}
        self.samples=[]
        for lid,archive in archives.items():
            state=self.leagues[lid]=League()
            rows=sorted(archive['rows'],key=lambda r:(r['day'],r['id']))
            for d,group in groupby(rows,key=lambda r:r['day']):
                if d>=today.isoformat():
                    break
                batch=list(group)
                for r in batch:
                    x=state.vector(d,r['h'],r['a'])
                    if x is not None:
                        self.samples.append((d,lid,x,ga.outcome(r['x'],r['y']),r['id']))
                for r in batch:
                    state.add(r)
        self.fit=Fit(self.samples)

    def estimate(self,lid,day,h,a):
        if lid not in self.leagues or day<=self.fit.end:
            return None
        x=self.leagues[lid].vector(day,h,a)
        return self.fit.predict(day,x) if x is not None else None

    def test(self,paired,today):
        index={(r[1],r[-1]):r for r in self.samples}
        rows=[]
        for offset in range(120,0,-10):
            start=str(today-timedelta(days=offset))
            end=str(today-timedelta(days=offset-10))
            train=[r for r in self.samples if r[0]<start]
            if len(train)<200:
                continue
            fit=Fit(train)
            for d,lid,p,y,fid in paired:
                if not start<=d<end:
                    continue
                sample=index.get((lid,fid))
                if sample and sample[0]==d and sample[3]==y:
                    rows.append((d,lid,p,fit.predict(d,sample[2]),y))
        return rows


def run(archives,today,paired,history):
    global CURRENT
    m=Model(archives,today)
    rows=m.test(paired,today)
    total,real=ga.prospective(m,history,VERSION)
    cutoff=str(today-timedelta(days=60))
    out='<h2>V28 · estimări directe</h2><p>Model experimental bazat pe goluri, șuturi pe poartă, atacuri periculoase, forma echipelor, teren, întâlniri directe și media ligii. Fără cote. În simulare, modelul se reantrenează la 10 zile pe meciuri anterioare. Procentele se referă la fiecare piață separat.</p>'
    out+=f'<h3>Înainte de meci · V28</h3><p>{total if total is not None else "Stocare indisponibilă"} salvate · {len(real)} rezultate confirmate.</p>'
    if real:
        out+=ga.table(real,uncertainty=True,version='28')
    for start,end in ((cutoff,str(today)),(str(today-timedelta(days=120)),cutoff)):
        group=[r for r in rows if start<=r[0]<end]
        if not group:
            continue
        count=sum(r[4][2] for r in group)
        out+=f'<h3>{start} – {date.fromisoformat(end)-timedelta(days=1)}</h3><p>Doar „sub 3,5” ar fi dat {count}/{len(group)} corecte. Precizia măsoară alegerea între cele două variante la 50%. Eroarea Brier mai mică este mai bună.</p>'
        out+=ga.table(group,uncertainty=True,version='28')
        out+='<details><summary>Sub 3,5 · verificarea estimărilor de 70–80%</summary>'
        for idx,label in [(2,'24.3'),(3,'28')]:
            subset=[r for r in group if .70<=r[idx][2]<.80]
            s=ga.stats(subset,2,idx)
            if s:
                out+=f"<p>V{label} · media {100*s['mean']:.1f}% · confirmate {sum(r[4][2] for r in subset)}/{s['n']} ({100*s['actual']:.1f}%).</p>"
        out+='<p>Fiecare model poate încadra alte meciuri în interval.</p></details>'
        ga.LOG.info('Goals28 %s n=%s sub=%s V28=%s',start,len(group),count,ga.stats(group,2,3))
    CURRENT=m
    return out+'<hr>'
