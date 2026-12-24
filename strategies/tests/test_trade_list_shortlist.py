"""LIVE_QUOTES_FAST_READ_V1 Part C: the shortlist an assistant can price on its own."""
import json
from datetime import datetime, timezone

from tradepro_strategies import trade_list as T
from tradepro_strategies.mcp import tools


def _row(sym, credit, need, **kw):
    r = {"symbol": sym, "side": "P", "expiry": "2027-01-15", "short_strike": 100.0, "long_strike": 95.0, "result": T.CLOSE,
         "reason": "check 3 price rule: " + "x" * 300, "credit_now": credit, "min_credit": need, "quote_time": None,
         "quote_source": "IBKR", "quotes": "stored closing quotes", "earnings_date": "2027-02-20", "max_loss_gbp": 300.0,
         "take_profit": round((credit or 0) / 2, 2), "price_now": 110.0, "failed_check": 3, "info": {"big": "y" * 2000},
         "min_credit_by_price": [[107.8, 1.4], [108.9, 1.3], [110.0, 1.2], [111.1, 1.1], [112.2, 1.0]]}
    r.update(kw)
    return r


def _ids(sym, base=1000):
    return [{"expiry": "2027-01-15T00:00:00", "strike": k, "right": "P", "conid": base + int(k), "underlying_conid": 77,
             "resolved_at_utc": "2026-12-23T22:26:15Z"} for k in (100.0, 95.0)]


def test_best_first_by_credit_over_minimum_credit_and_at_most_fifteen():
    rows = [_row(f"N{i:02d}", 1.0 + i / 100, 1.0) for i in range(20)]
    out = T.shortlist(rows, {})
    assert len(out) == 15
    assert [r["symbol"] for r in out[:2]] == ["N19", "N18"]
    assert out[0]["credit_over_min_credit"] == 1.19


def test_a_pair_with_earnings_on_or_before_expiry_is_never_included():
    rows = [_row("EARN", 9.0, 1.0, earnings_date="2027-01-15"), _row("CHK2", 9.0, 1.0, failed_check=2), _row("OK", 1.0, 1.0)]
    assert [r["symbol"] for r in T.shortlist(rows, {})] == ["OK"]


def test_rows_without_a_pair_or_a_credit_are_left_out():
    rows = [_row("NOPAIR", 1.0, 1.0, short_strike=None), _row("NOCREDIT", None, 1.0), _row("NONEED", 1.0, None)]
    assert T.shortlist(rows, {}) == []


def test_each_pair_carries_its_three_contract_ids_and_the_five_prices():
    out = T.shortlist([_row("AAA", 1.5, 1.2)], {"AAA": _ids("AAA")})[0]
    assert (out["short_conid"], out["long_conid"], out["underlying_conid"]) == (1100, 1095, 77)
    assert len(out["min_credit_by_price"]) == 5 and out["ids_confirmed_utc"] == "2026-12-23T22:26"
    assert "info" not in out and len(out["reason"]) <= 40


def test_a_missing_contract_id_is_said_not_guessed():
    out = T.shortlist([_row("AAA", 1.5, 1.2)], {"AAA": _ids("AAA")[:1]})[0]
    assert out["short_conid"] == 1100 and out["long_conid"] is None
    assert out["ids_note"] == "contract ID not stored for the long leg"
    assert out["underlying_conid"] == 77


def _art(rows, mode="nightly"):
    return {"as_of_utc": "2026-12-24T01:22:18+00:00", "mode": mode, "session": "2026-12-23",
            "version": T.VERSION, "rows": rows}


def test_the_reply_is_under_10_kb_with_fifteen_full_pairs_and_says_not_live():
    rows = [_row(f"N{i:02d}", 1.0 + i / 100, 1.0) for i in range(40)]
    now = datetime(2026, 12, 24, 15, 30, tzinfo=timezone.utc)
    out = tools._trade_list_shortlist(_art(rows), now, True, get=lambda path, params=None: {"contracts": _ids("x")})
    assert len(out["pairs"]) == 15 and out["pairs_with_both_ids"] == 15
    assert len(json.dumps(out)) < 10_000
    assert out["freshness_note"].startswith("NOT LIVE") and out["placed_orders"] == 0


def test_the_shortlist_still_answers_when_the_contract_read_fails():
    def down(path, params=None):
        raise RuntimeError("IBKR and the API are both dark")
    now = datetime(2026, 12, 24, 15, 30, tzinfo=timezone.utc)
    out = tools._trade_list_shortlist(_art([_row("AAA", 1.5, 1.2)]), now, True, get=down)
    assert len(out["pairs"]) == 1 and out["pairs"][0]["min_credit_by_price"]
    assert out["pairs_with_both_ids"] == 0 and out["contract_read_faults"]


def test_a_ready_row_from_an_old_list_is_shown_as_check():
    now = datetime(2026, 12, 24, 15, 30, tzinfo=timezone.utc)
    out = tools._trade_list_shortlist(_art([_row("AAA", 1.5, 1.2, result=T.READY)], mode="live"), now, True,
                                      get=lambda p, q=None: {"contracts": []})
    assert out["pairs"][0]["result"] == T.CHECK


def test_reasons_are_dropped_before_the_reply_passes_10_kb():
    rows = [_row(f"LONGNAME{i:02d}", 1.0 + i / 100, 1.0, earnings_date="2027-02-20 estimated " + "z" * 200) for i in range(20)]
    now = datetime(2026, 12, 24, 15, 30, tzinfo=timezone.utc)
    out = tools._trade_list_shortlist(_art(rows), now, True, get=lambda p, q=None: {"contracts": _ids("x")})
    assert len(out["pairs"]) == 15 and all(r["reason"] is None for r in out["pairs"])
