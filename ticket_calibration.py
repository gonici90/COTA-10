"""Post-selection reliability audit. Never drives ticket construction or settlement."""
from datetime import datetime, timezone, timedelta
import math
import statistics
import history_store

VERSION = 'v22-1'

def logit(p):
    p = max(.001, min(.999,p))
    return math.log(p/(1-p))


def estimate(params, percent):
    a,b = params
    return 1/(1+math.exp(-a-b*logit(percent/100)))


def observations(days):
    for day in days:
        if day['status'] in ('WIN','LOSE','PUSH'):
            for leg in day['leg_results']:
                yield day['date'],leg['model_probability'],int(leg['return_factor']>1)


def fit(days):
    # Regularized logistic recalibration. Shrink toward the identity map.
    data=list(observations(days))
    if len(data)<30 or len({d for d,_,_ in data})<10:
        return None
    a,b=0.,1.
    for _ in range(25):
        ga,gb=10*a,10*(b-1)
        aa,ab,bb=10.,0.,10.
        for _,p,y in data:
            x=logit(p/100)
            q=estimate((a,b),p)
            v=q*(1-q)
            ga+=q-y
            gb+=x*(q-y)
            aa+=v
            ab+=v*x
            bb+=v*x*x
        det=aa*bb-ab*ab
        na=max(-2.,min(2.,a-(bb*ga-ab*gb)/det))
        nb=max(0.,min(2.,b-(aa*gb-ab*ga)/det))
        if abs(na-a)+abs(nb-b)<1e-8:
            break
        a,b=na,nb
    return a,b


def evaluate(day, prior):
    # Make the complete forecast for a UTC date before that date can enter training.
    params=fit([d for d in prior if d['date']<day['date']])
    for leg in day['leg_results']:
        if params is not None:
            leg['audit_probability']=round(100*estimate(params,leg['model_probability']),4)


def report(days):
    pairs=[]
    by_day=[]
    for day in days:
        if day['status'] not in ('WIN','LOSE','PUSH'):
            continue
        change=[]
        for leg in day['leg_results']:
            if 'audit_probability' not in leg:
                continue
            p=leg['model_probability']/100
            q=leg['audit_probability']/100
            y=int(leg['return_factor']>1)
            pairs.append((p,q,y))
            change.append((q-y)**2-(p-y)**2)
        if change:
            by_day.append(statistics.mean(change))
    if not pairs:
        return {'n':0,'active':False}
    raw,adj,y=zip(*pairs)
    brier=lambda ps: statistics.mean((p-t)**2 for p,t in zip(ps,y))
    # A cautious eligibility rule, not a significance test.
    active=(len(pairs)>=30 and len(by_day)>=10 and brier(adj)<brier(raw)
            and statistics.mean(by_day)+2*statistics.stdev(by_day)/math.sqrt(len(by_day))<0)
    return dict(n=len(pairs),days=len(by_day),active=active,
                raw=round(100*statistics.mean(raw),1),adjusted=round(100*statistics.mean(adj),1),
                observed=round(100*statistics.mean(y),1),
                raw_brier=round(brier(raw),5),adjusted_brier=round(brier(adj),5))


def key(end,target):
    return (VERSION,'replay',str(end),float(target))


def attach(result,day,target):
    combo=result.get('suggested_combo')
    if not combo:
        return
    today=datetime.now(timezone.utc).date()
    if day!=today.isoformat():
        return
    saved=history_store.load(key(today-timedelta(days=1),target),86400)
    if not saved or len(saved[1])!=60:
        return
    days=saved[1]
    audit=report(days[-20:])
    combo['audit']=audit
    params=fit(days)
    if not audit['active'] or params is None:
        return
    for leg in combo['matches']:
        leg['audit_probability']=round(100*estimate(params,leg['ticket_probability']),1)
