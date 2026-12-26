"""QUALITY_SHOCK_RECOVERY_V1: strong large caps after a hard fall; arm D (slow fall); arm X (strong fallers).

    python3 backtests/studies/quality_shock_recovery_v1.py [--write]

Gates and method: strategies/QUALITY_SHOCK_RECOVERY_GATES_V1.md (8 Dec 2026) and
strategies/QUALITY_SHOCK_RECOVERY_V1_AMENDMENT_2.md (26 Dec 2026), both committed
before this file produced a number. Point-in-time S&P 500 members, rotation_pit_v1 cache.

The cache holds no daily lows. Where the base file says "the low of session t"
(entry E3 and the stop) this file uses the close of t. No primary cell uses either.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
import rotation_pit_v1 as pit  # noqa: E402

EARNINGS = Path.home() / ".tradepro" / "research" / "earnings_history.json"
FACTS = Path.home() / ".cache" / "tradepro" / "fundamentals_pit_v1" / "facts.parquet"
OUT = ROOT / "backtests" / "quality_shock_recovery_v1_result.json"

COST = 0.20                                   # 10 basis points a side, in %
HOLDS = (60, 120, 250)
ENTRIES = ("E0", "E1", "E2", "E3")            # E0 = the close of t (arm X's primary; reported elsewhere)
EXITS = ("hold", "target", "stop", "target_stop")
WINDOWS = {"verdict_2018_on": "2018-01-01", "from_2017": "2017-01-01", "all_years_biased": "2008-01-01"}
PRIMARY = {"shock": ("E1", 120), "D": ("E2", 250), "X": ("E0", 250)}
FIVE_YEARS, TARGET_GAIN = 1260, 0.30


# ── events ────────────────────────────────────────────────────────────────────
def first_per(mask: np.ndarray, gap: int) -> np.ndarray:
    """Keep a True only if the name's last kept True is at least `gap` rows back."""
    out, last = np.zeros(mask.shape, bool), np.full(mask.shape[1], -10 ** 6)
    for i in np.flatnonzero(mask.any(axis=1)):
        hit = mask[i] & (i - last >= gap)
        out[i] = hit
        last = np.where(hit, i, last)
    return out


def shock_mask(C: pd.DataFrame, V: pd.DataFrame, M: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(events, pre-shock close). One-day fall of 8% or three-day fall of 12%, on twice the usual volume."""
    r1, r3 = (C / C.shift(1) - 1).to_numpy(), (C / C.shift(3) - 1).to_numpy()
    volok = (V >= 2 * V.shift(1).rolling(20).mean()).to_numpy()
    one, three = r1 <= -0.08, r3 <= -0.12
    ev = first_per((one | three) & volok & M & np.isfinite(C.to_numpy()), 20)
    pre = np.where(one, C.shift(1).to_numpy(), C.shift(3).to_numpy())
    return ev, pre


def slow_fall_mask(C: pd.DataFrame, M: np.ndarray, depth: float) -> tuple[np.ndarray, np.ndarray]:
    """(events, the 252-session high). Close at or below (1 - depth) x that high; one a name per 120 sessions."""
    hi = C.rolling(252, min_periods=200).max().to_numpy()
    c = C.to_numpy()
    with np.errstate(invalid="ignore"):
        ev = first_per((c <= (1 - depth) * hi) & M & np.isfinite(c), 120)
    return ev, hi


def ahead_of_spy(A: pd.DataFrame, spy: pd.Series) -> np.ndarray:
    """True where the name's total return over the 1,260 sessions ending that day is above SPY's."""
    own = (A / A.shift(FIVE_YEARS)).to_numpy()
    idx = (spy / spy.shift(FIVE_YEARS)).to_numpy()[:, None]
    with np.errstate(invalid="ignore"):
        return own > idx


# ── one event, every cell ─────────────────────────────────────────────────────
def entry_row(kind: str, c: np.ndarray, o_adj: np.ndarray, a: np.ndarray, t: int, n: int) -> tuple[int, float] | None:
    """(entry row, entry price in total-return terms) or None when the entry does not happen."""
    if kind == "E0":
        return (t, a[t]) if np.isfinite(a[t]) else None
    if kind == "E1":
        return (t + 1, o_adj[t + 1]) if t + 1 < n and np.isfinite(o_adj[t + 1]) else None
    if kind == "E2":
        for e in range(t + 1, min(t + 61, n)):
            w = c[max(0, e - 10):e]
            if np.isfinite(c[e]) and np.isfinite(w).any() and c[e] > np.nanmax(w):
                return (e, a[e]) if np.isfinite(a[e]) else None
        return None
    e = t + 20                                                    # E3
    return (e, a[e]) if e < n and np.isfinite(c[e]) and np.isfinite(a[e]) and c[e] > c[t] else None


def exit_row(cf: np.ndarray, e: int, h: int, target: float | None, stop: float | None) -> int:
    """Row of the exit: the first close at or above the target or below the stop, else e + h."""
    seg = cf[e + 1:e + h + 1]
    hit = np.zeros(len(seg), bool)
    if target is not None:
        hit |= seg >= target
    if stop is not None:
        hit |= seg < stop
    k = np.flatnonzero(hit)
    return e + 1 + int(k[0]) if len(k) else e + h


def three_exits(af: np.ndarray, e: int, pa: float, h: int = 250) -> dict:
    """Hold; all out at the first close 30% up; half out there and half held. Returns in %, after cost."""
    hold = (af[e + h] / pa - 1) * 100 - COST
    seg = af[e + 1:e + h + 1] / pa - 1
    k = np.flatnonzero(seg >= TARGET_GAIN)
    if not len(k):
        return {"hold": hold, "all": hold, "half": hold, "reached": False, "held_all": h, "held_half": float(h)}
    x = int(k[0]) + 1
    allout = float(seg[k[0]]) * 100 - COST
    return {"hold": hold, "all": allout, "half": 0.5 * allout + 0.5 * hold, "reached": True, "held_all": x, "held_half": 0.5 * x + 0.5 * h}


# ── statistics ────────────────────────────────────────────────────────────────
def r2(x) -> float | None:
    return None if x is None or not np.isfinite(x) else round(float(x), 2)


def t_monthly(dates: pd.Series, x: pd.Series) -> float | None:
    m = x.groupby(pd.to_datetime(dates).dt.to_period("M")).mean().dropna().to_numpy()
    if len(m) < 6 or m.std(ddof=1) == 0:
        return None
    return round(float(m.mean() / (m.std(ddof=1) / math.sqrt(len(m)))), 2)


def cell_stats(d: pd.DataFrame, key: str) -> dict:
    x = d[d[f"{key}_ret"].notna()]
    if x.empty:
        return {"events": 0}
    r = x[f"{key}_ret"]
    out = {"events": int(len(x)), "mean_pct": r2(r.mean()), "median_pct": r2(r.median()), "up_pct": round(100 * float((r > 0).mean())),
           "worst_pct": r2(r.min()), "excess_vs_spy_pts": r2(x[f"{key}_spy"].mean())}
    if f"{key}_ex" in x:
        out["excess_vs_random_dates_pts"] = r2(x[f"{key}_ex"].mean())
        out["t_monthly"] = t_monthly(x[key.split("_")[0] + "_entry"], x[f"{key}_ex"])
    return out


# ── the world ─────────────────────────────────────────────────────────────────
class World:
    def __init__(self):
        self.lists = pit.membership(False)
        bars = pd.read_parquet(pit.CACHE / "bars.parquet")
        piv = lambda col: bars.pivot_table(index="date", columns="sym", values=col, aggfunc="last").sort_index()  # noqa: E731
        C, A, O, V = piv("Close"), piv("Adj Close"), piv("Open"), piv("Volume")
        self.spy = A.pop("SPY")
        for f in (C, O, V):
            f.pop("SPY")
        cal = self.spy.dropna().index
        self.cal, self.n = cal, len(cal)
        self.C, self.A, self.V = C.reindex(cal), A.reindex(cal), V.reindex(cal)
        O = O.reindex(cal)
        self.syms = list(self.A.columns)
        self.M = pit.member_frame(self.lists, cal, self.syms).reindex(columns=self.syms).fillna(False).to_numpy(bool)
        self.spy = self.spy.reindex(cal)
        self.c, self.a = self.C.to_numpy(float), self.A.to_numpy(float)
        self.o_adj = (O * self.A / self.C).to_numpy(float)
        last = self.A.notna()[::-1].idxmax()                      # last priced day a name
        self.end = np.array([cal.get_loc(last[s]) if self.A[s].notna().any() else -1 for s in self.syms])
        self.cf = self.C.ffill().to_numpy(float)                  # a stopped price is carried
        self.af = self.A.ffill().to_numpy(float)
        self.spy_a = self.spy.to_numpy(float)
        self.spy_up = (self.spy > self.spy.rolling(200).mean()).to_numpy()
        sec = json.loads((pit.CACHE / "sectors.json").read_text())
        self.sector = {**sec.get("_removed", {}), **sec.get("_current", {})}
        self.fwd = {h: (self.A.ffill().shift(-h) / self.A - 1).to_numpy(float) * 100 - COST for h in HOLDS}

    def control(self, events: np.ndarray, start: str) -> dict:
        """Per hold: (mean a name, the usable control-day mask) over member-days from `start`."""
        excl = np.zeros_like(events)
        for i, j in zip(*np.nonzero(events)):
            excl[i:i + 21, j] = True
        base = self.M & ~excl & np.asarray(self.cal >= pd.Timestamp(start))[:, None]
        out = {}
        for h in HOLDS:
            ok = base & np.isfinite(self.fwd[h])
            with np.errstate(invalid="ignore"):
                mean = np.where(ok.sum(0) > 0, np.where(ok, self.fwd[h], 0).sum(0) / np.maximum(ok.sum(0), 1), np.nan)
            out[h] = (mean, ok)
        return out


def earnings_tags(cal: pd.DatetimeIndex) -> dict:
    try:
        e = json.loads(EARNINGS.read_text())
    except Exception:  # noqa: BLE001
        e = {}
    out = {}
    for s, ds in e.items():
        d = pd.to_datetime(list(ds or []), errors="coerce").dropna()
        pos = np.searchsorted(cal.values, d.values)
        out[s] = ({int(p) for p in pos if p < len(cal)}, {int(x.year) for x in d})
    return out


class Quality:
    """The annual proxy from point-in-time SEC filings: EPS > 0, operating margin >= 15%, free cash flow > 0."""
    NEED = ("eps_diluted", "operating_income", "revenue", "operating_cash_flow", "capital_spending")

    def __init__(self):
        self.by = {}
        if not FACTS.exists():
            return
        f = pd.read_parquet(FACTS)
        f = f[f.form.astype(str).str.startswith("10-K") & f.concept.isin(self.NEED)].copy()
        for c in ("start", "end", "filed"):
            f[c] = pd.to_datetime(f[c], errors="coerce")
        days = (f.end - f.start).dt.days
        f = f[(days >= 300) & (days <= 400)].dropna(subset=["end", "filed", "val"])
        self.by = {s: g for s, g in f.groupby("sym")}

    def rate(self, sym: str, t: pd.Timestamp) -> str:
        g = self.by.get(sym)
        if g is None:
            return "UNRATED"
        g = g[(g.end <= t - pd.Timedelta(days=90)) & (g.filed <= t)]
        if g.empty:
            return "UNRATED"
        g = g[g.end == g.end.max()].sort_values(["rank", "filed"], ascending=[True, False])
        v = g.groupby("concept").val.first()
        if any(k not in v.index for k in self.NEED) or v["revenue"] <= 0:
            return "UNRATED"
        good = v["eps_diluted"] > 0 and v["operating_income"] / v["revenue"] >= 0.15 and v["operating_cash_flow"] - abs(v["capital_spending"]) > 0
        return "QUALITY" if good else "NON-QUALITY"


# ── build one arm's events ────────────────────────────────────────────────────
def build(w: World, events: np.ndarray, pre: np.ndarray, arm: str, earn: dict, q: Quality, target_mult: float) -> pd.DataFrame:
    ctrl = {k: w.control(events, s) for k, s in WINDOWS.items()}
    first = int(np.searchsorted(w.cal.values, pd.Timestamp("2008-01-01").to_datetime64()))
    rows = []
    for i, j in zip(*np.nonzero(events)):
        if i < first:
            continue
        s, t = w.syms[j], w.cal[i]
        c, a, cf, af = w.c[:, j], w.a[:, j], w.cf[:, j], w.af[:, j]
        epos, eyears = earn.get(s, (set(), set()))
        row = {"sym": s, "date": t, "i": int(i), "j": int(j), "pre": float(pre[i, j]), "fall_pct": (c[i] / pre[i, j] - 1) * 100,
               "tag": "EARNINGS" if {i - 1, i, i + 1} & epos else "NEWS" if t.year in eyears else "UNKNOWN",
               "spy_up": bool(w.spy_up[i]), "sector": w.sector.get(s) or "none", "quality": q.rate(s, t)}
        if i + 250 <= w.n - 1:
            k = np.flatnonzero(cf[i + 1:i + 251] >= pre[i, j])
            row["regained"] = int(k[0]) + 1 if len(k) else None
            row["regain_known"] = True
        target, stop = target_mult * pre[i, j], 0.95 * c[i]
        for E in ENTRIES:
            ent = entry_row(E, c, w.o_adj[:, j], a, i, w.n)
            if ent is None:
                continue
            e, pa = ent
            spy0 = w.spy_a[i] if E == "E1" else w.spy_a[e]
            row[f"{E}_entry"] = w.cal[e]
            for h in HOLDS:
                if e + h > w.n - 1:
                    continue
                for X in EXITS:
                    x = exit_row(cf, e, h, target if "target" in X else None, stop if "stop" in X else None)
                    key = f"{E}_{h}_{X}"
                    ret = (af[x] / pa - 1) * 100 - COST
                    row[f"{key}_ret"] = ret
                    row[f"{key}_spy"] = ret - (w.spy_a[x] / spy0 - 1) * 100
                    if X == "hold":
                        for wk in WINDOWS:
                            row[f"{key}_ex_{wk}"] = ret - ctrl[wk][h][0][j]
                        if (E, h) == PRIMARY[arm]:
                            row["entry"], row["ended"] = w.cal[e], bool(w.end[j] < e + h)
                            row["low_while_held_pct"] = (np.nanmin(af[e:e + h + 1]) / pa - 1) * 100
                            if arm == "X":
                                row.update({f"x3_{k}": v for k, v in three_exits(af, e, pa, h).items()})
        rows.append(row)
    df = pd.DataFrame(rows)
    df.attrs["ctrl"] = ctrl
    return df


# ── gates and reports ─────────────────────────────────────────────────────────
def window(df: pd.DataFrame, wk: str) -> pd.DataFrame:
    d = df[df.date >= pd.Timestamp(WINDOWS[wk])].copy()
    for c in [c for c in d.columns if c.endswith(f"_ex_{wk}")]:
        d[c[: -len(wk) - 1]] = d[c]
    return d


def gates(w: World, df: pd.DataFrame, arm: str, ctrl: dict, subset=None) -> dict:
    E, h = PRIMARY[arm]
    key = f"{E}_{h}_hold"
    d = window(df, "verdict_2018_on")
    if subset is not None:
        d = d[subset(d)]
    d = d[d.get(f"{key}_ret", pd.Series(dtype=float)).notna()] if f"{key}_ret" in d else d.iloc[0:0]
    n = len(d)
    if n == 0:
        return {"primary_cell": f"{E}, {h} sessions, no target, no stop", "events": 0, "verdict": "NOT TESTABLE", "gates": []}
    ex, ret = d[f"{key}_ex"], d[f"{key}_ret"]
    start, last = pd.Timestamp(WINDOWS["verdict_2018_on"]), w.cal[w.n - 1 - h]
    mid = start + (last - start) / 2
    h1, h2 = ex[d.date < mid], ex[d.date >= mid]
    t = t_monthly(d.entry, ex)
    mean_ctrl, ok = ctrl["verdict_2018_on"][h]
    names = sorted(set(d.j))
    pool = w.fwd[h][:, names][ok[:, names]]
    p_ev, p_ct = float(np.percentile(ret, 10)), float(np.percentile(pool, 10))
    g = [
        {"id": "S0", "test": "at least 300 events", "result": f"{n} events", "pass": n >= 300},
        {"id": "S1", "test": f"mean excess over the same names on random dates at {h} sessions is +3.0 points or more",
         "result": f"{r2(ex.mean())} pts (events {r2(ret.mean())}%)", "pass": bool(ex.mean() >= 3.0)},
        {"id": "S2", "test": "t of the monthly means of that excess is 2.5 or more", "result": f"t {t}", "pass": bool((t or 0) >= 2.5)},
        {"id": "S3", "test": f"mean excess positive in each half (split {mid.date()})", "result": f"{r2(h1.mean())} / {r2(h2.mean())} pts",
         "pass": bool(len(h1) and len(h2) and h1.mean() > 0 and h2.mean() > 0)},
        {"id": "S4", "test": "worst-tenth event return no worse than the control's worst tenth", "result": f"{r2(p_ev)}% vs {r2(p_ct)}%", "pass": bool(p_ev >= p_ct)},
    ]
    return {"primary_cell": f"{E}, {h} sessions, no target, no stop", "events": n, "names": int(d.sym.nunique()),
            "verdict": "PASS" if all(x["pass"] for x in g) else "FAIL", "passed": sum(x["pass"] for x in g), "of": len(g), "gates": g,
            "mean_excess_vs_spy_pts": r2(d[f"{key}_spy"].mean()), "prices_stopped_while_held": int(d.ended.sum())}


def primary_by_window(df: pd.DataFrame, arm: str) -> dict:
    E, h = PRIMARY[arm]
    return {wk: cell_stats(window(df, wk), f"{E}_{h}_hold") for wk in WINDOWS}


def splits(df: pd.DataFrame, arm: str, col: str) -> dict:
    E, h = PRIMARY[arm]
    d = window(df, "verdict_2018_on")
    return {str(k): cell_stats(g, f"{E}_{h}_hold") for k, g in d.groupby(col)}


def all_cells(df: pd.DataFrame) -> dict:
    d = window(df, "verdict_2018_on")
    return {f"{E}_{h}_{X}": cell_stats(d, f"{E}_{h}_{X}") for E in ENTRIES for h in HOLDS for X in EXITS}


def regain(df: pd.DataFrame, wk: str = "verdict_2018_on") -> dict:
    d = window(df, wk)
    d = d[d.get("regain_known", False) == True]  # noqa: E712
    if d.empty:
        return {"events": 0}
    got = d.regained.dropna()
    return {"events": int(len(d)), "regained_within_250_pct": round(100 * len(got) / len(d)),
            "sessions_quartiles": [int(v) for v in np.percentile(got, [25, 50, 75])] if len(got) else None,
            "never_regained_names": sorted(set(d[d.regained.isna()].sym))}


def exits_table(df: pd.DataFrame, wk: str) -> dict:
    d = window(df, wk)
    d = d[d.get("x3_hold", pd.Series(dtype=float)).notna()] if "x3_hold" in d else d.iloc[0:0]
    if d.empty:
        return {"events": 0}
    best = list(d.groupby("sym").x3_hold.sum().sort_values(ascending=False).index[:5])

    def tab(x: pd.DataFrame) -> dict:
        spy = x["E0_250_hold_ret"] - x["E0_250_hold_spy"]           # SPY's return over the same 250 sessions
        out = {}
        for k, label, held in (("hold", "hold_250", None), ("all", "all_at_plus_30", "x3_held_all"), ("half", "half_at_plus_30", "x3_held_half")):
            r = x[f"x3_{k}"]
            out[label] = {"events": int(len(x)), "mean_pct": r2(r.mean()), "median_pct": r2(r.median()), "up_pct": round(100 * float((r > 0).mean())),
                          "worst_pct": r2(r.min()), "excess_vs_spy_pts": r2((r - spy).mean()),
                          "mean_sessions_held": 250 if held is None else round(float(x[held].mean()))}
        out["reached_plus_30_pct"] = round(100 * float(x.x3_reached.mean()))
        return out
    return {"with_all_names": tab(d), "best_five_names": best, "without_best_five": tab(d[~d.sym.isin(best)])}


def main() -> int:
    w = World()
    earn, q = earnings_tags(w.cal), Quality()
    sh_ev, sh_pre = shock_mask(w.C, w.V, w.M)
    d_ev, d_hi = slow_fall_mask(w.C, w.M, 0.20)
    d30_ev, d30_hi = slow_fall_mask(w.C, w.M, 0.30)
    x_ev = d_ev & ahead_of_spy(w.A, w.spy)
    arms = {"shock": build(w, sh_ev, sh_pre, "shock", earn, q, 1.0), "D": build(w, d_ev, d_hi, "D", earn, q, 0.95),
            "X": build(w, x_ev, d_hi, "X", earn, q, 0.95)}
    deep = build(w, d30_ev, d30_hi, "D", earn, q, 0.95)
    out = {"study": "QUALITY_SHOCK_RECOVERY_V1", "gates_files": ["strategies/QUALITY_SHOCK_RECOVERY_GATES_V1.md", "strategies/QUALITY_SHOCK_RECOVERY_V1_AMENDMENT_2.md"],
           "prices_to": str(w.cal[-1].date()), "members_without_a_price_pct": {str(y): v for y, v in pit.coverage(w.lists, set(w.syms)).items()},
           "note": "the cache holds no daily lows: E3 and the stop use the close of t where the base file says the low of t"}
    for arm, df in arms.items():
        ctrl = df.attrs["ctrl"]
        E, h = PRIMARY[arm]
        key = f"{E}_{h}_hold"
        v = window(df, "verdict_2018_on")
        block = {"all_events": gates(w, df, arm, ctrl), "primary_by_window": primary_by_window(df, arm),
                 "by_year": {str(y): cell_stats(g, key) for y, g in window(df, "all_years_biased").groupby(df.date.dt.year)},
                 "regained_pre_fall_level": regain(df), "by_sector": splits(df, arm, "sector"), "by_spy_above_200d": splits(df, arm, "spy_up"),
                 "by_tag": splits(df, arm, "tag"), "by_quality": splits(df, arm, "quality"), "cells_verdict_window": all_cells(df)}
        if arm != "X":
            block["quality_events"] = gates(w, df, arm, ctrl, subset=lambda d: d.quality == "QUALITY")
            qq, nq = v[v.quality == "QUALITY"], v[v.quality == "NON-QUALITY"]
            if f"{key}_ex" in v and qq[f"{key}_ret"].notna().any() and nq[f"{key}_ret"].notna().any():
                diff_ex, diff_raw = qq[f"{key}_ex"].mean() - nq[f"{key}_ex"].mean(), qq[f"{key}_ret"].mean() - nq[f"{key}_ret"].mean()
                block["Q1"] = {"test": f"QUALITY beats NON-QUALITY at {h} sessions by 2.0 points or more",
                               "result": f"{r2(diff_raw)} pts on return, {r2(diff_ex)} pts on excess over random dates",
                               "quality_events": int(qq[f"{key}_ret"].notna().sum()), "non_quality_events": int(nq[f"{key}_ret"].notna().sum()),
                               "pass": bool(diff_raw >= 2.0 and diff_ex >= 2.0)}
        if arm == "shock":
            v2 = v.assign(size=pd.cut(v.fall_pct, [-1000, -20, -12, 1000], labels=["worse than -20%", "-12 to -20%", "-8 to -12%"]).astype(str))
            block["by_drop_size"] = {k: cell_stats(g, key) for k, g in v2.groupby("size")}
        else:
            p = v[v[f"{key}_ret"].notna()]
            block["bad_cases"] = {"below_entry_after_250_pct": round(100 * float((p[f"{key}_ret"] + COST < 0).mean()), 1) if len(p) else None,
                                  "mean_further_fall_to_lowest_close_pct": r2(p.low_while_held_pct.mean()) if len(p) else None}
        if arm == "D":
            block["deeper_30pct_below_high"] = {"all_events": gates(w, deep, "D", deep.attrs["ctrl"]), "primary_by_window": primary_by_window(deep, "D")}
        if arm == "X":
            block["three_exits"] = {wk: exits_table(df, wk) for wk in WINDOWS}
            ex = window(df, "from_2017")
            ex = ex[ex.get("x3_hold", pd.Series(dtype=float)).notna()].sort_values("date")
            block["events_from_2017"] = [{"sym": r.sym, "date": str(r.date.date()), "fall_pct": r2(r.fall_pct), "hold_pct": r2(r.x3_hold), "all_at_30_pct": r2(r.x3_all),
                                          "half_at_30_pct": r2(r.x3_half), "sessions_to_plus_30": int(r.x3_held_all) if r.x3_reached else None,
                                          "excess_vs_spy_pts": r2(r.E0_250_hold_spy)} for r in ex.itertuples()]
        out[arm] = block
    print(json.dumps(out, indent=1, default=str))
    if "--write" in sys.argv:
        OUT.write_text(json.dumps(out, indent=1, default=str) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
