"""SPREAD_REAL_CHAIN_V1: strike picking on a captured chain, and the PASS rule."""
from tradepro_strategies import spread_real_chain as R


def _leg(k, bid, ask, delta):
    return {"strike": k, "bid": bid, "ask": ask, "delta": delta, "right": "P"}


CHAIN = [_leg(100, 3.0, 3.2, -0.40), _leg(95, 1.9, 2.1, -0.30), _leg(90, 0.9, 1.1, -0.20),
         _leg(85, 0.45, 0.55, -0.12), _leg(80, 0.2, 0.3, -0.06), _leg(105, 6, 6.4, -0.6)]


def test_delta_placements_and_long_leg_one_width_below():
    s = R.pick(CHAIN, 102.0, "d30")                    # width target 4.44% of 102 ≈ 4.5 → long 90
    assert s["short"] == 95 and s["long"] == 90 and s["width"] == 5
    assert abs(s["credit_mid"] - (2.0 - 1.0 - 2 * (0.03 + 0.0065))) < 1e-9
    assert abs(s["credit_natural"] - (1.9 - 1.1 - 2 * 0.0065)) < 1e-9
    assert R.pick(CHAIN, 102.0, "d20")["short"] == 90


def test_credit_placement_takes_the_farthest_strike_that_pays():
    # mid credit shares: 95/90 = 1.0/5 = 20%; 90/85 = 0.5/5 = 10%; 100/95 = 1.1/5 = 22%
    assert R.pick(CHAIN, 102.0, "cr20")["short"] == 95
    assert R.pick(CHAIN, 102.0, "cr15")["short"] == 95
    assert R.pick([_leg(90, 0.1, 0.2, -0.05), _leg(85, 0.05, 0.1, -0.02)], 102.0, "cr15") is None


def test_summary_pass_rule():
    u = lambda cr, be: {"placement": "d30", "symbol": "X", "credit_share": cr, "credit_share_natural": cr,
                        "break_even": be, "break_even_h1": be, "break_even_h2": be, "short_delta": -0.3}
    s = R.summarise([u(0.24, 0.14)] * 25)["d30"]
    assert s["verdict"] == "PASS" and s["credit_over_break_even"] == 1.71
    s = R.summarise([u(0.20, 0.14)] * 25)["d30"]
    assert s["verdict"] == "FAIL" and "1.5 × break-even" in s["why"][0]
    assert R.summarise([u(0.24, 0.14)] * 5)["d30"]["verdict"] == "INCONCLUSIVE"
