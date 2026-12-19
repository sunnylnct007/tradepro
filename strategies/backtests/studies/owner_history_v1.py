"""OWNER_HISTORY_V1: do the owner's own executions show day-selection skill?

Pass marks: strategies/OWNER_HISTORY_V1.md (registered before any figure).

    python -m backtests.studies.owner_history_v1                 # print the public summary
    python -m backtests.studies.owner_history_v1 --write         # also backtests/owner_history_v1_result.json

The broker report is PRIVATE and is read from outside the repository
(default ~/.cache/tradepro/owner_history/trades_2026.csv, or --report). The
per-trade detail is written beside it, never here. What this module prints and
writes into the repository carries counts, percentages and pass/fail only: no
name, price, strike or amount.

Bars: /api/marketdata/candles (the golden bar store).
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
import math
import statistics as st
from datetime import datetime, timezone
from pathlib import Path

PRIVATE = Path.home() / ".cache" / "tradepro" / "owner_history"
OUT = Path(__file__).resolve().parents[1] / "owner_history_v1_result.json"
START, END = "2026-05-20", "2026-12-18"
AFTER_END = "2026-12-19"                       # the candles route excludes its "to" day
MAX_NAME_SHARE, MIN_TRADES, MIN_T = 0.40, 30, 2.0


# ---------------------------------------------------------------- the report
def read_report(path: Path) -> list[dict]:
    """Executions from a broker activity report (CSV, one header row somewhere
    near the top that starts with the account column)."""
    rows = list(csv.reader(path.open()))
    h = next(i for i, r in enumerate(rows) if "TradeDate" in r and "Buy/Sell" in r)
    head = rows[h]
    out = []
    for r in rows[h + 1:]:
        if len(r) != len(head):
            continue
        d = dict(zip(head, r))
        if d.get("LevelOfDetail") != "EXECUTION":
            continue
        day = d["TradeDate"]
        out.append({
            "cls": d["AssetClass"], "ccy": d["CurrencyPrimary"], "sym": d["Symbol"].strip(),
            "und": d["UnderlyingSymbol"].strip(), "date": f"{day[:4]}-{day[4:6]}-{day[6:]}",
            "when": d["DateTime"], "qty": float(d["Quantity"]), "px": float(d["TradePrice"]),
            "comm": float(d["IBCommission"] or 0), "mult": float(d["Multiplier"] or 1),
            "book": d["TransactionType"] == "BookTrade", "codes": set(filter(None, d["Notes/Codes"].split(";"))),
            "oc": d["Open/CloseIndicator"], "broker_realised": float(d["FifoPnlRealized"] or 0),
            "broker_close": float(d["ClosePrice"] or 0), "mtm": float(d["MtmPnl"] or 0),
            "proceeds": float(d["Proceeds"] or 0), "right": d["Put/Call"], "order": d["IBOrderID"],
        })
    return sorted(out, key=lambda e: (e["date"], e["when"]))


def split_factor(e: dict, bars: dict) -> float:
    """Stored bars are split-adjusted; the report is not. The report's own
    close for the day over the stored close gives the factor (1 if no split)."""
    b = bars.get(e["date"])
    if not b or not e["broker_close"] or not b.get("close"):
        return 1.0
    f = e["broker_close"] / b["close"]
    return float(round(f)) if f > 1.5 else 1.0


# ---------------------------------------------------------------- lots
def match_lots(execs: list[dict], bars: dict[str, dict]) -> tuple[list[dict], dict]:
    """First-in first-out per name in split-adjusted shares. Returns lots
    (closed pieces and what is still open) and a cross-check against the
    broker's own realised figure on the same closing executions."""
    open_lots: dict[str, list[dict]] = collections.defaultdict(list)
    lots, no_entry = [], 0
    mine = theirs = 0.0
    for e in execs:
        f = split_factor(e, bars.get(e["sym"], {}))
        qty, px, rem = e["qty"] * f, e["px"] / f, abs(e["qty"] * f)
        comm_each = e["comm"] / rem if rem else 0.0
        book, sign = open_lots[e["sym"]], (1 if qty > 0 else -1)
        closing = bool(book) and book[0]["dir"] == -sign
        if not closing and e["oc"] == "C":
            no_entry += 1                      # opened before the report starts
            continue
        got, clean = 0.0, closing and not e["book"]
        while rem > 1e-9 and book and book[0]["dir"] == -sign:
            lot = book[0]
            m = min(rem, lot["qty"])
            pnl = lot["dir"] * (px - lot["px"]) * m + (lot["comm_each"] + comm_each) * m
            lots.append({**{k: lot[k] for k in ("sym", "dir", "px", "date", "assigned", "comm_each")},
                         "qty": m, "exit_px": px, "exit_date": e["date"], "exit_assigned": e["book"],
                         "pnl": pnl, "open": False})
            got += pnl
            clean = clean and not lot["assigned"]
            lot["qty"] -= m
            rem -= m
            if lot["qty"] <= 1e-9:
                book.pop(0)
        if clean:                              # assignment rows carry option premium at the broker
            mine += got
            theirs += e["broker_realised"]
        if rem > 1e-9:
            book.append({"sym": e["sym"], "dir": sign, "px": px, "date": e["date"], "qty": rem,
                         "assigned": e["book"], "comm_each": comm_each})
    for sym, book in open_lots.items():
        last = bars.get(sym, {}).get(END)
        for lot in book:
            mark = last["close"] if last else None
            lots.append({**{k: lot[k] for k in ("sym", "dir", "px", "date", "assigned", "comm_each", "qty")},
                         "exit_px": mark, "exit_date": END if mark else None, "exit_assigned": False,
                         "pnl": (lot["dir"] * (mark - lot["px"]) + lot["comm_each"]) * lot["qty"] if mark else None,
                         "open": True})
    return lots, {"closes_without_an_entry_in_the_report": no_entry, "matched": mine, "broker": theirs}


# ---------------------------------------------------------------- comparison
def null_return(bars: dict, direction: int, held: int, skip: str) -> float | None:
    """Same name, same direction, entered at the close of every other session
    in the window and held the same number of sessions (0 = open to close)."""
    days = sorted(d for d in bars if START <= d <= END)
    v = []
    for i, d in enumerate(days):
        if d == skip:
            continue
        if held == 0:
            v.append(direction * (bars[d]["close"] / bars[d]["open"] - 1))
        elif i + held < len(days):
            v.append(direction * (bars[days[i + held]]["close"] / bars[d]["close"] - 1))
    return st.mean(v) if v else None


def trades(lots: list[dict], bars: dict[str, dict], spy: dict) -> list[dict]:
    groups: dict[tuple, list[dict]] = collections.defaultdict(list)
    for lot in lots:
        groups[(lot["sym"], lot["date"], lot["dir"], lot["assigned"] or lot["exit_assigned"])].append(lot)
    spy_days = sorted(spy)
    sma = {}
    for i, d in enumerate(spy_days):
        if i >= 200:
            sma[d] = st.mean(spy[x]["close"] for x in spy_days[i - 200:i])
    out = []
    for (sym, date, direction, assigned), L in sorted(groups.items(), key=lambda kv: kv[0][1]):
        priced = [x for x in L if x["pnl"] is not None]
        if not priced:
            continue
        cost = sum(x["px"] * x["qty"] for x in priced)
        b = bars.get(sym, {})
        days = sorted(b)
        ex_num = ex_den = 0.0
        held_all, spy_span = [], []
        for x in priced:
            if date not in b or x["exit_date"] not in b:
                continue
            held = days.index(x["exit_date"]) - days.index(date)
            n = null_return(b, direction, held, date)
            if n is None:
                continue
            r = x["pnl"] / (x["px"] * x["qty"])
            ex_num += (r - n) * x["qty"]
            ex_den += x["qty"]
            held_all.append(held)
            if date in spy and x["exit_date"] in spy:
                spy_span.append(spy[x["exit_date"]]["close"] / (spy[date]["open"] if held == 0 else spy[date]["close"]) - 1)
        prev = days[days.index(date) - 1] if date in b and days.index(date) > 0 else None
        entry_px = cost / sum(x["qty"] for x in priced)
        prior_spy = max((d for d in spy_days if d < date), default=None)
        out.append({
            "sym": sym, "date": date, "dir": direction, "assigned": assigned, "cost": cost,
            "pnl": sum(x["pnl"] for x in priced), "ret": sum(x["pnl"] for x in priced) / cost,
            "excess": ex_num / ex_den if ex_den else None,
            "held": max(held_all) if held_all else None, "any_open": any(x["open"] for x in priced),
            "down_day_entry": (entry_px < b[prev]["close"]) if prev else None,
            "spy_above_200d": (spy[prior_spy]["close"] > sma[prior_spy]) if prior_spy in sma else None,
            "spy_span": st.mean(spy_span) if spy_span else None,
            "entry_vs_close_bp": direction * (entry_px / b[date]["close"] - 1) * 1e4 if date in b else None,
            "received": all(x["assigned"] for x in priced),
            "from_assignment_close": (direction * (sum(x["exit_px"] * x["qty"] for x in priced)
                                                   / sum(x["qty"] for x in priced) / b[date]["close"] - 1)
                                      if assigned and all(x["assigned"] for x in priced) and date in b else None),
        })
    return out


def tstat(v: list[float]) -> float | None:
    if len(v) < 3 or st.pstdev(v) == 0:
        return None
    return st.mean(v) / (st.stdev(v) / math.sqrt(len(v)))


def block(T: list[dict]) -> dict | None:
    if not T:
        return None
    ex = [t["excess"] for t in T if t["excess"] is not None]
    t = tstat(ex)
    return {"trades": len(T), "mean_return_pct": round(100 * st.mean(x["ret"] for x in T), 2),
            "median_return_pct": round(100 * st.median(x["ret"] for x in T), 2),
            "won_pct": round(100 * sum(x["ret"] > 0 for x in T) / len(T)),
            "return_on_all_money_put_in_pct": round(100 * sum(x["pnl"] for x in T) / sum(x["cost"] for x in T), 2),
            "with_a_comparison": len(ex), "mean_excess_pts": round(100 * st.mean(ex), 2) if ex else None,
            "t": round(t, 2) if t is not None else None}


# ---------------------------------------------------------------- options
def options(execs: list[dict], stock_assign: list[dict]) -> dict:
    by: dict[str, list[dict]] = collections.defaultdict(list)
    for e in execs:
        by[e["sym"]].append(e)
    closed = opened_short = opened_long = still_open = gained = assigned = expired = 0
    sold = net = 0.0
    for sym, E in by.items():
        pos = sum(e["qty"] for e in E)
        first = E[0]
        if abs(pos) > 1e-9:
            still_open += 1
            continue
        closed += 1
        short = first["qty"] < 0
        opened_short += short
        opened_long += not short
        cash = sum(e["proceeds"] + e["comm"] for e in E)
        net += cash
        if short:
            sold += sum(e["proceeds"] for e in E if e["qty"] < 0 and e["oc"] == "O")
        gained += cash > 0
        assigned += any("A" in e["codes"] for e in E)
        expired += any("Ep" in e["codes"] for e in E)
    mark = sum(e["mtm"] for e in stock_assign)
    return {"contracts_closed": closed, "opened_by_selling": opened_short, "opened_by_buying": opened_long,
            "contracts_still_open_not_measured": still_open,
            "closed_for_a_cash_gain_pct": round(100 * gained / closed) if closed else None,
            "assigned": assigned, "expired_worthless": expired,
            "net_option_cash_as_share_of_premium_sold_pct": round(100 * net / sold, 1) if sold else None,
            "same_with_assigned_stock_marked_at_that_days_close_pct": round(100 * (net + mark) / sold, 1) if sold else None,
            "note": "per contract, legs of a spread counted separately; assigned stock marked at the assignment day's close"}


# ---------------------------------------------------------------- the test
def evaluate(execs: list[dict], bars: dict[str, dict]) -> tuple[dict, dict]:
    """(public summary, private detail)."""
    stock = [e for e in execs if e["cls"] == "STK" and e["ccy"] == "USD"]
    opts = [e for e in execs if e["cls"] == "OPT"]
    spy = bars.get("SPY", {})
    lots, check = match_lots(stock, bars)
    T = trades(lots, bars, spy)
    G = [t for t in T if not t["assigned"]]
    A = [t for t in T if t["assigned"]]
    R = [t for t in A if t["received"]]
    ex = [t["excess"] for t in G if t["excess"] is not None]
    total = sum(t["pnl"] for t in G)
    by_name: dict[str, float] = collections.defaultdict(float)
    n_by_name: collections.Counter = collections.Counter()
    for t in G:
        by_name[t["sym"]] += t["pnl"]
        n_by_name[t["sym"]] += 1
    top = max(by_name.values()) / total if total > 0 else None
    half = len(G) // 2
    h1 = [t["excess"] for t in G[:half] if t["excess"] is not None]
    h2 = [t["excess"] for t in G[half:] if t["excess"] is not None]
    t_all = tstat(ex)
    diff = abs(check["matched"] - check["broker"]) / abs(check["broker"]) if check["broker"] else None
    gates = [
        {"id": "O1", "test": f"at least {MIN_TRADES} trades", "result": str(len(G)), "pass": len(G) >= MIN_TRADES},
        {"id": "O2", "test": f"mean excess above 0 with t at least {MIN_T}",
         "result": f"{100 * st.mean(ex):+.2f} pts, t {t_all:.2f}" if ex and t_all is not None else "no comparison",
         "pass": bool(ex) and t_all is not None and st.mean(ex) > 0 and t_all >= MIN_T},
        {"id": "O3", "test": "mean return above 0 after commissions, and total net profit above 0",
         "result": f"mean {100 * st.mean(t['ret'] for t in G):+.2f}%, total {'above' if total > 0 else 'below'} 0" if G else "no trades",
         "pass": bool(G) and st.mean(t["ret"] for t in G) > 0 and total > 0},
        {"id": "O4", "test": f"no single name more than {int(100 * MAX_NAME_SHARE)}% of total net profit",
         "result": f"largest {100 * top:.0f}%" if top is not None else "total net profit not above 0",
         "pass": top is not None and top <= MAX_NAME_SHARE},
        {"id": "O5", "test": "mean excess above 0 in each half by entry date",
         "result": (f"first {100 * st.mean(h1):+.2f} pts, second {100 * st.mean(h2):+.2f} pts" if h1 and h2 else "no comparison"),
         "pass": bool(h1 and h2) and st.mean(h1) > 0 and st.mean(h2) > 0},
    ]
    top3 = [s for s, _ in n_by_name.most_common(3)]
    months = sorted({t["date"][:7] for t in G})
    ev = [t["entry_vs_close_bp"] for t in G if t["entry_vs_close_bp"] is not None]
    spans = [t["spy_span"] for t in G if t["spy_span"] is not None and t["dir"] == 1]
    public = {
        "study": "owner_history_v1", "window": [START, END],
        "passed": sum(g["pass"] for g in gates), "of": len(gates), "gates": gates,
        "graded": block(G),
        "cross_check": {"matched_vs_broker_realised_difference_pct": round(100 * diff, 2) if diff is not None else None,
                        "closes_without_an_entry_in_the_report": check["closes_without_an_entry_in_the_report"]},
        "reported": {
            "long": block([t for t in G if t["dir"] == 1]), "short": block([t for t in G if t["dir"] == -1]),
            "same_day": block([t for t in G if t["held"] == 0]),
            "overnight_or_longer": block([t for t in G if t["held"] not in (None, 0)]),
            "still_partly_open_marked_at_the_last_close": block([t for t in G if t["any_open"]]),
            "fully_closed": block([t for t in G if not t["any_open"]]),
            "long_entry_below_previous_close": block([t for t in G if t["dir"] == 1 and t["down_day_entry"] is True]),
            "long_entry_above_previous_close": block([t for t in G if t["dir"] == 1 and t["down_day_entry"] is False]),
            "spy_above_200d": block([t for t in G if t["spy_above_200d"] is True]),
            "spy_below_200d": block([t for t in G if t["spy_above_200d"] is False]),
            "by_month": {m: block([t for t in G if t["date"][:7] == m]) for m in months},
            "names_traded": len(n_by_name),
            "three_most_traded_names": {
                "share_of_trades_pct": round(100 * sum(n_by_name[s] for s in top3) / len(G)) if G else None,
                "block": block([t for t in G if t["sym"] in top3]),
                "everything_else": block([t for t in G if t["sym"] not in top3])},
            "spy_over_the_same_spans_long_trades_mean_pct": round(100 * st.mean(spans), 2) if spans else None,
            "entry_fill_vs_that_sessions_close_bp": {"n": len(ev), "mean": round(st.mean(ev), 1),
                                                     "median": round(st.median(ev), 1)} if ev else None,
            "stock_delivered_by_assignment_entered_on_an_exchange": block([t for t in A if not t["received"]]),
            "assigned_stock": {"positions": len(R),
                               "mean_return_from_the_strike_pct": round(100 * st.mean(t["ret"] for t in R), 2) if R else None,
                               "mean_return_from_the_assignment_days_close_pct": round(100 * st.mean(
                                   t["from_assignment_close"] for t in A if t["from_assignment_close"] is not None), 2)
                               if any(t["from_assignment_close"] is not None for t in A) else None},
            "options": options(opts, [e for e in stock if e["book"]]),
            "names_without_stored_bars": sum(1 for s in n_by_name if not bars.get(s)),
        },
    }
    private = {"trades": T, "by_name_net": dict(sorted(by_name.items(), key=lambda kv: kv[1])),
               "trades_by_name": dict(n_by_name), "graded_total_net": total,
               "graded_money_put_in": sum(t["cost"] for t in G), "cross_check": check}
    return public, private


def load_bars(names: set[str], base: str, token: str | None) -> dict[str, dict]:
    import requests
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {token}"} if token else {})
    out = {}
    for sym in sorted(names | {"SPY"}):
        r = s.get(f"{base}/api/marketdata/candles", timeout=60,
                  params={"symbol": sym, "from": "2025-01-01", "to": AFTER_END, "interval": "1d"})
        out[sym] = {c["timestamp"][:10]: c for c in (r.json().get("candles") or [])} if r.status_code == 200 else {}
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--report", default=str(PRIVATE / "trades_2026.csv"))
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)
    from tradepro_strategies.cli.push_to_api import load_credentials
    base, token = load_credentials()
    execs = read_report(Path(a.report))
    bars = load_bars({e["sym"] for e in execs if e["cls"] == "STK" and e["ccy"] == "USD"}, base.rstrip("/"), token)
    public, private = evaluate(execs, bars)
    public["as_of_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    print(json.dumps(public, indent=1))
    detail = Path(a.report).parent / "owner_history_v1_detail.json"
    detail.write_text(json.dumps(private, indent=1, default=str) + "\n")
    if a.write:
        OUT.write_text(json.dumps(public, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
