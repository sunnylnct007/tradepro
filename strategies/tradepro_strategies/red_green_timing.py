"""RED_GREEN_TIMING_V1 — does selling put spreads after a red close (and call
spreads after a green one) beat entering on any day, and does the reason for
the move matter?

Rules: strategies/RED_GREEN_TIMING_GATES_V1.md incl. Amendment 1 (committed
before any result). The graded measure is the spread's COST AT EXPIRY as a
share of its width — no option price is used. Research only. Places nothing.
"""
from __future__ import annotations

import itertools
import math

import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view

START, SPLIT = "2014-01-02", "2020-01-01"
LIFE, MIN_BARS = 20, 252
SHORT_SIG, WIDTH_SIG = 0.85, 0.5
FUNDS = ("SPY", "QQQ", "IWM", "SMH", "XLK", "XLV", "XLF", "XLE", "XLY", "XLP", "XLI")
EDGE, T_RULE, T_SINGLE, T_PAIR, MIN_INDEP = 0.02, 2.0, 3.0, 3.5, 30
SELLOFF_DD = 0.08
SLOPE, NEUTRAL = 20, 0.02                      # the desk's trend_of constants
HAIRCUT, COMM_PER_LEG = 0.15, 0.0065           # reported model credit only — never graded
STOP_MULT = 3.0
VARIANTS = ("A", "B", "C", "D", "E")
FEATURES = ("mkt_label", "sec_label", "own_label", "move_label", "rs5", "rs20", "corr_sec", "beta_sec",
            "corr_spy", "beta_spy", "rsi", "d50", "d200", "volratio", "earn_in_life")


# ── per-name series ────────────────────────────────────────────────────────

def trend_labels(c: pd.Series) -> pd.Series:
    """`spread_candidates.trend_of` for every session at once (same order of tests)."""
    a20, a50, a200 = (c.rolling(n).mean() for n in (20, 50, 200))
    s50, s200 = a50 / a50.shift(SLOPE) - 1, a200 / a200.shift(SLOPE) - 1
    conds = [(c / a200 - 1).abs() <= NEUTRAL,
             (c > a50) & (c > a200) & (s50 > 0),
             (c > a20) & (c < a50) & (c < a200),
             (c < a50) & (c < a200) & (s50 < 0),
             (c < a20) & (c > a200) & (s200 > 0)]
    lab = pd.Series(np.select(conds, ["neutral", "up", "bounce", "down", "pullback"], "mixed"), index=c.index)
    return lab.where(a200.shift(SLOPE).notna())


def rsi(c: pd.Series, n: int = 14) -> pd.Series:
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))


def atr_pct(df: pd.DataFrame, n: int = 20) -> pd.Series:
    pc = df["close"].shift(1)
    tr = pd.concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
    return tr.rolling(n).mean() / df["close"]


def move_labels(r, sig, r_sec, sig_sec, b_sec, r_spy, b_spy) -> pd.Series:
    """Amendment 1, first that applies: quiet, idiosyncratic, sector, market, unlabelled."""
    res_sec, res_spy = (r - b_sec * r_sec).abs(), (r - b_spy * r_spy).abs()
    conds = [r.abs() < 0.5 * sig,
             (res_sec >= sig) & (res_spy >= sig),
             (r_sec.abs() >= sig_sec) & (np.sign(r_sec) == np.sign(r)),
             res_spy <= 0.5 * sig]
    lab = pd.Series(np.select(conds, ["quiet", "idiosyncratic", "sector", "market"], "unlabelled"), index=r.index)
    return lab.where(sig.notna() & r.notna())


def _ndtr(x):
    try:
        from scipy.special import ndtr
        return ndtr(x)
    except Exception:  # noqa: BLE001 — no scipy in the image: the same function, slower
        return 0.5 * (1 + np.vectorize(math.erf)(np.asarray(x, float) / math.sqrt(2)))


def bs(spot, k, vol, t, right: str):
    """Black–Scholes, zero rate. t in years; t = 0 gives the payoff."""
    spot, k = np.asarray(spot, float), np.asarray(k, float)
    intrinsic = np.maximum(k - spot, 0) if right == "P" else np.maximum(spot - k, 0)
    sd = np.asarray(vol, float) * np.sqrt(np.maximum(t, 0))
    with np.errstate(divide="ignore", invalid="ignore"):
        d1 = (np.log(spot / k) + 0.5 * sd * sd) / sd
        d2 = d1 - sd
        call = spot * _ndtr(d1) - k * _ndtr(d2)
        px = call - spot + k if right == "P" else call
    return np.where(sd > 0, px, intrinsic)


def name_frame(sym: str, df: pd.DataFrame, ref: pd.DataFrame | None, spy: pd.DataFrame,
               earnings: list[str] | None = None, *, sig_window: int = 20) -> pd.DataFrame:
    """One row per session of `sym` with both sides' cost at expiry, the entry
    variants and every recorded feature. Features use data up to and including
    the row's close; only the cost columns look ahead."""
    c = df["close"].astype(float)
    n = len(c)
    f = pd.DataFrame(index=df.index)
    f["name"], f["pos"], f["c"] = sym, np.arange(n), c
    r = c.pct_change()
    dvol = r.rolling(20).std()
    # sig_window = 20 is the registered test. A longer window is the robustness
    # run of Amendment 2: a strike set in units of the LAST 20 sessions' vol
    # moves away from the price whenever the entry condition itself selects a
    # volatile stretch (a sector sell-off, a 1σ day), which lowers cost by
    # construction.
    svol = dvol if sig_window == 20 else r.rolling(sig_window).std()
    life_sig = svol * math.sqrt(LIFE)
    f["ret1"], f["dvol"] = r, dvol
    end = c.shift(-LIFE)
    for side, sgn in (("put", -1.0), ("call", 1.0)):
        ks = c * (1 + sgn * SHORT_SIG * life_sig)
        width = c * WIDTH_SIG * life_sig
        through = (ks - end) if side == "put" else (end - ks)
        f[f"cost_{side}"] = (through / width).clip(0, 1).where(end.notna() & life_sig.gt(0))
        f[f"k_{side}"] = ks
    f["width"] = c * WIDTH_SIG * life_sig
    lo_fwd = df["low"].astype(float).shift(-LIFE).rolling(LIFE).min()       # lowest low of t+1..t+LIFE
    hi_fwd = df["high"].astype(float).shift(-LIFE).rolling(LIFE).max()
    f["touch_put"] = (lo_fwd <= f["k_put"]).where(f["cost_put"].notna())
    f["touch_call"] = (hi_fwd >= f["k_call"]).where(f["cost_call"].notna())

    # reference fund (the stock's sector fund; SPY for a fund; none for SPY itself)
    sc = ref["close"].astype(float).reindex(c.index) if ref is not None else pd.Series(np.nan, index=c.index)
    sr, pc = sc.pct_change(fill_method=None), spy["close"].astype(float).reindex(c.index)
    pr = pc.pct_change(fill_method=None)
    sdvol = sr.rolling(20).std()
    sec_dd = sc / sc.rolling(20).max() - 1
    red, green = r < 0, r > 0
    own = (r - sr).abs() >= dvol
    sec_quiet, sec_big = sr.abs() < 0.5 * sdvol, sr.abs() >= sdvol
    for side, day, sdir in (("put", red, sr < 0), ("call", green, sr > 0)):
        f[f"B_{side}"] = day
        f[f"C_{side}"] = day & own & sec_quiet
        f[f"D_{side}"] = day & sec_big & sdir
        f[f"E_{side}"] = day & (sec_dd <= -SELLOFF_DD)
    f["has_ref"] = sr.notna() & sdvol.notna()

    # features
    f["own_label"] = trend_labels(c)
    f["sec_label"] = trend_labels(sc) if ref is not None else np.nan
    f["mkt_label"] = trend_labels(pc)
    f["rs5"] = c.pct_change(5) - sc.pct_change(5, fill_method=None)
    f["rs20"] = c.pct_change(20) - sc.pct_change(20, fill_method=None)
    for tag, x in (("sec", sr), ("spy", pr)):
        f[f"corr_{tag}"] = r.rolling(60).corr(x)
        f[f"beta_{tag}"] = r.rolling(60).cov(x) / x.rolling(60).var()
    f["rsi"] = rsi(c)
    f["d50"], f["d200"] = c / c.rolling(50).mean() - 1, c / c.rolling(200).mean() - 1
    v30 = r.rolling(30).std()
    f["volratio"] = v30 / v30.rolling(252).median()
    sig = atr_pct(df)
    sig_sec = atr_pct(ref).reindex(c.index) if ref is not None else pd.Series(np.nan, index=c.index)
    f["move_label"] = move_labels(r, sig, sr.fillna(0.0), sig_sec.fillna(np.inf), f["beta_sec"].fillna(0.0),
                                  pr.fillna(0.0), f["beta_spy"].fillna(0.0))
    f["earn_in_life"] = np.nan
    if earnings:
        days = np.array([str(x)[:10] for x in c.index])
        ed = np.array(sorted(set(earnings)))
        nxt = np.searchsorted(ed, days, side="right")                       # first earnings date after today
        life_end = np.concatenate([days[LIFE:], np.full(min(LIFE, n), "9999-12-31")])[:n]
        inside = (nxt < len(ed)) & (ed[np.minimum(nxt, len(ed) - 1)] <= life_end)
        f["earn_in_life"] = np.where(days >= ed[0], inside.astype(float), np.nan)

    # model credit and the 3× stop — reported, never graded
    vol = (svol * math.sqrt(252)).to_numpy()
    cv = c.to_numpy()
    if n > LIFE:
        fut = np.full((n, LIFE), np.nan)
        fut[: n - LIFE] = sliding_window_view(cv, LIFE + 1)[:, 1:]
        left = (LIFE - np.arange(1, LIFE + 1)) / 252.0
        for side, right in (("put", "P"), ("call", "C")):
            ks = f[f"k_{side}"].to_numpy()
            kl = ks - f["width"].to_numpy() if side == "put" else ks + f["width"].to_numpy()
            credit = bs(cv, ks, vol, LIFE / 252.0, right) - bs(cv, kl, vol, LIFE / 252.0, right)
            path = (bs(fut, ks[:, None], vol[:, None], left[None, :], right)
                    - bs(fut, kl[:, None], vol[:, None], left[None, :], right))
            hit = path >= STOP_MULT * credit[:, None]
            first = np.where(hit.any(axis=1), hit.argmax(axis=1), LIFE - 1)
            exit_val = path[np.arange(n), first]
            w = f["width"].to_numpy()
            with np.errstate(divide="ignore", invalid="ignore"):
                f[f"mcredit_{side}"] = credit / w
                f[f"mpnl_{side}"] = (credit - path[:, -1]) / w
                f[f"mpnl_stop_{side}"] = (credit - exit_val) / w
                f[f"stopped_{side}"] = np.where(np.isfinite(exit_val), hit.any(axis=1).astype(float), np.nan)
                f[f"mcost_{side}"] = (HAIRCUT * credit + 2 * COMM_PER_LEG) / w
    return f


# ── grading ────────────────────────────────────────────────────────────────

def contrast(T: pd.DataFrame, col: str, v: np.ndarray, base: np.ndarray) -> dict:
    """The variant's mean cost less the baseline's, each trade first taken
    against its own name's all-day mean (`col` is that demeaned cost), so a
    name that always costs more cannot pass for a timing effect.

    The two means are over TRADES, never inside a month. Comparing red-day
    entries with the other entries of the same month conditions on that
    month's later path: on random-walk prices it "found" a saving of 1.7% of
    width at t = −19 (Amendment 2). t is a delete-one-month jackknife, so
    trades sharing a month count as one block."""
    x, mon = T[col].to_numpy(float), T["_m"].to_numpy()
    nm = int(mon.max()) + 1

    def sums(mask):
        return (np.bincount(mon[mask], weights=x[mask], minlength=nm),
                np.bincount(mon[mask], minlength=nm).astype(float))
    sv, nv = sums(v)
    sb, nb = sums(base)

    def est(keep):
        a, b = nv[keep].sum(), nb[keep].sum()
        return sv[keep].sum() / a - sb[keep].sum() / b if a > 0 and b > 0 else np.nan
    used = np.flatnonzero(nv > 0)
    if len(used) < 3:
        return {"months": int(len(used)), "diff": None, "t": None, "h1": None, "h2": None}
    allm = np.ones(nm, bool)
    d = est(allm)
    with np.errstate(divide="ignore", invalid="ignore"):
        jk = (sv.sum() - sv[used]) / (nv.sum() - nv[used]) - (sb.sum() - sb[used]) / (nb.sum() - nb[used])
    jk = jk[np.isfinite(jk)]
    m = len(jk)
    se = math.sqrt((m - 1) / m * float(((jk - jk.mean()) ** 2).sum())) if m > 2 else 0.0
    first = np.arange(nm) < int(T.attrs["split_m"])
    h1, h2 = est(first), est(~first)
    return {"months": int(len(used)), "diff": round(float(d), 4), "t": round(float(d / se), 2) if se > 0 else None,
            "h1": round(float(h1), 4) if np.isfinite(h1) else None,
            "h2": round(float(h2), 4) if np.isfinite(h2) else None}


def prepare(T: pd.DataFrame) -> pd.DataFrame:
    """Month codes and each side's cost against its own name's all-day mean."""
    T = T[T.index >= START].copy()
    T["month"] = T.index.to_period("M")
    months = pd.period_range(T["month"].min(), T["month"].max(), freq="M")
    T["_m"] = T["month"].map({p: i for i, p in enumerate(months)}).astype(int)
    for side in ("put", "call"):
        T[f"dm_{side}"] = T[f"cost_{side}"] - T.groupby("name", sort=False)[f"cost_{side}"].transform("mean")
    T.attrs["split_m"] = int((months < pd.Period(SPLIT, "M")).sum())
    return T


def independent(T: pd.DataFrame, mask: np.ndarray) -> int:
    """Trades that do not overlap another counted trade in the same name."""
    total = 0
    sub = T.loc[mask, ["name", "pos"]]
    for _, pos in sub.groupby("name", sort=False)["pos"]:
        last = -10 ** 9
        for p in np.sort(pos.to_numpy()):
            if p - last >= LIFE:
                total += 1
                last = p
    return total


def passes(s: dict, t_min: float, indep: int) -> bool:
    return bool(s["diff"] is not None and s["t"] is not None and s["diff"] <= -EDGE and s["t"] <= -t_min
                and s["h1"] is not None and s["h2"] is not None and s["h1"] < 0 and s["h2"] < 0
                and indep >= MIN_INDEP)


def cells(T: pd.DataFrame) -> pd.DataFrame:
    """Every feature as a small set of states. A continuous feature is 'hi' or
    'lo' against the same name's own trailing 252-session median (known at the
    close); distances from the averages split at zero; the vol ratio at 1."""
    out = pd.DataFrame(index=T.index)
    for k in ("mkt_label", "sec_label", "own_label", "move_label"):
        out[k] = T[k]
    for k in ("rs5", "rs20", "corr_sec", "beta_sec", "corr_spy", "beta_spy", "rsi"):
        med = T.groupby("name", sort=False)[k].transform(lambda x: x.rolling(252, min_periods=120).median())
        out[k] = np.where(T[k].isna() | med.isna(), None, np.where(T[k] > med, "hi", "lo"))
    for k in ("d50", "d200"):
        out[k] = np.where(T[k].isna(), None, np.where(T[k] > 0, "above", "below"))
    out["volratio"] = np.where(T["volratio"].isna(), None, np.where(T["volratio"] > 1, "hi", "lo"))
    out["earn_in_life"] = np.where(T["earn_in_life"].isna(), None, np.where(T["earn_in_life"] > 0, "yes", "no"))
    return out


def mine(T: pd.DataFrame, C: pd.DataFrame, cost: str, base: np.ndarray) -> dict:
    """Single features and pairs that lower the cost of the baseline's trades."""
    def grade(mask, label, t_min):
        if int(mask.sum()) < MIN_INDEP:
            return None
        s = contrast(T, "dm_" + cost[5:], mask, base)
        if s["t"] is None:
            return None
        ind = independent(T, mask)
        return {"filter": label, "trades": int(mask.sum()), "independent": ind, **s,
                "cost": round(float(T.loc[mask, cost].mean()), 4),
                "pass": passes(s, t_min, ind), "pass_at_t2": passes(s, 2.0, ind)}

    codes = {k: C[k].to_numpy(dtype=object) for k in FEATURES}
    states = {k: [s for s in pd.unique(codes[k]) if isinstance(s, str)] for k in FEATURES}
    singles, pairs = [], []
    for k in FEATURES:
        for s in states[k]:
            g = grade(base & (codes[k] == s), f"{k}={s}", T_SINGLE)
            if g:
                singles.append(g)
    for a, b in itertools.combinations(FEATURES, 2):
        for sa in states[a]:
            ma = base & (codes[a] == sa)
            if int(ma.sum()) < MIN_INDEP:
                continue
            for sb in states[b]:
                g = grade(ma & (codes[b] == sb), f"{a}={sa} & {b}={sb}", T_PAIR)
                if g:
                    pairs.append(g)

    def summary(rows):
        rows = sorted(rows, key=lambda x: x["t"])
        return {"tried": len(rows), "pass": [r for r in rows if r["pass"]],
                "pass_at_t2": sum(r["pass_at_t2"] for r in rows),
                "expected_by_chance_at_t2": round(len(rows) * 0.0228, 1), "best": rows[:8]}
    return {"single": summary(singles), "pair": summary(pairs)}


def evaluate(T: pd.DataFrame, *, do_mine: bool = True) -> dict:
    T = prepare(T)
    out: dict = {"from": str(T.index.min().date()), "names": int(T["name"].nunique())}
    C = cells(T) if do_mine else None
    for side in ("put", "call"):
        cost, dm = f"cost_{side}", f"dm_{side}"
        ok = T[cost].notna().to_numpy()
        A = ok.copy()
        masks = {"A": A}
        for v in "BCDE":
            m = ok & T[f"{v}_{side}"].fillna(False).to_numpy(bool)
            masks[v] = m if v == "B" else m & T["has_ref"].to_numpy(bool)
        rows = []
        for v in VARIANTS:
            m = masks[v]
            row = {"variant": v, "trades": int(m.sum()), "independent": independent(T, m),
                   "cost": round(float(T.loc[m, cost].mean()), 4) if m.any() else None,
                   "full_loss_pct": round(100 * float((T.loc[m, cost] >= 1).mean()), 2) if m.any() else None,
                   "touched_pct": round(100 * float(T.loc[m, f"touch_{side}"].mean()), 1) if m.any() else None,
                   "model_credit": round(float(T.loc[m, f"mcredit_{side}"].mean()), 4) if m.any() else None,
                   "model_pnl_mid": round(float(T.loc[m, f"mpnl_{side}"].mean()), 4) if m.any() else None,
                   "model_pnl_after_costs": round(float((T.loc[m, f"mpnl_{side}"] - T.loc[m, f"mcost_{side}"]).mean()), 4) if m.any() else None,
                   "model_pnl_3x_stop": round(float(T.loc[m, f"mpnl_stop_{side}"].mean()), 4) if m.any() else None,
                   "stop_hit_pct": round(100 * float(T.loc[m, f"stopped_{side}"].mean()), 1) if m.any() else None}
            if v != "A":
                row["vs_A"] = contrast(T, dm, m, A)
                row["vs_A_pass"] = passes(row["vs_A"], T_RULE, row["independent"])
            if v in "CDE":
                row["vs_B"] = contrast(T, dm, m, masks["B"])
                row["vs_B_pass"] = passes(row["vs_B"], T_RULE, row["independent"])
            row["thin"] = row["independent"] < MIN_INDEP
            rows.append(row)
        res = {"variants": rows}
        b = rows[1]
        res["rule_B"] = "ADDS EDGE" if b["vs_A_pass"] else "does not add edge"
        # amendment 1: market red days against sector + idiosyncratic ones (move label alone)
        B = masks["B"]
        ml = T["move_label"].to_numpy(dtype=object)
        mk, other = B & (ml == "market"), B & np.isin(ml, ["sector", "idiosyncratic"])
        res["move_label"] = {
            "counts": {k: int((B & (ml == k)).sum()) for k in ("quiet", "idiosyncratic", "sector", "market", "unlabelled")},
            "cost": {k: (round(float(T.loc[B & (ml == k), cost].mean()), 4) if (B & (ml == k)).any() else None)
                     for k in ("quiet", "idiosyncratic", "sector", "market", "unlabelled")},
            "market_vs_sector_or_own": contrast(T, dm, mk, other),
            "independent_market": independent(T, mk)}
        res["move_label"]["pass"] = passes(res["move_label"]["market_vs_sector_or_own"], T_RULE,
                                           res["move_label"]["independent_market"])
        grid = []
        for (mkt, sec), g in T.loc[B].groupby(["mkt_label", "sec_label"]):
            m = B & (T["mkt_label"] == mkt).to_numpy() & (T["sec_label"] == sec).to_numpy()
            ind = independent(T, m)
            grid.append({"market": mkt, "sector": sec, "trades": int(len(g)), "independent": ind,
                         "cost": round(float(g[cost].mean()), 4), "thin": ind < MIN_INDEP})
        res["market_x_sector"] = grid
        if do_mine:
            res["filters"] = mine(T, C, cost, B)
        out[side] = res
    return out


# ── I/O ────────────────────────────────────────────────────────────────────

def _bars(sym: str):
    from .daily_bars import load_bars
    df = load_bars(sym, "1d", fetched_by="red_green_timing")
    if df is None or len(df) < MIN_BARS + LIFE:
        return None
    df = df[["open", "high", "low", "close"]].astype(float)
    df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
    df = df[~df.index.duplicated(keep="last")].sort_index()
    return df[df.index >= pd.Timestamp(START) - pd.Timedelta(days=800)]


def _earnings(base: str | None, sym: str) -> list[str]:
    if not base:
        return []
    try:
        import requests
        r = requests.get(f"{base.rstrip('/')}/api/earnings-calendar/{sym}", params={"back": 4800, "ahead": 60}, timeout=20)
        r.raise_for_status()
        return sorted({str(e.get("report_date") or "")[:10] for e in (r.json() or {}).get("events") or []} - {""})
    except Exception:  # noqa: BLE001 — no dates: the feature is recorded as missing for this name
        return []


def run(api_base: str | None = None, *, do_mine: bool = True, sig_window: int = 20) -> dict:
    from .sector_rs import sector_etf_for
    from .spread_candidates import universe
    names = sorted(set(universe()[0]) | set(FUNDS))
    spy = _bars("SPY")
    cache: dict = {"SPY": spy}

    def get(s):
        if s not in cache:
            cache[s] = _bars(s)
        return cache[s]

    frames, skipped, no_ref, earn_cov = [], [], [], 0
    for s in names:
        df = get(s)
        if df is None:
            skipped.append(s)
            continue
        ref_sym = None if s == "SPY" else ("SPY" if s in FUNDS else sector_etf_for(s)[0])
        ref = get(ref_sym) if ref_sym else None
        if ref_sym and ref is None:
            no_ref.append(s)
        ed = [] if s in FUNDS else _earnings(api_base, s)
        earn_cov += bool(ed)
        f = name_frame(s, df, ref, spy, ed, sig_window=sig_window)
        frames.append(f[f["pos"] >= MIN_BARS])
    T = pd.concat(frames).sort_index(kind="stable")
    jumps = int((T["ret1"].abs() > 0.40).sum())
    out = evaluate(T, do_mine=do_mine)
    out.update({"to": str(T.index.max().date()), "skipped_no_bars": skipped, "no_reference_fund": no_ref,
                "names_with_earnings_dates": earn_cov, "single_day_moves_over_40pct": jumps,
                "news_status": "not tested — no stored headline history",
                "settings": {"sig_window": sig_window, "life": LIFE, "short_sigma": SHORT_SIG, "width_sigma": WIDTH_SIG, "split": SPLIT,
                             "edge": EDGE, "t_rule": T_RULE, "t_single": T_SINGLE, "t_pair": T_PAIR,
                             "model_haircut": HAIRCUT, "stop_multiple": STOP_MULT}})
    return out


if __name__ == "__main__":
    import json
    import os
    import sys
    res = run(os.environ.get("TRADEPRO_API_URL"), sig_window=int(os.environ.get("SIG_WINDOW", "20")),
              do_mine=os.environ.get("NO_MINE") != "1")
    if len(sys.argv) > 1:
        open(sys.argv[1], "w").write(json.dumps(res, indent=1, default=str) + "\n")
    for side in ("put", "call"):
        print(side, res[side]["rule_B"])
        print(pd.DataFrame(res[side]["variants"]).drop(columns=["vs_A", "vs_B"], errors="ignore").to_string(index=False))
