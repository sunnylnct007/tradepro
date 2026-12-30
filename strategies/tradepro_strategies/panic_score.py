"""The panic score, 0 to 5 (GATED_DIP_PAPER_V1 §5a): one definition.

One point each, all read on the signal session's close:

    index     SPY's volatility third is high
    sector    the sector fund closed below its 50-day average
    breadth   at least 3 members of the sector meet the dip rule, with at least 5 priced
    oversold  the sector fund's RSI(2) is below 10
    volume    the fund's volume is at least 1.5 times its 20-session average,
              that session or the one before

Equal weights. A missing input makes the score unknown (None). Nothing here
reads a file or a network, and every reading at position i uses bars up to i
only. The thresholds that already exist in the live rules are imported.
"""
from __future__ import annotations

import numpy as np

from .core_candidates import DIP_RSI
from .signals.sector_washout import FUND_MA, MIN_BREADTH, MIN_PRICED

POINTS = ("index", "sector", "breadth", "oversold", "volume")
SEEN, NEW = ("index", "sector", "breadth"), ("oversold", "volume")
RSI_N = 2
VOLUME_WINDOW = 20
VOLUME_MULT = 1.5
HIGH_VOL = "high"


def _mean(x: np.ndarray, n: int) -> np.ndarray:
    """Mean of the last n values, the position included; NaN where any is missing."""
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        cs = np.cumsum(np.insert(x, 0, 0.0))
        out[n - 1:] = (cs[n:] - cs[:-n]) / n
    return out


def rsi2(close: np.ndarray) -> np.ndarray:
    """Wilder RSI(2) at every position, equal to `core_candidates.rsi(close[:i + 1])`."""
    c = np.asarray(close, float)
    out = np.full(len(c), np.nan)
    n = RSI_N
    if len(c) < n + 2:
        return out
    d = np.diff(c)
    g, lo = np.clip(d, 0, None), np.clip(-d, 0, None)
    ag, al = g[:n].sum() / n, lo[:n].sum() / n
    for k in range(n, len(d)):
        ag, al = (ag * (n - 1) + g[k]) / n, (al * (n - 1) + lo[k]) / n
        out[k + 1] = 100.0 if al == 0 else round(100 - 100 / (1 + ag / al), 1)
    return out


def fund_points(close, volume) -> dict[str, np.ndarray]:
    """The three fund readings at every position: 1.0 earned, 0.0 not earned, NaN unknown.

    The series must have no gaps (NaN closes or volumes make the readings around them unknown)."""
    c, v = np.asarray(close, float), np.asarray(volume, float)
    with np.errstate(invalid="ignore", divide="ignore"):
        ma = _mean(c, FUND_MA)
        sector = np.where(np.isfinite(ma), (c < ma).astype(float), np.nan)
        r = rsi2(c)
        oversold = np.where(np.isfinite(r), (r < DIP_RSI).astype(float), np.nan)
        avg = _mean(v, VOLUME_WINDOW)
        ratio = np.where(avg > 0, v / avg, np.nan)
        prev = np.r_[np.nan, ratio[:-1]]
        hit = (ratio >= VOLUME_MULT) | (prev >= VOLUME_MULT)
        volume_pt = np.where(hit, 1.0, np.where(np.isfinite(ratio) & np.isfinite(prev), 0.0, np.nan))
        volume_pt = np.where(np.isfinite(ratio), volume_pt, np.nan)
    return {"sector": sector, "oversold": oversold, "volume": volume_pt}


def breadth_point(dipping: int | None, priced: int | None) -> bool | None:
    if dipping is None or priced is None:
        return None
    return bool(priced >= MIN_PRICED and dipping >= MIN_BREADTH)


def index_point(vol_third: str | None) -> bool | None:
    return None if vol_third is None else vol_third == HIGH_VOL


def score(parts: dict[str, bool | None]) -> int | None:
    """The count of points earned, or None when any of the five is unknown."""
    vals = [parts.get(k) for k in POINTS]
    if any(v is None for v in vals):
        return None
    return int(sum(bool(v) for v in vals))
