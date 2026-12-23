"""Paced option-chain capture from Yahoo — the stopgap while OPRA is unsubscribed.

WHY THIS EXISTS
---------------
Every OPTIONS market-data field from IBKR is dark on this account: bid/ask,
open interest, IV (field 7283 returns the literal string "N/A") and dividend
yield (7286 absent) — while every UNDERLYING field works fine. That is the
signature of a missing OPRA entitlement, not a bug, and no amount of fallback
engineering fixes an absent subscription. The wheel board consequently shows
0 eligible with 68 rows blocked on "open interest unavailable" and 63 on
"bid-ask spread unavailable".

Yahoo publishes the same fields for free — bid, ask, openInterest,
impliedVolatility — and `quant_engine/options/chains.py` already parses exactly
those. The only obstacle is that Yahoo rate-limits aggressively, and the screen
hammers it 82 times a run.

Owner, 17 Aug 2026: *"if we rate limited we do at slow pace — we have time; we
not do algo intraday trading where time is critical."* Correct, and it is the
same reasoning already applied to IBKR pacing (9255cc5): a background capture
has no deadline, so spending minutes per symbol to get real data beats getting
none.

WHAT IT DOES
------------
Walks the universe slowly, pulls each chain once, and upserts the legs into
`option_quote_daily`.

THE SCREEN NO LONGER READS THIS FOR OPEN INTEREST (21 Oct 2026). With OPRA
enabled the chain serves OI directly — MSFT 37/40 legs, KO 34/40, measured
with the market shut — so `resolve_open_interest` takes it from the chain or
reports it unavailable, and the `own_capture` fallback is gone. Leaving this
sentence saying otherwise would be the kind of comment that describes a path
which no longer exists, which this desk has been burned by before.

The store itself is still live and still read: lane_sentry, preearnings_watch
and the MCP quote tool all use it, and chains_g3 writes to it during ordinary
screen runs. What changed is who reads it for the liquidity gate, not whether
it is worth keeping.

Provenance is preserved: rows are written with source='yfinance_chain', never
'g3_chain'. A Yahoo quote and an IBKR quote must never be indistinguishable —
that is the rule this whole codebase has been converging on.

BACKOFF
-------
Rate-limit errors are not failures to retry immediately; they are the server
saying "later". On a 429 the pace DOUBLES for the rest of the run and the
symbol is skipped rather than retried in a tight loop, which is what earned the
limit in the first place.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import logging
import os
import math
import sys
import time
from datetime import date

log = logging.getLogger("tradepro.option_chain_capture")

DEFAULT_PACE_S = 20.0
MAX_PACE_S = 300.0


# The capture is only MEANINGFUL after the options close. Yahoo clears
# openInterest/bid/ask for the new session during pre-market, so a run at
# 09:54 UTC returns chains with every liquidity field null — which is exactly
# what happened on 27 Aug 2026: the 22:15 slot was missed (the Mac's battery
# died overnight), launchd caught the job up on the next maintenance wake, and
# the catch-up wrote a snapshot with OI dark on 70 of 81 symbols. The screen
# then blocked 42 rows on "Open interest < 250" and reported 0 eligible, which
# reads as "the market is illiquid" rather than "we captured at the wrong hour".
#
# A missed night is honest; a dark snapshot presented as a capture is not.
CAPTURE_OPEN_ET = 16.5    # 16:30 ET — 15 min after the 16:15 options close
CAPTURE_SHUT_ET = 4.0     # 04:00 ET — before pre-market repopulates the chain

# Floor for "did this run actually collect liquidity data". Well below the
# healthy rate (24 Aug: 82/82) and well above a dark run (27 Aug: 11/81), so it
# separates the two without flagging an ordinary patchy night.
MIN_OI_COVERAGE = 0.50

# Hard wall-clock ceiling for one capture run. At 20s pace x 82 symbols the job
# takes ~27 minutes, so this is generous by an order of magnitude and only ever
# fires on a systemic stall.
#
# It fired for real on 27 Aug 2026: the run started at its 22:15 slot and was
# still fetching at 20:38 the FOLLOWING evening -- 22 hours, straight through
# the trading day, stamping capture_date with the date it started and heading
# for a collision with the next night's run. The per-call timeout (the root
# cause, fixed in yahoo_session) is the real repair; this is the backstop, so
# that whatever hangs next cannot eat a whole day unnoticed.
MAX_RUN_S = float(os.environ.get("TRADEPRO_CAPTURE_MAX_RUN_S", 3 * 3600))


def _in_capture_window(now=None) -> tuple[bool, str]:
    """Is NOW inside the post-close window where Yahoo serves real OI?"""
    from datetime import datetime as _dtm
    from zoneinfo import ZoneInfo
    et = (now or _dtm.now(ZoneInfo("America/New_York"))).astimezone(
        ZoneInfo("America/New_York"))
    hr = et.hour + et.minute / 60.0
    ok = hr >= CAPTURE_OPEN_ET or hr < CAPTURE_SHUT_ET
    return ok, f"{et:%Y-%m-%d %H:%M} ET"


def quote_session_date(now=None) -> date:
    """The US session the quotes on screen belong to at `now`.

    Before 04:00 ET that is the previous trading day; on a weekend or holiday,
    the last trading day before it. The store used to stamp the server's UTC
    date, so every row written after midnight UTC was filed a day late: Friday
    11 Dec 2026's closes sat under Saturday 12 Dec."""
    from zoneinfo import ZoneInfo
    from ..paper.market_hours import is_us_equity_trading_day
    et = (now or _dt.datetime.now(_dt.timezone.utc)).astimezone(ZoneInfo("America/New_York"))
    noon = et.replace(hour=12, minute=0, second=0, microsecond=0)
    if et.hour + et.minute / 60.0 < CAPTURE_SHUT_ET:
        noon -= _dt.timedelta(days=1)
    while not is_us_equity_trading_day(noon):
        noon -= _dt.timedelta(days=1)
    return noon.date()


def closing_session(captured_at) -> date | None:
    """The session whose CLOSING quotes a row captured at this moment holds, or
    None when it was read while that day's quotes were still moving (04:00 to
    16:30 New York on a trading day).

    The stored `capture_date` cannot answer this. Rows written after midnight
    UTC before 16 Dec 2026 carry the next day's date, and the intraday screens
    write live quotes into the same table under the same date as the evening."""
    from zoneinfo import ZoneInfo
    from ..paper.market_hours import is_us_equity_trading_day
    at = captured_at if isinstance(captured_at, _dt.datetime) else \
        _dt.datetime.fromisoformat(str(captured_at).strip().replace("Z", "+00:00"))
    if at.tzinfo is None:
        at = at.replace(tzinfo=_dt.timezone.utc)
    et = at.astimezone(ZoneInfo("America/New_York"))
    hr = et.hour + et.minute / 60.0
    if CAPTURE_SHUT_ET <= hr < CAPTURE_OPEN_ET and is_us_equity_trading_day(et):
        return None
    return quote_session_date(at)


def as_closing_quotes(quotes: list[dict]) -> list[dict]:
    """Stored rows re-dated to the session they really belong to, without the
    ones read mid-session. A row with no readable capture time keeps its date."""
    out = []
    for q in quotes:
        at = q.get("captured_at_utc")
        if not at:
            out.append(q)
            continue
        try:
            session = closing_session(at)
        except ValueError:
            out.append(q)
            continue
        if session is not None:
            out.append({**q, "capture_date": session.isoformat()})
    return out


def held_for_session(symbols: list[str], session: date, *, read=None) -> set[str]:
    """Names that already hold this session's closing quotes: a put with
    a bid and an ask read after that close. A name whose read
    fails counts as missing; capturing it twice is harmless, skipping it is not."""
    if read is None:
        import requests
        from .push_to_api import load_credentials
        base, token = load_credentials()

        def read(sym: str) -> list[dict]:
            r = requests.get(f"{base.rstrip('/')}/api/options/quotes-daily/{sym}", params={"days": 5},
                             headers={"Authorization": f"Bearer {token}"} if token else {}, timeout=30)
            r.raise_for_status()
            return r.json().get("quotes") or []
    held: set[str] = set()
    for sym in symbols:
        try:
            rows = [q for q in as_closing_quotes(read(sym))
                    if str(q.get("capture_date"))[:10] == session.isoformat()]
        except Exception as exc:  # noqa: BLE001
            log.warning("%s: stored quotes not read, treated as missing: %s", sym, str(exc)[:100])
            continue
        if any(str(q.get("right")).upper() == "P" and (q.get("bid") or 0) > 0 and (q.get("ask") or 0) > 0
               for q in rows):
            held.add(sym)
    return held


API_WAIT_S = 20 * 60.0


def api_reachable(*, wait_s: float = API_WAIT_S, probe=None, clock=time.time, sleep=time.sleep) -> bool:
    """Wait for the desk's API before walking the list.

    15 Dec 2026: the run started with no network. The owner's settings could
    not be read, so it silently fell back to a shorter list in another order,
    then spent 40 minutes a name failing on it. With no API nothing can be
    stored either, so there is no reason to start."""
    if probe is None:
        import requests
        from .push_to_api import load_credentials
        base, token = load_credentials()

        def probe() -> bool:
            # The setting the run reads next. Below 500 = the host and its database answer.
            return requests.get(f"{base.rstrip('/')}/api/settings-kv/{EXTRA_SYMBOLS_KEY}",
                                headers={"Authorization": f"Bearer {token}"} if token else {},
                                timeout=15).status_code < 500
    began = clock()
    while True:
        try:
            if probe():
                return True
        except Exception as exc:  # noqa: BLE001
            log.warning("API not reachable yet: %s", str(exc)[:120])
        if clock() - began >= wait_s:
            return False
        sleep(30)


def publish_spread_list() -> int:
    """Rebuild the spread list from the quotes just stored. Cloud only: the
    Mac's bar cache goes stale, and a list published from it is wrong."""
    if (os.environ.get("JOBS_COMMIT") or "unknown") == "unknown":
        print("spread list NOT published: this is not the cloud image", flush=True)
        return 1
    from . import spread_candidates as _list
    return int(_list.main(["--push"]) or 0)


def stop_reason(started_wall: float, *, force: bool = False, now_wall: float | None = None) -> str | None:
    """Why the run must stop before its next symbol, or None.

    WALL time, not time.monotonic(): on macOS the monotonic clock does not
    advance while the machine sleeps. On 15 Dec 2026 the Mac slept mid-run, so
    the 3 h ceiling never fired and the run resumed the next day, writing
    pre-market quotes as a capture and loading the IBKR session until it
    answered 429 an hour before the open."""
    elapsed = (time.time() if now_wall is None else now_wall) - started_wall
    if elapsed > MAX_RUN_S:
        return (f"DEADLINE: {elapsed / 3600:.1f}h elapsed (cap {MAX_RUN_S / 3600:.1f}h). "
                "A run this slow is a stall, not a slow network")
    in_window, et_now = _in_capture_window()
    if not in_window and not force:
        return f"WINDOW CLOSED: it is {et_now}. Quotes from here on are not the session's close"
    return None


def _scrub_nan(rows: list[dict]) -> tuple[list[dict], int]:
    """Replace NaN/Inf with None so one bad field cannot discard a whole symbol.

    ONE NaN KILLED THE ENTIRE PAYLOAD. json.dumps emits a bare `NaN` token,
    which is not valid JSON, so the API rejected the request and the symbol
    stored NOTHING — while the run printed a tick and a leg count beside it:

        ✓ IWM    156 legs (OI 152, bid/ask 154) → upserted 0

    On 16 Sep that was 136 symbols and 125 push errors in a single run: the
    MAJORITY of the capture was being discarded, which is why there was no
    option history to study. A missing greek on one leg is a gap; losing the
    other 155 legs because of it is a bug.
    """
    import math
    cleaned, scrubbed = [], 0
    for row in rows:
        out = {}
        for k, v in row.items():
            if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
                out[k] = None
                scrubbed += 1
            else:
                out[k] = v
        cleaned.append(out)
    return cleaned, scrubbed


#: A dropped connection is not a rejection. Legs already fetched from IBKR
#: are expensive — the strangle roots keep no history to absorb a lost
#: night, so throwing them away on one blip fails the whole run.
_PUSH_ATTEMPTS = 3
_PUSH_BACKOFF_S = 4


def _post_rows(rows: list[dict]) -> int:
    """Batch-upsert captured legs. Best-effort: a push failure must not lose the
    rest of the run."""
    if not rows:
        return 0
    rows, _scrubbed = _scrub_nan(rows)
    if _scrubbed:
        log.info("scrubbed %d non-finite value(s) before push — the row survives, "
                 "the field is null", _scrubbed)
    try:
        import requests
        from .push_to_api import load_credentials
        base, token = load_credentials()
        if not base:
            log.warning("no API base — captured %d rows cannot be persisted", len(rows))
            return 0
        # RETRY WHAT IS TRANSIENT (27 Sep 2026). This had a single attempt, so
        # one dropped connection threw away legs that had already been fetched
        # — and for the strangle roots, which keep no history to absorb a lost
        # night, that fails the whole run. On 26 Sep QQQ@7d and ^XSP@21d both
        # fetched legs and stored nothing, and the desk read BROKEN as a result.
        #
        # Same rule as the bar push: a ConnectionError or a 5xx means the write
        # did not happen and MAY succeed on retry; a 4xx means the server
        # understood us and said no, and retrying that is a slower failure that
        # hides a real rejection.
        r = None
        last: Exception | str | None = None
        for attempt in range(1, _PUSH_ATTEMPTS + 1):
            try:
                r = requests.post(
                    f"{base.rstrip('/')}/api/options/quotes-daily",
                    json={"rows": rows, "captureDate": quote_session_date().isoformat()},
                    headers={"Authorization": f"Bearer {token}"} if token else {},
                    timeout=60)
            except requests.RequestException as exc:
                last, r = exc, None
            else:
                if r.status_code == 200:
                    break
                if r.status_code < 500:
                    log.warning("quote push REJECTED HTTP %s: %s — not retried, "
                                "the server understood us and said no",
                                r.status_code, r.text[:200])
                    return 0
                last, r = f"HTTP {r.status_code}", None
            if attempt < _PUSH_ATTEMPTS:
                wait = _PUSH_BACKOFF_S * (2 ** (attempt - 1))
                log.warning("quote push attempt %d/%d failed (%s) — retrying in %ds",
                            attempt, _PUSH_ATTEMPTS, str(last)[:90], wait)
                time.sleep(wait)
        if r is None:
            log.warning("quote push failed after %d attempts (%s) — %d fetched "
                        "legs are being discarded", _PUSH_ATTEMPTS,
                        str(last)[:120], len(rows))
            return 0
        return int((r.json() or {}).get("upserted") or 0)
    except Exception as exc:  # noqa: BLE001
        log.warning("quote push error: %s", exc)
        return 0


#: IBKR FIRST, YAHOO ONLY AS THE FALLBACK (owner, 5 Dec 2026: "I have invested
#: so much in infra that I need our data to be robust and Yahoo only as
#: fallback"). This lane was built in August when IBKR served no option field
#: on this account. It has since October; the lane was never switched, so 36
#: of 46 spread candidates on 4 Dec were priced off Yahoo end-of-day quotes.
#:
#: A right is taken from IBKR when its chain has at least this many legs with
#: both a bid and an ask. Fewer than that and the right falls back to Yahoo,
#: and the run says which names and why.
MIN_IBKR_TWO_SIDED = 6
#: The strike window asked of IBKR per right, as fractions of spot: puts from
#: 27% below to 5% above, calls the mirror. Wide enough for a spread 3–25% out.
IBKR_WINDOW = {"P": (-0.27, 0.05), "C": (-0.05, 0.27)}
IBKR_MAX_STRIKES = 40


def ibkr_rows(chain, right: str, symbol: str) -> list[dict]:
    """One right of an IBKR chain, shaped for the store. Pure."""
    rows = []
    for q in (chain.puts if right == "P" else chain.calls) or []:
        if not (q.bid or q.ask or q.open_interest or q.iv):
            continue
        rows.append({
            "symbol": symbol, "expiry": chain.expiry, "strike": float(q.strike), "right": right,
            "bid": float(q.bid) if q.bid else None, "ask": float(q.ask) if q.ask else None,
            "iv": float(q.iv) if q.iv else None,
            "delta": float(q.delta) if q.delta is not None else None,    # IBKR's own greek
            "openInterest": int(q.open_interest) if q.open_interest is not None else None,
            "spot": float(chain.spot), "source": "g3_chain",
        })
    return rows


def two_sided(rows: list[dict]) -> int:
    return sum(1 for r in rows if r.get("bid") and r.get("ask"))


SESSION_DOWN_MARKS = ("auth", "cooldown", "never warmed", "not authenticated", "no session")
SESSION_WAIT_S = 60.0          # the IBKR session is down: wait this long, then ask once more
MAX_SESSION_WAITS = 10         # per run — after that the run stops waiting and says so
_session_waits = 0


def session_down(reason: str | None) -> bool:
    """Is this failure the IBKR SESSION (auth cooldown, stream not warm), not the name?"""
    r = (reason or "").lower()
    return any(m in r for m in SESSION_DOWN_MARKS)


def capture_symbol_ibkr(symbol: str, *, target_dte: int, rights: str = "PC",
                        fetch=None, wait=None, prefer_monthly: bool | None = None,
                        window: dict | None = None,
                        min_two_sided: int | None = None) -> tuple[list[dict], dict[str, str]]:
    """IBKR legs for every right that is usable, and for each right that is
    not, the reason. → (rows, {right: why Yahoo is needed}).

    When IBKR's own reason is the SESSION (auth cooldown, stream not warm), the
    name is asked once more after a wait — up to MAX_SESSION_WAITS times a run —
    before Yahoo is used: a session that is down for two minutes must not send
    the whole list to the fallback."""
    global _session_waits
    from ..quant_engine.options import chains_g3 as _g3
    if fetch is None:
        fetch = _g3.fetch_chain_g3
    wait = wait or time.sleep
    rows, why = [], {}
    for right in rights:
        lo, hi = (window or IBKR_WINDOW)[right]

        def ask():
            _g3.LAST_FAIL.pop(symbol, None)
            kw = {} if prefer_monthly is None else {"prefer_monthly": prefer_monthly}
            return fetch(symbol, target_dte=target_dte, right=right, max_strikes=IBKR_MAX_STRIKES,
                         min_pct=lo, max_pct=hi, timeout=90.0, **kw)
        try:
            chain = ask()
            if chain is None and session_down(_g3.LAST_FAIL.get(symbol)) and _session_waits < MAX_SESSION_WAITS:
                _session_waits += 1
                wait(SESSION_WAIT_S)
                chain = ask()
        except Exception as exc:  # noqa: BLE001 — an IBKR failure is a reason, not a crash
            why[right] = f"IBKR error: {str(exc)[:80]}"
            continue
        if chain is None or not chain.expiry or chain.spot <= 0:
            reason = _g3.LAST_FAIL.get(symbol)
            why[right] = ("IBKR SESSION DOWN: " if session_down(reason) else "IBKR returned no chain: ") + (
                reason or "no reason given")[:140]
            continue
        got = ibkr_rows(chain, right, symbol)
        n = two_sided(got)
        need = MIN_IBKR_TWO_SIDED if min_two_sided is None else min_two_sided
        if n < need:
            why[right] = f"IBKR quoted both sides on {n} of {len(got)} legs (need {need})"
            continue
        rows += got
    return rows, why


EXTRA_DTES = (21,)             # a second, nearer expiry per name (IBKR only, never Yahoo)
EXTRA_PASS_MAX_S = 25 * 60.0   # the second pass stops here so the 23:15 UTC list job is not kept waiting


def second_expiry_pass(symbols: list[str], primary_expiries: dict[str, set], *, dtes=EXTRA_DTES, rights: str = "PC",
                       capture=None, post=None, clock=time.time, budget_s: float = EXTRA_PASS_MAX_S) -> dict:
    """A second expiry for names IBKR already served, AFTER every name has its
    first. The spread list could only compare pairs inside the one expiry the
    capture stored (owner's agent, 5 Dec 2026: the pair it preferred was a week
    later and was never in the data). IBKR only — a name IBKR cannot serve keeps
    its one expiry; the fallback is not asked twice. Stops at `budget_s`.
    → {"asked", "added", "same_expiry", "none", "legs", "stopped_at_budget"}."""
    capture = capture or capture_symbol_ibkr
    post = post or _post_rows
    out = {"asked": 0, "added": 0, "same_expiry": 0, "none": 0, "legs": 0, "stopped_at_budget": False}
    t0 = clock()
    for sym in symbols:
        if clock() - t0 > budget_s:
            out["stopped_at_budget"] = True
            break
        out["asked"] += 1
        have = set(primary_expiries.get(sym) or ())
        new: list[dict] = []
        for d in dtes:
            try:
                rows, _why = capture(sym, target_dte=d, rights=rights, prefer_monthly=False)
            except Exception as exc:  # noqa: BLE001 — the second expiry is extra; never fails the run
                log.warning("%s: second expiry not captured: %s", sym, str(exc)[:100])
                rows = []
            fresh = [r for r in rows if r.get("expiry") not in have]
            if rows and not fresh:
                out["same_expiry"] += 1
            new += fresh
            have |= {r.get("expiry") for r in fresh}
        if not new:
            if not rows:
                out["none"] += 1
            continue
        if post(new):
            out["added"] += 1
            out["legs"] += len(new)
            primary_expiries.setdefault(sym, set()).update(r.get("expiry") for r in new)
    return out


# ── every captured name holds an expiry the spread list can use ───────────
#
# Owner spec SPREAD_CANDIDATES_COVERAGE_AND_LIVE_RUN §4 (Fix B). On 21 Dec 2026
# two names were scanned and held only a March expiry. Found 23 Dec: IBKR had
# returned "no contracts" for the January month in the main pass, each right is
# asked once there, the Yahoo fallback resolved to a far expiry, and the second
# pass asks only names IBKR served. Nothing checked what was left.

USABLE_DTE = (14, 60)          # spread_candidates.MIN_DTE / MAX_DTE
USABLE_ASK_DTES = (35, 21)
USABLE_PASS_MAX_S = 15 * 60.0


def _dte(expiry, session: date) -> int | None:
    try:
        return (date.fromisoformat(str(expiry)[:10]) - session).days
    except ValueError:
        return None


def lacks_usable_expiry(expiries, session: date) -> bool:
    return not any(d is not None and USABLE_DTE[0] <= d <= USABLE_DTE[1] for d in (_dte(e, session) for e in expiries or ()))


def usable_expiry_pass(expiries: dict[str, set], session: date, *, rights: str = "PC", capture=None, post=None,
                       clock=time.time, budget_s: float = USABLE_PASS_MAX_S) -> dict:
    """After every name's capture: a name with no stored expiry 14 to 60 days out is asked of
    IBKR again, weeklies allowed, at 35 and then 21 days. Only rows inside the window are stored.
    A name that still has none is `no_expiry` (the spread list reports it as not priced).
    → {"checked", "lacking", "fixed", "no_expiry": {sym: expiries held}, "legs", "not_asked"}."""
    capture = capture or capture_symbol_ibkr
    post = post or _post_rows
    out = {"checked": len(expiries), "lacking": [], "fixed": [], "no_expiry": {}, "legs": 0, "not_asked": []}
    t0 = clock()
    for sym, held in expiries.items():
        if not lacks_usable_expiry(held, session):
            continue
        out["lacking"].append(sym)
        if clock() - t0 > budget_s:
            out["not_asked"].append(sym)
            out["no_expiry"][sym] = sorted(str(e)[:10] for e in held)
            continue
        good: list[dict] = []
        for d in USABLE_ASK_DTES:
            try:
                rows, _why = capture(sym, target_dte=d, rights=rights, prefer_monthly=False)
            except Exception as exc:  # noqa: BLE001 — named below as no_expiry, never a crash
                log.warning("%s: usable expiry not captured at %s days: %s", sym, d, str(exc)[:100])
                rows = []
            good = [r for r in rows if not lacks_usable_expiry([r.get("expiry")], session)]
            if good:
                break
        if good and post(good):
            out["fixed"].append(sym)
            out["legs"] += len(good)
            held.update(r.get("expiry") for r in good)
        else:
            out["no_expiry"][sym] = sorted(str(e)[:10] for e in held)
    return out


def capture_symbol_ibkr_first(symbol: str, *, target_dte: int, rights: str = "PC",
                              ibkr=capture_symbol_ibkr, yahoo=None) -> tuple[list[dict], str, dict]:
    """IBKR for every right it can serve; Yahoo ONLY for the rights it cannot.
    → (rows, status, {"ibkr": rights, "yahoo": rights, "why": {right: reason}})."""
    yahoo = yahoo or capture_symbol
    rows, why = ibkr(symbol, target_dte=target_dte, rights=rights)
    src = {"ibkr": "".join(r for r in rights if r not in why), "yahoo": "", "why": why}
    status = "ok" if rows else "empty"
    if why:
        need = "".join(why)
        y_rows, y_status = yahoo(symbol, target_dte=target_dte, rights=need)
        if y_rows:
            rows += y_rows
            src["yahoo"] = need
            status = "ok"
        elif not rows:
            status = y_status          # rate_limited / empty / no_spot — the caller backs off on it
        else:
            src["why"] = {r: f"{w}; Yahoo: {y_status}" for r, w in why.items()}
    return rows, status, src


def capture_symbol(symbol: str, *, target_dte: int, rights: str = "PC") -> tuple[list[dict], str]:
    """Fetch one chain FROM YAHOO and shape its legs for the store. Returns (rows, status).
    The fallback: the walk calls capture_symbol_ibkr_first."""
    from ..quant_engine.options.black_scholes import BlackScholesPricer
    from ..quant_engine.options.chains import fetch_chain_result

    pricer = BlackScholesPricer(
        risk_free_rate=float(os.environ.get("TRADEPRO_RISK_FREE_RATE", "0.04")))
    chain, reason = fetch_chain_result(symbol, target_dte=target_dte, pricer=pricer)
    if chain is None:
        # Propagate the REASON so the caller can back off on a rate limit
        # instead of treating it as an ordinary missing chain.
        return [], reason
    if not chain.expiry or chain.spot <= 0:
        return [], "no_spot"

    rows: list[dict] = []
    legs = []
    if "P" in rights:
        legs += [(q, "P") for q in (chain.puts or [])]
    if "C" in rights:
        legs += [(q, "C") for q in (chain.calls or [])]
    for q, right in legs:
        # Only persist a leg that carries something the screen actually needs.
        # A row of all-nulls is noise that makes coverage look better than it is.
        if not (q.bid or q.ask or q.open_interest or q.iv):
            continue
        rows.append({
            "symbol": symbol, "expiry": chain.expiry, "strike": float(q.strike),
            "right": right,
            "bid": float(q.bid) if q.bid else None,
            "ask": float(q.ask) if q.ask else None,
            "iv": float(q.iv) if q.iv else None,
            # Delta computed at capture via the SAME pricer that shaped the
            # chain — yfinance serves none, and without delta the 25Δ risk
            # reversal (and any moneyness cut) is uncomputable downstream.
            "delta": (_bs_delta(float(chain.spot), float(q.strike),
                                max(1, ((_dt.date.fromisoformat(str(chain.expiry)[:10])
                                         if not hasattr(chain.expiry, 'toordinal')
                                         else chain.expiry) - _dt.date.today()).days),
                                float(q.iv), right) if q.iv else None),
            "openInterest": int(q.open_interest) if q.open_interest is not None else None,
            "spot": float(chain.spot),
            # NEVER 'g3_chain'. A Yahoo quote and an IBKR quote must not be
            # indistinguishable in the store.
            "source": "yfinance_chain",
        })
    return rows, "ok" if rows else "empty"



def _bs_delta(spot: float, strike: float, dte_days: int, iv: float,
              right: str, r: float = 0.04) -> float | None:
    """Black-Scholes delta from the leg's own IV (N(d1); puts N(d1)-1)."""
    import math
    try:
        t = dte_days / 365.0
        d1 = (math.log(spot / strike) + (r + 0.5 * iv * iv) * t) / (iv * math.sqrt(t))
        nd1 = 0.5 * (1.0 + math.erf(d1 / math.sqrt(2.0)))
        return round(nd1 if right == "C" else nd1 - 1.0, 3)
    except (ValueError, ZeroDivisionError):
        return None

#: Settings-kv list of extra names to capture, owner-editable without a
#: deploy. Names come from spread_check / income work on names outside every
#: other list (S, NTSK and DOCU had NO captured chain on 4 Dec 2026).
EXTRA_SYMBOLS_KEY = "option_capture_extra_symbols"


def _income_universe(*, kv=None, settings=None, leaders=None) -> tuple[list[str], str]:
    """The names the income scan judges, plus the owner's extra list.

    WHY (5 Dec 2026). This lane walked the wheel sleeve and the watch list
    only. The income scan reads LIVE IBKR chains and stores nothing, so any
    income name outside the sleeve built no history at all — and the sleeve
    was capped at the 100 largest names on 28 Oct (#331), which is the day
    NET, BMY and MRNA stopped being captured. Nothing broke; they fell off
    the list. Without history there is no real-chain test of a name and
    `spread_check` has nothing to compare against.

    Order: the income seed, its index symbols, today's sector leaders (when
    the owner switch is on), then the extra list. Each source is fail-soft —
    a dead settings read must not cost the wheel walk — and the note says
    which ones were read, so a missing source is visible in the log.

    `kv`, `settings`, `leaders` are injectable for tests.
    """
    names: list[str] = []
    parts: list[str] = []

    def add(src: str, xs) -> None:
        got = [str(x).strip().upper() for x in (xs or []) if str(x).strip()]
        new = [x for x in got if x not in names]
        names.extend(new)
        parts.append(f"{src} {len(new)}")

    base = token = None
    if kv is None or settings is None or leaders is None:
        try:
            from .push_to_api import load_credentials
            base, token = load_credentials()
        except Exception as exc:  # noqa: BLE001
            return [], f"NOT READ (no credentials: {str(exc)[:60]}) — wheel and watch names only"
    try:
        if settings is None:
            from ..income_spreads import settings as _settings
            settings = _settings(base, token)
        add("seed", settings.get("single_name_seed"))
        add("index", settings.get("index_symbols"))
    except Exception as exc:  # noqa: BLE001
        parts.append(f"income settings NOT READ ({str(exc)[:60]})")
        settings = settings or {}
    try:
        if leaders is None:
            from ..income_spreads import sector_leader_names
            leaders = [n for n, _, _ in sector_leader_names(base, token, settings, set(names))]
        add("sector leaders", leaders)
    except Exception as exc:  # noqa: BLE001
        parts.append(f"sector leaders NOT READ ({str(exc)[:60]})")
    try:
        if kv is None:
            from ..income_spreads import _kv_get
            extra = _kv_get(base, token, EXTRA_SYMBOLS_KEY)
        else:
            extra = kv(EXTRA_SYMBOLS_KEY)
        if isinstance(extra, str):
            import json as _json
            extra = _json.loads(extra)
        add(f"extra ({EXTRA_SYMBOLS_KEY})", extra if isinstance(extra, list) else [])
    except Exception as exc:  # noqa: BLE001
        parts.append(f"{EXTRA_SYMBOLS_KEY} NOT READ ({str(exc)[:60]})")
    return names, f"{len(names)} names: " + ", ".join(parts)


CONTRACT_DTES = (35, 21)        # spread_candidates_live.TARGET_DTES: the four chain reads a live name makes
CONTRACT_CONFIRMED_H = 20       # an ID confirmed within this many hours counts as tonight's
CONTRACT_PACE_S = 1.0
CONTRACT_PASS_MAX_S = 40 * 60.0
CONTRACT_RATE_WAIT_S = 600.0    # IBKR holds a rate-limited client off for about ten minutes


def resolve_contracts_pass(names: list[str], *, ask=None, sleep=time.sleep, clock=time.time,
                           budget_s: float = CONTRACT_PASS_MAX_S, pace_s: float = CONTRACT_PACE_S) -> dict:
    """LIVE_QUOTES_FAST_READ_V1 Part A, step 4. After the capture, every owner name's contract
    IDs are confirmed for both sides at the expiries the live run reads: the same four chain
    requests the live run makes, asked for IDs only. An ID confirmed tonight costs IBKR
    nothing; one that is missing or older is resolved and stored. This covers names whose
    quotes came from Yahoo and names with no chain stored.

    Paced, and stopped by a time budget or by a second "too many requests". A later run
    continues where this one stopped, because confirmed IDs are not asked again.
    → {"names", "requests", "from_store", "secdef_calls", "contracts", "failed": {sym: why},
       "not_asked": [...], "rate_limited": n, "seconds"}."""
    if ask is None:
        import requests
        from .push_to_api import load_credentials
        base, token = load_credentials()
        h = {"Authorization": f"Bearer {token}"} if token else {}

        def ask(sym: str, right: str, dte: int) -> dict:
            lo, hi = IBKR_WINDOW[right]
            r = requests.get(f"{base.rstrip('/')}/api/ibkr/chain/{sym}", headers=h, timeout=300,
                             params={"right": right, "targetDte": dte, "maxStrikes": IBKR_MAX_STRIKES,
                                     "minPct": lo, "maxPct": hi, "resolveOnly": "true",
                                     "maxAgeHours": CONTRACT_CONFIRMED_H})
            return r.json() if r.status_code == 200 else {"error": f"HTTP {r.status_code}: {r.text[:120]}"}

    out = {"names": len(names), "requests": 0, "from_store": 0, "secdef_calls": 0, "contracts": 0,
           "failed": {}, "not_asked": [], "rate_limited": 0, "seconds": 0}
    t0 = clock()
    stop = False
    for i, sym in enumerate(names):
        if stop or clock() - t0 > budget_s:
            out["not_asked"].append(sym)
            continue
        for right in "PC":
            for dte in CONTRACT_DTES:
                if stop:
                    break
                try:
                    j = ask(sym, right, dte)
                    if "too many" in str(j.get("error") or "").lower():
                        out["rate_limited"] += 1
                        if out["rate_limited"] > 1:
                            stop = True
                            out["failed"][sym] = "IBKR answered 'too many requests' twice: stopped, the next run continues"
                            break
                        sleep(CONTRACT_RATE_WAIT_S)
                        j = ask(sym, right, dte)
                except Exception as exc:  # noqa: BLE001 — one name's fault is a reason, not a crash
                    j = {"error": f"{type(exc).__name__}: {str(exc)[:80]}"}
                out["requests"] += 1
                legs = j.get("legs") or []
                out["contracts"] += len(legs)
                out["from_store"] += int(j.get("contractsFromStore") or 0)
                out["secdef_calls"] += int(j.get("secdefCalls") or 0)
                if not legs:
                    out["failed"][sym] = f"{right} {dte}d: {str(j.get('error') or 'no contract resolved')[:110]}"
                sleep(pace_s)
    out["seconds"] = round(clock() - t0)
    return out


def confirm_contract_ids() -> int:
    """Run resolve_contracts_pass for the owner's names and write one run-log row.
    Cloud image only, like the spread list: the Mac is not where the nightly work runs."""
    if (os.environ.get("JOBS_COMMIT") or "unknown") == "unknown":
        return 0
    try:
        from .push_to_api import load_credentials
        from .. import income_spreads as _i
        from .. import spread_candidates as _c
        base, token = load_credentials()
        names = _c.parse_owner_names(_i._kv_get(base, token, _c.OWNER_NAMES_KEY))
    except Exception as exc:  # noqa: BLE001
        names, why = [], f"{type(exc).__name__}: {str(exc)[:100]}"
    else:
        why = f"settings {_c.OWNER_NAMES_KEY} is empty"
    from ..run_log import log_run
    if not names:
        print(f"contract IDs NOT confirmed: owner names not read ({why})", flush=True)
        log_run("option-chain-capture", "contract_ids", "warn", error=f"owner names not read: {why}")
        return 1
    print(f"\ncontract IDs for {len(names)} owner names, both sides, {'/'.join(str(d) for d in CONTRACT_DTES)} days…", flush=True)
    r = resolve_contracts_pass(names)
    summary = (f"{r['names']} names, {r['requests']} requests in {r['seconds']}s: {r['contracts']} contracts held, "
               f"{r['from_store']} strikes already confirmed tonight, {r['secdef_calls']} IBKR lookups, "
               f"{r['rate_limited']} 'too many requests'; {len(r['failed'])} names with a fault, {len(r['not_asked'])} not asked")
    print("      " + summary, flush=True)
    bad = r["failed"] or r["not_asked"]
    log_run("option-chain-capture", "contract_ids", "warn" if bad else "ok", summary=summary,
            error=("; ".join([f"{k} ({v})" for k, v in sorted(r["failed"].items())]
                             + ([f"not asked: {', '.join(r['not_asked'])}"] if r["not_asked"] else []))[:900] if bad else None))
    return 0


def main() -> int:
    """The capture, then the spread list when asked for. The list is rebuilt
    even after a partial capture: it names every name it could not price.
    Last, the owner names' contract IDs are confirmed (cloud image only); a
    capture that refused to run (outside its window, API unreachable) skips it."""
    before = os.environ.get("TRADEPRO_CHAIN_FRESH")
    os.environ["TRADEPRO_CHAIN_FRESH"] = "1"        # this run confirms every contract ID with IBKR
    try:
        rc, publish = _capture()
    finally:
        if before is None:
            os.environ.pop("TRADEPRO_CHAIN_FRESH", None)
        else:
            os.environ["TRADEPRO_CHAIN_FRESH"] = before
    rc = max(rc, publish_spread_list()) if publish else rc
    if rc not in (2, 3) and "--no-contract-ids" not in sys.argv:
        try:
            confirm_contract_ids()
        except Exception as exc:  # noqa: BLE001 — the capture's own result stands
            print(f"contract IDs NOT confirmed: {type(exc).__name__}: {str(exc)[:120]}", flush=True)
    return rc


def _capture() -> tuple[int, bool]:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--symbols", help="comma list (default: the wheel universe)")
    ap.add_argument("--dte", type=int, default=35)
    ap.add_argument("--rights", default="P", help="P, C or PC (default P — the wheel sells puts)")
    ap.add_argument("--pace", type=float, default=DEFAULT_PACE_S,
                    help=f"seconds between symbols (default {DEFAULT_PACE_S})")
    ap.add_argument("--strangle-dte", default="",
                    help="comma list of DTE targets to capture for the index-"
                         "strangle underlyings, e.g. '7,21'. These are captured "
                         "FIRST, before the wheel walk, so the run deadline "
                         "degrades the wheel tail rather than the strangle data. "
                         "Empty (default) = skip them entirely.")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--no-second-expiry", action="store_true",
                    help="skip the second-expiry pass (IBKR only, after every name has its first expiry)")
    ap.add_argument("--yahoo-only", action="store_true",
                    help="skip IBKR and capture every chain from Yahoo (the pre-5 Dec behaviour)")
    ap.add_argument("--force", action="store_true",
                    help="capture even outside the post-close window (writes a "
                         "snapshot Yahoo has not populated yet — diagnostics only)")
    ap.add_argument("--missing-only", action="store_true",
                    help="capture only names without this session's closing quotes (the catch-up run)")
    ap.add_argument("--no-contract-ids", action="store_true",
                    help="skip confirming the owner names' option contract IDs afterwards")
    ap.add_argument("--publish-list", action="store_true",
                    help="rebuild and publish the spread list afterwards (cloud image only)")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    in_window, et_now = _in_capture_window()
    if not in_window and not args.force:
        print(f"REFUSED: {et_now} is outside the post-close capture window "
              f"({CAPTURE_OPEN_ET:.0f}:30 ET \u2192 {CAPTURE_SHUT_ET:.0f}:00 ET). "
              "Yahoo has not published this session's open interest yet, so a run now "
              "would upsert a snapshot with every liquidity field null and the wheel "
              "screen would read it as illiquidity. Skipping; the next scheduled slot "
              "will capture properly. Override with --force.", flush=True)
        return 2, False

    if not api_reachable():
        print(f"REFUSED: the desk API did not answer for {API_WAIT_S / 60:.0f} minutes, so nothing could be stored. "
              "Nothing was captured; the later catch-up run covers this session.", flush=True)
        return 3, False

    income_syms: list[str] = []
    if args.symbols:
        syms = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    else:
        from .options_screen import DEFAULT_UNIVERSE
        # INCOME NAMES FIRST (5 Dec 2026). See _income_universe.
        income_syms, income_note = _income_universe()
        print(f"income names — {income_note}", flush=True)
        syms = list(income_syms) + [x for x in DEFAULT_UNIVERSE if x not in income_syms]
        # The watch framework's symbols ride along — its options context
        # (IV/HV, risk reversal, event premium) is only as good as this
        # capture, and SNDK had NO chain at all until this line.
        try:
            import requests as _rq
            from .push_to_api import load_credentials as _lc
            _b, _t = _lc()
            _r = _rq.get(f"{_b.rstrip('/')}/api/settings-kv/preearnings_symbols",
                         headers={"Authorization": f"Bearer {_t}"} if _t else {},
                         timeout=10)
            _extra = (_r.json().get("value") or []) if _r.status_code == 200 else []
            syms += [x for x in _extra if x not in syms]
        except Exception:  # noqa: BLE001 — the wheel walk must not die for this
            pass
    if args.missing_only:
        session = quote_session_date()
        have = held_for_session(syms, session)
        print(f"catch-up for {session}: {len(have)} of {len(syms)} names already hold closing quotes", flush=True)
        syms = [x for x in syms if x not in have]
        if not syms:
            print("nothing to capture", flush=True)
            return 0, args.publish_list
    if args.limit:
        syms = syms[: args.limit]

    pace = args.pace
    started = time.time()            # wall clock — see stop_reason
    stopped_early = False
    primary_expiries: dict[str, set] = {}
    total_rows = upserted = ok = rate_limited = failed = 0
    stored_nothing: list[str] = []
    on_ibkr: list[str] = []
    on_yahoo: dict[str, str] = {}
    yahoo_touched = True
    sym_with_oi = sym_with_ba = 0
    watch_syms, _b, _t = set(), None, None
    try:
        import requests as _rq
        from .push_to_api import load_credentials as _lc
        _b, _t = _lc()
        _r = _rq.get(f"{_b.rstrip('/')}/api/settings-kv/preearnings_symbols",
                     headers={"Authorization": f"Bearer {_t}"} if _t else {},
                     timeout=10)
        watch_syms = {str(x).upper() for x in
                      ((_r.json().get("value") or []) if _r.status_code == 200 else [])}
    except Exception:  # noqa: BLE001 — the wheel walk must not die for this
        pass
    print(f"option-chain capture — {len(syms)} symbols, ~{args.dte} DTE, rights={args.rights}, "
          f"pace {pace:.0f}s  [{date.today()}]  session {quote_session_date()}", flush=True)

    # ── THE STRANGLE UNDERLYINGS, CAPTURED FIRST ────────────────────────
    #
    # WHY THIS EXISTS. FUNDING_GATES_V1 S3 grades credit RECEIVED against
    # credit MODELLED, and the model prices every expiry off `iv_used` — a
    # THIRTY-DAY vol index. Applied to a 7-DTE leg in contango that overprices
    # badly: measured on XSP 15 Sep, the weekly received 245.56 against a
    # modelled 546 (45%), while the monthly came in at 94.7%. So S3 is
    # currently gradeable on the monthly leg only, and the doc says so.
    #
    # Fixing it needs a real per-expiry ATM IV, which needs the chain captured
    # at more than one DTE. As of today the desk has NONE for its two main
    # markets: SPX and XSP returned zero rows from option_quote_daily, because
    # they were never in this lane's universe at all.
    #
    # WHY FIRST, AND NOT FOLDED INTO THE WALK. The wheel walk already runs 109
    # minutes against a 3h deadline and backs off to the 300s max pace under
    # Yahoo throttling. Doubling its DTEs would blow the deadline and silently
    # truncate the tail. Capturing the strangle set up front costs a handful of
    # fetches at the opening pace and means a deadline overrun degrades the
    # WHEEL tail — the thing that already has months of history — instead of
    # the strangle data, which has none.
    #
    # chain_symbol, NOT index: ^GSPC (the `index` for BOTH SPX and XSP) has
    # ZERO chain expiries on Yahoo. See the note in index_strangle_paper.
    strangle_dtes = [int(x) for x in str(args.strangle_dte).split(",") if x.strip()]
    strangle_store_failures: list[str] = []
    if strangle_dtes:
        from .index_strangle_paper import MARKETS as _SM
        # dict, not list: SPY/QQQ/GLD appear under more than one market and a
        # duplicate here is a duplicate Yahoo fetch on a throttled lane.
        chain_syms = {cfg["chain_symbol"]: m for m, cfg in _SM.items()
                      if cfg.get("chain_symbol")}
        print(f"strangle chains FIRST — {len(chain_syms)} symbol(s) "
              f"{sorted(chain_syms)} at DTE {strangle_dtes}", flush=True)
        for csym, market in sorted(chain_syms.items()):
            for want in strangle_dtes:
                try:
                    rows, status = capture_symbol(csym, target_dte=want, rights="PC")
                except Exception as exc:  # noqa: BLE001 — never block the wheel walk
                    log.warning("strangle chain %s @%dd failed: %s",
                                csym, want, str(exc)[:120])
                    continue
                if status == "rate_limited":
                    # SAME PROVIDER, SAME BACKOFF. This runs before the wheel
                    # walk and shares Yahoo's budget with it, so a limit hit
                    # here must slow the walk down too — not be absorbed
                    # quietly and then re-earned 89 symbols in a row.
                    rate_limited += 1
                    pace = min(pace * 2, MAX_PACE_S)
                    print(f"  {csym:6s} @{want:>3}d  RATE LIMITED — pace doubled "
                          f"to {pace:.0f}s", flush=True)
                    time.sleep(pace)
                    continue
                if not rows:
                    # AN EMPTY CAPTURE IS A FINDING, NOT A NON-EVENT. A chain
                    # ticker that stops resolving looks exactly like a quiet
                    # night unless it is said out loud.
                    print(f"  {csym:6s} @{want:>3}d  NOTHING ({status}) — "
                          f"{market} has no chain rows today", flush=True)
                    continue
                got = _post_rows(rows)
                total_rows += len(rows); upserted += got
                exp = rows[0].get("expiry")
                if not got:
                    # A TICK MEANS STORED, NOT FETCHED — same rule the wheel
                    # walk earned on 16 Sep, which this block bypassed: on
                    # 19 Sep ^XSP @7d fetched 261 legs, a connection reset ate
                    # the store, and the run exited 0. The strangle set has NO
                    # months of history to absorb a lost night, so unlike the
                    # wheel's 10% tolerance, ANY fetched-but-stored-nothing
                    # root fails the run.
                    strangle_store_failures.append(f"{csym}@{want}d")
                    print(f"  ✗ {csym:6s} @{want:>3}d  {len(rows):4d} legs "
                          f"fetched, 0 STORED — fetch succeeded, store did not",
                          flush=True)
                else:
                    print(f"  {csym:6s} @{want:>3}d  {len(rows):4d} legs -> {got} "
                          f"upserted  (expiry {exp})", flush=True)
                time.sleep(pace)

    for i, sym in enumerate(syms):
        why_stop = stop_reason(started, force=args.force)
        if why_stop:
            stopped_early = True
            print(f"\n{why_stop} — stopping with {len(syms) - i} symbol(s) uncaptured. "
                  "The snapshot is partial.", flush=True)
            break
        # The pace exists for Yahoo's rate limit. A symbol IBKR served in full
        # touched Yahoo not at all, so it earns no wait.
        if i and yahoo_touched:
            time.sleep(pace)
        try:
            # Watch symbols ALWAYS capture both rights — the watch lane's
            # risk reversal, straddle and event premium need calls the wheel
            # never did.
            _rights = "PC" if sym in watch_syms else args.rights
            if args.yahoo_only:
                (rows, status), src = capture_symbol(sym, target_dte=args.dte, rights=_rights), \
                    {"ibkr": "", "yahoo": _rights, "why": {r: "--yahoo-only" for r in _rights}}
            else:
                rows, status, src = capture_symbol_ibkr_first(sym, target_dte=args.dte, rights=_rights)
            yahoo_touched = bool(src["why"])
            if rows and sym in watch_syms:
                # Start the IV-percentile history: one ATM IV row per watch
                # symbol per day. Empty until today; accrues forward.
                try:
                    spot0 = rows[0]["spot"]
                    atm = min((x for x in rows if x.get("iv")),
                              key=lambda x: abs(x["strike"] - spot0), default=None)
                    if atm:
                        import requests as _rq2
                        _iv = float(atm["iv"])
                        if not math.isfinite(_iv):
                            raise ValueError(f"ATM iv is {_iv}")
                        _resp = _rq2.post(
                            f"{_b.rstrip('/')}/api/options/iv-daily",
                            headers={"Authorization": f"Bearer {_t}"} if _t else {},
                            json={"rows": [{"symbol": sym, "tradeDate": None,
                                            "iv": _iv, "hv30": None,
                                            "source": "chain_capture_atm"}]},
                            timeout=15)
                        # A 4xx IS NOT AN EXCEPTION. Without this check a rejected
                        # write looked identical to a stored one, and this feeds
                        # IV-Rank — the wheel's own gate.
                        if _resp.status_code != 200:
                            raise RuntimeError(
                                f"HTTP {_resp.status_code}: {_resp.text[:90]}")
                except Exception as _exc:  # noqa: BLE001 — never blocks the capture
                    log.warning("%s: IV history not stored (IV-Rank window will "
                                "not grow today): %s", sym, str(_exc)[:100])
        except Exception as exc:  # noqa: BLE001
            name = type(exc).__name__
            if "RateLimit" in name:
                rate_limited += 1
                pace = min(pace * 2, MAX_PACE_S)
                print(f"  ⏳ {sym:<6} RATE LIMITED — pace doubled to {pace:.0f}s, skipping",
                      flush=True)
                continue
            failed += 1
            print(f"  ✗ {sym:<6} {name}: {str(exc)[:70]}", flush=True)
            continue

        if status == "rate_limited":
            rate_limited += 1
            pace = min(pace * 2, MAX_PACE_S)
            print(f"  ⏳ {sym:<6} RATE LIMITED — pace doubled to {pace:.0f}s, skipping",
                  flush=True)
            continue
        if status != "ok":
            failed += 1
            print(f"  · {sym:<6} {status}", flush=True)
            continue
        n = _post_rows(rows)
        primary_expiries[sym] = {r.get("expiry") for r in rows}
        total_rows += len(rows)
        upserted += n
        ok += 1
        withoi = sum(1 for r in rows if r.get("openInterest"))
        withba = sum(1 for r in rows if r.get("bid") and r.get("ask"))
        sym_with_oi += 1 if withoi else 0
        sym_with_ba += 1 if withba else 0
        # A TICK MEANS STORED, NOT FETCHED. Fetching 156 legs and storing none
        # is a failure, and for months it was printed as a success.
        _mark = "✓" if n else "✗"
        _tail = f"upserted {n}" if n else f"STORED NOTHING ({len(rows)} legs lost)"
        if not n:
            stored_nothing.append(sym)
        if src["yahoo"]:
            on_yahoo[sym] = "; ".join(f"{r}: {w}" for r, w in src["why"].items())
        if src["ibkr"]:
            on_ibkr.append(sym)
        _src = ("IBKR" if not src["yahoo"] else "YAHOO fallback" if not src["ibkr"]
                else f"IBKR {src['ibkr']} + YAHOO fallback {src['yahoo']}")
        print(f"  {_mark} {sym:<6} {len(rows):3d} legs (OI {withoi}, bid/ask {withba}) [{_src}] → {_tail}"
              + (f"  — {on_yahoo[sym]}" if sym in on_yahoo else ""), flush=True)

    second = None
    if on_ibkr and not args.yahoo_only and not args.no_second_expiry and not stopped_early:
        print(f"\nsecond expiry (IBKR only, target {'/'.join(str(d) for d in EXTRA_DTES)} days) "
              f"for {len(on_ibkr)} names…", flush=True)
        second = second_expiry_pass(on_ibkr, primary_expiries, rights=args.rights)
        print(f"      second expiry: added on {second['added']}/{second['asked']} names ({second['legs']} legs); "
              f"{second['same_expiry']} resolved to the expiry already held, {second['none']} served nothing"
              + (f"; STOPPED at the {EXTRA_PASS_MAX_S / 60:.0f}-minute budget with "
                 f"{len(on_ibkr) - second['asked']} names not asked" if second["stopped_at_budget"] else ""), flush=True)

    if primary_expiries and not args.yahoo_only and not stopped_early:
        usable = usable_expiry_pass(primary_expiries, quote_session_date(), rights=args.rights)
        if usable["lacking"]:
            print(f"\nusable expiry ({USABLE_DTE[0]}-{USABLE_DTE[1]} days out): {len(usable['lacking'])} of {usable['checked']} names "
                  f"held none; IBKR re-asked at {'/'.join(str(d) for d in USABLE_ASK_DTES)} days: fixed {len(usable['fixed'])} "
                  f"({usable['legs']} legs); still none: "
                  + ("; ".join(f"{k} (holds {', '.join(v) or 'nothing'})" for k, v in sorted(usable["no_expiry"].items())) or "none")
                  + (f"; NOT ASKED at the {USABLE_PASS_MAX_S / 60:.0f}-minute budget: {', '.join(usable['not_asked'])}"
                     if usable["not_asked"] else ""), flush=True)
        try:
            from ..run_log import log_run
            log_run("option-chain-capture", "usable_expiry", "warn" if usable["no_expiry"] else "ok",
                    summary=f"{len(usable['lacking'])} of {usable['checked']} names held no expiry "
                            f"{USABLE_DTE[0]}-{USABLE_DTE[1]} days out; fixed {len(usable['fixed'])}",
                    error=(("no usable expiry: " + "; ".join(f"{k} (holds {', '.join(v) or 'nothing'})"
                                                              for k, v in sorted(usable["no_expiry"].items())))[:900]
                           if usable["no_expiry"] else None))
        except Exception:  # noqa: BLE001 — the printout above already says it
            pass

    print(f"\nDone: {ok} captured, {rate_limited} rate-limited, {failed} failed / {len(syms)}"
          + (" [STOPPED AT DEADLINE]" if stopped_early else ""))
    print(f"      wall clock: {(time.time() - started) / 60:.0f} min")
    print(f"      {total_rows} legs shaped, {upserted} upserted; final pace {pace:.0f}s")
    print(f"      liquidity coverage: OI on {sym_with_oi}/{ok} captured symbols, "
          f"bid/ask on {sym_with_ba}/{ok}")
    print(f"      source: IBKR served {len(on_ibkr)}/{ok} symbols; Yahoo fallback used on {len(on_yahoo)}"
          + (f": {', '.join(sorted(on_yahoo)[:20])}" + (" …" if len(on_yahoo) > 20 else "") if on_yahoo else ""),
          flush=True)
    n_session = sum(1 for v in on_yahoo.values() if "SESSION DOWN" in str(v))
    if n_session or _session_waits:
        print(f"      IBKR SESSION was down for {n_session} symbols (waited and retried {_session_waits} times, "
              f"limit {MAX_SESSION_WAITS}) — these are not names without a chain", flush=True)
    try:
        from ..run_log import log_run
        log_run("option-chain-capture", "source", "ok" if len(on_yahoo) * 5 <= max(ok, 1) else "warn",
                error=None if not on_yahoo else
                f"Yahoo fallback on {len(on_yahoo)}/{ok}: " + "; ".join(f"{k} ({v})" for k, v in sorted(on_yahoo.items()))[:900])
    except Exception:  # noqa: BLE001 — the run's own printout already says it
        pass
    if stored_nothing:
        print(f"      ⚠ {len(stored_nothing)} symbol(s) fetched a chain and stored "
              f"NOTHING: {', '.join(stored_nothing[:12])}"
              + (" …" if len(stored_nothing) > 12 else ""), flush=True)

    # A run that collected no liquidity data is a FAILED run, not a quiet one.
    # Without this it exits 0, the wrapper logs rc=0, and the only visible
    # symptom is the wheel board blaming the market for our own empty capture.
    if stopped_early:
        return 1, args.publish_list
    # The strangle roots get NO tolerance: each is fetched once per DTE, the
    # dataset started 17 Sep, and a silent store-zero here is exactly how two
    # nights vanished before anything noticed.
    if strangle_store_failures:
        print(f"\nFAILED: strangle chain(s) fetched but stored NOTHING: "
              f"{', '.join(strangle_store_failures)}. The legs existed and were "
              "thrown away — treat tonight's strangle capture as absent, not thin.",
              flush=True)
        return 1, args.publish_list
    # HALF THE RUN LOST IS A FAILED RUN. On 16 Sep 136 symbols stored nothing
    # (one NaN each, killing the whole payload) and the run still exited 0, so
    # months of capture quietly kept only a fraction of what it fetched.
    if ok and len(stored_nothing) > ok * 0.10:
        print(f"\nFAILED: {len(stored_nothing)}/{ok} captured symbols persisted NOTHING. "
              "The chains were fetched and thrown away — treat this snapshot as "
              "incomplete, not as thin option markets.", flush=True)
        return 1, args.publish_list
    if ok and (sym_with_oi / ok) < MIN_OI_COVERAGE:
        # NAME THE REAL CAUSE. IBKR serves open interest only while the US
        # session is live, so a run outside it reports 0% coverage and the
        # message above blamed the DATA. Measured 2 Oct 2026:
        #
        #     30 Sep 17:00Z (session open)   OI on 89/89
        #     2  Oct 07:15Z (session shut)   OI on  0/87
        #
        # That run was a launchd catch-up after the Mac slept through its
        # 21:15Z slot — a slot that is itself AFTER the 20:00Z close, so every
        # on-time run was doomed and only the deferred ones ever succeeded.
        #
        # Still exits 1: the snapshot genuinely cannot support the liquidity
        # gate either way, and a refusal WITH a reason must not be graded as
        # fine. But it must say SCHEDULING, not "thin option markets", or the
        # next person reads a healthy market as illiquid.
        try:
            from ..paper import market_hours
            was_open = market_hours.is_open(
                "us_equity", _dt.datetime.now(_dt.timezone.utc))
        except Exception:  # noqa: BLE001 — never let the diagnosis crash the run
            was_open = None
        if was_open is False:
            print(f"\nFAILED (SCHEDULING, not data): open interest on "
                  f"{sym_with_oi}/{ok} symbols because this run happened at "
                  f"{_dt.datetime.now(_dt.timezone.utc):%H:%MZ}, OUTSIDE the US "
                  "session. IBKR does not serve OI when the market is shut, so "
                  "this says nothing about liquidity. Re-run inside the session "
                  "(14:30-20:00Z). Do NOT treat the board's OI rejections as "
                  "illiquidity — treat them as UNKNOWN.", flush=True)
            return 1, args.publish_list
        print(f"\nFAILED: open interest present on only {sym_with_oi}/{ok} symbols "
              f"({sym_with_oi / ok:.0%} < {MIN_OI_COVERAGE:.0%}). The US session was "
              "OPEN, so this is a real data fault, not a scheduling one. This "
              "snapshot cannot support the wheel screen's liquidity gate. Treat "
              "the board's OI rejections as UNKNOWN, not as illiquidity, until a "
              "healthy capture lands.", flush=True)
        return 1, args.publish_list
    return 0, args.publish_list


if __name__ == "__main__":
    raise SystemExit(main())
