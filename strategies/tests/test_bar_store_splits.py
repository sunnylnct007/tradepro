"""A split after a month was written left that month in pre-split units (4 Dec 2026).

Providers adjust for splits as of the fetch. Settled months are never fetched
again and the open month's delta merge keeps its rows, so an 8-for-1 split read
as a 90% crash in every EMA, RSI and 200-day figure. These tests pin the repair
(in the store's data, so both readers see it) and the >50% unexplained-move check.
Synthetic tickers only.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

import pandas as pd
import pytest

import tradepro_strategies.bar_cache.asset_classes  # noqa: F401 — registers us_etf
from tradepro_strategies.bar_cache import splits as S
from tradepro_strategies.bar_cache.asset_class import get_asset_class
from tradepro_strategies.bar_cache.store import REWRITE_MARKER, BarStore


def _daily(rows):
    """rows: (YYYY-MM-DD, close[, volume]) — open = close, at the 13:30 UTC daily stamp."""
    idx = pd.DatetimeIndex([pd.Timestamp(r[0] + "T13:30Z") for r in rows])
    c = [float(r[1]) for r in rows]
    v = [int(r[2]) if len(r) > 2 else 1_000 for r in rows]
    return pd.DataFrame({"open": c, "high": c, "low": c, "close": c, "volume": v,
                         "adj_factor": 1.0, "source": "ibkr_web"}, index=idx)


SPLIT = S.Split(date(2026, 11, 20), 8.0)


def test_pre_split_rows_are_divided_and_volume_multiplied():
    df = _daily([("2026-11-18", 776, 100), ("2026-11-19", 755, 120), ("2026-11-20", 90, 1000), ("2026-11-23", 88, 900)])
    out, applied = S.adjust_for_splits(df, [SPLIT])
    assert applied and applied[0]["rows"] == 2
    assert out["close"].tolist() == pytest.approx([97.0, 94.375, 90.0, 88.0])
    assert out["volume"].tolist() == [800, 960, 1000, 900]
    assert S.unexplained_jumps(out, [SPLIT]) == []


def test_already_adjusted_history_is_left_alone():
    df = _daily([("2026-11-18", 97), ("2026-11-19", 94.4), ("2026-11-20", 90), ("2026-11-23", 88)])
    out, applied = S.adjust_for_splits(df, [SPLIT])
    assert applied == []
    assert out["close"].tolist() == df["close"].tolist()


def test_a_seam_where_older_months_were_fetched_after_the_split_is_not_divided_twice():
    """A backfill written after the split (adjusted) sits before a month written
    before it (unadjusted): only the unadjusted run is divided."""
    df = _daily([("2026-10-29", 95), ("2026-10-30", 96),          # adjusted (fetched after)
                 ("2026-11-02", 770), ("2026-11-19", 755),         # pre-split units
                 ("2026-11-20", 90)])
    out, applied = S.adjust_for_splits(df, [SPLIT])
    assert applied[0]["rows"] == 2
    assert out["close"].tolist() == pytest.approx([95, 96, 96.25, 94.375, 90])


def _intraday(rows):
    idx = pd.DatetimeIndex([pd.Timestamp(r[0]) for r in rows])
    c = [float(r[1]) for r in rows]
    return pd.DataFrame({"open": c, "high": c, "low": c, "close": c, "volume": 10,
                         "adj_factor": 1.0, "source": "ibkr_web"}, index=idx)


def test_intraday_judged_against_the_daily_close_survives_a_data_gap():
    """The seam sits across a 12-session hole: old units (1150) then new (98).
    Continuity cannot tell that from a real move; the day's own daily close can."""
    five = _intraday([("2026-10-30T19:55Z", 1150), ("2026-11-18T14:30Z", 98),
                      ("2026-11-19T20:55Z", 95), ("2026-11-20T14:30Z", 90)])
    daily = _daily([("2026-10-30", 143.75), ("2026-11-18", 97), ("2026-11-19", 94.4), ("2026-11-20", 79)])
    out, applied = S.adjust_for_splits(five, [SPLIT], witness=daily["close"])
    assert applied[0]["rows"] == 1
    assert out["close"].tolist() == pytest.approx([143.75, 98, 95, 90])


def test_store_repairs_intraday_using_the_daily_witness(store):
    _seed(store, "ZZGAP", _daily([("2026-10-30", 1150), ("2026-11-19", 755), ("2026-11-20", 90)]))
    _seed(store, "ZZGAP", _intraday([("2026-10-30T19:55Z", 1150), ("2026-11-18T14:30Z", 98),
                                     ("2026-11-20T14:30Z", 90)]), resolution="5m")
    store.apply_splits("ZZGAP", "us_etf", "5m", [SPLIT])        # 1d deliberately NOT repaired first
    assert _all(store, "ZZGAP", "5m")["close"].tolist() == pytest.approx([143.75, 98, 90])


def test_reverse_split():
    sp = S.Split(date(2026, 3, 2), 0.1)       # 1-for-10
    df = _daily([("2026-02-26", 2.1), ("2026-02-27", 2.0), ("2026-03-02", 19.5)])
    out, applied = S.adjust_for_splits(df, [sp])
    assert out["close"].tolist() == pytest.approx([21.0, 20.0, 19.5])


def test_a_real_crash_is_never_mistaken_for_a_split_it_has_no_record_of():
    df = _daily([("2026-05-01", 50), ("2026-05-04", 20), ("2026-05-05", 21)])
    out, applied = S.adjust_for_splits(df, [])
    assert applied == []
    j = S.unexplained_jumps(out, [])
    assert len(j) == 1 and j[0]["to"] == "2026-05-04" and j[0]["change_pct"] == -60.0


def test_a_move_under_50pct_is_not_flagged_but_is_a_candidate_above_x1_4():
    df = _daily([("2026-05-01", 50), ("2026-05-04", 34)])     # −32%
    assert S.unexplained_jumps(df, []) == []
    assert S.scan_jumps(df)   # 50/34 = 1.47 > 1.4: worth reading the split record


def test_summary_is_warn_when_a_move_is_unexplained_or_a_record_unreadable():
    st, summ, err = S.summarise({"checked": 3, "candidates": ["AAA"], "applied": [],
                                 "unexplained": [{"symbol": "AAA", "from": "2026-05-01", "to": "2026-05-04",
                                                  "change_pct": -60.0}], "errors": []})
    assert st == "warn" and "AAA" in err and "1 unexplained" in summ
    st2, _, err2 = S.summarise({"checked": 1, "candidates": ["BBB"], "applied": [], "unexplained": [],
                                "errors": [{"symbol": "BBB", "stage": "split_record", "error": "timeout"}]})
    assert st2 == "warn" and "BBB" in err2
    assert S.summarise({"checked": 2, "candidates": [], "applied": [], "unexplained": [], "errors": []})[0] == "ok"


# ── the store: repair in the data, across months, both readers see it ──

@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.delenv("TRADEPRO_BAR_CACHE_S3_BUCKET", raising=False)
    monkeypatch.setenv("TRADEPRO_BAR_CACHE_S3_DISABLE", "1")   # offline: no credentials fallback
    return BarStore(tmp_path)


def _seed(store, sym, df, resolution="1d"):
    plugin = get_asset_class("us_etf")
    for key, part in df.groupby(df.index.strftime("%Y-%m")):
        start, end = store._partition_range(plugin, key)
        store._write_partition(
            df=part, plugin=plugin, canonical=sym, asset_class="us_etf", resolution=resolution,
            partition=key, partition_start=start, partition_end=end,
            partition_path=store._partition_path(sym, "us_etf", resolution, key),
            manifest_path=store._manifest_path(sym, "us_etf", resolution, key),
            provider_used="ibkr_web", provider_meta={}, fetched_by="test")


def _all(store, sym, resolution="1d"):
    parts = store.stored_partitions(sym, "us_etf", resolution)
    df, _ = store._read_partitions(sym, "us_etf", resolution, parts,
                                   datetime(2000, 1, 1, tzinfo=timezone.utc),
                                   datetime(2100, 1, 1, tzinfo=timezone.utc))
    return df


def test_store_rewrites_only_the_months_in_old_units_and_marks_the_series(store):
    df = _daily([("2026-10-30", 760), ("2026-11-19", 755), ("2026-11-20", 90), ("2026-12-01", 80)])
    _seed(store, "ZZSPL", df)
    out = store.apply_splits("ZZSPL", "us_etf", "1d", [SPLIT])
    assert out["partitions"] == ["2026-10", "2026-11"]
    got = _all(store, "ZZSPL")
    assert got["close"].tolist() == pytest.approx([95.0, 94.375, 90.0, 80.0])
    assert len(got) == 4                                      # no row lost
    assert (store.base_dir / "us_etf" / "ZZSPL" / "1d" / REWRITE_MARKER).exists()
    # second run: nothing left to do
    assert store.apply_splits("ZZSPL", "us_etf", "1d", [SPLIT]) == {}


def test_dry_run_writes_nothing(store):
    df = _daily([("2026-11-19", 755), ("2026-11-20", 90)])
    _seed(store, "ZZDRY", df)
    out = store.apply_splits("ZZDRY", "us_etf", "1d", [SPLIT], dry_run=True)
    assert out["partitions"] == ["2026-11"]
    assert _all(store, "ZZDRY")["close"].tolist() == [755.0, 90.0]


def test_check_and_repair_reads_the_record_only_for_candidates(store):
    _seed(store, "ZZSPL", _daily([("2026-11-19", 755), ("2026-11-20", 90), ("2026-11-23", 88)]))
    _seed(store, "ZZFLAT", _daily([("2026-11-19", 50), ("2026-11-20", 51), ("2026-11-23", 52)]))
    _seed(store, "ZZCRASH", _daily([("2026-11-19", 50), ("2026-11-20", 20), ("2026-11-23", 21)]))
    asked = []

    def source(sym):
        asked.append(sym)
        return [SPLIT] if sym == "ZZSPL" else []

    rep = S.check_and_repair(store, ["ZZSPL", "ZZFLAT", "ZZCRASH"], "us_etf",
                             resolutions=["1d"], split_source=source, today=date(2026, 11, 24))
    assert sorted(asked) == ["ZZCRASH", "ZZSPL"]              # the flat name costs no lookup
    assert [a["symbol"] for a in rep["applied"]] == ["ZZSPL"]
    assert [u["symbol"] for u in rep["unexplained"]] == ["ZZCRASH"]
    assert _all(store, "ZZSPL")["close"].tolist() == pytest.approx([94.375, 90, 88])


def test_5m_put_back_in_old_units_after_1d_was_repaired_is_caught_a_later_night(store):
    """The writer race: the 5m repair lane merged pre-split rows back after the
    1d harvest had repaired the daily series. 1d shows no jump any more; the 5m
    session closes sit ×8 off the daily closes, so 5m is still a candidate."""
    _seed(store, "ZZRACE", _daily([("2026-11-18", 97), ("2026-11-19", 94.4), ("2026-11-20", 90), ("2026-11-23", 88)]))
    _seed(store, "ZZRACE", _intraday([("2026-11-18T20:55Z", 776), ("2026-11-19T20:55Z", 755),
                                      ("2026-11-20T20:55Z", 90), ("2026-11-23T20:55Z", 88)]), resolution="5m")
    asked = []

    def source(sym):
        asked.append(sym)
        return [SPLIT]

    rep = S.check_and_repair(store, ["ZZRACE"], "us_etf", resolutions=["1d", "5m"],
                             split_source=source, today=date(2026, 11, 24))
    assert asked == ["ZZRACE"]
    assert [(a["symbol"], a["resolution"]) for a in rep["applied"]] == [("ZZRACE", "5m")]
    assert _all(store, "ZZRACE", "5m")["close"].tolist() == pytest.approx([97, 94.375, 90, 88])
    assert _all(store, "ZZRACE", "1d")["close"].tolist() == pytest.approx([97, 94.4, 90, 88])   # untouched
    # and once repaired, a later night finds nothing to do and costs no lookup
    asked.clear()
    rep2 = S.check_and_repair(store, ["ZZRACE"], "us_etf", resolutions=["1d", "5m"],
                              split_source=source, today=date(2026, 11, 25))
    assert asked == [] and rep2["applied"] == []


def test_intraday_matching_its_daily_closes_is_not_a_candidate_even_across_a_hole():
    """A real −32% move across a gap in the 5m data must not trigger a lookup
    every night when the daily closes agree."""
    five = _intraday([("2026-10-30T20:55Z", 143.75), ("2026-11-18T20:55Z", 98)])
    daily = _daily([("2026-10-30", 143.8), ("2026-11-18", 97.9)])
    assert not S.intraday_off_daily(five, daily)
    assert S.intraday_off_daily(five, pd.DataFrame())     # no daily to compare: jump fallback


def test_an_unreadable_split_record_is_an_error_not_a_pass(store):
    _seed(store, "ZZERR", _daily([("2026-11-19", 755), ("2026-11-20", 90)]))

    def boom(sym):
        raise RuntimeError("record unavailable")

    rep = S.check_and_repair(store, ["ZZERR"], "us_etf", resolutions=["1d"],
                             split_source=boom, today=date(2026, 11, 24))
    assert rep["errors"] and rep["errors"][0]["stage"] == "split_record"
    assert S.summarise(rep)[0] == "warn"
    assert _all(store, "ZZERR")["close"].tolist() == [755.0, 90.0]   # untouched


def test_a_warm_mirror_refetches_a_closed_month_rewritten_after_its_copy(store):
    """Closed months are cached forever on a warm mirror (EFS, the Mac). After a
    repair rewrites one in S3, the series marker makes the reader fetch it again."""
    from datetime import timedelta
    _seed(store, "ZZWARM", _daily([("2026-10-30", 95), ("2026-10-31", 96)]))
    path = store._partition_path("ZZWARM", "us_etf", "1d", "2026-10")
    refreshed = []

    class _S3:
        def __init__(self, marker):
            self.marker = marker

        def remote_mtime(self, p):
            return self.marker

        def refresh_if_newer(self, p):
            refreshed.append(p.name)
            return True

    local = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
    store._s3 = _S3(local - timedelta(hours=1))        # marker older than the copy
    store._ensure_local(path)
    assert refreshed == []
    store.__dict__.pop("_marker_memo", None)
    store._s3 = _S3(local + timedelta(hours=1))        # rewritten after the copy
    store._ensure_local(path)
    assert refreshed == ["2026-10.parquet"]
