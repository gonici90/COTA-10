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


