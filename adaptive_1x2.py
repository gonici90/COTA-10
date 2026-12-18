"""Online three-way classifier. Rebuild from eligible league results on cache miss."""
from collections import defaultdict
from functools import lru_cache
from itertools import groupby
from math import exp, log, tanh

import backtest_pro_walkforward as wf


def probabilities(weights, ratings, h, a):
    gap = ratings.get(h, 0.) - ratings.get(a, 0.)
    features = (1., gap, abs(gap))
    logits = [log(prior) + sum(w*x for w,x in zip(row, features))
              for prior,row in zip((.44,.26,.30), weights)]
    values = [exp(z-max(logits)) for z in logits]
    return tuple(v/sum(values) for v in values), features


@lru_cache(maxsize=96)
def train(games):
    # Partial pooling towards a shared starting slope for newly seen teams.
    prior = ((0.,1.,0.), (0.,0.,-.45), (0.,-1.,0.))
    weights = [list(row) for row in prior]
    ratings = defaultdict(float)
    for _, batch in groupby(games, key=lambda g:g[0]):
        gradient = [[0.]*3 for _ in range(3)]
        changes = defaultdict(float)
        for _,h,a,x,y,*extra in batch:
            p,features = probabilities(weights,ratings,h,a)
            for k,actual in enumerate((x>y,x==y,x<y)):
                for j,v in enumerate(features):
                    gradient[k][j] += (actual-p[k])*v
            # Elo-like residual, with bounded influence of large scorelines.
            error = .7*((x>y)-(x<y)) + .3*tanh((x-y)/2) - (p[0]-p[2])
            if extra and extra[0] is not None:
                error += .30*(extra[0] - .7*((x>y)-(x<y)) - .3*tanh((x-y)/2))
            changes[h] += .104*error
            changes[a] -= .104*error
        # Freeze the entire UTC day's forecasts before incorporating labels.
        for t,delta in changes.items():
            ratings[t] = max(-1.5,min(1.5,.978*ratings[t]+delta))
        for k,row in enumerate(weights):
            for j,rate in enumerate((.012,.045,.02)):
                row[j] += rate*gradient[k][j] - .01*(row[j]-prior[k][j])
    return weights,dict(ratings)


def forecast(history, home, away):
    games = tuple((wf._day(f), *wf._teams(f), *wf._score(f)) for f in history)
    return probabilities(*train(games),home,away)[0]


def report(days):
    records = [day['comparison'] for day in days]
    n = sum(r['n'] for r in records)
    if not n:
        return {}
    out = dict(n=n,adjusted=sum(r['adjusted'] for r in records))
    for key in ('baseline','current','adaptive'):
        out[key] = round(sum(r[key] for r in records)/n,5)
    for key in ('current','adaptive'):
        out[key+'_hits'] = sum(r[key+'_hits'] for r in records)
    return out
