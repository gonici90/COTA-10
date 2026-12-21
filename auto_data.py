"""5DollarFootballAPI client/cache for Analiza Cota AI. Secrets stay in Render env."""
from contextvars import ContextVar
import os, json, time, threading
from pathlib import Path
from datetime import date, timedelta, datetime, timezone
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from fastapi import APIRouter, Query, HTTPException

router = APIRouter()
STORE = Path(os.getenv("COTA_CACHE_DIR", "/tmp/cota10-cache")) / "auto-data"
STORE.mkdir(parents=True, exist_ok=True)
BASE = "https://api.5dollarfootballapi.com/v1"
_RATE_LOCK = threading.Lock()
_NEXT_CALL = 0.0
_LAST_RATE = {"limit": None, "remaining": None, "reset": None}

def _key():
    k = os.getenv("FIVEDOLLAR_API_KEY", "").strip()
    if not k:
        raise HTTPException(503, "Lipseste FIVEDOLLAR_API_KEY in Render Environment")
    return k

_PLAN_LOCK = threading.Lock()
_PLAN = {}
_PLAN_UNTIL = 0.
_BLOCKED_UNTIL = 0.
_REQUEST_LOCK = threading.RLock()
_CACHE = {}
BUDGET = ContextVar("football_calls", default=None)


class ScanLimit(Exception):
    pass



def plan():
    global _PLAN, _PLAN_UNTIL
    with _PLAN_LOCK:
        if time.monotonic() < _PLAN_UNTIL:
            return dict(_PLAN)
        try:
            data = _get('/status')
        except HTTPException as exc:
            if _PLAN and exc.status_code == 429:
                return dict(_PLAN)
            raise
        name = str(data.get('plan') or '').strip().lower() if isinstance(data, dict) else ''
        if not name:
            raise HTTPException(502, 'Planul de fotbal nu a putut fi identificat.')
        limits = data.get('limits') or {}
        _PLAN = dict(plan=name, bulk=name in {'pro','ultra','business','education','education_access'},
                     limit=limits.get('rate_limit'), seconds=limits.get('rate_window_seconds'),
                     burst=limits.get('burst_per_minute'))
        _PLAN_UNTIL = time.monotonic() + 300
        return dict(_PLAN)


def _reset():
    try:
        return float(_LAST_RATE.get('reset') or 0)
    except ValueError:
        return 0.


def _pace():
    global _NEXT_CALL
    with _RATE_LOCK:
        wait = _NEXT_CALL - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        if time.time() < _BLOCKED_UNTIL or (
                str(_LAST_RATE.get('remaining')) == '0' and _reset() > time.time()):
            raise HTTPException(429, 'Limita API a fost atinsă. Reîncearcă după resetare.')
        _NEXT_CALL = time.monotonic() + (3.15 if _PLAN.get('plan') == 'free' else 6.2)


def _get(path, params=None):
    # Serialize account-wide pacing and coalesce repeated requests for identical data.
    with _REQUEST_LOCK:
        if path == '/status' or _PLAN.get('bulk', True):
            return _request(path, params)
        key = (_PLAN.get('plan'), path, tuple(sorted((params or {}).items())))
        now = time.monotonic()
        hit = _CACHE.get(key)
        if hit and hit[0] > now:
            return hit[1]
        data = _request(path, params)
        ttl = 3600 if path.startswith('/leagues/') else 300
        if len(_CACHE) >= 180:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[key] = (time.monotonic()+ttl, data)
        return data


def _request(path, params=None):
    global _BLOCKED_UNTIL
    url = BASE + path
    if params:
        url += "?" + urlencode({k: v for k, v in params.items() if v is not None})
    last = None
    for attempt in range(3):
        left = BUDGET.get()
        if left is not None:
            if left <= 0:
                raise ScanLimit()
            BUDGET.set(left-1)
        _pace()
        req = Request(url, headers={"Authorization": "Bearer " + _key(), "Accept": "application/json", "User-Agent": "Analiza-Cota-AI/10.0"})
        try:
            with urlopen(req, timeout=30) as r:
                data = json.loads(r.read().decode("utf-8"))
                _LAST_RATE["limit"] = r.headers.get("X-RateLimit-Limit")
                _LAST_RATE["remaining"] = r.headers.get("X-RateLimit-Remaining")
                _LAST_RATE["reset"] = r.headers.get("X-RateLimit-Reset")
            if isinstance(data, dict) and data.get("success") in (0, False):
                raise HTTPException(502, str(data.get("message") or data.get("error") or "API error"))
            # Preserve pagination metadata: callers need it to know whether another page exists.
            if isinstance(data, dict) and "data" in data:
                payload = data.get("data")
                if data.get("pagination") is not None:
                    return {"data": payload, "pagination": data.get("pagination") or {}}
                return payload
            return data
        except HTTPError as e:
            body = e.read().decode("utf-8", "ignore")[:400]
            last = HTTPException(502, f"5DollarFootballAPI HTTP {e.code}: {body}")
            if e.code == 429:
                try:
                    delay = int(e.headers.get("Retry-After") or 60)
                except ValueError:
                    delay = 60
                _BLOCKED_UNTIL = time.time() + max(1, delay)
                if e.headers.get('X-RateLimit-Remaining') is not None:
                    _LAST_RATE.update(remaining=e.headers['X-RateLimit-Remaining'],
                                      reset=e.headers.get('X-RateLimit-Reset'))
                raise HTTPException(429, "Limita API a fost atinsă. Reîncearcă după resetare.")
            if e.code in (401,403):
                raise HTTPException(e.code, "Verifică cheia și permisiunile planului 5DollarFootballAPI.")
            if e.code >= 500:
                retry = e.headers.get("Retry-After")
                try: delay = max(1.0, min(65.0, float(retry))) if retry else (6.5 + attempt * 3)
                except ValueError: delay = 6.5 + attempt * 3
                if attempt < 2:
                    time.sleep(delay); continue
            raise last
        except (URLError, TimeoutError) as e:
            last = HTTPException(502, "5DollarFootballAPI indisponibil: " + str(e)[:180])
            if attempt < 2:
                time.sleep(2.0 + attempt); continue
            raise last
        except HTTPException: raise
        except Exception as e:
            last = HTTPException(502, "5DollarFootballAPI: " + str(e)[:180])
            if attempt < 2:
                time.sleep(2.0 + attempt); continue
            raise last
    raise last or HTTPException(502, "5DollarFootballAPI indisponibil")

def _ts(day, end=False):
    from zoneinfo import ZoneInfo
    d = datetime.fromisoformat(day).replace(tzinfo=ZoneInfo("Europe/Bucharest")) + (timedelta(days=1) if end else timedelta())
    return int(d.timestamp())

def _fixtures(day, include_odds=True):
    # Pro supports include=odds on the bulk fixtures endpoint. This is the key upgrade:
    # one paginated request gives fixtures + Bet365 markets instead of one odds call/match.
    params = {"start_time": _ts(day), "end_time": _ts(day, True)-1, "status": "scheduled", "per_page": 50, "lang": "ro"}
    if include_odds and plan()['bulk']:
        params["include"] = "odds"
    else:
        params.update(per_page=100, lang='en')
    out = []
    for page in range(1, 21):
        params["page"] = page
        raw = _get("/fixtures", params)
        if isinstance(raw, dict):
            rows = raw.get("fixtures") or raw.get("data") or []
            pag = raw.get("pagination") or {}
        else:
            rows, pag = raw or [], {}
        if isinstance(rows, dict):
            rows = rows.get("fixtures") or []
        out.extend(x for x in rows if isinstance(x, dict))
        if not pag.get("has_more"):
            break
    return out

def sync_day(day, force=False):
    f = STORE / (plan()["plan"] + "-" + day + ".json")
    if f.exists() and not force:
        try: return json.loads(f.read_text(encoding="utf-8")), True
        except Exception: pass
    rows = _fixtures(day, True)
    payload = {"source": "5DollarFootballAPI", "date": day, "matches": rows, "count": len(rows)}
    f.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return payload, False

@router.post("/api/data/sync")
def sync(days: int = Query(1, ge=1, le=14), force: bool = False):
    total = fetched = cached = 0; errors = []
    for i in range(days):
        d = (date.today() - timedelta(days=i)).isoformat()
        try:
            p, c = sync_day(d, force); total += p["count"]; cached += int(c); fetched += int(not c)
        except Exception as e: errors.append({"date": d, "error": str(e)[:220]})
    return {"ok": not errors, "source": "5DollarFootballAPI", "days": days, "api_days_fetched": fetched, "cached_days": cached, "matches": total, "errors": errors}

@router.get("/api/data/fixture/{fixture_id}/odds")
def fixture_odds(fixture_id: int):
    plan()
    return {"source": "5DollarFootballAPI", "fixture_id": fixture_id, "data": _get(f"/fixtures/{fixture_id}/odds", {"bookmakers": "bet365"})}

@router.get("/api/data/status")
def status():
    info = plan()
    rate = dict(_LAST_RATE)
    if _reset() and _reset() <= time.time():
        rate['remaining'] = None
    return {"source": "5DollarFootballAPI", "configured": True, "api": info,
            "rate": rate, "blocked_until": max(0, int(_BLOCKED_UNTIL)) if _BLOCKED_UNTIL > time.time() else None}
