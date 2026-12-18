"""Measure historical market availability separately from ticket composition."""
from collections import Counter
import backtest_engine as bt
import backtest_pro_walkforward as wf


def coverage(fixtures, dates, prices):
    rows = [f for f in fixtures if wf._day(f) in dates and None not in wf._score(f)]
    raw, accepted, shapes = Counter(), Counter(), {}
    for f in rows:
        markets = bt._extract_inline_odds(f)
        raw.update(markets.keys())
        accepted.update(k for k,v in prices(f).items() if v)
        for k,v in markets.items():
            if k not in shapes and isinstance(v,dict):
                shapes[k] = list(v)[:8]
    return rows, dict(n=len(rows), raw=dict(raw), prematch=dict(accepted)), shapes


def sample(rows, prices):
    leagues, samples = set(), []
    for f in reversed(rows):
        lid = wf._league_key(f)
        if lid in leagues or not prices(f) or not str(f.get('id') or f.get('fixture_id')).isdigit():
            continue
        leagues.add(lid)
        full,_ = wf._full_odds(f)
        samples.append(dict(inline=sorted(prices(f)), detail=sorted(full),
                            prematch=sorted(k for k,v in prices({'odds': full}).items() if v)))
        if len(samples) == 3:
            break
    return samples
