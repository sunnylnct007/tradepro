"""G3 option-chain provider — TradePro's own live IBKR chain feed
(backend/TradePro.Api/Endpoints/ChainEndpoints.cs, GET /api/ibkr/chain/{symbol}),
shipped 2 Aug 2026 per TRADEPRO_SPEC_V2.md as the shared chain feed for the whole
system: one implementation (the API-hosted IBKRClient, OAuth session cached),
three consumers — this screen, the Symbol Lab options panel, and any MCP session
via get_option_chain.

Why prefer this over chains_ibkr.py (ib_insync/TWS socket): that path needs a
local TWS/Gateway process reachable from wherever the screen runs, which is the
exact IBKR session-contention problem already on record (harvester vs UI login
grabbing the one Web-API session). G3 goes through the API's own OAuth REST
session instead — no local Gateway dependency, and it's the SAME client every
other IBKR-backed feature in the app already uses. It also returns IBKR's real
tick greeks (delta included) rather than requiring a Black-Scholes derivation,
so OptionQuote.delta is populated directly — see chains.py's delta_of().

Returns the SAME OptionChain / OptionQuote model as chains.py/chains_ibkr.py, so
it's a drop-in: the screen can try G3 first, fall back to chains_ibkr, then
yfinance. NO FALSE POSITIVES: any failure (API unreachable, IBKR disabled, chain
error) returns None — never a fabricated chain.

Verify live:
    uv run python -c \
      "from tradepro_strategies.quant_engine.options.chains_g3 import fetch_chain_g3; \
       c = fetch_chain_g3('SPY', right='P'); print(c and (c.spot, c.expiry, len(c.puts)))"
"""
from __future__ import annotations

import datetime as _dt
import logging

import requests

from .chains import OptionChain, OptionQuote

log = logging.getLogger("tradepro.options.chains_g3")


# Why the last fetch for a symbol returned None. The fetch returns None for every
# failure, which made "IBKR's session is down" and "this name has no chain" read
# the same to the nightly capture (5 Dec 2026: 40+ names fell back to Yahoo with
# the reason "IBKR returned no chain" while the gateway was in an auth cooldown).
LAST_FAIL: dict[str, str] = {}


def _month_to_date(month: str) -> str | None:
    """'AUG26' -> an ISO date for the 3rd Friday of that month (typical
    monthly-expiry convention) — good enough for the `expiry`/`dte` display
    fields; the actual tradeable contract (conid) is what secdef/info
    resolved, this is only for the DTE estimate used in yield annualisation."""
    try:
        mon = _dt.datetime.strptime(month[:3], "%b").month
        year = 2000 + int(month[3:])
        # 3rd Friday: first day of month -> first Friday -> +14 days.
        d = _dt.date(year, mon, 1)
        first_friday = d + _dt.timedelta(days=(4 - d.weekday()) % 7)
        third_friday = first_friday + _dt.timedelta(days=14)
        return third_friday.isoformat()
    except (ValueError, IndexError):
        return None


# Below this many strikes a monthly is not usable: the 0.27-delta selection
# would pick whatever it could reach and label it correctly-delta'd. Measured
# 30 Aug 2026 — healthy monthlies return ~20 legs, XOM's returned 2.
_MIN_MONTHLY_LEGS = 6



def _get_chain(http, url, params, headers, timeout, symbol=""):
    """One chain read. A read that asks IBKR for every contract afresh can
    run past the load balancer's 60 seconds (10 of the first 76 names on
    23 Dec 2026, each then filled from Yahoo). The API stores each contract
    as it resolves it, so a second read without `fresh` picks those up and
    asks IBKR only for the rest. One retry, only for a timeout, only when
    the first read was a fresh one."""
    def _timed_out(resp=None, exc=None):
        if exc is not None:
            return isinstance(exc, http.Timeout)
        return resp is not None and resp.status_code == 504
    fresh = "fresh" in params
    try:
        resp = http.get(url, params=params, headers=headers, timeout=timeout)
    except http.RequestException as e:
        if not (fresh and _timed_out(exc=e)):
            raise
        resp = None
    if fresh and (resp is None or _timed_out(resp=resp)):
        log.warning("%s: fresh chain read timed out; reading again with the stored contract IDs", symbol)
        again = {k: v for k, v in params.items() if k != "fresh"}
        return http.get(url, params=again, headers=headers, timeout=timeout)
    return resp

def _fetch_chain_g3_once(
    symbol: str,
    *,
    target_dte: int = 35,
    right: str = "P",
    max_strikes: int = 20,
    expiry: str | None = None,     # exact expiry (YYYY-MM-DD) — weekly selection (SPEC §1)
    prefer_monthly: bool = True,
    dte_min: int | None = None,    # the band the CALLER will judge this against
    dte_max: int | None = None,
    min_pct: float | None = None,  # strike WINDOW as fractions of spot (e.g. -0.27, 0.05);
    max_pct: float | None = None,  # None = the strikes nearest spot (ChainStrikeSelect)
    api_base: str | None = None,
    api_token: str | None = None,
    timeout: float = 30.0,
) -> OptionChain | None:
    """Fetch one expiration's chain via the deployed G3 endpoint. Picks the
    listed month closest to `target_dte` calendar days out (G3's /months call
    doesn't return DTE directly, so this estimates via 3rd-Friday convention —
    close enough to pick a month; the real DTE used downstream should come
    from the chain response once IBKR-verified fields are trustworthy).
    Returns None on ANY failure — the caller falls back, never fabricates."""
    if not symbol:
        return None
    try:
        from ...cli.push_to_api import load_credentials
        base, token = (api_base, api_token) if api_base else load_credentials()
    except SystemExit:
        log.warning("%s: no API credentials configured for G3 chain fetch", symbol)
        return None
    base = base.rstrip("/")

    try:
        months_resp = requests.get(
            f"{base}/api/ibkr/chain/{symbol}/months",
            headers={"Authorization": f"Bearer {token}"} if token else {},
            timeout=timeout,
        )
        months_resp.raise_for_status()
        months_data = months_resp.json()
    except (requests.RequestException, ValueError) as e:
        log.warning("%s: G3 months fetch failed: %s", symbol, e)
        LAST_FAIL[symbol] = f"months request failed: {e}"
        return None
    if months_data.get("error") or not months_data.get("months"):
        log.warning("%s: G3 months unavailable: %s", symbol, months_data.get("error"))
        LAST_FAIL[symbol] = f"months unavailable: {months_data.get('error') or 'none listed'}"
        return None

    today = _dt.date.today()
    def _dte(m: str) -> int:
        d = _month_to_date(m)
        return abs((_dt.date.fromisoformat(d) - today).days) if d else 10_000
    # Exact-expiry mode: the month containing the requested weekly, not the
    # month nearest target_dte (they differ exactly when the short tier is
    # in play — Aug21 weekly vs the Sep monthly).
    if expiry:
        _exp_d = _dt.date.fromisoformat(expiry)
        _want_month = _exp_d.strftime("%b").upper() + _exp_d.strftime("%y")
        if _want_month not in months_data["months"]:
            log.warning("%s: requested expiry %s (month %s) not in listed months %s",
                        symbol, expiry, _want_month, months_data["months"])
            return None
        chosen_month = _want_month
    else:
        # CHOOSE INSIDE THE BAND WE ARE ABOUT TO BE JUDGED BY (24 Sep 2026).
        #
        # Consecutive monthlies are 28-35 days apart. The screen's DTE band was
        # 25-50 — twenty-five days wide, i.e. NARROWER THAN THE GAP BETWEEN
        # MONTHLIES — so for part of every cycle no monthly could satisfy it.
        # On 24 Sep the two listed monthlies were 17 Oct (23 DTE) and 20 Nov
        # (57 DTE); nearest-to-target picked October, and the DTE gate then
        # rejected it for being two days short. 75 of 82 candidates died that
        # way, on a contract WE selected, while an admissible one was listed.
        #
        # So: among months inside [dte_min, dte_max], take the one nearest
        # target_dte. Only if NONE is admissible fall back to nearest overall,
        # and let the caller's gate fail honestly — a genuine calendar fact
        # ("no listed monthly sits in the band this week") rather than an
        # artefact of our own selection order.
        _months = list(months_data["months"])
        if dte_min is not None and dte_max is not None:
            _in_band = [m for m in _months if dte_min <= _dte(m) <= dte_max]
            if _in_band:
                _months = _in_band
            else:
                log.info("%s: no listed month inside %d-%d DTE (listed: %s) — "
                         "using nearest to %dd; the DTE gate will fail and the "
                         "reason is the calendar, not the contract", symbol,
                         dte_min, dte_max,
                         ", ".join(f"{m}={_dte(m)}d" for m in _months), target_dte)
        chosen_month = min(_months, key=lambda m: abs(_dte(m) - target_dte))

    try:
        _params = {"month": chosen_month, "right": right, "maxStrikes": max_strikes}
        # The nightly capture asks IBKR for every contract afresh, so the stored
        # contract IDs (option_contract) are confirmed each night. Every other
        # caller reads the stored IDs first.
        import os as _os_fresh
        if _os_fresh.environ.get("TRADEPRO_CHAIN_FRESH", "").strip().lower() in ("1", "true", "yes"):
            _params["fresh"] = "true"
        if min_pct is not None and max_pct is not None:
            _params["minPct"], _params["maxPct"] = min_pct, max_pct
        if expiry:
            _params["expiry"] = expiry.replace("-", "")
        elif prefer_monthly:
            # ASK FOR THE MONTHLY BY DATE, not for "closest to target_dte".
            #
            # THE BUG THIS FIXES (30 Aug 2026). The month was already chosen
            # correctly — October, whose 3rd Friday at 47 days is nearest a 35
            # DTE target. But passing `targetDte` then let the SERVER re-pick
            # the closest listed expiry INSIDE that month, which is a weekly:
            # Oct 2 (33d) rather than Oct 16 (47d).
            #
            # Weeklies carry a fraction of the open interest of monthlies, and
            # the screen's liquidity gate (OI >= 250) is calibrated for
            # monthlies. Measured the same minute, same symbols:
            #
            #     SPY  weekly Sep 30  median OI 284   max 516
            #     SPY  monthly Oct 16 median OI 654   max 763   <- 2.3x deeper
            #     XOM  weekly Sep 25  median OI  29   max  95   <- fails the gate
            #
            # So the screen selected the thin expiry and then rejected it for
            # being thin. That is the whole of "the screen rejects everything
            # and I cannot tell whether the reasoning is sound" — the reasoning
            # was sound, it was being applied to the wrong contract. An external
            # review read the same OI=57 on XOM and concluded the data was
            # fabricated by a yfinance fallback; it was not. The number was real
            # and it was the WEEKLY's.
            #
            # Monthlies are also simply the right instrument for this strategy:
            # deeper books, tighter spreads, better fills.
            _monthly = _month_to_date(chosen_month)
            if _monthly:
                _params["expiry"] = _monthly.replace("-", "")
            else:
                _params["targetDte"] = target_dte
        else:
            # Let the server pick the listed expiry closest to target_dte — it
            # holds every contract per strike, so this costs no extra IBKR
            # calls and guarantees every leg describes ONE contract inside the
            # intended DTE band.
            _params["targetDte"] = target_dte
        chain_resp = _get_chain(requests, f"{base}/api/ibkr/chain/{symbol}", _params,
                                {"Authorization": f"Bearer {token}"} if token else {},
                                timeout, symbol)
        chain_resp.raise_for_status()
        data = chain_resp.json()
    except (requests.RequestException, ValueError) as e:
        log.warning("%s: G3 chain fetch failed: %s", symbol, e)
        LAST_FAIL[symbol] = f"chain request failed: {e}"
        return None
    if data.get("error"):
        log.warning("%s: G3 chain error: %s", symbol, data["error"])
        LAST_FAIL[symbol] = f"chain error: {data['error']}"
        return None
    spot = data.get("spot")
    legs = data.get("legs") or []

    # A THIN OR UNPRICED MONTHLY IS WORSE THAN A WEEKLY — fall back rather than
    # swap one failure for another. Measured 30 Aug 2026: XOM's Oct-16 monthly
    # came back with 10 legs ALL carrying open interest 0, while its Sep-25
    # weekly returned 20 legs with real OI. Preferring monthlies unconditionally
    # would therefore have made the liquidity gate fire HARDER on exactly the
    # names it was already wrongly rejecting.
    #
    # Two distinct unusable shapes, and both must be caught:
    #   too few strikes  — the 0.27-delta selection picks whatever it can reach
    #                      and labels it correctly-delta'd
    #   no usable OI     — every leg 0/None, so the liquidity gate is deciding
    #                      on absence of data rather than on illiquidity
    #
    # Counted on the PARSED legs, not the raw response: QQQ returned a raw legs
    # list that passed a length check and parsed down to a single put.
    if prefer_monthly and not expiry:
        _oi = [l.get("openInterest") for l in legs]
        _usable_oi = [x for x in _oi if x]
        _why = (f"only {len(legs)} leg(s)" if len(legs) < _MIN_MONTHLY_LEGS
                else "no leg carries open interest" if not _usable_oi else None)
        if _why:
            log.info("%s: monthly %s unusable (%s) — falling back to the expiry "
                     "nearest %dd", symbol, chosen_month, _why, target_dte)
            return _fetch_chain_g3_once(
                symbol, target_dte=target_dte, right=right,
                max_strikes=max_strikes, expiry=None, prefer_monthly=False,
                dte_min=dte_min, dte_max=dte_max,
                # THE WINDOW RIDES ALONG. Without it this retry asked for the
                # strikes nearest spot again: LLY's weekly came back -8%..+7%
                # on the first night's test of the windowed capture.
                min_pct=min_pct, max_pct=max_pct,
                api_base=api_base, api_token=api_token, timeout=timeout)

    if not spot or not legs:
        log.warning("%s: G3 chain returned no spot/legs", symbol)
        return None

    # TRUE expiry: prefer the legs' own maturityDate (served since the
    # expiry-aware chain endpoint, 13 Aug 2026) over the 3rd-Friday estimate —
    # the estimate mislabels weeklies by up to two weeks, which distorts DTE
    # and therefore annualised yield.
    #
    # And pick the expiry CLOSEST TO target_dte among those listed, not
    # whichever weekly happens to dominate the legs: a month contains several
    # weeklies, so "nearest month" alone was selecting ~22 DTE contracts for a
    # 35-DTE target and then failing the screen's own 25-50 DTE gate
    # (live-caught on SLV, 13 Aug). Legs are filtered to the chosen expiry so
    # strike selection, greeks and premium all describe ONE contract.
    _mats = sorted({str(l.get("maturityDate")) for l in legs if l.get("maturityDate")})
    if expiry:
        expiry_iso = expiry
    elif _mats:
        def _iso(m: str) -> str:
            return f"{m[:4]}-{m[4:6]}-{m[6:]}"
        def _leg_dte(m: str) -> int:
            return (_dt.date.fromisoformat(_iso(m)) - today).days
        _pick = _mats
        if dte_min is not None and dte_max is not None:
            _ok = [m for m in _mats if dte_min <= _leg_dte(m) <= dte_max]
            if _ok:
                _pick = _ok                 # same rule as the month choice above
        best = min(_pick, key=lambda m: abs(_leg_dte(m) - target_dte))
        expiry_iso = _iso(best)
        legs = [l for l in legs if str(l.get("maturityDate")) == best] or legs
    else:
        expiry_iso = _month_to_date(chosen_month) or ""
    dte = max((_dt.date.fromisoformat(expiry_iso) - today).days, 1) if expiry_iso else target_dte
    _avail = data.get("availableExpiries") or []
    available = sorted({f"{m[:4]}-{m[4:6]}-{m[6:]}" for m in _avail
                        if isinstance(m, str) and len(m) == 8}) or None

    def to_quote(leg: dict) -> OptionQuote | None:
        strike = leg.get("strike")
        if strike is None:
            return None
        # NO FALSE POSITIVES: a leg with NO market data at all (bid, ask AND
        # delta all null — the cold-quote-cache / market-closed signature) is
        # DROPPED, not zero-filled. Coercing nulls to 0.0 here is exactly the
        # fabricated $0-premium / 0-IV quote the module contract forbids: a
        # $0 bid prices a CSP at zero yield and 0 IV breaks every vol-based
        # screen downstream. A leg with a real quote on ONE side (deep OTM
        # often has ask but no bid) keeps 0.0 on the silent side — that IS
        # the market saying "no bid", not missing data.
        bid, ask, delta = leg.get("bid"), leg.get("ask"), leg.get("delta")
        prior_close = leg.get("priorClose")
        if bid is None and ask is None and delta is None and prior_close is None:
            return None
        iv_pct = leg.get("impliedVolPct")
        return OptionQuote(
            kind="put" if leg.get("right") == "P" else "call",
            strike=float(strike),
            bid=float(bid or 0.0),
            ask=float(ask or 0.0),
            iv=(float(iv_pct) / 100.0) if iv_pct is not None else 0.0,
            # None stays None (source didn't serve OI — gate says "unavailable");
            # int() only on a REAL number. `or 0` here fabricated "OI 0 —
            # illiquid" on names with 20k+ true OI (AAPL, verified 9 Aug 2026).
            open_interest=(int(leg["openInterest"])
                           if leg.get("openInterest") is not None else None),
            prior_close=(float(prior_close) if prior_close is not None else None),
            delta=(float(delta) if delta is not None else None),
        )

    puts = [q for leg in legs if leg.get("right") == "P" and (q := to_quote(leg))]
    calls = [q for leg in legs if leg.get("right") == "C" and (q := to_quote(leg))]
    if not puts and not calls:
        log.warning(
            "%s: G3 chain had %d leg(s) but none carried quote data "
            "(bid/ask/delta all null — cold quote cache or market closed); "
            "returning None, not a fabricated chain", symbol, len(legs))
        return None

    # ── Quote capture (owner, 13 Aug 2026: "start storing data from now
    # on — this data will be quite key for our company"). IBKR serves no
    # history for expired contracts; the only honest future options
    # backtest runs on quotes captured while they were alive. ONE capture
    # point — every G3 consumer (screen, symbol lab, straddle scanner)
    # persists automatically. Fail-soft (a capture outage must never break
    # a screen) but NEVER silent: first failure per process logs a loud
    # warning + central run_log entry. Kill-switch: TRADEPRO_OPTION_QUOTE_CAPTURE=0.
    import os as _os
    if _os.environ.get("TRADEPRO_OPTION_QUOTE_CAPTURE", "1").strip().lower() not in ("0", "false", "no", "off"):
        try:
            rows = []
            for leg in legs:
                if leg.get("strike") is None or leg.get("right") not in ("P", "C"):
                    continue
                if leg.get("bid") is None and leg.get("ask") is None and leg.get("delta") is None:
                    continue    # quoteless leg — nothing worth storing
                _m = leg.get("maturityDate")
                leg_expiry = (f"{_m[:4]}-{_m[4:6]}-{_m[6:]}"
                              if isinstance(_m, str) and len(_m) == 8 else expiry_iso)
                if not leg_expiry:
                    continue
                iv_pct = leg.get("impliedVolPct")
                rows.append({
                    "symbol": symbol, "expiry": leg_expiry,
                    "strike": float(leg["strike"]), "right": leg["right"],
                    "bid": leg.get("bid"), "ask": leg.get("ask"),
                    "delta": leg.get("delta"),
                    "iv": (float(iv_pct) / 100.0) if iv_pct is not None else None,
                    "openInterest": (int(leg["openInterest"])
                                     if leg.get("openInterest") is not None else None),
                    "spot": float(spot), "source": "g3_chain",
                })
            if rows:
                requests.post(f"{base}/api/options/quotes-daily", json={"rows": rows},
                              headers={"Authorization": f"Bearer {token}"} if token else {},
                              timeout=15).raise_for_status()
        except Exception as e:  # noqa: BLE001 — fail-soft, never silent
            global _CAPTURE_WARNED
            if not _CAPTURE_WARNED:
                _CAPTURE_WARNED = True
                log.warning("option-quote capture FAILING (%s) — the future-backtest "
                            "dataset is not growing this run", e)
                try:
                    from ...run_log import log_run
                    log_run("option-quote-capture", "store", "warn",
                            error=f"capture failing: {e}")
                except Exception:  # noqa: BLE001
                    pass

    return OptionChain(
        symbol=symbol, spot=float(spot), expiry=expiry_iso or chosen_month, dte=dte,
        calls=calls, puts=puts, available_expiries=available,
    )


_CAPTURE_WARNED = False


__all__ = ["fetch_chain_g3"]


def fetch_chain_g3(
    symbol: str,
    *,
    target_dte: int = 35,
    right: str = "P",
    max_strikes: int = 20,
    expiry: str | None = None,
    prefer_monthly: bool = True,
    dte_min: int | None = None,
    dte_max: int | None = None,
    min_pct: float | None = None,  # strike WINDOW as fractions of spot (e.g. -0.27, 0.05);
    max_pct: float | None = None,  # None = the strikes nearest spot (ChainStrikeSelect)
    api_base: str | None = None,
    api_token: str | None = None,
    timeout: float = 30.0,
) -> OptionChain | None:
    """Prefer an expiry inside the caller's DTE band, but never return NOTHING
    just to honour it.

    THE SECOND HALF OF THE 24 Sep 2026 FIX, and the reason the first half alone
    was wrong. Making selection band-aware correctly steered XOM off the 22-DTE
    October monthly and onto the 57-DTE November one — which turned out to be
    UNTRADEABLE: zero open interest on every leg, every quote null. The screen
    went from "a usable chain the DTE gate rejects" to "no chain at all", which
    is strictly worse: a blocked row at least states a reason.

    An in-band contract that does not trade is not a better answer than an
    out-of-band one that does. So the band is a PREFERENCE: try it, and if it
    yields nothing usable, fall back to nearest-to-target and let the caller's
    gate judge what actually exists. The liquidity checks inside the core
    already decide "usable"; this only decides which expiry to ask about first.
    """
    kw = dict(target_dte=target_dte, right=right, max_strikes=max_strikes,
              expiry=expiry, prefer_monthly=prefer_monthly,
              min_pct=min_pct, max_pct=max_pct,
              api_base=api_base, api_token=api_token, timeout=timeout)
    banded = dte_min is not None and dte_max is not None and not expiry
    if banded:
        out = _fetch_chain_g3_once(symbol, dte_min=dte_min, dte_max=dte_max, **kw)
        if out is not None:
            return out
        log.info("%s: no usable chain inside %d-%d DTE — retrying without the "
                 "band. A tradeable out-of-band contract beats none at all; "
                 "the caller's DTE gate still judges what comes back.",
                 symbol, dte_min, dte_max)
    return _fetch_chain_g3_once(symbol, **kw)
