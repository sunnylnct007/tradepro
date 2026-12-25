"""SPY_CASH_SECURED_PUTS_V1: one-month cash-secured puts on SPY against holding SPY.

    python backtests/studies/spy_cash_secured_puts_v1.py

Pass mark and method: strategies/SPY_CASH_SECURED_PUTS_GATES_V1.md (committed
first). Reads the DoltHub SPY chains, the golden bar store and the FRED
3-month bill rate. Writes only its own result file.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import real_chain_index_spreads_v1 as X  # noqa: E402

FRED = Path.home() / ".cache" / "tradepro" / "fred" / "DGS3MO.csv"
START = pd.Timestamp("2020-01-01")
COMMISSION = 0.65
BANDS = {"delta_20": (0.20, 0.15, 0.25), "delta_30": (0.30, 0.25, 0.35)}


def bill_rate(days: pd.DatetimeIndex) -> pd.Series:
    f = pd.read_csv(FRED)
    s = pd.to_numeric(f.iloc[:, 1], errors="coerce")
    s.index = pd.to_datetime(f.iloc[:, 0])
    return (s.dropna() / 100.0).reindex(days.union(s.dropna().index)).ffill().reindex(days)


def simulate(q: pd.DataFrame, px: pd.DataFrame, rate: pd.Series, band, gated: bool, skip: int = 0):
    """Daily account value (put marked at intrinsic) and the list of puts sold."""
    tgt, lo, hi = band
    puts = {d: g for d, g in q[q.right == "Put"].groupby("date")}
    above = px.adj > px.adj.rolling(200).mean()
    first = sorted(d for d in puts if d >= START)
    days = px.index[px.index >= first[0]]
    hold_until = first[skip]                     # skip > 0: the first sale waits for a later quote day
    cash, pos, sold, value, idle = 1.0, None, [], [], 0
    prev = days[0]
    for d in days:
        cash *= 1 + float(rate[prev]) * (d - prev).days / 365.0
        S = float(px.raw[d])
        if pos and d >= pos["settle"]:
            pay = max(pos["k"] - S, 0.0)
            cash -= pos["n"] * pay * 100
            sold.append({**pos, "ST": S, "below_strike": bool(pay > 0), "settled": d,
                         "result_pct_of_cash": 100 * pos["n"] * 100 * (pos["bid"] - COMMISSION / 100 - pay) / pos["cash"]})
            pos = None
        if pos is None and d in puts and d >= hold_until and (not gated or bool(above[d])):
            g = puts[d]
            ex = [e for e in g.expiry.unique() if 21 <= (pd.Timestamp(e) - d).days <= 45]
            if ex:
                e = pd.Timestamp(min(ex, key=lambda z: abs((pd.Timestamp(z) - d).days - 30)))
                j = int(px.index.searchsorted(e, side="right")) - 1
                s = g[(g.expiry == e) & (g.bid > 0) & g.delta.abs().between(lo, hi)]
                if len(s) and e <= px.index[-1] and px.index[j] > d:
                    sh = s.iloc[(s.delta.abs() - tgt).abs().argsort()[:1]].iloc[0]
                    n = cash / (float(sh.strike) * 100)
                    pos = {"date": d, "expiry": e, "settle": px.index[j], "k": float(sh.strike), "bid": float(sh.bid),
                           "delta": float(sh.delta), "S": S, "n": n, "cash": cash}
                    cash += n * (float(sh.bid) * 100 - COMMISSION)
        if pos is None:
            idle += 1
        value.append(cash - (pos["n"] * 100 * max(pos["k"] - S, 0.0) if pos else 0.0))
        prev = d
    v = pd.Series(value, index=days)
    last = sold[-1]["settled"] if sold else days[-1]
    return v, pd.DataFrame(sold), idle, last


def monthly(v: pd.Series) -> pd.Series:
    m = v.groupby(v.index.to_period("M")).last()
    return pd.concat([pd.Series([v.iloc[0]], index=[m.index[0] - 1]), m]).pct_change().dropna()


def stats(r: pd.Series, bills: pd.Series) -> dict:
    if len(r) < 6:
        return {"months": int(len(r))}
    ann = float((1 + r).prod() ** (12 / len(r)) - 1)
    tb = float((1 + bills.reindex(r.index)).prod() ** (12 / len(r)) - 1)
    vol = float(r.std(ddof=1) * np.sqrt(12))
    eq = pd.concat([pd.Series([1.0]), (1 + r).cumprod()])
    dd = float((eq / eq.cummax() - 1).min())
    return {"months": int(len(r)), "return_a_year_pct": round(100 * ann, 2), "bills_a_year_pct": round(100 * tb, 2),
            "volatility_pct": round(100 * vol, 2), "return_for_risk": round((ann - tb) / vol, 2) if vol > 0 else None,
            "worst_fall_pct": round(100 * dd, 2), "worst_month": {"month": str(r.idxmin()), "pct": round(100 * float(r.min()), 2)},
            "return_over_worst_fall": round(ann / -dd, 2) if dd < 0 else None, "losing_months": int((r < 0).sum())}


def report(r: pd.Series, bills: pd.Series, mid) -> dict:
    return {"all": stats(r, bills), "first_half": stats(r[r.index < mid], bills), "second_half": stats(r[r.index >= mid], bills),
            "by_year_pct": {int(y): round(100 * float((1 + g).prod() - 1), 2) for y, g in r.groupby(r.index.year)}}


def main() -> int:
    q, px = X.load_quotes("SPY"), X.load_px("SPY")
    rate = bill_rate(px.index)
    runs = {f"{b}_{'spy_above_200d' if g else 'always'}": simulate(q, px, rate, BANDS[b], g) for b in BANDS for g in (False, True)}
    end = min(x[3] for x in runs.values())
    first = next(iter(runs.values()))[0].index[0]
    days = px.index[(px.index >= first) & (px.index <= end)]
    spy = (px.adj[days] / px.adj[days[0]])
    tb = pd.Series(np.cumprod([1.0] + [1 + float(rate[a]) * (b - a).days / 365.0 for a, b in zip(days[:-1], days[1:])]), index=days)
    rs, rb = monthly(spy), monthly(tb)
    mid = rs.index[len(rs) // 2]
    out = {"study": "SPY_CASH_SECURED_PUTS_V1", "gates_file": "strategies/SPY_CASH_SECURED_PUTS_GATES_V1.md",
           "window": [str(days[0].date()), str(days[-1].date())], "second_half_from": str(mid),
           "quote_days": int(q[q.date >= START].date.nunique()), "hold_spy": report(rs, rb, mid), "t_bills": report(rb, rb, mid),
           "versions": {}}
    S = out["hold_spy"]
    for name, (v, sold, idle, _) in runs.items():
        v = v[days]
        rep = report(monthly(v), rb, mid)
        halves = {}
        for h in ("first_half", "second_half"):
            a, b = rep[h], S[h]
            halves[h] = {"return_for_risk_above_spy": bool(a["return_for_risk"] > b["return_for_risk"]),
                         "return_above_bills": bool(a["return_a_year_pct"] > a["bills_a_year_pct"])}
        sold = sold[sold.settled <= end]
        rep.update({"puts_sold": int(len(sold)), "expired_below_strike_pct": round(100 * float(sold.below_strike.mean()), 1),
                    "average_premium_pct_of_strike": round(100 * float((sold.bid / sold.k).mean()), 2),
                    "average_delta": round(float(sold.delta.abs().mean()), 3), "average_days": round(float((sold.expiry - sold.date).dt.days.mean()), 1),
                    "worst_put_pct_of_account": round(float(sold.result_pct_of_cash.min()), 2),
                    "sessions_with_no_put_open_pct": round(100 * idle / len(v), 1), "pass_mark": halves,
                    "verdict": "PASS" if all(all(x.values()) for x in halves.values()) else "FAIL"})
        out["versions"][name] = rep
    # Added after the result was seen (not in the gates): the fall on daily values, and other first-sale days.
    def daily_fall(v):
        return round(100 * float((v / v.cummax() - 1).min()), 2)
    extra = {"worst_fall_daily_values_pct": {"hold_spy": daily_fall(spy), **{n: daily_fall(x[0][days]) for n, x in runs.items()}},
             "other_first_sale_days": {}}
    for b in BANDS:
        for g in (False, True):
            name, rows = f"{b}_{'spy_above_200d' if g else 'always'}", []
            for k in range(0, 13):
                v, sold, _, _ = simulate(q, px, rate, BANDS[b], g, skip=k)
                v = v[days]
                rep = report(monthly(v), rb, mid)
                ok = all(rep[h]["return_for_risk"] > S[h]["return_for_risk"] and rep[h]["return_a_year_pct"] > rep[h]["bills_a_year_pct"]
                         for h in ("first_half", "second_half"))
                rows.append({"first_sale": str(sold.date.iloc[0].date()), "return_a_year_pct": rep["all"]["return_a_year_pct"],
                             "return_for_risk": [rep["first_half"]["return_for_risk"], rep["second_half"]["return_for_risk"]],
                             "worst_fall_month_ends_pct": rep["all"]["worst_fall_pct"], "worst_fall_daily_pct": daily_fall(v),
                             "worst_put_pct_of_account": round(float(sold.result_pct_of_cash.min()), 2),
                             "by_year_2020_2022": [rep["by_year_pct"].get(2020), rep["by_year_pct"].get(2022)], "meets_mark": bool(ok)})
            key = lambda r: json.dumps({k: v for k, v in r.items() if k != "first_sale"}, sort_keys=True)  # noqa: E731
            seen, uniq = set(), []
            for r in rows:                             # a later start that lands on the same cycles is the same path
                if key(r) not in seen:
                    seen.add(key(r))
                    uniq.append(r)
            rows = uniq
            extra["other_first_sale_days"][name] = {"paths": len(rows), "meet_the_mark": int(sum(r["meets_mark"] for r in rows)),
                                                     "return_a_year_range": [min(r["return_a_year_pct"] for r in rows), max(r["return_a_year_pct"] for r in rows)],
                                                     "worst_fall_daily_range": [min(r["worst_fall_daily_pct"] for r in rows), max(r["worst_fall_daily_pct"] for r in rows)],
                                                     "rows": rows}
    out["added_after_the_result"] = extra
    f = Path(__file__).resolve().parents[1] / "spy_cash_secured_puts_v1_result.json"
    f.write_text(json.dumps(out, indent=1, default=str) + "\n")
    print(json.dumps(out, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
