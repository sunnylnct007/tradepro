"""Spread candidates — the owner's price rule run across every captured chain.

5 Dec 2026. The income scan (INCOME_PUT_SPREADS_V1) published an empty list for
days while the owner's agent found passing spreads by hand with `spread_check`.
Two rule sets: the scan gates on trend, a strike below the 30-day low and a
delta band; `spread_check` asks only whether the credit beats what the distance
has cost (owner rule, 4 Dec 2026). This runs the SECOND rule over every name
whose option chain was captured, and lists each name's best passing put spread.

  * PASS/FAIL is `spread_check.verdict`, unchanged, and the numbers are the same
    replay (`history_odds`).
  * Everything else — trend, earnings inside the life, a name already held,
    Yahoo-sourced quotes, thin similar-vol history — is a WARNING on the row.
    The owner judges; the list is never empty for a reason the row hides.
  * Quotes are the nightly capture (option_quote_daily), so the list exists
    with the market shut. Every row names its quote source and capture date;
    a chain older than the last settled session is not used.

Places nothing. Not a tested strategy: a screen of an owner rule.
"""
from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from typing import Any

import numpy as np

from . import atr_reach as AR
from . import spread_check as SC

STRATEGY = "spread_candidates"
ARTIFACT_UNIVERSE = "spread_candidates"
INDEX_SYMBOL = "SPY"                   # the index the daily-move reading is set against
MIN_DTE, MAX_DTE = 14, 60
MIN_DIST, MAX_DIST = 0.03, 0.25        # short strike 3%–25% below the close
MAX_LONGS = 4                          # long leg: one of the next 4 quoted strikes down
BE_FLOOR = 0.02                        # a break-even under 2% of width is treated as 2% when ranking
ALT_KEEP = 3
SIMILAR_KEYS = ("avg_loss_share_of_width", "n", "episodes", "hv30_now_vs_median", "note")
DEFAULT_BUDGET_GBP = 1500.0            # owner, 5 Dec 2026: size to this, not to the rule's ceiling
MIN_NATURAL_SHARE = 0.5                # owner, 5 Dec 2026: bid/ask credit under half the mid = not a quote to act on
MIN_OPEN_INTEREST = 100                # owner, 5 Dec 2026: short strike thinner than this is not shown
CHOICE_KEEP = 8                        # smaller-risk pairs kept per name
RANKING = ("credit ÷ break-even: the credit as a share of width over the average historical loss at that distance "
           "(the worst of the full record and each half)")


def _two_sided(q: dict) -> bool:
    b, a = q.get("bid"), q.get("ask")
    return b is not None and a is not None and float(b) > 0 and float(a) >= float(b)


def latest_put_chains(quotes: list[dict], right: str = "P") -> tuple[str | None, dict[str, dict[float, dict]]]:
    """(latest session, {expiry: {strike: quote}}) for two-sided puts (or calls,
    right="C"). An IBKR row replaces a Yahoo row for the same strike.

    The session comes from when each row was captured, not from its stored
    date: on 15 Dec 2026 the list showed three names as "15 Dec close" whose
    quotes were Monday's, filed a day late. Rows read mid-session are ignored."""
    from .cli.option_chain_capture import as_closing_quotes
    quotes = as_closing_quotes(quotes)
    days = [str(q.get("capture_date"))[:10] for q in quotes if q.get("capture_date")]
    if not days:
        return None, {}
    last = max(days)
    out: dict[str, dict[float, dict]] = {}
    for q in quotes:
        if str(q.get("capture_date"))[:10] != last or str(q.get("right")).upper() != right or not _two_sided(q):
            continue
        e, k = str(q.get("expiry"))[:10], float(q["strike"])
        cur = out.setdefault(e, {}).get(k)
        if cur is None or (str(q.get("source") or "").startswith("g3") and not str(cur.get("source") or "").startswith("g3")):
            out[e][k] = q
    return last, out


def implied_chance_of_profit(spot: float, breakeven: float, dte: int, iv: float | None, right: str) -> float | None:
    """The market's own estimate that the spread ends in profit: the lognormal
    chance, at the short strike's implied volatility and zero drift, that the
    close at expiry is on the right side of the break-even price (above it for
    a put spread, below it for a call spread). What option tools call POP.
    None when the stored implied volatility is missing or not believable."""
    if iv is None or not 0.03 < float(iv) < 5 or dte <= 0 or min(spot, breakeven) <= 0:
        return None
    sd = float(iv) * math.sqrt(dte / 365.0)
    d2 = (math.log(spot / breakeven) - 0.5 * sd * sd) / sd
    above = 0.5 * (1.0 + math.erf(d2 / math.sqrt(2.0)))
    return round(above if right == "P" else 1.0 - above, 4)


def _margin(ctw: float, parts: list[float]) -> float:
    return min(ctw / max(b, BE_FLOOR) for b in parts)


def best_spreads(c: np.ndarray, h: np.ndarray, l: np.ndarray, index, chains: dict[str, dict[float, dict]],
                 as_of: date, rule: dict, fx: float, right: str = "P") -> tuple[list[dict], dict | None, dict[str, int]]:
    """Every passing credit spread on one side, best first, and the nearest miss
    when none pass. right="P": short put below the close, long put lower.
    right="C": short call above the close, long call higher."""
    sign = 1.0 if right == "P" else -1.0
    spot = float(c[-1])
    mid_i = len(c) // 2
    passing: list[dict] = []
    near: dict | None = None
    skipped = {"no_credit_at_bid_ask": 0, "credit_at_bid_ask_under_half_mid": 0, "open_interest_under_min": 0}
    for expiry, legs in chains.items():
        dte = (date.fromisoformat(expiry) - as_of).days
        if not MIN_DTE <= dte <= MAX_DTE:
            continue
        sess = SC.sessions_between(as_of, date.fromisoformat(expiry))
        strikes = sorted(legs)
        for ks in strikes:
            sd = sign * (spot - ks) / spot
            if not MIN_DIST <= sd <= MAX_DIST:
                continue
            further = [k for k in strikes if k < ks][-MAX_LONGS:] if right == "P" else [k for k in strikes if k > ks][:MAX_LONGS]
            for kl in further:
                width = abs(ks - kl)
                sh, lg = legs[ks], legs[kl]
                mid = (float(sh["bid"]) + float(sh["ask"])) / 2 - (float(lg["bid"]) + float(lg["ask"])) / 2
                if mid <= 0 or mid >= width:
                    continue
                # A CREDIT NOBODY CAN GET IS NOT A CREDIT. On far strikes the
                # stored bid/ask is so wide that the mid of two legs is noise
                # (a $5-wide spread "worth" 1.20 at mid and −6.60 at the bid/ask).
                # A pair counts only if selling the bid and buying the ask still
                # pays something.
                if float(sh["bid"]) - float(lg["ask"]) <= 0:
                    skipped["no_credit_at_bid_ask"] += 1
                    continue
                # BLOCKS, not warnings (owner, 5 Dec 2026). A served open interest
                # under the minimum blocks; one that was NOT served carries no
                # information and is a warning on the row instead.
                if float(sh["bid"]) - float(lg["ask"]) < MIN_NATURAL_SHARE * mid:
                    skipped["credit_at_bid_ask_under_half_mid"] += 1
                    continue
                oi = sh.get("open_interest")
                if oi is not None and float(oi) < MIN_OPEN_INTEREST:
                    skipped["open_interest_under_min"] += 1
                    continue
                ctw = mid / width
                ld = sign * (spot - kl) / spot
                full = SC.history_odds(c, h, l, right=right, short_dist=sd, long_dist=ld, sessions=sess)
                if not full.get("n"):
                    continue
                loss = full.pop("_loss")
                halves = []
                for a, b in ((0, mid_i), (mid_i, len(c))):
                    hh = SC.history_odds(c[a:b], h[a:b], l[a:b], right=right, short_dist=sd, long_dist=ld, sessions=sess)
                    hh.pop("_loss", None)
                    hh.update({"from": str(index[a])[:10], "to": str(index[b - 1])[:10]})
                    halves.append(hh)
                v, why = SC.verdict(ctw, full, halves, width=width, rule=rule, fx_gbp_per_usd=fx)
                bes = [float(x["avg_loss_share_of_width"]) for x in [full, *halves] if x.get("n")]
                row = {"side": right, "expiry": expiry, "dte": dte, "sessions_to_expiry": sess,
                       "short_strike": ks, "long_strike": kl, "width": round(width, 2),
                       "short_distance_pct": round(sd * 100, 1),
                       "credit_mid": round(mid, 2),
                       "credit_natural": round(float(sh["bid"]) - float(lg["ask"]), 2),
                       "credit_share_of_width": round(ctw, 3),
                       "breakeven_share_of_width": full["avg_loss_share_of_width"],
                       "required_share_of_width": round(float(rule["expectancy_multiple"]) * max(bes), 4),
                       "margin_over_breakeven": round(_margin(ctw, bes), 2),
                       "p_short_finished_itm": full["p_short_finished_itm"], "p_full_loss": full["p_full_loss"],
                       "n_independent": full["n_independent"],
                       "halves_breakeven": [x.get("avg_loss_share_of_width") for x in halves],
                       "max_loss_usd": round((width - mid) * 100, 0),
                       "max_loss_gbp": round((width - mid) * 100 * fx, 0),
                       "short_delta": sh.get("delta"), "short_open_interest": sh.get("open_interest"),
                       "short_mid": round((float(sh["bid"]) + float(sh["ask"])) / 2, 2),
                       "long_mid": round((float(lg["bid"]) + float(lg["ask"])) / 2, 2),
                       "short_iv": sh.get("iv"), "long_iv": lg.get("iv"),
                       "quote_source": "IBKR" if all(str(x.get("source") or "").startswith("g3") for x in (sh, lg)) else "Yahoo",
                       "_loss": loss}
                # Two readings of the same question. History: the share of past
                # start days on which this distance, held to expiry, lost less
                # than the credit. Market: the lognormal chance at today's implied
                # volatility. The gap is shown as a fact; it is NOT a tested signal.
                be_px = ks - sign * mid
                row["breakeven_price"] = round(be_px, 2)
                row["pop_historical"] = round(float(np.mean(loss < ctw)), 4)
                row["pop_implied"] = implied_chance_of_profit(spot, be_px, dte, sh.get("iv"), right)
                row["pop_gap_pts"] = (None if row["pop_implied"] is None
                                      else round((row["pop_historical"] - row["pop_implied"]) * 100, 1))
                if v == "PASS":
                    passing.append(row)
                elif near is None or row["margin_over_breakeven"] > near["margin_over_breakeven"]:
                    near = {**{k: row[k] for k in ("expiry", "short_strike", "long_strike", "credit_share_of_width",
                                                   "required_share_of_width", "margin_over_breakeven")},
                            "why": why[:2]}
    passing.sort(key=lambda r: (-r["margin_over_breakeven"], -r["credit_share_of_width"]))
    return passing, near, skipped


def smaller_risk_choices(passing: list[dict]) -> list[dict]:
    """The passing pairs worth choosing between when the loss budget is smaller.

    `passing` is best-first by credit ÷ break-even. A pair is kept only when its
    max loss is below every better-ranked pair's — so for ANY budget the best
    pair that fits is either passing[0] or one of these. Excludes passing[0]."""
    out: list[dict] = []
    if not passing:
        return out
    floor = passing[0]["max_loss_gbp"]
    for row in passing[1:]:
        if row["max_loss_gbp"] < floor:
            out.append(row)
            floor = row["max_loss_gbp"]
    return out[:CHOICE_KEEP]


def pick_within(cand: dict, max_loss_gbp: float | None) -> dict | None:
    """The best-ranked pair for this name whose max loss fits the budget: the
    published row, or one of its `choices` dressed with the name's fields. None
    when nothing fits."""
    if max_loss_gbp is None or cand["max_loss_gbp"] <= max_loss_gbp:
        return cand
    for ch in cand.get("choices") or []:
        if ch["max_loss_gbp"] <= max_loss_gbp:
            shared = {k: v for k, v in cand.items() if k not in ("choices", "alternatives", "why_this_pair")}
            return {**shared, **ch,
                    "why_this_pair": (f"highest credit ÷ break-even of this name's passing pairs with max loss within "
                                      f"£{max_loss_gbp:,.0f} (the top-ranked pair risks £{cand['max_loss_gbp']:,.0f})")}
    return None


NEUTRAL_BAND = 0.02                    # within ±2% of the 200-day average = neutral, not a trend
SLOPE_SESSIONS = 20                    # an average is "rising" when it is above its value 20 sessions ago
SWING_SPAN = 5                         # a swing high/low: the extreme close of the 5 sessions each side
TREND_NAMES = {"up": "Up", "pullback": "Pullback in uptrend", "neutral": "Neutral",
               "bounce": "Bounce in downtrend", "down": "Down", "mixed": "Mixed"}


def _swings(c: np.ndarray, span: int = SWING_SPAN, look: int = 130) -> tuple[str | None, str | None]:
    """(highs, lows): 'higher' or 'lower' for the last two swing highs and the
    last two swing lows on closes, over the last `look` sessions. None when
    fewer than two are found."""
    w = c[-look:]
    hi, lo = [], []
    for i in range(span, len(w) - span):
        seg = w[i - span:i + span + 1]
        if w[i] == seg.max() and (seg == w[i]).sum() == 1:
            hi.append(float(w[i]))
        if w[i] == seg.min() and (seg == w[i]).sum() == 1:
            lo.append(float(w[i]))
    cmp = lambda xs: None if len(xs) < 2 else ("higher" if xs[-1] > xs[-2] else "lower")  # noqa: E731
    return cmp(hi), cmp(lo)


def trend_of(c: np.ndarray) -> dict | None:
    """Where the last close sits against its averages AND which way they are
    moving — a description, not a gate and not a tested signal.

    States, first match wins:
      neutral  — within ±2% of the 200-day average
      up       — above the 50- and 200-day, 50-day rising
      bounce   — above the 20-day, below the 50- and 200-day
      down     — below the 50- and 200-day, 50-day falling
      pullback — below the 20-day, above the 200-day, 200-day rising
      mixed    — none of the above
    `reason` is the one-line why. None under 220 bars (200 + the slope window)."""
    if c is None or len(c) < 200 + SLOPE_SESSIONS:
        return None
    close = float(c[-1])
    a20, a50, a200 = (float(c[-n:].mean()) for n in (20, 50, 200))
    p50, p200 = (float(c[-n - SLOPE_SESSIONS:-SLOPE_SESSIONS].mean()) for n in (50, 200))
    v20, v50, v200 = ((close / a - 1) * 100 for a in (a20, a50, a200))
    s50, s200 = (a50 / p50 - 1) * 100, (a200 / p200 - 1) * 100
    if abs(v200) <= NEUTRAL_BAND * 100:
        label = "neutral"
    elif close > a50 and close > a200 and s50 > 0:
        label = "up"
    elif close > a20 and close < a50 and close < a200:
        label = "bounce"
    elif close < a50 and close < a200 and s50 < 0:
        label = "down"
    elif close < a20 and close > a200 and s200 > 0:
        label = "pullback"
    else:
        label = "mixed"
    highs, lows = _swings(c)
    side = lambda v: f"{abs(v):.0f}% {'over' if v >= 0 else 'under'}"  # noqa: E731
    way = lambda v: "rising" if v > 0 else "falling"  # noqa: E731
    reason = (f"{TREND_NAMES[label]}: {side(v20)} the 20-day, {side(v50)} a {way(s50)} 50-day, "
              f"{side(v200)} a {way(s200)} 200-day"
              + (f", {highs} highs" if highs else "") + (f", {lows} lows" if lows else ""))
    return {"label": label, "name": TREND_NAMES[label], "reason": reason,
            "vs_20d_pct": round(v20, 1), "vs_50d_pct": round(v50, 1), "vs_200d_pct": round(v200, 1),
            "slope_50d_pct": round(s50, 1), "slope_200d_pct": round(s200, 1),
            "swing_highs": highs, "swing_lows": lows,
            "ret_20d_pct": round((close / float(c[-21]) - 1) * 100, 1)}


CALL_NEAR = 0.02                       # "at resistance": within 2% under the 20- or 50-day average


def call_timing(c: np.ndarray) -> tuple[bool, str]:
    """The owner's timing condition for selling a call spread (5 Dec 2026):
    price has rallied INTO resistance — within 2% under its 20- or 50-day
    average, with an up day or a 3-session bounce behind it. A stated
    condition, NOT a tested signal. Marked resistance levels are not stored,
    so only the two averages are used."""
    if len(c) < 60:
        return False, "under 60 bars"
    close = float(c[-1])
    near = []
    for n in (20, 50):
        gap = close / float(c[-n:].mean()) - 1
        if -CALL_NEAR <= gap <= 0:
            near.append(f"{abs(gap) * 100:.1f}% under its {n}-day average {float(c[-n:].mean()):.2f}")
    up_day, bounce = close > float(c[-2]), close > float(c[-4])
    if not near:
        return False, "not within 2% under its 20- or 50-day average"
    if not (up_day or bounce):
        return False, f"{near[0]}, but no up day or 3-session bounce behind it"
    return True, " and ".join(near) + (", after an up day" if up_day else ", after a 3-session bounce")


def warnings_for(row: dict, *, c: np.ndarray, similar: dict, multiple: float, held: bool,
                 next_earnings: str | None, earnings_basis: str | None, bars_as_of: str, capture_date: str,
                 short_calls: bool = False) -> list[str]:
    w: list[str] = []
    close = float(c[-1])
    if row.get("side") == "C":
        t = trend_of(c)
        if t and t["label"] in ("up", "pullback"):
            w.append(f"trend: selling calls against the trend — {t['reason']}")
        if short_calls:
            w.append("short calls already in the live book on this name: this adds to the upside short exposure")
    else:
        below = [f"{n}-day average {float(c[-n:].mean()):.2f}" for n in (200, 50) if len(c) >= n and close < float(c[-n:].mean())]
        if below:
            w.append(f"trend: close {close:.2f} is below its " + " and its ".join(below))
    if next_earnings and next_earnings <= row["expiry"] and (earnings_basis or "").startswith("scheduled"):
        w.append(f"earnings inside the life: reports {next_earnings}, expiry {row['expiry']}")
    elif next_earnings and next_earnings <= row["expiry"] and (earnings_basis or "").startswith("estimated"):
        w.append(f"earnings likely inside the life: expected about {next_earnings} ({earnings_basis}), expiry {row['expiry']}")
    elif next_earnings is None and earnings_basis and not earnings_basis.startswith("fund"):
        w.append(f"earnings date not known ({earnings_basis})")
    if held:
        w.append("already held: the live book has exposure in this name")
    if row["quote_source"] != "IBKR":
        w.append("quotes are Yahoo end-of-day, not IBKR — confirm with spread_check in the session before placing")
    be_v = similar.get("avg_loss_share_of_width")
    if be_v is not None and row["credit_share_of_width"] < multiple * be_v:
        w.append(f"thin when vol is like today's: on similar-vol days the break-even was {be_v:.1%} of width, "
                 f"so the credit is {row['credit_share_of_width'] / max(be_v, 1e-9):.1f}× (rule {multiple:g}×)")
    r = similar.get("hv30_now_vs_median")
    if r is not None and r >= 2.0:
        w.append(f"volatility is {r:g}× this name's usual level — the history is mostly calmer days")
    oi = row.get("short_open_interest")
    if oi is None:
        w.append(f"open interest not served on the short strike — the {MIN_OPEN_INTEREST}-contract minimum could not be checked")
    if bars_as_of != capture_date:
        w.append(f"bars end {bars_as_of} but the quotes are from the {capture_date} session")
    if row.get("short_history"):
        w.append(row["short_history"])
    return w


def quote_session(capture_date: str, settled: date | None) -> str:
    """The session a stored chain's quotes belong to. A chain read on a
    weekend or holiday carries the last session's closing quotes, so its
    session is that one, not the day it was read."""
    return min(capture_date, settled.isoformat()) if settled is not None else capture_date


def judge_symbol(sym: str, quotes: list[dict], bars, *, settled: date | None, rule: dict, fx: float,
                 held: bool = False, earnings: tuple[str | None, str] | None = None,
                 right: str = "P", short_calls: bool = False) -> dict:
    """One symbol, one side → {"candidate": row} or {"not_shown": reason}. Pure: no I/O.
    right="C" lists a call spread only when `call_timing` holds."""
    word = "put" if right == "P" else "call"
    where = "below" if right == "P" else "above"
    cap, chains = latest_put_chains(quotes, right)
    if cap is None:
        return {"symbol": sym, "not_shown": "no option chain captured", "kind": "no_chain"}
    if settled is not None and cap < settled.isoformat():
        return {"symbol": sym, "not_shown": f"chain last captured {cap}, before the last session {settled}", "kind": "stale_chain"}
    if not chains:
        return {"symbol": sym, "not_shown": f"no {word} with both a bid and an ask in the {cap} capture", "kind": "no_quotes"}
    qsess = quote_session(cap, settled)
    if bars is None or len(bars) < 250:
        return {"symbol": sym, "not_shown": "under a year of settled daily bars", "kind": "no_history"}
    # Strikes, distances and the trend are all measured from the last close. Bars
    # that stop before the last settled session make every one of them wrong
    # (5 Dec 2026: a call row was listed off bars that ended four weeks earlier).
    bars_end = str(bars.index[-1])[:10]
    if settled is not None and bars_end < settled.isoformat():
        return {"symbol": sym, "kind": "stale_bars",
                "not_shown": f"daily bars end {bars_end}, before the last session {settled}"}
    c = bars["close"].to_numpy(float)
    h, l = bars["high"].to_numpy(float), bars["low"].to_numpy(float)
    in_window = [e for e in chains if MIN_DTE <= (date.fromisoformat(e) - date.fromisoformat(cap)).days <= MAX_DTE]
    if not in_window:
        return {"symbol": sym, "not_shown": f"no captured expiry {MIN_DTE}–{MAX_DTE} days out (held: {', '.join(sorted(chains))})",
                "kind": "no_expiry"}
    timing = None
    if right == "C":
        ok, timing = call_timing(c)
        if not ok:
            return {"symbol": sym, "kind": "call_timing", "not_shown": f"not at resistance after a rally: {timing}"}
    passing, near, skipped = best_spreads(c, h, l, bars.index, chains, date.fromisoformat(cap), rule, fx, right)
    wide = skipped["no_credit_at_bid_ask"] + skipped["credit_at_bid_ask_under_half_mid"]
    thin = skipped["open_interest_under_min"]
    set_aside = (f"{wide} pair{'s' if wide != 1 else ''} whose bid/ask credit is under half the mid" if wide else "")
    set_aside += (" and " if wide and thin else "") + (
        f"{thin} with short-strike open interest under {MIN_OPEN_INTEREST}" if thin else "")
    if not passing:
        if near is None and (wide or thin):
            return {"symbol": sym, "kind": "quotes_too_wide" if wide >= thin else "open_interest_too_low",
                    "not_shown": f"every strike pair 3–25% {where} the close was set aside: {set_aside}"}
        if near and set_aside:
            near["set_aside"] = set_aside
        if near:
            return {"symbol": sym, "kind": "none_pass", "nearest": near,
                    "not_shown": (f"no spread passes the price rule; nearest {near['short_strike']:g}/{near['long_strike']:g} "
                                  f"{near['expiry']}: credit {near['credit_share_of_width']:.0%} of width, "
                                  f"needs {near['required_share_of_width']:.0%}"
                                  + (f" (set aside: {set_aside})" if set_aside else ""))}
        return {"symbol": sym, "kind": "none_pass", "not_shown": f"no spread with a positive credit 3–25% {where} the close"}
    best = passing[0]
    losses = {id(p): p.pop("_loss") for p in passing}
    if len(bars) < SHORT_HISTORY_SESSIONS:
        # The rule's "average historical loss" is only as long as the record (owner spec, 22 Dec 2026).
        note = (f"short history: daily bars start {str(bars.index[0])[:10]} ({len(bars)} sessions, under 3 years), "
                f"so the historical loss comes from a short record")
        for p in passing:
            p["short_history"] = note
    similar = SC.similar_vol_breakeven(c, losses[id(best)])
    nxt, basis = earnings if earnings is not None else (None, None)
    multiple = float(rule["expectancy_multiple"])
    bars_as_of = str(bars.index[-1])[:10]
    choices = []
    for p in smaller_risk_choices(passing):
        sim = SC.similar_vol_breakeven(c, losses[id(p)])
        ch = {**p, "similar_vol": {k: sim.get(k) for k in SIMILAR_KEYS}}
        ch["warnings"] = warnings_for(ch, c=c, similar=sim, multiple=multiple, held=held, next_earnings=nxt,
                                      earnings_basis=basis, bars_as_of=bars_as_of, capture_date=qsess, short_calls=short_calls)
        choices.append(ch)
    best.update(symbol=sym, spot=round(float(c[-1]), 2), bars_as_of=bars_as_of,
                history_from=str(bars.index[0])[:10], capture_date=cap, quote_session=qsess,
                similar_vol={k: similar.get(k) for k in SIMILAR_KEYS},
                next_earnings=nxt, earnings_basis=basis, passing_spreads=len(passing),
                pairs_skipped_too_wide=wide, pairs_set_aside=skipped,
                expiries_searched=sorted(in_window),
                why_this_pair=(f"highest credit ÷ break-even of {len(passing)} passing pair{'s' if len(passing) != 1 else ''} "
                               f"in {len(in_window)} captured expir{'ies' if len(in_window) != 1 else 'y'}, "
                               f"max loss within £{float(rule['max_loss_gbp']):,.0f}"),
                alternatives=[{k: p[k] for k in ("expiry", "short_strike", "long_strike", "credit_mid",
                                                 "credit_share_of_width", "margin_over_breakeven", "max_loss_gbp")}
                              for p in passing[1:1 + ALT_KEEP]],
                choices=choices)
    best["trend"] = trend_of(c)
    best["warnings"] = warnings_for(best, c=c, similar=similar, multiple=multiple, held=held,
                                    next_earnings=nxt, earnings_basis=basis, bars_as_of=best["bars_as_of"], capture_date=qsess,
                                    short_calls=short_calls)
    if timing:
        best["timing"] = timing
    return {"symbol": sym, "candidate": best}


# ── the usable ones first (Fix D) ─────────────────────────────────────────
#
# Owner spec SPREAD_CANDIDATES_COVERAGE_AND_LIVE_RUN §6 (22 Dec 2026): the owner
# dropped most of a night's candidates for the same few reasons. These are
# labels and an ordering. The price rule is untouched and no row is hidden.

NEAR_HIGH_PCT = 5.0            # a starting value, not a tested one: review 29 Jan 2027 (settings spread_rule.near_high_pct)
TOP_KEEP = 5
HIGH_SESSIONS = 252
MISS_KEEP = 3
TOP_KEYS = ("symbol", "side", "expiry", "short_strike", "long_strike", "credit_mid", "credit_share_of_width",
            "margin_over_breakeven", "max_loss_gbp", "short_distance_pct", "quote_time_utc")


def chart_facts(h: np.ndarray, l: np.ndarray, c: np.ndarray) -> dict:
    """The 52-week high and the 3-month swing points, by the desk verdict's own rule
    (DESK_VERDICT_V1: 63 sessions, 3 bars each side, a break counted on the day)."""
    from . import desk_verdict as D
    spot = float(c[-1])
    hi = float(np.max(h[-HIGH_SESSIONS:]))
    hs, ls = [float(x) for x in h[-D.WINDOW:]], [float(x) for x in l[-D.WINDOW:]]
    sh = D.with_break(D.swings(hs, D.DAILY_K, high=True), hs, high=True)
    sl = D.with_break(D.swings(ls, D.DAILY_K, high=False), ls, high=False)
    under = [p for _, p in sl if p <= spot]
    over = [p for _, p in sh if p >= spot]
    return {"high_52w": round(hi, 2), "below_52w_high_pct": round((1 - spot / hi) * 100, 1) if hi > 0 else None,
            "swing_low": round(max(under), 2) if under else None,
            "swing_high": round(min(over), 2) if over else None,
            "daily_downtrend": bool(len(sh) >= 2 and len(sl) >= 2 and sh[-1][1] < sh[-2][1] and sl[-1][1] < sl[-2][1])}


def top_labels(row: dict, facts: dict, desk: dict | None, *, near_high_pct: float = NEAR_HIGH_PCT) -> None:
    """Put the four labels on a row, and `left_out_of_top`: the reasons it is not in `top`
    (empty = it may be). Mutates the row. Pure."""
    put = row.get("side") != "C"
    ks = float(row["short_strike"])
    out: list[str] = []
    row["high_52w"], row["below_52w_high_pct"] = facts["high_52w"], facts["below_52w_high_pct"]
    row["desk_verdict"] = ({"verdict": desk.get("verdict"), "step": desk.get("step"), "reason": desk.get("reason"), "as_of": desk.get("as_of")}
                           if desk else {"verdict": None, "reason": "not on the desk verdict list",
                                         "daily_downtrend_by_the_same_rule": facts["daily_downtrend"]})
    level = facts["swing_low"] if put else facts["swing_high"]
    word = "low" if put else "high"
    beyond = None if level is None else (ks <= level if put else ks >= level)
    row["swing"] = {"kind": f"nearest 3-month swing {word} {'at or below' if put else 'at or above'} the price", "price": level,
                    "short_strike_beyond": beyond}
    if put:
        if facts["below_52w_high_pct"] is not None and facts["below_52w_high_pct"] < near_high_pct:
            out.append(f"price is {facts['below_52w_high_pct']:.1f}% below its 52-week high {facts['high_52w']:g} (within {near_high_pct:g}%)")
        downtrend = (desk.get("step") == "1 daily downtrend") if desk else facts["daily_downtrend"]
        if downtrend:
            out.append("daily downtrend: " + (str(desk.get("reason"))[:120] if desk else "lower swing highs and lower swing lows over 3 months"))
    nxt = row.get("next_earnings")
    if nxt and str(nxt)[:10] <= str(row["expiry"])[:10]:
        out.append(f"earnings {str(nxt)[:10]} fall before the {row['expiry']} expiry")
    if level is None:
        out.append(f"no swing {word} {'below' if put else 'above'} the price in the last 3 months to set the strike against")
    elif not beyond:
        out.append(f"short strike {ks:g} is {'above' if put else 'below'} the nearest swing {word} {level:g}")
    row["left_out_of_top"] = out


def build_top(cands: list[dict], not_shown: list[dict] | None = None) -> dict:
    """`top`: the first rows, in the list's own order, that carry no reason against them (at
    most 5). When there is none: "nothing passes today" and the nearest misses of the price rule."""
    top = [{k: c.get(k) for k in TOP_KEYS if k in c} for c in cands if c.get("left_out_of_top") == []][:TOP_KEEP]
    out: dict = {"top": top, "top_rule": (
        "Labels and an ordering, not the price rule. A put is left out of top when the price is within the near-high "
        "limit of its 52-week high, the name is in a daily downtrend (desk verdict), earnings fall before expiry, or the "
        "short strike is above the nearest swing low. A call is left out for earnings before expiry or a short strike "
        "below the nearest swing high. Every row left out stays in the list with `left_out_of_top`.")}
    if not top:
        misses = sorted((r for r in not_shown or [] if isinstance(r, dict) and r.get("nearest")),
                        key=lambda r: -float(r["nearest"].get("margin_over_breakeven") or 0))
        out["top_note"] = "nothing passes today" + (f": {len(cands)} spread{'s' if len(cands) != 1 else ''} pass{'es' if len(cands) == 1 else ''} "
                                                     f"the price rule and each is left out of top, with its reason on the row" if cands else "")
        out["nearest_misses"] = [{"symbol": r["symbol"], **{k: r["nearest"].get(k) for k in ("expiry", "short_strike", "long_strike",
                                                                                               "credit_share_of_width", "required_share_of_width")},
                                  "credit_needed": round(float(r["nearest"]["required_share_of_width"])
                                                         * abs(float(r["nearest"]["short_strike"]) - float(r["nearest"]["long_strike"])), 2)}
                                 for r in misses[:MISS_KEEP]]
    return out


# ── did the owner's own names get an answer? ──────────────────────────────
#
# Owner spec SPREAD_CANDIDATES_COVERAGE_AND_LIVE_RUN (22 Dec 2026): on 22 Dec
# 21 of the 58 names on the owner's lists got no real answer from this list,
# and nothing said so. The names are a stored copy in settings (the paper
# login cannot be assumed to see the live account's watchlists); they are
# never written in this repo.

OWNER_NAMES_KEY = "owner_watchlist_symbols"
SHORT_HISTORY_SESSIONS = 756           # under 3 years of daily bars: the row says so
PRICED_KINDS = ("none_pass", "call_timing")   # the price rule (or the stated call timing) gave a real answer


def parse_owner_names(value) -> list[str]:
    if isinstance(value, str):
        import json as _json
        try:
            value = _json.loads(value)
        except ValueError:
            value = value.replace(",", " ").split()
    if isinstance(value, dict):
        value = value.get("symbols") or []
    out: list[str] = []
    for x in value or []:
        x = str(x).strip().upper()
        if x and x not in out:
            out.append(x)
    return out


def owner_coverage(owner: list[str], scanned: list[str], results: list[dict], *, side: str = "P") -> dict:
    """How many of the owner's names the scan priced, and every one it did not, with the reason.
    Priced = the price rule ran on the name's quotes: a passing spread, or "no spread passes".
    A name with no chain, no usable expiry, quotes too wide to judge or no history is NOT priced."""
    by = {r["symbol"]: r for r in results if r.get("side") == side}
    not_priced, kinds = [], {}
    for sym in owner:
        r = by.get(sym)
        if sym not in scanned or r is None:
            kind, why = "not_scanned", "not in the scan's list of names"
        elif r.get("candidate") or r.get("kind") in PRICED_KINDS:
            continue
        else:
            kind, why = r.get("kind") or "error", r.get("not_shown") or "no reason recorded"
        not_priced.append({"symbol": sym, "kind": kind, "reason": why})
        kinds[kind] = kinds.get(kind, 0) + 1
    return {"names": len(owner), "priced": len(owner) - len(not_priced), "not_priced": not_priced,
            "not_priced_by_reason": kinds, "side": "puts",
            "source": f"settings {OWNER_NAMES_KEY}: a stored copy of the owner's lists, updated by the owner"}


# ── I/O ────────────────────────────────────────────────────────────────────

def universe() -> tuple[list[str], str]:
    from .cli.option_chain_capture import _income_universe
    from .cli.options_screen import DEFAULT_UNIVERSE
    income, note = _income_universe()
    return list(income) + [x for x in DEFAULT_UNIVERSE if x not in income], note


def _quotes(base: str, token: str, sym: str) -> list[dict]:
    import requests
    h = {"Authorization": f"Bearer {token}"} if token else {}
    r = requests.get(f"{base.rstrip('/')}/api/options/quotes-daily/{sym}", params={"days": 6}, headers=h, timeout=60)
    r.raise_for_status()
    return (r.json() or {}).get("quotes") or []


def scan(base: str, token: str, *, only: set[str] | None = None, workers: int = 8,
         names: list[str] | None = None, quotes_of=None, bars_of=None, settled_as: date | None = None,
         row_guard=None) -> dict[str, Any]:
    """The list. With no extra arguments: every name, from the stored closing quotes.

    The live run (spread_candidates_live) passes its own pieces and reuses everything else:
    `names` (exactly these, in this order), `quotes_of(sym)` (store-shaped rows read live; it may
    raise an exception carrying `.kind` to name why a name has no row), `bars_of(sym)` (daily bars
    with the live price as an added bar), `settled_as` (the session those quotes belong to) and
    `row_guard(sym, side, row)` (a reason to drop a passing row, or None)."""
    from . import income_spreads as I
    from .daily_bars import load_bars
    syms, uni_note = universe()
    if names is not None:
        syms, uni_note = list(names), f"{len(names)} names chosen by the caller"
    elif only:
        syms = [s for s in syms if s in only] + sorted(only - set(syms))
    settled = settled_as or I.last_settled_session()
    try:
        raw = I._kv_get(base, token, "spread_rule") or {}
        raw = raw.get("value", raw) if isinstance(raw, dict) else raw
        import json as _json
        rule_kv = _json.loads(raw) if isinstance(raw, str) else (raw or {})
    except Exception:  # noqa: BLE001 — unreadable kv: the defaults, and the artifact says so
        rule_kv = {}
    rule, rule_src = SC.rule_from_kv(rule_kv)
    try:
        near_high_pct = float((rule_kv or {}).get("near_high_pct", NEAR_HIGH_PCT))
    except (TypeError, ValueError, AttributeError):
        near_high_pct = NEAR_HIGH_PCT
    desk_rows: dict[str, dict] = {}
    try:
        import requests as _rq
        _r = _rq.get(f"{base.rstrip('/')}/api/today-setups/desk_verdicts/latest",
                     headers={"Authorization": f"Bearer {token}"} if token else {}, timeout=30)
        desk_rows = {str(x.get("symbol")).upper(): x for x in ((_r.json().get("artifact") or {}).get("rows") or [])} if _r.status_code == 200 else {}
        desk_note = None if desk_rows else "desk verdicts not published: the daily downtrend is worked out here by the same rule"
    except Exception as exc:  # noqa: BLE001 — the labels fall back to the same rule on the bars
        desk_note = f"desk verdicts not read ({str(exc)[:80]}): the daily downtrend is worked out here by the same rule"
    s = I.settings(base, token)
    try:
        fx, fx_src = I._fx_gbp_per_usd(base, token, s)
    except Exception:  # noqa: BLE001
        fx, fx_src = float(I.DEFAULTS["fx_gbp_per_usd_fallback"]), "fallback constant"
    try:
        held, held_note = I.held_names(base, token, I.record(base, token)), None
    except Exception as exc:  # noqa: BLE001
        held, held_note = set(), f"held names not read: {str(exc)[:100]}"

    short_calls: set[str] = set()
    try:
        import requests
        r = requests.get(f"{base.rstrip('/')}/api/today-setups/live-book-risk/latest",
                         headers={"Authorization": f"Bearer {token}"} if token else {}, timeout=30)
        art = (r.json().get("artifact") or {}) if r.status_code == 200 else {}
        for p in art.get("calls") or []:
            qty = p.get("qty", p.get("position"))
            if qty is None or float(qty) < 0:
                short_calls.add(str(p.get("symbol") or "").upper())
        short_calls_note = None
    except Exception as exc:  # noqa: BLE001
        short_calls_note = f"short calls in the live book not read: {str(exc)[:100]}"

    from functools import lru_cache
    from .sector_rs import sector_etf_for

    @lru_cache(maxsize=None)
    def etf_trend(etf: str) -> dict | None:
        try:
            b = load_bars(etf, "1d", lookback_days=500, fetched_by=STRATEGY)
            t = trend_of(b["close"].to_numpy(float)) if b is not None else None
            return {**t, "bars_as_of": str(b.index[-1])[:10]} if t else None
        except Exception:  # noqa: BLE001 — a missing ETF series is "no sector trend", shown as such
            return None

    from .cli.swing_candidates import ETFS as _ETFS
    funds = set(_ETFS) | set(I.DEFAULTS.get("index_symbols") or [])

    @lru_cache(maxsize=None)
    def long_close(sym: str):
        """12 years of closes for the sector fund or the index; None when not held."""
        try:
            b = load_bars(sym, "1d", lookback_days=365 * 12, fetched_by=STRATEGY)
            return None if b is None or len(b) < 250 else b["close"]
        except Exception:  # noqa: BLE001 — a missing series is "no sector reading", shown as such
            return None

    def dress(sym: str, cand: dict, c: np.ndarray, bars=None) -> None:
        etf, etf_src = sector_etf_for(sym)
        cand["sector"] = {"etf": etf, "etf_source": etf_src, **(etf_trend(etf) or {"label": None})}
        # Distance in daily moves (owner, 19 Dec 2026). A fact, never a gate: a
        # failure here leaves the row without the reading, it does not drop the row.
        for row in [cand, *cand["choices"]]:
            try:
                row["atr_reach"] = AR.reach(bars, right=row["side"], distance_pct=float(row["short_distance_pct"]),
                                            sessions=int(row["sessions_to_expiry"]),
                                            fund_close=long_close(etf) if etf and etf != sym else None,
                                            index_close=long_close(INDEX_SYMBOL) if sym != INDEX_SYMBOL else None)
                if row["atr_reach"] and row["atr_reach"].get("sector"):
                    row["atr_reach"]["sector"]["etf"] = etf
                if row["atr_reach"] and row["atr_reach"].get("index"):
                    row["atr_reach"]["index"]["symbol"] = INDEX_SYMBOL
            except Exception as exc:  # noqa: BLE001
                row["atr_reach"] = None
                row["atr_reach_note"] = f"daily-move reading not built: {str(exc)[:100]}"
        per_expiry: dict[str, tuple] = {}
        # earnings and events depend on the expiry, and so do the warnings: one read per expiry
        for row in [cand, *cand["choices"]]:
            if row["expiry"] not in per_expiry:
                ev = I.events_in_life(base, sym, row["expiry"])
                per_expiry[row["expiry"]] = ((None, "fund — no earnings report") if sym in funds
                                             else I._earnings(base, token, sym, row["expiry"], s),
                                             {"names": ev.get("names"), "count": ev.get("count"),
                                              "verified": ev.get("verified"), "gaps": ev.get("gaps")})
            (nxt, basis), events = per_expiry[row["expiry"]]
            row.update(next_earnings=nxt, earnings_basis=basis, events=events)
            row["warnings"] = warnings_for(row, c=c, similar=dict(row["similar_vol"]),
                                           multiple=float(rule["expectancy_multiple"]), held=sym in held,
                                           next_earnings=nxt, earnings_basis=basis,
                                           bars_as_of=cand["bars_as_of"], capture_date=cand["quote_session"],
                                           short_calls=sym in short_calls)
        try:
            facts = chart_facts(bars["high"].to_numpy(float), bars["low"].to_numpy(float), c)
            for row in [cand, *cand["choices"]]:
                top_labels(row, facts, desk_rows.get(sym), near_high_pct=near_high_pct)
        except Exception as exc:  # noqa: BLE001 — a row without labels is not in top, and says why
            for row in [cand, *cand["choices"]]:
                row["left_out_of_top"] = [f"labels not built: {str(exc)[:100]}"]

    def one(sym: str) -> list[dict]:
        """[put-side result, call-side result] for one name."""
        try:
            q = quotes_of(sym) if quotes_of else _quotes(base, token, sym)
        except Exception as exc:  # noqa: BLE001 — one name's failure is named, never hidden
            kind = getattr(exc, "kind", "error")
            why = str(exc)[:200] if kind != "error" else f"error: {str(exc)[:160]}"
            return [{"symbol": sym, "side": r, "kind": kind, "not_shown": why} for r in "PC"]
        outs, bars = [], None
        for right in "PC":
            try:
                cap, chains = latest_put_chains(q, right)
                if bars is None and cap and chains and not (settled and cap < settled.isoformat()):
                    bars = bars_of(sym) if bars_of else load_bars(sym, "1d", lookback_days=365 * 12, fetched_by=STRATEGY)
                out = judge_symbol(sym, q, bars, settled=settled, rule=rule, fx=fx, held=sym in held,
                                   right=right, short_calls=sym in short_calls)
                dropped = row_guard(sym, right, out["candidate"]) if row_guard and out.get("candidate") else None
                if dropped:
                    out = {"symbol": sym, "kind": dropped.split(":")[0], "not_shown": dropped}
                if out.get("candidate"):
                    dress(sym, out["candidate"], bars["close"].to_numpy(float), bars)
            except Exception as exc:  # noqa: BLE001
                out = {"symbol": sym, "kind": "error", "not_shown": f"error: {str(exc)[:160]}"}
            outs.append({**out, "side": right})
        return outs

    with ThreadPoolExecutor(max_workers=workers) as ex:
        results = [r for pair in ex.map(one, syms) for r in pair]
    cands = sorted((r["candidate"] for r in results if r.get("candidate")),
                   key=lambda r: (len(r["warnings"]), -r["margin_over_breakeven"]))

    def left_out(side: str) -> tuple[list[dict], dict[str, int]]:
        rows = [{k: r.get(k) for k in ("symbol", "kind", "not_shown", "nearest")}
                for r in results if r["side"] == side and not r.get("candidate")]
        kinds: dict[str, int] = {}
        for r in rows:
            kinds[r["kind"]] = kinds.get(r["kind"], 0) + 1
        return rows, kinds

    not_shown, kinds = left_out("P")
    not_shown_calls, kinds_calls = left_out("C")
    try:
        owner = parse_owner_names(I._kv_get(base, token, OWNER_NAMES_KEY))
        owner_names = (owner_coverage(owner, syms, results) if owner
                       else {"names": 0, "note": f"settings {OWNER_NAMES_KEY} is empty or absent: the owner's names are not checked"})
    except Exception as exc:  # noqa: BLE001 — named; the list itself is still published
        owner_names = {"names": 0, "note": f"owner names not read: {str(exc)[:100]}"}
    if only and names is None:
        owner_names = {"names": 0, "note": "a run for named symbols: the owner's full list is checked by the nightly list"}
    caps = sorted({c["capture_date"] for c in cands})
    return {"strategy": STRATEGY, "as_of_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "last_settled_session": settled.isoformat() if settled else None,
            "chain_capture_dates": caps,
            "quote_sessions": sorted({c["quote_session"] for c in cands}),
            "market": {"etf": "SPY", **(etf_trend("SPY") or {"label": None})},
            "rule": {**rule, "default_max_loss_gbp": min(DEFAULT_BUDGET_GBP, float(rule["max_loss_gbp"])), "source": rule_src, "fx_gbp_per_usd": fx, "fx_source": fx_src},
            "search": {"dte": [MIN_DTE, MAX_DTE], "short_distance_pct": [MIN_DIST * 100, MAX_DIST * 100],
                       "long_leg": f"one of the next {MAX_LONGS} quoted strikes further from the close", "right": "P and C",
                       "calls": {"short_strike": "3%–25% above the close",
                                 "timing": "listed only when the close is within 2% under its 20- or 50-day average "
                                           "with an up day or a 3-session bounce behind it — the owner's stated "
                                           "condition, not a tested signal; marked resistance levels are not stored",
                                 "trend": "an up or pullback-in-uptrend name carries a 'selling calls against the trend' warning"},
                       "ranking": RANKING,
                       "blocks": {"min_bid_ask_credit_share_of_mid": MIN_NATURAL_SHARE,
                                  "min_short_open_interest": MIN_OPEN_INTEREST,
                                  "open_interest_not_served": "warning, not a block"},
                       "choices": "per name, the passing pairs with a smaller max loss than every better-ranked pair — "
                                  "so the best pair for any loss budget is on the row or in its `choices`"},
            "coverage": {"names": len(syms), "candidates": len(cands),
                         "put_candidates": sum(1 for c in cands if c["side"] == "P"),
                         "call_candidates": sum(1 for c in cands if c["side"] == "C"),
                         "not_shown": kinds, "not_shown_calls": kinds_calls, "owner_names": owner_names,
                         "universe_note": uni_note, "held_note": held_note, "short_calls_note": short_calls_note},
            **build_top(cands, not_shown), "near_high_pct": near_high_pct, "desk_verdicts_note": desk_note,
            "candidates": cands, "not_shown": not_shown, "not_shown_calls": not_shown_calls, "placed_orders": 0,
            "how_to_read": [
                "`top` (at most 5) is the list's own order with the rows the owner would drop left out: see `top_rule`. "
                "Each row carries below_52w_high_pct, desk_verdict, swing and next_earnings, and `left_out_of_top` with the "
                "reasons. The near-high limit is a starting value, not a tested one.",
                "PASS means the owner's price rule only: credit ≥ 1.5× the average historical loss at this distance, "
                "in the full record and each half; ≥ 10% of width and ≥ $1; max loss ≤ £3,000.",
                "The pair shown per name is the one with the highest credit ÷ break-even, not the largest credit. "
                "`choices` holds the same name at a smaller max loss; only the expiries the capture stored are searched.",
                "Blocked before the price rule: a pair whose bid/ask credit is under half its mid, and a short strike "
                "with open interest under 100. Open interest that was not served is a warning, not a block.",
                "side P = put credit spread below the close; side C = call credit spread above it, listed only when the "
                "timing condition in `search.calls` holds (a stated condition, not a tested signal).",
                "pop_implied = the market's chance of profit (lognormal at the short strike's stored implied volatility, "
                "against the break-even price); pop_historical = the share of past start days this distance ended in "
                "profit; pop_gap_pts = history minus market. The gap is a fact on the row, not a tested signal: when "
                "volatility is far above normal the history is mostly calmer days.",
                "atr_reach = the short strike's distance in daily moves: distance_atr is the distance ÷ the 14-session "
                "average true range (atr_pct). p_touch / p_close_beyond = the share of past days on which a move of that "
                "many of THAT day's daily moves was traded through / closed beyond within the same number of sessions. "
                "`sector.same_state` and `index.same_state` count only past days when the sector fund / SPY was in today's "
                "state (up = above a rising 50-day, down = below a falling one, else mixed); thin = under 5 separate "
                "windows. daily_range_pct = the name's median daily range in each state; link = how closely its daily "
                "move follows the fund / SPY over 250 sessions. Facts off daily bars, not a tested signal.",
                "Warnings are not blocks. Trend, earnings, held names and quote source are for the owner to judge.",
                "Quotes are the nightly capture. Re-check a row live with spread_check before placing.",
                "A screen of a rule, not a tested strategy. History is hold-to-expiry on daily bars.",
            ]}


# ── re-check one listed pair at live prices ───────────────────────────────
#
# Owner, 7 Dec 2026: "a recheck repricing should be available". The list is
# built once a night from stored closing quotes; by the time a row is traded
# the credit, the distance and the verdict can all have moved. This re-prices
# ONE pair from IBKR's live chain and runs the SAME rule over it. Read-only.

RECHECK_KEYS = ("credit_mid", "credit_natural", "credit_share_of_width", "margin_over_breakeven", "required_share_of_width",
                "short_distance_pct", "max_loss_gbp", "breakeven_price", "pop_implied", "pop_historical", "short_open_interest",
                "short_delta", "dte")


def us_session_open(now: datetime | None = None) -> bool:
    """Regular US session, 09:30–16:00 New York on a weekday (holidays not known here)."""
    from zoneinfo import ZoneInfo
    t = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo("America/New_York"))
    return t.weekday() < 5 and (9, 30) <= (t.hour, t.minute) < (16, 0)


def in_session_notice(quote_session_date: str | None, now: datetime | None = None, *,
                      market_move: dict | None = None) -> dict | None:
    """What a reader must be told when the list is read while the market has
    moved on from the close it was built at (10 Dec 2026: on a −2.6% day an
    agent read the 9 Dec closes as the price and every distance and break-even
    was off by the day's fall; the reply's freshness line said only that the
    chains were "the last completed session"). None when the list's close is
    still the latest price there is. `market_move`: {pct, as_of} for SPY."""
    from zoneinfo import ZoneInfo
    now = now or datetime.now(timezone.utc)
    ny = now.astimezone(ZoneInfo("America/New_York"))
    if not quote_session_date:
        return None
    open_now = us_session_open(now)
    # after today's close and before the nightly rebuild the list is also a session behind
    behind = ny.weekday() < 5 and (ny.hour, ny.minute) >= (16, 0) and str(quote_session_date)[:10] < ny.date().isoformat()
    if not (open_now or behind):
        return None
    when = "The US session is open" if open_now else "Today's US session has closed and the list has not been rebuilt yet"
    move = ""
    if market_move and market_move.get("pct") is not None:
        move = f" SPY is {float(market_move['pct']):+.1f}% against that close (at {str(market_move.get('as_of'))[:16]} UTC)."
    return {"prices_are_from": f"{str(quote_session_date)[:10]} close",
            "us_session_open": open_now,
            "spy_move_since_pct": (market_move or {}).get("pct"),
            "read_this_first": (f"{when}. Every price, distance, credit, break-even and chance of profit below is from the "
                                f"{str(quote_session_date)[:10]} close, NOT now.{move} A row is a shortlist entry, not a quote: "
                                "run spread_recheck on it for the live price, credit and verdict before acting.")}


def recheck_pair(rows: list[dict], bars, *, side: str, expiry: str, short_strike: float, long_strike: float,
                 rule: dict, fx: float, today: date) -> dict:
    """Pure. `rows` = live legs (store shape: strike, right, bid, ask, iv, delta,
    open_interest, spot, source). The pair is judged by `best_spreads` — the
    list's own code — with the live price as the last close, so the distance
    and its historical loss are measured from where the stock is NOW."""
    out: dict[str, Any] = {"side": side, "expiry": expiry, "short_strike": float(short_strike),
                           "long_strike": float(long_strike), "verdict": "NOT CHECKED", "why": [], "live": None}
    spots = [float(r["spot"]) for r in rows if r.get("spot")]
    if not spots:
        out["why"].append("IBKR returned no live price for the stock")
        return out
    spot = spots[0]
    legs: dict[float, dict] = {}
    for r in rows:
        if str(r.get("right")).upper() == side and str(r.get("expiry"))[:10] == expiry:
            legs[float(r["strike"])] = r
    for name, k in (("short", float(short_strike)), ("long", float(long_strike))):
        q = legs.get(k)
        if q is None:
            out["why"].append(f"the {k:g} {name} strike is not in IBKR's live chain for {expiry}")
        elif not _two_sided(q):
            out["why"].append(f"no two-sided live quote on the {k:g} {name} strike (bid {q.get('bid')}, ask {q.get('ask')})")
    out["spot"] = round(spot, 2)
    if out["why"]:
        return out
    sign = 1.0 if side == "P" else -1.0
    dist = sign * (spot - float(short_strike)) / spot
    dte = (date.fromisoformat(expiry) - today).days
    c = np.append(bars["close"].to_numpy(float), spot)
    h = np.append(bars["high"].to_numpy(float), spot)
    l = np.append(bars["low"].to_numpy(float), spot)
    index = list(bars.index) + [today.isoformat()]
    passing, near, skipped = best_spreads(c, h, l, index, {expiry: {float(short_strike): legs[float(short_strike)],
                                                                    float(long_strike): legs[float(long_strike)]}},
                                          today, rule, fx, right=side)
    if passing:
        row = passing[0]
        out["verdict"] = "PASSES"
        out["live"] = {k: row.get(k) for k in RECHECK_KEYS}
        return out
    out["verdict"] = "DOES NOT PASS"
    if not MIN_DTE <= dte <= MAX_DTE:
        out["why"].append(f"{dte} days to expiry, outside the {MIN_DTE}–{MAX_DTE} day search")
    if not MIN_DIST <= dist <= MAX_DIST:
        out["why"].append(f"short strike is now {dist * 100:.1f}% from the price {spot:,.2f}, outside the "
                          f"{MIN_DIST * 100:g}%–{MAX_DIST * 100:g}% search")
    sh, lg = legs[float(short_strike)], legs[float(long_strike)]
    mid = (float(sh["bid"]) + float(sh["ask"])) / 2 - (float(lg["bid"]) + float(lg["ask"])) / 2
    nat = float(sh["bid"]) - float(lg["ask"])
    width = abs(float(short_strike) - float(long_strike))
    out["live"] = {"credit_mid": round(mid, 2), "credit_natural": round(nat, 2),
                   "credit_share_of_width": round(mid / width, 3) if width else None,
                   "short_distance_pct": round(dist * 100, 1), "dte": dte,
                   "max_loss_gbp": round((width - mid) * 100 * fx, 0) if mid > 0 else None,
                   "short_open_interest": sh.get("open_interest"), "short_delta": sh.get("delta")}
    if skipped.get("no_credit_at_bid_ask"):
        out["why"].append(f"no credit at the bid/ask: selling the bid and buying the ask pays {nat:.2f}")
    if skipped.get("credit_at_bid_ask_under_half_mid"):
        out["why"].append(f"the bid/ask credit {nat:.2f} is under half the mid {mid:.2f} — not a quote to act on")
    if skipped.get("open_interest_under_min"):
        out["why"].append(f"open interest on the short strike is {sh.get('open_interest')}, under {MIN_OPEN_INTEREST}")
    if near:
        out["live"]["margin_over_breakeven"] = near.get("margin_over_breakeven")
        out["live"]["required_share_of_width"] = near.get("required_share_of_width")
        out["why"] += [str(w) for w in near.get("why") or []]
    if not out["why"]:
        out["why"].append("the mid credit is not above zero and under the width" if not 0 < mid < width
                          else "no history at this distance to judge it against")
    return out


#: The re-check asks IBKR only for strikes around the pair: this far beyond
#: each strike, as a fraction of the last close.
RECHECK_WINDOW_PAD = 0.05
#: Live prices are dark while the owner's live login holds IBKR's market data
#: and return within about 20 seconds of a logout (measured 8 Dec 2026). The
#: CALLER tries once more after this wait: a dark read already takes 25–45
#: seconds, and waiting here as well ran past the 60-second request limit, so
#: the button got a gateway timeout instead of an answer (8 Dec 2026).
RECHECK_RETRY_WAIT_S = 20.0
RECHECK_DARK_HINT = ("IBKR is giving TradePro no live prices. This happens while the live account is logged in to "
                     "IBKR (TWS, mobile or web): log out there and re-check")


def recheck_window(close: float | None, short_strike: float, long_strike: float) -> dict | None:
    """The strike window for one pair, as fractions of the last close. None
    (the capture's full window) when there is no close to measure from."""
    if not close or close <= 0:
        return None
    lo = min(short_strike, long_strike) / close - 1 - RECHECK_WINDOW_PAD
    hi = max(short_strike, long_strike) / close - 1 + RECHECK_WINDOW_PAD
    return {"P": (round(lo, 4), round(hi, 4)), "C": (round(lo, 4), round(hi, 4))}


def recheck(base: str, token: str, *, symbol: str, side: str, expiry: str, short_strike: float, long_strike: float) -> dict:
    """Re-price one pair from IBKR's live chain and run the list's rule over it.
    Read-only: places nothing, stores nothing but the chain read itself."""
    from . import income_spreads as I
    from .cli.option_chain_capture import capture_symbol_ibkr, session_down
    from .daily_bars import load_bars
    symbol, side = symbol.strip().upper(), side.strip().upper()[:1]
    today = date.today()
    now = datetime.now(timezone.utc)
    out: dict[str, Any] = {"strategy": STRATEGY, "symbol": symbol, "checked_at_utc": now.isoformat(timespec="seconds"),
                           "quotes": "IBKR live chain", "market_open": us_session_open(now), "placed_orders": 0}
    if not out["market_open"]:
        out["note"] = ("the US session is closed: these are the last quotes IBKR holds, not a live market — "
                       "re-check after the open before placing")
    dte = (date.fromisoformat(expiry) - today).days
    bars = load_bars(symbol, "1d", lookback_days=365 * 12, fetched_by=STRATEGY)
    close = float(bars["close"].iloc[-1]) if bars is not None and len(bars) else None
    window = recheck_window(close, float(short_strike), float(long_strike))

    def read():
        return capture_symbol_ibkr(symbol, target_dte=max(dte, 1), rights=side, prefer_monthly=False,
                                   wait=lambda s: None, window=window, min_two_sided=2)
    rows, why = read()
    rows = [{**r, "open_interest": r.get("openInterest", r.get("open_interest"))} for r in rows]
    if not rows:
        reason = why.get(side) or "no reason given"
        whys = [f"IBKR live chain not read: {reason}"]
        if session_down(reason):
            whys.append(RECHECK_DARK_HINT)
            out["retry_after_s"] = RECHECK_RETRY_WAIT_S
        return {**out, "side": side, "expiry": expiry, "short_strike": short_strike, "long_strike": long_strike,
                "verdict": "NOT CHECKED", "why": whys, "live": None}
    got = sorted({str(r.get("expiry"))[:10] for r in rows})
    try:
        raw = I._kv_get(base, token, "spread_rule") or {}
        raw = raw.get("value", raw) if isinstance(raw, dict) else raw
        import json as _json
        rule_kv = _json.loads(raw) if isinstance(raw, str) else (raw or {})
    except Exception:  # noqa: BLE001 — unreadable kv: the defaults, as the list does
        rule_kv = {}
    rule, rule_src = SC.rule_from_kv(rule_kv)
    try:
        fx, _ = I._fx_gbp_per_usd(base, token, I.settings(base, token))
    except Exception:  # noqa: BLE001
        fx = float(I.DEFAULTS["fx_gbp_per_usd_fallback"])
    if bars is None or len(bars) < 252:
        return {**out, "side": side, "expiry": expiry, "short_strike": short_strike, "long_strike": long_strike,
                "verdict": "NOT CHECKED", "why": ["under a year of daily bars to judge it against"], "live": None}
    res = recheck_pair(rows, bars, side=side, expiry=expiry, short_strike=short_strike, long_strike=long_strike,
                       rule=rule, fx=fx, today=today)
    if expiry not in got:
        res["why"].insert(0, f"IBKR served expiry {', '.join(got)} for this request, not {expiry}")
    return {**out, **res, "rule_source": rule_src, "bars_as_of": str(bars.index[-1])[:10]}
