"""Separate cup calendar. Fixtures here never enter the prediction model."""
from datetime import date, datetime
from functools import lru_cache
import json
import time
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo
from fastapi import APIRouter

router = APIRouter()
RO = ZoneInfo("Europe/Bucharest")
CUPS = {"esp.copa_del_rey": "Copa del Rey", "eng.league_cup": "EFL Cup"}
# https://rfef.es/es/noticias/fechas-horarios-y-televisiones-de-los-dieciseisavos-de-copa
# https://www.efl.com/news/2026/november/04/carabao-cup-quarter-final-schedule-confirmed/
OFFICIAL = {
    "2026-12-16": {
        "Copa del Rey": [
            ("20:00","Girona – Alavés"), ("20:00","Castellón – Albacete"),
            ("20:00","Reus Reddis – Real Sociedad"), ("22:00","Mirandés – Deportivo"),
            ("22:00","Arosa – Atlético Madrid"), ("22:00","Rayo Majadahonda – Osasuna"),
            ("22:00","Sant Andreu – Valencia")],
        "EFL Cup": [("21:30","Crystal Palace – Sunderland"), ("22:00","Liverpool – Bournemouth")]},
    "2026-12-17": {
        "Copa del Rey": [("20:00","Cádiz – Sporting Gijón"), ("20:00","Andorra – Tenerife"),
                         ("22:00","Granada – Athletic Bilbao"), ("22:00","Real Ávila – Real Madrid")],
        "EFL Cup": [("22:00","Fleetwood Town – Everton")]}
}

@lru_cache(maxsize=128)
def scoreboard(slug, day, bucket):
    url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard?dates={day:%Y%m%d}&limit=100"
    with urlopen(Request(url, headers={"Accept":"application/json"}), timeout=4) as res:
        data = json.load(res)
    rows = set()
    for event in data["events"]:
        when = datetime.fromisoformat(event["date"].replace("Z","+00:00")).astimezone(RO)
        if when.date() != day:
            continue
        teams = {c["homeAway"]: c["team"]["displayName"] for c in event["competitions"][0]["competitors"]}
        status = event.get("status", {}).get("type", {}).get("name")
        label = {"STATUS_POSTPONED":"amânat","STATUS_CANCELED":"anulat"}.get(status,"")
        rows.add((when.strftime("%H:%M"), (teams["home"]+" – "+teams["away"]+" "+label).strip()))
    return sorted(rows)

@router.get("/api/cups")
def calendar(day: date):
    key = day.isoformat()
    if key in OFFICIAL:
        return {"source":"RFEF și EFL · program publicat", "cups":OFFICIAL[key]}
    cups = {}
    for slug, title in CUPS.items():
        try:
            cups[title] = scoreboard(slug, day, int(time.time()//600))
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            cups[title] = None
    return {"source":"ESPN · program orientativ", "cups":cups}

PANEL = """
<details class="panel" id="cup-panel">
<summary style="cursor:pointer;font-weight:700">Copa del Rey și EFL Cup · Program</summary>
<div id="cup-content" aria-live="polite"></div>
</details>
<script>
(()=>{
 const panel=document.getElementById('cup-panel'), output=document.getElementById('cup-content'), day=document.getElementById('d');
 let seq=0;
 async function renderCups(){
   const request=++seq;
   if(!panel.open||!day.value)return;
   const selected=day.value;
   output.textContent='Se încarcă programul…';
   try{
     const response=await fetch('/api/cups?day='+encodeURIComponent(selected));
     if(!response.ok)throw Error();
     const data=await response.json();
     if(request!==seq||day.value!==selected)return;
     output.replaceChildren();
     function line(tag,txt){const el=document.createElement(tag);el.textContent=txt;output.append(el)}
     line('p',selected.split('-').reverse().join('.')+' · Ora României · '+data.source);
     for(const [name,rows] of Object.entries(data.cups)){
       line('h3',name+(rows?' ('+rows.length+')':''));
       if(!rows)line('p','Sursa este indisponibilă momentan.');
       else if(!rows.length)line('p','Sursa nu a returnat meciuri pentru această zi.');
       else for(const [hour,match] of rows)line('p',hour+'  ·  '+match);
     }
     line('small','Calendar separat de analiză. 5DollarFootballAPI Pro nu include cupele naționale. Orele se pot modifica.');
   }catch(e){if(request===seq)output.textContent='Program indisponibil momentan.'}
 }
 panel.addEventListener('toggle',renderCups);
 day.addEventListener('change',renderCups);
})();
</script>
"""
