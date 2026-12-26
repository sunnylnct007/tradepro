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
