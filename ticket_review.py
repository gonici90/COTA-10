"""Reconcile frozen simulations against the same archive, without provider requests."""
from collections import defaultdict
from math import prod, isclose
import forecast_comparison as fc
import backtest_engine as bt
import backtest_pro_walkforward as wf
import market_engine as engine
import football_independent_live as live


def review(days, fixtures):
    index = defaultdict(list)
    dates = {d['date'] for d in days}
    for raw in fixtures:
        date = wf._day(raw)
        if date in dates:
            f = live.normalized(engine, raw)
            league = f['league'].get('name') or wf._league_key(f)
            index[date, league, ' – '.join(wf._teams(f))].append(f)
    groups = defaultdict(list)
    counts = dict(unmatched=0, score_errors=0, settlement_errors=0, joint_errors=0,
                  total_errors=0, unsettled=0, wins=0, all_positive=0, tickets=0)
    for d in days:
        if d['status'] == 'NO_TICKET':
            continue
        legs = d['leg_results']
        if d['status'] == 'UNSETTLED' or not legs or len(legs) != d['legs']:
            counts['unsettled'] += 1
            continue
        counts['tickets'] += 1
        counts['wins'] += d['status'] == 'WIN'
        counts['all_positive'] += all(x['return_factor'] > 1 for x in legs)
        joint = 100 * prod(x['model_probability']/100 for x in legs)
        counts['joint_errors'] += abs(joint - d['estimated_probability']) > .000501
        profit = round(bt.STAKE * (prod(x['return_factor'] for x in legs)-1), 2)
        status = 'WIN' if profit > 0 else 'LOSE' if profit < 0 else 'PUSH'
        counts['total_errors'] += profit != d['profit'] or status != d['status']
        for leg in legs:
            for name in ('total', fc.family(leg['selection'])):
                groups[name].append(leg)
            found = index[d['date'], leg['league'], leg['match']]
            if len(found) != 1:
                counts['unmatched'] += 1
                continue
            h,a = wf._score(found[0])
            counts['score_errors'] += f'{h}-{a}' != leg['score']
            value = bt._settle_selection(leg['selection'], leg['odds'], found[0])
            counts['settlement_errors'] += value is None or not isclose(value,leg['return_factor'])
    def stats(rows):
        n = len(rows)
        hits = sum(x['return_factor'] > 1 for x in rows)
        return dict(n=n, hits=hits, predicted=round(sum(x['model_probability'] for x in rows)/n,1),
                    observed=round(100*hits/n,1), pushes=sum(x['return_factor']==1 for x in rows))
    return dict(counts, groups={k:stats(v) for k,v in groups.items()})
