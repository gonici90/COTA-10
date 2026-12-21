"""Live football scan. Fetch detailed prices before any price or ticket filters."""
from contextvars import ContextVar
import time
import match_evidence
from fastapi import HTTPException
import football_independent_live as live
from datetime import datetime, timedelta


team_query = ContextVar("team_query",default="")
report_only = ContextVar("report_only", default=False)
progress = ContextVar("analysis_progress", default=None)


def install(engine, fd):
    def _fixture_key(f):
        fid = f.get("id") or f.get("fixture_id")
        h, a = engine._teams(f)
        return fid or (h.get("name"), a.get("name"), engine._kickoff_ts(f))

    def _full_odds(f):
        fid = f.get("id") or f.get("fixture_id")
        if not fid:
            return None

        cached = engine._ODDS_CACHE.get(fid)
        if cached and time.time() - cached[0] < engine.ODDS_CACHE_TTL and engine._has_prices(cached[1]):
            return cached[1]

        raw = fd._get(f"/fixtures/{fid}/odds", {"bookmakers": "bet365"})
        odds = engine._normalize_odds(raw)

        if not engine._has_prices(odds):
            return None
        for old, (stamp, _) in list(engine._ODDS_CACHE.items()):
            if time.time() - stamp >= engine.ODDS_CACHE_TTL:
                engine._ODDS_CACHE.pop(old, None)
        engine._ODDS_CACHE[fid] = (time.time(), odds)
        return odds

    def analyze_period(day, target=10, days=1, limit=200):
        info = fd.plan()
        token = fd.BUDGET.set(None if info['bulk'] else 15)
        try:
            return scan(day, target, days, limit, info)
        finally:
            fd.BUDGET.reset(token)

    def scan(day, target, days, limit, info):
        bulk = info['bulk']
        notice = None
        days = max(1, min(int(days), 7))
        start = datetime.fromisoformat(day).date()
        fs, by_day, seen = [], {}, set()

        for i in range(days):
            d = (start + timedelta(days=i)).isoformat()
            try:
                if report_only.get():
                    got=fd._fixtures(d,False)
                    key=match_evidence._key(team_query.get())
                    if key:
                        got=[f for f in got if any(key in match_evidence._key(t.get('name') or '') for t in engine._teams(f))]
                else:
                    got = engine._day_fixtures(d)
            except fd.ScanLimit:
                notice = "Program parțial. Reia analiza pentru a continua."
                break
            except HTTPException as exc:
                if not fs or exc.status_code != 429:
                    raise
                notice = exc.detail
                break
            by_day[d] = len(got)
            for f in got:
                if not isinstance(f, dict):
                    continue
                key = _fixture_key(f)
                if key not in seen:
                    seen.add(key)
                    fs.append(f)

        if not bulk:
            fs = sorted((f for f in fs if engine._kickoff_ts(f) > time.time()), key=engine._kickoff_ts)
            if not fs and not notice:
                notice = "Niciun meci viitor în ligile disponibile pentru perioada aleasă."
        rows, no_rows, errors, skipped = [], [], [], []
        requested = enriched = insufficient = started = attempt = 0
        missing = []
        tracker = progress.get()
        fixtures = fs if bulk else fs[:max(1,min(int(limit),200))]
        for i, f in enumerate(fixtures):
            if tracker is not None:
                tracker.update(done=i, total=len(fixtures), detailed=enriched)
            if engine._kickoff_ts(f) <= time.time():
                started += 1
                attempt += 1
                continue
            try:
                if report_only.get():
                    normalized = live.normalized(engine, f)
                    hist = live._history(engine,fd,normalized,limited=not bulk)
                    if live.football29.active.get():
                        import football_home
                        row=football_home.preview(engine,normalized,hist)
                    else:
                        row = live.analyze(engine,normalized,hist,{})
                elif bulk:
                    requested += 1
                    try:
                        odds = _full_odds(f)
                    except HTTPException as exc:
                        if exc.status_code in (401,403,429):
                            raise
                        odds = None
                    except fd.ScanLimit:
                        raise
                    except Exception:
                        odds = None
                    # Keep valid list prices if a detailed market is absent or withdrawn.
                    prices = dict(engine._odds_payload(dict(f, _pro_bulk_odds=True)))
                    if odds:
                        prices.update({k:v for k,v in odds.items() if engine._has_prices({k:v})})
                        enriched += 1
                    else:
                        h,a = engine._teams(f)
                        missing.append(f"{h.get('name','?')} – {a.get('name','?')}")
                    row = engine.analyze_fixture(dict(f,odds=prices,_pro_bulk_odds=True))
                else:
                    row = live.individual_fixture(engine,fd,f)
                if row.get('best_market') or (report_only.get() and (row.get('verdict') or row.get('scenarios'))):
                    rows.append(row)
                elif row.get('model_diagnostics',{}).get('reason'):
                    insufficient += 1
                    skipped.append(dict(league=row.get('league',''),home=row['home'],away=row['away'],kickoff=row['kickoff'],
                                        model_diagnostics=row['model_diagnostics']))
                else:
                    no_rows.append(row)
            except fd.ScanLimit:
                notice = "Analiză parțială. S-a atins limita de cereri."
                break
            except Exception as exc:
                if isinstance(exc,HTTPException) and exc.status_code in (401,403,429):
                    notice = exc.detail
                    break
                h,a = engine._teams(f)
                errors.append(dict(fixture=f.get('id') or f.get('fixture_id'),
                                   match=f"{h.get('name','?')} – {a.get('name','?')}",
                                   error=type(exc).__name__))
            attempt += 1

        if bulk:
            # Load optional league context after all core data has been fetched.
            by_id = {str(f.get('id') or f.get('fixture_id')):f for f in fixtures}
            for row in rows+no_rows:
                if tracker is not None:
                    tracker.update(context=True, done=attempt)
                f = by_id.get(str(row.get('fixture_id')))
                if f and row.get('fixture_id'):
                    match_evidence.enrich(row,f,engine,fd)
        # A match can kick off during the scan.
        valid = [r for r in rows if engine._kickoff_ts(r) > time.time()]
        started += len(rows)-len(valid)
        rows = valid
        if tracker is not None:
            tracker.update(done=attempt, total=len(fixtures), detailed=enriched)
        rows.sort(key=lambda x: (x.get("best_market") or {}).get("recommendation_score", 0), reverse=True)
        combo, combo_diag = (None,{}) if report_only.get() else engine.build_combo(rows, target)
        keys=('verdict','home','away','league','kickoff','model_diagnostics','standings','squads',
              'home_xg','away_xg','stat_lines','scenarios','comparisons')
        reports=[{k:r[k] for k in keys if k in r} for r in rows+no_rows+skipped
                 if engine._kickoff_ts(r)>time.time()]
        reports.sort(key=lambda r:r['kickoff'])

        return {
            "date": day,
            "days": days,
            "period_end": (start + timedelta(days=days - 1)).isoformat(),
            "provider": "5DollarFootballAPI " + info["plan"].upper() + ("" if report_only.get() else " + Bet365"),
            "plan_notice": notice,
            "schedule_summary": {
                "plan": info["plan"], "matches": len(fs),
                "priced": sum(bool(f.get("_priced")) for f in fs) if bulk else None,
                "bulk_failed": any(f.get("_bulk_failed") for f in fs),
            },
            "unprocessed": len(fs)-attempt,
            "fixtures_by_day": by_day,
            "api_fixtures": len(fs),
            "eligible": len(fs),
            "attempted": attempt,
            "analyzed": len(rows),
            "without_usable_odds": len(no_rows),
            "insufficient_history": insufficient,
            "no_odds_examples": [
                {"fixture": x.get("fixture_id"), "match": str(x.get("home", "?")) + " - " + str(x.get("away", "?"))}
                for x in no_rows[:20]
            ],
            "analysis_errors": errors,
            "reports": reports,
            "ranking": [] if report_only.get() else rows,
            "suggested_combo": combo,
            "combo_diagnostics": combo_diag,
            "hybrid": {
                "bulk_scan": attempt,
                "deep_odds_requested": requested,
                "deep_odds_enriched": enriched,
                "deep_limit": None, "missing": missing, "started": started,
                "markets": sum(len(r["markets"]) for r in rows),
            },
        }

    engine.analyze_period = analyze_period
    engine.analyze_day = lambda day, target=10, limit=12: analyze_period(day, target, 1, limit)
