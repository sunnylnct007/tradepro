"""The owner's swing playbook, the part that is a rule on daily closes
(SWING_PLAYBOOK_V1.md §7) — one definition, used by the backtest and by the
nightly paper log.

Fast lane (setup A at the close): a leader that has pulled back, with the
market and its sector switched on; out by a 2.5% stop on the close, half at
+4% then the 10-day average or +6%, the close of day 5, or the next close
after a switch turns off while the trade is below entry.

Trend lane: a steady large cap bought on weakness (RSI under 50, at or below
its 50-day or below its 200-day); out at +9%, or on a close below the 50-day
once it has closed above it.

On daily closes BOTH lanes failed their gates (SWING_PLAYBOOK_V1_RESULT.md).
This module exists so the forward log grades exactly what was tested; the
5-minute entry, the intraday stop and the earnings setup are not in it.
Nothing here reads a file or a network.
"""
from __future__ import annotations

import numpy as np

from .sector_washout import roll

COST = 0.0005
MIN_BARS = 210
WATCH = ("MU", "SNOW", "WDC", "STX", "SNDK", "AMD", "NVDA", "AVGO", "MRVL", "DELL")
MEMORY = frozenset({"MU", "WDC", "STX", "SNDK"})
DV_BAR = 500e6                    # 20-session mean dollar volume, in Dec-2026 dollars
DV_REF_DATE = "2026-12-02"        # the bar is scaled by SPY's close relative to this date
STOP, HALF, FULL, DAYS = 0.975, 1.04, 1.06, 5
PULLBACK_MAX, RED_DAY, UP_DAY_MAX = 3, -0.02, 0.03
TL_TARGET, TL_TOP, TL_BETA, TL_RSI = 1.09, 100, 1.0, 50.0
EARNINGS_SESSIONS = 5


def rsi14(c: np.ndarray) -> np.ndarray:
    """Wilder's RSI(14) on closes."""
    c = np.asarray(c, float)
    d = np.diff(c, prepend=c[0])
    up, dn = np.clip(d, 0, None), np.clip(-d, 0, None)
    out = np.full(len(c), np.nan)
    if len(c) < 16:
        return out
    ag, al = up[1:15].mean(), dn[1:15].mean()
    out[14] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    for i in range(15, len(c)):
        ag, al = (ag * 13 + up[i]) / 14, (al * 13 + dn[i]) / 14
        out[i] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    return out


def trend_label(h, l, c, i: int, n: int = 14) -> str | None:  # noqa: E741
    """"trend" / "neutral" / "range" at bar i: the directional-movement index
    over the preceding 2n bars (>= 25 trend, < 20 range). The study's regime
    label, ported; None when it cannot be computed."""
    if i < 2 * n + 1:
        return None
    pdm, mdm, tr = [], [], []
    for k in range(i - 2 * n + 1, i + 1):
        up, dn = h[k] - h[k - 1], l[k - 1] - l[k]
        pdm.append(up if (up > dn and up > 0) else 0.0)
        mdm.append(dn if (dn > up and dn > 0) else 0.0)
        tr.append(max(h[k] - l[k], abs(h[k] - c[k - 1]), abs(l[k] - c[k - 1])))
    atr = sum(tr[-n:]) / n
    if atr <= 0:
        return None
    pdi, mdi = 100 * (sum(pdm[-n:]) / n) / atr, 100 * (sum(mdm[-n:]) / n) / atr
    if pdi + mdi == 0:
        return None
    a = 100 * abs(pdi - mdi) / (pdi + mdi)
    return "range" if a < 20 else ("trend" if a >= 25 else "neutral")


def sector_on(fund_close: np.ndarray) -> np.ndarray:
    """Fund close above its 50-day average and its 20-day above its 50-day."""
    from .sector_washout import sma_finite
    c = np.asarray(fund_close, float)
    m50, m20 = sma_finite(c, 50), sma_finite(c, 20)
    with np.errstate(invalid="ignore"):
        return (c > m50) & (m20 > m50)


def feats(c: np.ndarray, v: np.ndarray | None) -> dict:
    """Everything the two lanes read, on one name's own bars."""
    c = np.asarray(c, float)
    n = len(c)
    f = {"m10": roll(c, 10), "m20": roll(c, 20), "m50": roll(c, 50), "m200": roll(c, 200)}
    f["atr"] = roll(np.abs(np.diff(c, prepend=c[0])), 14)
    f["dv20"] = roll(np.nan_to_num(c * np.asarray(v, float)), 20) if v is not None else np.full(n, np.nan)
    r20 = np.full(n, np.nan)
    r20[20:] = c[20:] / c[:-20] - 1
    f["r20"] = r20
    f["day"] = np.r_[np.nan, c[1:] / c[:-1] - 1]
    down = np.r_[False, c[1:] < c[:-1]]
    streak = np.zeros(n, int)
    for i in range(1, n):
        streak[i] = streak[i - 1] + 1 if down[i] else 0
    f["streak"] = streak
    return f


def setup_a(c: np.ndarray, f: dict) -> np.ndarray:
    """1–3 lower closes in a row, or a day of -2% or worse; within one ATR of
    the nearer of the 10- and 20-day averages; not up more than 3% today."""
    with np.errstate(invalid="ignore"):
        near = np.minimum(np.abs(c - f["m10"]), np.abs(c - f["m20"])) <= f["atr"]
        return ((((f["streak"] >= 1) & (f["streak"] <= PULLBACK_MAX)) | (f["day"] <= RED_DAY))
                & near & (f["day"] <= UP_DAY_MAX))


def leader(c: np.ndarray, f: dict, fund_r20: np.ndarray, dv_bar: np.ndarray) -> np.ndarray:
    """Above its 50- and 200-day, 20-day return at least its fund's, traded
    value over the bar. `fund_r20` and `dv_bar` are aligned to the name's bars."""
    with np.errstate(invalid="ignore"):
        return (c > f["m50"]) & (c > f["m200"]) & (f["r20"] >= fund_r20) & (f["dv20"] > dv_bar)


def fl_trade(c: np.ndarray, m10: np.ndarray, i: int, switches_on=None) -> tuple[int, float, str, bool]:
    """(exit bar, return after costs, reason, closed). `switches_on(j)` says
    whether market and sector are both ON at the close of bar j (None = the
    switch exit is not applied). `closed` is False while the trade is open at
    the end of the series; the return is then the mark."""
    px, n = c[i], len(c)
    half, parts, left, off_next = False, [], 1.0, False

    def total():
        return sum(a * b for a, b in parts) - 1 - 2 * COST

    for j in range(i + 1, n):
        k, x = j - i, c[j] / px
        if off_next or c[j] <= STOP * px or k >= DAYS:
            why = "sector_or_market_off" if off_next else ("stop" if c[j] <= STOP * px else "day_5")
            parts.append((left, x))
            return j, total(), why, True
        if not half and x >= HALF:
            half = True
            if x >= FULL:
                parts.append((left, x))
                return j, total(), "target_6", True
            parts.append((0.5, x))
            left = 0.5
        elif half and (x >= FULL or c[j] < m10[j]):
            parts.append((left, x))
            return j, total(), "target_6" if x >= FULL else "trail_10d", True
        if switches_on is not None and x < 1 and not switches_on(j):
            off_next = True
    parts.append((left, c[-1] / px))
    return n - 1, total(), "ended_with_the_data", False


def tl_signal(c: np.ndarray, f: dict) -> np.ndarray:
    with np.errstate(invalid="ignore"):
        return (rsi14(c) < TL_RSI) & ((c <= f["m50"]) | (c < f["m200"]))


def tl_trade(c: np.ndarray, m50: np.ndarray, i: int) -> tuple[int, float, str, bool, bool]:
    """(exit bar, return after costs, reason, closed, ever closed above its 50-day)."""
    px, armed = c[i], False
    for q in range(i + 1, len(c)):
        if c[q] >= TL_TARGET * px:
            return q, c[q] / px - 1 - 2 * COST, "target_9", True, armed
        if c[q] > m50[q]:
            armed = True
        elif armed and c[q] < m50[q]:
            return q, c[q] / px - 1 - 2 * COST, "close_below_50d", True, armed
    return len(c) - 1, c[-1] / px - 1 - 2 * COST, "ended_with_the_data", False, armed
