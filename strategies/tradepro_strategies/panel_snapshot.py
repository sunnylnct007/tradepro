"""One file holding every harvested name's daily history, rebuilt each night.

WHY. The bar store keeps one parquet per symbol per month. Reading 19 years
for 140 names is ~32,000 partitions, and on a machine without them on disk
each one is an S3 request (two, with the open-month check). Measured 9 Dec
2026: 68 seconds on the Mac, whose disk already holds them, and still loading
after 25 minutes on the MCP server — so `backtest_momentum_rotation` could
never answer there, and the reviewing agent's calls timed out.

A long backtest does not need the store's per-month layout. The nightly
harvest, which has the whole store on a warm disk, writes ONE parquet of
(date, symbol, adjusted close, adjusted open, raw close, volume) beside the
store and pushes it to S3. A reader fetches that one object.

The store stays the source of truth. The snapshot is a copy of it made by the
harvest, dated, and refused when it is old; a reader without a usable snapshot
falls back to the store and says which it used.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

import pandas as pd

log = logging.getLogger("tradepro.panel_snapshot")

DIRNAME = "_snapshots"
NAME = "daily_panel"
VERSION = 1
FIELDS = ("adj_close", "adj_open", "raw_close", "volume")
#: Older than this and the snapshot is not used: a long weekend is 4 days, so
#: 6 means at least one nightly harvest has failed to write it.
MAX_AGE_DAYS = 6.0


def _store():
    from .ibkr_bars import bar_store
    return bar_store()


def paths(base_dir: Path) -> tuple[Path, Path]:
    d = Path(base_dir) / DIRNAME
    return d / f"{NAME}.parquet", d / f"{NAME}.json"


def _one(sym: str, loader: Callable) -> Optional[pd.DataFrame]:
    df = loader(sym, fetched_by="panel_snapshot")
    if df is None or df.empty:
        return None
    df = df.copy()
    df.index = pd.to_datetime([str(t)[:10] for t in df.index])
    df = df[~df.index.duplicated(keep="last")].sort_index()
    f = (df["adj_factor"].fillna(1.0).astype(float) if "adj_factor" in df.columns
         else pd.Series(1.0, index=df.index))
    out = pd.DataFrame({
        "date": df.index, "symbol": sym,
        "adj_close": df["close"].astype(float) * f,
        "adj_open": (df["open"].astype(float) * f) if "open" in df.columns else float("nan"),
        "raw_close": df["close"].astype(float),
        "volume": df["volume"].astype(float) if "volume" in df.columns else float("nan"),
    })
    return out.reset_index(drop=True)


def build(symbols: list[str], *, loader: Callable | None = None,
          now: datetime | None = None) -> tuple[pd.DataFrame, dict]:
    """Every symbol's whole daily history as one long frame, and its label.
    The arithmetic is momentum_rotation.load_panels' own (close × adj_factor),
    so a panel built from the snapshot equals one built from the store."""
    if loader is None:
        from .daily_bars import load_daily as loader
    frames, missing = [], []
    for s in dict.fromkeys(str(x).upper() for x in symbols):
        one = _one(s, loader)
        if one is None:
            missing.append(s)
        else:
            frames.append(one)
    if not frames:
        raise RuntimeError("panel snapshot: no symbol had bars — refusing to write an empty snapshot")
    df = pd.concat(frames, ignore_index=True)
    now = now or datetime.now(timezone.utc)
    meta = {"version": VERSION, "built_at_utc": now.isoformat(timespec="seconds"),
            "symbols": sorted(df["symbol"].unique().tolist()), "missing": missing,
            "rows": int(len(df)), "first_date": str(df["date"].min().date()),
            "last_date": str(df["date"].max().date())}
    return df, meta


def write(df: pd.DataFrame, meta: dict, *, store=None) -> dict:
    """Write both files beside the store (parquet first, the label last, each
    through a temp file) and push them to the shared store when there is one."""
    store = store or _store()
    pq, mj = paths(store.base_dir)
    pq.parent.mkdir(parents=True, exist_ok=True)
    tmp = pq.with_suffix(".parquet.part")
    df.to_parquet(tmp, index=False)
    tmp.replace(pq)
    tmpj = mj.with_suffix(".json.part")
    tmpj.write_text(json.dumps(meta))
    tmpj.replace(mj)
    mirror = getattr(store, "_s3", None)
    pushed = bool(mirror is not None and mirror.upload(pq) and mirror.upload(mj))
    return {**{k: meta[k] for k in ("built_at_utc", "rows", "first_date", "last_date")},
            "symbols": len(meta["symbols"]), "missing": meta["missing"],
            "bytes": pq.stat().st_size, "pushed_to_shared_store": pushed,
            "shared_store": mirror is not None}


def _fetch(mirror, path: Path) -> None:
    """Make `path` the newest copy: one request when it is already local."""
    if mirror is None:
        return
    if path.exists():
        mirror.refresh_if_newer(path)
    else:
        mirror.download(path)


def read(*, store=None, max_age_days: float = MAX_AGE_DAYS,
         now: datetime | None = None) -> tuple[pd.DataFrame, dict] | None:
    """(long frame, label), or None when there is no snapshot, it cannot be
    fetched, or it is older than `max_age_days`. Never raises: the caller's
    fallback is the store itself."""
    try:
        store = store or _store()
        pq, mj = paths(store.base_dir)
        mirror = getattr(store, "_s3", None)
        _fetch(mirror, mj)
        if not mj.exists():
            return None
        meta = json.loads(mj.read_text())
        if int(meta.get("version") or 0) != VERSION:
            return None
        built = datetime.fromisoformat(str(meta["built_at_utc"]))
        age = ((now or datetime.now(timezone.utc)) - built).total_seconds() / 86400
        if age > max_age_days:
            log.warning("panel snapshot is %.1f days old (limit %.0f) — not used", age, max_age_days)
            return None
        _fetch(mirror, pq)
        if not pq.exists():
            return None
        df = pd.read_parquet(pq)
        if int(len(df)) != int(meta.get("rows") or -1):
            log.warning("panel snapshot has %d rows, its label says %s — not used", len(df), meta.get("rows"))
            return None
        return df, meta
    except Exception as exc:  # noqa: BLE001 — a snapshot is an optimisation, never a requirement
        log.warning("panel snapshot not readable (%s: %s) — the store is read instead",
                    type(exc).__name__, str(exc)[:160])
        return None


def status(*, store=None, now: datetime | None = None) -> dict:
    """The snapshot's label without loading its prices: when it was built,
    what it covers, and whether a reader would use it. Never raises."""
    try:
        store = store or _store()
        _pq, mj = paths(store.base_dir)
        _fetch(getattr(store, "_s3", None), mj)
        if not mj.exists():
            return {"present": False, "usable": False,
                    "note": "no snapshot yet — the nightly harvest writes it; until then long backtests read the "
                            "whole bar store, which is slow on a machine without it on disk"}
        meta = json.loads(mj.read_text())
        age = ((now or datetime.now(timezone.utc)) - datetime.fromisoformat(str(meta["built_at_utc"]))).total_seconds() / 86400
        usable = int(meta.get("version") or 0) == VERSION and age <= MAX_AGE_DAYS
        return {"present": True, "usable": usable, "built_at_utc": meta.get("built_at_utc"),
                "age_days": round(age, 2), "max_age_days": MAX_AGE_DAYS,
                "symbols": len(meta.get("symbols") or []), "missing": meta.get("missing") or [],
                "rows": meta.get("rows"), "first_date": meta.get("first_date"), "last_date": meta.get("last_date"),
                "note": None if usable else f"older than {MAX_AGE_DAYS:g} days or a different version — not used"}
    except Exception as exc:  # noqa: BLE001
        return {"present": None, "usable": False, "note": f"snapshot label not readable: {type(exc).__name__}: {str(exc)[:160]}"}


def wide(df: pd.DataFrame, symbols: list[str]) -> dict[str, pd.DataFrame]:
    """{field: dates × symbols} for the symbols asked for that the snapshot holds."""
    want = [s for s in symbols if s in set(df["symbol"].unique())]
    sub = df[df["symbol"].isin(want)]
    out = {}
    for f in FIELDS:
        w = sub.pivot(index="date", columns="symbol", values=f)
        w.index = pd.to_datetime(w.index)
        out[f] = w.reindex(columns=want)
    return out
