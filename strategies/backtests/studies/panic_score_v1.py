"""Panic score history test (GATED_DIP_PAPER_V1 §5a).

Gates and implementation notes: strategies/GATED_DIP_PAPER_V1.md (committed
before this ran). One run, no variations.

    cd strategies && python backtests/studies/panic_score_v1.py

The trades are the 19 Dec study's own (`swing_momentum_regime_pit_v1`), gate on
and off together. Sector fund close and volume come from one Yahoo download,
cached under ~/.cache/tradepro/panic_score_v1. Writes
backtests/panic_score_v1_result.json. Nothing else is written.
"""
from __future__ import annotations

import bisect
import json
import logging
import subprocess
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
import swing_momentum_regime_pit_v1 as P  # noqa: E402
import backtests.studies.regime_conditioning_v1 as rc  # noqa: E402
from backtests.studies.swing_out_of_sample_v1 import _load  # noqa: E402
from tradepro_strategies import panic_score as PS  # noqa: E402
from tradepro_strategies.sector_rs import GICS_SECTOR_ETF  # noqa: E402
from tradepro_strategies.signals import mean_reversion as SW  # noqa: E402
from tradepro_strategies.signals import sector_washout as WO  # noqa: E402

CACHE = Path.home() / ".cache" / "tradepro" / "panic_score_v1"
FUNDS = sorted(set(GICS_SECTOR_ETF.values()))
EXPECT = {"on": 2176, "off": 5376}          # the 19 Dec study's trades
P1_EXCESS, P1_T, P2_DIFF, P2_T, P4_SHARE = 1.0, 2.5, 1.0, 2.5, 40.0


def load_funds() -> dict[str, pd.DataFrame]:
    f = CACHE / "funds.parquet"
    if not f.exists():
        import yfinance as yf
        warnings.filterwarnings("ignore")
        logging.disable(logging.CRITICAL)
        CACHE.mkdir(parents=True, exist_ok=True)
        d = yf.download(FUNDS, start="2015-01-01", auto_adjust=False, progress=False, group_by="ticker")
        logging.disable(logging.NOTSET)
        frames = []
        for s in FUNDS:
            x = d[s].dropna(subset=["Close", "Volume"])[["Close", "Volume"]].copy()
            x["sym"] = s
            frames.append(x)
        a = pd.concat(frames)
        a.index.name = "date"
        a.reset_index().to_parquet(f)
    b = pd.read_parquet(f)
    b["date"] = pd.to_datetime(b["date"]).dt.tz_localize(None).dt.normalize()
    return {s: g.set_index("date").sort_index() for s, g in b.groupby("sym")}


def store_funds(last: pd.Timestamp) -> dict[str, pd.DataFrame]:
    out = {}
    for s in FUNDS:
        df = _load(s)
        df = df[(df.index >= "2015-01-01") & (df.index <= str(last.date()))]
        out[s] = pd.DataFrame({"Close": df["close"].to_numpy(float), "Volume": df["volume"].to_numpy(float)},
                              index=pd.to_datetime([str(x)[:10] for x in df.index]))
    return out


class FundReadings:
    def __init__(self, frames: dict[str, pd.DataFrame], last: pd.Timestamp):
        self.pos, self.pts, self.r10 = {}, {}, {}
        for s, df in frames.items():
            df = df[df.index <= last]
            c = df["Close"].to_numpy(float)
            self.pos[s] = {d: i for i, d in enumerate(df.index)}
            self.pts[s] = PS.fund_points(c, df["Volume"].to_numpy(float))
            r = np.full(len(c), np.nan)
            r[WO.DROP_WINDOW:] = c[WO.DROP_WINDOW:] / c[:-WO.DROP_WINDOW] - 1
            self.r10[s] = r

    def at(self, fund, day) -> dict:
        k = self.pos.get(fund, {}).get(day)
        if k is None:
            return {"sector": None, "oversold": None, "volume": None, "r10": None}
        out = {n: (None if not np.isfinite(a[k]) else bool(a[k])) for n, a in self.pts[fund].items()}
        out["r10"] = None if not np.isfinite(self.r10[fund][k]) else float(self.r10[fund][k])
        return out


def fund_of(sym, sectors):
    return GICS_SECTOR_ETF.get(str(sectors.get(sym, "")).strip().lower())


def breadth_counts(u_pit, sectors, cal: pd.DatetimeIndex):
    calv = cal.to_numpy()
    pos = {d: i for i, d in enumerate(calv)}
    priced = {f: np.zeros(len(calv)) for f in FUNDS}
    dip = {f: np.zeros(len(calv)) for f in FUNDS}
    for nm in u_pit:
        f = fund_of(nm.sym, sectors)
        if not f:
            continue
        ci = np.array([pos.get(d, -1) for d in nm.dates])
        pr = nm.member & (np.arange(len(nm.c)) >= SW.MIN_BARS) & (ci >= 0)
        cl = nm.c.tolist()
        sig = np.zeros(len(cl), bool)
        for i in np.flatnonzero(P.pre_swing(nm.c) & pr):
            sig[i] = SW.entry_signal(cl, int(i))
        np.add.at(priced[f], ci[pr], 1)
        np.add.at(dip[f], ci[sig], 1)
    return pos, priced, dip


def scored(sw: pd.DataFrame, sectors, regimes, fr: FundReadings, bpos, priced, dip, spy_above) -> pd.DataFrame:
    rows = []
    for r in sw.itertuples():
        f, day = fund_of(r.sym, sectors), r.date
        lab = regimes.get(str(day)[:10])
        fp = fr.at(f, day) if f else {"sector": None, "oversold": None, "volume": None, "r10": None}
        k = bpos.get(day.to_datetime64())
        br = PS.breadth_point(int(dip[f][k]), int(priced[f][k])) if (f and k is not None) else None
        parts = {"index": PS.index_point(lab[0] if lab else None), "sector": fp["sector"], "breadth": br,
                 "oversold": fp["oversold"], "volume": fp["volume"]}
        above = spy_above.get(str(day)[:10])
        wash = (None if None in (fp["sector"], fp["r10"], br, above)
                else bool(fp["sector"] and fp["r10"] <= WO.FUND_DROP and br and above))
        rows.append({**{f"p_{n}": v for n, v in parts.items()}, "score": PS.score(parts), "fund": f, "washout": wash})
    return pd.concat([sw.reset_index(drop=True), pd.DataFrame(rows)], axis=1)


def per_year(t: pd.DataFrame) -> dict:
    return {int(y): {"trades": int(len(g)), "signal_dates": int(g.date.nunique())} for y, g in t.groupby(t.date.dt.year)}


def main() -> int:
    u_pit, _u_live, _src, gold, sectors, _cov, _reused, pit_days = P.load()
    spy = gold["SPY"]
    regimes, sd = rc.build_regimes(spy), spy[4]

    def label_of(ts):
        k = bisect.bisect_left(sd, str(ts)[:10]) - 1
        return regimes.get(sd[k]) if k >= 0 else None

    sw, counts = P.run_universe(u_pit, SW, P.pre_swing, label_of)
    got = {g: int((sw.gate == g).sum()) for g in ("on", "off")}
    if got != EXPECT:
        print("STOP: trades do not match the 19 Dec study:", got, "expected", EXPECT)
        return 2

    last = pit_days[-1]
    sc = pd.Series(np.asarray(spy[0], float), index=sd)
    sc = sc[~sc.index.duplicated()]
    m200 = sc.rolling(WO.MARKET_MA).mean()
    spy_above = {d: (None if not np.isfinite(m) else bool(c > m)) for d, c, m in zip(sc.index, sc.to_numpy(), m200.to_numpy())}

    bpos, priced, dip = breadth_counts(u_pit, sectors, pit_days)
    t = scored(sw, sectors, regimes, FundReadings(load_funds(), last), bpos, priced, dip, spy_above)
    own = [int(dip[f][bpos[d.to_datetime64()]]) for f, d in zip(t.fund, t.date) if isinstance(f, str)]
    assert min(own) >= 1, "a trade's own signal is missing from its sector's dip count"

    known = t[t.score.notna()].copy()
    known["score"] = known.score.astype(int)
    unknown = t[t.score.isna()]
    why = {n: int(unknown[f"p_{n}"].isna().sum()) for n in PS.POINTS}
    hi, lo, mid = known[known.score >= 4], known[known.score <= 2], known[known.score == 3]

    s_hi, d_hl, h_hi = P.stat(hi), P.diff(hi, lo), P.halves(hi)
    tot = float(hi.excess.sum()) if len(hi) else 0.0
    share = ({int(y): round(100 * float(v) / tot, 1) for y, v in hi.excess.groupby(hi.date.dt.year).sum().items()}
             if tot > 0 else None)
    seen3 = known[known.p_index.astype(bool) & known.p_sector.astype(bool) & known.p_breadth.astype(bool)]
    has_new = seen3.p_oversold.astype(bool) | seen3.p_volume.astype(bool)
    with_new, without = seen3[has_new], seen3[~has_new]
    d_new = P.diff(with_new, without)
    h1, h2 = h_hi["H1_2016_2020"].get("excess_pct"), h_hi["H2_2021_on"].get("excess_pct")
    gates = {
        "P1": {"pass": bool(P.ok(s_hi.get("excess_pct"), P1_EXCESS) and P.ok(s_hi.get("t_clustered_excess"), P1_T)),
               "excess_pct": s_hi.get("excess_pct"), "t": s_hi.get("t_clustered_excess"), "n": s_hi["n"],
               "signal_dates": int(hi.date.nunique())},
        "P2": {"pass": bool(P.ok(d_hl["diff_pts"], P2_DIFF) and P.ok(d_hl["t"], P2_T)), **d_hl},
        "P3": {"pass": bool(h1 is not None and h2 is not None and h1 > 0 and h2 > 0), "H1_excess_pct": h1, "H2_excess_pct": h2,
               "H1_n": h_hi["H1_2016_2020"]["n"], "H2_n": h_hi["H2_2021_on"]["n"],
               "H1_t": h_hi["H1_2016_2020"].get("t_clustered_excess"), "H2_t": h_hi["H2_2021_on"].get("t_clustered_excess")},
        "P4": {"pass": bool(share is not None and max(share.values()) <= P4_SHARE),
               "year_share_of_total_excess_pct": share, "total_excess_pts": round(tot, 1)},
        "P5": {"pass": bool(d_new["diff_pts"] is not None and d_new["diff_pts"] > 0), **d_new,
               "with_a_new_point": P.stat(with_new), "with_neither": P.stat(without)},
    }

    # the bar store's fund series instead of the single Yahoo download: how many scores change (not graded)
    alt = scored(sw, sectors, regimes, FundReadings(store_funds(last), last), bpos, priced, dip, spy_above)
    both = t.score.notna() & alt.score.notna()
    changed = both & (t.score != alt.score)
    by_yr = changed.groupby(t.date.dt.year).sum()

    def wash(g):
        k = g[g.washout.notna()]
        return {"trades": int(len(g)), "meet_washout_conditions": int(k.washout.astype(bool).sum()),
                "pct": round(100 * float(k.washout.astype(bool).mean()), 1) if len(k) else None}

    out = {
        "gates_file": "strategies/GATED_DIP_PAPER_V1.md (§5a and its implementation notes)",
        "git_sha": subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout.strip(),
        "bars_to": str(last.date()), "trades": {"all": int(len(t)), **got, "counts": counts},
        "score_known": int(len(known)), "score_unknown": int(len(unknown)), "unknown_by_missing_point": why,
        "unknown_by_fund": {str(k): int(v) for k, v in unknown.fund.fillna("no sector fund").value_counts().items()},
        "verdict": "PASS" if all(g["pass"] for g in gates.values()) else "FAIL",
        "gates": gates,
        "groups": {"score_4_5": s_hi, "score_3": P.stat(mid), "score_0_2": P.stat(lo), "all_known": P.stat(known)},
        "reported_not_graded": {
            "by_score": {int(s): {**P.stat(known[known.score == s]), "signal_dates": int(known[known.score == s].date.nunique())}
                         for s in range(6)},
            "per_year": {"score_4_5": per_year(hi), "score_3": per_year(mid), "score_0_2": per_year(lo)},
            "point_frequency_pct": {n: round(100 * float(known[f"p_{n}"].astype(bool).mean()), 1) for n in PS.POINTS},
            "by_point_earned": {n: {"earned": P.stat(known[known[f"p_{n}"].astype(bool)]),
                                    "not_earned": P.stat(known[~known[f"p_{n}"].astype(bool)])} for n in PS.POINTS},
            "sector_washout_overlap": {**{f"score_{s}": wash(known[known.score == s]) for s in range(6)},
                                       "score_4_5": wash(hi), "score_0_2": wash(lo)},
            "bar_store_fund_series_instead": {
                "scored_in_both": int(both.sum()), "score_changed": int(changed.sum()),
                "changed_by_year": {int(y): int(v) for y, v in by_yr.items() if v},
                "moved_into_or_out_of_4_5": int((both & ((t.score >= 4) != (alt.score >= 4))).sum())},
        },
    }
    p = ROOT / "backtests" / "panic_score_v1_result.json"
    p.write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps(out, indent=1, default=str))
    print("wrote", p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
