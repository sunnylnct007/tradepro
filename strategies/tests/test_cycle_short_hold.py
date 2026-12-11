"""CYCLE_AND_SHORT_HOLD_V1 — the harness, and a placebo through its grading."""
from __future__ import annotations

import numpy as np
import pandas as pd

from tradepro_strategies import cycle_short_hold as C
from tradepro_strategies import red_green_timing as RG


def _walk(seed: int, n: int = 3300, vol: float = 0.02, start: str = "2012-06-01") -> pd.DataFrame:
    g = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(g.normal(0, vol, n)))
    o = np.concatenate([[100.0], c[:-1]])
    idx = pd.bdate_range(start, periods=n)
    return pd.DataFrame({"open": o, "high": np.maximum(o, c) * 1.004, "low": np.minimum(o, c) * 0.996, "close": c}, index=idx)


def _labels(df, kind="market"):
    return pd.Series(kind, index=df.index)


def test_strike_step_follows_the_registered_table():
    assert C.strike_step(250, "MU") == 5 and C.strike_step(120, "MU") == 2.5 and C.strike_step(30, "MU") == 1
    assert C.strike_step(30, "SPY") == 5


def test_earnings_arrays_mark_the_last_close_before_and_the_sessions_to_the_next():
    idx = pd.bdate_range("2024-01-01", periods=10)
    E = C.earnings_arrays(idx, [str(idx[5].date())])
    assert E["pre"][4] and E["pre"].sum() == 1
    assert E["to_next"][3] == 2 and E["to_next"][5] == np.inf and E["since"][6] == 1
    assert not C.earnings_arrays(idx, [])["known"].any()


def test_f_trade_exits_on_the_registered_rules_and_never_opens_into_earnings():
    df = _walk(1)
    ed = [str(df.index[i].date()) for i in range(300, len(df), 63)]
    T = C.f_frame("MU", df, _labels(df), ed, 0.1)
    assert set(T["reason"]) <= {"stop", "earnings", "green1", "green2", "expiry"}
    assert {"stop", "earnings", "green1", "green2"} <= set(T["reason"])
    assert (T["days"] >= 1).all() and (T["days"] <= C.F_LIFE).all()
    E = C.earnings_arrays(df.index, ed)
    assert (E["to_next"][T["pos"].to_numpy()] >= C.EARN_MIN_SESSIONS).all()
    H = C.f_frame("MU", df, _labels(df), ed, 0.1, hold=True)
    assert set(H["reason"]) <= {"stop", "earnings", "expiry"} and H["days"].mean() > T["days"].mean()


def test_a_higher_haircut_only_lowers_the_result_and_mid_ignores_it():
    df = _walk(2)
    a, b = C.f_frame("MU", df, _labels(df), None, 0.0), C.f_frame("MU", df, _labels(df), None, 0.5)
    assert b["pnl"].mean() < a["pnl"].mean()
    assert abs(a["pnl"].mean() - a["pnl_mid"].mean()) < 0.02          # only commissions apart


def test_an_entry_reads_nothing_past_its_close():
    df = _walk(3)
    T = C.f_frame("MU", df, _labels(df), None, 0.1)
    cut = df.iloc[:2000]
    T2 = C.f_frame("MU", cut, _labels(cut), None, 0.1)
    both = T2.index
    assert np.allclose(T.loc[both, "credit"], T2["credit"]) and (T.loc[both, "red"] == T2["red"]).all()


def test_placebo_random_walk_shows_no_red_entry_edge_and_no_cycle_edge():
    """Prices with no timing effect by construction. F against F0 must come
    out near nil. CYCLE against HOLD at mid does NOT: the model shows up to
    about 1% of width on random walks (Amendment 3), which is why its bar is
    2% and t of 3. This test pins that bias so a change to it is seen."""
    diffs, gains = [], []
    for seed in range(4):
        frames, evs = [], []
        for k, s in enumerate(C.SINGLES):
            df = _walk(100 * seed + k)
            g = np.random.default_rng(seed * 7 + k)
            lab = pd.Series(g.choice(["market", "sector", "idiosyncratic", "quiet"], len(df)), index=df.index)
            frames.append(C.f_frame(s, df, lab, None, 0.0))
            evs.append(C.d4_events(s, df, lab, None, 0.0))
        diffs.append(C.f_grade(pd.concat(frames))["F_vs_F0"])
        gains.append(C.d4_grade(pd.concat(evs))["gain_at_mid"])
    assert all(abs(d["diff"]) < 0.01 and abs(d["t"]) < 3 for d in diffs), diffs
    assert all(-0.005 < g["mean"] < C.D_EDGE - 0.005 for g in gains), gains


def test_d4_event_is_the_first_red_close_three_quarters_captured_with_five_sessions_left():
    df = _walk(5)
    Ev = C.d4_events("AAA", df, _labels(df), None, 0.2)
    assert len(Ev) > 50
    assert (Ev["value_share_of_credit"] <= C.D_CAPTURED + 1e-9).all() and (Ev["sessions_left"] >= C.D_MIN_LEFT).all()
    r = df["close"].pct_change()
    assert (r.loc[Ev.index] < 0).all()
    # costs: a cycle that never resells only pays to buy back what would have expired
    nr = Ev[~Ev["resold"]]
    assert (nr["gain"] < nr["buyback_mid"]).all() and (nr["gain"] < 0).mean() > 0.9


def test_haircut_is_the_gap_between_mid_and_bid_ask_as_a_share_of_mid():
    s, lg = {"bid": 1.9, "ask": 2.1}, {"bid": 0.9, "ask": 1.1}
    assert abs(C._hair(s, lg) - 0.2) < 1e-9
    assert C._hair({"bid": 1.0, "ask": 1.0}, {"bid": 1.0, "ask": 1.0}) is None
