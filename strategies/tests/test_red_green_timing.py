"""RED_GREEN_TIMING_V1 harness (gates: strategies/RED_GREEN_TIMING_GATES_V1.md)."""
import math

import numpy as np
import pandas as pd

from tradepro_strategies import red_green_timing as R
from tradepro_strategies.spread_candidates import trend_of


def _df(c, start="2012-01-02"):
    c = np.asarray(c, float)
    idx = pd.bdate_range(start, periods=len(c))
    return pd.DataFrame({"open": c, "high": c * 1.005, "low": c * 0.995, "close": c}, index=idx)


def _walk(seed, n=1500, vol=0.012):
    rng = np.random.default_rng(seed)
    return 100 * np.exp(np.cumsum(rng.normal(0.0002, vol, n)))


def test_trend_labels_match_the_desks_trend_of_at_every_session():
    c = pd.Series(_walk(1))
    lab = R.trend_labels(c)
    for i in (230, 400, 777, 1200, 1499):
        assert lab.iloc[i] == trend_of(c.to_numpy()[: i + 1])["label"]
    assert lab.iloc[:219].isna().all()


def test_cost_at_expiry_is_the_share_of_width_lost_and_strikes_sit_in_sigma_units():
    df = _df(_walk(2))
    f = R.name_frame("XYZ", df, None, df)
    t = 600
    c, dvol = df["close"].iloc[t], df["close"].pct_change().iloc[t - 19: t + 1].std()
    sig = dvol * math.sqrt(R.LIFE)
    ks, kl = c * (1 - 0.85 * sig), c * (1 - 1.35 * sig)
    end = df["close"].iloc[t + R.LIFE]
    want = min(max((ks - end) / (ks - kl), 0), 1)
    assert abs(f["cost_put"].iloc[t] - want) < 1e-12
    assert f["cost_put"].iloc[-R.LIFE:].isna().all()          # no full life ahead: no trade
    assert f["cost_put"].dropna().between(0, 1).all() and f["cost_call"].dropna().between(0, 1).all()


def test_no_feature_or_entry_flag_reads_past_the_close():
    c = _walk(3)
    a, b = _df(c), _df(np.concatenate([c[:900], c[900:] * 1.5]))     # the future differs after row 900
    ref = _df(_walk(4))
    fa, fb = R.name_frame("XYZ", a, ref, ref), R.name_frame("XYZ", b, ref, ref)
    ahead = [k for k in fa.columns if k.startswith(("cost_", "touch_", "mcredit", "mpnl", "stopped", "mcost"))]
    known = [k for k in fa.columns if k not in ahead]
    pd.testing.assert_frame_equal(fa[known].iloc[:900], fb[known].iloc[:900])
    pd.testing.assert_frame_equal(fa[["mcredit_put", "mcost_put"]].iloc[:900], fb[["mcredit_put", "mcost_put"]].iloc[:900])


def test_entry_variants():
    n = 400
    rs = np.random.default_rng(5).normal(0, 0.002, n)
    rs[300] = 0.0                                                    # the sector is flat on day 300
    rs[320] = -0.03                                                  # and falls hard on day 320
    rc = rs.copy()
    rc[300] = -0.05                                                  # the stock falls alone
    c, s = 100 * np.cumprod(1 + rc), 100 * np.cumprod(1 + rs)
    f = R.name_frame("XYZ", _df(c), _df(s), _df(s))
    assert f["B_put"].iloc[300] and f["C_put"].iloc[300] and not f["D_put"].iloc[300]
    assert f["B_put"].iloc[320] and f["D_put"].iloc[320] and not f["C_put"].iloc[320]
    assert not f["B_call"].iloc[300]
    assert f["move_label"].iloc[300] == "idiosyncratic" and f["move_label"].iloc[320] == "sector"


def test_sector_sell_off_variant_needs_the_fund_8pct_under_its_20_session_high():
    n = 400
    c = np.full(n, 100.0)
    c[1::2] *= 0.999
    s = np.full(n, 100.0)
    s[350:] = 91.0
    f = R.name_frame("XYZ", _df(c), _df(s), _df(s))
    red = f["B_put"]
    assert f["E_put"].iloc[351:369][red.iloc[351:369]].all() and not f["E_put"].iloc[:350].any()


def _trades(n_names=6, seed=0, effect=0.0):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2014-01-02", periods=2600)
    rows = []
    for k in range(n_names):
        red = rng.random(len(idx)) < (0.40 + 0.03 * k)               # the dearer the name, the more red days
        cost = np.clip(rng.normal(0.12 + 0.03 * k, 0.25, len(idx)), 0, 1) - effect * red
        cost = np.clip(cost, 0, 1)
        rows.append(pd.DataFrame({"name": f"N{k}", "pos": np.arange(len(idx)), "cost_put": cost,
                                  "cost_call": cost, "red": red}, index=idx))
    return R.prepare(pd.concat(rows).sort_index(kind="stable"))


def test_a_real_saving_passes_and_noise_does_not():
    for effect, want in ((0.06, True), (0.0, False)):
        T = _trades(effect=effect)
        red, allm = T["red"].to_numpy(), np.ones(len(T), bool)
        s = R.contrast(T, "dm_put", red, allm)
        assert R.passes(s, R.T_RULE, R.independent(T, red)) is want


def test_a_dearer_name_with_more_red_days_does_not_pass_for_a_timing_effect():
    T = _trades(effect=0.0)
    red, allm = T["red"].to_numpy(), np.ones(len(T), bool)
    raw = T.loc[red, "cost_put"].mean() - T["cost_put"].mean()
    assert raw > 0.001                                               # raw, red days look dearer: they sit in dearer names
    assert abs(R.contrast(T, "dm_put", red, allm)["diff"]) < 0.004   # against each name's own mean there is nothing


def _random_walk_frames(seed, names=40, n=3700):
    rng = np.random.default_rng(seed)
    mk = rng.normal(0.0003, 0.009, n)
    spy = _df(100 * np.exp(np.cumsum(mk)), "2012-06-01")
    out = []
    for k in range(names):
        f = R.name_frame(f"N{k}", _df(100 * np.exp(np.cumsum(0.9 * mk + rng.normal(0, 0.014, n))), "2012-06-01"), spy, spy)
        out.append(f[f["pos"] >= R.MIN_BARS])
    return pd.concat(out).sort_index(kind="stable")


def test_placebo_random_walk_prices_show_no_timing_edge():
    """Amendment 2. A within-month comparison reported t = −19 on these."""
    out = R.evaluate(_random_walk_frames(42), do_mine=False)
    for side in ("put", "call"):
        b = out[side]["variants"][1]
        assert out[side]["rule_B"] == "does not add edge"
        assert abs(b["vs_A"]["diff"]) < 0.01 and abs(b["vs_A"]["t"]) < 3


def test_independent_counts_only_trades_a_full_life_apart_in_the_same_name():
    T = pd.DataFrame({"name": ["A"] * 50 + ["B"] * 10, "pos": list(range(50)) + list(range(10))})
    assert R.independent(T, np.ones(60, bool)) == 3 + 1


def test_a_thin_cell_cannot_pass_whatever_its_t():
    s = {"diff": -0.2, "t": -9.0, "h1": -0.2, "h2": -0.2}
    assert not R.passes(s, 2.0, 29) and R.passes(s, 2.0, 30)
    assert not R.passes({**s, "h2": 0.01}, 2.0, 500)                 # must be lower in BOTH halves


def test_model_spread_is_worth_its_payoff_at_expiry_and_stops_at_three_times_credit():
    assert abs(float(R.bs(90.0, 100.0, 0.3, 0.0, "P")) - 10.0) < 1e-12
    p, c = float(R.bs(100.0, 100.0, 0.2, 0.5, "P")), float(R.bs(100.0, 100.0, 0.2, 0.5, "C"))
    assert abs(p - c) < 1e-9 and 5.5 < p < 5.7                       # parity at zero rate; ≈ 5.64
    n = 400
    c = np.full(n, 100.0)
    c[1::2] *= 1.004
    c[300:] *= 0.80                                                  # a crash one session after entry at 299
    f = R.name_frame("XYZ", _df(c), None, _df(c))
    assert f["stopped_put"].iloc[299] == 1.0 and f["cost_put"].iloc[299] == 1.0
    assert f["mpnl_stop_put"].iloc[299] < 0 and f["stopped_put"].iloc[100] == 0.0


def test_evaluate_end_to_end_reports_both_sides_and_a_verdict_line():
    spy = _df(_walk(10, 3400), "2012-06-01")
    frames = []
    for k in range(4):
        df = _df(_walk(20 + k, 3400, 0.018), "2012-06-01")
        f = R.name_frame(f"N{k}", df, spy, spy)
        frames.append(f[f["pos"] >= R.MIN_BARS])
    out = R.evaluate(pd.concat(frames).sort_index(kind="stable"), do_mine=True)
    for side in ("put", "call"):
        r = out[side]
        assert [v["variant"] for v in r["variants"]] == list("ABCDE")
        assert r["rule_B"] in ("ADDS EDGE", "does not add edge")
        assert r["variants"][0]["trades"] > r["variants"][1]["trades"] > 0
        assert r["filters"]["single"]["tried"] > 10 and r["filters"]["pair"]["tried"] > 50
        assert set(r["move_label"]["counts"]) == {"quiet", "idiosyncratic", "sector", "market", "unlabelled"}
