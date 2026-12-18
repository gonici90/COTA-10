"""Paired historical checks, separate from the pre-kickoff registry."""
from collections import defaultdict
from datetime import date
from random import Random


def compare(rows):
    weekly = defaultdict(lambda: [0,0,0.])
    gains = losses = 0
    for day,_,y,(_,a,b) in rows:
        hit = int(max(range(3),key=b.__getitem__)==y)-int(max(range(3),key=a.__getitem__)==y)
        gains += hit>0
        losses += hit<0
        block = weekly[date.fromisoformat(day).isocalendar()[:2]]
        block[0] += 1
        block[1] += hit
        block[2] += sum((b[i]-(y==i))**2-(a[i]-(y==i))**2 for i in range(3))
    out = dict(gains=gains,losses=losses,weeks=len(weekly))
    if len(weekly)>=8:
        rng = Random(2601)
        blocks = list(weekly.values())
        acc,loss = [],[]
        for _ in range(4000):
            n,d,b = map(sum,zip(*rng.choices(blocks,k=len(blocks))))
            acc.append(100*d/n)
            loss.append(b/n)
        for k,vals,digits in [('accuracy',acc,2),('brier',loss,5)]:
            vals.sort()
            out[k]=[round(vals[i],digits) for i in (99,3899)]
    return out


def summarize(older,recent,raw,samples,metrics):
    all_rows = older+recent
    return dict(raw=raw,short=raw-len(samples),warmup=len(samples)-len(all_rows),
                older=metrics(older),total=metrics(all_rows),paired=compare(all_rows),
                dates=(older[0][0],older[-1][0]) if older else None)


def render(result,table):
    html=f"""<h2>Arhiva completă · evaluare retrospectivă</h2>
    <p>Din {result['raw']} de meciuri, {result['short']} au avut prea puține partide anterioare pentru cel puțin o echipă. Alte {result['warmup']} au servit doar la antrenarea inițială.</p>
    <p>Fiecare prognoză folosește doar zilele anterioare. Păstrăm aceleași reguli pentru toate perioadele.</p>"""
    html+=table(result['total'])
    pair=result['paired']
    html+=f"""<p>V26 a ghicit {pair['gains']} rezultate ratate de V24. V24 a ghicit {pair['losses']} rezultate ratate de V26.</p>"""
    if 'accuracy' in pair:
        a,b=pair['accuracy'],pair['brier']
        html+=f"""<p>Diferența V26 minus V24, intervale orientative de 95% prin reeșantionarea a {pair['weeks']} săptămâni de joc. Precizia variază între {a[0]} și {a[1]} puncte procentuale, iar diferența Brier între {b[0]} și {b[1]}. Dacă intervalul include zero, avantajul poate fi o fluctuație.</p>"""
    if result['dates']:
        start,end=result['dates']
        html+=f'<h3>Interval suplimentar · {start} – {end}</h3>'+table(result['older'])
    return html
