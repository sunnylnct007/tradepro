"""The owner's short-put limits (build pack 13 Nov 2026): 50% of account value
in total, 20% per sector, 10% per name. One answer every screen reads."""
from tradepro_strategies.cli.live_risk import put_limits

ROWS = [{"symbol": "NVDA", "strike": 150, "qty": -10},   # $150k
        {"symbol": "MU", "strike": 100, "qty": -5}]      # $50k


def test_the_13_nov_book_is_breached_and_blocks_new_puts():
    out = put_limits(ROWS, nav_usd=260_000, sectors={"NVDA": "Tech", "MU": "Tech"})
    assert out["status"] == "breached" and out["new_puts_allowed"] is False
    assert any("total strike value" in b for b in out["breaches"])     # 200k > 130k
    assert any(b.startswith("Tech") for b in out["breaches"])          # 200k > 52k
    assert any(b.startswith("NVDA") for b in out["breaches"])          # 150k > 26k


def test_inside_the_limits_allows_new_puts():
    out = put_limits([{"symbol": "KO", "strike": 60, "qty": -1}], nav_usd=260_000)
    assert out["status"] == "within" and out["new_puts_allowed"] is True


def test_no_account_value_means_no_new_puts():
    out = put_limits(ROWS, nav_usd=None)
    assert out["status"] == "unknown" and out["new_puts_allowed"] is False


def test_the_owner_recorded_account_value_comes_before_the_fixed_figure_on_the_job():
    from datetime import date
    from tradepro_strategies.cli.live_risk import resolve_nav
    today = date(2026, 12, 7)
    v, src = resolve_nav({"account_value_usd": 300000, "account_value_as_of": "2026-12-07"}, 200000.0, today)
    assert v == 300000 and src == "owner-recorded account value (as of 2026-12-07)"
    v, src = resolve_nav({"account_value_usd": 300000, "account_value_as_of": "2026-11-20"}, 200000.0, today)
    assert v == 300000 and "17 days old — refresh it" in src
    v, src = resolve_nav({}, 200000.0, today)
    assert v == 200000.0 and "not refreshed from the account" in src
    assert resolve_nav(None, None, today) == (None, "not supplied")


def test_account_value_is_an_owner_input_with_a_reason_and_a_date():
    from datetime import date
    from tradepro_strategies import owner_inputs as OI
    store = {}
    out = OI.apply("account_value_usd", "300000", reason="from the IBKR account screen", read=store.get,
                   write=store.__setitem__, today=date(2026, 12, 7))
    assert store["risk_guardrails"] == {"account_value_usd": 300000.0, "account_value_as_of": "2026-12-07"}
    assert out["changed"]["target"] == "risk_guardrails.account_value_usd"
    import pytest
    with pytest.raises(OI.OwnerInputError):
        OI.validate("account_value_usd", 0, "x", None)
