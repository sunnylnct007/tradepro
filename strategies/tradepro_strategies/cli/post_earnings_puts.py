"""Post-earnings put candidates — the daily screen.

WHAT THIS IS
------------
Names that reported in the last few sessions, dropped >= 8% on the print, and
sit in a market that is above its own 200-day average. For each: the strike,
the collateral, and the vol-scaled size.

TWO LAYERS, AND THAT IS THE POINT
---------------------------------
The wheel screen conflates "is this a setup?" with "what does the option cost?"
— so on 28 Aug thirty rows read "Pricing carried from the last priced screen"
and the whole board looked empty when the chain was merely dark. The owner
named the risk before this was written: *"will this again get impacted with
missing option data download"*.

    LAYER 1 — the SETUP. Report date, the drop, SPY vs its 200-SMA, the target
    strike, the size. Needs bars and an earnings date. NO option data. It
    cannot be blocked by a dark chain, a contended market-data session, or a
    closed market.

    LAYER 2 — the PRICE. Premium, open interest, spread, yield. Best-effort.
    When the chain is unavailable the row still SHOWS, carrying the strike and
    an explicit "premium unavailable" rather than vanishing.

So a dark chain costs you the yield estimate, never the candidate.

EVIDENCE + LIMITS: see `signals/post_earnings_put.py` and
POST_EARNINGS_PUT_GATES_V1.md. V2 passed all eight pre-registered gates; the
verdict on record is PAPER FORWARD TEST at small size, NOT funded. This screen
publishes eligibility, not advice.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import glob
import json
import logging
import math
import os
import statistics as st

from ..signals.post_earnings_put import (
    DROP_PCT, DTE_TARGET, MAX_REPORT_AGE, OTM_PCT, TREND_WINDOW,
    market_ok, qualifies, size_factor, strike_for,
)

log = logging.getLogger("tradepro.post_earnings_puts")
STORE = os.path.expanduser("~/.tradepro/bar_cache/us_etf")


_STORE_SINGLETON = None


def _store():
    """The shared BarStore, built once.

    READ THROUGH THE STORE, NOT THE FILESYSTEM (fixed 29 Aug 2026).

    This function used to `glob.glob()` the local bar-cache directory. That
    bypassed `BarStore._ensure_local`, which downloads a partition from the
    shared S3 bucket on a local miss — so the screen could only ever see what
    happened to be on THIS disk, and would silently under-read anywhere else or
    after a local prune. It also invented a Mac-only dependency that the S3
    mirror exists precisely to remove: the owner's words, "we moved the data
    harvesting to s3 ... ensure we not messing up the data harvesting and usage
    again".

    `skip_fetch=True` is the important half: read local, fall through to S3, and
    NEVER call a provider. A screen must not be able to trigger network fetches
    — that is the harvest's job, and it is how a screen ends up competing for
    the single IBKR market-data session.
    """
    global _STORE_SINGLETON
    if _STORE_SINGLETON is None:
        from pathlib import Path
        from ..bar_cache.asset_classes import UsEtfPlugin  # noqa: F401 — registers
        from ..bar_cache.store import BarStore
        _STORE_SINGLETON = BarStore(
            base_dir=Path(os.path.expanduser("~/.tradepro/bar_cache")))
    return _STORE_SINGLETON


def _bars(sym: str, sessions: int = 320):
    """Closes + dates for the last `sessions` sessions, via the store.

    320 covers the 200-session average with headroom. An earlier version read
    the last 4 MONTHLY partitions — about 84 sessions — so every symbol failed
    the 200-session length check and the screen reported "0 recent reporters"
    and a CLOSED market gate on data it actually held.
    """
    import datetime as _d
    end = _d.datetime.now(_d.UTC)
    start = end - _d.timedelta(days=int(sessions * 1.5))   # sessions -> calendar
    try:
        frame = _store().get(
            canonical=sym, asset_class="us_etf", resolution="1d",
            start=start, end=end,
            allow_partial=True,      # gaps are normal; the screen tolerates them
            skip_fetch=True,         # local + S3 only, never a provider call
            fetched_by="post_earnings_puts",
        )
    except Exception:  # noqa: BLE001 — one unreadable symbol must not kill the screen
        return None, None
    df = frame.df
    if df is None or df.empty:
        return None, None
    return ([float(x) for x in df["close"].tolist()],
            [str(x)[:10] for x in df.index])


def _annual_vol(closes, i, window=60):
    lo = max(1, i - window)
    r = [closes[k] / closes[k - 1] - 1 for k in range(lo, i + 1) if closes[k - 1] > 0]
    if len(r) < 20:
        return None
    sd = st.pstdev(r)
    return sd * math.sqrt(252) if sd > 0 else None


def _recent_reports(api_base: str) -> dict[str, str]:
    """symbol -> most recent report date, from the CENTRAL store.

    The central calendar holds one event per symbol, which is a forward
    calendar and useless for backtesting — but exactly right HERE, because the
    screen only cares about the most recent report.
    """
    out: dict[str, str] = {}
    from ..earnings import _calendar_store_events, _store_is_authoritative
    from ..universe import harvest_symbols
    today = _dt.date.today().isoformat()

    # A SCREEN WITH NO UNIVERSE MUST STOP, NOT PUBLISH NOTHING (31 Aug 2026).
    #
    # `harvest_symbols` asks for the universe with strict=False, which returns
    # an empty list when the file is absent instead of raising. That is
    # defensible for a HARVEST — it can still refresh whatever the store holds —
    # and wrong for a screen, which then evaluates nobody.
    #
    # Measured on the first real Lambda run: the image did not ship
    # `universe/tradeable.json` (it sits beside the package, not inside it), so
    # this returned []. The screen reported "scanned 0 recent reporters", exited
    # 0, and PUSHED an empty board over one that had a priced MRVL candidate on
    # it. Nine seconds, ok=true, no warning anywhere.
    #
    # `load_universe` already says a missing universe "must stop a screen, not
    # silently restore the behaviour this module exists to end". This is that
    # rule, enforced at the one call site that had opted out of it.
    symbols = harvest_symbols(STORE)
    if not symbols:
        from ..universe import universe_path
        raise RuntimeError(
            f"no universe to screen — {universe_path()} is missing or empty, so "
            f"this run would evaluate zero names and publish an empty board over "
            f"whatever is currently on the desk. Refusing. Build it with "
            f"`python -m tradepro_strategies.cli.build_universe`, or ship the "
            f"universe/ directory alongside the package if this is a container.")

    for sym in symbols:
        try:
            data = _calendar_store_events(sym, api_base) or {}
            if not _store_is_authoritative(data.get("store")):
                continue
            past = sorted(str(e["report_date"])[:10]
                          for e in (data.get("events") or [])
                          if e.get("report_date") and str(e["report_date"])[:10] <= today)
            if past:
                out[sym] = past[-1]
        except Exception:  # noqa: BLE001 — one symbol must not kill the screen
            continue
    return out


# US equity options list on $2.50 increments up to $200 and $5 above it (with
# $1 increments on many liquid names). Without a chain we cannot know which a
# name uses, so this snaps to the CONSERVATIVE common grid and the row says
# "indicative" — the point is to stop printing a price that cannot be traded.
def _snap_strike(strike: float) -> float:
    step = 2.5 if strike < 200 else 5.0
    return round(round(strike / step) * step, 2)


def _tradeable_size(strike: float, factor: float) -> dict:
    """What can ACTUALLY be placed, versus what the vol rule asked for.

    THE BUG THIS FIXES (30 Aug 2026). collateral_usd was strike x 100 x
    size_factor, and size_factor is a fraction — 0.34 for MRVL. The screen
    therefore printed "$6,663" for a position whose real minimum is ONE
    contract at 194.96 x 100 = $19,496. Nobody can sell 0.34 of a contract, so
    the number understated capital at risk by ~2.9x on a screen whose entire
    purpose is telling someone what to place.

    That understatement is the dangerous direction: it reads as a small,
    well-sized position while committing three times the collateral.

    NOT A RESTRICTION. Owner, 30 Aug 2026: "I do not want collateral
    restrictions", consistent with the standing rule that capital never decides
    eligibility (the "Notional > per-position limit" line was removed from the
    wheel email for the same reason). Nothing here filters, blocks or demotes a
    candidate — the only things that reject a name are the earnings drop and
    the SPY 200-SMA gate. This function exists solely so the displayed number is
    ARITHMETICALLY REAL: whole contracts at a listed strike.

    collateral_target_usd is kept in the payload for the record but is not
    surfaced; it is what the vol rule asked for, which is a risk note, not a
    limit.
    """
    snapped = _snap_strike(strike)
    per_contract = snapped * 100.0
    contracts = max(1, int(round(factor)))
    actual = per_contract * contracts
    return {
        "strike_indicative": snapped,
        "contracts": contracts,
        "collateral_actual_usd": round(actual, 0),
        "collateral_target_usd": round(per_contract * factor, 0),
    }


def scan(api_base: str) -> tuple[list[dict], list[dict], dict]:
    """Returns (candidates, near_misses, market)."""
    spy_c, spy_d = _bars("SPY")
    market: dict = {"ok": None, "reason": "SPY bars unavailable"}
    if spy_c and len(spy_c) > TREND_WINDOW:
        sma = sum(spy_c[-TREND_WINDOW:]) / TREND_WINDOW
        ok = market_ok(spy_c[-1], sma)
        market = {
            "ok": ok, "spy_close": round(spy_c[-1], 2), "spy_sma200": round(sma, 2),
            "pct_above": round(100 * (spy_c[-1] / sma - 1), 2), "as_of": spy_d[-1],
            "reason": ("SPY above its 200-day average" if ok else
                       "SPY BELOW its 200-day average — the regime gate is CLOSED"),
        }

    # FRESH BARS OR NO SIGNALS (26 Dec 2026). The job used to run at 20:45 UTC,
    # before the daily bars load, so 52 of 55 forward signals were calculated
    # from the previous session's close and the strike was 10% below a price
    # the stock no longer had. A run now names the session it expects; when
    # SPY's own bar for it is missing the scan FAILS, and a name whose bar is
    # missing is listed with that reason instead of a strike.
    from ..post_earnings_paper import bars_are_fresh, expected_session
    expected = expected_session(_dt.datetime.now(_dt.UTC))
    market["expected_session"] = expected.isoformat()
    if spy_d and not bars_are_fresh(spy_d[-1], expected):
        market.update(ok=None, scan_failed=True,
                      reason=(f"scan failed: the daily bars for {expected.isoformat()} are not in "
                              f"(latest {spy_d[-1]}). Nothing is published from older prices."))
        return [], [], market

    reports = _recent_reports(api_base)
    cands: list[dict] = []
    near: list[dict] = []

    for sym, rdate in reports.items():
        c, d = _bars(sym)
        if not c or len(c) < TREND_WINDOW + 5:
            continue
        try:
            i = d.index(rdate)
        except ValueError:
            continue
        j = i + 1                                   # the session AFTER the print
        if j >= len(c):
            continue                                # reaction not printed yet
        if not bars_are_fresh(d[-1], expected):
            near.append({"symbol": sym, "report_date": rdate, "report_move_pct": None,
                         "why_not": f"daily bars stop at {d[-1]}; the latest close is needed to set the strike"})
            continue
        age = len(c) - 1 - j
        if age > MAX_REPORT_AGE:
            continue
        move = c[j] / c[j - 1] - 1 if c[j - 1] > 0 else None
        vol = _annual_vol(c, len(c) - 1)
        spot = c[-1]
        row = {
            "symbol": sym, "report_date": rdate, "sessions_since": age,
            "report_move_pct": round(100 * move, 2) if move is not None else None,
            "spot": round(spot, 2),
            "strike": strike_for(spot),
            "otm_pct": round(100 * OTM_PCT, 1),
            "dte_target": DTE_TARGET,
            "annual_vol_pct": round(100 * vol, 1) if vol else None,
            "size_factor": round(size_factor(vol), 2),
            "collateral_usd": round(strike_for(spot) * 100 * size_factor(vol), 0),
        }
        row.update(_tradeable_size(row["strike"], size_factor(vol)))
        if not qualifies(move):
            # SAY WHICH WAY IT WENT. This read "fell {move}%" for every row
            # regardless of sign, so a stock that ROSE was described as having
            # fallen: SNOW gained 16.6% on its print and the screen said "fell
            # 16.6% on the report". CIEN, ADBE, DELL and HPE all rose and all
            # read as falls. A negative move also produced "fell -3.8%", which
            # is a double negative that means the opposite.
            #
            # The screen is a candidate list a human acts on. A row that states
            # the direction of an earnings move backwards is not a wording
            # nit — it is the one fact the setup turns on.
            if move is None:
                row["why_not"] = "report-day move unavailable"
            else:
                pct = 100 * move
                need = abs(100 * DROP_PCT)
                if pct < 0:
                    row["why_not"] = (f"fell {abs(pct):.1f}% on the report — "
                                      f"needs a drop of {need:.0f}% or more")
                elif pct > 0:
                    row["why_not"] = (f"ROSE {pct:.1f}% on the report — "
                                      f"this setup needs a drop of {need:.0f}% or more")
                else:
                    row["why_not"] = (f"was flat on the report — "
                                      f"needs a drop of {need:.0f}% or more")
            near.append(row)
            continue
        if market.get("ok") is not True:
            row["why_not"] = market["reason"]
            near.append(row)
            continue
        cands.append(row)

    cands.sort(key=lambda r: r.get("report_move_pct") or 0)
    near.sort(key=lambda r: r.get("report_move_pct") or 0)
    return cands, near, market



# How far a LISTED strike/expiry may sit from the target before we refuse to
# price it. A plausible premium for the wrong contract is the worst output this
# screen could produce.
STRIKE_TOLERANCE = 0.03      # 3% of the target strike
DTE_TOLERANCE = 10           # days


def price_candidates(cands: list[dict], base: str, token: str | None) -> int:
    """Attach REAL option pricing to each candidate. Returns how many were priced.

    Owner, 30 Aug: *"a screen saying put and showing almost nothing"*. Fair — it
    told you to sell a put at 194.96 and never what you would be PAID for it.
    Premium, yield and delta are the numbers a human actually decides on, and
    until today they were unobtainable: IBKR served the option IV as the string
    "57.2%" and the parser discarded it on the suffix (806f806), so the chain
    came back empty and the screen was built to survive without it.

    THE BARS-ONLY DESIGN IS PRESERVED DELIBERATELY. Strike and size still come
    from bars, so a dark chain can never HIDE a setup — that was the right call
    and it stays. This only ADDS what the chain knows on top. A candidate with no
    chain data keeps every field it had; it simply says the premium is unknown
    rather than silently dropping off the board.
    """
    import requests
    H = {"Authorization": f"Bearer {token}"} if token else {}
    priced = 0
    for c in cands:
        sym, strike = c.get("symbol"), c.get("strike")
        if not sym or not strike:
            continue
        # TWO calls, deliberately. The first read returns availableExpiries and
        # whatever expiry IBKR defaults to — which is the NEAREST weekly, not the
        # 30-day contract this strategy trades. Pricing the default gave MRVL a
        # 5-day 212.5 put against a 30-day 195 target: a real premium for a
        # contract the strategy would never sell.
        import datetime as _dt
        import time as _t
        target_dte = int(c.get("dte_target") or 30)
        try:
            # maxStrikes=8, NOT 1. availableExpiries is derived from the legs the
            # chain actually RESOLVED, not from a separate listing — so asking for
            # one strike under-reports the expiry list. Measured on MRVL:
            #   maxStrikes=1 -> ['20260904','20260911','20260918']
            #   maxStrikes=2 -> [..., '20260925']
            # The 26-day expiry (4 days from a 30-day target) was invisible, so
            # the nearest candidate looked like 19 days, missed the tolerance, and
            # the row reported "no expiry near the target" — a limit created by my
            # own cheap discovery call, not by the listing.
            r0 = requests.get(f"{base.rstrip('/')}/api/ibkr/chain/{sym}",
                              params={"maxStrikes": 8, "right": "P"},
                              headers=H, timeout=180)
            j0 = r0.json() if r0.status_code == 200 else {}
            expiries = [str(x) for x in (j0.get("availableExpiries") or []) if str(x).isdigit()]
        except Exception as exc:  # noqa: BLE001 — pricing is additive, never fatal
            c["pricing_note"] = f"chain unavailable ({str(exc)[:60]})"
            continue
        if not expiries:
            c["pricing_note"] = "chain served no expiry list"
            continue
        today = _dt.date.today()
        def _dte(e):
            return (_dt.date(int(e[:4]), int(e[4:6]), int(e[6:8])) - today).days
        # Nearest expiry to target that is still in the future.
        future = [e for e in expiries if _dte(e) > 0]
        if not future:
            c["pricing_note"] = "no future expiry listed"
            continue
        chosen = min(future, key=lambda e: abs(_dte(e) - target_dte))
        try:
            # Wide strike window: a 10% OTM put sits well below spot, and the
            # default window centres on spot and never reaches it.
            # Poll for bid/ask. Per IBKR's spec the first snapshot call for a conid
            # is a PRE-FLIGHT that "will not deliver any data" — and these option
            # legs are freshly subscribed the moment we resolve them, so the first
            # read reliably returns IV and greeks (computed server-side) with
            # bid/ask still empty. Measured on MRVL 195P: strike, expiry, IV 56.2%
            # and delta -0.22 all present, bid/ask null.
            #
            # Giving up there produced "chain returned the leg but no bid/ask" on a
            # contract IBKR quotes perfectly well.
            legs, _tries = [], 0
            for _try in range(6):
                _tries = _try + 1
                r = requests.get(f"{base.rstrip('/')}/api/ibkr/chain/{sym}",
                                 params={"maxStrikes": 60, "right": "P", "expiry": chosen},
                                 headers=H, timeout=180)
                legs = (r.json() or {}).get("legs") or [] if r.status_code == 200 else []
                if any(l.get("bid") is not None or l.get("ask") is not None for l in legs):
                    break
                # 5s, NOT 2.5s. IBKR computes these fields "on an interval" and
                # returns them "when updated", so the gap between polls — not the
                # number of polls — is what decides whether the second call has
                # anything in it. Measured on two expiries neither of which had
                # been requested that day:
                #     call 1 -> 42 legs, 0 quoted     call 1 -> 57 legs, 0 quoted
                #     call 2 -> 42 legs, 42 quoted    call 2 -> 57 legs, 43 quoted
                # both after a 5s gap. At 2.5s the run gave up on all four polls
                # and reported "no bid/ask" on a contract that quotes fine.
                _t.sleep(5.0)
        except Exception as exc:  # noqa: BLE001
            c["pricing_note"] = f"chain unavailable ({str(exc)[:60]})"
            continue
        puts = [l for l in legs if (l.get("right") or "").upper().startswith("P")
                and l.get("strike") is not None]
        if not puts:
            c["pricing_note"] = "no put legs returned for this expiry"
            continue
        # Nearest LISTED strike to the bars-derived target — but ONLY if it is
        # actually near it.
        #
        # Caught before shipping: without a tolerance this priced MRVL's 212.5
        # put (1.8% OTM, delta -0.388) against a 194.96 target (10% OTM),
        # because the chain window never reached 195 and min() happily returned
        # the closest thing it had. A real premium for the WRONG contract is
        # worse than no premium — it is a number a human would act on.
        leg = min(puts, key=lambda l: abs(float(l["strike"]) - float(strike)))
        drift = abs(float(leg["strike"]) - float(strike)) / float(strike)
        if drift > STRIKE_TOLERANCE:
            c["pricing_note"] = (
                f"no listed strike near {strike:.2f} — nearest was "
                f"{leg['strike']} ({100 * drift:.1f}% away). Chain window does not "
                "reach the target; NOT priced rather than priced wrongly.")
            continue
        # Same for the expiry: a 5-day contract is not a 30-day trade.
        exp = str(leg.get("maturityDate") or "")
        if exp:
            import datetime as _dt
            try:
                days = (_dt.date(int(exp[:4]), int(exp[4:6]), int(exp[6:8]))
                        - _dt.date.today()).days
                if abs(days - int(c.get("dte_target") or 30)) > DTE_TOLERANCE:
                    c["pricing_note"] = (
                        f"nearest listed expiry is {days}d out, target "
                        f"{c.get('dte_target')}d — NOT priced rather than priced "
                        "on the wrong expiry.")
                    continue
                c["dte_actual"] = days
            except ValueError:
                pass
        bid, ask = leg.get("bid"), leg.get("ask")
        mid = round((bid + ask) / 2, 2) if (bid is not None and ask is not None) else None
        c["listed_strike"] = leg.get("strike")
        c["expiry"] = leg.get("maturityDate")
        c["bid"], c["ask"], c["mid"] = bid, ask, mid
        c["iv_pct"] = leg.get("impliedVolPct")
        c["delta"] = leg.get("delta")
        # The defined-risk version: the same put with a bought put about 10%
        # below it, same expiry. Sold at the bid, bought at the ask.
        from ..post_earnings_paper import bought_leg
        wing = bought_leg(puts, float(leg["strike"]))
        if wing is None:
            c["spread_note"] = "no listed strike 7% to 13% below the sold strike in the chain served"
        else:
            c["bought_strike"] = wing.get("strike")
            c["bought_bid"], c["bought_ask"] = wing.get("bid"), wing.get("ask")
            if wing.get("ask") is None:
                c["spread_note"] = "the bought put has no ask"
        if mid and leg.get("strike"):
            collateral = float(leg["strike"]) * 100.0
            dte = max(1, int(c.get("dte_target") or 30))
            c["premium_usd"] = round(mid * 100, 2)
            # Return ON THE COLLATERAL a cash-secured put actually ties up, not on
            # the premium — the number that decides whether this beats cash.
            c["yield_pct"] = round(100 * (mid * 100) / collateral, 2)
            c["annual_yield_pct"] = round(100 * (mid * 100) / collateral * 365 / dte, 1)
            c["breakeven"] = round(float(leg["strike"]) - mid, 2)
            # |delta| is the market's own estimate of ending in-the-money.
            if leg.get("delta") is not None:
                c["assign_prob_pct"] = round(abs(float(leg["delta"])) * 100, 1)
            priced += 1
        else:
            # Say how hard we tried. "no bid/ask" alone sent me hunting a
            # subscription problem that did not exist.
            c["pricing_note"] = (f"chain returned the leg but no bid/ask after "
                                 f"{_tries} poll(s) over ~{int((_tries - 1) * 5)}s")
    return priced


def build_artifact(base: str | None = None, token: str | None = None) -> tuple[dict, list, list]:
    """Scan, PRICE, and assemble the artifact. Returns (artifact, cands, near).

    ONE BUILDER, BECAUSE THERE WERE TWO (31 Aug 2026).

    `cli/worker.py::_run_screen_job` — the path behind the desk's "Run now"
    button — re-implemented this inline and did NOT call `price_candidates`.
    So a UI-triggered run pushed a board with no premium, yield, delta,
    break-even or IV, and no `rule`/`evidence` block either, straight over a
    priced one. Pressing Run now made the screen worse, silently.

    Duplicate definitions are the dominant defect shape in this repo: nothing
    raises, two components quietly disagree. The scheduled path and the button
    must produce the SAME artifact, so they now call the same function.
    """
    if base is None:
        from .push_to_api import load_credentials
        base, token = load_credentials()

    cands, near, market = scan(base)

    # Price them. Additive: a candidate with no chain keeps every bars-derived
    # field and simply carries a pricing_note instead of a premium.
    n_priced = 0
    try:
        if token is None:
            from .push_to_api import load_credentials as _lc
            _b, token = _lc()
        n_priced = price_candidates(cands, base, token)
    except Exception as exc:  # noqa: BLE001 — never lose the scan over pricing
        log.warning("option pricing unavailable (%s) — candidates keep their "
                    "bars-derived strike and size", str(exc)[:120])

    # Known events between today and each contract's expiry — NAMED on the row
    # (OWNER BASICS 3). Uses the listed expiry when pricing found one, else the
    # target DTE. A failed check is carried as a failure, never as "none".
    from ..events import window_for_contract, window_for_dte
    for c in cands:
        try:
            w = (window_for_contract(c["symbol"], c["expiry"], api_base=base)
                 if c.get("expiry") else
                 window_for_dte(c["symbol"], int(c.get("dte_target") or DTE_TARGET), api_base=base))
            c["events"] = w.to_dict()
        except Exception as exc:  # noqa: BLE001
            c["events"] = {"events": [], "count": 0, "high": 0, "verified": False,
                           "gaps": [f"events check failed: {str(exc)[:120]}"],
                           "names": f"could not check events: {str(exc)[:120]}"}

    # PAPER TRADES: the first signal for a report, at most one new a sector a
    # day. The record of earlier days decides "first"; when it cannot be read
    # nothing is taken, so a blind run cannot enter the same report twice.
    paper = {"strategy": None, "taken": [], "note": None}
    if not market.get("scan_failed"):
        from ..post_earnings_paper import PAPER_STRATEGY, choose
        from ..sector_rs import sector_etf_for
        paper["strategy"] = PAPER_STRATEGY
        session = market.get("as_of")
        try:
            already, today = _paper_record(base, token, session)
            taken = choose(cands, already, today, lambda sym: sector_etf_for(sym)[0])
            paper["taken"] = [c["symbol"] for c in taken]
        except Exception as exc:  # noqa: BLE001
            paper["note"] = f"paper record unreadable ({str(exc)[:100]}): no paper trade taken this run"
            for c in cands:
                c["paper"] = {"taken": False, "why": "paper record unreadable"}

    art = {
        "kind": "post_earnings_puts",
        "as_of_utc": _dt.datetime.now(_dt.UTC).isoformat(),
        "market": market,
        "rule": {
            "entry": f"report-day drop <= {100 * DROP_PCT:.0f}%, within "
                     f"{MAX_REPORT_AGE} sessions, SPY above its 200-SMA",
            "strike": f"{100 * OTM_PCT:.0f}% OTM", "dte": DTE_TARGET,
        },
        "evidence": {
            "gates_file": "POST_EARNINGS_PUT_GATES_V1.md",
            "v2_trades": 229, "v2_win_pct": 89.5, "v2_mean_pct": 1.29,
            "v2_p5_pct": -4.72, "v2_worst_pct": -23.40,
            "null_mean_pct": -0.15,
            "verdict": "PAPER FORWARD TEST ONLY, NOT FUNDED. Live signals of Aug to Dec 2026: 55 trades, 85.5% won, +0.24% a trade",
            "forward_file": "POST_EARNINGS_PUTS_FORWARD_V1_RESULT.md",
            "forward_trades": 55, "forward_win_pct": 85.5, "forward_mean_pct": 0.24, "forward_worst_pct": -41.66,
            "limits": [
                "Earnings history begins ~Oct 2020 — one regime only.",
                "W6 (2022 not a losing year) passed on NINE events.",
                "Worst single trade after filtering and sizing: -23.4%.",
            ],
        },
        "evaluated": len(cands) + len(near),
        "candidates": cands,
        "near_misses": near[:10],
        "priced": n_priced,
        "paper": paper,
        "scan_failed": bool(market.get("scan_failed")),
    }
    # ── PHASE 3: the COMMON record, alongside our own shape ──────────────
    # Additive on purpose. `candidates` stays exactly as it is (the desk's Puts
    # tab reads it); `candidates_v2` is the one shape every strategy emits, so
    # the combined Candidates screen stops needing to know this strategy's
    # private field names. See tradepro_strategies/candidates.py.
    art["candidates_v2"] = _common_records(cands, art["as_of_utc"])
    return art, cands, near


def _paper_record(base: str, token: str | None, session: str | None) -> tuple[set, dict]:
    """(report pairs that already have a paper trade from an earlier day,
    sector -> symbol taken today). Raises when the record cannot be read."""
    import requests
    from ..post_earnings_paper import PAPER_STRATEGY
    r = requests.get(f"{base.rstrip('/')}/api/candidate-log/{PAPER_STRATEGY}", params={"days": 120},
                     headers={"Authorization": f"Bearer {token}"} if token else {}, timeout=30)
    r.raise_for_status()
    already, today = set(), {}
    for x in (r.json() or {}).get("candidates") or []:
        det = x.get("detail")
        det = json.loads(det) if isinstance(det, str) else (det or {})
        if session and str(x.get("signal_date") or "")[:10] == session:
            if det.get("sector"):
                today[det["sector"]] = x.get("symbol")
        else:
            already.add((x.get("symbol"), str(det.get("report_date"))))
    return already, today


def _history_chain(sym: str, session: str) -> list[dict]:
    """End-of-day put quotes for one name on one day from the free DoltHub
    option history. Empty on any failure: the trade is then estimated and
    counted as estimated."""
    import requests
    from ..post_earnings_paper import DTE_NEAR
    d = _dt.date.fromisoformat(session)
    sql = (f"select expiration, strike, bid, ask from option_chain where date='{session}' "
           f"and act_symbol='{sym.replace('-', '.')}' and call_put='Put' "
           f"and expiration between '{d + _dt.timedelta(DTE_NEAR[0])}' and '{d + _dt.timedelta(DTE_NEAR[1])}'")
    try:
        j = requests.get("https://www.dolthub.com/api/v1alpha1/post-no-preference/options/master",
                         params={"q": sql}, timeout=90, headers={"User-Agent": "research-client"}).json()
        return j.get("rows") or [] if j.get("query_execution_status") in ("Success", "RowLimit") else []
    except Exception:  # noqa: BLE001
        return []


def grade_paper(base: str, token: str | None, write: bool = True) -> dict:
    """Grade every paper trade whose expiry has passed and store the result on
    its row. Returns the totals over all graded trades (both versions)."""
    import requests
    from ..post_earnings_paper import PAPER_STRATEGY, grade, results_summary
    from ..quant_engine.options.black_scholes import BlackScholesPricer
    bs = BlackScholesPricer()
    hdr = {"Authorization": f"Bearer {token}"} if token else {}
    r = requests.get(f"{base.rstrip('/')}/api/candidate-log/{PAPER_STRATEGY}", params={"days": 400},
                     headers=hdr, timeout=30)
    r.raise_for_status()
    spy_c, spy_d = _bars("SPY")
    today = _dt.date.today()
    results, changed, open_n = [], [], 0
    for x in (r.json() or {}).get("candidates") or []:
        det = x.get("detail")
        det = json.loads(det) if isinstance(det, str) else (det or {})
        res = det.get("result")
        if (res or {}).get("status") != "closed":
            closes, days = _bars(x.get("symbol"))
            session = str(det.get("session") or x.get("signal_date") or "")[:10]
            rows = []
            if not (det.get("put") or {}).get("priced") and session and \
                    (today - _dt.date.fromisoformat(session)).days >= 20:
                rows = _history_chain(x["symbol"], session)
            res = grade(det, closes or [], days or [], spy_c or [], spy_d or [], rows,
                        lambda s, k, t, v: bs.price(s, k, t, v, "put"))
            if res is None:
                open_n += 1
                continue
            det["result"] = res
            changed.append({"strategy": PAPER_STRATEGY, "symbol": x.get("symbol"),
                            "signalDate": str(x.get("signal_date"))[:10], "spot": x.get("spot"),
                            "strike": x.get("strike"), "targetPrice": x.get("target_price"),
                            "stopPrice": x.get("stop_price"), "dte": x.get("dte"),
                            "annualVolPct": x.get("annual_vol_pct"), "sizeFactor": x.get("size_factor"),
                            "collateral": x.get("collateral"), "detail": json.dumps(det)})
        results.append(dict(res, symbol=x.get("symbol")))
    if changed and write:
        w = requests.post(f"{base.rstrip('/')}/api/candidate-log", json=changed, headers=hdr, timeout=30)
        if w.status_code != 200:
            log.error("paper grading NOT stored %s: %s", w.status_code, w.text[:160])
    out = results_summary(results)
    out.update(open=open_n, graded_this_run=[c["symbol"] for c in changed],
               trades=[{"symbol": t["symbol"], "session": t.get("session"), "expiry": t.get("expiry"),
                        "put_pct": (t.get("put") or {}).get("return_on_cash_pct"),
                        "put_source": (t.get("put") or {}).get("premium_source"),
                        "spread_pct": (t.get("spread") or {}).get("return_on_risk_pct"),
                        "spread_source": (t.get("spread") or {}).get("credit_source"),
                        "status": t.get("status"), "why": t.get("why")} for t in results])
    return out


def _common_records(cands: list[dict], as_of: str) -> list[dict]:
    """Our rows in the shape every strategy emits.

    TIER "thin", not "unproven" (2 Sep 2026). This screen PASSED its eight
    pre-registered gates — 229 trades, 89.5% win, +1.29% mean. What is weak is
    the EVIDENCE BASE: all of it from ~Oct 2020, one market regime, with the
    "2022 was not a losing year" check resting on NINE events.

    "Not proven" and "proven on thin data" are different claims, and the owner
    reading a wall of one word ("unproven gves me low confidence") was the
    signal that collapsing them cost information rather than saving it.
    """
    from ..candidates import Candidate, emit
    out = []
    for c in cands:
        try:
            out.append(Candidate(
                symbol=c.get("symbol", ""), strategy="Puts", tier="thin",
                action="sell put", as_of=as_of,
                entry=c.get("spot"),
                level=c.get("listed_strike") or c.get("strike_indicative") or c.get("strike"),
                level_label="strike",
                metric=c.get("annual_yield_pct"), metric_label="%/yr",
                eligible=True,
                why=c.get("pricing_note") or "post-earnings drop, market gate open",
            ))
        except Exception as exc:  # noqa: BLE001 — one bad row must not lose the screen
            log.warning("candidate record skipped for %s: %s", c.get("symbol"), exc)
    return emit(out)


def main() -> int:
    ap = argparse.ArgumentParser(prog="tradepro-post-earnings-puts")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--api-base", default=None)
    ap.add_argument("--push", action="store_true",
                    help="POST the artifact to /api/ingest/today-setups")
    args = ap.parse_args()
    logging.basicConfig(level=logging.WARNING,
                        format="%(asctime)s %(levelname)s %(message)s")

    base = args.api_base
    if base is None:
        from .push_to_api import load_credentials
        base, _ = load_credentials()

    # PARKED BY CONFIG (Nov 2026 review, "cut or park"): settings-kv
    # parked_feeds. Parked, the screen publishes a PARKED marker instead of
    # candidates; the forward-test record keeps accruing unless the entry says
    # keep_forward_record: false.
    from ..parked import marker, parked
    from .push_to_api import load_credentials as _lc
    pk = parked("post_earnings_puts", base, _lc()[1] if base else None)
    if pk and not pk.get("keep_forward_record", True):
        print(f"post-earnings puts — PARKED since {pk.get('since')}: {pk.get('reason')}")
        if args.push:
            _push_marker(pk)
        return 0

    art, cands, near = build_artifact(base)
    market = art["market"]

    if args.json:
        print(json.dumps(art, indent=1))
        return 0

    m = market
    print(f"post-earnings puts — {art['as_of_utc'][:16]}Z")
    print(f"  MARKET GATE: {'OPEN' if m.get('ok') else 'CLOSED'} — {m['reason']}")
    if m.get("spy_close"):
        print(f"    SPY {m['spy_close']} vs 200-SMA {m['spy_sma200']} "
              f"({m['pct_above']:+.2f}%) as of {m['as_of']}")
    print(f"  scanned {art['evaluated']} recent reporters · {len(cands)} candidate(s)\n")

    if cands:
        print(f"  {'sym':<7}{'reported':<12}{'move':>8}{'spot':>10}{'strike':>10}"
              f"{'vol':>7}{'contracts':>10}{'collateral':>12}")
        for r in cands:
            print(f"  {r['symbol']:<7}{r['report_date']:<12}{r['report_move_pct']:>7.1f}%"
                  f"{r['spot']:>10.2f}{r['strike_indicative']:>10.2f}"
                  f"{(r['annual_vol_pct'] or 0):>6.0f}%{r['contracts']:>10}"
                  f"{r['collateral_actual_usd']:>11,.0f}")
        print("\n  Strike and size come from BARS only — no option data needed, so a")
        print("  dark chain cannot hide a setup. Premium/OI/spread are a separate")
        print("  best-effort layer and are not required to see the candidate.")
    else:
        print("  none today.")
        if near:
            print(f"\n  CLOSEST — recent reporters that did not qualify:")
            print(f"  {'sym':<7}{'reported':<12}{'move':>8}   why not")
            for r in near[:8]:
                mv = f"{r['report_move_pct']:>7.1f}%" if r['report_move_pct'] is not None else "      —"
                print(f"  {r['symbol']:<7}{r['report_date']:<12}{mv}   {r['why_not']}")

    print(f"\n  [{art['evidence']['verdict']}]")

    if args.push:
        # Fail-soft: a push problem must never lose the scan. The numbers are
        # already on screen by this point.
        try:
            import json as _json
            import requests
            from .push_to_api import load_credentials
            b, tok = load_credentials()
            if not b:
                log.warning("no API base — not pushed")
                return 0
            # ── GRADE THE PAPER TRADES WHOSE EXPIRY HAS PASSED ──
            if not pk:
                try:
                    art["paper"]["results"] = grade_paper(b, tok)
                    g = art["paper"]["results"]
                    print(f"  paper results -> {g['graded']} graded, {g['open']} open, "
                          f"{len(g['graded_this_run'])} new this run")
                except Exception as exc:  # noqa: BLE001
                    art["paper"]["results"] = {"note": f"grading did not run ({str(exc)[:100]})"}
                    log.error("paper grading failed: %s", exc)
            shown = marker("post_earnings_puts", pk) if pk else art
            r = requests.post(
                f"{b.rstrip('/')}/api/ingest/today-setups",
                json={"universe": "post_earnings_puts", "label": "latest",
                      "artifact": shown},
                headers={"Authorization": f"Bearer {tok}"} if tok else {},
                timeout=30)
            print(f"  push -> HTTP {r.status_code}" + (" (PARKED marker; candidates go to the record only)" if pk else ""))

            # ── THE FORWARD-TEST RECORD (S1, OPTION_EXECUTION_SCOPE.md) ──
            #
            # The push above lands in today_setups_results, which is
            # PRIMARY KEY (universe, label) with label='latest' — every run
            # REPLACES the last. Right for "what does the screen show now",
            # useless for "what did it show on each of the last 60 days", and
            # a forward test on it would have exactly one row.
            #
            # This appends each candidate to strategy_candidate_log instead,
            # keyed by (strategy, symbol, signal_date), so the evidence
            # accumulates from day one WITHOUT needing an order path. The
            # orders are the second half; the record is the half that has to
            # start now, because it cannot be reconstructed later.
            log_rows = []
            for c in (art.get("candidates") or []):
                try:
                    log_rows.append({
                        "strategy": "post_earnings_puts",
                        "symbol": c.get("symbol"),
                        "signalDate": (art.get("as_of_utc") or "")[:10],
                        "spot": c.get("spot"),
                        "strike": c.get("strike"),
                        "targetPrice": None,      # a short put has no target
                        "stopPrice": None,        # nor a stop — it is an obligation
                        "dte": c.get("dte_target"),
                        "annualVolPct": c.get("annual_vol_pct"),
                        "sizeFactor": c.get("size_factor"),
                        # `collateral` does not exist on the row — this recorded
                        # NULL for every candidate since the log shipped. The
                        # PLACEABLE number is the one worth keeping: whole
                        # contracts, not a fractional vol-scaled target.
                        "collateral": c.get("collateral_actual_usd"),
                        "collateralTargetUsd": c.get("collateral_target_usd"),
                        "contracts": c.get("contracts"),
                        "detail": _json.dumps(c),
                    })
                except Exception:  # noqa: BLE001 — one bad row must not lose the rest
                    continue
            # ── THE PAPER TRADES (both versions; no orders) ──
            if not pk:
                from ..post_earnings_paper import paper_row
                p_rows = [paper_row(c, market.get("as_of")) for c in (art.get("candidates") or [])
                          if (c.get("paper") or {}).get("taken")]
                if p_rows:
                    pr = requests.post(f"{b.rstrip('/')}/api/candidate-log", json=p_rows,
                                       headers={"Authorization": f"Bearer {tok}"} if tok else {}, timeout=30)
                    if pr.status_code == 200:
                        print(f"  paper trades -> {len(p_rows)} recorded ({', '.join(r['symbol'] for r in p_rows)})")
                    else:
                        log.error("paper trade record FAILED %s: %s", pr.status_code, pr.text[:160])
            if log_rows:
                lr = requests.post(
                    f"{b.rstrip('/')}/api/candidate-log",
                    json=log_rows,
                    headers={"Authorization": f"Bearer {tok}"} if tok else {},
                    timeout=30)
                if lr.status_code == 200:
                    print(f"  forward-test record -> {len(log_rows)} row(s) logged")
                else:
                    # Loud: a silently-unlogged candidate is a day missing from
                    # the forward test, and it cannot be recovered afterwards.
                    log.error("candidate-log push FAILED %s: %s — TODAY IS MISSING "
                              "from the forward-test record", lr.status_code, lr.text[:160])
        except Exception as exc:  # noqa: BLE001
            log.warning("push failed: %s", exc)
    # A run that refused to publish from stale bars is a FAILED run in the log.
    return 3 if market.get("scan_failed") else 0


def _push_marker(pk: dict) -> int | None:
    import requests
    from ..parked import marker
    from .push_to_api import load_credentials
    b, tok = load_credentials()
    if not b:
        return None
    r = requests.post(f"{b.rstrip('/')}/api/ingest/today-setups",
                      json={"universe": "post_earnings_puts", "label": "latest",
                            "artifact": marker("post_earnings_puts", pk)},
                      headers={"Authorization": f"Bearer {tok}"} if tok else {}, timeout=30)
    print(f"  push -> HTTP {r.status_code} (PARKED marker)")
    return r.status_code


if __name__ == "__main__":
    import sys
    sys.exit(main())
