"""Analiza Cota AI v9.6: Pro historical backtest UI (20/40/60 days)."""
from fastapi import HTTPException, Query
from fastapi.responses import HTMLResponse

import server_v6
import auto_data
import backtest_engine
import history_store
import odds_sports

app = server_v6.app
app.version = "9.6"


def _drop_get(path):
    app.router.routes[:] = [
        route for route in app.router.routes
        if not (
            getattr(route, "path", None) == path
            and "GET" in (getattr(route, "methods", None) or set())
        )
    ]


for _path in ("/", "/health"):
    _drop_get(_path)


@app.get("/health")
def health():
    return {
        "status": "ok",
        "version": "9.6",
        "football_provider": "5DollarFootballAPI Pro hybrid + Bet365",
        "multisport_provider": "The Odds API",
        "the_odds_api_configured": odds_sports.configured(),
        "optimizer": "safety-first-global + ticket/per-match constraints",
        "football_fetch": "bulk scan + shortlisted full odds",
        "backtest": "20/40/60 day Pro historical ticket simulation",
        "ui": "pro-multisport-v6",
    }


@app.get("/api/backtest/start")
def start_backtest(
    days: int = Query(...),
    detailed: bool = False,
    target: float = Query(10.0, ge=1.05, le=500.0),
):
    try:
        if not auto_data.plan()['bulk']:
            raise HTTPException(403, "Simularea extinsă necesită acces la cote în lot, disponibil pe PRO.")
        job_id, created = backtest_engine.start(days, target, detailed)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"job_id": job_id, "created": created}


@app.get("/api/backtest/status")
def backtest_status(job_id: str = Query(..., min_length=1, max_length=64)):
    job = backtest_engine.status(job_id)
    if not job:
        saved = history_store.load(('bt-result-v21',job_id),86400)
        if saved and saved[1]:
            return saved[1][0]
        raise HTTPException(404, "Serverul a repornit sau rezultatul a expirat. Reia cu aceleași setări.")
    return job


BT_CSS = r'''
.bt-panel{margin-top:14px;border:1px solid #294b38;background:linear-gradient(145deg,#0d1d15,#0a1711);border-radius:20px;padding:15px;box-shadow:var(--shadow)}
.bt-head{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:10px}.bt-title{font-size:14px;font-weight:950}.bt-sub{font-size:9px;color:var(--muted);margin-top:3px}
.bt-controls{display:grid;grid-template-columns:1fr;gap:8px}.bt-input label{display:block;font-size:9px;color:var(--muted);font-weight:800;text-transform:uppercase;margin-bottom:5px}.bt-buttons{display:grid;grid-template-columns:repeat(3,1fr);gap:7px}.bt-buttons button{border:1px solid #2b5d40;background:#0b2116;color:#bdf4d0;border-radius:12px;padding:11px 7px;font-weight:950;font-size:11px}.bt-buttons button:disabled{opacity:.45;cursor:not-allowed}
.bt-progress{margin-top:10px;font-size:10px;color:#a7c7b3}.bt-bar{height:8px;background:#07110d;border:1px solid #244331;border-radius:999px;overflow:hidden;margin-top:6px}.bt-fill{height:100%;width:0;background:var(--accent);transition:width .25s ease}.bt-note{font-size:8px;color:#678273;line-height:1.4;margin-top:9px}
.bt-summary{display:grid;grid-template-columns:repeat(2,1fr);gap:8px;margin-top:12px}.bt-stat{background:#08160f;border:1px solid #1e3d2b;border-radius:13px;padding:10px}.bt-stat b{display:block;font-size:18px}.bt-stat span{font-size:8px;color:var(--muted);text-transform:uppercase}.bt-table-wrap{overflow-x:auto;margin-top:12px}.bt-table{width:100%;border-collapse:collapse;min-width:650px;font-size:10px}.bt-table th,.bt-table td{padding:9px 7px;border-bottom:1px solid #1b3527;text-align:left}.bt-table th{color:#8da89a;text-transform:uppercase;font-size:8px}.bt-win{color:#7ee6a6;font-weight:900}.bt-loss{color:#ff9a9f;font-weight:900}.bt-push{color:#ffd98e;font-weight:900}.bt-no{color:#8fa99a}.bt-details{font-size:9px;color:#9db5a7;line-height:1.45;max-width:320px}
@media(min-width:720px){.bt-controls{grid-template-columns:220px 1fr;align-items:end}.bt-summary{grid-template-columns:repeat(6,1fr)}}
'''

BT_HTML = r'''
<section class="bt-panel">
 <div class="bt-head"><div><div class="bt-title">Backtest PRO</div><div class="bt-sub">Testează retrospectiv ce s-ar fi întâmplat dacă cereai zilnic o anumită cotă.</div></div><div class="engine">20 / 40 / 60 ZILE</div></div>
 <div class="bt-controls">
  <div class="bt-input"><label>Cotă dorită pe bilet</label><input id="btTarget" type="number" inputmode="decimal" min="1.05" max="500" step="0.1" value="10"></div>
  <label style="display:flex;align-items:center;gap:8px"><input type="checkbox" id="btDetail" style="width:20px;height:20px">Cote detaliate pentru fiecare meci</label>
  <div class="bt-note">Rapid · lista generală poate conține doar cote 1X2. Detaliat · include și celelalte piețe disponibile înainte de start. Prima descărcare poate dura peste o oră pentru 60 de zile. Cotele salvate se refolosesc.</div>
  <div class="bt-buttons"><button onclick="runBacktest(20)">20 ZILE</button><button onclick="runBacktest(40)">40 ZILE</button><button onclick="runBacktest(60)">60 ZILE</button></div>
 </div>
 <div id="btProgress"></div>
 <div id="btOut"></div>
 <div class="bt-note">Verificarea folosește până la 60 de zile din arhivă. Rezumatul acoperă doar perioada aleasă. Progresul se salvează la fiecare 10 zile calculate dacă arhiva este completă și Neon este disponibil. Backtestul folosește cote pre-match/closing disponibile în Pro; tick-history complet este o facilitate separată.</div>
</section>
'''

BT_JS = r'''
let btPollTimer=null;
function btEsc(v){return String(v??'—').replace(/[&<>"']/g,s=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[s]));}
function btStatusClass(s){return s==='WIN'?'bt-win':s==='LOSE'?'bt-loss':s==='PUSH'?'bt-push':'bt-no';}
function btStatusText(s){return s==='WIN'?'CÂȘTIGAT':s==='LOSE'?'PIERDUT':s==='PUSH'?'PUSH':s==='NO_TICKET'?'FĂRĂ BILET':s==='UNSETTLED'?'NEEVALUAT':s;}
function setBtButtons(disabled){document.getElementById('btDetail').disabled=disabled;document.querySelectorAll('.bt-buttons button').forEach(b=>b.disabled=disabled);}
async function runBacktest(days,retry=0,detailed=document.getElementById('btDetail').checked){
 const target=Number(document.getElementById('btTarget').value||0);
 const p=document.getElementById('btProgress'),o=document.getElementById('btOut');
 if(!target||target<1.05||target>500){document.getElementById('btTarget').focus();return}
 if(btPollTimer)clearTimeout(btPollTimer);
 setBtButtons(true);o.innerHTML='';
 p.innerHTML='<div class="bt-progress"><b>Pornesc backtest '+days+' zile pentru cotă '+btEsc(target)+'...</b><div class="bt-bar"><div class="bt-fill" style="width:1%"></div></div></div>';
 try{
  const r=await fetch('/api/backtest/start?days='+encodeURIComponent(days)+'&target='+encodeURIComponent(target)+'&detailed='+detailed);
  const x=await r.json();if(!r.ok)throw Error(x.detail||'Eroare backtest');
  const task={id:x.job_id,days,target,retry,detailed,stamp:Date.now()};
  try{sessionStorage.setItem('bt21',JSON.stringify(task))}catch(e){}
  pollBacktest(task);
 }catch(e){setBtButtons(false);p.innerHTML='<div class="panel error">'+btEsc(e.message)+'</div>'}
}
async function pollBacktest(task,failures=0){
 const jobId=task.id;
 const p=document.getElementById('btProgress');
 try{
  const r=await fetch('/api/backtest/status?job_id='+encodeURIComponent(jobId),{cache:'no-store'});
  if(r.status===404 && !task.retry && new Date(task.stamp).toISOString().slice(0,10)===new Date().toISOString().slice(0,10)){
    document.getElementById('btTarget').value=task.target;
    return runBacktest(task.days,1,!!task.detailed);
  }
  if(r.status>=500)throw new TypeError('Server temporar indisponibil');
  const x=await r.json();if(!r.ok)throw Error(x.detail||'Eroare status');
  if(x.status==='error'){throw Error(x.error||'Backtest eșuat')}
  const pct=Math.max(1,Math.min(100,Math.round((Number(x.progress||0)/Number(x.days||1))*100)));
  const part=x.partial||{};
  p.innerHTML='<div class="bt-progress"><b>'+pct+'% · '+btEsc(x.progress||0)+'/'+btEsc(x.days||0)+' zile</b>'+(x.current_day?' · '+btEsc(x.current_day):'')+(part.tickets!==undefined?' · bilete evaluate '+btEsc(part.tickets):'')+'<div class="bt-bar"><div class="bt-fill" style="width:'+pct+'%"></div></div></div>';
  if(x.status==='done'){setBtButtons(false);renderBacktest(x.result);return}
  btPollTimer=setTimeout(()=>pollBacktest(task),2200);
 }catch(e){
  if((e instanceof TypeError||e instanceof SyntaxError)&&failures<8){
   p.textContent='Reconectare la simulare…';
   btPollTimer=setTimeout(()=>pollBacktest(task,failures+1),5000);
   return;
  }
  setBtButtons(false);p.textContent=e.message;
 }
}
window.addEventListener('DOMContentLoaded',()=>{
 try{
  const t=JSON.parse(sessionStorage.getItem('bt21'));
  if(t&&t.id&&Date.now()-t.stamp<86400000){
   document.getElementById('btTarget').value=t.target;
   document.getElementById('btDetail').checked=!!t.detailed;
   setBtButtons(true);pollBacktest(t);
  }
 }catch(e){}
});
function renderBacktest(result){
 const s=result.summary||{},rows=result.daily||[];let h='<div class="bt-summary">';
 h+='<div class="bt-stat"><b>'+btEsc(s.ticket_odds_requested)+'</b><span>Cotă dorită</span></div>';
 h+='<div class="bt-stat"><b>'+btEsc(s.average_actual_odds)+'</b><span>Cotă medie obținută</span></div>';
 h+='<div class="bt-stat"><b>'+(s.wins+s.losses?btEsc(s.hit_rate)+'%':'—')+'</b><span>Hit-rate bilete</span></div>';
 h+='<div class="bt-stat"><b>'+btEsc(s.wins)+'/'+btEsc(s.tickets)+'</b><span>Bilete câștigate</span></div>';
 h+='<div class="bt-stat"><b>'+btEsc(s.profit)+' lei</b><span>Profit la 100 lei/bilet</span></div>';
 h+='<div class="bt-stat"><b>'+(s.tickets?btEsc(s.roi)+'%':'—')+'</b><span>ROI</span></div></div>';
 h+='<div class="panel"><div class="meta"><span>'+btEsc(s.days_requested)+' zile</span><span>'+btEsc(s.fixtures_seen)+' meciuri găsite</span><span>'+btEsc(s.fixtures_analyzed)+' analizate</span><span>'+btEsc(s.no_ticket_days)+' zile fără bilet</span><span>'+btEsc(s.truncated_days)+' zile limitate la 50 meciuri</span></div></div>';
 h+='<div class="panel"><div class="meta">Fără preț utilizabil • '+btEsc(s.unavailable_prices)+' · Istoric insuficient • '+btEsc(s.insufficient_history)+' · Erori de încărcare • '+btEsc((s.api_errors||[]).length)+'</div>';
 if(s.market_coverage){
  const c=s.market_coverage;
  h+='<h3>'+(s.detailed?'Detaliat':'Rapid')+' · cote înainte de start</h3><p>Meciuri cu date de deschidere sau închidere din '+btEsc(c.n)+' meciuri cu scor. Selecțiile finale apar separat.</p>';
  for(const [k,label] of [['1x2','1X2'],['goal_line','Total goluri'],['goal_line_fixed','Linii fixe de goluri'],['asian_handicap','Handicap asiatic'],['btts','Ambele marchează'],['corner_line','Cornere'],['card_line','Cartonașe']]){
   h+='<div class="meta">'+label+' · '+btEsc(c.prematch[k]||0)+'</div>';
  }
  if(s.archive_incomplete) h+='<p>Arhivă incompletă. Verifică piețele disponibile și erorile de încărcare.</p>';
 }
 const test=s.forecast_test;
 if(test){
  h+='<h3>Comparație pe aceleași zile</h3><p>Varianta de test combină modelul cu probabilitățile din cotele arhivate, fără marjă. A schimbat selecțiile în '+btEsc(test.changed)+' din '+btEsc(test.days)+' zile. Rezumatul de sus arată varianta inițială.</p>';
  for(const [label,x] of [['V21',test.original],['Test V22',test.candidate]]){
   h+='<div style="padding:10px 0"><b>'+label+'</b><br>'+btEsc(x.wins)+' din '+btEsc(x.tickets)+' bilete pe plus · '+btEsc(x.hits)+' din '+btEsc(x.legs)+' selecții pe plus · '+btEsc(x.profit)+' lei simulați · '+btEsc(x.unsettled)+' bilete neevaluate</div>';
  }
  if(test.paired_n)h+='<p>Scor Brier pe aceleași piețe, cu pondere egală pe meci și tip de piață. Mai mic înseamnă mai bine. V21 · '+btEsc(test.paired_old)+' / V22 · '+btEsc(test.paired_new)+'</p>';
  h+='<p>Rezultatele istorice nu garantează profit. Cotele de închidere pot diferi de cele disponibile la ora analizei.</p>';
 }
 const audit=s.selection_audit;
 if(s.archive_incomplete)h+='<p>Arhivă incompletă. Comparația este provizorie.</p>';
 if(audit&&audit.n){
  h+='<h3>Verificarea procentelor pe bilete</h3><p>'+btEsc(audit.n)+' selecții din '+btEsc(audit.days)+' zile. Pentru fiecare zi, ajustarea folosește doar rezultate anterioare. Biletele rămân aceleași.</p>';
  h+='<div>Brut '+btEsc(audit.raw)+'% · Ajustat '+btEsc(audit.adjusted)+'% · Observat '+btEsc(audit.observed)+'%</div>';
  h+='<p>Scor Brier pe selecții, mai mic e mai bine. Brut '+btEsc(audit.raw_brier)+' · Ajustat '+btEsc(audit.adjusted_brier)+'</p>';
  h+='<p>'+(audit.active&&!s.archive_incomplete?'Ajustarea a trecut verificarea pe intervalul afișat.':'Datele nu justifică aplicarea ajustării pe acest interval.')+'</p>';
 }else if(audit)h+='<p>Prea puține selecții anterioare pentru comparație. Sunt necesare 30 din cel puțin 10 zile.</p>';
 if(s.brier){
  const b=s.brier;
  if(b.adaptive!=null){
   h+='<h3>Model adaptiv 1X2</h3><p>Învață din rezultatele zilelor anterioare. Comparăm rezultatul cel mai probabil cu cel final pe aceleași '+btEsc(b.n)+' meciuri.</p>';
   for(const [key,title] of [['current','Referință'],['adaptive','Adaptiv']]){
    const hits=b[key+'_hits'];
    h+='<div class="meta">'+title+' · '+btEsc(hits)+' corecte ('+(100*hits/b.n).toFixed(1)+'%) · Brier '+btEsc(b[key])+'</div>';
   }
   h+='<p>Procentele se referă la meciuri individuale. Modelul adaptiv este evaluat separat de bilete.</p>';
  }
  h+='<h3>Precizia prognozelor 1X2</h3><p>Scor Brier pe '+btEsc(b.n)+' meciuri cu istoric suficient, inclusiv cele din afara biletelor. Mai mic înseamnă mai bine.</p>';
  h+='<div class="meta">Model de bază corectat · '+btEsc(b.baseline)+'<br>Model actual · '+btEsc(b.current)+'<br>Ajustare după adversari · '+btEsc(b.adjusted)+' meciuri</div>';
 }
 const all=(s.calibration||{}).overall;
 if(all)h+='<h3>'+btEsc(all.n)+' selecții individuale</h3><div class="meta">Estimat '+btEsc(all.predicted)+'% · Observat '+btEsc(all.observed)+'%</div>';
 if(!s.tickets)h+='<p>Nu există bilete evaluate pentru acest interval.</p>';
 else h+='<h3>Estimări și rezultate</h3><p>Procentul selecțiilor cu profit, inclusiv câștigurile parțiale. Rambursările integrale sunt incluse în numărul total. Eșantioanele mici pot fi înșelătoare.</p>';
 for(const [key,title] of [['bands','Probabilități'],['markets','Piețe'],['leagues','Ligi']]){
  const group=Object.entries((s.calibration||{})[key]||{});
  if(!group.length)continue;
  h+='<details '+(key==='bands'?'open':'')+'><summary style="font-size:14px;padding:12px 0">'+title+'</summary>';
  for(const [label,v] of group){
   h+='<div style="padding:10px 0;border-top:1px solid #244832;font-size:13px"><b>'+btEsc(label)+'</b> · '+btEsc(v.n)+' selecții<div class="meta">Estimat '+btEsc(v.predicted)+'% · Observat '+btEsc(v.observed)+'%</div>';
   for(const [k,color] of [['predicted','#8aacdf'],['observed','#65dc99']])h+='<div style="margin-top:5px;background:#233b30"><div style="height:5px;background:'+color+';width:'+Number(v[k])+'%"></div></div>';
   h+='</div>';
  }
  h+='</details>';
 }
 h+='</div>';
 h+='<div class="bt-table-wrap"><table class="bt-table"><thead><tr><th>Data</th><th>Cotă dorită</th><th>Cotă obținută</th><th>Selecții</th><th>Rezultat</th><th>Profit</th><th>Bilet</th></tr></thead><tbody>';
 for(const d of rows){
  const legs=(d.leg_results||[]).map(q=>btEsc(q.match)+' — '+btEsc(q.selection)+' @'+btEsc(q.odds)+' ['+btEsc(q.score)+']').join('<br>');
  h+='<tr><td>'+btEsc(d.date)+'</td><td>'+btEsc(d.requested_odds)+'</td><td>'+btEsc(d.actual_odds)+'</td><td>'+btEsc(d.legs)+'</td><td class="'+btStatusClass(d.status)+'">'+btStatusText(d.status)+'</td><td>'+((d.status==='WIN'||d.status==='LOSE'||d.status==='PUSH')?btEsc(d.profit)+' lei':'—')+'</td><td class="bt-details">'+(legs||'—')+'</td></tr>';
 }
 h+='</tbody></table></div>';
 document.getElementById('btOut').innerHTML=h;
 document.getElementById('btProgress').innerHTML='<div class="bt-progress"><b>100% · Backtest terminat</b><div class="bt-bar"><div class="bt-fill" style="width:100%"></div></div></div>';
}
'''


@app.get("/", response_class=HTMLResponse)
def home():
    response = server_v6.home()
    html = response.body.decode("utf-8")
    html = html.replace("ENGINE v9.5", "ENGINE v9.6")
    html = html.replace("engine v9.5", "engine v9.6")
    html = html.replace("</style>", BT_CSS + "\n</style>", 1)
    html = html.replace("\n<div id=\"out\"></div>", "\n" + BT_HTML + "\n<div id=\"out\"></div>", 1)
    html = html.replace("</script>", BT_JS + "\n</script>", 1)
    return HTMLResponse(html)

