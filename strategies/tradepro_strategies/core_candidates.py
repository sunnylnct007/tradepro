"""Core-building candidates (owner plan, 18 Dec 2026): a short nightly list
of names in an uptrend, for the diversified core. A list, no orders.

What is measured and what is not, said on the artifact itself:
  * holding names in an uptrend is the only return source the desk's tests
    have kept measuring; the uptrend filter is that, nothing more;
  * the dip flag (2-day RSI under 10) is timing context, not a tested edge;
  * the order of the list (six-month return) is not a tested edge either;
  * the market-state tag is a lead from one re-grade, not a rule.

Rules:
  uptrend    close above its 50-day and 200-day averages
  sector     the name's sector fund above its own 50-day average
  left out   names in a segment of the live book that is past its cap, and
             names already held (shown separately, not hidden)
  flags      dip (2-day RSI < 10); earnings within 10 sessions; a last bar
             older than the list's date
  shape      at most PER_SECTOR names per sector fund, MAX_ROWS in all
"""
from __future__ import annotations

import time
from datetime import date, datetime, timedelta, timezone
from typing import Callable

STRATEGY = "core_candidates"
ARTIFACT_UNIVERSE = "core_candidates"
VERSION = "CORE_CANDIDATES_V1"
MAX_ROWS = 25
PER_SECTOR = 3
DIP_RSI = 10.0
EARNINGS_SESSIONS = 10
MIN_BARS = 201


def rsi(closes: list[float], n: int = 2) -> float | None:
    """Wilder's RSI over the whole series given (needs a few dozen bars to settle)."""
    if len(closes) < n + 2:
        return None
    gains = [max(closes[i] - closes[i - 1], 0.0) for i in range(1, len(closes))]
    losses = [max(closes[i - 1] - closes[i], 0.0) for i in range(1, len(closes))]
    ag, al = sum(gains[:n]) / n, sum(losses[:n]) / n
    for g, lo in zip(gains[n:], losses[n:]):
        ag, al = (ag * (n - 1) + g) / n, (al * (n - 1) + lo) / n
    return 100.0 if al == 0 else round(100 - 100 / (1 + ag / al), 1)


def trend_row(closes: list[float]) -> dict | None:
    if len(closes) < MIN_BARS:
        return None
    c, s50, s200 = closes[-1], sum(closes[-50:]) / 50, sum(closes[-200:]) / 200
    r = rsi(closes[-60:])
    back = closes[-127] if len(closes) >= 127 else None
    return {"close": round(c, 2), "sma50": round(s50, 2), "sma200": round(s200, 2),
            "above_50d": c > s50, "above_200d": c > s200,
            "pct_above_200d": round((c / s200 - 1) * 100, 1),
            "return_6m_pct": round((c / back - 1) * 100, 1) if back else None,
            "rsi2": r, "dip": bool(r is not None and r < DIP_RSI)}


def weekdays_until(start: date, end: date) -> int:
    n, d = 0, start
    while d < end:
        d += timedelta(days=1)
        n += d.weekday() < 5
    return n


def build(closes_of: dict[str, list[float]], last_bar_of: dict[str, str], *, etf_of: dict[str, str],
          etf_above_50d: dict[str, bool | None], sector_of: dict[str, str] | None = None,
          over_cap: dict[str, str] | None = None, held: set[str] | None = None,
          earnings_for: Callable[[str], dict] | None = None, market_state: dict | None = None,
          not_read: list[str] | None = None, today: date | None = None) -> dict:
    """Pure. `over_cap`: symbol → the over-cap segment it belongs to.
    `earnings_for(symbol)` → {"on": "YYYY-MM-DD" | None, "checked": bool}."""
    today = today or date.today()
    over_cap, held = over_cap or {}, {s.upper() for s in held or set()}
    as_of = max(last_bar_of.values(), default=None)
    counts = {"read": len(closes_of), "short_history": 0, "not_in_uptrend": 0, "sector_fund_below_50d": 0,
              "sector_fund_unknown": 0, "in_over_cap_segment": 0, "already_held": 0, "over_sector_limit": 0}
    passed, left_out_cap, held_rows = [], [], []
    for sym, closes in closes_of.items():
        t = trend_row(closes)
        if t is None:
            counts["short_history"] += 1
            continue
        if not (t["above_50d"] and t["above_200d"]):
            counts["not_in_uptrend"] += 1
            continue
        etf = etf_of.get(sym)
        ok = etf_above_50d.get(etf) if etf else None
        if ok is None:
            counts["sector_fund_unknown"] += 1
            continue
        if not ok:
            counts["sector_fund_below_50d"] += 1
            continue
        row = {"symbol": sym, "sector": (sector_of or {}).get(sym), "sector_fund": etf, **t,
               "last_bar": last_bar_of.get(sym), "bar_behind": bool(as_of and last_bar_of.get(sym) != as_of)}
        if sym in over_cap:
            counts["in_over_cap_segment"] += 1
            left_out_cap.append({"symbol": sym, "segment": over_cap[sym]})
        elif sym in held:
            counts["already_held"] += 1
            held_rows.append(row)
        else:
            passed.append(row)
    passed.sort(key=lambda r: -(r["return_6m_pct"] if r["return_6m_pct"] is not None else -1e9))
    rows, per = [], {}
    for r in passed:
        if per.get(r["sector_fund"], 0) >= PER_SECTOR:
            counts["over_sector_limit"] += 1
            continue
        if len(rows) >= MAX_ROWS:
            break
        per[r["sector_fund"]] = per.get(r["sector_fund"], 0) + 1
        rows.append(r)
    for r in rows:
        e = earnings_for(r["symbol"]) if earnings_for else {"on": None, "checked": False}
        on = e.get("on")
        within = bool(on) and 0 <= weekdays_until(today, date.fromisoformat(str(on)[:10])) <= EARNINGS_SESSIONS \
            and date.fromisoformat(str(on)[:10]) >= today
        r["earnings"] = {"on": on, "checked": bool(e.get("checked")), "within_10_sessions": within if e.get("checked") else None}
        r["flags"] = ([f"dip: 2-day RSI {r['rsi2']:g} (timing context, not a tested edge)"] if r["dip"] else []) \
            + ([f"earnings on {on}, inside 10 sessions"] if within else []) \
            + (["earnings date NOT checked"] if not e.get("checked") else []) \
            + ([f"last bar {r['last_bar']} is behind the list's date"] if r["bar_behind"] else [])
    counts["passed_all"] = len(passed)
    counts["listed"] = len(rows)
    return {
        "strategy": STRATEGY, "version": VERSION,
        "as_of_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "bars_as_of": as_of,
        "headline": (f"{len(rows)} names in an uptrend with their sector fund above its 50-day average"
                     + (f"; {len(left_out_cap)} more left out because their segment is past the cap" if left_out_cap else "")
                     + (f". NOT READ within the time allowed: {len(not_read)} names" if not_read else "")),
        "market_state": market_state or {"available": False, "note": "not supplied"},
        "rows": rows, "already_held_and_in_uptrend": [r["symbol"] for r in held_rows],
        "left_out_over_cap": left_out_cap, "not_read": not_read or [], "counts": counts,
        "what_is_tested": {
            "uptrend": "holding names in an uptrend is the return source the desk's tests have kept measuring; "
                       "this filter is that and nothing more",
            "dip_flag": "timing context only — no dip-timing rule has beaten a random day in the same stock",
            "order": "six-month return, highest first, at most three per sector fund — not a tested edge",
            "market_state": "a lead from the 18 Dec 2026 re-grade of swing entries, not a rule",
            "news": "no news tag yet — not built",
        },
        "placed_orders": 0,
    }


# ── gathering ───────────────────────────────────────────────────────────

def scan(base: str, token: str | None, *, budget_seconds: float = 300.0,
         loader: Callable | None = None, clock: Callable[[], float] = time.monotonic) -> dict:
    """Read the bars and the live book's over-cap segments, then build. Bars
    are read until `budget_seconds` runs out; names not reached are listed."""
    import json

    import requests

    from .events import events_between
    from .momentum_rotation import load_universe
    from .sector_rs import sector_etf_for
    from .spy_regime import today as market_today
    from .universe import load_universe as _rows
    if loader is None:
        from .daily_bars import load_daily

        def loader(sym, days):
            return load_daily(sym, lookback_days=days, fetched_by="core-candidates")
    symbols, sectors = load_universe()
    rows = _rows()["symbols"]
    etf_of = {s: sector_etf_for(s, universe_rows=rows)[0] for s in symbols}
    start = clock()

    def closes(sym, days=420):
        df = loader(sym, days)
        if df is None or not len(df):
            return None, None
        c = df["close"].dropna()
        return [float(x) for x in c], str(c.index[-1])[:10]

    etf_ok: dict[str, bool | None] = {}
    for etf in sorted(set(etf_of.values())):
        c, _ = closes(etf, 120)
        etf_ok[etf] = (c[-1] > sum(c[-50:]) / 50) if c and len(c) >= 50 else None
    spy = loader("SPY", 1100)
    state = market_today(spy)
    closes_of, last_of, not_read = {}, {}, []
    for sym in symbols:
        if clock() - start > budget_seconds:
            not_read.append(sym)
            continue
        c, last = closes(sym)
        if c:
            closes_of[sym], last_of[sym] = c, last
    hdr = {"Authorization": f"Bearer {token}"} if token else {}
    over_cap, held = {}, set()
    try:
        art = (requests.get(f"{base.rstrip('/')}/api/today-setups/live-book-risk/latest", headers=hdr, timeout=30).json()
               or {}).get("artifact") or {}
        ex = art.get("exposure") or {}
        hot = {str(s.get("segment")) for s in ex.get("segments") or [] if s.get("over_cap")}
        held = {str(l.get("symbol")).upper() for l in ex.get("legs") or [] if l.get("kind") == "stock"}
        kv = requests.get(f"{base.rstrip('/')}/api/settings-kv/risk_guardrails", headers=hdr, timeout=15)
        v = kv.json().get("value") if kv.status_code == 200 else {}
        v = json.loads(v) if isinstance(v, str) else (v or {})
        for seg, names in (v.get("segments") or {}).items():
            if seg in hot:
                over_cap.update({str(n).upper(): seg for n in names or []})
    except Exception as exc:  # noqa: BLE001 — the list still builds; it says the book was not read
        state = {**state, "book_note": f"live book not read ({str(exc)[:80]}): no name was left out for its segment"}

    today = date.today()

    def earnings_for(sym: str) -> dict:
        try:
            w = events_between(sym, today, today + timedelta(days=21), api_base=base, include_market=False)
            on = min((str(e.on) for e in w.events if getattr(e, "kind", "") == "earnings"), default=None)
            return {"on": on, "checked": bool(w.verified)}
        except Exception:  # noqa: BLE001
            return {"on": None, "checked": False}
    return build(closes_of, last_of, etf_of=etf_of, etf_above_50d=etf_ok, sector_of=sectors, over_cap=over_cap,
                 held=held, earnings_for=earnings_for, market_state=state, not_read=not_read, today=today)
