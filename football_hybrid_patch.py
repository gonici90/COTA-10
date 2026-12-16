"""Hybrid football enrichment for 5DollarFootballAPI Pro.

Join bulk prices to the independent schedule before analysis.
Deep path: fetch full Bet365 odds only for a small shortlist so Goals/AH/BTTS/
Corners/Cards return without going back to one request per every fixture.
"""
import time
from fastapi import HTTPException
import football_independent_live as live
from datetime import datetime, timedelta


DETAIL_LIMIT_SHORT = 4
DETAIL_LIMIT_LONG = 3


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

        try:
            raw = fd._get(f"/fixtures/{fid}/odds", {"bookmakers": "bet365"})
            odds = engine._normalize_odds(raw)
        except Exception:
            return None

        if not engine._has_prices(odds):
            return None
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
        attempt = min(len(fs), max(1, min(int(limit), 200)))
        bulk_rows = []
        no_rows = []
        errors = []
        fixture_by_key = {}

        for f in fs[:attempt]:
            fixture_by_key[_fixture_key(f)] = f
            try:
                row = engine.analyze_fixture(f) if bulk else live.individual_fixture(engine, fd, f)
                if row.get("best_market"):
                    bulk_rows.append(row)
                else:
                    no_rows.append(row)
            except fd.ScanLimit:
                notice = "Analiză parțială. Am folosit cele 15 cereri ale acestei runde. Reia analiza pentru a continua cu datele salvate."
                break
            except Exception as exc:
                if not bulk and isinstance(exc, HTTPException) and exc.status_code in (401,403,429):
                    notice = exc.detail
                    break
                h, a = engine._teams(f)
                errors.append({
                    "fixture": f.get("id") or f.get("fixture_id"),
                    "match": h.get("name", "?") + " - " + a.get("name", "?"),
                    "error": type(exc).__name__ + ": " + str(exc)[:180],
                })

        attempt = len(bulk_rows) + len(no_rows) + len(errors)
        # Pick the safest bulk candidates first. Rows with only 1X2 are exactly the
        # ones that benefit most from a deep odds request.
        def score(row):
            best = row.get("best_market") or {}
            prob = float(best.get("ticket_probability") or best.get("probability") or 0)
            few_markets = 1 if len(row.get("markets") or []) <= 3 else 0
            return (few_markets, prob, float(best.get("recommendation_score") or 0))

        bulk_rows.sort(key=score, reverse=True)
        detail_limit = (DETAIL_LIMIT_SHORT if days <= 3 else DETAIL_LIMIT_LONG) if bulk else 0
        shortlist = []
        shortlisted = set()

        # Most promising current rows.
        for row in bulk_rows:
            if len(shortlist) >= detail_limit:
                break
            key = row.get("fixture_id") or (row.get("home"), row.get("away"), row.get("kickoff"))
            f = fixture_by_key.get(row.get("fixture_id"))
            if f is None:
                # Fallback lookup because fixture_by_key may use a composite key.
                f = next((x for x in fs[:attempt] if (x.get("id") or x.get("fixture_id")) == row.get("fixture_id")), None)
            if f is not None and _fixture_key(f) not in shortlisted:
                shortlist.append(f)
                shortlisted.add(_fixture_key(f))

        # Reserve one slot for a fixture that had no usable bulk prices; full odds can
        # recover totals/AH/BTTS even when 1X2 is absent/incomplete.
        no_rows = [r for r in no_rows if not r.get("model_diagnostics", {}).get("reason")]
        if detail_limit and no_rows:
            candidate = None
            for row in no_rows:
                f = next((x for x in fs[:attempt] if (x.get("id") or x.get("fixture_id")) == row.get("fixture_id")), None)
                if f is not None and _fixture_key(f) not in shortlisted:
                    candidate = f
                    break
            if candidate is not None:
                if len(shortlist) >= detail_limit:
                    shortlist[-1] = candidate
                else:
                    shortlist.append(candidate)

        # Replace bulk analysis only for shortlisted fixtures with full-market analysis.
        replacements = {}
        enriched = 0
        for f in shortlist:
            odds = _full_odds(f)
            if not odds:
                continue
            ef = dict(f)
            ef.pop("_pro_bulk_odds", None)
            ef["odds"] = odds
            try:
                row = engine.analyze_fixture(ef)
            except Exception:
                continue
            if row.get("best_market"):
                replacements[row.get("fixture_id") or _fixture_key(f)] = row
                enriched += 1

        rows = []
        used = set()
        for row in bulk_rows:
            key = row.get("fixture_id") or (row.get("home"), row.get("away"), row.get("kickoff"))
            new_row = replacements.get(key, row)
            rows.append(new_row)
            used.add(key)
        for key, row in replacements.items():
            if key not in used:
                rows.append(row)

        rows.sort(key=lambda x: (x.get("best_market") or {}).get("recommendation_score", 0), reverse=True)
        combo, combo_diag = engine.build_combo(rows, target)

        no_rows = [r for r in no_rows if (r.get("fixture_id") or
                   (r["home"], r["away"], r["kickoff"])) not in replacements]
        return {
            "date": day,
            "days": days,
            "period_end": (start + timedelta(days=days - 1)).isoformat(),
            "provider": "5DollarFootballAPI " + info["plan"].upper() + " + Bet365",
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
            "insufficient_history": attempt - len(rows) - len(errors) - len(no_rows),
            "no_odds_examples": [
                {"fixture": x.get("fixture_id"), "match": str(x.get("home", "?")) + " - " + str(x.get("away", "?"))}
                for x in no_rows[:20]
            ],
            "analysis_errors": errors,
            "ranking": rows,
            "suggested_combo": combo,
            "combo_diagnostics": combo_diag,
            "hybrid": {
                "bulk_scan": attempt,
                "deep_odds_requested": len(shortlist),
                "deep_odds_enriched": enriched,
                "deep_limit": detail_limit,
            },
        }

    engine.analyze_period = analyze_period
    engine.analyze_day = lambda day, target=10, limit=12: analyze_period(day, target, 1, limit)
