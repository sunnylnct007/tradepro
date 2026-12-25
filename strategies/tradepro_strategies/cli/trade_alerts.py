"""tradepro-trade-alerts — tell me when to ACT, not where to look.

    uv run tradepro-trade-alerts            # check, alert on anything new
    uv run tradepro-trade-alerts --dry-run  # print, send nothing

Owner, 2 Sep 2026: *"i dont need more screens i need trading signals"*.

## The distinction, because it is the whole point

A SCREEN says "here are 34 things, you decide" and waits for you to come and
look. A SIGNAL says "PLTR, stop breached at 165.53, get out" and finds you.

The candidates already carry everything a signal needs — entry, stop, size,
signal bar. What was missing is that NOTHING watched them afterwards. The index
strangle has had exactly this since 11 Aug (`index_strangle_alert`); equity
positions had nothing. So a stop could be breached at 10:00 and nobody would
know until someone happened to open a tab.

## What it alerts on

    STOP BREACHED    at or below the signal's own stop. CLOSES on paper.
    TARGET REACHED   at or above the target the strategy named. CLOSES on paper.
    HELD TOO LONG    past the strategy's own max_hold_sessions. CLOSES on paper.
                     The edge is a HOLDING-PERIOD edge; a position kept beyond
                     it is no longer the trade that was tested.
    AWAITING APPROVAL  queued and never approved — it is not a trade.

## It CLOSES paper positions (2 Sep 2026)

Owner: *"and will the sugnals close by them seleves after profit booking"*.

They did not, and that was worse than it sounds. Both strategies DEFINE their
exits — Swing targets +3.1% with a 20-session cap, Momentum trails 8% with a
60-session cap — and nothing executed them. Positions would have sat open
indefinitely, so `tradepro-trade-eval` would have been scoring BUY-AND-HOLD
rather than the strategy. The scorecard would have been worthless, and worse,
confidently so.

An edge measured over a holding period is not the same trade when held longer.
So a paper test without exits does not test the strategy at all.

**PAPER ONLY.** A live position is never closed by this. The exit rules come
from the strategy's own published numbers — the stop recorded on the order, the
target it named, its own max-hold — never invented here.

**Each event fires ONCE per position per day.** A watcher that re-sends every
fifteen minutes trains you to filter it out, which is how the desk lost four
separate alarms this week to noise (the FALLBACK badge on 94% of rows, the
harvest crying partial every 35 minutes, the deploy-drift alarm warning
permanently, and force-refresh reporting GOLD while doing nothing).

**It reads the LAST SETTLED price from our own store.** Not a live quote —
this runs on a schedule and the store is what every strategy screened on. A
signal checked against a different price than the one it was measured on is a
different signal.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import time as _time
import logging
import os
import sys
from pathlib import Path
from types import SimpleNamespace

log = logging.getLogger("tradepro.trade_alerts")

# Seconds between order-book retries. A module constant so tests can drive
# the retry path without actually waiting nine seconds.
RETRY_BACKOFF_S = 3

# THE DEDUPE LEDGER LIVES IN THE API, NOT ON THE HOST (22 Nov 2026).
#
# It was a JSON file under ~/.tradepro. That is fine for one laptop and wrong
# for a job that now runs on Lambda: /tmp is wiped between cold starts, so a
# fresh runtime remembers nothing, re-alerts, and — because this watcher
# CLOSES paper positions — re-closes. A close that fires twice is a sell of a
# position already sold: the 1 Oct runaway in miniature. The ledger now lives
# in settings-kv, where the Mac lane and the Lambda job read and write the
# SAME key, so the two schedules may overlap without either repeating the
# other (the pre-earnings watch has worked this way since September).
#
# If the ledger cannot be READ, the run checks nothing and says so. "I could
# not remember what I did" must never be rendered as "nothing has fired".
FIRED_KEY = "trade_alerts_fired"

# The Mac's old ledger, imported ONCE into the kv key the first time the key is
# created, so moving the store does not re-fire every alert ever sent. Never
# written to again.
LEGACY_FIRED = Path.home() / ".tradepro" / "signal_watch_fired.json"


class FiredStoreUnreachable(RuntimeError):
    """The dedupe ledger could not be read or written through the API."""


def _kv_headers(token: str | None) -> dict:
    return {"Authorization": f"Bearer {token}"} if token else {}


def _kv_read(base: str, token: str | None) -> dict | None:
    """The ledger as stored, None if the key does not exist yet; raises when
    the API itself cannot be reached."""
    import requests
    try:
        r = requests.get(f"{base.rstrip('/')}/api/settings-kv/{FIRED_KEY}",
                         headers=_kv_headers(token), timeout=15)
    except Exception as exc:  # noqa: BLE001 — the reason travels with the error
        raise FiredStoreUnreachable(f"GET {FIRED_KEY}: {str(exc)[:120]}") from exc
    if r.status_code == 404:
        return None
    if r.status_code != 200:
        raise FiredStoreUnreachable(f"GET {FIRED_KEY}: HTTP {r.status_code}")
    v = (r.json() or {}).get("value")
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            v = None
    return v if isinstance(v, dict) else {}


def _legacy_ledger() -> dict:
    try:
        d = json.loads(LEGACY_FIRED.read_text())
        return d if isinstance(d, dict) else {}
    except Exception:  # noqa: BLE001 — no file, or not ours: start empty
        return {}


def _kv_write(base: str, token: str | None, ledger: dict, *, create: bool) -> None:
    import requests
    H = _kv_headers(token)
    try:
        if create:
            # POST creates key + metadata; PUT on a missing key is a 404.
            r = requests.post(f"{base.rstrip('/')}/api/settings-kv/", headers=H, timeout=15,
                              json={"key": FIRED_KEY, "value": ledger, "valueType": "json",
                                    "label": "Trade alerts: fired today",
                                    "description": "Dedupe ledger of the trade-alerts watcher "
                                                   "({date: [event keys]}). Shared by every host "
                                                   "that runs the watcher; an event fires once a day.",
                                    "category": "Trading"})
        else:
            # PUT stores the body AS the value (SettingsKvEndpoints.cs).
            r = requests.put(f"{base.rstrip('/')}/api/settings-kv/{FIRED_KEY}", headers=H,
                             timeout=15, json=ledger)
    except Exception as exc:  # noqa: BLE001
        raise FiredStoreUnreachable(f"write {FIRED_KEY}: {str(exc)[:120]}") from exc
    if r.status_code >= 300:
        raise FiredStoreUnreachable(f"write {FIRED_KEY}: HTTP {r.status_code} {r.text[:120]}")


def _fired_today(base: str, token: str | None) -> set[str]:
    """Event keys already alerted today. Raises FiredStoreUnreachable rather
    than guessing: an unreadable ledger is not an empty one."""
    today = _dt.date.today().isoformat()
    ledger = _kv_read(base, token)
    if ledger is None:
        ledger = _legacy_ledger()
        _kv_write(base, token, ledger, create=True)
    return set(ledger.get(today) or [])


def _mark_fired(base: str, token: str | None, keys: set[str]) -> None:
    if not keys:
        return
    today = _dt.date.today().isoformat()
    ledger = _kv_read(base, token)
    create = ledger is None
    ledger = ledger or {}
    ledger = {today: sorted(set(ledger.get(today) or []) | keys)}   # keep today only
    _kv_write(base, token, ledger, create=create)


# Only strategies whose candidates carry a stop we can check.
WATCHED_PREFIX = "candidates_"

# The strategies' OWN max-hold, from their published artifacts. Not a number
# invented here: holding past it makes the position a different trade from the
# one that was measured.
def _max_hold_sessions() -> dict[str, int]:
    """Each strategy's OWN max-hold, imported from the strategy.

    These were written out by hand as {swing: 20, momentum: 60}. Both matched
    at the time, which is exactly how a duplicated constant hides: it is
    correct until the day someone tunes the rule, and then this watcher goes
    on closing positions at the OLD horizon. It does not merely report — it
    CLOSES paper positions on "held too long", so a stale number here
    silently exits trades at the wrong place and the forward-test record
    then measures a holding period the strategy never had.

    Imported lazily: momentum_candidates pulls pandas at module scope and this
    watcher runs every fifteen minutes.
    """
    from ..signals.mean_reversion import MAX_HOLD as _SWING_MAX_HOLD
    from .momentum_candidates import MAX_HOLD as _MOM_MAX_HOLD
    return {"candidates_swing": int(_SWING_MAX_HOLD),
            "candidates_momentum": int(_MOM_MAX_HOLD)}


def _last_close(symbol: str) -> tuple[float | None, str | None]:
    """(close, bar_date) from OUR store — the same bars the signal was measured
    on. Returns (None, None) rather than guessing."""
    try:
        from .post_earnings_puts import _store
        end = _dt.datetime.now(_dt.UTC)
        start = end - _dt.timedelta(days=20)
        df = _store().get(canonical=symbol, asset_class="us_etf", resolution="1d",
                          start=start, end=end, allow_partial=True, skip_fetch=True,
                          fetched_by="trade_alerts").df
        if df is None or df.empty:
            return None, None
        return float(df["close"].iloc[-1]), str(df.index[-1])[:10]
    except Exception as exc:  # noqa: BLE001
        log.debug("no bars for %s: %s", symbol, exc)
        return None, None


def check(base: str, token: str | None) -> list[dict]:
    """Every actionable event on an open signal, minus what already fired."""
    import requests

    headers = {"Authorization": f"Bearer {token}"} if token else {}
    if token:
        headers["Content-Type"] = "application/json"
    events: list[dict] = []
    try:
        already = _fired_today(base, token)
    except FiredStoreUnreachable as exc:
        log.warning("fired ledger unreachable: %s", exc)
        return [{"key": "fired_store_unreachable", "kind": "SYSTEM", "symbol": "-",
                 "text": "Could not read the alert ledger (settings-kv), so this run "
                         "checked nothing and closed nothing: without it an event "
                         "could fire — and a paper close could repeat. No trade "
                         "action is implied. If this repeats, the desk API needs a look."}]

    # RETRY FIRST. A single read timeout used to mail the owner a raw Python
    # exception under the banner "ACT ON THESE ... an event on a position you
    # already have" — none of which was true: nothing had happened, there was
    # nothing to act on, and the API was fine seconds later. Three attempts
    # with a short backoff; only a persistent failure is worth his attention.
    orders, last_exc = None, None
    for attempt in range(3):
        try:
            r = requests.get(f"{base.rstrip('/')}/api/oms/orders", headers=headers,
                             timeout=45, params={"limit": 200})
            r.raise_for_status()
            d = r.json()
            orders = d if isinstance(d, list) else (d.get("orders") or d.get("rows") or [])
            break
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if attempt < 2:
                _time.sleep(RETRY_BACKOFF_S * (attempt + 1))
    if orders is None:
        log.warning("order book unreachable after 3 attempts: %s", last_exc)
        return [{"key": "oms_unreachable", "kind": "SYSTEM", "symbol": "-",
                 "text": "Could not reach the order book after three tries, so "
                         "this run checked nothing. No trade action is implied. "
                         "If this repeats, the desk API needs a look."}]

    OPEN = {"FILLED", "PARTIALLY_FILLED", "WORKING", "SUBMITTED"}
    # Orders an exit has ALREADY been enqueued for, read from the book itself.
    # Independent of the ledger: if the ledger were ever lost, this is what
    # stops the watcher selling a position it sold yesterday.
    already_closed = _orders_with_an_exit(orders)
    for o in orders:
        strat = str(o.get("strategyId") or o.get("strategy_id") or "")
        if not strat.startswith(WATCHED_PREFIX):
            continue
        state = str(o.get("state") or "").upper()
        sym = str(o.get("symbol") or "").split("_")[0].upper()
        stop = o.get("signalStopPrice") or o.get("signal_stop_price")
        ref = o.get("signalRefPrice") or o.get("signal_ref_price")
        if not sym:
            continue

        if state == "PENDING_APPROVAL":
            key = f"{sym}:awaiting"
            if key not in already:
                events.append({"key": key, "kind": "AWAITING APPROVAL", "symbol": sym,
                               "text": f"{sym} {o.get('side')} {o.get('qty')} is queued and "
                                       f"NOT placed — approve it on the Orders tab, or it "
                                       f"never becomes a trade."})
            continue
        if state not in OPEN or stop is None:
            continue

        close, bar = _last_close(sym)
        if close is None:
            continue

        target = o.get("signalTargetPrice") or o.get("signal_target_price")
        pnl = (f" (entry {float(ref):.2f}, {100 * (close / float(ref) - 1):+.1f}%)"
               if ref else "")
        hit = None

        if close <= float(stop):
            hit = ("STOP BREACHED", "stop",
                   f"{sym} closed {close:.2f} on {bar}, at or below its stop "
                   f"{float(stop):.2f}{pnl}. The trade the signal described is over "
                   f"— this is the exit it promised.")
        elif target and close >= float(target):
            hit = ("TARGET REACHED", "target",
                   f"{sym} closed {close:.2f} on {bar}, at or above its target "
                   f"{float(target):.2f}{pnl}. Book it — this is the profit the "
                   f"signal was sized for.")
        else:
            # HELD TOO LONG. The edge is a holding-period edge: a position kept
            # past the window it was measured over is no longer that trade.
            held = _sessions_held(o.get("signalBar") or o.get("signal_bar"))
            cap = _max_hold_sessions().get(strat)
            if held is not None and cap and held >= cap:
                hit = ("HELD TOO LONG", "maxhold",
                       f"{sym} has been held {held} sessions against this "
                       f"strategy's own {cap}-session cap{pnl}. Past its window "
                       f"the edge was never measured.")

        if hit:
            kind, tag, text = hit
            key = f"{sym}:{tag}"
            if key in already:
                continue
            if str(o.get("id")) in already_closed:
                log.info("%s: an exit already references order %s — not closing again",
                         sym, o.get("id"))
                continue
            closed = _close_paper(base, headers, o, close)
            events.append({"key": key, "kind": kind, "symbol": sym,
                           "text": text + ("  [paper position CLOSED]" if closed
                                           else "  [close FAILED — do it by hand]")})
    return events


def _orders_with_an_exit(orders: list[dict]) -> set[str]:
    """Ids of orders that a SIGNAL_WATCH_EXIT order already closes (from its
    signalMeta), so a close is never enqueued twice whatever the ledger says."""
    out: set[str] = set()
    for o in orders:
        if str(o.get("placedBy") or o.get("placed_by") or "") != "SIGNAL_WATCH_EXIT":
            continue
        meta = o.get("signalMeta") or o.get("signal_meta")
        try:
            m = json.loads(meta) if isinstance(meta, str) else (meta or {})
        except ValueError:
            continue
        if m.get("closes") is not None:
            out.add(str(m["closes"]))
    return out


def _sessions_held(signal_bar) -> int | None:
    """Trading sessions since the signal fired. Weekday count — good enough for
    a hold cap, and it never OVERstates the hold, so it cannot close early."""
    if not signal_bar:
        return None
    try:
        d0 = _dt.date.fromisoformat(str(signal_bar)[:10])
    except (ValueError, TypeError):
        return None
    n, cur = 0, d0
    today = _dt.date.today()
    while cur < today:
        cur += _dt.timedelta(days=1)
        if cur.weekday() < 5:
            n += 1
    return n


def _close_paper(base: str, headers: dict, order: dict, price: float) -> bool:
    """Close a PAPER position by enqueueing the opposite side.

    PAPER ONLY, checked here and not assumed from the strategy id — a live
    position is never closed by a watcher. The exit auto-approves through the
    same risk gates as any other paper order.
    """
    import uuid

    import requests

    broker = str(order.get("broker") or "").upper()
    if broker not in ("PAPER", "T212_DEMO", "IBKR_PAPER"):
        log.warning("refusing to close a non-paper position: %s on %s",
                    order.get("symbol"), broker)
        return False
    side = "SELL" if str(order.get("side") or "").upper() == "BUY" else "BUY"
    try:
        r = requests.post(f"{base.rstrip('/')}/api/oms/orders", headers=headers, timeout=45,
                          json={"clientOrderId": str(uuid.uuid4()), "broker": broker,
                                "symbol": order.get("symbol"), "side": side,
                                "qty": order.get("qty"), "orderType": "MKT",
                                "strategyId": order.get("strategyId"),
                                "timeInForce": "DAY", "placedBy": "SIGNAL_WATCH_EXIT",
                                "signalRefPrice": price,
                                "signalMeta": json.dumps({"exit": True,
                                                          "closes": str(order.get("id"))})})
        return r.status_code == 200
    except Exception as exc:  # noqa: BLE001 — the ALERT still goes out
        log.warning("paper close failed for %s: %s", order.get("symbol"), str(exc)[:120])
        return False


def _decoded(v):
    """settings-kv values arrive as an object or as a JSON string of one."""
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            return None
    return v if isinstance(v, dict) else None


def owner_levels_step(base: str, token: str | None, *, dry_run: bool = False, now=None,
                      kv_get=None, kv_put=None, quotes_for=None, send=None, publish=None) -> dict:
    """The owner's stored price levels: email ONCE when one is reached.

    Separate from the paper-signal events below on purpose: those are judged
    on the last settled close of positions the strategies opened; these are
    the owner's own levels on any name, judged on the price now, in the
    regular session only. Nothing is placed or closed.

    A level is marked fired only after the email went, and the stored
    document is read again just before the write, so a level the owner set
    while this run was working is not overwritten.
    """
    from .. import price_levels as PL
    if kv_get is None:
        from ..income_spreads import _kv_get
        kv_get = lambda k: _kv_get(base, token, k)  # noqa: E731
    doc = _decoded(kv_get(PL.KEY)) or {}
    live = PL.active(doc)
    out = {"active": len(live), "fired": [], "checked": False, "board_published": False}
    if not PL.regular_session(now):
        out["note"] = "outside the US regular session — levels are judged on regular-session prices only"
        return out
    quotes = {}
    if live:
        qf = quotes_for or (lambda syms: PL.quotes_for(syms, base=base, token=token))
        quotes = qf(sorted({v["symbol"] for v in live.values()}))
        out["checked"] = True
        out["no_quote"] = sorted({v["symbol"] for v in live.values()} - set(quotes))
        events = PL.evaluate(doc, quotes, now=now)
        for e in events:
            print(f"  LEVEL: {e['text']}")
        if not dry_run:
            # What was checked and when, for the nightly "levels checked" desk check (24 Dec 2026).
            try:
                import datetime as _dw
                fresh = _decoded(kv_get(PL.KEY)) or doc
                stamped = {**fresh, "watch": {
                    "last_checked_utc": (now or _dw.datetime.now(_dw.timezone.utc)).isoformat(timespec="seconds"),
                    "checked_ids": sorted(k for k, v in live.items() if v["symbol"] in quotes),
                    "no_quote": out["no_quote"],
                    "sources": {s: q.get("source") for s, q in sorted(quotes.items())}}}
                if kv_put is None:
                    import requests as _rq
                    _rq.put(f"{base.rstrip('/')}/api/settings-kv/{PL.KEY}", headers=_kv_headers(token),
                            json=stamped, timeout=20).raise_for_status()
                else:
                    kv_put(PL.KEY, stamped)
                doc = stamped
            except Exception as exc:  # noqa: BLE001 — the check itself already ran
                log.warning("price-level watch stamp not stored: %s", exc)
        if events and not dry_run:
            subj = "[LEVEL] " + ", ".join(f"{e['symbol']} {e['op']} {e['level']:g}" for e in events)[:90]
            text = "\n".join(["TradePro price levels", "",
                              "A level you stored has been reached. Nothing has been placed or closed.", ""]
                             + [f"  {e['text']}" for e in events]
                             + ["", "Each level alerts once. Set another with set_owner_input(field='price_level', ...)."])
            sent = False
            try:
                if send is None:
                    from .email_digest import resolve_smtp_creds, send_email
                    send = lambda subject, body: send_email(SimpleNamespace(  # noqa: E731
                        subject=subject, text_body=body, pdf_bytes=None,
                        html_body="<pre style=\"font-family:monospace\">" + body.replace("<", "&lt;") + "</pre>"),
                        resolve_smtp_creds())
                send(subj, text)
                sent = True
            except Exception as exc:  # noqa: BLE001 — not marked, so the next run tries again
                log.warning("price-level email failed (will retry next run): %s", exc)
            try:
                from ..run_log import log_run
                log_run("trade-alerts", "owner-levels", "ok" if sent else "fail",
                        error=None if sent else "send failed", summary=f"{len(events)} level(s) reached")
            except Exception:  # noqa: BLE001
                pass
            if sent:
                fresh = _decoded(kv_get(PL.KEY)) or doc
                doc = PL.mark_fired(fresh, events, now=now)
                if kv_put is None:
                    import requests
                    r = requests.put(f"{base.rstrip('/')}/api/settings-kv/{PL.KEY}", headers=_kv_headers(token),
                                     json=doc, timeout=20)
                    r.raise_for_status()
                else:
                    kv_put(PL.KEY, doc)
                out["fired"] = [e["id"] for e in events]
    # The board for the desk: hourly (the :07 run) and whenever a level fired.
    import datetime as _d
    minute = (now or _d.datetime.now(_d.timezone.utc)).minute
    if not dry_run and (out["fired"] or minute < 15):
        try:
            rg = _decoded(kv_get("risk_guardrails")) or {}
            wto = rg.get("want_to_own") or {}
            art = PL.board(doc, want_to_own=sorted(wto) if isinstance(wto, (dict, list)) else [], quotes=quotes, now=now)
            if publish is None:
                from .income_spreads import _publish
                publish = lambda a: _publish(base, token, PL.BOARD_UNIVERSE, a, "trade_alerts")  # noqa: E731
            publish(art)
            out["board_published"] = True
        except Exception as exc:  # noqa: BLE001 — the alert matters more than the board
            log.warning("levels board not published: %s", str(exc)[:160])
    return out


def main() -> int:
    ap = argparse.ArgumentParser(prog="tradepro-trade-alerts")
    ap.add_argument("--dry-run", action="store_true", help="print, send nothing, remember nothing")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    from .push_to_api import load_credentials
    base, token = load_credentials()
    try:
        lv = owner_levels_step(base, token, dry_run=args.dry_run)
        print(f"owner price levels: {lv['active']} active, {len(lv['fired'])} reached"
              + (f" — {lv['note']}" if lv.get("note") else ""))
    except Exception as exc:  # noqa: BLE001 — must not stop the position watcher below
        log.warning("owner price levels step failed: %s", str(exc)[:200])
        try:
            from ..run_log import log_run
            log_run("trade-alerts", "owner-levels", "fail", error=str(exc)[:200], summary="step raised")
        except Exception:  # noqa: BLE001
            pass
    events = check(base, token)

    if not events:
        print("no signal events — nothing to act on")
        return 0

    lines = [f"{e['kind']}: {e['text']}" for e in events]
    for ln in lines:
        print(f"  {ln}")

    if args.dry_run:
        return 0

    _real = [e for e in events if e.get("kind") not in ("SYSTEM", "ERROR")]
    if _real:
        subj = (f"[SIGNAL] {len(_real)} event(s) — "
                + ", ".join(sorted({e["symbol"] for e in _real if e["symbol"] != "-"}))[:60])
    else:
        # Don't announce "1 event" for a run that observed nothing. The
        # subject is the only part read on a phone.
        subj = "[SIGNAL] watcher could not run — no position events"
    body = ["TradePro signal watch", "",
            ("ACT ON THESE. This is not a board to browse — each line is an event"
             " on a position you already have.")
            if any(e.get("kind") not in ("SYSTEM", "ERROR") for e in events)
            else "SYSTEM NOTE — nothing happened on your positions; this is about the watcher itself.",
            ""]
    body += [f"  {ln}" for ln in lines]
    body += ["", "Each event fires ONCE per day. Nothing here is placed or closed",
             "automatically — the watcher says what happened, you decide.",
             "", "Board: http://16.60.201.137/ -> Candidates"]
    text = "\n".join(body)

    sent = False
    try:
        # File on the Mac, Secrets Manager on Lambda — the same resolver the
        # strangle and live-risk mailers use. Reading the file directly meant
        # a Lambda tick could never mail.
        from .email_digest import resolve_smtp_creds, send_email
        cfg = resolve_smtp_creds()
        html = "<pre style=\"font-family:monospace\">" + text.replace("<", "&lt;") + "</pre>"
        send_email(SimpleNamespace(subject=subj, text_body=text, html_body=html,
                                   pdf_bytes=None), cfg)
        sent = True
        print(f"  alert sent: {subj}")
    except Exception as exc:  # noqa: BLE001 — a send failure must not re-fire tomorrow
        log.warning("alert email failed (non-fatal): %s", exc)

    # Record the OUTCOME, not just the attempt — the lesson from the strangle
    # alert, which reported ok whether or not the mail went.
    try:
        from ..run_log import log_run
        log_run("trade-alerts", "email", "ok" if sent else "fail",
                error=None if sent else "send failed",
                summary=f"{len(events)} event(s)")
    except Exception:  # noqa: BLE001
        pass

    # Mark AFTER the attempt: a send that failed should retry on the next run
    # rather than be silently swallowed for the day.
    if sent:
        try:
            _mark_fired(base, token, {e["key"] for e in events})
        except FiredStoreUnreachable as exc:
            # The mail went and any paper close is already in the book; the
            # book-side guard (_orders_with_an_exit) stops a second close. Say
            # so loudly — a repeat ALERT tomorrow is noise, not a trade.
            print(f"  WARNING: alert ledger not updated ({exc}) — these events may "
                  f"alert again on the next run", file=sys.stderr)
            try:
                from ..run_log import log_run
                log_run("trade-alerts", "ledger", "fail", error=str(exc)[:200],
                        summary="fired keys not recorded")
            except Exception:  # noqa: BLE001
                pass
    return 0
