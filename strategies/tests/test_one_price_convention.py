"""Every stored daily row is RAW (split-adjusted only) with the dividend
adjustment in adj_factor (12 Nov 2026).

Histories interleaved IBKR rows (raw) with yfinance rows written
auto_adjust=True (dividend-adjusted) ~55 times per symbol, and adj_factor was
1.0 everywhere. Every switch was a false jump: ACN +68% on 2012-02-23. A
momentum ranking reads such a jump as a return.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from tradepro_strategies.cli.bar_cache_reconvention import convert, switch_jumps


def _yahoo(days, raw, factor):
    idx = pd.to_datetime(days)
    return pd.DataFrame({"open": raw, "high": raw, "low": raw, "close": raw,
                         "volume": [1] * len(raw), "adj close": np.array(raw) * factor,
                         "adj_factor": factor}, index=idx)


def _stored(days, closes, sources):
    idx = pd.DatetimeIndex([pd.Timestamp(d, tz="UTC") + pd.Timedelta(hours=14, minutes=30)
                            for d in days])
    c = np.array(closes, float)
    return pd.DataFrame({"open": c, "high": c, "low": c, "close": c, "volume": 1,
                         "adj_factor": 1.0, "source": sources}, index=idx)


DAYS = ["2025-01-02", "2025-01-03", "2025-01-06", "2025-01-07"]


def test_a_dividend_adjusted_yahoo_row_goes_back_to_raw():
    # raw 100 every day; yahoo's adjusted close is 80 (20% of dividends since)
    y = _yahoo(DAYS, [100.0] * 4, np.array([0.8] * 4))
    s = _stored(DAYS, [100, 80, 100, 80], ["ibkr_web", "yfinance", "ibkr_web", "yfinance"])
    assert switch_jumps(s)[0] == 1.0          # every switch was a >10% jump

    out, st = convert(s, y)
    assert list(out["close"]) == [100.0] * 4   # one scale
    assert np.allclose(out["adj_factor"], 0.8)
    assert switch_jumps(out)[0] == 0.0
    assert st["ibkr_kept"] == 2 and st["replaced"] == 2


def test_ibkr_prices_are_never_replaced():
    y = _yahoo(DAYS, [100.0] * 4, np.array([1.0] * 4))
    s = _stored(DAYS, [101, 100, 100, 100], ["ibkr_web", "ibkr", "ibkr_web", "ibkr_web"])
    out, _ = convert(s, y)
    assert out["close"].iloc[0] == 101.0


def test_missing_sessions_inside_the_span_are_filled_and_none_removed():
    y = _yahoo(DAYS, [100.0, 101, 102, 103], np.array([1.0] * 4))
    s = _stored([DAYS[0], DAYS[3]], [100, 103], ["ibkr_web", "ibkr_web"])
    out, st = convert(s, y)
    assert st["gap_filled"] == 2
    assert len(out) == 4 and out.index.is_monotonic_increasing
    assert [str(t)[:10] for t in out.index] == DAYS
    # filled rows sit on the existing yfinance timestamp convention (NY midnight)
    assert out.index[1].tz is not None


def test_the_provider_now_writes_raw_with_the_factor():
    from tradepro_strategies.bar_cache.providers.yfinance_provider import YFinanceProvider
    df = _yahoo(DAYS, [100.0] * 4, np.array([0.9] * 4))
    df.columns = ["Open", "High", "Low", "Close", "Volume", "Adj Close", "x"]
    df = df.drop(columns="x")
    n = YFinanceProvider._normalise(df)
    assert np.allclose(n["close"], 100.0)
    assert np.allclose(n["adj_factor"], 0.9)
    assert "adj close" not in n.columns


def test_volume_comes_from_yahoo_even_on_ibkr_rows():
    y = _yahoo(DAYS, [100.0] * 4, np.array([1.0] * 4))
    y["volume"] = [500, 600, 700, 800]
    s = _stored(DAYS, [100] * 4, ["ibkr_web"] * 4)
    s["volume"] = [3500, 4200, 4900, 5600]          # 7x off, as MU was
    out, _ = convert(s, y)
    assert list(out["volume"]) == [500, 600, 700, 800]
    assert list(out["close"]) == [100.0] * 4


# ── the nightly step (9 Dec 2026): 93 of 220 names were never converted ──

from datetime import datetime, timezone
from types import SimpleNamespace

from tradepro_strategies.cli import bar_cache_reconvention as RC

OLD = ["2026-11-09", "2026-11-10", "2026-12-07", "2026-12-08"]


def test_a_series_with_no_factor_before_the_first_rewrite_was_never_converted():
    never = _stored(OLD, [50, 51, 52, 53], ["yfinance", "yfinance", "ibkr_web", "ibkr_web"])
    assert RC.never_converted(never)
    done = never.copy()
    done["adj_factor"] = [0.97, 0.97, 1.0, 1.0]
    assert not RC.never_converted(done)
    # a raw yahoo row written last week with its factor does not make the old rows converted
    mixed = never.copy()
    mixed["adj_factor"] = [1.0, 1.0, 0.99, 1.0]
    assert RC.never_converted(mixed)
    # a name first harvested after the rewrite: judged on what it has
    assert RC.never_converted(_stored(OLD[2:], [10, 11], ["ibkr_web", "ibkr_web"]))


class _Reader:
    def __init__(self, tmp_path, series):
        self.base_dir, self.series, self._s3 = tmp_path, series, None

    def read(self, sym, asset, res, fetched_by=None):
        return SimpleNamespace(df=self.series.get(sym))


def _never():
    return _stored(OLD, [50, 51, 52, 53], ["yfinance", "yfinance", "ibkr_web", "ibkr_web"])


def test_the_nightly_step_rewrites_each_name_once_and_keeps_to_its_limit(tmp_path):
    done = _never()
    done["adj_factor"] = [0.97, 0.97, 1.0, 1.0]
    R = _Reader(tmp_path, {"AAA": _never(), "BBB": _never(), "CCC": _never(), "DONE": done})
    calls = []

    def one(sym, reader, dry_run):
        calls.append(sym)
        return {"no_yahoo": False, "replaced": 2, "gap_filled": 0}

    now = datetime(2026, 12, 9, 22, tzinfo=timezone.utc)
    rc, out = RC.run_pending(["AAA", "BBB", "CCC", "DONE", "NEW"], limit=2, reader=R, one=one, now=now)
    assert rc == 0 and out["converted"] == ["AAA", "BBB"] and out["left_for_next_run"] == ["CCC"]
    assert out["in_convention"] == ["DONE"] and out["no_bars"] == ["NEW"]
    assert set(RC.read_ledger(R)) == {"AAA", "BBB", "DONE"}          # NEW has no bars: asked again later
    rc, out = RC.run_pending(["AAA", "BBB", "CCC", "DONE", "NEW"], limit=2, reader=R, one=one, now=now)
    assert out["converted"] == ["CCC"] and calls == ["AAA", "BBB", "CCC"] and out["already_recorded"] == 3


def test_a_rewrite_that_reads_back_short_or_had_no_yahoo_is_not_recorded_and_fails(tmp_path):
    R = _Reader(tmp_path, {"SHRUNK": _never(), "NOY": _never(), "BOOM": _never()})

    def one(sym, reader, dry_run):
        if sym == "SHRUNK":
            reader.series[sym] = reader.series[sym].iloc[:2]
        if sym == "BOOM":
            raise RuntimeError("s3 down")
        return {"no_yahoo": sym == "NOY"}

    rc, out = RC.run_pending(["SHRUNK", "NOY", "BOOM"], reader=R, one=one)
    assert rc == 1 and set(out["failed"]) == {"SHRUNK", "NOY", "BOOM"} and out["converted"] == []
    assert "NOT recorded" in out["failed"]["SHRUNK"] and RC.read_ledger(R) == {}


def test_a_dry_run_records_nothing(tmp_path):
    R = _Reader(tmp_path, {"AAA": _never()})
    rc, out = RC.run_pending(["AAA"], reader=R, one=lambda s, r, d: {"no_yahoo": False}, dry_run=True)
    assert rc == 0 and out["converted"] == ["AAA"] and RC.read_ledger(R) == {}


def test_the_asset_class_funds_are_harvested():
    from tradepro_strategies.universe import BENCHMARK_EXTRAS
    assert {"DBC", "IEF", "LQD", "VNQ", "BIL", "SHY", "TIP", "UUP", "VIXY"} <= set(BENCHMARK_EXTRAS)


def test_funds_are_converted_before_single_stocks(tmp_path):
    """10 Dec 2026: the queue ran alphabetically, so GLD (a 20-month gap) and
    the sector funds waited behind every stock from A to F."""
    R = _Reader(tmp_path, {s: _never() for s in ("AAA", "BBB", "GLD", "XLE", "ZZZ")})
    calls = []

    def one(sym, reader, dry_run):
        calls.append(sym)
        return {"no_yahoo": False}

    rc, out = RC.run_pending(["AAA", "BBB", "GLD", "XLE", "ZZZ"], limit=3, reader=R, one=one)
    assert rc == 0 and calls == ["GLD", "XLE", "AAA"] and out["left_for_next_run"] == ["BBB", "ZZZ"]
    assert {"GLD", "DBC", "VNQ", "IEF", "LQD", "HYG", "TLT", "XLE", "BIL"} <= RC.priority_symbols()


def test_history_before_a_late_first_bar_is_added_back_to_the_floor_and_labelled():
    """10 Dec 2026: IBKR served IEF and SHY from Aug 2017 only; the funds are
    older, so a rule's bond and cash legs had no 2008."""
    days = ["2005-12-30", "2006-01-03", "2006-01-04", "2025-01-02", "2025-01-03"]
    y = _yahoo(days, [90.0, 91, 92, 100, 101], np.array([0.5, 0.5, 0.5, 1.0, 1.0]))
    s = _stored(days[3:], [100, 101], ["ibkr_web", "ibkr_web"])
    out, st = convert(s, y)
    assert st["early_filled"] == 2 and st["gap_filled"] == 0
    assert [str(t)[:10] for t in out.index] == days[1:]            # not before the floor
    assert list(out["source"]) == ["yfinance", "yfinance", "ibkr_web", "ibkr_web"]
    assert list(out["close"]) == [91.0, 92.0, 100.0, 101.0] and list(out["adj_factor"][:2]) == [0.5, 0.5]
    same, st2 = convert(s, y, early_floor=None)
    assert len(same) == 2 and st2["early_filled"] == 0


def test_the_repair_replaces_only_ibkr_rows_far_from_yahoo_raw():
    """22 Dec 2026, APH: IBKR rows from before a 2-for-1 split stayed at 160
    between yahoo rows at 80. The nightly step keeps IBKR rows; the named
    repair replaces the ones far from yahoo's raw close and no others."""
    y = _yahoo(DAYS, [80.0, 81.0, 82.0, 83.0], np.array([1.0] * 4))
    s = _stored(DAYS, [160, 81, 164, 83.4], ["ibkr_web", "yfinance", "ibkr_web", "ibkr"])
    kept, st0 = convert(s, y)
    assert list(kept["close"]) == [160.0, 81.0, 164.0, 83.4] and st0["ibkr_replaced_far"] == 0   # default: untouched
    out, st = convert(s, y, ibkr_far_pct=3.0)
    assert list(out["close"]) == [80.0, 81.0, 82.0, 83.4]          # the near IBKR row keeps its own price
    assert list(out["source"]) == ["yfinance", "yfinance", "yfinance", "ibkr"]
    assert st["ibkr_replaced_far"] == 2 and st["ibkr_kept"] == 1 and switch_jumps(out)[0] == 0.0


def test_the_repair_is_refused_for_the_nightly_step_and_for_every_symbol():
    import pytest
    for argv in (["--pending", "--symbols", "APH", "--replace-ibkr-beyond-pct", "3"],
                 ["--all", "--replace-ibkr-beyond-pct", "3"],
                 ["--symbols", "APH", "--replace-ibkr-beyond-pct", "0.5"]):
        with pytest.raises(SystemExit):
            RC.main(argv)
