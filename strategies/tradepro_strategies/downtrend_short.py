"""Downtrend short — a rally that rolls over in a stock below its 200-day. NO orders.

The one bearish daily book of SHADOW_BOOKS_V1_TRADE_LOG.md §5: variant D3 of
TECHNICAL_SHORTS_V1.md, unchanged. THE RULE FAILED ITS BACKTEST (565 trades,
49% won, -0.10% a trade). It is recorded because it was the least bad daily
short and beat shorting the same stocks at random by 0.76 points. It gets no
orders; this module has no broker import.

Entry: RSI(14, Wilder) closes back below 70 after closing above it, while the
close is below its 200-day average. Short at the next session's open.
Exit, checked on each close after the fill: RSI below 50, or a close 8% above
the entry, or 10 sessions held. Cover at the next session's open.
Cost: 0.10% round trip plus 1% a year borrow for the days held.

The pass mark was set in the spec on 22 Dec 2026, before any session was
recorded, and is judged on forward trades only.
"""
from __future__ import annotations

import math
from typing import Callable

import numpy as np
import pandas as pd

from .indicators import rsi

VERSION, START = "DOWNTREND_SHORT_V1", "2026-12-22"
NAME = "Downtrend short — RSI falls back under 70 below the 200-day"
WARNING = "failed its backtest"
BACKTEST = {"avg_pct": -0.10, "win_pct": 49.0, "note": "565 trades, 2006-2026, variant D3 of TECHNICAL_SHORTS_V1 — FAILED"}
RSI_N, RSI_HIGH, RSI_COVER, SMA_N = 14, 70.0, 50.0, 200
STOP, MAX_HOLD, MIN_BARS = 0.08, 10, 252
COST, BORROW_A_YEAR, NOTIONAL, MAX_DAY_MOVE = 0.0010, 0.01, 10_000.0, 0.35
MIN_TRADES, MIN_DATES, PASS_MEAN, PASS_T = 100, 25, 0.10, 2.0


def _cost(entry_day: str, exit_day: str) -> float:
    days = max(0, (pd.Timestamp(exit_day) - pd.Timestamp(entry_day)).days)
    return COST + BORROW_A_YEAR * days / 365.0


def replay(sym: str, dates: list[str], o: list[float], c: list[float], start: str = START,
           kind: str = "sector_stock") -> tuple[list[dict], list[dict], list[str]]:
    """(closed, open, dropped) for one stock. One position at a time; signal on close i →
    short at open i+1; exit seen on close j → cover at open j+1."""
    closed, open_, dropped = [], [], []
    n = len(c)
    if n < MIN_BARS:
        return closed, open_, dropped
    cs = pd.Series(c, dtype=float)
    r = rsi(cs, RSI_N).to_numpy()
    sma = cs.rolling(SMA_N).mean().to_numpy()
    i = max(SMA_N, 1)
    while i < n:
        hit = (dates[i] >= start and math.isfinite(r[i]) and math.isfinite(r[i - 1]) and math.isfinite(sma[i])
               and r[i - 1] > RSI_HIGH and r[i] < RSI_HIGH and c[i] < sma[i])
        if not hit:
            i += 1
            continue
        base = {"symbol": sym, "kind": kind, "side": "short", "signal_date": dates[i], "rsi": round(float(r[i]), 1)}
        if i + 1 >= n:
            open_.append({**base, "waiting": True})      # short at an open that has not happened
            break
        k = i + 1
        fill = o[k]
        if not fill or fill <= 0 or abs(fill / c[i] - 1) > MAX_DAY_MOVE:
            dropped.append(f"{sym} {dates[i]}: entry open {fill} vs close {c[i]:.2f}")
            i += 1
            continue
        base.update(entry_date=dates[k], entry=round(float(fill), 2))
        exit_j, why, bad = None, None, None
        for j in range(k, n):
            if abs(c[j] / c[j - 1] - 1) > MAX_DAY_MOVE:
                bad = f"{sym} {dates[j]}: one-day move {100 * (c[j] / c[j - 1] - 1):+.0f}%"
                break
            why = ("RSI below 50" if r[j] < RSI_COVER else "stop: closed 8% above entry" if c[j] >= fill * (1 + STOP)
                   else f"{MAX_HOLD} sessions held" if j - k + 1 >= MAX_HOLD else None)
            if why:
                exit_j = j
                break
        if bad:
            dropped.append(bad)
            i = j + 1
            continue
        if exit_j is None or exit_j + 1 >= n:
            pct = -(c[-1] / fill - 1) - _cost(dates[k], dates[-1])
            open_.append({**base, "mark": round(float(c[-1]), 2), "mark_date": dates[-1],
                          "exit_signalled": why if exit_j is not None else None,
                          "pct": round(100 * pct, 3), "usd": round(NOTIONAL * pct, 2)})
            break
        px = o[exit_j + 1]
        if not px or px <= 0 or abs(px / c[exit_j] - 1) > MAX_DAY_MOVE:
            dropped.append(f"{sym} {dates[exit_j + 1]}: exit open {px} vs close {c[exit_j]:.2f}")
            i = exit_j + 2
            continue
        pct = -(px / fill - 1) - _cost(dates[k], dates[exit_j + 1])
        closed.append({**base, "exit_date": dates[exit_j + 1], "exit": round(float(px), 2), "exit_why": why,
                       "sessions": exit_j + 1 - k, "pct": round(100 * pct, 3), "usd": round(NOTIONAL * pct, 2)})
        i = exit_j + 1
    return closed, open_, dropped


def stat(rows: list[dict]) -> dict:
    rows = [r for r in rows if r.get("pct") is not None]
    if not rows:
        return {"trades": 0}
    p = np.array([r["pct"] for r in rows], float)
    return {"trades": len(rows), "signal_dates": len({r["signal_date"] for r in rows}),
            "win_pct": round(float((p > 0).mean() * 100), 1), "avg_pct": round(float(p.mean()), 3),
            "worst_pct": round(float(p.min()), 2), "total_usd": round(float(p.sum()) / 100 * NOTIONAL, 2)}


def clustered_t(rows: list[dict]) -> float | None:
    """t of the mean with one observation per signal date: trades from one day are close to one event."""
    by: dict[str, list[float]] = {}
    for r in rows:
        by.setdefault(r["signal_date"], []).append(float(r["pct"]))
    m = np.array([np.mean(v) for v in by.values()], float)
    if len(m) < 2 or m.std(ddof=1) == 0:
        return None
    return round(float(m.mean() / (m.std(ddof=1) / math.sqrt(len(m)))), 2)


def verdict(closed: list[dict]) -> str:
    rec = stat(closed)
    n, d = rec.get("trades", 0), rec.get("signal_dates", 0)
    if n < MIN_TRADES or d < MIN_DATES:
        return f"too few ({n} of {MIN_TRADES} closed trades, {d} of {MIN_DATES} signal dates)"
    if rec["avg_pct"] <= 0:
        return "FAIL"
    rows = sorted(closed, key=lambda r: (r["signal_date"], r["symbol"]))
    half = len(rows) // 2
    both = all(np.mean([r["pct"] for r in part]) > 0 for part in (rows[:half], rows[half:]))
    t = clustered_t(rows)
    if rec["avg_pct"] >= PASS_MEAN and t is not None and t >= PASS_T and both:
        return "PASS"
    return "below the mark — keep recording"


def build(load: Callable[[str], pd.DataFrame | None], symbols: list[str], sink: dict | None = None,
          kinds: dict[str, str] | None = None) -> dict:
    """`load(sym)`: adjusted open/close (and volume) indexed by session, as the other shadow books."""
    from .universe import poison_check
    closed, open_, dropped, missing = [], [], [], []
    last = None
    for s in symbols:
        df = load(s)
        if df is None or len(df) < MIN_BARS:
            missing.append(s)
            continue
        if "volume" in df.columns and not poison_check(df["close"].tolist(), df["volume"].fillna(0).tolist())[0]:
            missing.append(f"{s} (refused by the bad-bar check)")
            continue
        d = [str(t.date()) for t in df.index]
        last = max(last or d[-1], d[-1])
        cl, op, dr = replay(s, d, df["open"].tolist(), df["close"].tolist(), kind=(kinds or {}).get(s, "sector_stock"))
        closed += cl
        open_ += op
        dropped += dr
    closed.sort(key=lambda r: (r["exit_date"], r["symbol"]))
    waiting = [r for r in open_ if r.get("waiting")]
    held = [r for r in open_ if not r.get("waiting")]
    if sink is not None:
        sink["downtrend_short"] = {"closed": list(closed), "open": list(held)}
    return {"version": VERSION, "name": NAME, "record_start": START, "last_session": last, "warning": WARNING,
            "record": stat(closed), "verdict": verdict(closed), "open_summary": stat(held),
            "open": sorted(held, key=lambda r: (r["entry_date"], r["symbol"])),
            "short_at_next_open_no_orders": sorted(waiting, key=lambda r: r["symbol"]),
            "closed_recent": closed[-40:], "dropped": dropped, "missing": missing, "universe_n": len(symbols),
            "backtest": BACKTEST, "placed_orders": 0,
            "pass_mark": {"min_trades": MIN_TRADES, "min_signal_dates": MIN_DATES, "mean_pct": PASS_MEAN,
                          "t_clustered_by_signal_date": PASS_T, "and": "positive in both halves"}}
