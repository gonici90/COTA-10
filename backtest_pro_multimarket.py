"""Replay the default football pipeline with archived pre-match prices."""
import time
import logging
from collections import defaultdict
from datetime import timedelta

import backtest_engine as bt
import backtest_pro_walkforward as wf
import backtest_pro_bucketcal as reporting
import football_independent_live as live
import market_engine as engine


def archived_prices(f):
    markets = wf._inline_odds(f)
    return {key: value for key, value in markets.items()
            if (key == 'goal_line_fixed' and isinstance(value, list))
            or (isinstance(value, dict) and isinstance(value.get('closing') or value.get('opening'), dict))}


def replay_day(day, fixtures, history, target):
    rows, results = [], {}
    missing = insufficient = 0
    comparison = dict(n=0, baseline=0., current=0., adjusted=0)
    for f in fixtures:
        if None in wf._score(f):
            continue
        prices = archived_prices(f)
        row = live.analyze(engine, f, history[wf._league_key(f)], prices)
        diag = row['model_diagnostics']
        if 'predicted_1x2' in diag:
            h, a = wf._score(f)
            actual = (h > a, h == a, h < a)
            comparison['n'] += 1
            comparison['adjusted'] += int(diag['league_weight'] > 0)
            for key, field in [('baseline','baseline_1x2'),('current','predicted_1x2')]:
                comparison[key] += sum((p-y)**2 for p,y in zip(diag[field], actual))
        if not prices:
            missing += 1
        elif row['best_market']:
            rows.append(row)
            results[row['fixture_id']] = f
        elif row['model_diagnostics'].get('reason'):
            insufficient += 1
        else:
            missing += 1
    rows.sort(key=lambda r: (r['best_market']['recommendation_score'],
                             r['best_market']['probability']), reverse=True)
    combo, _ = engine.build_combo(rows, target)
    record = dict(date=day, requested_odds=target, fixtures=len(fixtures),
                  analyzed=len(rows), comparison=comparison, unavailable_prices=missing,
                  insufficient_history=insufficient, actual_odds=None, legs=0,
                  profit=0., status='NO_TICKET', leg_results=[])
    if not combo:
        return record
    record.update(actual_odds=combo['combined_odds'], legs=len(combo['matches']),
                  estimated_probability=combo['estimated_joint_probability'])
    factor = 1.
    for leg in combo['matches']:
        f = results[leg['fixture_id']]
        ret = bt._settle_selection(leg['selection'], leg['odds'], f)
        if ret is None:
            record['status'] = 'UNSETTLED'
            return record
        factor *= ret
        h, a = wf._score(f)
        record['leg_results'].append(dict(
            match=f"{leg['home']} – {leg['away']}", score=f"{h}-{a}",
            selection=leg['selection'], odds=leg['odds'], league=f['league'].get('name') or wf._league_key(f),
            model_probability=leg['ticket_probability'], return_factor=ret))
    profit = round(bt.STAKE * (factor - 1), 2)
    record.update(profit=profit, return_factor=round(factor, 4),
                  status='WIN' if profit > 0 else 'LOSE' if profit < 0 else 'PUSH')
    return record


class Accuracy:
    """Compare probability of a positive return with observed positive returns."""
    def __init__(self, daily):
        self.values = []
        self.groups = {k: defaultdict(list) for k in ('bands', 'markets', 'leagues')}
        for row in daily:
            if row['status'] not in ('WIN', 'LOSE', 'PUSH'):
                continue
            for leg in row['leg_results']:
                p = leg['model_probability']
                self.values.append((p, leg['return_factor'] > 1))
                band = min(90, int(p // 10) * 10)
                market = leg['selection'].split()[0]
                for key, name in [('bands', f'{band}–{band+10}%'), ('markets', market),
                                  ('leagues', leg['league'])]:
                    self.groups[key][name].append((p, leg['return_factor'] > 1))

    def diagnostics(self):
        def stats(values):
            n = len(values)
            return dict(n=n, predicted=round(sum(p for p, _ in values)/n, 1),
                        observed=round(100*sum(w for _, w in values)/n, 1))
        result = {key: {k: stats(v) for k, v in sorted(group.items())}
                  for key, group in self.groups.items()}
        if self.values:
            result['overall'] = stats(self.values)
        return result


def summary(days, target, daily, meta):
    s = reporting._summary(days, target, daily, meta, Accuracy(daily))
    total = sum(d['comparison']['n'] for d in daily)
    if total:
        s['brier'] = dict(n=total,adjusted=sum(d['comparison']['adjusted'] for d in daily))
        for key in ('baseline','current'):
            s['brier'][key] = round(sum(d['comparison'][key] for d in daily)/total,5)
    s.update(mode='V20', note='Simulare cu prețuri de deschidere sau închidere și filtre implicite.',
             unavailable_prices=sum(x['unavailable_prices'] for x in daily),
             insufficient_history=sum(x['insufficient_history'] for x in daily))
    return s


def run_job(job_id, days, target):
    try:
        meta = wf._load(job_id, days)
        end = meta['end_day']
        start = end - timedelta(days=days-1)
        history, byday = defaultdict(list), defaultdict(list)
        for f in meta['matches']:
            day = wf._day(f)
            if not day:
                continue
            f = live.normalized(engine, f)
            if not f.get('id') and not f.get('fixture_id'):
                f['fixture_id'] = str((day, wf._league_key(f), wf._teams(f)))
            history[wf._league_key(f)].append(f)
            byday[day].append(f)
        daily = []
        for i in range(days):
            day = (start + timedelta(days=i)).isoformat()
            daily.append(replay_day(day, byday[day], history, target))
            partial = summary(days, target, daily, meta)
            with bt.JOBS_LOCK:
                bt.JOBS[job_id].update(current_day=day, progress=i+1, partial=partial)
        logging.getLogger('uvicorn.error').info(
            'Backtest v20 days=%s target=%s tickets=%s wins=%s roi=%s brier=%s calibration=%s errors=%s',
            days, target, partial['tickets'], partial['wins'], partial['roi'], partial.get('brier'),
            partial['calibration'].get('overall'), len(partial['api_errors']))
        with bt.JOBS_LOCK:
            bt.JOBS[job_id].update(status='done', finished_at=time.time(), current_day=None,
                                   result=dict(summary=partial, daily=daily[::-1]))
    except Exception as exc:
        with bt.JOBS_LOCK:
            bt.JOBS[job_id].update(status='error', error=f'{type(exc).__name__}: {str(exc)[:500]}',
                                   finished_at=time.time())


def install():
    bt._run = run_job

