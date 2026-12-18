"""Evaluate the draw as a binary event independently of the 1X2 winner."""
from collections import defaultdict


def summarize(rows):
    if not rows:
        return {}
    samples = []
    bins = defaultdict(list)
    ranks = [0,0,0]
    balanced = []
    for _,scores,y in rows:
        h,x,a = scores[3][4]
        rank = int(h>=x)+int(a>x)  # Match first-index tie breaking.
        ranks[rank] += 1
        pair = x,int(y==1)
        samples.append(pair)
        bins[min(19,int(x*20))].append(pair)
        if abs(h-a)<=.10:
            balanced.append(pair)

    def stats(group):
        if not group:
            return None
        return len(group),round(sum(p for p,_ in group),3),sum(y for _,y in group)

    def loss(fixed=None):
        return round(sum(((p if fixed is None else fixed)-y)**2 for p,y in samples)/len(samples),6)

    return dict(total=stats(samples),ranks=ranks,balanced=stats(balanced),brier=loss(),
                prior=loss(.26),bins=[(k*5,*stats(g)) for k,g in sorted(bins.items())])


def render(data):
    if not data:
        return ''
    n,expected,actual = data['total']
    first,second,third = data['ranks']
    html = f"""<h3>Probabilitatea de egal · V24</h3>
    <p>Modelul estima în medie {100*expected/n:.1f}% egaluri. Au fost {actual} din {n} ({100*actual/n:.1f}%).</p>
    <p>Egalul a ocupat primul loc în {first} prognoze, locul doi în {second} și locul trei în {third}.</p>
    <p>Scor Brier doar pentru egal · {data['brier']:.5f}. Estimarea fixă de 26% de la care pornește modelul obține {data['prior']:.5f}. Comparația se face doar între aceste două valori.</p>"""
    if data['balanced']:
        count,p,y = data['balanced']
        html+=f'<p>La cele {count} de meciuri cu maximum 10 puncte procentuale între șansele echipelor de a câștiga, modelul estima {100*p/count:.1f}% egaluri. S-au înregistrat {100*y/count:.1f}%.</p>'
    html+='<details><summary>Egaluri pe intervale de probabilitate</summary><table><tr><th>Interval</th><th>Meciuri</th><th>Estimat</th><th>Observat</th></tr>'
    for k,count,p,y in data['bins']:
        html+=f'<tr><td>{k}–{k+5}%</td><td>{count}</td><td>{100*p/count:.1f}%</td><td>{100*y/count:.1f}%</td></tr>'
    return html+'</table></details>'
