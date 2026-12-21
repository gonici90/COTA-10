"""Paired, odds-independent goals trial. V24.3 remains the production reference."""
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from html import escape
from itertools import groupby
import json
import logging
import math
import random
import threading
import time

import history_store as db
import football_independent_live as live
import fixture_review
import market_engine as engine

MARKETS = ('Sub 1,5','Sub 2,5','Sub 3,5','Ambele marchează')
LOG = logging.getLogger('uvicorn.error')
LOCK = threading.Lock()
REPORT = None
STATUS = 'Se încarcă arhiva.'
CURRENT = None
HORIZON = 120
TEST = 60
VERSION = 'v27.0'
SCHEMA = """CREATE TABLE IF NOT EXISTS cota27_goals(
 version text NOT NULL, fid text NOT NULL, kickoff timestamptz NOT NULL,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(), lid text NOT NULL,
 home text NOT NULL, away text NOT NULL, predictions jsonb NOT NULL,
 PRIMARY KEY(version,fid), CHECK(created_at<kickoff))"""
SAVE = """INSERT INTO cota27_goals(version,fid,kickoff,lid,home,away,predictions)
 SELECT %s,x.fid,x.kickoff,x.lid,x.h,x.a,x.p FROM jsonb_to_recordset(%s::jsonb)
 AS x(fid text,kickoff timestamptz,lid text,h text,a text,p jsonb)
 WHERE x.kickoff>clock_timestamp()+interval '60 seconds'
 ON CONFLICT DO NOTHING"""
UPCOMING = """SELECT coalesce(jsonb_agg(jsonb_build_array(f.fid,f.lid,f.home,f.away,f.kickoff)), '[]'::jsonb)
 FROM cota26_forecasts f WHERE f.kickoff>now()+interval '1 minute'
 AND NOT EXISTS (SELECT 1 FROM cota27_goals g WHERE g.fid=f.fid AND g.version=%s)"""
RECORDED = """SELECT coalesce(jsonb_agg(jsonb_build_array(fid,lid,home,away,
 (kickoff AT TIME ZONE 'UTC')::date,predictions) ORDER BY kickoff,fid),'[]'::jsonb)
 FROM cota27_goals WHERE version=%s AND created_at<kickoff"""
CACHE = """CREATE TABLE IF NOT EXISTS cota27_replay(
 version text NOT NULL,lid text NOT NULL, day date NOT NULL, data jsonb NOT NULL,
 PRIMARY KEY(version,lid,day))"""


def outcome(x,y):
    return [int(x+y<=k) for k in (1,2,3)]+[int(x>0 and y>0)]


def probabilities(model):
    v=fixture_review.rates(model['grid'])
    return [1-x for x in v[4:7]]+[v[3]]


class Calibrator:
    """Regularised logistic calibration. Separate global and league residuals per market."""
    def __init__(self):
        self.global_terms=[[0.,0.,0.,0.] for _ in MARKETS]
        self.local=defaultdict(lambda:[[0.,0.] for _ in MARKETS])

    def update(self,lid,probs,result):
        for i,(p,y) in enumerate(zip(probs,result)):
            z=math.log(max(.001,p)/max(.001,1-p))
            err=y-p
            var=p*(1-p)
            g=self.global_terms[i]
            g[0]+=err
            g[1]+=var
            g[2]+=z*err
            g[3]+=var*z*z
            local=self.local[lid][i]
            local[0]+=err
            local[1]+=var

    def predict(self,lid,probs):
        out=[]
        for i,p in enumerate(probs):
            z=math.log(max(.001,p)/max(.001,1-p))
            s,v,t,u=self.global_terms[i]
            a,b=self.local[lid][i]
            # Conservative first Newton step, shrunk toward the original model.
            offset=.5*(s/(v+50)+z*t/(u+80))+.5*(a-b*s/(v+50))/(b+35)
            out.append(1/(1+math.exp(-z-max(-.45,min(.45,offset)))))
        # Enforce nested goal events.
        out[1]=max(out[0],out[1])
        out[2]=max(out[1],out[2])
        return out


def evaluate(examples,cutoff):
    learner=Calibrator()
    scored=[]
    for day,batch in groupby(sorted(examples,key=lambda r:r[0]),key=lambda r:r[0]):
        group=list(batch)
        if day>=cutoff:
            for _,lid,p,y in group:
                scored.append((day,lid,p,learner.predict(lid,p),y))
        # Never fit on another result from the day being predicted.
        for _,lid,p,y in group:
            learner.update(lid,p,y)
    return learner,scored


def restore(lid,r):
    stats={k:dict(home=v[0],away=v[1]) for k,v in r.get('stats',{}).items()}
    return dict(id=r['id'],date=r['day'],league=dict(id=lid),
                teams=dict(home=r['h'],away=r['a']),goals=dict(home=r['x'],away=r['y']),
                statistics=stats)


def prediction(lid,day,h,a,fid,history):
    f=dict(id=fid,date=day,league=dict(id=lid),teams=dict(home=h,away=a))
    m,_=live._independent_model(engine,f,history)
    return probabilities(m) if m else None


def replay(lid,rows,today,paired=None):
    import hashlib
    floor=(today-timedelta(days=HORIZON)).isoformat()
    raw=sorted((r for r in rows if r['day']<today.isoformat()),key=lambda r:(r['day'],r['id']))
    matches=[restore(lid,r) for r in raw]
    saved=db._query("""SELECT coalesce(jsonb_object_agg(day::text,data),'{}'::jsonb)
                     FROM cota27_replay WHERE version=%s AND lid=%s AND day>=%s""",
                    (VERSION,lid,floor),True)
    cache=saved[0] if saved else {}
    output=[]
    updates={}
    for day,group in groupby(raw,key=lambda r:r['day']):
        if day<floor:
            continue
        batch=list(group)
        start=(date.fromisoformat(day)-timedelta(days=live.HISTORY_DAYS)).isoformat()
        history=[f for f in matches if start<=f['date']<day]
        key=hashlib.sha256(json.dumps([history,batch],sort_keys=True).encode()).hexdigest()
        record=cache.get(day,{})
        ids=record.get('ids')
        if record.get('hash')!=key or (ids is None and 0<len(record['items'])<len(batch)):
            ids=[]
            items=[]
            for r in batch:
                p=prediction(lid,day,r['h'],r['a'],r['id'],history)
                if p:
                    ids.append(r["id"])
                    items.append([p,outcome(r['x'],r['y'])])
            record=updates[day]=dict(hash=key,items=items,ids=ids)
        if paired is not None:
            if ids is None:
                ids=[r['id'] for r in batch] if record['items'] else []
            if len(ids)!=len(record['items']):
                raise ValueError('incomplete fixture index')
            paired.extend((day,lid,p,y,fid) for fid,(p,y) in zip(ids,record['items']))
        output.extend((day,lid,p,y) for p,y in record['items'])
    if updates:
        db._query("""INSERT INTO cota27_replay(version,lid,day,data)
                  SELECT %s,%s,key::date,value FROM jsonb_each(%s::jsonb)
                  ON CONFLICT(version,lid,day) DO UPDATE SET data=excluded.data""",
                  (VERSION,lid,json.dumps(updates)))
    return output,matches


def stats(rows,index,model):
    n=len(rows)
    pairs=[(r[model][index],r[4][index]) for r in rows]
    if not n:
        return None
    return dict(n=n,hits=sum((p>=.5)==y for p,y in pairs),
                brier=sum((p-y)**2 for p,y in pairs)/n,
                mean=sum(p for p,y in pairs)/n,actual=sum(y for p,y in pairs)/n)


def interval(rows,i):
    weekly=defaultdict(list)
    for day,_,old,new,y in rows:
        weekly[date.fromisoformat(day).isocalendar()[:2]].append((new[i]-y[i])**2-(old[i]-y[i])**2)
    if len(weekly)<8:
        return None
    blocks=[(sum(v),len(v)) for v in weekly.values()]
    rng=random.Random(27)
    diff=[]
    for _ in range(2000):
        s,n=map(sum,zip(*rng.choices(blocks,k=len(blocks))))
        diff.append(s/n)
    diff.sort()
    return diff[49],diff[1949]


def prospective(learner,histories,version=VERSION):
    db._query(SCHEMA)
    todo=db._query(UPCOMING,(version,),True)
    items=[]
    for fid,lid,h,a,kickoff in (todo[0] if todo else []):
        if lid not in histories:
            continue
        day=datetime.fromisoformat(kickoff).astimezone(timezone.utc).date().isoformat()
        p=prediction(lid,day,h,a,fid,histories[lid])
        if p:
            alt=learner.predict(lid,p) if version==VERSION else learner.estimate(lid,day,h,a)
            if alt is not None:
                items.append(dict(fid=fid,lid=lid,h=h,a=a,kickoff=kickoff,p=[p,alt]))
    if items:
        db._query(SAVE,(version,json.dumps(items,allow_nan=False)))
    stored=db._query(RECORDED,(version,),True)
    if not stored:
        return None,[]
    results={(str(f['id']),lid,f['teams']['home'],f['teams']['away'],f['date']):
             outcome(f['goals']['home'],f['goals']['away']) for lid,fs in histories.items() for f in fs}
    confirmed=[]
    for fid,lid,h,a,day,(old,new) in stored[0]:
        key=(fid,lid,h,a,day)
        if key in results:
            confirmed.append((day,lid,old,new,results[key]))
    return len(stored[0]),confirmed


def reference_bins(rows):
    buckets=defaultdict(list)
    for _,_,probs,_,actual in rows:
        for i,p in enumerate(probs):
            pair=('Under '+str(i+1.5),'Over '+str(i+1.5)) if i<3 else ('GG','NG')
            for name,q,y in zip(pair,(p,1-p),(actual[i],1-actual[i])):
                buckets[name,min(9,int(round(q*100,2)//10))].append((q,y))
    return {key:dict(n=len(group),hits=sum(y for q,y in group),
                     mean=round(100*sum(q for q,y in group)/len(group),1),low=10*key[1])
            for key,group in buckets.items()}


def annotate(row,lid,day):
    ref=CURRENT
    if not ref or not day or day<ref[0] or lid not in ref[1]:
        return
    import sys
    model=getattr(sys.modules.get('goals28'),'CURRENT',None)
    alt=model.estimate(lid,day,row['home'],row['away']) if model and row.get('home') and row.get('away') else None
    if alt:
        row['model_diagnostics']['goals28']=[round(p*100,1) for p in alt]
    for m in row.get('comparisons') or []:
        if row.get('model_diagnostics',{}).get('original_goals'):
            continue
        bucket=ref[2].get((m['name'],min(9,int(m['pct']//10))))
        if bucket:
            m['reference_bin']=bucket


def run(leagues,archives,today):
    global REPORT,STATUS,CURRENT
    if not LOCK.acquire(False):
        return
    try:
        db._query(CACHE)
        names={str(l['id']):l.get('name') or str(l['id']) for l in leagues}
        history={}
        samples=[]
        paired=[]
        for i,lid in enumerate(names):
            STATUS=f'Se verifică liga {i+1} din {len(names)}.'
            examples,history[lid]=replay(lid,archives[lid]['rows'],today,paired)
            samples.extend(examples)
        cutoff=(today-timedelta(days=TEST)).isoformat()
        learner,rows=evaluate(samples,cutoff)
        total,real=prospective(learner,history)
        STATUS='Se testează V28 pe două perioade.'
        try:
            import goals28
            comparison=goals28.run({k:archives[k] for k in names},today,paired,history)
        except Exception:
            LOG.exception('Goals28 unavailable')
            comparison='<p>V28 indisponibil momentan.</p>'
        try:
            import football29
            comparison=football29.audit(paired,history,today)+comparison
            comparison=football29.prospective(history)+comparison
        except Exception:
            LOG.exception('Audit29 unavailable')
            comparison='<p>V29 momentan indisponibil.</p>'+comparison
        REPORT=comparison+'<h2>V27 · recalibrare</h2>'+render(rows,names,total,real,cutoff,today,len(samples)-len(rows))
        CURRENT=(today.isoformat(),set(names),reference_bins(rows))
        LOG.info('Goals27 n=%s saved=%s confirmed=%s under35=%s vs %s',len(rows),total,len(real),stats(rows,2,2),stats(rows,2,3))
    except Exception:
        STATUS='Date insuficiente sau eroare la evaluare. Rezultatele nu sunt încă disponibile.'
        LOG.exception('Goals27 unavailable')
    finally:
        LOCK.release()


def table(rows,markets=range(4),uncertainty=False,version='27'):
    if not rows:
        return '<p>Se așteaptă rezultate confirmate.</p>'
    out='<table><tr><th>Scenariu</th><th>Versiune</th><th>Corecte</th><th>Precizie</th><th>Brier ↓</th></tr>'
    for i in markets:
        for j,label in ((2,'24.3'),(3,version)):
            s=stats(rows,i,j)
            out+=f"""<tr><td>{MARKETS[i].replace('Sub ','Sub/peste ')}</td><td>{label}</td><td>{s['hits']}/{s['n']}</td>
            <td>{100*s['hits']/s['n']:.1f}%</td><td>{s['brier']:.5f}</td></tr>"""
        ci=interval(rows,i) if uncertainty else None
        if ci:
            verdict='avantaj neclar' if ci[0]<=0<=ci[1] else (f'eroare mai mică la V{version}' if ci[1]<0 else f'eroare mai mare la V{version}')
            out+=f'<tr><td colspan="5">Diferență Brier V{version} − V24.3 · [{ci[0]:+.5f}, {ci[1]:+.5f}] · {verdict}</td></tr>'
    return out+'</table>'


def render(rows,names,total,real,cutoff,today,warmup):
    out=f"""<h2>Înregistrate înainte de meci</h2>
    <p>{'Stocare indisponibilă' if total is None else str(total)+' salvate'} · {len(real)} rezultate confirmate.
    Se folosește prima prognoză pentru fiecare meci din programul monitorizat. Actualizare zilnică.</p>"""
    out+=table(real,uncertainty=True)
    out+=f"""<h2>Test retrospectiv · {cutoff} – {today-timedelta(days=1)}</h2>
    <p>{len(rows)} meciuri evaluate · {warmup} pentru inițializare. Comparație pe aceleași meciuri.
    Modelul este actualizat după fiecare zi, exclusiv cu rezultate anterioare. V24.3 este reconstruit pe arhiva disponibilă, fără statisticile de cornere.</p>
    <p>La fiecare prag, precizia numără partea corectă dintre sub și peste (sau da și nu), la pragul de 50%. Brier măsoară eroarea probabilităților. Mai mic înseamnă mai bine. Intervalele orientative de 95% folosesc reeșantionare pe săptămâni, fără corecție pentru comparații multiple.</p>"""
    if rows:
        count=sum(r[4][2] for r in rows)
        out+=f'<p>Reper pentru pragul de 3,5 · alegând mereu „sub”, ai fi avut {count} din {len(rows)} corecte ({count*100/len(rows):.1f}%). Reperul include toate meciurile, indiferent de cota disponibilă.</p>'
    out+=table(rows,uncertainty=True)
    out+='<h2>Sub 3,5 goluri · verificare directă</h2>'
    for j in (2,3):
        out+=f'<h3>V{"24.3" if j==2 else "27"}</h3><table><tr><th>Estimare</th><th>Meciuri</th><th>Medie</th><th>Sub 3,5 real</th></tr>'
        for k in range(10):
            group=[r for r in rows if min(9,int(r[j][2]*10))==k]
            s=stats(group,2,j)
            if s:
                out+=f"""<tr><td>{10*k}–{10*k+10}%</td><td>{s['n']}</td><td>{s['mean']*100:.1f}%</td><td>{s['actual']*100:.1f}%</td></tr>"""
        out+='</table>'
    out+='<h2>Pe ligi · simulare</h2>'
    for lid,name in names.items():
        subset=[r for r in rows if r[1]==lid]
        out+=f'<details><summary>{escape(str(name))} · {len(subset)}</summary>'+table(subset)+'</details>'
    return out


def page():
    header="""<!doctype html><html lang="ro"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
    <title>COTA 10 · Goluri</title><style>
    body{background:#081712;color:#eef8f3;font:16px/1.5 system-ui;max-width:780px;margin:auto;padding:16px}
    h2,a,summary{color:#8ce4b4}p{color:#bfd2cb}table{width:100%;border-collapse:collapse;font-size:clamp(11px,3vw,15px)}
    td,th{padding:9px 2px;text-align:right;border-bottom:1px solid #264437}
    td:first-child,th:first-child{text-align:left}summary{cursor:pointer;padding:9px 0}</style>
    <a href="/">← COTA 10</a><h1>Goluri · V29 și modelele anterioare</h1>
    <p>V27 testează corecții separate pentru fiecare prag, în funcție de erorile anterioare din toate ligile și din liga curentă.
    V28 este o versiune experimentală anterioară. Rezultatele se referă la evenimente individuale.</p>"""
    return header+(REPORT or '<meta http-equiv="refresh" content="20"><p>'+STATUS+'</p>')+'</html>'
