"""Today's market state from SPY: volatility level and trend state.

The same definition REGIME_CONDITIONING_V1 graded (backtests/studies/
regime_conditioning_v1.py): 20-day realised volatility placed in thirds of
its own trailing two years, and Wilder's ADX(14) — under 20 "range", 25 or
more "trend", between them "neutral". Kept here so a nightly job does not
import a study; a test holds the two definitions equal.

Re-graded on excess over each stock's own average on 18 Dec 2026, the swing
rule's entries did best with medium volatility and a trending market. That is
a lead found on the same data, not a rule: the tag is context.
"""
from __future__ import annotations

import statistics as st

TRAILING_YEARS = 2
LEAD_CELL = ("med", "trend")


def adx(h, l, c, i, n=14):
    if i < 2 * n + 1:
        return None
    plus_dm, minus_dm, tr = [], [], []
    for k in range(i - 2 * n + 1, i + 1):
        up, dn = h[k] - h[k - 1], l[k - 1] - l[k]
        plus_dm.append(up if (up > dn and up > 0) else 0.0)
        minus_dm.append(dn if (dn > up and dn > 0) else 0.0)
        tr.append(max(h[k] - l[k], abs(h[k] - c[k - 1]), abs(l[k] - c[k - 1])))
    atr = st.fmean(tr[-n:])
    if atr <= 0:
        return None
    pdi, mdi = 100 * st.fmean(plus_dm[-n:]) / atr, 100 * st.fmean(minus_dm[-n:]) / atr
    if pdi + mdi == 0:
        return None
    return 100 * abs(pdi - mdi) / (pdi + mdi)


def state_at(c, h, l, i) -> tuple[str, str] | None:
    """(vol, trend) at bar i from data up to i only, or None when there is not enough."""
    n, look = len(c), 252 * TRAILING_YEARS
    if i >= n or i < look:
        return None

    def rv(j):
        if j < 21:
            return None
        rets = [c[k] / c[k - 1] - 1 for k in range(j - 19, j + 1) if c[k - 1] > 0]
        return st.pstdev(rets) * (252 ** 0.5) if len(rets) == 20 else None
    now = rv(i)
    if now is None:
        return None
    hist = sorted(x for x in (rv(j) for j in range(i - look, i)) if x is not None)
    if len(hist) < look // 2:
        return None
    lo, hi = hist[len(hist) // 3], hist[2 * len(hist) // 3]
    vol = "low" if now <= lo else ("high" if now >= hi else "med")
    a = adx(h, l, c, i)
    if a is None:
        return None
    return vol, ("range" if a < 20 else ("trend" if a >= 25 else "neutral"))


#: GATED_DIP_PAPER_V1 §3: the entry gate is on when SPY is trending (ADX 25 or
#: more) with medium or high volatility. The one definition; nothing copies it.
GATE_TREND, GATE_VOLS = "trend", ("med", "high")


def gate_on(state: tuple[str, str] | None) -> bool | None:
    """True / False for a labelled session; None when the state could not be computed."""
    if state is None:
        return None
    return state[1] == GATE_TREND and state[0] in GATE_VOLS


def today(spy) -> dict:
    """`spy`: a daily frame with close/high/low, oldest first."""
    if spy is None or len(spy) < 252 * TRAILING_YEARS + 1:
        return {"available": False, "note": "not enough SPY history for the two-year volatility thirds"}
    c, h, l = (list(map(float, spy[k])) for k in ("close", "high", "low"))
    s = state_at(c, h, l, len(c) - 1)
    if s is None:
        return {"available": False, "note": "market state could not be computed from the SPY bars"}
    lead = s == LEAD_CELL
    return {"available": True, "as_of": str(spy.index[-1])[:10], "volatility": s[0], "trend": s[1],
            "swing_lead_state": lead,
            "note": ("medium volatility and a trending market: the state in which swing entries did best in the "
                     "18 Dec 2026 re-grade (a lead, not a rule)" if lead else
                     f"{s[0]} volatility, {s[1]}: not the state in which swing entries did best in the 18 Dec 2026 re-grade")}
