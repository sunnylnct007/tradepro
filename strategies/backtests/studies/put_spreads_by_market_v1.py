"""PUT_SPREADS_BY_MARKET_V1: the 350 bid/ask-judged put spreads, split four ways by the entry day.

    python backtests/studies/put_spreads_by_market_v1.py

Method: strategies/PUT_SPREADS_BY_MARKET_GATES_V1.md (committed first). No
verdict. Trades come from price_rule_on_real_chains_v1.judge, unchanged.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import price_rule_on_real_chains_v1 as R  # noqa: E402
import real_chain_stock_spreads_v1 as P  # noqa: E402
from tradepro_strategies import ivhv_index_spreads as V  # noqa: E402

GAP_PTS = 0.05


def tag(k: pd.DataFrame) -> pd.DataFrame:
    spy = P.load_px("SPY").adj
    vix = V.load_vol("^VIX")
    vix.index = pd.to_datetime([str(x)[:10] for x in vix.index])
    vix = vix[~vix.index.duplicated()].sort_index()
    above, spy5 = spy > spy.rolling(200).mean(), spy / spy.shift(5) - 1
    vhigh = (vix > vix.rolling(252).median()).where(vix.rolling(252).count() == 252)
    k = k.copy()
    k["spy_above_200d"] = [bool(above.loc[d]) for d in k.date]
    k["vix_high"] = [vhigh.get(d) for d in k.date]
    k["spy5"] = [float(spy5.loc[d]) for d in k.date]
    own = {}
    s5 = []
    for r in k.itertuples():
        if r.sym not in own:
            own[r.sym] = P.load_px(r.sym).adj.to_numpy(float)
        c = own[r.sym]
        s5.append(c[r.i] / c[r.i - 5] - 1 if r.i >= 5 else float("nan"))
    k["stock5"] = s5
    return k


def main() -> int:
    earn = json.load(open(os.path.expanduser("~/.tradepro/research/earnings_history.json")))
    t0, _ = P.trades(P.load_quotes(), earn)
    t = R.judge(t0, earn)
    k = tag(t[t.keep_nat])
    fell = k.stock5 < 0
    alone = fell & (k.stock5 - k.spy5 <= -GAP_PTS)

    def rep(s):
        x = R.line(s, "pnl_nat")
        return {**x, "meets_original_mark": R.passes(x)} if x.get("n") else x
    out = {"gates_file": "PUT_SPREADS_BY_MARKET_GATES_V1.md", "half_split": str(R.HALF.date()), "trades": int(len(k)),
           "all": rep(k), "no_vix_reading": int(k.vix_high.isna().sum()), "no_5_session_stock_return": int(k.stock5.isna().sum()),
           "spy_vs_200d": {"above": rep(k[k.spy_above_200d]), "at_or_below": rep(k[~k.spy_above_200d])},
           "vix_vs_one_year_median": {"above": rep(k[k.vix_high == True]), "at_or_below": rep(k[k.vix_high == False])},  # noqa: E712
           "spy_over_5_sessions": {"up": rep(k[k.spy5 > 0]), "flat_or_down": rep(k[k.spy5 <= 0])},
           "stock_over_5_sessions": {"did_not_fall": rep(k[k.stock5 >= 0]), "fell_with_the_market": rep(k[fell & ~alone]),
                                     "fell_alone": rep(k[alone])}}
    f = Path(__file__).resolve().parents[1] / "put_spreads_by_market_v1_result.json"
    f.write_text(json.dumps(out, indent=1, default=str) + "\n")
    for g in ("spy_vs_200d", "vix_vs_one_year_median", "spy_over_5_sessions", "stock_over_5_sessions"):
        for name, x in out[g].items():
            print(g, name, {a: x.get(a) for a in ("n", "names", "win_pct", "mean_pct_of_width", "t_monthly_block", "first_half", "second_half", "worst_month", "meets_original_mark")})
    print("all", out["all"]["n"], out["all"]["mean_pct_of_width"], out["all"]["t_monthly_block"], out["no_vix_reading"], out["no_5_session_stock_return"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
