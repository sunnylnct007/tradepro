"""Test 10: a call strike fixed on Monday — sell Monday, or wait for a green day?

Gates: strategies/CALL_ENTRY_DAY_GATES_V1.md (committed first).

    python backtests/studies/call_entry_day_v1.py [--dry]

Reads ~/.cache/tradepro/dolthub_options/STOCK_CALLS.jsonl (fetch_stock_calls.py there).
All credits and payoffs are shares of Monday's spot.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

CACHE = Path.home() / ".cache" / "tradepro" / "dolthub_options"
RULES = ("MON", "WAIT_GREEN", "WAIT_RED", "GREEN_ONLY")
MOVE = 0.01


def load_quotes() -> pd.DataFrame:
    rows = []
    with open(CACHE / "STOCK_CALLS.jsonl") as f:
        for line in f:
            x = json.loads(line)
            for r in x.get("rows") or []:
                rows.append((x["date"], r["act_symbol"], r["expiration"], r["strike"], r["bid"], r["ask"], r["delta"], r.get("vol")))
    q = pd.DataFrame(rows, columns=["date", "sym", "expiry", "strike", "bid", "ask", "delta", "iv"])
    for c in ("strike", "bid", "ask", "delta", "iv"):
        q[c] = pd.to_numeric(q[c], errors="coerce")
    q["date"], q["expiry"] = pd.to_datetime(q["date"]), pd.to_datetime(q["expiry"])
    q["sym"] = q["sym"].str.replace(".", "-", regex=False)
    return q.drop_duplicates(["date", "sym", "expiry", "strike"])


def load_px(sym: str):
    from tradepro_strategies.daily_bars import load_bars
    try:
        b = load_bars(sym, "1d")
    except Exception:  # noqa: BLE001
        return None
    if b is None or not len(b):
        return None
    idx = pd.to_datetime([str(t)[:10] for t in b.index])
    f = b["adj_factor"].fillna(1.0).astype(float).to_numpy() if "adj_factor" in b.columns else 1.0
    c = b["close"].astype(float).to_numpy()
    px = pd.DataFrame({"close": c, "high": b["high"].astype(float).to_numpy(), "adj": c * f}, index=idx)
    px = px[~px.index.duplicated(keep="last")].sort_index()
    px["hi20_rel"] = px.high.rolling(20).max() / px.close          # 20-session high as a multiple of the close
    px["e50_rel"] = px.adj.ewm(span=50, adjust=False).mean() / px.adj
    px.loc[px.index[:60], "e50_rel"] = np.nan
    px["ret"] = px.adj.pct_change()
    return px


def chain_spot(x: pd.DataFrame):
    """Strike at +0.50 delta, from the two listed calls nearest it."""
    y = x.dropna(subset=["delta"]).copy()
    y["g"] = (y.delta - 0.5).abs()
    y = y.sort_values("g").head(2)
    if not len(y) or y.g.iloc[0] > 0.12:
        return None
    if len(y) == 2 and y.delta.iloc[0] != y.delta.iloc[1]:
        (d0, k0), (d1, k1) = (y.delta.iloc[0], y.strike.iloc[0]), (y.delta.iloc[1], y.strike.iloc[1])
        k = k0 + (0.5 - d0) * (k1 - k0) / (d1 - d0)
        if min(k0, k1) * 0.9 <= k <= max(k0, k1) * 1.1:
            return float(k)
    return float(y.strike.iloc[0])


def bs_call(S: float, K: float, T: float, v: float) -> float:
    """Black–Scholes call, zero rate. Used only for the after-the-result diagnostics."""
    if T <= 0 or v <= 0:
        return max(S - K, 0.0)
    d1 = (math.log(S / K) + 0.5 * v * v * T) / (v * math.sqrt(T))
    N = lambda z: 0.5 * (1 + math.erf(z / math.sqrt(2)))  # noqa: E731
    return S * N(d1) - K * N(d1 - v * math.sqrt(T))


def quote(x: pd.DataFrame | None, K: float):
    """(bid, ask, how) for strike K in one day's chain for the expiry."""
    if x is None or not len(x):
        return None
    m = x[x.strike == K]
    if len(m):
        r = m.iloc[0]
        return (max(float(r.bid), 0.0) if np.isfinite(r.bid) else 0.0, float(r.ask), "quoted")
    return ("above" if K > x.strike.max() else "below" if K < x.strike.min() else "gap",)


def weeks(q: pd.DataFrame, lo: int = 30, hi: int = 45, aim: int = 37) -> tuple[pd.DataFrame, dict]:
    rows, info = [], {"names_without_bars": []}
    for sym, qs in q.groupby("sym"):
        px = load_px(sym)
        if px is None:
            info["names_without_bars"].append(sym)
            continue
        days = px.index
        pos = {d: i for i, d in enumerate(days)}
        by = {d: g for d, g in qs.groupby("date")}
        for mon in sorted(d for d in by if d.weekday() == 0):
            i = pos.get(mon)
            if i is None or i < 60:
                continue
            g = by[mon]
            ex = [e for e in g.expiry.unique() if lo <= (pd.Timestamp(e) - mon).days <= hi]
            if not ex:
                continue
            e = pd.Timestamp(min(ex, key=lambda z: abs((pd.Timestamp(z) - mon).days - aim)))
            j = int(days.searchsorted(e, side="right")) - 1
            if e > days[-1] or j <= i:
                continue
            x = g[g.expiry == e]
            cs, close = chain_spot(x), float(px.close.iloc[i])
            use_chain = cs is not None and abs(close / cs - 1) > 0.05
            S = cs if use_chain else close
            if not S or not S > 0:
                continue
            rel = lambda d: float(px.adj.loc[d] / px.adj.iloc[i])          # noqa: E731
            ST = S * float(px.adj.iloc[j] / px.adj.iloc[i])
            # snapshot days of the week and their colour
            cand = [mon, mon + pd.Timedelta(days=2), mon + pd.Timedelta(days=4)]
            col = {d: (float(px.ret.loc[d]) if d in pos else None) for d in cand}
            chains = {d: (by[d][by[d].expiry == e] if d in by else None) for d in cand}
            green = next((d for d in cand if col[d] is not None and col[d] >= MOVE), None)
            red = next((d for d in cand if col[d] is not None and col[d] <= -MOVE), None)
            fri = cand[2]
            day = {"MON": mon, "WAIT_GREEN": green or fri, "WAIT_RED": red or fri, "GREEN_ONLY": green}
            levels = {"A": S * float(px.hi20_rel.iloc[i])}
            if px.e50_rel.iloc[i] > 1:                                   # Monday's close below the 50-day EMA
                levels["B"] = S * float(px.e50_rel.iloc[i])
            for tag, lvl in levels.items():
                if not np.isfinite(lvl):
                    continue
                ks = np.sort(x.strike[x.strike >= lvl].unique())
                if not len(ks):
                    continue
                K = float(ks[0])
                m = quote(x, K)
                if m is None or len(m) != 3 or m[0] <= 0:
                    continue
                # long strike for the bear call spread, fixed on Monday
                c = x[(x.ask > 0) & (x.strike - K >= 0.05 * S) & (x.strike - K <= 0.10 * S)]
                L = float(c.iloc[(c.strike - (K + 0.075 * S)).abs().argsort()[:1]].strike.iloc[0]) if len(c) else None
                ivm = x[x.strike == K].iv.iloc[0]
                r = {"sym": sym, "date": mon, "strike_rule": tag, "S": S, "K": K, "dist_mon": K / S - 1, "dte": (e - mon).days,
                     "green_day": None if green is None else green.day_name()[:3], "red_day": None if red is None else red.day_name()[:3],
                     "payoff": max(ST - K, 0.0) / S, "breach": bool(ST > K), "stock_ret": ST / S - 1,
                     "spread_payoff": None if L is None else min(max(ST - K, 0.0), L - K) / S}
                # after-the-result diagnostics: plain delay to Wednesday / Friday, and a fixed-volatility model price
                for rule, d in {**day, "WED": cand[1], "FRI": cand[2]}.items():
                    if d is None:
                        continue
                    if d in pos and np.isfinite(ivm) and ivm > 0:
                        r[f"{rule}_model"] = bs_call(S * rel(d), K, ((e - d).days) / 365.0, float(ivm)) / S
                    qd = quote(chains.get(d), K) if d in pos else None
                    Sd = S * rel(d) if d in pos else None
                    if qd is None:
                        r[f"{rule}_how"] = "no snapshot"
                        continue
                    r[f"{rule}_how"] = qd[-1] if len(qd) == 3 else qd[0]
                    if len(qd) == 3:
                        r[f"{rule}_credit"] = qd[0] / S
                        r[f"{rule}_mid"] = (qd[0] + qd[1]) / 2 / S
                        r[f"{rule}_dist"] = K / Sd - 1
                    # sensitivity: a strike beyond the listed range is priced at zero (far out) or intrinsic (deep in)
                    r[f"{rule}_credit_imp"] = (qd[0] / S if len(qd) == 3 else 0.0 if qd[0] == "above"
                                               else max(Sd - K, 0.0) / S if qd[0] == "below" else np.nan)
                    if L is not None and len(qd) == 3:
                        ql = quote(chains.get(d), L)
                        if ql is not None and len(ql) == 3 and ql[1] > 0:
                            r[f"{rule}_spread"] = (qd[0] - ql[1]) / S
                rows.append(r)
    return pd.DataFrame(rows), info


def pct(x, n=3):
    return None if x is None or not np.isfinite(x) else round(100 * float(x), n)


def month_t(s: pd.DataFrame, col: str):
    m = s.groupby(s["date"].dt.to_period("M"))[col].mean().dropna()
    sd = m.std(ddof=1)
    return round(float(m.mean() / (sd / math.sqrt(len(m)))), 2) if len(m) > 2 and sd > 0 else None


def diff_block(s: pd.DataFrame, col: str, mid) -> dict:
    s = s.dropna(subset=[col])
    if not len(s):
        return {"n": 0}
    return {"n": len(s), "names": int(s.sym.nunique()), "mean_pct_of_spot": pct(s[col].mean()), "t_monthly_block": month_t(s, col),
            "first_half_pct": pct(s[s.date < mid][col].mean()), "second_half_pct": pct(s[s.date >= mid][col].mean()),
            "share_above_zero_pct": pct((s[col] > 0).mean(), 1)}


def report(t: pd.DataFrame, mid) -> dict:
    out = {"weeks": len(t), "names": int(t.sym.nunique()),
           "green_week_pct": pct(t.green_day.notna().mean(), 1), "red_week_pct": pct(t.red_day.notna().mean(), 1),
           "neither_pct": pct((t.green_day.isna() & t.red_day.isna()).mean(), 1),
           "first_green_day": {k: int(v) for k, v in t.green_day.value_counts().items()},
           "mean_strike_distance_monday_pct": pct(t.dist_mon.mean(), 2), "breach_pct": pct(t.breach.mean(), 1),
           "monday_credit_pct_of_spot": pct(t.MON_credit.mean())}
    t = t.copy()
    for c in [f"{r}_{k}" for r in (*RULES, "WED", "FRI") for k in ("credit", "mid", "spread", "model", "credit_imp", "dist")]:
        if c not in t.columns:
            t[c] = np.nan
    for rule in ("WAIT_GREEN", "WAIT_RED"):
        out[f"{rule}_matched_pct"] = pct(t[f"{rule}_credit"].notna().mean(), 1)
        out[f"{rule}_unmatched"] = {k: int(v) for k, v in t[f"{rule}_how"].value_counts().items() if k != "quoted"}
        t[f"d_{rule}"] = t[f"{rule}_credit"] - t.MON_credit
        t[f"d_{rule}_imp"] = t[f"{rule}_credit_imp"] - t.MON_credit
        t[f"d_{rule}_mid"] = t[f"{rule}_mid"] - t.MON_mid
        t[f"d_{rule}_spread"] = t[f"{rule}_spread"] - t.MON_spread
        out[f"{rule}_minus_MON"] = {"covered_call_bid": diff_block(t, f"d_{rule}", mid),
                                    "covered_call_mid_reported": diff_block(t, f"d_{rule}_mid", mid),
                                    "covered_call_out_of_range_strikes_filled_in": diff_block(t, f"d_{rule}_imp", mid),
                                    "call_spread_bid_ask": diff_block(t, f"d_{rule}_spread", mid)}
    # ── diagnostics added AFTER the graded result was seen (see the result file) ──
    cat = t.green_day.fillna("none")
    d = t.d_WAIT_GREEN
    out["after_result_diagnostics"] = {
        "wait_green_by_first_green_day": {k: {"weeks": int((cat == k).sum()), "matched": int(d[cat == k].notna().sum()),
                                              "mean_pct_of_spot": pct(d[cat == k].mean())} for k in ("Mon", "Wed", "Fri", "none")},
        "wait_green_reweighted_to_all_weeks_pct_of_spot": pct(sum((cat == k).mean() * (d[cat == k].mean() if d[cat == k].notna().any() else 0.0)
                                                                  for k in ("Mon", "Wed", "Fri", "none"))),
        "plain_delay_WED_minus_MON": diff_block(t.assign(x=t.WED_credit - t.MON_credit), "x", mid),
        "plain_delay_FRI_minus_MON": diff_block(t.assign(x=t.FRI_credit - t.MON_credit), "x", mid),
        "wait_green_minus_plain_delay_same_day_count": None,
        "model_fixed_volatility_same_weeks": {
            rule: diff_block(t[t[f"d_{rule}"].notna()].assign(x=t[f"{rule}_model"] - t.MON_model), "x", mid) for rule in ("WAIT_GREEN", "WAIT_RED")},
        "real_minus_model_same_weeks": {
            rule: diff_block(t.assign(x=t[f"d_{rule}"] - (t[f"{rule}_model"] - t.MON_model)), "x", mid) for rule in ("WAIT_GREEN", "WAIT_RED")},
        "model_fixed_volatility_all_weeks": {
            rule: diff_block(t.assign(x=t[f"{rule}_model"] - t.MON_model), "x", mid) for rule in ("WAIT_GREEN", "WAIT_RED", "WED", "FRI")},
        "stock_move_monday_to_friday_pct": None}
    del out["after_result_diagnostics"]["wait_green_minus_plain_delay_same_day_count"], out["after_result_diagnostics"]["stock_move_monday_to_friday_pct"]
    # GREEN-ONLY against MON on total option P&L
    pm = t.MON_credit - t.payoff
    go = np.where(t.green_day.isna(), 0.0, t.GREEN_ONLY_credit - t.payoff)
    t["d_GO"] = go - pm
    ps = t.MON_spread - t.spread_payoff
    gs = np.where(t.green_day.isna(), 0.0, t.GREEN_ONLY_spread - t.spread_payoff)
    t["d_GO_spread"] = gs - ps
    out["GREEN_ONLY_minus_MON_option_pnl"] = {"covered_call": diff_block(t, "d_GO", mid), "call_spread": diff_block(t, "d_GO_spread", mid)}
    # the conditional view: selected on the outcome
    c = t[t.green_day.isin(["Wed", "Fri"])].copy()
    c["d"] = c.GREEN_ONLY_credit - c.MON_credit
    out["conditional_green_on_wed_or_fri_SELECTED_ON_OUTCOME"] = diff_block(c, "d", mid)
    n = t[t.green_day.isna()].copy()
    n["d"] = n.WAIT_GREEN_credit - n.MON_credit
    out["weeks_with_no_green_day_friday_minus_monday"] = diff_block(n, "d", mid)
    # by rule: credit, distance, breach
    by = {}
    for rule in RULES:
        s = t.dropna(subset=[f"{rule}_credit"])
        s = s[s[f"{rule}_dist"] > 0] if len(s) else s
        if not len(s):
            continue
        full = t.dropna(subset=[f"{rule}_credit"])
        by[rule] = {"weeks_sold": len(full), "credit_pct_of_spot": pct(full[f"{rule}_credit"].mean()),
                    "distance_to_strike_pct": pct(full[f"{rule}_dist"].mean(), 2),
                    "credit_over_distance": round(float(s[f"{rule}_credit"].mean() / s[f"{rule}_dist"].mean()), 3),
                    "breach_pct": pct(full.breach.mean(), 1), "option_pnl_pct_of_spot": pct((full[f"{rule}_credit"] - full.payoff).mean()),
                    "spread_pnl_pct_of_spot": pct((full[f"{rule}_spread"] - full.spread_payoff).mean())}
    out["by_rule"] = by
    out["covered_call_monday_vs_holding"] = {"stock_mean_return_pct": pct(t.stock_ret.mean(), 2),
                                             "covered_call_mean_return_pct": pct((t.stock_ret + t.MON_credit - t.payoff).mean(), 2),
                                             "credit_pct": pct(t.MON_credit.mean(), 2), "upside_given_up_pct": pct(t.payoff.mean(), 2),
                                             "difference_t_monthly_block": month_t(t.assign(d=t.MON_credit - t.payoff), "d")}
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args(argv)
    q = load_quotes()
    t, info = weeks(q)
    if a.dry:
        print({"quote_rows": len(q), "dates": int(q.date.nunique()), "names": int(q.sym.nunique()), "name_weeks": len(t),
               "by_strike_rule": {k: int(v) for k, v in t.strike_rule.value_counts().items()},
               "wait_green_matched_pct": pct(t.WAIT_GREEN_credit.notna().mean(), 1),
               "how": {k: int(v) for k, v in t.WAIT_GREEN_how.value_counts().items()},
               "green_week_pct": pct(t.green_day.notna().mean(), 1), "spread_leg_pct": pct(t.MON_spread.notna().mean(), 1),
               "mean_dist_pct": pct(t.dist_mon.mean(), 2), "mean_dte": round(float(t.dte.mean()), 1), **info})
        return 0
    mid = t.date.min() + (t.date.max() - t.date.min()) / 2
    out = {"gates": "CALL_ENTRY_DAY_GATES_V1.md", "first": str(t.date.min().date()), "last": str(t.date.max().date()),
           "half_split": str(mid.date()), **info,
           "A_resistance": report(t[t.strike_rule == "A"], mid), "B_trend_line": report(t[t.strike_rule == "B"], mid)}
    # Amendment 1: the two expiries the source mostly quotes, reported with no verdict
    for name, (lo, hi, aim) in {"reported_22_29_days": (22, 29, 25), "reported_46_50_days": (46, 50, 46)}.items():
        u, _ = weeks(q, lo, hi, aim)
        m2 = u.date.min() + (u.date.max() - u.date.min()) / 2
        out[name] = {"A_resistance": report(u[u.strike_rule == "A"], m2), "B_trend_line": report(u[u.strike_rule == "B"], m2)}
    f = Path(__file__).resolve().parents[1] / "call_entry_day_v1_result.json"
    f.write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps(out, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
