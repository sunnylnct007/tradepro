"""Relative-drop paper book — stocks that fell 8 points more than SPY in five
sessions while SPY is below its 200-day average. NO orders.

Rules and marks frozen in RELATIVE_DROP_BOOK_V1.md (16 Dec 2026) before any
session was recorded. Replayed from settled bars on every run, like the other
shadow books; this module has no broker import.
"""
from __future__ import annotations

from typing import Callable

import numpy as np
import pandas as pd

VERSION, START = "RELATIVE_DROP_BOOK_V1", "2026-12-16"
NAME = "Relative drop — 8 points behind SPY in 5 days, only when SPY < 200-day"
BEHIND, LOOKBACK, HOLD, MIN_PRICE, MIN_BARS = 0.08, 5, 10, 5.0, 252
COST, NOTIONAL, MAX_DAY_MOVE = 0.0010, 10_000.0, 0.35
MIN_TRADES, MIN_MONTHS, PASS_EXCESS = 100, 6, 0.59


def stat(rows: list[dict]) -> dict:
    if not rows:
        return {"trades": 0}
    p, x = np.array([r["pct"] for r in rows]), np.array([r["excess_pct"] for r in rows])
    return {"trades": len(rows), "win_pct": round(float((p > 0).mean() * 100), 1), "avg_pct": round(float(p.mean()), 3),
            "avg_excess_pct": round(float(x.mean()), 3), "worst_pct": round(float(p.min()), 2),
            "total_usd": round(float(p.sum()) / 100 * NOTIONAL, 2),
            "signal_months": len({r["signal_date"][:7] for r in rows})}


def verdict(rec: dict) -> str:
    n, m = rec.get("trades", 0), rec.get("signal_months", 0)
    if n < MIN_TRADES or m < MIN_MONTHS:
        return f"too few ({n} of {MIN_TRADES} closed trades, {m} of {MIN_MONTHS} months)"
    if rec["avg_excess_pct"] <= 0:
        return "FAIL"
    if rec["avg_excess_pct"] >= PASS_EXCESS and rec["avg_pct"] > 0:
        return "PASS"
    return "below the mark — keep recording"


#: Which SPY closes the 200-day test reads, said on the feed (30 Dec 2026). The
#: study (TECHNICAL_SCAN_V1) used closes adjusted for splits AND dividends, so
#: this book does. Past closes are scaled down by later dividends, which puts
#: this average about 0.25% under the one on unadjusted closes: on the 29 Dec
#: 2026 close SPY 736.27 was ABOVE this average (735.96) and BELOW the
#: unadjusted one (737.77) that sector_washout reads, as ITS study did. Both
#: are right by their own study; neither rule is changed.
SPY_SERIES = ("closes adjusted for splits and dividends, as in this rule's study; an average on unadjusted "
              "closes (sector washout, swing playbook) sits about 0.25% higher and can disagree near the line")


def run(frames: dict[str, pd.DataFrame], spy: pd.Series, start: str = START, sink: dict | None = None) -> dict:
    """`frames`: adjusted open/close (and raw_close) per stock; `spy`: adjusted close."""
    cal = spy.index
    o = pd.DataFrame({s: f["open"] for s, f in frames.items()}).reindex(cal)
    c = pd.DataFrame({s: f["close"] for s, f in frames.items()}).reindex(cal)
    raw = pd.DataFrame({s: f["raw_close"] if "raw_close" in f else f["close"] for s, f in frames.items()}).reindex(cal)
    sma = spy.rolling(200).mean()
    below = (spy < sma) & sma.notna()
    rel = c.pct_change(LOOKBACK, fill_method=None).sub(spy.pct_change(LOOKBACK, fill_method=None), axis=0)
    hit = rel <= -BEHIND
    known = rel.shift(1).notna()                 # "first day" needs yesterday's reading
    ok = (raw > MIN_PRICE) & (c.notna().cumsum() > MIN_BARS)
    sig = hit & ~hit.shift(1, fill_value=False) & known & ok
    sig = sig.mul(below, axis=0).astype(bool)
    jump = c.pct_change(fill_method=None).abs() > MAX_DAY_MOVE
    closed, open_, waiting, dropped = [], [], [], []
    n = len(cal)
    for s in c.columns:
        free_from = 0
        for i in np.flatnonzero(sig[s].to_numpy()):
            if str(cal[i].date()) < start or i < free_from:
                continue
            base = {"symbol": s, "signal_date": str(cal[i].date()), "behind_spy_pct": round(100 * float(rel[s].iloc[i]), 1),
                    "signal_close": round(float(raw[s].iloc[i]), 2)}
            if i + 1 >= n:
                waiting.append(base)
                continue
            e, x = i + 1, min(i + HOLD, n - 1)
            px, end = o[s].iloc[e], c[s].iloc[x]
            if not (px > 0 and end > 0):
                dropped.append(f"{s} {cal[i].date()}: no open on {cal[e].date()} or no close on {cal[x].date()}")
                continue
            if jump[s].iloc[e:x + 1].any() or abs(px / c[s].iloc[i] - 1) > MAX_DAY_MOVE:
                dropped.append(f"{s} {cal[i].date()}: one-day move over {MAX_DAY_MOVE:.0%}")
                free_from = x
                continue
            same = float((c.iloc[x] / o.iloc[e] - 1).mean())
            pct = float(end / px - 1) - COST
            row = {**base, "entry_date": str(cal[e].date()), "entry": round(float(px), 2),
                   "sessions_held": int(x - e + 1), "pct": round(100 * pct, 3), "excess_pct": round(100 * (pct - same), 3)}
            if i + HOLD <= n - 1:
                closed.append({**row, "exit_date": str(cal[x].date()), "exit": round(float(end), 2)})
            else:
                open_.append({**row, "mark_date": str(cal[x].date()), "mark": round(float(end), 2)})
            free_from = i + HOLD                 # one position per name
    rec = stat(closed)
    if sink is not None:                         # every trade, for the trade log
        sink["relative_drop"] = {"closed": list(closed), "open": list(open_)}
    active = bool(below.iloc[-1])
    return {"version": VERSION, "name": NAME, "record_start": start, "last_session": str(cal[-1].date()),
            "market_condition_met": active,
            "state": ("SPY is below its 200-day average: the rule is active" if active else
                      "SPY is above its 200-day average: no new signals by rule"),
            "spy_close": round(float(spy.iloc[-1]), 2),
            "spy_200d_average": round(float(sma.iloc[-1]), 2) if pd.notna(sma.iloc[-1]) else None,
            "spy_series": SPY_SERIES,
            "record": rec, "verdict": verdict(rec), "open_summary": stat(open_),
            "buy_at_next_open_on_paper": sorted(waiting, key=lambda r: r["behind_spy_pct"]),
            "open": sorted(open_, key=lambda r: (r["entry_date"], r["symbol"])),
            "closed_recent": sorted(closed, key=lambda r: (r["exit_date"], r["symbol"]))[-40:], "dropped": dropped,
            "universe_n": int(c.shape[1]), "placed_orders": 0,
            "pass_mark": {"min_trades": MIN_TRADES, "min_months": MIN_MONTHS, "avg_excess_pct": PASS_EXCESS},
            "warning": ("Unproven paper record, not a trade recommendation: the rule was picked after seeing its "
                        "backtest, 62% of that gain came from one year and the worst trade lost 64%.")}


def build(load: Callable[[str], pd.DataFrame | None], symbols: list[str], sink: dict | None = None) -> dict:
    from .universe import poison_check
    spy = load("SPY")
    if spy is None or len(spy) < 201:
        raise RuntimeError("SPY has too few daily bars for a 200-day average")
    frames, missing, stale = {}, [], []
    for s in symbols:
        df = load(s)
        if df is None or not len(df):
            missing.append(s)
            continue
        if not poison_check(df["close"].tolist(), df["volume"].fillna(0).tolist())[0]:
            missing.append(f"{s} (refused by the bad-bar check)")
            continue
        if df.index[-1] < spy.index[-1]:
            stale.append(f"{s} (bars to {df.index[-1].date()})")
        frames[s] = df
    if not frames:
        raise RuntimeError("no stock has daily bars")
    return {**run(frames, spy["close"], sink=sink), "missing": missing, "stale": stale}
