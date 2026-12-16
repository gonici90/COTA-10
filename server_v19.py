"""Analiza Cota AI v19.2: odds-independent LIVE football model."""
from fastapi.responses import HTMLResponse
import server_v18
import market_engine, auto_data
import football_independent_live

football_independent_live.install(market_engine,auto_data)
app=server_v18.app
import cup_schedule
app.include_router(cup_schedule.router)
import football_archive
app.include_router(football_archive.router)
app.version='19.2'

def _drop(path):
    app.router.routes[:]=[r for r in app.router.routes if not (getattr(r,'path',None)==path and 'GET' in (getattr(r,'methods',None) or set()))]
for _p in ('/','/health'): _drop(_p)

@app.get('/health')
def health():
    return {'status':'ok','version':'19.2','football_provider':'5DollarFootballAPI','live_model':'INDEPENDENT: recent form + home/away goals + league environment + Elo + H2H','odds_role':'PRICE/EV ONLY - never probability input','live_markets':['1','X','2','Goals Over/Under','BTTS','Asian Handicap','Corners','Cards','Fixed goals'],'backtest':'V19.2 shared football model and default optimizer','history_cutoff':'previous UTC days only'}

@app.get('/',response_class=HTMLResponse)
def home():
    response=server_v18.home(); html=response.body.decode('utf-8')
    html=html.replace('ENGINE v15.0','ENGINE v19.2').replace('engine v15.0','engine v19.2')
    html=html.replace('API PRO v15 MULTIMARKET: motorul nu mai caută doar solist. Pentru fiecare meci compară 1/X/2 și Over/Under pe goal-line atunci când istoricul Pro conține cota Bet365 reală. Toate piețele concurează în același optimizer; maximum o selecție pe meci, fără cote inventate și fără look-ahead.','V19.2 · Fotbal. Analiza și simularea folosesc același model și rezultatele din zilele UTC anterioare. Simularea folosește filtrele implicite, ligile din arhivă și cotele de închidere sau deschidere disponibile. Cotele și meciurile pot diferi de cele din analiza live.')
    html=html.replace('<div id="out">',cup_schedule.PANEL+football_archive.PANEL+'<div id="out">',1)
    return HTMLResponse(html)
