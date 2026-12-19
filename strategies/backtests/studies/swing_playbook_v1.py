"""SWING_PLAYBOOK_V1 §7: the owner's playbook, the part daily closes can test.

    python3 backtests/studies/swing_playbook_v1.py

FL = fast lane (setup A at the close, switches, 5-day exits); TL = trend lane.
Point-in-time S&P members; closes adjusted for splits only; no highs or lows.
Spec, gates and implementation notes: strategies/SWING_PLAYBOOK_V1.md,
committed before this file produced a number.
"""
from __future__ import annotations

import bisect
import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
import rotation_pit_v1 as pit  # noqa: E402
import sector_washout_v1 as S  # noqa: E402
import swing_rule_tests_v1 as srt  # noqa: E402
import backtests.studies.regime_conditioning_v1 as rc  # noqa: E402
from tradepro_strategies.sector_rs import GICS_SECTOR_ETF  # noqa: E402
from tradepro_strategies.signals.sector_washout import FUNDS, SMH_NAMES, roll, sma_finite  # noqa: E402

COST = 0.0005
MIN_BARS = 210
START = pd.Timestamp("2008-01-01")
SPLIT = pd.Timestamp("2017-01-01")
WATCH = "MU SNOW WDC STX SNDK AMD NVDA AVGO MRVL DELL".split()
MEMORY = {"MU", "WDC", "STX", "SNDK"}
DV_BAR = 500e6
STOP, HALF, FULL, DAYS = 0.975, 1.04, 1.06, 5
TL_TARGET, TL_TOP, TL_BETA = 1.09, 100, 1.0


def rsi14(c: np.ndarray) -> np.ndarray:
    d = np.diff(c, prepend=c[0])
    up, dn = np.clip(d, 0, None), np.clip(-d, 0, None)
    out = np.full(len(c), np.nan)
    if len(c) < 16:
        return out
    ag, al = up[1:15].mean(), dn[1:15].mean()
    out[14] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    for i in range(15, len(c)):
        ag, al = (ag * 13 + up[i]) / 14, (al * 13 + dn[i]) / 14
        out[i] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    return out


class World:
    def __init__(self):
        funds, _ = S.load_funds()
        self.pit_names, _c0, spy_pit, self.sectors, self.earn, self.cov, _r = srt.load_real()
        last = spy_pit.index[-1]
        cal = funds["XLK"].index
        self.cal = cal[(cal <= last)]
        self.calv = self.cal.to_numpy()
        n = len(self.cal)
        self.pos = {d: i for i, d in enumerate(self.calv)}
        self.period = self.calv >= START.to_datetime64()
        self.fc = {f: funds[f]["Close"].reindex(self.cal).to_numpy(float) for f in FUNDS}
        self.sector_on, self.f20 = {}, {}
        for f, c in self.fc.items():
            m50, m20 = sma_finite(c, 50), sma_finite(c, 20)
            with np.errstate(invalid="ignore"):
                self.sector_on[f] = (c > m50) & (m20 > m50)
            r = np.full(n, np.nan)
            r[20:] = c[20:] / c[:-20] - 1
            self.f20[f] = r
        spy = rc._load_many(["SPY"], "golden bar store")["SPY"]
        reg, sd = rc.build_regimes(spy), spy[4]
        sc = pd.Series(np.asarray(spy[0], float), index=pd.to_datetime(sd))
        sc = sc[~sc.index.duplicated()]
        self.spy = sc.reindex(self.cal).to_numpy(float)
        ma = sc.rolling(200).mean().reindex(self.cal).to_numpy(float)
        trend = np.zeros(n, bool)
        for i, d in enumerate(self.cal):
            k = bisect.bisect_left(sd, str(d)[:10]) - 1
            lab = reg.get(sd[k]) if k >= 0 else None
            trend[i] = bool(lab and lab[1] == "trend")
        with np.errstate(invalid="ignore"):
            self.above200 = self.spy > ma
        self.market_on = self.above200 & trend
        self.spy_last = float(self.spy[np.isfinite(self.spy)][-1])
        vols = pd.read_parquet(pit.CACHE / "bars.parquet", columns=["date", "sym", "Volume"])
        self.vols = {s: g.set_index("date")["Volume"].sort_index() for s, g in vols.groupby("sym")}
        self._cross()

    def fund_of(self, sym):
        if sym in SMH_NAMES:
            return "SMH"
        f = GICS_SECTOR_ETF.get(str(self.sectors.get(sym, "")).strip().lower())
        return f if f in FUNDS else None

    def _cross(self):
        """Per day: is the name among the 100 largest members by 60-session
        median dollar volume, and its 250-session beta to SPY."""
        C, DV, M = {}, {}, {}
        for nm in self.pit_names:
            idx = pd.DatetimeIndex(nm.dates)
            v = self.vols[nm.sym].reindex(idx).to_numpy(float)
            C[nm.sym] = pd.Series(nm.c, index=idx)
            DV[nm.sym] = pd.Series(nm.c * v, index=idx).rolling(60, min_periods=30).median()
            M[nm.sym] = pd.Series(nm.member, index=idx)
        C = pd.DataFrame(C).reindex(self.cal)
        DV = pd.DataFrame(DV).reindex(self.cal)
        M = pd.DataFrame(M).reindex(self.cal).fillna(False).astype(bool)
        rank = DV.where(M).rank(axis=1, ascending=False)
        self.top = (rank <= TL_TOP)
        r = C.pct_change(fill_method=None)
        s = pd.Series(self.spy, index=self.cal).pct_change(fill_method=None)
        self.beta = r.rolling(250, min_periods=200).cov(s).div(s.rolling(250, min_periods=200).var(), axis=0)
        self.cols = {s: k for k, s in enumerate(C.columns)}
        self.topv, self.betav = self.top.to_numpy(), self.beta.to_numpy(float)


def feats(w: World, nm):
    c = nm.c
    n = len(c)
    ci = np.array([w.pos.get(d, -1) for d in nm.dates])
    ok = ci >= 0
    cis = np.where(ok, ci, 0)
    v = w.vols[nm.sym].reindex(pd.DatetimeIndex(nm.dates)).to_numpy(float)
    f = {"ci": ci, "ok": ok, "cis": cis, "idx": np.arange(n),
         "m10": roll(c, 10), "m20": roll(c, 20), "m50": roll(c, 50), "m200": roll(c, 200)}
    d = np.abs(np.diff(c, prepend=c[0]))
    f["atr"] = roll(d, 14)
    f["dv20"] = roll(np.nan_to_num(c * v), 20)
    r20 = np.full(n, np.nan)
    r20[20:] = c[20:] / c[:-20] - 1
    f["r20"] = r20
    f["day"] = np.r_[np.nan, c[1:] / c[:-1] - 1]
    down = np.r_[False, c[1:] < c[:-1]]
    streak = np.zeros(n, int)
    for i in range(1, n):
        streak[i] = streak[i - 1] + 1 if down[i] else 0
    f["streak"] = streak
    f["in"] = ok & w.period[cis] & nm.member & (f["idx"] >= MIN_BARS)
    return f


def earnings_soon(w: World, nm, f):
    ds = w.earn.get(nm.sym) or w.earn.get(nm.sym.replace(".", "-"))
    n = len(nm.c)
    soon, covered = np.zeros(n, bool), np.zeros(n, bool)
    if not ds:
        return soon, covered
    dates = pd.DatetimeIndex(nm.dates)
    e = pd.to_datetime(sorted(ds))
    covered = np.asarray(dates >= e[0])
    for x in e:
        j = int(dates.searchsorted(x))             # first session on or after the report
        soon[max(0, j - DAYS):j] = True            # the 5 sessions before it
    return soon, covered


def fl_trade(w: World, nm, f, fund, i, switch_exit=True):
    c, px, n = nm.c, nm.c[i], len(nm.c)
    half, parts, left, off_next = False, [], 1.0, False
    for j in range(i + 1, n):
        k, x = j - i, c[j] / px
        t = f["ci"][j]
        if off_next or c[j] <= STOP * px or k >= DAYS:
            why = "sector_or_market_off" if off_next else ("stop" if c[j] <= STOP * px else "day_5")
            parts.append((left, x))
            return j, sum(a * b for a, b in parts) - 1 - 2 * COST, why
        if not half and x >= HALF:
            half = True
            if x >= FULL:
                parts.append((left, x))
                return j, sum(a * b for a, b in parts) - 1 - 2 * COST, "target_6"
            parts.append((0.5, x))
            left = 0.5
        elif half and (x >= FULL or c[j] < f["m10"][j]):
            parts.append((left, x))
            return j, sum(a * b for a, b in parts) - 1 - 2 * COST, "target_6" if x >= FULL else "trail_10d"
        if switch_exit and t >= 0 and x < 1 and not (w.market_on[t] and w.sector_on[fund][t]):
            off_next = True
    parts.append((left, c[-1] / px))
    return n - 1, sum(a * b for a, b in parts) - 1 - 2 * COST, "ended_with_the_data"


def fast_lane(w: World):
    rows, off_rows, uncovered = [], [], 0
    for nm in w.pit_names:
        fund = w.fund_of(nm.sym)
        if fund is None:
            continue
        f = feats(w, nm)
        c, cis = nm.c, f["cis"]
        soon, covered = earnings_soon(w, nm, f)
        with np.errstate(invalid="ignore"):
            near = np.minimum(np.abs(c - f["m10"]), np.abs(c - f["m20"])) <= f["atr"]
            setup = (((f["streak"] >= 1) & (f["streak"] <= 3)) | (f["day"] <= -0.02)) & near & (f["day"] <= 0.03)
            name_ok = (f["in"] & (c > f["m50"]) & (c > f["m200"]) & (f["r20"] >= w.f20[fund][cis])
                       & (f["dv20"] > DV_BAR * w.spy[cis] / w.spy_last) & ~soon)
            both = w.market_on[cis] & w.sector_on[fund][cis]
        sig = setup & name_ok
        base = f["in"] & (c > f["m200"]) & ~sig
        fwd = np.full(len(c), np.nan)
        fwd[:-DAYS] = c[DAYS:] / c[:-DAYS] - 1 - 2 * COST
        m = base & np.isfinite(fwd) & (np.abs(fwd) < 1.05)
        ctrl = float(fwd[m].mean()) if m.any() else float("nan")
        for on, out, sw in ((True, rows, True), (True, off_rows, False), (False, off_rows, False)):
            free = 0
            for i in np.flatnonzero(sig & (both if on else ~both)):
                if i < free or i >= len(c) - 1:
                    continue
                j, ret, why = fl_trade(w, nm, f, fund, int(i), switch_exit=sw)
                free = j + 1
                out.append({"sym": nm.sym, "fund": fund, "entry": nm.dates[i], "exit": nm.dates[j], "hold": j - int(i),
                            "ret": 100 * ret, "excess": 100 * (ret - ctrl), "why": why, "on": on, "switch_exit": sw,
                            "r20": float(f["r20"][i]), "covered": bool(covered[i])})
                if sw and not covered[i]:
                    uncovered += 1
    t = pd.DataFrame(rows)
    o = pd.DataFrame(off_rows)
    return t, o, uncovered


def trend_lane(w: World):
    rows, buckets = [], []
    for nm in w.pit_names:
        if nm.sym in SMH_NAMES or nm.sym in MEMORY:
            continue
        f = feats(w, nm)
        c, cis, col = nm.c, f["cis"], w.cols[nm.sym]
        n = len(c)
        with np.errstate(invalid="ignore"):
            uni = f["in"] & w.topv[cis, col] & (w.betav[cis, col] <= TL_BETA)
            sig = uni & (rsi14(c) < 50) & ((c <= f["m50"]) | (c < f["m200"]))
        if not uni.any():
            continue
        f30 = np.full(n, np.nan)
        f30[:-30] = c[30:] / c[:-30] - 1
        for name, m in (("below_200d", c < f["m200"]), ("at_or_below_50d", c <= f["m50"]), ("over_2pct_above_50d", c > 1.02 * f["m50"])):
            k = uni & m & np.isfinite(f30)
            if k.any():
                buckets.append(pd.DataFrame({"bucket": name, "year": pd.DatetimeIndex(nm.dates[k]).year, "f30": f30[k]}))
        allin = f["in"]
        ctrl, free = {}, 0
        for i in np.flatnonzero(sig):
            i = int(i)
            if i < free or i >= n - 1:
                continue
            px, armed, j, why = c[i], False, None, "ended_with_the_data"
            for q in range(i + 1, n):
                if c[q] >= TL_TARGET * px:
                    j, why = q, "target_9"
                    break
                if c[q] > f["m50"][q]:
                    armed = True
                elif armed and c[q] < f["m50"][q]:
                    j, why = q, "close_below_50d"
                    break
            open_end = j is None and nm.dates[-1] >= w.calv[-1]
            j = n - 1 if j is None else j
            k = j - i
            if k not in ctrl:
                fw = c[k:] / c[:-k] - 1 - 2 * COST
                m = allin[:-k] & ~sig[:-k] & np.isfinite(fw) & (np.abs(fw) < 1.05)
                ctrl[k] = float(fw[m].mean()) if m.any() else float("nan")
            ret = c[j] / px - 1 - 2 * COST
            free = j + 1
            rows.append({"sym": nm.sym, "entry": nm.dates[i], "exit": nm.dates[j], "hold": k, "ret": 100 * ret,
                         "excess": 100 * (ret - ctrl[k]), "why": "open_at_end" if open_end else why,
                         "worst": 100 * (float(c[i:j + 1].min()) / px - 1), "never_regained_50d": bool(not armed and why != "target_9")})
    return pd.DataFrame(rows), pd.concat(buckets, ignore_index=True)


def ct(t: pd.DataFrame, col="excess"):
    m = t.groupby("entry")[col].mean().to_numpy()
    m = m[np.isfinite(m)]
    if len(m) < 3 or m.std(ddof=1) == 0:
        return None
    return float(m.mean() / (m.std(ddof=1) / math.sqrt(len(m))))


def stat(t: pd.DataFrame) -> dict:
    t = t[np.isfinite(t.excess)] if len(t) else t
    if not len(t):
        return {"n": 0}
    win, loss = t.ret[t.ret > 0], t.ret[t.ret <= 0]
    x = ct(t)
    return {"n": int(len(t)), "entry_dates": int(t.entry.nunique()), "mean_ret_pct": round(float(t.ret.mean()), 3),
            "excess_pts": round(float(t.excess.mean()), 3), "t": None if x is None else round(x, 2),
            "win_pct": round(100 * float((t.ret > 0).mean()), 1),
            "avg_win_pct": round(float(win.mean()), 2) if len(win) else None,
            "avg_loss_pct": round(float(loss.mean()), 2) if len(loss) else None,
            "win_over_loss": round(float(win.mean() / -loss.mean()), 2) if len(win) and len(loss) and loss.mean() < 0 else None,
            "worst_pct": round(float(t.ret.min()), 1), "median_hold": float(t.hold.median())}


def year_share(t: pd.DataFrame):
    by = t.groupby(pd.DatetimeIndex(t.entry).year).excess.sum()
    tot = float(by.sum())
    if tot <= 0:
        return None, None
    return int(by.idxmax()), round(100 * float(by.max()) / tot, 1)


def halves(t):
    e = pd.DatetimeIndex(t.entry)
    return stat(t[e < SPLIT]), stat(t[e >= SPLIT])


def capped(t: pd.DataFrame) -> pd.DataFrame:
    """3 open, 2 a sector, largest 20-day return first; 5 sessions off after 3 stops in a row."""
    keep, open_, streak, pause_until = [], [], 0, None
    events = []
    for d, g in t.sort_values(["entry", "r20"], ascending=[True, False]).groupby("entry", sort=True):
        closed = sorted([o for o in open_ if o["exit"] <= d], key=lambda o: o["exit"])
        for o in closed:
            streak = streak + 1 if o["why"] == "stop" else 0
            if streak >= 3:
                pause_until, streak = o["exit"] + np.timedelta64(7, "D"), 0     # 5 trading days
        open_ = [o for o in open_ if o["exit"] > d]
        if pause_until is not None and d <= pause_until:
            continue
        for r in g.to_dict("records"):
            if len(open_) >= 3 or sum(o["fund"] == r["fund"] for o in open_) >= 2:
                continue
            open_.append(r)
            keep.append(r)
    del events
    return pd.DataFrame(keep)


def main() -> int:
    w = World()
    fl, off, uncovered = fast_lane(w)
    a, b = halves(fl)
    yr, share = year_share(fl[np.isfinite(fl.excess)])
    s = stat(fl)
    on_like = stat(off[off.on])
    off_like = stat(off[~off.on])
    g_fl = {
        "FL1": {"pass": bool(s["n"] and s["mean_ret_pct"] >= 0.5 and s["excess_pts"] >= 0.3 and (s["t"] or 0) >= 2.0),
                "mean_ret_pct": s.get("mean_ret_pct"), "excess_pts": s.get("excess_pts"), "t": s.get("t")},
        "FL2": {"pass": bool(all(h.get("n") and h["excess_pts"] > 0 and (h["t"] or 0) >= 1.5 for h in (a, b))),
                "2008_2016": a, "2017_on": b},
        "FL3": {"pass": bool(share is not None and share <= 40), "year": yr, "share_pct": share},
        "FL4": {"pass": bool(on_like.get("n") and off_like.get("n") and off_like["mean_ret_pct"] < on_like["mean_ret_pct"]),
                "both_on_no_switch_exit": on_like, "either_off_no_switch_exit": off_like},
        "FL5": {"pass": bool(s["n"] >= 300), "n": s["n"]},
    }
    cap = capped(fl)
    tl, buckets = trend_lane(w)
    done = tl[tl.why != "open_at_end"]
    ts = stat(tl)
    ta, tb = halves(tl)
    tyr, tshare = year_share(tl[np.isfinite(tl.excess)])
    deep = float((tl.worst <= -20).mean()) * 100 if len(tl) else None
    g_tl = {
        "TL1": {"pass": bool(ts["n"] and ts["excess_pts"] >= 0.5 and (ts["t"] or 0) >= 2.0), "excess_pts": ts.get("excess_pts"), "t": ts.get("t")},
        "TL2": {"pass": bool(all(h.get("n") and h["excess_pts"] > 0 and (h["t"] or 0) >= 1.5 for h in (ta, tb))), "2008_2016": ta, "2017_on": tb},
        "TL3": {"pass": bool(tshare is not None and tshare <= 40), "year": tyr, "share_pct": tshare},
        "TL4": {"pass": bool(deep is not None and deep <= 10), "share_20pct_below_entry_pct": None if deep is None else round(deep, 1),
                "worst_trade_pct": ts.get("worst_pct")},
        "TL5": {"pass": bool(ts["n"] >= 200), "n": ts["n"]},
    }
    bk = {}
    for name, g in buckets.groupby("bucket"):
        bk[name] = {"2015_2020": {"n": int(((g.year >= 2015) & (g.year <= 2020)).sum()),
                                  "mean_30d_pct": round(100 * float(g.f30[(g.year >= 2015) & (g.year <= 2020)].mean()), 2)},
                    "2021_2026": {"n": int((g.year >= 2021).sum()), "mean_30d_pct": round(100 * float(g.f30[g.year >= 2021].mean()), 2)},
                    "2008_2014": {"n": int((g.year <= 2014).sum()), "mean_30d_pct": round(100 * float(g.f30[g.year <= 2014].mean()), 2)}}
    out = {
        "spec": "SWING_PLAYBOOK_V1.md", "git_sha": subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout.strip(),
        "period": [str(w.cal[w.period][0])[:10], str(w.cal[-1])[:10]], "cost_per_side": COST,
        "sessions": int(w.period.sum()), "market_switch_on_pct": round(100 * float(w.market_on[w.period].mean()), 1),
        "spy_above_200d_pct": round(100 * float(w.above200[w.period].mean()), 1),
        "sector_switch_on_pct": {f: round(100 * float(w.sector_on[f][w.period & np.isfinite(w.fc[f])].mean()), 1) for f in FUNDS},
        "fast_lane": {
            "verdict": "PASS" if all(g["pass"] for g in g_fl.values()) else "FAIL",
            "gates_passed": sum(g["pass"] for g in g_fl.values()), "gates": g_fl, "all": s,
            "trades_with_no_earnings_date_on_file_pct": round(100 * uncovered / max(len(fl), 1), 1),
            "playbook_review_bars_on_the_backtest": {"win_rate_ge_60": bool(s.get("win_pct", 0) >= 60),
                                                     "win_over_loss_ge_1_5": bool((s.get("win_over_loss") or 0) >= 1.5),
                                                     "mean_gt_1pct": bool(s.get("mean_ret_pct", 0) > 1)},
            "by_exit": {k: stat(g) for k, g in fl.groupby("why")},
            "by_year": {int(k): stat(g) for k, g in fl.groupby(pd.DatetimeIndex(fl.entry).year)},
            "watch_list_only": stat(fl[fl.sym.isin(WATCH)]),
            "watch_list_names_with_trades": sorted(set(fl.sym[fl.sym.isin(WATCH)])),
            "by_fund": {k: stat(g) for k, g in fl.groupby("fund")},
            "capped_3_open_2_a_sector": stat(cap),
        },
        "trend_lane": {
            "verdict": "PASS" if all(g["pass"] for g in g_tl.values()) else "FAIL",
            "gates_passed": sum(g["pass"] for g in g_tl.values()), "gates": g_tl, "all": ts,
            "closed_only": stat(done), "open_at_end": int((tl.why == "open_at_end").sum()),
            "by_exit": {k: stat(g) for k, g in tl.groupby("why")},
            "never_regained_its_50d": {"n": int(tl.never_regained_50d.sum()),
                                       "mean_ret_pct": round(float(tl.ret[tl.never_regained_50d].mean()), 2) if tl.never_regained_50d.any() else None,
                                       "worst_pct": round(float(tl.ret[tl.never_regained_50d].min()), 1) if tl.never_regained_50d.any() else None,
                                       "longest_hold_sessions": int(tl.hold[tl.never_regained_50d].max()) if tl.never_regained_50d.any() else None},
            "hold_sessions": {"median": float(tl.hold.median()), "p90": float(tl.hold.quantile(0.9)), "max": int(tl.hold.max())},
            "by_year": {int(k): stat(g) for k, g in tl.groupby(pd.DatetimeIndex(tl.entry).year)},
            "names_traded": int(tl.sym.nunique()),
            "mean_30_session_return_by_entry_bucket": bk,
        },
        "unpriced_member_pct_by_year": w.cov,
    }
    (ROOT / "backtests" / "swing_playbook_v1_result.json").write_text(json.dumps(out, indent=1, default=str))
    brief = {"fast_lane": {k: out["fast_lane"][k] for k in ("verdict", "gates_passed", "all")}, "FL": {k: v["pass"] for k, v in g_fl.items()},
             "trend_lane": {k: out["trend_lane"][k] for k in ("verdict", "gates_passed", "all")}, "TL": {k: v["pass"] for k, v in g_tl.items()}}
    print(json.dumps(brief, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
