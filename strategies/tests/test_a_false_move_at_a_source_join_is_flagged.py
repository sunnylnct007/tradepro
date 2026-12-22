"""19 Dec 2026: a stale copy of the bar store held dividend-adjusted Yahoo rows
beside raw IBKR rows for the sector funds. XLU moved 2.8% in one session at a
join, a move that never traded. SECTOR_WASHOUT_FORWARD_V1 triggers on "fund
down 5% in 10 days", so a false move at a join must be found before it fires.
"""
import numpy as np
import pandas as pd

from tradepro_strategies.cli import bar_cache_seam_check as sc


def _series(jump_at=None, jump=0.0, switch_at=None, n=120):
    idx = pd.bdate_range("2025-01-02", periods=n)
    rng = np.random.default_rng(3)
    r = rng.normal(0, 0.006, n)
    if jump_at is not None:
        r[jump_at] = jump
    close = 40 * np.exp(np.cumsum(r))
    src = np.array(["yfinance"] * n, dtype=object)
    if switch_at is not None:
        src[switch_at:] = "ibkr_web"
    return pd.DataFrame({"close": close, "source": src}, index=idx)


def test_a_large_move_at_a_join_is_flagged_and_named():
    df = _series(jump_at=90, jump=0.028, switch_at=90)
    flags = sc.join_flags(df)
    assert [f["session"] for f in flags] == [str(df.index[90])[:10]]
    assert flags[0]["from_source"] == "yfinance" and flags[0]["to_source"] == "ibkr_web"
    assert flags[0]["move_pct"] > 3 * flags[0]["sigma_60d_pct"]


def test_the_same_move_away_from_a_join_is_not_flagged():
    assert sc.join_flags(_series(jump_at=90, jump=0.028, switch_at=100)) == []


def test_a_join_with_an_ordinary_move_is_not_flagged():
    assert sc.join_flags(_series(switch_at=90)) == []


def test_yahoo_decides_whether_a_flagged_move_traded():
    df = _series(jump_at=90, jump=0.028, switch_at=90)
    flags = sc.join_flags(df)
    same = pd.DataFrame({"close": df["close"]})
    assert sc.confirm([dict(f) for f in flags], same)[0]["false_move"] is False
    flat = same.copy()
    flat.iloc[90:] = flat.iloc[90:] / np.exp(0.028)          # Yahoo saw no such move
    assert sc.confirm([dict(f) for f in flags], flat)[0]["false_move"] is True
    assert sc.confirm([dict(f) for f in flags], None)[0]["false_move"] is None


def test_the_step_fails_on_a_false_move_and_on_one_yahoo_cannot_confirm():
    df = _series(jump_at=90, jump=0.028, switch_at=90)

    class Reader:
        def read(self, sym, asset, res, fetched_by=None):
            return type("F", (), {"df": df if sym != "NONE" else None})()

    flat = pd.DataFrame({"close": df["close"]})
    flat.iloc[90:] = flat.iloc[90:] / np.exp(0.028)
    rc, out = sc.run(["XLU", "NONE"], reader=Reader(), yahoo_of=lambda s: flat)
    assert rc == 1 and list(out["false_moves"]) == ["XLU"] and out["no_bars"] == ["NONE"]
    rc, out = sc.run(["XLU"], reader=Reader(), yahoo_of=lambda s: None)
    assert rc == 1 and list(out["unconfirmed"]) == ["XLU"]
    rc, out = sc.run(["XLU"], reader=Reader(), yahoo_of=lambda s: pd.DataFrame({"close": df["close"]}))
    assert rc == 0 and out["real_moves_at_a_join"] == 1


def test_a_recent_join_flag_is_found_inside_the_window_only():
    df = _series(jump_at=115, jump=0.028, switch_at=115)
    assert sc.recent_join_flag(df, 11)["session"] == str(df.index[115])[:10]
    assert sc.recent_join_flag(df, 3) is None


def test_the_nightly_harvest_runs_the_check_after_the_rewrite():
    from tradepro_strategies.cli.harvest_daily import FOLLOW_UPS
    names = [n for n, _m, _a in FOLLOW_UPS]
    assert names.index("tradepro-bar-cache-seam-check") == names.index("tradepro-bar-cache-reconvention") + 1


def test_a_reviewed_flag_is_counted_not_failed_and_excuses_only_its_own_session(monkeypatch):
    """22 Dec 2026: two flags on real move days were read and accepted."""
    df = _series(jump_at=90, jump=0.028, switch_at=90)

    class Reader:
        def read(self, sym, asset, res, fetched_by=None):
            return type("F", (), {"df": df})()

    flat = pd.DataFrame({"close": df["close"]})
    flat.iloc[90:] = flat.iloc[90:] / np.exp(0.028)
    session = str(df.index[90])[:10]
    monkeypatch.setattr(sc, "REVIEWED", {("XLU", session): "read"})
    rc, out = sc.run(["XLU", "XLK"], reader=Reader(), yahoo_of=lambda s: flat)
    assert rc == 1 and list(out["false_moves"]) == ["XLK"] and list(out["reviewed"]) == ["XLU"]
    rc, out = sc.run(["XLU"], reader=Reader(), yahoo_of=lambda s: flat)
    assert rc == 0 and len(out["reviewed"]["XLU"]) == 1
