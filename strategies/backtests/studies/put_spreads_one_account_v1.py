"""PUT_SPREADS_ONE_ACCOUNT_V1: the 350 bid/ask-judged put spreads as one account.

    python backtests/studies/put_spreads_one_account_v1.py

Method: strategies/PUT_SPREADS_ONE_ACCOUNT_GATES_V1.md (committed first).
Report only. Trades come from price_rule_on_real_chains_v1.judge, unchanged.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import price_rule_on_real_chains_v1 as R  # noqa: E402
import real_chain_stock_spreads_v1 as P  # noqa: E402

LIMITS = {"limit_3": 3, "limit_5": 5, "limit_10": 10, "no_limit": None}


def sectors(names):
    from tradepro_strategies.sector_rs import sector_etf_for
    from tradepro_strategies.universe import load_universe
    rows = load_universe(strict=False).get("symbols") or []
    out = {}
    for s in names:
        etf, _ = sector_etf_for(s, universe_rows=rows)
        out[s] = etf if etf and etf != "SPY" else f"none:{s}"
    return out


def half_close(k: pd.DataFrame, q: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Adds exit_half / pnl_half_close (share of width); expiry values where never closed."""
    q = q[q.sym.isin(k.sym.unique())]
    by = {key: g for key, g in q.groupby(["sym", "expiry"])}
    exits, pnls, early, skipped, seen = [], [], 0, 0, 0
    for r in k.itertuples():
        g = by.get((r.sym, r.expiry))
        x, p = r.expiry, r.pnl_nat
        if g is not None:
            later = g[(g.date > r.date) & (g.date < r.expiry) & g.strike.isin([r.short_strike, r.w5_long])]
            for d, day in later.groupby("date"):
                seen += 1
                sh, lg = day[day.strike == r.short_strike], day[day.strike == r.w5_long]
                if not len(sh) or not len(lg) or not sh.ask.iat[0] > 0 or not np.isfinite(lg.bid.iat[0]):
                    skipped += 1
                    continue
                cost = (sh.ask.iat[0] - max(lg.bid.iat[0], 0.0)) / r.w
                if cost <= 0.5 * r.w5_nat:
                    x, p, early = d, r.w5_nat - max(cost, 0.0) - 2 * P.FEE, early + 1
                    break
        exits.append(x)
        pnls.append(p)
    k = k.copy()
    k["exit_half"], k["pnl_half_close"] = exits, pnls
    return k, {"closed_early": early, "quote_days_seen": seen, "quote_days_skipped_a_leg_unquoted": skipped}


def account(k: pd.DataFrame, limit, exit_col: str, pnl_col: str, rules: bool = True, scale_to: float | None = None) -> dict:
    taken, open_ = [], []                          # open_: (exit date, sector, max loss $)
    peak_open, peak_risk = 0, 0.0
    for d, day in k.groupby("date"):
        open_ = [o for o in open_ if o[0] > d]
        day = day.sort_values(["rank", "w5_nat", "sym"], ascending=[False, False, True])
        for r in day.itertuples():
            if rules and (limit is not None and len(open_) >= limit or r.sector in {o[1] for o in open_}):
                continue
            taken.append(r.Index)
            open_.append((getattr(r, exit_col), r.sector, (1 - r.w5_nat) * r.w * 100))
            if rules:
                break
        peak_open, peak_risk = max(peak_open, len(open_)), max(peak_risk, sum(o[2] for o in open_))
    t = k.loc[taken]
    usd = (t[pnl_col] * t.w * 100).rename("usd")
    if scale_to:
        usd = usd * scale_to / ((1 - t.w5_nat) * t.w * 100)
    mm = usd.groupby(t.date.dt.to_period("M")).mean()
    tval = float(mm.mean() / (mm.std(ddof=1) / np.sqrt(len(mm)))) if len(mm) > 5 and mm.std(ddof=1) > 0 else None
    led = pd.DataFrame({"exit": t[exit_col], "usd": usd}).sort_values("exit")
    eq = led.groupby("exit").usd.sum().cumsum()
    dd = eq - np.maximum(eq.cummax(), 0.0)
    m = led.groupby(led.exit.dt.to_period("M")).usd.sum()
    trough = dd.idxmin() if len(dd) else None
    return {"trades": int(len(t)), "names": int(t.sym.nunique()), "total_profit_usd": round(float(usd.sum())),
            "win_pct": round(100 * float((usd > 0).mean()), 1),
            "t_monthly_block": None if tval is None else round(tval, 2), "entry_months": int(len(mm)), "average_usd": round(float(usd.mean()), 1),
            "worst_trade_usd": round(float(usd.min())),
            "worst_fall_from_peak_usd": round(float(dd.min())), "fall_ended": str(trough.date()) if trough is not None else None,
            "fall_began": str(eq[:trough].idxmax().date()) if trough is not None and dd.min() < 0 else None,
            "worst_month": {"month": str(m.idxmin()), "usd": round(float(m.min()))}, "losing_months": int((m < 0).sum()),
            "months": int(len(m)), "most_open_at_once": int(peak_open), "most_at_risk_usd": round(float(peak_risk)),
            "by_year_usd": {int(y): round(float(v)) for y, v in led.groupby(led.exit.dt.year).usd.sum().items()}}


def main() -> int:
    earn = json.load(open(os.path.expanduser("~/.tradepro/research/earnings_history.json")))
    q = P.load_quotes()
    t0, _ = P.trades(q, earn)
    t = R.judge(t0, earn)
    k = t[t.keep_nat].copy()
    k["sector"] = k.sym.map(sectors(sorted(k.sym.unique())))
    pl = k.need / float(R.RULE["expectancy_multiple"])
    k["rank"] = np.where(pl > 0, k.w5_nat / pl.replace(0, np.nan), np.inf)
    k, hc = half_close(k, q)
    out = {"gates_file": "PUT_SPREADS_ONE_ACCOUNT_GATES_V1.md", "trades_available": int(len(k)),
           "entry_days": int(k.date.nunique()), "days_with_more_than_one": int((k.groupby("date").size() > 1).sum()),
           "sectors": {s: sorted(g.sym.unique()) for s, g in k.groupby("sector")},
           "average_width_usd_a_contract": round(float((k.w * 100).mean())), "half_credit_close": hc}
    for name, ex, pn in (("held_to_expiry", "expiry", "pnl_nat"), ("closed_at_half_credit", "exit_half", "pnl_half_close")):
        out[name] = {lab: account(k, lim, ex, pn) for lab, lim in LIMITS.items()}
        out[name]["all_350_no_rules"] = account(k, None, ex, pn, rules=False)
    cap = 1500.0
    ml = (1 - k.w5_nat) * k.w * 100
    out["addendum_1"] = {"max_loss_limit_usd": cap, "of_350_above_the_limit": int((ml > cap).sum()),
                         "names_above_the_limit": sorted(k[ml > cap].sym.unique()),
                         "A_live_limit_one_contract": account(k[ml <= cap], 5, "expiry", "pnl_nat"),
                         "B_every_trade_scaled": account(k, 5, "expiry", "pnl_nat", scale_to=cap),
                         "C_live_limit_scaled": account(k[ml <= cap], 5, "expiry", "pnl_nat", scale_to=cap)}
    f = Path(__file__).resolve().parents[1] / "put_spreads_one_account_v1_result.json"
    f.write_text(json.dumps(out, indent=1, default=str) + "\n")
    print(json.dumps({a: b for a, b in out.items() if a not in ("held_to_expiry", "closed_at_half_credit", "addendum_1")}, default=str))
    for name in ("held_to_expiry", "closed_at_half_credit", "addendum_1"):
        for lab, x in out[name].items():
            if not isinstance(x, dict):
                print(name, lab, x)
                continue
            print(name, lab, {a: b for a, b in x.items() if a != "by_year_usd"})
            print("   ", x["by_year_usd"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
