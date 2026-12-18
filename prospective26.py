"""One fixed prospective cohort, independent of historical simulations."""
from collections import defaultdict

SCHEMA="""CREATE TABLE IF NOT EXISTS cota26_checkpoint (
 milestone integer PRIMARY KEY, created_at timestamptz NOT NULL DEFAULT now(),
 ids text[] NOT NULL CHECK(cardinality(ids)=milestone))"""

FREEZE="""INSERT INTO cota26_checkpoint(milestone,ids)
 SELECT 300,array_agg(fid ORDER BY kickoff,fid) FROM (
 SELECT f.fid,f.kickoff FROM cota26_forecasts f JOIN cota26_results r USING(fid)
 WHERE f.created_at<f.kickoff ORDER BY f.kickoff,f.fid LIMIT 300
 ) eligible HAVING count(*)=300 ON CONFLICT DO NOTHING"""

READ="""SELECT count(*), count(r.fid),
 coalesce(jsonb_agg(jsonb_build_array((f.kickoff AT TIME ZONE 'UTC')::date,
 f.lid,r.outcome,f.probabilities) ORDER BY f.kickoff,f.fid)
 FILTER (WHERE r.fid IS NOT NULL AND (c.ids IS NULL OR f.fid=ANY(c.ids))),'[]'::jsonb)
 FROM cota26_forecasts f LEFT JOIN cota26_results r USING(fid)
 LEFT JOIN cota26_checkpoint c ON c.milestone=300 WHERE f.created_at<f.kickoff"""


def calibration(rows,index):
    bins=defaultdict(list)
    for _,_,actual,forecasts in rows:
        probabilities=forecasts[index]
        pick=max(range(3),key=probabilities.__getitem__)
        p=probabilities[pick]
        bins[min(9,int(10*p))].append((p,int(pick==actual)))
    return [(10*k,len(g),round(100*sum(p for p,_ in g)/len(g),2),
             round(100*sum(y for _,y in g)/len(g),2)) for k,g in sorted(bins.items())]


def read(db,metrics):
    db._query(SCHEMA)
    db._query(FREEZE)
    row=db._query(READ,read=True)
    if row is None:
        return None
    total,confirmed,rows=row
    if len(rows)!=min(confirmed,300):
        raise ValueError('incomplete prospective cohort')
    score=metrics(rows)
    score.update(confirmed=confirmed,calibration={k:calibration(rows,j) for j,k in ((1,'V24'),(2,'V26'))})
    return total,score


def render(live,table):
    total,score=live
    n=score['n']
    confirmed=score.get('confirmed',n)
    title='Evaluare la 300 de meciuri' if n==300 else 'Evaluare în curs'
    html=f"""<h3>{title}</h3>
    <progress style="width:100%;accent-color:#69d897" max="300" value="{n}"></progress>
    <p><b>{n} / 300</b> meciuri în evaluare</p>
    <p>{total} salvate în total · {confirmed} cu rezultat confirmat · {total-confirmed} fără rezultat confirmat</p>
    <p>La prima actualizare cu cel puțin 300 de rezultate, păstrăm primele 300 de meciuri confirmate în ordinea începerii. Toate modelele sunt evaluate pe aceleași meciuri.</p>"""
    html+=table(score)
    if n:
        html+='<h3>Probabilități estimate și frecvențe observate</h3><p>Comparăm încrederea în rezultatul ales cu procentul de rezultate corecte. Grupele mici pot fluctua mult.</p>'
        for model,bins in score['calibration'].items():
            html+=f'<h4>{model}</h4><table><tr><th>Interval</th><th>Meciuri</th><th>Estimat</th><th>Observat</th></tr>'
            for k,count,p,y in bins:
                html+=f'<tr><td>{k}–{k+10}%</td><td>{count}</td><td>{p:.1f}%</td><td>{y:.1f}%</td></tr>'
            html+='</table>'
    return html
