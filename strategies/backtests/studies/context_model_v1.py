"""CONTEXT_MODEL_V1, stage 1: do index, sector and stock context together rank
dip and pullback entries better than the regime rule alone?

    python backtests/studies/context_model_v1.py build          # desk venv: events × features
    python backtests/studies/context_model_v1.py fit [--write]  # model venv: walk-forward + gates

Spec and gates: strategies/CONTEXT_MODEL_V1.md (sections 1-8 of 19 Dec, section
11 of 20 Dec), committed before any model was fitted. The owner's entries stay
in ~/.cache/tradepro: only counts and averages reach the result file.
"""
from __future__ import annotations

import bisect
import json
import math
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CACHE = Path.home() / ".cache" / "tradepro" / "context_model_v1"
DATA, OWNER = CACHE / "dataset.parquet", CACHE / "owner_rows.parquet"
OUT = ROOT / "backtests" / "context_model_v1_result.json"
PITC = Path.home() / ".cache" / "tradepro" / "rotation_pit_v1"
FUNDS = Path.home() / ".cache" / "tradepro" / "sector_washout_v1" / "funds.parquet"
OVERSEAS = Path.home() / ".cache" / "tradepro" / "overseas_v1" / "_snapshots" / "overseas_daily.parquet"
EARN = Path(os.path.expanduser("~/.tradepro/research/earnings_history.json"))
TRADES = Path(os.path.expanduser("~/.cache/tradepro/owner_history/trades_2026.csv"))

HOLD, COST, SIGMA, MAX_DAY_MOVE, MIN_BARS = 10, 0.0005, 2.25, 0.35, 210
FIRST_OOS, EMBARGO = 2014, 20
GICS = {"information technology": "XLK", "financials": "XLF", "health care": "XLV", "industrials": "XLI",
        "consumer discretionary": "XLY", "consumer staples": "XLP", "utilities": "XLU", "real estate": "XLRE",
        "materials": "XLB", "communication services": "XLC", "energy": "XLE"}
SEMIS = set("NVDA AMD INTC MU AVGO QCOM TXN ADI MCHP NXPI ON AMAT LRCX KLAC TER SWKS QRVO MPWR MRVL".split())
ASIA = {"000660.KS": "ov_skhynix", "005930.KS": "ov_samsung", "2330.TW": "ov_tsmc", "8035.T": "ov_tokyo_electron", "6857.T": "ov_advantest"}
ASML = "ASML.AS"


# ── indicators on wide frames ───────────────────────────────────────────────
def rsi(c, n):
    d = c.diff()
    up, dn = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean(), (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))


def fund_block(f: pd.DataFrame, spy_c: pd.Series, pre: str) -> pd.DataFrame:
    c = f["Close"]
    out = pd.DataFrame(index=c.index)
    for n in (20, 50, 200):
        out[f"{pre}_vs{n}"] = (c / c.rolling(n).mean() - 1) * 100
    out[f"{pre}_ret10"] = (c / c.shift(10) - 1) * 100
    out[f"{pre}_rsi14"] = rsi(c, 14)
    out[f"{pre}_ret5"] = (c / c.shift(5) - 1) * 100
    out[f"{pre}_ret20"] = (c / c.shift(20) - 1) * 100
    out[f"{pre}_rs_spy20"] = out[f"{pre}_ret20"] - (spy_c / spy_c.shift(20) - 1) * 100
    out[f"{pre}_corr_spy60"] = c.pct_change().rolling(60).corr(spy_c.pct_change())
    return out


def build() -> None:
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(HERE))
    import rotation_pit_v1 as pit
    import swing_rule_tests_v1 as srt
    import backtests.studies.regime_conditioning_v1 as rc
    from tradepro_strategies.universe import universe_symbols

    names, _c0, spy_pit, sectors, _e, cov, reused = srt.load_real()
    keep = {n.sym for n in names}
    bars = pd.read_parquet(PITC / "bars.parquet")
    live = {s.upper().replace("-", ".") for s in universe_symbols(strict=False)}
    own = owner_entries()
    bars = bars[bars["sym"].isin(keep | (live & set(bars["sym"])) | set(own["sym"]))]
    cal = pd.DatetimeIndex(spy_pit.index)
    piv = lambda col: bars.pivot_table(index="date", columns="sym", values=col, aggfunc="last").reindex(cal)  # noqa: E731
    C, O, V = piv("Close"), piv("Open"), piv("Volume")
    syms = list(C.columns)
    lists = pit.membership(False)
    M = pit.member_frame(lists, cal, syms).reindex(columns=syms).fillna(False).astype(bool)
    M.loc[:, [s for s in syms if s not in keep]] = False
    nbar = C.notna().cumsum()

    funds = pd.read_parquet(FUNDS)
    F = {s: g.set_index("date").sort_index().reindex(cal) for s, g in funds.groupby("sym")}
    spy = F["SPY"]
    reg = rc.build_regimes((spy["Close"].ffill().tolist(), spy["High"].ffill().tolist(), spy["Low"].ffill().tolist(),
                            spy["Open"].ffill().tolist(), list(cal)))
    ix = pd.DataFrame(index=cal)
    ix["spy_vol"] = pd.Series({d: {"low": 0, "med": 1, "high": 2}[v[0]] for d, v in reg.items()}).reindex(cal)
    ix["spy_trend"] = pd.Series({d: {"range": 0, "neutral": 1, "trend": 2}[v[1]] for d, v in reg.items()}).reindex(cal)
    ix["m0_gate"] = ((ix["spy_trend"] == 2) & (ix["spy_vol"] >= 1)).astype(float).where(ix["spy_vol"].notna())
    for s in ("SPY", "QQQ"):
        b = fund_block(F[s], spy["Close"], s.lower())
        ix = ix.join(b[[f"{s.lower()}_vs20", f"{s.lower()}_vs50", f"{s.lower()}_vs200", f"{s.lower()}_ret10", f"{s.lower()}_rsi14"]])
    ov = pd.read_parquet(OVERSEAS)
    ovc = ov.pivot_table(index="session_date", columns="ticker", values="close", aggfunc="last")
    vix = ovc["^VIX"].reindex(cal).ffill(limit=3)
    ix["vix"], ix["vix_chg20"] = vix, vix - vix.shift(20)
    sma50, sma200, sma20 = C.rolling(50).mean(), C.rolling(200).mean(), C.rolling(20).mean()
    above50 = (C > sma50) & M
    ix["breadth_above50"] = above50.sum(axis=1) / (M & sma50.notna()).sum(axis=1).replace(0, np.nan) * 100
    asia_r = ovc[list(ASIA)].pct_change(fill_method=None) * 100
    ovf = asia_r.rename(columns=ASIA)
    ovf["ov_asia_basket"] = asia_r.mean(axis=1)
    basket_lvl = (1 + asia_r.mean(axis=1).fillna(0) / 100).cumprod()
    ovf["ov_asia_basket_5d"] = (basket_lvl / basket_lvl.shift(5) - 1) * 100
    ovf["ov_asml"] = ovc[ASML].pct_change(fill_method=None) * 100
    ovf = ovf.reindex(cal)

    # stock features
    R = C.pct_change(fill_method=None)
    pc = C.shift(1)
    tr = pd.concat([(C - pc).abs(), (O - pc).abs(), (C - O).abs()]).groupby(level=0).max().reindex(cal)
    atr = tr.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    sd20c = C.rolling(20).std(ddof=0)
    feats = {"rsi2": rsi(C, 2), "rsi14": rsi(C, 14), "dist20_atr": (C - sma20) / atr, "dist50_atr": (C - sma50) / atr,
             "dist200_atr": (C - sma200) / atr, "sd20": R.rolling(20).std() * 100, "atr_pct": atr / C * 100,
             "ret5": (C / C.shift(5) - 1) * 100, "ret20": (C / C.shift(20) - 1) * 100, "gap": (O / pc - 1) * 100,
             "vol_ratio": V / V.rolling(20).mean(),
             "corr_spy60": R.rolling(60).corr(spy["Close"].pct_change()),
             "beta_spy60": R.rolling(60).cov(spy["Close"].pct_change()).div(spy["Close"].pct_change().rolling(60).var(), axis=0)}
    dip_raw = (C < sma20 - SIGMA * sd20c) & (C > sma200) & (nbar >= MIN_BARS)
    pull_raw = ((C / sma50 - 1).abs() <= 0.02) & (sma20 > sma50) & (C > sma200) & (nbar >= MIN_BARS)

    sec_of = {s: GICS.get(str(sectors.get(s, "")).strip().lower()) for s in syms}
    by_fund: dict[str, list[str]] = {}
    for s, f in sec_of.items():
        if f:
            by_fund.setdefault(f, []).append(s)
    fb = {f: fund_block(F[f], spy["Close"], "sec") for f in by_fund}
    for f, cols in by_fund.items():
        mem = M[cols]
        n_dip = (dip_raw[cols] & mem).sum(axis=1)
        fb[f]["sec_dip_count"] = n_dip
        fb[f]["sec_dip_share"] = n_dip / mem.sum(axis=1).replace(0, np.nan) * 100
        fr = F[f]["Close"].pct_change()
        feats.setdefault("corr_sec60", pd.DataFrame(index=cal, columns=syms, dtype=float))[cols] = R[cols].rolling(60).corr(fr)
        feats.setdefault("beta_sec60", pd.DataFrame(index=cal, columns=syms, dtype=float))[cols] = R[cols].rolling(60).cov(fr).div(fr.rolling(60).var(), axis=0)

    earn = json.loads(EARN.read_text()) if EARN.exists() else {}
    earn = {k.upper().replace("-", "."): sorted(pd.Timestamp(d) for d in v) for k, v in earn.items() if v}
    pos_of = {d: i for i, d in enumerate(cal)}
    Cn, n = C.to_numpy(float), len(cal)
    fwd = 100 * (C.shift(-HOLD) / C - 1 - 2 * COST)
    big = (R.abs() > MAX_DAY_MOVE).astype(float).rolling(HOLD).sum().shift(-HOLD) > 0     # a corrupt bar inside the hold
    # account outcome: -8% close stop, 20-session cap
    def acct(j: int, i: int):
        px = Cn[i, j]
        for k in range(i + 1, min(n, i + 21)):
            p = Cn[k, j]
            if not np.isfinite(p):
                return np.nan, -1
            if p <= px * 0.92 or k == i + 20:
                return 100 * (p / px - 1 - 2 * COST), k
        return np.nan, -1

    def row(s: str, i: int) -> dict:
        d = cal[i]
        r = {"sym": s, "date": d, "pos": i, "year": d.year, "sector_fund": sec_of.get(s)}
        r.update({k: v.at[d, s] for k, v in feats.items()})
        r.update(ix.loc[d].to_dict())
        f = sec_of.get(s)
        if f:
            r.update(fb[f].loc[d].to_dict())
            r["rs_sector20"] = r["ret20"] - r["sec_ret20"]
            r["dip_with_sector"] = float(r["sec_ret5"] <= -2) if np.isfinite(r["sec_ret5"]) else np.nan
        if s in SEMIS:
            r.update(ovf.loc[d].to_dict())
        e = earn.get(s)
        if e and e[0] <= d:
            k = bisect.bisect_right(e, d)
            r["days_since_earn"] = float(np.busday_count(e[k - 1].date(), d.date())) if k else np.nan
            r["days_to_earn"] = float(np.busday_count(d.date(), e[k].date())) if k < len(e) else np.nan
            for key in ("days_since_earn", "days_to_earn"):       # a gap in the held dates is not a distance
                if np.isfinite(r[key]) and r[key] > 100:
                    r[key] = np.nan
        return r

    rows, dropped = [], {"ended_inside_hold": 0, "corrupt_bar": 0, "no_control": 0}
    for j, s in enumerate(syms):
        c = Cn[:, j]
        with np.errstate(invalid="ignore"):
            base = (c > sma200[s].to_numpy()) & (nbar[s].to_numpy() >= MIN_BARS)
        ev = {}
        for fam, raw in (("dip", dip_raw[s].to_numpy()), ("pull", pull_raw[s].to_numpy())):
            free = 0
            for i in np.flatnonzero(raw):
                if i >= free:
                    ev[(fam, int(i))] = True
                    free = i + HOLD + 1
        if not ev:
            continue
        base[[i for _f, i in ev]] = False
        f10 = 100 * (c[HOLD:] / c[:-HOLD] - 1)
        ok = base[:-HOLD] & np.isfinite(f10) & (np.abs(f10) < 100 * MAX_DAY_MOVE * 3)
        ctrl = float(f10[ok].mean()) if ok.any() else np.nan
        for fam, i in ev:
            d = cal[i]
            is_member, is_live = bool(M.at[d, s]), s in live
            if not (is_member or is_live):
                continue
            if i + HOLD >= n or not np.isfinite(c[i + HOLD]):
                dropped["ended_inside_hold"] += i + HOLD < n
                continue
            if bool(big.at[d, s]):
                dropped["corrupt_bar"] += 1
                continue
            if not np.isfinite(ctrl):
                dropped["no_control"] += 1
                continue
            r = row(s, i)
            a_ret, a_exit = acct(j, i)
            r.update({"family": fam, "member": is_member, "live": is_live, "ret": float(fwd.at[d, s]),
                      "excess": float(fwd.at[d, s]) - ctrl, "acct_ret": a_ret, "acct_exit": a_exit})
            rows.append(r)
    df = pd.DataFrame(rows)
    df["label"] = (df["excess"] > 0).astype(int)
    CACHE.mkdir(parents=True, exist_ok=True)
    df.to_parquet(DATA)
    # the owner's entries: features at the close before each entry
    orow, skipped = [], 0
    for _, e in own.iterrows():
        p = cal.searchsorted(e["date"])
        if e["sym"] not in C.columns or p == 0 or p >= n or cal[p] != e["date"] or not np.isfinite(Cn[p - 1, syms.index(e["sym"])]):
            skipped += 1
            continue
        r = row(e["sym"], p - 1)
        later = Cn[p + HOLD, syms.index(e["sym"])] if p + HOLD < n else np.nan
        k = Cn[p, syms.index(e["sym"])] / e["broker_close"] if e["broker_close"] else 1.0
        px = e["price"] * (k if np.isfinite(k) and not 0.8 < k < 1.25 else 1.0)
        r["win"] = float(later > px) if np.isfinite(later) else np.nan
        orow.append(r)
    pd.DataFrame(orow).to_parquet(OWNER)
    meta = {"events": int(len(df)), "member_events": int(df["member"].sum()), "by_family": df[df["member"]]["family"].value_counts().to_dict(),
            "first": f"{df['date'].min():%Y-%m-%d}", "last": f"{df['date'].max():%Y-%m-%d}", "dropped": dropped,
            "names": int(df["sym"].nunique()), "reused_tickers_excluded": len(reused),
            "member_days_without_a_price_pct": {str(k): round(float(v), 1) for k, v in cov.items()},
            "earnings_known_pct": round(float(df["days_since_earn"].notna().mean() * 100), 1) if "days_since_earn" in df else 0.0,
            "owner_entries": int(len(own)), "owner_entries_scored_rows": len(orow), "owner_entries_not_in_cache": skipped,
            "last_bar": f"{cal[-1]:%Y-%m-%d}"}
    (CACHE / "meta.json").write_text(json.dumps(meta, indent=1))
    print(json.dumps(meta, indent=1))


def owner_entries() -> pd.DataFrame:
    sys.path.insert(0, str(HERE))
    import owner_history_v1 as OH
    cols = ["sym", "date", "price", "broker_close"]
    if not TRADES.exists():
        return pd.DataFrame(columns=cols)
    e = pd.DataFrame([x for x in OH.read_report(TRADES) if x["cls"] == "STK" and x["oc"] == "O" and x["qty"] > 0
                      and not x["book"] and x["ccy"] == "USD" and x["date"] >= "2026-07-01"])
    if not len(e):
        return pd.DataFrame(columns=cols)
    e["val"] = e["qty"] * e["px"]
    g = e.groupby(["sym", "date"]).agg(val=("val", "sum"), qty=("qty", "sum"), broker_close=("broker_close", "last")).reset_index()
    g["price"], g["date"], g["sym"] = g["val"] / g["qty"], pd.to_datetime(g["date"]), g["sym"].str.replace(" ", ".")
    return g[cols]


# ── walk-forward and gates (model venv) ─────────────────────────────────────
META = {"sym", "date", "pos", "year", "sector_fund", "family", "member", "live", "ret", "excess", "label", "acct_ret", "acct_exit", "win", "m0_gate"}


def cse(x: pd.DataFrame, col="excess") -> float:
    if len(x) < 2:
        return float("nan")
    s = (x[col] - x[col].mean()).groupby(x["date"]).sum()
    return float(math.sqrt((s ** 2).sum()) / len(x))


def ct(x: pd.DataFrame, col="excess"):
    m = x.groupby("date")[col].mean().to_numpy()
    return None if len(m) < 3 or m.std(ddof=1) == 0 else round(float(m.mean() / (m.std(ddof=1) / math.sqrt(len(m)))), 2)


def st(x: pd.DataFrame) -> dict:
    if not len(x):
        return {"n": 0}
    return {"n": int(len(x)), "excess_pts": round(float(x["excess"].mean()), 3), "t": ct(x), "raw_pct": round(float(x["ret"].mean()), 3),
            "win_pct": round(float((x["ret"] > 0).mean() * 100), 1)}


def dif(a: pd.DataFrame, b: pd.DataFrame) -> dict:
    if len(a) < 2 or len(b) < 2:
        return {"pts": None, "t": None}
    d, se = float(a["excess"].mean() - b["excess"].mean()), math.sqrt(cse(a) ** 2 + cse(b) ** 2)
    return {"pts": round(d, 3), "t": round(d / se, 2) if se > 0 else None}


def walk(df: pd.DataFrame, feats: list[str]):
    import lightgbm as lgb
    from sklearn.inspection import permutation_importance
    from sklearn.linear_model import LogisticRegression
    df = df.sort_values(["date", "sym"]).reset_index(drop=True)
    out, imp, coef, models = [], {}, {}, {}
    for y in range(FIRST_OOS, int(df["year"].max()) + 1):
        te = df[df["year"] == y]
        if not len(te):
            continue
        cut = int(te["pos"].min())
        tr = df[(df["year"] < y) & (df["pos"] < cut - EMBARGO)]
        med = tr[feats].median().fillna(0.0)             # a feature with no value yet in training: 0, and flagged missing
        miss = [f for f in feats if tr[f].isna().any() or te[f].isna().any()]
        def prep(x):
            z = x[feats].fillna(med)
            for f in miss:
                z[f + "_missing"] = x[f].isna().astype(float).to_numpy()
            return z
        Xtr, Xte = prep(tr), prep(te)
        mu, sd = Xtr.mean(), Xtr.std().replace(0, 1)
        lr = LogisticRegression(C=1.0, max_iter=3000).fit((Xtr - mu) / sd, tr["label"])
        gb = lgb.LGBMClassifier(max_depth=3, num_leaves=8, n_estimators=200, learning_rate=0.05, min_child_samples=200,
                                random_state=20261220, verbose=-1, n_jobs=6).fit(tr[feats], tr["label"])
        o = te[["sym", "date", "pos", "year", "family", "ret", "excess", "label", "acct_ret", "acct_exit", "m0_gate"]].copy()
        o["m2"], o["m3"] = lr.predict_proba((Xte - mu) / sd)[:, 1], gb.predict_proba(te[feats])[:, 1]
        out.append(o)
        pi = permutation_importance(gb, te[feats], te["label"], n_repeats=3, random_state=1, scoring="roc_auc", n_jobs=6)
        imp[y] = dict(zip(feats, pi.importances_mean))
        coef[y] = dict(zip(Xtr.columns, lr.coef_[0]))
        models[y] = (gb, lr, med, miss, mu, sd)
        print(y, len(tr), len(te), flush=True)
    return pd.concat(out, ignore_index=True), imp, coef, models


def quint(o: pd.DataFrame, col: str) -> pd.Series:
    return o.groupby("year")[col].transform(lambda s: pd.qcut(s.rank(method="first"), 5, labels=False))


def account(top: pd.DataFrame, slots=5) -> dict:
    top = top[np.isfinite(top["acct_ret"])].sort_values(["pos", "score"], ascending=[True, False])
    busy, eq, curve, n = [], 1.0, [], 0
    pend = []
    for _, t in top.iterrows():
        pend.sort()
        while pend and pend[0][0] <= t["pos"]:
            _x, r = pend.pop(0)
            eq *= 1 + r / 100 / slots
            curve.append(eq)
        if len(pend) < slots:
            pend.append((int(t["acct_exit"]), float(t["acct_ret"])))
            n += 1
    for _x, r in sorted(pend):
        eq *= 1 + r / 100 / slots
        curve.append(eq)
    c = np.array(curve) if curve else np.array([1.0])
    years = max(1e-9, (top["date"].max() - top["date"].min()).days / 365.25) if len(top) else 1
    return {"trades_taken": n, "of_signals": int(len(top)), "cagr_pct": round((c[-1] ** (1 / years) - 1) * 100, 2),
            "worst_drawdown_pct": round(float((c / np.maximum.accumulate(c) - 1).min() * 100), 1), "trades_a_year": round(n / years, 1),
            "cost_note": "10 bp round trip inside each trade return"}


def grade(o: pd.DataFrame, df: pd.DataFrame, col: str) -> dict:
    o = o.copy()
    o["q"] = quint(o, col)
    o["score"] = o[col]
    top, bot = o[o["q"] == 4], o[o["q"] == 0]
    m0 = o[o["m0_gate"] == 1]
    full = df[df["year"] >= FIRST_OOS]
    m1 = full[(full["m0_gate"] == 1) & (full["sec_vs50"] < 0)]
    m1b = full[(full["family"] == "dip") & (full["sec_ret10"] <= -5) & (full["sec_vs50"] < 0) & (full["sec_dip_count"] >= 3) & (full["spy_vs200"] > 0)]
    s_top, tb, late, vs0 = st(top), dif(top, bot), st(top[top["year"] >= 2021]), dif(top, m0)
    yr = top.groupby("year")["excess"].agg(["mean", "sum", "count"])
    share = (yr["sum"] / yr["sum"].sum() * 100) if yr["sum"].sum() > 0 else yr["sum"] * np.nan
    weeks = pd.period_range(f"{FIRST_OOS}-01-01", o["date"].max(), freq="W")
    per_week = top.groupby(top["date"].dt.to_period("W")).size().reindex(weeks, fill_value=0)
    g = lambda v, lim: v is not None and v >= lim  # noqa: E731
    m1b_mean = float(m1b["excess"].mean()) if len(m1b) else float("nan")
    gates = [
        ("C1", f"{s_top['excess_pts']} pts, t {s_top['t']}", s_top["excess_pts"] >= 1.0 and g(s_top["t"], 2.0)),
        ("C2", f"{tb['pts']} pts, t {tb['t']}", g(tb["pts"], 1.5) and g(tb["t"], 2.0)),
        ("C3", f"{late.get('excess_pts')} pts, t {late.get('t')}", late.get("n", 0) > 0 and late["excess_pts"] > 0 and g(late["t"], 1.5)),
        ("C4", f"vs M0 {vs0['pts']} pts, t {vs0['t']}; M1b mean {round(m1b_mean, 3)}",
         g(vs0["pts"], 0.5) and g(vs0["t"], 2.0) and s_top["excess_pts"] >= m1b_mean),
        ("C5", f"{round(float((yr['mean'] > 0).mean() * 100), 1)}% of years positive; largest year {round(float(share.max()), 1) if share.notna().any() else None}%",
         float((yr["mean"] > 0).mean()) >= 0.70 and share.notna().any() and float(share.max()) <= 30),
        ("C6", f"median {float(per_week.median())} a week", float(per_week.median()) >= 3)]
    month = top.groupby(top["date"].dt.to_period("M"))["excess"].mean()
    return {"gates": [{"id": i, "result": r, "pass": bool(p)} for i, r, p in gates], "passed": int(sum(bool(p) for _i, _r, p in gates)),
            "top_fifth": s_top, "bottom_fifth": st(bot), "all_events": st(o), "by_fifth_excess_pts": [round(float(o[o["q"] == k]["excess"].mean()), 3) for k in range(5)],
            "top_minus_bottom": tb, "from_2021": late, "m0": st(m0), "m1": st(m1), "m1b": st(m1b), "top_minus_m0": vs0,
            "by_family_top_fifth": {f: st(top[top["family"] == f]) for f in ("dip", "pull")},
            "by_year_top_fifth": {int(y): {"n": int(r["count"]), "excess_pts": round(float(r["mean"]), 2), "share_pct": round(float(share[y]), 1) if np.isfinite(share[y]) else None} for y, r in yr.iterrows()},
            "worst_month_top_fifth": {"month": str(month.idxmin()), "excess_pts": round(float(month.min()), 2)},
            "feb_mar_2020_top_fifth": st(top[(top["date"] >= "2020-02-01") & (top["date"] < "2020-04-01")]),
            "year_2022_top_fifth": st(top[top["year"] == 2022]),
            "calibration_by_decile": [{"predicted_pct": round(float(x[col].mean() * 100), 1), "realised_pct": round(float(x["label"].mean() * 100), 1)}
                                      for _k, x in o.groupby(pd.qcut(o[col].rank(method="first"), 10, labels=False))],
            "account": account(top)}


def fit(write: bool) -> None:
    df = pd.read_parquet(DATA)
    meta = json.loads((CACHE / "meta.json").read_text())
    feats = [c for c in df.columns if c not in META and df[c].dtype != object]
    pit_df = df[df["member"]].copy()
    o, imp, coef, models = walk(pit_df, feats)
    res = {"study": "CONTEXT_MODEL_V1", "stage": 1, "data": meta, "features": len(feats), "feature_names": feats,
           "out_of_sample": {"years": f"{FIRST_OOS}-{int(o['year'].max())}", "events": int(len(o))},
           "M2_logistic": grade(o, pit_df, "m2"), "M3_lightgbm": grade(o, pit_df, "m3")}
    res["pass"] = bool(res["M2_logistic"]["passed"] == 6 or res["M3_lightgbm"]["passed"] == 6)
    I = pd.DataFrame(imp).T
    res["importance_m3_auc_drop"] = {"mean_top15": {k: round(float(v), 4) for k, v in I.mean().sort_values(ascending=False).head(15).items()},
                                     "years_in_top10": {k: int(v) for k, v in (I.rank(axis=1, ascending=False) <= 10).sum().sort_values(ascending=False).head(15).items()}}
    K = pd.DataFrame(coef).T
    res["coefficients_m2_top15"] = {k: round(float(v), 3) for k, v in K.mean().reindex(K.mean().abs().sort_values(ascending=False).index).head(15).items()}
    full = o.merge(pit_df[["sym", "date", "family", "spy_trend", "spy_vol", "sec_dip_share", "corr_sec60", "dip_with_sector"]], on=["sym", "date", "family"])
    buckets = {"spy_regime": full["spy_trend"].map({0: "range", 1: "neutral", 2: "trend"}) + "/" + full["spy_vol"].map({0: "low", 1: "med", 2: "high"}),
               "sector_dip_share": pd.cut(full["sec_dip_share"], [-0.1, 0, 5, 15, 100], labels=["0%", "0-5%", "5-15%", "over 15%"]).astype(str),
               "stock_sector_corr": pd.cut(full["corr_sec60"], [-1, 0.3, 0.6, 0.8, 1], labels=["under 0.3", "0.3-0.6", "0.6-0.8", "over 0.8"]).astype(str),
               "dip_with_sector": full["dip_with_sector"].map({1.0: "with sector", 0.0: "alone"})}
    res["excess_by_bucket"] = {k: {str(b): {"n": int(len(x)), "excess_pts": round(float(x["excess"].mean()), 3), "t": ct(x), "mean_m3_score": round(float(x["m3"].mean()), 3)}
                                   for b, x in full.groupby(v) if len(x) >= 50} for k, v in buckets.items()}
    # survivorship: today's list treated as always in the universe
    lv = df[df["live"]].copy()
    if len(lv) > 2000:
        ol, _i, _c, _m = walk(lv, feats)
        ol["q"] = quint(ol, "m3")
        res["today_list_m3"] = {"events": int(len(ol)), "top_fifth": st(ol[ol["q"] == 4]), "bottom_fifth": st(ol[ol["q"] == 0]), "all": st(ol)}
    # the owner's entries, scored by the model that was trained before 2026
    if OWNER.exists():
        ow = pd.read_parquet(OWNER)
        y = max(models)
        if len(ow):
            gb = models[y][0]
            for f in feats:
                if f not in ow:
                    ow[f] = np.nan
            ow["score"] = gb.predict_proba(ow[feats].astype(float))[:, 1]
            ref = np.sort(o[o["year"] == y]["m3"].to_numpy())
            ow["pct"] = np.searchsorted(ref, ow["score"]) / max(1, len(ref)) * 100
            grp = lambda x: {"n": int(len(x)), "mean_score": round(float(x["score"].mean()), 3) if len(x) else None,  # noqa: E731
                             "mean_percentile_among_events": round(float(x["pct"].mean()), 1) if len(x) else None,
                             "in_top_fifth_pct": round(float((x["pct"] >= 80).mean() * 100), 1) if len(x) else None}
            res["owner_entries"] = {"entries": meta["owner_entries"], "not_in_cache_or_after_last_bar": meta["owner_entries_not_in_cache"],
                                    "scored": int(len(ow)), "winners": grp(ow[ow["win"] == 1]), "losers": grp(ow[ow["win"] == 0]),
                                    "under_10_sessions": grp(ow[ow["win"].isna()]), "model_year": int(y)}
    print(json.dumps(res, indent=1, default=str))
    if write:
        OUT.write_text(json.dumps(res, indent=1, default=str) + "\n")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "build":
        build()
    elif cmd == "fit":
        fit("--write" in sys.argv)
    else:
        raise SystemExit(__doc__)
