"""Sector washout: a grid of 2,520 configurations found on 2008-2018 and
confirmed on 2019 on.

Gates: strategies/SECTOR_WASHOUT_V1.md (committed before this ran, including
the implementation notes at its end).

    cd strategies
    python backtests/studies/sector_washout_v1.py --stage discovery
    (commit backtests/sector_washout_v1_discovery.json)
    python backtests/studies/sector_washout_v1.py --stage holdout

The discovery stage reads no entry after 2018-12-31. The hold-out stage takes
the carried list from the discovery file, checks its hash and grades only it.
Reads the `rotation_pit_v1` research cache, SPY from the golden bar store, the
DoltHub option cache, and sector fund bars from Yahoo (cached under
~/.cache/tradepro/sector_washout_v1).
"""
from __future__ import annotations

import argparse
import bisect
import hashlib
import itertools
import json
import logging
import math
import subprocess
import sys
import warnings
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
import rotation_pit_v1 as pit  # noqa: E402
import swing_momentum_regime_pit_v1 as P  # noqa: E402
import swing_rule_tests_v1 as srt  # noqa: E402
import backtests.studies.real_chain_index_spreads_v1 as rci  # noqa: E402
import backtests.studies.regime_conditioning_v1 as rc  # noqa: E402
import backtests.studies.regime_regrade_v1 as rr  # noqa: E402
from tradepro_strategies import ivhv_index_spreads as V  # noqa: E402
from tradepro_strategies.sector_rs import GICS_SECTOR_ETF  # noqa: E402
from tradepro_strategies.signals import mean_reversion as SW  # noqa: E402
from tradepro_strategies.spread_backtest import bs_put, third_friday  # noqa: E402

CACHE = Path.home() / ".cache" / "tradepro" / "sector_washout_v1"
SECTORS = ["XLK", "XLF", "XLE", "XLV", "XLI", "XLY", "XLP", "XLU", "XLB", "XLRE", "XLC", "SMH"]
EXTRA = ["SPY", "QQQ"]
SMH_NAMES = set("NVDA AMD INTC MU AVGO QCOM TXN ADI MCHP NXPI ON AMAT LRCX KLAC TER SWKS QRVO MPWR MRVL".split())
START, DISC_END = pd.Timestamp("2008-01-01"), pd.Timestamp("2018-12-31")
HOLD_FROM, W2_FROM = pd.Timestamp("2019-01-01"), pd.Timestamp("2021-01-01")
COST = srt.COST
STOP = SW.STOP_PCT
MIN_BARS = 210
MIN_PRICED = 5
MIN_TRADES = 60
TOP = 3
N_BONF = 13
VOL_MULT, SKEW_PER_OTM = 1.10, 0.20
PUT_IN, PUT_OUT, SPR_IN, SPR_OUT = 0.02, 0.01, 0.03, 0.015
WING = 0.05
PRIOR = "I1/e1/a1.b0.c1.d0"
VARIANTS = ["I1/e1", "I1/e2", "I1/e3", "I2/sw", "I3/x1", "I3/x2", "I3/x3", "I4/x1", "I4/x2", "I4/x3"]
NONE, UNFINISHED = -1, -2


# ── data ────────────────────────────────────────────────────────────────

def load_funds(refresh=False) -> tuple[dict[str, pd.DataFrame], dict]:
    f, fs = CACHE / "funds.parquet", CACHE / "splits.json"
    if refresh or not f.exists():
        import yfinance as yf
        warnings.filterwarnings("ignore")
        logging.disable(logging.CRITICAL)
        CACHE.mkdir(parents=True, exist_ok=True)
        syms = SECTORS + EXTRA
        d = yf.download(syms, start="2006-01-01", auto_adjust=False, progress=False, group_by="ticker")
        frames, splits = [], {}
        for s in syms:
            x = d[s].dropna(subset=["Close"])[["Open", "High", "Low", "Close"]].copy()
            x["sym"] = s
            frames.append(x)
            sp = yf.Ticker(s).splits
            splits[s] = {str(k)[:10]: float(v) for k, v in sp.items()}
        logging.disable(logging.NOTSET)
        a = pd.concat(frames)
        a.index.name = "date"
        a.reset_index().to_parquet(f)
        fs.write_text(json.dumps(splits))
    b = pd.read_parquet(f)
    b["date"] = pd.to_datetime(b["date"]).dt.tz_localize(None)
    return {s: g.set_index("date").sort_index() for s, g in b.groupby("sym")}, json.loads(fs.read_text())


def sma(c, n):
    out = np.full(len(c), np.nan)
    ok = np.isfinite(c)
    if ok.sum() >= n:
        v = c[ok]
        cs = np.cumsum(np.insert(v, 0, 0.0))
        r = np.full(len(v), np.nan)
        r[n - 1:] = (cs[n:] - cs[:-n]) / n
        out[ok] = r
    return out


class World:
    """Everything a configuration needs, on one calendar."""

    def __init__(self, p0: pd.Timestamp, p1: pd.Timestamp):
        self.p0, self.p1 = p0, p1
        funds, self.splits = load_funds()
        pit_names, _c0, spy_pit, sectors, _earn, self.cov, _reused = srt.load_real()
        last = min(spy_pit.index[-1], p1)
        cal = funds["XLK"].index
        self.cal = cal[cal <= last]
        n = len(self.cal)
        self.calv = self.cal.to_numpy()
        self.period = (self.calv >= p0.to_datetime64()) & (self.calv <= p1.to_datetime64())
        self.walk = (self.calv >= START.to_datetime64()) & (self.calv <= p1.to_datetime64())
        self.years = self.cal.year.to_numpy()
        self.months = self.years * 12 + self.cal.month.to_numpy()
        self.c = {s: funds[s]["Close"].reindex(self.cal).to_numpy(float) for s in SECTORS + EXTRA}
        self.fund_ok = {s: np.cumsum(np.isfinite(self.c[s])) >= MIN_BARS for s in SECTORS + EXTRA}

        # market regime (SPY from the golden bar store, as PR #634)
        spy = rc._load_many(["SPY"], "golden bar store")["SPY"]
        reg, sd = rc.build_regimes(spy), spy[4]
        sc = pd.Series(np.asarray(spy[0], float), index=pd.to_datetime(sd))
        sc = sc[~sc.index.duplicated()]
        scv, m200v = sc.reindex(self.cal).to_numpy(float), sc.rolling(200).mean().reindex(self.cal).to_numpy(float)
        gate = np.zeros(n, bool)
        for i, d in enumerate(self.cal):
            k = bisect.bisect_left(sd, str(d)[:10]) - 1
            lab = reg.get(sd[k]) if k >= 0 else None
            gate[i] = bool(lab and lab[1] == "trend" and lab[0] in ("med", "high"))
        self.spy_close, self.spy_ma200 = scv, m200v   # as above: kept for the replay check
        with np.errstate(invalid="ignore"):
            self.D = [np.ones(n, bool), gate, scv < m200v, scv > m200v]

        self._members(pit_names, sectors)
        self.A, self.B, self.C, self.out, self.up = {}, {}, {}, {}, {}
        for s in SECTORS:
            c = self.c[s]
            m50, m200 = sma(c, 50), sma(c, 200)
            with np.errstate(invalid="ignore"):
                r10 = np.full(n, np.nan)
                r10[10:] = c[10:] / c[:-10] - 1
                self.A[s] = [np.ones(n, bool), c < m50, (c < m50) & (c > m200), c < m200]
                self.B[s] = [np.ones(n, bool), r10 <= -0.03, r10 <= -0.05, r10 <= -0.08]
                enough = self.n_priced[s] >= MIN_PRICED
                share = np.where(enough, self.n_sig[s] / np.maximum(self.n_priced[s], 1), 0.0)
                self.C[s] = [np.ones(n, bool), share >= 0.10, share >= 0.20, enough & (self.n_sig[s] >= 3)]
            self.up[s] = (c > m200, c < m200)
            o = {}
            for mode, hold in (("e1", None), ("e2", 10), ("e3", 20)):
                o[f"I1/{mode}"] = i1_outcomes(c, sma(c, SW.BB_WINDOW), mode, hold)
            o["I2/sw"] = self.baskets[s]
            o.update(option_outcomes(c, self.cal, self.period))
            self.out[s] = o
        self._fwd = {}

    def _members(self, pit_names, sectors):
        n = len(self.cal)
        pos = {d: i for i, d in enumerate(self.calv)}
        self.n_priced = {s: np.zeros(n) for s in SECTORS}
        self.n_sig = {s: np.zeros(n) for s in SECTORS}
        recs = {s: {} for s in SECTORS}
        vols = pd.read_parquet(pit.CACHE / "bars.parquet", columns=["date", "sym", "Volume"])
        vols = {s: g.set_index("date")["Volume"].sort_index() for s, g in vols.groupby("sym")}
        p0, p1 = self.p0.to_datetime64(), self.p1.to_datetime64()
        self.member_counts = {"names": 0, "signals_in_period": 0}
        for nm in pit_names:
            fund = GICS_SECTOR_ETF.get(str(sectors.get(nm.sym, "")).strip().lower())
            secs = ([fund] if fund in SECTORS else []) + (["SMH"] if nm.sym in SMH_NAMES else [])
            if not secs:
                continue
            self.member_counts["names"] += 1
            c, dates = nm.c, nm.dates
            ci = np.array([pos.get(d, -1) for d in dates])
            idx = np.arange(len(c))
            priced = nm.member & (idx >= MIN_BARS) & (ci >= 0)
            cl = c.tolist()
            sig = np.zeros(len(c), bool)
            for i in np.flatnonzero(P.pre_swing(c) & priced):
                sig[i] = SW.entry_signal(cl, int(i))
            for s in secs:
                np.add.at(self.n_priced[s], ci[priced], 1)
                np.add.at(self.n_sig[s], ci[sig], 1)
            inp = (dates >= p0) & (dates <= p1)
            with np.errstate(invalid="ignore"):
                base = nm.member & (c > P.roll(c, 200)) & (idx >= MIN_BARS) & inp & ~sig
            vol = vols[nm.sym].reindex(pd.DatetimeIndex(dates)).to_numpy(float)
            ctrl = {}
            for i in np.flatnonzero(sig & inp):
                i = int(i)
                px, x = cl[i], None
                for j in range(i + 1, len(cl)):
                    done, _why = SW.exit_decision(cl, j, fill_price=px, bars_held=j - i)
                    if done:
                        x = j
                        break
                self.member_counts["signals_in_period"] += 1
                rec = {"dv": float(np.nan_to_num(np.nanmedian((c * vol)[max(0, i - 59):i + 1]))), "sym": nm.sym}
                if x is None or ci[x] < 0:
                    rec["exit"] = UNFINISHED
                else:
                    k = x - i
                    if k not in ctrl:
                        f = c[k:] / c[:-k] - 1
                        m = base[:-k] & np.isfinite(f) & (np.abs(f) < 1.05)
                        ctrl[k] = float(f[m].mean()) if m.any() else float("nan")
                    ret = cl[x] / px - 1 - 2 * COST
                    rec.update(exit=int(ci[x]), ret=100 * ret, excess=100 * (ret - ctrl[k]))
                for s in secs:
                    recs[s].setdefault(int(ci[i]), []).append(rec)
        self.recs = recs      # kept for SECTOR_WASHOUT_FORWARD_V1's replay check; nothing here reads it
        self.baskets = {}
        for s in SECTORS:
            ret, exc, worst = (np.full(n, np.nan) for _ in range(3))
            ex = np.full(n, NONE)
            for t, rs in recs[s].items():
                rs = sorted(rs, key=lambda r: -r["dv"])[:5]
                if any(r["exit"] == UNFINISHED for r in rs):
                    ex[t] = UNFINISHED
                    continue
                if any(not math.isfinite(r["excess"]) for r in rs):
                    continue
                ret[t], exc[t] = np.mean([r["ret"] for r in rs]), np.mean([r["excess"] for r in rs])
                worst[t], ex[t] = min(r["ret"] for r in rs), max(r["exit"] for r in rs)
            self.baskets[s] = {"ret": ret, "exit": ex, "excess": exc, "worst": worst}

    def fwd(self, s, k):
        key = (s, k)
        if key not in self._fwd:
            c = self.c[s]
            f = np.full(len(c), np.nan)
            f[:-k] = c[k:] / c[:-k] - 1
            ok = np.isfinite(f) & self.fund_ok[s] & self.period
            tot = {}
            for name, m in (("any", ok), ("up", ok & self.up[s][0]), ("down", ok & self.up[s][1])):
                tot[name] = (float(f[m].sum()), int(m.sum()), m)
            self._fwd[key] = (f, tot)
        return self._fwd[key]


def i1_outcomes(c, mean20, mode, hold):
    n = len(c)
    ret, ex = np.full(n, np.nan), np.full(n, NONE)
    for t in range(n):
        px = c[t]
        if not px > 0:
            continue
        stop, x = px * (1 - STOP), UNFINISHED
        lim = n if hold is None else min(n, t + hold + 1)
        for j in range(t + 1, lim):
            if c[j] <= stop or (hold is None and c[j] >= mean20[j]) or (hold is not None and j - t >= hold):
                x = j
                break
        ex[t] = x
        if x >= 0:
            ret[t] = 100 * (c[x] / px - 1 - 2 * COST)
    return {"ret": ret, "exit": ex}


# ── modelled options ────────────────────────────────────────────────────

def _ncdf(x):
    return 0.5 * (1 + np.vectorize(math.erf)(x / math.sqrt(2)))


def atm_vol(c):
    r = pd.Series(c).pct_change()
    return (VOL_MULT * r.rolling(20).std(ddof=0) * math.sqrt(252)).to_numpy()


def vol_at(atm, S, K):
    return atm + SKEW_PER_OTM * np.maximum(1 - K / S, 0.0)


def expiry_for(d: pd.Timestamp):
    e0 = d.date()
    for k in range(0, 4):
        y, m = e0.year + (e0.month - 1 + k) // 12, (e0.month - 1 + k) % 12 + 1
        e = third_friday(y, m)
        if 25 <= (e - e0).days <= 50:
            return e
    return None


def strike_for_delta(S, T, atm, target=0.25):
    lo, hi = 0.4 * S, S.copy()
    for _ in range(50):
        K = 0.5 * (lo + hi)
        sg = vol_at(atm, S, K)
        d1 = (np.log(S / K) + (V.R + 0.5 * sg ** 2) * T) / (sg * np.sqrt(T))
        big = _ncdf(-d1) > target
        hi, lo = np.where(big, K, hi), np.where(big, lo, K)
    return 0.5 * (lo + hi)


def model_entry(c, cal):
    """Per day: expiry index, days to expiry, short strike, model put and spread value."""
    n = len(c)
    atm = atm_vol(c)
    e_idx, dte = np.full(n, NONE), np.full(n, np.nan)
    calv, last = cal.to_numpy(), cal[-1].date()
    for t in range(n):
        if not (np.isfinite(c[t]) and np.isfinite(atm[t]) and atm[t] > 0):
            continue
        e = expiry_for(cal[t])
        if e is None:
            continue
        dte[t] = (e - cal[t].date()).days
        e_idx[t] = UNFINISHED if e > last else int(np.searchsorted(calv, np.datetime64(e), side="right")) - 1
    ok = np.isfinite(dte)
    K1, put, spr = (np.full(n, np.nan) for _ in range(3))
    if ok.any():
        S, T, a = c[ok], dte[ok] / 365.0, atm[ok]
        k1 = strike_for_delta(S, T, a)
        k2 = k1 - WING * S
        p1 = bs_put(S, k1, T, vol_at(a, S, k1), V.R)
        K1[ok], put[ok], spr[ok] = k1, p1, p1 - bs_put(S, k2, T, vol_at(a, S, k2), V.R)
    return {"atm": atm, "e_idx": e_idx, "dte": dte, "K1": K1, "put": put, "spr": spr}


def option_outcomes(c, cal, period):
    n = len(c)
    m = model_entry(c, cal)
    K1, K2w = m["K1"], WING * c
    K2 = K1 - K2w
    cr = {"I3": m["put"] * (1 - PUT_IN), "I4": m["spr"] - SPR_IN * K2w}
    cap = {"I3": K1, "I4": K2w - cr["I4"]}
    live = np.isfinite(K1) & (m["e_idx"] >= 0)
    late = np.isfinite(K1) & (m["e_idx"] == UNFINISHED)
    okc = {i: cr[i] > 0 for i in ("I3", "I4")}
    out = {}
    state = {f"{i}/{x}": {"cost": np.full(n, np.nan), "exit": np.where(late & okc[i], UNFINISHED, NONE)}
             for i in ("I3", "I4") for x in ("x1", "x2", "x3")}
    days = np.array([d.toordinal() for d in cal.date])
    exp_ord = days + np.nan_to_num(m["dte"]).astype(int)
    T_idx = np.flatnonzero(live)
    for j in range(1, 40):
        t = T_idx[T_idx + j < n]
        t = t[t + j <= m["e_idx"][t]]
        if not len(t):
            break
        u = t + j
        at_exp = u == m["e_idx"][t]
        S = c[u]
        Tj = np.maximum(exp_ord[t] - days[u], 0) / 365.0
        a = m["atm"][u]
        a = np.where(np.isfinite(a) & (a > 0), a, m["atm"][t])
        p1 = np.where(at_exp, np.maximum(K1[t] - S, 0), bs_put(S, K1[t], Tj, vol_at(a, S, K1[t]), V.R))
        p2 = np.where(at_exp, np.maximum(K2[t] - S, 0), bs_put(S, K2[t], Tj, vol_at(a, S, K2[t]), V.R))
        val = {"I3": np.where(at_exp, p1, p1 * (1 + PUT_OUT)), "I4": np.where(at_exp, p1 - p2, (p1 - p2) + SPR_OUT * K2w[t])}
        for inst in ("I3", "I4"):
            for x in ("x1", "x2", "x3"):
                st = state[f"{inst}/{x}"]
                open_ = (st["exit"][t] == NONE) & okc[inst][t]
                hit = at_exp | ((x == "x2") & (val[inst] <= 0.5 * cr[inst][t])) | ((x == "x3") & (val[inst] >= 3 * cr[inst][t]))
                done = open_ & hit
                st["cost"][t[done]] = val[inst][done]
                st["exit"][t[done]] = u[done]
    for key, st in state.items():
        inst = key[:2]
        pnl = 100 * (cr[inst] - st["cost"]) / cap[inst]
        ex = st["exit"].copy()
        pnl[ex < 0] = np.nan
        null = float(np.nanmean(pnl[period])) if np.isfinite(pnl[period]).any() else float("nan")
        out[key] = {"ret": pnl, "exit": ex, "excess": pnl - null, "null": null}
    out["_model"] = m
    return out


# ── the grid ────────────────────────────────────────────────────────────

def triggers():
    for a, b, c, d in itertools.product(range(4), repeat=4):
        if a or b or c:
            yield a, b, c, d


def cid(variant, trig):
    return f"{variant}/a{trig[0]}.b{trig[1]}.c{trig[2]}.d{trig[3]}"


def parse(c: str):
    inst, x, t = c.split("/")
    return f"{inst}/{x}", tuple(int(p[1]) for p in t.split("."))


def walk(mask, ex):
    out, free, unfinished = [], 0, 0
    for t in np.flatnonzero(mask):
        if t < free:
            continue
        x = ex[t]
        if x == NONE:
            continue
        if x == UNFINISHED:
            unfinished += 1
            break
        out.append(int(t))
        free = int(x) + 1
    return out, unfinished


def run_config(w: World, variant: str, trig) -> pd.DataFrame:
    a, b, c, d = trig
    rows, unfinished = [], 0
    state = "up" if a == 2 else ("down" if a == 3 else "any")
    for s in SECTORS:
        o = w.out[s][variant]
        mask = w.A[s][a] & w.B[s][b] & w.C[s][c] & w.D[d] & w.fund_ok[s] & w.walk
        ts, u = walk(mask, o["exit"])
        unfinished += u
        ts = [t for t in ts if w.period[t]]
        if not ts:
            continue
        ts = np.array(ts)
        ret = o["ret"][ts]
        if variant.startswith("I1"):
            hold = o["exit"][ts] - ts
            exc = np.empty(len(ts))
            for k in np.unique(hold):
                f, tot = w.fwd(s, int(k))
                sm, cnt, m = tot[state]
                mine = ts[m[ts]]
                denom = cnt - len(mine)
                ctrl = (sm - float(f[mine].sum())) / denom if denom > 0 else float("nan")
                exc[hold == k] = ret[hold == k] - 100 * ctrl
        else:
            exc = o["excess"][ts]
        df = pd.DataFrame({"sector": s, "t": ts, "ret": ret, "excess": exc})
        if variant == "I2/sw":
            df["worst_member"] = o["worst"][ts]
        rows.append(df)
    t = pd.concat(rows, ignore_index=True) if rows else pd.DataFrame(columns=["sector", "t", "ret", "excess"])
    t = t[np.isfinite(t.excess.to_numpy(float))].copy() if len(t) else t
    t.attrs["unfinished"] = unfinished
    return t


def clustered_t(t: pd.DataFrame, col="excess"):
    if len(t) < 3:
        return None
    m = t.groupby("t")[col].mean().to_numpy()
    sd = m.std(ddof=1) if len(m) > 2 else 0.0
    return float(m.mean() / (sd / math.sqrt(len(m)))) if sd > 0 else None


def monthly_t(w: World, t: pd.DataFrame, col="excess"):
    if len(t) < 3:
        return None
    m = t.groupby(w.months[t.t.to_numpy()])[col].mean().to_numpy()
    sd = m.std(ddof=1) if len(m) > 2 else 0.0
    return float(m.mean() / (sd / math.sqrt(len(m)))) if sd > 0 else None


def tstat(w, variant, t):
    return clustered_t(t) if variant[:2] in ("I1", "I2") else monthly_t(w, t)


def year_share(w, t):
    tot = float(t.excess.sum())
    if not len(t) or tot <= 0:
        return None
    by = t.groupby(w.years[t.t.to_numpy()]).excess.sum()
    return {int(y): round(100 * float(v) / tot, 1) for y, v in by.items()}


def stat(w, variant, t) -> dict:
    if not len(t):
        return {"n": 0}
    ts, ys = tstat(w, variant, t), year_share(w, t)
    return {"n": int(len(t)), "mean_pct": round(float(t.ret.mean()), 3), "excess_pct": round(float(t.excess.mean()), 3),
            "t": None if ts is None else round(ts, 2), "win_pct": round(100 * float((t.ret > 0).mean()), 1),
            "worst_pct": round(float(t.ret.min()), 1), "largest_year_share_pct": None if ys is None else max(ys.values())}


def self_check(w: World):
    """The fast t matches the two house functions it stands in for."""
    t = run_config(w, "I1/e1", (1, 0, 0, 0))
    a = rr.clustered_t([{"date": int(x), "excess": float(v)} for x, v in zip(t.t, t.excess)], "excess")
    assert abs(a - clustered_t(t)) < 1e-9, (a, clustered_t(t))
    t = run_config(w, "I3/x1", (1, 0, 0, 0))
    b = rci.month_t(pd.DataFrame({"date": w.cal[t.t.to_numpy()], "excess": t.excess.to_numpy() / 100}), "excess")
    assert abs(b - round(monthly_t(w, t), 2)) < 0.011, (b, monthly_t(w, t))


def sha(defs: list[str]) -> str:
    return hashlib.sha256(json.dumps(sorted(defs)).encode()).hexdigest()


def git_sha():
    return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout.strip()


def heat(w: World) -> dict:
    out = {"A_x_B (c0, d0)": {}, "A_x_C (b0, d0)": {}}
    for a in range(4):
        for k in range(4):
            if a or k:
                out["A_x_B (c0, d0)"][f"a{a}.b{k}"] = stat(w, "I1/e1", run_config(w, "I1/e1", (a, k, 0, 0)))
                out["A_x_C (b0, d0)"][f"a{a}.c{k}"] = stat(w, "I1/e1", run_config(w, "I1/e1", (a, 0, k, 0)))
    return out


def context(w: World) -> dict:
    return {"gates": "strategies/SECTOR_WASHOUT_V1.md", "git_sha": git_sha(),
            "period": [str(w.p0.date()), str(w.cal[-1].date())], "sessions_in_period": int(w.period.sum()),
            "live_swing_constants": {"SIGMA": SW.SIGMA, "BB_WINDOW": SW.BB_WINDOW, "TREND_WINDOW": SW.TREND_WINDOW,
                                     "STOP_PCT": SW.STOP_PCT, "MAX_HOLD": SW.MAX_HOLD},
            "cost_per_side": COST, "membership_pin": pit.PIN, "members": w.member_counts,
            "fund_first_session_able_to_trigger": {s: (str(w.cal[int(np.argmax(w.fund_ok[s]))].date()) if w.fund_ok[s].any() else None) for s in SECTORS},
            "real_option_chains_held": sorted(p.stem for p in rci.CACHE.glob("*.jsonl") if p.stem in SECTORS + EXTRA + ["DIA"]),
            "null_pnl_pct_of_capital": {s: {v: round(w.out[s][v]["null"], 3) for v in VARIANTS if v[:2] in ("I3", "I4")} for s in SECTORS}}


# ── stage 1: discovery ──────────────────────────────────────────────────

def discovery() -> int:
    w = World(START, DISC_END)
    assert w.cal[-1] <= DISC_END
    self_check(w)
    table, seen, dupes = [], {}, 0
    for variant in VARIANTS:
        for trig in triggers():
            t = run_config(w, variant, trig)
            row = {"id": cid(variant, trig), "family": variant[:2], **stat(w, variant, t)}
            key = (variant, hashlib.md5(repr(list(zip(t.sector, t.t.astype(int)))).encode()).hexdigest())
            if key in seen:
                row["same_trades_as"] = seen[key]
                dupes += 1
            else:
                seen[key] = row["id"]
            table.append(row)
    table.sort(key=lambda r: (r["family"], -(r.get("t") if r.get("t") is not None else -1e9)))
    carried, per_family = [], {}
    for fam in ("I1", "I2", "I3", "I4"):
        elig = [r for r in table if r["family"] == fam and r["n"] >= MIN_TRADES and r.get("t") is not None and "same_trades_as" not in r]
        per_family[fam] = {"configurations": sum(r["family"] == fam for r in table), "with_60_trades": sum(r["family"] == fam and r["n"] >= MIN_TRADES for r in table),
                           "eligible_after_duplicates": len(elig), "t_at_or_above_2": sum(r["t"] >= 2 for r in elig)}
        carried += [r["id"] for r in elig[:TOP]]
    if PRIOR not in carried:
        carried.append(PRIOR)
    by_id = {r["id"]: r for r in table}
    tested = [r for r in table if r["n"] >= MIN_TRADES and r.get("t") is not None]
    out = {**context(w), "stage": "discovery", "configurations": len(table), "duplicate_trade_lists": dupes,
           "tested_with_60_trades": len(tested), "t_at_or_above_2": sum(r["t"] >= 2 for r in tested),
           "expected_by_chance_at_2_3pct": round(0.023 * len(tested), 1), "per_family": per_family,
           "carried": [{"id": c, "prior_P_star": c == PRIOR, "discovery": by_id[c]} for c in carried],
           "carried_sha256": sha(carried), "heat_maps_I1_e1": heat(w), "table": table}
    p = ROOT / "backtests" / "sector_washout_v1_discovery.json"
    p.write_text(json.dumps(out, indent=1))
    print(json.dumps({k: out[k] for k in ("configurations", "duplicate_trade_lists", "tested_with_60_trades", "t_at_or_above_2",
                                          "expected_by_chance_at_2_3pct", "per_family", "carried")}, indent=1))
    print("carried sha256:", out["carried_sha256"])
    print("wrote", p)
    return 0


# ── stage 2: hold-out ───────────────────────────────────────────────────

def raw_close(w: World, sym: str) -> pd.Series:
    c = pd.Series(w.c[sym], index=w.cal)
    f = pd.Series(1.0, index=w.cal)
    for d, r in w.splits.get(sym, {}).items():
        f[f.index < pd.Timestamp(d)] *= r
    return c * f


class Chain:
    def __init__(self, w: World, sym: str):
        q = rci.load_quotes(sym)
        q = q[(q.right == "Put") & q.bid.notna() & q.ask.notna()]
        self.by = {d: g for d, g in q.groupby("date")}
        self.days = sorted(self.by)
        self.raw = raw_close(w, sym)
        self.split_days = [pd.Timestamp(d) for d in w.splits.get(sym, {})]

    def entry(self, d: pd.Timestamp):
        g = self.by.get(d)
        e3 = expiry_for(d)
        if g is None or e3 is None or d not in self.raw.index or not np.isfinite(self.raw[d]):
            return None
        ex = [e for e in g.expiry.unique() if abs((pd.Timestamp(e).date() - e3).days) <= 1]
        if not ex:
            return None
        e = pd.Timestamp(ex[0])
        if e > self.raw.index[-1] or any(d < s <= e for s in self.split_days):
            return None
        S = float(self.raw[d])
        x = g[g.expiry == e]
        s = x[(x.bid > 0) & (x.ask >= x.bid) & x.delta.abs().between(0.18, 0.32)]
        if not len(s):
            return None
        sh = s.iloc[(s.delta.abs() - 0.25).abs().argsort()[:1]].iloc[0]
        gap = sh.strike - x.strike
        lg = x[(x.ask > 0) & (gap >= 0.03 * S) & (gap <= 0.07 * S)]
        lg = lg.iloc[(lg.strike - (sh.strike - WING * S)).abs().argsort()[:1]].iloc[0] if len(lg) else None
        return {"d": d, "e": e, "S": S, "sh": sh, "lg": lg}

    def trade(self, d, inst, x):
        en = self.entry(d)
        if en is None or (inst == "I4" and en["lg"] is None):
            return None
        sh, lg, e = en["sh"], en["lg"], en["e"]
        q = lambda r, side: (r.bid + r.ask) / 2 + side * 0.25 * (r.ask - r.bid)  # noqa: E731
        if inst == "I3":
            credit, full, cap, cap_full = q(sh, -1), sh.bid, sh.strike, sh.strike
        else:
            credit, full = q(sh, -1) - q(lg, +1), sh.bid - lg.ask
            width = sh.strike - lg.strike
            cap, cap_full = width - credit, width - full
        if credit <= 0:
            return None
        j = int(self.raw.index.searchsorted(e, side="right")) - 1
        ST = float(self.raw.iloc[j])
        settle = max(sh.strike - ST, 0.0) - (max(lg.strike - ST, 0.0) if inst == "I4" else 0.0)
        cost = settle
        if x != "x1":
            for d2 in self.days[bisect.bisect_right(self.days, d):]:
                if d2 >= e:
                    break
                g = self.by[d2]
                g = g[g.expiry == e]
                a = g[g.strike == sh.strike]
                if not len(a):
                    continue
                v = q(a.iloc[0], +1)
                if inst == "I4":
                    b = g[g.strike == lg.strike]
                    if not len(b):
                        continue
                    v -= q(b.iloc[0], -1)
                if (x == "x2" and v <= 0.5 * credit) or (x == "x3" and v >= 3 * credit):
                    cost = v
                    break
        return {"pnl": 100 * (credit - cost) / cap, "pnl_x1_full_bid_ask": 100 * (full - settle) / cap_full if full > 0 and cap_full > 0 else None,
                "credit_pct_of_strike": 100 * credit / sh.strike, "iv": float(sh.iv), "strike_over_spot": float(sh.strike / en["S"])}


def real_chain(w: World, variant: str, t: pd.DataFrame) -> dict:
    inst, x = variant.split("/")
    ch = Chain(w, "XLK")
    days = [d for d in ch.days if d >= HOLD_FROM and d <= w.cal[-1]]
    null = [r["pnl"] for r in (ch.trade(d, inst, x) for d in days) if r]
    mine = t[t.sector == "XLK"]
    got, model = [], []
    for ti, mret in zip(mine.t, mine.ret):
        r = ch.trade(w.cal[int(ti)], inst, x)
        if r:
            got.append(r)
            model.append(float(mret))
    out = {"fund": "XLK", "trigger_entries_in_hold_out": int(len(mine)), "priced_on_the_real_chain": len(got),
           "any_snapshot_day": {"n": len(null), "mean_pnl_pct": round(float(np.mean(null)), 3) if null else None}}
    if got:
        pnl = [r["pnl"] for r in got]
        fb = [r["pnl_x1_full_bid_ask"] for r in got if r["pnl_x1_full_bid_ask"] is not None]
        out["trigger"] = {"mean_pnl_pct": round(float(np.mean(pnl)), 3), "win_pct": round(100 * float(np.mean([p > 0 for p in pnl])), 1),
                          "worst_pct": round(min(pnl), 1), "vs_any_snapshot_day_pts": round(float(np.mean(pnl) - np.mean(null)), 3),
                          "held_to_expiry_at_full_bid_ask_mean_pct": round(float(np.mean(fb)), 3) if fb else None,
                          "modelled_same_entries_mean_pct": round(float(np.mean(model)), 3)}
    return out


def calibration(w: World) -> dict:
    out = {}
    for sym in ("XLK", "SPY", "QQQ"):
        ch = Chain(w, sym)
        m = model_entry(w.c[sym], w.cal)
        raw = ch.raw
        rows = []
        for d in ch.days:
            if d < HOLD_FROM or d > w.cal[-1] or d not in raw.index:
                continue
            en = ch.entry(d)
            i = int(w.cal.get_loc(d))
            if en is None or not np.isfinite(m["K1"][i]):
                continue
            sh = en["sh"]
            rows.append((100 * (sh.bid + sh.ask) / 2 / sh.strike, 100 * m["put"][i] / m["K1"][i], float(sh.iv),
                         float(vol_at(m["atm"][i], w.c[sym][i], m["K1"][i])), 100 * (sh.ask - sh.bid) / max((sh.bid + sh.ask) / 2, 1e-9),
                         sh.strike / en["S"], m["K1"][i] / w.c[sym][i]))
        a = np.array(rows)
        if len(a):
            out[sym] = {"snapshot_days": int(len(a)), "real_mid_premium_pct_of_strike": round(float(a[:, 0].mean()), 3),
                        "model_premium_pct_of_strike": round(float(a[:, 1].mean()), 3),
                        "model_over_real": round(float(a[:, 1].mean() / a[:, 0].mean()), 2),
                        "real_implied_vol_at_short_strike": round(float(np.nanmean(a[:, 2])), 3), "model_vol_at_short_strike": round(float(a[:, 3].mean()), 3),
                        "real_bid_ask_pct_of_mid": round(float(np.median(a[:, 4])), 1),
                        "real_strike_over_spot": round(float(a[:, 5].mean()), 3), "model_strike_over_spot": round(float(a[:, 6].mean()), 3)}
    return out


def grade(w: World, c: str, disc: dict) -> dict:
    variant, trig = parse(c)
    fam = variant[:2]
    t = run_config(w, variant, trig)
    s_all = stat(w, variant, t)
    late = t[w.calv[t.t.to_numpy(int)] >= W2_FROM.to_datetime64()] if len(t) else t
    s_late = stat(w, variant, late)
    mean, ts = s_all.get("excess_pct"), s_all.get("t")
    dmean = disc.get("excess_pct")
    ratio = (mean / dmean) if (mean is not None and dmean) else None
    ys = year_share(w, t) if len(t) else None
    by_sec = t.groupby("sector").excess.agg(["size", "mean", "sum"]) if len(t) else pd.DataFrame()
    best = by_sec["sum"].idxmax() if len(by_sec) else None
    wo = float(t[t.sector != best].excess.mean()) if best is not None and (t.sector != best).any() else None
    if fam == "I1":
        worst, w5 = s_all.get("worst_pct"), (s_all.get("worst_pct") is not None and s_all["worst_pct"] >= -20)
    elif fam == "I2":
        worst = round(float(t.worst_member.min()), 1) if len(t) else None
        w5 = worst is not None and worst >= -25
    elif fam == "I3":
        worst, w5 = s_all.get("worst_pct"), (s_all.get("worst_pct") is not None and s_all["worst_pct"] >= -10)
    else:
        worst, w5 = s_all.get("worst_pct"), bool(len(t))
    p = (0.5 * math.erfc(ts / math.sqrt(2))) if ts is not None else None
    g = {
        "W1": {"pass": bool(mean is not None and ts is not None and mean >= 0.5 and ts >= 2.0), "mean_pts": mean, "t": ts, "n": s_all["n"]},
        "W2": {"pass": bool(s_late.get("excess_pct") is not None and s_late.get("t") is not None and s_late["excess_pct"] > 0 and s_late["t"] >= 1.5),
               "mean_pts": s_late.get("excess_pct"), "t": s_late.get("t"), "n": s_late["n"]},
        "W3": {"pass": bool(ratio is not None and ratio > 0 and 1 / 3 <= ratio <= 3), "discovery_pts": dmean, "hold_out_pts": mean,
               "ratio": None if ratio is None else round(ratio, 2)},
        "W4": {"pass": bool(ys is not None and max(ys.values()) <= 40 and wo is not None and wo > 0), "year_share_pct": ys,
               "best_sector": best, "mean_pts_without_it": None if wo is None else round(wo, 3)},
        "W5": {"pass": bool(w5), "worst_pct": worst,
               "limit_pct": {"I1": -20, "I2": -25, "I3": -10, "I4": None}[fam],
               "note": {"I1": "lowest trade return", "I2": "lowest single member return", "I3": "P&L as % of strike; -10% of strike = 1.5% of the account at 15% notional",
                        "I4": "passes by construction: a spread's maximum loss is sized at 1.25% of the account"}[fam]},
        "W6": {"pass": bool(p is not None and p <= 0.05 / N_BONF), "p_one_sided": None if p is None else float(f"{p:.3g}"), "bar": round(0.05 / N_BONF, 5)},
    }
    out = {"id": c, "prior_P_star": c == PRIOR, "verdict": "PASS" if all(v["pass"] for v in g.values()) else "FAIL",
           "gates_passed": sum(v["pass"] for v in g.values()), "discovery": disc, "hold_out": s_all, "from_2021": s_late, "gates": g,
           "unfinished_at_last_bar": int(t.attrs.get("unfinished", 0)),
           "by_sector": {s: {"n": int(r["size"]), "mean_pts": round(float(r["mean"]), 3), "sum_pts": round(float(r["sum"]), 1)} for s, r in by_sec.iterrows()},
           "share_of_triggers_in_SMH_or_XLK_pct": round(100 * float(t.sector.isin(["SMH", "XLK"]).mean()), 1) if len(t) else None}
    if fam in ("I3", "I4"):
        out["modelled"] = True
        out["real_chain_XLK"] = real_chain(w, variant, t)
    return out


def holdout() -> int:
    p = ROOT / "backtests" / "sector_washout_v1_discovery.json"
    disc = json.loads(p.read_text())
    ids = [c["id"] for c in disc["carried"]]
    assert sha(ids) == disc["carried_sha256"], "the carried list does not match its recorded hash"
    w = World(HOLD_FROM, pd.Timestamp("2100-01-01"))
    graded = [grade(w, c["id"], c["discovery"]) for c in disc["carried"]]
    out = {**context(w), "stage": "hold-out", "carried_sha256": disc["carried_sha256"], "discovery_git_sha": disc["git_sha"],
           "unpriced_member_pct_by_year": w.cov, "any_pass": any(g["verdict"] == "PASS" for g in graded),
           "graded": graded, "heat_maps_I1_e1": heat(w), "option_model_calibration": calibration(w)}
    q = ROOT / "backtests" / "sector_washout_v1_holdout.json"
    q.write_text(json.dumps(out, indent=1, default=str))
    for g in graded:
        print(g["id"], g["verdict"], g["gates_passed"], "of 6 |", {k: v["pass"] for k, v in g["gates"].items()},
              "| hold-out", g["hold_out"].get("excess_pct"), "t", g["hold_out"].get("t"), "n", g["hold_out"]["n"])
    print("carried sha256:", disc["carried_sha256"])
    print("wrote", q)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", choices=("discovery", "holdout"), required=True)
    a = ap.parse_args(argv)
    return discovery() if a.stage == "discovery" else holdout()


if __name__ == "__main__":
    raise SystemExit(main())
