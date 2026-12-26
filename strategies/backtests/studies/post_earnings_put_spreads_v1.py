"""Post-earnings puts with a bought put about 10% below the sold strike.

Pass mark registered first: strategies/POST_EARNINGS_PUT_SPREADS_GATES_V1.md.

    python backtests/studies/post_earnings_put_spreads_v1.py --fetch   # splits + DoltHub chains -> cache
    python backtests/studies/post_earnings_put_spreads_v1.py           # price and report

Backtest trades come from scripts/post_earnings_put_study.py (the rule, with the
SPY 200-day check). Forward trades come from post_earnings_puts_forward_v1 (Line A).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[2] / "scripts"))
sys.path.insert(0, str(HERE.parent))

import post_earnings_put_study as S  # noqa: E402
import post_earnings_puts_forward_v1 as F  # noqa: E402

CACHE = F.CACHE
OUT = HERE.parents[1] / "post_earnings_put_spreads_v1_result.json"
BACKTEST_TO = "2026-08-28"
HALF = "2023-01-01"
WING = 0.10                 # bought strike this far below the sold strike
NEAR = (0.07, 0.13)         # how far a listed strike may sit from its target
BT_DAYS, BT_LO, BT_HI = 43, 30, 56
C = 0.01                    # $1 a contract, per share, per leg
HS = 0.05                   # the history test's half-spread on an estimate


# ── the backtest trades ─────────────────────────────────────────────────────
def backtest_trades() -> list[dict]:
    earnings = json.load(open(S.EARN))
    sc, sd = S._load("SPY")
    spos = {d: i for i, d in enumerate(sd)}
    out = []
    for sym, dates in earnings.items():
        if not dates:
            continue
        c, d = S._load(sym)
        if not c or len(c) < 400:
            continue
        pos = {day: i for i, day in enumerate(d)}
        for day in dates:
            i = pos.get(day)
            if i is None or i < 100 or i + 1 >= len(c):
                continue
            j = i + 1
            if c[j] / c[j - 1] - 1 > S.DROP or d[j] > BACKTEST_TO:
                continue
            k = spos.get(d[j])
            if k is None or k < 200 or not sc[k] > sum(sc[k - 199:k + 1]) / 200:
                continue
            lo = j - 65
            if lo < 0 or j + S.DTE >= len(c):
                continue
            rets = [c[x] / c[x - 1] - 1 for x in range(lo, j - 5)]
            vol = float(np.std(rets)) * math.sqrt(252)
            if vol <= 0:
                continue
            out.append({"set": "backtest", "symbol": sym, "entry": d[j], "spot": c[j], "vol": vol,
                        "size": S._size(vol), "est_expiry": d[j + S.DTE], "est_close": c[j + S.DTE],
                        "closes": dict(zip(d[j:j + 60], c[j:j + 60]))})
    return sorted(out, key=lambda t: (t["entry"], t["symbol"]))


# ── fetch ───────────────────────────────────────────────────────────────────
def fetch() -> None:
    import requests
    import yfinance as yf
    bt = backtest_trades()
    syms = sorted({t["symbol"] for t in bt})
    sp = CACHE / "bt_splits.json"
    if not sp.exists():
        px = yf.download(syms, start="2020-01-01", end="2026-12-26", auto_adjust=False, actions=True,
                         progress=False, group_by="ticker", threads=True)
        splits = {}
        for s in syms:
            try:
                x = px[s]["Stock Splits"]
            except KeyError:
                continue
            splits[s] = {str(i.date()): float(v) for i, v in x[x > 0].items()}
        sp.write_text(json.dumps(splits))
        print("splits for", len(splits), "of", len(syms), flush=True)
    qp = CACHE / "bt_quotes.json"
    quotes = json.loads(qp.read_text()) if qp.exists() else {}
    import threading
    from concurrent.futures import ThreadPoolExecutor
    lock = threading.Lock()

    def one(t: dict) -> None:
        key = f"{t['symbol']}|{t['entry']}"
        if key in quotes and quotes[key]["status"] == "Success":
            return
        d = dt.date.fromisoformat(t["entry"])
        sql = (f"select expiration, strike, bid, ask from option_chain where date='{t['entry']}' "
               f"and act_symbol='{t['symbol'].replace('-', '.')}' and call_put='Put' "
               f"and expiration between '{d + dt.timedelta(BT_LO)}' and '{d + dt.timedelta(BT_HI)}'")
        status, rows = "failed", []
        for k in range(3):
            try:
                j = requests.get(F.DOLT, params={"q": sql}, timeout=120, headers={"User-Agent": "research-client"}).json()
                if j.get("query_execution_status") in ("Success", "RowLimit"):
                    status, rows = "Success", j.get("rows", [])
                    break
            except Exception:  # noqa: BLE001
                pass
            time.sleep(4 * (k + 1))
        with lock:
            quotes[key] = {"status": status, "rows": rows}
            qp.write_text(json.dumps(quotes))
            print(len(quotes), key, status, len(rows), flush=True)

    with ThreadPoolExecutor(4) as ex:
        list(ex.map(one, bt))
    print("done", len(quotes), "failed", sum(v["status"] != "Success" for v in quotes.values()), flush=True)


# ── pricing ─────────────────────────────────────────────────────────────────
def _bs():
    from tradepro_strategies.quant_engine.options.black_scholes import BlackScholesPricer
    return BlackScholesPricer()


def spread(credit: float, ks: float, kl: float, close: float) -> tuple[float, float]:
    """(profit, money at risk) per share, after $1 a contract on each leg."""
    width = ks - kl
    profit = credit - 2 * C - min(max(0.0, ks - close), width)
    return profit, width - credit + 2 * C


def chain(rows: list[dict]) -> pd.DataFrame:
    q = pd.DataFrame(rows)
    if not len(q):
        return q
    for col in ("strike", "bid", "ask"):
        q[col] = pd.to_numeric(q[col], errors="coerce")
    q["expiration"] = q["expiration"].astype(str).str[:10]
    return q.dropna(subset=["strike"])


def nearest(q: pd.DataFrame, target: float, below: float) -> pd.Series | None:
    """Listed strike nearest `target`, kept only when 7% to 13% below `below`."""
    if not len(q):
        return None
    r = q.iloc[(q["strike"] - target).abs().argsort()].iloc[0]
    gap = 1 - r.strike / below
    return r if NEAR[0] <= gap <= NEAR[1] else None


def ok_quote(r: pd.Series | None, side: str) -> bool:
    return r is not None and pd.notna(r.bid) and pd.notna(r.ask) and r.ask >= r.bid and r[side] > 0


def price_backtest(t: dict, quotes: dict, splits: dict, bs) -> dict:
    f = 1.0
    for d, r in (splits.get(t["symbol"]) or {}).items():
        if d > t["entry"]:
            f *= r
    spot = t["spot"] * f                                  # entry-day share terms
    row = {k: t[k] for k in ("set", "symbol", "entry", "size")}
    row.update(spot=round(spot, 2), vol_pct=round(100 * t["vol"], 1), source="estimate")
    q = chain((quotes.get(f"{t['symbol']}|{t['entry']}") or {}).get("rows") or [])
    real = None
    if len(q):
        e0 = dt.date.fromisoformat(t["entry"])
        q["gap"] = [abs((dt.date.fromisoformat(x) - e0).days - BT_DAYS) for x in q["expiration"]]
        q = q[q["gap"] == q["gap"].min()]
        expiry = q["expiration"].iloc[0]
        s = nearest(q, spot * (1 - S.OTM), spot)
        lg = nearest(q[q["strike"] < s.strike], s.strike * (1 - WING), s.strike) if s is not None else None
        settle = max((d for d in t["closes"] if d <= expiry), default=None)
        last = max(t["closes"])
        if ok_quote(s, "bid") and ok_quote(lg, "ask") and settle and expiry <= last:
            real = (expiry, float(s.strike), float(lg.strike), float(s.bid), float(lg.ask), t["closes"][settle] * f)
    if real:
        expiry, ks, kl, sb, la, close = real
        T = (dt.date.fromisoformat(expiry) - dt.date.fromisoformat(t["entry"])).days / 365.0
        row.update(source="real", sold_est=round(bs.price(spot, ks, T, t["vol"], "put"), 3),
                   bought_est=round(bs.price(spot, kl, T, t["vol"], "put"), 3))
        credit, single = sb - la, sb - C
    else:
        expiry, close = t["est_expiry"], t["est_close"] * f
        ks = round(spot * (1 - S.OTM), 2)
        kl = round(ks * (1 - WING), 2)
        ps, pl = bs.price(spot, ks, S.DTE / 252.0, t["vol"], "put"), bs.price(spot, kl, S.DTE / 252.0, t["vol"], "put")
        sb, la = ps * (1 - HS), pl * (1 + HS)
        credit, single = sb - la, sb - C
        row.update(sold_est=round(ps, 3), bought_est=round(pl, 3))
    return finish(row, expiry, ks, kl, sb, la, credit, single, close)


def price_forward(a: dict, quotes: dict, bs) -> dict:
    row = {"set": "forward", "symbol": a["symbol"], "entry": a["entry"], "size": a["size"], "spot": a["entry_close"],
           "vol_pct": a["pre_drop_vol_pct"], "source": "estimate"}
    ks, expiry, close, vol = a["strike"], a["expiry"], a["expiry_close"], a["pre_drop_vol_pct"] / 100.0
    T = (dt.date.fromisoformat(expiry) - dt.date.fromisoformat(a["entry"])).days / 365.0
    q = chain((quotes.get(f"{a['symbol']}|{a['entry']}") or {}).get("rows") or [])
    lg = None
    if len(q) and a["premium_source"] != "estimate":
        q = q[q["expiration"] == expiry]
        lg = nearest(q[q["strike"] < ks], ks * (1 - WING), ks)
    if ok_quote(lg, "ask"):
        kl, sb, la = float(lg.strike), float(a["bid"]), float(lg.ask)
        row.update(source="real", sold_est=round(bs.price(a["entry_close"], ks, T, vol, "put"), 3),
                   bought_est=round(bs.price(a["entry_close"], kl, T, vol, "put"), 3))
    else:
        kl = round(ks * (1 - WING), 2)
        ps, pl = bs.price(a["entry_close"], ks, T, vol, "put"), bs.price(a["entry_close"], kl, T, vol, "put")
        sb, la = ps * (1 - HS), pl * (1 + HS)
        row.update(sold_est=round(ps, 3), bought_est=round(pl, 3))
    return finish(row, expiry, ks, kl, sb, la, sb - la, sb - C, close)


def finish(row: dict, expiry: str, ks: float, kl: float, sb: float, la: float, credit: float, single: float, close: float) -> dict:
    profit, risk = spread(credit, ks, kl, close)
    row.update(expiry=expiry, sold_strike=round(ks, 2), bought_strike=round(kl, 2), sold=round(sb, 3), bought=round(la, 3),
               credit=round(credit, 3), expiry_close=round(close, 2), profit=round(profit, 3), risk=round(risk, 3),
               spread_pct=round(100 * profit / risk, 3) if risk > 0 else None,
               spread_on_strike_pct=round(100 * profit / ks, 3),
               put_pct=round(100 * (single - max(0.0, ks - close)) / ks, 3),
               credit_share_of_width_pct=round(100 * credit / (ks - kl), 1))
    return row


def stats(rows: list[dict], key: str) -> dict | None:
    x = [r for r in rows if r.get(key) is not None]
    if not x:
        return None
    p = np.array([r[key] for r in x], dtype=float)
    w = np.array([r["size"] for r in x], dtype=float)
    worst = min(x, key=lambda r: r[key])
    return {"trades": len(x), "won_pct": round(100 * float((p > 0).mean()), 1), "mean_pct": round(float(p.mean()), 2),
            "mean_weighted_pct": round(float((p * w).sum() / w.sum()), 2),
            "t": round(float(p.mean() / (p.std(ddof=1) / math.sqrt(len(p)))), 2) if len(p) > 2 and p.std() > 0 else None,
            "median_pct": round(float(np.median(p)), 2), "worst_pct": round(float(p.min()), 2),
            "worst": f"{worst['symbol']} {worst['entry']}"}


def block(rows: list[dict]) -> dict:
    out = {"spread": stats(rows, "spread_pct"), "put": stats(rows, "put_pct"), "spread_on_strike": stats(rows, "spread_on_strike_pct")}
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fetch", action="store_true")
    args = ap.parse_args()
    if args.fetch:
        fetch()
        return 0
    bs = _bs()
    bt = backtest_trades()
    bq = json.loads((CACHE / "bt_quotes.json").read_text())
    splits = json.loads((CACHE / "bt_splits.json").read_text())
    fq = json.loads((CACHE / "quotes.json").read_text())
    fwd = json.loads((HERE.parents[1] / "post_earnings_puts_forward_v1_result.json").read_text())["trades_a"]
    rows = [price_backtest(t, bq, splits, bs) for t in bt]
    rows += [price_forward(a, fq, bs) for a in fwd if a.get("status") == "closed"]
    bad = [r for r in rows if r["spread_pct"] is None]
    rows = [r for r in rows if r["spread_pct"] is not None]
    real = [r for r in rows if r["source"] == "real"]
    est = [r for r in rows if r["source"] == "estimate"]

    res = {"gates": "strategies/POST_EARNINGS_PUT_SPREADS_GATES_V1.md",
           "trades": {"backtest": sum(r["set"] == "backtest" for r in rows), "forward": sum(r["set"] == "forward" for r in rows),
                      "real": len(real), "estimated": len(est), "dropped_no_risk": len(bad),
                      "real_backtest": sum(r["set"] == "backtest" for r in real), "real_forward": sum(r["set"] == "forward" for r in real)},
           "all": block(rows), "first_half": block([r for r in rows if r["entry"] < HALF]),
           "second_half": block([r for r in rows if r["entry"] >= HALF]),
           "backtest": block([r for r in rows if r["set"] == "backtest"]),
           "forward": block([r for r in rows if r["set"] == "forward"]),
           "real_only": block(real), "estimated_only": block(est),
           "by_year": {y: block([r for r in rows if r["entry"][:4] == y]) for y in sorted({r["entry"][:4] for r in rows})},
           "mean_credit_share_of_width_pct": {"real": round(float(np.mean([r["credit_share_of_width_pct"] for r in real])), 1) if real else None,
                                              "estimated": round(float(np.mean([r["credit_share_of_width_pct"] for r in est])), 1) if est else None},
           "max_loss_trades": sum(r["expiry_close"] <= r["bought_strike"] for r in rows)}
    if len(real) >= 10:
        ks = float(np.median([r["sold"] / r["sold_est"] for r in real if r["sold_est"] > 0.02]))
        kl = float(np.median([r["bought"] / r["bought_est"] for r in real if r["bought_est"] > 0.02]))
        scaled = []
        for r in rows:
            if r["source"] == "real":
                scaled.append(r)
                continue
            sb, la = r["sold_est"] * ks, r["bought_est"] * kl
            scaled.append(finish(dict(r), r["expiry"], r["sold_strike"], r["bought_strike"], sb, la, sb - la, sb - C, r["expiry_close"]))
        scaled = [r for r in scaled if r["spread_pct"] is not None]
        res["real_over_estimate"] = {"sold_median": round(ks, 2), "bought_median": round(kl, 2)}
        res["estimates_scaled_to_real"] = {"all": block(scaled), "first_half": block([r for r in scaled if r["entry"] < HALF]),
                                           "second_half": block([r for r in scaled if r["entry"] >= HALF])}
    a, h1, h2 = res["all"]["spread"], res["first_half"]["spread"], res["second_half"]["spread"]
    res["pass_mark"] = {"mean_above_zero_t_2": bool(a["mean_pct"] > 0 and (a["t"] or 0) >= 2),
                        "both_halves_positive": bool(h1 and h2 and h1["mean_pct"] > 0 and h2["mean_pct"] > 0)}
    res["pass"] = all(res["pass_mark"].values())
    res["real_quote_trades_positive"] = bool(res["real_only"]["spread"] and res["real_only"]["spread"]["mean_pct"] > 0)
    res["rows"] = rows
    OUT.write_text(json.dumps(res, indent=1) + "\n")

    def line(lab: str, b: dict) -> None:
        for k in ("spread", "put"):
            s = b[k]
            if s:
                print(f"  {lab:<22}{k:<7} n={s['trades']:<4} won {s['won_pct']:>5.1f}%  mean {s['mean_pct']:>+7.2f}%  "
                      f"wtd {s['mean_weighted_pct']:>+7.2f}%  t {s['t']}  median {s['median_pct']:>+7.2f}%  worst {s['worst_pct']:>+8.2f}% ({s['worst']})")

    print(res["trades"], "max-loss trades", res["max_loss_trades"], "credit/width", res["mean_credit_share_of_width_pct"])
    for lab in ("all", "first_half", "second_half", "backtest", "forward", "real_only", "estimated_only"):
        line(lab, res[lab])
    for y, b in res["by_year"].items():
        line(y, b)
    if "estimates_scaled_to_real" in res:
        print("  real/estimate", res["real_over_estimate"])
        for lab, b in res["estimates_scaled_to_real"].items():
            line("scaled " + lab, b)
    print("  pass mark:", res["pass_mark"], "PASS" if res["pass"] else "FAIL", "| real-quote trades positive:", res["real_quote_trades_positive"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
