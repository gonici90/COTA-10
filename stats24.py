"""Independent, prior-day 1X2 evaluation. No ticket inputs or prices."""
import logging
import math
import threading
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from itertools import groupby

import adaptive_1x2 as model
import auto_data as fd
import backtest_pro_walkforward as wf
import history_store as db

log = logging.getLogger('uvicorn.error')
FIELDS = {'xg':(1.5, .48), 'shots_on_target':(4,.24), 'shots_off_target':(6,.06),
          'possession':(35,.07), 'dangerous_attacks':(35,.15)}
archives = {}
report = {}
lock = threading.Lock()
next_run = 0


def features(f):
    stats = f.get('statistics') or f.get('stats') or {}
    result = {}
    for key in FIELDS:
        pair = stats.get(key) if isinstance(stats,dict) else None
        if not isinstance(pair,dict):
            continue
        try:
            h,a = (float(str(pair[k]).rstrip('%')) for k in ('home','away'))
        except (KeyError,ValueError,TypeError):
            continue
        if all(math.isfinite(z) and z>=0 for z in (h,a)) and (key!='possession' or 98<=h+a<=102):
            result[key] = (h,a)
    return result


def signal(values):
    if not values:
        return None
    # Missing metrics carry no weight. Shrink sparse evidence towards neutral.
    strength = sum(FIELDS[k][1] for k in values)
    return sum(weight*math.tanh((h-a)/scale) for k,(h,a) in values.items()
               for scale,weight in [FIELDS[k]]) / max(.45,strength)


def compact(f):
    import market_engine as engine
    h,a = engine._teams(f)
    home,away = h.get('name'),a.get('name')
    x,y = wf._score(f)
    day = wf._day(f)
    if not (home and away and day) or None in (x,y) or min(x,y)<0:
        return None
    return dict(id=str(f.get('id') or f.get('fixture_id') or (day,home,away)),
                day=day,h=home,a=away,x=x,y=y,stats=features(f))


def fetch(lid, start, end):
    rows = {}
    for page in range(1,51):
        params = dict(start_time=start,end_time=end,status='finished',include='stats',
                      per_page=50,page=page,lang='en')
        raw = fd._get(f'/leagues/{lid}/fixtures',params)
        fixtures,pag = wf._rows_pag(raw)
        if 'has_more' not in pag:
            raise ValueError('pagination')
        for f in fixtures:
            r = compact(f)
            if r:
                rows[r['id']] = r
        if not pag['has_more']:
            return list(rows.values())
        time.sleep(.15)
    raise ValueError('incomplete')


def sync(lid,today):
    key = ('stats24',str(lid))
    saved = db.load(key,400*86400)
    old = saved[1][0] if saved else archives.get(str(lid),{})
    if old.get('end') == today.isoformat():
        return old
    floor = today-timedelta(days=365)
    start = max(floor,datetime.fromisoformat(old['end']).date()-timedelta(days=3)) if old else floor
    def stamp(d):
        return int(datetime.combine(d,datetime.min.time(),timezone.utc).timestamp())
    try:
        fresh = fetch(lid,stamp(start),stamp(today))
    except fd.HTTPException as e:
        if start!=floor or not str(e.detail).startswith(('5DollarFootballAPI HTTP 400','5DollarFootballAPI HTTP 422')):
            raise
        start += timedelta(days=1)
        fresh = fetch(lid,stamp(start),stamp(today))
    merged = {r['id']:r for r in old.get('rows',[]) if floor.isoformat()<=r['day']<start.isoformat()}
    merged.update({r['id']:r for r in fresh if start.isoformat()<=r['day']<today.isoformat()})
    result = dict(end=today.isoformat(),rows=sorted(merged.values(),key=lambda r:(r['day'],r['id'])))
    db.save(key,[result])
    return result


def game(r):
    return (r['day'],r['h'],r['a'],r['x'],r['y'],signal(r['stats']))


def predict(rows,day,h,a):
    floor = (datetime.fromisoformat(day).date()-timedelta(days=365)).isoformat()
    games = tuple(game(r) for r in rows if floor<=r['day']<day)
    counts = Counter(t for g in games for t in g[1:3])
    if min(counts[h],counts[a])<6:
        return
    return dict(p=model.probabilities(*model.train(games),h,a)[0],n=len(games),
                stats=sum(g[5] is not None for g in games))


def attach(f,row):
    archive = archives.get(wf._league_key(f))
    if archive and archive['end']==datetime.now(timezone.utc).date().isoformat() and wf._day(f):
        import goal_audit
        goal_audit.annotate(row,wf._league_key(f),str(wf._day(f)))
        p = predict(archive['rows'],wf._day(f),*wf._teams(f))
        if p:
            row['model_diagnostics']['v24'] = p
    return row


def evaluate(rows,today):
    out = []
    past = []
    for day,batch in groupby(rows,key=lambda r:r['day']):
        batch = list(batch)
        age = (today-datetime.fromisoformat(day).date()).days
        if 1<=age<=60:
            floor = (today-timedelta(days=age+wf.WARMUP_DAYS)).isoformat()
            recent = tuple(g[:5] for g in past if g[0]>=floor)
            counts = Counter(t for g in recent for t in g[1:3])
            fits = (model.train(recent),model.train(tuple(past)))
            for r in batch:
                h,a = r['h'],r['a']
                if min(counts[h],counts[a])<6:
                    continue
                actual = 0 if r['x']>r['y'] else 2 if r['x']<r['y'] else 1
                pair = []
                for fit in fits:
                    p = model.probabilities(*fit,h,a)[0]
                    pair.append((int(max(range(3),key=p.__getitem__)==actual),
                                 sum((v-(j==actual))**2 for j,v in enumerate(p))))
                out.append((age,*pair))
        past.extend(game(r) for r in batch)
    return out


def metrics(pairs,days):
    sample = [p for p in pairs if p[0]<=days]
    if not sample:
        return {}
    result = dict(n=len(sample))
    for j,key in enumerate(('v23','v24'),1):
        result[key] = dict(hits=sum(p[j][0] for p in sample),
                           brier=round(sum(p[j][1] for p in sample)/len(sample),5))
    return result


def run():
    global report,next_run
    try:
        today = datetime.now(timezone.utc).date()
        if not fd.plan().get('bulk'):
            return
        saved = db.load(('backtest-leagues-v1',),86400)
        leagues = wf._choose_leagues(saved[1] if saved else None)
        pairs,coverage = [],Counter()
        done = total = 0
        for league in leagues:
            lid = str(league['id'])
            try:
                for attempt in range(3):
                    try:
                        data = sync(lid,today)
                        break
                    except fd.HTTPException as e:
                        if e.status_code!=429 or attempt==2:
                            raise
                        time.sleep(62)
                rows = data['rows']
                pairs.extend(evaluate(rows,today))
                archives[lid] = data
                for r in rows:
                    coverage.update(r['stats'].keys())
                done += 1
                total += len(rows)
                report = dict(day=today.isoformat(),done=done,leagues=len(leagues),matches=total,
                              coverage=dict(coverage),short=metrics(pairs,20),long=metrics(pairs,60))
                log.info('Stats24 %s',report)
            except Exception as e:
                log.warning('Stats24 league=%s failed %s %s',lid,type(e).__name__,getattr(e,'status_code',''))
                if getattr(e,'status_code',0) in (401,403,429):
                    break
        if done==len(leagues) and done:
            try:
                import goals28
                goals28.CURRENT=goals28.Model({str(l['id']):archives[str(l['id'])] for l in leagues},today)
                log.info('V28 ready for ticket analysis')
            except Exception:
                log.exception('V28 startup failed')
            import forecast_audit
            forecast_audit.build(leagues,archives,today,game)
            try:
                import trial26
                trial26.run(leagues,archives,today,game)
            except Exception:
                log.exception('Trial26 unavailable')
            import goal_audit
            threading.Thread(target=goal_audit.run,args=(leagues,dict(archives),today),daemon=True).start()
            next_run = datetime.combine(today+timedelta(days=1),datetime.min.time(),timezone.utc).timestamp()
    except Exception as e:
        log.warning('Stats24 unavailable %s',type(e).__name__)
    finally:
        lock.release()


def refresh():
    global next_run
    if db._URL and time.time()>=next_run and lock.acquire(False):
        next_run = time.time()+1800
        threading.Thread(target=run,daemon=True).start()
