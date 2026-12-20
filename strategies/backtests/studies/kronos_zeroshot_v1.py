"""KRONOS_ZEROSHOT_V1: does a pre-trained candlestick model rank our names?

Three steps, because the model needs torch and the desk's environment has none:

    python backtests/studies/kronos_zeroshot_v1.py export      # desk venv: bars -> private cache
    python backtests/studies/kronos_zeroshot_v1.py forecast    # model venv: sample paths
    python backtests/studies/kronos_zeroshot_v1.py evaluate [--write]   # desk venv: gates

Gates and method: strategies/KRONOS_ZEROSHOT_V1.md, committed before this file
drew a forecast. The owner's list names and trades stay in ~/.cache/tradepro:
only counts and averages reach the result file.
"""
from __future__ import annotations

import json
import math
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CACHE = Path(os.path.expanduser("~/.cache/tradepro/kronos"))
PANEL, NAMES, FC_DIR = CACHE / "panel.parquet", CACHE / "names.json", CACHE / "forecasts"
OUT = ROOT / "backtests" / "kronos_zeroshot_v1_result.json"
TRADES = Path(os.path.expanduser("~/.cache/tradepro/owner_history/trades_2026.csv"))

BENCH = ["SPY", "QQQ", "XLK", "XLF", "XLE", "XLV", "XLI", "XLY", "XLP", "XLU", "XLB", "XLRE", "XLC", "SMH", "SOXX"]
CONTEXT, PATHS, HORIZON, H5 = 400, 20, 20, 5
SEED = 20261220
PRIMARY_FROM, SECONDARY_FROM = pd.Timestamp("2025-09-01"), pd.Timestamp("2023-01-01")
MIN_NAMES, COST_SPREAD, NW_LAGS, MOM = 20, 0.20, 4, 63
KRONOS_COMMIT = "67b630e6"


# ── step 1: bars ────────────────────────────────────────────────────────────
def export() -> None:
    sys.path.insert(0, str(ROOT))
    from tradepro_strategies import daily_bars as DB
    from tradepro_strategies import desk_verdict as DV
    from tradepro_strategies import universe as U
    from tradepro_strategies.cli.push_to_api import load_credentials

    base, token = load_credentials()
    lists, note = DV.read_lists(base, token)
    if not lists:
        raise SystemExit(f"the owner's lists could not be read: {note}")
    mine = sorted({s for l in lists for s in l["symbols"]} - set(BENCH))
    harvest = sorted(set(U.universe_symbols()) - set(BENCH))
    own = owner_entries()
    rows, missing = [], []
    for sym in sorted(set(mine) | set(harvest) | set(BENCH) | set(own["sym"])):
        b = DB.load_bars(sym, "1d", lookback_days=2400, fetched_by="kronos_zeroshot_v1")
        if b is None or not len(b):
            missing.append(sym)
            continue
        b = b[["open", "high", "low", "close", "volume", "adj_factor"]].copy()
        b["date"] = pd.to_datetime(b.index).tz_convert("UTC").normalize().tz_localize(None)  # stamps are 04:00, 13:30 or 14:30 UTC: the UTC date is the session
        b["sym"] = sym
        rows.append(b.drop_duplicates("date", keep="last").reset_index(drop=True))
    CACHE.mkdir(parents=True, exist_ok=True)
    own.to_parquet(CACHE / "owner_entries.parquet")
    pd.concat(rows, ignore_index=True).to_parquet(PANEL)
    NAMES.write_text(json.dumps({"lists": mine, "harvest": harvest, "missing": missing}))
    print(f"lists {len(mine)} · harvest {len(harvest)} · no bars {len(missing)} · rows {sum(map(len, rows))}")


def owner_entries() -> pd.DataFrame:
    """The owner's stock and fund buys that opened a position since 1 July 2026,
    one row per name per day. Private: written only to the cache."""
    sys.path.insert(0, str(HERE))
    import owner_history_v1 as OH
    if not TRADES.exists():
        return pd.DataFrame(columns=["sym", "date", "price", "broker_close"])
    e = pd.DataFrame([x for x in OH.read_report(TRADES)
                      if x["cls"] == "STK" and x["oc"] == "O" and x["qty"] > 0 and not x["book"]
                      and x["ccy"] == "USD" and x["date"] >= "2026-07-01"])
    if not len(e):
        return pd.DataFrame(columns=["sym", "date", "price", "broker_close"])
    e["val"] = e["qty"] * e["px"]
    g = e.groupby(["sym", "date"]).agg(val=("val", "sum"), qty=("qty", "sum"), broker_close=("broker_close", "last")).reset_index()
    g["price"] = g["val"] / g["qty"]
    g["date"] = pd.to_datetime(g["date"])
    return g[["sym", "date", "price", "broker_close"]]


def week_ends(cal: pd.DatetimeIndex) -> pd.DatetimeIndex:
    s = pd.Series(cal, index=cal)
    return pd.DatetimeIndex(s.groupby([cal.isocalendar().year.to_numpy(), cal.isocalendar().week.to_numpy()]).max().sort_values())


# ── step 2: forecasts (model venv; imports torch) ───────────────────────────
def forecast(argv: list[str]) -> None:
    import time
    import torch
    sys.path.insert(0, str(CACHE / "Kronos"))
    from model import Kronos, KronosTokenizer
    from model.kronos import auto_regressive_inference, calc_time_stamps

    which = argv[0] if argv else "lists"            # lists | harvest
    window = argv[1] if len(argv) > 1 else "primary"  # primary | secondary
    extra = [pd.Timestamp(d) for d in argv[2].split(",")] if len(argv) > 2 else []
    dev = "mps" if torch.backends.mps.is_available() else "cpu"
    tok = KronosTokenizer.from_pretrained("NeoQuasar/Kronos-Tokenizer-base").to(dev).eval()
    mdl = Kronos.from_pretrained("NeoQuasar/Kronos-small").to(dev).eval()

    panel = pd.read_parquet(PANEL)
    names = json.loads(NAMES.read_text())
    want = names["lists"] if which == "lists" else sorted(set(names["harvest"]) - set(names["lists"]))
    by = {s: g.sort_values("date").reset_index(drop=True) for s, g in panel.groupby("sym")}
    cal = pd.DatetimeIndex(by["SPY"]["date"])
    ends = week_ends(cal)
    if window == "primary":
        dates = [d for d in ends if d >= PRIMARY_FROM]
    elif window == "secondary":
        dates = [d for d in ends if SECONDARY_FROM <= d < PRIMARY_FROM]
    else:
        dates = []
    dates = sorted(set(dates) | set(extra))
    only = None
    if which == "owner":                             # the close before each of the owner's entries
        ent = pd.read_parquet(CACHE / "owner_entries.parquet")
        only = {}
        for _, e in ent.iterrows():
            pos = cal.searchsorted(e["date"])
            if 0 < pos <= len(cal):
                only.setdefault(cal[pos - 1], set()).add(e["sym"])
        dates, want = sorted(only), sorted(set(ent["sym"]))
    FC_DIR.mkdir(parents=True, exist_ok=True)
    cols = ["open", "high", "low", "close", "volume", "amount"]
    for d in dates:
        f = FC_DIR / f"{which}_{d:%Y%m%d}.parquet"
        if f.exists():
            continue
        t0 = time.time()
        pos = cal.get_indexer([d])[0]
        fut = cal[pos + 1: pos + 1 + HORIZON]
        if len(fut) < HORIZON:                       # the calendar past the last bar: business days
            fut = fut.append(pd.bdate_range(d + pd.Timedelta(days=1), periods=40)[len(fut):HORIZON] if len(fut) == 0
                             else pd.bdate_range(fut[-1] + pd.Timedelta(days=1), periods=HORIZON - len(fut)))
        xs, stamps, scale, syms, last = [], [], [], [], []
        for s in want:
            g = by.get(s)
            if g is None or (only is not None and s not in only[d]):
                continue
            g = g[g["date"] <= d]
            if len(g) < CONTEXT or g["date"].iloc[-1] != d:
                continue
            g = g.tail(CONTEXT).copy()
            g["amount"] = g["volume"] * g[["open", "high", "low", "close"]].mean(axis=1)
            x = g[cols].to_numpy(dtype=np.float32)
            if not np.isfinite(x).all():
                continue
            m, sd = x.mean(axis=0), x.std(axis=0)
            xs.append(np.clip((x - m) / (sd + 1e-5), -5, 5))
            stamps.append(calc_time_stamps(pd.Series(g["date"].to_numpy())).to_numpy(dtype=np.float32))
            scale.append((m[3], sd[3]))
            syms.append(s)
            last.append(float(g["close"].iloc[-1]))
        if not syms:
            continue
        ystamp = calc_time_stamps(pd.Series(fut)).to_numpy(dtype=np.float32)
        torch.manual_seed(SEED + int(d.strftime("%Y%m%d")))
        out = []
        B = int(os.environ.get("KRONOS_BATCH", "16"))
        for i in range(0, len(syms), B):
            x = torch.from_numpy(np.repeat(np.stack(xs[i:i + B]), PATHS, axis=0)).to(dev)
            xst = torch.from_numpy(np.repeat(np.stack(stamps[i:i + B]), PATHS, axis=0)).to(dev)
            yst = torch.from_numpy(np.repeat(ystamp[None], x.shape[0], axis=0)).to(dev)
            z = auto_regressive_inference(tok, mdl, x, xst, yst, 512, HORIZON, clip=5, T=1.0, top_k=0, top_p=0.9, sample_count=1)
            out.append(z[:, -HORIZON:, 3].reshape(-1, PATHS, HORIZON))
        z = np.concatenate(out)                      # names × paths × steps, normalised close
        rows = []
        for k, s in enumerate(syms):
            px = z[k] * (scale[k][1] + 1e-5) + scale[k][0]
            px = np.where(px > 0, px, np.nan)
            full = np.concatenate([np.full((PATHS, 1), last[k]), px], axis=1)
            lr = np.diff(np.log(full), axis=1)
            r20, r5 = px[:, -1] / last[k] - 1, px[:, H5 - 1] / last[k] - 1
            rows.append({"sym": s, "date": d, "med5": float(np.nanmedian(r5)), "med20": float(np.nanmedian(r20)),
                         "up20": float(np.nanmean(r20 > 0)), "vol_x": float(np.nanstd(np.log1p(r20), ddof=1) / math.sqrt(HORIZON)),
                         "vol_w": float(np.nanmean(np.nanstd(lr, axis=1, ddof=1))), "bad_paths": int(np.isnan(px).any(axis=1).sum())})
        pd.DataFrame(rows).to_parquet(f)
        print(f"{which} {d:%Y-%m-%d} {len(syms)} names {time.time() - t0:.0f}s", flush=True)


# ── step 3: the gates ───────────────────────────────────────────────────────
def nw_t(x: np.ndarray, lags: int = NW_LAGS) -> float | None:
    x = np.asarray(x, float)
    x = x[np.isfinite(x)]
    n = len(x)
    if n < 10:
        return None
    e = x - x.mean()
    v = (e @ e) / n
    for k in range(1, min(lags, n - 1) + 1):
        v += 2 * (1 - k / (lags + 1)) * (e[k:] @ e[:-k]) / n
    return None if v <= 0 else float(x.mean() / math.sqrt(v / n))


def plain_t(x: np.ndarray) -> float | None:
    x = np.asarray(x, float)
    x = x[np.isfinite(x)]
    return None if len(x) < 10 or x.std(ddof=1) == 0 else float(x.mean() / (x.std(ddof=1) / math.sqrt(len(x))))


def stat(x) -> dict:
    x = np.asarray(x, float)
    x = x[np.isfinite(x)]
    r = lambda v: None if v is None else round(v, 4)  # noqa: E731
    return {"weeks": int(len(x)), "mean": r(float(x.mean())) if len(x) else None, "t_nw": r(nw_t(x)), "t_plain": r(plain_t(x))}


def frames():
    panel = pd.read_parquet(PANEL)
    panel["tr"] = panel["close"] * panel["adj_factor"]
    TR = panel.pivot(index="date", columns="sym", values="tr").sort_index()
    C = panel.pivot(index="date", columns="sym", values="close").sort_index()
    cal = TR["SPY"].dropna().index
    return TR.reindex(cal), C.reindex(cal), cal


def sp(a: pd.Series, b: pd.Series) -> float:
    """Spearman rank correlation (no scipy in the desk environment)."""
    return float(a.rank().corr(b.rank()))


def weekly(fc: pd.DataFrame, TR: pd.DataFrame, C: pd.DataFrame, h: int, col: str, rng: np.random.Generator) -> pd.DataFrame:
    """One row per week: the measures for forecast column `col` at horizon h."""
    fwd = TR.shift(-h) / TR - 1
    ex = (fwd.sub(fwd["SPY"], axis=0)) * 100
    mom = TR / TR.shift(MOM) - 1
    out = []
    for d, g in fc.groupby("date"):
        if d not in ex.index:
            continue
        g = g.set_index("sym")
        y = ex.loc[d].reindex(g.index)
        m = mom.loc[d].reindex(g.index)
        ok = y.notna() & g[col].notna() & m.notna()
        if ok.sum() < MIN_NAMES:
            out.append({"date": d, "n": int(ok.sum()), "dropped": True})
            continue
        f, y, m = g.loc[ok, col], y[ok], m[ok]
        fr, mr = f.rank(), m.rank()
        resid = fr - (np.polyfit(mr, fr, 1)[0] * mr + np.polyfit(mr, fr, 1)[1])
        q = max(1, len(f) // 5)
        order = f.sort_values().index
        morder = m.sort_values().index
        out.append({"date": d, "n": int(ok.sum()), "dropped": False,
                    "ic": sp(f, y), "ic_mom": sp(m, y),
                    "ic_resid": sp(resid, y),
                    "ic_random": float(np.mean([sp(pd.Series(rng.permutation(len(y)), index=y.index), y) for _ in range(200)])),
                    "spread": y[order[-q:]].mean() - y[order[:q]].mean() - COST_SPREAD,
                    "spread_mom": y[morder[-q:]].mean() - y[morder[:q]].mean() - COST_SPREAD,
                    "top": y[order[-q:]].mean(), "bottom": y[order[:q]].mean(), "all": y.mean()})
    return pd.DataFrame(out)


def vol_block(fc: pd.DataFrame, C: pd.DataFrame) -> dict:
    lr = np.log(C / C.shift(1))
    naive, real = lr.rolling(HORIZON).std(), lr.rolling(HORIZON).std().shift(-HORIZON)
    rows = []
    for (d, s), r in fc.set_index(["date", "sym"]).iterrows():
        if d in real.index and s in real.columns and np.isfinite(real.at[d, s]) and np.isfinite(naive.at[d, s]):
            rows.append((r["vol_x"], r["vol_w"], naive.at[d, s], real.at[d, s]))
    if not rows:
        return {"n": 0}
    a = np.array(rows) * 100
    mae = lambda k: float(np.nanmean(np.abs(a[:, k] - a[:, 3])))  # noqa: E731
    return {"n": len(a), "mae_kronos_pct": round(mae(0), 4), "mae_kronos_within_path_pct": round(mae(1), 4),
            "mae_naive_pct": round(mae(2), 4), "kronos_vs_naive_pct": round((mae(0) / mae(2) - 1) * 100, 2),
            "within_path_vs_naive_pct": round((mae(1) / mae(2) - 1) * 100, 2),
            "mean_realised_pct": round(float(a[:, 3].mean()), 4), "mean_kronos_pct": round(float(np.nanmean(a[:, 0])), 4),
            "mean_naive_pct": round(float(a[:, 2].mean()), 4)}


def block(fc: pd.DataFrame, TR, C, seed: int) -> dict:
    if not len(fc):
        return {"weeks": 0}
    out = {}
    for h, col in ((HORIZON, "med20"), (H5, "med5")):
        w = weekly(fc, TR, C, h, col, np.random.default_rng(seed))
        kept = w[~w["dropped"]] if len(w) else w
        if not len(kept):
            out[f"h{h}"] = {"weeks": 0, "weeks_dropped": int(len(w))}
            continue
        half = len(kept) // 2
        out[f"h{h}"] = {
            "weeks": int(len(kept)), "weeks_dropped": int(w["dropped"].sum()), "names_per_week": round(float(kept["n"].mean()), 1),
            "first": f"{kept['date'].min():%Y-%m-%d}", "last": f"{kept['date'].max():%Y-%m-%d}",
            "rank_ic": stat(kept["ic"]), "rank_ic_momentum": stat(kept["ic_mom"]), "rank_ic_random": stat(kept["ic_random"]),
            "rank_ic_after_momentum": stat(kept["ic_resid"]),
            "spread_after_cost_pts": stat(kept["spread"]), "spread_momentum_after_cost_pts": stat(kept["spread_mom"]),
            "top_fifth_excess_pts": round(float(kept["top"].mean()), 3), "bottom_fifth_excess_pts": round(float(kept["bottom"].mean()), 3),
            "all_names_excess_pts": round(float(kept["all"].mean()), 3),
            "rank_ic_first_half": round(float(kept["ic"].iloc[:half].mean()), 4), "rank_ic_second_half": round(float(kept["ic"].iloc[half:].mean()), 4),
            "weeks_ic_positive_pct": round(float((kept["ic"] > 0).mean() * 100), 1)}
    out["volatility"] = vol_block(fc, C)
    return out


def owner_trades(TR, C, cal) -> dict:
    """Counts and averages only. No ticker, price or amount leaves this function."""
    f = sorted(FC_DIR.glob("owner_*.parquet"))
    if not f:
        return {"note": "not run"}
    fc = pd.concat(map(pd.read_parquet, f), ignore_index=True)
    ent = pd.read_parquet(CACHE / "owner_entries.parquet")
    rows = []
    for _, e in ent.iterrows():
        pos = cal.searchsorted(e["date"])
        if pos == 0 or e["sym"] not in C.columns:
            continue
        prev = cal[pos - 1]
        v = fc[(fc["sym"] == e["sym"]) & (fc["date"] == prev)]
        if not len(v):
            continue
        done = pos + HORIZON < len(cal)
        later = C[e["sym"]].iloc[pos + HORIZON] if done else np.nan
        k = C[e["sym"]].iloc[pos] / e["broker_close"] if e["broker_close"] else 1.0
        if np.isfinite(k) and not 0.8 < k < 1.25:    # a split since the fill: the store's closes are split-adjusted
            e = e.copy()
            e["price"] *= k
        rows.append({"med20": v["med20"].iloc[0] * 100, "up20": v["up20"].iloc[0] * 100, "done": done,
                     "win": bool(later > e["price"]) if done else None})
    d = pd.DataFrame(rows)
    if not len(d):
        return {"entries": int(len(ent)), "with_a_forecast": 0}
    grp = lambda x: {"n": int(len(x)), "mean_forecast_20_pct": round(float(x["med20"].mean()), 2) if len(x) else None,  # noqa: E731
                     "mean_share_of_paths_up_pct": round(float(x["up20"].mean()), 1) if len(x) else None,
                     "forecast_positive_pct": round(float((x["med20"] > 0).mean() * 100), 1) if len(x) else None}
    done = d[d["done"]]
    return {"entries": int(len(ent)), "with_a_forecast": int(len(d)), "winners": grp(done[done["win"] == True]),  # noqa: E712
            "losers": grp(done[done["win"] == False]), "under_20_sessions": grp(d[~d["done"]])}  # noqa: E712


def evaluate(write: bool) -> None:
    TR, C, cal = frames()
    names = json.loads(NAMES.read_text())
    load = lambda p: (pd.concat(map(pd.read_parquet, sorted(FC_DIR.glob(p))), ignore_index=True)  # noqa: E731
                      if list(FC_DIR.glob(p)) else pd.DataFrame(columns=["sym", "date", "med5", "med20", "up20", "vol_x", "vol_w", "bad_paths"]))
    mine, rest = load("lists_*.parquet"), load("harvest_*.parquet")
    both = pd.concat([mine, rest], ignore_index=True)
    harvest = both[both["sym"].isin(names["harvest"])]
    pri = lambda d: d[d["date"] >= PRIMARY_FROM]  # noqa: E731
    sec = lambda d: d[(d["date"] >= SECONDARY_FROM) & (d["date"] < PRIMARY_FROM)]  # noqa: E731

    def whole(win, k):
        """The wider list needs both forecast runs for a week: until they match, say so and give no number."""
        a, b = win(mine)["date"].nunique(), win(rest)["date"].nunique()
        if b < a or not a:
            return {"note": "forecasts not complete", "weeks_forecast": int(b), "weeks_needed": int(a)}
        return block(win(harvest), TR, C, k)

    res = {"study": "KRONOS_ZEROSHOT_V1", "model": "NeoQuasar/Kronos-small + Kronos-Tokenizer-base", "kronos_commit": KRONOS_COMMIT,
           "context_bars": CONTEXT, "paths": PATHS, "seed": SEED, "last_bar": f"{cal[-1]:%Y-%m-%d}",
           "names": {"lists": len(names["lists"]), "harvest": len(names["harvest"]), "no_bars": len(names["missing"]),
                     "lists_ever_forecast": int(mine["sym"].nunique()), "bad_paths": int(both["bad_paths"].sum()) if len(both) else 0},
           "primary_lists": block(pri(mine), TR, C, 1), "secondary_lists": block(sec(mine), TR, C, 2),
           "primary_harvest": whole(pri, 3), "secondary_harvest": whole(sec, 4),
           "owner_trades": owner_trades(TR, C, cal)}
    p = res["primary_lists"].get(f"h{HORIZON}", {})
    v = res["primary_lists"].get("volatility", {})
    if p.get("weeks"):
        ic, sp, rs = p["rank_ic"], p["spread_after_cost_pts"], p["rank_ic_after_momentum"]
        g = lambda t, lim: t is not None and t >= lim  # noqa: E731
        gates = [("G1", f"{ic['mean']} (t {ic['t_nw']})", ic["mean"] >= 0.03 and g(ic["t_nw"], 2.5)),
                 ("G2", f"{sp['mean']} pts (t {sp['t_nw']})", sp["mean"] > 0 and g(sp["t_nw"], 2.0)),
                 ("G3", f"{rs['mean']} (t {rs['t_nw']})", rs["mean"] >= 0.02 and g(rs["t_nw"], 2.0)),
                 ("G4", f"{p['rank_ic_first_half']} / {p['rank_ic_second_half']}", p["rank_ic_first_half"] > 0 and p["rank_ic_second_half"] > 0),
                 ("G5", f"{v.get('kronos_vs_naive_pct')}% vs naive", v.get("kronos_vs_naive_pct") is not None and v["kronos_vs_naive_pct"] <= -5)]
        res["gates"] = [{"id": i, "result": r, "pass": bool(ok)} for i, r, ok in gates]
        res["passed"] = sum(x["pass"] for x in res["gates"])
    print(json.dumps(res, indent=1))
    if write:
        OUT.write_text(json.dumps(res, indent=1) + "\n")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "export":
        export()
    elif cmd == "forecast":
        forecast(sys.argv[2:])
    elif cmd == "evaluate":
        evaluate("--write" in sys.argv)
    else:
        raise SystemExit(__doc__)
