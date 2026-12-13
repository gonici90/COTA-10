"""Additional pre-match markets. Unquoted estimates never enter the ticket pool."""
from collections import Counter
import math

import backtest_engine as bt
import backtest_pro_walkforward as wf


def valid_count(v):
    try:
        n = float(v)
        return int(n) if n.is_integer() and n >= 0 else None
    except (TypeError, ValueError):
        return None


def counts(f, field):
    values = f.get(field)
    if not isinstance(values, dict):
        stats = f.get('statistics') or f.get('stats') or {}
        values = stats.get(field) if isinstance(stats, dict) else None
    if not isinstance(values, dict):
        return None
    pair = tuple(valid_count(values.get(s)) for s in ('home', 'away'))
    return None if None in pair else pair


def samples(history, home, away, field):
    # For a team line, combine that team's own counts with its opponent's
    # conceded counts. Each prior head-to-head contributes only once.
    data = []
    for f in history:
        if field == 'cards':
            total = bt._card_values(f)
            if total is None:
                continue
            h, a = total, 0
        else:
            pair = counts(f, field)
            if not pair:
                continue
            h, a = pair
        names = wf._teams(f)
        data.append((names, h, a))
    recent = {}
    for team in (home, away):
        recent[team] = [i for i, (names, _, _) in enumerate(data) if team in names][-12:]
        if len(recent[team]) < 6:
            return None
    chosen = sorted(set(recent[home] + recent[away]))
    totals, hosts, guests = [], [], []
    for i in chosen:
        (first, second), h, a = data[i]
        totals.append(h+a)
        same = home == first or away == second
        hosts.append(h if same else a)
        guests.append(a if same else h)
    return totals, hosts, guests


def distribution(values):
    # Empirical counts with one observation of smoothing at each tail.
    # A perfect short run must not become a 100% forecast.
    freq = Counter(values)
    freq[0] += 1
    freq[max(values)+1] += 1
    return [(v, n/(len(values)+2)) for v,n in freq.items()]


def expand(engine, f, history, model, odds, picks, append, settlement):
    seen = {p['market'] for p in picks}
    extra = []
    home, away = wf._teams(f)

    def totals(prefix, quote, outcomes, source, outer=None):
        stage = engine._stage(quote)
        if not stage:
            return
        line = engine._num(stage.get('line', outer))
        over, under = engine._num(stage.get('over')), engine._num(stage.get('under'))
        if line is None or not math.isfinite(line) or line < 0 or not (line*4).is_integer():
            return
        if not all(v and math.isfinite(v) and v > 1 for v in (over, under)):
            return
        for above, price, implied in [(True,over,under/(over+under)),(False,under,over/(over+under))]:
            name = prefix + ('Over ' if above else 'Under ') + f'{line:g}'
            if name in seen:
                continue
            append(picks, name, settlement(outcomes, line, above), price, implied, source)
            seen.add(name)

    lam = model['lh'] + model['la']
    goals = [(k,engine._pois(k,lam)) for k in range(60)]
    fixed = odds.get('goal_line_fixed')
    for quote in fixed if isinstance(fixed,list) else []:
        if isinstance(quote,dict):
            totals('',quote,goals,'Fixed goal totals',quote.get('line'))

    def preview(label, values, line):
        hits = sum(v > line for v in values)
        extra.append(dict(label=label, hits=hits, sample=len(values),
                          percent=round(100*(hits+1)/(len(values)+2),1)))

    corners = samples(history,home,away,'corners')
    if corners:
        values, hosts, guests = corners
        totals('Corners ', odds.get('corner_line') or odds.get('corners'),
               distribution(values),'Recent match corners')
        preview('Gazde · peste 3,5 cornere',hosts,3.5)
        preview('Oaspeți · peste 3,5 cornere',guests,3.5)
        preview('Total · peste 8,5 cornere',values,8.5)
    cards = samples(history,home,away,'cards')
    if cards:
        totals('Cards ', odds.get('card_line') or odds.get('cards'),
               distribution(cards[0]),'Recent match cards')
        preview('Total · peste 3,5 cartonașe',cards[0],3.5)
    offsides = samples(history,home,away,'offsides')
    if offsides:
        preview('Total · peste 2,5 ofsaiduri',offsides[0],2.5)
    return extra
