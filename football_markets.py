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
            pair = bt._card_pair(f)
            if pair is None:
                continue
            h, a = pair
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
    if 'grid' in model:
        from fixture_review import totals as goal_distribution
        goals=goal_distribution(model['grid'])
    fixed = odds.get('goal_line_fixed') or odds.get('goalline_fixed')
    for quote in fixed if isinstance(fixed,list) else []:
        if isinstance(quote,dict):
            totals('',quote,goals,'Fixed goal totals',quote.get('line'))

    def handicap(prefix, quote, sample):
        stage = engine._stage(quote)
        if not stage:
            return
        line = engine._num(stage.get('line', quote.get('line')))
        prices = [engine._num(stage.get(k)) for k in ('home', 'away')]
        if line is None or not math.isfinite(line) or not (line*4).is_integer():
            return
        if not all(v and math.isfinite(v) and v > 1 for v in prices):
            return
        # Orient each historical margin towards today's home team.
        margins = [h-a for h,a in zip(sample[1], sample[2])]
        freq = Counter(margins)
        freq[min(margins)-1] += 1
        freq[max(margins)+1] += 1
        for sign, side, price, implied in zip((1,-1), ('Home','Away'), prices,
                                               engine._devig_pair(*prices)):
            outcomes = [(sign*d, n/(len(margins)+2)) for d,n in freq.items()]
            name = f'{prefix} AH {side} {sign*line:+g}'
            append(picks, name, settlement(outcomes, -sign*line, True),
                   price, implied, 'Recent match margins · ' + prefix)

    def preview(label, values, line):
        hits = sum(v > line for v in values)
        extra.append(dict(label=label, hits=hits, sample=len(values),
                          percent=round(100*(hits+1)/(len(values)+2),1)))

    corners = samples(history,home,away,'corners')
    if corners:
        handicap('Corners', odds.get('corner_asian'), corners)
        values, hosts, guests = corners
        totals('Corners ', odds.get('corner_line') or odds.get('corners') or odds.get('corner'),
               distribution(values),'Recent match corners')
        preview('Gazde · peste 3,5 cornere',hosts,3.5)
        preview('Oaspeți · peste 3,5 cornere',guests,3.5)
        preview('Total · peste 8,5 cornere',values,8.5)
    cards = samples(history,home,away,'cards')
    if cards:
        handicap('Cards', odds.get('card_asian') or odds.get('cards_asian'), cards)
        totals('Cards ', odds.get('card_line') or odds.get('cards'),
               distribution(cards[0]),'Recent match cards')
        preview('Total · peste 3,5 cartonașe',cards[0],3.5)
    offsides = samples(history,home,away,'offsides')
    if offsides:
        preview('Total · peste 2,5 ofsaiduri',offsides[0],2.5)
    return extra



def family(name):
    if name.startswith(('Over ', 'Under ')):
        return 'Total goluri'
    if name.startswith('Corners '):
        return 'Cornere'
    if name.startswith('Cards '):
        return 'Cartonașe'
    if name.startswith('AH '):
        return 'Handicap goluri'
    if name in ('GG', 'NG'):
        return 'GG / NG'
    return '1X2' if name in ('1','X','2') else 'Altele'


def coverage(engine, rows, combo, floor, ceiling):
    groups = {k: dict(before=0, eligible=0, selected=0) for k in
              ('Total goluri','1X2','GG / NG','Handicap goluri','Cornere','Cartonașe','Altele')}
    for row in rows:
        for pick in row['markets']:
            group = groups[family(pick['market'])]
            group['before'] += 1
            if engine.qualifies(pick) and engine.price_allowed(pick, floor, ceiling):
                group['eligible'] += 1
    for leg in (combo or {}).get('matches', []):
        groups[family(leg['selection'])]['selected'] += 1
    return {k:v for k,v in groups.items() if k != 'Altele' or v['before']}
