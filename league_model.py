"""Goal forecasts trained only on a caller's pre-filtered, chronological UTC window."""
from collections import defaultdict
from functools import lru_cache
from itertools import groupby
import math

import backtest_pro_walkforward as wf


def _fit(games):
    """Poisson attack and conceded-goal multipliers with Gamma shrinkage to 1."""
    n = len(games)
    means = [(sum(g[i] for g in games) + 20*prior)/(n+20)
             for i,prior in [(3,1.45),(4,1.18)]]
    events = [(team, rival, goals, mean)
              for _,h,a,x,y in games
              for team,rival,goals,mean in [(h,a,x,means[0]),(a,h,y,means[1])]]
    scored, conceded = defaultdict(float), defaultdict(float)
    for team,rival,goals,_ in events:
        scored[team] += goals
        conceded[rival] += goals
    attack, defence = {}, {}
    prior = 10.0
    for _ in range(10):
        exposure = defaultdict(float)
        for t,r,_,mu in events:
            exposure[t] += mu * defence.get(r,1.)
        attack = {t:(prior+scored[t])/(prior+e) for t,e in exposure.items()}
        exposure = defaultdict(float)
        for t,r,_,mu in events:
            exposure[r] += mu * attack[t]
        defence = {r:(prior+conceded[r])/(prior+e) for r,e in exposure.items()}
    return means, attack, defence


def _rates(fit, home, away):
    means, attack, defence = fit
    return tuple(max(.2,min(4.,mu*attack.get(t,1.)*defence.get(r,1.)))
                 for mu,t,r in [(means[0],home,away),(means[1],away,home)])


def _mix(a,b,w):
    return tuple(x+w*(y-x) for x,y in zip(a,b))


def _loss(rates, goals):
    return sum(mu-goal*math.log(mu) for mu,goal in zip(rates,goals))


def _fixture(g):
    _,h,a,x,y=g
    return dict(league={'id':'single-league'},teams=dict(home=h,away=a),goals=dict(home=x,away=y))


@lru_cache(maxsize=64)
def _train(games):
    # Refit before each block. Never split a UTC day across fitting and scoring.
    # No odds, target-fixture scores or ticket returns enter the fit.
    state = wf.State()
    seen, pairs, trials = [], defaultdict(list), []
    fit = None
    for _,day in groupby(games,key=lambda g:g[0]):
        day = list(day)
        if len(seen)>=max(40,len(games)-100):
            if fit is None or len(seen)-fit_n>=20:
                fit,fit_n = _fit(seen),len(seen)
            for g in day:
                _,h,a,x,y = g
                m=state.predict(_fixture(g))
                if not m:
                    continue
                prev=pairs[frozenset((h,a))][-6:]
                diffs=[d if first==h else -d for first,d in prev]
                adj=max(-.18,min(.18,.055*sum(diffs)/max(1,len(diffs))))
                base=(max(.2,min(4.,m['lh']+adj)),max(.2,min(4.,m['la']-adj)))
                trials.append((base,_rates(fit,h,a),(x,y)))
        for g in day:
            _,h,a,x,y=g
            state.update(_fixture(g))
            pairs[frozenset((h,a))].append((h,x-y))
            seen.append(g)
    # Penalize large departures from the corrected baseline on small samples.
    weight=0.
    if len(trials)>=40:
        def score(w):
            return sum(_loss(_mix(a,b,w),y) for a,b,y in trials)+2*w*w
        weight=min((0.,.25,.5,.75,1.),key=score)
    return weight,len(trials),_fit(games) if weight else None


def forecast(history, home, away, base):
    games=tuple((wf._day(f),*wf._teams(f),*wf._score(f)) for f in history)
    weight,n,fit=_train(games)
    rates=_mix(base,_rates(fit,home,away),weight) if weight else base
    return rates,dict(league_weight=weight,validation_matches=n)
