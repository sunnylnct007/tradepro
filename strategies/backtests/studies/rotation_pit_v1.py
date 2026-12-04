"""Momentum rotation on a point-in-time universe (GATES_V5, 3 Dec 2026).

Gates: strategies/MOMENTUM_ROTATION_GATES_V5_POINT_IN_TIME.md (committed
before this run). Reproduce:

    uv run python backtests/studies/rotation_pit_v1.py [--refresh]

Downloads (cached under ~/.cache/tradepro/rotation_pit_v1/, research only —
nothing is written to the golden store):
  * the pinned S&P 500 membership CSV (fja05680/sp500 @ PIN)
  * yfinance daily bars for every name in the index since 2008, plus SPY
  * Yahoo sectors for removed names; Wikipedia GICS for current members
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import logging
import sys
import warnings
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd

from tradepro_strategies import momentum_rotation as mr

PIN = "a2430f2af0c79ddf0748e91de11bdeb1616ab5a7"
CSV_URL = ("https://raw.githubusercontent.com/fja05680/sp500/" + PIN +
           "/S%26P%20500%20Historical%20Components%20%26%20Changes%20(Updated).csv")
CACHE = Path.home() / ".cache" / "tradepro" / "rotation_pit_v1"
FIRST = "2008-01-01"
PRICE_FROM = "2006-06-01"          # 252-session history before the first decision
VERDICT_FROM = "2018-01-01"
PER_SECTOR = 9
REUSE_GRACE_DAYS = 30
CLOSE_BAND = 2.0

YAHOO_TO_GICS = {
    "Technology": "Information Technology", "Healthcare": "Health Care",
    "Financial Services": "Financials", "Consumer Cyclical": "Consumer Discretionary",
    "Consumer Defensive": "Consumer Staples", "Basic Materials": "Materials",
    "Communication Services": "Communication Services", "Industrials": "Industrials",
    "Energy": "Energy", "Utilities": "Utilities", "Real Estate": "Real Estate",
}


def yahoo(t: str) -> str:
    return t.replace(".", "-")


# ── membership ──────────────────────────────────────────────────────────

def membership(refresh: bool) -> pd.DataFrame:
    """Rows = change dates, value = frozenset of members from that date."""
    f = CACHE / f"sp500_{PIN[:8]}.csv"
    if refresh or not f.exists():
        import requests
        r = requests.get(CSV_URL, timeout=60)
        r.raise_for_status()
        f.write_text(r.text)
    rows = [(pd.Timestamp(d), frozenset(t.split(","))) for d, t in csv.reader(io.StringIO(f.read_text()))
            if d != "date"]
    return pd.Series(dict(rows)).sort_index()


def member_frame(lists: pd.Series, dates: pd.DatetimeIndex, cols: list[str]) -> pd.DataFrame:
    idx = lists.index.searchsorted(dates, side="right") - 1
    out = np.zeros((len(dates), len(cols)), dtype=bool)
    pos = {c: i for i, c in enumerate(cols)}
    for k in np.unique(idx):
        if k < 0:
            continue
        rows = np.where(idx == k)[0]
        for t in lists.iloc[k]:
            j = pos.get(t)
            if j is not None:
                out[rows, j] = True
    return pd.DataFrame(out, index=dates, columns=cols)


# ── prices + sectors ────────────────────────────────────────────────────

def prices(tickers: list[str], refresh: bool) -> dict[str, pd.DataFrame]:
    f = CACHE / "bars.parquet"
    if refresh or not f.exists():
        import yfinance as yf
        warnings.filterwarnings("ignore")
        logging.disable(logging.CRITICAL)
        frames = []
        for i in range(0, len(tickers), 150):
            chunk = tickers[i:i + 150]
            d = yf.download([yahoo(t) for t in chunk], start=PRICE_FROM, progress=False,
                            auto_adjust=False, group_by="ticker", threads=True, timeout=30)
            print(f"bars: {min(i + 150, len(tickers))}/{len(tickers)}", file=sys.stderr, flush=True)
            for t in chunk:
                try:
                    x = d[yahoo(t)].dropna(subset=["Close"])
                except KeyError:
                    continue
                if len(x):
                    x = x[["Open", "Close", "Adj Close", "Volume"]].copy()
                    x["sym"] = t
                    frames.append(x)
        logging.disable(logging.NOTSET)
        allb = pd.concat(frames)
        allb.index.name = "date"
        allb.reset_index().to_parquet(f)
    b = pd.read_parquet(f)
    return {s: g.set_index("date").drop(columns="sym") for s, g in b.groupby("sym")}


def sectors(current: set[str], removed: list[str], refresh: bool) -> dict[str, str]:
    f = CACHE / "sectors.json"
    have = {} if (refresh or not f.exists()) else json.loads(f.read_text())
    if not have.get("_current"):
        from tradepro_strategies.universes.wikipedia import fetch_universe
        have["_current"] = {s.ticker.replace("-", "."): s.sector for s in fetch_universe("sp500")}
    rem = have.setdefault("_removed", {})
    todo = [t for t in removed if t not in rem]
    if todo:
        import yfinance as yf
        logging.disable(logging.CRITICAL)
        from concurrent.futures import ThreadPoolExecutor
        pool = ThreadPoolExecutor(max_workers=4)
        for k, t in enumerate(todo):
            try:   # a Yahoo .info call can hang with no timeout of its own
                info = pool.submit(lambda x=t: yf.Ticker(yahoo(x)).info).result(timeout=20)
                rem[t] = YAHOO_TO_GICS.get(info.get("sector") or "", "")
            except Exception:  # noqa: BLE001
                rem[t] = ""
            if k % 25 == 0:
                print(f"sectors: {k}/{len(todo)}", file=sys.stderr, flush=True)
                f.write_text(json.dumps(have))
        logging.disable(logging.NOTSET)
    f.write_text(json.dumps(have))
    out = {t: s for t, s in rem.items() if s}
    out.update({t: s for t, s in have["_current"].items() if s})
    return out


def build_panels(bars: dict[str, pd.DataFrame], first_day: dict[str, pd.Timestamp],
                 current: set[str], sec: dict[str, str]) -> tuple[mr.Panels, list[str]]:
    spy = bars["SPY"]
    dates = pd.DatetimeIndex(spy.index)
    ac, ao, rc, v, reused = {}, {}, {}, {}, []
    for s, df in bars.items():
        if s == "SPY":
            continue
        # bars are only requested from PRICE_FROM, so a name in the index before
        # then is judged against that date, not its first day in the index
        joined = max(first_day[s], pd.Timestamp(PRICE_FROM)) if s in first_day else None
        if s not in current and joined is not None and df.index[0] > joined + pd.Timedelta(days=REUSE_GRACE_DAYS):
            reused.append(s)              # a later company on the same ticker
            continue
        fac = (df["Adj Close"] / df["Close"]).fillna(1.0)
        ac[s], ao[s] = df["Adj Close"], df["Open"] * fac
        rc[s], v[s] = df["Close"], df["Volume"]

    def panel(d):
        return pd.DataFrame(d).reindex(dates)
    P = mr.Panels(dates=dates, adj_close=panel(ac), adj_open=panel(ao), raw_close=panel(rc),
                  volume=panel(v), spy=spy["Adj Close"], sectors=sec)
    return P, reused


# ── universes ───────────────────────────────────────────────────────────

def u1_frame(P: mr.Panels, member: pd.DataFrame, p: mr.Params) -> pd.DataFrame:
    """At each decision: the 9 most liquid priced members per sector, known then."""
    traded = (P.raw_close * P.volume).rolling(p.liquidity_window, min_periods=40).median()
    run = P.dates[P.dates >= pd.Timestamp(FIRST)]
    out = pd.DataFrame(False, index=P.dates, columns=member.columns)
    for t in mr.rebalance_dates(run, p):
        ok = member.loc[t] & traded.loc[t].notna()
        cand = pd.DataFrame({"tv": traded.loc[t][ok],
                             "sec": [P.sectors.get(s, "") for s in ok.index[ok]]})
        cand = cand[cand.sec != ""]
        top = cand.sort_values("tv", ascending=False).groupby("sec").head(PER_SECTOR).index
        out.loc[t, list(top)] = True
    return out


def ew_hold(P: mr.Panels, held: pd.DataFrame | None, start: str, end: str | None) -> pd.Series:
    """Daily average return of the universe's priced names. `held` = which
    names are in the universe each day (None = every column)."""
    r = P.adj_close.ffill(limit=5).pct_change(fill_method=None)
    if held is not None:
        r = r.where(held.reindex_like(r).fillna(False).astype(bool))
    run = P.dates[(P.dates >= pd.Timestamp(start)) & (P.dates <= pd.Timestamp(end or P.dates[-1]))]
    return (1 + r.reindex(run).mean(axis=1).fillna(0)).cumprod()


def held_from_decisions(u: pd.DataFrame) -> pd.DataFrame:
    """U1 between decisions = the set chosen at the latest decision."""
    on = u.any(axis=1)
    return u.where(on).ffill().fillna(False).astype(bool)


# ── run ─────────────────────────────────────────────────────────────────

ENGINE = dict(base_allocation=1.0, alert_halve=None, alert_cash=None)


def run_one(P: mr.Panels, p: mr.Params, held_ew: pd.DataFrame | None) -> dict:
    res = mr.backtest(p, panels=P)
    nav = res["nav"]
    spy = P.spy.reindex(nav.index).ffill()
    return {"strategy": mr._stats(nav),
            "equal_weight_hold": mr._stats(ew_hold(P, held_ew, p.start, p.end)),
            "spy": mr._stats(spy / spy.iloc[0]),
            "activity": res["activity"]}


def coverage(lists: pd.Series, priced: set[str]) -> dict[int, float]:
    out = {}
    s = lists[lists.index >= pd.Timestamp(FIRST)]
    for y, g in s.groupby(s.index.year):
        tot = sum(len(m) for m in g)
        miss = sum(len(m - priced) for m in g)
        out[int(y)] = round(100 * miss / tot, 1)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "rotation_pit_v1_result.json"))
    a = ap.parse_args(argv)
    CACHE.mkdir(parents=True, exist_ok=True)

    lists = membership(a.refresh)
    since = lists[lists.index >= pd.Timestamp(FIRST) - pd.Timedelta(days=400)]
    ever = sorted(set().union(*since.values))
    current = set(lists.iloc[-1])
    first_day = {}
    for d, m in lists.items():
        for t in m:
            first_day.setdefault(t, d)

    survivors, _ = mr.load_universe()
    survivors = [x.replace("-", ".") for x in survivors]   # harvest uses BRK-B, the index list BRK.B
    want = sorted(set(ever) | set(survivors) | {"SPY"})
    bars = prices(want, a.refresh)
    sec = sectors(current, [t for t in ever if t not in current and t in bars], a.refresh)
    P, reused = build_panels(bars, first_day, current, sec)
    cols = list(P.adj_close.columns)
    member = member_frame(lists, P.dates, cols)
    priced = set(cols)

    base = mr.Params()
    out = {"gates": "MOMENTUM_ROTATION_GATES_V5_POINT_IN_TIME.md", "membership_pin": PIN,
           "symbols_priced": len(cols), "reused_tickers_dropped": reused,
           "unpriced_member_pct_by_year": coverage(lists, priced),
           "no_sector": sorted(t for t in ever if t in priced and t not in sec), "runs": {}}

    u1 = u1_frame(P, member, base)
    u2 = member & P.adj_close.notna()
    c0_cols = [s for s in survivors if s in priced]
    c0 = pd.DataFrame(False, index=P.dates, columns=cols)
    c0[c0_cols] = True
    held = {"U1": held_from_decisions(u1), "U2": u2, "C0": c0}
    masks = {"U1": u1, "U2": u2, "C0": c0}
    windows = {"verdict_2018_now": (VERDICT_FROM, None), "biased_2008_2017": (FIRST, "2017-12-31"),
               "full_2008_now": (FIRST, None)}
    for uname, m in masks.items():
        Pu = replace(P, member=m)
        for wname, (s, e) in windows.items():
            for kind, kw in (("engine_alone", ENGINE), ("account", {})):
                p = replace(base, start=s, end=e, **kw)
                key = f"{uname}/{wname}/{kind}"
                out["runs"][key] = run_one(Pu, p, held[uname])
                r = out["runs"][key]
                print(f"{key:42s} strat {r['strategy']['cagr_pct']:6.2f}%  dd {r['strategy']['max_drawdown_pct']:6.1f}"
                      f"  | hold {r['equal_weight_hold']['cagr_pct']:6.2f}%  | spy {r['spy']['cagr_pct']:6.2f}%",
                      flush=True)

    # golden-store control (data check)
    try:
        g = mr.backtest(replace(base, start=FIRST, **ENGINE))
        out["golden_store_C0_engine_full_cagr"] = g["metrics"]["account"]["cagr_pct"]
    except Exception as exc:  # noqa: BLE001
        out["golden_store_C0_engine_full_cagr"] = None
        out["golden_store_error"] = str(exc)[:200]

    R = out["runs"]
    e = R["U1/verdict_2018_now/engine_alone"]
    acct = R["U1/verdict_2018_now/account"]
    margin = e["strategy"]["cagr_pct"] - e["equal_weight_hold"]["cagr_pct"]
    c0f = R["C0/full_2008_now/engine_alone"]["strategy"]["cagr_pct"]
    gold = out["golden_store_C0_engine_full_cagr"]
    v = {
        "P1_engine_vs_hold_margin_pts": round(margin, 2),
        "P1": "PASS" if margin >= 0 else "FAIL",
        "P2": "PASS" if e["strategy"]["cagr_pct"] > e["spy"]["cagr_pct"] else "FAIL",
        "P3": "PASS" if acct["strategy"]["max_drawdown_pct"] > -25 else "FAIL",
        "close": bool(abs(margin) < CLOSE_BAND),
        "shrinkage_U1_vs_C0_verdict": round(e["strategy"]["cagr_pct"]
                                            - R["C0/verdict_2018_now/engine_alone"]["strategy"]["cagr_pct"], 2),
        "data_check_C0_yf_vs_gold_pts": None if gold is None else round(c0f - gold, 2),
    }
    v["data_mismatch"] = bool(v["data_check_C0_yf_vs_gold_pts"] is not None and abs(v["data_check_C0_yf_vs_gold_pts"]) > 5)
    if v["data_mismatch"]:
        v["verdict"] = "NO VERDICT — data mismatch"
    elif v["close"]:
        v["verdict"] = "CLOSE — buy delisted data before deciding"
    else:
        v["verdict"] = "PASS" if all(v[k] == "PASS" for k in ("P1", "P2", "P3")) else "FAIL"
    out["verdict"] = v
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps(v, indent=1, default=str))
    print("unpriced % by year:", out["unpriced_member_pct_by_year"])
    return 0


if __name__ == "__main__":
    rc = main()
    sys.stdout.flush()
    import os
    os._exit(rc)   # a hung Yahoo lookup thread must not hold the process open
