import market_engine as e, backtest_engine as bt, football_markets as fm, ticket_constraints as tc, football_independent_live as live
def test_market_coverage(monkeypatch):
    monkeypatch.setattr(fm.wf, "_teams", lambda f: f["teams"])
    hs=[dict(teams=('a','b'), corners=dict(home=5+i%2,away=5), cards={'home':{'yellow':1+i%2,'red':0},'away':{'yellow':1,'red':0}}) for i in range(12)]
    q={'current':dict(line=-.5,home=1.7,away=2.1)}
    picks=[]
    fm.expand(e,hs[0],hs,{'lh':1,'la':1},{'corner_asian':q,'card_asian':q},picks,live._append,live._settlement)
    assert len(picks)==4,picks
    for p in picks:
        assert bt._settle_selection(p['market'],2,hs[1])==(2 if 'Home' in p['market'] else 0)
    assert e._has_prices({'corner_asian':q})
    assert bt._settle_selection('Cards AH Home -0.75',2,hs[1])==1.5
    assert bt._settle_selection('Corners AH Away +0.75',2,hs[1])==.5
    def pick(name,prob,odd):
        return dict(market=name, probability=prob,bookmaker_odds=odd)
    rows=[dict(home=str(i),away='b',model_diagnostics={},markets=[pick('Under 3.5',71,1.59),pick('Corners Over 8.5',70.8,1.59),pick('GG',90,1.71)]) for i in range(10)]
    def build():
        return tc.build_combo(rows,100,odds_min=100,odds_max=110,leg_odds_max=1.70)
    combo,d=build()
    assert d['market_swaps']==5 and 100<=combo['combined_odds']<=110
    assert all(m['odds']<=1.7 for m in combo['matches'])
    cov=fm.coverage(e,rows,combo,1,1.7)
    assert cov['GG / NG']['eligible']==0 and cov['Cornere']['selected']==5
    for row in rows:row['markets'][1]['probability']=40
    assert build()[1]['market_swaps']==0
    for row in rows:row['markets']=row['markets'][:1]
    assert build()[1]['market_swaps']==0


def test_cross_fixture_mix():
    def option(name, p):
        return dict(market=name, combo_prob=p, bookmaker_odds=1.6)
    goals = [option('Over 1.5', .7) for _ in range(4)]
    base = (1.6**4, .7**4, goals, 1.6)
    fixtures = [[g] for g in goals] + [[option('GG', .67)]]
    mixed = tc._search_mix(base, fixtures, 6, 7, 1, 1.7, 4, 4)
    assert mixed[1] >= base[1]*.90
    assert len(mixed[2]) == 4 and mixed[2][-1]['market']=='GG'
    fixtures[-1][0]["bookmaker_odds"] = 1.71
    assert tc._search_mix(base, fixtures, 6, 7, 1, 1.7, 4, 4) == base


def test_mixed_filter():
    def market(name, price, prediction):
        return dict(market=name, probability=prediction, bookmaker_odds=price)
    rows = [dict(home=str(i), away='b', model_diagnostics={},
                 markets=[market('Under 3.5',1.42,82),market('Over 1.5',1.33,86),
                          market('Corners Over 8.5',1.51,90)]) for i in range(19)]
    def analyze():
        return tc.apply(dict(ranking=rows), 150, odds_min=150, leg_odds_min=1.2,
                        leg_odds_max=1.5, mixed_markets=True)
    assert analyze()['suggested_combo'] is None
    for row in rows[:8]:
        row['markets'].append(market('1',1.42,62))
    result=analyze()
    ticket=result['suggested_combo']
    assert 150 <= ticket['combined_odds'] <= 500
    assert all(1.2 <= m['odds'] <= 1.5 for m in ticket['matches'])
    assert result['combo_diagnostics']['other_selections']*3 >= len(ticket['matches'])
    assert len({m['home'] for m in ticket['matches']}) == len(ticket['matches'])
    for row in rows[1:8]:
        row['markets'].pop()
    assert analyze()['combo_diagnostics']['other_selections']==1


def test_unrounded_selection():
    def option(name,prob,score):
        return dict(market=name,model_fraction=prob,ticket_probability=71.,
                    bookmaker_odds=1.41,recommendation_score=score)
    rows=[dict(home='a',away='b',model_diagnostics={},markets=[
        option('Under 3.5',.70998,73),option('GG',.71002,72)])]
    for fixtures in (tc._candidate_fixtures(rows,10),e._combo_candidates(rows,10)):
        assert fixtures[0][0]['market']=='GG'
        assert fixtures[0][0]['combo_prob']==.71002


def test_mix_keeps_eligible_boundary():
    def option(name,prob,price):
        return dict(market=name,combo_prob=prob,bookmaker_odds=price)
    goals=[option('Under 3.5',.7,1.5) for _ in range(3)]
    base=(1.5**3,.7**3,goals,1.5)
    fixtures=[[x] for x in goals]
    fixtures[-1].extend([option('1',.69,1.4999),option('GG',.68,1.5)])
    mixed=tc._search_mix(base,fixtures,1.5**3,3.38,1,1.7,3,3)
    assert mixed[2][-1]['market']=='GG'


def test_default_preferred_band():
    def option(name,prob,price):
        return dict(market=name,probability=prob,bookmaker_odds=price)
    rows=[dict(home='a',away='b',model_diagnostics={},markets=[
        option('Under 3.5',73,1.93999),option('GG',72,1.94)])]
    combo,_=e.build_combo(rows,2)
    assert combo['target_met'] and combo['matches'][0]['selection']=='GG'
