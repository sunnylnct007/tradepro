"""Pre-trade check — one proposed trade against the live book, read-only.

Owner approved 16 Dec 2026 as a WARNING: it answers STOP / CANNOT TELL /
CAUTION / CLEAR and places, stages and blocks nothing.

Checks: does it leave a short call uncovered, does it open a short (against the
owner's own short puts), is an earnings date close (the name's own or its group
leader's), does it add to a crowded group, the short-put limits, and the size at
the stop. An input that cannot be read is CANNOT TELL, never a pass.

NOT here, on purpose: the day-trend and retest rules from the same spec. They
failed their test (BREAKOUT_RETEST_V1_RESULT.md), so they may not veto a trade.

DECEMBER 2026 GATES (docs/LIVE_BOOK_LESSONS_2026_12.md, the owner's rules, not
tested edges), steps 1 and 2: the trade's purpose (hedge or bet), a daily
downtrend stops a stock purchase, a daily uptrend stops a short call unless the
name is at resistance and shares cover it, and a report in the last 5 sessions
is a caution. An override of a STOP is logged with its reason and counted.

THE BOOK IS AN END-OF-DAY STATEMENT (owner ruling 28 Nov). Trades made since
its close are not in it; `done_today` adds them.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

VERSION = "PRE_TRADE_V1"
STOP, UNKNOWN, CAUTION, CLEAR = "STOP", "CANNOT TELL", "CAUTION", "CLEAR"
RANK = {STOP: 0, UNKNOWN: 1, CAUTION: 2, CLEAR: 3}
GROUPS = {"MU": "SNDK WDC STX SKHY", "NVDA": "AMD AVGO MRVL ARM TSM QCOM", "AMAT": "LRCX KLAC ASML",
          "ANET": "CRDO DELL HPE VRT SMCI", "ORCL": "PLTR CRWV SNOW MDB NOW CRM",
          "MSFT": "AAPL GOOGL AMZN META TSLA NFLX", "COIN": "HOOD APP SHOP UBER", "CAT": "GE JPM GS XOM"}
LEADER = {m: k for k, v in GROUPS.items() for m in [k, *v.split()]}
DEFAULTS = {"group_cap_pct": 30.0, "earnings_sessions": 2, "max_risk_gbp": 500.0, "new_put_delta": 0.30,
            "fx_gbp_per_usd": 0.79, "max_trim_share": 1 / 3,
            "earnings_lookback_sessions": 5, "resistance_pct": 2.0, "hedge_index_stop_pct": -2.0}
PURPOSES = ("hedge", "bet")
OVERRIDES_KEY = "pre_trade_overrides"
EXAMPLES = ["SELL 25 MU", "BUY 100 ORCL", "SELL 1 MU 2027-02-19 900C", "SELL 2 AMD 2027-01-15 400P/380P"]

_T = re.compile(r"^(BUY|SELL)\s+(\d+)\s+([A-Z][A-Z.\-]{0,6})"
                r"(?:\s+(\d{4}-\d{2}-\d{2})\s+(\d+(?:\.\d+)?)([CP])(?:/(\d+(?:\.\d+)?)([CP]))?)?$")


@dataclass
class Trade:
    text: str
    symbol: str
    shares: int = 0                                          # signed
    options: dict = field(default_factory=dict)              # (expiry, right, strike) -> signed contracts


def parse(text: str) -> Trade:
    """Strict: anything not understood is refused, never guessed."""
    t = " ".join(str(text or "").upper().split())
    m = _T.match(t)
    if not m or int(m[2]) == 0:
        raise ValueError(f"could not read {text!r}. Write it like: " + "; ".join(EXAMPLES))
    n = int(m[2]) * (1 if m[1] == "BUY" else -1)
    if not m[4]:
        return Trade(t, m[3], shares=n)
    date.fromisoformat(m[4])
    legs = {(m[4], m[6], float(m[5])): n}
    if m[7]:
        if m[8] != m[6] or float(m[7]) == float(m[5]):
            raise ValueError("a spread needs two different strikes of the same kind, e.g. " + EXAMPLES[3])
        legs[(m[4], m[8], float(m[7]))] = -n
    return Trade(t, m[3], options=legs)


@dataclass
class Holding:
    shares: float = 0.0
    options: dict = field(default_factory=dict)

    def after(self, t: Trade) -> "Holding":
        o = dict(self.options)
        for k, q in t.options.items():
            o[k] = o.get(k, 0) + q
        return Holding(self.shares + t.shares, {k: q for k, q in o.items() if q})

    def short(self, right: str) -> float:
        return -sum(q for (_, r, _), q in self.options.items() if r == right and q < 0)

    def open_calls(self) -> float:
        """Short calls with no bought call of the same or a later expiry: these need 100 shares each."""
        longs = sorted([e, q] for (e, r, _), q in self.options.items() if r == "C" and q > 0)
        need = 0.0
        for (e, r, _), q in sorted(self.options.items(), reverse=True):
            if r != "C" or q >= 0:
                continue
            left = -q
            for L in longs:
                if left and L[1] > 0 and L[0] >= e:
                    used = min(left, L[1])
                    L[1] -= used
                    left -= used
            need += left
        return need

    def shortfall(self) -> float:
        """Shares missing against the calls they must cover."""
        need = 100 * self.open_calls()
        return max(0.0, need - max(self.shares, 0.0)) if need else 0.0


def holding(legs: list[dict], sym: str) -> Holding:
    h = Holding()
    for l in legs:
        if str(l.get("symbol") or "").upper() != sym:
            continue
        q = float(l.get("qty") or 0)
        if l.get("kind") == "stock":
            h.shares += q
        else:
            k = (str(l["expiry"]), "C" if l.get("kind") == "call" else "P", float(l["strike"]))
            h.options[k] = h.options.get(k, 0) + q
    return h


def _row(check: str, status: str, why: str) -> dict:
    return {"check": check, "status": status, "why": why}


def _opens(before: float, after: float) -> bool:
    return abs(after) > abs(before) or before * after < 0


def evaluate(trade: Trade, *, art: dict, done: list[Trade], today: date, sessions: list[date], events_for,
             price: float | None, price_source: str, stop: float | None = None, cfg: dict | None = None,
             purpose: str | None = None, desk: dict | None = None, index: dict | None = None,
             spread: dict | None = None, events_back=None) -> dict:
    """Pure. `art`: the live-book-risk artifact. `sessions`: exchange sessions
    covering the last two weeks and the next two. `events_for(symbol, end)` -> window dict.

    The December 2026 gates run only when their input is given:
    `purpose` ("hedge" | "bet"; "" = not stated), `desk` (the name's desk-verdict
    row, or {"error": ...}), `index` ({"symbol", "change_pct"} today, for a hedge),
    `spread` (a spread_check result, for a credit spread that is a bet),
    `events_back(symbol, start)` -> window dict from `start` to today."""
    s, sym, rows = {**DEFAULTS, **(cfg or {})}, trade.symbol, []
    exp = art.get("exposure") or {}
    legs, nav, as_of = exp.get("legs"), art.get("nav_usd"), str(art.get("report_date") or "")
    past = [d for d in sessions if d < today]
    book_ok = legs is not None and bool(as_of) and bool(past) and as_of >= past[-1].isoformat()
    if not book_ok:
        rows.append(_row("book", UNKNOWN, f"the live book is from {as_of or 'an unknown date'}, older than the last close "
                                          f"({past[-1] if past else 'unknown'}); check your holdings in IBKR first"))
    gaps = [str(g) for g in exp.get("gaps") or [] if sym in str(g).upper()]
    if gaps:
        rows.append(_row("book", UNKNOWN, f"some {sym} positions could not be read: {'; '.join(gaps)[:200]}"))
    before = holding(legs or [], sym)
    for d in done:
        if d.symbol == sym:
            before = before.after(d)
    after = before.after(trade)

    # ── coverage ──
    a, b = before.shortfall(), after.shortfall()
    calls = after.open_calls()
    if b > a:
        rows.append(_row("coverage", STOP, f"leaves {after.shares:g} shares against {calls:g} short call(s) that need {100 * calls:g}: "
                                           f"{b:g} shares short of cover"))
    elif b > 0:
        rows.append(_row("coverage", CAUTION, f"does not make it worse, but {b:g} shares are already missing against {calls:g} short call(s)"))
    elif calls:
        rows.append(_row("coverage", CLEAR, f"{after.shares:g} shares still cover {calls:g} short call(s)"))
    else:
        rows.append(_row("coverage", CLEAR, "no short call depends on these shares"))

    # ── trim size: the owner's limit on one sale, counting today's earlier sales ──
    start = holding(legs or [], sym).shares
    sold = start - after.shares
    if trade.shares < 0 < start and after.shares >= 0:
        part, cap = sold / start, float(s["max_trim_share"])
        rows.append(_row("trim size", CAUTION if part > cap + 0.005 else CLEAR,
                         f"takes today's sales to {sold:g} of the {start:g} shares held at the last close ({100 * part:.0f}%); "
                         f"your limit is {100 * cap:.0f}% at a time"))

    # ── opening a short ──
    if after.shares < 0 and after.shares < before.shares:
        sp = after.short("P")
        rows.append(_row("short", STOP if sp else CAUTION,
                         f"sells more than the {max(before.shares, 0):g} held and leaves you short {-after.shares:g} shares"
                         + (f" in a name where you are also short {sp:g} put(s)" if sp else "; every short-selling rule tested here has failed")))

    # ── earnings ──
    opening = _opens(before.shares, after.shares) or any(
        _opens(before.options.get(k, 0), after.options.get(k, 0)) for k in trade.options)
    lead = LEADER.get(sym)
    if not opening:
        rows.append(_row("earnings", CLEAR, "reduces or closes a position, so the earnings rule does not apply"))
    else:
        near = [d for d in sessions if d >= today][:int(s["earnings_sessions"]) + 1]
        expiry = max((date.fromisoformat(k[0]) for k in trade.options), default=None)
        for who in dict.fromkeys([sym, lead] if lead else [sym]):
            end = max(near[-1], expiry) if expiry and who == sym else near[-1]
            try:
                w = events_for(who, end)
            except Exception as exc:  # noqa: BLE001
                w = {"verified": False, "gaps": [str(exc)[:100]]}
            hits = [e for e in w.get("events") or [] if e.get("kind") == "earnings"
                    and str(e.get("scope") or who).upper() == who]
            name = f"{who} (leads the group)" if who != sym else who
            close = [e for e in hits if str(e["on"]) <= near[-1].isoformat()]
            inside = [e for e in hits if e not in close]
            est = lambda e: " (estimated)" if e.get("estimated") else ""
            if close:
                rows.append(_row("earnings", STOP, f"{name} reports on {close[0]['on']}{est(close[0])}, within "
                                                   f"{int(s['earnings_sessions'])} sessions; no new position this close to it"))
            elif inside and trade.options:
                naked_put = len(trade.options) == 1 and any(k[1] == "P" and q < 0 for k, q in trade.options.items())
                sells = any(q < 0 for q in trade.options.values())
                rows.append(_row("earnings", STOP if naked_put else CAUTION if sells else CLEAR,
                                 f"{name} reports on {inside[0]['on']}{est(inside[0])}, before the {expiry} expiry"
                                 + ("; your rule is no single puts across earnings" if naked_put else "")))
            elif not w.get("verified"):
                rows.append(_row("earnings", UNKNOWN, f"could not confirm {name}'s earnings date: {'; '.join(w.get('gaps') or ['no answer'])[:160]}"))
            else:
                rows.append(_row("earnings", CLEAR, f"no {name} earnings up to {end}"))

    # ── earnings look-back: a move just after a report is the reaction, not a dip ──
    if opening and events_back is not None and past:
        back = past[-int(s["earnings_lookback_sessions"]):]
        try:
            wb = events_back(sym, back[0])
        except Exception as exc:  # noqa: BLE001
            wb = {"verified": False, "gaps": [str(exc)[:100]]}
        seen = sorted(str(e["on"])[:10] for e in wb.get("events") or [] if e.get("kind") == "earnings"
                      and str(e.get("scope") or sym).upper() == sym and not e.get("estimated")
                      and back[0].isoformat() <= str(e["on"])[:10] < today.isoformat())
        if seen:
            n = len([d for d in past if d.isoformat() >= seen[-1]])
            rows.append(_row("earnings", CAUTION, f"{sym} reported on {seen[-1]}, {n} session(s) ago: the move since is the "
                                                  f"earnings reaction, not a dip"))
        elif wb.get("verified"):
            rows.append(_row("earnings", CLEAR, f"no {sym} report in the last {len(back)} sessions"))
        else:
            rows.append(_row("earnings", UNKNOWN, f"could not confirm whether {sym} reported in the last {len(back)} sessions: "
                                                  f"{'; '.join(wb.get('gaps') or ['no answer'])[:160]}"))

    # ── daily structure first (December 2026) ──
    buys_stock = trade.shares > 0 and after.shares > 0
    short_call = any(k[1] == "C" and q < 0 and _opens(before.options.get(k, 0), after.options.get(k, 0))
                     for k, q in trade.options.items())
    trend = ((desk or {}).get("verify") or {}).get("trend")
    if desk is not None and (buys_stock or short_call):
        dev = desk.get("evidence") or {}
        if trend not in ("Up", "Down", "Mixed"):
            rows.append(_row("daily structure", UNKNOWN, f"the 3-month daily structure of {sym} could not be read: "
                                                         f"{str(desk.get('error') or desk.get('reason') or trend or 'no answer')[:160]}"))
        elif buys_stock:
            rows.append(_row("daily structure", STOP, f"{desk.get('reason') or 'daily downtrend'}: no purchase in a daily downtrend")
                        if trend == "Down" else
                        _row("daily structure", CLEAR, f"daily trend is {trend.lower()} over 3 months: not a downtrend"))
        elif trend != "Up":
            rows.append(_row("daily structure", CLEAR, f"daily trend is {trend.lower()}, not an uptrend: the short-call rule does not apply"))
        else:
            px = price or desk.get("close")
            pct = float(s["resistance_pct"])
            levels = sorted({float(h["price"]) for h in dev.get("daily_swing_highs") or [] if h.get("price")}
                            | ({float(dev["range_3m"]["high"])} if (dev.get("range_3m") or {}).get("high") else set()))
            near = [lv for lv in levels if px and lv * (1 - pct / 100) <= px <= lv]
            need = 100 * after.short("C")
            if not px or not levels:
                rows.append(_row("daily structure", UNKNOWN, f"{sym} is in a daily uptrend and its price or resistance levels could not be read"))
            elif not near:
                top = max(levels)
                rows.append(_row("daily structure", STOP,
                                 f"short call on a name in a daily uptrend, and {_money(px)} is not at resistance "
                                 f"({'above' if px > top else f'{(1 - px / top) * 100:.1f}% below'} the 3-month high {_money(top)}; "
                                 f"the line is within {pct:g}% below a daily high): it caps the upside and hedges nothing"))
            elif not book_ok:
                rows.append(_row("daily structure", UNKNOWN,
                                 f"{sym} is in a daily uptrend at resistance ({_money(near[-1])}); whether shares cover the "
                                 f"{after.short('C'):g} short call(s) cannot be told from this book"))
            elif max(after.shares, 0.0) < need:
                rows.append(_row("daily structure", STOP,
                                 f"short call on a name in a daily uptrend: at resistance ({_money(near[-1])}), but {after.shares:g} shares "
                                 f"do not cover {after.short('C'):g} short call(s) that need {need:g}. A bought call is not cover here"))
            else:
                rows.append(_row("daily structure", CLEAR, f"daily uptrend, but at resistance ({_money(near[-1])}) and {after.shares:g} shares "
                                                           f"cover the {after.short('C'):g} short call(s)"))

    # ── purpose: a hedge and a bet follow different rules (December 2026) ──
    if purpose is not None and opening:
        rows.append(_purpose(purpose, trade, sym, desk, index, spread, s))

    # ── short-put limits (a warning by the owner's ruling, never a stop) ──
    adds_put = any(k[1] == "P" and q < 0 and _opens(before.options.get(k, 0), after.options.get(k, 0)) for k, q in trade.options.items())
    pl = art.get("put_limits") or {}
    if adds_put and not pl:
        rows.append(_row("put limits", UNKNOWN, "the short-put limits are not in the book record"))
    elif adds_put:
        over = pl.get("new_puts_allowed") is False
        rows.append(_row("put limits", CAUTION if over else CLEAR, str(pl.get("detail") or pl.get("status")) if over else "within your short-put limits"))

    # ── group exposure: shares held plus short puts at their delta ──
    if legs is not None and opening:
        members = [lead, *GROUPS[lead].split()] if lead else next(
            (x.get("names") or [] for x in exp.get("segments") or [] if sym in (x.get("names") or [])), [sym])
        label = f"the {lead} group" if lead else f"{sym}'s group" if len(members) > 1 else sym
        held = sum(float(l.get("delta_usd") or 0) for l in legs if str(l.get("symbol")).upper() in members
                   and ((l.get("kind") == "stock" and l["qty"] > 0) or (l.get("kind") == "put" and l["qty"] < 0)))
        for d in done:
            if d.symbol in members and d.shares:
                px = next((float(l["spot"]) for l in legs if str(l.get("symbol")).upper() == d.symbol and l.get("spot")), None)
                held += d.shares * (px or (price if d.symbol == sym and price else 0.0))
        add, how = 0.0, ""
        if trade.shares > 0:
            add = trade.shares * (price or 0)
        elif adds_put:
            ks = sorted(trade.options.items(), key=lambda kv: kv[1])
            n = -ks[0][1]
            if len(ks) == 2:
                add, how = n * 100 * abs(ks[0][0][2] - ks[1][0][2]), " (the spread counted at its width)"
            else:
                add, how = n * 100 * float(s["new_put_delta"]) * (price or 0), f" (the new put counted at an assumed {s['new_put_delta']:.2f} delta)"
        if add or ((trade.shares > 0 or adds_put) and not price):
            if not nav or (not price and not add):
                rows.append(_row("group exposure", UNKNOWN, "no account value or price to measure it with"))
            else:
                p0, p1, cap = 100 * held / nav, 100 * (held + add) / nav, float(s["group_cap_pct"])
                rows.append(_row("group exposure", CAUTION if p1 > cap else CLEAR,
                                 f"takes {label} from {p0:.0f}% to {p1:.0f}% of the account; your line is {cap:.0f}%{how}"))

    # ── the owner's sector cap, on the book's own sector split ──
    seg = next((x for x in exp.get("segments") or [] if sym in (x.get("names") or [])), None)
    if seg and (trade.shares > 0 and after.shares > 0 or adds_put):
        share, cap = float(seg.get("share_of_gross_long_pct") or 0), float(exp.get("cap_pct") or 45)
        rows.append(_row("sector cap", CAUTION if seg.get("over_cap") else CLEAR,
                         f"{str(seg.get('segment')).replace('_', ' ')} is {share:.0f}% of your long exposure at the last close; your cap is {cap:.0f}%"
                         + (", and this adds to it" if seg.get("over_cap") else "")))

    # ── size at the stop ──
    if stop and trade.shares and price:
        risk = abs(price - stop) * abs(trade.shares) * float(s["fx_gbp_per_usd"])
        wrong = (trade.shares > 0) == (stop >= price)
        rows.append(_row("size", CAUTION if wrong or risk > float(s["max_risk_gbp"]) else CLEAR,
                         f"the stop at {stop:g} is on the wrong side of {price:g}" if wrong else
                         f"about £{risk:,.0f} lost at the stop; the proposed cap is £{float(s['max_risk_gbp']):,.0f}"))

    rows.sort(key=lambda r: RANK[r["status"]])
    v = rows[0]["status"]
    first = [r["why"] for r in rows if r["status"] == v]
    since = [d for d in sessions if as_of and as_of < d.isoformat() <= today.isoformat()]
    return {"version": VERSION, "trade": trade.text, "verdict": v,
            "summary": (f"{v}: {trade.text}. " + ("Nothing found against it" if v == CLEAR else "; ".join(first)) + "."),
            "checks": rows,
            "holding_before": _show(before), "holding_after": _show(after),
            "book_as_of": as_of or None, "counted_from_today": [d.text for d in done],
            "book_note": (f"Holdings are from the {as_of} close. " + ("Trades since then are NOT included unless listed in done_today."
                                                                    if since else "")).strip(),
            "price_used": price, "price_source": price_source, "account_value_source": art.get("nav_source"),
            "purpose": (purpose or None) if purpose is not None else None,
            "stop_is_final": v == STOP,
            "not_checked": "whether the trade is a good idea. The daily-structure and purpose rows are the owner's rules of "
                           "December 2026, not tested edges: the tested day-trend, rebound-day and resistance entry rules failed "
                           "on 16 and 17 Dec 2026. Not checked yet: a hedge's size against the exposure it covers, the combined "
                           "payoff with legs already held, the hedge calendar, the position count, the market light",
            "placed_orders": 0}


def _money(x: float) -> str:
    return f"{x:,.2f}"


def _purpose(purpose: str, trade: Trade, sym: str, desk: dict | None, index: dict | None, spread: dict | None, s: dict) -> dict:
    """The purpose row. Hedge = a bought put or put spread, entered on a green day.
    Bet = a desk BUY (shares, bought calls) or a credit spread that passes the spread check."""
    p = str(purpose or "").strip().lower()
    if p not in PURPOSES:
        return _row("purpose", UNKNOWN, "say what the trade is for: purpose=hedge (protection) or purpose=bet. The rules differ, so it is required")
    legs = sorted(trade.options.items(), key=lambda kv: -kv[1])          # bought leg first
    rights = {k[1] for k, _ in legs}
    if p == "hedge":
        long_put = len(legs) == 1 and rights == {"P"} and legs[0][1] > 0
        put_debit = len(legs) == 2 and rights == {"P"} and legs[0][0][2] > legs[1][0][2]
        if not (long_put or put_debit):
            what = ("shares" if trade.shares else "a short call leg" if any(k[1] == "C" and q < 0 for k, q in legs)
                    else "a call" if "C" in rights else "a sold put" if len(legs) == 1 else "a put spread sold for a credit")
            return _row("purpose", STOP, f"a hedge is a bought put or a bought put spread, nothing else; this is {what}. "
                                         f"A short call in a hedge is a second bet")
        if not index or index.get("change_pct") is None:
            return _row("purpose", UNKNOWN, f"hedge: the green-day rule cannot be checked ({(index or {}).get('note') or 'the index move was not read'})")
        chg, name, line = float(index["change_pct"]), index.get("symbol") or "the index", float(s["hedge_index_stop_pct"])
        if chg <= line:
            return _row("purpose", STOP, f"hedge: {name} is {chg:+.1f}% today. No new hedge after a {line:g}% day; price it again on a green close")
        if chg < 0:
            return _row("purpose", CAUTION, f"hedge: {name} is {chg:+.1f}% today. Hedges are bought on green days; this one costs more on a red one")
        return _row("purpose", CLEAR, f"hedge: a bought put structure on a green day ({name} {chg:+.1f}%). Its size against the exposure it covers is not checked")
    # a bet
    credit = len(legs) == 2 and len(rights) == 1 and (legs[0][0][2] < legs[1][0][2] if rights == {"P"} else legs[0][0][2] > legs[1][0][2])
    bullish = trade.shares > 0 or (rights == {"C"} and legs and legs[0][1] > 0 and not credit)
    if credit:
        if not spread or not spread.get("ok"):
            return _row("purpose", UNKNOWN, f"bet: the spread check did not answer ({str((spread or {}).get('error') or 'not run')[:120]}), so it has not passed")
        if spread.get("verdict") == "PASS":
            return _row("purpose", CLEAR, "bet: passes the spread check")
        return _row("purpose", STOP, f"bet: fails the spread check ({'; '.join(spread.get('reasons') or ['no reason given'])[:200]})")
    if bullish:
        dv = (desk or {}).get("verdict")
        if dv == "BUY":
            return _row("purpose", CLEAR, f"bet: {sym} is a desk BUY ({str(desk.get('reason'))[:120]})")
        if dv in ("WAIT", "NO"):
            return _row("purpose", STOP, f"bet: {sym} is not a desk BUY. The desk says {dv}: {str(desk.get('reason'))[:160]}")
        return _row("purpose", UNKNOWN, f"bet: no desk verdict for {sym} ({str((desk or {}).get('error') or (desk or {}).get('reason') or 'not read')[:120]}), so it is not a desk BUY")
    return _row("purpose", CAUTION, "bet: neither the spread check nor the desk verdict covers this structure, so nothing has passed it")


def override_log(log: list | None, out: dict, reason: str, today: date) -> tuple[list, dict]:
    """Add an override of a STOP to the log. Returns (new log, the block shown on the answer).
    Only a STOP can be overridden, and only with a reason."""
    log = [x for x in (log or []) if isinstance(x, dict)]
    month = today.isoformat()[:7]
    reason = " ".join(str(reason or "").split())[:200]
    block: dict = {}
    if reason and out.get("verdict") == STOP:
        log.append({"on": today.isoformat(), "trade": out.get("trade"), "reason": reason,
                    "stops": [r["why"][:160] for r in out.get("checks") or [] if r["status"] == STOP]})
        block["override_logged"] = {"reason": reason, "note": "the verdict stays STOP; the override is on the record"}
    elif reason:
        block["override_not_logged"] = f"the verdict is {out.get('verdict')}, not STOP: there is nothing to override"
    block["overrides_this_month"] = sum(1 for x in log if str(x.get("on", "")).startswith(month))
    return log[-200:], block


def _show(h: Holding) -> dict:
    return {"shares": h.shares, "options": [f"{q:+g} {e} {k:g}{r}" for (e, r, k), q in sorted(h.options.items())]}


def check(trade: str, *, base: str, token: str | None, done_today: str = "", price: float = 0, stop: float = 0,
          purpose: str = "") -> dict:
    """Gather the inputs and run `evaluate`. Reads only. The override log is
    written elsewhere (pre_trade_overrides.py), so this module cannot write."""
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    import requests

    from .events import events_between
    from .momentum_rotation import _sessions
    t = parse(trade)
    done = [parse(x) for x in re.split(r"[;\n]", done_today or "") if x.strip()]
    h = {"Authorization": f"Bearer {token}"} if token else {}
    r = requests.get(f"{base.rstrip('/')}/api/today-setups/live-book-risk/latest", headers=h, timeout=30)
    r.raise_for_status()
    art = r.json().get("artifact") or {}
    cfg = {}
    try:
        k = requests.get(f"{base.rstrip('/')}/api/settings-kv/pre_trade", headers=h, timeout=10)
        v = k.json().get("value") if k.status_code == 200 else None
        cfg = {x: y for x, y in v.items() if x in DEFAULTS} if isinstance(v, dict) else {}
    except Exception:  # noqa: BLE001 — the stated defaults stand
        pass
    px, src = (float(price), "given") if price and price > 0 else (None, "none")
    if px is None:
        from .live_quote import live_prices
        q = live_prices([t.symbol]).get(t.symbol)
        if q:
            px, src = float(q), "Yahoo, latest traded price"
    if px is None:
        leg = next((l for l in (art.get("exposure") or {}).get("legs") or []
                    if str(l.get("symbol")).upper() == t.symbol and l.get("spot")), None)
        if leg:
            px, src = float(leg["spot"]), "the live book's last close"
    today = datetime.now(ZoneInfo("America/New_York")).date()
    ses = list(_sessions(today - timedelta(days=14), today + timedelta(days=14)))
    opens_call = any(k[1] == "C" and q < 0 for k, q in t.options.items())
    bullish = t.shares > 0 or any(k[1] == "C" and q > 0 for k, q in t.options.items())
    desk = None
    if t.shares > 0 or opens_call or bullish:
        try:
            from . import desk_verdict as D
            rows = D.scan(base, token, symbols=[t.symbol], with_record=False).get("rows") or []
            desk = rows[0] if rows else {"error": "the desk verdict returned no row"}
        except Exception as exc:  # noqa: BLE001 — said on the row, never a pass
            desk = {"error": f"{type(exc).__name__}: {str(exc)[:100]}"}
    p = str(purpose or "").strip().lower()
    index = _index_today() if p == "hedge" else None
    spread = None
    legs = sorted(t.options.items(), key=lambda kv: kv[1])              # sold leg first
    if p == "bet" and len(legs) == 2 and legs[0][0][1] == legs[1][0][1]:
        (e, r, k_short), _ = legs[0]
        k_long = legs[1][0][2]
        if (k_short > k_long) == (r == "P"):                             # sold nearer the money: a credit spread
            try:
                from . import spread_check as SC
                spread = SC.check(t.symbol, e, k_short, k_long, right=r, base=base, token=token or "")
            except Exception as exc:  # noqa: BLE001
                spread = {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:100]}"}
    out = evaluate(t, art=art, done=done, today=today, sessions=ses, price=px, price_source=src, stop=stop or None, cfg=cfg,
                   purpose=purpose or "", desk=desk, index=index, spread=spread,
                   events_for=lambda sym, end: events_between(sym, today, end, api_base=base, include_market=False).to_dict(),
                   events_back=lambda sym, start: events_between(sym, start, today, api_base=base, include_market=False).to_dict())
    out["today"] = today.isoformat()
    return out


def _index_today(symbol: str = "SPY") -> dict:
    """Today's move of the index against the close before today. change_pct None
    = not read, or the US session has not opened (there is no move to judge yet)."""
    from datetime import datetime, time as _time
    from zoneinfo import ZoneInfo
    now = datetime.now(ZoneInfo("America/New_York"))
    if now.weekday() >= 5 or now.time() < _time(9, 30):
        return {"symbol": symbol, "change_pct": None, "note": "the US session has not opened today, so there is no index move to judge"}
    try:
        from .daily_bars import load_bars
        from .live_quote import live_prices
        df = load_bars(symbol, "1d", lookback_days=10, fetched_by="pre-trade")
        prior = [float(c) for i, c in zip(df.index, df["close"]) if str(i)[:10] < now.date().isoformat() and c == c] \
            if df is not None and len(df) else []
        last = live_prices([symbol]).get(symbol)
        if not prior or not last:
            return {"symbol": symbol, "change_pct": None, "note": f"no {symbol} price or prior close"}
        return {"symbol": symbol, "change_pct": round((float(last) / prior[-1] - 1) * 100, 2), "against_close": prior[-1]}
    except Exception as exc:  # noqa: BLE001
        return {"symbol": symbol, "change_pct": None, "note": f"{type(exc).__name__}: {str(exc)[:80]}"}
