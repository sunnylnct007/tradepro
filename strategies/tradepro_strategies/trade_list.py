"""One trade list for spreads, version 2: every name, one result, one reason. NO orders.

Owner, 23 Dec 2026: "TradePro is not doing its job if we don't have it in one
place." Spec: strategies/TRADE_LIST_V2.md. It joins parts that already exist,
sends no orders, changes no paper book, and leaves spread_check and its price
rule as they are.

FROZEN UNTIL THE 29 JAN 2027 REVIEW. Nothing in the checks, the results or the
order changes before then. Fix bugs only; new ideas go on the review list.

Four checks, in order, the same for puts and calls. The first failure names the row.

  1 data            at least 200 daily closes, the last one from the last session
  2 earnings        none on or before expiry; an unknown date is CHECK, not a pass
  3 price rule      the existing rule (spread_candidates.best_spreads), unchanged
  4 similar movers  credit at least 1.5 times the average loss of every stock in the
                    scan universe on dates when it was moving about as much

Version 1's chart checks were tested on six years of prices and did not reduce
losses. Trend, swings, averages, the 12-month high, the desk verdict and the
volatility readings are shown on each row and never pass, reject or rank it.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Callable

import numpy as np

ARTIFACT_UNIVERSE = "trade_list"
VERSION = "TRADE_LIST_V2"
LABEL = "Screening rules, not a proven edge."
FROZEN = "Checks frozen until the 29 Jan 2027 review: bugs only."
SCREEN_KEY = "ibkr_screen_names"
RECORD_KEY = "trade_list_record"
MIN_CLOSES = 200
SWING_WINDOW, SWING_BEFORE, SWING_AFTER, SWING_MIN_AFTER = 75, 4, 4, 2
PEAK_SESSIONS = 252
MOVERS_FROM = "2021-01-01"             # one test date every 5 sessions from here
MOVERS_STEP = 5
MOVERS_BAND = 0.25                     # 30-day volatility within 25% of the candidate's today
MOVERS_MULTIPLE = 1.5
MOVERS_MIN_ROWS, MOVERS_MIN_MONTHS = 300, 24
HV_WINDOW = 30
CLOSE_CREDIT = 0.80                    # CLOSE: credit at least this share of what is needed
PAIRS_TRIED = 25                       # passing pairs put through check 4, best-ranked first
SCREEN_OLD_DAYS = 7
RECORD_KEEP = 3000
BID_RECORD_KEY = "bid_credit_record"   # owner, 25 Dec 2026: every pair that passes the price rule at the bid/ask credit
BID_KIND = "BID_PASS"
BID_RECORD_KEEP = 6000
BID_RECORD_FROM = "2026-12-28"         # owner: "From Monday". Earlier sessions are not recorded
BID_SPEC = "strategies/BID_CREDIT_RECORD_V1.md"
SHORTLIST_MAX = 15
SHORTLIST_REASON = 40
SHORTLIST_PRICE_STEPS = (-0.02, -0.01, 0.0, 0.01, 0.02)   # the reference price, and 1% and 2% either side
SHORTLIST_KEYS = ("symbol", "side", "expiry", "short_strike", "long_strike", "result", "reason", "credit_now", "min_credit",
                  "quote_time", "quote_source", "earnings_date", "max_loss_gbp", "take_profit")
READY, CLOSE, CHECK, NO = "READY", "CLOSE", "CHECK", "NO"
ORDER = {READY: 0, CLOSE: 1, CHECK: 2, NO: 3}
STORED_PASS = "passes on last night's prices"
CHECKS = {1: "data", 2: "earnings", 3: "price rule", 4: "similar movers"}


# ── check 4: similar movers (pure) ────────────────────────────────────────


def hv_series(closes, window: int = HV_WINDOW) -> np.ndarray:
    """Annualised volatility of the last `window` daily log returns, at each close. Uses only
    closes up to that day. NaN until there are enough."""
    c = np.asarray(closes, float)
    out = np.full(len(c), np.nan)
    if len(c) <= window:
        return out
    r = np.diff(np.log(c))
    cs, cs2 = np.concatenate([[0.0], np.cumsum(r)]), np.concatenate([[0.0], np.cumsum(r * r)])
    m = (cs[window:] - cs[:-window]) / window
    v = np.maximum((cs2[window:] - cs2[:-window]) / window - m * m, 0) * window / (window - 1)
    out[window:] = np.sqrt(v) * np.sqrt(252)
    return out


class Movers:
    """Every scan name, one test date every 5 sessions from January 2021: its 30-day volatility
    that day and where it closed N sessions later. `loss` places the same spread (same distance,
    same width as a share of price, same sessions) on every date when that stock was moving
    about as much as the candidate is today, and averages the share of the width lost at expiry."""

    def __init__(self, closes_by_symbol: dict[str, tuple[list[str], Any]]):
        self.names = 0
        self._series = []
        for sym, (dates, closes) in closes_by_symbol.items():
            c = np.asarray(closes, float)
            if len(c) <= HV_WINDOW + MOVERS_STEP:
                continue
            start = next((k for k, d in enumerate(dates) if str(d)[:10] >= MOVERS_FROM), None)
            if start is None:
                continue
            idx = np.arange(max(start, HV_WINDOW), len(c), MOVERS_STEP)
            if not len(idx):
                continue
            self.names += 1
            self._series.append((c, idx, hv_series(c)[idx], np.array([str(dates[k])[:7] for k in idx])))
        self._by_n: dict[int, tuple] = {}

    def _rows(self, n: int) -> tuple:
        if n not in self._by_n:
            hv, ratio, month = [], [], []
            for c, idx, h, m in self._series:
                ok = idx + n < len(c)                       # the expiry close must exist: no look-ahead, no padding
                hv.append(h[ok]); ratio.append(c[idx[ok] + n] / c[idx[ok]]); month.append(m[ok])
            cat = lambda xs, t: np.concatenate(xs) if xs else np.array([], dtype=t)  # noqa: E731
            self._by_n[n] = (cat(hv, float), cat(ratio, float), cat(month, str))
        return self._by_n[n]

    def loss(self, side: str, *, hv_now: float | None, distance: float, width: float, sessions: int) -> dict:
        """`distance` and `width` are fractions of the price. → avg_loss (share of width), rows,
        months, enough. Not enough rows or months is missing history, never a pass."""
        out = {"avg_loss": None, "rows": 0, "months": 0, "enough": False, "hv30_now": None if hv_now is None else round(float(hv_now), 3),
               "names": self.names, "from": MOVERS_FROM, "sessions": int(sessions)}
        if hv_now is None or not np.isfinite(hv_now) or hv_now <= 0 or width <= 0:
            return out
        hv, ratio, month = self._rows(int(sessions))
        keep = np.isfinite(hv) & (np.abs(hv / hv_now - 1) <= MOVERS_BAND)
        if not keep.any():
            return out
        r = ratio[keep]
        lost = np.clip((((1 - distance) - r) if side == "P" else (r - (1 + distance))) / width, 0, 1)
        out.update(avg_loss=round(float(lost.mean()), 4), rows=int(keep.sum()), months=int(len(set(month[keep]))))
        out["enough"] = out["rows"] >= MOVERS_MIN_ROWS and out["months"] >= MOVERS_MIN_MONTHS
        return out


# ── information only: never passes, rejects or ranks a row (pure) ─────────


def swing_points(closes, *, high: bool) -> list[tuple[int, float]]:
    """Swing closes in the last 75: the highest (or lowest) of the 4 sessions before it and up
    to 4 after it, with at least 2 after. → [(index into the 75, close)], oldest first."""
    w = [float(x) for x in closes[-SWING_WINDOW:]]
    out = []
    for i in range(SWING_BEFORE, len(w) - SWING_MIN_AFTER):
        seg = w[i - SWING_BEFORE:i + SWING_AFTER + 1]
        if w[i] == (max(seg) if high else min(seg)) and seg.index(w[i]) == SWING_BEFORE:
            out.append((i, w[i]))
    return out


def info_fields(closes) -> dict:
    """What the owner looks at beside a row. Tested on six years of prices (23 Dec 2026): the
    chart readings did not reduce losses, so none of this decides anything."""
    from . import spread_candidates as C
    c = np.asarray(closes, float)
    px = float(c[-1])
    vs = lambda n: round((px / float(c[-n:].mean()) - 1) * 100, 1) if len(c) >= n else None  # noqa: E731
    hi, lo = swing_points(c, high=True), swing_points(c, high=False)
    hv = hv_series(c)
    year = hv[-PEAK_SESSIONS:][np.isfinite(hv[-PEAK_SESSIONS:])]
    t = C.trend_of(c) or {}
    return {"trend": t.get("name") or t.get("label"), "swing_high": round(hi[-1][1], 2) if hi else None,
            "swing_low": round(lo[-1][1], 2) if lo else None,
            "pct_vs_20d": vs(20), "pct_vs_50d": vs(50), "pct_vs_200d": vs(200),
            "pct_below_12m_high": round((1 - px / float(c[-PEAK_SESSIONS:].max())) * 100, 1),
            "hv30_over_1y_median": (round(float(hv[-1] / np.median(year)), 2) if len(year) and np.isfinite(hv[-1]) and np.median(year) > 0 else None)}


def normal_moves(closes, distance_pct: float, sessions: int) -> float | None:
    """Strike distance ÷ the normal move to expiry: distance % / (60-day daily volatility × √sessions)."""
    c = np.asarray(closes, float)
    if len(c) < 61 or sessions <= 0:
        return None
    vol = float(np.std(np.diff(np.log(c[-61:])), ddof=1)) * 100
    return round(distance_pct / (vol * np.sqrt(sessions)), 2) if vol > 0 else None


# ── the four checks (pure) ────────────────────────────────────────────────


def _fail(n: int, why: str, *, near: str | None = None, missing: bool = False) -> dict:
    return {"check": n, "name": CHECKS[n], "why": why, "near": near, "missing": missing}


def earnings_check(nxt: str | None, basis: str | None, expiries: list[str], horizon: str) -> tuple[dict | None, list[str]]:
    """Check 2 → (failure or None, the expiries that end before the report). A fund has no
    report. An unknown date is missing information (CHECK), never a pass."""
    basis = basis or ""
    if basis.startswith("fund"):
        return None, expiries
    if nxt is None:
        return _fail(2, f"earnings date not known ({basis or 'no answer'})", missing=True), expiries
    before = [e for e in expiries if e < str(nxt)[:10]]
    if expiries and not before:
        return _fail(2, f"earnings {str(nxt)[:10]} fall on or before the {min(expiries)} expiry"), []
    if not expiries and str(nxt)[:10] <= horizon:
        return _fail(2, f"earnings {str(nxt)[:10]} fall inside the next 14 days, before any usable expiry"), []
    return None, before


def min_credit(required_share: float, width: float, rule: dict) -> float:
    """The smallest credit the price rule (check 3) accepts on this pair: the larger of its three floors."""
    return round(max(float(required_share) * width, float(rule["min_credit_share"]) * width, float(rule["min_credit_usd"])), 2)


def decide(fails: list[dict], *, live: bool, passed_row: dict | None) -> tuple[str, str, int | None]:
    """→ (result, reason, failed check). The first failure names the row. One small price miss is
    CLOSE; missing information is CHECK; a pass is READY only on this session's IBKR quotes."""
    fails = sorted(fails, key=lambda f: f["check"])
    if not fails:
        if live and passed_row and passed_row.get("quote_source") == "IBKR":
            return READY, "passes all four checks on quotes read in this session", None
        if passed_row and passed_row.get("quote_source") != "IBKR":
            return CHECK, f"{STORED_PASS}, on Yahoo end-of-day quotes: needs an IBKR quote from the session", None
        return CHECK, f"{STORED_PASS}: needs a quote from the session", None
    first = fails[0]
    if all(f["missing"] for f in fails):
        return CHECK, first["why"], first["check"]
    if not first["missing"] and first["near"] and all(f["near"] for f in fails):
        return CLOSE, f"check {first['check']} {first['why']}; READY needs {first['near']}", first["check"]
    return NO, f"check {first['check']} {first['why']}", first["check"]


# ── the bid-credit paper record (pure): information only ─────────────────


def bid_credit_passes(passing: list[dict], rule: dict, fx: float, similar: Callable) -> list[dict]:
    """Of the pairs that pass the price rule at the midpoint, those that still pass every part of
    it when the credit is the bid/ask credit (sell the bid, buy the ask), each with its
    similar-movers reading. The rule's numbers are the live rule's; nothing here changes a row."""
    out = []
    for p in passing:
        width, bid = float(p["width"]), p.get("credit_natural")
        if bid is None or width <= 0:
            continue
        bid = float(bid)
        share = bid / width
        if (share + 1e-9 < float(p["required_share_of_width"]) or share < float(rule["min_credit_share"])
                or bid < float(rule["min_credit_usd"]) or (width - bid) * 100 * fx > float(rule["max_loss_gbp"])):
            continue
        sm, need4 = similar(p["short_strike"], p["long_strike"], p["expiry"])
        out.append({"expiry": p["expiry"], "short_strike": p["short_strike"], "long_strike": p["long_strike"], "width": p["width"],
                    "credit_bid": round(bid, 2), "credit_mid": p["credit_mid"],
                    "min_credit_price_rule": min_credit(p["required_share_of_width"], width, rule),
                    "short_distance_pct": p.get("short_distance_pct"), "short_delta": p.get("short_delta"),
                    "quote_source": p.get("quote_source"),
                    "similar_movers": {"avg_loss": sm.get("avg_loss"), "rows": sm.get("rows"), "months": sm.get("months"),
                                       "enough": bool(sm.get("enough")), "min_credit": need4,
                                       "passes_at_bid": (bid >= need4) if need4 is not None else None,
                                       "passes_at_mid": (float(p["credit_mid"]) >= need4) if need4 is not None else None}})
    return out


def bid_record_rows(art: dict) -> list[dict]:
    """One row per pair that passed at the bid/ask credit in this build. `credit` is the bid/ask
    credit, which is what `grade` settles against at expiry."""
    day = str(art.get("session") or art.get("as_of_utc"))[:10]
    if day < BID_RECORD_FROM:
        return []
    return [{"date": day, "kind": BID_KIND, "symbol": x["symbol"], "side": x["side"], "expiry": x["expiry"],
             "short_strike": x["short_strike"], "long_strike": x["long_strike"], "credit": x["credit_bid"],
             "credit_mid": x["credit_mid"], "min_credit_price_rule": x["min_credit_price_rule"], "price": x.get("price"),
             "short_distance_pct": x.get("short_distance_pct"), "short_delta": x.get("short_delta"),
             "similar_movers": x["similar_movers"], "quotes": x.get("quotes"), "quote_time": x.get("quote_time"),
             "quote_source": x.get("quote_source"), "list": x.get("list"), "spec": "BID_CREDIT_RECORD_V1"}
            for x in art.get("bid_credit_passes") or []]


def merge_bid_record(old: list[dict], new: list[dict]) -> tuple[list[dict], int]:
    """One row per (date, pair, kind of quote); a later run of the same day replaces it and keeps
    its grade. → (rows, rows dropped for room). Settled rows go first when room runs out."""
    key = lambda r: (r["date"], r["symbol"], r["side"], r["expiry"], float(r["short_strike"]), float(r["long_strike"]), str(r.get("quotes")))  # noqa: E731
    by = {key(r): r for r in old}
    for r in new:
        by[key(r)] = {**r, **{k: v for k, v in by.get(key(r), {}).items() if k.startswith("graded")}}
    rows = sorted(by.values(), key=lambda r: (r["date"], r["symbol"], r["side"], r["expiry"], r["short_strike"], r["long_strike"]))
    over = max(0, len(rows) - BID_RECORD_KEEP)
    if over:
        settled = [id(r) for r in rows if r.get("graded") is not None][:over]
        gone = set(settled) | {id(r) for r in [r for r in rows if id(r) not in set(settled)][:over - len(settled)]}
        rows = [r for r in rows if id(r) not in gone]
    return rows, over


def bid_record_summary(record: list[dict]) -> dict:
    """Stored and settled rows, all together and by the similar-movers reading at the bid credit.
    Sums are dollars a share; `avg_pct_of_width` is the settled rows' average result."""
    def group(r: dict) -> str:
        sm = r.get("similar_movers") or {}
        return ("similar_movers_not_enough_history" if not sm.get("enough") else
                "similar_movers_pass_at_bid" if sm.get("passes_at_bid") else "similar_movers_fail_at_bid")
    out: dict[str, dict] = {}
    for r in record:
        for g in ("all", group(r)):
            s = out.setdefault(g, {"stored": 0, "settled": 0, "wins": 0, "sum_at_bid": 0.0, "sum_at_mid": 0.0, "_pct": 0.0})
            s["stored"] += 1
            if r.get("graded") is None:
                continue
            width = abs(float(r["short_strike"]) - float(r["long_strike"]))
            s["settled"] += 1
            s["wins"] += 1 if r["graded_win"] else 0
            s["sum_at_bid"] = round(s["sum_at_bid"] + r["graded"], 2)
            s["sum_at_mid"] = round(s["sum_at_mid"] + r["graded"] + float(r["credit_mid"]) - float(r["credit"]), 2)
            s["_pct"] += r["graded"] / width if width else 0.0
    for s in out.values():
        pct = s.pop("_pct")
        s["avg_pct_of_width_at_bid"] = round(100 * pct / s["settled"], 2) if s["settled"] else None
    return out


# ── one name, one side ────────────────────────────────────────────────────


def judge(sym: str, side: str, *, bars, settled: date | None, quotes: list[dict] | None, quote_error: str | None,
          earnings: tuple[str | None, str | None], rule: dict, fx: float, live: bool, movers: Movers | None,
          quote_time: str | None = None) -> dict:
    """One row. `bars`: daily bars (in a live run the live price is the last bar). `quotes`:
    store-shaped rows, read live or stored. Pure: every read is done by the caller."""
    from . import spread_candidates as C
    from . import spread_check as SC
    row: dict[str, Any] = {"symbol": sym, "side": side, "result": NO, "reason": "", "failed_check": None, "price_now": None,
                           "short_strike": None, "long_strike": None, "expiry": None, "credit_now": None,
                           "min_credit": None, "max_loss_gbp": None, "take_profit": None,
                           "earnings_date": earnings[0], "earnings_basis": earnings[1],
                           "quote_time": quote_time if live else None, "quote_source": None,
                           "quotes": "this session" if live else "stored closing quotes", "similar_movers": None, "info": None}

    def done(fails: list[dict], passed: dict | None = None) -> dict:
        row["result"], row["reason"], row["failed_check"] = decide(fails, live=live, passed_row=passed)
        return row

    n = 0 if bars is None else len(bars)
    if n < MIN_CLOSES:
        return done([_fail(1, f"data: {n} daily closes stored, {MIN_CLOSES} needed")])
    last = str(bars.index[-1])[:10]
    if settled is not None and last < settled.isoformat():
        return done([_fail(1, f"data: the last close is {last}, before the last session {settled}")])
    c = bars["close"].to_numpy(float)
    row["price_now"] = round(float(c[-1]), 2)
    try:
        row["info"] = info_fields(c)                    # information only: nothing below reads it
    except Exception as exc:  # noqa: BLE001
        row["info"] = {"note": f"not built: {str(exc)[:80]}"}

    cap, chains = (None, {}) if not quotes else C.latest_put_chains(quotes, side)
    as_of = settled.isoformat() if settled else last
    if cap is not None and settled is not None and cap < settled.isoformat():
        quote_error, chains = f"the option chain was last captured {cap}, before the last session {settled}", {}
    expiries = sorted(e for e in chains if C.MIN_DTE <= (date.fromisoformat(e) - date.fromisoformat(cap or as_of)).days <= C.MAX_DTE)
    horizon = date.fromordinal(date.fromisoformat(as_of).toordinal() + C.MIN_DTE).isoformat()
    e_fail, usable = earnings_check(earnings[0], earnings[1], expiries, horizon)
    if e_fail and not e_fail["missing"]:
        return done([e_fail])
    if not chains or not expiries:
        why = quote_error or ("no option chain stored" if not quotes else
                              f"no {'put' if side == 'P' else 'call'} quoted on both sides" if not chains
                              else f"no expiry {C.MIN_DTE} to {C.MAX_DTE} days out is held")
        return done(([e_fail] if e_fail else []) + [_fail(3, f"quote missing: {why}", missing=True)])
    if e_fail:
        return done([e_fail])                           # earnings date unknown: CHECK, with the quotes there

    h, l = bars["high"].to_numpy(float), bars["low"].to_numpy(float)
    as_of_d = date.fromisoformat(cap)
    passing, near, _skipped = C.best_spreads(c, h, l, bars.index, {e: chains[e] for e in usable}, as_of_d, rule, fx, side)
    hv_now = float(hv_series(c)[-1]) if len(c) > HV_WINDOW else None
    spot = float(c[-1])

    def similar(short: float, long: float, expiry: str) -> tuple[dict, float | None]:
        width = abs(short - long)
        dist = (spot - short) / spot if side == "P" else (short - spot) / spot
        sess = SC.sessions_between(as_of_d, date.fromisoformat(expiry))
        sm = (movers.loss(side, hv_now=hv_now, distance=dist, width=width / spot, sessions=sess) if movers is not None
              else {"avg_loss": None, "rows": 0, "months": 0, "enough": False})
        need = round(MOVERS_MULTIPLE * sm["avg_loss"] * width, 2) if sm.get("enough") else None
        return sm, need

    def credit_needed_at(short: float, long: float, expiry: str) -> list[list[float | None]]:
        """The credit checks 3 and 4 need (the higher of the two) on this pair if the share stood
        at the reference price and 1% and 2% either side of it: [[price, credit], ...]. Same two
        checks, with only the distance from the price changed. None where a check has no answer."""
        width = abs(short - long)
        sess = SC.sessions_between(as_of_d, date.fromisoformat(expiry))
        sign = 1.0 if side == "P" else -1.0
        mid_i = len(c) // 2
        out = []
        for step in SHORTLIST_PRICE_STEPS:
            px = spot * (1 + step)
            sd, ld = sign * (px - short) / px, sign * (px - long) / px
            need = None
            if sd > 0:
                bes = []
                for a, b in ((0, len(c)), (0, mid_i), (mid_i, len(c))):
                    o = SC.history_odds(c[a:b], h[a:b], l[a:b], right=side, short_dist=sd, long_dist=ld, sessions=sess)
                    if o.get("n"):
                        bes.append(float(o["avg_loss_share_of_width"]))
                sm = (movers.loss(side, hv_now=hv_now, distance=sd, width=width / px, sessions=sess) if movers is not None else {})
                if bes and sm.get("enough"):
                    need = max(min_credit(float(rule["expectancy_multiple"]) * max(bes), width, rule),
                               round(MOVERS_MULTIPLE * sm["avg_loss"] * width, 2))
            out.append([round(px, 2), need])
        return out

    def fill(p: dict, sm: dict, need3: float, need4: float | None) -> None:
        width = abs(p["short_strike"] - p["long_strike"])
        credit = p["credit_mid"]
        row.update(short_strike=p["short_strike"], long_strike=p["long_strike"], expiry=p["expiry"], credit_now=credit,
                   min_credit=max(need3, need4 or 0), min_credit_price_rule=need3, min_credit_similar_movers=need4,
                   max_loss_gbp=p.get("max_loss_gbp", round((width - credit) * 100 * fx, 0)),
                   take_profit=round(credit / 2, 2), quote_source=p.get("quote_source"), similar_movers=sm,
                   credit_over_similar_loss=(round(credit / (sm["avg_loss"] * width), 2) if sm.get("avg_loss") else None))
        try:                                            # for the shortlist: it never passes, rejects or ranks this row
            row["min_credit_by_price"] = credit_needed_at(p["short_strike"], p["long_strike"], p["expiry"])
        except Exception:  # noqa: BLE001
            row["min_credit_by_price"] = None
        dist_pct = abs(spot - p["short_strike"]) / spot * 100
        if isinstance(row["info"], dict):
            row["info"]["strike_distance_in_normal_moves"] = normal_moves(c, dist_pct, sm.get("sessions") or SC.sessions_between(as_of_d, date.fromisoformat(p["expiry"])))

    try:                                                # a paper record only: it never passes, rejects or ranks this row
        row["bid_credit_passes"] = bid_credit_passes(passing, rule, fx, similar)
    except Exception:  # noqa: BLE001
        row["bid_credit_passes"] = None
    if passing:
        # Check 3 passes. Check 4 is put to the price rule's passing pairs, best-ranked first; the
        # row shows the pair with the most credit per unit of similar-mover loss.
        tried = []
        for p in passing[:PAIRS_TRIED]:
            p.pop("_loss", None)
            sm, need4 = similar(p["short_strike"], p["long_strike"], p["expiry"])
            ratio = p["credit_mid"] / need4 if need4 else (float("inf") if sm.get("enough") else -1.0)
            tried.append((ratio, p, sm, need4))
        ratio, p, sm, need4 = max(tried, key=lambda t: t[0])
        fill(p, sm, min_credit(p["required_share_of_width"], p["width"], rule), need4)
        pair = f"{p['short_strike']:g}/{p['long_strike']:g} {p['expiry']}"
        if not sm.get("enough"):
            return done([_fail(4, f"similar movers: not enough history ({sm.get('rows', 0)} rows in {sm.get('months', 0)} months; "
                                  f"{MOVERS_MIN_ROWS} rows and {MOVERS_MIN_MONTHS} months needed)", missing=True)])
        if need4 and p["credit_mid"] < need4:
            return done([_fail(4, f"similar movers: credit {p['credit_mid']:.2f} on {pair}; similar movers lost {sm['avg_loss']:.1%} of the "
                                  f"width on average ({sm['rows']} rows, {sm['months']} months), so {need4:.2f} is needed",
                               near=f"a credit of {max(need4, row['min_credit_price_rule']):.2f}" if p["credit_mid"] >= CLOSE_CREDIT * need4 else None)])
        return done([], p)
    if near:
        width = abs(near["short_strike"] - near["long_strike"])
        need3 = min_credit(near["required_share_of_width"], width, rule)
        have = round(float(near["credit_share_of_width"]) * width, 2)
        sm, need4 = similar(near["short_strike"], near["long_strike"], near["expiry"])
        fill({**near, "credit_mid": have}, sm, need3, need4)
        pair = f"{near['short_strike']:g}/{near['long_strike']:g} {near['expiry']}"
        if have >= need3:                               # the credit is enough: the rule failed the pair on something a credit cannot fix
            return done([_fail(3, f"price rule: {pair} fails: {'; '.join(str(x) for x in near.get('why') or ['no reason given'])[:160]}")])
        need = max(need3, need4 or 0)
        return done([_fail(3, f"price rule: credit {have:.2f} on {pair}, the rule needs {need3:.2f}",
                           near=f"a credit of {need:.2f}" if sm.get("enough") and have >= CLOSE_CREDIT * need else None)])
    return done([_fail(3, "price rule: no pair 3% to 25% from the price pays a credit the rule can judge")])


# ── names ─────────────────────────────────────────────────────────────────


def screen_names(value, today: date) -> tuple[list[str], str]:
    """settings `ibkr_screen_names`: a list, or {"names": [...], "updated": "YYYY-MM-DD"}.
    TradePro cannot run the owner's IBKR screens (they sit under his live login)."""
    import re
    names = value.get("names") if isinstance(value, dict) else value
    names = list(dict.fromkeys(str(x).strip().upper() for x in (names or [])
                               if re.fullmatch(r"[A-Za-z][A-Za-z0-9.\-]{0,9}", str(x).strip())))
    if not names:
        return [], f"IBKR screen names: none stored (settings {SCREEN_KEY}); the list carries on without them"
    upd = str(value.get("updated") or "")[:10] if isinstance(value, dict) else ""
    try:
        age = (today - date.fromisoformat(upd)).days
    except ValueError:
        return names, f"IBKR screen names: {len(names)} stored, with no date: they may be old"
    return names, (f"IBKR screen names: {len(names)} stored on {upd}" + (f", {age} days old" if age > SCREEN_OLD_DAYS else ""))


def name_order(owner: list[str], scan: list[str], screens: list[str]) -> list[tuple[str, str]]:
    out, seen = [], set()
    for group, src in ((owner, "your lists"), (scan, "spread scan"), (screens, "IBKR screens")):
        for s in group:
            if s not in seen:
                seen.add(s)
                out.append((s, src))
    return out


def sort_rows(rows: list[dict]) -> list[dict]:
    """READY first, then by credit ÷ the similar-mover average loss. Nothing in `info` is read."""
    return sorted(rows, key=lambda r: (ORDER[r["result"]], 0 if STORED_PASS in r["reason"] else 1,
                                       -(r.get("credit_over_similar_loss") or 0), r["symbol"], r["side"]))


def shortlist(rows: list[dict], contracts: dict[str, list[dict]], limit: int = SHORTLIST_MAX) -> list[dict]:
    """LIVE_QUOTES_FAST_READ_V1 Part C: the pairs an assistant can price on its own. At most
    `limit` pairs, the most credit over the minimum credit first, each with its two option
    contract IDs and the underlying's from the stored contracts (`contracts`: symbol → the rows
    of GET /api/options/contracts/{symbol}). A pair with an earnings date on or before its
    expiry is never included. It reads the published list and judges nothing."""
    have = []
    for r in rows:
        if not (r.get("short_strike") and r.get("long_strike") and r.get("expiry") and r.get("credit_now") and r.get("min_credit")):
            continue
        e = r.get("earnings_date")
        if (e and str(e)[:10] <= str(r["expiry"])[:10]) or r.get("failed_check") == 2:
            continue
        have.append((float(r["credit_now"]) / float(r["min_credit"]), r))
    have.sort(key=lambda t: -t[0])
    out = []
    for ratio, r in have[:limit]:
        ids = {(str(x.get("expiry"))[:10], float(x.get("strike")), str(x.get("right"))): x for x in contracts.get(r["symbol"]) or []}
        sh, lg = (ids.get((str(r["expiry"])[:10], float(r[k]), r["side"])) for k in ("short_strike", "long_strike"))
        any_row = next(iter(contracts.get(r["symbol"]) or []), None)
        row = {k: r.get(k) for k in SHORTLIST_KEYS}
        row["reason"] = str(row.get("reason") or "")[:SHORTLIST_REASON]      # the full reason is on the main list
        row.update(credit_over_min_credit=round(ratio, 2),
                   short_conid=sh.get("conid") if sh else None, long_conid=lg.get("conid") if lg else None,
                   underlying_conid=(sh or lg or any_row or {}).get("underlying_conid"),
                   ids_confirmed_utc=min(str(x.get("resolved_at_utc"))[:16] for x in (sh, lg)) if sh and lg else None,
                   min_credit_by_price=r.get("min_credit_by_price"))
        if not (sh and lg):
            row["ids_note"] = "contract ID not stored for " + " and ".join(
                n for n, x in (("the short leg", sh), ("the long leg", lg)) if not x)
        out.append(row)
    return out


def priority_names(art: dict | None) -> list[str]:
    """Names the live run reads first: READY, CLOSE and stored passes."""
    out: list[str] = []
    for r in (art or {}).get("rows") or []:
        if (r.get("result") in (READY, CLOSE) or STORED_PASS in str(r.get("reason"))) and r["symbol"] not in out:
            out.append(r["symbol"])
    return out


# ── the record: READY and CLOSE rows, graded at expiry ────────────────────


def record_rows(art: dict, price_only: list[dict] | None = None) -> list[dict]:
    """What is stored each run: every READY and CLOSE row, every stored pass, and (for the
    comparison at the review) the scan's spreads that pass the price rule alone. Each row keeps
    its checks and its information fields."""
    day = str(art.get("session") or art.get("as_of_utc"))[:10]
    out = []
    for r in art.get("rows") or []:
        kind = r["result"] if r["result"] in (READY, CLOSE) else "STORED_PASS" if STORED_PASS in r["reason"] else None
        if kind and r.get("short_strike") is not None:
            out.append({"date": day, "symbol": r["symbol"], "side": r["side"], "kind": kind, "expiry": r["expiry"],
                        "short_strike": r["short_strike"], "long_strike": r["long_strike"], "credit": r["credit_now"],
                        "price": r["price_now"], "min_credit": r.get("min_credit"), "failed_check": r.get("failed_check"),
                        "similar_movers": r.get("similar_movers"), "info": r.get("info"), "version": VERSION,
                        "live": art.get("mode") == "live"})
    mine = {(r["symbol"], r["side"]) for r in out}
    for c in price_only or []:
        if (c["symbol"], c.get("side", "P")) not in mine:
            out.append({"date": day, "symbol": c["symbol"], "side": c.get("side", "P"), "kind": "PRICE_ONLY", "expiry": c["expiry"],
                        "short_strike": c["short_strike"], "long_strike": c["long_strike"], "credit": c["credit_mid"],
                        "price": c.get("spot"), "version": VERSION, "live": art.get("mode") == "live"})
    return out


def merge_record(old: list[dict], new: list[dict]) -> list[dict]:
    """One row per (date, symbol, side, kind); a later run of the same day replaces it."""
    key = lambda r: (r["date"], r["symbol"], r["side"], r["kind"])  # noqa: E731
    by = {key(r): r for r in old}
    for r in new:
        by[key(r)] = {**r, **{k: v for k, v in by.get(key(r), {}).items() if k.startswith("graded")}}
    return sorted(by.values(), key=lambda r: (r["date"], r["symbol"], r["side"], r["kind"]))[-RECORD_KEEP:]


def grade(record: list[dict], close_on: Callable[[str, str], float | None], settled: str) -> int:
    """Hold to expiry: credit minus what the spread is worth at the expiry close. Mutates rows
    whose expiry has settled; → how many were graded now."""
    n = 0
    for r in record:
        if r.get("graded") is not None or not r.get("expiry") or r["expiry"] > settled or r.get("credit") is None:
            continue
        px = close_on(r["symbol"], r["expiry"])
        if px is None:
            continue
        width = abs(float(r["short_strike"]) - float(r["long_strike"]))
        worth = min(width, max(0.0, (float(r["short_strike"]) - px) if r["side"] == "P" else (px - float(r["short_strike"]))))
        r.update(graded=round(float(r["credit"]) - worth, 2), graded_close=round(px, 2), graded_win=bool(float(r["credit"]) - worth > 0))
        n += 1
    return n


def record_summary(record: list[dict]) -> dict:
    out: dict[str, dict] = {}
    for r in record:
        s = out.setdefault(r["kind"], {"stored": 0, "graded": 0, "wins": 0, "sum_per_share": 0.0})
        s["stored"] += 1
        if r.get("graded") is not None:
            s["graded"] += 1
            s["wins"] += 1 if r["graded_win"] else 0
            s["sum_per_share"] = round(s["sum_per_share"] + r["graded"], 2)
    return out


# ── the build ─────────────────────────────────────────────────────────────


def build(base: str, token: str, *, live: dict | None = None, now: datetime | None = None, workers: int = 8,
          only: list[str] | None = None) -> dict[str, Any]:
    """The artifact. `live` = {"session", "rows": {sym: store-shaped rows read this session},
    "spots": {sym: price}, "times": {sym: iso}} from the live spread run; names it did not read
    are judged on stored quotes and cannot be READY. A source that is down is named in
    `sources` and the list is still built."""
    from concurrent.futures import ThreadPoolExecutor

    from . import desk_verdict as D
    from . import income_spreads as I
    from . import spread_candidates as C
    from . import spread_check as SC
    from .cli.swing_candidates import ETFS as _ETFS
    from .daily_bars import load_bars
    from .sector_rs import sector_etf_for

    now = now or datetime.now(timezone.utc)
    sources: dict[str, str] = {}
    settled = I.last_settled_session()
    live = live or None
    session = (live or {}).get("session")

    def source(name: str, fn, default):
        try:
            v = fn()
            sources.setdefault(name, "ok")
            return v
        except Exception as exc:  # noqa: BLE001 — a source that is down is named; the list still publishes
            sources[name] = f"DOWN: {str(exc)[:120]}"
            return default

    lists, note = D.read_lists(base, token)
    sources["owner lists (settings desk_verdict_lists)"] = "ok" if lists else f"DOWN: {note}" if lists is None else str(note)
    owner = list(D.candidates_from(lists or []))
    scan_names = source("spread scan names", lambda: C.universe()[0], [])
    screens, screen_note = source("IBKR screen names", lambda: screen_names(I._kv_get(base, token, SCREEN_KEY), now.date()), ([], "not read"))
    sources["IBKR screen names"] = screen_note if sources.get("IBKR screen names", "ok") == "ok" else sources["IBKR screen names"]
    names = name_order(owner, scan_names, screens)
    if only:
        names = [(s, src) for s, src in names if s in only] + [(s, "asked for") for s in only if s not in {n for n, _ in names}]

    def _rule():
        import json as _json
        raw = I._kv_get(base, token, "spread_rule") or {}
        return SC.rule_from_kv(_json.loads(raw) if isinstance(raw, str) else raw)[0]
    rule = source("price rule (settings spread_rule)", _rule, None) or SC.rule_from_kv({})[0]
    s = source("settings", lambda: I.settings(base, token), None) or dict(I.DEFAULTS)
    fx = source("GBP/USD rate", lambda: I._fx_gbp_per_usd(base, token, s)[0], float(I.DEFAULTS["fx_gbp_per_usd_fallback"]))

    def _desk():
        import requests
        r = requests.get(f"{base.rstrip('/')}/api/today-setups/desk_verdicts/latest", timeout=30,
                         headers={"Authorization": f"Bearer {token}"} if token else {})
        r.raise_for_status()
        return {str(x.get("symbol")).upper(): x for x in ((r.json().get("artifact") or {}).get("rows") or [])}
    desk = source("desk verdicts", _desk, {})
    funds = set(_ETFS) | set(I.DEFAULTS.get("index_symbols") or [])
    down = {"bars": 0, "quotes": 0, "earnings": 0}

    def _bars(sym: str):
        try:
            return load_bars(sym, "1d", lookback_days=365 * 12, fetched_by=ARTIFACT_UNIVERSE)   # the price rule's own record
        except Exception:  # noqa: BLE001
            down["bars"] += 1
            return None
    from concurrent.futures import ThreadPoolExecutor as _Pool
    every = list(dict.fromkeys([n for n, _ in names] + list(scan_names)))
    with _Pool(max_workers=workers) as ex:
        bars_of = dict(zip(every, ex.map(_bars, every)))
    # Check 4's comparison set: every name the spread scan covers, on its settled closes.
    movers = source("similar movers (daily bars of the scan universe)", lambda: Movers(
        {n: ([str(i)[:10] for i in bars_of[n].index], bars_of[n]["close"].to_numpy(float))
         for n in scan_names if bars_of.get(n) is not None and len(bars_of[n])}), None)
    if movers is not None and movers.names < 20:
        sources["similar movers (daily bars of the scan universe)"] = f"DOWN: only {movers.names} names with bars"

    bid_passes: list[dict] = []

    def one(item: tuple[str, str]) -> list[dict]:
        sym, src = item
        is_live = bool(live and sym in (live.get("rows") or {}))
        bars = bars_of.get(sym)
        if is_live and bars is not None and len(bars):
            from .spread_candidates_live import with_live_bar
            bars = with_live_bar(bars, live["spots"][sym], session)
        q_err, quotes = None, None
        if is_live:
            quotes = live["rows"][sym]
        else:
            try:
                quotes = C._quotes(base, token, sym)
            except Exception as exc:  # noqa: BLE001
                q_err, down["quotes"] = f"the quote store did not answer ({str(exc)[:60]})", down["quotes"] + 1
        if sym in funds:
            earn = (None, "fund: no earnings report")
        else:
            earn = I._earnings(base, token, sym, None, s)
            if "unreachable" in str(earn[1]):
                down["earnings"] += 1
        d = desk.get(sym)
        try:
            etf = sector_etf_for(sym)[0]
        except Exception:  # noqa: BLE001
            etf = None
        out = []
        for side in "PC":
            try:
                row = judge(sym, side, bars=bars, settled=date.fromisoformat(session) if is_live else settled, quotes=quotes,
                            quote_error=q_err, earnings=earn, rule=rule, fx=fx, live=is_live, movers=movers,
                            quote_time=(live or {}).get("times", {}).get(sym))
            except Exception as exc:  # noqa: BLE001 — one name's failure is a row, never a missing name
                row = {"symbol": sym, "side": side, "result": CHECK, "reason": f"not judged: {type(exc).__name__}: {str(exc)[:120]}",
                       "failed_check": None}
            row.update(list=src, sector=etf)
            for x in row.pop("bid_credit_passes", None) or []:      # kept beside the rows, not in them
                bid_passes.append({**x, "symbol": sym, "side": side, "price": row.get("price_now"), "list": src,
                                   "quotes": row.get("quotes"), "quote_time": row.get("quote_time")})
            # information only: the desk verdict and its news line
            row["info"] = {**(row.get("info") or {}), "desk_verdict": (f"{d.get('verdict')}: {str(d.get('reason'))[:140]}" if d else None),
                           "news": (d.get("news_note") if d else "not on the desk verdict list: no headlines read")}
            out.append(row)
        return out

    with ThreadPoolExecutor(max_workers=workers) as ex:
        rows = sort_rows([r for pair in ex.map(one, names) for r in pair])
    for k, n in down.items():
        sources[{"bars": "daily bars", "quotes": "option quote store", "earnings": "earnings store"}[k]] = (
            "ok" if not n else f"DOWN for {n} of {len(names)} names")
    in_session = bool(live)
    counts = {res: sum(1 for r in rows if r["result"] == res) for res in ORDER}
    by_check: dict[str, dict[str, int]] = {"P": {}, "C": {}}
    for r in rows:
        if r["result"] == NO and r.get("failed_check"):
            k = f"{r['failed_check']} {CHECKS[r['failed_check']]}"
            by_check[r["side"]][k] = by_check[r["side"]].get(k, 0) + 1
    stored = sum(1 for r in rows if STORED_PASS in r["reason"])
    stamp = now.isoformat(timespec="seconds")
    return {"strategy": ARTIFACT_UNIVERSE, "version": VERSION, "label": LABEL, "frozen": FROZEN, "as_of_utc": stamp,
            "mode": "live" if in_session else "nightly", "session": session or (settled.isoformat() if settled else None),
            "headline": (f"{counts[READY]} READY, {counts[CLOSE]} CLOSE, {counts[CHECK]} CHECK ({stored} pass on last night's prices), "
                         f"{counts[NO]} NO on {len(names)} names" + ("" if in_session else ". Outside US hours nothing can be READY")),
            "note": ("Four checks: data, earnings, the existing price rule, and similar movers. Everything under `info` (trend, swings, "
                     "averages, the 12-month high, desk verdict, news, volatility readings) is for information only and never passes, "
                     "rejects or ranks a row."),
            "similar_movers": {"names": movers.names if movers else 0, "from": MOVERS_FROM, "every_sessions": MOVERS_STEP,
                               "volatility_band": MOVERS_BAND, "multiple": MOVERS_MULTIPLE,
                               "min_rows": MOVERS_MIN_ROWS, "min_months": MOVERS_MIN_MONTHS},
            "names": {"total": len(names), "your_lists": len(owner), "spread_scan": len(scan_names), "ibkr_screens": len(screens),
                      "read_live": len((live or {}).get("rows") or {})},
            "counts": counts, "no_by_check": by_check,
            "sources": sources, "rows": rows, "bid_credit_passes": bid_passes, "placed_orders": 0}
