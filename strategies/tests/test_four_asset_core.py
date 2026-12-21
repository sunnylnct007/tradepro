"""The four-asset core on IBKR paper: sizing, holdings from fills, valuation, the monthly line."""
from datetime import UTC, datetime

from tradepro_strategies import four_asset_core as F


# Prices in these tests are near each line's real pound price, as the unit guard requires.
P = {"CSP1": 600.0, "EQQQ": 500.0, "IBTL": 2.5, "SGLN": 50.0}


def test_pence_and_pounds_both_read_as_pounds_and_nonsense_reads_as_unknown():
    assert F.to_pounds("CSP1", 61750.0) == 617.5          # IBKR quote, pence
    assert F.to_pounds("CSP1", 617.5) == 617.5            # a mark in pounds
    assert round(F.to_pounds("IBTL", 232.1), 6) == 2.321
    assert F.to_pounds("IBTL", 2.321) == 2.321
    assert F.to_pounds("SGLN", 5534.0) == 55.34
    assert F.to_pounds("CSP1", 6.2) is None               # 100 times too small either way
    assert F.to_pounds("CSP1", 0) is None and F.to_pounds("AAPL", 100.0) is None


def test_a_sleeve_sized_from_a_pence_quote_buys_pounds_worth_not_100_times_it():
    n = F.shares_for(33750.0, F.to_pounds("CSP1", 61750.0))
    assert n == 54 and 33000 < n * 617.5 <= 33750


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


def test_holdings_come_from_fills_only_and_pence_fills_cost_pounds():
    orders = [fill("CSP1", "BUY", 4, 60000.0), fill("CSP1_US_EQ", "SELL", 1, 61000.0), fill("EQQQ", "BUY", 0, 0, "SUBMITTED"),
              fill("AAPL", "BUY", 5, 10.0)]
    h = F.holdings(orders)
    assert h["CSP1"]["shares"] == 3 and h["CSP1"]["cost_gbp"] == 2400.0 - 610.0
    assert h["EQQQ"]["shares"] == 0
    assert "AAPL" not in h


def test_a_working_or_filled_buy_stops_a_second_one_and_a_dead_one_does_not():
    orders = [fill("CSP1", "BUY", 0, 0, "SUBMITTED"), fill("EQQQ", "BUY", 0, 0, "REJECTED"), fill("SGLN", "BUY", 2, 5000.0)]
    assert F.open_buys(orders) == {"CSP1", "SGLN"}


def held4():
    return F.holdings([fill("CSP1", "BUY", 4, 60000.0), fill("EQQQ", "BUY", 5, 50000.0), fill("IBTL", "BUY", 1000, 250.0),
                       fill("SGLN", "BUY", 49, 5000.0)])                # 2400 + 2500 + 2500 + 2450 = 9850 pounds


def test_valuation_weights_cash_and_band():
    v = F.valuation(10000.0, held4(), {"CSP1": 600.0, "EQQQ": 800.0, "IBTL": 2.5, "SGLN": 50.0}, 0.0)
    assert v["cash_gbp"] == 150.0
    assert v["invested_gbp"] == 11350.0 and v["value_gbp"] == 11500.0 and v["gain_gbp"] == 1500.0 and v["gain_pct"] == 15.0
    w = {r["line"]: r["weight_pct"] for r in v["rows"]}
    assert w["EQQQ"] == 35.24 and v["band_rule"]["would_reset"] and v["band_rule"]["lines_outside_20_30"] == ["EQQQ"]
    assert F.furthest_below(v) == "CSP1"
    trades = {t["line"]: t for t in F.rebalance_trades(v)}
    assert trades["EQQQ"]["side"] == "SELL" and trades["EQQQ"]["shares"] == 1


def test_a_held_line_with_no_price_makes_the_value_unknown_not_zero():
    v = F.valuation(10000.0, F.holdings([fill("CSP1", "BUY", 4, 60000.0)]), {}, 0.0)
    assert v["value_gbp"] is None and "CSP1" in v["note"]


def test_a_distribution_counts_as_gain_and_as_cash():
    v = F.valuation(10000.0, F.holdings([fill("CSP1", "BUY", 4, 60000.0)]), {"CSP1": 600.0}, 20.0)
    assert v["cash_gbp"] == 7620.0 and v["gain_gbp"] == 20.0


def test_fills_with_no_price_or_an_unbelievable_one_are_named():
    assert F.unpriced_fills([fill("IBTL", "BUY", 10, 0), fill("CSP1", "BUY", 1, 60000.0), fill("SGLN", "BUY", 1, 3.0)]) == ["IBTL", "SGLN"]


def test_month_line_is_due_once_after_the_close_on_the_last_weekday():
    last = datetime(2026, 12, 31, 16, 40, tzinfo=UTC)                 # Thursday 31 Dec
    assert F.month_line_due(last, []) == "2026-12"
    assert F.month_line_due(last, [{"month": "2026-12"}]) is None
    assert F.month_line_due(datetime(2026, 12, 31, 16, 0, tzinfo=UTC), []) is None
    assert F.month_line_due(datetime(2026, 12, 30, 16, 40, tzinfo=UTC), []) is None
    assert F.month_line_due(datetime(2027, 1, 29, 16, 40, tzinfo=UTC), []) == "2027-01"   # 31 Jan 2027 is a Sunday


def test_month_line_carries_weights_change_and_quarter_end():
    v = F.valuation(10000.0, held4(), P, 0.0)
    line = F.month_line("2026-12", v, {"ledger": [{"month": "2026-11", "value_gbp": 9900.0}],
                                       "distributions": [{"date": "2026-12-10", "gbp": 3.5}]}, ["x"])
    assert line["value_gbp"] == 10000.0 and line["change_on_last_line_gbp"] == 100.0
    assert line["weights_pct"]["EQQQ"] == 25.38 and line["distributions_gbp"] == 3.5
    assert line["quarter_end"] and line["issues"] == ["x"]


# ── the quarter-end reset ───────────────────────────────────────────────────────

def _at(y, m, d, hh=10):
    from datetime import datetime
    return datetime(y, m, d, hh, 0, tzinfo=F.LONDON)


def test_reset_is_due_only_in_the_first_days_after_a_quarter_end():
    assert F.reset_quarter(_at(2027, 1, 4), "2026-12-21") == "2026Q4"
    assert F.reset_quarter(_at(2027, 4, 1), "2026-12-21") == "2027Q1"
    assert F.reset_quarter(_at(2027, 7, 7), "2026-12-21") == "2027Q2"
    assert F.reset_quarter(_at(2027, 10, 1), "2026-12-21") == "2027Q3"
    assert F.reset_quarter(_at(2027, 1, 8), "2026-12-21") is None
    assert F.reset_quarter(_at(2026, 12, 31), "2026-12-21") is None
    assert F.reset_quarter(_at(2027, 2, 1), "2026-12-21") is None


def test_no_reset_for_a_quarter_that_ended_before_the_holding_began():
    assert F.reset_quarter(_at(2027, 1, 4), "2027-01-02") is None


def test_reset_step_sends_once_a_day_until_filled():
    t = [{"line": "IBTL", "side": "SELL", "shares": 44, "client_order_id": "a"}]
    rec = {"done": False, "sends": []}
    assert F.reset_step(rec, [], "2027-01-04") == "send"
    rec["sends"].append({"date": "2027-01-04", "trades": t})
    unfilled = [{"clientOrderId": "a", "state": "EXPIRED", "filledQty": 0}]
    assert F.reset_step(rec, unfilled, "2027-01-04") == "wait"            # same day: not sent twice
    assert F.reset_step(rec, unfilled, "2027-01-05") == "send"            # next day: tried again
    assert F.reset_step(rec, [{"clientOrderId": "a", "state": "WORKING", "filledQty": 0}], "2027-01-05") == "wait"
    assert F.reset_step(rec, [{"clientOrderId": "a", "state": "FILLED", "filledQty": 44}], "2027-01-05") == "done"
    assert F.reset_step({"done": True, "sends": []}, [], "2027-01-06") == "done"


def test_reset_trades_leave_out_what_is_too_small_to_send():
    val = {"invested_gbp": 1000.0, "rows": [
        {"line": "CSP1", "value_gbp": 400.0, "price_gbp": 10.0},
        {"line": "EQQQ", "value_gbp": 100.0, "price_gbp": 10.0},
        {"line": "IBTL", "value_gbp": 245.0, "price_gbp": 2.0},
        {"line": "SGLN", "value_gbp": 255.0, "price_gbp": 2.0}]}
    got = {t["line"]: (t["side"], t["shares"]) for t in F.rebalance_trades(val)}
    assert got == {"CSP1": ("SELL", 15), "EQQQ": ("BUY", 15)}
    assert len(F.rebalance_trades(val, min_pounds=0)) == 4
