"""Desk verdicts (owner's spec, 19 Dec 2026): one BUY / WAIT / NO per candidate,
with a level, a stop, a target and a one-line reason. A list, no orders.

Judgement rules, NOT a tested edge: every verdict carries "not proven" until
the forward record says otherwise. The rules and the readings fixed where the
spec left a choice are in strategies/DESK_VERDICT_V1.md; this module follows
that file step for step, first match wins.

`verdict` is pure. The book check, the 30-minute bars and the news are passed
as callables and only called when the row reaches their step.
"""
from __future__ import annotations

import json
import time
from datetime import date, datetime, timedelta, timezone
from typing import Callable

STRATEGY = "desk_verdict"
ARTIFACT_UNIVERSE = "desk_verdicts"
VERSION = "DESK_VERDICT_V1"
SPEC = "strategies/DESK_VERDICT_V1.md"
LABEL = "not proven"
FORWARD_START = "2026-12-21"
REVIEW_AT = 30
HORIZONS = (5, 20)

BUY, WAIT, NO, UNKNOWN = "BUY", "WAIT", "NO", "CANNOT TELL"
ORDER = {BUY: 0, WAIT: 1, NO: 2, UNKNOWN: 3}
TREND_LANE = ["AAPL", "XOM", "PG", "ACN", "MSFT", "JNJ", "KO", "WMT", "COST", "JPM", "CVX", "HD", "V", "MA", "MRK"]

WINDOW = 63                 # "3 months" of sessions
DAILY_K, INTRADAY_K = 3, 2  # bars each side of a swing point
INTRADAY_SESSIONS = 5
EXTENDED_PCT = 2.0
RANGE_LOW_PCT = 3.0
TARGET_CAP_PCT = 10.0
TRADE_PCT_OF_ACCOUNT = 5.0
MIN_DAILY = 200


class Missing(Exception):
    """A step's input could not be read. The message names the item."""


def swings(values: list[float], k: int, *, high: bool) -> list[tuple[int, float]]:
    """Confirmed swing points: index i where values[i] is the extreme of the k
    bars on each side (first of a tie wins). The last k bars are never swings."""
    out = []
    for i in range(k, len(values) - k):
        w = values[i - k:i + k + 1]
        v = values[i]
        if (v == max(w) if high else v == min(w)) and w.index(v) == k:
            out.append((i, v))
    return out


def _n(x: float) -> str:
    return f"{x:,.2f}"


def _row(symbol: str, v: str, reason: str, *, step: str, as_of: str | None, close: float | None = None,
         level: float | None = None, level_kind: str | None = None, stop: float | None = None,
         targets: list[float] | None = None, evidence: dict | None = None, verify: dict | None = None) -> dict:
    return {"symbol": symbol, "verdict": v, "label": LABEL, "step": step, "reason": reason, "as_of": as_of,
            "close": None if close is None else round(close, 2),
            "level": None if level is None else round(level, 2), "level_kind": level_kind,
            "stop": None if stop is None else round(stop, 2),
            "stop_rule": None if stop is None else f"a daily close below {_n(stop)}",
            "targets": [round(t, 2) for t in targets or []], "evidence": evidence or {}, "verify": verify or {}}


# ── the columns the owner checks a row against (19 Dec 2026) ────────────────
# Facts only. None of these decides a verdict; they sit beside it so the owner
# can check the trend and the news himself before he orders.

def rsi(closes: list[float], n: int = 14) -> float | None:
    """Wilder's RSI on closes. None with fewer than n + 1 closes."""
    if len(closes) < n + 1:
        return None
    d = [b - a for a, b in zip(closes, closes[1:])]
    up, dn = sum(max(x, 0.0) for x in d[:n]) / n, sum(max(-x, 0.0) for x in d[:n]) / n
    for x in d[n:]:
        up, dn = (up * (n - 1) + max(x, 0.0)) / n, (dn * (n - 1) + max(-x, 0.0)) / n
    return 100.0 if dn == 0 else round(100 - 100 / (1 + up / dn), 0)


def trend_label(sh: list[tuple[int, float]], sl: list[tuple[int, float]]) -> str:
    """Up: the last swing high and the last swing low are both above the ones
    before. Down: both below. Anything else is Mixed."""
    if len(sh) < 2 or len(sl) < 2:
        return "Not enough swing points"
    hi, lo = sh[-1][1] - sh[-2][1], sl[-1][1] - sl[-2][1]
    return "Up" if hi > 0 and lo > 0 else "Down" if hi < 0 and lo < 0 else "Mixed"


def technical_facts(closes: list[float], sh, sl, s50: float, s200: float) -> dict:
    c = closes[-1]
    below = [p for _, p in sl if p < c]
    return {"swing_highs": [round(p, 2) for _, p in sh[-2:]], "swing_lows": [round(p, 2) for _, p in sl[-2:]],
            "trend": trend_label(sh, sl),
            "pct_vs_50d": round((c / s50 - 1) * 100, 1), "pct_vs_200d": round((c / s200 - 1) * 100, 1),
            "rsi14": rsi(closes), "move_5d_pct": _change(closes, 5),
            "swing_low_below_close": round(below[-1], 2) if below else None}


def earnings_dates(rows: list[dict] | None, as_of: str) -> dict:
    """Last and next report from the earnings store's rows for one name.
    `rows` None = the store could not be read. No next date on the calendar =
    an estimate 13 weeks after the last report, said to be an estimate."""
    if rows is None:
        return {"held": False, "note": "EARNINGS NOT READ: the calendar could not be reached"}
    from .events import ESTIMATE_GAP_DAYS, one_row_per_print
    days = sorted({str(r.get("report_date"))[:10] for r in one_row_per_print(rows) if r.get("report_date")})
    if not days:
        return {"held": False, "note": "EARNINGS NOT HELD: the calendar has no report for this name"}
    past, ahead = [d for d in days if d <= as_of], [d for d in days if d > as_of]
    out = {"held": True, "last": past[-1] if past else None, "next": ahead[0] if ahead else None, "next_estimated": False}
    if not ahead and past:
        d = date.fromisoformat(past[-1])
        while d.isoformat() <= as_of:
            d += timedelta(days=ESTIMATE_GAP_DAYS)
        out.update(next=d.isoformat(), next_estimated=True,
                   note=f"NEXT DATE NOT ON THE CALENDAR: {d.isoformat()} is an estimate, 13 weeks after the {past[-1]} report")
    return out


def held_in(art: dict | None, symbol: str) -> dict:
    """Shares and short options on the name in the live book artifact."""
    if art is None:
        return {"read": False, "note": "the live book could not be read"}
    sym = symbol.upper()
    shares = sum(float(r.get("qty") or 0) for r in art.get("equity") or [] if str(r.get("symbol")).upper() == sym)
    opts = [{"contract": " ".join(str(r.get("contract") or "").split()), "qty": r.get("qty"), "structure": r.get("structure")}
            for k in ("positions", "calls") for r in art.get(k) or [] if str(r.get("symbol")).upper() == sym]
    return {"read": True, "book_as_of": art.get("report_date"), "shares": shares, "short_options": opts}


def news_fact(items: list[dict] | None, since: str, *, error: str | None = None, cap: int | None = None) -> dict:
    """Headline count since `since` and the newest one with its link.
    `items` None = the read failed (never shown as "no news")."""
    if items is None:
        return {"read": False, "note": f"NEWS NOT READ: {error or 'the headlines could not be read'}"}
    recent = sorted((i for i in items if i.get("published_at") and str(i["published_at"])[:10] >= since),
                    key=lambda i: str(i["published_at"]), reverse=True)
    top = recent[0] if recent else None
    return {"read": True, "since": since, "count": len(recent), "at_least": bool(cap and len(items) >= cap),
            "top": None if top is None else {"title": top.get("title"), "link": top.get("link"),
                                             "publisher": top.get("publisher"), "published_at": top.get("published_at")}}


def verdict(symbol: str, daily: list[dict] | None, *, as_of: str | None,
            book: Callable[[float], dict], bars30: Callable[[], list[dict]],
            news: Callable[[], list[dict]], news_since: str) -> dict:
    """One row. `daily`: [{"date","high","low","close"}] oldest first.
    `book(close)` -> a pre_trade.evaluate result. `bars30()` -> [{"t","high"}]
    oldest first. `news()` -> scored headlines for the name and its sector fund
    ({"title","published_at","material","error","about"}). Each raises Missing."""
    sym = symbol.upper()
    if not daily or len(daily) < MIN_DAILY:
        return _row(sym, UNKNOWN, f"daily bars: {len(daily or [])} stored, {MIN_DAILY} needed", step="data", as_of=None)
    last = str(daily[-1]["date"])[:10]
    c = float(daily[-1]["close"])
    if as_of and last < as_of:
        return _row(sym, UNKNOWN, f"daily bar for {as_of} is missing; the last stored is {last}", step="data", as_of=last, close=c)
    closes = [float(b["close"]) for b in daily]
    win = daily[-WINDOW:]
    hs, ls = [float(b["high"]) for b in win], [float(b["low"]) for b in win]
    sh, sl = swings(hs, DAILY_K, high=True), swings(ls, DAILY_K, high=False)
    s50, s200 = sum(closes[-50:]) / 50, sum(closes[-200:]) / 200
    lo3, hi3 = min(ls), max(hs)
    v50 = (c / s50 - 1) * 100
    day = lambda i: str(win[i]["date"])[:10]  # noqa: E731
    ev: dict = {"close": round(c, 2), "sma50": round(s50, 2), "sma200": round(s200, 2), "pct_vs_50d": round(v50, 1),
                "range_3m": {"low": round(lo3, 2), "high": round(hi3, 2)},
                "daily_swing_highs": [{"on": day(i), "price": round(p, 2)} for i, p in sh[-3:]],
                "daily_swing_lows": [{"on": day(i), "price": round(p, 2)} for i, p in sl[-3:]]}
    kw = {"as_of": last, "close": c, "evidence": ev, "verify": technical_facts(closes, sh, sl, s50, s200)}

    # 1 — daily downtrend
    if len(sh) >= 2 and len(sl) >= 2 and sh[-1][1] < sh[-2][1] and sl[-1][1] < sl[-2][1]:
        return _row(sym, NO, f"daily downtrend: highs {_n(sh[-2][1])} → {_n(sh[-1][1])}, lows {_n(sl[-2][1])} → {_n(sl[-1][1])}",
                    step="1 daily downtrend", **kw)

    # 2 and 3 — the unchanged pre-trade check
    try:
        pt = book(c)
    except Missing as m:
        return _row(sym, UNKNOWN, f"book check: {m}", step="2 book", **kw)
    checks = pt.get("checks") or []
    ev["book_checks"] = [{"check": r["check"], "status": r["status"], "why": r["why"]} for r in checks]
    ev["book_as_of"], ev["checked_trade"] = pt.get("book_as_of"), pt.get("trade")
    of = lambda name: [r for r in checks if r["check"] == name]  # noqa: E731
    stale = [r for r in of("book") + of("coverage") if r["status"] == "CANNOT TELL"]
    if stale:
        return _row(sym, UNKNOWN, stale[0]["why"], step="2 book", **kw)
    stops = [r for r in checks if r["status"] == "STOP" and r["check"] != "earnings"]
    if stops:
        return _row(sym, NO, f"book: {stops[0]['why']}", step="2 book", **kw)
    grp = of("group exposure")
    if any(r["status"] == "CANNOT TELL" for r in grp):
        return _row(sym, UNKNOWN, f"group exposure: {grp[0]['why']}", step="2 book", **kw)
    if any(r["status"] == "CAUTION" for r in grp):
        return _row(sym, NO, f"book: {grp[0]['why']}", step="2 book", **kw)
    earn = of("earnings")
    hit = [r for r in earn if r["status"] == "STOP"]
    if hit:
        return _row(sym, NO, f"earnings: {hit[0]['why']}", step="3 earnings", **kw)
    blind = [r for r in earn if r["status"] == "CANNOT TELL"]
    if blind or not earn:
        return _row(sym, UNKNOWN, blind[0]["why"] if blind else "the earnings check did not run", step="3 earnings", **kw)

    # 4 — short-term lower highs on 30-minute bars
    try:
        b30 = bars30()
    except Missing as m:
        return _row(sym, UNKNOWN, f"30-minute bars: {m}", step="4 short-term highs", **kw)
    ih = swings([float(b["high"]) for b in b30], INTRADAY_K, high=True)
    ev["swing_highs_30m"] = [{"at": str(b30[i]["t"]), "price": round(p, 2)} for i, p in ih[-3:]]
    if len(ih) >= 3 and ih[-1][1] < ih[-2][1] < ih[-3][1]:
        x = ih[-1][1]
        return _row(sym, WAIT, f"buy on a daily close above {_n(x)}: 30-minute highs are falling "
                               f"({_n(ih[-3][1])} → {_n(ih[-2][1])} → {_n(x)})",
                    step="4 short-term highs", level=x, level_kind="trigger: a daily close above", **kw)

    # 5 — a news-driven move
    try:
        items = news()
    except Missing as m:
        ev["news"] = {"scored": False, "why": str(m)}
        return _row(sym, WAIT, f"news not scored ({m})", step="5 news", **kw)
    recent = [i for i in items if not i.get("published_at") or str(i["published_at"])[:10] >= news_since]
    ev["headlines"] = [{"title": i.get("title"), "published_at": i.get("published_at"), "about": i.get("about"),
                        "material": i.get("material"), "sentiment": i.get("sentiment")} for i in recent[:8]]
    if any(i.get("error") for i in recent):
        why = next(str(i["error"]) for i in recent if i.get("error"))
        ev["news"] = {"scored": False, "why": why}
        return _row(sym, WAIT, f"news not scored ({why}); {len(recent)} headline(s) since {news_since} to read", step="5 news", **kw)
    ev["news"] = {"scored": True, "since": news_since}
    mat = [i for i in recent if i.get("material")]
    if mat:
        return _row(sym, WAIT, f"news-driven move: \"{str(mat[0].get('title'))[:110]}\" ({mat[0].get('about')}, "
                               f"{str(mat[0].get('published_at'))[:10]})", step="5 news", **kw)

    # 6 — too extended
    if v50 > EXTENDED_PCT:
        return _row(sym, WAIT, f"too extended: close {_n(c)} is {v50:.1f}% above the 50-day ({_n(s50)}); the line is {EXTENDED_PCT:g}%",
                    step="6 extended", **kw)

    # 7 — the two setups
    pullback = c > s200 and c <= s50
    vlow = (c / lo3 - 1) * 100
    at_low = vlow <= RANGE_LOW_PCT
    if not (pullback or at_low):
        return _row(sym, WAIT, f"no setup: close {_n(c)} is {v50:+.1f}% against the 50-day, "
                               f"{'above' if c > s200 else 'below'} the 200-day ({_n(s200)}) and {vlow:.1f}% above the 3-month low",
                    step="7 no setup", **kw)
    level, kind = c, "limit: the last close"
    if sh and c > sh[-1][1] and closes[-2] <= sh[-1][1]:
        level, kind = sh[-1][1], "limit: the level just reclaimed"
    below = [p for _, p in sl if p < c]
    stop, stop_note = (below[-1], "") if below else (lo3, " (no swing low below the close: the 3-month low)")
    t2 = min(hi3, c * (1 + TARGET_CAP_PCT / 100))
    targets = ([s50] if s50 > c else []) + [t2]
    why = (f"uptrend pullback: close {_n(c)} is above the 200-day ({_n(s200)}) and {abs(v50):.1f}% below the 50-day ({_n(s50)})"
           if pullback else f"bottom of the range: close {_n(c)} is {vlow:.1f}% above the 3-month low ({_n(lo3)})")
    ev["stop_note"] = stop_note.strip(" ()") or None
    return _row(sym, BUY, why + stop_note, step="7 setup", level=level, level_kind=kind, stop=stop, targets=targets, **kw)


# ── the forward record ──────────────────────────────────────────────────────

def logged(v: dict) -> bool:
    """A BUY, or a WAIT that carries a trigger level."""
    return v["verdict"] == BUY or (v["verdict"] == WAIT and v.get("level") is not None)


def log_rows(rows: list[dict]) -> list[dict]:
    out = []
    for v in rows:
        if logged(v) and v.get("as_of") and v["as_of"] >= FORWARD_START:
            out.append({"strategy": STRATEGY, "symbol": v["symbol"], "signalDate": v["as_of"], "spot": v["close"],
                        "targetPrice": (v["targets"] or [None])[0], "stopPrice": v["stop"],
                        "detail": json.dumps({"verdict": v["verdict"], "step": v["step"], "level": v["level"],
                                              "level_kind": v["level_kind"], "targets": v["targets"],
                                              "reason": v["reason"], "spec": SPEC, "label": LABEL})})
    return out


def _ret(series: dict[str, float], on: str, h: int) -> float | None:
    days = sorted(series)
    if on not in series:
        return None
    i = days.index(on)
    return (series[days[i + h]] / series[on] - 1) * 100 if i + h < len(days) else None


def _own_average(series: dict[str, float], on: str, h: int) -> float | None:
    """The stock's mean h-session return over every window ending on or before
    `on` in the 504 sessions before it."""
    days = [d for d in sorted(series) if d <= on][-(504 + h):]
    r = [(series[days[i + h]] / series[days[i]] - 1) * 100 for i in range(len(days) - h)]
    return sum(r) / len(r) if len(r) >= 60 else None


def grade(record: list[dict], closes_of: dict[str, dict[str, float]], spy: dict[str, float]) -> dict:
    """Pure. `record`: candidate-log rows. `closes_of[sym]`, `spy`: date -> close."""
    out = {}
    for kind in (BUY, WAIT):
        rows = []
        for r in record:
            try:
                d = json.loads(r.get("detail") or "{}")
            except (TypeError, ValueError):
                d = {}
            if d.get("verdict") == kind:
                rows.append((str(r.get("symbol")).upper(), str(r.get("signalDate") or r.get("signal_date"))[:10]))
        block = {"logged": len(rows)}
        for h in HORIZONS:
            got = []
            for sym, on in rows:
                s = closes_of.get(sym) or {}
                a, b, o = _ret(s, on, h), _ret(spy, on, h), _own_average(s, on, h)
                if a is not None and b is not None:
                    got.append((a, a - b, None if o is None else a - o))
            own = [g[2] for g in got if g[2] is not None]
            mean = lambda xs: round(sum(xs) / len(xs), 2) if xs else None  # noqa: E731
            block[f"sessions_{h}"] = {"graded": len(got), "mean_return_pct": mean([g[0] for g in got]),
                                      "mean_vs_spy_pts": mean([g[1] for g in got]),
                                      "mean_vs_own_average_pts": mean(own),
                                      "won_pct": round(100 * sum(g[0] > 0 for g in got) / len(got)) if got else None}
        out["buy" if kind == BUY else "wait_with_trigger"] = block
    n = out["buy"][f"sessions_{HORIZONS[-1]}"]["graded"]
    out["review"] = {"at": REVIEW_AT, "graded_buys": n, "due": n >= REVIEW_AT,
                     "note": (f"review due: {n} BUY verdicts graded at {HORIZONS[-1]} sessions" if n >= REVIEW_AT else
                              f"{n} of {REVIEW_AT} BUY verdicts graded at {HORIZONS[-1]} sessions; no conclusion before then")}
    return out


# ── gathering ───────────────────────────────────────────────────────────────

def thirty_minute(df5, as_of: str) -> list[dict]:
    """5-minute bars -> 30-minute highs for the last INTRADAY_SESSIONS regular
    sessions ending on `as_of`. Raises Missing when they are not all there."""
    if df5 is None or not len(df5):
        raise Missing("no 5-minute bars stored")
    x = df5.tz_convert("America/New_York").between_time("09:30", "15:55")
    x = x[[str(d) <= as_of for d in x.index.date]]
    days = sorted({str(d) for d in x.index.date})[-INTRADAY_SESSIONS:]
    full = [d for d in days if int((x.index.date.astype(str) == d).sum()) >= 60]
    if not days or days[-1] != as_of or len(full) < INTRADAY_SESSIONS:
        raise Missing(f"{len(full)} of {INTRADAY_SESSIONS} sessions to {as_of} are complete in the 5-minute store")
    x = x[[str(d) in days for d in x.index.date]]
    g = x["high"].resample("30min", origin="start_day", offset="9h30min").max().dropna()
    return [{"t": t.strftime("%Y-%m-%d %H:%M"), "high": float(v)} for t, v in g.items()]


def _change(c: list[float] | None, n: int) -> float | None:
    return round((c[-1] / c[-1 - n] - 1) * 100, 2) if c and len(c) > n else None


def scan(base: str, token: str | None, *, symbols: list[str] | None = None, budget_seconds: float = 240.0,
         loader: Callable | None = None, clock: Callable[[], float] = time.monotonic,
         with_record: bool = True) -> dict:
    """Read the candidates, the bars, the book, the news; one verdict each."""
    from zoneinfo import ZoneInfo

    import requests

    from . import pre_trade as P
    from .events import events_between
    from .momentum_rotation import _sessions
    from .sector_rs import sector_etf_for
    from .universe import load_universe as _rows
    if loader is None:
        from .daily_bars import load_bars

        def loader(sym, resolution, days):
            return load_bars(sym, resolution, lookback_days=days, fetched_by="desk-verdicts")
    hdr = {"Authorization": f"Bearer {token}"} if token else {}
    root = base.rstrip("/")
    start = clock()

    source = {"core_candidates": None, "trend_lane": len(TREND_LANE)}
    if symbols:
        names = [s.upper() for s in symbols]
        source = {"asked_for": names}
    else:
        core = []
        try:
            a = (requests.get(f"{root}/api/today-setups/core_candidates/latest", headers=hdr, timeout=30).json() or {}).get("artifact") or {}
            core = [str(r["symbol"]).upper() for r in a.get("rows") or []]
            source["core_candidates"], source["core_candidates_as_of"] = len(core), a.get("bars_as_of")
        except Exception as exc:  # noqa: BLE001 — said on the artifact; the trend lane is still judged
            source["core_candidates_note"] = f"core candidates not read ({str(exc)[:80]})"
        names = list(dict.fromkeys([*core, *TREND_LANE]))

    def daily(sym, days=420):
        df = loader(sym, "1d", days)
        if df is None or not len(df) or not {"high", "low", "close"} <= set(df.columns):
            return None
        df = df.dropna(subset=["high", "low", "close"])
        return [{"date": str(i)[:10], "high": float(h), "low": float(lo), "close": float(c)}
                for i, h, lo, c in zip(df.index, df["high"], df["low"], df["close"])]

    spy, qqq = daily("SPY", 1100), daily("QQQ")
    as_of = spy[-1]["date"] if spy else None
    today = datetime.now(ZoneInfo("America/New_York")).date()
    ses = list(_sessions(today - timedelta(days=14), today + timedelta(days=14)))
    done = [d.isoformat() for d in ses if as_of and d.isoformat() <= as_of]
    news_since = done[-2] if len(done) >= 2 else (as_of or today.isoformat())

    art, book_err, cfg = None, None, {}
    try:
        r = requests.get(f"{root}/api/today-setups/live-book-risk/latest", headers=hdr, timeout=30)
        r.raise_for_status()
        art = r.json().get("artifact") or {}
        k = requests.get(f"{root}/api/settings-kv/pre_trade", headers=hdr, timeout=10)
        v = k.json().get("value") if k.status_code == 200 else None
        cfg = {x: y for x, y in v.items() if x in P.DEFAULTS} if isinstance(v, dict) else {}
    except Exception as exc:  # noqa: BLE001
        book_err = f"the live book could not be read ({str(exc)[:80]})"

    urows = _rows()["symbols"]
    closes_cache: dict[str, list[float] | None] = {}

    def fund_closes(sym):
        if sym not in closes_cache:
            d = daily(sym, 60)
            closes_cache[sym] = [b["close"] for b in d] if d else None
        return closes_cache[sym]

    NEWS_CAP = 25
    reads: dict = {}

    def headlines(sym):
        """One read per name, shared by step 5 and the News column."""
        if sym not in reads:
            from .news import read_news
            reads[sym] = read_news(sym, limit=NEWS_CAP)
        return reads[sym]

    def scored(sym, about):
        from .news_sentiment import score_news
        rd = headlines(sym)
        if rd.failed:
            raise Missing(f"{sym} headlines could not be read")
        top = rd.items[:8]
        return [{**raw.to_dict(), "sentiment": s.sentiment, "material": s.material, "error": s.error, "about": about}
                for raw, s in zip(top, score_news(top))]

    def earnings_rows(sym):
        try:
            r = requests.get(f"{root}/api/earnings-calendar/{sym}", params={"back": 200, "ahead": 200}, headers=hdr, timeout=15)
            r.raise_for_status()
            return r.json().get("events") or []
        except Exception:  # noqa: BLE001 — shown on the row as NOT READ
            return None

    lane_of = {s: "Trend" for s in TREND_LANE}

    def extras(sym, fund):
        """The verify columns that need a read. Each failure is named on the row."""
        out = {"lane": lane_of.get(sym, "Asked for" if symbols else "Core candidates"),
               "sector_fund": fund, "fund_move_5d_pct": _change(fund_closes(fund), 5) if fund else None,
               "earnings": earnings_dates(earnings_rows(sym), as_of or today.isoformat()), "held": held_in(art, sym)}
        try:
            rd = headlines(sym)
            out["news"] = news_fact(None, news_since, error="; ".join(rd.errors)[:120]) if rd.failed else \
                news_fact([i.to_dict() for i in rd.items], news_since, cap=NEWS_CAP)
        except Exception as exc:  # noqa: BLE001
            out["news"] = news_fact(None, news_since, error=f"{type(exc).__name__}: {str(exc)[:80]}")
        return out

    rows, not_reached = [], []
    for sym in names:
        if clock() - start > budget_seconds:
            not_reached.append(sym)
            rows.append(_row(sym, UNKNOWN, "not reached inside the job's time budget", step="data", as_of=None))
            continue
        try:
            fund = sector_etf_for(sym, universe_rows=urows)[0]
        except Exception:  # noqa: BLE001
            fund = None

        def book(close, sym=sym):
            if art is None:
                raise Missing(book_err or "the live book could not be read")
            nav = float(art.get("nav_usd") or 0)
            n = max(1, int(nav * TRADE_PCT_OF_ACCOUNT / 100 / close)) if nav and close else 1
            return P.evaluate(P.parse(f"BUY {n} {sym}"), art=art, done=[], today=today, sessions=ses, price=close,
                              price_source="the last daily close", cfg=cfg,
                              events_for=lambda s, end: events_between(s, today, end, api_base=base, include_market=False).to_dict())

        def bars30(sym=sym):
            return thirty_minute(loader(sym, "5m", 12), as_of or "")

        def news(sym=sym, fund=fund):
            try:
                return scored(sym, sym) + (scored(fund, f"{fund}, its sector fund") if fund else [])
            except Missing:
                raise
            except Exception as exc:  # noqa: BLE001
                raise Missing(str(exc)[:80]) from exc

        try:
            v = verdict(sym, daily(sym), as_of=as_of, book=book, bars30=bars30, news=news, news_since=news_since)
        except Exception as exc:  # noqa: BLE001 — one bad name is named, not hidden, and does not stop the rest
            v = _row(sym, UNKNOWN, f"could not be evaluated: {type(exc).__name__}: {str(exc)[:100]}", step="data", as_of=None)
        v["sector_fund"] = fund
        try:
            v["verify"] = {**(v.get("verify") or {}), **extras(sym, fund)}
        except Exception as exc:  # noqa: BLE001 — the verdict stands; the columns say they were not read
            v["verify"] = {**(v.get("verify") or {}), "note": f"verify columns not read: {type(exc).__name__}: {str(exc)[:80]}"}
        v["evidence"]["sector"] = {
            "fund": fund,
            **{f"{k}_{n}d_pct": _change(c, n) for k, c in (("fund", fund_closes(fund) if fund else None),
                                                           ("spy", [b["close"] for b in spy] if spy else None),
                                                           ("qqq", [b["close"] for b in qqq] if qqq else None))
               for n in (1, 5)}}
        rows.append(v)
    rows.sort(key=lambda v: (ORDER[v["verdict"]], v["symbol"]))

    record: dict = {"note": "not read"}
    if with_record and not symbols:
        try:
            g = requests.get(f"{root}/api/candidate-log/{STRATEGY}", params={"days": 1200}, headers=hdr, timeout=60)
            g.raise_for_status()
            past = g.json().get("candidates") or []
            need = {str(x.get("symbol")).upper() for x in past}
            closes_of = {}
            for s in need:
                d = daily(s, 1100)
                closes_of[s] = {b["date"]: b["close"] for b in d} if d else {}
            record = grade(past, closes_of, {b["date"]: b["close"] for b in spy or []})
        except Exception as exc:  # noqa: BLE001
            record = {"note": f"the forward record could not be read ({str(exc)[:80]})"}

    n = {k: sum(v["verdict"] == k for v in rows) for k in ORDER}
    buys = [v["symbol"] for v in rows if v["verdict"] == BUY]
    head = (f"{n[BUY]} BUY ({', '.join(buys)}), " if buys else "no BUY, ") + \
           f"{n[WAIT]} WAIT, {n[NO]} NO, {n[UNKNOWN]} cannot tell, on the {as_of} close. Judgement rules, {LABEL}."
    return {"as_of_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "strategy": STRATEGY,
            "version": VERSION, "spec": SPEC, "label": LABEL, "bars_as_of": as_of, "signal_bar": as_of,
            "headline": head, "counts": n, "rows": rows,
            "candidates": [{"symbol": v["symbol"], "close": v["close"], "verdict": v["verdict"]} for v in rows if logged(v)],
            "source": source, "not_reached": not_reached, "news_since": news_since,
            "book": {"as_of": (art or {}).get("report_date"), "note": book_err,
                     "checked_trade_size": f"about {TRADE_PCT_OF_ACCOUNT:g}% of the account at the last close"},
            "forward_record": {"starts": FORWARD_START, "strategy": STRATEGY, **record},
            "rule": "An assistant must not give a BUY that this list shows as WAIT or NO without saying why.",
            "status": "judgement rules, not a tested edge; the owner double-checks each row and places any order himself",
            "placed_orders": 0}
