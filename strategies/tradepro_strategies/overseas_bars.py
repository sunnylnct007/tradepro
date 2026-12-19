"""Overseas daily bars (Asian and European semis, their indices, FX, index
futures, the VIX family) as ONE file beside the golden store.

WHY ONE FILE AND NOT STORE PARTITIONS. The bar store's asset classes carry a
US or UK session calendar and its completeness checks grade against it; a
Seoul or Tokyo session would be graded "incomplete" on every US holiday. These
series are read whole, by studies and by a pre-market context line, so they
are kept the way the daily panel snapshot is: one parquet under `_snapshots/`,
rebuilt in full by the nightly job and pushed to the shared store.

WHAT THE SOURCE IS, STATED. Checked 19 Dec 2026 against IBKR history: Korea
(SK Hynix, Samsung) is served from 22 Apr 2025 only, Tokyo and Amsterdam for
five years, Taiwan (TSMC) refuses ("Details currently unavailable", second
attempt), and an expired futures contract is not served at all. The studies
need 2016 on, so every row here is Yahoo and is labelled `source = "yahoo"`;
`ES=F` and `NQ=F` are Yahoo's continuous front-month series, not a contract.
A zero or missing close is dropped (IBKR and Yahoo both carry a few).

`session_date` is the exchange's own local date. A Seoul bar dated D closed at
about 06:30 UTC on D, before the US open of D. FX rows (`KRW=X` etc.) are the
units of local currency per US dollar, except `EURUSD=X`.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

import numpy as np
import pandas as pd

log = logging.getLogger("tradepro.overseas_bars")

DIRNAME = "_snapshots"
NAME = "overseas_daily"
VERSION = 1
SOURCE = "yfinance"
START = "2006-01-01"

#: name -> (yahoo ticker, group, currency, approximate close in UTC)
#: The session date is the exchange's own local date (TZ below, by ticker suffix).
SERIES: dict[str, tuple[str, str, str, str]] = {
    "SKHYNIX":   ("000660.KS", "asia_semi", "KRW", "06:30"),
    "SAMSUNG":   ("005930.KS", "asia_semi", "KRW", "06:30"),
    "TSMC_TW":   ("2330.TW",   "asia_semi", "TWD", "05:30"),
    "TOKYO_ELECTRON": ("8035.T", "asia_semi", "JPY", "06:00"),
    "ADVANTEST": ("6857.T",    "asia_semi", "JPY", "06:00"),
    "KOSPI":     ("^KS11",     "asia_index", "KRW", "06:30"),
    "TAIEX":     ("^TWII",     "asia_index", "TWD", "05:30"),
    "NIKKEI":    ("^N225",     "asia_index", "JPY", "06:00"),
    "ASML_AS":   ("ASML.AS",   "europe", "EUR", "16:30"),
    "STOXX600":  ("^STOXX",    "europe", "EUR", "16:30"),
    "USDKRW":    ("KRW=X",     "fx", "KRW", ""),
    "USDTWD":    ("TWD=X",     "fx", "TWD", ""),
    "USDJPY":    ("JPY=X",     "fx", "JPY", ""),
    "EURUSD":    ("EURUSD=X",  "fx", "USD", ""),
    "ES_CONT":   ("ES=F",      "future_continuous", "USD", ""),
    "NQ_CONT":   ("NQ=F",      "future_continuous", "USD", ""),
    "VIX":       ("^VIX",      "vol_index", "USD", ""),
    "VIX3M":     ("^VIX3M",    "vol_index", "USD", ""),
    "VIX9D":     ("^VIX9D",    "vol_index", "USD", ""),
}
TZ = {".KS": "Asia/Seoul", "^KS11": "Asia/Seoul", ".TW": "Asia/Taipei", "^TWII": "Asia/Taipei",
      ".T": "Asia/Tokyo", "^N225": "Asia/Tokyo", ".AS": "Europe/Amsterdam", "^STOXX": "Europe/Berlin",
      "=X": "UTC", "=F": "America/New_York", "^VIX": "America/New_York"}


def tz_of(ticker: str) -> str:
    for k, v in TZ.items():
        if ticker == k or ticker.endswith(k) or ticker.startswith(k):
            return v
    return "UTC"


ASIA_BASKET = ("SKHYNIX", "SAMSUNG", "TSMC_TW", "TOKYO_ELECTRON", "ADVANTEST")
FX_OF = {"KRW": "USDKRW", "TWD": "USDTWD", "JPY": "USDJPY", "EUR": "EURUSD"}
#: An FX print this far from the median of the five sessions around it is a
#: bad tick (Yahoo: USD/TWD 1.80 on 25 Oct 2011 between 29.25 and 30.11), not
#: a move: the largest real one-day FX move in these four pairs is under 8%.
FX_SPIKE = 0.08
COLUMNS = ["session_date", "name", "ticker", "group", "currency", "open", "high", "low",
           "close", "adj_close", "volume", "source"]


def _yahoo(ticker: str) -> Optional[pd.DataFrame]:
    """Through the store's own Yahoo provider (rows labelled `yfinance`, raw
    close, adj_factor = adjusted close / close) — the one place in the code
    that talks to Yahoo for bars. Indexed by the exchange's local date."""
    from datetime import timedelta
    from .bar_cache.providers.yfinance_provider import YFinanceProvider
    df, _ = YFinanceProvider().fetch(ticker, "index_us", "1d", datetime(int(START[:4]), 1, 1, tzinfo=timezone.utc),
                                     datetime.now(timezone.utc) + timedelta(days=1))
    if df is None or df.empty:
        return None
    df = df.copy()
    idx = df.index.tz_convert(tz_of(ticker)) if df.index.tz is not None else df.index
    df.index = pd.to_datetime([str(i)[:10] for i in idx])
    return df


def clean(raw: pd.DataFrame, name: str) -> pd.DataFrame:
    """One series in the file's columns. Rows with a zero or missing close are
    dropped, and duplicated session dates keep the last."""
    ticker, group, ccy, _ = SERIES[name]
    df = raw.copy()
    df.index = pd.to_datetime([str(i)[:10] for i in df.index])
    df = df[~df.index.duplicated(keep="last")].sort_index()
    df.columns = [str(c).lower() for c in df.columns]
    close = pd.to_numeric(df["close"], errors="coerce")
    df = df[(close > 0) & close.notna()]
    if group == "fx":
        c = pd.to_numeric(df["close"], errors="coerce")
        med = c.rolling(5, center=True, min_periods=3).median()
        df = df[~((c / med - 1).abs() > FX_SPIKE)]
    c = pd.to_numeric(df["close"], errors="coerce").to_numpy(float)
    if "adj close" in df.columns:
        adj = pd.to_numeric(df["adj close"], errors="coerce").fillna(df["close"]).to_numpy(float)
    else:
        f = pd.to_numeric(df["adj_factor"], errors="coerce").fillna(1.0).to_numpy(float) if "adj_factor" in df.columns else 1.0
        adj = c * f
    out = pd.DataFrame({
        "session_date": df.index, "name": name, "ticker": ticker, "group": group, "currency": ccy,
        "open": pd.to_numeric(df["open"], errors="coerce").to_numpy(float),
        "high": pd.to_numeric(df["high"], errors="coerce").to_numpy(float),
        "low": pd.to_numeric(df["low"], errors="coerce").to_numpy(float),
        "close": c, "adj_close": adj,
        "volume": pd.to_numeric(df["volume"], errors="coerce").to_numpy(float) if "volume" in df.columns else np.nan,
        "source": SOURCE,
    })
    return out.reset_index(drop=True)[COLUMNS]


def build(*, fetch: Callable[[str], Optional[pd.DataFrame]] | None = None,
          now: datetime | None = None) -> tuple[pd.DataFrame, dict]:
    fetch = fetch or _yahoo
    frames, missing = [], []
    for name, (ticker, *_rest) in SERIES.items():
        try:
            raw = fetch(ticker)
        except Exception as e:  # noqa: BLE001 — one series must not stop the rest; it is named below
            log.warning("overseas bars: %s (%s) failed: %s", name, ticker, e)
            raw = None
        one = clean(raw, name) if raw is not None and not raw.empty else None
        if one is None or one.empty:
            missing.append(name)
        else:
            frames.append(one)
    if not frames:
        raise RuntimeError("overseas bars: no series had bars — refusing to write an empty file")
    df = pd.concat(frames, ignore_index=True)
    cover = {n: [str(g["session_date"].min().date()), str(g["session_date"].max().date()), int(len(g))]
             for n, g in df.groupby("name")}
    meta = {"version": VERSION, "source": SOURCE,
            "built_at_utc": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"),
            "missing": missing, "rows": int(len(df)), "coverage": cover}
    return df, meta


def paths(base_dir: Path) -> tuple[Path, Path]:
    d = Path(base_dir) / DIRNAME
    return d / f"{NAME}.parquet", d / f"{NAME}.json"


def _store():
    from .ibkr_bars import bar_store
    return bar_store()


def write(df: pd.DataFrame, meta: dict, *, store=None) -> dict:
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
    return {"rows": meta["rows"], "series": len(meta["coverage"]), "missing": meta["missing"],
            "bytes": pq.stat().st_size, "pushed_to_shared_store": pushed,
            "shared_store": mirror is not None}


def read(*, store=None) -> tuple[pd.DataFrame, dict] | None:
    """(long frame, label) from beside the store, fetched from the shared
    store when it is newer or absent locally. None when there is none."""
    try:
        store = store or _store()
        pq, mj = paths(store.base_dir)
        mirror = getattr(store, "_s3", None)
        for p in (mj, pq):
            if mirror is not None:
                mirror.refresh_if_newer(p) if p.exists() else mirror.download(p)
        if not (pq.exists() and mj.exists()):
            return None
        return pd.read_parquet(pq), json.loads(mj.read_text())
    except Exception as e:  # noqa: BLE001 — the caller says there is no file
        log.warning("overseas bars: read failed: %s", e)
        return None


def wide(df: pd.DataFrame, field: str = "close") -> pd.DataFrame:
    return df.pivot(index="session_date", columns="name", values=field).sort_index()


def usd_returns(df: pd.DataFrame) -> pd.DataFrame:
    """Close-to-close returns in US dollars per series, on each series' own
    session dates. FX is the same calendar date's rate, carried forward over
    an FX holiday; `adj_close` is used so a dividend is not a fall."""
    px, fx = wide(df, "adj_close"), wide(df, "close")
    out = {}
    for name, (_t, group, ccy, _c) in SERIES.items():
        if group not in ("asia_semi", "asia_index", "europe") or name not in px.columns:
            continue
        p = px[name].dropna()
        rate = fx[FX_OF[ccy]].reindex(fx.index.union(p.index)).sort_index().ffill().reindex(p.index)
        usd = p * rate if ccy == "EUR" else p / rate
        out[name] = usd.pct_change()
    return pd.DataFrame(out)


def asia_basket(df: pd.DataFrame) -> pd.Series:
    """Equal-weight daily USD return of whichever of the five Asian semis
    traded that date (ASIA_LEAD_V1 §1)."""
    r = usd_returns(df)
    cols = [c for c in ASIA_BASKET if c in r.columns]
    return r[cols].mean(axis=1, skipna=True).dropna()
