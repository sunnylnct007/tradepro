"""CBOE VIX futures daily settlements, monthly contracts, as one file beside
the store (`_snapshots/vix_futures.parquet`).

Source: CBOE's own published history, one CSV per contract. Contracts that
expired from 2013 on come from the product list; 2008 to 2012 from the CFE
archive. Rows before 26 Mar 2007 are dropped (the contract was quoted at ten
times the index until then). `settle` is CBOE's daily settlement; a row with
no settlement is dropped. Weekly contracts are not kept.

`term()` gives, per trade date, the front and second monthly settlement (M1,
M2), the days to M1's expiry, and M2/M1 − 1 (positive = contango).
"""
from __future__ import annotations

import io
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

import pandas as pd

log = logging.getLogger("tradepro.vix_futures")

DIRNAME, NAME, VERSION = "_snapshots", "vix_futures", 1
SOURCE = "cboe"
LIST_URL = "https://www.cboe.com/us/futures/market_statistics/historical_data/product/list/VX/"
CDN = "https://cdn.cboe.com/"
ARCHIVE = CDN + "resources/futures/archive/volume-and-price/CFE_{m}{yy:02d}_VX.csv"
MONTH_CODES = "FGHJKMNQUVXZ"
RESCALED = pd.Timestamp("2007-03-26")
ARCHIVE_YEARS = range(2008, 2014)


def _get(url: str) -> Optional[bytes]:
    import urllib.request
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "research-client"})
        with urllib.request.urlopen(req, timeout=40) as r:
            return r.read()
    except Exception as e:  # noqa: BLE001 — a missing contract file is named by the caller
        log.warning("vix futures: %s: %s", url, e)
        return None


def parse(csv: bytes, expiry: str | None = None) -> pd.DataFrame:
    """One contract file → (trade_date, expiry, settle, volume, open_interest)."""
    df = pd.read_csv(io.BytesIO(csv), on_bad_lines="skip")
    if "Trade Date" not in df.columns:      # an archive file with a disclaimer line first
        df = pd.read_csv(io.BytesIO(csv), skiprows=1, on_bad_lines="skip")
    d = pd.to_datetime(df["Trade Date"], errors="coerce")
    out = pd.DataFrame({
        "trade_date": d, "settle": pd.to_numeric(df["Settle"], errors="coerce"),
        "volume": pd.to_numeric(df["Total Volume"], errors="coerce"),
        "open_interest": pd.to_numeric(df["Open Interest"], errors="coerce"),
    }).dropna(subset=["trade_date"])
    out = out[(out["settle"] > 0) & (out["trade_date"] >= RESCALED)].sort_values("trade_date")
    if out.empty:
        return out.assign(expiry=pd.NaT)
    out["expiry"] = pd.Timestamp(expiry) if expiry else out["trade_date"].max()
    return out.reset_index(drop=True)


def build(*, get: Callable[[str], Optional[bytes]] | None = None,
          now: datetime | None = None) -> tuple[pd.DataFrame, dict]:
    get = get or _get
    frames, missing = [], []
    for y in ARCHIVE_YEARS:
        for m in MONTH_CODES:
            raw = get(ARCHIVE.format(m=m, yy=y % 100))
            if raw is None:
                missing.append(f"{m}{y}")
                continue
            frames.append(parse(raw))
    listing = get(LIST_URL)
    if listing is None:
        raise RuntimeError("vix futures: the CBOE product list did not answer")
    for _year, rows in json.loads(listing).items():
        for r in rows:
            if r.get("duration_type") != "M":
                continue
            raw = get(CDN + r["path"])
            if raw is None:
                missing.append(r["expire_date"])
                continue
            frames.append(parse(raw, r["expire_date"]))
    df = pd.concat([f for f in frames if not f.empty], ignore_index=True)
    # the archive and the list overlap in 2013: one row per (date, expiry month)
    df["ym"] = df["expiry"].dt.strftime("%Y-%m")
    df = (df.sort_values(["trade_date", "ym", "expiry"]).drop_duplicates(["trade_date", "ym"], keep="last")
            .drop(columns="ym").reset_index(drop=True))
    df["source"] = SOURCE
    meta = {"version": VERSION, "source": SOURCE,
            "built_at_utc": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"),
            "rows": int(len(df)), "contracts": int(df["expiry"].nunique()), "missing": missing,
            "first_date": str(df["trade_date"].min().date()), "last_date": str(df["trade_date"].max().date())}
    return df, meta


def term(df: pd.DataFrame) -> pd.DataFrame:
    """Per trade date: M1 and M2 settlement, days to M1 expiry, M2/M1 − 1.
    M1 is the nearest contract that has not expired (expiry on or after the
    trade date)."""
    rows = []
    for d, g in df[df["expiry"] >= df["trade_date"]].groupby("trade_date"):
        g = g.sort_values("expiry")
        if len(g) < 2:
            continue
        m1, m2 = g.iloc[0], g.iloc[1]
        rows.append((d, float(m1["settle"]), float(m2["settle"]), int((m1["expiry"] - d).days),
                     float(m2["settle"]) / float(m1["settle"]) - 1))
    return pd.DataFrame(rows, columns=["trade_date", "m1", "m2", "days_to_m1", "contango"]).set_index("trade_date")


def paths(base_dir: Path) -> tuple[Path, Path]:
    d = Path(base_dir) / DIRNAME
    return d / f"{NAME}.parquet", d / f"{NAME}.json"


def write(df: pd.DataFrame, meta: dict, *, store) -> dict:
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
    return {"rows": meta["rows"], "contracts": meta["contracts"], "missing": meta["missing"],
            "first_date": meta["first_date"], "last_date": meta["last_date"],
            "pushed_to_shared_store": pushed, "shared_store": mirror is not None}
