"""One trade list for spreads: every name, one result, one reason. NO orders.

Owner, 23 Dec 2026: "TradePro is not doing its job if we don't have it in one
place." This joins parts that already exist (the spread scan's price rule, the
desk verdicts, the earnings store, the daily bars) and finishes phases 3 and 4
of docs/COHERENT_CANDIDATES_PLAN.md for spreads. It adds no price rule, sends
no orders and changes no paper book.

Six checks, in order. The first failure names the row.

  1 data      at least 200 daily closes, the last one from the last session
  2 earnings  none on or before expiry; an unknown date is CHECK, not a pass
  3 trend     put: latest swing low above the one before, close above the 50-day
              call: latest swing high below the one before, close below the 200-day,
                    above the 20-day, and 4% below to 3% above the 50-day
  4 peak      put only: close at least 5% below the highest close of 12 months
  5 strike    put: short strike below the latest swing low, that low 3%+ below the price
              call: short strike above the latest swing high
  6 price     the existing price rule (spread_candidates.best_spreads), unchanged

Checks 3 to 5 are the owner's chart rules. They have not been tested.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Callable

import numpy as np

ARTIFACT_UNIVERSE = "trade_list"
VERSION = "TRADE_LIST_V1"
LABEL = "Fixed screening rules, not a proven edge."
SCREEN_KEY = "ibkr_screen_names"
RECORD_KEY = "trade_list_record"
MIN_CLOSES = 200
SWING_WINDOW, SWING_BEFORE, SWING_AFTER, SWING_MIN_AFTER = 75, 4, 4, 2
PEAK_SESSIONS, PEAK_PCT = 252, 5.0
LOW_GAP_PCT = 3.0                      # the swing low must be this far below the price
CALL_BAND = (-4.0, 3.0)                # close vs the 50-day average, per cent
CLOSE_CREDIT = 0.80                    # CLOSE: credit at least this share of what the rule needs
CLOSE_AVG_PCT = 2.0                    # CLOSE: close within this of the average it must cross
SCREEN_OLD_DAYS = 7
RECORD_KEEP = 3000
READY, CLOSE, CHECK, NO = "READY", "CLOSE", "CHECK", "NO"
ORDER = {READY: 0, CLOSE: 1, CHECK: 2, NO: 3}
STORED_PASS = "passes on last night's prices"
CHECKS = {1: "data", 2: "earnings", 3: "trend", 4: "not at a peak", 5: "strike", 6: "price"}


# ── chart rules (pure) ────────────────────────────────────────────────────


def swing_points(closes, *, high: bool) -> list[tuple[int, float]]:
    """Swing closes in the last 75: the highest (or lowest) of the 4 sessions before it and up
    to 4 after it, with at least 2 after. → [(index into the 75, close)], oldest first."""
    w = [float(x) for x in closes[-SWING_WINDOW:]]
    out = []
    for i in range(SWING_BEFORE, len(w) - SWING_MIN_AFTER):
        seg = w[i - SWING_BEFORE:i + SWING_AFTER + 1]
        if w[i] == (max(seg) if high else min(seg)) and seg.index(w[i]) == SWING_BEFORE:
            out.append((i, w[i]))
    return out


def _fail(n: int, why: str, *, near: str | None = None, missing: bool = False) -> dict:
    return {"check": n, "name": CHECKS[n], "why": why, "near": near, "missing": missing}


def chart_checks(closes, side: str) -> tuple[list[dict], dict]:
    """Checks 3, 4 and the bars half of 5 → (failures, facts). `near` on a failure is the exact
    price that would clear it when the miss is small (CLOSE)."""
    c = [float(x) for x in closes]
    px = c[-1]
    avg = lambda n: sum(c[-n:]) / n  # noqa: E731
    s20, s50, s200 = avg(20), avg(50), avg(200)
    fails: list[dict] = []
    facts: dict[str, Any] = {"price": round(px, 2), "sma20": round(s20, 2), "sma50": round(s50, 2), "sma200": round(s200, 2)}
    if side == "P":
        lows = swing_points(c, high=False)
        facts["swing_level"] = round(lows[-1][1], 2) if lows else None
        if len(lows) < 2:
            fails.append(_fail(3, f"trend: {len(lows)} swing low{'s' if len(lows) != 1 else ''} in the last {SWING_WINDOW} closes, 2 needed"))
        elif lows[-1][1] <= lows[-2][1]:
            fails.append(_fail(3, f"trend: latest swing low {lows[-1][1]:.2f} is not above the one before ({lows[-2][1]:.2f})"))
        if px <= s50:
            small = px >= s50 * (1 - CLOSE_AVG_PCT / 100)
            fails.append(_fail(3, f"trend: close {px:.2f} is not above the 50-day average {s50:.2f}",
                               near=f"a close above {s50:.2f}" if small else None))
        peak = max(c[-PEAK_SESSIONS:])
        facts["high_close_12m"] = round(peak, 2)
        if px > peak * (1 - PEAK_PCT / 100):
            fails.append(_fail(4, f"at a peak: close {px:.2f} is {100 * (1 - px / peak):.1f}% below the 12-month high close "
                                  f"{peak:.2f} ({PEAK_PCT:g}% needed)"))
        if lows and lows[-1][1] > px * (1 - LOW_GAP_PCT / 100):
            fails.append(_fail(5, f"strike: the latest swing low {lows[-1][1]:.2f} is {100 * (1 - lows[-1][1] / px):.1f}% below the "
                                  f"price ({LOW_GAP_PCT:g}% needed)"))
    else:
        highs = swing_points(c, high=True)
        facts["swing_level"] = round(highs[-1][1], 2) if highs else None
        if len(highs) < 2:
            fails.append(_fail(3, f"trend: {len(highs)} swing high{'s' if len(highs) != 1 else ''} in the last {SWING_WINDOW} closes, 2 needed"))
        elif highs[-1][1] >= highs[-2][1]:
            fails.append(_fail(3, f"trend: latest swing high {highs[-1][1]:.2f} is not below the one before ({highs[-2][1]:.2f})"))
        tol = CLOSE_AVG_PCT / 100
        lo50, hi50 = s50 * (1 + CALL_BAND[0] / 100), s50 * (1 + CALL_BAND[1] / 100)
        if px >= s200:
            fails.append(_fail(3, f"trend: close {px:.2f} is not below the 200-day average {s200:.2f}",
                               near=f"a close below {s200:.2f}" if px <= s200 * (1 + tol) else None))
        if px <= s20:
            fails.append(_fail(3, f"trend: close {px:.2f} is not above the 20-day average {s20:.2f}",
                               near=f"a close above {s20:.2f}" if px >= s20 * (1 - tol) else None))
        if px < lo50:
            fails.append(_fail(3, f"trend: close {px:.2f} is more than {-CALL_BAND[0]:g}% below the 50-day average {s50:.2f}",
                               near=f"a close above {lo50:.2f}" if px >= lo50 * (1 - tol) else None))
        elif px > hi50:
            fails.append(_fail(3, f"trend: close {px:.2f} is more than {CALL_BAND[1]:g}% above the 50-day average {s50:.2f}",
                               near=f"a close below {hi50:.2f}" if px <= hi50 * (1 + tol) else None))
    return fails, facts


def earnings_check(nxt: str | None, basis: str | None, expiries: list[str], horizon: str) -> tuple[dict | None, list[str]]:
    """Check 2 → (failure or None, the expiries that end before the report). A fund has no
    report. An unknown date is missing information (CHECK), never a pass."""
    basis = basis or ""
    if basis.startswith("fund"):
        return None, expiries
    if nxt is None:
        return _fail(2, f"earnings date not known ({basis or 'no answer'})", missing=True), expiries
    before = [e for e in expiries if e < str(nxt)[:10]]
    if expiries and not before:
        return _fail(2, f"earnings {str(nxt)[:10]} fall on or before the {min(expiries)} expiry"), []
    if not expiries and str(nxt)[:10] <= horizon:
        return _fail(2, f"earnings {str(nxt)[:10]} fall inside the next 14 days, before any usable expiry"), []
    return None, before


def beyond(chains: dict[str, dict[float, dict]], side: str, level: float | None, expiries: list[str]) -> dict:
    """The quoted strikes past the swing level, in the expiries that end before earnings. The
    strike is never moved closer to make a row pass."""
    if level is None:
        return {}
    return {e: {k: q for k, q in legs.items() if (k < level if side == "P" else k > level)}
            for e, legs in chains.items() if e in expiries}


def decide(fails: list[dict], *, live: bool, passed_row: dict | None) -> tuple[str, str, int | None]:
    """→ (result, reason, failed check). The first failure names the row. One small miss is
    CLOSE; missing information is CHECK; a pass is READY only on this session's IBKR quotes."""
    fails = sorted(fails, key=lambda f: f["check"])
    if not fails:
        if live and passed_row and passed_row.get("quote_source") == "IBKR":
            return READY, "passes all six checks on quotes read in this session", None
        if passed_row and passed_row.get("quote_source") != "IBKR":
            return CHECK, f"{STORED_PASS}, on Yahoo end-of-day quotes: needs an IBKR quote from the session", None
        return CHECK, f"{STORED_PASS}: needs a quote from the session", None
    first = fails[0]
    if any(f["missing"] for f in fails) and not [f for f in fails if not f["missing"]]:
        return CHECK, first["why"], first["check"]
    if len(fails) == 1 and first["near"]:
        return CLOSE, f"check {first['check']} {first['why']}; READY needs {first['near']}", first["check"]
    return NO, f"check {first['check']} {first['why']}", first["check"]


def min_credit(required_share: float, width: float, rule: dict) -> float:
    """The smallest credit the price rule accepts on this pair: the larger of its three floors."""
    return round(max(float(required_share) * width, float(rule["min_credit_share"]) * width, float(rule["min_credit_usd"])), 2)


# ── one name, one side ────────────────────────────────────────────────────


def judge(sym: str, side: str, *, bars, settled: date | None, quotes: list[dict] | None, quote_error: str | None,
          earnings: tuple[str | None, str | None], rule: dict, fx: float, live: bool, quote_time: str | None = None) -> dict:
    """One row. `bars`: daily bars (in a live run the live price is the last bar). `quotes`:
    store-shaped rows, read live or stored. Pure: every read is done by the caller."""
    from . import spread_candidates as C
    row: dict[str, Any] = {"symbol": sym, "side": side, "result": NO, "reason": "", "failed_check": None, "price_now": None,
                           "swing_level": None, "short_strike": None, "long_strike": None, "expiry": None, "credit_now": None,
                           "min_credit": None, "max_loss_gbp": None, "take_profit": None, "exit": None,
                           "earnings_date": earnings[0], "earnings_basis": earnings[1],
                           "quote_time": quote_time if live else None, "quote_source": None, "quotes": "this session" if live else "stored closing quotes"}

    def done(fails: list[dict], passed: dict | None = None) -> dict:
        row["result"], row["reason"], row["failed_check"] = decide(fails, live=live, passed_row=passed)
        row["checks_1_to_5"] = not [f for f in fails if f["check"] <= 5]
        return row

    n = 0 if bars is None else len(bars)
    if n < MIN_CLOSES:
        return done([_fail(1, f"data: {n} daily closes stored, {MIN_CLOSES} needed")])
    last = str(bars.index[-1])[:10]
    if settled is not None and last < settled.isoformat():
        return done([_fail(1, f"data: the last close is {last}, before the last session {settled}")])
    c = bars["close"].to_numpy(float)
    fails, facts = chart_checks(c, side)
    row.update(price_now=facts["price"], swing_level=facts["swing_level"])
    word = "below" if side == "P" else "above"
    if row["swing_level"] is not None:
        row["exit"] = f"a daily close {word} {row['swing_level']:g}"

    cap, chains = (None, {}) if not quotes else C.latest_put_chains(quotes, side)
    as_of = settled.isoformat() if settled else last
    if cap is not None and settled is not None and cap < settled.isoformat():
        quote_error, chains = f"the option chain was last captured {cap}, before the last session {settled}", {}
    expiries = sorted(e for e in chains if C.MIN_DTE <= (date.fromisoformat(e) - date.fromisoformat(cap or as_of)).days <= C.MAX_DTE)
    horizon = date.fromordinal(date.fromisoformat(as_of).toordinal() + C.MIN_DTE).isoformat()
    e_fail, usable = earnings_check(earnings[0], earnings[1], expiries, horizon)
    if e_fail:
        fails.append(e_fail)

    hard = [f for f in fails if not f["missing"] and not f["near"]]
    if hard or len([f for f in fails if f["near"]]) > 1:
        return done(fails)                      # NO already: the price rule would not change the row
    if not chains or not expiries:
        why = quote_error or ("no option chain stored" if not quotes else
                              f"no {'put' if side == 'P' else 'call'} quoted on both sides" if not chains
                              else f"no expiry {C.MIN_DTE} to {C.MAX_DTE} days out is held")
        return done(fails + [_fail(6, f"quote missing: {why}", missing=True)])
    if e_fail:
        return done(fails)                      # earnings date unknown: CHECK, with the quotes there
    past = beyond(chains, side, row["swing_level"], usable)
    if not any(len(v) >= 2 for v in past.values()):
        return done(fails + [_fail(5, f"strike: no two quoted strikes {word} the swing level {row['swing_level']:g} "
                                      f"in an expiry before earnings")])
    h, l = bars["high"].to_numpy(float), bars["low"].to_numpy(float)
    passing, near, _skipped = C.best_spreads(c, h, l, bars.index, past, date.fromisoformat(cap), rule, fx, side)
    if passing:
        p = passing[0]
        p.pop("_loss", None)
        row.update(short_strike=p["short_strike"], long_strike=p["long_strike"], expiry=p["expiry"], credit_now=p["credit_mid"],
                   credit_natural=p["credit_natural"], min_credit=min_credit(p["required_share_of_width"], p["width"], rule),
                   max_loss_gbp=p["max_loss_gbp"], take_profit=round(p["credit_mid"] / 2, 2), quote_source=p["quote_source"],
                   credit_over_avg_loss=p["margin_over_breakeven"])
        return done(fails, p)
    if near:
        width = abs(near["short_strike"] - near["long_strike"])
        need = min_credit(near["required_share_of_width"], width, rule)
        have = round(float(near["credit_share_of_width"]) * width, 2)
        row.update(short_strike=near["short_strike"], long_strike=near["long_strike"], expiry=near["expiry"], credit_now=have,
                   min_credit=need, credit_over_avg_loss=near.get("margin_over_breakeven"))
        pair = f"{near['short_strike']:g}/{near['long_strike']:g} {near['expiry']}"
        if have >= need:                        # the credit is enough: the rule failed the pair on something a credit cannot fix
            return done(fails + [_fail(6, f"price: {pair} fails the price rule: {'; '.join(str(x) for x in near.get('why') or ['no reason given'])[:160]}")])
        return done(fails + [_fail(6, f"price: credit {have:.2f} on {pair}, the rule needs {need:.2f}",
                                   near=f"a credit of {need:.2f}" if have >= CLOSE_CREDIT * need else None)])
    return done(fails + [_fail(6, f"price: no pair with a short strike {word} {row['swing_level']:g} pays a credit the rule can judge")])


# ── names ─────────────────────────────────────────────────────────────────


def screen_names(value, today: date) -> tuple[list[str], str]:
    """settings `ibkr_screen_names`: a list, or {"names": [...], "updated": "YYYY-MM-DD"}.
    TradePro cannot run the owner's IBKR screens (they sit under his live login)."""
    import re
    names = value.get("names") if isinstance(value, dict) else value
    names = list(dict.fromkeys(str(x).strip().upper() for x in (names or [])
                               if re.fullmatch(r"[A-Za-z][A-Za-z0-9.\-]{0,9}", str(x).strip())))
    if not names:
        return [], f"IBKR screen names: none stored (settings {SCREEN_KEY}); the list carries on without them"
    upd = str(value.get("updated") or "")[:10] if isinstance(value, dict) else ""
    try:
        age = (today - date.fromisoformat(upd)).days
    except ValueError:
        return names, f"IBKR screen names: {len(names)} stored, with no date: they may be old"
    return names, (f"IBKR screen names: {len(names)} stored on {upd}" + (f", {age} days old" if age > SCREEN_OLD_DAYS else ""))


def name_order(owner: list[str], scan: list[str], screens: list[str]) -> list[tuple[str, str]]:
    out, seen = [], set()
    for group, src in ((owner, "your lists"), (scan, "spread scan"), (screens, "IBKR screens")):
        for s in group:
            if s not in seen:
                seen.add(s)
                out.append((s, src))
    return out


def sort_rows(rows: list[dict]) -> list[dict]:
    """READY first, then by credit ÷ average historical loss."""
    return sorted(rows, key=lambda r: (ORDER[r["result"]], 0 if STORED_PASS in r["reason"] else 1,
                                       -(r.get("credit_over_avg_loss") or 0), r["symbol"], r["side"]))


def priority_names(art: dict | None) -> list[str]:
    """Names the live run reads first: READY, CLOSE and stored passes."""
    out: list[str] = []
    for r in (art or {}).get("rows") or []:
        if (r.get("result") in (READY, CLOSE) or STORED_PASS in str(r.get("reason"))) and r["symbol"] not in out:
            out.append(r["symbol"])
    return out


# ── the record: READY and CLOSE rows, graded at expiry ────────────────────


def record_rows(art: dict, price_only: list[dict] | None = None) -> list[dict]:
    """What is stored each run: every READY and CLOSE row, every stored pass, and (for the
    comparison at the review) the scan's spreads that pass on price alone."""
    day = str(art.get("session") or art.get("as_of_utc"))[:10]
    out = []
    for r in art.get("rows") or []:
        kind = r["result"] if r["result"] in (READY, CLOSE) else "STORED_PASS" if STORED_PASS in r["reason"] else None
        if kind and r.get("short_strike") is not None:
            out.append({"date": day, "symbol": r["symbol"], "side": r["side"], "kind": kind, "expiry": r["expiry"],
                        "short_strike": r["short_strike"], "long_strike": r["long_strike"], "credit": r["credit_now"],
                        "price": r["price_now"], "swing_level": r["swing_level"], "live": art.get("mode") == "live"})
    mine = {(r["symbol"], r["side"]) for r in out}
    for c in price_only or []:
        if (c["symbol"], c.get("side", "P")) not in mine:
            out.append({"date": day, "symbol": c["symbol"], "side": c.get("side", "P"), "kind": "PRICE_ONLY", "expiry": c["expiry"],
                        "short_strike": c["short_strike"], "long_strike": c["long_strike"], "credit": c["credit_mid"],
                        "price": c.get("spot"), "swing_level": None, "live": art.get("mode") == "live"})
    return out


def merge_record(old: list[dict], new: list[dict]) -> list[dict]:
    """One row per (date, symbol, side, kind); a later run of the same day replaces it."""
    key = lambda r: (r["date"], r["symbol"], r["side"], r["kind"])  # noqa: E731
    by = {key(r): r for r in old}
    for r in new:
        by[key(r)] = {**r, **{k: v for k, v in by.get(key(r), {}).items() if k.startswith("graded")}}
    return sorted(by.values(), key=lambda r: (r["date"], r["symbol"], r["side"], r["kind"]))[-RECORD_KEEP:]


def grade(record: list[dict], close_on: Callable[[str, str], float | None], settled: str) -> int:
    """Hold to expiry: credit minus what the spread is worth at the expiry close. Mutates rows
    whose expiry has settled; → how many were graded now."""
    n = 0
    for r in record:
        if r.get("graded") is not None or not r.get("expiry") or r["expiry"] > settled or r.get("credit") is None:
            continue
        px = close_on(r["symbol"], r["expiry"])
        if px is None:
            continue
        width = abs(float(r["short_strike"]) - float(r["long_strike"]))
        worth = min(width, max(0.0, (float(r["short_strike"]) - px) if r["side"] == "P" else (px - float(r["short_strike"]))))
        r.update(graded=round(float(r["credit"]) - worth, 2), graded_close=round(px, 2), graded_win=bool(float(r["credit"]) - worth > 0))
        n += 1
    return n


def record_summary(record: list[dict]) -> dict:
    out: dict[str, dict] = {}
    for r in record:
        s = out.setdefault(r["kind"], {"stored": 0, "graded": 0, "wins": 0, "sum_per_share": 0.0})
        s["stored"] += 1
        if r.get("graded") is not None:
            s["graded"] += 1
            s["wins"] += 1 if r["graded_win"] else 0
            s["sum_per_share"] = round(s["sum_per_share"] + r["graded"], 2)
    return out


# ── the build ─────────────────────────────────────────────────────────────


def build(base: str, token: str, *, live: dict | None = None, now: datetime | None = None, workers: int = 8,
          only: list[str] | None = None) -> dict[str, Any]:
    """The artifact. `live` = {"session", "rows": {sym: store-shaped rows read this session},
    "spots": {sym: price}, "times": {sym: iso}} from the live spread run; names it did not read
    are judged on stored quotes and cannot be READY. A source that is down is named in
    `sources` and the list is still built."""
    from concurrent.futures import ThreadPoolExecutor

    from . import desk_verdict as D
    from . import income_spreads as I
    from . import spread_candidates as C
    from . import spread_check as SC
    from .cli.swing_candidates import ETFS as _ETFS
    from .daily_bars import load_bars
    from .sector_rs import sector_etf_for

    now = now or datetime.now(timezone.utc)
    sources: dict[str, str] = {}
    settled = I.last_settled_session()
    live = live or None
    session = (live or {}).get("session")

    def source(name: str, fn, default):
        try:
            v = fn()
            sources.setdefault(name, "ok")
            return v
        except Exception as exc:  # noqa: BLE001 — a source that is down is named; the list still publishes
            sources[name] = f"DOWN: {str(exc)[:120]}"
            return default

    lists, note = D.read_lists(base, token)
    sources["owner lists (settings desk_verdict_lists)"] = "ok" if lists else f"DOWN: {note}" if lists is None else str(note)
    owner = list(D.candidates_from(lists or []))
    scan_names = source("spread scan names", lambda: C.universe()[0], [])
    screens, screen_note = source("IBKR screen names", lambda: screen_names(I._kv_get(base, token, SCREEN_KEY), now.date()), ([], "not read"))
    sources["IBKR screen names"] = screen_note if sources.get("IBKR screen names", "ok") == "ok" else sources["IBKR screen names"]
    names = name_order(owner, scan_names, screens)
    if only:
        names = [(s, src) for s, src in names if s in only] + [(s, "asked for") for s in only if s not in {n for n, _ in names}]

    def _rule():
        import json as _json
        raw = I._kv_get(base, token, "spread_rule") or {}
        return SC.rule_from_kv(_json.loads(raw) if isinstance(raw, str) else raw)[0]
    rule = source("price rule (settings spread_rule)", _rule, None) or SC.rule_from_kv({})[0]
    s = source("settings", lambda: I.settings(base, token), None) or dict(I.DEFAULTS)
    fx = source("GBP/USD rate", lambda: I._fx_gbp_per_usd(base, token, s)[0], float(I.DEFAULTS["fx_gbp_per_usd_fallback"]))

    def _desk():
        import requests
        r = requests.get(f"{base.rstrip('/')}/api/today-setups/desk_verdicts/latest", timeout=30,
                         headers={"Authorization": f"Bearer {token}"} if token else {})
        r.raise_for_status()
        return {str(x.get("symbol")).upper(): x for x in ((r.json().get("artifact") or {}).get("rows") or [])}
    desk = source("desk verdicts", _desk, {})
    funds = set(_ETFS) | set(I.DEFAULTS.get("index_symbols") or [])
    down = {"bars": 0, "quotes": 0, "earnings": 0}

    def one(item: tuple[str, str]) -> list[dict]:
        sym, src = item
        is_live = bool(live and sym in (live.get("rows") or {}))
        try:
            bars = load_bars(sym, "1d", lookback_days=365 * 12, fetched_by=ARTIFACT_UNIVERSE)   # the price rule's own record
        except Exception:  # noqa: BLE001
            bars, down["bars"] = None, down["bars"] + 1
        if is_live and bars is not None and len(bars):
            from .spread_candidates_live import with_live_bar
            bars = with_live_bar(bars, live["spots"][sym], session)
        q_err, quotes = None, None
        if is_live:
            quotes = live["rows"][sym]
        else:
            try:
                quotes = C._quotes(base, token, sym)
            except Exception as exc:  # noqa: BLE001
                q_err, down["quotes"] = f"the quote store did not answer ({str(exc)[:60]})", down["quotes"] + 1
        if sym in funds:
            earn = (None, "fund: no earnings report")
        else:
            earn = I._earnings(base, token, sym, None, s)
            if "unreachable" in str(earn[1]):
                down["earnings"] += 1
        d = desk.get(sym)
        try:
            etf = sector_etf_for(sym)[0]
        except Exception:  # noqa: BLE001
            etf = None
        out = []
        for side in "PC":
            try:
                row = judge(sym, side, bars=bars, settled=date.fromisoformat(session) if is_live else settled, quotes=quotes,
                            quote_error=q_err, earnings=earn, rule=rule, fx=fx, live=is_live,
                            quote_time=(live or {}).get("times", {}).get(sym))
            except Exception as exc:  # noqa: BLE001 — one name's failure is a row, never a missing name
                row = {"symbol": sym, "side": side, "result": CHECK, "reason": f"not judged: {type(exc).__name__}: {str(exc)[:120]}",
                       "failed_check": None, "checks_1_to_5": False}
            row.update(list=src, sector=etf, desk_verdict=(f"{d.get('verdict')}: {str(d.get('reason'))[:140]}" if d else None))
            out.append(row)
        return out

    with ThreadPoolExecutor(max_workers=workers) as ex:
        rows = sort_rows([r for pair in ex.map(one, names) for r in pair])
    for k, n in down.items():
        sources[{"bars": "daily bars", "quotes": "option quote store", "earnings": "earnings store"}[k]] = (
            "ok" if not n else f"DOWN for {n} of {len(names)} names")
    in_session = bool(live)
    counts = {res: sum(1 for r in rows if r["result"] == res) for res in ORDER}
    by_check: dict[str, dict[str, int]] = {"P": {}, "C": {}}
    for r in rows:
        if r["result"] == NO and r.get("failed_check"):
            k = f"{r['failed_check']} {CHECKS[r['failed_check']]}"
            by_check[r["side"]][k] = by_check[r["side"]].get(k, 0) + 1
    stored = sum(1 for r in rows if STORED_PASS in r["reason"])
    stamp = now.isoformat(timespec="seconds")
    return {"strategy": ARTIFACT_UNIVERSE, "version": VERSION, "label": LABEL, "as_of_utc": stamp,
            "mode": "live" if in_session else "nightly", "session": session or (settled.isoformat() if settled else None),
            "headline": (f"{counts[READY]} READY, {counts[CLOSE]} CLOSE, {counts[CHECK]} CHECK ({stored} pass on last night's prices), "
                         f"{counts[NO]} NO on {len(names)} names" + ("" if in_session else ". Outside US hours nothing can be READY")),
            "note": "Checks 3 to 5 are the owner's chart rules and have not been tested. Check 6 is the existing price rule, unchanged.",
            "names": {"total": len(names), "your_lists": len(owner), "spread_scan": len(scan_names), "ibkr_screens": len(screens),
                      "read_live": len((live or {}).get("rows") or {})},
            "counts": counts, "no_by_check": by_check,
            "pass_checks_1_to_5": {"puts": sum(1 for r in rows if r["side"] == "P" and r.get("checks_1_to_5")),
                                   "calls": sum(1 for r in rows if r["side"] == "C" and r.get("checks_1_to_5")),
                                   "note": "rows with no failure in checks 1 to 5; an unknown earnings date and a small trend miss are failures here"},
            "sources": sources, "rows": rows, "placed_orders": 0}
