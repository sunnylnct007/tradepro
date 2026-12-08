"""The owner's written rule for a cash-secured put (RISK_GUARDRAILS_V1): at
most 2 open, want-to-own names only, cash covers assignment after the reserve,
and only when SPY and QQQ are above their 50-day and the sector gate passes.

7 Dec 2026: the options screen offered an uncovered put on a name with no
want-to-own flag while SPY and QQQ were below their 50-day — the cash-secured
verdict tested the cash caps and nothing else."""
from __future__ import annotations

import pytest

from tradepro_strategies import income_spreads as I


def _ctx(*, want="want", spy=True, qqq=True, sector=True, naked=0, cash=100_000, reserve=10_000):
    rule = {"spy_above_50d": spy, "qqq_above_50d": qqq, "naked_short_puts": naked,
            "sector_above_50d": lambda etf: sector}
    rg = {"want_to_own": {"AAA": want} if want else {}, "cash_available_usd": cash, "cash_reserve_usd": reserve}
    return {"s": dict(I.DEFAULTS, _risk_guardrails=rg), "csp_rule": rule}


def test_every_condition_met_allows_it():
    assert I.owner_csp_rule("AAA", 100.0, "2027-01-15", _ctx()) == []


@pytest.mark.parametrize("kw, needle", [
    ({"want": None}, "not on your want-to-own list"),
    ({"spy": False}, "market in a downtrend: SPY below, QQQ above"),
    ({"qqq": None}, "could not be read"),
    ({"sector": False}, "sector gate fails"),
    ({"sector": None}, "sector gate could not be read"),
    ({"naked": 2}, "2 uncovered short puts already open (limit 2)"),
    ({"naked": None}, "open puts could not be read"),
    ({"cash": None}, "cash available is not recorded"),
    ({"cash": 15_000}, "does not cover $10,000"),
])
def test_one_failed_or_unread_condition_refuses_it(kw, needle):
    fails = I.owner_csp_rule("AAA", 100.0, "2027-01-15", _ctx(**kw))
    assert len(fails) == 1 and needle in fails[0]


def test_inputs_never_read_is_a_refusal_not_a_pass():
    ctx = _ctx()
    del ctx["csp_rule"]
    assert I.owner_csp_rule("AAA", 100.0, "2027-01-15", ctx)


def test_the_put_is_withdrawn_from_the_row_and_the_cash_verdict_is_kept():
    row = {"expiry": "2027-01-15", "csp": {"eligible": True, "why": "cash permits", "short_strike": 100.0,
                                           "instruction_hint": "SELL 1 × AAA 100P"}}
    I.apply_owner_csp_rule(row, "AAA", _ctx(spy=False, qqq=False))
    c = row["csp"]
    assert c["eligible"] is False and c["why"].startswith("owner_csp_rule: market in a downtrend")
    assert c["cash_verdict"] == "cash permits" and "instruction_hint" not in c


def test_an_allowed_put_is_left_alone():
    row = {"expiry": "2027-01-15", "csp": {"eligible": True, "why": "cash permits", "short_strike": 100.0}}
    assert I.apply_owner_csp_rule(row, "AAA", _ctx())["csp"]["eligible"] is True


def test_the_book_inputs_count_only_uncovered_puts():
    art = {"put_book": {"rows": [{"structure": "credit_spread"}, {"structure": "short_put"}, {}]}}
    got = I.csp_rule_inputs(art, above_50d=lambda sym: sym != "QQQ")
    assert got["naked_short_puts"] == 2 and got["spy_above_50d"] is True and got["qqq_above_50d"] is False
    assert I.csp_rule_inputs({}, above_50d=lambda sym: None)["naked_short_puts"] is None
