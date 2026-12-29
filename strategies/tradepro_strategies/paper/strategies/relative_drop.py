"""Relative drop, on IBKR PAPER — execution practice (owner approved 16 Dec 2026).

Buys the names the nightly relative-drop paper book published for this open and
sells each one late in its 10th session (RELATIVE_DROP_BOOK_V1). $2,000 a
trade, at most 5 open. The rule is UNPROVEN; this lane exists to learn what our
orders really get, beside the book that assumes the open and the close.

The list is READ from the published book, never recomputed, so the email, the
MCP record and the orders cannot name different stocks.

Swing's chassis supplies the safety: sells are checked against the broker
first, an unreadable broker or OMS means no order, one working exit at a time.
Added here, because this account is shared:
  * a name the account already holds for anyone else is never bought;
  * a sell is never larger than this strategy's own net fills.
"""
from __future__ import annotations

import dataclasses
import logging
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from ...relative_drop import HOLD
from ...signals.relative_drop import RelativeDropSignals
from ..registry import register_strategy
from .mean_reversion_swing import MeanReversionSwingStrategy
from .momentum_rotation import MomentumRotationStrategy, pick_order_to_show

_log = logging.getLogger(__name__)
NY = ZoneInfo("America/New_York")
BOARD = "relative-drop-orders"
DEAD = ("REJECTED", "CANCELLED", "EXPIRED")


def sessions(start: date, end: date) -> list[date]:
    from ...momentum_rotation import _sessions
    return list(_sessions(start, end))


def todays_list(artifact: dict, today: date) -> dict:
    """The published buys for TODAY's open, or why there are none. Pure.

    Only the list built on the close right before today counts: an older one is
    a missed night, and buying it would be buying at the wrong open."""
    if today not in sessions(today, today):
        return {"picks": [], "rows": {}, "note": "no US session today"}
    prior = sessions(today - timedelta(days=12), today - timedelta(days=1))[-1].isoformat()
    book = (artifact or {}).get("relative_drop") or {}
    last = book.get("last_session")
    if not last:
        why = ((artifact or {}).get("errors") or {}).get("relative_drop") or "the paper book is not in the nightly record"
        return {"picks": [], "rows": {}, "error": f"no list for today: {why}"}
    if last >= today.isoformat():
        return {"picks": [], "rows": {}, "signal_date": last, "note": "the list is already for the next session"}
    if last != prior:
        return {"picks": [], "rows": {}, "signal_date": last,
                "error": f"the published list is for the {last} close, and today needs the {prior} close; buying nothing"}
    rows = {r["symbol"]: r for r in book.get("buy_at_next_open_on_paper") or [] if r.get("signal_date") == prior}
    return {"picks": sorted(rows, key=lambda s: (rows[s]["behind_spy_pct"], s)), "rows": rows,
            "signal_date": prior, "note": book.get("state")}


def own_net(orders: list[dict]) -> dict[str, float]:
    """Shares THIS strategy bought less those it sold, from actual fills."""
    out: dict[str, float] = {}
    for o in orders:
        s = MomentumRotationStrategy._sym(o)
        q = float(o.get("filledQty") or 0)
        out[s] = out.get(s, 0.0) + (q if str(o.get("side") or "").upper() == "BUY" else -q)
    return {s: q for s, q in out.items() if q > 0}


def why_not_ordered(sym: str, held: list[str], max_open: int, max_per_sector: int | None,
                    sector_full: bool, window_closed: bool) -> str:
    """Why a listed name has no order today, in the lane's own numbers. Pure.
    Before 30 Dec 2026 every such name said "the buying window has closed",
    which was true of the clock and hid the reason: the lane was full."""
    if sym not in held and len(held) >= max_open:
        return (f"not ordered: the lane holds {len(held)} of its {max_open} positions "
                f"({', '.join(held)}); it buys again when one is sold")
    if sector_full:
        return f"not ordered: the lane already holds {max_per_sector} names in this sector"
    if window_closed:
        return "not ordered: the buying window (open to 11:00 New York) has closed"
    return (f"not ordered yet ({max_open} open at most, {max_per_sector} in one sector)"
            if max_per_sector else f"not ordered yet ({max_open} open at most)")


@register_strategy("relative_drop")
class RelativeDropStrategy(MeanReversionSwingStrategy):
    RULE_LABEL = "relative drop"
    MAX_CONCURRENT = 5
    TRADE_USD = 2_000.0
    #: The rule buys at the open. A placement that fails is retried until this
    #: time, then the name is let go rather than bought at a different price.
    ENTRY_UNTIL = (11, 0)
    #: The rule sells at the 10th session's close; the lane ticks every 15 min.
    EXIT_FROM = (15, 30)

    _own_orders = MomentumRotationStrategy._own_orders      # OMS read, once a run; None = unreadable

    def __init__(self, *a, **kw) -> None:
        super().__init__(*a, **kw)
        self.SIGNALS = RelativeDropSignals(self)
        self._cur: str | None = None
        self._list: dict | None = None

    # ── clock and list ────────────────────────────────────────────────────
    def _now(self) -> datetime:
        return datetime.now(UTC).astimezone(NY)

    def _todays(self) -> dict:
        if self._list is None:
            try:
                import requests

                from ...cli.push_to_api import load_credentials
                base, token = load_credentials()
                r = requests.get(f"{base.rstrip('/')}/api/today-setups/shadow-books/latest",
                                 headers={"Authorization": f"Bearer {token}"} if token else {}, timeout=30)
                r.raise_for_status()
                self._list = todays_list(r.json().get("artifact") or {}, self._now().date())
            except Exception as exc:  # noqa: BLE001 — no list: no entries; exits do not need it
                self._list = {"picks": [], "rows": {}, "error": f"the list could not be read: {str(exc)[:120]}"}
            _log.info("relative drop list: %s", {k: v for k, v in self._list.items() if k != "rows"})
        return self._list

    def _row(self) -> dict | None:
        return self._todays()["rows"].get(self._cur)

    # ── ownership ─────────────────────────────────────────────────────────
    def position_for(self, symbol: str):  # type: ignore[override]
        """The account's position, capped at what this strategy itself bought."""
        pos = super().position_for(symbol)
        if pos.quantity > 0 and not self.is_inherited(symbol):
            orders = self._own_orders()
            own = int(own_net(orders).get(symbol, 0)) if orders is not None else 0
            if own < pos.quantity:
                return dataclasses.replace(pos, quantity=own)
        return pos

    def _history(self, sym, bar):  # type: ignore[override]
        """A time exit must not depend on the bar store having the name."""
        closes, err = super()._history(sym, bar)
        if closes is None and not self.is_inherited(sym):
            self._dates = None
            return [float(bar.close)], None
        return closes, err

    # ── decisions ─────────────────────────────────────────────────────────
    def _wants_entry(self) -> bool:
        now, sym = self._now(), self._cur
        if sym not in self._todays()["picks"] or (now.hour, now.minute) >= self.ENTRY_UNTIL:
            return False
        orders = self._own_orders()
        if orders is None or super().position_for(sym).quantity:
            return False                                    # OMS unreadable, or the account holds it already
        today = now.date().isoformat()
        live = [o for o in orders if str(o.get("side") or "").upper() == "BUY"
                and str(o.get("createdAtUtc") or "")[:10] == today
                and (str(o.get("state") or "").upper() not in DEAD or float(o.get("filledQty") or 0) > 0)]
        # A buy sent by an earlier tick is not in this process's memory: the OMS is where it shows.
        if any(MomentumRotationStrategy._sym(o) == sym for o in live):
            return False
        used = set(own_net(orders)) | {MomentumRotationStrategy._sym(o) for o in live} | set(self.in_flight_symbols())
        return len(used) < self.MAX_CONCURRENT

    def _sessions_held(self, sym: str) -> int:
        """The entry session counts as the 1st, as in the book."""
        start = self._entry_bar.get(sym)
        return len(sessions(date.fromisoformat(start), self._now().date())) if start else 0

    def _wants_exit(self):
        now, held = self._now(), self._sessions_held(self._cur)
        t = (now.hour, now.minute)
        if now.date() not in sessions(now.date(), now.date()) or not (9, 30) <= t < (16, 0):
            return False, None                              # a market order waits for the session
        return (held > HOLD or (held == HOLD and t >= self.EXIT_FROM)), "time"

    def on_bar(self, bar):  # type: ignore[override]
        self._cur = bar.symbol
        if bar.symbol not in self._todays()["picks"] and self.is_inherited(bar.symbol):
            return []                                       # not on the list and not ours
        return [MomentumRotationStrategy._at_market(o) for o in super().on_bar(bar)]

    def _ranked_today(self, bar):  # type: ignore[override]
        """Furthest behind SPY first, without names that cannot be bought."""
        t = self._todays()
        return [s for s in t["picks"] if not super(RelativeDropStrategy, self).position_for(s).quantity
                and self._size(t["rows"][s]["signal_close"]) > 0]

    def _size(self, price: float) -> int:  # type: ignore[override]
        return int(self.TRADE_USD // price) if price > 0 else 0

    # ── the record other agents read ──────────────────────────────────────
    def board(self) -> dict:
        t, orders, now = self._todays(), self._own_orders(), self._now()
        mine = orders or []
        today = now.date().isoformat()

        def last(sym: str, side: str) -> dict:
            o = pick_order_to_show([x for x in mine if MomentumRotationStrategy._sym(x) == sym
                                    and str(x.get("side") or "").upper() == side]) or {}
            return {"state": o.get("state"), "qty": o.get("qty"), "filled": o.get("filledQty"),
                    "price": o.get("avgFillPrice"), "at": o.get("createdAtUtc"), "reason": o.get("cancelledReason")} if o else {}

        net = own_net(mine)
        buys = []
        for s in t["picks"]:
            o = last(s, "BUY")
            if str(o.get("at") or "")[:10] != today:
                o = {}
            buys.append({**t["rows"][s], "order": o or None,
                         "note": None if o else why_not_ordered(
                             s, sorted(net), self.MAX_CONCURRENT, None, False,
                             (now.hour, now.minute) >= self.ENTRY_UNTIL)})
        held = []
        for s, q in sorted(net.items()):
            b, managed = last(s, "BUY"), not self.is_inherited(s)
            n = self._sessions_held(s)
            held.append({"symbol": s, "shares": q, "bought_at": b.get("price"), "bought_on": self._entry_bar.get(s),
                         "sessions_held": n or None, "sells_in_session": HOLD,
                         **({} if managed else {"warning": "our orders show these shares but the lane is not managing "
                                                           "them (partly filled order, or the broker does not hold them)"})})
        done = []
        for o in mine:
            if str(o.get("side") or "").upper() == "SELL" and str(o.get("state") or "").upper() == "FILLED":
                s = MomentumRotationStrategy._sym(o)
                b = max((x for x in mine if MomentumRotationStrategy._sym(x) == s and x.get("avgFillPrice")
                         and str(x.get("side") or "").upper() == "BUY"
                         and str(x.get("createdAtUtc")) < str(o.get("createdAtUtc"))),
                        key=lambda x: str(x.get("createdAtUtc")), default=None)
                if b and o.get("avgFillPrice"):
                    done.append({"symbol": s, "bought_on": str(b["createdAtUtc"])[:10], "bought_at": b["avgFillPrice"],
                                 "sold_on": str(o["createdAtUtc"])[:10], "sold_at": o["avgFillPrice"],
                                 "pct": round(100 * (o["avgFillPrice"] / b["avgFillPrice"] - 1), 2)})
        return {"strategy": "Relative drop — paper orders", "strategy_id": self.strategy_id, "account": "IBKR PAPER",
                "generated_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
                "signal_date": t.get("signal_date"), "error": t.get("error"), "note": t.get("note"),
                "orders_readable": orders is not None, "buys_today": buys, "held": held,
                "closed": sorted(done, key=lambda r: r["sold_on"])[-40:],
                "rules": {"usd_per_trade": self.TRADE_USD, "max_open": self.MAX_CONCURRENT, "hold_sessions": HOLD,
                          "buy": "market order, open to 11:00 New York", "sell": "market order from 15:30 New York in session 10"},
                "warning": "Execution practice on an UNPROVEN rule; not a trade recommendation."}

    def publish(self) -> None:
        import os

        from ...cli import push_to_api as _pta
        base, token = _pta.load_credentials()
        _pta.push("today-setups", {"universe": BOARD, "label": "latest", "uploaded_by": os.uname().nodename,
                                   "artifact": self.board()}, base.rstrip("/"), token)

    def on_session_end(self, session_date) -> None:  # type: ignore[override]
        try:
            self._orders_cache = "unset"                    # show the orders this run just sent
            self.publish()
        except Exception as exc:  # noqa: BLE001 — publishing never breaks a run
            _log.warning("could not publish the relative-drop order board: %s", str(exc)[:120])
