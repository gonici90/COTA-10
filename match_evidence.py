"""Chronological team evidence. External live context never enters historical validation."""
from collections import defaultdict
from functools import lru_cache
from itertools import groupby
import logging
import math
import time
import unicodedata

import httpx
import backtest_pro_walkforward as wf


def _features(records, pairs, h, a, total):
    # Exclude direct meetings from the additional recent signal to avoid
    # counting one match twice. The original model still sees the full history.
    recent = []
    for team, rival, venue in ((h,a,'H'), (a,h,'A')):
        last = [r for r in records[team] if r[3] != rival][-5:]
        weights = [(1.0 if r[2] == venue else .65)*.85**i for i,r in enumerate(reversed(last))]
        recent.append(sum(w*(r[0]+r[1]-total) for w,r in zip(weights,reversed(last)))/(4+sum(weights)))
    direct = pairs[frozenset((h,a))][-6:]
    delta = sum(x+y-total for _,_,x,y in direct)/(8+len(direct))
    return sum(recent)/2,delta


def _record(records,pairs,g):
    day,h,a,x,y=g
    records[h].append((x,y,'H',a,day))
    records[a].append((y,x,'A',h,day))
    pairs[frozenset((h,a))].append((day,h,x,y))


@lru_cache(maxsize=48)
def _fit(games):
    records,pairs=defaultdict(list),defaultdict(list)
    state=wf.State()
    trials=[]
    for _,batch in groupby(games,key=lambda g:g[0]):
        day=list(batch)
        for g in day:
            _,h,a,x,y=g
            fixture=dict(league='one',teams=dict(home=h,away=a))
            m=state.predict(fixture)
            if m:
                mu=m['lh']+m['la']
                r,d=_features(records,pairs,h,a,mu)
                trials.append((mu,r,d,x+y))
        for g in day:
            _,h,a,x,y=g
            _record(records,pairs,g)
            state.update(dict(league='one',teams=dict(home=h,away=a),goals=dict(home=x,away=y)))
    trials=trials[-160:]
    def score(w):
        loss=0.
        for mu,r,d,observed in trials:
            rate=max(.4,mu+w[0]*r+w[1]*d)
            loss += rate-observed*math.log(rate)
        return loss+.5*(w[0]**2+w[1]**2)
    weights=(0.,0.)
    if len(trials)>=40:
        direct_n=sum(abs(d)>1e-8 for _,_,d,_ in trials)
        weights=min(((w,v) for w in (0.,.25,.5,1.) for v in (0.,.25,.5)
                     if v==0 or direct_n>=12),key=score)
    return weights,len(trials)


def forecast(hist,h,a,rates):
    games=tuple((wf._day(f),*wf._teams(f),*wf._score(f)) for f in hist)
    records,pairs=defaultdict(list),defaultdict(list)
    for game in games:
        _record(records,pairs,game)
    weights,n=_fit(games)
    total=sum(rates)
    recent,direct=_features(records,pairs,h,a,total)
    target=total+weights[0]*recent+weights[1]*direct
    adjusted=tuple(min(4.,max(.2,x*target/total)) for x in rates)
    def summary(rows):
        return dict(n=len(rows),form=''.join('V' if x>y else 'E' if x==y else 'Î'
                    for x,y,*_ in rows),gf=sum(r[0] for r in rows),ga=sum(r[1] for r in rows))
    def team(t,venue):
        return dict(last=summary(records[t][-5:]),
                    venue=summary([r for r in records[t] if r[2]==venue][-5:]))
    meetings=[dict(date=day,home=first,away=a if first==h else h,score=f'{x}–{y}')
              for day,first,x,y in pairs[frozenset((h,a))][-6:]]
    return adjusted,dict(home=team(h,'H'),away=team(a,'A'),meetings=meetings,
                         before=round(total,3),after=round(sum(adjusted),3),
                         form_delta=round(weights[0]*recent,3),direct_delta=round(weights[1]*direct,3),
                         validation=n)


def _key(s):
    return ''.join(c for c in unicodedata.normalize('NFKD',str(s).lower()) if c.isalnum())


def table_context(table,teams):
    rows=table.get('table') or []
    found=[]
    for team in teams:
        def matches(row):
            t=row.get('team') or {}
            if t.get('id') and team.get('id'):
                return str(t['id'])==str(team['id'])
            return bool(t.get('name')) and _key(t['name'])==_key(team.get('name'))
        hits=[r for r in rows if matches(r)]
        if len(hits)!=1:
            return None
        found.append(hits[0])
    if found[0] is found[1] or found[0].get('group')!=found[1].get('group'):
        return None
    def position(r):
        return dict(place=int(r.get('group_position') or r['position']),
                    pts=int(r['points']),played=int(r['played']))
    h,a=map(position,found)
    diff=h['pts']-a['pts']
    pool=[r for r in rows if r.get('group')==found[0].get('group')]
    for current,side in zip(found,(h,a)):
        # Strictly more points only. Do not invent league tie-breaks or playoff boundaries.
        rivals=[int(r['points']) for r in pool if r is not current]
        side['overtake']=sum(side['pts']<pts<side['pts']+3 for pts in rivals)
        side['leader_gap']=max([side['pts']]+rivals)-side['pts']
    return dict(home=h,away=a,season=table.get('season'),source=table.get('source'),
                gap=abs(diff),trailing='away' if diff>0 else 'home' if diff<0 else None)


def squad_context(payload,teams):
    aliases={'manchesterunited':'manutd','manchestercity':'mancity','tottenhamhotspur':'spurs',
             'tottenham':'spurs','newcastleunited':'newcastle','westhamunited':'westham',
             'brightonhovealbion':'brighton','nottinghamforest':'nottmforest',
             'wolverhamptonwanderers':'wolves','leedsunited':'leeds','afcbournemouth':'bournemouth'}
    result=[]
    for team in teams:
        name=_key(team['name']).removesuffix('fc')
        matches=[t for t in payload['teams'] if _key(t['name'])==aliases.get(name,name)]
        if len(matches)!=1:
            return None
        players=[p for p in payload['elements'] if p.get('team')==matches[0]['id']]
        if not players:
            return None
        result.append([dict(name=p['web_name'],status=p['status'],news=str(p.get('news') or '')[:180])
                       for p in players if p.get('status') in ('i','d','s')])
    return result


_cache={}
def _cached(key,fetch):
    now=time.monotonic()
    if key in _cache and now<_cache[key][0]:
        return _cache[key][1]
    try:
        value=fetch()
    except Exception as exc:
        logging.getLogger('uvicorn.error').info('Match context %s: %s',key,type(exc).__name__)
        value=None
    if len(_cache)>=128:
        _cache.pop(next(iter(_cache)))
    _cache[key]=(now+(900 if value else 180),value)
    return value


def _fpl():
    r=httpx.get('https://fantasy.premierleague.com/api/bootstrap-static/',timeout=5)
    r.raise_for_status()
    return r.json()


def enrich(row,f,engine,fd):
    # Optional current information belongs only to upcoming matches, never backtests.
    if engine._kickoff_ts(f)<=time.time():
        return
    teams=engine._teams(f)
    league=f.get('league') or {}
    lid=(league.get('id') if isinstance(league,dict) else None) or f.get('league_id')
    if lid:
        table=_cached(('table',str(lid)),lambda:fd._get('/standings',{'league':lid,'lang':'en'}))
        if table:
            try:
                row['standings']=table_context(table,teams)
            except (ValueError,TypeError,KeyError,AttributeError):
                pass
    if _key(row.get('country')) in ('england','anglia','gbeng','en') and _key(row.get('league')) in ('premierleague','englishpremierleague','englandpremierleague'):
        payload=_cached('FPL',_fpl)
        if payload:
            try:
                row['squads']=squad_context(payload,teams)
            except (ValueError,TypeError,KeyError,AttributeError):
                pass


def scenarios(model):
    """Fixed comparisons computed without consulting any bookmaker payload."""
    h,a=model['lh'],model['la']
    def binary(label,yes,no,p):
        return [label,[[yes,round(100*p,2)],[no,round(100*(1-p),2)]]]
    win,draw,loss=(model[k] for k in ('1','X','2'))
    grid=model['grid']
    both=sum(sum(r[1:]) for r in grid[1:])
    groups=[['Rezultat final',[[k,round(model[k]*100,2)] for k in ('1','X','2')]],
            binary('Ambele marchează','Da','Nu',both),
            binary('Gazdele marchează','Da','Nu',1-sum(grid[0])),
            binary('Oaspeții marchează','Da','Nu',1-sum(r[0] for r in grid))]
    for n in (1,2,3):
        under=sum(p for i,row in enumerate(grid) for j,p in enumerate(row) if i+j<=n)
        groups.append(binary(f'Goluri · {n},5','Sub','Peste',under))
    groups.append(['Șansă dublă · variante suprapuse',
                   [[k,round(v*100,2)] for k,v in [('1X',win+draw),('X2',draw+loss),('12',win+loss)]]])
    return groups
