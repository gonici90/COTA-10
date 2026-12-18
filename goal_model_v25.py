"""Experimental, league-specific score model for historical evaluation only."""
from collections import defaultdict
from math import exp, log


def poisson(mu):
    mass = [exp(-mu)]
    for k in range(1,25):
        mass.append(mass[-1]*mu/k)
    return mass


def outcomes(home,away):
    # Marginalize both score distributions, normalizing the tiny omitted tail.
    win = draw = loss = left = right = 0.
    for h,a in zip(poisson(home),poisson(away)):
        win += h*right
        draw += h*a
        loss += a*left
        left += h
        right += a
    return tuple(v/(left*right) for v in (win,draw,loss))


class League:
    def __init__(self):
        self.base = [log(1.48),log(1.17)]
        self.attack = {}
        self.concede = {}
        self.offset = [0.]*3
        self.scale = 1.

    def rates(self,h,a):
        return tuple(exp(max(-1.6,min(1.55,b+self.attack.get(t,0)+self.concede.get(r,0))))
                     for b,t,r in ((self.base[0],h,a),(self.base[1],a,h)))

    def predict(self,h,a):
        p = outcomes(*self.rates(h,a))
        values = [exp(b+self.scale*log(v)) for b,v in zip(self.offset,p)]
        return tuple(v/sum(values) for v in values)

    def update_day(self,rows):
        # Freeze pre-match ratings and calibration for every fixture in a UTC day.
        attack,concede = defaultdict(float),defaultdict(float)
        shift = [0.]*3
        slope = 0.
        league = [0.,0.]
        for row in rows:
            h,a,x,y = (row[k] for k in ('h','a','x','y'))
            mu = self.rates(h,a)
            raw = outcomes(*mu)
            pred = self.predict(h,a)
            for k,actual in enumerate((x>y,x==y,x<y)):
                shift[k] += actual-pred[k]
                slope += (actual-pred[k])*log(raw[k])
            # Reward goals relative to expectations against this opponent.
            xg = row['stats'].get('xg')
            for k,(side,rival,goals) in enumerate(((h,a,x),(a,h,y))):
                signal = .65*goals+.35*xg[k] if xg is not None else goals
                err = max(-2.5,min(2.5,signal-mu[k]))
                attack[side] += err
                concede[rival] += err
                league[k] += err
        for ratings,grad in ((self.attack,attack),(self.concede,concede)):
            for t,err in grad.items():
                ratings[t] = max(-.75,min(.75,.978*ratings.get(t,0.)+.055*err))
        for k,prior in enumerate((1.48,1.17)):
            self.base[k] += .005*league[k]-.025*(self.base[k]-log(prior))
        for k in range(3):
            self.offset[k] = .985*self.offset[k]+.016*shift[k]
        self.scale = max(.55,min(1.6,self.scale+.024*slope-.015*(self.scale-1)))


def summary(rows,interval):
    result = dict(n=len(rows))
    if not rows:
        return result
    for j,key in ((3,'v24'),(4,'v25')):
        scores = [s[j] for _,s,_ in rows]
        result[key] = dict(hits=sum(s[0] for s in scores),
                           brier=round(sum(s[1] for s in scores)/len(rows),5),
                           draws=sum(s[3]==1 for s in scores),
                           correct_draws=sum(s[3]==1 and s[0] for s in scores),
                           expected=round(sum(s[4][1] for s in scores),1),
                           draw_loss=round(sum((s[4][1]-(y==1))**2 for s,(_,_,y) in zip(scores,rows))/len(rows),5))
    result['actual'] = sum(y==1 for _,_,y in rows)
    result['ci'] = interval(rows,3,4)
    return result


def render(reports):
    output = """<section id="v25"><h2>V25 · Test separat pe scoruri</h2>
    <p>V25 estimează câte goluri poate marca fiecare echipă în funcție de adversar. După fiecare zi, ajustează probabilitățile folosind rezultatele încheiate. V24 rămâne activ.</p>
    <p>Comparăm aceleași meciuri. Brier X măsoară doar eroarea probabilității de egal. Ultimul interval este un control istoric suplimentar.</p>"""
    for dates,data in reports:
        n = data['n']
        output+=f'<h3>{dates}</h3><p>{n} meciuri</p>'
        if not n:
            continue
        output+='<table><tr><th>Model</th><th>Corecte</th><th>Precizie</th><th>Brier</th><th>Brier X</th></tr>'
        for key in ('v24','v25'):
            m=data[key]
            output+=f"""<tr><td>{key.upper()}</td><td>{m['hits']}</td><td>{100*m['hits']/n:.1f}%</td><td>{m['brier']:.5f}</td><td>{m['draw_loss']:.5f}</td></tr>"""
        m=data['v25']
        output+=f"""</table><p>V25 estima {m['expected']} egaluri în total. Au fost {data['actual']}. A pus egalul pe primul loc de {m['draws']} ori și a identificat corect {m['correct_draws']} egaluri.</p>"""
        if data['ci']:
            a,b=data['ci']
            output+=f'<p>Diferența V25 față de V24, intervale orientative de 95% pe zile de joc. Precizie între {a[0]} și {a[1]} puncte procentuale. Brier între {b[0]} și {b[1]}. Dacă intervalul include zero, diferența poate fi o fluctuație.</p>'
    return output+'</section>'
