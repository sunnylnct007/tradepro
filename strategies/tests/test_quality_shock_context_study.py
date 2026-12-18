"""The context study's event builder and gates, on made-up prices."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backtests" / "studies"))
import quality_shock_context_v1 as q  # noqa: E402


def _panel(n=700):
    cal = pd.bdate_range("2017-01-02", periods=n)
    rng = np.random.default_rng(3)
    c = pd.DataFrame({s: 100 * np.cumprod(1 + rng.normal(.0005, .004, n)) for s in ("AAA", "BBB")}, index=cal)
    v = pd.DataFrame(1_000_000.0, index=cal, columns=c.columns)
    return cal, c, v


def test_first_per_keeps_the_first_event_in_each_gap():
    m = np.zeros((60, 1), bool)
    m[[5, 6, 20, 26, 50], 0] = True
    assert np.flatnonzero(q.first_per(m, 20)[:, 0]).tolist() == [5, 26, 50]


def test_shock_needs_the_fall_and_the_volume_and_is_tagged_against_its_sector():
    cal, c, v = _panel()
    i = 500
    c.iloc[i:, 0] *= .90                       # AAA falls 10% on session i, stays there
    c.iloc[i:, 1] *= .90                       # BBB falls the same but on ordinary volume
    v.iloc[i, 0] = 3_000_000.0
    spy = pd.Series(np.linspace(100, 160, len(cal)), index=cal)
    sec = pd.DataFrame({"XLK": np.linspace(100, 150, len(cal))}, index=cal)
    earn = {"AAA": (set(), {cal[i].year}), "BBB": (set(), set())}
    ev = q.build(c, v, c * .99, spy, sec, {"AAA": "XLK", "BBB": "XLK"}, earn, {})
    sh = ev[ev.kind == "shock"]
    assert sh.sym.tolist() == ["AAA"] and sh.date.iloc[0] == cal[i]
    r = sh.iloc[0]
    assert r.tag == "NEWS" and r.specific and r.sec_up and r.spy_up
    want = c.iloc[i + 10, 0] / c.iloc[i, 0] - 1 - q.COST
    assert abs(r.raw10 - want) < 1e-12 and np.isfinite(r.ex10) and np.isfinite(r.stop10)


def test_an_earnings_session_beside_the_fall_is_tagged_earnings_and_a_year_without_dates_unknown():
    cal, c, v = _panel()
    for j in (0, 1):
        c.iloc[500:, j] *= .90
        v.iloc[500, j] = 3_000_000.0
    spy = pd.Series(100.0, index=cal)
    ev = q.build(c, v, c, spy, pd.DataFrame(index=cal), {}, {"AAA": ({499}, {cal[500].year}), "BBB": (set(), set())}, {})
    tags = ev[ev.kind == "shock"].set_index("sym").tag.to_dict()
    assert tags == {"AAA": "EARNINGS", "BBB": "UNKNOWN"}


def _arm(mean, n, seed, start="2018-01-01"):
    rng = np.random.default_rng(seed)
    d = pd.bdate_range(start, periods=n)
    x = rng.normal(mean, .03, n)
    return pd.DataFrame({"date": d, "ex10": x, "raw10": x, "ex5": x, "raw5": x, "ex20": x, "raw20": x})


def test_a_thin_arm_is_underpowered_whatever_the_gap():
    out = q.verdict("h", _arm(.05, 400, 1), _arm(0, 120, 2), pd.Timestamp("2018-09-01"), "a", "b")
    assert out["verdict"] == "UNDERPOWERED" and out["gates"] == {"V0": False}


def test_a_clear_steady_gap_passes_and_a_small_one_fails_g1():
    mid = pd.Timestamp("2018-09-01")
    good = q.verdict("h", _arm(.03, 400, 1), _arm(0, 400, 2), mid, "a", "b")
    assert good["verdict"] == "PASS" and all(good["gates"].values())
    small = q.verdict("h", _arm(.004, 400, 1), _arm(0, 400, 2), mid, "a", "b")
    assert small["verdict"] == "FAIL" and not small["gates"]["G1"]


def test_a_worst_case_beyond_35pct_fails_g4_without_a_stop_arm():
    a = _arm(.03, 400, 1)
    a.loc[7, "raw10"] = -.5
    out = q.verdict("h", a, _arm(0, 400, 2), pd.Timestamp("2018-09-01"), "a", "b")
    assert out["verdict"] == "FAIL" and not out["gates"]["G4"]
