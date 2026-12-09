"""The nightly one-file panel snapshot: the same numbers as the store, read in
one request, refused when it is old or does not match its own label.

9 Dec 2026: the rotation backtest read ~32,000 monthly partitions from S3 on
the MCP server and was still loading after 25 minutes."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from tradepro_strategies import momentum_rotation as M
from tradepro_strategies import panel_snapshot as PS

N = 320


def _bars(seed: int, start="2025-01-01", n=N, factor=1.0):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(start, periods=n, tz="UTC")
    close = 100 * np.exp(np.cumsum(rng.normal(0.0005, 0.01, n)))
    return pd.DataFrame({"open": close * 0.99, "close": close, "volume": 1e6 + seed,
                         "adj_factor": factor}, index=idx)


DATA = {"SPY": _bars(1), "AAA": _bars(2, factor=0.5), "BBB": _bars(3, start="2025-06-02", n=200), "XLK": _bars(4)}


def _loader(sym, fetched_by="x"):
    return DATA.get(sym)


def _store(tmp_path, mirror=None):
    return SimpleNamespace(base_dir=tmp_path, _s3=mirror)


def test_build_write_read_round_trips_and_is_labelled(tmp_path):
    df, meta = PS.build(["SPY", "AAA", "BBB", "NOPE"], loader=_loader)
    assert meta["symbols"] == ["AAA", "BBB", "SPY"] and meta["missing"] == ["NOPE"]
    assert meta["rows"] == len(df) == N + N + 200
    out = PS.write(df, meta, store=_store(tmp_path))
    assert out["shared_store"] is False and out["pushed_to_shared_store"] is False and out["symbols"] == 3
    got = PS.read(store=_store(tmp_path))
    assert got is not None and got[1]["last_date"] == meta["last_date"] and len(got[0]) == meta["rows"]


def test_an_empty_build_refuses_to_write():
    with pytest.raises(RuntimeError):
        PS.build(["NOPE"], loader=_loader)


def test_an_old_snapshot_or_one_that_disagrees_with_its_label_is_not_used(tmp_path):
    df, meta = PS.build(["SPY", "AAA"], loader=_loader)
    PS.write(df, meta, store=_store(tmp_path))
    later = datetime.now(timezone.utc) + timedelta(days=PS.MAX_AGE_DAYS + 1)
    assert PS.read(store=_store(tmp_path), now=later) is None
    PS.write(df.iloc[:-5], meta, store=_store(tmp_path))              # rows no longer match the label
    assert PS.read(store=_store(tmp_path)) is None
    assert PS.read(store=_store(tmp_path / "nothing-here")) is None   # no snapshot at all


def test_the_shared_store_is_asked_once_per_file_and_a_failure_is_not_fatal(tmp_path):
    calls = []

    class Mirror:
        def upload(self, path):
            calls.append(("up", path.name)); return True

        def refresh_if_newer(self, path):
            calls.append(("head", path.name)); return False

        def download(self, path):
            calls.append(("get", path.name)); raise RuntimeError("store unreachable")
    df, meta = PS.build(["SPY"], loader=_loader)
    out = PS.write(df, meta, store=_store(tmp_path, Mirror()))
    assert out["pushed_to_shared_store"] is True and [c[0] for c in calls] == ["up", "up"]
    calls.clear()
    assert PS.read(store=_store(tmp_path, Mirror())) is not None
    assert calls == [("head", "daily_panel.json"), ("head", "daily_panel.parquet")]
    assert PS.read(store=_store(tmp_path / "cold", Mirror())) is None  # download failed: None, not an exception


def test_panels_from_the_snapshot_equal_panels_from_the_store(monkeypatch):
    from tradepro_strategies import daily_bars
    monkeypatch.setattr(daily_bars, "load_daily", _loader)
    monkeypatch.setattr(M, "_snapshot", lambda ttl_s=600.0: None)
    slow = M.load_panels(["AAA", "BBB", "NOPE"], {"AAA": "T", "BBB": "T"})
    assert slow.source == "bar store" and slow.missing == ["NOPE"]

    snap = PS.build(["SPY", "AAA"], loader=_loader)                   # BBB is NOT in the snapshot
    fast = M.panels_from_snapshot(snap, ["AAA", "BBB", "NOPE"], {"AAA": "T", "BBB": "T"}, loader=_loader)
    assert fast.missing == ["NOPE"] and "nightly snapshot" in fast.source and "1 name(s) read from the bar store" in fast.source
    assert list(fast.adj_close.columns) == list(slow.adj_close.columns) == ["AAA", "BBB"]
    assert fast.dates.equals(slow.dates)
    for name in ("adj_close", "adj_open", "raw_close", "volume"):
        pd.testing.assert_frame_equal(getattr(fast, name), getattr(slow, name), check_freq=False, check_names=False)
    pd.testing.assert_series_equal(fast.spy, slow.spy, check_freq=False, check_names=False)
    assert fast.adj_close["AAA"].iloc[-1] == pytest.approx(DATA["AAA"]["close"].iloc[-1] * 0.5)


def test_a_snapshot_missing_spy_or_most_names_is_not_used():
    assert M.panels_from_snapshot(PS.build(["AAA"], loader=_loader), ["AAA"], {}) is None
    many = [f"Z{i}" for i in range(M.SNAPSHOT_MAX_GAPS + 1)]
    assert M.panels_from_snapshot(PS.build(["SPY", "AAA"], loader=_loader), many, {}) is None


def test_load_panels_uses_the_snapshot_when_there_is_one(monkeypatch):
    from tradepro_strategies import daily_bars
    monkeypatch.setattr(daily_bars, "load_daily", lambda *a, **k: (_ for _ in ()).throw(AssertionError("store read")))
    monkeypatch.setattr(M, "_snapshot", lambda ttl_s=600.0: PS.build(["SPY", "AAA", "BBB"], loader=_loader))
    P = M.load_panels(["AAA", "BBB"], {})
    assert P.source.startswith("nightly snapshot built") and P.adj_close.shape == (N, 2)


def test_the_status_says_whether_a_reader_would_use_it(tmp_path):
    assert PS.status(store=_store(tmp_path))["present"] is False
    df, meta = PS.build(["SPY", "AAA"], loader=_loader)
    PS.write(df, meta, store=_store(tmp_path))
    st = PS.status(store=_store(tmp_path))
    assert st["present"] is True and st["usable"] is True and st["symbols"] == 2 and st["last_date"] == meta["last_date"]
    old = PS.status(store=_store(tmp_path), now=datetime.now(timezone.utc) + timedelta(days=PS.MAX_AGE_DAYS + 1))
    assert old["usable"] is False and "not used" in old["note"]
