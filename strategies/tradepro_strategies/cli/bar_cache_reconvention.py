"""Rewrite stored daily bars into ONE price convention (12 Nov 2026).

WHY. Daily histories interleaved two conventions about 55 times per symbol:
IBKR rows are RAW (split-adjusted only), yfinance rows were written with
auto_adjust=True (split AND dividend adjusted), and adj_factor was 1.0
everywhere. At every switch the price jumped by the cumulative dividend
adjustment: daily moves above 10% were four times as common at a switch as
elsewhere (ACN +68% on 2012-02-23, AAPL +16% on 2010-01-04, VZ rows 64% apart).
A momentum ranking reads those jumps as returns.

WHAT. Every stored 1d row ends up RAW, with adj_factor = yahoo adj close /
yahoo close on that date, so `close * adj_factor` is the total-return price:
  * an IBKR row keeps its prices (they match yahoo's raw close exactly),
    gains the factor, and takes yahoo's VOLUME (IBKR's was 0.5x-7.9x off);
  * any other row takes yahoo's raw OHLC for that date.
Timestamps of stored rows are kept exactly and no row is removed. A row
yahoo has no date for is converted with the nearest factor and COUNTED.

GAPS ARE FILLED. The same check found whole YEARS missing inside stored
spans: SPY Feb 2007 -> Jan 2010 (the market filter had no 2008), VZ
2010 -> 2015, ACN 2010 -> 2012. Every yahoo session between a symbol's first
and last stored bar that the store lacks is added, timestamped like the
existing yfinance rows (New York midnight, in UTC). Since 10 Dec 2026 the
same is done BEFORE the first stored bar, back to Jan 2006: IBKR serves some
funds (IEF, SHY, BIL) from 2017 only.

HOW. Through BarStore's own write path (force_refresh with a provider that
serves the rewritten rows), so manifests, the shrink guard and the S3 mirror
all apply. Never calls IBKR. The yfinance provider writes this convention
from now on, so the seam does not come back.

    uv run tradepro-bar-cache-reconvention --symbols AAPL,ACN --dry-run
    uv run tradepro-bar-cache-reconvention --all
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

log = logging.getLogger("bar_cache_reconvention")

ASSET = "us_etf"
#: History yahoo holds from BEFORE a symbol's first stored bar is added back
#: to here (10 Dec 2026). IBKR served IEF and SHY from Aug 2017 and BIL from
#: May 2017 only, though the funds are older, so a rule's bond and cash legs
#: had no 2008. The store's other long series start in Jan 2006.
EARLY_FLOOR = pd.Timestamp("2006-01-01")
_PRICE = ["open", "high", "low", "close"]


def _yahoo_raw(sym: str) -> pd.DataFrame | None:
    """yfinance daily history through the store's own yfinance provider (RAW
    closes, adj_factor = adj close / close), indexed by session date."""
    from ..bar_cache.providers.yfinance_provider import YFinanceProvider
    df, _ = YFinanceProvider().fetch(
        sym, ASSET, "1d", datetime(1990, 1, 1, tzinfo=timezone.utc),
        datetime.now(timezone.utc) + timedelta(days=1))
    if df is None or df.empty:
        return None
    df = df.copy()
    # yfinance's daily index is New York midnight; the session date is the
    # New York date, not the UTC one.
    idx = df.index.tz_convert("America/New_York") if df.index.tz is not None else df.index
    df.index = pd.to_datetime([str(i)[:10] for i in idx])
    return df[~df.index.duplicated(keep="last")]


def convert(stored: pd.DataFrame, yahoo: pd.DataFrame | None, *,
            early_floor: pd.Timestamp | None = EARLY_FLOOR,
            ibkr_far_pct: float | None = None) -> tuple[pd.DataFrame, dict]:
    """The stored rows in the one convention, with yahoo's sessions added
    where the store has none: inside the stored span, and before its first
    bar back to `early_floor` (None = not before the first bar). Added rows
    are labelled yfinance. Pure: no I/O.

    `ibkr_far_pct` (a repair, never the nightly step): an IBKR row whose close
    is further than this from yahoo's raw close for the same session is NOT
    kept; it takes yahoo's prices like any other row. 22 Dec 2026: APH split
    2-for-1 on 2 Sep 2026 and its IBKR rows from before stayed unadjusted
    (about 160) between yahoo rows at about 80, 29 false moves of 47% to 107%;
    six names held one IBKR row dated a session it did not trade."""
    out = stored.copy()
    days = pd.to_datetime([str(i)[:10] for i in out.index])
    is_ibkr = out["source"].astype(str).str.startswith("ibkr").values
    stats = {"rows": len(out), "ibkr_kept": int(is_ibkr.sum()), "replaced": 0, "ibkr_replaced_far": 0,
             "no_yahoo_date": 0, "gap_filled": 0, "early_filled": 0, "ibkr_vs_yahoo_raw_p95": None}
    if yahoo is None:
        stats["no_yahoo_date"] = int((~is_ibkr).sum())
        return out, stats
    y = yahoo.reindex(days)
    have = y["close"].notna().values
    fac = y["adj_factor"].values
    # nearest known factor for dates yahoo lacks
    near = yahoo["adj_factor"].reindex(days, method="nearest").values

    if ibkr_far_pct is not None:
        with np.errstate(divide="ignore", invalid="ignore"):
            off = np.abs(out["close"].values.astype(float) / y["close"].values.astype(float) - 1) * 100
        far = is_ibkr & have & (np.nan_to_num(off, nan=0.0) > ibkr_far_pct)
        is_ibkr = is_ibkr & ~far
        stats["ibkr_replaced_far"] = int(far.sum())
        stats["ibkr_kept"] = int(is_ibkr.sum())
    out["adj_factor"] = np.where(have, fac, near)
    rep = (~is_ibkr) & have
    for c in _PRICE:
        out.loc[rep, c] = y[c].values[rep]
    # VOLUME from yahoo on EVERY row it has a date for, IBKR rows included.
    # IBKR's history volume is not consolidated share volume: against yahoo it
    # ran 0.5x (NVDA) to 7.9x (MU) on the same days of Nov 2026, with no fixed
    # unit, so a liquidity rank on it put MU above NVDA. Prices stay IBKR's.
    out.loc[have, "volume"] = y["volume"].values[have]
    out.loc[rep, "source"] = "yfinance"
    # a non-IBKR row yahoo has no date for: it was dividend-adjusted; undo it
    # with the nearest factor so it sits on the raw scale
    miss = (~is_ibkr) & ~have
    if miss.any():
        for c in _PRICE:
            out.loc[miss, c] = out.loc[miss, c].values / near[miss]
    stats["replaced"] = int(rep.sum())
    stats["no_yahoo_date"] = int(miss.sum())
    if is_ibkr.any():
        both = is_ibkr & have
        if both.any():
            d = np.abs(out["close"].values[both] / y["close"].values[both] - 1)
            stats["ibkr_vs_yahoo_raw_p95"] = float(np.percentile(d, 95))
    # fill sessions missing INSIDE the stored span
    lo, hi = days.min(), days.max()
    inside = (yahoo.index > lo) & (yahoo.index < hi) & ~yahoo.index.isin(days)
    # ... and BEFORE its first bar, where IBKR's history starts late
    before = ((yahoo.index < lo) & (yahoo.index >= early_floor) if early_floor is not None
              else np.zeros(len(yahoo.index), dtype=bool))
    before = before & yahoo["close"].notna().values
    gap = yahoo.index[inside | before]
    stats["gap_filled"] = int(inside.sum())
    stats["early_filled"] = int(before.sum())
    if len(gap):
        add = yahoo.loc[gap, _PRICE + ["volume", "adj_factor"]].copy()
        add["source"] = "yfinance"
        add.index = (pd.DatetimeIndex(gap).tz_localize("America/New_York")
                     .tz_convert("UTC"))
        add.index.name = out.index.name
        out = pd.concat([out, add[out.columns]]).sort_index()
    return out, stats


def switch_jumps(df: pd.DataFrame) -> tuple[float, float]:
    """Share of daily moves >10% AT a source switch vs elsewhere."""
    src = df["source"].astype(str).values
    r = np.abs(np.diff(np.log(df["close"].astype(float).values)))
    m = src[1:] != src[:-1]
    at = float((r[m] > 0.10).mean()) if m.any() else 0.0
    el = float((r[~m] > 0.10).mean()) if (~m).any() else 0.0
    return at, el


def _rewrite_provider(frame: pd.DataFrame, name: str):
    """A store provider that serves the converted rows of one symbol."""
    from ..bar_cache.providers.base import Provider

    class _Rewrite(Provider):
        def fetch(self, canonical, asset_class, resolution, start, end):
            f = frame[(frame.index >= start) & (frame.index < end)]
            return f, {"provider_version": "reconvention-1", "rows": len(f)}

        def max_history(self, resolution):
            return None

        def supports_resolution(self, resolution):
            return resolution == "1d"

    p = _Rewrite()
    p.name = name
    return p


def _one(sym: str, reader, dry_run: bool, ibkr_far_pct: float | None = None) -> dict:
    """Rewrite one symbol. Returns its stats (or {'failed': msg})."""
    from ..bar_cache.providers import register_provider
    from ..bar_cache.store import BarStore

    stored = reader.read(sym, ASSET, "1d", fetched_by="reconvention").df
    if stored is None or stored.empty:
        return {"skipped": True}
    stored = stored[~stored.index.duplicated(keep="last")].sort_index()
    yahoo = _yahoo_raw(sym)
    new, st = convert(stored, yahoo, ibkr_far_pct=ibkr_far_pct)
    st["no_yahoo"] = yahoo is None
    st["before"], _ = switch_jumps(stored)
    st["after"], _ = switch_jumps(new)
    if not dry_run:
        prov = register_provider(_rewrite_provider(new, f"reconvention_{sym}"))
        store = BarStore(reader.base_dir, provider_chain=[prov.name])
        first = new.index.min()
        store.get(sym, ASSET, "1d",
                  datetime(first.year, first.month, 1, tzinfo=timezone.utc),
                  datetime.now(timezone.utc) + timedelta(days=1),
                  force_refresh=True, allow_partial=True, fetched_by="reconvention")
    return st


def run(symbols: list[str], *, dry_run: bool, workers: int = 1, ibkr_far_pct: float | None = None) -> int:
    """Each symbol is independent and the rewrite is idempotent (re-running a
    half-written symbol gives the same result), so symbols run in parallel.
    The cost is S3 uploads (~230 partitions a symbol), not CPU."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    from ..bar_cache import asset_classes  # noqa: F401 — registers plugins
    from ..ibkr_bars import bar_store

    reader = bar_store()
    totals = {"symbols": len(symbols), "rewritten": 0, "no_yahoo": 0, "failed": 0,
              "rows": 0, "no_yahoo_date": 0, "gap_filled": 0, "still_jumpy": 0}
    worst: list[tuple[str, float]] = []
    failed: list[str] = []
    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        futs = {ex.submit(_one, s, reader, dry_run, ibkr_far_pct): s for s in symbols}
        for i, f in enumerate(as_completed(futs), 1):
            sym = futs[f]
            try:
                st = f.result()
            except Exception as exc:  # noqa: BLE001 — one symbol never stops the run
                totals["failed"] += 1
                failed.append(sym)
                log.warning("%s FAILED: %s", sym, str(exc)[:200])
                continue
            if st.get("skipped"):
                continue
            totals["rewritten"] += 0 if dry_run else 1
            totals["no_yahoo"] += int(st["no_yahoo"])
            totals["rows"] += st["rows"]
            totals["no_yahoo_date"] += st["no_yahoo_date"]
            totals["gap_filled"] += st["gap_filled"]
            totals["still_jumpy"] += int(st["after"] > 0.05)
            if st["ibkr_vs_yahoo_raw_p95"] is not None:
                worst.append((sym, st["ibkr_vs_yahoo_raw_p95"]))
            log.info("%s rows=%d ibkr_kept=%d ibkr_replaced_far=%d replaced=%d gap_filled=%d no_yahoo_date=%d "
                     ">10%%-at-switch %.3f -> %.3f", sym, st["rows"], st["ibkr_kept"], st["ibkr_replaced_far"],
                     st["replaced"], st["gap_filled"], st["no_yahoo_date"],
                     st["before"], st["after"])
            if i % 50 == 0:
                log.info("progress %d/%d %s", i, len(symbols), totals)
    worst.sort(key=lambda x: -x[1])
    print("RECONVENTION", "DRY-RUN" if dry_run else "WRITE", totals)
    print("failed:", failed[:40])
    print("IBKR rows furthest from yahoo raw (p95):",
          [(s, round(v, 4)) for s, v in worst[:8]])
    return 1 if totals["failed"] else 0


# ── the nightly step: names not yet in the convention ───────────────────
#
# 9 Dec 2026. The one-off rewrite of 12 Nov reached 127 of the 220 harvested
# names. The other 93 — every sector fund, TLT, IWM, IBM, TXN — and every name
# added to the harvest since still hold dividend-ADJUSTED yahoo rows beside RAW
# IBKR rows with adj_factor 1.0 on both: a seam of up to a few percent at each
# of ~35 switches since mid-2025, and a "raw" close that is not raw (XLU reads
# $7.90 in 2006 against a $10 floor). Nothing brought a new harvest member
# into the convention, so the count only grew.
#
# The nightly harvest now converts a few each night, on the machine that holds
# the store, and records each in a ledger beside the snapshot so a name is
# rewritten once. A name is only recorded after its rewrite reads back whole.

LEDGER = "price_convention"
#: The first rewrite ran on this date; a converted series carries yahoo's
#: factor on every row before it.
FIRST_RUN = pd.Timestamp("2026-11-12")
PENDING_LIMIT = 25


def never_converted(stored: pd.DataFrame) -> bool:
    """True when no row from before the first rewrite carries a factor other
    than 1.0 (or, for a name with no rows that old, when no row does). A stock
    that has never paid a dividend also reads True: converting it changes
    nothing but its volume, and the ledger stops it being asked twice."""
    days = pd.to_datetime([str(i)[:10] for i in stored.index])
    f = stored["adj_factor"].fillna(1.0).astype(float).values
    old = days < FIRST_RUN
    return bool(np.allclose(f[old] if old.any() else f, 1.0))


def _ledger_path(reader):
    from ..panel_snapshot import DIRNAME
    return Path(reader.base_dir) / DIRNAME / f"{LEDGER}.json"


def read_ledger(reader) -> dict:
    from ..panel_snapshot import _fetch
    p = _ledger_path(reader)
    try:
        _fetch(getattr(reader, "_s3", None), p)
        return json.loads(p.read_text()) if p.exists() else {}
    except Exception as exc:  # noqa: BLE001 — unreadable = nothing recorded; a name is then rewritten again, which is idempotent
        log.warning("price-convention ledger not readable (%s) — treating every name as unrecorded", str(exc)[:120])
        return {}


def write_ledger(reader, ledger: dict) -> bool:
    p = _ledger_path(reader)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.part")
    tmp.write_text(json.dumps(ledger, sort_keys=True))
    tmp.replace(p)
    mirror = getattr(reader, "_s3", None)
    return bool(mirror is None or mirror.upload(p))


#: Funds outside the benchmark and macro lists that fund-universe tests read.
OTHER_FUNDS = ("HYG", "SLV", "EFA", "EEM", "TLT", "GLD", "USO", "AGG")


def priority_symbols() -> set[str]:
    """The benchmark, sector and macro funds: converted before single stocks."""
    from ..universe import BENCHMARK_EXTRAS, _sector_benchmarks
    from ..watchlists import MACRO_PROXIES_BY_AXIS
    macro = {x for v in MACRO_PROXIES_BY_AXIS.values() for x in v}
    return set(BENCHMARK_EXTRAS) | set(_sector_benchmarks()) | macro | set(OTHER_FUNDS)


def run_pending(symbols: list[str], *, limit: int = PENDING_LIMIT, dry_run: bool = False,
                reader=None, one=None, now: datetime | None = None,
                first: tuple[str, ...] | list[str] | None = None) -> tuple[int, dict]:
    """Convert up to `limit` of `symbols` not yet in the ledger. Returns
    (exit code, summary). A rewrite that does not read back with at least the
    rows it started with, or that yahoo could not serve, is NOT recorded and
    fails the step."""
    from ..bar_cache import asset_classes  # noqa: F401 — registers plugins
    if reader is None:
        from ..ibkr_bars import bar_store
        reader = bar_store()
    one = one or _one
    stamp = (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")
    ledger = read_ledger(reader)
    todo = [s for s in dict.fromkeys(x.upper() for x in symbols) if s not in ledger]
    # Funds go first (10 Dec 2026): the queue ran alphabetically, so GLD and the
    # sector funds — the series fund-universe backtests read, and the ones with
    # multi-month gaps — waited behind every stock from A to F.
    ahead = {x.upper() for x in (priority_symbols() if first is None else first)}
    todo.sort(key=lambda s: s not in ahead)      # stable: order within each group is kept
    out = {"asked": len(symbols), "already_recorded": len(symbols) - len(todo), "converted": [],
           "in_convention": [], "no_bars": [], "failed": {}, "left_for_next_run": []}

    def _read(sym):
        df = reader.read(sym, ASSET, "1d", fetched_by="reconvention").df
        return None if df is None or df.empty else df[~df.index.duplicated(keep="last")]

    for sym in todo:
        try:
            stored = _read(sym)
            if stored is None:
                out["no_bars"].append(sym)          # not recorded: asked again once it has bars
                continue
            if not never_converted(stored):
                ledger[sym] = {"at": stamp, "how": "already carried factors"}
                out["in_convention"].append(sym)
                continue
            if len(out["converted"]) + len(out["failed"]) >= limit:
                out["left_for_next_run"].append(sym)
                continue
            st = one(sym, reader, dry_run)
            if st.get("no_yahoo"):
                out["failed"][sym] = "yahoo served no history — left as it was"
                continue
            if not dry_run:
                after = _read(sym)
                if after is None or len(after) < len(stored):
                    out["failed"][sym] = (f"read back {0 if after is None else len(after)} rows after the rewrite, "
                                          f"{len(stored)} before — NOT recorded; check this series")
                    continue
                ledger[sym] = {"at": stamp, "how": "rewritten", "rows": int(len(after)),
                               "replaced": st.get("replaced"), "gap_filled": st.get("gap_filled"),
                               "early_filled": st.get("early_filled")}
            out["converted"].append(sym)
        except Exception as exc:  # noqa: BLE001 — one name never stops the rest
            out["failed"][sym] = f"{type(exc).__name__}: {str(exc)[:160]}"
    if not dry_run and not write_ledger(reader, ledger):
        out["failed"]["(ledger)"] = "written locally but not pushed to the shared store"
    out["recorded_total"] = len(ledger)
    return (1 if out["failed"] else 0), out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--symbols", help="comma-separated")
    g.add_argument("--all", action="store_true", help="every symbol this machine's store holds")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--workers", type=int, default=8, help="symbols in parallel (S3-bound)")
    ap.add_argument("--from", dest="start_from", help="skip symbols sorting before this one (resume)")
    ap.add_argument("--pending", action="store_true",
                    help="only names not yet recorded as converted (the nightly step); with --symbols")
    ap.add_argument("--limit", type=int, default=PENDING_LIMIT, help="--pending: most rewrites in one run")
    ap.add_argument("--replace-ibkr-beyond-pct", type=float, default=None,
                    help="REPAIR, with --symbols only: an IBKR row whose close is further than this "
                         "from yahoo's raw close takes yahoo's prices (an unapplied split, a misdated row)")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    if a.replace_ibkr_beyond_pct is not None and (a.pending or a.all or a.replace_ibkr_beyond_pct < 1):
        ap.error("--replace-ibkr-beyond-pct is a named-symbol repair: use it with --symbols, at 1 or more")
    if a.pending:
        if not a.symbols:
            ap.error("--pending needs --symbols")
        rc, out = run_pending([s.strip() for s in a.symbols.split(",") if s.strip()],
                              limit=a.limit, dry_run=a.dry_run)
        print("price convention: " + json.dumps(out))
        try:
            from ..run_log import log_run
            log_run("price-convention", "write", "fail" if rc else "ok",
                    summary=(f"{len(out['converted'])} rewritten, {len(out['left_for_next_run'])} left, "
                             f"{len(out['failed'])} failed, {out['recorded_total']} recorded"))
        except Exception:  # noqa: BLE001 — the log is extra
            pass
        return rc
    if a.all:
        from ..daily_bars import local_symbols
        syms = local_symbols()
    else:
        syms = [s.strip().upper() for s in a.symbols.split(",") if s.strip()]
    if a.start_from:
        syms = [x for x in syms if x >= a.start_from.upper()]
    return run(syms, dry_run=a.dry_run, workers=a.workers, ibkr_far_pct=a.replace_ibkr_beyond_pct)


if __name__ == "__main__":
    sys.exit(main())
