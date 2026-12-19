"""The swing playbook on IBKR PAPER (owner asked 19 Dec 2026; SWING_PLAYBOOK_V1.md).

Two lanes, each its own strategy id so their fills never mix:

  swing_playbook_ibkr        fast lane — setup A at the close on a sector leader
  swing_playbook_trend_ibkr  trend lane — a steady large cap on weakness

Both read the nightly playbook log (swing_playbook_feed) and never recompute
it, so the log, the MCP record and the orders name the same stocks:

  * BUY at the next open every name the log listed on last night's close;
  * SELL at the next open every name the log has since closed (stop, target,
    day 5, a switch turning off; for the trend lane the target or the 50-day).

So each order is the log's trade, one open later. That lag is the point: the
log books the official close, the order gets what the market gives, and the
difference between the two is measured on the board (`book_vs_orders`). Every
order carries the close it was decided on — sells too, which no earlier lane
recorded — so entry and exit cost can be read from the order record alone.

Known difference from the written rule: the log sells half at +4% and the rest
later; this lane holds the whole position until the log closes the trade (the
chassis keeps one whole position per name).

On daily closes both lanes FAILED their backtest gates. This is execution
practice on an unproven rule, in the paper account only.
"""
from __future__ import annotations

import dataclasses
import logging
from datetime import UTC, date, datetime, timedelta

from ...signals.relative_drop import RelativeDropSignals
from ..registry import register_strategy
from ..strategy import OrderSide
from .momentum_rotation import MomentumRotationStrategy, pick_order_to_show
from .relative_drop import DEAD, RelativeDropStrategy, own_net, sessions

_log = logging.getLogger(__name__)
FEED = "swing_playbook"                     # the nightly log's publish
BOARD = "swing-playbook-orders"


def todays_list(artifact: dict, today: date, lane: str = "fast_lane") -> dict:
    """Last night's log for TODAY's open: what to buy, what is still open on
    the log, what it has closed. Pure. `fresh` is False whenever the log is not
    the one built on the close right before today — then nothing is bought and
    nothing is sold on its say-so."""
    out = {"picks": [], "rows": {}, "open": {}, "closed": {}, "fresh": False, "not_bought": {}}
    if today not in sessions(today, today):
        return {**out, "note": "no US session today"}
    prior = sessions(today - timedelta(days=12), today - timedelta(days=1))[-1].isoformat()
    last = (artifact or {}).get("signal_bar")
    if not last:
        return {**out, "error": "no list for today: the playbook log is not published"}
    if last >= today.isoformat():
        return {**out, "signal_date": last, "note": "the log is already for the next session"}
    if last != prior:
        return {**out, "signal_date": last,
                "error": f"the published log is for the {last} close, and today needs the {prior} close; "
                         f"buying nothing and selling nothing on it"}
    block = artifact.get(lane) or {}
    rows, skipped = {}, {}
    for r in block.get("candidates") or []:
        if lane == "fast_lane" and not (r.get("earnings") or {}).get("checked"):
            skipped[r["symbol"]] = "its earnings date could not be checked"
            continue
        rows[r["symbol"]] = r
    # fast lane: the log lists strongest 20-day return first; trend lane: most traded first
    picks = list(rows) if lane == "fast_lane" else sorted(rows, key=lambda s: (-(rows[s].get("traded_value_20d_musd") or 0), s))
    closed: dict[str, dict] = {}
    for x in block.get("closed") or []:
        if x.get("exit_date") and x["exit_date"] > closed.get(x["symbol"], {}).get("exit_date", ""):
            closed[x["symbol"]] = x
    return {**out, "picks": picks, "rows": rows, "not_bought": skipped, "signal_date": prior, "fresh": True,
            "listed": {r["symbol"] for r in block.get("candidates") or []},
            "open": {x["symbol"]: x for x in block.get("open") or []}, "closed": closed,
            "all_closed": list(block.get("closed") or []), "note": artifact.get("headline")}


class PlaybookSignals(RelativeDropSignals):
    MAX_HOLD = 5
    TAG = "swing playbook entry"

    def stop_price(self, price: float) -> float:
        r = self.s._row() or {}
        return float(r.get("stop_close_at_or_below") or 0.0)

    def target_price(self, closes, i):
        r = self.s._row() or {}
        return r.get("sell_half_at") or r.get("target")

    def entry_reason(self, closes, i) -> str:
        r = self.s._row() or {}
        return (f"{self.s.RULE_LABEL}: listed by the nightly log on the {self.s._todays().get('signal_date')} close "
                f"at {r.get('close')}; bought at this open, sold at the open after the log closes the trade")


@register_strategy("swing_playbook")
class SwingPlaybookStrategy(RelativeDropStrategy):
    RULE_LABEL = "swing playbook, fast lane"
    LANE = "fast_lane"
    MAX_CONCURRENT = 3            # the playbook's own caps: 3 open swings, 2 in one sector
    MAX_PER_SECTOR: int | None = 2
    TRADE_USD = 5_000.0           # about 5% of a 100k paper sleeve, as the playbook sizes
    ENTRY_UNTIL = (11, 0)
    #: If the log cannot be read, a fast-lane trade is still sold once it has
    #: been held this many sessions (the rule's own limit is 5 after the entry).
    BACKSTOP_SESSIONS: int | None = 8
    HOW_IT_SELLS = "market order at the open after the log closes the trade (stop, target, day 5, a switch off)"
    FEED = FEED                   # the publish the lane reads its list from
    WARNING = "Execution practice on a rule that FAILED its daily-close backtest; not a trade recommendation."
    DIFFERS = ("the whole position is held until the log closes the trade; "
               "the log's half-sale at +4% is not copied")

    def __init__(self, *a, **kw) -> None:
        super().__init__(*a, **kw)
        self.SIGNALS = PlaybookSignals(self)

    # ── the list ──────────────────────────────────────────────────────────
    def _todays(self) -> dict:
        if self._list is None:
            try:
                import requests

                from ...cli.push_to_api import load_credentials
                base, token = load_credentials()
                r = requests.get(f"{base.rstrip('/')}/api/today-setups/{self.FEED}/latest",
                                 headers={"Authorization": f"Bearer {token}"} if token else {}, timeout=30)
                r.raise_for_status()
                self._list = todays_list(r.json().get("artifact") or {}, self._now().date(), self.LANE)
            except Exception as exc:  # noqa: BLE001 — no list: no entries, and exits wait for it
                self._list = {**todays_list({}, date(2000, 1, 1)), "error": f"the log could not be read: {str(exc)[:120]}"}
            _log.info("%s list: %s", self.RULE_LABEL,
                      {k: (sorted(v) if isinstance(v, (set, dict)) else v) for k, v in self._list.items()
                       if k not in ("rows", "all_closed")})
        return self._list

    def _fund(self, sym: str) -> str | None:
        t = self._todays()
        return (t["rows"].get(sym) or t["open"].get(sym) or {}).get("fund")

    def _sector_full(self, sym: str, used: set[str]) -> bool:
        if self.MAX_PER_SECTOR is None or not self._fund(sym):
            return False
        return sum(1 for u in used if u != sym and self._fund(u) == self._fund(sym)) >= self.MAX_PER_SECTOR

    def _used(self, orders: list[dict]) -> set[str]:
        today = self._now().date().isoformat()
        live = {MomentumRotationStrategy._sym(o) for o in orders if str(o.get("side") or "").upper() == "BUY"
                and str(o.get("createdAtUtc") or "")[:10] == today
                and (str(o.get("state") or "").upper() not in DEAD or float(o.get("filledQty") or 0) > 0)}
        return set(own_net(orders)) | live | set(self.in_flight_symbols())

    # ── decisions ─────────────────────────────────────────────────────────
    def _wants_entry(self) -> bool:
        if not super()._wants_entry():
            return False
        orders = self._own_orders()
        return orders is not None and not self._sector_full(self._cur, self._used(orders))

    def _wants_exit(self):
        now, sym, t = self._now(), self._cur, self._todays()
        clock = (now.hour, now.minute)
        if now.date() not in sessions(now.date(), now.date()) or not (9, 30) <= clock < (16, 0):
            return False, None                              # a market order waits for the session
        held = self._sessions_held(sym)
        if held <= 1:
            return False, None                              # bought today
        if t.get("fresh"):
            if sym in t["open"] or sym in t["listed"]:
                return False, None                          # the log still holds it (or re-listed it last night)
            c = t["closed"].get(sym)
            return True, (f"log closed it {c['exit_date']}: {c.get('exit_reason')}" if c else "not open on the log")
        if self.BACKSTOP_SESSIONS is not None and held >= self.BACKSTOP_SESSIONS:
            return True, f"held {held} sessions and the log cannot be read"
        return False, None

    def on_bar(self, bar):  # type: ignore[override]
        t, out = self._todays(), []
        for o in super().on_bar(bar):
            if o.side == OrderSide.BUY:
                r = t["rows"].get(o.symbol) or {}
                o = dataclasses.replace(o, signal_ref_price=r.get("close"), signal_bar=t.get("signal_date"),
                                        risk_stop_price=r.get("stop_close_at_or_below"),
                                        risk_target_price=r.get("sell_half_at") or r.get("target"))
            else:
                c = t["closed"].get(o.symbol) or {}
                # the close the log sold at: what this order's fill is measured against
                o = dataclasses.replace(o, signal_ref_price=c.get("exit_price"), signal_bar=c.get("exit_date"))
            out.append(o)
        return out

    def _ranked_today(self, bar):  # type: ignore[override]
        """The log's order, without names that cannot be bought."""
        t, orders = self._todays(), self._own_orders()
        used = self._used(orders or [])
        return [s for s in t["picks"]
                if not super(RelativeDropStrategy, self).position_for(s).quantity
                and self._size(float(t["rows"][s].get("close") or 0)) > 0 and not self._sector_full(s, used)]

    # ── the record other agents read ──────────────────────────────────────
    def board(self) -> dict:
        t, orders, now = self._todays(), self._own_orders(), self._now()
        mine = sorted(orders or [], key=lambda o: str(o.get("createdAtUtc")))
        today = now.date().isoformat()
        sym_of = MomentumRotationStrategy._sym

        def side(o: dict) -> str:
            return str(o.get("side") or "").upper()

        buys = []
        for s in t["picks"]:
            o = pick_order_to_show([x for x in mine if sym_of(x) == s and side(x) == "BUY"
                                    and str(x.get("createdAtUtc") or "")[:10] == today]) or {}
            r = t["rows"][s]
            buys.append({"symbol": s, "signal_close": r.get("close"), "fund": r.get("fund"),
                         "stop_close_at_or_below": r.get("stop_close_at_or_below"),
                         "target": r.get("sell_half_at") or r.get("target"),
                         "order": ({"state": o.get("state"), "qty": o.get("qty"), "filled": o.get("filledQty"),
                                    "price": o.get("avgFillPrice"), "reason": o.get("cancelledReason")} if o else None),
                         "note": None if o else ("not ordered: the buying window (open to 11:00 New York) has closed"
                                                 if (now.hour, now.minute) >= self.ENTRY_UNTIL else
                                                 "not ordered yet (3 open at most, 2 in one sector)"
                                                 if self.MAX_PER_SECTOR else "not ordered yet")})
        net, held = own_net(mine), []
        for s, q in sorted(net.items()):
            b = next((x for x in reversed(mine) if sym_of(x) == s and side(x) == "BUY" and x.get("avgFillPrice")), {})
            lg = t["open"].get(s) or t["closed"].get(s) or {}
            held.append({"symbol": s, "shares": q, "bought_at": b.get("avgFillPrice"),
                         "bought_on": self._entry_bar.get(s), "sessions_held": self._sessions_held(s) or None,
                         "log_entry_close": lg.get("entry_price"),
                         "log_state": ("open" if s in t["open"] else f"closed {lg.get('exit_date')}: {lg.get('exit_reason')}"
                                       if s in t["closed"] else None) if t.get("fresh") else "log not readable",
                         **({} if not self.is_inherited(s) else
                            {"warning": "our orders show these shares but the lane is not managing them "
                                        "(partly filled order, or the broker does not hold them)"})})
        # every round trip, beside the same trade as the log booked it
        log_by = {(x["symbol"], x.get("entry_date")): x for x in t.get("all_closed") or []}
        trips, last_buy = [], {}
        for o in mine:
            s = sym_of(o)
            if not o.get("avgFillPrice") or float(o.get("filledQty") or 0) <= 0:
                continue
            if side(o) == "BUY":
                last_buy[s] = o
            elif s in last_buy:
                b = last_buy.pop(s)
                lg = log_by.get((s, str(b.get("signalBar") or "")[:10])) or {}
                bref, sref = b.get("signalRefPrice"), o.get("signalRefPrice")
                trips.append({
                    "symbol": s, "bought_on": str(b["createdAtUtc"])[:10], "bought_at": b["avgFillPrice"],
                    "sold_on": str(o["createdAtUtc"])[:10], "sold_at": o["avgFillPrice"],
                    "pct": round(100 * (o["avgFillPrice"] / b["avgFillPrice"] - 1), 2),
                    "log_pct": lg.get("ret_pct"), "log_exit": lg.get("exit_reason"),
                    "paid_vs_signal_close_pct": round(100 * (b["avgFillPrice"] / bref - 1), 2) if bref else None,
                    "sold_vs_log_exit_close_pct": round(100 * (o["avgFillPrice"] / sref - 1), 2) if sref else None})

        def mean(k: str):
            v = [x[k] for x in trips if x.get(k) is not None]
            return round(sum(v) / len(v), 2) if v else None

        both = [x for x in trips if x["log_pct"] is not None]
        return {"strategy": f"{self.RULE_LABEL.capitalize()} — paper orders", "strategy_id": self.strategy_id,
                "account": "IBKR PAPER", "generated_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
                "signal_date": t.get("signal_date"), "error": t.get("error"), "note": t.get("note"),
                "orders_readable": orders is not None, "buys_today": buys, "not_bought": t.get("not_bought") or {},
                "held": held, "closed": trips[-40:],
                "book_vs_orders": {
                    "round_trips": len(trips), "orders_mean_pct": mean("pct"),
                    "matched_to_the_log": len(both),
                    "log_mean_pct_same_trades": round(sum(x["log_pct"] for x in both) / len(both), 2) if both else None,
                    "orders_mean_pct_same_trades": round(sum(x["pct"] for x in both) / len(both), 2) if both else None,
                    "mean_paid_vs_signal_close_pct": mean("paid_vs_signal_close_pct"),
                    "mean_sold_vs_log_exit_close_pct": mean("sold_vs_log_exit_close_pct"),
                    "note": "the log books the official close; the order trades the next open. Under 20 round trips "
                            "this is a count, not a result."},
                "rules": {"usd_per_trade": self.TRADE_USD, "max_open": self.MAX_CONCURRENT,
                          "max_per_sector": self.MAX_PER_SECTOR, "buy": "market order, open to 11:00 New York",
                          "sell": self.HOW_IT_SELLS,
                          "differs_from_the_log": self.DIFFERS},
                "warning": self.WARNING}

    def publish(self) -> None:
        import os

        from ...cli import push_to_api as _pta
        base, token = _pta.load_credentials()
        _pta.push("today-setups", {"universe": self.BOARD, "label": "latest", "uploaded_by": os.uname().nodename,
                                   "artifact": self.board()}, base.rstrip("/"), token)

    BOARD = BOARD


@register_strategy("swing_playbook_trend")
class SwingPlaybookTrendStrategy(SwingPlaybookStrategy):
    RULE_LABEL = "swing playbook, trend lane"
    LANE = "trend_lane"
    BOARD = "swing-playbook-trend-orders"
    MAX_CONCURRENT = 5
    MAX_PER_SECTOR = None
    TRADE_USD = 2_000.0
    #: The trend lane has no time limit and no stop, as written: with the log
    #: unreadable it holds.
    BACKSTOP_SESSIONS = None
    HOW_IT_SELLS = "market order at the open after the log closes the trade (+9%, or a close back below the 50-day)"


@register_strategy("desk_verdict")
class DeskVerdictStrategy(SwingPlaybookStrategy):
    """BUY verdicts of the nightly desk list, booked in the paper account
    (DESK_VERDICT_V1 amendment 3; owner, 19 Dec 2026: "you book in paper
    trading"). The list keeps the book (`paper_lane`); this lane trades it one
    open later, exactly as the playbook lanes trade their log."""
    RULE_LABEL = "desk verdicts"
    LANE = "paper_lane"
    FEED = "desk_verdicts"
    BOARD = "desk-verdict-orders"
    MAX_CONCURRENT = 5
    MAX_PER_SECTOR = None
    TRADE_USD = 2_000.0
    BACKSTOP_SESSIONS = 25
    HOW_IT_SELLS = "market order at the open after the book closes the trade (stop, first target, session 20)"
    WARNING = ("Execution practice on judgement rules that FAILED their backtest (2 of 5); paper account only, "
               "not a trade recommendation.")
    DIFFERS = "none: the book and the lane both hold the whole position to the stop, the first target or session 20"
