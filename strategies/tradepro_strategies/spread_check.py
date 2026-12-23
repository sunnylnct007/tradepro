"""Spread check (spec SPEC_REGIME_PLAYBOOK_AND_BACKTEST_TOOLS, T4 — 2 Dec 2026).

One question, asked before ANY credit spread is proposed to the owner: does
THIS credit beat what THIS distance has cost on THIS symbol before?

Owner rule (2 Dec 2026): no coin-flip trades. A replay of a real put spread
showed it barely positive over history — a coin flip dressed as income — and
call spreads "win ~70% whatever the timing", so the win rate decides nothing;
credit versus width does.

What it does
  live      the two legs from the IBKR chain route: mid and natural credit,
            credit as a share of width, short-leg delta
  history   every past session in the golden bar store replayed at the SAME
            distance from spot (as a % of spot) and the SAME number of
            sessions to expiry: how often the short strike finished in the
            money, was touched, and the spread lost its full width — and the
            AVERAGE LOSS as a share of width, which is the credit needed just
            to break even
  verdict   the owner's rule of 4 Dec 2026, "the trade makes money on
            average" (replaces the fixed 30%-of-width bar). PASS only if ALL:
              1. expectancy: live mid credit ≥ `expectancy_multiple` (1.5) ×
                 the break-even credit (average historical loss as a share
                 of width), over the full record AND in each half;
              2. worth the ticket: credit ≥ `min_credit_share` (10%) of
                 width AND ≥ `min_credit_usd` ($1.00) a share;
              3. max loss per spread ≤ `max_loss_gbp` (£3,000).
            The numbers live in settings-kv `spread_rule` (owner input
            `spread_rule` over MCP). Anything else is FAIL, with reasons.
            No entry-day condition: the red-day timing rule was tested and
            dropped (RED_GREEN_TIMING_V1; owner ruling 11 Dec 2026). Shown,
            not graded: the one-semis-spread limit, which the income scan's
            book checks enforce.

Honest limits, stated on every reply:
  * bars only — no option prices before today; early exits (take-profit,
    stop) are not modelled, so this is hold-to-expiry
  * windows start every session, so they overlap: n_independent ≈ n / DTE
  * the store's depth is what it is (IBKR's 1000-bar cap → ~4 years for some
    names); the date range used is returned
  * TradePro places nothing.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Callable

import numpy as np

#: the owner's rule, 4 Dec 2026 ("the trade makes money on average").
#: Overridden key-by-key from settings-kv `spread_rule`.
RULE_DEFAULTS: dict[str, float] = {
    "expectancy_multiple": 1.5,   # live credit ≥ 1.5 × the historical break-even credit
    "min_credit_share": 0.10,     # credit ≥ 10% of width ...
    "min_credit_usd": 1.00,       # ... and ≥ $1.00 a share
    "max_loss_gbp": 3000.0,       # per spread
}
TIMING_NOTE = ("no entry-day condition: the red-day rule was tested and dropped (RED_GREEN_TIMING_V1, "
               "10 Dec 2026: cost after a red close 11.31% of width against 11.33% on any day), so the "
               "price rule alone decides (owner ruling, 11 Dec 2026)")


def rule_from_kv(kv: dict | None) -> tuple[dict[str, float], str]:
    """The rule in force: defaults overridden by settings-kv `spread_rule`."""
    r = dict(RULE_DEFAULTS)
    src = "defaults (owner rule 4 Dec 2026)"
    if isinstance(kv, dict) and kv:
        for k in RULE_DEFAULTS:
            if kv.get(k) is not None:
                r[k] = float(kv[k])
        src = "settings-kv spread_rule" + (f" (set {kv.get('as_of')})" if kv.get("as_of") else "")
    return r, src


def sessions_between(today: date, expiry: date) -> int:
    """US weekday sessions from today (exclusive) to expiry (inclusive).
    Holidays are not removed — at most a session or two over a quarter."""
    one = np.timedelta64(1, "D")
    return max(1, int(np.busday_count(np.datetime64(today) + one, np.datetime64(expiry) + one)))


def history_odds(close: np.ndarray, high: np.ndarray, low: np.ndarray, *, right: str,
                 short_dist: float, long_dist: float, sessions: int) -> dict[str, Any]:
    """Replay a spread at fixed % distances from spot over every start session.

    right='P': short strike = S·(1 − short_dist), long = S·(1 − long_dist),
    loses when price falls. right='C': strikes above spot, loses when it rises.
    Loss is in units of WIDTH (0 = expired worthless, 1 = full width)."""
    n = len(close) - sessions
    if n <= 0:
        return {"n": 0}
    s0 = close[:n]
    end = close[sessions:sessions + n]
    if right == "P":
        ks, kl = s0 * (1 - short_dist), s0 * (1 - long_dist)
        width = ks - kl
        # lowest low in (start, expiry]
        win = np.lib.stride_tricks.sliding_window_view(low[1:], sessions)[:n]
        touched = win.min(axis=1) <= ks
        itm = end < ks
        loss = np.clip((ks - end) / width, 0.0, 1.0)
    else:
        ks, kl = s0 * (1 + short_dist), s0 * (1 + long_dist)
        width = kl - ks
        win = np.lib.stride_tricks.sliding_window_view(high[1:], sessions)[:n]
        touched = win.max(axis=1) >= ks
        itm = end > ks
        loss = np.clip((end - ks) / width, 0.0, 1.0)
    return {
        "n": int(n),
        "n_independent": int(max(1, n // sessions)),
        "p_short_finished_itm": round(float(itm.mean()), 3),
        "p_short_touched": round(float(touched.mean()), 3),
        "p_full_loss": round(float((loss >= 1.0).mean()), 3),
        "avg_loss_share_of_width": round(float(loss.mean()), 4),
        "_loss": loss,
    }


def verdict(credit_to_width: float | None, full: dict, halves: list[dict], *, width: float | None = None,
            rule: dict | None = None, fx_gbp_per_usd: float | None = None) -> tuple[str, list[str]]:
    """The owner's rule (see the module docstring). Every failed part is named
    with its numbers; a part that cannot be computed is a FAIL, never a pass."""
    rule = rule or RULE_DEFAULTS
    why: list[str] = []
    if credit_to_width is None:
        return "FAIL", ["no live credit — the legs are not quoted"]
    m = float(rule["expectancy_multiple"])
    # 1. expectancy, full record and each half
    if not full.get("n"):
        why.append("no history long enough for this DTE — expectancy cannot be computed")
    else:
        parts = [("full record", full)] + [(f"half {i} ({h.get('from')}→{h.get('to')})", h)
                                           for i, h in enumerate(halves, 1)]
        for name, h in parts:
            if not h.get("n"):
                why.append(f"{name}: too short for this DTE — expectancy cannot be computed")
                continue
            be = float(h["avg_loss_share_of_width"])
            if credit_to_width + 1e-9 < m * be:   # 1.5 × 0.20 is 0.30000000000000004
                why.append(f"{name}: credit {credit_to_width:.1%} of width < {m:g} × break-even {be:.1%} "
                           f"= {m * be:.1%} — does not make money on average by the owner's margin")
    # 2. worth the ticket
    if credit_to_width < float(rule["min_credit_share"]):
        why.append(f"credit {credit_to_width:.1%} of width < {float(rule['min_credit_share']):.0%} — not worth the ticket")
    if width:
        credit = credit_to_width * width
        if credit < float(rule["min_credit_usd"]):
            why.append(f"credit ${credit:.2f} a share < ${float(rule['min_credit_usd']):.2f} — not worth the ticket")
        # 3. max loss per spread
        if fx_gbp_per_usd:
            loss_gbp = (width - credit) * 100 * fx_gbp_per_usd
            if loss_gbp > float(rule["max_loss_gbp"]):
                why.append(f"max loss £{loss_gbp:,.0f} per spread > £{float(rule['max_loss_gbp']):,.0f}")
        else:
            why.append("no GBP/USD rate — the £ max-loss limit cannot be checked")
    else:
        why.append("no width — the $ and £ limits cannot be checked")
    return ("PASS" if not why else "FAIL"), why


SIMILAR_VOL_BAND = 0.25      # past start days with HV30 within ±25% of today's
HV_WINDOW = 30


def similar_vol_breakeven(c: np.ndarray, loss: np.ndarray, *, band: float = SIMILAR_VOL_BAND,
                          window: int = HV_WINDOW, min_days: int = 50) -> dict[str, Any]:
    """Break-even from past start days whose realised vol was like today's.

    The plain break-even averages every day of the record, most of them calm.
    When vol is high today the strikes sit farther away in % terms, and calm
    days rarely reach them, so the plain figure understates today's risk. This
    restricts the same replay to days with HV30 within ±`band` of today's.
    `loss[i]` is the replay's loss for a start on day i (history_odds `_loss`)."""
    lr = np.diff(np.log(c))
    if len(lr) < window + 10 or not len(loss):
        return {"n": 0, "note": "not enough history for a vol match"}
    hv = np.full(len(c), np.nan)
    cs = np.convolve(lr, np.ones(window), "valid") / window
    cs2 = np.convolve(lr ** 2, np.ones(window), "valid") / window
    hv[window:] = np.sqrt(np.maximum(cs2 - cs ** 2, 0) * window / (window - 1)) * np.sqrt(252)
    now = hv[-1]
    starts = hv[:len(loss)]
    ok = np.isfinite(starts)
    m = ok & (starts >= now * (1 - band)) & (starts <= now * (1 + band))
    out = {"hv30_now": round(float(now), 3),
           "hv30_now_vs_median": round(float(now / np.nanmedian(starts)), 2) if ok.any() else None,
           "band": f"±{int(band * 100)}% of today's HV30", "n": int(m.sum())}
    if m.sum() < min_days:
        out["note"] = f"only {int(m.sum())} past days with similar vol; no figure"
        return out
    out["avg_loss_share_of_width"] = round(float(loss[m].mean()), 4)
    # matching days come in clusters (a vol spike lasts weeks): count the episodes
    idx = np.flatnonzero(m)
    out["episodes"] = int(1 + (np.diff(idx) > window).sum()) if len(idx) else 0
    return out


LIVE_SPOT_SANITY = 0.25
LIVE_SPOT_FIELDS = {"last": "IBKR last trade, read with this check", "mark": "IBKR mark, read with this check"}


def pick_spot(settled: float, settled_as_of: str, live: tuple[float, str] | None) -> tuple[float, str, bool]:
    """The price distances are measured from: a live trade or mark if IBKR
    served one, otherwise the settled close, named as such. IBKR's
    `prior_close` field is not live and is never used in place of the store's
    own close."""
    if live and live[0] and float(live[0]) > 0 and live[1] in LIVE_SPOT_FIELDS:
        return float(live[0]), LIVE_SPOT_FIELDS[live[1]], True
    return settled, f"stored close of {settled_as_of} (no live price served)", False


def check(sym: str, expiry: str, short_strike: float, long_strike: float, *, right: str = "P",
          base: str, token: str, today: date | None = None,
          bars=None, legs: list[dict] | None = None, events: dict | None = None,
          rule_kv: dict | None = None, fx: tuple[float, str] | None = None,
          live_spot: tuple[float, str] | None = None, session: str | None = None) -> dict[str, Any]:
    """The spread check. `bars`, `legs`, `events`, `rule_kv`, `fx`, `live_spot`,
    `session` are injectable for tests.

    Distances are measured from the LIVE price when IBKR served a trade or a
    mark with the chain; the history replay itself stays on settled bars
    (10 Dec 2026: QQQ's distances were priced off the 653.69 close with the
    tape at about 634, so a strike read as 3% further away than it was)."""
    from . import income_spreads as I
    today = today or date.today()
    sym, right = sym.upper(), (right or "P").upper()
    out: dict[str, Any] = {"symbol": sym, "expiry": expiry, "right": right,
                           "short_strike": short_strike, "long_strike": long_strike, "placed_orders": 0}
    width = abs(float(short_strike) - float(long_strike))
    if right not in ("P", "C") or width <= 0:
        return {**out, "ok": False, "error": "right must be P or C and the strikes must differ"}
    if (right == "P" and long_strike >= short_strike) or (right == "C" and long_strike <= short_strike):
        return {**out, "ok": False, "error": "a CREDIT spread buys the farther strike: put long < short, call long > short"}
    out["width"] = width

    # ── history from the golden store ──
    if bars is None:
        from .daily_bars import load_bars
        bars = load_bars(sym, "1d", lookback_days=365 * 12, fetched_by="spread_check")
    if bars is None or len(bars) < 80:
        return {**out, "ok": False, "error": "no settled daily bars held for this symbol"}
    c = bars["close"].to_numpy(float)
    h, l = bars["high"].to_numpy(float), bars["low"].to_numpy(float)
    settled, settled_as_of = float(c[-1]), str(bars.index[-1])[:10]
    # the live legs come first: the same call carries the stock's live price
    if legs is None:
        legs, note, got = _chain(base, token, sym, expiry, right,
                                 strikes=(float(short_strike), float(long_strike)), ref=settled)
        live_spot = live_spot or got
    else:
        note = "injected"
    if session is None:
        try:
            from datetime import datetime as _dt, timezone as _tz
            session = I.us_session_state(_dt.now(_tz.utc))["state"]
        except Exception:  # noqa: BLE001 — no session read: say nothing rather than guess
            session = None
    if str(note).startswith("YAHOO") and session == "open":
        # Fix E: a delayed quote used while the market is open is said beside the verdict.
        out["quotes_delayed"] = True
        out["quotes_delayed_note"] = "Yahoo delayed quotes were used while the US session is open: " + str(note)[:200]
    spot, spot_source, spot_live = pick_spot(settled, settled_as_of, live_spot)
    out.update(spot_source=spot_source, spot_is_live=spot_live,
               settled_close=round(settled, 2), settled_close_as_of=settled_as_of)
    if spot_live:
        out["moved_since_settled_close_pct"] = round((spot / settled - 1) * 100, 2)
        if abs(spot / settled - 1) > LIVE_SPOT_SANITY:
            out.setdefault("warnings", []).append(
                f"the live price {spot:.2f} is {abs(spot / settled - 1) * 100:.0f}% from the {settled_as_of} "
                f"close {settled:.2f} — check for a split or a wrong contract before trusting the distances")
    elif session in ("open", "after_close") and settled_as_of < today.isoformat():
        out.setdefault("warnings", []).append(
            f"NO LIVE PRICE for {sym}: distances and break-evens below use the {settled_as_of} close "
            f"{settled:.2f}, and the market has traded since. Read the tape before acting on them")
    sess = sessions_between(today, date.fromisoformat(expiry))
    sd = (spot - short_strike) / spot if right == "P" else (short_strike - spot) / spot
    ld = (spot - long_strike) / spot if right == "P" else (long_strike - spot) / spot
    out.update(spot=round(spot, 2), spot_as_of=("now" if spot_live else settled_as_of), sessions_to_expiry=sess,
               short_distance_pct=round(sd * 100, 2), long_distance_pct=round(ld * 100, 2))
    if sd <= 0:
        out.setdefault("warnings", []).append("the short strike is AT or IN the money")
    full = history_odds(c, h, l, right=right, short_dist=sd, long_dist=ld, sessions=sess)
    similar = similar_vol_breakeven(c, full.get("_loss", np.array([])))
    mid = len(c) // 2
    halves = []
    for a, b in ((0, mid), (mid, len(c))):
        hh = history_odds(c[a:b], h[a:b], l[a:b], right=right, short_dist=sd, long_dist=ld, sessions=sess)
        hh.pop("_loss", None)
        hh.update({"from": str(bars.index[a])[:10], "to": str(bars.index[b - 1])[:10]})
        halves.append(hh)
    full.pop("_loss", None)
    full.update({"from": str(bars.index[0])[:10], "to": str(bars.index[-1])[:10]})
    out["history"] = {"full": full, "halves": halves,
                      "breakeven_credit_share_of_width": full.get("avg_loss_share_of_width"),
                      "similar_vol": similar}

    # ── live legs (fetched above, with the live price) ──
    by_k = {float(x["strike"]): x for x in legs if x.get("strike") is not None}
    sh, lg = by_k.get(float(short_strike)), by_k.get(float(long_strike))
    ctw = None
    if sh and lg and None not in (sh.get("bid"), sh.get("ask"), lg.get("bid"), lg.get("ask")):
        mid_credit = (sh["bid"] + sh["ask"]) / 2 - (lg["bid"] + lg["ask"]) / 2
        natural = sh["bid"] - lg["ask"]
        ctw = mid_credit / width
        out["live"] = {"mid_credit": round(mid_credit, 2), "natural_credit": round(natural, 2),
                       "credit_share_of_width": round(ctw, 3), "short_delta": sh.get("delta"),
                       "breakeven_at_expiry": round(short_strike - mid_credit if right == "P"
                                                    else short_strike + mid_credit, 2),
                       "max_loss_per_spread": round((width - mid_credit) * 100, 2),
                       "short_leg": {"strike": float(short_strike), "bid": sh["bid"], "ask": sh["ask"]},
                       "long_leg": {"strike": float(long_strike), "bid": lg["bid"], "ask": lg["ask"]},
                       "source": note}
        if full.get("n"):
            e = ctw - full["avg_loss_share_of_width"]
            out["history"]["expectancy_per_spread_usd_at_mid"] = round(e * width * 100, 2)
    else:
        out["live"] = {"error": f"legs not quoted for {expiry} ({note})"}

    # ── events inside the life (OWNER BASICS 3: name every one) ──
    out["events"] = events if events is not None else I.events_in_life(base, sym, expiry)

    if rule_kv is None:
        try:
            raw = I._kv_get(base, token, "spread_rule") or {}
            raw = raw.get("value", raw) if isinstance(raw, dict) else raw
            import json as _json
            rule_kv = _json.loads(raw) if isinstance(raw, str) else (raw or {})
        except Exception:  # noqa: BLE001 — unreadable kv: the defaults, and the reply says so
            rule_kv = {}
    rule, rule_src = rule_from_kv(rule_kv)
    if fx is None:
        try:
            fx = I._fx_gbp_per_usd(base, token, I.settings(base, token))
        except Exception:  # noqa: BLE001
            fx = (float(I.DEFAULTS["fx_gbp_per_usd_fallback"]), "fallback constant")
    v, why = verdict(ctw, full, halves, width=width, rule=rule, fx_gbp_per_usd=fx[0])
    be = full.get("avg_loss_share_of_width")
    out["rule"] = {**rule, "source": rule_src, "fx_gbp_per_usd": fx[0], "fx_source": fx[1],
                   "required_credit_share": (round(float(rule["expectancy_multiple"]) * max(
                       [float(h["avg_loss_share_of_width"]) for h in [full, *halves] if h.get("n")] or [0.0]), 4)
                       if be is not None else None),
                   "timing": TIMING_NOTE}
    out["cross_checks"] = cross_checks(out.get("live") or {}, width, full, similar,
                                       float(rule["expectancy_multiple"]), v, session=session)
    out.update(ok=True, verdict=v, reasons=why,
               limits=["bars only: hold-to-expiry, no early exit modelled",
                       f"windows overlap: ~{full.get('n_independent', 0)} independent of {full.get('n', 0)}",
                       f"history {full.get('from')} → {full.get('to')} (the store's depth)"])
    return out


def cross_checks(live: dict, width: float, full: dict, similar: dict, multiple: float,
                 verdict_: str, session: str | None = None) -> dict[str, Any]:
    """Two harder views next to the verdict (owner, 4 Dec 2026). They do NOT
    change PASS/FAIL: the mid credit against the plain break-even is the rule.
    natural = sell the bid, buy the ask; similar_vol = break-even from past days
    with today's level of realised vol."""
    be = full.get("avg_loss_share_of_width")
    be_v = similar.get("avg_loss_share_of_width")
    mid = live.get("credit_share_of_width")
    nat = (live["natural_credit"] / width) if live.get("natural_credit") is not None and width else None

    def ratio(cr, b):
        return round(cr / b, 2) if cr is not None and b else None

    views = {"mid_vs_breakeven": ratio(mid, be), "natural_vs_breakeven": ratio(nat, be),
             "mid_vs_similar_vol_breakeven": ratio(mid, be_v),
             "natural_vs_similar_vol_breakeven": ratio(nat, be_v),
             "natural_credit_share_of_width": round(nat, 3) if nat is not None else None,
             "required_multiple": multiple}
    gaps = []
    if verdict_ == "PASS":
        for k, label in (("natural_vs_breakeven", "at the natural price (bid/ask)"),
                         ("mid_vs_similar_vol_breakeven", "against similar-vol days"),
                         ("natural_vs_similar_vol_breakeven", "at natural against similar-vol days")):
            r = views[k]
            if r is not None and r < multiple:
                gaps.append(f"PASS at mid, but only {r}× break-even {label} (needs {multiple}×)")
    if session and session != "open":
        gaps = [g for g in gaps if "natural" not in g]
        views["natural_note"] = (f"US market {session.replace('_', ' ')}: bid/ask widen outside the "
                                 "session, so the natural price is not a fill price — re-run in the session")
    if be_v is not None and similar.get("episodes", 99) < 10:
        views["similar_vol_note"] = (f"{similar.get('n')} matching days but only {similar.get('episodes')} "
                                     "separate episodes — a thin comparison")
    views["gaps"] = sorted(set(gaps))
    unchecked = [n for n, flag in (("the natural price (market shut)", "natural_note" in views),
                                   (f"similar-vol days ({similar.get('note') or 'not computed'})",
                                    be_v is None)) if flag]
    views["read"] = (("clears the margin on the views checked; NOT checked: " + ", ".join(unchecked))
                     if verdict_ == "PASS" and not gaps and unchecked else
                     "all views clear the margin" if verdict_ == "PASS" and not gaps else
                     "the margin depends on a mid fill or a calm-years average — see gaps" if gaps else
                     "verdict is FAIL; views shown for reference")
    return views


WINDOW_PAD = 0.02   # the strike window asked of IBKR: the two strikes, 2% of the price either side
RETRY_PAD = 0.05    # the second ask: spread_recheck's wider window, measured from the live price
RETRY_WAIT_S = 3.0  # a listed strike with no quote yet is a cold read: ask once more
MOVED = 0.005       # the live price is this far from the last close: the first window was off-centre


def _chain(base: str, token: str, sym: str, expiry: str, right: str,
           strikes: tuple[float, ...] = (), ref: float | None = None
           ) -> tuple[list[dict], str, tuple[float, str] | None]:
    """Live legs for one expiry and side, through the API's IBKR chain route
    (the income engine's reader, generalised to calls).

    `strikes` and `ref` (the last close) ask IBKR for the window that HOLDS the
    spread. Without them the route returns the strikes nearest the price, and a
    spread 8% out of the money came back "legs not quoted" in a healthy session
    (12 Dec 2026: QQQ returned 625–660 for a 560/550 spread)."""
    import time

    import requests
    h = {"Authorization": f"Bearer {token}"} if token else {}
    d = date.fromisoformat(expiry)

    def ask(measure_from: float | None, pad: float):
        params = {"month": d.strftime("%b%y").upper(), "right": right, "maxStrikes": 40,
                  "expiry": d.strftime("%Y%m%d")}
        if strikes and measure_from and measure_from > 0:
            params.update(minPct=round(min(strikes) / measure_from - 1 - pad, 4),
                          maxPct=round(max(strikes) / measure_from - 1 + pad, 4))
        r = requests.get(f"{base.rstrip('/')}/api/ibkr/chain/{sym}", params=params, headers=h, timeout=120)
        j = r.json() if r.status_code == 200 else {}
        live = (float(j["spot"]), str(j["spotSource"])) if j.get("spot") and j.get("spotSource") else None
        legs = [{"strike": x.get("strike"), "bid": x.get("bid"), "ask": x.get("ask"), "delta": x.get("delta")}
                for x in (j.get("legs") or [])]
        quoted = [x for x in legs if x["bid"] is not None and x["ask"] is not None]
        return j, live, legs, quoted, {float(x["strike"]) for x in quoted if x.get("strike") is not None}
    try:
        j, live, legs, quoted, have = ask(ref, WINDOW_PAD)
        missing = [float(k) for k in strikes if float(k) not in have]
        if missing and not j.get("error"):
            # Fix E (owner spec, 22 Dec 2026): "IBKR quoted 5 legs but not strike(s) 490" on five names
            # in one session. The route measures the window from ITS live price; ours came from the
            # last close, and the stocks had moved 5% to 9%. A strike that is listed with no quote
            # yet is a cold read. Either way, ask once more, as spread_recheck does.
            listed = {float(x["strike"]) for x in legs if x.get("strike") is not None}
            moved = bool(live and ref and abs(live[0] / ref - 1) > MOVED)
            if moved or any(k in listed for k in missing):
                if not moved:
                    time.sleep(RETRY_WAIT_S)
                j2, live2, legs2, quoted2, have2 = ask(live[0] if live else ref, RETRY_PAD)
                if len([k for k in strikes if float(k) not in have2]) < len(missing):
                    j, live, legs, quoted, have = j2, live2 or live, legs2, quoted2, have2
    except Exception as exc:  # noqa: BLE001
        return [], str(exc)[:120], None
    if quoted and all(float(k) in have for k in strikes):
        return quoted, (str(j.get("error") or "") or "live"), live
    reason = str(j.get("error") or "") or (
        f"IBKR quoted {len(quoted)} legs but not strike(s) "
        f"{', '.join(f'{k:g}' for k in strikes if float(k) not in have)}" if quoted
        else "cold quotes — market closed or cache cold")
    # IBKR served nothing for this expiry (11 Dec 2026: the session was dark for
    # most of a trading day and every check came back unpriced). Yahoo's delayed
    # chain for the SAME expiry is the fallback, and the source line says so.
    y = _yahoo_legs(sym, d, right)
    if y:
        return y, f"YAHOO fallback, delayed quotes (IBKR: {reason[:160]})", live
    return quoted, reason, live


def _yahoo_legs(sym: str, expiry: date, right: str, fetch: Callable | None = None) -> list[dict]:
    """Two-sided Yahoo legs for exactly `expiry`, or nothing. Yahoo serves the
    expiry nearest a target, so a different one is refused, never substituted."""
    if fetch is None:
        from .cli.option_chain_capture import capture_symbol as fetch
    try:
        rows, _ = fetch(sym, target_dte=max((expiry - date.today()).days, 1), rights=right)
    except Exception:  # noqa: BLE001 — a failed fallback is no fallback
        return []
    out = []
    for x in rows or []:
        b, a = x.get("bid"), x.get("ask")
        if str(x.get("expiry"))[:10] != expiry.isoformat() or x.get("right") != right:
            continue
        if b is None or a is None or b != b or a != a or a <= 0 or a < b:
            continue
        out.append({"strike": x.get("strike"), "bid": float(b), "ask": float(a), "delta": x.get("delta")})
    return out
