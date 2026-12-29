"""Can the desk be used tonight? Four checks on DECISIONS, next to the six dataset rows.

Owner, 24 Dec 2026: readiness said ALL DATA CURRENT, 6 of 6, while 36 of 62 desk names
could not be rated and the day's only live spread scan had no prices. A dataset row says
a file arrived; these say whether what the desk decides from it could be decided.

Pure: `checks()` takes the artifacts and returns rows. `read()` fetches them. Nothing here
places an order or changes a verdict.
"""
from __future__ import annotations

import datetime as _dt
from typing import Any, Callable

ARTIFACT_UNIVERSE = "desk-decisions"
OK, RED, UNKNOWN, NOT_BUILT = "ok", "red", "unknown", "not built"
CANNOT_TELL = "CANNOT TELL"
NAMES_SHOWN = 40


def _names(xs) -> list[str]:
    return sorted(dict.fromkeys(xs))[:NAMES_SHOWN]


def names_rated(verdicts: dict | None) -> dict:
    row = {"key": "names_rated", "label": "Names rated"}
    rows = (verdicts or {}).get("rows")
    if not rows:
        return {**row, "status": UNKNOWN, "reason": "no desk verdict list is published", "names": []}
    blind = [r for r in rows if r.get("verdict") == CANNOT_TELL]
    if not blind:
        return {**row, "status": OK, "names": [],
                "reason": f"all {len(rows)} desk names rated on the {verdicts.get('bars_as_of')} close"}
    why: dict[str, int] = {}
    for r in blind:
        k = str(r.get("reason") or "no reason given")[:110]
        why[k] = why.get(k, 0) + 1
    top = "; ".join(f"{n} × {k}" for k, n in sorted(why.items(), key=lambda kv: -kv[1])[:3])
    return {**row, "status": RED, "names": _names(r["symbol"] for r in blind),
            "reason": f"{len(blind)} of {len(rows)} desk names could not be rated on the {verdicts.get('bars_as_of')} close: {top}"}


def live_scan_priced(live: dict | None, session: str | None) -> dict:
    row = {"key": "live_scan_priced", "label": "Live scan priced", "names": []}
    if not live:
        return {**row, "status": UNKNOWN, "reason": "no live spread scan is published"}
    at = str(live.get("as_of_utc") or "")
    ran_on = str(live.get("session") or at[:10])[:10]
    if session and ran_on < session:
        return {**row, "status": RED, "reason": f"no live scan was published in the {session} session; the last is from {ran_on}"}
    if live.get("status") != "live":
        return {**row, "status": RED,
                "reason": f"the last scheduled scan ({at[:16].replace('T', ' ')} UTC) had no live prices: {str(live.get('headline') or live.get('status'))[:160]}"}
    if live.get("warning"):
        g = live.get("read_grade") or {}
        return {**row, "status": RED,
                "reason": f"the last scan ({at[:16].replace('T', ' ')} UTC) priced only {g.get('priced')} of {g.get('asked')} names after {g.get('tries')} tries"}
    return {**row, "status": OK, "reason": f"the last scan ({at[:16].replace('T', ' ')} UTC) was priced live: {str(live.get('headline') or '')[:120]}"}


def levels_checked(levels: dict[str, dict], watch: dict | None, session: str | None,
                   range_of: Callable[[str], dict | None]) -> dict:
    """Red when an active level was not checked in the last session, or the session's own
    range reached a level that is still active (so no alert went)."""
    row = {"key": "levels_checked", "label": "Levels checked"}
    live = {k: v for k, v in (levels or {}).items() if v.get("status") == "active"}
    if not live:
        return {**row, "status": OK, "names": [], "reason": "no active level is stored"}
    if not session:
        return {**row, "status": UNKNOWN, "names": [], "reason": "the last session is not known, so the levels cannot be compared with it"}
    seen_on = str((watch or {}).get("last_checked_utc") or "")[:10]
    unchecked = sorted(live) if seen_on < session else sorted(set(live) - set((watch or {}).get("checked_ids") or live))
    no_quote = sorted(set((watch or {}).get("no_quote") or []) & {v["symbol"] for v in live.values()}) if seen_on >= session else []
    missed, blind = [], []
    for ident, lv in sorted(live.items()):
        if str(lv.get("set_on") or "")[:10] > session:
            continue                                   # set after that session closed
        try:
            bar = range_of(lv["symbol"])
        except Exception:  # noqa: BLE001
            bar = None
        if not bar or str(bar.get("date"))[:10] != session:
            blind.append(lv["symbol"])
            continue
        hit = bar["high"] >= float(lv["level"]) if lv.get("op") == ">=" else bar["low"] <= float(lv["level"])
        if hit:
            missed.append(f"{lv['symbol']} {lv['op']} {float(lv['level']):g} (session range {bar['low']:g} to {bar['high']:g})")
    parts = []
    if missed:
        parts.append(f"{len(missed)} level(s) were reached in the {session} session and sent no alert: " + "; ".join(missed[:6]))
    if unchecked:
        parts.append(f"{len(unchecked)} active level(s) were not checked in the {session} session (the watcher last checked "
                     f"{(watch or {}).get('last_checked_utc') or 'never'})")
    if no_quote:
        parts.append(f"no price from IBKR or Yahoo at the last check for: {', '.join(no_quote)}")
    names = _names([m.split(" ")[0] for m in missed] + [live[i]["symbol"] for i in unchecked if i in live] + no_quote)
    if not missed and not (watch or {}).get("last_checked_utc"):
        # the watcher began recording its checks on 25 Dec 2026: before its first record this is not known, not red
        return {**row, "status": UNKNOWN, "names": [],
                "reason": f"the watcher has not recorded a check yet, so whether {len(live)} active level(s) were checked "
                          f"in the {session} session is not known; none was reached on the daily bars read"}
    if parts:
        return {**row, "status": RED, "names": names, "reason": ". ".join(parts)}
    if blind:
        return {**row, "status": UNKNOWN, "names": _names(blind),
                "reason": f"no {session} daily bar to compare {len(blind)} level(s) with"}
    return {**row, "status": OK, "names": [],
            "reason": f"{len(live)} active level(s) checked in the {session} session; none was reached"}


def positions_match() -> dict:
    return {"key": "positions_match", "label": "Positions match", "status": NOT_BUILT, "names": [],
            "reason": "not built: it reads the live account, which the 19 Dec 2026 ruling keeps out of TradePro's checks; waits for the owner's word"}


def checks(*, verdicts: dict | None, live: dict | None, levels: dict[str, dict], watch: dict | None,
           range_of: Callable[[str], dict | None]) -> list[dict]:
    session = (verdicts or {}).get("bars_as_of")
    return [names_rated(verdicts), live_scan_priced(live, session), positions_match(),
            levels_checked(levels, watch, session, range_of)]


def headline(rows: list[dict]) -> tuple[bool, str]:
    """(ready, text). Unknown counts against ready: a check that could not look is not a pass."""
    red = [r for r in rows if r["status"] == RED]
    unk = [r for r in rows if r["status"] == UNKNOWN]
    if red:
        return False, "NOT READY: " + "; ".join(f"{r['label']}: {r['reason']}" for r in red)
    if unk:
        return False, "NOT VERIFIED: " + "; ".join(f"{r['label']}: {r['reason']}" for r in unk)
    return True, "desk checks pass"


def read(base: str, token: str | None, *, get: Callable[[str], Any] | None = None,
         range_of: Callable[[str], dict | None] | None = None, now: _dt.datetime | None = None) -> dict:
    import requests

    from . import price_levels as PL
    hdr = {"Authorization": f"Bearer {token}"} if token else {}
    if get is None:
        def get(path: str):
            r = requests.get(f"{base.rstrip('/')}{path}", headers=hdr, timeout=60)
            return r.json() if r.status_code == 200 else None

    def art(u: str):
        try:
            return (get(f"/api/today-setups/{u}/latest") or {}).get("artifact")
        except Exception:  # noqa: BLE001
            return None

    try:
        from .income_spreads import _kv_get
        doc = _kv_get(base, token, PL.KEY)
        if isinstance(doc, str):
            import json
            doc = json.loads(doc)
    except Exception:  # noqa: BLE001
        doc = None
    if range_of is None:
        def range_of(sym: str):
            from .daily_bars import load_bars
            df = load_bars(sym, "1d", lookback_days=12, fetched_by="desk-decisions")
            if df is None or not len(df):
                return None
            last = df.iloc[-1]
            return {"date": str(df.index[-1].date()), "high": float(last["high"]), "low": float(last["low"])}
    rows = checks(verdicts=art("desk_verdicts"), live=art("spread_candidates_live"), levels=PL.levels_of(doc),
                  watch=(doc or {}).get("watch") if isinstance(doc, dict) else None, range_of=range_of)
    ready, text = headline(rows)
    return {"as_of_utc": (now or _dt.datetime.now(_dt.timezone.utc)).isoformat(timespec="seconds"),
            "ready": ready, "headline": text, "checks": rows, "placed_orders": 0}
