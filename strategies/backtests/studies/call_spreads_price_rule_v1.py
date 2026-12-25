"""The bid/ask-judged price rule and the 2-times band on single-stock call spreads.

Pass mark: strategies/CALL_SPREADS_PRICE_RULE_GATES_V1.md (committed first).

    python backtests/studies/call_spreads_price_rule_v1.py [--dry]

Reads ~/.cache/tradepro/dolthub_options/STOCK_CALLS.jsonl. `--dry` prints input counts only.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import real_chain_stock_spreads_v1 as P  # noqa: E402
from price_rule_on_real_chains_v1 import FILLS, HALF, MAX_GAP, MIN_RECORD, QUOTE_SLACK, RULE, line, no_report, passes  # noqa: E402,F401
from rich_iv_spreads_v1 import load  # noqa: E402
from tradepro_strategies import spread_check as SC  # noqa: E402

M = float(RULE["expectancy_multiple"])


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


def past_loss(c: np.ndarray, sd: float, ld: float, sess: int) -> float | None:
    """The largest average past loss (share of width) of the full record and each half."""
    m = len(c) // 2
    out = []
    for x in (c, c[:m], c[m:]):
        h = SC.history_odds(x, x, x, right="C", short_dist=sd, long_dist=ld, sessions=sess)
        if not h.get("n"):
            return None
        out.append(float(h["avg_loss_share_of_width"]))
    return max(out)


def trades(q: pd.DataFrame, earn: dict) -> pd.DataFrame:
    spy = P.load_px("SPY")
    above = spy.adj > spy.adj.rolling(200).mean()
    rows = []
    for sym, qs in q.groupby("sym"):
        px = P.load_px(sym)
        if px is None:
            continue
        days, adj = px.index, px.adj.to_numpy(float)
        pos = {d: i for i, d in enumerate(days)}
        dates = earn.get(sym) or earn.get(sym.replace("-", "."))
        ed = pd.to_datetime(dates or [])
        rep_idx = np.array([int(days.searchsorted(e)) for e in sorted(ed)]) if len(ed) else np.array([], int)
        for d, g in qs.groupby("date"):
            i = pos.get(d)
            if i is None or d not in spy.index:
                continue
            ex = [e for e in g.expiry.unique() if 21 <= (pd.Timestamp(e) - d).days <= 45]
            if not ex:
                continue
            e = pd.Timestamp(min(ex, key=lambda z: abs((pd.Timestamp(z) - d).days - 30)))
            j = int(days.searchsorted(e, side="right")) - 1
            if e > days[-1] or j <= i:
                continue
            x = g[g.expiry == e]
            cs, close = chain_spot(x), float(px.close.iloc[i])
            if cs is None and not close > 0:
                continue
            S = cs if (cs is not None and abs(close / cs - 1) > 0.05) else close
            ST = S * float(adj[j] / adj[i])
            s = x[(x.bid > 0) & (x.ask >= x.bid) & x.delta.between(0.18, 0.33)]
            if not len(s):
                continue
            sh = s.iloc[(s.delta - 0.25).abs().argsort()[:1]].iloc[0]
            gap = x.strike - sh.strike
            c = x[(x.ask > 0) & (gap >= 0.025 * S) & (gap <= 0.08 * S)]
            if not len(c):
                continue
            lg = c.iloc[(c.strike - (sh.strike + 0.05 * S)).abs().argsort()[:1]].iloc[0]
            w = float(lg.strike - sh.strike)
            nat = float(sh.bid - lg.ask) / w
            if nat <= 0:
                continue
            mid = float((sh.bid + sh.ask) / 2 - (lg.bid + lg.ask) / 2) / w
            cost = min(max(ST - sh.strike, 0.0), w) / w
            fee = P.FEE + (P.FEE if cost > 0 else 0.0)
            sd, ld = (sh.strike - S) / S, (lg.strike - S) / S
            rec = adj[: i + 1]                                   # nothing after the entry day
            pl = past_loss(rec, sd, ld, SC.sessions_between(d.date(), e.date())) if len(rec) >= MIN_RECORD and sd > 0 else None
            se = spy.adj.loc[:e]
            rows.append({"sym": sym, "date": d, "expiry": e, "w": w, "nat": nat, "mid": mid, "cost": cost,
                         "pnl_nat": nat - cost - fee, "pnl_half": (nat + mid) / 2 - cost - fee, "pnl_mid": mid - cost - fee,
                         "delta": float(sh.delta), "long_delta": float(lg.delta), "past": np.nan if pl is None else pl,
                         "record": len(rec), "clean": no_report(d, e, dates),
                         "after_earnings": bool(len(rep_idx) and (((i - rep_idx) >= 1) & ((i - rep_idx) <= 3)).any()),
                         "spy_above_200d": bool(above.loc[d]), "spy_rose_after": bool(se.iloc[-1] > spy.adj.loc[d]),
                         "stock_ret": float(adj[j] / adj[i] - 1)})
    return pd.DataFrame(rows)


def report(s: pd.DataFrame) -> dict:
    r = {k: line(s, c) for k, c in FILLS.items()}
    return {**r, "meets_mark": {f: passes(r[f]) for f in FILLS}}


def full(s: pd.DataFrame) -> dict:
    by = s.groupby("sym")["pnl_nat"].agg(["mean", "count"]) if len(s) else pd.DataFrame(columns=["mean", "count"])
    top5 = list(by.sort_values("mean", ascending=False).index[:5])
    r = report(s)
    v = r["meets_mark"]
    return {"kept": r,
            "verdict": ("TOO FEW" if len(s) < 100 else "PASS" if v["bid_ask"] else
                        "FAIL: pays only if filled better than the quote" if (v["halfway"] or v["midpoint"]) else "FAIL"),
            "mean_credit_pct_of_width": {"midpoint": P.pct(s.mid.mean()), "bid_ask": P.pct(s.nat.mean()),
                                         "past_loss": P.pct(s.past.mean()), "cost_at_expiry": P.pct(s.cost.mean())} if len(s) else None,
            "known_on_the_day": {"spy_above_200d": report(s[s.spy_above_200d]), "spy_at_or_below_200d": report(s[~s.spy_above_200d])},
            "hindsight_only": {"spy_rose_to_expiry": report(s[s.spy_rose_after]), "spy_fell_to_expiry": report(s[~s.spy_rose_after])},
            "after_earnings_1_to_3": report(s[s.after_earnings]), "other": report(s[~s.after_earnings]),
            "by_name_at_bid_ask": {k: [int(x["count"]), P.pct(x["mean"])] for k, x in by.iterrows()},
            "without_five_best_names": {"removed": top5, **report(s[~s.sym.isin(top5)])}}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args(argv)
    earn = json.load(open(os.path.expanduser("~/.tradepro/research/earnings_history.json")))
    t = trades(load(["STOCK_CALLS.jsonl"], "Call"), earn)
    counts = {"trades_with_a_bid_ask_credit": int(len(t)), "names": int(t.sym.nunique()), "first": str(t.date.min().date()),
              "last": str(t.date.max().date()), "record_under_250_sessions": int((t.record < MIN_RECORD).sum()),
              "earnings_no_report": int((t.clean == True).sum()), "earnings_report_inside": int((t.clean == False).sum()),  # noqa: E712
              "earnings_cannot_tell": int(t.clean.isna().sum()), "spy_above_200d": int(t.spy_above_200d.sum()),
              "spy_at_or_below_200d": int((~t.spy_above_200d).sum()), "mean_short_delta": round(float(t.delta.mean()), 3)}
    if a.dry:
        print(json.dumps(counts, indent=1))
        return 0
    ok = t.past.notna()
    clean = t.clean == True  # noqa: E712

    def price(cr: pd.Series, mult: float) -> pd.Series:
        return ok & (cr + 1e-9 >= mult * t.past) & (cr >= float(RULE["min_credit_share"])) & (cr * t.w >= float(RULE["min_credit_usd"]))
    quote_bad = (t.mid > t.delta + QUOTE_SLACK) | (t.mid < t.long_delta - QUOTE_SLACK) | t.long_delta.isna()
    A = t[price(t.nat, M) & clean]
    B = t[price(t.mid, 2.0) & clean & ~quote_bad]
    asis = price(t.mid, M) & clean
    counts.update({"A_price_parts_at_bid_ask": int(price(t.nat, M).sum()), "A_kept": int(len(A)),
                   "B_price_parts_2x_at_midpoint": int(price(t.mid, 2.0).sum()),
                   "B_removed_by_quote_check": int((price(t.mid, 2.0) & clean & quote_bad).sum()), "B_kept": int(len(B)),
                   "in_both": int(len(A.index.intersection(B.index)))})
    out = {"gates_file": "CALL_SPREADS_PRICE_RULE_GATES_V1.md", "half_split": str(HALF.date()), "counts": counts,
           "test_A_judged_on_bid_ask_credit": full(A), "test_B_two_times_band": full(B),
           "no_verdict": {"all_call_spreads_no_filter": report(t), "rule_as_it_stands_midpoint_1_5x": report(t[asis]),
                          "band_1_5_to_2_with_quote_check": report(t[asis & ~price(t.mid, 2.0) & ~quote_bad]),
                          "no_filter_spy_above_200d": report(t[t.spy_above_200d]),
                          "no_filter_spy_at_or_below_200d": report(t[~t.spy_above_200d])}}
    f = Path(__file__).resolve().parents[1] / "call_spreads_price_rule_v1_result.json"
    f.write_text(json.dumps(out, indent=1, default=str) + "\n")
    print(json.dumps(out, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
