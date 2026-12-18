"""Chronological replay on the selected window only. Persist prices, never model outputs."""
from collections import defaultdict
from datetime import timedelta
import backtest_pro_multimarket as replay
import backtest_pro_walkforward as wf
import backtest_engine as bt
import history_store as db
import ticket_calibration as calibration


def enrich(fixtures,day,notify):
    key = ('prematch-detail-v1',day)
    saved = db.load(key, 365*86400)
    cache = {r['id']:r for r in saved[1]} if saved else {}
    changed = 0
    out = []
    try:
        for i,f in enumerate(fixtures,1):
            notify(i,len(fixtures))
            fid = str(f.get('id') or f.get('fixture_id') or '')
            if not fid.isdigit():
                raise ValueError('Lipsește identificatorul necesar pentru cotele detaliate.')
            if fid not in cache:
                full,_ = wf._full_odds(f)
                prices = replay.archived_prices({'odds': full})
                if prices:
                    cache[fid] = dict(id=fid,prices=prices)
                    changed += 1
                if changed >= 5:
                    db.save(key,list(cache.values()))
                    changed=0
            extra = cache.get(fid,{}).get('prices',{})
            prices = {**replay.archived_prices(f), **extra}
            out.append(dict(f,odds=prices,markets=None,bookmakers=None))
    finally:
        if changed:
            db.save(key,list(cache.values()))
    return out


def run(meta,target,job_id,days):
    history, byday = defaultdict(list), defaultdict(list)
    for raw in meta['matches']:
        day = wf._day(raw)
        if day:
            f = replay.live.normalized(replay.engine,raw)
            history[wf._league_key(f)].append(f)
            if None not in wf._score(f):
                byday[day].append(f)
    daily, enriched = [], []
    for offset in range(days):
        day = (meta['end_day']-timedelta(days=days-1-offset)).isoformat()
        def notify(i,n):
            with bt.JOBS_LOCK:
                bt.JOBS[job_id].update(progress=offset,current_day=f'Cote detaliate · {day} · meci {i}/{n}')
        fixtures = enrich(byday[day],day,notify)
        enriched.extend(fixtures)
        record = replay.replay_day(day,fixtures,history,target,daily)
        calibration.evaluate(record,daily)
        daily.append(record)
    result = replay.summary(days,target,daily,dict(meta,matches=enriched,detailed=True))
    result['archive_incomplete'] = bool(meta.get('errors'))
    if not any(result['market_coverage']['prematch'].get(k) for k in ('goal_line','goal_line_fixed','btts','asian_handicap','corner_line','card_line')):
        result['archive_incomplete'] = True
    return dict(summary=result,daily=daily[::-1])
