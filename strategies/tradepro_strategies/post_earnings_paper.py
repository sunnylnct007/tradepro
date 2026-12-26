"""Post-earnings puts on PAPER for the January 2027 season: the parts that decide.

The entry rule is unchanged and stays in `signals/post_earnings_put.py`. This
module holds the three things the restart added, as pure functions so they can
be tested without a network:

  1. FRESH BARS. The forward record of 30 Aug to 4 Dec was published late: the
     job ran at 20:45 UTC and the daily bars load at 21:30 London, so 52 of 55
     signals were calculated from the previous session's close
     (POST_EARNINGS_PUTS_FORWARD_V1_RESULT.md). A run now names the session it
     expects and refuses to publish from older bars.
  2. ONE NEW TRADE PER SECTOR PER DAY. 46 of the 55 forward trades were entered
     between 3 and 9 November.
  3. BOTH VERSIONS. The single put, and the same put with a bought put about
     10% below it (POST_EARNINGS_PUT_SPREADS_GATES_V1.md).

No orders are placed. A paper trade is a row in strategy_candidate_log under
the strategy name below.
"""
from __future__ import annotations

import datetime as _dt

PAPER_STRATEGY = "post_earnings_puts_paper"
WING = 0.10                  # bought strike this far below the sold strike
WING_NEAR = (0.07, 0.13)     # how far a listed bought strike may sit from that


def expected_session(now_utc: _dt.datetime) -> _dt.date:
    """The US session whose close the run must be reading.

    After 16:00 New York on a trading day that is today; otherwise the last
    trading day before. So a run at 18:30 New York expects today's bar and a
    run before the open expects yesterday's.
    """
    from zoneinfo import ZoneInfo
    from .paper.market_hours import is_us_equity_trading_day
    et = now_utc.astimezone(ZoneInfo("America/New_York"))
    day = et.date()
    if not (is_us_equity_trading_day(now_utc) and et.time() >= _dt.time(16, 0)):
        day -= _dt.timedelta(days=1)
    for _ in range(10):
        probe = _dt.datetime(day.year, day.month, day.day, 17, 0, tzinfo=ZoneInfo("America/New_York"))
        if is_us_equity_trading_day(probe):
            return day
        day -= _dt.timedelta(days=1)
    return day


def bars_are_fresh(last_bar: str | None, expected: _dt.date) -> bool:
    return bool(last_bar) and str(last_bar)[:10] >= expected.isoformat()


def bought_leg(puts: list[dict], sold_strike: float) -> dict | None:
    """The listed put nearest 10% below the sold strike, or None when the chain
    holds nothing 7% to 13% below it."""
    below = [p for p in puts if p.get("strike") is not None and float(p["strike"]) < float(sold_strike)]
    if not below:
        return None
    leg = min(below, key=lambda p: abs(float(p["strike"]) - float(sold_strike) * (1 - WING)))
    gap = 1 - float(leg["strike"]) / float(sold_strike)
    return leg if WING_NEAR[0] <= gap <= WING_NEAR[1] else None


def choose(cands: list[dict], already: set[tuple[str, str]], taken_today: dict[str, str],
           sector_of) -> list[dict]:
    """Mark each candidate as a paper trade or say why not. Returns the trades.

    `already` holds (symbol, report date) pairs that have a paper trade from an
    earlier day. `taken_today` maps a sector to the symbol already taken in it
    today, so a second run on the same day keeps its first choice.

    When several new signals share a sector the least volatile is taken: the
    rule already sizes by volatility, so this is the name it would hold most
    of. A signal passed over stays a signal and may be taken on a later day
    while it is still inside the rule's five sessions.
    """
    taken: list[dict] = []
    held = dict(taken_today)
    order = sorted(cands, key=lambda c: (c.get("annual_vol_pct") is None, c.get("annual_vol_pct") or 0.0, c.get("symbol") or ""))
    for c in order:
        sector = sector_of(c["symbol"])
        c["sector"] = sector
        key = (c["symbol"], str(c.get("report_date")))
        if key in already:
            c["paper"] = {"taken": False, "why": "already a paper trade for this report"}
            continue
        if held.get(sector) not in (None, c["symbol"]):
            c["paper"] = {"taken": False, "why": f"{held[sector]} was taken in the same sector ({sector}) today"}
            continue
        held[sector] = c["symbol"]
        c["paper"] = {"taken": True, "why": "first signal for this report; one new trade a sector a day"}
        taken.append(c)
    return taken


def paper_row(c: dict, session: str) -> dict:
    """One paper trade, both versions, as a strategy_candidate_log row."""
    import json
    sold, bought = c.get("listed_strike"), c.get("bought_strike")
    bid, ask = c.get("bid"), c.get("bought_ask")
    credit = round(float(bid) - float(ask), 2) if bid is not None and ask is not None else None
    detail = {
        "report_date": c.get("report_date"), "report_move_pct": c.get("report_move_pct"),
        "sector": c.get("sector"), "session": session, "spot": c.get("spot"),
        "target_strike": c.get("strike"), "expiry": c.get("expiry"), "dte_actual": c.get("dte_actual"),
        "put": {"strike": sold, "bid": bid, "ask": c.get("ask"),
                "priced": bid is not None and float(bid) > 0},
        "spread": {"sold_strike": sold, "bought_strike": bought, "sold_bid": bid, "bought_ask": ask,
                   "bought_bid": c.get("bought_bid"), "credit_at_bid_ask": credit,
                   "max_loss": round(float(sold) - float(bought) - credit, 2) if credit is not None and sold and bought else None,
                   "priced": credit is not None},
        "pricing_note": c.get("pricing_note"), "spread_note": c.get("spread_note"),
        "size_factor": c.get("size_factor"), "annual_vol_pct": c.get("annual_vol_pct"),
        "orders": "none: paper record only",
    }
    return {"strategy": PAPER_STRATEGY, "symbol": c.get("symbol"), "signalDate": session,
            "spot": c.get("spot"), "strike": sold or c.get("strike"), "targetPrice": None, "stopPrice": None,
            "dte": c.get("dte_actual") or c.get("dte_target"), "annualVolPct": c.get("annual_vol_pct"),
            "sizeFactor": c.get("size_factor"), "collateral": c.get("collateral_actual_usd"),
            "detail": json.dumps(detail)}


# ── GRADING AT EXPIRY (26 Dec 2026) ─────────────────────────────────────────
# The method is Line A of POST_EARNINGS_PUTS_FORWARD_GATES_V1.md, with the
# bought put scored as in POST_EARNINGS_PUT_SPREADS_GATES_V1.md. Pure
# functions: the job hands them closes and quotes.
COMMISSION = 0.01            # $1 a contract, per share, each leg
SPREAD_FRAC = 0.05           # an estimate is sold 5% below and bought 5% above the model price
DTE = 30
DTE_NEAR = (20, 40)
UNITS_TOLERANCE = 0.03       # entry close in the store vs the recorded spot
METHOD = "POST_EARNINGS_PUTS_FORWARD_GATES_V1 Line A; bought put as POST_EARNINGS_PUT_SPREADS_GATES_V1"


def iso_day(x) -> str | None:
    """'20270219' or '2027-02-19...' -> '2027-02-19'."""
    s = str(x or "").strip()
    if len(s) >= 10 and s[4] == "-":
        return s[:10]
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) >= 8 and s[:8].isdigit() else None


def friday_near(day: str) -> str:
    d = _dt.date.fromisoformat(day) + _dt.timedelta(DTE)
    return min((d + _dt.timedelta(k) for k in range(-6, 7) if (d + _dt.timedelta(k)).weekday() == 4),
               key=lambda x: abs((x - d).days)).isoformat()


def pre_drop_vol(closes: list[float], j: int) -> float | None:
    """Annual volatility of the 60 sessions ending five sessions before `j`."""
    import math
    import statistics as st
    end, lo = j - 5, j - 65
    if lo < 1:
        return None
    r = [closes[k] / closes[k - 1] - 1 for k in range(lo, end)]
    sd = st.pstdev(r)
    return sd * math.sqrt(252) if sd > 0 else None


def _usable(q: dict | None, side: str) -> bool:
    try:
        return q is not None and float(q["ask"]) >= float(q["bid"]) and float(q[side]) > 0
    except (KeyError, TypeError, ValueError):
        return False


def history_legs(rows: list[dict], session: str, target: float) -> tuple[dict | None, dict | None]:
    """From an end-of-day put chain for the entry day: the sold put (listed
    expiry nearest 30 days and 20 to 40 days out, strike nearest the target)
    and the bought put about 10% below it on the same expiry."""
    day = _dt.date.fromisoformat(session)
    puts = []
    for r in rows or []:
        try:
            x = iso_day(r["expiration"])
            puts.append({"expiry": x, "strike": float(r["strike"]), "bid": float(r["bid"]), "ask": float(r["ask"]),
                         "days": (_dt.date.fromisoformat(x) - day).days})
        except (KeyError, TypeError, ValueError):
            continue
    puts = [p for p in puts if DTE_NEAR[0] <= p["days"] <= DTE_NEAR[1]]
    if not puts:
        return None, None
    gap = min(abs(p["days"] - DTE) for p in puts)
    puts = [p for p in puts if abs(p["days"] - DTE) == gap]
    sold = min(puts, key=lambda p: abs(p["strike"] - target))
    return sold, bought_leg(puts, sold["strike"])


def grade(detail: dict, closes: list[float], days: list[str], spy_closes: list[float], spy_days: list[str],
          history_rows: list[dict] | None = None, model_price=None) -> dict | None:
    """One paper trade held to expiry, both versions. None while it is open.

    `model_price(spot, strike, years, vol)` prices a put for the estimate.
    `history_rows` is an end-of-day chain for the entry day, used only when the
    screen recorded no usable quote.
    """
    session = str(detail.get("session") or "")[:10]
    put, spr = detail.get("put") or {}, detail.get("spread") or {}
    expiry = iso_day(detail.get("expiry"))
    sold = float(put.get("strike") or detail.get("target_strike") or 0)
    if not session or sold <= 0 or not days:
        return {"status": "cannot grade", "why": "the record holds no session or strike", "method": METHOD}
    if session not in days:
        return {"status": "cannot grade", "why": f"no close held for {session}", "method": METHOD}
    j = days.index(session)
    spot = float(detail.get("spot") or closes[j])
    units = spot / closes[j]                    # undoes a split since entry
    if abs(units - 1) <= UNITS_TOLERANCE:
        units = 1.0
    vol = pre_drop_vol(closes, j)

    def estimate(strike: float, years: float, side: int) -> float | None:
        if vol is None or model_price is None:
            return None
        p = model_price(spot, strike, years, vol)
        return p * (1 - side * SPREAD_FRAC)

    # ── the sold put: screen bid, then the history chain, then an estimate ──
    h_sold, h_bought = history_legs(history_rows or [], session, sold)
    if put.get("priced") and _usable({"bid": put.get("bid"), "ask": put.get("ask") or put.get("bid")}, "bid") and expiry:
        bid, how = float(put["bid"]), "screen bid"
    elif _usable(h_sold, "bid"):
        sold, expiry, bid, how = h_sold["strike"], h_sold["expiry"], h_sold["bid"], "history bid"
    else:
        expiry = expiry or friday_near(session)
        bid, how = None, "estimate"
    if expiry > days[-1]:
        return None                                              # still open
    years = (_dt.date.fromisoformat(expiry) - _dt.date.fromisoformat(session)).days / 365.0
    if bid is None:
        bid = estimate(sold, years, +1)
        if bid is None:
            return {"status": "cannot grade", "why": "no quote and too little price history to estimate one",
                    "method": METHOD}
    settle = max(d for d in days if d <= expiry)
    close = closes[days.index(settle)] * units
    prem = bid - COMMISSION
    out = {"status": "closed", "method": METHOD, "session": session, "expiry": expiry, "settle_day": settle,
           "expiry_close": round(close, 2), "entry_close": round(spot, 2),
           "stock_move_pct": round(100 * (close / spot - 1), 2),
           "units_factor": round(units, 4) if units != 1.0 else None,
           "put": {"strike": sold, "premium_source": how, "premium_net": round(prem, 3),
                   "return_on_cash_pct": round(100 * (prem - max(0.0, sold - close)) / sold, 3),
                   "assigned": close < sold, "won": prem - max(0.0, sold - close) > 0}}

    # ── the same put with a bought put about 10% below it ──
    low, credit, src = None, None, None
    if how == "screen bid" and spr.get("priced") and spr.get("bought_strike"):
        low, credit, src = float(spr["bought_strike"]), float(spr["sold_bid"]) - float(spr["bought_ask"]), "screen bid and ask"
    elif how == "history bid" and _usable(h_bought, "ask"):
        low, credit, src = h_bought["strike"], bid - h_bought["ask"], "history bid and ask"
    else:
        low = round(sold * (1 - WING), 2)
        s_est, b_est = estimate(sold, years, +1), estimate(low, years, -1)
        if s_est is not None and b_est is not None:
            credit, src = s_est - b_est, "estimate"
    if credit is None:
        out["spread"] = {"status": "cannot grade", "why": "no bought-put quote and no estimate"}
    else:
        width = sold - low
        profit = credit - 2 * COMMISSION - min(max(0.0, sold - close), width)
        risk = width - credit + 2 * COMMISSION
        out["spread"] = {"sold_strike": sold, "bought_strike": low, "credit_source": src, "credit": round(credit, 3),
                         "money_at_risk": round(risk, 3), "profit": round(profit, 3),
                         "return_on_risk_pct": round(100 * profit / risk, 3) if risk > 0 else None,
                         "return_on_strike_pct": round(100 * profit / sold, 3), "won": profit > 0}
    if session in spy_days and settle in spy_days:
        out["spy_price_return_pct"] = round(
            100 * (spy_closes[spy_days.index(settle)] / spy_closes[spy_days.index(session)] - 1), 2)
    return out


def results_summary(results: list[dict]) -> dict:
    """Totals over graded paper trades, the single put beside the spread."""
    import statistics as st

    def block(vals: list[float], won: list[bool], sources: list[str]) -> dict | None:
        if not vals:
            return None
        real = sum(1 for s in sources if s != "estimate")
        return {"trades": len(vals), "won_pct": round(100 * sum(won) / len(won), 1),
                "average_pct": round(st.mean(vals), 3), "median_pct": round(st.median(vals), 3),
                "worst_pct": round(min(vals), 3), "real_quotes": real, "estimated": len(vals) - real}

    closed = [r for r in results if (r or {}).get("status") == "closed"]
    spr = [r["spread"] for r in closed if (r.get("spread") or {}).get("return_on_risk_pct") is not None]
    spy = [r["spy_price_return_pct"] for r in closed if r.get("spy_price_return_pct") is not None]
    return {
        "graded": len(closed),
        "cannot_grade": sum(1 for r in results if (r or {}).get("status") == "cannot grade"),
        "put_return_on_cash": block([r["put"]["return_on_cash_pct"] for r in closed], [r["put"]["won"] for r in closed],
                                    [r["put"]["premium_source"] for r in closed]),
        "spread_return_on_money_at_risk": block([s["return_on_risk_pct"] for s in spr], [s["won"] for s in spr],
                                                [s["credit_source"] for s in spr]),
        "spy_same_dates_price_only_pct": round(st.mean(spy), 2) if spy else None,
        "method": METHOD,
        "note": ("Held to expiry. Sold at the bid and bought at the ask, less $1 a contract on each leg. "
                 "A trade with no usable quote at entry is estimated and counted as estimated."),
    }
