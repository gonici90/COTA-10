"""Replay the default football pipeline with archived pre-match prices."""
import time
import logging
import adaptive_1x2
import forecast_comparison as fc
import threading
import history_store
import ticket_calibration as calibration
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


def replay_day(day, fixtures, history, target, previous=()):
    rows, results = [], {}
    missing = insufficient = 0
    comparison = dict(n=0, baseline=0., current=0., adjusted=0, adaptive=0., current_hits=0, adaptive_hits=0)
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
            for key, field in [('baseline','baseline_1x2'),('current','predicted_1x2'),('adaptive','adaptive_1x2')]:
                if key != 'baseline':
                    comparison[key+'_hits'] += int(actual[max(range(3),key=diag[field].__getitem__)])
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
    coeff=fc.weights(d for d in previous if d['date']<day)
    alternative,_=engine.build_combo(fc.alternative(rows,coeff),target)
    def signature(ticket):
        return {(leg['fixture_id'],leg['selection']) for leg in (ticket or {}).get('matches',[])}
    # Freeze BOTH tickets before reading any settlement or updating weights.
    candidate=settle(dict(record,leg_results=[]),alternative,results)
    record['changed']=signature(combo)!=signature(alternative)
    record['candidate']=candidate
    record['training'],record['paired_errors']=fc.learn(rows,results,coeff)
    return settle(record,combo,results)


def settle(record,combo,results):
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
    s['brier'] = adaptive_1x2.report(daily) or None
    s['forecast_test']=fc.metrics(daily)
    s.update(mode='V22', selection_audit=calibration.report(daily), note='Simulare cu prețuri de deschidere sau închidere și filtre implicite.',
             unavailable_prices=sum(x['unavailable_prices'] for x in daily),
             insufficient_history=sum(x['insufficient_history'] for x in daily))
    return s


_lock = threading.Lock()
_log = logging.getLogger('uvicorn.error')


def _replay(meta, target, job_id=None, days=20):
    end = meta['end_day']
    key = calibration.key(end,target)
    saved = history_store.load(key,86400) if not meta.get('errors') else None
    daily = saved[1] if saved else []
    if len(daily)<60:
        start = end-timedelta(days=59)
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
        for i in range(len(daily),60):
            day = (start+timedelta(days=i)).isoformat()
            if job_id:
                with bt.JOBS_LOCK:
                    bt.JOBS[job_id].update(current_day=f'Verificare cronologică {i+1}/60 · {day}',
                                           progress=min(days-1,days//3+i*(days-days//3)//60))
            record = replay_day(day, byday[day], history, target,daily)
            calibration.evaluate(record,daily)
            daily.append(record)
            if not meta.get('errors') and len(daily)%10==0:
                history_store.save(key,daily)
    selected = daily[-days:]
    partial = summary(days,target,selected,meta)
    partial['archive_incomplete'] = bool(meta.get('errors'))
    for window in (20,60):
        _log.info('Learn23 days=%s %s',window,adaptive_1x2.report(daily[-window:]))
        _log.info('Comparison22 %s %s %s',window,target,fc.metrics(daily[-window:]))
    _log.info('V22 days=%s target=%s tickets=%s roi=%s raw=%s audit=%s errors=%s',
              days,target,partial['tickets'],partial['roi'],partial['calibration'].get('overall'),
              partial['selection_audit'],len(partial['api_errors']))
    return dict(summary=partial,daily=selected[::-1])


latest_review = None

def audit_cached_archive():
    global latest_review
    # Warm the default audit only from a complete Neon archive. Never call the provider.
    try:
        history_store.initialize()
        with _lock:
            meta = wf._load(None,20,cache_only=True)
            if meta and not meta['errors'] and meta['matches']:
                from ticket_review import review
                daily = _replay(meta,10.,days=60)['daily']
                for n in (20,60):
                    report = review(daily[:n], meta['matches'])
                    _log.info('TicketReview %s %s', n, report)
                latest_review = dict(report, end=daily[0]['date'], start=daily[-1]['date'])
                import market_coverage as mc
                rows, counts, shapes = mc.coverage(meta['matches'], {d['date'] for d in daily}, archived_prices)
                _log.info('Coverage60 %s',counts)
                _log.info('MarketShapes %s',shapes)
            else:
                _log.info('V22 offline audit skipped: archive not complete')
                return
        if daily[0]['date'] == '2026-12-17':
            key = ('market-detail-check', daily[0]['date'])
            if not history_store.load(key,86400):
                history_store.save(key,[dict(started=True)])
                if history_store.load(key,86400):
                    token = wf.fd.BUDGET.set(3)
                    try:
                        for item in mc.sample(rows, archived_prices):
                            _log.info('DetailCheck %s',item)
                    finally:
                        wf.fd.BUDGET.reset(token)
    except Exception as exc:
        _log.warning('V22 offline audit unavailable: %s',type(exc).__name__)


def run_job(job_id, days, target):
    try:
        with _lock:
            meta = wf._load(job_id, days)
            result = _replay(meta,target,job_id,days)
        with bt.JOBS_LOCK:
            bt.JOBS[job_id].update(status='done',finished_at=time.time(),current_day=None,
                                   progress=days,partial=result['summary'],result=result)
            snapshot = dict(bt.JOBS[job_id])
        history_store.save(('bt-result-v21',job_id),[snapshot])
    except Exception as exc:
        with bt.JOBS_LOCK:
            bt.JOBS[job_id].update(status='error', error=f'{type(exc).__name__}: {str(exc)[:500]}',finished_at=time.time())


def install():
    bt._run = run_job

