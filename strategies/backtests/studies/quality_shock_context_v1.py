"""Hard falls read with the index, the sector and the catalyst together.

Gates: strategies/QUALITY_SHOCK_RECOVERY_V1_AMENDMENT_1.md (committed before this ran).

    python backtests/studies/quality_shock_context_v1.py [--pit] [--out FILE]

Reads the golden daily store (and, with --pit, the `rotation_pit_v1` research
cache). Writes only its own result file.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1])]

COST, HORIZONS, START = 0.0010, (5, 10, 20), pd.Timestamp("2018-01-01")
MAX_DAY_MOVE, V0, FEED_START = 0.35, 300, pd.Timestamp("2026-05-15")
EARNINGS = Path.home() / ".tradepro" / "research" / "earnings_history.json"
FUNDS = frozenset("""SPY QQQ IWM VOO IVV DIA GLD VTI HYG TLT EEM XLF XLE XLV XLK GDX XLP EFA KRE XLI XLU XLY
SLV USO SCHD AGG XLB XLC VXUS MTUM XLRE QUAL USMV ITA VLUE UUP VIXY DBA SOXX SMH IGV XSP IEF LQD VNQ XBI IBB ARKK
VEA VWO BND GLDM IAU UNG TQQQ SQQQ RSP XOP XME XHB XRT KWEB FXI EWZ EWJ""".split())


# ── data ──────────────────────────────────────────────────────────────────────
def golden(symbols):
    from tradepro_strategies.daily_bars import load_daily
    cols = {k: {} for k in ("close", "high", "low", "open", "volume")}
    for s in symbols:
        try:
            df = load_daily(s)
        except Exception:  # noqa: BLE001
            df = None
        if df is None or len(df) < 260:
            continue
        df = df[~df.index.duplicated(keep="last")]
        df.index = pd.DatetimeIndex(pd.to_datetime(df.index)).tz_localize(None).normalize()
        for k in cols:
            if k in df.columns:
                cols[k][s] = df[k].astype(float)
    return {k: pd.DataFrame(v).sort_index() for k, v in cols.items()}


def sector_funds(symbols):
    from tradepro_strategies.sector_rs import GICS_SECTOR_ETF, sector_etf_for
    from tradepro_strategies.universe import load_universe
    rows = load_universe(strict=False).get("symbols") or []
    try:
        pit = json.loads((Path.home() / ".cache/tradepro/rotation_pit_v1/sectors.json").read_text())
        pit = {**pit.get("_removed", {}), **pit.get("_current", {})}
    except Exception:  # noqa: BLE001
        pit = {}
    out = {}
    for s in symbols:
        etf, _ = sector_etf_for(s, universe_rows=rows)
        if etf == "SPY":
            etf = GICS_SECTOR_ETF.get(str(pit.get(s) or pit.get(s.replace("-", ".")) or "").strip().lower())
        if etf:
            out[s] = etf
    return out


def spy_regimes(spy):
    import regime_conditioning_v1 as rc
    d = [str(x)[:10] for x in spy.index]
    reg = rc.build_regimes((spy["close"].tolist(), spy["high"].tolist(), spy["low"].tolist(), spy["open"].tolist(), d))
    return {pd.Timestamp(k): v for k, v in reg.items()}


def earnings_tags(sym_dates, cal):
    """{sym: (positions of earnings sessions, years held)}."""
    try:
        e = json.loads(EARNINGS.read_text())
    except Exception:  # noqa: BLE001
        e = {}
    out = {}
    for s in sym_dates:
        ds = pd.to_datetime([x for x in (e.get(s) or [])], errors="coerce").dropna()
        pos = np.searchsorted(cal.values, ds.values)
        out[s] = (set(int(p) for p in pos if p < len(cal)), {int(d.year) for d in ds})
    return out


# ── events ────────────────────────────────────────────────────────────────────
def first_per(mask, gap):
    out, last = np.zeros(mask.shape, bool), np.full(mask.shape[1], -10 ** 6)
    for i in np.flatnonzero(mask.any(axis=1)):
        hit = mask[i] & (i - last >= gap)
        out[i] = hit
        last = np.where(hit, i, last)
    return out


def build(c, v, low, spy_c, sec_c, funds, earn, regimes, member=None):
    """One row an event for the shock and for the reported 3% dip, with every column and excess."""
    cal = c.index
    r1, r3 = c / c.shift(1) - 1, c / c.shift(3) - 1
    volok = v >= 2 * v.shift(1).rolling(20).mean()
    above = c > c.rolling(200).mean()
    ok = c.notna().to_numpy() & np.asarray(cal >= START)[:, None]
    if member is not None:
        ok &= member.reindex(index=cal, columns=c.columns).fillna(False).to_numpy().astype(bool)
    shock = first_per(((r1 <= -.08) | (r3 <= -.12)).to_numpy() & volok.to_numpy() & ok, 20)
    dip = (r1 <= -.03).to_numpy() & above.to_numpy() & ok
    spy_up = (spy_c > spy_c.rolling(200).mean()).reindex(cal).to_numpy()
    sec_r1, sec_up = sec_c / sec_c.shift(1) - 1, sec_c > sec_c.rolling(50).mean()
    fwd = {h: (c.shift(-h) / c - 1).to_numpy() for h in HORIZONS}
    cn, ln, r1n, abv = c.to_numpy(), low.to_numpy() if low is not None else None, r1.to_numpy(), above.to_numpy()
    inwin = np.asarray(cal >= START)
    rows = []
    for j, s in enumerate(c.columns):
        ev = {"shock": np.flatnonzero(shock[:, j]), "dip": np.flatnonzero(dip[:, j])}
        if not len(ev["shock"]) and not len(ev["dip"]):
            continue
        etf = funds.get(s)
        epos, eyears = earn.get(s, (set(), set()))
        for kind, idx in ev.items():
            base = abv[:, j] & inwin
            base[idx] = False
            ctrl = {h: np.nanmean(fwd[h][base, j]) if base.any() else np.nan for h in HORIZONS}
            for i in idx:
                t = cal[i]
                tag = ("EARNINGS" if {i - 1, i, i + 1} & epos else "NEWS" if t.year in eyears else "UNKNOWN")
                row = {"kind": kind, "sym": s, "date": t, "tag": tag, "spy_up": bool(spy_up[i]),
                       "regime": regimes.get(t), "etf": etf, "r1": r1n[i, j]}
                if etf is not None and etf in sec_c.columns and t in sec_r1.index and np.isfinite(sec_r1.at[t, etf]):
                    row["specific"] = bool(r1n[i, j] - sec_r1.at[t, etf] <= -.02)
                    row["sec_up"] = bool(sec_up.at[t, etf])
                for h in HORIZONS:
                    raw = fwd[h][i, j] - COST
                    row[f"raw{h}"], row[f"ex{h}"] = raw, raw - ctrl[h]
                if kind == "shock" and ln is not None and i + 10 < len(cal):
                    path, stop = cn[i + 1:i + 11, j], ln[i, j] * .95
                    hit = np.flatnonzero(path < stop)
                    row["stop10"] = (path[hit[0]] if len(hit) else path[-1]) / cn[i, j] - 1 - COST
                    row["stopex10"] = row["stop10"] - ctrl[10]
                rows.append(row)
    return pd.DataFrame(rows)


# ── statistics ────────────────────────────────────────────────────────────────
def _t(x):
    x = np.asarray(x, float)
    return float(x.mean() / (x.std(ddof=1) / math.sqrt(len(x)))) if len(x) > 2 and x.std(ddof=1) > 0 else float("nan")


def arm(df, h=10, col=None):
    ex, raw = col or f"ex{h}", ("stop10" if col else f"raw{h}")
    d = df[np.isfinite(df[ex])] if len(df) else df
    if len(d) < 5:
        return {"n": int(len(d))}
    mid = d.attrs.get("mid")
    by = d.groupby("date")[ex].mean()
    r = lambda x: None if x is None or not np.isfinite(x) else round(100 * float(x), 2)  # noqa: E731
    return {"n": int(len(d)), "dates": int(len(by)), "raw_pct": r(d[raw].mean()), "excess_pct": r(d[ex].mean()),
            "t_clustered": round(_t(by.values), 2), "positive_pct": round(100 * float((d[raw] > 0).mean()), 1),
            "worst_pct": round(100 * float(d[raw].min()), 1),
            "first_half_pct": r(d.loc[d.date < mid, ex].mean()) if mid is not None else None,
            "second_half_pct": r(d.loc[d.date >= mid, ex].mean()) if mid is not None else None}


def versus(a, b, mid, h=10, col=None):
    """a minus b on excess: event means for the size, Welch on date means for the t."""
    ex = col or f"ex{h}"
    a, b = a[np.isfinite(a[ex])], b[np.isfinite(b[ex])]
    out = {"n_a": int(len(a)), "n_b": int(len(b))}
    if len(a) < 5 or len(b) < 5:
        return out
    da, db = a.groupby("date")[ex].mean().values, b.groupby("date")[ex].mean().values
    se = math.sqrt(da.var(ddof=1) / len(da) + db.var(ddof=1) / len(db))
    halves = [float(a.loc[m(a), ex].mean() - b.loc[m(b), ex].mean())
              for m in (lambda x: x.date < mid, lambda x: x.date >= mid)]
    out.update({"diff_pts": round(100 * float(a[ex].mean() - b[ex].mean()), 2),
                "t_clustered": round(float((da.mean() - db.mean()) / se), 2) if se > 0 else None,
                "first_half_pts": round(100 * halves[0], 2), "second_half_pts": round(100 * halves[1], 2)})
    return out


def verdict(name, a, b, mid, a_label, b_label):
    """Gates V0, G1–G5 at +10 sessions; `a` is the arm the hypothesis says is better."""
    for d in (a, b):
        d.attrs["mid"] = mid
    A, B, V = arm(a), arm(b), versus(a, b, mid)
    out = {"hypothesis": name, a_label: A, b_label: B, "difference": V,
           "other_horizons": {h: {a_label: arm(a, h), b_label: arm(b, h), "difference": versus(a, b, mid, h)}
                              for h in (5, 20)}}
    if min(A.get("n", 0), B.get("n", 0)) < V0:
        out["gates"], out["verdict"] = {"V0": False}, "UNDERPOWERED"
        return out
    g = {"V0": True, "G1": V["diff_pts"] >= 1.0,
         "G2": (V["first_half_pts"] > 0) == (V["second_half_pts"] > 0) and V["first_half_pts"] != 0,
         "G3": (V["t_clustered"] or 0) >= 2.5, "G4": A["worst_pct"] >= -35.0,
         "G5": A["excess_pct"] > 0 and A["t_clustered"] >= 2.0}
    if not g["G4"] and "stopex10" in a:
        S, SV = arm(a, col="stopex10"), versus(a, b, mid, col="stopex10")
        out["stop_arm"] = {a_label: S, "difference": SV}
        g["G4"] = bool(SV.get("diff_pts", -9) >= 1.0 and (SV.get("t_clustered") or 0) >= 2.5
                       and (SV["first_half_pts"] > 0) == (SV["second_half_pts"] > 0)
                       and S["excess_pct"] > 0 and S["t_clustered"] >= 2.0 and S["worst_pct"] >= -35.0)
    out["gates"], out["verdict"] = g, "PASS" if all(g.values()) else "FAIL"
    return out


def catalysts(ev):
    """CATALYST-MATCHED / ABSENT / NO-FEED for shock events; one read a symbol with an event after the feed began."""
    out = pd.Series("NO-FEED", index=ev.index)
    live = ev[ev.date >= FEED_START]
    if not len(live):
        return out, None
    try:
        import requests

        from tradepro_strategies.cli.push_to_api import load_credentials
        base, token = load_credentials()
        for s, g in live.groupby("sym"):
            r = requests.get(f"{base.rstrip('/')}/api/catalysts", timeout=30,
                             headers={"Authorization": f"Bearer {token}"} if token else {},
                             params={"symbol": s, "lookbackDays": 365, "lookaheadDays": 0})
            r.raise_for_status()
            ds = pd.to_datetime([c["occurs_on"][:10] for c in r.json().get("catalysts", [])])
            for i, t in g.date.items():
                out[i] = "CATALYST-MATCHED" if any(abs(np.busday_count(t.date(), d.date())) <= 1 for d in ds) else "CATALYST-ABSENT"
    except Exception as exc:  # noqa: BLE001
        return out, f"the catalyst feed could not be read: {str(exc)[:120]}"
    return out, None


def run(c, v, low, spy, sec_c, funds, cal_end_pad, label, member=None, with_catalysts=True):
    spy_c = spy["close"].reindex(c.index)
    earn = earnings_tags(list(c.columns), c.index)
    ev = build(c, v, low, spy_c, sec_c.reindex(c.index), funds, earn, spy_regimes(spy), member)
    ev = ev[ev.date <= c.index[-1 - cal_end_pad]].reset_index(drop=True)
    sh, dp = ev[ev.kind == "shock"].copy(), ev[ev.kind == "dip"].copy()
    mid = START + (c.index[-1 - cal_end_pad] - START) / 2
    for d in (sh, dp):
        d.attrs["mid"] = mid
    sub = lambda d, m: d[m.fillna(False).astype(bool)].copy()  # noqa: E731
    ctx = lambda d: (d.tag == "NEWS") & d.spy_up & d.get("sec_up", pd.Series(False, index=d.index)).fillna(False).astype(bool)  # noqa: E731
    spec = lambda d: d.get("specific", pd.Series(np.nan, index=d.index))  # noqa: E731
    trend = sh.regime.map(lambda x: x[1] if isinstance(x, tuple) else None)
    res = {"label": label, "window": [str(START.date()), str(c.index[-1 - cal_end_pad].date())],
           "midpoint": str(mid.date()), "names": int(c.shape[1]), "shocks": int(len(sh)), "dips": int(len(dp)),
           "shock_tags": sh.tag.value_counts().to_dict(), "shocks_by_year": sh.groupby(sh.date.dt.year).size().to_dict(),
           "all_shocks": arm(sh),
           "H1": verdict("STOCK-SPECIFIC beats SECTOR-WIDE (NEWS shocks, SPY above 200-day, sector above 50-day)",
                         sub(sh, ctx(sh) & (spec(sh) == True)), sub(sh, ctx(sh) & (spec(sh) == False)), mid,  # noqa: E712
                         "stock_specific", "sector_wide"),
           "H3": verdict("TREND beats RANGE on excess (all shocks)", sub(sh, trend == "trend"), sub(sh, trend == "range"),
                         mid, "trend", "range"),
           "reported": {
               "dip_3pct": verdict("the scouted 3% dip: STOCK-SPECIFIC vs SECTOR-WIDE (no verdict, a lead at most)",
                                   sub(dp, ctx(dp) & (spec(dp) == True)), sub(dp, ctx(dp) & (spec(dp) == False)), mid,  # noqa: E712
                                   "stock_specific", "sector_wide"),
               "shocks_by_tag": {k: arm(sub(sh, sh.tag == k)) for k in ("EARNINGS", "NEWS", "UNKNOWN")},
               "shocks_spy_above_200d": arm(sub(sh, sh.spy_up)), "shocks_spy_below_200d": arm(sub(sh, ~sh.spy_up)),
               "regime_table": {f"{a}/{b}": arm(sub(sh, sh.regime.map(lambda x, a=a, b=b: x == (a, b))))
                                for a in ("low", "med", "high") for b in ("range", "neutral", "trend")}}}
    if with_catalysts:
        cat, err = catalysts(sh)
        res["H2"] = verdict("CATALYST-ABSENT beats CATALYST-MATCHED", sub(sh, cat == "CATALYST-ABSENT"),
                            sub(sh, cat == "CATALYST-MATCHED"), mid, "absent", "matched")
        res["H2"].update({"feed_first_row": str(FEED_START.date()), "no_feed_events": int((cat == "NO-FEED").sum()),
                          "error": err})
        if res["H2"]["verdict"] == "UNDERPOWERED":
            res["H2"]["verdict"] = "NOT TESTABLE"
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pit", action="store_true", help="add the point-in-time S&P 500 robustness column")
    ap.add_argument("--out", default=str(HERE.parent / "quality_shock_context_v1_result.json"))
    a = ap.parse_args(argv)
    import requests

    from tradepro_strategies.cli.push_to_api import load_credentials
    base, token = load_credentials()
    u = requests.get(f"{base.rstrip('/')}/api/today-setups/universe/latest", timeout=30,
                     headers={"Authorization": f"Bearer {token}"} if token else {}).json()["artifact"]
    names = sorted(r["symbol"] for r in u["symbols"])
    stocks = [s for s in names if s not in FUNDS]
    funds = sector_funds(stocks)
    g = golden(sorted(set(stocks) | set(funds.values()) | {"SPY"}))
    spy = pd.DataFrame({k: g[k]["SPY"] for k in ("close", "high", "low", "open")}).dropna()
    cal = spy.index
    held = [s for s in stocks if s in g["close"].columns]
    c, v, low = (g[k].reindex(index=cal, columns=held) for k in ("close", "volume", "low"))
    mv = (c / c.shift(1) - 1).abs()[cal >= START].max()
    corrupt = sorted(mv[mv > MAX_DAY_MOVE].index)
    keep = [s for s in held if s not in corrupt]
    sec_c = g["close"].reindex(index=cal, columns=sorted(set(funds.values())))
    out = {"study": "QUALITY_SHOCK_RECOVERY_V1 amendment 1", "universe_as_of": u.get("as_of"),
           "universe_names": len(names), "funds_removed": sorted(set(names) & FUNDS),
           "no_price_history": sorted(set(stocks) - set(held)),
           "excluded_one_day_move_over_35pct": {s: round(100 * float(mv[s]), 1) for s in corrupt},
           "no_sector_fund_left_out_of_H1": sorted(s for s in keep if s not in funds),
           "primary": run(c[keep], v[keep], low[keep], spy, sec_c, funds, 20, "tradeable universe, golden daily store")}
    if a.pit:
        import technical_scan_v1 as ts
        from tradepro_strategies.sector_rs import GICS_SECTOR_ETF
        p = ts.load()
        sec = json.loads((Path.home() / ".cache/tradepro/rotation_pit_v1/sectors.json").read_text())
        sec = {**sec.get("_removed", {}), **sec.get("_current", {})}
        pf = {s: GICS_SECTOR_ETF.get(str(sec.get(s) or sec.get(s.replace("-", ".")) or "").strip().lower()) for s in p["c"].columns}
        pf = {s: e for s, e in pf.items() if e}
        pc = p["c"]
        pc.index = pd.DatetimeIndex(pc.index).tz_localize(None).normalize()
        pcal = pc.index.intersection(cal)
        pc = pc.reindex(pcal)
        pm = (pc / pc.shift(1) - 1).abs()[pcal >= START].max()
        pk = [s for s in pc.columns if not pm[s] > MAX_DAY_MOVE]
        mem = p["mem"].copy()
        mem.index = pd.DatetimeIndex(mem.index).tz_localize(None).normalize()
        pv = p["v"].copy()
        pv.index = pd.DatetimeIndex(pv.index).tz_localize(None).normalize()
        out["point_in_time_sp500"] = run(pc[pk], pv.reindex(pcal)[pk], None, spy.reindex(pcal), sec_c.reindex(pcal), pf, 20,
                                         "point-in-time S&P 500 members, yfinance research cache (robustness only)",
                                         member=mem.reindex(pcal)[pk], with_catalysts=False)
        out["point_in_time_sp500"]["excluded_one_day_move_over_35pct_n"] = int((pm > MAX_DAY_MOVE).sum())
    Path(a.out).write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps({k: (v if k not in ("primary", "point_in_time_sp500") else
                          {x: v[x] for x in ("names", "shocks", "dips", "shock_tags")}) for k, v in out.items()}, default=str)[:3000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
