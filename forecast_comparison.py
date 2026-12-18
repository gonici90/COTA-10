"""Chronological, paired forecast comparison on the same archived fixtures."""
from collections import defaultdict
import backtest_engine as bt


def family(label):
    k=label.split()[0]
    if k in ('1','X','2'):
        return '1X2'
    if k in ('GG','NG'):
        return 'BTTS'
    if k in ('Under','Over'):
        return 'Goals'
    return k


def weights(previous):
    # Minimise squared prediction error with regularisation towards equal weights.
    totals=defaultdict(lambda:[0.,0.])
    for day in previous:
        for name,(xy,xx) in day['training'].items():
            totals[name][0]+=xy
            totals[name][1]+=xx
    return {name:max(0.,min(1.,(.5+xy)/(1.+xx))) for name,(xy,xx) in totals.items()}


def alternative(rows,coeff):
    changed=[]
    for row in rows:
        markets=[]
        for p in row['markets']:
            m=p['model_fraction']
            ref=p['reference_positive']
            w=coeff.get(family(p['market']),.5)
            q=m+w*(ref-m)
            markets.append(dict(p,model_fraction=q,probability=round(q*100,1),
                                ticket_probability=round(q*100,2),recommendation_score=100*q))
        changed.append(dict(row,markets=markets))
    return changed


def learn(rows,results,coeff):
    # One unit of weight per fixture and family, regardless of available lines.
    stats=defaultdict(lambda:[0.,0.])
    errors=[0.,0.,0]
    for row in rows:
        groups=defaultdict(list)
        for p in row['markets']:
            if p['suspicious']:
                continue
            ret=bt._settle_selection(p['market'],p['bookmaker_odds'],results[row['fixture_id']])
            if ret is None:
                continue
            m=p['model_fraction']
            d=p['reference_positive']-m
            err=int(ret>1)-m
            groups[family(p['market'])].append((d,err))
        for name,items in groups.items():
            n=len(items)
            w=coeff.get(name,.5)
            stats[name][0]+=sum(d*err for d,err in items)/n
            stats[name][1]+=sum(d*d for d,err in items)/n
            errors[0]+=sum(e*e for d,e in items)/n
            errors[1]+=sum((e-w*d)**2 for d,e in items)/n
            errors[2]+=1
    return dict(stats),errors


def metrics(days):
    def describe(data):
        valid=[d for d in data if d['status'] in ('WIN','LOSE','PUSH')]
        legs=[leg for d in valid for leg in d['leg_results']]
        hits=sum(x['return_factor']>1 for x in legs)
        brier=sum((x['model_probability']/100-(x['return_factor']>1))**2 for x in legs)
        return dict(tickets=len(valid),wins=sum(d['status']=='WIN' for d in valid),
                    legs=len(legs),hits=hits,profit=round(sum(d['profit'] for d in valid),2),
                    score=round(brier/len(legs),5) if legs else None,
                    unsettled=sum(d['status']=='UNSETTLED' for d in data))
    days=[d for d in days if 'candidate' in d]
    if not days:
        return None
    a,b,n=map(sum,zip(*(d['paired_errors'] for d in days)))
    return dict(days=len(days),changed=sum(d['changed'] for d in days),
                original=describe(days),candidate=describe([d['candidate'] for d in days]),
                paired_n=n,paired_old=round(a/n,5) if n else None,paired_new=round(b/n,5) if n else None)
