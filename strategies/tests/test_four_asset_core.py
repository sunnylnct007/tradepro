"""The four-asset core on IBKR paper: sizing, holdings from fills, valuation, the monthly line."""
from datetime import UTC, datetime

from tradepro_strategies import four_asset_core as F


def fill(sym, side, qty, px, state="FILLED"):
    return {"symbol": sym, "side": side, "filledQty": qty, "avgFillPrice": px, "state": state, "strategyId": F.SID}


def test_buy_window_is_london_weekday_hours():
    assert F.in_buy_window(datetime(2026, 12, 21, 8, 10, tzinfo=UTC))          # Monday, London = UTC in winter
    assert not F.in_buy_window(datetime(2026, 12, 21, 7, 59, tzinfo=UTC))
    assert not F.in_buy_window(datetime(2026, 12, 21, 16, 25, tzinfo=UTC))
    assert not F.in_buy_window(datetime(2026, 12, 20, 10, 0, tzinfo=UTC))      # Sunday
    assert F.in_buy_window(datetime(2026, 7, 1, 7, 10, tzinfo=UTC))            # summer: 08:10 London


def test_shares_are_whole_and_a_bad_price_buys_nothing():
    assert F.shares_for(1000, 3.3) == 303
    assert F.shares_for(1000, 0) == 0
    assert F.shares_for(1000, float("nan")) == 0


def test_the_same_order_gets_the_same_id():
    assert F.client_order_id("CSP1", "BUY", "open:2026-12-21") == F.client_order_id("CSP1", "BUY", "open:2026-12-21")
    assert F.client_order_id("CSP1", "BUY", "open:2026-12-21") != F.client_order_id("CSP1", "BUY", "open:2026-12-22")


def test_holdings_come_from_fills_only():
    orders = [fill("CSP1", "BUY", 4, 100.0), fill("CSP1_US_EQ", "SELL", 1, 110.0), fill("EQQQ", "BUY", 0, 0, "SUBMITTED"),
              fill("AAPL", "BUY", 5, 10.0)]
    h = F.holdings(orders)
    assert h["CSP1"]["shares"] == 3 and h["CSP1"]["cost_gbp"] == 290.0
    assert h["EQQQ"]["shares"] == 0
    assert "AAPL" not in h


def test_a_working_or_filled_buy_stops_a_second_one_and_a_dead_one_does_not():
    orders = [fill("CSP1", "BUY", 0, 0, "SUBMITTED"), fill("EQQQ", "BUY", 0, 0, "REJECTED"), fill("SGLN", "BUY", 2, 50.0)]
    assert F.open_buys(orders) == {"CSP1", "SGLN"}


def test_valuation_weights_cash_and_band():
    held = F.holdings([fill("CSP1", "BUY", 10, 25.0), fill("EQQQ", "BUY", 10, 25.0), fill("IBTL", "BUY", 100, 2.5),
                       fill("SGLN", "BUY", 5, 48.0)])
    v = F.valuation(1000.0, held, {"CSP1": 25.0, "EQQQ": 40.0, "IBTL": 2.5, "SGLN": 50.0}, 0.0)
    assert v["cash_gbp"] == 10.0                                      # 1000 less 990 paid
    assert v["invested_gbp"] == 1150.0 and v["value_gbp"] == 1160.0 and v["gain_gbp"] == 160.0
    w = {r["line"]: r["weight_pct"] for r in v["rows"]}
    assert w["EQQQ"] == 34.78 and v["band_rule"]["would_reset"] and v["band_rule"]["lines_outside_20_30"] == ["EQQQ"]
    assert F.furthest_below(v) in ("CSP1", "IBTL", "SGLN")
    trades = {t["line"]: t for t in F.rebalance_trades(v)}
    assert trades["EQQQ"]["side"] == "SELL" and trades["EQQQ"]["shares"] == 2


def test_a_held_line_with_no_price_makes_the_value_unknown_not_zero():
    held = F.holdings([fill("CSP1", "BUY", 10, 25.0)])
    v = F.valuation(1000.0, held, {}, 0.0)
    assert v["value_gbp"] is None and "CSP1" in v["note"]


def test_a_distribution_counts_as_gain_and_as_cash():
    held = F.holdings([fill("CSP1", "BUY", 10, 25.0)])
    v = F.valuation(1000.0, held, {"CSP1": 25.0}, 20.0)
    assert v["cash_gbp"] == 770.0 and v["gain_gbp"] == 20.0


def test_unpriced_fills_are_named():
    assert F.unpriced_fills([fill("IBTL", "BUY", 10, 0), fill("CSP1", "BUY", 1, 5.0)]) == ["IBTL"]


def test_month_line_is_due_once_after_the_close_on_the_last_weekday():
    last = datetime(2026, 12, 31, 16, 40, tzinfo=UTC)                 # Thursday 31 Dec
    assert F.month_line_due(last, []) == "2026-12"
    assert F.month_line_due(last, [{"month": "2026-12"}]) is None
    assert F.month_line_due(datetime(2026, 12, 31, 16, 0, tzinfo=UTC), []) is None
    assert F.month_line_due(datetime(2026, 12, 30, 16, 40, tzinfo=UTC), []) is None
    assert F.month_line_due(datetime(2027, 1, 29, 16, 40, tzinfo=UTC), []) == "2027-01"   # 31 Jan 2027 is a Sunday


def test_month_line_carries_weights_change_and_quarter_end():
    held = F.holdings([fill(s, "BUY", 10, 25.0) for s in F.LINES])
    v = F.valuation(1000.0, held, {s: 26.0 for s in F.LINES}, 0.0)
    line = F.month_line("2026-12", v, {"ledger": [{"month": "2026-11", "value_gbp": 1000.0}],
                                       "distributions": [{"date": "2026-12-10", "gbp": 3.5}]}, ["x"])
    assert line["value_gbp"] == 1040.0 and line["change_on_last_line_gbp"] == 40.0
    assert line["weights_pct"]["CSP1"] == 25.0 and line["distributions_gbp"] == 3.5
    assert line["quarter_end"] and line["issues"] == ["x"]
