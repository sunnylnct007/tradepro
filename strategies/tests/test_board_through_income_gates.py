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


def test_a_naked_put_is_never_a_candidate(ctx, monkeypatch):
    v = _judge(ctx, monkeypatch, "AAA", _legs(2.5, 2.6, 1.0, 1.1), long_k=None)
    assert v["rejected"][0].startswith("naked")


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
    assert by["BAD"]["eligible"] is False and by["BAD"]["blocks"] == ["income_rules: below_owner_credit_rule: 13% < 20%"]
    assert by["OK"]["eligible"] is True and by["OK"]["income_gate"]["credit_to_width"] == 0.31
    assert "macro_event_inside_expiry: FOMC 2026-12-09" in by["OK"]["warnings"]
    assert out == {"judged": 2, "passed": 1, "rejected": 1, "unpriced": 1, "live_book_read": True}
