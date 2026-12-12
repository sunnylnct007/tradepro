"""Repair scanner — a call spread above an underwater short put (owner spec Part A, 10 Dec 2026).

For every live short put that is underwater: the call credit spreads at the
put's expiry whose worst case is covered by the premium the put brought in,
ranked, with timing flags and a table of outcomes at expiry.

Lists and flags only. Places nothing and drafts no order: the live account is
read-only. A flag is a condition that is met, never an instruction.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Callable

STRATEGY = "put_repair"
ARTIFACT_UNIVERSE = "put_repair"
MAX_LONGS = 4                          # long call: one of the next 4 listed strikes above the short
MIN_NATURAL_SHARE = 0.5                # bid/ask credit under half the mid = not a quote to act on
MIN_OPEN_INTEREST = 100
CHAIN_ABOVE = 0.30                     # calls read from the put strike to 30% above the higher of strike and price
HOLDS_KEY = "repair_long_term_holds"   # settings-kv: {"SYM": cost basis per share}. Owner figures stay out of the repo.
KEEP = 3
WORKERS = 3


def _q(x: dict) -> tuple[float, float] | None:
    b, a = x.get("bid"), x.get("ask")
    try:
        b, a = float(b), float(a)
    except (TypeError, ValueError):
        return None
    if not (a > 0 and a >= b >= 0):          # also false for NaN (Yahoo sends NaN for an unquoted side)
        return None
    return float(b), float(a)


MIN_SHARES_HELD = 100   # one contract's worth: fewer shares cannot be called away


def holds_from_statement(positions: list[dict]) -> dict[str, float]:
    """Share positions of at least one contract's worth → {symbol: cost basis a share}."""
    out: dict[str, float] = {}
    for p in positions or []:
        try:
            if not str(p.get("assetCategory") or "").upper().startswith("ST"):
                continue
            qty, basis = float(p.get("quantity") or 0), float(p.get("costBasisPrice") or 0)
        except (TypeError, ValueError):
            continue
        if qty >= MIN_SHARES_HELD and basis > 0:
            out[str(p.get("symbol") or "").upper()] = basis
    return out


def statement_holds(base: str, token: str) -> tuple[dict[str, float], str]:
    """Cost bases from the IBKR statement, with the note the list carries."""
    import requests
    try:
        r = requests.get(f"{base.rstrip('/')}/api/integrations/ibkr/flex/positions",
                         headers={"Authorization": f"Bearer {token}"} if token else {}, timeout=90)
        rows = (r.json() or {}).get("positions") or [] if r.status_code == 200 else []
        holds = holds_from_statement(rows)
    except Exception as exc:  # noqa: BLE001
        return {}, f"share cost bases NOT READ from the statement ({str(exc)[:60]}): rule 1 not applied"
    if not holds:
        return {}, f"no share position of {MIN_SHARES_HELD}+ in the statement and {HOLDS_KEY} is not set: rule 1 not applied"
    as_of = max((str(p.get("reportDate") or "")[:10] for p in rows), default="")
    return holds, (f"rule 1 uses the cost basis of the {len(holds)} share positions in the IBKR statement"
                   f"{' of ' + as_of if as_of else ''}; set {HOLDS_KEY} to override")


def underwater(put: dict, close: float | None) -> tuple[bool, str]:
    k, prem, mark = float(put["strike"]), put.get("premium_received"), put.get("mark")
    if close is not None and close < k:
        return True, f"the stock ({close:.2f}) is under the put strike {k:g}"
    # A spread's `premium_received` is its NET credit; the mark is the short leg's
    # alone, so it is compared with what the short leg itself was sold for.
    sold = put.get("short_leg_credit") or prem
    if sold and mark is not None and float(mark) > float(sold):
        return True, f"the put's mark {float(mark):.2f} is above the {float(sold):.2f} it was sold for"
    return False, ""


def call_spreads(put: dict, legs: list[dict], *, close: float, cost_basis: float | None = None) -> dict:
    """Every call spread of the spec's shape for one put, the ones that pass, and why the rest do not.

    Short call at or above BOTH the put strike (below it the two legs lose
    together) and the last close (the spread is sold above the market). The
    premium test is on the MID credit; the bid/ask credit is shown beside it.
    """
    k, prem = float(put["strike"]), float(put.get("premium_received") or 0.0)
    book = {float(x["strike"]): x for x in legs if _q(x)}
    strikes = sorted(book)
    floor = max(k, close, cost_basis or 0.0)
    passing, failed = [], {"premium_test": 0, "liquidity": 0, "no_credit": 0}
    for s in (x for x in strikes if x >= floor):
        sb, sa = _q(book[s])
        oi = book[s].get("open_interest")
        for lg in [x for x in strikes if x > s][:MAX_LONGS]:
            lb, la = _q(book[lg])
            width = lg - s
            mid, nat = (sb + sa) / 2 - (lb + la) / 2, sb - la
            if mid <= 0:
                failed["no_credit"] += 1
                continue
            max_loss = width - mid
            if not prem or max_loss > prem:
                failed["premium_test"] += 1
                continue
            if nat < MIN_NATURAL_SHARE * mid - 1e-9 or (oi is not None and float(oi) < MIN_OPEN_INTEREST):
                failed["liquidity"] += 1
                continue
            passing.append({
                "short_call": s, "long_call": lg, "width": round(width, 2),
                "credit_mid": round(mid, 2), "credit_natural": round(nat, 2),
                "credit_share_of_width": round(mid / width, 3), "max_loss_per_share": round(max_loss, 2),
                "premium_test": "pass", "premium_test_at_bid_ask": "pass" if width - nat <= prem else "FAILS at the bid/ask",
                "short_open_interest": oi,
                "open_interest_note": None if oi is not None else "open interest not served: liquidity judged on the quote only",
                "harm_zone_width": 0.0})
    passing.sort(key=lambda x: -x["credit_share_of_width"])
    out: dict[str, Any] = {"passing": len(passing), "not_shown": failed, "best": None, "smallest_max_loss": None, "others": []}
    if not prem:
        out["note"] = "premium received is not on record: the premium test cannot be run, so nothing is shown"
    elif not [x for x in strikes if x >= floor]:
        out["note"] = f"no two-sided call quote at or above {floor:g}"
    if passing:
        out["best"] = passing[0]
        small = min(passing, key=lambda x: x["max_loss_per_share"])
        out["smallest_max_loss"] = small if small is not passing[0] else None
        out["others"] = [x for x in passing[1:KEEP] if x is not small]
    return out


def scenarios(put: dict, spread: dict, *, close: float) -> list[dict]:
    """P&L at expiry, the put with the call spread against the put alone. The
    spread's loss stops at its width; the put's loss does not stop."""
    k, prem, n = float(put["strike"]), float(put.get("premium_received") or 0.0), abs(int(put.get("qty") or 1))
    s, lg, cr = spread["short_call"], spread["long_call"], spread["credit_mid"]
    pts = [("stock 10% lower", close * 0.9), ("stock unchanged", close), ("at the put strike", k),
           ("at the short call", s), ("5% above the long call", lg * 1.05)]
    rows = []
    for label, px in pts:
        put_pnl = prem - max(k - px, 0.0)
        sp_pnl = cr - min(max(px - s, 0.0), lg - s)
        rows.append({"at": label, "price": round(px, 2), "put_alone_usd": round(put_pnl * 100 * n),
                     "call_spread_usd": round(sp_pnl * 100 * n), "put_plus_spread_usd": round((put_pnl + sp_pnl) * 100 * n)})
    return rows


def timing_flags(c, *, held_long_term: bool, cost_basis: float | None, earnings_inside: list[str] | None) -> dict:
    """Rules 2 and 6 as facts about today. `c`: closes, oldest first."""
    from .spread_candidates import call_timing
    close, prior = float(c[-1]), float(c[-2])
    near, why = call_timing(c)
    green = close > prior
    return {"day": "green" if green else "red",
            "green_day": green, "near_20_or_50_day_average": bool(near), "timing_note": why,
            "status": ("conditions met: green close under the 20/50-day average" if green and near
                       else "green close, not near the 20/50-day average" if green
                       else "wait: red close (calls are not sold at lows)"),
            "long_term_hold": held_long_term,
            "long_term_hold_note": (f"short call kept at or above the cost basis {cost_basis:g} (rule 1)"
                                    if held_long_term and cost_basis else None),
            "earnings_inside": earnings_inside or [],
            "resistance_note": "marked resistance levels are not stored: only the two averages are used"}


def scan(base: str, token: str, *, rows: list[dict] | None = None, chain: Callable | None = None,
         bars: Callable | None = None, events: Callable | None = None, holds: dict | None = None,
         calls: list[dict] | None = None, today: date | None = None) -> dict:
    import requests
    today = today or date.today()
    hdr = {"Authorization": f"Bearer {token}"} if token else {}
    book_as_of = None
    if rows is None:
        art = (requests.get(f"{base.rstrip('/')}/api/today-setups/live-book-risk/latest", headers=hdr, timeout=30).json()
               or {}).get("artifact") or {}
        rows, book_as_of = (art.get("put_book") or {}).get("rows") or [], art.get("report_date")
        calls = art.get("calls") or []
    # Short calls already open in the name: a repair sold yesterday must not read as a new idea today.
    have: dict[str, list[str]] = {}
    for x in calls or []:
        if float(x.get("qty") or 0) < 0:
            lg = f"/{x['long_strike']:g}" if x.get("long_strike") else ""
            have.setdefault(str(x.get("symbol") or "").upper(), []).append(
                f"{abs(int(x['qty']))} × {x.get('strike'):g}{lg}C {str(x.get('expiry') or '')[:10]} ({x.get('structure')})")
    holds_note = None
    if holds is None:
        try:
            from .income_spreads import _kv_get
            raw = _kv_get(base, token, HOLDS_KEY)
            raw = raw.get("value", raw) if isinstance(raw, dict) and "value" in raw else raw
            holds = {str(k).upper(): float(v) for k, v in (raw or {}).items()} if isinstance(raw, dict) else {}
        except Exception as exc:  # noqa: BLE001
            holds, holds_note = {}, f"long-term-hold list NOT READ ({str(exc)[:60]}): rule 1 not applied"
        if not holds and not holds_note:
            # The statement already carries the cost basis of every share
            # position, so an unset list is no reason to skip rule 1.
            holds, holds_note = statement_holds(base, token)
    if chain is None:
        from .put_floors import read_chain, reset_chain_state
        reset_chain_state()

        def chain(sym, dte, lo, hi):
            return read_chain(sym, dte, "C", lo, hi)
    if bars is None:
        from .daily_bars import load_bars

        def bars(sym):
            return load_bars(sym, "1d", lookback_days=200, fetched_by=STRATEGY)
    if events is None:
        from .events import window_for_contract

        def events(sym, expiry):
            return window_for_contract(sym, expiry, api_base=base, include_market=False)

    def one(r: dict) -> dict | None:
        sym, expiry = str(r.get("symbol") or "").upper(), str(r.get("expiry") or "")[:10]
        df = bars(sym)
        if df is None or len(df) < 60:
            return {"symbol": sym, "contract": r.get("contract"), "status": "NOT CHECKED: under 60 daily bars"}
        c = df["close"].astype(float).to_numpy()
        close = float(c[-1])
        uw, why = underwater(r, close)
        if not uw:
            return None
        k = float(r["strike"])
        row: dict[str, Any] = {
            "symbol": sym, "contract": r.get("contract"), "expiry": expiry, "strike": k, "qty": r.get("qty"),
            "structure": r.get("structure"), "premium_received": r.get("premium_received"), "put_mark": r.get("mark"),
            "put_pnl_usd": r.get("close_pnl_usd"), "close": round(close, 2), "close_as_of": str(df.index[-1])[:10],
            "day_change_pct": round((close / float(c[-2]) - 1) * 100, 2), "underwater_because": why}
        try:
            w = events(sym, expiry)
            earn = [e.short() if hasattr(e, "short") else str(e.on) for e in w.events if e.kind == "earnings" and e.on >= today]
            if not w.verified and not earn:
                earn = [f"NOT CHECKED: {'; '.join(w.gaps)}"]
        except Exception as exc:  # noqa: BLE001
            earn = [f"NOT CHECKED: {str(exc)[:60]}"]
        basis = holds.get(sym)
        row["flags"] = timing_flags(c, held_long_term=sym in holds, cost_basis=basis, earnings_inside=earn)
        row["short_calls_already_open"] = have.get(sym, [])
        if have.get(sym):
            row["flags"]["already_has_short_calls"] = (f"{len(have[sym])} short call position(s) already open in {sym} at the last "
                                                       "statement: a further spread adds to them")
        top = max(k, close)
        legs, why_none, source = chain(sym, int(r.get("dte") or (date.fromisoformat(expiry) - today).days),
                                       round(k / close - 1 - 0.02, 4), round(top * (1 + CHAIN_ABOVE) / close - 1, 4))
        legs = [{**x, "open_interest": x.get("openInterest", x.get("open_interest"))} for x in legs
                if str(x.get("expiry"))[:10] == expiry]
        row["quote_source"] = source
        if not legs:
            row["status"] = f"NOT PRICED: no call quotes for {expiry}" + (f" ({why_none})" if why_none else "")
            return row
        found = call_spreads(r, legs, close=close, cost_basis=basis)
        row.update(found)
        if found["best"]:
            row["status"] = "a call spread passes the premium test"
            row["scenarios_at_expiry"] = scenarios(r, found["best"], close=close)
        else:
            row["status"] = "none passes"
        return row

    import threading
    locks: dict[str, threading.Lock] = {str(r.get("symbol") or "").upper(): threading.Lock() for r in rows}

    def guarded(r: dict) -> dict | None:
        try:
            with locks[str(r.get("symbol") or "").upper()]:      # the chain reader keeps per-symbol state
                return one(r)
        except Exception as exc:  # noqa: BLE001 — one put's failure is named on its row, not the list's
            return {"symbol": str(r.get("symbol") or "").upper(), "contract": r.get("contract"),
                    "status": f"NOT CHECKED: {type(exc).__name__}: {str(exc)[:120]}"}

    # Each put is two slow reads (chain, events). Three at a time keeps the list
    # inside the nightly job's time limit without crowding IBKR.
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        got = list(ex.map(guarded, rows))
    out_rows = [x for x in got if x is not None]
    not_underwater = sum(x is None for x in got)
    unpriced = sum(str(x.get("status", "")).startswith("NOT ") for x in out_rows)
    out_rows.sort(key=lambda x: (0 if x.get("best") and (x.get("flags") or {}).get("green_day") else 1 if x.get("best") else 2,
                                 -((x.get("best") or {}).get("credit_share_of_width") or 0)))
    return {
        "strategy": STRATEGY, "version": "PUT_REPAIR_V1",
        "as_of_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "live_book_as_of": book_as_of,
        "puts_read": len(rows), "underwater": len(out_rows), "not_underwater": not_underwater, "not_priced": unpriced,
        "green_and_passing": [x["symbol"] for x in out_rows if x.get("best") and (x.get("flags") or {}).get("green_day")],
        "rows": out_rows, "long_term_holds_note": holds_note,
        "how_to_read": {
            "what": "A call credit spread sold above an underwater short put. Its credit cushions the put if the stock stays down; it gives up profit in a strong rally.",
            "premium_test": "the call spread's worst case (width − credit at mid) must be no more than the premium the put brought in; pairs that fail are not shown",
            "short_call": "at or above the put strike, the last close and, for a long-term hold, the cost basis",
            "liquidity": f"bid/ask credit at least {int(MIN_NATURAL_SHARE * 100)}% of mid; short-strike open interest at least {MIN_OPEN_INTEREST} where served",
            "ranking": "highest credit ÷ width; the pair with the smallest max loss is shown beside it",
            "flags": "conditions that are met today, not instructions; the timing rule is the owner's stated condition and tested as no edge on risk (red_green_timing_v1)",
            "live_book": "positions are the nightly statement, as of the last close: a put opened or closed today is not here"},
        "placed_orders": 0}
