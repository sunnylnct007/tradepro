"""PAPER_SPREAD_BOOK_V1: the rule, the fills, the exits and the readout (pure).

Spec: strategies/PAPER_SPREAD_BOOK_V1.md (registered 22 Dec 2026, before the
first row). A forward record of put spreads at in-session IBKR quotes, marked
once a day. Nothing here reads a network, a file or a broker, and nothing here
or in the job that calls it (cli/paper_spread_book.py) can place an order.

The entry rule is IV_RANK_NO_EARNINGS_GATES_V1's, step for step as `trades()`
in backtests/studies/rich_iv_spreads_v1.py chooses the legs.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from typing import Iterable

VERSION = "PAPER_SPREAD_BOOK_V1"
BOARD = "paper_spread_book"
SPEC = "strategies/PAPER_SPREAD_BOOK_V1.md"
LABEL = "forward record, no orders; the entry rule FAILED its backtest gates (closest spread rule)"

DTE_LO, DTE_HI, DTE_AIM = 30, 45, 37
DELTA_LO, DELTA_HI, DELTA_AIM = 0.20, 0.30, 0.25
LONG_SHARE, LONG_LO, LONG_HI = 0.05, 0.025, 0.08
RANK_LINE, MIN_READINGS, RANK_WINDOW_DAYS = 50.0, 100, 365
Q25, FEE = 0.25, 0.002
X1_SHARE, X2_MULTIPLE = 0.5, 3.0
SIGNALS_A_DAY = 2
RULE, CONTROL, UNRANKED = "RULE", "CONTROL", "UNRANKED"
FILLS = ("mid", "q25", "natural")
EXITS = ("X1", "X2", "X3")
JUDGED_FILL, JUDGED_EXITS = "q25", ("X1", "X3")
MAX_MISSING_SHARE = 0.25            # X1 and X2 are not judged past this share of missing marks
FIRST_READ_N, VERDICT_N, VERDICT_EXPIRIES, EXPIRY_GAP_DAYS = 30, 100, 12, 21
RUN_BEFORE_CLOSE_MIN, RETRY_UNTIL_BEFORE_CLOSE_MIN = 75, 30


# ── the session (§4.1, §6) ────────────────────────────────────────────────

def session(now: datetime, sessions: Iterable[date], close_utc_of) -> dict:
    """Is the US session open at `now`, by the exchange calendar the caller
    passes in (holidays and half-days included). `sessions` are trading dates
    around now; `close_utc_of(d)` is that session's close."""
    from zoneinfo import ZoneInfo
    ny = now.astimezone(ZoneInfo("America/New_York"))
    d = ny.date()
    if d not in set(sessions):
        return {"open": False, "session": d.isoformat(), "reason": "not a US trading session (weekend or holiday)"}
    close = close_utc_of(d)
    opened = datetime(d.year, d.month, d.day, 9, 30, tzinfo=ZoneInfo("America/New_York")).astimezone(timezone.utc)
    if close is None:
        return {"open": False, "session": d.isoformat(), "reason": "the session's close is not known"}
    half = close.astimezone(ZoneInfo("America/New_York")).hour < 16
    out = {"session": d.isoformat(), "close_utc": close.isoformat(), "half_day": half}
    if now < opened:
        return {**out, "open": False, "reason": "before the US open"}
    if now >= close:
        return {**out, "open": False, "reason": "after the close" + (" (early close)" if half else "")}
    return {**out, "open": True, "reason": "US session open"}


def in_run_slot(now: datetime, close_utc: datetime) -> bool:
    """The one run of a session: from 75 minutes before the close (14:45 New
    York; 11:45 on a half-day) until retries stop 30 minutes before it."""
    return (close_utc - timedelta(minutes=RUN_BEFORE_CLOSE_MIN + 5) <= now
            <= close_utc - timedelta(minutes=RETRY_UNTIL_BEFORE_CLOSE_MIN))


# ── the rule (§3) ─────────────────────────────────────────────────────────

def pick_expiry(expiries: Iterable[str], today: date) -> str | None:
    """30 to 45 calendar days out, nearest to 37. None in range = no trade."""
    ok = []
    for e in {str(x)[:10] for x in expiries if x}:
        dte = (date.fromisoformat(e) - today).days
        if DTE_LO <= dte <= DTE_HI:
            ok.append((abs(dte - DTE_AIM), e))
    return min(ok)[1] if ok else None


def candidate_fridays(today: date) -> list[str]:
    """Fridays 30 to 45 days out, nearest to 37 first: the dates a listed
    expiry can fall on when the chain has not told us which exist."""
    out = []
    for k in range(DTE_LO, DTE_HI + 1):
        d = today + timedelta(days=k)
        if d.weekday() == 4:
            out.append((abs(k - DTE_AIM), d.isoformat()))
    return [e for _, e in sorted(out)]


def two_sided(leg: dict | None) -> bool:
    try:
        return leg is not None and float(leg["ask"]) >= float(leg["bid"]) > 0
    except (KeyError, TypeError, ValueError):
        return False


def choose(legs: list[dict], spot: float) -> tuple[dict | None, dict | None, str]:
    """The short and long put, by the tested rule's own steps.

    Short: bid > 0, ask ≥ bid, |delta| inside 0.20 to 0.30, nearest 0.25.
    Long: ask > 0, strike 2.5% to 8% of spot below the short, nearest 5%.
    Returns (short, long, reason); a None leg carries why in `reason`."""
    def num(l, k):
        try:
            v = float(l.get(k))
            return v if math.isfinite(v) else None
        except (TypeError, ValueError):
            return None

    shorts = [l for l in legs
              if (num(l, "bid") or 0) > 0 and (num(l, "ask") or 0) >= (num(l, "bid") or 0)
              and num(l, "delta") is not None and DELTA_LO <= abs(num(l, "delta")) <= DELTA_HI]
    if not shorts:
        return None, None, "no_short: no two-sided put with delta inside 0.20 to 0.30"
    sh = min(shorts, key=lambda l: abs(abs(num(l, "delta")) - DELTA_AIM))     # first of equals, as argsort()[:1]
    k = float(sh["strike"])
    longs = [l for l in legs if (num(l, "ask") or 0) > 0 and num(l, "strike") is not None
             and LONG_LO * spot <= k - num(l, "strike") <= LONG_HI * spot]
    if not longs:
        return sh, None, "no_long: no put 2.5% to 8% of spot below the short"
    lg = min(longs, key=lambda l: abs(num(l, "strike") - (k - LONG_SHARE * spot)))
    return sh, lg, "chosen"


def credits(short: dict, long: dict) -> dict | None:
    """Entry credit per share at the three fills. None when the tested rule
    would not have taken it (mid or q25 not above zero, or q25 not under the width)."""
    w = abs(float(short["strike"]) - float(long["strike"]))
    nat = float(short["bid"]) - float(long["ask"])
    mid = (float(short["bid"]) + float(short["ask"])) / 2 - (float(long["bid"]) + float(long["ask"])) / 2
    q = mid - Q25 * (mid - nat)
    if not (w > 0 and mid > 0 and 0 < q < w):
        return None
    return {"width": round(w, 4), "credit_mid": round(mid, 4), "credit_q25": round(q, 4), "credit_natural": round(nat, 4)}


def costs(short: dict, long: dict) -> dict:
    """Cost to close per share at the three fills (buy the short back, sell the long)."""
    nat = float(short["ask"]) - float(long["bid"])
    mid = (float(short["bid"]) + float(short["ask"])) / 2 - (float(long["bid"]) + float(long["ask"])) / 2
    return {"cost_mid": round(mid, 4), "cost_q25": round(mid + Q25 * (nat - mid), 4), "cost_natural": round(nat, 4)}


def held_quotes(now4: tuple, captured4: tuple | None) -> bool:
    """§4.3: the two legs' four quotes all identical, to the cent, to the last
    capture from an earlier session. That is a held quote, not a market."""
    if captured4 is None or any(v is None for v in captured4) or any(v is None for v in now4):
        return False
    return all(round(float(a), 2) == round(float(b), 2) for a, b in zip(now4, captured4))


def iv_rank(iv_now: float | None, readings: Iterable[tuple[str, float]], today: date) -> dict:
    """One-year rank, 100 × (now − low) ÷ (high − low), over the readings of
    the 365 days BEFORE today. Not a percentile. `rank` is None under 100
    readings or with no range, which is the UNRANKED arm."""
    lo_day = (today - timedelta(days=RANK_WINDOW_DAYS)).isoformat()
    w = [float(v) for d, v in readings
         if v is not None and lo_day <= str(d)[:10] < today.isoformat() and math.isfinite(float(v)) and float(v) > 0]
    out = {"iv_rank": None, "iv_rank_readings": len(w), "iv_low_1y": (min(w) if w else None),
           "iv_high_1y": (max(w) if w else None)}
    if iv_now is None or len(w) < MIN_READINGS or max(w) <= min(w):
        return out
    out["iv_rank"] = round(min(max(100 * (float(iv_now) - min(w)) / (max(w) - min(w)), 0.0), 100.0), 2)
    return out


def arm_of(rank: float | None) -> str:
    if rank is None:
        return UNRANKED
    return RULE if rank >= RANK_LINE else CONTROL


def earnings_gate(kind: str, next_date: str | None, basis: str, entry: date, expiry: str) -> tuple[bool, str]:
    """No report between entry and expiry. Unknown = left out. ETFs exempt."""
    if kind == "etf":
        return True, "etf: exempt"
    if not next_date:
        return False, f"earnings_unknown: {basis}"
    if entry.isoformat() < next_date <= expiry:                  # (entry, expiry], as the tested rule
        return False, f"earnings_inside: reports {next_date}, on or before the {expiry} expiry ({basis})"
    return True, basis


def may_enter(arm: str, held_arms: set[str]) -> tuple[bool, bool]:
    """(enter?, also_control). One unit per name and expiry, entered the first
    day it qualifies for its arm. The one second entry the spec allows: a
    CONTROL name whose rank later reaches 50 enters RULE for the same expiry."""
    if arm in held_arms:
        return False, False
    if not held_arms:
        return True, False
    if arm == RULE and held_arms == {CONTROL}:
        return True, True
    return False, False


def mark_signals(new_rows: list[dict]) -> list[dict]:
    """The day's two highest-ranked new RULE rows get signal = true."""
    top = sorted((r for r in new_rows if r["arm"] == RULE), key=lambda r: -float(r["iv_rank"]))[:SIGNALS_A_DAY]
    keys = {(r["symbol"], r["expiry"]) for r in top}
    return [{**r, "signal": r["arm"] == RULE and (r["symbol"], r["expiry"]) in keys} for r in new_rows]


# ── exits (§5) ────────────────────────────────────────────────────────────

def pnl_share(credit: float, cost: float, width: float, *, paid_to_close: bool) -> float:
    """Result as a share of width after fees: 0.2% of width on entry, and
    again on any close or in-the-money expiry."""
    return round((credit - cost) / width - FEE - (FEE if paid_to_close else 0.0), 6)


def exits_at_mark(spread: dict, mark: dict, closed: set[tuple[str, str]]) -> list[dict]:
    """X1 and X2 checked once, at the day's mark, each at its own fill. X3
    never closes before expiry. `closed` holds (exit, fill) already written."""
    if mark.get("status") != "ok":
        return []
    out, w = [], float(spread["width"])
    for fill in FILLS:
        credit, cost = float(spread[f"credit_{fill}"]), float(mark[f"cost_{fill}"])
        if ("X1", fill) not in closed and cost <= X1_SHARE * credit:
            out.append({"spread_id": spread["id"], "exit": "X1", "fill": fill, "closed_session": mark["session"],
                        "reason": f"cost to close {cost:.2f} is at or under 50% of the {credit:.2f} credit",
                        "pnl_share_of_width": pnl_share(credit, cost, w, paid_to_close=True)})
        if ("X2", fill) not in closed and credit > 0 and cost >= X2_MULTIPLE * credit:
            out.append({"spread_id": spread["id"], "exit": "X2", "fill": fill, "closed_session": mark["session"],
                        "reason": f"cost to close {cost:.2f} reached 3 times the {credit:.2f} credit",
                        "pnl_share_of_width": pnl_share(credit, cost, w, paid_to_close=True)})
    return out


def settle(spread: dict, close_px: float, session_of_close: str, closed: set[tuple[str, str]]) -> list[dict]:
    """Expiry on the official close: loss = min(max(short − close, 0), width).
    Every (exit, fill) still open is settled here, X3 always."""
    w = float(spread["width"])
    loss = min(max(float(spread["short_strike"]) - float(close_px), 0.0), w)
    out = []
    for ex in EXITS:
        for fill in FILLS:
            if (ex, fill) in closed:
                continue
            out.append({"spread_id": spread["id"], "exit": ex, "fill": fill, "closed_session": session_of_close,
                        "reason": (f"expired: close {close_px:.2f}, loss {loss:.2f} of {w:.2f} width" if loss > 0
                                   else f"expired worthless: close {close_px:.2f} above the {float(spread['short_strike']):g} short"),
                        "pnl_share_of_width": pnl_share(float(spread[f"credit_{fill}"]), loss, w, paid_to_close=loss > 0)})
    return out


def contracts_for(max_loss: float | None, width: float, credit: float) -> int | None:
    """Whole contracts whose worst case fits `max_loss` (same currency as the option)."""
    worst = (width - credit) * 100
    if not max_loss or worst <= 0:
        return None
    return int(max_loss // worst)


# ── the readout (§8) ──────────────────────────────────────────────────────

def _d(x) -> str:
    return str(x)[:10]


def _cluster_t(values_by_cluster: dict[str, list[float]]) -> float | None:
    """t of the mean, clustered: one observation per cluster (its mean)."""
    means = [sum(v) / len(v) for v in values_by_cluster.values() if v]
    n = len(means)
    if n < 2:
        return None
    m = sum(means) / n
    var = sum((x - m) ** 2 for x in means) / (n - 1)
    return round(m / math.sqrt(var / n), 2) if var > 0 else None


def independent_expiries(expiries: Iterable[str]) -> int:
    """Expiry dates at least 21 days apart, counted greedily from the earliest."""
    n, last = 0, None
    for e in sorted({_d(x) for x in expiries}):
        d = date.fromisoformat(e)
        if last is None or (d - last).days >= EXPIRY_GAP_DAYS:
            n, last = n + 1, d
    return n


def missing_share(spread: dict, marks: list[dict], expected_sessions: list[str]) -> float | None:
    """Share of the sessions a spread should have been marked on that hold no valid mark."""
    if not expected_sessions:
        return None
    ok = {_d(m["session"]) for m in marks if m.get("status") == "ok"}
    return round(1 - len(ok & set(expected_sessions)) / len(expected_sessions), 4)


def readout(spreads: list[dict], marks: list[dict], exits: list[dict], *,
            sessions_between=None, today: str | None = None) -> dict:
    """The record by arm, exit and fill, and where the two readouts stand.
    `sessions_between(a, b)` lists the trading sessions after a, up to b."""
    by_id = {s["id"]: s for s in spreads}
    marks_of: dict = {}
    for m in marks:
        marks_of.setdefault(m["spread_id"], []).append(m)
    exits_of: dict = {}
    for x in exits:
        exits_of.setdefault(x["spread_id"], {})[(x["exit"], x["fill"])] = x

    # coverage: marks present against marks expected, per spread
    cover, expected_total, present_total = {}, 0, 0
    for s in spreads:
        end = min(_d(s["expiry"]), today or _d(s["expiry"]))
        exp = [d for d in (sessions_between(_d(s["entry_at_utc"]), end) if sessions_between else []) if d < _d(s["expiry"])]
        got = {_d(m["session"]) for m in marks_of.get(s["id"], []) if m.get("status") == "ok"}
        cover[s["id"]] = (1 - len(got & set(exp)) / len(exp)) if exp else 0.0
        expected_total += len(exp)
        present_total += len(got & set(exp))

    table = []
    for arm in (RULE, CONTROL, UNRANKED):
        for ex in EXITS:
            for fill in FILLS:
                rows = []
                for s in spreads:
                    x = exits_of.get(s["id"], {}).get((ex, fill))
                    if s["arm"] != arm or x is None:
                        continue
                    if ex in ("X1", "X2") and cover[s["id"]] > MAX_MISSING_SHARE:
                        continue                                   # not judged: too many missing marks
                    rows.append((s, float(x["pnl_share_of_width"]), _d(x["closed_session"])))
                if not rows:
                    table.append({"arm": arm, "exit": ex, "fill": fill, "closed": 0})
                    continue
                vals = [v for _, v, _ in rows]
                by_exp: dict = {}
                for s, v, _ in rows:
                    by_exp.setdefault(_d(s["expiry"]), []).append(v)
                table.append({"arm": arm, "exit": ex, "fill": fill, "closed": len(rows),
                              "mean_pct_of_width": round(100 * sum(vals) / len(vals), 2),
                              "won_pct": round(100 * sum(v > 0 for v in vals) / len(vals), 1),
                              "t_clustered_by_expiry": _cluster_t(by_exp),
                              "independent_expiries": independent_expiries(by_exp)})

    def cell(arm, ex, fill):
        return next(r for r in table if (r["arm"], r["exit"], r["fill"]) == (arm, ex, fill))

    rule_x1 = cell(RULE, "X1", JUDGED_FILL)
    first_read = {"needs": f"{FIRST_READ_N} closed RULE spreads under X1", "closed": rule_x1["closed"],
                  "reached": rule_x1["closed"] >= FIRST_READ_N,
                  "note": "answers whether rows arrive, the gap between fills and the direction; no rule changes on it"}
    verdict = {}
    for ex in JUDGED_EXITS:
        c = cell(RULE, ex, JUDGED_FILL)
        ready = c["closed"] >= VERDICT_N and c.get("independent_expiries", 0) >= VERDICT_EXPIRIES
        v = {"closed": c["closed"], "independent_expiries": c.get("independent_expiries", 0),
             "needs": f"{VERDICT_N} closed RULE spreads across {VERDICT_EXPIRIES} independent expiries", "ready": ready}
        if ready:
            v["gates"] = _gates(spreads, exits_of, cover, ex, present_total, expected_total)
            v["passes"] = all(g["pass"] for g in v["gates"].values())
            mid, nat = cell(RULE, ex, "mid"), cell(RULE, ex, "natural")
            v["beside"] = {"mid_mean_pct": mid.get("mean_pct_of_width"), "natural_mean_pct": nat.get("mean_pct_of_width")}
            if v["passes"] and (nat.get("mean_pct_of_width") or 0) < 0:
                v["headline"] = "PASSES at q25 but LOSES at the natural (bid/ask) fill"
        verdict[ex] = v
    paired = [float(xs[("X1", JUDGED_FILL)]["pnl_share_of_width"]) - float(xs[("X3", JUDGED_FILL)]["pnl_share_of_width"])
              for sid, xs in exits_of.items()
              if by_id.get(sid, {}).get("arm") == RULE and ("X1", JUDGED_FILL) in xs and ("X3", JUDGED_FILL) in xs]
    return {"record": table, "first_read": first_read, "verdict": verdict,
            "x1_minus_x3": {"pairs": len(paired),
                            "mean_pct_of_width": (round(100 * sum(paired) / len(paired), 2) if paired else None)},
            "coverage": {"marks_expected": expected_total, "marks_present": present_total,
                         "pct": (round(100 * present_total / expected_total, 1) if expected_total else None)}}


def _gates(spreads, exits_of, cover, ex, present_total, expected_total) -> dict:
    def rows(arm):
        out = []
        for s in spreads:
            x = exits_of.get(s["id"], {}).get((ex, JUDGED_FILL))
            if s["arm"] == arm and x is not None and not (ex == "X1" and cover[s["id"]] > MAX_MISSING_SHARE):
                out.append((s, float(x["pnl_share_of_width"]), _d(x["closed_session"])))
        return out

    rule, control = rows(RULE), rows(CONTROL)
    vals = [v for _, v, _ in rule]
    mean = sum(vals) / len(vals)
    by_exp: dict = {}
    for s, v, _ in rule:
        by_exp.setdefault(_d(s["expiry"]), []).append(v)
    t1 = _cluster_t(by_exp)
    ordered = sorted(rule, key=lambda r: r[2])
    h = len(ordered) // 2
    halves = [sum(v for _, v, _ in part) / len(part) for part in (ordered[:h], ordered[h:]) if part]
    # RULE minus CONTROL, per expiry, on expiries both arms hold
    cby: dict = {}
    for s, v, _ in control:
        cby.setdefault(_d(s["expiry"]), []).append(v)
    diffs = {e: [sum(v) / len(v) - sum(cby[e]) / len(cby[e])] for e, v in by_exp.items() if e in cby}
    dmean = (sum(x[0] for x in diffs.values()) / len(diffs)) if diffs else None
    t3 = _cluster_t(diffs)
    profit = sum(vals)

    def top_share(key):
        if profit <= 0:
            return None
        g: dict = {}
        for s, v, c in rule:
            g[key(s, c)] = g.get(key(s, c), 0.0) + v
        return round(max(g.values()) / profit, 3)

    name_share = top_share(lambda s, c: s["symbol"])
    q_share = top_share(lambda s, c: f"{c[:4]}Q{(int(c[5:7]) - 1) // 3 + 1}")
    cov = (present_total / expected_total) if expected_total else None
    return {
        "P1": {"test": "mean after fees above zero, t ≥ 2 clustered by expiry",
               "value": {"mean_pct": round(100 * mean, 2), "t": t1}, "pass": bool(mean > 0 and t1 is not None and t1 >= 2)},
        "P2": {"test": "above zero in each half by date", "value": [round(100 * x, 2) for x in halves],
               "pass": bool(len(halves) == 2 and all(x > 0 for x in halves))},
        "P3": {"test": "RULE minus CONTROL above zero, t ≥ 2 clustered by expiry",
               "value": {"mean_pct": (round(100 * dmean, 2) if dmean is not None else None), "t": t3},
               "pass": bool(dmean is not None and dmean > 0 and t3 is not None and t3 >= 2)},
        "P4": {"test": "no name or calendar quarter over 40% of the profit",
               "value": {"top_name_share": name_share, "top_quarter_share": q_share},
               "pass": bool(name_share is not None and q_share is not None and name_share <= 0.4 and q_share <= 0.4)},
        "P5": {"test": "at least 90% of expected marks present",
               "value": (round(100 * cov, 1) if cov is not None else None), "pass": bool(cov is not None and cov >= 0.9)},
    }
