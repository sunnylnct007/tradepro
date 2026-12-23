"""Monthly momentum rotation, the core engine: backtest (spec 12 Nov 2026).

The rules are pre-registered in MOMENTUM_ROTATION_GATES_V1.md. This module is
the ONE implementation: the CLI and the MCP tool both call `backtest()`, and a
variant is a `Params` override, never a fork of the code.

Simulates the ACCOUNT, not just the engine: net liquidation is the engine's
holdings plus cash, the engine is allocated at most `base_allocation` of it,
and the -15% / -25% alerts act on the account's drawdown as the spec says.
Cash earns nothing (conservative).

Prices: `close * adj_factor` from the golden store (dividend-adjusted) for
returns, valuation, the ranking and the trend filters; raw close for the $10
price floor and traded value. Signals on the close; fills at the next trading
day's open; costs on traded value.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field, replace

import numpy as np
import pandas as pd



@dataclass(frozen=True)
class Params:
    # decisions 1-7 (owner, 12 Nov 2026)
    lookbacks: tuple[int, ...] = (63, 126, 252)
    skip_recent: int = 0                 # 21 = "12-minus-1" style variants
    top_n: int = 10
    market_filter: str = "spy200"        # spy200 | spy10m | breadth | none
    stock_trend_filter: bool = True      # close above own 200-day
    sector_cap: int | None = 4           # names per sector; None = off
    vol_target: float | None = 0.25      # None = off; 25% by owner 12 Nov (was 20%, changed AFTER results)
    vol_lookback: int = 63
    base_allocation: float = 0.50
    rebalance_day: int = 15              # day of month; 0 = month-end
    rebalance_offset: int = 0            # +-N trading days around that date
    trailing_stop: float | None = 0.20   # None = off
    alert_halve: float | None = 0.15     # account drawdown that halves the engine
    alert_cash: float | None = 0.25      # account drawdown that goes to cash
    # review variants (14 Nov 2026), OFF in the decided design
    entry_above_sma50: bool = False      # veto a pick closing below its 50-day
    score_mode: str = "blend"            # blend | vol_adjusted (score / 126-day vol)
    score_cap_x_median: float | None = None  # winsorize: cap a score at N x the median
    take_profit: float | None = None     # sell on a close this far above entry (0.15 = +15%)
    # GATES_V2_REBALANCE_EXITS (16 Nov 2026). Defaults = the decided design.
    rebalance_every: str = "monthly"     # monthly | biweekly | weekly
    trail_tight_after: float | None = None  # once this far above entry (0.40 = +40%) ...
    trail_tight: float = 0.10            # ... the trailing stop tightens to this
    # GATES_V3_SECTOR_CORRELATION (16 Nov 2026). Defaults = the decided design.
    sector_etf_filter: str | None = None  # None | sma50 | sma200: sector ETF must be above it
    sector_tight_stop: float | None = None  # trail tightens to this while the sector ETF < its 50-day
    relative_stop: float | None = None    # exit when price/sector-ETF falls this far below its best since entry
    corr_cap: float | None = None         # skip a pick whose 63-day return corr with a chosen pick exceeds this
    vol_stop: bool = False                # trail = clip(2 x 63d daily vol x sqrt(21), 10%, 30%), set at entry
    min_ret_3m: float | None = None       # a pick needs a 3-month return above this
    # GATES_V4_SELLOFF_EXITS (21 Nov 2026). Default None = the decided design.
    # Between decisions, sell the whole book at the next open when the market
    # condition fails at a close; re-enter only at the next decision.
    market_exit: str | None = None        # None | spy200_daily | spy200_buffer3 | spy200_weekly | spy50_daily
    # proposed implementation details
    min_history: int = 252
    min_price: float = 10.0
    min_traded_value: float = 20e6
    liquidity_window: int = 60
    cost: float = 0.001
    rebalance_band: float = 0.02         # trade a kept holding only beyond +-2pp
    start: str = "2008-01-01"
    end: str | None = None
    symbols: tuple[str, ...] | None = None  # None = harvest symbols with a sector label


# ── data ────────────────────────────────────────────────────────────────


def load_universe() -> tuple[list[str], dict[str, str]]:
    """Rule 1 (build pack, 13 Nov 2026): TradePro's daily-harvest symbols —
    the harvest flag plus the owner's on/off toggles from the universes page —
    that carry a sector label. ETFs and funds have no sector label, so they
    are excluded here; SPY and QQQ are read separately as regime inputs. The
    remaining eligibility filters (252 days of history, $10, $20M traded
    value) are applied at each rebalance with data up to that day only."""
    from .universe import apply_harvest_overrides, harvest_overrides
    from .universe import load_universe as _load
    rows = apply_harvest_overrides(_load()["symbols"], harvest_overrides())
    rows = [r for r in rows if r.get("harvest", True) and r.get("sector")
            and r["symbol"] not in ("SPY", "QQQ")]
    return [r["symbol"] for r in rows], {r["symbol"]: r["sector"] for r in rows}


@dataclass
class Panels:
    dates: pd.DatetimeIndex
    adj_close: pd.DataFrame
    adj_open: pd.DataFrame
    raw_close: pd.DataFrame
    volume: pd.DataFrame
    spy: pd.Series
    sectors: dict[str, str]
    missing: list[str] = field(default_factory=list)
    #: GATES_V5 (point-in-time study): bool frame, dates x symbols. When set, a
    #: name is eligible at a decision only if True on that date. None = off
    #: (live and every earlier study).
    member: pd.DataFrame | None = None
    #: Where the prices came from: "bar store", or the nightly snapshot and
    #: when it was built. Reported in every result's `data` block.
    source: str = "bar store"


#: More names than this missing from the snapshot and it is not used at all:
#: each one is a whole history read from the store, which is the slow path
#: the snapshot exists to avoid.
SNAPSHOT_MAX_GAPS = 15
_SNAPSHOT_MEMO: dict = {"at": 0.0, "value": None}


def _snapshot(ttl_s: float = 600.0):
    """The nightly panel snapshot (panel_snapshot.read), remembered briefly so
    the panels and the sector prices come from one read."""
    import time
    if time.time() - _SNAPSHOT_MEMO["at"] < ttl_s:
        return _SNAPSHOT_MEMO["value"]
    from . import panel_snapshot
    _SNAPSHOT_MEMO.update(at=time.time(), value=panel_snapshot.read())
    return _SNAPSHOT_MEMO["value"]


def panels_from_snapshot(snap, symbols: list[str], sectors: dict[str, str], *, loader=None) -> Panels | None:
    """The same Panels load_panels builds, from the one-file snapshot. None
    when the snapshot cannot stand in: no SPY, or too many of the names asked
    for are not in it. A few absent names are read from the store one by one."""
    from . import panel_snapshot
    df, meta = snap
    held = set(meta.get("symbols") or [])
    if "SPY" not in held:
        return None
    absent = [s for s in symbols if s not in held]
    if len(absent) > SNAPSHOT_MAX_GAPS:
        return None
    w = panel_snapshot.wide(df, list(dict.fromkeys(["SPY", *symbols])))
    spy = w["adj_close"]["SPY"].dropna()
    dates = spy.index
    extra: dict[str, dict[str, pd.Series]] = {f: {} for f in panel_snapshot.FIELDS}
    missing = []
    if absent:
        if loader is None:
            from .daily_bars import load_daily as loader
        for s in absent:
            one = panel_snapshot._one(s, loader)
            if one is None:
                missing.append(s)
                continue
            one = one.set_index("date")
            for f in panel_snapshot.FIELDS:
                extra[f][s] = one[f]
    order = [s for s in symbols if s not in missing]

    def _panel(f: str) -> pd.DataFrame:
        base = w[f].drop(columns=[c for c in ("SPY",) if c not in symbols], errors="ignore")
        if extra[f]:
            base = pd.concat([base, pd.DataFrame(extra[f])], axis=1)
        out = base.reindex(dates).reindex(columns=order)
        out.columns.name = None
        out.index.name = None
        return out

    return Panels(dates=dates, adj_close=_panel("adj_close"), adj_open=_panel("adj_open"),
                  raw_close=_panel("raw_close"), volume=_panel("volume"),
                  spy=spy.rename(None), sectors=sectors, missing=missing,
                  source=f"nightly snapshot built {meta.get('built_at_utc')}"
                         + (f" + {len(absent) - len(missing)} name(s) read from the bar store" if absent else ""))


def load_panels(symbols: list[str], sectors: dict[str, str]) -> Panels:
    """Daily panels aligned on SPY's sessions: from the nightly one-file
    snapshot when it is usable (seconds), else from the golden store itself
    (one read per symbol per month — minutes on a machine without the store
    on disk). `Panels.source` says which."""
    from .daily_bars import load_daily

    snap = _snapshot()
    if snap is not None:
        try:
            P = panels_from_snapshot(snap, symbols, sectors)
        except Exception as exc:  # noqa: BLE001 — the snapshot is an optimisation; the store is the fallback
            import logging
            logging.getLogger("tradepro.momentum_rotation").warning(
                "panel snapshot unusable (%s: %s) — reading the store", type(exc).__name__, str(exc)[:160])
            P = None
        if P is not None:
            return P

    def _day_index(df: pd.DataFrame) -> pd.DataFrame:
        df = df.copy()
        df.index = pd.to_datetime([str(t)[:10] for t in df.index])
        return df[~df.index.duplicated(keep="last")].sort_index()

    spy = load_daily("SPY", fetched_by="momentum_rotation")
    if spy is None:
        raise RuntimeError("SPY has no bars in the store; the market filter cannot run")
    spy = _day_index(spy)
    dates = spy.index
    cols: dict[str, dict[str, pd.Series]] = {k: {} for k in ("ac", "ao", "rc", "v")}
    missing = []
    for s in symbols:
        df = load_daily(s, fetched_by="momentum_rotation")
        if df is None or df.empty:
            missing.append(s)
            continue
        df = _day_index(df)
        f = df["adj_factor"].fillna(1.0).astype(float)
        cols["ac"][s] = (df["close"].astype(float) * f)
        cols["ao"][s] = (df["open"].astype(float) * f)
        cols["rc"][s] = df["close"].astype(float)
        cols["v"][s] = df["volume"].astype(float)

    def _panel(d: dict[str, pd.Series]) -> pd.DataFrame:
        return pd.DataFrame(d).reindex(dates)

    spy_adj = spy["close"].astype(float) * spy["adj_factor"].fillna(1.0).astype(float)
    return Panels(dates=dates, adj_close=_panel(cols["ac"]), adj_open=_panel(cols["ao"]),
                  raw_close=_panel(cols["rc"]), volume=_panel(cols["v"]),
                  spy=spy_adj, sectors=sectors, missing=missing)


#: Sector label -> SPDR sector ETF (GATES_V3). XLC from 2018-06, XLRE from 2015-10:
#: before that a sector rule does not apply to those names.
SECTOR_ETF: dict[str, str] = {
    "Industrials": "XLI", "Health Care": "XLV", "Information Technology": "XLK",
    "Financials": "XLF", "Communication Services": "XLC", "Consumer Discretionary": "XLY",
    "Consumer Staples": "XLP", "Energy": "XLE", "Real Estate": "XLRE", "Materials": "XLB",
    "Utilities": "XLU",
}
_SECTOR_PX_CACHE: dict[tuple, pd.DataFrame] = {}


def load_sector_px(dates: pd.DatetimeIndex) -> pd.DataFrame:
    """Adjusted closes of the sector ETFs, one column per SECTOR label."""
    key = (dates[0], dates[-1], len(dates))
    if key in _SECTOR_PX_CACHE:
        return _SECTOR_PX_CACHE[key]
    from .daily_bars import load_daily
    cols = {}
    snap = _snapshot()
    snap_px = None
    if snap is not None:
        from . import panel_snapshot
        try:
            snap_px = panel_snapshot.wide(snap[0], list(SECTOR_ETF.values()))["adj_close"]
        except Exception:  # noqa: BLE001
            snap_px = None
    for sec, etf in SECTOR_ETF.items():
        if snap_px is not None and etf in snap_px.columns and snap_px[etf].notna().any():
            cols[sec] = snap_px[etf].dropna()
            continue
        df = load_daily(etf, fetched_by="momentum_rotation")
        if df is None or df.empty:
            continue
        df = df.copy()
        df.index = pd.to_datetime([str(t)[:10] for t in df.index])
        df = df[~df.index.duplicated(keep="last")].sort_index()
        cols[sec] = df["close"].astype(float) * df["adj_factor"].fillna(1.0).astype(float)
    out = pd.DataFrame(cols).reindex(dates).ffill(limit=5)
    _SECTOR_PX_CACHE[key] = out
    return out


# ── signals ─────────────────────────────────────────────────────────────


def rebalance_dates(dates: pd.DatetimeIndex, p: Params) -> list[pd.Timestamp]:
    """The signal date each month: the last session on or before the
    rebalance day (or the month's last session), shifted by the offset.
    `rebalance_every` weekly / biweekly: the last session of each week, or of
    every second week (GATES_V2_REBALANCE_EXITS)."""
    if p.rebalance_every in ("weekly", "biweekly"):
        s = pd.Series(dates, index=dates)
        iso = dates.isocalendar()
        weeks = [g.iloc[-1] for _, g in s.groupby([iso.year.values, iso.week.values])]
        weeks = sorted(weeks)
        # A WEEK STILL IN PROGRESS IS NOT A WEEK-END (17 Nov 2026). With data
        # to a Monday, that Monday was the "last session of its week" and
        # became a rebalance — then vanished on Tuesday's run, rewriting the
        # forward record every day. A week counts once its Friday is in, or a
        # later session is (a holiday-short week).
        if weeks and weeks[-1] == dates[-1] and pd.Timestamp(weeks[-1]).weekday() < 4:
            weeks = weeks[:-1]
        return weeks if p.rebalance_every == "weekly" else weeks[::2]
    if p.rebalance_every != "monthly":
        raise ValueError(f"rebalance_every must be monthly, biweekly or weekly, not {p.rebalance_every!r}")
    out = []
    s = pd.Series(dates, index=dates)
    for _, month in s.groupby([dates.year, dates.month]):
        if p.rebalance_day == 0:
            d = month.iloc[-1]
        else:
            on_or_before = month[month.dt.day <= p.rebalance_day]
            if on_or_before.empty:
                continue
            d = on_or_before.iloc[-1]
        i = dates.get_loc(d) + p.rebalance_offset
        if 0 <= i < len(dates):
            out.append(dates[i])
    return sorted(set(out))


def _score(adj: pd.DataFrame, p: Params) -> tuple[pd.DataFrame, pd.DataFrame]:
    base = adj.shift(p.skip_recent) if p.skip_recent else adj
    rets = [base / adj.shift(n + p.skip_recent) - 1 for n in p.lookbacks]
    score = sum(rets) / len(rets)
    return score, rets[-1]


def _market_ok(spy: pd.Series, adj: pd.DataFrame, p: Params) -> pd.Series:
    if p.market_filter == "none":
        return pd.Series(True, index=spy.index)
    if p.market_filter == "spy200":
        return spy >= spy.rolling(200).mean()
    if p.market_filter == "spy10m":
        return spy >= spy.rolling(210).mean()
    if p.market_filter == "breadth":
        above = (adj >= adj.rolling(200).mean()).sum(axis=1)
        have = adj.rolling(200).mean().notna().sum(axis=1)
        return (above / have.replace(0, np.nan)) >= 0.5
    raise ValueError(f"unknown market_filter {p.market_filter!r}")


# ── simulation ──────────────────────────────────────────────────────────


@dataclass
class Derived:
    """Everything the monthly decision reads, computed once per run."""
    adj_f: pd.DataFrame
    opn_f: pd.DataFrame
    score: pd.DataFrame
    ret_long: pd.DataFrame
    sma200: pd.DataFrame
    history: pd.DataFrame
    traded: pd.DataFrame
    market_ok: pd.Series
    daily_ret: pd.DataFrame
    sma50: pd.DataFrame
    vol126: pd.DataFrame
    ret63: pd.DataFrame | None = None
    sector_px: pd.DataFrame | None = None
    sector_sma50: pd.DataFrame | None = None
    sector_sma200: pd.DataFrame | None = None


def derive(P: Panels, p: Params) -> Derived:
    # carry a stale price forward a few sessions so a one-day hole does not
    # read as a crash; anything longer stays a hole (not tradeable).
    adj_f = P.adj_close.ffill(limit=5)
    score, ret_long = _score(adj_f, p)
    return Derived(
        adj_f=adj_f, opn_f=P.adj_open.fillna(adj_f), score=score, ret_long=ret_long,
        sma200=adj_f.rolling(200).mean(), history=P.adj_close.notna().cumsum(),
        traded=(P.raw_close * P.volume).rolling(p.liquidity_window, min_periods=40).median(),
        market_ok=_market_ok(P.spy.reindex(P.dates).ffill(), adj_f, p),
        daily_ret=adj_f.pct_change(fill_method=None),
        sma50=adj_f.rolling(50).mean(),
        vol126=adj_f.pct_change(fill_method=None).rolling(126).std() * math.sqrt(252),
        ret63=adj_f / adj_f.shift(63) - 1,
        **_sector_fields(P, p))


def _sector_fields(P: Panels, p: Params) -> dict:
    if not (p.sector_etf_filter or p.sector_tight_stop or p.relative_stop):
        return {}
    sp = load_sector_px(P.dates)
    return {"sector_px": sp, "sector_sma50": sp.rolling(50).mean(), "sector_sma200": sp.rolling(200).mean()}


def _sector_val(frame: pd.DataFrame | None, t, sector: str) -> float:
    if frame is None or sector not in frame.columns:
        return float("nan")
    v = frame.at[t, sector]
    return float(v) if v is not None else float("nan")


def select(t: pd.Timestamp, D: Derived, P: Panels, p: Params, multiplier: float = 1.0,
           board_n: int = 0, ignore_market: bool = False) -> dict:
    """THE monthly decision for signal date t: picks, allocation, and why.
    The backtest and the paper sleeve both call this, so they cannot drift.

    board_n > 0 also returns `board`: the first board_n ELIGIBLE names in rank
    order — picked or not, and if not, why (sector cap / correlation cap /
    the top_n was full). The daily board reads it, so the board's ranking IS
    the decision's ranking, never a second definition (2 Dec 2026)."""
    picks: list[str] = []
    board: list[dict] = []
    scores: dict[str, float] = {}
    eligible = 0
    reason = "market filter: SPY below its trend -> cash"
    market = bool(D.market_ok.get(t, False))
    # ignore_market is for DISPLAY ONLY (ranking_at): it ranks as if the market
    # filter passed. `market_ok` in the result is always the real answer, and
    # neither the backtest nor the paper sleeve ever passes it.
    if (market or ignore_market) and multiplier > 0:
        elig = (D.history.loc[t] >= p.min_history) & D.score.loc[t].notna() \
            & (P.raw_close.loc[t].ffill() > p.min_price) \
            & (D.traded.loc[t] > p.min_traded_value)
        if P.member is not None:
            elig &= P.member.loc[t].reindex(elig.index, fill_value=False).astype(bool)
        if p.stock_trend_filter:
            elig &= D.adj_f.loc[t] > D.sma200.loc[t]
        if p.entry_above_sma50:
            elig &= D.adj_f.loc[t] > D.sma50.loc[t]
        if p.min_ret_3m is not None:
            elig &= D.ret63.loc[t] > p.min_ret_3m
        if p.sector_etf_filter:
            ref = {"sma50": D.sector_sma50, "sma200": D.sector_sma200}[p.sector_etf_filter]
            for s_ in elig.index[elig]:
                sec = P.sectors.get(s_, "?")
                px, ma = _sector_val(D.sector_px, t, sec), _sector_val(ref, t, sec)
                if not (math.isnan(px) or math.isnan(ma)) and px < ma:
                    elig[s_] = False
        sc = D.score.loc[t]
        if p.score_mode == "vol_adjusted":
            sc = sc / D.vol126.loc[t]
        elif p.score_mode != "blend":
            raise ValueError(f"unknown score_mode {p.score_mode!r}")
        if p.score_cap_x_median:
            med = sc[elig].median()
            if med and med > 0:
                sc = sc.clip(upper=p.score_cap_x_median * med)
        cand = pd.DataFrame({"score": sc, "long": D.ret_long.loc[t]})[elig]
        cand = cand.sort_values(["score", "long"], ascending=False)
        per_sector: dict[str, int] = {}
        rwin = D.daily_ret.loc[:t].tail(63) if p.corr_cap else None
        for s in cand.index:
            sec = P.sectors.get(s, "?")
            skip = None
            if len(picks) >= p.top_n:
                skip = f"top {p.top_n} already full"
            # A name with no sector label (a fund, or a ticker outside the
            # labelled universe) belongs to no sector: "?" is not one group.
            # 9 Dec 2026: 15 funds all read "?" and the cap of 4 quietly held
            # the book to 4 names.
            elif p.sector_cap and sec != "?" and per_sector.get(sec, 0) >= p.sector_cap:
                skip = f"sector cap ({p.sector_cap} {sec} already picked)"
            elif p.corr_cap and picks:
                cs = rwin[picks].corrwith(rwin[s])
                if (cs > p.corr_cap).any():
                    skip = f"moves with {cs.idxmax()} (corr {cs.max():.2f} > {p.corr_cap})"
            if board_n and len(board) < board_n:
                board.append({"rank": len(board) + 1, "symbol": s, "sector": sec,
                              "score": round(float(cand.at[s, "score"]), 4),
                              "picked": skip is None, "skip": skip})
            if skip is None:
                picks.append(s)
                scores[s] = round(float(cand.at[s, "score"]), 4)
                per_sector[sec] = per_sector.get(sec, 0) + 1
            if len(picks) >= p.top_n and (not board_n or len(board) >= board_n):
                break
        eligible = int(elig.sum())
        reason = f"{len(picks)} picks from {eligible} eligible"
    elif market:
        reason = "allocation cut to zero by the account drawdown alert"
    alloc = p.base_allocation * multiplier
    vol = None
    if picks and p.vol_target:
        window = D.daily_ret.loc[:t, picks].tail(p.vol_lookback)
        vol = float(window.mean(axis=1).std() * math.sqrt(252))
        if vol > 0:
            alloc *= min(1.0, p.vol_target / vol)
    return {"date": str(t.date()), "picks": picks, "scores": scores,
            "sectors": {s: P.sectors.get(s, "?") for s in picks},
            "allocation": round(alloc, 4), "weight_each": round(alloc / p.top_n, 4),
            "allocation_exact": alloc,
            "portfolio_vol": None if vol is None else round(vol, 4),
            "market_ok": market, "eligible": eligible, "reason": reason,
            **({"board": board} if board_n else {})}


def _market_exit_series(P: "Panels", p: Params) -> pd.Series | None:
    """True on a close where the V4 sell-off exit fires. None = off."""
    if not p.market_exit:
        return None
    spy = P.spy.reindex(P.dates).ffill()
    if p.market_exit in ("spy200_daily", "spy200_weekly"):
        return spy < spy.rolling(200).mean()
    if p.market_exit == "spy200_buffer3":
        return spy <= spy.rolling(200).mean() * 0.97
    if p.market_exit == "spy50_daily":
        return spy < spy.rolling(50).mean()
    raise ValueError(f"unknown market_exit {p.market_exit!r}")


def _week_ends(dates: pd.DatetimeIndex) -> list[pd.Timestamp]:
    """The last session of each calendar week."""
    s = pd.Series(dates, index=dates)
    return list(s.groupby([dates.isocalendar().year, dates.isocalendar().week]).max())


def backtest(p: Params = Params(), panels: Panels | None = None) -> dict:
    if panels is None:
        syms, sectors = load_universe()
        if p.symbols:
            syms = list(p.symbols)
        panels = load_panels(syms, sectors)
    P = panels
    adj = P.adj_close
    D = derive(P, p)
    adj_f, opn_f = D.adj_f, D.opn_f

    dates = P.dates
    start = pd.Timestamp(p.start)
    end = pd.Timestamp(p.end) if p.end else dates[-1]
    run_dates = dates[(dates >= start) & (dates <= end)]
    rebal = set(rebalance_dates(run_dates, p))

    cash = 1.0
    shares: dict[str, float] = {}
    high: dict[str, float] = {}
    entry_day: dict[str, pd.Timestamp] = {}
    entry_px: dict[str, float] = {}
    entry_fill: dict[str, float] = {}
    tp_exits = 0
    entry_trail: dict[str, float] = {}
    rel_high: dict[str, float] = {}
    peak = 1.0
    multiplier = 1.0
    pending: dict[str, float] | None = None      # target weights for next open
    pending_sells: set[str] = set()
    nav, invested, sector_max = [], [], []
    trades = turnover = stop_exits = 0
    holds: list[int] = []
    rebalance_log = []
    # The trade list (SHADOW_BOOKS_V1_TRADE_LOG.md): bookkeeping only. Nothing below
    # reads it, so the account's return and drawdown are what they were without it.
    trade_list: list[dict] = []
    entry_i: dict[str, int] = {}
    sell_why: dict[str, str] = {}
    all_why = "monthly decision"

    def px_of(row: pd.Series, s: str) -> float:
        v = row.get(s, np.nan)
        return float(v) if v is not None and not math.isnan(v) and v > 0 else float("nan")

    def value(row: pd.Series) -> float:
        tot = cash
        for s, q in shares.items():
            v = px_of(row, s)
            if not math.isnan(v):          # a holding with no price at all is carried at 0
                tot += q * v
        return tot

    exit_cond = _market_exit_series(P, p)
    week_end = set(_week_ends(run_dates))
    exited = market_exits = 0

    for ti, t in enumerate(run_dates):
        o = opn_f.loc[t]
        # 1. orders from yesterday's close, filled at today's open; sells first
        if pending is not None or pending_sells:
            nlv = value(o)
            if pending is None:                     # stop exits only: keep the rest
                targets = {s: shares[s] * px_of(o, s) / nlv for s in shares
                           if not math.isnan(px_of(o, s))}
            else:
                targets = dict(pending)
            for s in pending_sells:
                targets[s] = 0.0
            names = list(dict.fromkeys(list(shares) + list(targets)))
            for phase in ("sell", "buy"):
                for s in names:
                    px = px_of(o, s)
                    if math.isnan(px):
                        continue
                    cur = shares.get(s, 0.0) * px
                    diff = targets.get(s, 0.0) * nlv - cur
                    kept = s in shares and targets.get(s, 0.0) > 0
                    if pending is not None and kept and abs(diff) / nlv < p.rebalance_band:
                        continue
                    if phase == "sell" and diff < 0:
                        q = min(shares[s], -diff / px)
                        cash += q * px * (1 - p.cost)
                        shares[s] -= q
                        turnover += q * px / nlv
                        trades += 1
                        if shares[s] <= 1e-12:
                            shares.pop(s)
                            high.pop(s, None)
                            entry_px.pop(s, None)
                            entry_trail.pop(s, None)
                            rel_high.pop(s, None)
                            if s in entry_day:
                                e_day, e_px = entry_day[s], entry_fill.pop(s, float("nan"))
                                if e_px == e_px and e_px > 0 and s in entry_i:
                                    i0 = entry_i.pop(s)
                                    trade_list.append({
                                        "symbol": s, "signal_date": str(run_dates[i0 - 1].date()) if i0 else None,
                                        "entry_date": str(e_day.date()), "entry": round(e_px, 4),
                                        "exit_date": str(t.date()), "exit": round(px, 4),
                                        "exit_why": sell_why.get(s) or (all_why if pending is not None else "stop"),
                                        "sessions": ti - i0,
                                        "pct": round(100 * (px * (1 - p.cost) / (e_px * (1 + p.cost)) - 1), 3)})
                                holds.append((t - entry_day.pop(s)).days)
                    elif phase == "buy" and diff > 0:
                        spend = min(diff, cash / (1 + p.cost))
                        if spend <= 1e-12:
                            continue
                        cash -= spend * (1 + p.cost)
                        if s not in shares:
                            entry_day[s] = t
                            entry_i[s] = ti
                            entry_fill[s] = px
                            high[s] = px
                            entry_px[s] = px
                            if p.vol_stop:
                                sd = D.daily_ret[s].loc[:t].iloc[:-1].tail(63).std()
                                entry_trail[s] = (min(0.30, max(0.10, 2 * float(sd) * math.sqrt(21)))
                                                  if sd == sd and sd > 0 else (p.trailing_stop or 0.20))
                        shares[s] = shares.get(s, 0.0) + spend / px
                        turnover += spend / nlv
                        trades += 1
            pending, pending_sells = None, set()
            sell_why.clear()
            all_why = "monthly decision"

        # 2. the close: value, stops, alerts
        c = adj_f.loc[t]
        nlv = value(c)
        nav.append(nlv)
        inv = sum(q * px_of(c, s) for s, q in shares.items() if not math.isnan(px_of(c, s)))
        invested.append(inv / nlv if nlv else 0.0)
        secs: dict[str, float] = {}
        for s, q in shares.items():
            v = q * (px_of(c, s) if not math.isnan(px_of(c, s)) else 0.0)
            secs[P.sectors.get(s, "?")] = secs.get(P.sectors.get(s, "?"), 0.0) + v
        sector_max.append(max(secs.values()) / nlv if secs and nlv else 0.0)
        peak = max(peak, nlv)
        dd = nlv / peak - 1

        if p.trailing_stop:
            for s in list(shares):
                px = px_of(c, s)
                if math.isnan(px):
                    continue
                high[s] = max(high.get(s, px), px)
                trail = entry_trail.get(s, p.trailing_stop)
                sec = P.sectors.get(s, "?")
                if p.sector_tight_stop:
                    spx, sma = _sector_val(D.sector_px, t, sec), _sector_val(D.sector_sma50, t, sec)
                    if not (math.isnan(spx) or math.isnan(sma)) and spx < sma:
                        trail = min(trail, p.sector_tight_stop)
                if p.relative_stop and s not in pending_sells:
                    spx = _sector_val(D.sector_px, t, sec)
                    if not math.isnan(spx) and spx > 0:
                        ratio = px / spx
                        rel_high[s] = max(rel_high.get(s, ratio), ratio)
                        if ratio <= rel_high[s] * (1 - p.relative_stop):
                            sell_why[s] = "relative stop"
                            pending_sells.add(s)
                            stop_exits += 1
                            continue
                if p.trail_tight_after and s in entry_px and \
                        high[s] >= entry_px[s] * (1 + p.trail_tight_after):
                    trail = min(trail, p.trail_tight)
                if px <= high[s] * (1 - trail) and s not in pending_sells:
                    sell_why[s] = "trailing stop"
                    pending_sells.add(s)
                    stop_exits += 1

        if p.take_profit:
            for s in list(shares):
                px = px_of(c, s)
                if not math.isnan(px) and s in entry_px and px >= entry_px[s] * (1 + p.take_profit) \
                        and s not in pending_sells:
                    sell_why[s] = "take profit"
                    pending_sells.add(s)
                    tp_exits += 1

        if p.alert_cash and dd <= -p.alert_cash and multiplier > 0:
            multiplier = 0.0
            pending = {}
            all_why = "drawdown alert: to cash"
        elif p.alert_halve and dd <= -p.alert_halve and multiplier == 1.0:
            multiplier = 0.5
            pending = {s: 0.5 * q * px_of(c, s) / nlv for s, q in shares.items()
                       if not math.isnan(px_of(c, s))}
            all_why = "drawdown alert: halved"

        # 2b. sell-off exit (V4): the market condition failed at this close
        if exit_cond is not None and shares and not exited and bool(exit_cond.get(t, False)) \
                and (p.market_exit != "spy200_weekly" or t in week_end):
            pending = {}
            exited = 1
            market_exits += 1
            all_why = "market exit"

        # 3. the monthly decision
        if t in rebal:
            exited = 0
            if dd > -(p.alert_halve or 1.0):
                multiplier = 1.0
            dec = select(t, D, P, p, multiplier)
            w = dec["allocation_exact"] / p.top_n
            pending = {s: w for s in dec["picks"]}
            all_why = "monthly decision"
            rebalance_log.append({k: dec[k] for k in ("date", "picks", "allocation",
                                                      "portfolio_vol", "reason")})

    navs = pd.Series(nav, index=run_dates)
    still_open = []
    last_c = adj_f.loc[run_dates[-1]] if len(run_dates) else None
    for s in shares:
        e_px, i0 = entry_fill.get(s, float("nan")), entry_i.get(s)
        mark = px_of(last_c, s) if last_c is not None else float("nan")
        if i0 is None or not (e_px == e_px and e_px > 0) or mark != mark:
            continue
        still_open.append({"symbol": s, "signal_date": str(run_dates[i0 - 1].date()) if i0 else None,
                           "entry_date": str(entry_day[s].date()), "entry": round(e_px, 4),
                           "mark": round(mark, 4), "mark_date": str(run_dates[-1].date()),
                           "pct": round(100 * (mark * (1 - p.cost) / (e_px * (1 + p.cost)) - 1), 3)})
    return {"params": _jsonable(asdict(p)), "metrics": metrics(navs, run_dates, P),
            "trade_list": {"closed": trade_list, "open": still_open},
            "activity": {"trades": trades, "turnover_per_year": round(turnover / max(1e-9, len(navs) / 252), 2),
                         "avg_holding_days": round(float(np.mean(holds)), 1) if holds else None,
                         "trailing_stop_exits": stop_exits,
                         "take_profit_exits": tp_exits,
                         "market_exits": market_exits,
                         "time_in_cash_pct": round(float(np.mean(np.array(invested) < 0.01)) * 100, 1),
                         "avg_invested_pct": round(float(np.mean(invested)) * 100, 1),
                         "max_sector_weight_pct": round(float(np.max(sector_max)) * 100, 1)},
            "data": {"symbols_requested": int(adj.shape[1] + len(P.missing)), "missing": P.missing,
                     "first": str(run_dates[0].date()), "last": str(run_dates[-1].date()),
                     "source": getattr(P, "source", "bar store"),
                     **universe_report(P, D, p, run_dates)},
            "rebalances": rebalance_log, "nav": navs}


def universe_report(P: Panels, D: Derived, p: Params, run_dates: pd.DatetimeIndex) -> dict:
    """Which names could ever be picked in this run, and which could not and
    why — so a ticker dropped by the history, price or traded-value rule is
    stated, never silent. These are the standing rules only; the trend filters
    change month to month and are not counted here."""
    hist = D.history.reindex(run_dates) >= p.min_history
    price = P.raw_close.reindex(run_dates).ffill() > p.min_price
    liquid = D.traded.reindex(run_dates) > p.min_traded_value
    ok = hist & price & liquid
    first_ok = ok.idxmax().where(ok.any())
    never, late = {}, {}
    for s in ok.columns:
        if pd.isna(first_ok[s]):
            why = [w for w, f in ((f"under {p.min_history} sessions of history", hist), (f"never above ${p.min_price:g}", price),
                                  (f"median traded value never above ${p.min_traded_value / 1e6:g}M", liquid)) if not f[s].any()]
            never[s] = "; ".join(why) or "the three rules never held on the same day"
        elif first_ok[s] > run_dates[0]:
            late[s] = str(first_ok[s].date())
    unlabelled = sorted(s for s in ok.columns if P.sectors.get(s, "?") == "?")
    out = {"eligible_at_some_point": int(ok.any().sum()), "never_eligible": never, "eligible_from": late}
    if unlabelled:
        out["no_sector_label"] = unlabelled
        out["no_sector_label_note"] = ("these carry no sector label, so sector_cap does not count them and the sector "
                                       "rules (sector_etf_filter, sector_tight_stop, relative_stop) do not apply to them")
    return out


def _stats(navs: pd.Series) -> dict:
    r = navs.pct_change().dropna()
    years = len(navs) / 252
    cagr = (navs.iloc[-1] / navs.iloc[0]) ** (1 / years) - 1 if years > 0 else float("nan")
    dd = (navs / navs.cummax() - 1).min()
    sharpe = r.mean() / r.std() * math.sqrt(252) if r.std() > 0 else float("nan")
    roll = (navs / navs.shift(252) - 1).min()
    yearly = navs.groupby(navs.index.year).last().pct_change()
    yearly.iloc[0] = navs.groupby(navs.index.year).last().iloc[0] / navs.iloc[0] - 1
    return {"cagr_pct": round(cagr * 100, 2), "max_drawdown_pct": round(dd * 100, 2),
            "sharpe": round(float(sharpe), 2), "worst_rolling_12m_pct": round(float(roll) * 100, 2),
            "yearly_pct": {int(k): round(float(v) * 100, 1) for k, v in yearly.items()}}


def metrics(navs: pd.Series, run_dates: pd.DatetimeIndex, P: Panels) -> dict:
    spy = P.spy.reindex(run_dates).ffill()
    spy_half = 0.5 + 0.5 * spy / spy.iloc[0]          # SPY at the same 50% budget
    ew = P.adj_close.ffill(limit=5).reindex(run_dates).pct_change(fill_method=None).mean(axis=1).fillna(0)
    ew_nav = (1 + ew).cumprod()
    return {"account": _stats(navs), "spy": _stats(spy / spy.iloc[0]),
            "spy_at_50pct": _stats(spy_half), "equal_weight_universe": _stats(ew_nav)}


def _jsonable(d: dict) -> dict:
    return {k: (list(v) if isinstance(v, tuple) else v) for k, v in d.items()}


def _sessions(start, end) -> list:
    from datetime import datetime, timezone
    from .bar_cache.asset_classes import UsEtfPlugin
    return UsEtfPlugin().expected_session_dates(
        datetime(start.year, start.month, start.day, tzinfo=timezone.utc),
        datetime(end.year, end.month, end.day, tzinfo=timezone.utc))


#: The week the forward schedules record starts from (the decision the live
#: book bought). A two-week book decides on this week's end and every second
#: one after it, so the paper lane and the forward model share one calendar.
BIWEEKLY_ANCHOR = "2026-11-13"


def signal_dates_around(today, every: str = "monthly") -> dict:
    """Which signal is ACTIVE on `today`, from the exchange calendar (not from
    the bars we happen to have).

    monthly: the last session on or before the 15th. weekly: the last session
    of each week, as `rebalance_dates` takes it in the backtest. biweekly:
    every second week-end, counted from BIWEEKLY_ANCHOR. Active = the newest
    signal whose NEXT session is on or before today."""
    import datetime as _dt
    sess = _sessions(today - _dt.timedelta(days=75), today + _dt.timedelta(days=45))
    sigs = []
    if every in ("weekly", "biweekly"):
        last_of_week: dict = {}
        for d in sess:                       # ascending, so the week's last session wins
            last_of_week[tuple(d.isocalendar()[:2])] = d
        sigs = sorted(last_of_week.values())
        if every == "biweekly":
            anchor = _dt.date.fromisoformat(BIWEEKLY_ANCHOR)
            a_monday = anchor - _dt.timedelta(days=anchor.weekday())
            sigs = [d for d in sigs
                    if ((d - _dt.timedelta(days=d.weekday())) - a_monday).days // 7 % 2 == 0]
    elif every != "monthly":
        raise ValueError(f"every must be monthly, biweekly or weekly, not {every!r}")
    for (y, m) in ([] if sigs else sorted({(d.year, d.month) for d in sess})):
        month = [d for d in sess if d.year == y and d.month == m and d.day <= 15]
        if month:
            sigs.append(month[-1])
    nxt = {d: sess[i + 1] for i, d in enumerate(sess[:-1])}
    active = [s for s in sigs if s in nxt and nxt[s] <= today]
    if not active:
        raise RuntimeError("no active signal in the calendar window")
    sig = active[-1]
    later = [s for s in sigs if s > sig]
    return {"signal_date": sig, "order_date": nxt[sig],
            "next_signal_date": later[0] if later else None}


def decide(today=None, p: Params = Params()) -> dict:
    """The decision the paper sleeve trades on `today`. FAILS CLOSED: if the
    signal day's bar is not in the store yet, it returns an error and no picks,
    and the sleeve does nothing rather than trading last month's list."""
    import datetime as _dt
    today = today or _dt.datetime.now(_dt.timezone.utc).date()
    cal = signal_dates_around(today, p.rebalance_every)
    P = cached_panels(p.symbols, ttl_s=900)
    t = pd.Timestamp(cal["signal_date"])
    base = {k: str(v) if v else None for k, v in cal.items()}
    if t not in P.dates:
        return {**base, "error": f"no bar for the signal day {t.date()} in the store "
                                 f"(newest {P.dates[-1].date()}); not trading on a stale list",
                "picks": []}
    dec = select(t, derive(P, p), P, p)
    dec.pop("allocation_exact", None)
    return {**base, **dec, "params": {"vol_target": p.vol_target, "top_n": p.top_n,
                                      "trailing_stop": p.trailing_stop,
                                      "rebalance_every": p.rebalance_every}}


def ranking_at(t: pd.Timestamp, D: Derived, P: Panels, p: Params, board_n: int = 25) -> dict:
    """The ranking on close `t`, for the daily board. With the market filter
    ON-side this is select(). With it OFF the rule's answer is cash — `picks`
    stays empty — but the board still carries the ranking the filter is
    holding back, marked `gate_off`, with `would_pick` = the names it would
    take if the filter passed. Owner, 8 Dec 2026, on an empty screen while SPY
    sat under its 200-day: "show but with warning"."""
    dec = select(t, D, P, p, board_n=board_n)
    if not dec.get("market_ok"):
        shadow = select(t, D, P, p, board_n=board_n, ignore_market=True)
        dec.update(board=shadow.get("board", []), eligible=shadow.get("eligible", 0),
                   would_pick=shadow.get("picks", []), scores=shadow.get("scores", {}), gate_off=True)
    return dec


def ranking_today(p: Params = Params(), board_n: int = 25, history_sessions: int = 20) -> dict:
    """What the engine WOULD pick if it rebalanced on the latest close in the
    store. Display only (owner, 14 Nov: "I need to get signals everyday based on
    latest data"): holdings still change on the monthly decision date, but the
    list's daily drift is visible.

    THE DAILY BOARD (owner, 2 Dec 2026: "each day we run the momentum engine we
    would get candidates ... we should have a daily board"). `board` is the
    ranked list beyond the ten picks, from the SAME select() call; each row
    carries its 3/6/12-month returns, distance from the 50/200-day averages,
    and `in_top_n` — how many of the last `history_sessions` closes it would
    have been picked on, so a steady leader reads differently from a one-day
    jump. History is replayed from the store, not stored separately."""
    P = cached_panels(p.symbols, ttl_s=900)
    D = derive(P, p)
    t = P.dates[-1]
    dec = ranking_at(t, D, P, p, board_n=board_n)
    dec.pop("allocation_exact", None)
    hist_dates = list(P.dates[-history_sessions:])
    counts: dict[str, int] = {}
    for d in hist_dates:
        for s in select(d, D, P, p).get("picks", []):
            counts[s] = counts.get(s, 0) + 1
    adj = D.adj_f

    def _ret(s: str, n: int):
        try:
            a, b = float(adj.at[t, s]), float(adj[s].shift(n).at[t])
            return None if not (a > 0 and b > 0) else round((a / b - 1) * 100, 1)
        except Exception:  # noqa: BLE001
            return None

    def _vs(frame, s: str):
        try:
            a, m = float(adj.at[t, s]), float(frame.at[t, s])
            return None if not (a > 0 and m > 0) else round((a / m - 1) * 100, 1)
        except Exception:  # noqa: BLE001
            return None

    for row in dec.get("board", []):
        s = row["symbol"]
        row.update(ret_3m_pct=_ret(s, 63), ret_6m_pct=_ret(s, 126), ret_12m_pct=_ret(s, 252),
                   vs_sma50_pct=_vs(D.sma50, s), vs_sma200_pct=_vs(D.sma200, s),
                   in_top_n=counts.get(s, 0))
    dec["history_sessions"] = len(hist_dates)
    dec["history_from"] = str(hist_dates[0].date()) if hist_dates else None
    return dec


_PANEL_CACHE: dict[tuple, tuple[float, Panels]] = {}


def cached_panels(symbols: tuple[str, ...] | None, ttl_s: float = 3600) -> Panels:
    """One load per process per hour: a robustness sweep runs dozens of
    variants on the same data, and loading is most of the cost."""
    import time
    syms, sectors = load_universe()
    if symbols:
        syms = list(symbols)
    key = tuple(syms)
    hit = _PANEL_CACHE.get(key)
    if hit and time.time() - hit[0] < ttl_s:
        return hit[1]
    panels = load_panels(syms, sectors)
    _PANEL_CACHE[key] = (time.time(), panels)
    return panels


# ── loading the panels without holding a caller past its timeout ─────────
#
# The first load of 19 years × ~140 names takes about 70 seconds from local
# disk and longer through S3. A remote MCP call gives up before that, so the
# reviewing agent's control run and a 3-variant batch both returned
# ReadTimeout on 8 Dec 2026 without ever reaching the backtest (which takes
# under a second once the panels are in memory). The load now runs on its own
# thread; a caller waits a short while and is otherwise told to come back.

_WARM: dict[tuple | None, dict] = {}
_WARM_LOCK = __import__("threading").Lock()
#: Re-warm a little before cached_panels' own one-hour expiry.
WARM_TTL_S = 3300.0


def ensure_panels(symbols: tuple[str, ...] | None = None, wait_s: float = 25.0, *, loader=None) -> dict | None:
    """None when the panels for `symbols` are in memory. Otherwise starts (or
    joins) the load, waits up to `wait_s`, and returns a "warming" answer
    saying when to ask again. A failed load is reported once and retried on
    the next call."""
    import threading
    import time
    key = tuple(symbols) if symbols else None
    loader = loader or cached_panels
    now = time.time()
    with _WARM_LOCK:
        st = _WARM.get(key)
        fresh = st is not None and st.get("done_at") and now - st["done_at"] < WARM_TTL_S
        if fresh:
            return None
        if st is None or st.get("done_at") or st.get("error"):
            st = {"started_at": now, "done_at": None, "error": None}
            _WARM[key] = st

            def _load(state=st):
                try:
                    loader(key)
                    state["done_at"] = time.time()
                except Exception as exc:  # noqa: BLE001 — reported to the next caller
                    state["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
            st["thread"] = threading.Thread(target=_load, name="rotation-panels", daemon=True)
            st["thread"].start()
    st["thread"].join(max(0.0, wait_s))
    if st.get("done_at"):
        return None
    if st.get("error"):
        return {"status": "load_failed", "error": st["error"],
                "note": "the price panels could not be loaded; calling again retries the load"}
    waited = round(time.time() - st["started_at"])
    return {"status": "warming", "loading_for_s": waited, "retry_after_s": 45,
            "note": ("the price history is still loading. Nothing has been tested yet: call again with the SAME "
                     "arguments in about 45 seconds. With the nightly snapshot this takes seconds; if "
                     "loading_for_s is past a few minutes there is no usable snapshot and the full store is "
                     "being read, which can take half an hour on the server — say so to the TradePro agent.")}


def run(overrides: dict | None = None) -> dict:
    """Backtest the decided design with optional overrides; summarised."""
    p = with_overrides(**(overrides or {}))
    return summarise(backtest(p, cached_panels(p.symbols)))


def compare(variants: list[dict]) -> dict:
    """Several variants on the same data. EVERY variant is reported, with the
    count, so a sweep cannot quietly keep only its best row."""
    rows = []
    for v in variants:
        r = run(v)
        a, spy = r["metrics"]["account"], r["metrics"]["spy_at_50pct"]
        rows.append({"overrides": v, "cagr_pct": a["cagr_pct"], "max_drawdown_pct": a["max_drawdown_pct"],
                     "sharpe": a["sharpe"], "worst_rolling_12m_pct": a["worst_rolling_12m_pct"],
                     "beats_spy_at_same_budget": a["cagr_pct"] > spy["cagr_pct"],
                     "trades": r["activity"]["trades"],
                     "time_in_cash_pct": r["activity"]["time_in_cash_pct"]})
    return {"variants_run": len(rows), "rows": rows,
            "spy_at_50pct_cagr_pct": r["metrics"]["spy_at_50pct"]["cagr_pct"] if rows else None}


#: A sweep stops starting new backtests after this long and names what is
#: left: the MCP request limit is 60 seconds and a backtest is about half a
#: second, so a large grid comes back in several calls instead of timing out.
SWEEP_BUDGET_S = 35.0
SWEEP_MAX_COMBOS = 400


def sweep(grid: dict, base: dict | None = None, periods: list | None = None,
          skip: int = 0, budget_s: float = SWEEP_BUDGET_S) -> dict:
    """Every combination of the values in `grid`, on top of `base`, over each
    period, beside the control (`base` alone) on the same periods.

    grid     {"corr_cap": [0.6, 0.7, 0.8], "top_n": [3, 5]} -> 6 combinations
    base     overrides every run shares, e.g. {"symbols": [...], "sector_cap": None}
    periods  [["2008-01-01", "2017-12-31"], ["2018-01-01", None]]; the full
             period of `base` is always run first
    skip     combinations already returned by an earlier call (`next_skip`)

    EVERY combination is returned in grid order with the count, and each row
    carries its difference from the control in each period — a sweep cannot
    keep only its best row. A grid this size finds a "winner" by chance: the
    count tested is part of the answer."""
    import itertools
    import time
    t0 = time.time()
    base = dict(base or {})
    if not isinstance(grid, dict) or not grid:
        raise ValueError("grid must name at least one parameter, e.g. {\"top_n\": [5, 10]}")
    for k, vals in grid.items():
        if not isinstance(vals, (list, tuple)) or not vals:
            raise ValueError(f"grid[{k!r}] must be a non-empty list of values to try")
    names = list(grid)
    combos = [dict(zip(names, vals)) for vals in itertools.product(*(grid[k] for k in names))]
    if len(combos) > SWEEP_MAX_COMBOS:
        raise ValueError(f"{len(combos)} combinations; at most {SWEEP_MAX_COMBOS} a sweep — narrow the grid")
    full = [base.get("start") or Params().start, base.get("end")]
    spans = [full] + [list(x) for x in (periods or [])]
    for sp in spans:
        if len(sp) != 2:
            raise ValueError("each period is [start, end]; end may be null for 'to the latest bar'")
    with_overrides(**base)                       # a bad name fails before anything runs
    for c in combos:
        with_overrides(**{**base, **c})
    panels = cached_panels(with_overrides(**base).symbols)

    def _label(sp) -> str:
        return f"{sp[0]}..{sp[1] or 'latest'}"

    def _one(ov: dict) -> dict:
        out = {}
        for sp in spans:
            r = backtest(with_overrides(**{**base, **ov, "start": sp[0], "end": sp[1]}), panels)
            a = r["metrics"]["account"]
            out[_label(sp)] = {"cagr_pct": a["cagr_pct"], "sharpe": a["sharpe"],
                               "max_drawdown_pct": a["max_drawdown_pct"],
                               "worst_rolling_12m_pct": a["worst_rolling_12m_pct"],
                               "trades": r["activity"]["trades"],
                               "avg_invested_pct": r["activity"]["avg_invested_pct"]}
        return out

    control = _one({})
    ref = backtest(with_overrides(**{**base, "start": full[0], "end": full[1]}), panels)
    rows, i = [], max(0, int(skip))
    while i < len(combos) and time.time() - t0 < budget_s:
        res = _one(combos[i])
        vs = {k: {"cagr_pts": round(v["cagr_pct"] - control[k]["cagr_pct"], 2),
                  "sharpe": round(v["sharpe"] - control[k]["sharpe"], 2),
                  "max_drawdown_pts": round(v["max_drawdown_pct"] - control[k]["max_drawdown_pct"], 2)}
              for k, v in res.items()}
        rows.append({"overrides": combos[i], "periods": res, "vs_control": vs})
        i += 1
    done = i >= len(combos)
    return {"combinations": len(combos), "returned": len(rows), "from": max(0, int(skip)),
            "complete": done, "next_skip": None if done else i,
            "note": None if done else (f"stopped at the time limit after {len(rows)}: call again with the same "
                                       f"arguments and skip={i} for the rest"),
            "periods": [_label(sp) for sp in spans], "base": _jsonable(base), "control": control,
            "benchmarks_full_period": {k: {m: ref["metrics"][k][m] for m in ("cagr_pct", "sharpe", "max_drawdown_pct")}
                                       for k in ("spy", "spy_at_50pct", "equal_weight_universe")},
            "data": ref["data"], "rows": rows,
            "read_this": (f"{len(combos)} combinations x {len(spans)} periods were asked for. With that many tries "
                          "the best row is partly luck: judge a setting by whether it helps in EVERY period and at "
                          "the neighbouring values, and report the count tested with any row you quote.")}


#: The robustness suite, FIXED before any run (MOMENTUM_ROTATION_GATES_V1.md
#: step 2). Each entry is one change from the decided design.
ROBUSTNESS: list[dict] = (
    [{"lookbacks": [n]} for n in (63, 126, 189, 252)]
    + [{"lookbacks": [231], "skip_recent": 21}]                  # 12-minus-1
    + [{"top_n": n} for n in (8, 12, 15)]
    + [{"rebalance_day": 0}, {"rebalance_offset": -5}, {"rebalance_offset": 5}]
    + [{"market_filter": m} for m in ("spy10m", "breadth", "none")]
    + [{"vol_target": v} for v in (None, 0.15, 0.20)]
    + [{"trailing_stop": v} for v in (None, 0.15, 0.25)]
    + [{"sector_cap": None}]
)
NOT_YET_RUN = ["4 weekly tranches (rebalance split across four weeks)"]


def walk_forward(split_year: int = 2018, first_year: int = 2008) -> dict:
    """The pre-registered walk-forward (MOMENTUM_ROTATION_GATES_V1.md)."""
    import datetime as _dt
    panels = cached_panels(None)
    candidates = [{}] + ROBUSTNESS
    last_year = panels.dates[-1].year

    def _run(ov: dict, start: str, end: str) -> dict:
        p = with_overrides(**{**ov, "start": start, "end": end})
        return backtest(p, panels)["metrics"]["account"]

    def _best(end_year: int) -> tuple[dict, list]:
        scored = [(c, _run(c, f"{first_year}-01-01", f"{end_year}-12-31")) for c in candidates]
        return max(scored, key=lambda x: x[1]["sharpe"])[0], scored

    pick, scored = _best(split_year - 1)
    ins = next(m for c, m in scored if c == pick)
    oos = _run(pick, f"{split_year}-01-01", f"{last_year}-12-31")
    base_in = next(m for c, m in scored if c == {})
    base_oos = _run({}, f"{split_year}-01-01", f"{last_year}-12-31")

    yearly, chain = [], 1.0
    for y in range(split_year, last_year + 1):
        choice, _ = _best(y - 1)
        r = _run(choice, f"{y}-01-01", f"{y}-12-31")
        ret = (r["yearly_pct"].get(y, 0.0)) / 100
        chain *= 1 + ret
        yearly.append({"year": y, "chose": choice, "return_pct": round(ret * 100, 2)})
    n_years = (panels.dates[-1] - _dt.datetime(split_year, 1, 1)).days / 365.25
    return {
        "single_split": {"chose": pick, "in_sample": {k: ins[k] for k in ("cagr_pct", "max_drawdown_pct", "sharpe")},
                         "out_of_sample": {k: oos[k] for k in ("cagr_pct", "max_drawdown_pct", "sharpe")},
                         "g4_pass": oos["cagr_pct"] >= 0.5 * ins["cagr_pct"]},
        "decided_design_control": {"in_sample": {k: base_in[k] for k in ("cagr_pct", "max_drawdown_pct", "sharpe")},
                                   "out_of_sample": {k: base_oos[k] for k in ("cagr_pct", "max_drawdown_pct", "sharpe")},
                                   "keeps_half": base_oos["cagr_pct"] >= 0.5 * base_in["cagr_pct"]},
        "rolling": {"years": yearly, "chained_cagr_pct": round((chain ** (1 / n_years) - 1) * 100, 2)},
        "candidates": len(candidates),
    }


def summarise(result: dict) -> dict:
    """The result without the daily series, for logs, MCP and reports."""
    out = {k: v for k, v in result.items() if k not in ("nav", "rebalances")}
    out["last_rebalances"] = result["rebalances"][-3:]
    return out


def with_overrides(**kw) -> Params:
    """A null override MEANS off (trailing_stop=None disables the stop), so
    nulls are kept. An unknown name raises rather than being ignored: a typo
    that silently ran the default would report the default as the variant."""
    from dataclasses import fields
    known = {f.name for f in fields(Params)}
    unknown = set(kw) - known
    if unknown:
        raise ValueError(f"unknown parameter(s) {sorted(unknown)}")
    clean = {k: (tuple(v) if isinstance(v, list) else v) for k, v in kw.items()}
    return replace(Params(), **clean)
