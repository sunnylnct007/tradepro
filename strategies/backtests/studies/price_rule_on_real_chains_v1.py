"""The owner's price rule, applied point in time to the real-chain stock put spreads.

Pass mark: strategies/PRICE_RULE_ON_REAL_CHAINS_GATES_V1.md (committed first).

    python backtests/studies/price_rule_on_real_chains_v1.py [--dry]

Trades come from real_chain_stock_spreads_v1.trades, unchanged. `--dry` prints
input counts only.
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
from tradepro_strategies import spread_check as SC  # noqa: E402

RULE = SC.RULE_DEFAULTS
MIN_RECORD = 250
MAX_GAP = 110
HALF = pd.Timestamp("2023-02-11")
QUOTE_SLACK = 0.05
FILLS = {"bid_ask": "pnl_nat", "halfway": "pnl_half", "midpoint": "pnl_mid"}


def no_report(d: pd.Timestamp, e: pd.Timestamp, dates) -> bool | None:
    """True = no report in [d, e]; False = one inside; None = the held dates cannot show it."""
    ed = pd.DatetimeIndex(sorted(pd.to_datetime(dates or [])))
    if not len(ed) or ed[0] >= d or ed[-1] <= e:
        return None
    if ((ed >= d) & (ed <= e)).any():
        return False
    return True if (ed[ed > e][0] - ed[ed < d][-1]).days <= MAX_GAP else None


def past_loss(c: np.ndarray, sd: float, ld: float, sess: int) -> list[float] | None:
    """Average past loss (share of width) on the full record and each half; None when any cannot be computed."""
    m = len(c) // 2
    out = []
    for x in (c, c[:m], c[m:]):
        h = SC.history_odds(x, x, x, right="P", short_dist=sd, long_dist=ld, sessions=sess)
        if not h.get("n"):
            return None
        out.append(float(h["avg_loss_share_of_width"]))
    return out


def judge(t: pd.DataFrame, earn: dict) -> pd.DataFrame:
    t = t.dropna(subset=["w5_pnl"]).copy()
    t["w"] = t.short_strike - t.w5_long
    fee = P.FEE + np.where(t.w5_cost > 0, P.FEE, 0.0)
    t["pnl_nat"], t["pnl_half"], t["pnl_mid"] = t.w5_pnl, t.w5_pnl_f50, t.w5_mid - t.w5_cost - fee
    need, rec, clean = [], [], []
    px = {}
    for r in t.itertuples():
        if r.sym not in px:
            px[r.sym] = P.load_px(r.sym).adj.to_numpy(float)
        c = px[r.sym][: r.i + 1]                      # nothing after the entry day
        rec.append(len(c))
        sd = (r.S - r.short_strike) / r.S
        ld = (r.S - r.w5_long) / r.S
        pl = past_loss(c, sd, ld, SC.sessions_between(r.date.date(), r.expiry.date())) if len(c) >= MIN_RECORD and sd > 0 else None
        need.append(np.nan if pl is None else float(RULE["expectancy_multiple"]) * max(pl))
        clean.append(no_report(r.date, r.expiry, earn.get(r.sym) or earn.get(r.sym.replace("-", "."))))
    t["need"], t["record"], t["clean"] = need, rec, clean
    for tag, col in (("mid", "w5_mid"), ("nat", "w5_nat")):
        cr = t[col]
        t[f"r1_{tag}"] = t.need.notna() & (cr + 1e-9 >= t.need)
        t[f"r2_{tag}"] = cr >= float(RULE["min_credit_share"])
        t[f"r3_{tag}"] = cr * t.w >= float(RULE["min_credit_usd"])
        t[f"keep_{tag}"] = t[f"r1_{tag}"] & t[f"r2_{tag}"] & t[f"r3_{tag}"] & (t.clean == True)  # noqa: E712
    return t


def line(s: pd.DataFrame, col: str) -> dict:
    if not len(s):
        return {"n": 0}
    m = s.groupby(s.date.dt.to_period("M"))[col].agg(["mean", "count"])
    w = m["mean"].idxmin()
    return {"n": int(len(s)), "names": int(s.sym.nunique()), "win_pct": P.pct((s[col] > 0).mean(), 1),
            "mean_pct_of_width": P.pct(s[col].mean()), "t_monthly_block": P.month_t(s, col),
            "first_half": [int((s.date < HALF).sum()), P.pct(s[s.date < HALF][col].mean())],
            "second_half": [int((s.date >= HALF).sum()), P.pct(s[s.date >= HALF][col].mean())],
            "worst_month": {"month": str(w), "n": int(m["count"][w]), "mean_pct_of_width": P.pct(m["mean"][w])},
            "by_year": {int(y): [int(len(g)), P.pct((g[col] > 0).mean(), 1), P.pct(g[col].mean())] for y, g in s.groupby(s.date.dt.year)}}


def passes(x: dict) -> bool:
    return bool(x.get("n", 0) >= 100 and x["mean_pct_of_width"] > 0 and (x["t_monthly_block"] or 0) >= 2
                and all(h[0] and h[1] is not None and h[1] > 0 for h in (x["first_half"], x["second_half"])))


def report(s: pd.DataFrame) -> dict:
    return {k: line(s, c) for k, c in FILLS.items()}


def addendum(k: pd.DataFrame) -> dict:
    """PRICE_RULE_ON_REAL_CHAINS_ADDENDUM_1.md: the quote check and the two bands. No verdict."""
    hi, lo = k.delta.abs() + QUOTE_SLACK, k.w5_long_delta.abs() - QUOTE_SLACK
    above, below, blind = k.w5_mid > hi, k.w5_mid < lo, k.w5_long_delta.isna()
    ok = k[~above & ~below & ~blind]
    ratio = ok.w5_mid / (ok.need / float(RULE["expectancy_multiple"])).replace(0, np.nan)
    two = ratio.isna() | (ratio >= 2.0)

    def rep(s):
        r = report(s)
        return {**r, "meets_original_mark": {f: passes(r[f]) for f in FILLS}}
    return {"quote_check": {"kept_before": int(len(k)), "credit_above_short_delta_plus_5": int((above & ~blind).sum()),
                            "credit_below_long_delta_less_5": int((below & ~blind).sum()), "long_leg_has_no_delta": int(blind.sum()),
                            "left": int(len(ok)), "removed_trades": report(k[above | below | blind])},
            "past_loss_zero": int(ratio.isna().sum()), "both_bands": rep(ok),
            "band_1_5_to_2": rep(ok[~two]), "band_2_or_more": rep(ok[two])}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args(argv)
    earn = json.load(open(os.path.expanduser("~/.tradepro/research/earnings_history.json")))
    t0, _ = P.trades(P.load_quotes(), earn)
    t = judge(t0, earn)
    counts = {"parent_trades": int(len(t0)), "with_a_bid_ask_credit": int(len(t)), "names": int(t.sym.nunique()),
              "first": str(t.date.min().date()), "last": str(t.date.max().date()),
              "record_under_250_sessions": int((t.record < MIN_RECORD).sum()),
              "median_record_sessions": int(t.record.median()),
              "earnings_no_report": int((t.clean == True).sum()), "earnings_report_inside": int((t.clean == False).sum()),  # noqa: E712
              "earnings_cannot_tell": int(t.clean.isna().sum())}
    if a.dry:
        print(json.dumps(counts, indent=1))
        return 0
    k = t[t.keep_mid]
    counts["removed_judged_at_midpoint"] = {
        "fails_1_5x_past_loss": int((~t.r1_mid).sum()), "fails_10pct_of_width": int((~t.r2_mid).sum()),
        "fails_1_dollar": int((~t.r3_mid).sum()), "passes_price_parts_1_to_3": int((t.r1_mid & t.r2_mid & t.r3_mid).sum()),
        "of_those_report_inside": int((t.r1_mid & t.r2_mid & t.r3_mid & (t.clean == False)).sum()),  # noqa: E712
        "of_those_cannot_tell": int((t.r1_mid & t.r2_mid & t.r3_mid & t.clean.isna()).sum()), "kept": int(len(k))}
    R = report(k)
    ae = k.after_earnings & k.earn_cov
    by = k.groupby("sym")["pnl_nat"].agg(["mean", "count"])
    top5 = list(by.sort_values("mean", ascending=False).index[:5])
    kn = t[t.keep_nat]
    v = {f: passes(R[f]) for f in FILLS}
    verdict = ("TOO FEW" if len(k) < 100 else "PASS" if v["bid_ask"] else
               "FAIL: pays only if filled better than the quote" if (v["halfway"] or v["midpoint"]) else "FAIL")
    out = {"gates_file": "PRICE_RULE_ON_REAL_CHAINS_GATES_V1.md", "half_split": str(HALF.date()), "counts": counts,
           "kept": R, "pass_mark_met": v, "verdict": verdict,
           "kept_mean_credit_pct_of_width": {"midpoint": P.pct(k.w5_mid.mean()), "bid_ask": P.pct(k.w5_nat.mean()),
                                             "required": P.pct(k.need.mean()), "cost_at_expiry": P.pct(k.w5_cost.mean())},
           "kept_1_to_3_sessions_after_earnings": report(k[ae]), "kept_other": report(k[~ae]),
           "all_trades_no_filter": report(t), "no_report_only_no_price_rule": report(t[t.clean == True]),  # noqa: E712
           "price_parts_only_any_earnings": report(t[t.r1_mid & t.r2_mid & t.r3_mid]),
           "judged_on_bid_ask_credit": line(kn, "pnl_nat"),
           "by_name_at_bid_ask": {s: [int(r["count"]), P.pct(r["mean"])] for s, r in by.iterrows()},
           "without_five_best_names": {"removed": top5, **report(k[~k.sym.isin(top5)])}}
    out["addendum_1"] = addendum(k)
    f = Path(__file__).resolve().parents[1] / "price_rule_on_real_chains_v1_result.json"
    f.write_text(json.dumps(out, indent=1, default=str) + "\n")
    print(json.dumps(out, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
