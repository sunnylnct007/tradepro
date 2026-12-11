"""Floors for short puts that carry an earnings report (owner addendum F, 10 Dec 2026).

For every live short put whose life contains the stock's next earnings report:
the cost of buying a lower put of the same expiry (turning it into a put
spread), at two or three strikes, with the loss before and after at a −20% and
a −35% gap, the cost per dollar of loss removed, and what closing the put
outright costs instead.

Lists and numbers only. Places nothing; the live account is read-only.

Owner-delegated choices (10 Dec 2026): the cost per dollar of loss removed is
shown; "close the put outright" is a row of its own; inside the last 10
sessions before the report the row reads "do it today" and does not wait for a
green close.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Callable

import numpy as np

STRATEGY = "put_floors"
ARTIFACT_UNIVERSE = "put_floors"
GAPS = (0.20, 0.35)                    # earnings-gap scenarios, as a fall from the last close
PCT_BELOW_SHORT = 0.15                 # choice (b)
MAX_COST_SHARE_OF_PREMIUM = 0.25       # choice (c)
SUPPORT_SESSIONS = 60                  # choice (a): the lowest close of the last 60 sessions
DEADLINE_SESSIONS = 10
WINDOW_LOW = 0.55                      # chain window: from 55% of the short strike up to it
FUNDS = frozenset({"SPY", "QQQ", "IWM", "DIA", "SMH", "XLK", "XLE", "XLF", "XLV", "XLI", "XLY", "XLP", "XLU",
                   "IGV", "GLD", "TLT", "XSP", "EEM", "HYG", "KRE", "GDX", "SLV"})


def _two_sided(q: dict) -> bool:
    b, a = q.get("bid"), q.get("ask")
    try:
        return float(a) > 0 and float(a) >= float(b) >= 0      # false for None-as-error below and for NaN
    except (TypeError, ValueError):
        return False


def _pnl(spot: float, strike: float, premium: float, floor: float | None = None, cost: float = 0.0) -> float:
    """Per share at expiry: the short put, less a long put at `floor` bought for `cost`."""
    back = max(floor - spot, 0.0) if floor is not None else 0.0
    return premium - cost - max(strike - spot, 0.0) + back


def sessions_until(today: date, day: date) -> int:
    return int(np.busday_count(today, day)) if day > today else 0


def timing(*, green: bool | None, earnings_on: date | None, today: date) -> dict:
    left = sessions_until(today, earnings_on) if earnings_on else None
    deadline = left is not None and left <= DEADLINE_SESSIONS
    if deadline:
        status, why = "do it today", f"{left} sessions to the report: inside the last {DEADLINE_SESSIONS}, do not wait for a green close"
    elif green:
        status, why = "ready", "green close (the owner's rule 3: buy protection on an up day)"
    elif green is None:
        status, why = "not known", "no prior close to tell a green day from a red one"
    else:
        status, why = "wait", "red close: the floor is dearer today; wait for a green close"
    return {"status": status, "why": why, "green_close": green, "sessions_to_earnings": left, "deadline": deadline}


def floors_for(put: dict, legs: list[dict], *, close: float, support: float | None) -> dict:
    """Floor choices for one short put from same-expiry put quotes.

    `put`: strike, qty (contracts, sign ignored), premium_received (per share).
    `legs`: {strike, bid, ask[, open_interest]} for the put's own expiry.
    Costs are at the ASK (what a buyer pays); the mid is shown beside it.
    """
    k, n = float(put["strike"]), abs(int(put.get("qty") or 1))
    prem = float(put.get("premium_received") or 0.0)
    mult = 100 * n
    book = {float(q["strike"]): q for q in legs if _two_sided(q)}
    below = sorted(s for s in book if s < k)
    scen = [round(close * (1 - g), 2) for g in GAPS]
    before = {f"-{int(g * 100)}%": round(_pnl(s, k, prem) * mult) for g, s in zip(GAPS, scen)}
    out: dict[str, Any] = {
        "max_loss_before_usd": round((k - prem) * mult), "scenario_prices": dict(zip(before, scen)),
        "pnl_before_usd": before, "choices": [], "close_outright": None, "notes": []}
    if not prem:
        out["notes"].append("premium received is not on record: costs are shown, the share of premium is not")

    picks: list[tuple[float, str]] = []
    if support is not None:
        s = [x for x in below if x <= support]
        if s:
            picks.append((s[-1], f"(a) at or under the {SUPPORT_SESSIONS}-session low {support:.2f}"))
        else:
            out["notes"].append(f"(a) no quoted strike at or under the {SUPPORT_SESSIONS}-session low {support:.2f}")
    if below:
        target = k * (1 - PCT_BELOW_SHORT)
        picks.append((min(below, key=lambda x: abs(x - target)), f"(b) about {int(PCT_BELOW_SHORT * 100)}% under the short strike"))
    if prem:
        cheap = [x for x in below if float(book[x]["ask"]) <= MAX_COST_SHARE_OF_PREMIUM * prem]
        if cheap:
            picks.append((cheap[-1], f"(c) the highest strike costing at most {int(MAX_COST_SHARE_OF_PREMIUM * 100)}% of the premium"))
        else:
            out["notes"].append(f"(c) no quoted strike costs {int(MAX_COST_SHARE_OF_PREMIUM * 100)}% of the premium or less")
    if not below:
        out["notes"].append("no two-sided put quote under the short strike at this expiry")

    merged: dict[float, list[str]] = {}
    for strike, label in picks:
        merged.setdefault(strike, []).append(label)
    for f in sorted(merged, reverse=True):
        q = book[f]
        ask, bid = float(q["ask"]), float(q["bid"])
        after = {f"-{int(g * 100)}%": round(_pnl(s, k, prem, f, ask) * mult) for g, s in zip(GAPS, scen)}
        removed = after[f"-{int(GAPS[-1] * 100)}%"] - before[f"-{int(GAPS[-1] * 100)}%"]
        out["choices"].append({
            "floor_strike": f, "why_this_strike": "; ".join(merged[f]),
            "cost_ask": round(ask, 2), "cost_mid": round((ask + bid) / 2, 2), "cost_usd": round(ask * mult),
            "cost_share_of_premium": round(ask / prem, 3) if prem else None,
            "bid_ask_width_share_of_mid": round((ask - bid) / ((ask + bid) / 2), 2) if ask + bid > 0 else None,
            "open_interest": q.get("open_interest"),
            "max_loss_after_usd": round((k - f - prem + ask) * mult),
            "pnl_after_usd": after,
            "loss_removed_at_-35%_usd": removed,
            "cost_per_usd_of_loss_removed": round(ask * mult / removed, 3) if removed > 0 else None,
            "note": None if removed > 0 else "this floor is below the −35% price: it removes nothing in either scenario"})
    own = book.get(k)
    if own:
        ask = float(own["ask"])
        out["close_outright"] = {
            "buy_back_ask": round(ask, 2), "cost_usd": round(ask * mult),
            "realised_pnl_usd": round((prem - ask) * mult) if prem else None,
            "note": "closing removes the whole risk and the whole remaining premium; compare with the floors above"}
    else:
        out["notes"].append("the short put's own quote was not read: no close-outright row")
    return out


import threading

#: IBKR serves one session: its reads go one at a time, whatever the caller's
#: threads. After DARK_AFTER session failures in a row the rest of the run goes
#: straight to the fallback, with the reason on every row — a dark session
#: costs 25–45 seconds a read, and fifteen of those is the job's time limit.
_IBKR_LOCK = threading.Lock()
DARK_AFTER = 2
_dark = {"fails": 0, "reason": None}


def reset_chain_state() -> None:
    _dark.update(fails=0, reason=None)


def read_chain(sym: str, dte: int, right: str, lo: float, hi: float, *, ibkr=None, yahoo=None
               ) -> tuple[list[dict], str | None, str | None]:
    """Quotes for one side near `dte`, strikes from `lo` to `hi` (fractions of
    the last close) → (legs, why nothing, source). IBKR first; Yahoo only when
    IBKR serves nothing, and then named with IBKR's reason."""
    from .cli import option_chain_capture as _c
    ibkr, yahoo = ibkr or _c.capture_symbol_ibkr, yahoo or _c.capture_symbol
    with _IBKR_LOCK:
        if _dark["fails"] >= DARK_AFTER:
            got, reason = [], f"not asked: IBKR was dark on the last {DARK_AFTER} reads of this run ({_dark['reason']})"
        else:
            got, why = ibkr(sym, target_dte=max(dte, 1), rights=right, prefer_monthly=False,
                            wait=lambda s: None, window={right: (lo, hi)}, min_two_sided=2)
            reason = str(why.get(right) or "no reason given")[:160]
            if got:
                _dark.update(fails=0, reason=None)
            elif _c.session_down(reason):
                _dark.update(fails=_dark["fails"] + 1, reason=reason[:80])
    if got:
        return got, None, "IBKR"
    try:
        y, status = yahoo(sym, target_dte=max(dte, 1), rights=right)
    except Exception as exc:  # noqa: BLE001
        y, status = [], str(exc)[:80]
    if y:
        return y, None, f"YAHOO fallback, delayed quotes (IBKR: {reason})"
    return [], f"IBKR: {reason}; Yahoo: {status}", None


# ── the scan ───────────────────────────────────────────────────────────────

def scan(base: str, token: str, *, rows: list[dict] | None = None, chain: Callable | None = None,
         bars: Callable | None = None, events: Callable | None = None, today: date | None = None) -> dict:
    """Every live short put with an earnings report inside its life → floor
    choices. `rows`, `chain`, `bars`, `events` are injectable for tests."""
    import requests
    today = today or date.today()
    hdr = {"Authorization": f"Bearer {token}"} if token else {}
    book_as_of = None
    if rows is None:
        art = (requests.get(f"{base.rstrip('/')}/api/today-setups/live-book-risk/latest", headers=hdr, timeout=30).json()
               or {}).get("artifact") or {}
        rows, book_as_of = (art.get("put_book") or {}).get("rows") or [], art.get("report_date")
    if events is None:
        from .events import window_for_contract

        def events(sym, expiry):
            return window_for_contract(sym, expiry, api_base=base, include_market=False)
    if bars is None:
        from .daily_bars import load_bars

        def bars(sym):
            return load_bars(sym, "1d", lookback_days=200, fetched_by=STRATEGY)
    if chain is None:
        reset_chain_state()

        def chain(sym, dte, lo, hi):
            return read_chain(sym, dte, "P", lo, hi)

    out_rows, skipped = [], {"no_earnings_inside": 0, "fund": 0, "already_a_spread": 0, "earnings_not_checked": []}
    for r in rows:
        sym, expiry = str(r.get("symbol") or "").upper(), str(r.get("expiry") or "")[:10]
        if sym in FUNDS:
            skipped["fund"] += 1
            continue
        try:
            w = events(sym, expiry)
        except Exception as exc:  # noqa: BLE001 — a failed check is named, never read as "no earnings"
            skipped["earnings_not_checked"].append(f"{sym} {expiry}: {str(exc)[:80]}")
            continue
        earn = sorted((e for e in w.events if e.kind == "earnings" and e.on >= today), key=lambda e: e.on)
        if not earn:
            if not w.verified:
                skipped["earnings_not_checked"].append(f"{sym} {expiry}: {'; '.join(w.gaps)}")
            else:
                skipped["no_earnings_inside"] += 1
            continue
        e0 = earn[0]
        row: dict[str, Any] = {
            "symbol": sym, "contract": r.get("contract"), "expiry": expiry, "strike": r.get("strike"),
            "qty": r.get("qty"), "dte": r.get("dte"), "premium_received": r.get("premium_received"),
            "earnings": {"on": e0.on.isoformat(), "estimated": bool(getattr(e0, "estimated", False)),
                         "source": e0.source,
                         "confidence": ("ESTIMATE: 13 weeks after the last report; the company has not set a date"
                                        if getattr(e0, "estimated", False) else "date from the earnings calendar; may still move")}}
        if str(r.get("structure") or "") == "credit_spread" and r.get("long_strike"):
            skipped["already_a_spread"] += 1
            row["already_floored_at"] = r.get("long_strike")
            row["status"] = "already a put spread: the long leg is the floor"
            out_rows.append(row)
            continue
        df = bars(sym)
        if df is None or len(df) < 2:
            row["status"] = "NOT PRICED: no daily bars for this name"
            out_rows.append(row)
            continue
        c = df["close"].astype(float)
        close, prior = float(c.iloc[-1]), float(c.iloc[-2])
        support = float(c.iloc[-SUPPORT_SESSIONS:].min()) if len(c) >= SUPPORT_SESSIONS else None
        row["close"], row["close_as_of"] = round(close, 2), str(df.index[-1])[:10]
        row["timing"] = timing(green=close > prior, earnings_on=e0.on, today=today)
        k = float(r["strike"])
        legs, why, source = chain(sym, int(r.get("dte") or (date.fromisoformat(expiry) - today).days),
                                  round(k * WINDOW_LOW / close - 1, 4), round(k / close - 1 + 0.02, 4))
        row["quote_source"] = source
        legs = [{**q, "open_interest": q.get("openInterest", q.get("open_interest"))} for q in legs
                if str(q.get("expiry"))[:10] == expiry]
        if not legs:
            row["status"] = f"NOT PRICED: no put quotes for {expiry}" + (f" ({why})" if why else "")
            out_rows.append(row)
            continue
        row.update(floors_for({"strike": k, "qty": r.get("qty"), "premium_received": r.get("premium_received")},
                              legs, close=close, support=support))
        row["status"] = "priced" if row["choices"] else "NOT PRICED: no floor strike quoted"
        out_rows.append(row)
    order = {"do it today": 0, "ready": 1, "wait": 2}
    out_rows.sort(key=lambda x: (order.get((x.get("timing") or {}).get("status"), 3), (x.get("earnings") or {}).get("on") or ""))
    return {
        "strategy": STRATEGY, "version": "PUT_FLOORS_V1",
        "as_of_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "live_book_as_of": book_as_of, "puts_read": len(rows), "rows": out_rows, "not_listed": skipped,
        "how_to_read": {
            "what": "Buying a lower put of the same expiry caps the loss of a short put before an earnings report.",
            "cost": "at the ask, with the mid beside it; quotes read after the close are wider than in the session",
            "quote_source": "IBKR where it serves the chain; Yahoo (delayed) only when it does not, named on the row with IBKR's reason",
            "scenarios": f"profit or loss at expiry if the stock is {int(GAPS[0] * 100)}% or {int(GAPS[1] * 100)}% under its last close",
            "cost_per_usd_of_loss_removed": "the floor's cost over the loss it removes at −35%; lower is better",
            "timing": f"'ready' on a green close; 'do it today' from {DEADLINE_SESSIONS} sessions before the report",
            "earnings": "an ESTIMATE is 13 weeks after the last report, used when the calendar holds no date yet",
            "support": f"the lowest close of the last {SUPPORT_SESSIONS} sessions; support levels showed no edge in our own test and this is a reference point only"},
        "placed_orders": 0}
