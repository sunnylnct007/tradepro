"""The relative-drop book's SIGNALS adapter for swing's execution chassis.

The RULE is not here: `relative_drop.run()` finds the names on settled bars and
the nightly paper book publishes them. This only answers the chassis's
per-symbol questions (enter? exit?) from the strategy, so its broker checks and
fill handling apply unchanged.
"""
from __future__ import annotations

from ..relative_drop import HOLD


class RelativeDropSignals:
    MIN_BARS = 1
    MAX_HOLD = HOLD
    TAG = "relative drop entry"

    def __init__(self, strategy):
        self.s = strategy

    def entry_signal(self, closes, i) -> bool:
        return self.s._wants_entry()

    def exit_decision(self, closes, i, *, fill_price, bars_held):
        return self.s._wants_exit()

    def target_price(self, closes, i):
        return None          # leaves on time, not at a price

    def stop_price(self, price: float) -> float:
        return 0.0           # no stop, as studied

    def reward_risk(self, closes, i) -> float:
        return 0.0

    def entry_reason(self, closes, i) -> str:
        r = self.s._row() or {}
        return (f"{r.get('behind_spy_pct')} points against SPY over 5 sessions on the "
                f"{r.get('signal_date')} close, SPY below its 200-day average; "
                f"sells late in session {HOLD}")
