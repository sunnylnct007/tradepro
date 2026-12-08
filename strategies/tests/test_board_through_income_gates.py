"""The options board goes through the income engine's gates — one definition
of a put spread worth taking (owner ruling 29 Nov 2026; agent items 13–19)."""
from datetime import date

import numpy as np
import pandas as pd
import pytest

from tradepro_strategies import income_spreads as I
from tradepro_strategies.cli import options_screen as O

TODAY = date(2026, 11, 30)
EXP = "2027-01-15"


def _df(up=True):
    c = np.linspace(80, 120, 320) if up else np.linspace(120, 80, 320)
    idx = pd.bdate_range(end=pd.Timestamp("2026-11-27"), periods=320)
    return pd.DataFrame({"open": c, "high": c * 1.01, "low": c * 0.99, "close": c, "volume": 1e6}, index=idx)


def _legs(short_bid, short_ask, long_bid, long_ask, iv=0.30):
    return [{"strike": 105.0, "bid": short_bid, "ask": short_ask, "delta": -0.2, "iv": iv, "open_interest": 900},
            {"strike": 100.0, "bid": long_bid, "ask": long_ask, "delta": -0.12, "iv": iv, "open_interest": 900}]


@pytest.fixture
def ctx(monkeypatch):
    s = dict(I.DEFAULTS)
    s["sectors"] = dict(s["sectors"], AAA="Tech", NOMO="Tech", SEMI="Semis")
    s["credit_rule_source"] = "owner_by_class"
    s["_risk_guardrails"] = {"credit_to_width_min": {"index_low_vol": 0.20, "volatile": 0.3333},
                             "want_to_own": {"NOMO": "no_more"}}
    monkeypatch.setattr(I, "_bars", lambda sym, sessions=320: _df())
    monkeypatch.setattr(I, "_earnings", lambda base, tok, sym, exp=None, s=None: ("2027-02-20", "store"))
    monkeypatch.setattr(I, "events_in_life", lambda base, sym, exp: {"verified": True, "events": [
        {"kind": "fomc", "title": "FOMC", "on": "2026-12-09"}, {"kind": "cpi", "title": "CPI", "on": "2026-12-10"}]})
    return {"s": s, "rec": {"trades": []}, "fx": 0.79, "held": set(), "per_sector": {}, "total": 0.0, "csp_open": 0.0,
            "segment_share": {"semis": 67.0}, "segment_of": {"SEMI": "semis"}, "cap_pct": 45.0, "live_book_read": True}


def _judge(ctx, monkeypatch, sym, legs, long_k=100.0):
    monkeypatch.setattr(I, "_live_chain", lambda base, tok, s_, exp, st: (legs, "live"))
    return I.judge_spread("http://x", "t", sym, EXP, 105.0, long_k, ctx, today=TODAY)


def test_a_put_with_no_long_leg_gets_both_verdicts_not_a_naked_rejection(ctx, monkeypatch):
    # owner, 4 Dec 2026: show the spread and the cash-secured put side by side
    v = _judge(ctx, monkeypatch, "AAA", _legs(2.5, 2.6, 1.0, 1.1), long_k=None)
    assert not any(r.startswith("naked") for r in v["rejected"])
    assert v["asked"] == "CASH_SECURED_PUT" and v["spread_alternative"] == {"long_strike": 100.0}
    st = v["structures"]
    assert set(st) == {"spread", "csp"} and st["spread"]["long_strike"] == 100.0
    assert isinstance(st["csp"]["eligible"], bool) and st["csp"]["why"]


def test_the_cash_secured_put_is_judged_even_when_the_spread_fails(ctx, monkeypatch):
    v = _judge(ctx, monkeypatch, "AAA", _legs(1.05, 1.15, 0.35, 0.45))      # thin spread credit
    assert v["rejected"] and v["structures"]["spread"]["eligible"] is False
    assert "csp" in v and v["structures"]["csp"]["why"] and not v["structures"]["csp"]["why"].startswith("not judged")


def test_with_no_long_leg_listed_the_spread_says_so_and_the_csp_still_stands(ctx, monkeypatch):
    only_short = [_legs(2.5, 2.6, 1.0, 1.1)[0]]
    v = _judge(ctx, monkeypatch, "AAA", only_short, long_k=None)
    assert any(r.startswith("no_long_leg") for r in v["rejected"])
    assert v["structures"]["csp"]["why"] and not v["structures"]["csp"]["why"].startswith("not judged")


def test_a_gate_before_the_chain_blocks_both_structures(ctx, monkeypatch):
    v = _judge(ctx, monkeypatch, "NOMO", _legs(2.5, 2.6, 1.0, 1.1), long_k=None)
    assert v["structures"]["spread"]["eligible"] is False and v["structures"]["csp"]["eligible"] is False
    assert v["structures"]["csp"]["why"].startswith("not judged: no_more_list")


def test_the_board_keeps_a_row_when_only_the_cash_secured_put_passes():
    rows = [{"symbol": "CSP", "eligible": True, "expiry": EXP, "economics": {"short_strike": 105, "long_strike": None},
             "blocks": [], "warnings": []},
            {"symbol": "NONE", "eligible": True, "expiry": EXP, "economics": {"short_strike": 105, "long_strike": None},
             "blocks": [], "warnings": []}]
    verdicts = {"CSP": {"rejected": ["below_owner_credit_rule: 13% < 20%"], "warnings": [],
                        "structures": {"spread": {"eligible": False}, "csp": {"eligible": True, "why": "cash permits"}}},
                "NONE": {"rejected": ["low_pop: 60% < 70%"], "warnings": [],
                         "structures": {"spread": {"eligible": False}, "csp": {"eligible": False, "why": "per_name_cap: £0"}}}}
    O._apply_income_gates(rows, judge=lambda sym, exp, k, lk: verdicts[sym], ctx={"live_book_read": True})
    by = {r["symbol"]: r for r in rows}
    assert by["CSP"]["eligible"] is True and by["CSP"]["structures_ok"] == {"spread": False, "csp": True}
    assert any("cash-secured put passes" in w for w in by["CSP"]["warnings"])
    assert by["NONE"]["eligible"] is False
    assert by["NONE"]["blocks"] == ["income_rules (spread): low_pop: 60% < 70%",
                                    "income_rules (cash-secured): per_name_cap: £0"]


def test_the_book_blocks_a_name_past_the_cap_and_one_on_the_no_more_list(ctx, monkeypatch):
    assert any(r.startswith("segment_over_cap: semis is 67%") for r in _judge(ctx, monkeypatch, "SEMI", _legs(2.5, 2.6, 1.0, 1.1))["rejected"])
    assert any(r.startswith("no_more_list") for r in _judge(ctx, monkeypatch, "NOMO", _legs(2.5, 2.6, 1.0, 1.1))["rejected"])


def test_a_thin_credit_fails_the_owner_rule_and_the_macro_events_are_named(ctx, monkeypatch):
    v = _judge(ctx, monkeypatch, "AAA", _legs(1.05, 1.15, 0.35, 0.45))      # ≈14% of width
    assert v["rejected"] and "credit" in " ".join(v["rejected"]).lower()
    assert any("FOMC 2026-12-09" in w and "CPI 2026-12-10" in w for w in v["warnings"])


def test_a_tiny_credit_is_refused(ctx, monkeypatch):
    ctx["s"]["min_credit_usd"] = 100_000
    v = _judge(ctx, monkeypatch, "AAA", _legs(2.5, 2.6, 1.0, 1.1))
    assert any(r.startswith("tiny_credit") for r in v["rejected"])


def test_a_clean_spread_passes_with_the_same_numbers_the_engine_uses(ctx, monkeypatch):
    v = _judge(ctx, monkeypatch, "AAA", _legs(2.5, 2.6, 1.0, 1.1))
    assert not v["rejected"], v["rejected"]
    assert v["credit_to_width"] >= 0.20 and v["contracts"] >= 1 and v["instruction_hint"].startswith("SELL")


def test_the_board_drops_unpriced_and_rejected_rows_and_keeps_the_reason():
    rows = [{"symbol": "UNP", "eligible": True, "expiry": EXP, "economics": None, "blocks": []},
            {"symbol": "BAD", "eligible": True, "expiry": EXP, "economics": {"short_strike": 105, "long_strike": 100}, "blocks": []},
            {"symbol": "OK", "eligible": True, "expiry": EXP, "economics": {"short_strike": 105, "long_strike": 100}, "blocks": [],
             "warnings": []},
            {"symbol": "OFF", "eligible": False}]
    verdicts = {"BAD": {"rejected": ["below_owner_credit_rule: 13% < 20%"], "warnings": []},
                "OK": {"rejected": [], "warnings": ["macro_event_inside_expiry: FOMC 2026-12-09"], "credit_to_width": 0.31}}
    out = O._apply_income_gates(rows, judge=lambda sym, exp, k, lk: verdicts[sym], ctx={"live_book_read": True})
    by = {r["symbol"]: r for r in rows}
    assert by["UNP"]["eligible"] is False and "max loss not priced" in by["UNP"]["blocks"][0]
    assert by["BAD"]["eligible"] is False and by["BAD"]["blocks"] == ["income_rules (spread): below_owner_credit_rule: 13% < 20%"]
    assert by["OK"]["eligible"] is True and by["OK"]["income_gate"]["credit_to_width"] == 0.31
    assert "macro_event_inside_expiry: FOMC 2026-12-09" in by["OK"]["warnings"]
    assert out == {"judged": 2, "passed": 1, "rejected": 1, "unpriced": 1, "live_book_read": True}


def test_a_name_in_no_book_segment_says_the_cap_was_not_checked(ctx, monkeypatch):
    v = _judge(ctx, monkeypatch, "AAA", _legs(2.5, 2.6, 1.0, 1.1))
    assert any(w.startswith("segment_not_checked: AAA is in none of your book segments") and "45%" in w for w in v["warnings"])
    assert not any(str(w).startswith("segment_not_checked") for w in _judge(ctx, monkeypatch, "SEMI", _legs(2.5, 2.6, 1.0, 1.1))["warnings"])


def test_the_cash_secured_put_needs_the_owners_rule_as_well_as_the_cash(ctx, monkeypatch):
    legs = _legs(1.05, 1.15, 0.35, 0.45)                                  # thin spread, so only the put could stand
    v = _judge(ctx, monkeypatch, "AAA", legs)
    assert v["structures"]["csp"]["eligible"] is False and v["structures"]["csp"]["why"].startswith("owner_csp_rule")


def _single_put_row(sym):
    return {"symbol": sym, "eligible": True, "expiry": EXP, "structure": "CASH_SECURED_PUT", "suggested_strike": 105.0,
            "ref_close": 118.0, "dte": 39, "suggested_delta": 0.25, "blocks": [], "warnings": [],
            "economics": {"structure": "CASH_SECURED_PUT", "short_strike": 105.0, "long_strike": None,
                          "unbounded": True, "max_loss_usd": 10_250.0, "max_gain_usd": 250.0}}


def test_a_row_where_only_the_spread_passes_is_restated_as_the_spread():
    rows = [_single_put_row("SPRD")]
    verdict = {"rejected": [], "warnings": [], "credit_mid": 2.5, "spread_alternative": {"long_strike": 95.0},
               "structures": {"spread": {"eligible": True, "long_strike": 95.0, "credit_mid": 2.5},
                              "csp": {"eligible": False, "why": "owner_csp_rule: market in a downtrend"}}}
    O._apply_income_gates(rows, judge=lambda *a: verdict, ctx={"live_book_read": True}, closes_for=lambda s: [])
    r = rows[0]
    e = r["economics"]
    assert r["eligible"] is True and r["structure"] == "BULL_PUT_SPREAD" and e["structure"] == "BULL_PUT_SPREAD"
    assert e["unbounded"] is False and e["long_strike"] == 95.0
    assert e["max_gain_usd"] == 250.0 and e["max_loss_usd"] == 750.0 and e["breakeven"] == 102.5
    assert any("Only the put spread passes" in n and "market in a downtrend" in n for n in r["structure_notes"])


def test_a_row_that_cannot_be_restated_is_not_left_as_a_single_put():
    rows = [_single_put_row("GAP")]
    verdict = {"rejected": [], "warnings": [], "structures": {"spread": {"eligible": True},
                                                               "csp": {"eligible": False, "why": "low_pop"}}}
    seen = O._apply_income_gates(rows, judge=lambda *a: verdict, ctx={"live_book_read": True}, closes_for=lambda s: [])
    assert rows[0]["eligible"] is False and any("not returned to restate" in b for b in rows[0]["blocks"])
    assert seen["passed"] == 0 and seen["rejected"] == 1
