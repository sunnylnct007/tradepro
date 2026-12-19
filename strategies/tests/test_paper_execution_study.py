"""The paper-execution measurement: cost is signed so that positive is worse
for us, reconciler-written fills are left out, and round trips pair FIFO."""
from __future__ import annotations

from backtests.studies import paper_execution_v1 as P

BARS = {"AAA": {"2026-12-01": {"open": 100.0, "high": 103.0, "low": 99.0, "close": 102.0},
                "2026-12-08": {"open": 110.0, "high": 111.0, "low": 107.0, "close": 108.0}}}


def o(side, px, at, **kw):
    return {"broker": "IBKR_PAPER", "state": "FILLED", "fillOrigin": "broker", "strategyId": "lane", "symbol": "AAA_US_EQ",
            "side": side, "filledQty": 10, "avgFillPrice": px, "orderType": "MKT", "createdAtUtc": at,
            "lastStateChangeAtUtc": at, **kw}


def test_cost_is_positive_when_worse_for_us_and_round_trips_compare_to_the_same_days():
    orders = [o("BUY", 100.5, "2026-12-01T14:31:00Z", signalRefPrice=101.0),      # 09:31 New York
              o("SELL", 109.45, "2026-12-08T14:31:00Z"),
              o("BUY", 1.0, "2026-12-01T14:31:00Z", fillOrigin="position-reconcile")]
    r = P.measure(orders, BARS)
    assert r["fills_broker_confirmed"] == 2 and r["fills_written_by_a_reconciler_excluded"] == 1
    m = r["market_orders_at_the_open_vs_official_open"]
    assert m["buys"]["mean_bp"] == 50.0 and m["sells"]["mean_bp"] == 50.0          # paid 0.5% over; got 0.5% under
    lane = r["round_trips_by_lane"]["lane"]
    assert lane["round_trips"] == 1 and lane["mean_pct"] == 8.91 and lane["usd"] == 90
    assert lane["minus_same_trade_at_opens_pts"] == -1.09                          # the opens gave 10%
    assert r["buy_signals_overnight"]["lane"]["signal_close_to_fill_session_open"]["mean_bp"] == -99.0
    assert r["what_the_record_cannot_answer"]["sell_fills_carrying_the_price_the_exit_was_decided_on"] == 0
