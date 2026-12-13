"""Test 11: opening range + VWAP + sector confluence, intraday, seven names.

Gates: strategies/ORB_VWAP_SECTOR_GATES_V1.md (committed first).

    python backtests/studies/orb_vwap_sector_v1.py [--dry]

5-minute bars from ~/.cache/tradepro/intraday_5m/<SYM>.parquet where present
(research download from IBKR), else the golden store.
"""
from __future__ import annotations

import argparse
import itertools
import json
import math
import os
from pathlib import Path

import numpy as np
import pandas as pd

NAMES = ["MU", "SNDK", "AMD", "NVDA", "MRVL", "DELL", "AVGO"]
REF = "SMH"
CACHE = Path.home() / ".cache" / "tradepro" / "intraday_5m"
START, END = pd.Timestamp("2024-08-01"), pd.Timestamp("2026-12-11")
HOLDOUT = pd.Timestamp("2026-01-01")
NB, LAST_SIGNAL = 78, 65            # bars a session; the bar closing at 15:00 is index 65
BP, CENT = 0.0002, 0.01
SIZE_USD, WINNER_USD = 25_000.0, 254.0
MIN_RISK = 0.001


def load_5m(sym: str) -> pd.DataFrame | None:
    f = CACHE / f"{sym}.parquet"
    if f.exists():
        b = pd.read_parquet(f)
    else:
        from tradepro_strategies.daily_bars import load_bars
        b = load_bars(sym, "5m")
    if b is None or not len(b):
        return None
    b = b[["open", "high", "low", "close", "volume"]].astype(float)
    b.index = pd.to_datetime(b.index, utc=True).tz_convert("America/New_York")
    b = b[~b.index.duplicated(keep="last")].sort_index()
    return b.between_time("09:30", "15:55")


def sessions(sym: str) -> dict:
    """{date: 78×5 array (o,h,l,c,v)} for sessions with at least 70 bars."""
    b = load_5m(sym)
    out = {}
    if b is None:
        return out
    slot = ((b.index.hour * 60 + b.index.minute) - 570) // 5
    for d, g in b.groupby(b.index.date):
        d = pd.Timestamp(d)
        if d < START - pd.Timedelta(days=45) or d > END or len(g) < 70:
            continue
        a = np.full((NB, 5), np.nan)
        s = slot[b.index.get_indexer(g.index)]
        a[s] = g.to_numpy()
        if np.isnan(a[0, 0]):
            continue
        for i in range(1, NB):                      # a missing bar: previous close, no volume
            if np.isnan(a[i, 3]):
                a[i, :4], a[i, 4] = a[i - 1, 3], 0.0
        out[d] = a
    return out


def daily(sym: str) -> pd.DataFrame:
    from tradepro_strategies.daily_bars import load_bars
    b = load_bars(sym, "1d")
    idx = pd.to_datetime([str(t)[:10] for t in b.index])
    d = pd.DataFrame({"close": b["close"].astype(float).to_numpy(), "high": b["high"].astype(float).to_numpy()}, index=idx)
    d = d[~d.index.duplicated(keep="last")].sort_index()
    d["prev_close"] = d.close.shift(1)
    d["hi20"] = d.high.rolling(20).max().shift(1)
    d["sma200"] = d.close.rolling(200).mean().shift(1)
    d["sma50"] = d.close.rolling(50).mean().shift(1)
    return d


def prepare() -> tuple[dict, dict]:
    p = os.path.expanduser("~/.tradepro/research/earnings_history.json")
    earn = json.load(open(p)) if os.path.exists(p) else {}
    ref, rd = sessions(REF), daily(REF)
    data, info = {}, {"sessions": {}, "earnings_covered": []}
    for sym in NAMES:
        ss, dd = sessions(sym), daily(sym)
        days = sorted(ss)
        ov = {n: pd.Series({d: ss[d][:n, 4].sum() for d in days}) for n in (3, 6)}
        avg = {n: ov[n].rolling(20).mean().shift(1) for n in (3, 6)}
        ew = {(pd.Timestamp(x).isocalendar()[0], pd.Timestamp(x).isocalendar()[1]) for x in (earn.get(sym) or [])}
        if ew:
            info["earnings_covered"].append(sym)
        rows = []
        for d in days:
            if d < START or d not in ref or d not in dd.index or d not in rd.index:
                continue
            a, pc, rpc = ss[d], dd.prev_close.get(d), rd.prev_close.get(d)
            if not (pc and pc > 0 and rpc and rpc > 0) or not np.isfinite(avg[6].get(d, np.nan)):
                continue
            tp = (a[:, 1] + a[:, 2] + a[:, 3]) / 3
            cv = np.cumsum(a[:, 4])
            vwap = np.where(cv > 0, np.cumsum(tp * a[:, 4]) / np.where(cv > 0, cv, 1), a[:, 3])
            near = False
            for lvl in (dd.hi20.get(d), dd.sma200.get(d)):
                if lvl and np.isfinite(lvl) and abs(pc / lvl - 1) <= 0.02:
                    near = True
            volr = {n: float(ov[n][d] / avg[n][d]) if avg[n][d] > 0 else np.nan for n in (3, 6)}
            rows.append({"date": d, "a": a, "vwap": vwap, "ref": ref[d][:, 3] / rpc - 1, "volr": volr, "near": near,
                         "news": bool(abs(a[0, 0] / pc - 1) > 0.03 or volr[6] > 1.5),
                         "earn_week": (d.isocalendar()[0], d.isocalendar()[1]) in ew if ew else None,
                         "above50": bool(pc > dd.sma50.get(d)) if np.isfinite(dd.sma50.get(d, np.nan)) else None})
        data[sym] = rows
        info["sessions"][sym] = {"n": len(rows), "first": str(rows[0]["date"].date()) if rows else None,
                                 "last": str(rows[-1]["date"].date()) if rows else None}
    return data, info


def run_exit(a, i, side, stop, target):
    """Entry at the open of bar i+1. Returns (entry, exit, exit_bar) or None."""
    e = a[i + 1, 0]
    if (e - stop) * side <= 0 or abs(e - stop) / e < MIN_RISK:
        return None
    for j in range(i + 1, NB):
        o, h, l = a[j, 0], a[j, 1], a[j, 2]
        if j > i + 1 and (o - stop) * side <= 0:
            return e, o, j
        if (l <= stop) if side > 0 else (h >= stop):
            return e, stop, j
        if target is not None and ((h >= target) if side > 0 else (l <= target)):
            return e, target, j
    return e, a[NB - 1, 3], NB - 1


def trade(s, sym, i, side, stop, target, skipped):
    r = run_exit(s["a"], i, side, stop, target)
    if r is None:
        skipped[0] += 1
        return None
    e, x, j = r
    pnl = side * (x - e) - BP * (e + x) - 2 * CENT
    return {"sym": sym, "date": s["date"], "bar": i + 1, "R": pnl / abs(e - stop), "pct": pnl / e,
            "news": s["news"], "earn_week": s["earn_week"], "above50": s["above50"]}


def breakout(s, sym, side, orb, tgt, stop_mode, f_vwap, f_ref, f_vol, skipped):
    a = s["a"]
    hi, lo = a[:orb, 1].max(), a[:orb, 2].min()
    rng = hi - lo
    if rng <= 0 or (f_vol and not s["volr"][orb] > 1):
        return None
    c = a[:, 3]
    ok = (c > hi) if side > 0 else (c < lo)
    if f_vwap:
        ok &= (c > s["vwap"]) if side > 0 else (c < s["vwap"])
    if f_ref:
        ok &= (s["ref"] > 0) if side > 0 else (s["ref"] < 0)
    idx = np.flatnonzero(ok[orb:LAST_SIGNAL + 1])
    if not len(idx):
        return None
    i = orb + int(idx[0])
    far = lo if side > 0 else hi
    stop = far if stop_mode == "far" else (hi + lo) / 2
    e = a[i + 1, 0]
    return trade(s, sym, i, side, stop, None if tgt is None else e + side * tgt * rng, skipped)


def fade(s, sym, orb, tgt, window, f_ref, f_daily, skipped):
    a = s["a"]
    hi, lo = a[:orb, 1].max(), a[:orb, 2].min()
    rng = hi - lo
    if rng <= 0 or (f_daily and not s["near"]):
        return None
    br = np.flatnonzero(a[orb:LAST_SIGNAL + 1, 1] > hi)
    if not len(br):
        return None
    b = orb + int(br[0])
    last = min(b + window, LAST_SIGNAL)
    ok = a[b:last + 1, 3] < s["vwap"][b:last + 1]
    if f_ref:
        ok &= s["ref"][b:last + 1] <= 0.001
    idx = np.flatnonzero(ok)
    if not len(idx):
        return None
    i = b + int(idx[0])
    e = a[i + 1, 0]
    return trade(s, sym, i, -1, a[b:i + 1, 1].max(), None if tgt is None else e - tgt * rng, skipped)


def collect(data, fn, *args) -> tuple[pd.DataFrame, int]:
    skipped, rows = [0], []
    for sym, ss in data.items():
        for s in ss:
            t = fn(s, sym, *args, skipped)
            if t:
                rows.append(t)
    return pd.DataFrame(rows), skipped[0]


def day_t(t: pd.DataFrame):
    m = t.groupby("date").R.mean()
    sd = m.std(ddof=1)
    return round(float(m.mean() / (sd / math.sqrt(len(m)))), 2) if len(m) > 2 and sd > 0 else None


def streak(t: pd.DataFrame) -> int:
    best = cur = 0
    for x in t.sort_values(["date", "bar"]).R:
        cur = cur + 1 if x < 0 else 0
        best = max(best, cur)
    return best


def block(t: pd.DataFrame) -> dict:
    if not len(t):
        return {"n": 0}
    w = t[t.R > 0]
    return {"n": len(t), "days": int(t.date.nunique()), "mean_R": round(float(t.R.mean()), 3), "t_day_block": day_t(t),
            "win_pct": round(100 * float((t.R > 0).mean()), 1), "mean_move_pct": round(100 * float(t.pct.mean()), 3),
            "median_winner_usd_at_25k": round(float(w.pct.median() * SIZE_USD), 0) if len(w) else None,
            "worst_losing_streak": streak(t)}


def full(t: pd.DataFrame, lo=START, hi=END) -> dict:
    if not len(t):
        return {"all": {"n": 0}}
    mid = lo + (hi - lo) / 2
    out = {"all": block(t), "first_half": block(t[t.date < mid]), "second_half": block(t[t.date >= mid]),
           "by_name": {s: block(g) for s, g in t.groupby("sym")}}
    out["names_positive"] = sum(1 for b in out["by_name"].values() if b["mean_R"] > 0)
    return out


def gates(r: dict, min_n: int) -> dict:
    a = r["all"]
    if not a.get("n"):
        return {"verdict": "FAIL", "T6": False}
    g = {"T1": a["mean_R"] >= 0.15, "T2": (a["t_day_block"] or 0) >= 2,
         "T3": all(r[h].get("n") and r[h]["mean_R"] > 0 for h in ("first_half", "second_half")),
         "T4": r["names_positive"] >= 4, "T5": (a["median_winner_usd_at_25k"] or 0) > WINNER_USD, "T6": a["n"] >= min_n}
    g["verdict"] = "PASS" if all(g.values()) else "FAIL"
    return g


def splits(t: pd.DataFrame) -> dict:
    out = {}
    for k in ("news", "earn_week", "above50"):
        v = t.dropna(subset=[k]) if len(t) else t
        out[k] = {"yes": block(v[v[k] == True]) if len(v) else {"n": 0},      # noqa: E712
                  "no": block(v[v[k] == False]) if len(v) else {"n": 0}}      # noqa: E712
    return out


def versus(a: pd.DataFrame, plain: pd.DataFrame) -> dict:
    """Mean R of a filtered version less the plain setup's, Welch t over day means."""
    if not len(a) or not len(plain):
        return {"n": len(a)}
    x, y = a.groupby("date").R.mean(), plain.groupby("date").R.mean()
    se = math.sqrt(x.var(ddof=1) / len(x) + y.var(ddof=1) / len(y)) if len(x) > 2 and len(y) > 2 else 0
    return {"n": len(a), "mean_R": round(float(a.R.mean()), 3), "plain_mean_R": round(float(plain.R.mean()), 3),
            "difference": round(float(a.R.mean() - plain.R.mean()), 3),
            "t_day_means": round(float((x.mean() - y.mean()) / se), 2) if se > 0 else None}


def spearman(x, y):
    x, y = pd.Series(x), pd.Series(y)
    ok = x.notna() & y.notna()
    return round(float(x[ok].rank().corr(y[ok].rank())), 2) if ok.sum() > 5 else None


def search(data, name: str, versions: dict, base_key) -> dict:
    res = {}
    for key, (fn, args) in versions.items():
        t, _ = collect(data, fn, *args)
        if not len(t):
            res[key] = (None, None, t)
            continue
        res[key] = (t[t.date < HOLDOUT], t[t.date >= HOLDOUT], t)
    S = {k: (block(v[0]) if v[0] is not None else {"n": 0}) for k, v in res.items()}
    H = {k: (block(v[1]) if v[1] is not None else {"n": 0}) for k, v in res.items()}
    elig = {k: b for k, b in S.items() if b.get("n", 0) >= 100 and b.get("t_day_block") is not None}
    out = {"versions": len(versions), "eligible_100_trades": len(elig),
           "positive_in_search_period": sum(1 for b in elig.values() if b["mean_R"] > 0),
           "t_of_2_or_more_in_search_period": sum(1 for b in elig.values() if b["t_day_block"] >= 2),
           "rank_correlation_search_vs_holdout_mean_R": spearman([S[k].get("mean_R") for k in versions], [H[k].get("mean_R") for k in versions])}
    if not elig:
        out["chosen"] = None
        return out
    best = max(elig, key=lambda k: elig[k]["t_day_block"])
    hold = res[best][1]
    r = full(hold, HOLDOUT, END)
    out["chosen"] = {"version": str(best), "search_period": S[best], "holdout": r, "holdout_gates": gates(r, 50)}
    out["base_version"] = {"version": str(base_key), "search_period": S[base_key], "holdout": H[base_key]}
    out["top5_by_search_t"] = [{"version": str(k), "search": {x: S[k][x] for x in ("n", "mean_R", "t_day_block")},
                                "holdout": {x: H[k].get(x) for x in ("n", "mean_R", "t_day_block")}}
                               for k in sorted(elig, key=lambda k: -elig[k]["t_day_block"])[:5]]
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args(argv)
    data, info = prepare()
    if a.dry:
        n = {}
        for nm, (fn, args) in {"breakout_long": (breakout, (1, 6, 2, "far", True, True, True)),
                               "breakdown_short": (breakout, (-1, 6, 2, "far", True, True, True)),
                               "fade": (fade, (6, 2, 12, True, True))}.items():
            t, sk = collect(data, fn, *args)
            n[nm] = {"trades": len(t), "skipped_small_risk": sk}
        print(json.dumps({**info, "counts_only": n}, indent=1))
        return 0
    out = {"gates": "ORB_VWAP_SECTOR_GATES_V1.md", **info, "setups": {}, "variations": {}}
    B = [False, True]
    for nm, side in (("breakout_long", 1), ("breakdown_short", -1)):
        base, sk = collect(data, breakout, side, 6, 2, "far", True, True, True)
        plain, _ = collect(data, breakout, side, 6, 2, "far", False, False, False)
        r = full(base)
        only = {"vwap": (True, False, False), "sector": (False, True, False), "volume": (False, False, True)}
        out["setups"][nm] = {"registered": r, "gates": gates(r, 100), "skipped_small_risk": sk, "splits": splits(base),
                             "plain_setup": full(plain), "plain_splits": splits(plain),
                             "filter_contribution": {**{k: versus(collect(data, breakout, side, 6, 2, "far", *f)[0], plain) for k, f in only.items()},
                                                     "all_three": versus(base, plain)},
                             "opening_range_15min_sensitivity": full(collect(data, breakout, side, 3, 2, "far", True, True, True)[0])["all"]}
        vs = {(orb, tg, st, fv, fr, fo): (breakout, (side, orb, tg, st, fv, fr, fo))
              for orb, tg, st, fv, fr, fo in itertools.product((3, 6), (1, 2, None), ("far", "mid"), B, B, B)}
        out["variations"][nm] = {"key": "(opening-range bars, target × range, stop, vwap, sector, volume)",
                                 **search(data, nm, vs, (6, 2, "far", True, True, True))}
    base, sk = collect(data, fade, 6, 2, 12, True, True)
    plain, _ = collect(data, fade, 6, 2, 12, False, False)
    r = full(base)
    out["setups"]["failed_breakout_fade"] = {
        "registered": r, "gates": gates(r, 100), "skipped_small_risk": sk, "splits": splits(base),
        "plain_setup": full(plain), "plain_splits": splits(plain),
        "filter_contribution": {"sector": versus(collect(data, fade, 6, 2, 12, True, False)[0], plain),
                                "daily": versus(collect(data, fade, 6, 2, 12, False, True)[0], plain), "both": versus(base, plain)},
        "opening_range_15min_sensitivity": full(collect(data, fade, 3, 2, 12, True, True)[0])["all"]}
    vs = {(orb, tg, w, fr, fd): (fade, (orb, tg, w, fr, fd)) for orb, tg, w, fr, fd in itertools.product((3, 6), (1, 2, None), (12, 24), B, B)}
    out["variations"]["failed_breakout_fade"] = {"key": "(opening-range bars, target × range, window bars, sector, daily)",
                                                 **search(data, "fade", vs, (6, 2, 12, True, True))}
    f = Path(__file__).resolve().parents[1] / "orb_vwap_sector_v1_result.json"
    f.write_text(json.dumps(out, indent=1, default=str))
    print("wrote", f)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
