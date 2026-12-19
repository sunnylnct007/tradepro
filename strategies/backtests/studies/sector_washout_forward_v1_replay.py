"""SECTOR_WASHOUT_FORWARD_V1 §6, acceptance test 1: replaying 2019 → the end of
the study's data through the FEED's rule (`signals.sector_washout.Engine`)
reproduces the study's trades for I2/sw/a1.b2.c3.d3 — same dates, same names,
same exits.

    python3 backtests/studies/sector_washout_forward_v1_replay.py

Both sides read the same inputs (the point-in-time S&P cache, the study's fund
series, SPY from the golden bar store): the study through its own harness, the
feed through the engine the nightly job runs. Also reports the hold-out's 90%
interval for the basket mean excess (F5). Writes
backtests/sector_washout_forward_v1_replay.json.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
import sector_washout_v1 as S  # noqa: E402
import rotation_pit_v1 as pit  # noqa: E402
import swing_rule_tests_v1 as srt  # noqa: E402
from tradepro_strategies.sector_rs import GICS_SECTOR_ETF  # noqa: E402
from tradepro_strategies.signals import sector_washout as W  # noqa: E402

CONFIG = "I2/sw/a1.b2.c3.d3"
BOOT, SEED = 20000, 20261219


def study_side(w):
    variant, trig = S.parse(CONFIG)
    t = S.run_config(w, variant, trig)
    rows = []
    for r in t.itertuples():
        legs = sorted(w.recs[r.sector][int(r.t)], key=lambda x: -x["dv"])[:5]
        rows.append({"sector": r.sector, "trigger_date": str(w.cal[int(r.t)])[:10],
                     "names": [x["sym"] for x in legs],
                     "exit_date": str(w.cal[max(x["exit"] for x in legs)])[:10],
                     "ret_pct": float(r.ret), "excess_pct": float(r.excess)})
    return sorted(rows, key=lambda x: (x["trigger_date"], x["sector"])), t


def feed_side(w):
    pit_names, _c0, _spy, sectors, _e, _cov, _reused = srt.load_real()
    vols = pd.read_parquet(pit.CACHE / "bars.parquet", columns=["date", "sym", "Volume"])
    vols = {s: g.set_index("date")["Volume"].sort_index() for s, g in vols.groupby("sym")}
    names = []
    for nm in pit_names:
        fund = GICS_SECTOR_ETF.get(str(sectors.get(nm.sym, "")).strip().lower())
        funds = tuple(([fund] if fund in W.FUNDS else []) + (["SMH"] if nm.sym in W.SMH_NAMES else []))
        if funds:
            names.append(W.Name(nm.sym, nm.dates, nm.c, vols[nm.sym].reindex(pd.DatetimeIndex(nm.dates)).to_numpy(float),
                                nm.member, funds))
    eng = W.Engine(w.calv, {f: w.c[f] for f in W.FUNDS}, w.spy_close, w.spy_ma200, names)
    return eng, eng.run(S.HOLD_FROM)


def main() -> int:
    w = S.World(S.HOLD_FROM, pd.Timestamp("2100-01-01"))
    study, t = study_side(w)
    eng, baskets = feed_side(w)
    closed = [b for b in baskets if not b["open"]]
    feed = sorted(({"sector": b["sector"], "trigger_date": b["trigger_date"],
                    "names": [x["symbol"] for x in b["names"]], "exit_date": b["exit_date"],
                    "ret_pct": b["ret_pct"]} for b in closed), key=lambda x: (x["trigger_date"], x["sector"]))
    key = lambda x: (x["trigger_date"], x["sector"])  # noqa: E731
    sk, fk = {key(x): x for x in study}, {key(x): x for x in feed}
    only_study, only_feed = sorted(set(sk) - set(fk)), sorted(set(fk) - set(sk))
    differ = [k for k in sorted(set(sk) & set(fk))
              if sk[k]["names"] != fk[k]["names"] or sk[k]["exit_date"] != fk[k]["exit_date"]
              or abs(sk[k]["ret_pct"] - fk[k]["ret_pct"]) > 1e-9]
    same = not only_study and not only_feed and not differ

    # F5: the hold-out's 90% interval for the mean basket excess, by resampling
    # trigger dates (the unit the study's t is clustered on), at 30 baskets.
    by_date = t.groupby("t")["excess"].apply(list)
    rng = np.random.default_rng(SEED)
    groups = list(by_date.values)
    per_date = len(t) / len(groups)
    k = max(1, round(30 / per_date))
    means = [float(np.mean(np.concatenate([groups[i] for i in rng.integers(0, len(groups), k)]))) for _ in range(BOOT)]
    out = {
        "configuration": CONFIG, "period": [str(S.HOLD_FROM)[:10], str(w.cal[-1])[:10]],
        "study_trades": len(study), "feed_closed_baskets": len(feed),
        "feed_open_at_end_of_data": [{"sector": b["sector"], "trigger_date": b["trigger_date"]} for b in baskets if b["open"]],
        "only_in_study": only_study, "only_in_feed": only_feed, "different_names_exit_or_return": differ,
        "identical": same,
        "hold_out": {"baskets": int(len(t)), "trigger_dates": int(len(groups)),
                     "mean_excess_pts": round(float(t.excess.mean()), 3),
                     "mean_ret_pct": round(float(t.ret.mean()), 3),
                     "win_rate_pct": round(100 * float((t.ret > 0).mean()), 1),
                     "worst_basket_pct": round(float(t.ret.min()), 2)},
        "f5_interval": {"what": "90% interval of the mean basket excess over 30 baskets, resampling the hold-out's "
                                f"trigger dates with replacement ({k} dates a draw, {BOOT} draws, seed {SEED})",
                        "low_pts": round(float(np.percentile(means, 5)), 2),
                        "high_pts": round(float(np.percentile(means, 95)), 2)},
        "trades": study,
    }
    (ROOT / "backtests" / "sector_washout_forward_v1_replay.json").write_text(json.dumps(out, indent=1))
    print(json.dumps({k: v for k, v in out.items() if k != "trades"}, indent=1))
    return 0 if same else 1


if __name__ == "__main__":
    sys.exit(main())
