"""Empirical pre-match score distribution, independent of offered prices."""
from collections import defaultdict, Counter
from datetime import date, timedelta
from math import exp, log, sqrt
from contextvars import ContextVar
import fixture_review as review
import backtest_pro_walkforward as wf

active=ContextVar('football29',default=False)


def profile(rows,side,day):
    def totals(games):
        return dict(n=len(games),gf=sum(g[0] for g in games),ga=sum(g[1] for g in games),
                    form=''.join('V' if x>y else 'E' if x==y else 'Î' for x,y,*_ in games))
    return dict(last=totals(rows[-5:]),venue=totals([g for g in rows if g[2]==side][-5:]))


def estimate(games,day,h,a,details=True):
    # Pre-sorted, completed league matches only. Recheck the day inside the model.
    teams=defaultdict(list)
    counts=Counter()
    meetings=[]
    for d,u,v,x,y,stats in games:
        if d>=day:
            continue
        teams[u].append((x,y,'H',d,stats,v))
        teams[v].append((y,x,'A',d,tuple((b,c) for c,b in stats),u))
        counts[x,y]+=1
        if (u==h and v==a) or (u==a and v==h):
            meetings.append(dict(date=d,home=u,away=v,score=f'{x}–{y}'))
    n=sum(counts.values())
    diag=dict(history_matches=n,home_sample=len(teams[h]),away_sample=len(teams[a]),
              home_venue=sum(r[2]=='H' for r in teams[h]),away_venue=sum(r[2]=='A' for r in teams[a]),
              h2h_matches=len(meetings),engine29=True)
    if min(len(teams[h]),len(teams[a]))<6 or n<30:
        return None,dict(diag,reason='insufficient_team_history')
    # Smooth league scores with independent marginals and a small broad prior.
    side=[Counter(),Counter()]
    for score,num in counts.items():
        for k in (0,1):
            side[k][score[k]]+=num
    size=max(11,1+max(max(s) for s in counts))
    marg=[]
    for k in (0,1):
        prior=[(1+i)*(.43 if k==0 else .38)**i for i in range(size)]
        z=sum(prior)
        marg.append([(side[k][i]+12*v/z)/(n+12) for i,v in enumerate(prior)])
    base=[[(counts[x,y]+60*marg[0][x]*marg[1][y])/(n+60) for y in range(size)] for x in range(size)]
    means=[(sum(k*v for k,v in c.items())+10*prior)/(n+10) for c,prior in zip(side,(1.5,1.2))]
    avg=sum(means)/2
    strength={t:[(sum(g[k] for g in rows)+10*avg)/(len(rows)+10) for k in (0,1)]
              for t,rows in teams.items()}
    def signals(team,rival,venue):
        sums=[0.,0.]
        weight=0.
        for i,(gf,ga,place,d,stats,opp) in enumerate(reversed(teams[team][-18:])):
            w=2**(-i/9)*(1.35 if place==venue else .8)
            # Direct games occur in both team histories. Split their contribution.
            if opp==rival:
                w*=.6
            weight+=w
            for k,goals in enumerate((gf,ga)):
                ref=means[int(place=='A')^k]
                val=min(6,goals)
                shots,xg=stats[0][k],stats[4][k]
                if shots is not None:
                    val=.75*val+.25*min(5,shots*.31)
                if xg is not None:
                    val=.6*val+.4*min(5,xg)
                adj=max(.7,min(1.3,strength[opp][1-k]/max(.1,avg)))
                sums[k]+=w*(val/max(.25,ref)-1-.45*(adj-1))
        return [s/(weight+8) for s in sums]
    hs,vs=signals(h,a,'H'),signals(a,h,'A')
    # Exponential tilt of the observed joint distribution preserves score dependence.
    tilt=[max(-.65,min(.65,.82*(x+y))) for x,y in zip(hs,reversed(vs))]
    grid=[[p*exp(tilt[0]*min(x,6)+tilt[1]*min(y,6)) for y,p in enumerate(row)] for x,row in enumerate(base)]
    z=sum(map(sum,grid))
    grid=[[p/z for p in row] for row in grid]
    lh=sum(i*sum(r) for i,r in enumerate(grid))
    la=sum(j*p for r in grid for j,p in enumerate(r))
    m=dict(zip(('1','X','2'),review.rates(grid)[:3]),lh=lh,la=la,grid=grid,reference=base)
    if details:
        diag['review']=dict(home=review.profile(teams[h],'H',day)[1],away=review.profile(teams[a],'A',day)[1])
        diag['evidence']=dict(home=profile(teams[h],'H',day),away=profile(teams[a],'A',day),meetings=meetings[-6:])
        diag['league_goals']=round(sum((x+y)*num for (x,y),num in counts.items())/n,2)
        diag['signals']=[round(s,3) for s in (*hs,*vs)]
        diag['high_scores']=[sum((x+y>=k)*num for (x,y),num in counts.items()) for k in (4,5)]
    return m,diag


def compare(picks,base,settle,handicap):
    rates=review.rates(base)
    ref=dict(zip(('1','X','2','GG'),rates))
    ref['NG']=1-ref['GG']
    totals=review.totals(base)
    for pick in picks:
        key=pick['market']
        p=ref.get(key)
        if key.startswith(('Over ','Under ')):
            p=settle(totals,float(key.split()[1]),key.startswith('Over'))[0]
        if key.startswith('AH '):
            p=handicap(base,float(key.split()[-1]),home=key.startswith('AH Home'))[0]
        if p is None:
            pick['informational']=True
            continue
        pick['source']='V29'
        pick['league_pct']=round(100*p,2)
        change=pick['model_fraction']-p
        pick['delta_pp']=round(100*change,2)
        # An operational abstention rule, not a significance test.
        pick['informational']=change<.03 or pick['model_fraction']<.5
        if key.startswith(('Over ','Under ')) and float(key.split()[1])>=4.5:
            pick['informational']=True


def audit(paired,history,today):
    import goal_audit as ga
    import logging
    games={lid:[review.packet(f) for f in fs] for lid,fs in history.items()}
    byid={(lid,str(f["id"])):g for lid,fs in history.items() for f,g in zip(fs,games[lid])}
    rows=[]
    four=[]
    for d,lid,p,y,fid in paired:
        lookup=byid.get((lid,str(fid)))
        if not lookup or lookup[0]!=d or ga.outcome(*lookup[3:5])!=y:
            continue
        start=str(date.fromisoformat(d)-timedelta(days=wf.WARMUP_DAYS))
        m,_=estimate((g for g in games[lid] if start<=g[0]<d),d,*lookup[1:3],details=False)
        if m:
            rows.append((d,lid,p,ga.probabilities(m),y))
            four.append((d,sum(v for k,v in review.totals(m['grid']) if k<=4),int(sum(lookup[3:5])<=4)))
    out='<h2>V29 · scoruri observate în ligă</h2><p>Simulare cronologică pe aceleași meciuri. Precizia măsoară alegerea între sub și peste la 50%. Eroarea Brier mai mică indică estimări mai bune. Nu sunt rezultate ale biletelor.</p>'
    for start,end in ((120,60),(60,0)):
        lo,hi=str(today-timedelta(days=start)),str(today-timedelta(days=end))
        group=[r for r in rows if lo<=r[0]<hi]
        if not group:
            continue
        out+=f'<h3>{lo} – {date.fromisoformat(hi)-timedelta(days=1)}</h3><p>Mereu sub 3,5 · {sum(r[4][2] for r in group)}/{len(group)}</p>'
        out+=ga.table(group,uncertainty=True,version='29')
        logging.getLogger('uvicorn.error').info('Audit29 baseline %s under35=%s',lo,sum(r[4][2] for r in group))
        group4=[(p,y) for day,p,y in four if lo<=day<hi]
        hits=sum((p>=.5)==y for p,y in group4)
        naive=sum(y for p,y in group4)
        out+=f'<p>Sub/peste 4,5 · V29 {hits}/{len(group4)}. Mereu sub 4,5 · {naive}/{len(group4)}.</p>'
        logging.getLogger('uvicorn.error').info('Audit29 %s 4.5 n=%s hit=%s naive=%s',lo,len(group4),hits,naive)
        for i in range(4):
            scores=[ga.stats(group,i,k) for k in (2,3)]
            logging.getLogger('uvicorn.error').info('Audit29 %s i=%s n=%s old/new=%s',lo,i,len(group),[(v['hits'],round(v['brier'],5)) for v in scores])
    return out


def prospective(history):
    import goal_audit as ga
    class Trial:
        def estimate(self,lid,day,h,a):
            start=str(date.fromisoformat(day)-timedelta(days=wf.WARMUP_DAYS))
            packets=(review.packet(f) for f in history[lid] if start<=f['date']<day)
            m,_=estimate(packets,day,h,a,False)
            return ga.probabilities(m) if m else None
    n,confirmed=ga.prospective(Trial(),history,'v29.0')
    import logging
    logging.getLogger('uvicorn.error').info('V29 forward saved=%s confirmed=%s',n,len(confirmed))
    if n is None:
        return '<p>Stocarea V29 este indisponibilă.</p>'
    return (f'<h2>V29 · înregistrate înainte de meci</h2><p>{n} prognoze salvate · {len(confirmed)} rezultate confirmate. Monitorizare zilnică pe programul ligilor din arhivă.</p>'
            +ga.table(confirmed,uncertainty=True,version='29'))
