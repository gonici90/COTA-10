"""Independent, read-only football calendar. No bookmaker feeds or API keys."""
import json
import os
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from threading import Lock
from datetime import date
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException
import football_independent_live as live
import market_engine as engine

router = APIRouter()
RO = ZoneInfo('Europe/Bucharest')
LEAGUES = {
    'esp.copa_del_rey': ('Cupa Spaniei', None),
    'eng.league_cup': ('EFL Cup', None),
    'eng.1': ('Premier League', 'en.1'), 'eng.2': ('Championship', 'en.2'),
    'esp.1': ('La Liga', 'es.1'), 'ger.1': ('Bundesliga', 'de.1'),
    'ita.1': ('Serie A', 'it.1'), 'fra.1': ('Ligue 1', 'fr.1'),
}
LOCKS = {k: Lock() for k in LEAGUES}
DB = Path(os.getenv('COTA_CACHE_DIR', '/tmp/cota10-cache')) / 'archive.sqlite3'


def download(url):
    with urlopen(Request(url, headers={'User-Agent':'Cota10/20 football calendar'}), timeout=7) as r:
        return json.loads(r.read(24000000))


def espn(key, day, dates):
    url = 'https://site.api.espn.com/apis/site/v2/sports/soccer/' + key + '/scoreboard'
    data = download(url+f'?dates={day:%Y%m%d}')
    events = data['events']
    for league in data.get('leagues') or []:
        for item in league.get('calendar') or []:
            if isinstance(item,str):
                try:
                    dates.add(date.fromisoformat(item[:10]))
                except ValueError:
                    pass
    rows = {}
    for e in events:
        c = e['competitions'][0]
        status = (c.get('status') or e['status'])['type']
        done = status.get('completed') and status['state']=='post'
        if not done and (status.get('state') not in ('pre',None) or status.get('name') not in ('STATUS_SCHEDULED','STATUS_SCHEDULED_TBD','STATUS_TIME_TBD','STATUS_NOT_STARTED')):
            continue
        teams = {t['homeAway']: t for t in c['competitors']}
        names = [teams[s]['team']['displayName'] for s in ('home','away')]
        score = [int(teams[s]['score']) for s in ('home','away')] if done else None
        dt = datetime.fromisoformat(e['date'].replace('Z','+00:00')).astimezone(RO)
        rows[e['id']] = [dt.isoformat(), *names, score]
    return list(rows.values())


def openfootball(code, today):
    year = today.year - int(today.month < 7)
    season = f'{year}-{(year+1)%100:02}'
    data = download(f'https://raw.githubusercontent.com/openfootball/football.json/master/{season}/{code}.json')
    return [[x['date'], x['team1'], x['team2'], x['score'] if isinstance(x.get('score'),list) else (x.get('score') or {}).get('ft')]
            for x in data['matches']]


def snapshot(db, key, today):
    db.execute('CREATE TABLE IF NOT EXISTS feeds (league TEXT PRIMARY KEY, updated REAL, source TEXT, payload TEXT)')
    old = db.execute('SELECT updated,source,payload FROM feeds WHERE league=?',(key,)).fetchone()
    now = time.time()
    if old and now-old[0] < 1800:
        return old[0], old[1], json.loads(old[2]), False
    start = today-timedelta(days=180)
    code = LEAGUES[key][1]

    def schedule():
        dates, games = set(), {}
        for offset in range(7):
            day = today+timedelta(days=offset)
            for row in espn(key,day,dates):
                games[tuple(row[:3])] = row
        # Keep completed matchdays across refreshes and extend coverage on later runs.
        db.execute('CREATE TABLE IF NOT EXISTS days (league TEXT, day TEXT, payload TEXT, PRIMARY KEY(league,day))')
        with db:
            db.execute('DELETE FROM days WHERE day < ?', (start.isoformat(),))
        cached = {date.fromisoformat(d):json.loads(r) for d,r in
                  db.execute('SELECT day,payload FROM days WHERE league=?',(key,))}
        for rows in cached.values():
            for row in rows:
                games[tuple(row[:3])] = row
        days = {d for d in dates if start <= d < today}
        if not days:
            days = {today-timedelta(days=n) for n in range(1,181)}
        deadline = time.monotonic()+12
        for day in sorted(days-cached.keys(),reverse=True)[:28]:
            if time.monotonic() > deadline:
                break
            try:
                rows = espn(key,day,dates)
            except (OSError,ValueError,TypeError,KeyError,IndexError,AttributeError):
                break
            finals = [r for r in rows if r[3] is not None]
            for row in finals:
                games[tuple(row[:3])] = row
            if day < today-timedelta(days=1) and len(finals)==len(rows):
                with db:
                    db.execute('INSERT OR REPLACE INTO days VALUES(?,?,?)',
                               (key,day.isoformat(),json.dumps(finals)))
        return list(games.values())
    feeds = [('ESPN', schedule)]
    if code:
        feeds.append(('OpenFootball', lambda: openfootball(code,today)))
    for source, fetch in feeds:
        try:
            rows = fetch()
            if not rows:
                continue
            for dt,h,a,score in rows:
                datetime.fromisoformat(dt)
                if not h or not a or (score is not None and
                        (len(score)!=2 or not all(type(n) is int and n>=0 for n in score))):
                    raise ValueError()
        except (OSError,ValueError,TypeError,KeyError,IndexError,AttributeError):
            continue
        with db:
            db.execute('INSERT OR REPLACE INTO feeds VALUES(?,?,?,?)',(key,now,source,json.dumps(rows)))
        return now, source, rows, False
    if old:
        return old[0],old[1],json.loads(old[2]),True
    raise HTTPException(503,'Nu am putut confirma programul din sursele disponibile.')


def calendar(key, rows, now):
    today = now.date()
    history, program = [], []
    for dt,h,a,score in sorted(rows,key=lambda x:x[0]):
        when = datetime.fromisoformat(dt)
        exact = when.tzinfo is not None
        if not exact:
            when = when.replace(tzinfo=RO,hour=12)
        match = dict(league={'id':key}, teams={'home':{'name':h},'away':{'name':a}},
                     kickoff_ts=int(when.timestamp()))
        if score is not None:
            if today-timedelta(days=180) <= when.date() < today:
                history.append(dict(match,goals=dict(zip(('home','away'),score))))
        elif today <= when.date() < today+timedelta(days=7) and (not exact or when>now):
            program.append((match,when,exact,h,a))
    games = []
    for match,when,exact,h,a in program:
        model,diag = live._independent_model(engine,match,history)
        games.append(dict(date=when.strftime('%d.%m • %H:%M' if exact else '%d.%m • oră neconfirmată'),
                          home=h,away=a,samples=[diag['home_sample'],diag['away_sample']],
                          goals=[round(model[k],2) for k in ('lh','la')] if model else None))
    return dict(results=len(history),games=games)


@router.get('/api/calendar/{league}')
def read(league: str):
    if league not in LEAGUES:
        raise HTTPException(404,'Competiție necunoscută')
    now = datetime.now(RO)
    DB.parent.mkdir(parents=True,exist_ok=True)
    with LOCKS[league], closing(sqlite3.connect(DB)) as db:
        stamp,source,rows,stale = snapshot(db,league,now.date())
    return dict(source=source,updated=datetime.fromtimestamp(stamp,RO).strftime('%d.%m %H:%M'),
                stale=stale,**calendar(league,rows,now))


PANEL = """
<details style="margin:18px 0;padding:16px;border:1px solid #335747;border-radius:16px">
<summary style="cursor:pointer;color:#a6edc2;font-weight:800">Program și statistici • independent de 5Dollar</summary>
<p>Următoarele 7 zile · ora României · fără cote sau bilete</p>
<select aria-label="Competiție" id="archiveLeague" style="max-width:100%">OPTIONS</select>
<button type="button" id="archiveLoad" style="margin:10px 0">Vezi programul</button>
<div id="archiveRows" aria-live="polite"></div>
<small>Goluri estimate pentru gazde și oaspeți pe baza rezultatelor din aceeași competiție. Minimum 6 rezultate pentru fiecare echipă. Programul poate fi incomplet.</small>
</details>
<script>
document.getElementById('archiveLoad').onclick=async function(){
 const box=document.getElementById('archiveRows'), league=document.getElementById('archiveLeague');
 this.disabled=league.disabled=true; box.textContent='Caut programul…';
 function line(text){const p=document.createElement('p');p.textContent=text;box.append(p)}
 try{
  const res=await fetch('/api/calendar/'+league.value), data=await res.json();
  if(!res.ok) throw Error();
  box.replaceChildren();
  line(league.selectedOptions[0].text+' · '+data.source+' · '+data.updated+' · '+data.results+' rezultate importate din ultimele 180 de zile');
  if(data.stale) line('Sursa nu răspunde. Date salvate anterior, program neconfirmat.');
  if(!data.games.length) line('Niciun meci viitor în datele disponibile pentru aceste 7 zile.');
  for(const g of data.games) line(g.date+' · '+g.home+' – '+g.away+' · '+g.samples.join('/')+' rezultate · '+(g.goals?'Goluri estimate '+g.goals.join(' – '):'Istoric insuficient'));
 }catch(e){box.textContent='Program indisponibil momentan. Încearcă mai târziu.'}
 finally{this.disabled=league.disabled=false}
};
document.getElementById('archiveLeague').onchange=()=>document.getElementById('archiveRows').replaceChildren();
</script>
""".replace('OPTIONS',''.join(f'<option value="{k}">{v[0]}</option>' for k,v in LEAGUES.items()))
