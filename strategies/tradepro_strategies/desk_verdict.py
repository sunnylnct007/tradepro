"""Desk verdicts (owner's spec, 19 Dec 2026): one BUY / WAIT / NO per candidate,
with a level, a stop, a target and a one-line reason. A list, no orders.

Judgement rules, NOT a tested edge: every verdict carries "not proven" until
the forward record says otherwise. The rules and the readings fixed where the
spec left a choice are in strategies/DESK_VERDICT_V1.md; this module follows
that file step for step, first match wins.

`verdict` is pure and reads nothing of the owner's live book (amendment 1).
The earnings check, the 30-minute bars and the news are passed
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
BOOK_NOTE = "book not checked: your holdings and group exposure are yours to check"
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
MIN_DAILY = 200


# ── the owner's candidate lists, kept in TradePro (19 Dec 2026) ─────────────
# The owner keeps two watchlists in IBKR under his LIVE login. The desk logs
# in as the paper user and cannot see them, and his ruling is that the less
# the desk connects to the live login the better. So the lists are held here,
# in settings-kv, and edited on the desk. The names are data, not code: this
# repository is public and they are never written into it.
LISTS_KEY = "desk_verdict_lists"
SEMIS_FUNDS = ("SMH", "SOXX")
SEMIS_GAUGE = "SMH"
MAX_LIST_NAMES = 150


def parse_lists(value) -> list[dict]:
    """settings-kv value -> [{"name", "lane", "symbols"}]. Anything that is
    not a list of plausible tickers is dropped, not guessed at."""
    import re
    raw = value.get("lists") if isinstance(value, dict) else value
    out = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        syms = list(dict.fromkeys(str(x).strip().upper() for x in item.get("symbols") or []
                                  if re.fullmatch(r"[A-Za-z][A-Za-z0-9.\-]{0,9}", str(x).strip())))
        if syms:
            out.append({"name": str(item.get("name") or "list")[:60], "lane": str(item.get("lane") or "Trend")[:20], "symbols": syms})
    return out


def read_lists(base: str, token: str | None) -> tuple[list[dict] | None, str | None]:
    """(lists, note). None = could not be read; [] = nothing stored."""
    import requests
    try:
        r = requests.get(f"{base.rstrip('/')}/api/settings-kv/{LISTS_KEY}", timeout=15,
                         headers={"Authorization": f"Bearer {token}"} if token else {})
        if r.status_code == 404:
            return [], f"no candidate lists stored (settings {LISTS_KEY})"
        r.raise_for_status()
        v = r.json().get("value")
        return parse_lists(json.loads(v) if isinstance(v, str) else v), None
    except Exception as exc:  # noqa: BLE001
        return None, f"the candidate lists could not be read ({str(exc)[:80]})"


def stored_names() -> tuple[list[str], str]:
    """(names, note) for the harvest: finds the API itself and never raises.
    A read that failed says NOT READ, so the harvest can say its scope is short."""
    try:
        from .cli.push_to_api import load_credentials
        base, token = load_credentials()
        lists, note = read_lists(base, token)
        if lists is None:
            return [], f"NOT READ ({note})"
        return list(candidates_from(lists)), note or "read"
    except Exception as exc:  # noqa: BLE001
        return [], f"NOT READ ({str(exc)[:80]})"


def candidates_from(lists: list[dict]) -> dict[str, str]:
    """symbol -> lane, in list order. A name on two lists carries both lanes.
    Nothing of the owner's live book is read (amendment 1)."""
    out: dict[str, list[str]] = {}
    for li in lists:
        for s in li["symbols"]:
            out.setdefault(s, [])
            if li["lane"] not in out[s]:
                out[s].append(li["lane"])
    return {s: " + ".join(v) for s, v in list(out.items())[:MAX_LIST_NAMES]}


def semis_switch(own_trend: str | None, gauge: list[dict] | None) -> dict:
    """The playbook's switch for a semiconductor or memory name (19 Dec 2026):
    ON when the name's own daily chart makes higher highs and higher lows AND
    the semiconductor fund makes higher highs. Half size while the fund is
    below its 50-day. A fact beside the verdict; it decides no step."""
    if not gauge or len(gauge) < WINDOW:
        return {"on": None, "note": f"{SEMIS_GAUGE} bars not read: the switch cannot be told"}
    sh = swings([float(b["high"]) for b in gauge[-WINDOW:]], DAILY_K, high=True)
    closes = [float(b["close"]) for b in gauge]
    if len(sh) < 2 or own_trend in (None, "Not enough swing points"):
        return {"on": None, "note": "not enough swing points to tell"}
    fund_up, own_up = sh[-1][1] > sh[-2][1], own_trend == "Up"
    below50 = closes[-1] < sum(closes[-50:]) / 50
    return {"on": own_up and fund_up, "size": "half" if below50 else "full",
            "note": f"{'ON' if own_up and fund_up else 'OFF'}: own chart {'makes' if own_up else 'does not make'} higher highs and lows; "
                    f"{SEMIS_GAUGE} highs {_n(sh[-2][1])} → {_n(sh[-1][1])}; {SEMIS_GAUGE} is {'below' if below50 else 'above'} its 50-day"
                    f"{' (half size)' if below50 else ''}"}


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


def with_break(points: list[tuple[int, float]], values: list[float], *, high: bool) -> list[tuple[int, float]]:
    """Amendment 4: add the extreme after the last confirmed swing point when it
    has already broken that point (a lower low, or a higher high). A break is
    a fact on the day; it needs no later bars. Anything else stays unconfirmed."""
    if not points:
        return points
    i0, p0 = points[-1]
    tail = values[i0 + 1:]
    if not tail:
        return points
    v = max(tail) if high else min(tail)
    return points + [(i0 + 1 + tail.index(v), v)] if (v > p0 if high else v < p0) else points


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
            "targets": [round(t, 2) for t in targets or []], "book_note": BOOK_NOTE, "news_note": (evidence or {}).get("news_note"), "evidence": evidence or {}, "verify": verify or {}}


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
    from .events import ESTIMATE_GAP_DAYS, is_estimate_source, one_row_per_print
    kept = [r for r in one_row_per_print(rows) if r.get("report_date")]
    days = sorted({str(r.get("report_date"))[:10] for r in kept})
    projected = {str(r.get("report_date"))[:10] for r in kept if is_estimate_source(r.get("source"))}
    if not days:
        return {"held": False, "note": "EARNINGS NOT HELD: the calendar has no report for this name"}
    past, ahead = [d for d in days if d <= as_of], [d for d in days if d > as_of]
    out = {"held": True, "last": past[-1] if past else None, "next": ahead[0] if ahead else None, "next_estimated": False}
    if ahead and ahead[0] in projected:
        out.update(next_estimated=True, note=f"NEXT DATE IS AN ESTIMATE: {ahead[0]} is a projected date, not yet confirmed by the company")
    if not ahead and past:
        d = date.fromisoformat(past[-1])
        while d.isoformat() <= as_of:
            d += timedelta(days=ESTIMATE_GAP_DAYS)
        out.update(next=d.isoformat(), next_estimated=True,
                   note=f"NEXT DATE NOT ON THE CALENDAR: {d.isoformat()} is an estimate, 13 weeks after the {past[-1]} report")
    return out


def news_fact(items: list[dict] | None, since: str, *, error: str | None = None, cap: int | None = None,
              source: str | None = None, source_note: str | None = None) -> dict:
    """Headline count since `since` and the newest one with its link.
    `items` None = the read failed (never shown as "no news"). `source` names
    the feed ("IBKR · Dow Jones" or "Finnhub"); `source_note` says when IBKR
    failed and another feed filled in."""
    if items is None:
        return {"read": False, "note": f"NEWS NOT READ: {error or 'the headlines could not be read'}"}
    if source or source_note:
        return {**news_fact(items, since, cap=cap), "source": source, "source_note": source_note}
    recent = sorted((i for i in items if i.get("published_at") and str(i["published_at"])[:10] >= since),
                    key=lambda i: str(i["published_at"]), reverse=True)
    top = recent[0] if recent else None
    return {"read": True, "since": since, "count": len(recent), "at_least": bool(cap and len(items) >= cap),
            "top": None if top is None else {"title": top.get("title"), "link": top.get("link"),
                                             "publisher": top.get("publisher"), "published_at": top.get("published_at"),
                                             "source_label": top.get("source_label")}}


def verdict(symbol: str, daily: list[dict] | None, *, as_of: str | None,
            earnings: Callable[[float], dict], bars30: Callable[[], list[dict]],
            news: Callable[[], list[dict]], news_since: str) -> dict:
    """One row. `daily`: [{"date","high","low","close"}] oldest first.
    `earnings(close)` -> a pre_trade.evaluate result (its earnings row is used). `bars30()` -> [{"t","high"}]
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
    ch, cl = swings(hs, DAILY_K, high=True), swings(ls, DAILY_K, high=False)
    sh, sl = with_break(ch, hs, high=True), with_break(cl, ls, high=False)      # amendment 4
    mark = lambda pts, conf, i, p: {"on": day(i), "price": round(p, 2), **({} if (i, p) in conf else {"unconfirmed": True})}  # noqa: E731
    s50, s200 = sum(closes[-50:]) / 50, sum(closes[-200:]) / 200
    lo3, hi3 = min(ls), max(hs)
    v50 = (c / s50 - 1) * 100
    day = lambda i: str(win[i]["date"])[:10]  # noqa: E731
    ev: dict = {"close": round(c, 2), "sma50": round(s50, 2), "sma200": round(s200, 2), "pct_vs_50d": round(v50, 1),
                "range_3m": {"low": round(lo3, 2), "high": round(hi3, 2)},
                "daily_swing_highs": [mark(sh, ch, i, p) for i, p in sh[-3:]],
                "daily_swing_lows": [mark(sl, cl, i, p) for i, p in sl[-3:]]}
    kw = {"as_of": last, "close": c, "evidence": ev, "verify": technical_facts(closes, sh, sl, s50, s200)}

    # 1 — daily downtrend
    if len(sh) >= 2 and len(sl) >= 2 and sh[-1][1] < sh[-2][1] and sl[-1][1] < sl[-2][1]:
        return _row(sym, NO, f"daily downtrend: highs {_n(sh[-2][1])} → {_n(sh[-1][1])}, lows {_n(sl[-2][1])} → {_n(sl[-1][1])}",
                    step="1 daily downtrend", **kw)

    # 2 — removed (amendment 1, 19 Dec 2026): the list is a signal list and does
    # not read the live book; the owner checks his holdings himself.
    # 3 — earnings, the pre-trade check's own earnings row.
    ev["book_note"] = BOOK_NOTE
    try:
        pt = earnings(c)
    except Missing as m:
        return _row(sym, UNKNOWN, f"earnings check: {m}", step="3 earnings", **kw)
    checks = pt.get("checks") or []
    of = lambda name: [r for r in checks if r["check"] == name]  # noqa: E731
    ev["earnings_check"] = [{"check": r["check"], "status": r["status"], "why": r["why"]} for r in of("earnings")]
    earn = of("earnings")
    hit = [r for r in earn if r["status"] == "STOP"]
    if hit:
        return _row(sym, NO, f"earnings: {hit[0]['why']}", step="3 earnings", **kw)
    blind = [r for r in earn if r["status"] == "CANNOT TELL"]
    if blind or not earn:
        return _row(sym, UNKNOWN, blind[0]["why"] if blind else "the earnings check did not run", step="3 earnings", **kw)
    # amendment 6: a report in the last 5 sessions is said on the row. It decides nothing.
    just = [r["why"] for r in earn if r["status"] == "CAUTION" and "reported on" in r["why"]]
    ev["earnings_note"] = just[0] if just else None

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

    # 5 — a news-driven move. Unscored or unread news does not decide
    # (amendment 2): the row says so and goes on.
    try:
        items = news()
        recent = [i for i in items if not i.get("published_at") or str(i["published_at"])[:10] >= news_since]
        ev["headlines"] = [{"title": i.get("title"), "published_at": i.get("published_at"), "about": i.get("about"),
                            "material": i.get("material"), "sentiment": i.get("sentiment")} for i in recent[:8]]
        bad = next((str(i["error"]) for i in recent if i.get("error")), None)
        if bad:
            ev["news"] = {"scored": False, "why": bad}
            ev["news_note"] = f"news not scored: {len(recent)} headline(s) since {news_since}, read them yourself"
        else:
            ev["news"] = {"scored": True, "since": news_since}
            mat = [i for i in recent if i.get("material")]
            if mat:
                return _row(sym, WAIT, f"news-driven move: \"{str(mat[0].get('title'))[:110]}\" ({mat[0].get('about')}, "
                                       f"{str(mat[0].get('published_at'))[:10]})", step="5 news", **kw)
    except Missing as m:
        ev["news"] = {"scored": False, "why": str(m)}
        ev["news_note"] = f"news not read ({m}): check the headlines yourself"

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
    # a fact, decides nothing (amendment 5): what each target pays against what the stop risks
    ev["reward_to_risk"] = [round((t - c) / (c - stop), 2) for t in targets] if stop < c else None
    if ev.get("earnings_note"):
        why += f". CAUTION: {ev['earnings_note']}"
    return _row(sym, BUY, why + stop_note, step="7 setup", level=level, level_kind=kind, stop=stop, targets=targets, **kw)


# ── the forward record ──────────────────────────────────────────────────────

def logged(v: dict) -> bool:
    """A BUY, a WAIT that carries a trigger level, or a NO (amendment 5: the
    side that refuses most names is graded too)."""
    return v["verdict"] in (BUY, NO) or (v["verdict"] == WAIT and v.get("level") is not None)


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
    kinds = (("buy", BUY, None), ("wait_with_trigger", WAIT, None), ("no", NO, None),
             ("no_daily_downtrend", NO, "1 daily downtrend"))
    for key, kind, step in kinds:
        rows = []
        for r in record:
            try:
                d = json.loads(r.get("detail") or "{}")
            except (TypeError, ValueError):
                d = {}
            if d.get("verdict") == kind and (step is None or d.get("step") == step):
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
        out[key] = block
    n = out["buy"][f"sessions_{HORIZONS[-1]}"]["graded"]
    out["review"] = {"at": REVIEW_AT, "graded_buys": n, "due": n >= REVIEW_AT,
                     "note": (f"review due: {n} BUY verdicts graded at {HORIZONS[-1]} sessions" if n >= REVIEW_AT else
                              f"{n} of {REVIEW_AT} BUY verdicts graded at {HORIZONS[-1]} sessions; no conclusion before then")}
    return out


# ── gathering ───────────────────────────────────────────────────────────────

# ── the paper book (amendment 3, 19 Dec 2026) ───────────────────────────────
PAPER_HOLD = 20
PAPER_KEEP = 300


def paper_lane(prev: dict | None, rows: list[dict], bars_of: Callable[[str], list[dict] | None], as_of: str) -> dict:
    """Tonight's paper book from last night's: BUY rows opened at the close,
    open trades closed on a stop, the last target or session 20. Pure.

    Shaped as a swing-playbook lane (candidates / open / closed) so the same
    order chassis reads it. A second run on one close rebuilds that night's
    entries from the rows (amendment 5); earlier nights' are never rebuilt."""
    prev = prev or {}
    closed = list(prev.get("closed") or [])
    open_: list[dict] = []
    for t in prev.get("open") or []:
        if t["entry_date"] == as_of:
            continue                                  # tonight's own entry: rebuilt from the rows below
        bars = bars_of(t["symbol"]) or []
        after = [b for b in bars if t["entry_date"] < b["date"] <= as_of]
        done = None
        for n, b in enumerate(after, 1):
            why = ("stop: closed at or below it" if b["close"] <= t["stop_close_at_or_below"] else
                   "target reached at the close" if b["close"] >= t["target"] else
                   f"session {PAPER_HOLD}" if n >= PAPER_HOLD else None)
            if why:
                done = {k: t[k] for k in ("symbol", "fund", "entry_date", "entry_price", "stop_close_at_or_below", "target")}
                done.update(exit_date=b["date"], exit_price=round(b["close"], 2), exit_reason=why, sessions=n,
                            ret_pct=round((b["close"] / t["entry_price"] - 1) * 100, 2))
                break
        if done:
            closed.append(done)
        else:
            open_.append({**t, "sessions_held": len(after), "last_close": round(after[-1]["close"], 2) if after else t["entry_price"],
                          "note": None if bars else "its bars could not be read tonight; not checked"})
    earlier = {t["symbol"] for t in open_ if t["entry_date"] < as_of}
    tonight = {t["symbol"] for t in open_ if t["entry_date"] == as_of}
    not_booked: dict[str, str] = {}
    for r in rows:
        if r.get("verdict") != BUY or r.get("as_of") != as_of:
            continue
        sym, close, stop = r["symbol"], r.get("close"), r.get("stop")
        target = (r.get("targets") or [None])[-1]      # the last target (amendment 5)
        if sym in earlier:
            not_booked[sym] = "already open in the paper book"
        elif close is None or stop is None or target is None:
            not_booked[sym] = "no stop or no target on the row"
        elif not stop < close < target:
            not_booked[sym] = f"the close {close} is not between the stop {stop} and the last target {target}"
        elif sym not in tonight:
            open_.append({"symbol": sym, "fund": r.get("sector_fund"), "entry_date": as_of, "entry_price": close,
                          "stop_close_at_or_below": stop, "target": target, "sessions_held": 0, "last_close": close, "note": None})
            tonight.add(sym)
    cands = [{"symbol": t["symbol"], "fund": t.get("fund"), "close": t["entry_price"],
              "stop_close_at_or_below": t["stop_close_at_or_below"], "target": t["target"]}
             for t in open_ if t["entry_date"] == as_of]
    trips = [x["ret_pct"] for x in closed]
    return {"signal_bar": as_of, "candidates": cands, "open": open_, "closed": closed[-PAPER_KEEP:], "not_booked": not_booked,
            "summary": {"open": len(open_), "closed": len(closed), "mean_pct": round(sum(trips) / len(trips), 2) if trips else None,
                        "up": sum(x > 0 for x in trips),
                        "note": "the book trades the close; under 20 closed trades this is a count, not a result"},
            "rules": {"open": "every BUY on the night's list not already open, at that close",
                      "close": f"a close at or below the stop; a close at or above the last target; session {PAPER_HOLD}",
                      "account": "IBKR PAPER only; strategy id desk_verdict_ibkr; orders at the next open"}}


COMPLETE_SHARE = 60 / 78       # a session counts as complete with this share of its 5-minute bars (60 of a full day's 78)


def bars_needed(session: str) -> int:
    """5-minute bars a session needs to count as complete, from the exchange calendar. A
    full day has 78 and needs 60. An early close (13:00 New York) has 42 and needs 33: on
    24 Dec 2026 the fixed 60 made every desk name CANNOT TELL."""
    import math
    from datetime import date as _date

    from .bar_cache.asset_classes.us_etf import UsEtfPlugin
    expected = UsEtfPlugin().expected_bar_count("5m", _date.fromisoformat(session))
    return math.ceil(expected * COMPLETE_SHARE)


def thirty_minute(df5, as_of: str) -> list[dict]:
    """5-minute bars -> 30-minute highs for the last INTRADAY_SESSIONS regular
    sessions ending on `as_of`. Raises Missing when they are not all there."""
    if df5 is None or not len(df5):
        raise Missing("no 5-minute bars stored")
    x = df5.tz_convert("America/New_York").between_time("09:30", "15:55")
    x = x[[str(d) <= as_of for d in x.index.date]]
    days = sorted({str(d) for d in x.index.date})[-INTRADAY_SESSIONS:]
    full = [d for d in days if int((x.index.date.astype(str) == d).sum()) >= bars_needed(d)]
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
    """Read the candidates, the bars, the earnings dates, the news; one verdict each."""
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

    stored, lists_note = read_lists(root, token)
    if symbols:
        on_lists = candidates_from(stored or [])
        lane_of = {x.upper(): on_lists.get(x.upper(), "Asked for") for x in symbols}
        source = {"asked_for": list(lane_of)}
    elif stored:
        lane_of = candidates_from(stored)
        source = {"lists": [{"name": li["name"], "lane": li["lane"], "names": len(li["symbols"])} for li in stored],
                  "held": "in TradePro settings, edited on the desk; not read from IBKR", "outliers": "not built"}
    else:
        # the list as it was before the owner's lists were stored
        source = {"core_candidates": None, "trend_lane": len(TREND_LANE), "lists_note": lists_note}
        core = []
        try:
            a = (requests.get(f"{root}/api/today-setups/core_candidates/latest", headers=hdr, timeout=30).json() or {}).get("artifact") or {}
            core = [str(r["symbol"]).upper() for r in a.get("rows") or []]
            source["core_candidates"], source["core_candidates_as_of"] = len(core), a.get("bars_as_of")
        except Exception as exc:  # noqa: BLE001 — said on the artifact; the trend lane is still judged
            source["core_candidates_note"] = f"core candidates not read ({str(exc)[:80]})"
        lane_of = {**{c: "Core candidates" for c in core}, **{t: "Trend" for t in TREND_LANE}}
    names = list(lane_of)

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

    # The live book is NOT read (amendment 1): this is a signal list.
    cfg = {}
    try:
        k = requests.get(f"{root}/api/settings-kv/pre_trade", headers=hdr, timeout=10)
        v = k.json().get("value") if k.status_code == 200 else None
        cfg = {x: y for x, y in v.items() if x in ("earnings_sessions",)} if isinstance(v, dict) else {}
    except Exception:  # noqa: BLE001 — the stated default (2 sessions) stands
        pass

    smh = daily(SEMIS_GAUGE)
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

    scores: dict = {}

    def scored(sym, about):
        """Step 5 reads only headlines since `news_since`, so only those are
        scored; a sector fund is scored once a run, not once per name."""
        from .news_sentiment import score_news
        rd = headlines(sym)
        if rd.failed:
            raise Missing(f"{sym} headlines could not be read")
        if sym not in scores:
            top = [i for i in rd.items if not i.published_at or str(i.published_at)[:10] >= news_since][:8]
            scores[sym] = [{**raw.to_dict(), "sentiment": s.sentiment, "material": s.material, "error": s.error}
                           for raw, s in zip(top, score_news(top, symbol=sym))]
        return [{**x, "about": about} for x in scores[sym]]

    def earnings_rows(sym):
        try:
            r = requests.get(f"{root}/api/earnings-calendar/{sym}", params={"back": 200, "ahead": 200}, headers=hdr, timeout=15)
            r.raise_for_status()
            return r.json().get("events") or []
        except Exception:  # noqa: BLE001 — shown on the row as NOT READ
            return None

    def extras(sym, fund):
        """The verify columns that need a read. Each failure is named on the row."""
        out = {"lane": lane_of.get(sym, "Asked for"), "sector_fund": fund, "fund_move_5d_pct": _change(fund_closes(fund), 5) if fund else None,
               "earnings": earnings_dates(earnings_rows(sym), as_of or today.isoformat())}
        try:
            rd = headlines(sym)
            out["news"] = news_fact(None, news_since, error="; ".join(rd.errors)[:120]) if rd.failed else \
                news_fact([i.to_dict() for i in rd.items], news_since, cap=NEWS_CAP, source=rd.label, source_note=rd.note)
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

        def earnings(close, sym=sym):
            # the pre-trade check's earnings row, on an EMPTY book: nothing of the owner's is read
            return P.evaluate(P.parse(f"BUY 1 {sym}"), art={}, done=[], today=today, sessions=ses, price=close,
                              price_source="the last daily close", cfg=cfg,
                              events_for=lambda s, end: events_between(s, today, end, api_base=base, include_market=False).to_dict(),
                              events_back=lambda s, start: events_between(s, start, today, api_base=base, include_market=False).to_dict())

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
            v = verdict(sym, daily(sym), as_of=as_of, earnings=earnings, bars30=bars30, news=news, news_since=news_since)
        except Exception as exc:  # noqa: BLE001 — one bad name is named, not hidden, and does not stop the rest
            v = _row(sym, UNKNOWN, f"could not be evaluated: {type(exc).__name__}: {str(exc)[:100]}", step="data", as_of=None)
        v["sector_fund"] = fund
        try:
            v["verify"] = {**(v.get("verify") or {}), **extras(sym, fund)}
            a5, f5 = v["verify"].get("move_5d_pct"), v["verify"].get("fund_move_5d_pct")
            v["verify"]["vs_fund_5d_pts"] = None if a5 is None or f5 is None else round(a5 - f5, 2)
            if fund in SEMIS_FUNDS and v["verify"].get("trend"):
                v["verify"]["semis_switch"] = semis_switch(v["verify"].get("trend"), smh)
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

    # The paper book (amendment 3): only on the nightly list, never for names asked on demand.
    lane: dict | None = None
    if not symbols and as_of:
        try:
            pr = requests.get(f"{root}/api/today-setups/{ARTIFACT_UNIVERSE}/latest", headers=hdr, timeout=30)
            if pr.status_code not in (200, 404):
                pr.raise_for_status()
            prev = (((pr.json() or {}).get("artifact") or {}) if pr.status_code == 200 else {}).get("paper_lane")
            lane = paper_lane(prev, rows, lambda s: daily(s, 120), as_of)
        except Exception as exc:  # noqa: BLE001 — an unread book must not be replaced by an empty one
            raise RuntimeError(f"last night's paper book could not be read ({str(exc)[:100]}); the list is not rebuilt over it") from exc

    n = {k: sum(v["verdict"] == k for v in rows) for k in ORDER}
    buys = [v["symbol"] for v in rows if v["verdict"] == BUY]
    head = (f"{n[BUY]} BUY ({', '.join(buys)}), " if buys else "no BUY, ") + \
           f"{n[WAIT]} WAIT, {n[NO]} NO, {n[UNKNOWN]} cannot tell, on the {as_of} close. Judgement rules, {LABEL}."
    return {"as_of_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "strategy": STRATEGY,
            "version": VERSION, "spec": SPEC, "label": LABEL, "bars_as_of": as_of, "signal_bar": as_of,
            "headline": head, "counts": n, "rows": rows,
            **({"paper_lane": lane} if lane is not None else {}),
            "candidates": [{"symbol": v["symbol"], "close": v["close"], "verdict": v["verdict"]} for v in rows if logged(v)],
            "source": source, "not_reached": not_reached, "news_since": news_since,
            "book": {"read": False, "note": BOOK_NOTE + ". The live book is not read by this list."},
            "forward_record": {"starts": FORWARD_START, "strategy": STRATEGY, **record},
            "rule": "An assistant must not give a BUY that this list shows as WAIT or NO without saying why.",
            "status": "judgement rules, not a tested edge. A signal list: the live book is not read; whether to trade a row in the live account is the owner's decision",
            "placed_orders": 0}
