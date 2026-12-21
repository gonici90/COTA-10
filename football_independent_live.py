"""LIVE football model independent from bookmaker odds.

Team probabilities are produced ONLY from historical results available before kickoff:
recent form, home/away scoring, league scoring environment, Elo and a small H2H adjustment.
Bet365 prices are read only after prediction, to price markets / calculate EV / build tickets.
"""
import math, time
import football29
import adaptive_1x2
import football_markets
import history_store
import league_model
import match_evidence
import fixture_review as review
import market_engine
from datetime import datetime, timezone

import backtest_pro_walkforward as wf
import backtest_engine as bt

from contextvars import ContextVar
ticket_model = ContextVar('ticket_model', default=None)
_HISTORY = {}
TTL = 6 * 3600
HISTORY_DAYS = wf.WARMUP_DAYS


def _league_id(f):
    league = f.get('league')
    if isinstance(league, dict):
        return league.get('id') or league.get('league_id') or f.get('league_id')
    return f.get('league_id')


def normalized(engine, f, lid=None):
    h, a = engine._teams(f)
    league = f.get('league') or {}
    league = dict(league) if isinstance(league, dict) else {'name': str(league)}
    league['id'] = _league_id(f) or lid
    return dict(f, league=league, teams={'home': h, 'away': a})


def _window(f):
    day = wf._day(f)
    if not day:
        raise ValueError('Data meciului lipsește sau este invalidă')
    end = int(datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp())
    return end - HISTORY_DAYS * 86400, end


def _history(engine, fd, f, limited=False):
    lid = _league_id(f)
    if not lid:
        return []
    start, end = _window(f)
    if limited:
        today = int(datetime.now(timezone.utc).replace(hour=0,minute=0,second=0,microsecond=0).timestamp())
        start, end = today - 84 * 86400, min(today, end)
        if start >= end:
            return []
    key = ('stats-v1', str(lid), start, end, limited)
    now = time.monotonic()
    cached = _HISTORY.get(key)
    if cached and now - cached[0] < TTL:
        return cached[1]
    if not limited:
        saved = history_store.load(key, TTL)
        if saved is not None:
            age, rows = saved
            if len(_HISTORY) >= 128:
                _HISTORY.pop(next(iter(_HISTORY)), None)
            _HISTORY[key] = (now - age, rows)
            return rows
    # Keep the exact UTC window and require complete pagination. Fall back
    # to the old page size on endpoints that reject the larger request.
    def fetch_pages(size, detailed=True):
        out = []
        for page in range(1, 14):
            raw = fd._get(f'/leagues/{lid}/fixtures', {
                'start_time': start, 'end_time': end, 'status': 'finished',
                'per_page': size, 'page': page, 'lang': 'en',
                **({'include':'stats'} if detailed else {})})
            rows, pag = wf._rows_pag(raw)
            if size == 100 and not limited and 'has_more' not in pag:
                return None
            out.extend(normalized(engine, x, lid) for x in rows if isinstance(x, dict))
            if not pag.get('has_more'):
                return out
        raise ValueError('Istoric incomplet pentru această ligă')

    for size,details in ((100,True),(50,True),(50,False)):
        try:
            out=fetch_pages(size,details)
            if out is not None:
                break
        except fd.HTTPException as exc:
            if not details or not str(exc.detail).startswith(('5DollarFootballAPI HTTP 400:', '5DollarFootballAPI HTTP 422:')):
                raise
    if not limited:
        history_store.save(key, out)
    for old, (stamp, _) in list(_HISTORY.items()):
        if now - stamp >= TTL:
            _HISTORY.pop(old, None)
    if len(_HISTORY) >= 128:
        _HISTORY.pop(next(iter(_HISTORY), None), None)
    _HISTORY[key] = (now, out)
    return out


def eligible_history(engine, f, rows):
    start, end = _window(f)
    valid, conflicts = {}, set()
    for x in rows:
        if not wf._day(x) or wf._league_key(x) != wf._league_key(f):
            continue
        ts = engine._kickoff_ts(x)
        if not start <= ts < end or None in wf._score(x) or min(wf._score(x)) < 0 or not all(wf._teams(x)):
            continue
        fid = x.get('id') or x.get('fixture_id')
        if fid and str(fid) == str(f.get('id') or f.get('fixture_id')):
            continue
        key = str(fid or (ts, wf._teams(x)))
        if key in conflicts:
            continue
        if key in valid:
            prev = valid[key]
            if (wf._teams(prev), wf._score(prev), engine._kickoff_ts(prev)) != (wf._teams(x), wf._score(x), ts):
                conflicts.add(key)
                del valid[key]
            continue
        valid[key] = x
    return sorted(valid.values(), key=lambda x: (engine._kickoff_ts(x), wf._teams(x)))


def _h2h_adjust(engine, hist, home, away):
    rows=[]
    for x in hist:
        h,a=engine._teams(x); hn=str(h.get('name') or ''); an=str(a.get('name') or '')
        if {hn.lower(),an.lower()} != {home.lower(),away.lower()}: continue
        try:
            sh,sa=wf._score(x)
            if sh is None: continue
        except Exception: continue
        # express goal difference from today's home team's perspective
        diff=(sh-sa) if hn.lower()==home.lower() else (sa-sh)
        rows.append(float(diff))
    rows=rows[-6:]
    if not rows: return 0.0,len(rows)
    # H2H is deliberately a small modifier, never the foundation.
    avg=sum(rows)/len(rows)
    return max(-.18,min(.18,avg*.055)),len(rows)


def _independent_model(engine, f, history):
    hist = eligible_history(engine, f, history)
    state=wf.State()
    for x in hist: state.update(x)
    m=state.predict(f)
    home, away = wf._teams(f)
    teams = state.hist[wf._league_key(f)]
    diag = dict(history_matches=len(hist), home_sample=len(teams[home]),
                away_sample=len(teams[away]),
                home_venue=sum(r[2]=='H' for r in teams[home]),
                away_venue=sum(r[2]=='A' for r in teams[away]))
    if not m:
        return None, dict(diag, reason='insufficient_team_history')
    h,a=engine._teams(f); home=str(h.get('name') or ''); away=str(a.get('name') or '')
    adj,h2hn=_h2h_adjust(engine,hist,home,away)
    lh=max(.20,min(4.0,float(m['lh'])+adj)); la=max(.20,min(4.0,float(m['la'])-adj))
    def probs(x, y):
        g = engine._grid(x, y)
        return tuple(sum(mass for i,row in enumerate(g) for j,mass in enumerate(row)
                         if (i>j)-(i<j)==outcome) for outcome in (1,0,-1))
    baseline = probs(lh,la)
    (lh,la), validation = league_model.forecast(hist,home,away,(lh,la))
    (lh,la),evidence=match_evidence.forecast(hist,home,away,(lh,la))
    diag['evidence']=evidence
    context,similar=review.compare(hist,home,away,wf._day(f))
    diag['review']=context
    grid=review.blend(engine._grid(lh,la),similar,context['weight'])
    predicted=review.rates(grid)[:3]
    diag["adaptive_1x2"] = adaptive_1x2.forecast(hist,*wf._teams(f))
    diag.update(validation, baseline_1x2=baseline, predicted_1x2=predicted,
                h2h_matches=h2hn, h2h_goal_adjustment=round(adj,3))
    return dict(zip(('1','X','2','lh','la'),(*predicted,lh,la)),grid=grid),diag


def _settlement(outcomes, line, above):
    # Split the stake on quarter lines. A refund contributes to return, never to wins.
    lines = bt._half_lines(line)
    win = refund = positive = 0.0
    for observed, mass in outcomes:
        margins = [(observed - k) * (1 if above else -1) for k in lines]
        win += mass * sum(v > 0 for v in margins) / len(lines)
        refund += mass * sum(v == 0 for v in margins) / len(lines)
        positive += mass if max(margins) > 0 else 0
    return positive, win, refund


def _handicap(grid, team_line, *, home):
    # A team's handicap is added to its own goal difference. Convert the
    # win condition (margin + line > 0) to the threshold used by _settlement.
    outcomes = ((i - j if home else j - i, mass)
                for i, row in enumerate(grid) for j, mass in enumerate(row))
    return _settlement(outcomes, -team_line, True)


def _append(out, name, p, odd, bookp, source):
    positive, win, refund = p if isinstance(p, tuple) else (p, p, 0.)
    if not all(math.isfinite(x) for x in (positive, win, refund, odd, bookp)):
        return
    if odd <= 1.0 or win <= 0 or refund >= 1:
        return
    fair = (1 - refund) / win
    ev = win * odd + refund - 1
    # Keep the model's push/half-win mass when converting a no-margin
    # conditional price to probability of a strictly positive settlement.
    reference = min(1., max(0., bookp*(1-refund) + positive-win))
    suspicious = abs(1 / fair - bookp) > .30
    out.append(dict(market=name, reference_positive=reference, probability=round(positive*100, 1),
                    ticket_probability=market_engine.display_probability(positive),
                    model_fraction=positive, quoted_price=odd,
                    raw_probability=round(positive*100, 1),
                    refunded_stake_pct=round(refund*100, 2),
                    book_probability=round(bookp*100, 1),
                    bookmaker_odds=odd, fair_odds=round(fair, 2),
                    ev=round(ev*100, 1), safe=False,
                    value=ev>=.02 and not suspicious, suspicious=suspicious, source=source,
                    recommendation_score=round(positive*100+max(-8,min(12,ev*100))*.08, 1)))


def direct_probability(name, alt):
    if name in ('GG','NG'):
        return alt[3] if name=='GG' else 1-alt[3]
    if not name.startswith(('Under ','Over ')):
        return None
    line=float(name.split()[1])
    if not (1.5<=line<=3.5 and (line*4).is_integer()):
        return None
    # All results in the outer bins have identical settlement for this range.
    a,b,c=alt[:3]
    return _settlement([(1,a),(2,b-a),(3,c-b),(4,1-c)],line,name.startswith('Over '))


def analyze(engine, f, history, odds):
    h,a=engine._teams(f); ts=engine._kickoff_ts(f); picks=[]
    if football29.active.get():
        hist=eligible_history(engine,f,history)
        model,diag=football29.estimate([review.packet(g) for g in hist],wf._day(f),*wf._teams(f))
    else:
        model,diag=_independent_model(engine,f,history)
    league=f.get('league') or {}; league=league if isinstance(league,dict) else {'name':str(league)}
    base={'fixture_id':f.get('id') or f.get('fixture_id'),'kickoff':datetime.fromtimestamp(ts,timezone.utc).isoformat(),'league':league.get('name',''),'country':league.get('country',''),'home':h.get('name','?'),'away':a.get('name','?'),'confidence':'scazuta','markets':[],'best_market':None,'best_value':None,'odds_markets':list(odds) if isinstance(odds,dict) else [],'analysis_basis':'TEAM DATA ONLY: form + home/away + goals + Elo + H2H; bookmaker odds used only after prediction','model_diagnostics':diag}
    if football29.active.get():
        base['analysis_basis']='V29: empirical league scores adjusted for team form and opponents'
    if not model: return base
    hist=eligible_history(engine,f,history)
    grid=model['grid']
    base["scenarios"]=match_evidence.scenarios(model)
    candidate=None if football29.active.get() else ticket_model.get()
    alt=candidate.estimate(wf._league_key(f),wf._day(f),*wf._teams(f)) if candidate else None
    diag['v28_used']=[]
    if alt:
        diag['goals28']=[round(p*100,1) for p in alt]
        diag['original_goals']=dict(zip(('GG','Over 1.5','Over 2.5','Over 3.5'),review.rates(grid)[3:7]))
        for k in (1,2,3):
            diag['original_goals'][f'Under {k}.5']=1-diag['original_goals'][f'Over {k}.5']
        for pos,q in zip((1,4,5,6),(alt[3],*alt[:3])):
            values=base['scenarios'][pos][1]
            values[0][1],values[1][1]=round(q*100,2),round((1-q)*100,2)
    def append_pick(out,name,p,price,book,source):
        adjusted=direct_probability(name,alt) if alt else None
        if adjusted is None:
            return _append(out,name,p,price,book,source)
        n=len(out)
        _append(out,name,adjusted,price,book,'V28 experimental + Bet365 price')
        if len(out)>n:
            diag['v28_used'].append(name)
            out[-1]['previous_pct']=round(100*(p[0] if isinstance(p,tuple) else p),2)
    mx=engine._stage(odds.get('1x2') or odds.get('match_winner'))
    if mx:
        vals=[engine._num(mx.get(k)) for k in ('home','draw','away')]; bp=engine._devig_three(*vals)
        if bp:
            for n,p,o,b in zip(('1','X','2'),(model['1'],model['X'],model['2']),vals,bp): append_pick(picks,n,p,o,b,'Independent team model + Bet365 price')
    gm=engine._stage(odds.get('goal_line') or odds.get('goalline') or odds.get('goals') or odds.get('total_goals'))
    if gm:
        line=engine._num(gm.get('line')); over=engine._num(gm.get('over')); under=engine._num(gm.get('under')); bp=engine._devig_pair(over,under)
        if line is not None and bp:
            lam=model['lh']+model['la']; append_pick(picks,f'Over {line:g}',_settlement(review.totals(grid),line,True),over,bp[0],'Independent goals model + Bet365 price'); append_pick(picks,f'Under {line:g}',_settlement(review.totals(grid),line,False),under,bp[1],'Independent goals model + Bet365 price')
    bm=engine._stage(odds.get('btts') or odds.get('both_teams_to_score'))
    if bm:
        yes,no=engine._num(bm.get('yes')),engine._num(bm.get('no')); bp=engine._devig_pair(yes,no)
        if bp:
            py=review.rates(grid)[3]; append_pick(picks,'GG',py,yes,bp[0],'Independent goals model + Bet365 price'); append_pick(picks,'NG',1-py,no,bp[1],'Independent goals model + Bet365 price')
    am=engine._stage(odds.get('asian_handicap') or odds.get('asian'))
    if am:
        line=engine._num(am.get('line')); oh=engine._num(am.get('home')); oa=engine._num(am.get('away')); bp=engine._devig_pair(oh,oa)
        if line is not None and bp:
            g=grid
            source = 'Independent team model + Bet365 price'
            append_pick(picks, f'AH Home {line:+g}', _handicap(g, line, home=True),
                    oh, bp[0], source)
            append_pick(picks, f'AH Away {-line:+g}', _handicap(g, -line, home=False),
                    oa, bp[1], source)
    base['stat_lines'] = football_markets.expand(
        engine, f, hist, model, odds, picks, append_pick, _settlement)
    common=dict(zip(('1','X','2','GG','Over 1.5','Over 2.5','Over 3.5'),review.rates(grid)))
    common['NG']=1-common['GG']
    for k in (1,2,3):
        common[f'Under {k}.5']=1-common[f'Over {k}.5']
    if alt:
        common.update(GG=alt[3],NG=1-alt[3])
        for k,q in enumerate(alt[:3],1):
            common[f'Under {k}.5']=q
            common[f'Over {k}.5']=1-q
    if football29.active.get():
        football29.compare(picks,model['reference'],_settlement,_handicap)
        for k in (4,5):
            common[f'Under {k}.5']=sum(v for total,v in review.totals(grid) if total<=k)
            common[f'Over {k}.5']=1-common[f'Under {k}.5']
    common.update({p['market']:p['model_fraction'] for p in picks})
    base['comparisons']=review.evidence(hist,*wf._teams(f),common)
    picks.sort(key=lambda x: (x['model_fraction'], x['recommendation_score']), reverse=True)
    usable=[x for x in picks if not x['suspicious']]
    base.update({'home_xg':round(model['lh'],2),'away_xg':round(model['la'],2),'confidence':'ridicată' if min(diag['home_sample'],diag['away_sample'])>=10 and min(diag['home_venue'],diag['away_venue'])>=3 else 'medie','markets':picks,'best_market':usable[0] if usable else None,'best_value':next((x for x in usable if x['value']),None)})
    return base

def individual_fixture(engine, fd, f):
    f = normalized(engine, f)
    history = _history(engine, fd, f, limited=True)
    row = analyze(engine, f, history, {})
    if row['model_diagnostics'].get('reason') or not row['fixture_id']:
        return row
    raw = fd._get(f"/fixtures/{row['fixture_id']}/odds", {"bookmakers": "bet365"})
    return analyze(engine, f, history, engine._normalize_odds(raw))


def install(engine, fd):
    def analyze_fixture(f):
        f = normalized(engine, f)
        import stats24
        row = analyze(engine, f, _history(engine, fd, f), engine._odds_payload(f))
        return row if football29.active.get() else stats24.attach(f,row)
    engine.analyze_fixture = analyze_fixture
