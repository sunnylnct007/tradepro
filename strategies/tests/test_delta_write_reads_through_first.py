"""A delta write on an empty host must merge with the month held in S3, never
replace it (29 Nov 2026).

CRDO 5m 2026-11 in S3 on 27 Nov 21:31 held 20–27 Nov only: the Fargate lane
read the MANIFEST through from S3 (so it fetched only the delta) but not the
PARQUET, found no local file, skipped the merge and the shrink guard, and
uploaded the few new bars over the month. 2–19 Nov were gone.
"""
from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd

from tradepro_strategies.bar_cache import BarStore
from tradepro_strategies.bar_cache.asset_classes import UsEtfPlugin

from test_consumers_read_through_the_store import _FakeS3, _bars, _Provider  # noqa: F401
from tradepro_strategies.bar_cache.providers import register_provider

_PLUGIN = UsEtfPlugin()
NOV, DEC = datetime(2026, 11, 1, tzinfo=UTC), datetime(2026, 12, 1, tzinfo=UTC)


def _stores(tmp_path, monkeypatch):
    monkeypatch.delenv("TRADEPRO_BAR_CACHE_S3_BUCKET", raising=False)
    monkeypatch.setenv("TRADEPRO_BAR_CACHE_S3_DISABLE", "1")
    w = _Provider("writer_delta_rt")
    register_provider(w)
    harvester = BarStore(base_dir=tmp_path / "s3", provider_chain=[w.name])
    # the month as S3 holds it: 2–20 Nov
    harvester.get("CRDO", "us_etf", "1d", NOV, datetime(2026, 11, 21, tzinfo=UTC), allow_partial=True)
    fargate = BarStore(base_dir=tmp_path / "fargate", provider_chain=[w.name])
    fargate._s3 = _FakeS3(tmp_path / "s3", tmp_path / "fargate")
    return harvester, fargate


def _write_delta(store, delta):
    p = store._partition_path("CRDO", "us_etf", "1d", "2026-11")
    m = store._manifest_path("CRDO", "us_etf", "1d", "2026-11")
    store._ensure_local(m)                                  # what get() does: manifest only
    store._write_partition(df=delta, plugin=_PLUGIN, canonical="CRDO", asset_class="us_etf", resolution="1d",
                           partition="2026-11", partition_start=NOV, partition_end=DEC, partition_path=p,
                           manifest_path=m, provider_used="writer_delta_rt", provider_meta={}, fetched_by="test",
                           merge=True)
    return p


def _dates(path):
    df = pd.read_parquet(path)
    idx = pd.to_datetime(df["timestamp"] if "timestamp" in df.columns else df.index, utc=True)
    return sorted({str(t)[:10] for t in idx})


def test_a_delta_on_an_empty_host_merges_with_the_month_in_s3(tmp_path, monkeypatch):
    harvester, fargate = _stores(tmp_path, monkeypatch)
    # What S3 holds depends on the clock: the harvester's get() fills the
    # month up to NOW (after the 30 Nov close it held 30 Nov too, and failed a
    # hardcoded "last day == 27 Nov" on main). The claim is merge-not-replace,
    # so assert exactly that: every day S3 held AND every day of the delta.
    s3_days = set(_dates(harvester._partition_path("CRDO", "us_etf", "1d", "2026-11")))
    delta = _bars(datetime(2026, 11, 23, tzinfo=UTC), datetime(2026, 11, 28, tzinfo=UTC))
    p = _write_delta(fargate, delta)
    got = set(_dates(p))
    assert "2026-11-02" in s3_days                                  # the month really was there
    assert s3_days <= got, sorted(s3_days - got)                    # nothing S3 held was lost
    assert {str(t)[:10] for t in delta.index} <= got                # the delta was added


def test_a_month_the_manifest_says_exists_but_cannot_be_read_is_never_truncated(tmp_path, monkeypatch):
    harvester, fargate = _stores(tmp_path, monkeypatch)
    # S3 has the manifest but the parquet is unreachable
    (tmp_path / "s3" / fargate._partition_path("CRDO", "us_etf", "1d", "2026-11").relative_to(tmp_path / "fargate")).unlink()
    delta = _bars(datetime(2026, 11, 23, tzinfo=UTC), datetime(2026, 11, 28, tzinfo=UTC))
    p = _write_delta(fargate, delta)
    assert not p.exists()                                       # refused, not truncated
