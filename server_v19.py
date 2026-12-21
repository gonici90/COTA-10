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
app.version='30.0'

def _drop(path):
    app.router.routes[:]=[r for r in app.router.routes if not (getattr(r,'path',None)==path and 'GET' in (getattr(r,'methods',None) or set()))]
for _p in ('/','/health'): _drop(_p)

@app.get('/health')
def health():
    return {'status':'ok','version':'30.0','football_provider':'5DollarFootballAPI','live_model':'V29 empirical scores, form and opponent adjustment (football UI)','odds_role':'PRICE/EV ONLY - never probability input','live_markets':['1','X','2','Goals Over/Under','BTTS','Asian Handicap','Corners','Cards','Fixed goals'],'backtest':'V24.0 shared football model and default optimizer','history_cutoff':'previous UTC days only'}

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
    import football_home
    return HTMLResponse(football_home.PAGE, headers=_headers)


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
    if params.get('sport')!='football':
        raise HTTPException(400,'Sunt disponibile doar meciuri de fotbal.')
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
