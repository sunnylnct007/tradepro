"""Put spreads sold at an IV rank of 50 or more with verified no earnings before expiry.

Gates: strategies/IV_RANK_NO_EARNINGS_GATES_V1.md (committed first).

    python backtests/studies/iv_rank_no_earnings_v1.py [--dry]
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
from real_chain_stock_spreads_v1 import jack_t, load_px, pct  # noqa: E402
from rich_iv_spreads_v1 import RANK, account, block, halves, iv_readings, load, shares, trades  # noqa: E402

MAX_GAP = 110
CHIPS = {"MU", "AMD", "NVDA", "AVGO", "STX", "WDC", "DELL", "MRVL", "SNDK", "SMCI", "INTC", "QCOM", "TXN", "AMAT", "LRCX", "KLAC"}


def verified_clean(sym: str, d: pd.Timestamp, e: pd.Timestamp, dates: list[str] | None) -> bool | None:
    """True = no earnings in (d, e]; False = earnings inside; None = cannot tell."""
    if sym == "SPY":
        return True
    ed = pd.DatetimeIndex(sorted(pd.to_datetime(dates or [])))
    if not len(ed) or ed[0] > d or ed[-1] < e:
        return None
    if ((ed > d) & (ed <= e)).any():
        return False
    before, after = ed[ed <= d], ed[ed > e]
    if not len(after):                       # a date exactly on the expiry was handled above
        return None
    return True if (after[0] - before[-1]).days <= MAX_GAP else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    earn = json.load(open(os.path.expanduser("~/.tradepro/research/earnings_history.json")))
    qp = load(["STOCKS.jsonl", "STOCKS_T13.jsonl", "SPY.jsonl"], "Put")
    t = trades(qp, iv_readings(qp), earn, "Put", 30, 45, 37)
    t = t[t["rank"].notna()].copy()
    t["clean"] = [verified_clean(r.sym, r.date, r.expiry, earn.get(r.sym)) for r in t.itertuples()]
    v = t[t.clean == True].copy()  # noqa: E712
    s = v[v["rank"] >= RANK].copy()
    info = {"trades_with_rank": len(t), "verified_no_earnings": len(v), "earnings_inside": int((t.clean == False).sum()),  # noqa: E712
            "cannot_tell": int(t.clean.isna().sum()), "rule_trades": len(s), "rule_names": int(s.sym.nunique()),
            "first": str(v.date.min().date()), "last": str(v.date.max().date())}
    if a.dry:
        print(json.dumps(info, indent=1))
        return 0
    mid = v.date.min() + (v.date.max() - v.date.min()) / 2
    nm = v.groupby("sym")["w5_pnl"].mean()
    s["ex"] = s.w5_pnl - s.sym.map(nm)
    R = halves(s, mid)
    X = {k: {"n": int(len(g)), "excess_pct": pct(g.ex.mean()), "t": jack_t(g, "ex")}
         for k, g in (("all", s), ("first_half", s[s.date < mid]), ("second_half", s[s.date >= mid])) if len(g)}
    by_name, by_year = shares(s, "sym"), shares(s, s.date.dt.year)
    big = s.groupby("sym")["w5_pnl"].agg(["mean", "count"])
    top5 = list(big[big["count"] >= 20].sort_values("mean", ascending=False).index[:5])
    rest = {"removed": top5, **block(s[~s.sym.isin(top5)])}
    spx = load_px("SPY")
    b = s.date.map(spx.adj < spx.adj.rolling(200).mean())
    A = R["all"]
    G = {"G1": all((R[k].get("credit_over_cost") or 0) >= 1.5 for k in R),
         "G2": A["mean_pnl_pct_of_width"] > 0 and (A["t_monthly_block"] or 0) >= 2
               and all(R[k].get("n", 0) and R[k]["mean_pnl_pct_of_width"] > 0 for k in R),
         "G3": (X["all"]["t"] or 0) >= 2 and len(X) == 3 and all(x["excess_pct"] > 0 for x in X.values()),
         "G4": (by_name["largest_share_of_profit_pct"] or 999) <= 40 and (by_year["largest_share_of_profit_pct"] or 999) <= 40
               and (rest.get("mean_pnl_pct_of_width") or -1) > 0}
    G["verdict"] = "TOO FEW" if len(s) < 100 else ("PASS" if all(G.values()) else "FAIL")
    chips = s.sym.isin(CHIPS)
    out = {"gates_file": "IV_RANK_NO_EARNINGS_GATES_V1.md", "data": info, "half_split": str(mid.date()), "rule": R,
           "control_no_earnings_any_rank": halves(v, mid), "no_earnings_rank_under_50": block(v[v["rank"] < RANK]),
           "rule_vs_same_name_any_rank": X, "by_name": by_name, "by_year": by_year, "without_five_best_names": rest,
           "by_market": {"spy_below_200d": block(s[b == True]), "spy_above_200d": block(s[b == False])},  # noqa: E712
           "chips_and_storage": block(s[chips]), "everything_else": block(s[~chips]),
           "account_1_5pct_risk": {"rule": account(s), "no_earnings_any_rank": account(v)}, "gates": G}
    (Path(__file__).resolve().parents[1] / "iv_rank_no_earnings_v1_result.json").write_text(
        json.dumps(out, indent=1, default=lambda o: o.item() if isinstance(o, np.generic) else str(o)) + "\n")
    print(json.dumps(out, indent=1, default=lambda o: o.item() if isinstance(o, np.generic) else str(o)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
