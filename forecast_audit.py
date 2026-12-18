"""Paired, rolling-origin diagnostic. No price, ticket or tuning inputs."""
from collections import Counter, defaultdict
from datetime import timedelta
from html import escape
from itertools import groupby
import logging
import random
import draw_report
import goal_model_v25 as candidate

import adaptive_1x2 as model
import backtest_pro_walkforward as wf

log = logging.getLogger('uvicorn.error')
NAMES = ('V23', 'Scurt cu statistici', 'Extins fără statistici', 'V24')
latest = []
comparison25 = []


def replay(rows,today,game,horizon=120):
    league = candidate.League()
    past = []
    output = []
    for day,group in groupby(sorted(rows,key=lambda r:r['day']),key=lambda r:r['day']):
        batch = list(group)
        age = (today-today.fromisoformat(day)).days
        if age<1:
            break
        if age<=horizon:
            cutoff = (today-timedelta(days=age+wf.WARMUP_DAYS)).isoformat()
            recent = tuple(g for g in past if g[0]>=cutoff)
            counts = Counter(t for g in recent for t in g[1:3])
            fits = [model.train(tuple(g[:5] for g in window) if bare else tuple(window))
                    for window in (recent,past) for bare in (True,False)]
            for r in batch:
                h,a = r['h'],r['a']
                if min(counts[h],counts[a])<6:
                    continue
                actual = 0 if r['x']>r['y'] else 2 if r['x']<r['y'] else 1
                scores = []
                for fit in fits:
                    p = model.probabilities(*fit,h,a)[0]
                    top = max(range(3),key=p.__getitem__)
                    scores.append((int(top==actual),sum((v-(j==actual))**2 for j,v in enumerate(p)),p[top],top,p))
                p = league.predict(h,a)
                top = max(range(3),key=p.__getitem__)
                scores.append((int(top==actual),sum((v-(j==actual))**2 for j,v in enumerate(p)),p[top],top,p))
                output.append((age,scores,actual))
        league.update_day(batch)
        past.extend(game(r) for r in batch)
    return output


def metrics(rows):
    if not rows:
        return []
    return [(sum(s[j][0] for _,s,_ in rows),round(sum(s[j][1] for _,s,_ in rows)/len(rows),5))
            for j in range(4)]


def interval(rows,left=0,right=3):
    # Resample whole UTC matchdays, keeping forecasts paired.
    groups = defaultdict(list)
    for age,s,_ in rows:
        groups[age].append((s[right][0]-s[left][0],s[right][1]-s[left][1]))
    if len(groups)<2:
        return []
    days = [(len(g),sum(x for x,y in g),sum(y for x,y in g)) for g in groups.values()]
    rng = random.Random(2401)
    accuracy,loss = [],[]
    for _ in range(4000):
        n,h,b = map(sum,zip(*rng.choices(days,k=len(days))))
        accuracy.append(100*h/n)
        loss.append(b/n)
    return [[round(sorted(xs)[i],digits) for i in (99,3899)]
            for xs,digits in ((accuracy,2),(loss,5))]


def summarize(rows):
    groups = defaultdict(list)
    outcomes = Counter()
    for _,s,y in rows:
        hit,_,p,top,_ = s[3]
        groups[int(p*10)].append((hit,p))
        outcomes['actual'+str(y)] += 1
        outcomes['pred'+str(top)] += 1
        outcomes['hit'+str(y)] += hit
    bins = [(k*10,len(g),round(100*sum(p for h,p in g)/len(g),1),
             round(100*sum(h for h,p in g)/len(g),1)) for k,g in sorted(groups.items())]
    return dict(n=len(rows),scores=metrics(rows),ci=interval(rows),bins=bins,outcomes=dict(outcomes))


def build(leagues,archives,today,game):
    global latest,comparison25
    control = []
    samples = [[],[]]
    tables = [[],[]]
    for league in leagues:
        lid = str(league['id'])
        name = str(league.get('name') or lid)
        country = league.get('country')
        if isinstance(country,dict):
            country = country.get('name')
        label = f'{country} · {name}' if country else name+' #'+lid
        records = replay(archives[lid]['rows'],today,game,horizon=180)
        control.extend(r for r in records if r[0]>120)
        detail = []
        for i in range(2):
            rows = [r for r in records if (r[0]-1)//60==i]
            samples[i].extend(rows)
            scores = metrics(rows)
            result = (len(rows),scores[0][0],scores[-1][0]) if scores else (0,0,0)
            tables[i].append((label,*result))
            detail.append(result)
        log.info('Audit24 league %s %s',label,detail)
    reports = []
    for i,rows in enumerate(samples):
        summary = summarize(rows)
        dates = f'{today-timedelta(days=60*(i+1))} – {today-timedelta(days=60*i+1)}'
        log.info('Audit24 result %s %s',dates,summary)
        summary["draws"] = draw_report.summarize(rows)
        log.info("Draw24 %s %s",dates,summary["draws"])
        reports.append((dates,summary,tables[i]))
    log.info("Draw24 combined %s",draw_report.summarize(samples[0]+samples[1]))
    trial = []
    for i,rows in enumerate([*samples,control]):
        dates = f'{today-timedelta(days=60*(i+1))} – {today-timedelta(days=60*i+1)}'
        data = candidate.summary(rows,interval)
        log.info('Trial25 %s %s',dates,data)
        trial.append((dates,data))
    comparison25 = trial
    latest = reports


def page():
    html = """<!doctype html><html lang="ro"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Precizia modelelor 1X2</title>
    <style>body{background:#071510;color:#e0f2e9;font:16px/1.5 system-ui;margin:auto;max-width:740px;padding:18px}
    a,h2{color:#8ce4b4}table{width:100%;border-collapse:collapse;font-size:14px}
    td,th{padding:7px 3px;text-align:right;border-bottom:1px solid #264437}
    td:first-child,th:first-child{text-align:left}summary{cursor:pointer;padding:14px 0;font-weight:bold}
    section{margin:30px 0}p{color:#b4cfc3}</style>
    <a href="/">← COTA 10</a><h1>Precizia modelelor 1X2</h1>
    <p>Comparăm rezultatul cel mai probabil cu scorul final pe aceleași meciuri. Folosim numai zilele UTC anterioare fiecărui meci. Un scor Brier mai mic înseamnă probabilități mai precise.</p>"""
    if not latest:
        return html+'<meta http-equiv="refresh" content="30"><p>Raportul complet nu este încă disponibil. Pagina se reîncarcă automat.</p></html>'
    html+=candidate.render(comparison25)
    html+=f'<p>Istoric scurt de {wf.WARMUP_DAYS} zile și istoric extins până la începutul arhivei de 365 de zile. V23 folosește istoricul scurt fără statistici suplimentare, iar V24 istoricul extins cu statistici.</p>'
    for dates,s,table in latest:
        n = s['n']
        html+=f'<section><h2>{dates}</h2><p>{n} meciuri eligibile</p>'
        if not n:
            html+='</section>'
            continue
        html+='<table><tr><th>Variantă</th><th>Corecte</th><th>Precizie</th><th>Brier</th></tr>'
        for title,(hits,loss) in zip(NAMES,s['scores']):
            html+=f'<tr><td>{title}</td><td>{hits}</td><td>{100*hits/n:.1f}%</td><td>{loss:.5f}</td></tr>'
        html+='</table>'
        if s['ci']:
            a,b=s['ci']
            html+=f'<p>Diferența V24 minus V23, intervale orientative de 95% prin reeșantionarea zilelor de joc. Precizie între {a[0]} și {a[1]} puncte procentuale. Brier între {b[0]} și {b[1]}. Dacă intervalul include zero, diferența poate fi o fluctuație.</p>'
        html+=draw_report.render(s["draws"])
        html+='<h3>Încrederea V24 în rezultatul ales</h3><table><tr><th>Interval</th><th>Meciuri</th><th>Estimat</th><th>Observat</th></tr>'
        for k,count,p,y in s['bins']:
            html+=f'<tr><td>{k}–{k+10}%</td><td>{count}</td><td>{p}%</td><td>{y}%</td></tr>'
        html+='</table><p>Grupele cu puține meciuri pot fluctua mult.</p><details><summary>Precizie pe ligi</summary><table><tr><th>Ligă</th><th>Meciuri</th><th>V23</th><th>V24</th></tr>'
        for label,count,h,j in table:
            html+=f'<tr><td>{escape(label)}</td><td>{count}</td>'
            for v in (h,j):
                html+=f'<td>{100*v/count:.1f}%</td>' if count else '<td>—</td>'
            html+='</tr>'
        html+='</table></details></section>'
    return html+'<p>Toate perioadele sunt istorice. Rezultatele se referă la meciuri individuale și nu indică profitabilitatea biletelor.</p></html>'
