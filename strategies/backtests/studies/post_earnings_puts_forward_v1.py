"""Grade the forward record of post_earnings_puts (30 Aug to 4 Dec 2026).

Method registered first: strategies/POST_EARNINGS_PUTS_FORWARD_GATES_V1.md.

    python backtests/studies/post_earnings_puts_forward_v1.py --fetch   # record, quotes, closes -> cache
    python backtests/studies/post_earnings_puts_forward_v1.py           # grade from the cache

The cache is ~/.cache/tradepro/post_earnings_forward/. The rule itself lives in
tradepro_strategies/signals/post_earnings_put.py and is not touched here.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import statistics as st
import time
from pathlib import Path

import numpy as np
import pandas as pd

CACHE = Path.home() / ".cache" / "tradepro" / "post_earnings_forward"
OUT = Path(__file__).resolve().parents[1] / "post_earnings_puts_forward_v1_result.json"
DOLT = "https://www.dolthub.com/api/v1alpha1/post-no-preference/options/master"
FIRST, LAST = "2026-08-30", "2026-12-04"
SAME_REPORT_DAYS = 45
DTE, DTE_LO, DTE_HI = 30, 20, 40
HOLD_SESSIONS = 30          # the history test's hold
COMMISSION = 0.01           # $1 a contract, per share
SPREAD_FRAC = 0.05          # the history test's half-spread on an estimate
BACKTEST = {"trades": 229, "won_pct": 89.5, "mean_weighted_pct": 1.29, "p5_pct": -4.72, "worst_pct": -23.40}


# ── the record ──────────────────────────────────────────────────────────────
def trades_from_record(rows: list[dict]) -> list[dict]:
    """One trade per company per report: the first day the signal was published."""
    rows = [r for r in rows if FIRST <= r["signal_date"][:10] <= LAST]
    by: dict[str, list[dict]] = {}
    for r in sorted(rows, key=lambda r: r["signal_date"]):
        det = json.loads(r["detail"]) if isinstance(r["detail"], str) else (r["detail"] or {})
        by.setdefault(r["symbol"], []).append({
            "symbol": r["symbol"], "signal_date": r["signal_date"][:10], "report_date": det.get("report_date"),
            "spot": float(r["spot"]), "strike": float(r["strike"]), "size": float(r["size_factor"] or 0),
            "report_move_pct": det.get("report_move_pct"),
            "rec_bid": det.get("bid"), "rec_ask": det.get("ask"), "rec_strike": det.get("listed_strike"),
            "rec_expiry": det.get("expiry")})
    out = []
    for sym, rs in by.items():
        kept: list[dict] = []
        for r in rs:
            rd = dt.date.fromisoformat(r["report_date"])
            if any(abs((rd - dt.date.fromisoformat(k["report_date"])).days) < SAME_REPORT_DAYS for k in kept):
                continue
            kept.append(r)
        out += kept
    return sorted(out, key=lambda r: (r["signal_date"], r["symbol"]))


# ── fetch ───────────────────────────────────────────────────────────────────
def fetch() -> None:
    import requests
    import yfinance as yf
    from tradepro_strategies.cli.push_to_api import load_credentials
    CACHE.mkdir(parents=True, exist_ok=True)
    base, tok = load_credentials()
    r = requests.get(f"{base.rstrip('/')}/api/candidate-log/post_earnings_puts", params={"days": 400},
                     headers={"Authorization": f"Bearer {tok}"} if tok else {}, timeout=60)
    r.raise_for_status()
    (CACHE / "record.json").write_text(json.dumps(r.json()["candidates"]))
    tr = trades_from_record(r.json()["candidates"])
    syms = sorted({t["symbol"] for t in tr})

    px = yf.download(syms + ["SPY"], start="2025-06-01", end="2026-12-26", auto_adjust=False, actions=True,
                     progress=False, group_by="ticker", threads=True)
    closes, adj, splits = {}, {}, {}
    for s in syms + ["SPY"]:
        try:
            f = px[s].dropna(subset=["Close"])
        except KeyError:
            continue
        closes[s] = {str(i.date()): float(v) for i, v in f["Close"].items()}
        adj[s] = {str(i.date()): float(v) for i, v in f["Adj Close"].items()}
        sp = f["Stock Splits"][f["Stock Splits"] > 0]
        splits[s] = {str(i.date()): float(v) for i, v in sp.items()}
    (CACHE / "yahoo.json").write_text(json.dumps({"close": closes, "adj": adj, "splits": splits}))
    print("yahoo closes:", len(closes), "of", len(syms) + 1, flush=True)

    sess = sorted(closes["SPY"])
    qp = CACHE / "quotes.json"
    quotes = json.loads(qp.read_text()) if qp.exists() else {}
    for t in tr:
        e = entry_day(t["signal_date"], sess)
        key = f"{t['symbol']}|{e}"
        if key in quotes and quotes[key]["status"] == "Success":
            continue
        d = dt.date.fromisoformat(e)
        sql = (f"select expiration, strike, bid, ask, vol, delta from option_chain where date='{e}' "
               f"and act_symbol='{t['symbol'].replace('-', '.')}' and call_put='Put' "
               f"and expiration between '{d + dt.timedelta(DTE_LO)}' and '{d + dt.timedelta(DTE_HI)}'")
        status, rows = "failed", []
        for k in range(3):
            try:
                j = requests.get(DOLT, params={"q": sql}, timeout=120, headers={"User-Agent": "research-client"}).json()
                if j.get("query_execution_status") in ("Success", "RowLimit"):
                    status, rows = "Success", j.get("rows", [])
                    break
            except Exception:  # noqa: BLE001
                pass
            time.sleep(4 * (k + 1))
        quotes[key] = {"status": status, "rows": rows}
        qp.write_text(json.dumps(quotes))
        print(key, status, len(rows), flush=True)


# ── prices ──────────────────────────────────────────────────────────────────
def entry_day(signal_date: str, sessions: list[str]) -> str:
    return next(s for s in sessions if s >= signal_date)


def store_close(sym: str) -> pd.Series | None:
    from tradepro_strategies.daily_bars import load_bars
    try:
        b = load_bars(sym, "1d")
    except Exception:  # noqa: BLE001
        return None
    if b is None or not len(b):
        return None
    s = pd.Series(b["close"].astype(float).to_numpy(), index=[str(t)[:10] for t in b.index])
    return s[~s.index.duplicated(keep="last")].sort_index()


def prices(sym: str, yahoo: dict, need_to: str) -> tuple[pd.Series, str]:
    """Closes in today's share terms: the store when it reaches `need_to`, else Yahoo."""
    s = store_close(sym)
    want = [d for d in yahoo["close"]["SPY"] if "2026-08-01" <= d <= need_to]
    if s is not None and len(s) and all(d in s.index for d in want):
        return s, "store"
    y = yahoo["close"].get(sym)
    if not y:
        return (s if s is not None else pd.Series(dtype=float)), "none"
    return pd.Series(y).sort_index(), "yahoo"


def split_factor(sym: str, after: str, yahoo: dict) -> float:
    f = 1.0
    for d, r in (yahoo["splits"].get(sym) or {}).items():
        if d > after:
            f *= r
    return f


def friday_near(day: str, sessions: list[str]) -> str:
    d = dt.date.fromisoformat(day) + dt.timedelta(DTE)
    best = min((d + dt.timedelta(k) for k in range(-6, 7) if (d + dt.timedelta(k)).weekday() == 4),
               key=lambda x: abs((x - d).days))
    return best.isoformat()


def settle_day(expiry: str, sessions: list[str]) -> str | None:
    """The expiry itself, or the last session before it when it is a holiday. None when not reached yet."""
    if expiry > sessions[-1]:
        return None
    return max(s for s in sessions if s <= expiry)


# ── grading ─────────────────────────────────────────────────────────────────
def pre_drop_vol(c: np.ndarray, j: int) -> float | None:
    end = j - 5
    lo = end - 60
    if lo < 1:
        return None
    r = [c[k] / c[k - 1] - 1 for k in range(lo, end)]
    sd = st.pstdev(r)
    return sd * math.sqrt(252) if sd > 0 else None


def grade(tr: list[dict], yahoo: dict, quotes: dict) -> tuple[list[dict], list[dict]]:
    from tradepro_strategies.quant_engine.options.black_scholes import BlackScholesPricer
    bs = BlackScholesPricer()
    sessions = sorted(yahoo["close"]["SPY"])
    last = sessions[-1]
    spy_c = pd.Series(yahoo["close"]["SPY"]).sort_index()
    spy_a = pd.Series(yahoo["adj"]["SPY"]).sort_index()
    spy_sma = spy_c.rolling(200).mean()
    A, B = [], []
    for t in tr:
        sym = t["symbol"]
        e = entry_day(t["signal_date"], sessions)
        s, src = prices(sym, yahoo, last)
        f = split_factor(sym, t["signal_date"], yahoo)
        s = s * f                                   # entry-day share terms
        days = list(s.index)
        c = s.to_numpy()
        # the session whose close the screen read
        near = [i for i, d in enumerate(days) if d <= t["signal_date"]][-6:]
        j = next((i for i in reversed(near) if abs(c[i] / t["spot"] - 1) < 0.003), None)
        vol = pre_drop_vol(c, j) if j is not None else None
        base = {"symbol": sym, "report_date": t["report_date"], "signal_date": t["signal_date"], "size": t["size"],
                "published_spot": t["spot"], "published_strike": t["strike"], "report_move_pct": t["report_move_pct"],
                "price_source": src, "spot_session": days[j] if j is not None else None,
                "pre_drop_vol_pct": round(100 * vol, 1) if vol else None}

        # ── Line A: the contract as published ──
        a = dict(base, entry=e)
        a["spy_above_200d"] = bool(spy_c[e] > spy_sma[e])
        if e not in s.index or vol is None:
            a["status"] = "no price"
            A.append(a)
        else:
            spot_e = float(s[e])
            a["entry_close"] = round(spot_e, 2)
            a["strike_vs_entry_close_pct"] = round(100 * (t["strike"] / spot_e - 1), 1)
            est_exp = friday_near(e, sessions)
            est_T = (dt.date.fromisoformat(est_exp) - dt.date.fromisoformat(e)).days / 365.0

            def estimate(K: float, T: float) -> float:
                p = bs.price(spot_e, K, T, vol, "put")
                return p - p * SPREAD_FRAC - COMMISSION

            K, expiry, prem, how, bid, ask = t["strike"], est_exp, None, "estimate", None, None
            if t["rec_bid"] and t["rec_expiry"] and float(t["rec_bid"]) > 0 and float(t["rec_ask"] or 0) >= float(t["rec_bid"]):
                x = str(t["rec_expiry"])
                K, expiry = float(t["rec_strike"] or t["strike"]), f"{x[:4]}-{x[4:6]}-{x[6:8]}"
                bid, ask, how = float(t["rec_bid"]), float(t["rec_ask"]), "screen bid"
            else:
                rows = (quotes.get(f"{sym}|{e}") or {}).get("rows") or []
                q = pd.DataFrame(rows)
                if len(q):
                    for col in ("strike", "bid", "ask"):
                        q[col] = pd.to_numeric(q[col], errors="coerce")
                    q["gap"] = (pd.to_datetime(q["expiration"]) - pd.Timestamp(e)).dt.days.sub(DTE).abs()
                    q = q[q["gap"] == q["gap"].min()]
                    q = q.iloc[(q["strike"] - t["strike"]).abs().argsort()].head(1)
                    row = q.iloc[0]
                    a["dolthub_strike"], a["dolthub_bid"], a["dolthub_ask"] = float(row.strike), float(row.bid), float(row.ask)
                    if row.bid > 0 and row.ask >= row.bid:
                        K, expiry, bid, ask, how = float(row.strike), str(row.expiration)[:10], float(row.bid), float(row.ask), "dolthub bid"
            T = (dt.date.fromisoformat(expiry) - dt.date.fromisoformat(e)).days / 365.0
            a["estimate_same_contract"] = round(estimate(K, T), 3)
            prem = (bid - COMMISSION) if bid else estimate(K, T)
            a.update(strike=K, expiry=expiry, premium_source=how, bid=bid, ask=ask, premium_net=round(prem, 3))
            sd = settle_day(expiry, sessions)
            if sd is None or sd not in s.index:
                a["status"] = "open"
                a["last_close"] = round(float(s.iloc[-1]), 2)
            else:
                ce = float(s[sd])
                a["status"] = "closed"
                a["expiry_close"] = round(ce, 2)
                a["return_pct"] = round(100 * (prem - max(0.0, K - ce)) / K, 3)
                a["return_pct_estimated"] = round(100 * (a["estimate_same_contract"] - max(0.0, K - ce)) / K, 3)
                a["assigned"] = ce < K
                a["stock_move_pct"] = round(100 * (ce / spot_e - 1), 2)
                a["spy_return_pct"] = round(float(100 * (spy_a[sd] / spy_a[e] - 1)), 2)
            A.append(a)

        # ── Line B: the rule as the history test scores it ──
        b = dict(base)
        if j is None or vol is None:
            b["status"] = "no price"
        else:
            b["entry"] = days[j]
            b["spy_above_200d"] = bool(spy_c[days[j]] > spy_sma[days[j]])
            K = t["strike"]
            p = bs.price(t["spot"], K, HOLD_SESSIONS / 252.0, vol, "put")
            net = p - p * SPREAD_FRAC - COMMISSION
            b.update(strike=K, premium_net=round(net, 3), premium_source="estimate")
            if j + HOLD_SESSIONS >= len(c):
                b["status"] = "open"
            else:
                ce, xd = float(c[j + HOLD_SESSIONS]), days[j + HOLD_SESSIONS]
                b.update(status="closed", expiry=xd, expiry_close=round(ce, 2),
                         return_pct=round(100 * (net - max(0.0, K - ce)) / K, 3), assigned=ce < K,
                         spy_return_pct=round(float(100 * (spy_a[xd] / spy_a[days[j]] - 1)), 2))
        B.append(b)
    return A, B


def summary(rows: list[dict], key: str = "return_pct") -> dict | None:
    x = [r for r in rows if r.get("status") == "closed"]
    if not x:
        return None
    p = np.array([r[key] for r in x])
    w = np.array([r["size"] for r in x])
    spy = np.array([r["spy_return_pct"] for r in x])
    months: dict[str, dict] = {}
    for r in x:
        m = months.setdefault(r["entry"][:7], {"trades": 0, "won": 0, "dollars_per_10k_each": 0.0, "spy_dollars_per_10k_each": 0.0})
        m["trades"] += 1
        m["won"] += int(r[key] > 0)
        m["dollars_per_10k_each"] = round(m["dollars_per_10k_each"] + 100 * r[key], 0)
        m["spy_dollars_per_10k_each"] = float(round(m["spy_dollars_per_10k_each"] + 100 * r["spy_return_pct"], 0))
    srt = np.sort(p)
    return {"trades": len(x), "won": int((p > 0).sum()), "won_pct": round(100 * float((p > 0).mean()), 1),
            "assigned": int(sum(bool(r["assigned"]) for r in x)),
            "mean_weighted_pct": round(float((p * w).sum() / w.sum()), 2), "mean_pct": round(float(p.mean()), 2),
            "median_pct": round(float(np.median(p)), 2), "p5_pct": round(float(srt[max(0, len(srt) // 20)]), 2),
            "worst_pct": round(float(p.min()), 2), "worst": min(x, key=lambda r: r[key])["symbol"],
            "t": round(float(p.mean() / (p.std(ddof=1) / math.sqrt(len(p)))), 2) if len(p) > 2 else None,
            "total_dollars_per_10k_each": round(float(100 * p.sum()), 0),
            "spy_mean_pct": round(float(spy.mean()), 2), "spy_up_pct": round(100 * float((spy > 0).mean()), 1),
            "spy_total_dollars_per_10k_each": round(float(100 * spy.sum()), 0),
            "spy_above_200d_at_entry": int(sum(bool(r.get("spy_above_200d")) for r in x)),
            "by_entry_month": dict(sorted(months.items()))}


def reading(s: dict) -> str:
    if s["mean_weighted_pct"] > 0.75 and s["won_pct"] >= 80 and s["p5_pct"] >= -8:
        return "HOLDS UP"
    if s["mean_weighted_pct"] <= 0:
        return "DOES NOT HOLD UP"
    return "MIXED"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fetch", action="store_true")
    args = ap.parse_args()
    if args.fetch:
        fetch()
        return 0
    record = json.loads((CACHE / "record.json").read_text())
    yahoo = json.loads((CACHE / "yahoo.json").read_text())
    quotes = json.loads((CACHE / "quotes.json").read_text())
    tr = trades_from_record(record)
    A, B = grade(tr, yahoo, quotes)
    sa, sb = summary(A), summary(B)
    closed = [r for r in A if r.get("status") == "closed"]
    real = [r for r in closed if r["premium_source"] != "estimate"]
    est = [r for r in closed if r["premium_source"] == "estimate"]
    ratios = [r["premium_net"] / r["estimate_same_contract"] for r in real if r["estimate_same_contract"] > 0.02]
    res = {
        "gates": "strategies/POST_EARNINGS_PUTS_FORWARD_GATES_V1.md", "record_rows": len(record),
        "record_window": [FIRST, LAST], "reports": len(tr), "companies": len({t["symbol"] for t in tr}),
        "prices_to": sorted(yahoo["close"]["SPY"])[-1], "backtest": BACKTEST,
        "line_a": sa, "line_a_reading": reading(sa) if sa else None,
        "line_a_premium": {"screen_bid": sum(r["premium_source"] == "screen bid" for r in closed),
                           "dolthub_bid": sum(r["premium_source"] == "dolthub bid" for r in closed),
                           "estimate": len(est)},
        "line_a_real_only": summary(real), "line_a_estimated_only": summary(est),
        "line_a_all_as_estimates": summary(closed, "return_pct_estimated"),
        "real_bid_over_estimate": {"trades": len(ratios), "median": round(float(np.median(ratios)), 2) if ratios else None,
                                   "low": round(min(ratios), 2) if ratios else None, "high": round(max(ratios), 2) if ratios else None},
        "line_a_price_source": {k: sum(r["price_source"] == k for r in A) for k in ("store", "yahoo", "none")},
        "line_a_not_closed": [r for r in A if r.get("status") != "closed"],
        "line_b": sb, "line_b_not_closed": [{k: r.get(k) for k in ("symbol", "signal_date", "status")} for r in B if r.get("status") != "closed"],
        "trades_a": A, "trades_b": B,
    }
    if len(ratios) >= 10:
        k = float(np.median(ratios))
        scaled = []
        for r in closed:
            if r["premium_source"] == "estimate":
                gross = (r["premium_net"] + COMMISSION) * k - COMMISSION
                loss = max(0.0, r["strike"] - r["expiry_close"])
                scaled.append(dict(r, return_pct=round(100 * (gross - loss) / r["strike"], 3)))
            else:
                scaled.append(r)
        res["line_a_estimates_scaled_to_real"] = summary(scaled)
    OUT.write_text(json.dumps(res, indent=1) + "\n")

    def line(lab: str, s: dict | None) -> None:
        if not s:
            print(f"  {lab:<34} none")
            return
        print(f"  {lab:<34} n={s['trades']:<3} won {s['won_pct']:>5.1f}%  mean(w) {s['mean_weighted_pct']:>+6.2f}%  "
              f"mean {s['mean_pct']:>+6.2f}%  median {s['median_pct']:>+6.2f}%  p5 {s['p5_pct']:>+7.2f}%  "
              f"worst {s['worst_pct']:>+7.2f}% ({s['worst']})  SPY {s['spy_mean_pct']:>+5.2f}%")

    print(f"reports {len(tr)} · companies {res['companies']} · prices to {res['prices_to']}")
    line("A: as published", sa)
    line("A: real bids only", res["line_a_real_only"])
    line("A: estimated only", res["line_a_estimated_only"])
    line("A: every trade as an estimate", res["line_a_all_as_estimates"])
    line("A: estimates scaled to real", res.get("line_a_estimates_scaled_to_real"))
    line("B: as the history test scores", sb)
    print("  premium:", res["line_a_premium"], "real/estimate:", res["real_bid_over_estimate"])
    print("  prices:", res["line_a_price_source"], "not closed:", [(r["symbol"], r["status"]) for r in res["line_a_not_closed"]])
    print("  reading (Line A):", res["line_a_reading"])
    for m, v in (sa or {}).get("by_entry_month", {}).items():
        print("   ", m, v)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
