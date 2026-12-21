"""Football only. The preview has no price inputs, market lookup or ticket logic."""
from datetime import datetime,timezone
import football29
import fixture_review
import backtest_pro_walkforward as wf


def reading(model,diag,h,a):
    order=sorted(((model[k],key) for k,key in [('1',h),('X',None),('2',a)]),
                 key=lambda item:-item[0])
    (p,winner),(other,_)=order[:2]
    tight=p-other<.08
    if tight:
        title='Meci echilibrat, fără favorită clară'
    elif winner is None:
        title='Egalul este scenariul principal'
    else:
        title=winner+(' are prima șansă' if p>=.5 else ' are un avantaj ușor')
    cells=[(v,x,y) for x,row in enumerate(model['grid']) for y,v in enumerate(row)]
    def side(x,y):
        return h if x>y else a if x<y else None
    _,x,y=max(t for t in cells if tight or side(t[1],t[2])==winner)
    _,u,v=max(t for t in cells if side(t[1],t[2])!=side(x,y))
    both=sum(m for m,i,j in cells if i and j)
    if both>=.58:
        pattern='Modelul înclină spre un meci în care marchează ambele echipe.'
    elif both<=.42:
        pattern='Modelul înclină spre un meci în care cel puțin o echipă nu marchează.'
    else:
        pattern='Nu există un semnal clar că vor marca ambele echipe.'
    e=diag['evidence']
    reasons=[]
    for name,key,place,opp in [(h,'home','acasă','away'),(a,'away','în deplasare','home')]:
        local=e[key]['venue']
        rival=e[opp]['venue']
        if local['n'] and rival['n']:
            reasons.append(f"{name} a marcat {local['gf']} goluri în ultimele {local['n']} meciuri {place}. Adversara a primit {rival['ga']} în ultimele {rival['n']} "+('deplasări.' if key=='home' else 'meciuri acasă.'))
    caution='Rezultatele principale sunt apropiate.' if tight else ''
    if winner and not tight:
        loser=a if winner==h else h
        key='home' if winner==h else 'away'
        defence=diag['review'][key]
        attack=diag['review']['away' if key=='home' else 'home']
        caution=f"{loser} a marcat în {attack['scored']} din ultimele {attack['n']} meciuri. {winner} a primit gol în {defence['conceded']} din {defence['n']}."
    if min(diag['home_venue'],diag['away_venue'])<3:
        caution+=' Sunt puține meciuri pe terenul relevant.'
    return dict(title=title,score=f'{x}–{y}',alternative=f'{u}–{v}',pattern=pattern,
                reasons=reasons,caution=caution.strip())


def preview(engine,f,history):
    from football_independent_live import eligible_history
    h,a=wf._teams(f)
    hist=eligible_history(engine,f,history)
    model,d=football29.estimate([fixture_review.packet(r) for r in hist],wf._day(f),h,a)
    league=f['league']
    row=dict(home=h,away=a,fixture_id=f.get('id') or f.get('fixture_id'),
             kickoff=datetime.fromtimestamp(engine._kickoff_ts(f),timezone.utc).isoformat(),
             country=league.get('country',''),league=league.get('name',''),model_diagnostics=d,markets=[])
    if model:
        row['verdict']=reading(model,d,h,a)
    return row


PAGE=r'''<!doctype html>
<html lang="ro"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>COTA 10 · Fotbal</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#081512;color:#f2f7f3;font:16px/1.48 system-ui,sans-serif;color-scheme:dark}
main{width:min(720px,100%);margin:auto;padding:20px 16px 70px}
header,.pair,.heading,nav{display:flex;align-items:center;justify-content:space-between;gap:12px}
header{margin-bottom:26px}header b{font-size:20px;letter-spacing:-.7px}em{color:#8ce4b4;font-style:normal}
a,summary{color:#9fe2c1;font-size:14px;cursor:pointer}h1{font-size:clamp(27px,6vw,36px);line-height:1.15;letter-spacing:-1px;margin:0 0 8px}h2{font-size:21px;line-height:1.25;margin:18px 0 12px}
small,.muted,label,footer{font-size:14px;color:#acc4ba}p{margin:7px 0}form,article{background:#10241d;border:1px solid #28483b;border-radius:20px;padding:18px;margin:16px 0}
input,select,button{display:block;width:100%;min-width:0;font:inherit;font-size:16px;border:1px solid #345746;border-radius:11px;padding:11px;background:#081b15;color:inherit;min-height:46px}
label{display:block;margin-bottom:12px}.pair>div:has(.score){flex:0 0 auto;text-align:right}input,select{max-width:100%}label input,label select{margin-top:5px;color:#fff}
button{background:#90edb9;color:#09251b;font-weight:750;cursor:pointer;border:none}button:disabled{opacity:.55}
.pair>*{flex:1;min-width:0}input[type=date]{appearance:none;text-align:left}nav{background:#071812;border-radius:13px;padding:4px;gap:4px;margin-bottom:16px}
nav button{font-size:14px;min-height:39px;background:none;color:#b1ccbf;padding:8px}nav button[aria-pressed=true]{background:#244a3a;color:white}
.grid{display:grid;grid-template-columns:1.35fr 1fr 1fr;gap:8px;align-items:center;margin-bottom:14px;font-size:14px}
.grid input{padding:9px 7px;text-align:center}.grid small{text-align:center}.heading{flex-wrap:wrap;color:#94d5af;font-size:13px;font-weight:650}
.score{color:#98f2bc;font-weight:800;font-size:27px;white-space:nowrap;flex:0 0 auto}
.call{font-size:18px;line-height:1.3;font-weight:700}
details{border-top:1px solid #2a473c;margin-top:14px;padding-top:12px}summary{font-weight:650}
h3{font-size:16px;color:#b5edc9;margin:15px 0 5px}
#status{color:#b4cfbf}#results:empty{display:none}footer{margin-top:24px}progress{width:100%;accent-color:#83edb1}
[hidden]{display:none!important}.warning{color:#ffe0a6}#results{overflow-wrap:anywhere}
</style></head><body><main>
<header><b>COTA <em>10</em> <small> / FOTBAL</small></b><a href="/goluri">Rezultate teste</a></header>
<h1>Analiză pre-meci</h1>
<p class="muted" id="intro">Vezi cum se poate desfășura meciul, ce arată forma echipelor și ce ar putea schimba rezultatul.</p>
<form id="settings">
<nav aria-label="Tip analiză"><button type="button" id="plain" aria-pressed="true">Analiză</button><button type="button" id="grid" aria-pressed="false">Grilă de condiții</button></nav>
<div class="pair"><label>De la data<input required type="date" id="day"></label><label>Perioadă<select id="days"></select></label></div>
<label id="search">Echipă, opțional<input id="team" type="search" placeholder="Toate meciurile" maxlength="100"></label>
<div id="conditions" hidden>
<div class="grid" id="limits"><span></span><small>Minim</small><small>Maxim</small></div>
<p class="muted">Completează doar limitele dorite. Fără o cotă totală, ținta simulării este 10.</p>
</div>
<button id="go">Analizează meciurile</button>
</form>
<p id="status" role="status"></p><progress id="progress" hidden></progress><section id="results"></section>
<footer>Ora României · V30 · Model statistic V29, experimental. Scorurile sunt scenarii posibile. Un meci început nu mai intră într-o analiză nouă.</footer>
</main><script>
const $=id=>document.getElementById(id);
function add(el,tag,text,cls=''){const e=document.createElement(tag);e.className=cls;e.textContent=text;el.append(e);return e}
const tz='Europe/Bucharest';
const parts=new Intl.DateTimeFormat('en-CA',{timeZone:tz,year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(new Date());
$('day').value=['year','month','day'].map(k=>parts.find(p=>p.type===k).value).join('-');
for(let i=1;i<=7;i++)$('days').add(new Option(i+(i===1?' zi':' zile'),i));
const limits=[['Cotă totală','ticket_odds',500],['Meciuri','legs',30],['Cotă / meci','leg_odds',100]];
for(const [label,key,max] of limits){
 add($('limits'),'span',label);
 for(const side of ['min','max']){
  const elem=add($('limits'),'input','');
  elem.id=key==='legs'?side+'_legs':key+'_'+side;elem.type='number';elem.step=key==='legs'?'1':'any';elem.min=key==='legs'?1:1.001;
  elem.max=max;elem.placeholder='—';elem.inputMode=key==='legs'?'numeric':'decimal';elem.setAttribute('aria-label',label+' '+side);
 }
}
let simulation=false;
function mode(value){
 simulation=value;
 $('plain').setAttribute('aria-pressed',String(!value));$('grid').setAttribute('aria-pressed',String(value));
 $('conditions').hidden=!value;$('search').hidden=value;
 for(const el of $('limits').querySelectorAll('input'))el.disabled=!value;
 $('go').textContent=value?'Simulează biletul':'Analizează meciurile';
 document.querySelector('h1').textContent=value?'Grilă de condiții':'Analiză pre-meci';
 $('intro').textContent=value?'Simularea folosește cotele disponibile și filtrele alese.':'Vezi concluzia, un scor posibil și argumentele pentru fiecare meci. Analiza folosește doar date sportive.';
 $('results').replaceChildren();$('status').textContent='';
}
$('plain').onclick=()=>mode(false);$('grid').onclick=()=>mode(true);mode(false);
function context(el,r,d){
 const e=d.evidence;
 for(const [key,name] of [['home',r.home],['away',r.away]]){
  const t=e[key].last,s=d.review[key];
  add(el,'h3',name);
  add(el,'p',t.form.split('').join(' · ')+' — '+t.gf+' goluri marcate, '+t.ga+' primite.');
  const shots=s.stats.shots_on_target;
  if(shots)add(el,'p','Șuturi pe poartă pe meci, în '+shots[2]+' partide · '+shots[0]+' pentru, '+shots[1]+' contra.');
  for(const [day,opp,x,y,venue] of s.results.slice(0,5))add(el,'p',day+' · '+(venue==='H'?name+' '+x+'–'+y+' '+opp:opp+' '+y+'–'+x+' '+name),'muted');
 }
 add(el,'h3','Întâlniri directe');
 if(!e.meetings.length)add(el,'p','Niciuna în istoricul disponibil al ligii.');
 for(const m of [...e.meetings].reverse())add(el,'p',m.date+' · '+m.home+' '+m.score+' '+m.away);
 add(el,'h3','Clasament și loturi');
 const t=r.standings;
 if(t)for(const [team,n] of [[t.home,r.home],[t.away,r.away]])add(el,'p',n+' · locul '+team.place+' cu '+team.pts+' puncte din '+team.played+' jocuri.');
 else add(el,'p','Clasament indisponibil.');
 if(r.squads)r.squads.forEach((ls,i)=>add(el,'p',(i?r.away:r.home)+' · '+(ls.map(x=>x.name+' ('+({i:'accidentat',s:'suspendat',d:'incert'}[x.status])+')').join(', ')||'fără absențe raportate')));
 else add(el,'p','Nu există date verificate despre absențe.');
 add(el,'small','Clasamentul și loturile sunt informații de context. Nu modifică scorul calculat.');
}
function card(r){
 const el=add($('results'),'article',''),d=r.model_diagnostics||{},f=r.verdict;
 const head=add(el,'div','','heading');add(head,'span',r.league||'Fotbal');add(head,'span',new Date(r.kickoff).toLocaleString('ro-RO',{timeZone:tz,day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'}));
 add(el,'h2',r.home+' – '+r.away);
 if(!f){add(el,'p','Istoric insuficient pentru o concluzie. Sunt necesare 30 de meciuri în ligă și câte 6 pentru fiecare echipă.','muted');return}
 const row=add(el,'div','','pair');add(row,'div',f.title,'call');const score=add(row,'div','');add(score,'small','Scor posibil');add(score,'div',f.score,'score');
 add(el,'p',f.pattern);
 for(const reason of f.reasons)add(el,'p',reason,'muted');
 add(el,'h3','Alternativă · '+f.alternative);if(f.caution)add(el,'p',f.caution);
 const more=add(el,'details','');add(more,'summary','Formă, întâlniri directe și loturi');context(more,r,d);
}
function show(data){
 const rows=data.reports||[],ticket=data.suggested_combo;
 $('status').textContent=rows.length+' meciuri în programul analizat · '+(data.hybrid?.started||0)+' deja începute';
 if(data.plan_notice)add($('results'),'p',data.plan_notice,'warning');
 for(const err of data.analysis_errors||[])add($('results'),'p',err.match+' · date indisponibile','warning');
 if(!simulation){
  if(!rows.length)add($('results'),'p','Nu am găsit meciuri viitoare pentru această căutare.');
  for(const r of rows)card(r);
  return;
 }
 if(!ticket){add($('results'),'h2','Nicio combinație în limitele alese.');return}
 add($('results'),'h2','Simulare · '+ticket.matches.length+' meciuri · cotă '+ticket.combined_odds);
 for(const m of ticket.matches){
  const el=add($('results'),'article','');
  add(el,'small',new Date(m.kickoff).toLocaleString('ro-RO',{timeZone:tz}));
  add(el,'h2',m.home+' – '+m.away);
  const title={'1':'Gazde','2':'Oaspeți','X':'Egal','GG':'Ambele marchează','NG':'Cel puțin o echipă nu marchează'}[m.selection]||m.selection.replace('Under ','Sub ').replace('Over ','Peste ').replace('AH Home ','Handicap gazde ').replace('AH Away ','Handicap oaspeți ');
  add(el,'p',title+' · @'+m.odds);
 }
}
const pause=ms=>new Promise(r=>setTimeout(r,ms));
async function get(path,method){
 const r=await fetch(path,{method,cache:'no-store'});
 const data=await r.json().catch(()=>({detail:'Serverul nu a răspuns. Reîncearcă.'}));
 if(!r.ok)throw Error(typeof data.detail==='string'?data.detail:'Verifică limitele completate.');
 return [r.status,data];
}
$('settings').onsubmit=async ev=>{
 ev.preventDefault();
 const q=new URLSearchParams({day:$('day').value,period_days:$('days').value,sport:'football',use_v29:'true',analysis_only:String(!simulation)});
 if(simulation){
  for(const el of $('limits').querySelectorAll('input'))if(el.value)q.set(el.id,el.value);
 }else if($('team').value.trim())q.set('team',$('team').value.trim());
 const controls=[...$('settings').elements].filter(el=>!el.disabled);
 controls.forEach(el=>el.disabled=true);
 $('results').replaceChildren();$('status').textContent='Se încarcă programul…';$('progress').hidden=false;$('progress').removeAttribute('value');
 try{
  const [,job]=await get('/api/analysis/start?'+q,'POST');
  for(;;){
   const [code,data]=await get('/api/analysis/status/'+job.id,'GET');
   if(code!==202){show(data);break}
   if(data.total){$('progress').max=data.total;$('progress').value=data.done||0}
   $('status').textContent=data.context?'Se verifică clasamentul și loturile…':data.total?'Meciuri verificate · '+(data.done||0)+' din '+data.total:data.running?'Se încarcă programul…':'Analiza așteaptă la rând…';
   await pause(2400);
  }
 }catch(e){$('status').textContent=e.message}
 finally{controls.forEach(el=>el.disabled=false);$('progress').hidden=true}
};
</script></body></html>'''
