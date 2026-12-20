"""Price-blind comparisons with similar historical fixtures in the same league."""
from collections import defaultdict, Counter
from datetime import date
from functools import lru_cache
from itertools import groupby
import math
import backtest_pro_walkforward as wf
import backtest_engine as bt

FIELDS = ('shots_on_target','shots_off_target','dangerous_attacks','possession','xg','corners')


def number(v):
    try:
        x=float(v)
        return x if math.isfinite(x) and 0<=x<1000 else None
    except (ValueError,TypeError):
        return None


def packet(f):
    stats=f.get('statistics') or f.get('stats') or {}
    if not isinstance(stats,dict):
        stats={}
    pairs=[]
    for field in FIELDS:
        item=f.get('corners') if field=='corners' else stats.get(field)
        item=item if isinstance(item,dict) else {}
        pair=tuple(number(item.get(k)) for k in ('home','away'))
        if field=='possession' and (None in pair or abs(sum(pair)-100)>2):
            pair=(None,None)
        pairs.append(pair)
    return (wf._day(f),*wf._teams(f),*wf._score(f),tuple(pairs))


def avg(values):
    xs=[v for v in values if v is not None]
    return sum(xs)/len(xs) if xs else None


def profile(records,venue,day):
    last=records[-10:]
    local=[g for g in records if g[2]==venue][-5:]
    sample=last[-5:]
    stats={}
    for i,field in enumerate(FIELDS):
        pairs=[g[4][i] for g in last if None not in g[4][i]]
        if pairs:
            stats[field]=[round(avg(v[k] for v in pairs),2) for k in (0,1)]+[len(pairs)]
    gap=(date.fromisoformat(day)-date.fromisoformat(last[-1][3])).days
    def goals(k):
        return .6*avg(g[k] for g in sample)+.4*avg(g[k] for g in (local or last))
    vec=[goals(0),goals(1),sum(3 if g[0]>g[1] else int(g[0]==g[1]) for g in sample)/10,
         min(gap,10)/10,sum(g[0]>0 and g[1]>0 for g in last)/len(last)]
    for field,scale in zip(FIELDS,(3,6,40,20,1,4)):
        record=stats.get(field)
        for k in (0,1):
            vec.append(record[k]/scale if record and record[2]>=3 else None)
    return tuple(vec),dict(gap=gap,stats=stats,n=len(last),
        busy=sum((date.fromisoformat(day)-date.fromisoformat(g[3])).days<=14 for g in last),
        scored=sum(g[0]>0 for g in last),conceded=sum(g[1]>0 for g in last),
        results=[[g[3],g[5],g[0],g[1],g[2]] for g in reversed(last)])


def neighbours(vec,archive):
    def distance(row):
        sq=[(x-y)**2 for x,y in zip(vec,row[0]) if x is not None and y is not None]
        return sum(sq)/len(sq)+.15*(1-len(sq)/len(vec))
    return sorted(archive,key=distance)[:30]


def indicators(x,y):
    return (x>y,x==y,x<y,x*y>0,x+y>1,x+y>2,x+y>3)


def rates(grid):
    result=[0.]*7
    for x,row in enumerate(grid):
        for y,p in enumerate(row):
            for i,hit in enumerate(indicators(x,y)):
                if hit: result[i]+=p
    return result


@lru_cache(maxsize=32)
def training(games):
    # Every historical comparison uses earlier UTC days only.
    records=defaultdict(list)
    archive=[]
    trials=[]
    state=wf.State()
    for day,batch in groupby(games,key=lambda g:g[0]):
        batch=list(batch)
        pending=[]
        for _,h,a,x,y,_ in batch:
            if min(len(records[h]),len(records[a]))<6:
                continue
            hv,_=profile(records[h],'H',day)
            av,_=profile(records[a],'A',day)
            features=hv+av
            if len(archive)>=40 and len(archive)>=len(games)-200:
                m=state.predict(dict(league='one',teams=dict(home=h,away=a)))
                base=rates(wf._grid(m['lh'],m['la']))
                similar=neighbours(features,archive)
                estimate=[sum(col)/len(similar) for col in zip(*(indicators(i,j) for _,i,j in similar))]
                trials.append((base,estimate,indicators(x,y)))
            pending.append((features,x,y))
        archive.extend(pending)
        for _,h,a,x,y,stats in batch:
            records[h].append((x,y,'H',day,stats,a))
            records[a].append((y,x,'A',day,tuple((v,u) for u,v in stats),h))
            state.update(dict(league='one',teams=dict(home=h,away=a),goals=dict(home=x,away=y)))
    def loss(rows,w):
        return sum((p+w*(q-p)-hit)**2 for base,est,out in rows
                   for p,q,hit in zip(base,est,out))/(7*len(rows))
    w=0.
    validation=None
    if len(trials)>=50:
        split=len(trials)*2//3
        fit,hold=trials[:split],trials[split:]
        candidate=min((0.,.1,.2,.3,.4),key=lambda v:loss(fit,v))
        if loss(hold,candidate)<loss(hold,0):
            w=candidate
        validation=dict(n=len(hold),baseline=round(loss(hold,0),5),candidate=round(loss(hold,candidate),5))
    return dict(records),archive,w,validation


def compare(hist,h,a,day):
    records,archive,w,valid=training(tuple(packet(f) for f in hist))
    hv,hp=profile(records[h],'H',day)
    av,ap=profile(records[a],'A',day)
    matches=neighbours(hv+av,archive)
    return dict(home=hp,away=ap,weight=w,validation=valid,n=len(matches)),[(x,y) for _,x,y in matches]


def blend(grid,examples,weight):
    if not examples or not weight:
        return grid
    size=max(len(grid),1+max(max(x,y) for x,y in examples))
    if size>30:
        return grid
    freq=Counter(examples)
    return [[(1-weight)*(grid[x][y] if x<len(grid) and y<len(grid[x]) else 0)+
             weight*freq[x,y]/len(examples) for y in range(size)] for x in range(size)]


def totals(grid):
    dist=defaultdict(float)
    for x,row in enumerate(grid):
        for y,p in enumerate(row):
            dist[x+y]+=p
    return sorted(dist.items())


def evidence(hist,h,a,markets):
    # Orient previous results towards today's clubs. Deduplicate direct meetings.
    home=[f for f in hist if wf._teams(f)[0]==h][-5:]
    away=[f for f in hist if wf._teams(f)[1]==a][-5:]
    direct=[f for f in hist if set(wf._teams(f))=={h,a}][-6:]
    def oriented(f):
        if wf._teams(f)[0]!=a:
            return f
        copy=dict(f)
        x,y=wf._score(f)
        copy['goals']=dict(home=y,away=x)
        for key in ('corners','cards'):
            old=f.get(key)
            if isinstance(old,dict):
                copy[key]=dict(home=old.get('away'),away=old.get('home'))
        return copy
    def tally(name,rows):
        outcomes=[bt._settle_selection(name,2,r) for r in rows]
        return [sum(x is not None and x>1 for x in outcomes),
                sum(x is not None and x<1 for x in outcomes),outcomes.count(1)]
    direct=[oriented(f) for f in direct]
    result=[]
    for name,p in markets.items():
        result.append(dict(name=name,pct=round(p*100,2),home=tally(name,home),
                           away=tally(name,away),direct=tally(name,direct)))
    return sorted(result,key=lambda r:-r['pct'])
