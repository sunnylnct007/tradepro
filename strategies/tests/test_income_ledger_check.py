"""The income ledger checked against IBKR (owner, 28 Dec 2026).

A spread closed on the 23rd was still open in the hand-kept ledger five days
later and the monitor still raised TAKE_PROFIT on it. Names and prices here
are invented: the repository is public.
"""
from datetime import datetime, timezone

from tradepro_strategies import income_spreads as I

NOW = datetime(2026, 12, 28, 22, 15, tzinfo=timezone.utc)


def _trade(**kw):
    t = {"id": "XYZ-20270115-100-90", "symbol": "XYZ", "expiry": "2027-01-15", "opened": "2026-11-23",
         "status": "open", "role": "income", "structure": "credit_spread", "contracts": 4,
         "short_strike": 100, "long_strike": 90, "credit_per_spread": 2.0}
    t.update(kw)
    return t


def _leg(contract, qty):
    return {"contract": contract, "qty": qty}


def _fill(symbol, side, qty, price, day="2026-12-23", commission=-1.0, cat="OPT"):
    return {"symbol": symbol, "assetCategory": cat, "buySell": side, "quantity": qty, "price": price,
            "commission": commission, "tradeTimeUtc": f"{day}T15:00:00+00:00"}


SHORT, LONG = "XYZ   270115P00100000", "XYZ   270115P00090000"
BOOK_HELD = [_leg(SHORT, -4.0), _leg(LONG, 4.0)]
READ = {"read": True, "error": None, "period_from": "2026-12-23", "period_to": "2026-12-23"}


def test_a_trade_on_the_book_in_the_same_size_agrees():
    rec, check = I.reconcile_ledger({"trades": [_trade()]}, BOOK_HELD, "2026-12-24", [], READ, now_utc=NOW)
    assert check["agrees"] and check["rows"][0]["book"] == "held"
    assert rec["trades"][0]["status"] == "open" and not check["mismatches"]


def test_a_trade_gone_from_the_book_with_all_its_closing_fills_is_closed_from_them():
    fills = [_fill(SHORT, "BUY", 4, 1.50), _fill(LONG, "SELL", -4, 0.60)]
    rec, check = I.reconcile_ledger({"trades": [_trade()]}, [], "2026-12-24", fills, READ, now_utc=NOW)
    t = rec["trades"][0]
    assert t["status"] == "closed" and t["closed"] == "2026-12-23"
    assert t["close_debit_per_spread"] == 0.9                      # 1.50 paid − 0.60 received
    assert t["realised_usd"] == round((2.0 - 0.9) * 100 * 4, 2)    # 440.0
    assert t["close_commission_usd"] == -2.0 and "IBKR fills" in t["closed_source"]
    assert check["closed_from_fills"][0]["id"] == t["id"] and not check["mismatches"] and check["agrees"]


def test_split_fills_on_one_leg_are_summed():
    fills = [_fill(SHORT, "BUY", 1, 1.40), _fill(SHORT, "BUY", 3, 1.60), _fill(LONG, "SELL", -4, 0.50)]
    m = I.closing_fills(_trade(), fills)
    assert m["complete"] and m["fills"] == 3
    assert m["net_per_spread"] == round((-(1.40 + 3 * 1.60) + 4 * 0.50) / 4, 4)


def test_gone_from_the_book_without_fills_is_a_mismatch_that_names_the_days_covered():
    rec, check = I.reconcile_ledger({"trades": [_trade()]}, [], "2026-12-25", [],
                                    {"read": True, "error": None, "period_from": "2026-12-24", "period_to": "2026-12-24"},
                                    now_utc=NOW)
    assert rec["trades"][0]["status"] == "open"                    # never closed on an absence alone
    m = check["mismatches"][0]
    assert m["book"] == "not_held" and "2026-12-25" in m["detail"] and "2026-12-24 to 2026-12-24" in m["detail"]
    assert not check["agrees"]


def test_an_unread_fills_report_is_said_and_closes_nothing():
    rec, check = I.reconcile_ledger({"trades": [_trade()]}, [], "2026-12-24",
                                    [_fill(SHORT, "BUY", 4, 1.5), _fill(LONG, "SELL", -4, 0.6)],
                                    {"read": False, "error": "IBKR error 1025"}, now_utc=NOW)
    assert rec["trades"][0]["status"] == "open"
    assert "was not read (IBKR error 1025)" in check["mismatches"][0]["detail"]
    assert check["fills"]["option_fills"] is None


def test_a_part_close_is_a_size_mismatch_and_is_not_priced():
    book = [_leg(SHORT, -2.0), _leg(LONG, 2.0)]
    fills = [_fill(SHORT, "BUY", 2, 1.5), _fill(LONG, "SELL", -2, 0.6)]
    rec, check = I.reconcile_ledger({"trades": [_trade()]}, book, "2026-12-24", fills, READ, now_utc=NOW)
    assert rec["trades"][0]["status"] == "open"
    m = check["mismatches"][0]
    assert m["book"] == "quantity_differs" and "ledger -4 / book -2" in m["detail"]


def test_opening_fills_and_other_contracts_never_count_as_a_close():
    fills = [_fill(SHORT, "SELL", -4, 3.0, day="2026-11-23"), _fill(LONG, "BUY", 4, 1.0, day="2026-11-23"),
             _fill("XYZ   270219P00100000", "BUY", 4, 1.5), _fill("XYZ", "BUY", 400, 101.0, cat="STK"),
             _fill(SHORT, "BUY", 4, 1.5, day="2026-11-20")]                     # before the trade was opened
    assert not I.closing_fills(_trade(), fills)["complete"]


def test_a_trade_opened_after_the_statement_day_is_not_checked_rather_than_missing():
    rows = I.ledger_vs_book([_trade(opened="2026-12-28")], [], "2026-12-24")
    assert rows[0]["book"] == "not_checked"
    _, check = I.reconcile_ledger({"trades": [_trade(opened="2026-12-28")]}, [], "2026-12-24", [], READ, now_utc=NOW)
    assert not check["mismatches"] and not check["agrees"]          # unchecked is not agreement


def test_no_live_book_means_unchecked_not_agreed():
    rec, check = I.reconcile_ledger({"trades": [_trade()]}, [], None, [], READ, now_utc=NOW)
    assert check["rows"][0]["book"] == "not_checked" and not check["agrees"]
    assert rec["trades"][0]["status"] == "open"


def test_a_bought_spread_closed_for_a_credit_realises_proceeds_less_the_debit_paid():
    hedge = _trade(id="H", role="hedge", structure="bear put spread bought", contracts=2,
                   long_strike=100, short_strike=90, credit_per_spread=None, debit_per_spread=5.0)
    fills = [_fill(SHORT, "SELL", -2, 7.0), _fill(LONG, "BUY", 2, 1.0)]
    rec, _ = I.reconcile_ledger({"trades": [hedge]}, [], "2026-12-24", fills, READ, now_utc=NOW)
    t = rec["trades"][0]
    assert t["status"] == "closed" and t["close_net_per_spread"] == 6.0
    assert t["realised_usd"] == round((6.0 - 5.0) * 100 * 2, 2) and "close_debit_per_spread" not in t


def test_a_trade_the_book_does_not_hold_keeps_no_price_alert():
    _, check = I.reconcile_ledger({"trades": [_trade()]}, [], "2026-12-25", [], READ, now_utc=NOW)
    rows = [{"id": "XYZ-20270115-100-90", "symbol": "XYZ",
             "alerts": [{"kind": "TAKE_PROFIT", "key": "XYZ-20270115-100-90:tp", "detail": "spread mid 0.70 ≤ 1.00"}]}]
    out = I.apply_ledger_check(rows, check)
    assert [a["kind"] for a in out[0]["alerts"]] == ["LEDGER_MISMATCH"]
    assert out[0]["alerts_withheld"] == ["TAKE_PROFIT"]
    assert out[0]["alerts"][0]["key"] == "XYZ-20270115-100-90:ledger:2026-12-25"


def test_a_size_mismatch_adds_the_alert_and_keeps_the_others():
    _, check = I.reconcile_ledger({"trades": [_trade()]}, [_leg(SHORT, -2.0), _leg(LONG, 2.0)], "2026-12-24", [], READ, now_utc=NOW)
    rows = [{"id": "XYZ-20270115-100-90", "symbol": "XYZ", "alerts": [{"kind": "TAKE_PROFIT", "key": "k", "detail": "d"}]}]
    assert [a["kind"] for a in I.apply_ledger_check(rows, check)[0]["alerts"]] == ["TAKE_PROFIT", "LEDGER_MISMATCH"]


def test_closed_rows_are_left_alone_and_a_closed_trade_is_not_monitored():
    closed = _trade(status="closed", realised_usd=100.0)
    rec, check = I.reconcile_ledger({"trades": [closed]}, [], "2026-12-24", [], READ, now_utc=NOW)
    assert rec["trades"] == [closed] and check["rows"] == [] and check["agrees"]


def test_the_account_id_never_leaves_the_fills_read(monkeypatch):
    import requests

    class R:
        status_code = 200
        def raise_for_status(self): pass
        def json(self):
            return {"enabled": True, "error": None, "periodFrom": "2026-12-23", "periodTo": "2026-12-23",
                    "trades": [{"account": "U0000000", "symbol": SHORT, "assetCategory": "OPT", "buySell": "BUY",
                                "quantity": 4, "price": 1.5}]}
    monkeypatch.setattr(requests, "get", lambda *a, **k: R())
    rows, meta = I.flex_fills("http://x", "")
    assert meta["read"] and meta["period_from"] == "2026-12-23" and "account" not in rows[0]


def test_a_refused_fills_read_is_not_an_empty_day(monkeypatch):
    import requests

    class R:
        status_code = 200
        def raise_for_status(self): pass
        def json(self): return {"enabled": True, "error": "IBKR error 1025: locked", "trades": []}
    monkeypatch.setattr(requests, "get", lambda *a, **k: R())
    rows, meta = I.flex_fills("http://x", "")
    assert rows == [] and meta["read"] is False and "1025" in meta["error"]
