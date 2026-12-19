"""MARKET_DIP_TIMING_V1: wait for market weakness, or buy now?

    python3 backtests/studies/market_dip_timing_v1.py [--write]

Gates and method: strategies/MARKET_DIP_TIMING_V1.md, committed before this
file produced a number. Golden bar store; 15 trend-lane names, equal weight.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tradepro_strategies import desk_verdict as D  # noqa: E402

NAMES = list(D.TREND_LANE)
START, SPLIT = "2007-01-01", "2017-01-01"
DEPTH = 5.0
OUT = ROOT / "backtests" / "market_dip_timing_v1_result.json"


def series(sym: str) -> tuple[pd.Series, pd.Series]:
    from tradepro_strategies.daily_bars import load_daily
    df = load_daily(sym, fetched_by="market-dip-timing").dropna(subset=["close"])
    idx = pd.Index([str(i)[:10] for i in df.index])
    f = df["adj_factor"].fillna(1.0).to_numpy(float) if "adj_factor" in df.columns else np.ones(len(df))
    c = pd.Series(df["close"].to_numpy(float), index=idx)
    return c[~c.index.duplicated()], pd.Series(c.to_numpy() * f, index=idx)[~idx.duplicated()]


def world():
    spy_c, _ = series("SPY")
    cal = spy_c.index[spy_c.index >= "2006-08-01"]
    rets = pd.DataFrame({s: series(s)[1].reindex(cal).pct_change(fill_method=None) for s in NAMES})
    basket = (1 + rets.mean(axis=1, skipna=True).fillna(0)).cumprod()      # equal weight, total return
    spy = spy_c.reindex(cal)
    return cal, basket, spy


def weak_days(spy: pd.Series, kind: str, depth: float) -> np.ndarray:
    if kind == "below_50d":
        return ((spy / spy.rolling(50).mean() - 1) * 100 <= -depth).to_numpy()
    return (spy < spy.rolling(200).mean()).to_numpy()


def run(cal, basket: pd.Series, weak: np.ndarray, *, max_wait_months: int | None = None, share_now: float = 0.0) -> pd.DataFrame:
    px = basket.to_numpy()
    months = pd.Series(np.arange(len(cal)), index=cal).groupby([d[:7] for d in cal]).first()
    arrive = [int(i) for m, i in months.items() if f"{m}-01" >= START]
    weak_idx = np.flatnonzero(weak)
    rows = []
    for k, i in enumerate(arrive):
        j = weak_idx[np.searchsorted(weak_idx, i)] if np.searchsorted(weak_idx, i) < len(weak_idx) else None
        forced = False
        if max_wait_months is not None and k + max_wait_months < len(arrive) and (j is None or j > arrive[k + max_wait_months]):
            j, forced = arrive[k + max_wait_months], True
        bought = j is not None
        jj = int(j) if bought else len(px) - 1
        gain = (px[i] / px[jj] - 1) * 100 * (1 - share_now)
        rows.append({"arrive": cal[i], "buy": cal[jj], "bought": bought, "forced": forced, "wait": jj - i, "gain": gain,
                     "shares_now": 1 / px[i], "shares_wait": share_now / px[i] + ((1 - share_now) / px[jj] if bought else 0.0),
                     "cash_left": 0.0 if bought else 1 - share_now})
    return pd.DataFrame(rows)


def stat(t: pd.DataFrame, last_px: float) -> dict:
    by = t.groupby("buy").gain.mean().to_numpy()
    tt = None if len(by) < 3 or by.std(ddof=1) == 0 else float(by.mean() / (by.std(ddof=1) / math.sqrt(len(by))))
    end_now = float(t.shares_now.sum() * last_px)
    end_wait = float(t.shares_wait.sum() * last_px + t.cash_left.sum())
    return {"units": int(len(t)), "buy_days": int(t[t.bought].buy.nunique()), "mean_gain_pct": round(float(t.gain.mean()), 2),
            "t_by_buy_day": None if tt is None else round(tt, 2), "units_better_by_waiting_pct": round(100 * float((t.gain > 0).mean())),
            "median_wait_sessions": float(t.wait.median()), "longest_wait_sessions": int(t.wait.max()),
            "never_bought_pct": round(100 * float((~t.bought).mean()), 1),
            "end_value_wait_vs_now_pct": round((end_wait / end_now - 1) * 100, 2)}


def main() -> int:
    cal, basket, spy = world()
    last = float(basket.iloc[-1])
    t = run(cal, basket, weak_days(spy, "below_50d", DEPTH))
    full = stat(t, last)
    h1, h2 = t[t.arrive < SPLIT], t[t.arrive >= SPLIT]
    by = t.groupby("buy").gain.sum()
    tot = float(t.gain.sum())
    share = round(100 * float(by.max()) / tot, 1) if tot > 0 else None
    gates = [
        {"id": "M1", "test": "at least 20 separate weak-market buy days", "result": f"{full['buy_days']} buy days", "pass": full["buy_days"] >= 20},
        {"id": "M2", "test": "mean outcome per unit above 0, t at least 2.0", "result": f"{full['mean_gain_pct']}%, t {full['t_by_buy_day']}",
         "pass": bool(full["mean_gain_pct"] > 0 and (full["t_by_buy_day"] or 0) >= 2.0)},
        {"id": "M3", "test": "mean above 0 in both halves", "result": f"{round(float(h1.gain.mean()), 2)}% / {round(float(h2.gain.mean()), 2)}%",
         "pass": bool(h1.gain.mean() > 0 and h2.gain.mean() > 0)},
        {"id": "M4", "test": "no single buy day above 40% of the summed gain",
         "result": "summed gain is not positive" if share is None else f"largest buy day {by.idxmax()}: {share}%", "pass": bool(share is not None and share <= 40)},
        {"id": "M5", "test": "waiting ends with more than buying now", "result": f"{full['end_value_wait_vs_now_pct']}% against buying now",
         "pass": full["end_value_wait_vs_now_pct"] > 0},
    ]
    yrs = (pd.Timestamp(cal[-1]) - pd.Timestamp(START)).days / 365.25
    waited_years = float(t.wait.mean()) / 252
    out = {"study": "MARKET_DIP_TIMING_V1", "gates_file": "strategies/MARKET_DIP_TIMING_V1.md",
           "verdict": "PASS" if all(g["pass"] for g in gates) else "FAIL", "passed": sum(g["pass"] for g in gates), "of": len(gates), "gates": gates,
           "period": {"from": START, "to": cal[-1], "years": round(yrs, 1)},
           "basket": {"names": NAMES, "total_return_pct_a_year": round((float(basket.iloc[-1] / basket[basket.index >= START].iloc[0]) ** (1 / yrs) - 1) * 100, 1)},
           "graded": {"all": full, "first_half": stat(h1, last), "second_half": stat(h2, last),
                      "buy_days": [{"day": d, "units": int(n), "mean_gain_pct": round(float(g), 2)}
                                   for d, n, g in zip(*[t[t.bought].groupby("buy").gain.agg(["size", "mean"]).reset_index()[c] for c in ("buy", "size", "mean")])]},
           "reported": {"depth_3pct": stat(run(cal, basket, weak_days(spy, "below_50d", 3.0)), last),
                        "depth_8pct": stat(run(cal, basket, weak_days(spy, "below_50d", 8.0)), last),
                        "spy_below_200d": stat(run(cal, basket, weak_days(spy, "below_200d", 0)), last),
                        "wait_at_most_6_months": stat(run(cal, basket, weak_days(spy, "below_50d", DEPTH), max_wait_months=6), last),
                        "half_now_half_on_weakness": stat(run(cal, basket, weak_days(spy, "below_50d", DEPTH), share_now=0.5), last),
                        "mean_wait_years": round(waited_years, 2),
                        "cash_yield_pct_a_year_to_break_even": (round(-full["mean_gain_pct"] / waited_years, 1) if waited_years > 0 else None)},
           "cash_while_waiting": "earns nothing"}
    print(json.dumps(out, indent=1))
    if "--write" in sys.argv:
        OUT.write_text(json.dumps(out, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
