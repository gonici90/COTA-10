"""Experimental evaluation only. Never returns selections or changes the live model."""
from collections import Counter, defaultdict
from datetime import date, timedelta
from html import escape
from itertools import groupby
import json
import logging
import math
import time

import adaptive_1x2 as base
import backtest_pro_walkforward as wf
import history_store as db
import prospective26
import archive26

log = logging.getLogger('uvicorn.error')
report = None


def features(history,h,a,day):
    # League and team statistics from matches strictly before this UTC day.
    recent = (date.fromisoformat(day)-timedelta(days=wf.WARMUP_DAYS)).isoformat()
    teams = {h:[],a:[]}
    freq = [13.,8.,9.]
    for g in history:
        d,u,v,x,y,s = g
        freq[0 if x>y else 2 if x<y else 1] += 1
        if d<recent:
            continue
        for t,gf,ga,sign in ((u,x,y,1),(v,y,x,-1)):
            if t in teams:
                teams[t].append((gf,ga,int(gf==ga),s*sign if s is not None else None,sign))
    if min(map(len,teams.values()))<6:
        return
    naive = tuple(x/sum(freq) for x in freq)
    p = base.probabilities(*base.train(tuple(history)),h,a)[0]
    vector = [*p,*naive,abs(p[0]-p[2])]
    for k in (5,15):
        for j in range(4):
            averages=[]
            for t in (h,a):
                vals=[r[j] for r in teams[t][-k:] if r[j] is not None]
                averages.append(sum(vals)/len(vals) if vals else math.nan)
            vector.extend([*averages,averages[0]-averages[1]])
    return naive,p,vector


def examples(archives,game,today):
    samples,history = [],{}
    for lid,data in sorted(archives.items()):
        past = history[lid] = []
        for day,group in groupby(sorted(data['rows'],key=lambda r:r['day']),key=lambda r:r['day']):
            if day>=today.isoformat():
                break
            batch=list(group)
            for row in batch:
                f=features(past,row['h'],row['a'],day)
                if f:
                    x,y=row['x'],row['y']
                    samples.append((day,lid,0 if x>y else 2 if x<y else 1,f))
            past.extend(game(r) for r in batch)
    return sorted(samples,key=lambda r:r[0]),history


def predict(train,test):
    import numpy as np
    import xgboost as xgb
    if not test:
        return []
    if not train or max(r[0] for r in train)>=min(r[0] for r in test):
        raise ValueError('training window overlaps evaluation')
    def matrix(rows,fit):
        return xgb.DMatrix(np.asarray([r[3][2] for r in rows],dtype='float32'),
            label=[r[2] for r in rows] if fit else None,
            base_margin=np.log(np.asarray([r[3][1] for r in rows],dtype='float32')),nthread=1)
    booster=xgb.train(dict(objective='multi:softprob',num_class=3,tree_method='hist',
                           max_depth=2,eta=.045,min_child_weight=15,reg_lambda=15,
                           max_bin=32,nthread=1,seed=26),matrix(train,True),num_boost_round=32)
    return booster.predict(matrix(test,False)).tolist()


def backtest(samples,today,offsets=range(180,0,-10)):
    records=[]
    # Refresh the trees every ten days in the simulation. Inputs update daily.
    for offset in offsets:
        start=(today-timedelta(days=offset)).isoformat()
        end=(today-timedelta(days=offset-10)).isoformat()
        train=[r for r in samples if r[0]<start]
        test=[r for r in samples if start<=r[0]<end]
        if len(train)<100:
            continue
        for (day,lid,y,f),p in zip(test,predict(train,test)):
            records.append((day,lid,y,(*f[:2],p)))
    return records


def metrics(rows):
    if not rows:
        return dict(n=0)
    out=dict(n=len(rows))
    for j,key in enumerate(('simple','v24','v26')):
        hits,loss,draw = 0,0.,0.
        for _,_,y,probs in rows:
            p=probs[j]
            hits+=int(max(range(3),key=p.__getitem__)==y)
            loss+=sum((v-(i==y))**2 for i,v in enumerate(p))
            draw+=(p[1]-(y==1))**2
        out[key]=(hits,round(loss/len(rows),5),round(draw/len(rows),5))
    return out


# Separate insert-only tables. Never replace a prediction or settled result.
FORECASTS="""CREATE TABLE IF NOT EXISTS cota26_forecasts(
 fid text PRIMARY KEY, created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 kickoff timestamptz NOT NULL, lid text NOT NULL, home text NOT NULL, away text NOT NULL,
 probabilities jsonb NOT NULL, CHECK (created_at < kickoff))"""
RESULTS="""CREATE TABLE IF NOT EXISTS cota26_results(
 fid text PRIMARY KEY REFERENCES cota26_forecasts, outcome int NOT NULL CHECK(outcome BETWEEN 0 AND 2))"""
INSERT="""INSERT INTO cota26_forecasts(fid,kickoff,lid,home,away,probabilities)
 SELECT x.fid,to_timestamp(x.ts),x.lid,x.h,x.a,x.p
 FROM jsonb_to_recordset(%s::jsonb) AS x(fid text,ts bigint,lid text,h text,a text,p jsonb)
 WHERE to_timestamp(x.ts)>clock_timestamp()+interval '1 minute'
 ON CONFLICT DO NOTHING"""
SETTLE="""INSERT INTO cota26_results(fid,outcome)
 SELECT f.fid,x.y FROM cota26_forecasts f JOIN jsonb_to_recordset(%s::jsonb)
 AS x(fid text,lid text,h text,a text,d date,y int)
 ON f.fid=x.fid AND f.lid=x.lid AND f.home=x.h AND f.away=x.a
 AND (f.kickoff AT TIME ZONE 'UTC')::date=x.d
 WHERE f.kickoff<clock_timestamp() ON CONFLICT DO NOTHING"""
def scheduled(fixtures,history,samples,day):
    import market_engine as engine
    pending,items=[],[]
    for f in fixtures:
        lid=wf._league_key(f)
        fid=f.get('id') or f.get('fixture_id')
        if not fid or lid not in history or wf._day(f)!=day:
            continue
        ts=engine._kickoff_ts(f)
        if not ts or ts<=time.time()+60:
            continue
        h,a=wf._teams(f)
        feat=features(history[lid],h,a,day)
        if feat:
            pending.append((day,lid,None,feat))
            items.append(dict(fid=str(fid),lid=lid,h=h,a=a,ts=int(ts)))
    for item,row,p in zip(items,pending,predict(samples,pending)):
        item['p']=[*row[3][:2],p]
    return items


def forward(archives,history,samples,today):
    import auto_data as fd
    db._query(FORECASTS)
    db._query(RESULTS)
    finished=[dict(fid=r['id'],lid=lid,h=r['h'],a=r['a'],d=r['day'],
                   y=0 if r['x']>r['y'] else 2 if r['x']<r['y'] else 1)
              for lid,data in archives.items() for r in data['rows']]
    db._query(SETTLE,(json.dumps(finished),))
    for delta in (0,1):
        day=(today+timedelta(days=delta)).isoformat()
        try:
            items=scheduled(fd._fixtures(day,False),history,samples,day)
            if items:
                db._query(INSERT,(json.dumps(items,allow_nan=False),))
        except Exception as exc:
            log.warning('Trial26 schedule %s %s',day,type(exc).__name__)
    return prospective26.read(db,metrics)


def run(leagues,archives,today,game):
    global report
    selected={str(l['id']):archives[str(l['id'])] for l in leagues}
    samples,history=examples(selected,game,today)
    rows=backtest(samples,today)
    older=backtest(samples,today,range(370,180,-10))
    raw=sum(len(data['rows']) for data in selected.values())
    archive=archive26.summarize(older,rows,raw,samples,metrics)
    log.info('Archive26 %s',archive)
    groups=defaultdict(list)
    for r in rows:
        groups[r[1]].append(r)
    by_league=[]
    for league in leagues:
        lid=str(league['id'])
        by_league.append((str(league.get('name') or lid),metrics(groups[lid])))
    windows=[]
    for offset in (0,60,120):
        start=(today-timedelta(days=offset+60)).isoformat()
        end=(today-timedelta(days=offset+1)).isoformat()
        score=metrics([r for r in rows if start<=r[0]<=end])
        windows.append((start+' – '+end,score))
        log.info('Trial26 window %s %s',start,score)
    summary=metrics(rows)
    log.info('Trial26 total %s train=%s',summary,len(samples))
    report=(windows,summary,by_league,None,archive)
    live=forward(selected,history,samples,today)
    report=(windows,summary,by_league,live,archive)
    log.info('Trial26 prospective %s',live)


def page():
    html="""<!doctype html><html lang="ro"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>V26 · Evaluare</title><style>
    body{background:#071510;color:#e0f2e9;font:16px/1.5 system-ui;margin:auto;max-width:760px;padding:16px}
    a,h2{color:#8ce4b4}table{width:100%;border-collapse:collapse;font-size:14px}
    td,th{padding:7px 2px;text-align:right;border-bottom:1px solid #264437}
    td:first-child,th:first-child{text-align:left}p{color:#b4cfc3}</style>
    <a href="/">← COTA 10</a><h1>V26 · Evaluare 1X2</h1>
    <p>V26 folosește XGBoost pentru a ajusta estimările V24. Referința simplă folosește frecvența rezultatelor din ligă, cu o corecție pentru eșantioane mici. Comparația privește meciuri individuale.</p>"""
    if report is None:
        return html+'<meta http-equiv="refresh" content="45"><p>Raport indisponibil momentan. Pagina se reîncarcă automat.</p></html>'
    windows,total,leagues,live,archive=report
    def table(score):
        n=score['n']
        if not n:
            return '<p>Încă nu există rezultate eligibile.</p>'
        body='<table><tr><th>Model</th><th>Corecte</th><th>Precizie</th><th>Brier</th><th>Brier X</th></tr>'
        for k,title in [('simple','Simplu'),('v24','V24'),('v26','V26')]:
            hits,b,d=score[k]
            body+=f'<tr><td>{title}</td><td>{hits}/{n}</td><td>{100*hits/n:.1f}%</td><td>{b:.5f}</td><td>{d:.5f}</td></tr>'
        return body+'</table>'
    html+='<h2>Prognoze salvate înainte de meci</h2>'
    if live:
        html+=prospective26.render(live,table)
    else:
        html+='<p>Se verifică registrul de prognoze. Pagina se reîncarcă automat.<meta http-equiv="refresh" content="30"></p>'
    html+=archive26.render(archive,table)
    html+='<h2>Simulare istorică · 180 de zile</h2><p>Un scor Brier mai mic indică o eroare mai mică. Brier X măsoară doar egalurile. Modelul se reantrenează la fiecare 10 zile simulate cu date strict anterioare intervalului.</p>'+table(total)
    for dates,score in windows:
        html+=f'<h3>{dates}</h3>'+table(score)
    html+='<h2>Rezultate pe ligi · ultimele 180 de zile</h2><p>Eșantioanele mici pot fluctua mult.</p>'
    for name,score in leagues:
        html+=f'<details><summary>{escape(name)} · {score["n"]} meciuri</summary>'+table(score)+'</details>'
    return html+'</html>'
