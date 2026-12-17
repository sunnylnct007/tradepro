"""Exit rules for long-term holdings: does waiting get a better price?

Gates: strategies/LONG_HOLD_EXIT_GATES_V1.md (committed before this ran).

    python backtests/studies/long_hold_exit_v1.py [--dry]

Reads the `rotation_pit_v1` research cache and the golden daily store. Writes
only its own result file.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1])]
import technical_scan_v1 as ts  # noqa: E402

WAIT = 21
SPLIT, GRADE_FROM = np.datetime64("2022-01-01"), np.datetime64("2018-01-01")
EARNINGS = Path.home() / ".tradepro" / "research" / "earnings_history.json"


def vol_third(c, ok):
    """0, 1, 2 = calm, middle, volatile third of the valid names each day; -1 = none."""
    sd = c.pct_change(fill_method=None).rolling(60, min_periods=40).std().where(ok)
    r = sd.rank(axis=1, pct=True)
    return np.where(r.isna(), -1, np.minimum((r.fillna(0) * 3).to_numpy().astype(int), 2))


def forward_excess(c, ok, third, h):
    """(raw, excess over the same-volatility third) from each close to the h-th close after."""
    raw = (c.ffill(limit=h).shift(-h) / c - 1).where(c.shift(-h).notna().any(axis=1), np.nan).to_numpy()
    ex, okn = np.full(raw.shape, np.nan), ok.to_numpy()
    for k in range(3):
        m = (third == k) & okn & np.isfinite(raw)
        n = m.sum(axis=1)
        mean = np.where(m, raw, 0).sum(axis=1) / np.where(n >= 10, n, np.nan)
        ex = np.where(third == k, raw - mean[:, None], ex)
    return raw, ex


def rebound_days(c, v, drop=-.05, mult=2.0, within=5):
    """First higher close within `within` sessions of a capitulation-volume day."""
    ret = c.pct_change(fill_method=None).to_numpy()
    cap = (ret <= drop) & (v >= mult * v.shift(1).rolling(20).mean()).to_numpy()
    out, since = np.zeros(cap.shape, bool), np.full(cap.shape[1], 99)
    for d in range(cap.shape[0]):
        since = np.where(cap[d], 0, since + 1)
        hit = (since >= 1) & (since <= within) & (ret[d] > 0)
        out[d] = hit
        since = np.where(hit, 99, since)
    return out


def rejections(h, l, c):
    """Per level: the high reaches it, the close is under it and in the lower half of the range."""
    weak = (c <= (h + l) / 2) & (h > l)
    levels = {"50-day average": c.rolling(50).mean().shift(1), "200-day average": c.rolling(200).mean().shift(1),
              "60-day high": h.rolling(60).max().shift(5)}
    return {k: ((h >= x) & (c < x) & (c.shift(1) < x) & weak).to_numpy() for k, x in levels.items()}


def summary(e, raw, dates):
    g = np.isfinite(e) & np.isfinite(raw)
    e, raw, dates = e[g], raw[g], dates[g]
    if len(e) < 30:
        return {"n": int(len(e))}
    idx = pd.DatetimeIndex(dates)
    yr = pd.Series(e).groupby(idx.year).sum()
    tot = e.sum()
    a, b = e[dates < SPLIT], e[dates >= SPLIT]
    pct = lambda x: round(100 * float(np.mean(x)), 2) if len(x) else None  # noqa: E731
    return {"n": len(e), "excess_pct": pct(e), "t": round(ts.jack_t(e, idx.strftime("%Y-%m").to_numpy()), 2),
            "to_2021_pct": pct(a), "from_2022_pct": pct(b), "raw_pct": pct(raw),
            "raw_median_pct": round(100 * float(np.median(raw)), 2),
            "higher_after_waiting_pct": round(100 * float((raw > 0).mean()), 1),
            "worst_pct": round(100 * float(raw.min()), 1),
            "largest_year_share_pct": round(100 * float((yr / tot).max())) if tot else None}


def at(mask, ex, raw, dates, lo=None, hi=None):
    k = np.ones(len(dates), bool)
    k &= (dates >= lo) if lo is not None else True
    k &= (dates < hi) if hi is not None else True
    d, s = np.nonzero(mask & k[:, None])
    return summary(ex[d, s], raw[d, s], dates[d])


def wait_for(start, hit, c, ok, third, dates):
    """Sell at the first hit in the next WAIT sessions, else at the last of them."""
    cn, okn, T = c.ffill().to_numpy(), ok.to_numpy(), len(dates)
    E, R, D, sold = [], [], [], 0
    memo = {}
    for d, s in zip(*np.nonzero(start & okn)):
        if d + WAIT >= T or third[d, s] < 0:
            continue
        w = np.flatnonzero(hit[d + 1:d + WAIT + 1, s])
        x = d + 1 + w[0] if len(w) else d + WAIT
        sold += bool(len(w))
        key = (d, x, third[d, s])
        if key not in memo:
            m = (third[d] == third[d, s]) & okn[d]
            memo[key] = np.nanmean(cn[x, m] / cn[d, m] - 1) if m.sum() >= 10 else np.nan
        r = cn[x, s] / cn[d, s] - 1
        E.append(r - memo[key]); R.append(r); D.append(dates[d])
    out = summary(np.array(E), np.array(R), np.array(D))
    return {**out, "rejection_came_pct": round(100 * sold / max(len(E), 1), 1)}


def load_store():
    from tradepro_strategies.daily_bars import load_daily
    from tradepro_strategies.universe import poison_check, universe_symbols
    cols, dropped = {k: {} for k in "ohlc"}, []
    for s in universe_symbols():
        try:
            df = load_daily(s, require_ohlc=True, fetched_by="study-long-hold-exit")
        except Exception:  # noqa: BLE001 — a name that cannot be read is listed, not guessed
            df = None
        if df is None or len(df) < 320:
            dropped.append(s); continue
        f = df["adj_factor"].fillna(1.0).astype(float) if "adj_factor" in df.columns else 1.0
        x = pd.DataFrame({k: df[n].astype(float) * f for k, n in zip("ohlc", ("open", "high", "low", "close"))})
        x.index = pd.to_datetime([str(t)[:10] for t in df.index])
        x = x[~x.index.duplicated(keep="last")].sort_index()
        if not poison_check(x["c"].tolist(), df["volume"].fillna(0).astype(float).tolist())[0]:
            dropped.append(s); continue
        for k in "ohlc":
            cols[k][s] = x[k]
    P = {k: pd.DataFrame(v).sort_index().loc["2016-01-01":] for k, v in cols.items()}
    cal = P["c"]["SPY"].dropna().index
    return {k: v.reindex(cal) for k, v in P.items()}, dropped


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true", help="data and event counts only, no returns")
    ap.add_argument("--out", default=str(HERE.parent / "long_hold_exit_v1_result.json"))
    a = ap.parse_args(argv)

    A = ts.load()
    okA, _ = ts.valid(A)
    dA, thA = A["c"].index.to_numpy(), vol_third(A["c"], okA)
    reb = rebound_days(A["c"], A["v"]) & okA.to_numpy()
    loose = rebound_days(A["c"], A["v"], -.03, 1.5) & okA.to_numpy()

    P, dropped = load_store()
    c, jump = P["c"], P["c"].pct_change(fill_method=None).abs() > .35
    okB = c.notna() & (c.notna().cumsum() > 252) & ~(jump.astype(float).rolling(21, center=True, min_periods=1).max() > 0)
    dB, thB = c.index.to_numpy(), vol_third(c, okB)
    rej = {k: m & okB.to_numpy() for k, m in rejections(P["h"], P["l"], c).items()}
    anyrej = np.logical_or.reduce(list(rej.values()))
    mon = pd.Series(c.index.strftime("%Y-%m"), index=c.index)
    first = np.repeat((mon != mon.shift(1)).to_numpy()[:, None], c.shape[1], axis=1)
    info = {"part_a": {"names": A["c"].shape[1], "from": str(dA[0])[:10], "to": str(dA[-1])[:10],
                       "rebound_days": int(reb.sum()), "rebound_days_loose": int(loose.sum())},
            "parts_b_c": {"names": c.shape[1], "from": str(dB[0])[:10], "to": str(dB[-1])[:10], "dropped": len(dropped),
                          "rejections": {k: int(m.sum()) for k, m in rej.items()}, "any": int(anyrej.sum())}}
    if a.dry:
        print(json.dumps(info, indent=1)); return 0

    out = {"gates_file": "LONG_HOLD_EXIT_GATES_V1.md", "data": info, "A": {}, "B": {}, "C": {}}
    for h in (1, 2, 5, 10, 21):
        raw, ex = forward_excess(A["c"], okA, thA, h)
        r = {"2018_on": at(reb, ex, raw, dA, GRADE_FROM), "before_2018": at(reb, ex, raw, dA, None, GRADE_FROM)}
        if h == 5:
            r["volatile_third_2018_on"] = at(reb & (thA == 2), ex, raw, dA, GRADE_FROM)
            r["looser_day_2018_on"] = at(loose, ex, raw, dA, GRADE_FROM)
        out["A"][h] = r
    for h in (5, 10, 21):
        raw, ex = forward_excess(c, okB, thB, h)
        out["B"][h] = {"any": at(anyrej, ex, raw, dB), **{k: at(m, ex, raw, dB) for k, m in rej.items()}}
    out["C"]["month_start"] = wait_for(first, anyrej, c, okB, thB, dB)
    ga = rebound_days(c, pd.DataFrame(1.0, index=c.index, columns=c.columns), -.05, 0.0)
    out["C"]["after_any_5pct_fall_rebound"] = wait_for(ga, anyrej, c, okB, thB, dB)

    if EARNINGS.exists():
        out["sector_events"] = events(c, dB)
    x, p, b, w = out["A"][5]["2018_on"], out["A"][5]["before_2018"], out["B"][10]["any"], out["C"]["month_start"]
    G = {"A1": x["excess_pct"] >= .30, "A2": x["t"] >= 2,
         "A3": min(x["to_2021_pct"], x["from_2022_pct"], p["excess_pct"]) > 0,
         "A4": x["excess_pct"] > 0 and x["largest_year_share_pct"] <= 40,
         "B1": b["excess_pct"] <= -.30, "B2": b["t"] <= -2, "B3": max(b["to_2021_pct"], b["from_2022_pct"]) < 0,
         "C1": w["excess_pct"] >= .30, "C2": w["t"] >= 2, "C3": min(w["to_2021_pct"], w["from_2022_pct"]) > 0}
    out["gates"] = {k: bool(v) for k, v in G.items()}
    out["pass"] = {q: all(v for k, v in out["gates"].items() if k[0] == q) for q in "ABC"}
    Path(a.out).write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))
    return 0


def events(c, dates):
    """Moves of chip names after MU and NVDA results, from the last close before them."""
    E = json.loads(EARNINGS.read_text())
    E = E.get("history", E) if isinstance(E, dict) else {}
    chips = [s for s in ("MU", "NVDA", "AMD", "AVGO", "MRVL", "QCOM", "TXN", "ADI", "AMAT", "LRCX", "KLAC", "INTC", "WDC", "STX")
             if s in c.columns]
    out = {}
    for lead in ("MU", "NVDA"):
        days = sorted({str(x.get("date") if isinstance(x, dict) else x)[:10] for x in E.get(lead) or []})
        rows = []
        for d in days:
            i = int(np.searchsorted(dates, np.datetime64(d), side="right")) - 1   # both report after the close
            if i < 0 or i + 5 >= len(dates) or (np.datetime64(d) - dates[i]).astype("timedelta64[D]").astype(int) > 4:
                continue
            p = c[[s for s in chips if s != lead]]
            rows.append([float((p.iloc[i + k] / p.iloc[i] - 1).mean()) for k in (1, 5)])
        r = np.array(rows)
        out[lead] = {"events": len(rows)} if len(rows) < 5 else {
            "events": len(rows), **{f"{k}_sessions": {"mean_pct": round(100 * r[:, j].mean(), 2), "fell_pct": round(100 * (r[:, j] < 0).mean()),
                                                      "worst_pct": round(100 * r[:, j].min(), 1)} for j, k in enumerate((1, 5))}}
    return out


if __name__ == "__main__":
    raise SystemExit(main())
