"""Swing behind a regime gate, and momentum pullback, on S&P 500 members on the day.

Gates: strategies/SWING_MOMENTUM_REGIME_PIT_V1.md (committed before this ran,
including the implementation notes at its end).

    cd strategies && python backtests/studies/swing_momentum_regime_pit_v1.py

Reads the research cache of `rotation_pit_v1` (membership, bars, sectors) and
SPY plus the sector funds from the golden bar store. Writes
backtests/swing_momentum_regime_pit_v1_result.json. Nothing else is written.

The entry and the exit are the live functions, called: a vectorised pre-filter
only narrows which bars are handed to them.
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
import swing_rule_tests_v1 as srt  # noqa: E402
import backtests.studies.regime_conditioning_v1 as rc  # noqa: E402
import backtests.studies.regime_regrade_v1 as rr  # noqa: E402
from tradepro_strategies.sector_rs import GICS_SECTOR_ETF  # noqa: E402
from tradepro_strategies.signals import mean_reversion as SW  # noqa: E402
from tradepro_strategies.signals import momentum_pullback as MO  # noqa: E402
from tradepro_strategies.universe import universe_symbols  # noqa: E402

COST = srt.COST
START = pd.Timestamp("2016-01-01")
SPLIT = pd.Timestamp("2021-01-01")
CONTROL_MIN_BARS = 210
DISCARD_MOVE = rc.MAX_DAY_MOVE


class Bars:
    def __init__(self, sym, dates, close, member):
        self.sym, self.dates, self.c, self.member = sym, np.asarray(dates, "datetime64[ns]"), np.asarray(close, float), member


def roll(c: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(c), np.nan)
    if len(c) >= n:
        cs = np.cumsum(np.insert(c, 0, 0.0))
        out[n - 1:] = (cs[n:] - cs[:-n]) / n
    return out


def pre_swing(c):
    m, m2 = roll(c, SW.BB_WINDOW), roll(c * c, SW.BB_WINDOW)
    sd = np.sqrt(np.clip(m2 - m * m, 0, None))
    with np.errstate(invalid="ignore"):
        return (c < m - (SW.SIGMA - 0.05) * sd) & (c > roll(c, SW.TREND_WINDOW) * 0.999)


def pre_mom(c):
    with np.errstate(invalid="ignore"):
        return (c > roll(c, 200) * 0.999) & (c > roll(c, 20) * 0.999) & (c <= roll(c, 10) * 1.006)


def simulate(mod, pre, nm: Bars):
    """Every trade the live rule takes on this name; one position at a time."""
    cl, n = nm.c.tolist(), len(nm.c)
    out, free, unfinished = [], 0, 0
    for i in np.flatnonzero(pre(nm.c) & nm.member):
        i = int(i)
        if i < free or not mod.entry_signal(cl, i):
            continue
        px, x, why = cl[i], None, None
        for j in range(i + 1, n):
            done, why = mod.exit_decision(cl, j, fill_price=px, bars_held=j - i)
            if done:
                x = j
                break
        if x is None:
            unfinished += 1
            break
        big = bool(np.any(np.abs(nm.c[i + 1:x + 1] / nm.c[i:x] - 1) > DISCARD_MOVE))
        out.append({"sym": nm.sym, "i": i, "x": x, "date": pd.Timestamp(nm.dates[i]), "exit": pd.Timestamp(nm.dates[x]),
                    "hold": x - i, "ret": 100 * (cl[x] / px - 1 - 2 * COST), "why": why,
                    "rr": float(mod.reward_risk(cl, i)), "big_move": big})
        free = x + 1
    return out, unfinished


def add_excess(trades: list[dict], nm: Bars):
    c, n = nm.c, len(nm.c)
    with np.errstate(invalid="ignore"):
        base = nm.member & (c > roll(c, 200)) & (np.arange(n) >= CONTROL_MIN_BARS) & (nm.dates >= START.to_datetime64())
    base[[t["i"] for t in trades]] = False
    ctrl = {}
    for t in trades:
        k = max(1, t["hold"])
        if k not in ctrl:
            f = 100 * (c[k:] / c[:-k] - 1)
            m = base[:-k] & np.isfinite(f) & (np.abs(f) < 100 * rc.MAX_DAY_MOVE * 3)
            ctrl[k] = float(f[m].mean()) if m.any() else float("nan")
        t["excess"] = t["ret"] - ctrl[k]


def run_universe(names: list[Bars], mod, pre, label_of) -> tuple[pd.DataFrame, dict]:
    rows, unfinished = [], 0
    for nm in names:
        tr, u = simulate(mod, pre, nm)
        unfinished += u
        if tr:
            add_excess(tr, nm)
            rows += tr
    t = pd.DataFrame(rows)
    t = t[t.date >= START].copy()
    no_ctrl = int((~np.isfinite(t.excess)).sum())
    t = t[np.isfinite(t.excess)].copy()
    lab = [label_of(d) for d in t.date]
    t["vol"] = [x[0] if x else None for x in lab]
    t["trend"] = [x[1] if x else None for x in lab]
    unl = int(t.vol.isna().sum())
    t = t[t.vol.notna()].copy()
    t["gate"] = np.where((t.trend == "trend") & t.vol.isin(["med", "high"]), "on", "off")
    return t, {"trades_from_2016": int(len(t) + unl + no_ctrl), "dropped_unfinished_at_last_bar": unfinished,
               "dropped_no_control": no_ctrl, "dropped_unlabelled_session": unl, "graded": int(len(t))}


# ── statistics ──────────────────────────────────────────────────────────

def ct(t: pd.DataFrame, col="excess"):
    v = rr.clustered_t(t[["date", col]].to_dict("records"), col) if len(t) else float("nan")
    return round(v, 2) if math.isfinite(v) else None


def cluster_se(t: pd.DataFrame, col="excess") -> float:
    if len(t) < 2:
        return float("nan")
    s = (t[col] - t[col].mean()).groupby(t.date).sum()
    return float(math.sqrt((s ** 2).sum()) / len(t))


def stat(t: pd.DataFrame) -> dict:
    if not len(t):
        return {"n": 0}
    return {"n": int(len(t)), "raw_pct": round(float(t.ret.mean()), 2), "excess_pct": round(float(t.excess.mean()), 2),
            "t_clustered_excess": ct(t), "win_pct": round(100 * float((t.ret > 0).mean()), 1),
            "worst_pct": round(float(t.ret.min()), 1), "median_hold": int(t.hold.median())}


def diff(a: pd.DataFrame, b: pd.DataFrame) -> dict:
    if len(a) < 2 or len(b) < 2:
        return {"diff_pts": None, "t": None}
    d = float(a.excess.mean() - b.excess.mean())
    se = math.sqrt(cluster_se(a) ** 2 + cluster_se(b) ** 2)
    return {"diff_pts": round(d, 2), "t": round(d / se, 2) if se > 0 else None}


def halves(t):
    return {"H1_2016_2020": stat(t[t.date < SPLIT]), "H2_2021_on": stat(t[t.date >= SPLIT])}


def grid(t):
    return {f"{v}/{tr}": stat(t[(t.vol == v) & (t.trend == tr)]) for v in ("low", "med", "high") for tr in ("range", "neutral", "trend")}


def gaps(t):
    return {"n": int(len(t)), "worse_than_minus15": int((t.ret < -15).sum()), "worse_than_minus25": int((t.ret < -25).sum()),
            "worse_than_minus15_pct": round(100 * float((t.ret < -15).mean()), 2) if len(t) else None,
            "worst_pct": round(float(t.ret.min()), 1) if len(t) else None}


def ok(x, bar):
    return x is not None and x >= bar


# ── account simulation ──────────────────────────────────────────────────

def account(t: pd.DataFrame, by_sym: dict[str, Bars], days: np.ndarray, slots: int, weight: float | None = None) -> dict:
    """Equal size (account ÷ slots, or `weight` of the account), cash otherwise."""
    w = weight if weight is not None else 1.0 / slots
    entries = {d: g.sort_values("rr", ascending=False) for d, g in t.groupby("date")}
    cash, open_, eq, conc, taken = 1.0, {}, [], [], 0
    for d in days:
        ts = pd.Timestamp(d)
        for s in [s for s, p in open_.items() if p["exit"] <= ts]:
            p = open_.pop(s)
            cash += p["sh"] * p["xpx"] * (1 - COST)
        value = cash
        for s, p in open_.items():
            nm = by_sym[s]
            k = int(np.searchsorted(nm.dates, d, side="right")) - 1
            value += p["sh"] * nm.c[k]
        if ts in entries:
            for r in entries[ts].itertuples():
                if len(open_) >= slots or r.sym in open_:
                    continue
                size = min(value * w, cash)
                if size <= 0:
                    continue
                nm = by_sym[r.sym]
                open_[r.sym] = {"sh": size * (1 - COST) / nm.c[r.i], "exit": r.exit, "xpx": nm.c[r.x]}
                cash -= size
                taken += 1
        eq.append(value)
        conc.append(len(open_))
    e = pd.Series(eq, index=pd.DatetimeIndex(days))
    yrs = (e.index[-1] - e.index[0]).days / 365.25
    mo = e.resample("ME").last().pct_change().dropna()
    return {"slots": slots, "weight_pct_of_account": round(100 * w, 2), "trades_taken": taken, "signals": int(len(t)),
            "cagr_pct": round(100 * (float(e.iloc[-1]) ** (1 / yrs) - 1), 2),
            "worst_drawdown_pct": round(100 * float((e / e.cummax() - 1).min()), 1),
            "worst_month_pct": round(100 * float(mo.min()), 1), "avg_open_positions": round(float(np.mean(conc)), 2),
            "from": str(e.index[0].date()), "to": str(e.index[-1].date())}


# ── load ────────────────────────────────────────────────────────────────

def load():
    pit_names, _c0, spy_pit, sectors, _earn, cov, reused = srt.load_real()
    u_pit = [Bars(n.sym, n.dates, n.c, n.member) for n in pit_names]
    raw = pd.read_parquet(pit.CACHE / "bars.parquet")
    raw = {s: g.sort_values("date") for s, g in raw.groupby("sym")}
    live_syms = sorted({s.upper() for s in universe_symbols(strict=False)})
    etfs = sorted(set(GICS_SECTOR_ETF.values()))
    missing = [s for s in live_syms if s not in raw and s.replace("-", ".") not in raw]
    gold = rc._load_many(sorted(set(missing + etfs + ["SPY"])), "golden bar store")
    last = spy_pit.index[-1]
    u_live, src = [], {"point_in_time_cache": 0, "golden_bar_store": 0, "no_bars": []}
    for s in live_syms:
        g = raw.get(s) if s in raw else raw.get(s.replace("-", "."))
        if g is not None:
            u_live.append(Bars(s, g["date"].to_numpy(), g["Close"].to_numpy(float), np.ones(len(g), bool)))
            src["point_in_time_cache"] += 1
        elif s in gold:
            c, _h, _l, _o, d = gold[s]
            dd = pd.to_datetime(d)
            keep = dd <= last
            u_live.append(Bars(s, dd[keep].to_numpy(), np.asarray(c, float)[keep], np.ones(int(keep.sum()), bool)))
            src["golden_bar_store"] += 1
        else:
            src["no_bars"].append(s)
    return u_pit, u_live, src, gold, sectors, cov, reused, spy_pit.index


def main() -> int:
    u_pit, u_live, live_src, gold, sectors, cov, reused, pit_days = load()
    spy = gold["SPY"]
    regimes = rc.build_regimes(spy)
    sd = spy[4]

    def label_of(ts):
        k = bisect.bisect_left(sd, str(ts)[:10]) - 1
        return regimes.get(sd[k]) if k >= 0 else None

    days = pit_days[pit_days >= START].to_numpy()
    by_sym = {n.sym: n for n in u_pit}

    sw, sw_counts = run_universe(u_pit, SW, pre_swing, label_of)
    mo, mo_counts = run_universe(u_pit, MO, pre_mom, label_of)
    sw_l, sw_l_counts = run_universe(u_live, SW, pre_swing, label_of)
    mo_l, mo_l_counts = run_universe(u_live, MO, pre_mom, label_of)

    # ── T1 swing ──
    on, off = sw[sw.gate == "on"], sw[sw.gate == "off"]
    s_on, h_on, d_on = stat(on), halves(on), diff(on, off)
    tot = float(on.excess.sum())
    by_year = on.excess.groupby(on.date.dt.year).sum()
    share = {int(y): round(100 * float(v) / tot, 1) for y, v in by_year.items()} if tot > 0 else None
    best5 = on.groupby("sym").excess.sum().nlargest(5)
    ex5 = on[~on.sym.isin(best5.index)]
    t1 = {
        "T1a": {"pass": bool(ok(s_on.get("excess_pct"), 0.5) and ok(s_on.get("t_clustered_excess"), 2.0)),
                "excess_pct": s_on.get("excess_pct"), "t": s_on.get("t_clustered_excess"), "n": s_on["n"]},
        "T1b": {"pass": bool((h_on["H1_2016_2020"].get("excess_pct") or -1) > 0 and (h_on["H2_2021_on"].get("excess_pct") or -1) > 0),
                "H1_excess_pct": h_on["H1_2016_2020"].get("excess_pct"), "H2_excess_pct": h_on["H2_2021_on"].get("excess_pct"),
                "H1_n": h_on["H1_2016_2020"]["n"], "H2_n": h_on["H2_2021_on"]["n"]},
        "T1c": {"pass": bool(ok(d_on["diff_pts"], 0.5) and ok(d_on["t"], 2.0)), **d_on},
        "T1d": {"pass": bool(share is not None and max(share.values()) <= 40 and len(ex5) and ex5.excess.mean() > 0),
                "year_share_of_total_excess_pct": share, "total_excess_pts": round(tot, 1),
                "five_best_names": {k: round(float(v), 1) for k, v in best5.items()},
                "excess_pct_without_them": round(float(ex5.excess.mean()), 2) if len(ex5) else None},
        "T1e": {"pass": bool(ok(s_on.get("win_pct"), 60.0)), "win_pct": s_on.get("win_pct")},
    }
    t1_pass = all(v["pass"] for v in t1.values())

    # ── T2 momentum ──
    tr, rg = mo[mo.trend == "trend"], mo[mo.trend == "range"]
    s_tr, h_tr, d_tr = stat(tr), halves(tr), diff(tr, rg)
    worst = s_tr.get("worst_pct")
    cap_w = 0.01 / 0.40
    t2c_sim = account(tr, by_sym, days, 20, cap_w) if (worst is not None and worst < -25) else None
    t2 = {
        "T2a": {"pass": bool(ok(s_tr.get("excess_pct"), 0.5) and ok(s_tr.get("t_clustered_excess"), 2.0)
                             and (h_tr["H1_2016_2020"].get("excess_pct") or -1) > 0 and (h_tr["H2_2021_on"].get("excess_pct") or -1) > 0),
                "excess_pct": s_tr.get("excess_pct"), "t": s_tr.get("t_clustered_excess"), "n": s_tr["n"],
                "H1_excess_pct": h_tr["H1_2016_2020"].get("excess_pct"), "H2_excess_pct": h_tr["H2_2021_on"].get("excess_pct")},
        "T2b": {"pass": bool(ok(d_tr["diff_pts"], 0.5) and ok(d_tr["t"], 2.0)), **d_tr, "range_group": stat(rg)},
        "T2c": {"pass": bool(worst is not None and worst >= -25), "worst_trade_pct": worst,
                "met_only_by_reporting_the_cap": bool(worst is not None and worst < -25),
                "cap_pct_of_account_where_a_40pct_gap_costs_1pct": round(100 * cap_w, 2), "account_at_that_cap": t2c_sim},
    }
    t2_pass = bool(t2["T2a"]["pass"] and t2["T2b"]["pass"] and (t2["T2c"]["pass"] or t2["T2c"]["met_only_by_reporting_the_cap"]))

    # ── A8 reported ──
    def onoff(t):
        a, b = t[t.gate == "on"], t[t.gate == "off"]
        return {"gate_on": stat(a), "gate_off": stat(b), "on_minus_off": diff(a, b)}

    def trend_range(t):
        a, b = t[t.trend == "trend"], t[t.trend == "range"]
        return {"trend_group": stat(a), "range_group": stat(b), "trend_minus_range": diff(a, b)}

    def gap_pts(a, b, key):
        x, y = a[key].get("excess_pct"), b[key].get("excess_pct")
        return round(x - y, 2) if x is not None and y is not None else None

    sw_p, sw_v, mo_p, mo_v = onoff(sw), onoff(sw_l), onoff(mo), onoff(mo_l)
    fund = {}
    for e in set(GICS_SECTOR_ETF.values()):
        if e in gold:
            c = np.asarray(gold[e][0], float)
            fund[e] = dict(zip(gold[e][4], c > roll(c, 50)))
    above = []
    for r in on.itertuples():
        e = GICS_SECTOR_ETF.get(str(sectors.get(r.sym, "")).strip().lower())
        above.append(fund.get(e, {}).get(str(r.date)[:10]) if e else None)
    on2 = on.assign(above=above)
    known = on2[on2.above.notna()]
    sect = {"fund_above_50d": stat(known[known.above == True]), "fund_below_50d": stat(known[known.above == False]),  # noqa: E712
            "left_out_no_sector_or_fund": int(len(on2) - len(known))}

    ses = pd.DataFrame({"d": pd.to_datetime([x for x in sd if x >= "2016-01-01"])})
    labs = [label_of(x) for x in ses.d]
    ses["on"] = [bool(x and x[1] == "trend" and x[0] in ("med", "high")) for x in labs]
    ses["lab"] = [x is not None for x in labs]
    cal = {int(y): round(100 * float(g.on.mean()), 1) for y, g in ses.groupby(ses.d.dt.year)}
    on_months = ses[ses.on].d.dt.to_period("M").nunique()
    sim3 = account(on, by_sym, days, 3)
    per_month = on.groupby(on.date.dt.to_period("M")).size()

    nd_sw, nd_mo = sw[~sw.big_move], mo[~mo.big_move]
    out = {
        "gates": "strategies/SWING_MOMENTUM_REGIME_PIT_V1.md",
        "git_sha": subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout.strip(),
        "rule_modules": {"swing": "tradepro_strategies/signals/mean_reversion.py",
                         "momentum_pullback": "tradepro_strategies/signals/momentum_pullback.py (entry in cli/momentum_candidates.py)"},
        "live_constants": {"swing": {"SIGMA": SW.SIGMA, "BB_WINDOW": SW.BB_WINDOW, "TREND_WINDOW": SW.TREND_WINDOW,
                                     "STOP_PCT": SW.STOP_PCT, "MAX_HOLD": SW.MAX_HOLD, "MIN_BARS": SW.MIN_BARS},
                           "momentum_pullback": {"STOP_PCT": MO.STOP_PCT, "TRAIL_FROM_PEAK": MO.TRAIL_FROM_PEAK,
                                                 "MAX_HOLD": MO.MAX_HOLD, "MIN_BARS": MO.MIN_BARS}},
        "cost_per_side": COST, "membership_pin": pit.PIN,
        "bars_from": "2016-01-01", "bars_to": str(pit_days[-1].date()),
        "regime_labels": {"source": "SPY, golden bar store", "sessions_labelled": len(regimes), "first": min(regimes), "last": max(regimes),
                          "sessions_from_2016": int(len(ses)), "of_which_unlabelled": int((~ses.lab).sum())},
        "u_pit": {"names": len(u_pit), "reused_tickers_dropped": len(reused), "unpriced_member_pct_by_year": cov},
        "u_live": {"names": len(u_live), "bars_source": live_src},
        "counts": {"swing_u_pit": sw_counts, "momentum_u_pit": mo_counts, "swing_u_live": sw_l_counts, "momentum_u_live": mo_l_counts},
        "T1_swing": {"verdict": "PASS" if t1_pass else "FAIL", "gates": t1, "gate_on": s_on, "gate_off": stat(off), "halves_gate_on": h_on},
        "T2_momentum_pullback": {"verdict": "PASS" if t2_pass else "FAIL", "gates": t2, "trend_group": s_tr, "halves_trend_group": h_tr},
        "reported_not_graded": {
            "survivorship_gap": {
                "swing": {"u_pit": sw_p, "u_live": sw_v,
                          "live_minus_pit_excess_pts": {"gate_on": gap_pts(sw_v, sw_p, "gate_on"), "gate_off": gap_pts(sw_v, sw_p, "gate_off")}},
                "momentum_pullback": {"u_pit": mo_p, "u_live": mo_v, "u_pit_all": stat(mo), "u_live_all": stat(mo_l),
                                      "u_live_trend_range": trend_range(mo_l),
                                      "live_minus_pit_excess_pts": {"gate_on": gap_pts(mo_v, mo_p, "gate_on"), "gate_off": gap_pts(mo_v, mo_p, "gate_off")}}},
            "regime_table_u_pit": {"swing": grid(sw), "momentum_pullback": grid(mo)},
            "regime_table_u_live": {"swing": grid(sw_l), "momentum_pullback": grid(mo_l)},
            "pooled_u_pit": {"swing": stat(sw), "momentum_pullback": stat(mo)},
            "swing_gate_on_by_sector_fund": sect,
            "gap_losses": {"swing": {"gate_on": gaps(on), "gate_off": gaps(off)},
                           "momentum_pullback": {"trend_group": gaps(tr), "range_group": gaps(rg), "all": gaps(mo)}},
            "capacity_swing_gate_on": {"signals": int(len(on)), "months_with_a_gate_on_session": int(on_months),
                                       "signals_per_gate_on_month": round(len(on) / on_months, 1) if on_months else None,
                                       "median_in_a_month_with_signals": float(per_month.median()) if len(per_month) else None,
                                       "avg_open_positions_capped_at_3": sim3["avg_open_positions"]},
            "calendar_gate_on_share_of_sessions_pct": cal,
            "account_swing_gate_on_3_slots": sim3,
            "account_momentum_trend_group_20_slots": account(tr, by_sym, days, 20),
            "exit_reasons_swing_gate_on_pct": {k: round(100 * float(v), 1) for k, v in on.why.value_counts(normalize=True).items()},
            "with_the_35pct_one_day_discard": {
                "trades_removed": {"swing": int(sw.big_move.sum()), "momentum_pullback": int(mo.big_move.sum())},
                "swing": onoff(nd_sw), "momentum_pullback": trend_range(nd_mo)},
        },
    }
    p = ROOT / "backtests" / "swing_momentum_regime_pit_v1_result.json"
    p.write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps({"T1": out["T1_swing"], "T2": out["T2_momentum_pullback"]}, indent=1, default=str))
    print("wrote", p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
