"""Analiza Cota AI v24.0: odds-independent LIVE football model."""
from fastapi.responses import HTMLResponse
import server_v18
import stats24
import market_engine, auto_data
import football_independent_live
import football_hybrid_patch

football_independent_live.install(market_engine,auto_data)
app=server_v18.app
import cup_schedule
app.include_router(cup_schedule.router)
import football_archive
app.include_router(football_archive.router)
app.version='29.0'

def _drop(path):
    app.router.routes[:]=[r for r in app.router.routes if not (getattr(r,'path',None)==path and 'GET' in (getattr(r,'methods',None) or set()))]
for _p in ('/','/health'): _drop(_p)

@app.get('/health')
def health():
    return {'status':'ok','version':'29.0','football_provider':'5DollarFootballAPI','live_model':'V29 empirical scores, form and opponent adjustment (football UI)','odds_role':'PRICE/EV ONLY - never probability input','live_markets':['1','X','2','Goals Over/Under','BTTS','Asian Handicap','Corners','Cards','Fixed goals'],'backtest':'V24.0 shared football model and default optimizer','history_cutoff':'previous UTC days only'}

@app.get("/goluri",response_class=HTMLResponse)
def goals_report():
    import goal_audit
    stats24.refresh()
    return HTMLResponse(goal_audit.page(),headers=_headers)


@app.get("/v26",response_class=HTMLResponse)
def trial_report():
    import trial26
    stats24.refresh()
    return HTMLResponse(trial26.page(),headers=_headers)


@app.get("/precizie",response_class=HTMLResponse)
def precision_report():
    import forecast_audit
    stats24.refresh()
    return HTMLResponse(forecast_audit.page(),headers=_headers)


@app.get('/api/forecast/comparison')
def comparison24():
    stats24.refresh()
    return JSONResponse(stats24.report,headers=_headers)


@app.get('/',response_class=HTMLResponse)
def home():
    response=server_v18.home(); html=response.body.decode('utf-8')
    html=html.replace('ENGINE v15.0','ENGINE v24.0').replace('engine v15.0','engine v24.0')
    html=html.replace('API PRO v15 MULTIMARKET: motorul nu mai caută doar solist. Pentru fiecare meci compară 1/X/2 și Over/Under pe goal-line atunci când istoricul Pro conține cota Bet365 reală. Toate piețele concurează în același optimizer; maximum o selecție pe meci, fără cote inventate și fără look-ahead.','V24.0 · Fotbal. Analiza și simularea folosesc același model și rezultatele din zilele UTC anterioare. Simularea folosește filtrele implicite, ligile din arhivă și cotele de închidere sau deschidere disponibile. Cotele și meciurile pot diferi de cele din analiza live.')
    html=html.replace('<div id="out">','<section class="card" id="forecast24"><h3>Model adaptiv V24 · 1X2</h3><div id="metrics24">Se verifică arhiva…</div><p><a href="/goluri" style="color:#8ce4b4">Test V29 · comparație cu versiunile vechi →</a></p><p><a href="/v26" style="color:#8ce4b4">V26 · Evaluare XGBoost →</a></p><a href="/precizie" style="color:#8ce4b4">Test V25 și precizie pe ligi →</a></section>'+cup_schedule.PANEL+football_archive.PANEL+'<div id="out">',1)
    from backtest_pro_multimarket import latest_review as audit
    note = '<p>V24 estimează rezultatul final (1, X sau 2). Un motor separat alege selecțiile biletelor.</p>'
    if audit and audit['groups'].get('total'):
        from html import escape
        g = audit['groups']['total']
        note += (f"<p>Simulare rapidă din lista generală · cota 10 · {escape(audit['start'])} – {escape(audit['end'])}<br>"
                 f"Selecții cu profit, inclusiv parțial · {g['hits']} din {g['n']} ({g['observed']}%). "
                 f"Estimarea medie inițială a fost {g['predicted']}%.<br>"
                 f"Bilete cu profit · {audit['wins']} din {audit['tickets']}.</p>")
    html = html.replace('<div id="metrics24">',note+'<div id="metrics24">',1)
    html = html.replace('const r=await fetch(url);', 'const r=await runAnalysis(url);', 1)
    html=html.replace('<div class="analyze-wrap">','<div class="analyze-wrap" style="flex-direction:column;align-items:stretch"><label style="display:block;margin:6px 0"><input type="checkbox" id="mixMarkets" style="width:auto" checked> Fotbal · minimum două piețe</label>',1)
    html=html.replace('<div id="out">','<div id="marketCoverage"></div><div id="out">',1)
    html=html.replace('ENGINE v24.0','ENGINE v29.0').replace('engine v24.0','engine v29.0')
    html=html.replace('<label style="display:block;margin:6px 0"><input type="checkbox" id="mixMarkets"', '<button type="button" class="analyze-main" style="margin-bottom:8px" onclick="onlyReports(this)">FOTBAL · ANALIZĂ FĂRĂ COTE</button><label style="display:block;margin:6px 0"><input type="checkbox" id="mixMarkets"',1)
    html=html.replace('<label style="display:block;margin:6px 0"><input type="checkbox" id="mixMarkets"', '<label style="display:block;margin:6px 0"><input type="checkbox" id="useV29" style="width:auto" checked> Fotbal · V29 experimental</label><small>Scoruri din ligă, formă și adversari. Debifează pentru comparație cu V24.3. Testul istoric privește meciuri individuale.</small><label style="display:block;margin:6px 0"><input type="checkbox" id="mixMarkets"',1)
    html=html.replace('Safety-first • multi-sport','Fotbal · evaluare experimentală').replace('Fotbalul păstrează motorul Bet365.', 'La fotbal estimăm scorurile din istoricul ligii. Bet365 furnizează cotele.').replace('Fotbal și MIX · Pronosticuri în ordinea probabilității estimate','Fotbal · comparație între echipe și ligă')
    return HTMLResponse(html.replace('</body>', CLIENT + '</body>', 1))

# Render runs one Uvicorn process. Keep a bounded, short-lived set of jobs
# here so disconnects do not cancel the underlying synchronous analysis.
import logging
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from functools import wraps
from fastapi import HTTPException
from fastapi.responses import JSONResponse
from fastapi.encoders import jsonable_encoder
from server_v4 import analyze
import history_store


@app.on_event("startup")
def start_history_store():
    stats24.refresh()
    def daily():
        while True:
            time.sleep(900)
            stats24.refresh()
    threading.Thread(target=daily,daemon=True).start()
    from backtest_pro_multimarket import audit_cached_archive
    threading.Thread(target=audit_cached_archive, daemon=True).start()

_pool = ThreadPoolExecutor(max_workers=1)
_lock = threading.Lock()
_jobs = {}
_headers = {'Cache-Control': 'no-store'}


def _run(params, tracker):
    stats24.refresh()
    start = time.monotonic()
    try:
        token = football_hybrid_patch.progress.set(tracker)
        try:
            result = analyze(**params)
        finally:
            football_hybrid_patch.progress.reset(token)
        if result.get('v29'):
            logging.getLogger('uvicorn.error').info('V29 analyzed=%s displays=%s selections=%s',result.get('analyzed'),len(result['ranking']),len((result.get('suggested_combo') or {}).get('matches',[])))
        if result.get('v28_ticket'):
            v=result['v28_ticket']
            logging.getLogger('uvicorn.error').info('V28 ticket covered=%s total=%s selected=%s legs=%s',v['covered'],v['total'],sum(x['previous'] is not None for x in v['sources']),len(v['sources']))
        logging.getLogger('uvicorn.error').info('Live coverage %s',tracker)
        logging.getLogger('uvicorn.error').info(
            'Analysis finished: days=%s attempted=%s seconds=%.1f',
            params['period_days'], result.get('attempted'), time.monotonic()-start)
        return JSONResponse(jsonable_encoder(result), headers=_headers)
    except HTTPException as exc:
        return JSONResponse({'detail': exc.detail}, status_code=exc.status_code, headers=_headers)
    except Exception:
        logging.getLogger('uvicorn.error').exception('Analysis failed')
        return JSONResponse({'detail': 'Eroare internă la analiză.'}, status_code=500, headers=_headers)


def _finish(job):
    job['finished'] = time.monotonic()


@app.post('/api/analysis/start')
@wraps(analyze)
def start_analysis(**params):
    # Reuse FastAPI's validation and the exact defaults of /api/analyze.
    with _lock:
        now = time.monotonic()
        for key, job in list(_jobs.items()):
            if now - job.get('finished', now) > 600:
                del _jobs[key]
        active = 0
        for key, job in _jobs.items():
            if 'finished' not in job:
                active += 1
                if job['params'] == params:
                    return {'id': key}
        if active >= 3:
            raise HTTPException(503, 'Sunt deja trei analize în lucru. Reîncearcă puțin mai târziu.')
        if len(_jobs) >= 12:
            del _jobs[next(k for k, j in _jobs.items() if 'finished' in j)]
        key = secrets.token_hex(16)
        tracker = {}
        job = _jobs[key] = {'params': params, 'tracker':tracker, 'future': _pool.submit(_run, params, tracker)}
        job['future'].add_done_callback(lambda _: _finish(job))
        return {'id': key}


@app.get('/api/analysis/status/{key}')
def analysis_status(key: str):
    with _lock:
        job = _jobs.get(key)
    if not job:
        raise HTTPException(404, 'Analiza a expirat sau serverul a repornit. Reia analiza.')
    future = job['future']
    if not future.done():
        return JSONResponse({'running': future.running(), **job['tracker']}, status_code=202, headers=_headers)
    return future.result()


CLIENT = r"""<script>
function showReview(card,r,chosen,line,pct,fmt){
  const review=r.model_diagnostics.review;
  if(!review)return;
  const add=(parent,tag,text)=>line(parent,tag,text);
  const title=name=>name==='1'?r.home+' câștigă':name==='2'?r.away+' câștigă':name==='X'?'Egal':name==='GG'?'Ambele marchează':name==='NG'?'Cel puțin o echipă nu marchează':name.replace('Corners','Cornere').replace('Cards','Cartonașe').replace('Over','Peste').replace('Under','Sub').replace('Home','gazde').replace('Away','oaspeți');
  const text=(x)=>add(card,'p',x);
  const entries=r.comparisons||[];
  const featured=entries.find(x=>x.name===chosen?.selection)||entries.find(x=>['1','X','2'].includes(x.name));
  const sources=[r.home+' acasă',r.away+' în deplasare','Întâlniri directe'];
  const size=xs=>xs.reduce((a,b)=>a+b,0);
  function explain(parent,m){
    const b=m.reference_bin;
    if(b){
      add(parent,'p','Simulare pe 60 de zile, toate ligile monitorizate · pentru estimări de '+b.low+'–'+(b.low+10)+'% la aceeași piață, media a fost '+pct(b.mean)+'. S-au confirmat '+b.hits+' din '+b.n+' ('+pct(100*b.hits/b.n)+').'+(b.n<30?' Eșantion mic.':''));
    }
    const groups=[m.home,m.away,m.direct];
    const describe=i=>groups.map((v,k)=>size(v)?sources[k]+' · '+v[i]+' din '+size(v):null).filter(Boolean).join(' / ');
    add(parent,'p','În favoare · '+(describe(0)||'date insuficiente'));
    add(parent,'p','Împotrivă · '+(describe(1)||'date insuficiente'));
    const signs=groups.slice(0,2).map(v=>Math.sign(v[0]-v[1]));
    if(signs[0]*signs[1]<0)add(parent,'p','Seriile de acasă și din deplasare indică direcții opuse.');
    if(groups.some(v=>v[2]))add(parent,'p','Rezultatele cu miză returnată integral nu sunt victorii sau înfrângeri.');
  }
  if(featured){
    add(card,'strong',(chosen?'Selecția biletului':'Rezultatul 1X2 cu probabilitatea cea mai mare')+' · '+title(featured.name)+' · '+pct(featured.pct));
    explain(card,featured);
    if(featured.pct<50)text('Modelul estimează sub 50% pentru această variantă.');
  }
  const h=review.home,a=review.away;
  text(r.home+' a marcat în '+h.scored+' din '+h.n+' meciuri și a primit gol în '+h.conceded+'. '+r.away+' a marcat în '+a.scored+' din '+a.n+' și a primit gol în '+a.conceded+'.');
  const rest=(t,x)=>t+' · '+x.gap+' zile de la ultimul meci din ligă, '+x.busy+' partide în ultimele 14 zile';
  text(rest(r.home,h)+' / '+rest(r.away,a)+'. Cupele și alte competiții nu sunt incluse.');
  const fields={shots_on_target:'Șuturi pe poartă',shots_off_target:'Șuturi pe lângă poartă',dangerous_attacks:'Atacuri periculoase',possession:'Posesie (%)',xg:'xG din meciurile jucate',corners:'Cornere'};
  for(const [club,side] of [[r.home,h],[r.away,a]]){
    const info=add(card,'details','');
    add(info,'summary',club+' · ultimele '+side.n+' partide');
    add(info,'p','Medii pe meci · echipa / adversarii. Numărul din paranteză arată acoperirea.');
    for(const [field,label] of Object.entries(fields)){
      const v=side.stats[field];
      add(info,'p',label+' · '+(v?fmt(v[0])+' / '+fmt(v[1])+' ('+v[2]+')':'date indisponibile'));
    }
    for(const [day,rival,x,y,venue] of side.results)add(info,'p',day+' · '+(venue==='H'?club+' '+x+'–'+y+' '+rival:rival+' '+y+'–'+x+' '+club));
  }
  const all=add(card,'details','');
  add(all,'summary','Argumente pro și contra · '+entries.length+' variante');
  add(all,'p','Procentele sunt estimări. Pentru fiecare scenariu vezi ultimele cinci meciuri pe terenul respectiv și până la șase întâlniri directe. Un meci poate apărea în mai multe serii. La handicap și totaluri asiatice, rezultatele parțiale sunt grupate după semn.');
  for(const m of entries){
    const entry=add(all,'details','');
    add(entry,'summary',title(m.name)+' · '+pct(m.pct));
    explain(entry,m);
  }
  if(r.model_diagnostics.engine29)return;
  const valid=review.validation;
  text('Meciuri similare în ligă · '+review.n+' · pondere în estimare '+pct(100*review.weight)+'. '+(valid?'Test pe '+valid.n+' meciuri ulterioare. Eroare Brier medie, mai mică este mai bună · bază '+valid.baseline+' / combinație testată '+valid.candidate+'.':'Istoric insuficient pentru validare. Se păstrează modelul de bază.'));
}

function matchEvidence(box,data){
  const rows=data.reports||[];
  if(!rows.length){line(box,'p',data.plan_notice||'Nu sunt fișe disponibile pentru perioada aleasă.');return;}
  const panel=document.createElement('section');
  panel.className='card';
  function line(parent,tag,text){
    const el=document.createElement(tag);
    el.textContent=text;
    parent.append(el);
    return el;
  }
  line(panel,'h3','Analiza fiecărui meci');
  const style=document.createElement('style');
  style.textContent='.match-review details{padding:10px 0;border-top:1px solid #71809655;overflow-wrap:anywhere}.match-review details details{margin:8px 0;padding:9px 10px;background:#8399bf0d;border-radius:8px}.match-review summary{cursor:pointer;line-height:1.55}.match-review p{font-size:14px;line-height:1.55;margin:9px 0}.match-review strong{display:block;margin:14px 0 6px}';
  panel.classList.add('match-review');
  panel.append(style);
  line(panel,'p','V = victorie · E = egal · Î = înfrângere. Cel mai recent rezultat este în dreapta. Date din aceeași competiție.');
  const ticket=data.suggested_combo?.matches||[];
  const pick=r=>ticket.find(t=>t.home===r.home&&t.away===r.away&&t.kickoff===r.kickoff);
  line(panel,'p',rows.length+' meciuri · '+(data.hybrid?.started||0)+' deja începute · '+(data.insufficient_history||0)+' cu istoric insuficient. Filtrele biletului nu schimbă aceste estimări.');
  if(data.plan_notice)line(panel,'p',data.plan_notice);
  for(const err of data.analysis_errors||[])line(panel,'p',err.match+' · date indisponibile');
  const pct=v=>Number(v).toLocaleString('ro-RO',{maximumFractionDigits:1})+'%';
  const fmt=v=>(Number(v)||0).toLocaleString('ro-RO',{maximumFractionDigits:3});
  const signed=v=>(v>0?'+':'')+fmt(v);
  for(const r of rows){
    const d=r.model_diagnostics||{}, e=d.evidence;
    if(!e){
      if(d.engine29){
        line(panel,'p',r.home+' – '+r.away+' · istoric insuficient. V29 cere 30 de meciuri în ligă și câte 6 pentru fiecare echipă.');
        continue;
      }
      line(panel,'p',r.home+' – '+r.away+' · istoric insuficient ('+d.home_sample+' / '+d.away_sample+' meciuri, minimum 6 pentru fiecare echipă).');
      continue;
    }
    const card=document.createElement('details');
    const chosen=pick(r);
    line(card,'summary',(chosen?'Pe bilet · ':'')+r.home+' – '+r.away);
    const p=t=>line(card,'p',t);
    showReview(card,r,chosen,line,pct,fmt);
    if(d.goals28&&!d.engine29){
      const section=line(card,'details','');
      line(section,'summary','Goluri · a doua estimare, V28 experimental');
      ['Under 1.5','Under 2.5','Under 3.5','GG'].forEach((key,i)=>{
        const original=d.original_goals?{pct:100*d.original_goals[key]}:r.comparisons?.find(m=>m.name===key);
        if(!original)return;
        const alt=d.goals28[i];
        const label=['Sub 1,5','Sub 2,5','Sub 3,5','Ambele marchează'][i];
        line(section,'p',label+' · V24.3 '+pct(original.pct)+' · V28 '+pct(alt)+((original.pct>=50)!==(alt>=50)?' · modele în dezacord':''));
      });
      line(section,'p',d.v28_used?.length?'V28 folosit pe piețele acoperite.':'Estimări V28 pentru comparație.');
    }
    const groups=r.scenarios||[];
    const ordered=values=>[...values].sort((a,b)=>b[1]-a[1]);
    const names={'1':r.home,'2':r.away,'X':'Egal'};
    if(groups.length){
      const ranks=ordered(groups[0][1]);
      line(card,'strong',r.league+' · '+new Date(r.kickoff).toLocaleString('ro-RO',{timeZone:'Europe/Bucharest'}));
      p('Rezultat estimat, în ordinea probabilității · '+ranks.map(([k,v])=>names[k]+' '+pct(v)).join(' / '));
      if(ranks[0][1]<50)p('Niciun rezultat individual nu trece de 50%.');
      for(const [label,values] of groups.slice(1)){
        p(label+' · '+ordered(values).map(([k,v])=>k+' '+pct(v)).join(' / '));
      }
      const h=e.home.venue,a=e.away.venue;
      if(h.n&&a.n){
        const rate=(s,k)=>fmt(Math.round(s[k]/s.n*100)/100);
        line(card,'strong','Atac și apărare pe teren propriu și în deplasare');
        p(r.home+' marchează acasă în medie '+rate(h,'gf')+' goluri, iar '+r.away+' primește în deplasare '+rate(a,'ga')+'.');
        p(r.away+' marchează în deplasare în medie '+rate(a,'gf')+' goluri, iar '+r.home+' primește acasă '+rate(h,'ga')+'.');
      }
      if(r.stat_lines?.length){
        line(card,'strong','Frecvențe istorice din meciurile celor două echipe');
        for(const x of r.stat_lines)p(x.label+' · '+x.hits+' din '+x.sample);
      }
    }
    const form=s=>s.n?s.form+' · '+s.gf+' marcate, '+s.ga+' primite ('+s.n+' meciuri)':'istoric insuficient';
    if(chosen)p(chosen.selection+' · '+fmt(chosen.ticket_probability)+'% estimat de model · cotă '+fmt(chosen.odds));
    for(const [name,side,venue] of [[r.home,e.home,'Acasă'],[r.away,e.away,'În deplasare']]){
      line(card,'strong',name);
      p('Formă recentă · '+form(side.last));
      p(venue+' · '+form(side.venue));
    }
    line(card,'strong','Întâlniri directe');
    if(!e.meetings.length)p('Nicio întâlnire în istoricul disponibil pentru această ligă.');
    for(const m of [...e.meetings].reverse())p(m.date+' · '+m.home+' '+m.score+' '+m.away);
    if(d.engine29){
      line(card,'strong','V29 · profilul ligii');
      p(d.history_matches+' partide anterioare · '+fmt(d.league_goals)+' goluri pe meci. Cel puțin 4 goluri în '+d.high_scores[0]+' partide și cel puțin 5 în '+d.high_scores[1]+'.');
      p('Media estimată pentru acest meci · '+r.home+' '+fmt(r.home_xg)+' / '+r.away+' '+fmt(r.away_xg)+'. Istoricul ține cont de teren, adversari, șuturi pe poartă și xG când există. Întâlnirile directe sunt ponderate pentru a limita numărarea dublă.');
    }else{
    line(card,'strong','Calculul golurilor înainte de comparația cu meciurile similare');
    p('Estimare inițială '+fmt(e.before)+' · corecție de formă '+signed(e.form_delta)+' · corecție H2H '+signed(e.direct_delta)+' · total de bază '+fmt(e.after)+'.');
    p('Goluri estimate · '+r.home+' '+fmt(r.home_xg)+' / '+r.away+' '+fmt(r.away_xg));
    p('Ajustarea H2H a diferenței dintre echipe · '+signed(d.h2h_goal_adjustment)+' pentru gazde, cu efect invers pentru oaspeți, înainte de ajustarea pe ligă.');
    p('Teste cronologice în ligă · '+e.validation+' meciuri. O corecție suplimentară de zero indică lipsa datelor, lipsa unui avantaj în test sau efect nul. Cornerele și cartonașele au calcule separate.');
    }
    line(card,'strong','Miza în clasament');
    const st=r.standings;
    if(st){
      p([r.home,r.away].map((name,i)=>{const x=i?st.away:st.home;return name+' · locul '+x.place+', '+x.pts+' puncte din '+x.played+' meciuri'}).join(' / '));
      for(const [name,side] of [[r.home,st.home],[r.away,st.away]]){
        p(name+' · '+(side.leader_gap?side.leader_gap+(side.leader_gap===1?' punct':' puncte')+' până la primul loc':'la egalitate de puncte cu liderul sau pe primul loc')+(side.overtake?'. Cu o victorie poate depăși la puncte '+side.overtake+(side.overtake===1?' adversară':' adversare')+', dacă restul rezultatelor rămân neschimbate.':'.'));
      }
      const behind=st.trailing==='home'?r.home:r.away;
      p((!st.gap?'Echipele sunt la egalitate de puncte.':st.gap<3?behind+' poate depăși adversara la puncte cu o victorie.':st.gap===3?behind+' poate egala adversara la puncte cu o victorie.':'Diferență de '+st.gap+' puncte.')+' Clasament '+(st.season||'curent')+(st.source==='computed'?' calculat din rezultate, fără depunctări administrative.':'.'));
    }else p('Clasament indisponibil sau echipe din grupe diferite.');
    line(card,'strong','Accidentări și suspendări');
    if(!r.squads)p('Fără date verificate pentru acest meci. Pot exista absențe.');
    else{
      p('Sursa este Fantasy Premier League. Situația curentă poate diferi de lotul din ziua meciului.');
      r.squads.forEach((players,i)=>{
        line(card,'strong',i?r.away:r.home);
        if(!players.length)p('Nicio alertă în sursă.');
        for(const x of players)p(x.name+' · '+({i:'accidentat',s:'suspendat',d:'incert'}[x.status])+' · '+x.news);
      });
    }
    p('Clasamentul și informațiile despre lot sunt context pentru analiză. Nu modifică procentele estimate.');
    panel.append(card);
  }
  box.append(panel);
}

function showMarkets(data){
  const box=document.getElementById('marketCoverage');
  if(!box)return;
  box.replaceChildren();
  if(data?.analysis_only){matchEvidence(box,data);return;}
  if(!data?.market_coverage)return;
  const msg=t=>{const el=document.createElement('p');el.textContent=t;box.append(el);};
  msg('Program · '+data.api_fixtures+' meciuri primite · '+data.attempted+' verificate · '+data.ranking.length+' afișate · '+(data.suggested_combo?.matches?.length||0)+' pe bilet.');
  const v=data.v28_ticket;
  if(data.v29){
    msg('V29 · se compară cu nivelul de bază al ligii. Pentru simulare cerem minimum 50% estimat și cel puțin 3 puncte procentuale peste reper. Filtru experimental, fără garanție de precizie. Totalurile de la 4,5 în sus, cornerele și cartonașele sunt doar informative.');
    if(!data.suggested_combo)msg('Nu s-a găsit un bilet în condițiile alese. Filtrele au rămas active.');
  }else if(v){
    msg('V28 experimental · '+v.covered+' din '+v.total+' meciuri cu cote au avut piețe calculate de V28.'+(v.covered?'':' Se folosesc estimările V24.3.'));
    for(const s of v.sources){
      msg(s.home+' – '+s.away+' · '+(s.previous==null?'V24.3':'V28 '+s.current+'% (V24.3 estima '+s.previous+'%)'));
    }
  }else msg('Generator · V24.3');

  const panel=document.createElement('details');
  const summary=document.createElement('summary');
  summary.textContent='Piețe analizate · înainte și după filtre';
  panel.append(summary);
  const table=document.createElement('table');
  table.style.cssText='width:100%;font-size:13px;text-align:right';
  function row(values){
    const tr=table.insertRow();
    values.forEach((value,i)=>{
      const cell=tr.insertCell();
      cell.textContent=value;
      if(!i)cell.style.textAlign='left';
    });
  }
  row(['Piață','Calculate','Eligibile','Pe bilet']);
  for(const [name,v] of Object.entries(data.market_coverage)){
    row([name,v.before,v.eligible,v.selected]);
  }
  const note=document.createElement('p');
  const d=data.combo_diagnostics||{};
  if(d.mixed_markets){
    const status=document.createElement('p');
    status.textContent=d.mix_total ?
      'Piețe mixte · '+d.other_selections+' din '+d.mix_total+' selecții în afara totalului de goluri. Estimarea modelului pentru biletul mixt poate fi mai mică.' :
      'Nu am găsit o combinație cu minimum două piețe în limitele alese.';
    box.append(status);
    panel.open=!d.mix_total;
    note.textContent='Se caută cel puțin o treime din selecții în afara totalului de goluri. Dacă nu se atinge această proporție, se păstrează minimum două piețe distincte.';
  }else{
    note.textContent='Număr de pronosticuri individuale înainte și după filtre.';
  }
  panel.append(table,note);
  box.append(panel);
  matchEvidence(box,data);
}
async function metrics24(){
 const el=document.getElementById('metrics24');
 if(!el)return;
 try{
  const r=await fetch('/api/forecast/comparison',{cache:'no-store'});
  if(!r.ok)throw Error();
  const a=await r.json();
  const lines=[];
  if(a.day){
   lines.push('Actualizare '+a.day+' UTC · '+a.done+'/'+a.leagues+' ligi · '+a.matches+' meciuri în arhivă');
   lines.push('Meciuri cu xG de la furnizor · '+(a.coverage.xg||0)+' · cu șuturi pe poartă · '+(a.coverage.shots_on_target||0));
   for(const [days,m] of [[20,a.short],[60,a.long]]){
    if(!m.n)continue;
    lines.push(days+' zile · '+m.n+' meciuri comune');
    for(const k of ['v23','v24']){
     lines.push(k.toUpperCase()+' · '+m[k].hits+' corecte ('+(100*m[k].hits/m.n).toFixed(1)+'%) · Brier '+m[k].brier);
    }
   }
   lines.push('Evaluare pe meciuri individuale, separată de bilete. Un scor Brier mai mic indică probabilități mai precise.');
  }else lines.push('Rezultatele comparației nu sunt încă disponibile.');
  el.style.whiteSpace='pre-line';
  el.textContent=lines.join('\n');
  if(!a.day || a.done<a.leagues)setTimeout(metrics24,30000);
 }catch(e){el.textContent='Comparație indisponibilă momentan.';}
}
metrics24();
async function onlyReports(btn){
  const out=document.getElementById('out');
  const date=document.querySelector('input[type=date]');
  const days=document.getElementById('periodDays');
  const params=new URLSearchParams({day:date.value,period_days:days?.value||1,sport:'football',analysis_only:'true'});
  btn.disabled=true;
  out.innerHTML='<div class="loading"><small>Se analizează echipele…</small></div>';
  try{
    const r=await runAnalysis('/api/analyze?'+params);
    const body=await r.json();
    if(!r.ok)throw Error(body.detail||'Analiza nu a putut fi finalizată.');
    out.replaceChildren();
    document.getElementById('marketCoverage').scrollIntoView({block:'start'});
  }catch(e){out.textContent=e.message;}finally{btn.disabled=false;}
}
async function runAnalysis(url){
  if(document.getElementById('useV29')?.checked)url+='&use_v29=true';
  if(document.getElementById('mixMarkets')?.checked)url+='&mixed_markets=true';
  document.getElementById('marketCoverage')?.replaceChildren();
  const wait = ms => new Promise(resolve => setTimeout(resolve,ms));
  const started = Date.now();
  function note(message){
    const el = document.querySelector('#out .loading small');
    if(el) el.textContent = message;
  }
  async function request(path,method){
    for(let i=0;i<7;i++){
      const controller = new AbortController();
      const timer = setTimeout(()=>controller.abort(),30000);
      try {
        const r = await fetch(path,{method,signal:controller.signal,cache:'no-store'});
        if(![502,503,504].includes(r.status) || r.headers.get('content-type')?.includes('application/json')){
          const body = await r.json();
          return {ok:r.ok,status:r.status,json:async()=>body};
        }
      } catch(e) {} finally { clearTimeout(timer); }
      note('Se reface conexiunea cu serverul…');
      await wait(Math.min(10000,1000*2**i));
    }
    throw Error('Conexiunea cu serverul s-a întrerupt. Reia analiza cu aceleași filtre.');
  }
  const start = await request(url.replace('/api/analyze?', '/api/analysis/start?'),'POST');
  if(!start.ok) return start;
  const {id} = await start.json();
  while(true){
    const r = await request('/api/analysis/status/'+id,'GET');
    if(r.status !== 202){
      showMarkets(await r.json());
      return r;
    }
    const {running,done,total,detailed,context} = await r.json();
    if(context || url.includes('analysis_only=true')){
      note(context?'Se verifică situația din clasament și datele de lot…':'Se verifică istoricul · '+(done||0)+' / '+(total||'…'));
      await wait(2500);
      continue;
    }
    note((total ? (done===total?'Se compară selecțiile':'Meciuri verificate '+done+'/'+total+' · cote detaliate '+detailed) : running?'Se încarcă programul':'Analiza așteaptă la rând')+' · '+Math.floor((Date.now()-started)/1000)+' s');
    await wait(2500);
  }
}
</script>"""
