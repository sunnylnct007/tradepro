"""SPREAD_BACKTEST_V1 — support-range put credit spread, pre-registered.

The rules live in strategies/SPREAD_BACKTEST_GATES_V1.md and were committed
before the first run. This module implements them and nothing else: an entry
trigger on the daily close, a modelled spread (Black–Scholes on realised vol ×
the name's IV/HV ratio from stored chains), four exits, and a random-day
baseline with the same geometry. No orders, ever.
"""
from __future__ import annotations

import json
import math
from datetime import date, timedelta
from pathlib import Path
from statistics import median

import numpy as np
import pandas as pd

RULES = {
    "sma_fast": 20, "sma_mid": 50, "sma_slow": 200, "rs_windows": (21, 63), "swing_window": 20,
    "dte_min": 30, "dte_max": 45, "width_share": 20 / 450, "tp_share": 0.5,
    "exit_sessions_left": 5, "hv_window": 30, "rate": 0.04,
    "slippage_per_leg": 0.03, "commission_per_leg": 0.0065,
    "expectancy_multiple": 1.5, "min_trades_per_half": 30, "jump_flag": 0.35,
    "min_capture_days": 5,
}
SEMIS = {"AMD", "MU", "NVDA", "AVGO", "QCOM", "TXN", "INTC", "AMAT", "LRCX", "KLAC", "ADI", "MRVL",
         "NXPI", "MCHP", "ON", "MPWR", "SMH", "SOXX", "TSM", "ASML", "SNDK", "WDC", "STX"}
EXIT_NAMES = ("stop", "take_profit", "time", "expiry")
MACRO_PATH = Path(__file__).resolve().parents[1] / "events" / "macro_history.json"


# ── pieces ───────────────────────────────────────────────────────────────────
def strike_step(price: float) -> float:
    return 1.0 if price < 50 else 2.5 if price < 100 else 5.0 if price < 500 else 10.0 if price < 1000 else 20.0


def spread_strikes(close: float, bottom: float, factor: float = 1.0) -> tuple[float, float, float]:
    """(short, long, width) in ADJUSTED terms. Strikes are listed on the price that
    actually traded, so the grid is laid on raw = adjusted / factor and mapped back.
    Short = the highest grid strike strictly below the bottom."""
    raw_c, raw_b = close / factor, bottom / factor
    step = strike_step(raw_c)
    short = math.floor((raw_b - 1e-9) / step) * step
    width = max(step, round(raw_c * RULES["width_share"] / step) * step)
    return short * factor, (short - width) * factor, width * factor


def third_friday(y: int, m: int) -> date:
    d = date(y, m, 15)
    return d + timedelta(days=(4 - d.weekday()) % 7)


def monthly_expiry(entry: date) -> date | None:
    for k in range(0, 3):
        y, m = entry.year + (entry.month - 1 + k) // 12, (entry.month - 1 + k) % 12 + 1
        e = third_friday(y, m)
        if RULES["dte_min"] <= (e - entry).days <= RULES["dte_max"]:
            return e
    return None


def _ncdf(x):
    """Standard normal CDF, Abramowitz–Stegun 7.1.26 (|error| < 1.5e-7); no scipy."""
    x = np.asarray(x, float)
    z = np.abs(x) / math.sqrt(2.0)
    t = 1.0 / (1.0 + 0.3275911 * z)
    poly = t * (0.254829592 + t * (-0.284496736 + t * (1.421413741 + t * (-1.453152027 + t * 1.061405429))))
    erf = 1.0 - poly * np.exp(-z * z)
    return 0.5 * (1.0 + np.sign(x) * erf)


def bs_put(S, K, T, sigma, r=None):
    """Vectorised Black–Scholes put. T ≤ 0 → intrinsic."""
    r = RULES["rate"] if r is None else r
    S, K, T, sigma = (np.asarray(a, float) for a in (S, K, T, sigma))
    intrinsic = np.maximum(K - S, 0.0)
    live = (T > 0) & (sigma > 0)
    Ts = np.where(live, T, 1.0)
    sg = np.where(live, sigma, 1.0)
    sq = sg * np.sqrt(Ts)
    d1 = (np.log(S / K) + (r + 0.5 * sg ** 2) * Ts) / sq
    d2 = d1 - sq
    p = K * np.exp(-r * Ts) * _ncdf(-d2) - S * _ncdf(-d1)
    return np.where(live, np.maximum(p, 0.0), intrinsic)


def indicators(bars: pd.DataFrame, spy_close: pd.Series) -> pd.DataFrame:
    """Adjusted daily frame with everything the trigger and the model need."""
    f = bars["adj_factor"].fillna(1.0).astype(float) if "adj_factor" in bars.columns else 1.0
    df = pd.DataFrame({k: bars[k].astype(float) * f for k in ("open", "high", "low", "close")})
    df["factor"] = f if not np.isscalar(f) else float(f)
    df.index = pd.to_datetime([str(t)[:10] for t in bars.index])
    df = df[~df.index.duplicated(keep="last")].sort_index()
    c = df["close"]
    for n in (RULES["sma_fast"], RULES["sma_mid"], RULES["sma_slow"]):
        df[f"sma{n}"] = c.rolling(n).mean()
    df["swing_low"] = df["low"].rolling(RULES["swing_window"]).min()
    df["bottom"] = np.minimum(df[f"sma{RULES['sma_mid']}"], df["swing_low"])
    df["top"] = df[f"sma{RULES['sma_fast']}"]
    spy = spy_close.reindex(df.index).ffill()
    for w in RULES["rs_windows"]:
        df[f"rs{w}"] = c / c.shift(w) - spy / spy.shift(w)
    lr = np.log(c).diff()
    df["hv"] = lr.rolling(RULES["hv_window"]).std() * math.sqrt(252)
    df["absret"] = lr.abs()
    return df


def trigger_mask(df: pd.DataFrame) -> pd.Series:
    c = df["close"]
    trend = (c > df["sma50"]) & (c > df["sma200"]) & (df["sma20"] > df["sma50"])
    rs = pd.concat([df[f"rs{w}"] > 0 for w in RULES["rs_windows"]], axis=1).any(axis=1)
    red = c < c.shift(1)
    mid = (df["top"] + df["bottom"]) / 2
    in_top_half = (c >= mid) & (c <= df["top"]) & (df["top"] > df["bottom"])
    return (trend & rs & red & in_top_half).fillna(False)


# ── the simulator (vectorised over many entries with the same horizon) ──────
def simulate(S: np.ndarray, hv: np.ndarray, K1: np.ndarray, W: np.ndarray, bottom: np.ndarray,
             ratio_s: float, ratio_l: float, factor=1.0) -> dict:
    """S, hv: (n, H+1) paths, column 0 = entry close (adjusted). `factor` maps a
    traded dollar into adjusted terms, so costs (quoted in traded dollars) scale
    with the prices. Returns per-entry arrays."""
    n, H1 = S.shape
    H = H1 - 1
    K2 = K1 - W
    cost = (RULES["slippage_per_leg"] + RULES["commission_per_leg"]) * np.asarray(factor, float)
    t_left = (H - np.arange(H1)) / 252.0
    val = (bs_put(S, K1[:, None], t_left[None, :], hv * ratio_s)
           - bs_put(S, K2[:, None], t_left[None, :], hv * ratio_l))
    credit_model = val[:, 0]
    credit = credit_model - 2 * cost
    exit_day = np.full(n, H)
    reason = np.full(n, 3)               # expiry
    done = np.zeros(n, bool)
    for j in range(1, H1):
        left = H - j
        stop = ~done & (S[:, j] < bottom)
        tp = ~done & ~stop & (val[:, j] <= RULES["tp_share"] * credit_model)
        tm = ~done & ~stop & ~tp & (left <= RULES["exit_sessions_left"]) & (left > 0)
        for m, code in ((stop, 0), (tp, 1), (tm, 2)):
            exit_day[m] = j
            reason[m] = code
            done |= m
        if done.all():
            break
    idx = np.arange(n)
    early = reason < 3
    debit = np.where(early, val[idx, exit_day] + 2 * cost,
                     np.clip(K1 - S[:, H], 0.0, W))
    return {"credit": credit, "credit_model": credit_model, "debit": debit,
            "pnl": credit - debit, "exit_day": exit_day, "reason": reason}


# ── calibration from stored chains ───────────────────────────────────────────
def iv_hv_ratios(captures: list[dict], df: pd.DataFrame) -> dict:
    """Median over capture days of (put IV / HV30) in two |Δ| bands, 20–60 DTE."""
    by_day: dict[str, list[dict]] = {}
    for x in captures:
        if x.get("right") != "P" or not x.get("iv") or x.get("delta") is None:
            continue
        by_day.setdefault(str(x["capture_date"])[:10], []).append(x)
    s_r, l_r = [], []
    for d, legs in by_day.items():
        ts = pd.Timestamp(d)
        hvs = df["hv"].loc[:ts].dropna()
        if not len(hvs) or hvs.iloc[-1] <= 0:
            continue
        hv = float(hvs.iloc[-1])
        dd = date.fromisoformat(d)
        sb, lb = [], []
        for x in legs:
            dte = (date.fromisoformat(str(x["expiry"])[:10]) - dd).days
            if not 20 <= dte <= 60:
                continue
            a = abs(float(x["delta"]))
            if 0.15 <= a <= 0.35:
                sb.append(float(x["iv"]))
            elif 0.05 <= a < 0.15:
                lb.append(float(x["iv"]))
        if sb:
            s_r.append(median(sb) / hv)
        if lb:
            l_r.append(median(lb) / hv)
    return {"short": median(s_r) if s_r else None, "long": median(l_r) if l_r else None,
            "capture_days": min(len(s_r), len(l_r))}


def load_macro() -> list[pd.Timestamp]:
    d = json.loads(MACRO_PATH.read_text())
    return sorted(pd.Timestamp(x) for x in d["fomc"] + d["cpi"])


# ── V2: where the short strike goes ─────────────────────────────────────────
PLACEMENTS = ("v1", "d20", "d30", "support", "cr15", "cr20")
STOPS = ("support", "strike", "none")


def _put_delta(S, K, T, sigma, r=None):
    r = RULES["rate"] if r is None else r
    sq = sigma * math.sqrt(T)
    d1 = (math.log(S / K) + (r + 0.5 * sigma ** 2) * T) / sq
    return float(_ncdf(d1)) - 1.0


def choose_short(placement: str, close: float, bottom: float, factor: float, hv: float,
                 ratio_s: float, ratio_l: float, sessions: int) -> tuple[float, float, float] | None:
    """(short, long, width) in adjusted terms, or None when the placement finds no strike.
    V2 placements are laid on the traded grid, puts below spot only (SPREAD_BACKTEST_GATES_V2)."""
    if placement == "v1":
        return spread_strikes(close, bottom, factor)
    raw_c, raw_b = close / factor, bottom / factor
    step = strike_step(raw_c)
    width = max(step, round(raw_c * RULES["width_share"] / step) * step)
    top = math.ceil(raw_c / step) * step - step          # highest grid strike strictly below spot
    ks = np.arange(top, max(step, raw_c * 0.5), -step)
    ks = ks[ks - width > 0]
    if not len(ks):
        return None
    T = sessions / 252.0
    if placement in ("d20", "d30"):
        target = -0.20 if placement == "d20" else -0.30
        d = np.array([_put_delta(raw_c, k, T, hv * ratio_s) for k in ks])
        k = float(ks[int(np.argmin(np.abs(d - target)))])
    elif placement == "support":
        k = float(ks[int(np.argmin(np.abs(ks - raw_b)))])
    elif placement in ("cr15", "cr20"):
        need = 0.15 if placement == "cr15" else 0.20
        cr = (bs_put(raw_c, ks, T, hv * ratio_s) - bs_put(raw_c, ks - width, T, hv * ratio_l)) / width
        ok = ks[cr >= need]
        if not len(ok):
            return None
        k = float(ok.min())                               # the farthest strike that still pays
    else:
        raise ValueError(f"unknown placement {placement!r}")
    return k * factor, (k - width) * factor, width * factor


def stop_level(stop: str, bottom: float, short: float) -> float:
    return {"support": bottom, "strike": short, "none": 0.0}[stop]


# ── one name ────────────────────────────────────────────────────────────────
def run_symbol(sym: str, df: pd.DataFrame, ratios: tuple[float, float], *,
               midpoint: pd.Timestamp, macro: list[pd.Timestamp], with_baseline: bool = True,
               skipped: dict | None = None, placement: str = "v1", stop: str = "support") -> list[dict]:
    skipped = skipped if skipped is not None else {}

    def skip(why):
        skipped[why] = skipped.get(why, 0) + 1

    rs_, rl_ = ratios
    trig = trigger_mask(df).to_numpy()
    dates = df.index
    C = df["close"].to_numpy()
    HV = df["hv"].to_numpy()
    BOT = df["bottom"].to_numpy()
    FAC = df["factor"].to_numpy()
    ABS = df["absret"].to_numpy()
    macro_arr = np.array(macro, dtype="datetime64[ns]")
    trades = []
    i, N = RULES["sma_slow"], len(df)
    while i < N:
        if not trig[i] or not np.isfinite(HV[i]) or HV[i] <= 0:
            i += 1
            continue
        entry = dates[i].date()
        exp = monthly_expiry(entry)
        if exp is None:
            skip("no monthly expiry 30-45 days out")
            i += 1
            continue
        e = int(np.searchsorted(dates.values, np.datetime64(pd.Timestamp(exp)), side="right")) - 1
        H = e - i
        if e >= N - 1 and dates[-1].date() < exp or H < RULES["exit_sessions_left"] + 2:
            skip("expiry beyond the data (censored)")
            i += 1
            continue
        picked = choose_short(placement, C[i], BOT[i], FAC[i], HV[i], rs_, rl_, H)
        if picked is None:
            skip(f"no strike meets placement {placement}")
            i += 1
            continue
        K1, K2, W = picked
        if K2 <= 0:
            i += 1
            continue
        SL = stop_level(stop, BOT[i], K1)
        S = C[i:e + 1][None, :]
        hv = pd.Series(HV[i:e + 1]).ffill().to_numpy()[None, :]
        r = simulate(S, hv, np.array([K1]), np.array([W]), np.array([SL]), rs_, rl_, FAC[i])
        if r["credit"][0] <= 0:
            skip("modelled credit after costs <= 0")
            i += 1
            continue
        x = int(r["exit_day"][0])
        ex_date = dates[i + x]
        touched = bool(((macro_arr > np.datetime64(dates[i])) & (macro_arr <= np.datetime64(ex_date))).any())
        t = {"symbol": sym, "entry": str(entry), "exit": str(ex_date.date()), "expiry": str(exp),
             "spot_traded": round(float(C[i] / FAC[i]), 2), "short_traded": round(K1 / FAC[i], 2),
             "width_traded": round(W / FAC[i], 2), "sessions": H,
             "credit": float(r["credit"][0]), "debit": float(r["debit"][0]), "pnl": float(r["pnl"][0]),
             "exit_reason": EXIT_NAMES[int(r["reason"][0])], "half": 1 if dates[i] < midpoint else 2,
             "macro_inside": touched, "jump_inside": bool(np.nanmax(ABS[i + 1:i + x + 1]) > RULES["jump_flag"])}
        t["pnl_share"] = t["pnl"] / W
        t["credit_share"] = t["credit"] / W
        t["debit_share"] = t["debit"] / W
        t["pnl_traded_usd_per_spread"] = t["pnl"] / FAC[i] * 100
        if with_baseline:
            t["baseline_pnl_share"] = _baseline(df, i, H, K1 / C[i], W / C[i], SL / C[i],
                                                rs_, rl_, half_lo=midpoint if t["half"] == 2 else None,
                                                half_hi=midpoint if t["half"] == 1 else None)
        trades.append(t)
        i = i + x + 1        # one open spread per name
    return trades


def _baseline(df, i, H, k_frac, w_frac, b_frac, rs_, rl_, *, half_lo=None, half_hi=None) -> float | None:
    C = df["close"].to_numpy()
    HV = pd.Series(df["hv"].to_numpy()).ffill().to_numpy()
    FAC = df["factor"].to_numpy()
    dates = df.index
    start = RULES["sma_slow"]
    starts = np.arange(start, len(df) - H)
    if half_lo is not None:
        starts = starts[dates[starts] >= half_lo]
    if half_hi is not None:
        starts = starts[dates[starts] < half_hi]
    starts = starts[np.isfinite(HV[starts]) & (HV[starts] > 0)]
    if not len(starts):
        return None
    win = starts[:, None] + np.arange(H + 1)[None, :]
    S, hv = C[win], HV[win]
    s0 = S[:, 0]
    r = simulate(S, hv, s0 * k_frac, s0 * w_frac, s0 * b_frac, rs_, rl_, FAC[starts])
    ok = r["credit"] > 0
    if not ok.any():
        return None
    return float(np.mean(r["pnl"][ok] / (s0[ok] * w_frac)))


# ── summary + verdict ───────────────────────────────────────────────────────
def summarise(trades: list[dict]) -> dict:
    if not trades:
        return {"n": 0}
    pnl = np.array([t["pnl_share"] for t in trades])
    cr = np.array([t["credit_share"] for t in trades])
    db = np.array([t["debit_share"] for t in trades])
    base = [t["baseline_pnl_share"] for t in trades if t.get("baseline_pnl_share") is not None]
    worst = min(trades, key=lambda t: t["pnl_share"])
    weeks = {(pd.Timestamp(t["entry"]).isocalendar()[0], pd.Timestamp(t["entry"]).isocalendar()[1]) for t in trades}
    out = {
        "n": len(trades), "n_independent_weeks": len(weeks),
        "win_rate": round(float((pnl > 0).mean()), 3),
        "mean_credit_share": round(float(cr.mean()), 4),
        "break_even_share": round(float(db.mean()), 4),
        "credit_over_break_even": round(float(cr.mean() / db.mean()), 2) if db.mean() > 0 else None,
        "edge_per_trade_share": round(float(pnl.mean()), 4),
        "edge_per_spread_usd": round(float(np.mean([t["pnl_traded_usd_per_spread"] for t in trades])), 1),
        "edge_t": round(float(pnl.mean() / (pnl.std(ddof=1) / math.sqrt(len(pnl)))), 2) if len(pnl) > 2 and pnl.std() > 0 else None,
        "full_losses": int(sum(1 for t in trades if t["debit_share"] >= 0.99)),
        "exits": {k: int(sum(1 for t in trades if t["exit_reason"] == k)) for k in EXIT_NAMES},
        "worst": {k: worst[k] for k in ("symbol", "entry", "exit", "exit_reason")} | {"pnl_share": round(worst["pnl_share"], 3)},
    }
    if base:
        b = float(np.mean(base))
        out["baseline_edge_share"] = round(b, 4)
        out["trigger_minus_baseline"] = round(float(pnl.mean()) - b, 4)
    return out


def _ticket_view(trades: list[dict]) -> dict:
    kept = [t for t in trades if t["credit_share"] >= 0.10
            and t["credit_share"] * t["width_traded"] >= 1.00]
    halves = {f"half_{h}": summarise([t for t in kept if t["half"] == h]) for h in (1, 2)}
    full = summarise(kept)
    v, why = verdict(halves, full)
    return {"would_be_verdict": v, "why": why, "full": full, **halves}


def verdict(halves: dict, full: dict) -> tuple[str, list[str]]:
    why = []
    for h in ("half_1", "half_2"):
        if halves[h].get("n", 0) < RULES["min_trades_per_half"]:
            return "INCONCLUSIVE", [f"{h}: {halves[h].get('n', 0)} trades < {RULES['min_trades_per_half']}"]
    for h in ("half_1", "half_2"):
        s = halves[h]
        m = RULES["expectancy_multiple"]
        if not (s["mean_credit_share"] >= m * s["break_even_share"]):
            why.append(f"{h}: credit {s['mean_credit_share']:.1%} < {m} × break-even {s['break_even_share']:.1%}")
        if not s["edge_per_trade_share"] > 0:
            why.append(f"{h}: edge {s['edge_per_trade_share']:+.2%} of width ≤ 0")
        if s.get("trigger_minus_baseline") is None or s["trigger_minus_baseline"] <= 0:
            why.append(f"{h}: trigger does not beat random days ({s.get('trigger_minus_baseline')})")
    if full.get("trigger_minus_baseline") is None or full["trigger_minus_baseline"] <= 0:
        why.append(f"full: trigger does not beat random days ({full.get('trigger_minus_baseline')})")
    return ("PASS" if not why else "FAIL"), why


def report(trades: list[dict], groups: dict[str, set[str]] | None = None) -> dict:
    full = summarise(trades)
    halves = {f"half_{h}": summarise([t for t in trades if t["half"] == h]) for h in (1, 2)}
    v, why = verdict(halves, full)
    out = {"verdict": v, "why": why, "full": full, **halves,
           "macro_inside": summarise([t for t in trades if t["macro_inside"]]),
           "macro_clear": summarise([t for t in trades if not t["macro_inside"]]),
           "excluding_jump_bars": summarise([t for t in trades if not t["jump_inside"]]),
           # SECONDARY view, not the verdict: the owner's live ticket rule (4 Dec 2026,
           # spread_rule kv) — credit ≥ 10% of width and ≥ $1.00 a share. Added after a
           # 2-name smoke run; see the dated note in the gates file.
           "owner_ticket_rule_view": _ticket_view(trades)}
    if groups:
        out["by_group"] = {g: summarise([t for t in trades if t["symbol"] in s]) for g, s in groups.items()}
    out["by_symbol"] = {s: {k: v for k, v in summarise([t for t in trades if t["symbol"] == s]).items()
                            if k in ("n", "win_rate", "edge_per_trade_share", "trigger_minus_baseline", "full_losses")}
                        for s in sorted({t["symbol"] for t in trades})}
    return out


# ── the whole study ─────────────────────────────────────────────────────────
def default_universe(base: str | None, token: str | None) -> dict[str, list[str]]:
    from . import income_spreads as I
    seed = list(I.DEFAULTS.get("single_name_seed") or []) if hasattr(I, "DEFAULTS") else []
    mom: list[str] = []
    if base:
        try:
            seed = list((I.settings(base, token) or {}).get("single_name_seed") or seed)
        except Exception:  # noqa: BLE001
            pass
        try:
            import requests
            r = requests.get(f"{base}/api/today-setups/momentum_rotation/latest",
                             headers={"Authorization": f"Bearer {token}"} if token else {}, timeout=30)
            mom = list((((r.json() or {}).get("artifact") or {}).get("today") or {}).get("picks") or [])
        except Exception:  # noqa: BLE001
            pass
    return {"income_seed": [s for s in seed if s not in SEMIS],
            "momentum_non_semis": [s for s in mom if s not in SEMIS and s not in seed]}


def run(symbols: list[str] | None = None, *, base: str | None = None, token: str | None = None,
        load=None, captures=None, with_baseline: bool = True, adjust: bool = True,
        context_only: bool = False) -> dict:
    """The study. `load(sym)` and `captures(sym)` are injectable for tests."""
    if load is None:
        from .daily_bars import load_bars
        load = lambda s: load_bars(s, "1d", fetched_by="spread_backtest")  # noqa: E731
    if captures is None:
        import requests

        def captures(s):
            r = requests.get(f"{base}/api/options/quotes-daily/{s}", params={"days": 90}, timeout=60,
                             headers={"Authorization": f"Bearer {token}"} if token else {})
            return (r.json() or {}).get("quotes") or [] if r.status_code == 200 else []
    if symbols:
        groups = {"requested": [s.upper() for s in symbols]}
    else:
        groups = default_universe(base, token)
    names = [s for g in groups.values() for s in g]
    spy = load("SPY")
    if spy is None:
        return {"ok": False, "error": "no SPY bars in the store"}
    f = spy["adj_factor"].fillna(1.0).astype(float) if "adj_factor" in spy.columns else 1.0
    spy_c = spy["close"].astype(float) * f
    spy_c.index = pd.to_datetime([str(t)[:10] for t in spy.index])
    spy_c = spy_c[~spy_c.index.duplicated(keep="last")].sort_index()
    frames, ratios, missing = {}, {}, []
    for s in names:
        b = load(s)
        if b is None or len(b) < RULES["sma_slow"] + 60:
            missing.append(s)
            continue
        frames[s] = indicators(b, spy_c)
        ratios[s] = iv_hv_ratios(captures(s) if adjust else [], frames[s]) if adjust else {}
    good = [r for r in ratios.values() if r.get("capture_days", 0) >= RULES["min_capture_days"]
            and r.get("short") and r.get("long")]
    uni = (median(r["short"] for r in good), median(r["long"] for r in good)) if good else None
    used, flagged = {}, []
    for s in frames:
        r = ratios.get(s) or {}
        if not adjust:
            used[s] = (1.0, 1.0)
        elif r.get("capture_days", 0) >= RULES["min_capture_days"] and r.get("short") and r.get("long"):
            used[s] = (r["short"], r["long"])
        elif uni:
            used[s] = uni
            flagged.append(s)
        else:
            return {"ok": False, "error": "no stored chain captures to calibrate IV/HV; run with adjust=False"}
    ctx = {"groups": groups, "frames": frames, "used": used, "flagged": flagged, "missing": missing,
           "adjust": adjust}
    if context_only:
        return {"ok": True, "ctx": ctx}
    return evaluate(ctx, with_baseline=with_baseline)


def evaluate(ctx: dict, *, with_baseline: bool = True, placement: str = "v1", stop: str = "support") -> dict:
    groups, frames, used, flagged, missing, adjust = (ctx[k] for k in
                                                       ("groups", "frames", "used", "flagged", "missing", "adjust"))
    first = max(df.index[RULES["sma_slow"]] for df in frames.values()) if frames else None
    lo = min(df.index[RULES["sma_slow"]] for df in frames.values())
    hi = max(df.index[-1] for df in frames.values())
    midpoint = lo + (hi - lo) / 2
    macro = load_macro()
    trades, skipped = [], {}
    for s, df in frames.items():
        trades += run_symbol(s, df, used[s], midpoint=midpoint, macro=macro, with_baseline=with_baseline,
                             skipped=skipped, placement=placement, stop=stop)
    rep = report(trades, {g: set(v) for g, v in groups.items()})
    return {"ok": True, "study": "SPREAD_BACKTEST_V1", "gates": "strategies/SPREAD_BACKTEST_GATES_V1.md",
            "model": "iv_hv_adjusted" if adjust else "hv_only", "placement": placement, "stop": stop,
            "universe": groups, "missing_bars": missing, "triggers_not_traded": skipped,
            "tested_from": str(lo.date()), "tested_to": str(hi.date()), "midpoint": str(midpoint.date()),
            "latest_name_start": str(first.date()) if first is not None else None,
            "iv_hv_ratios": {s: {"short": round(v[0], 3), "long": round(v[1], 3),
                                 "source": "universe median (few captures)" if s in flagged else "own chains"}
                             for s, v in used.items()},
            **rep, "trades": trades, "placed_orders": 0,
            "limits": ["modelled option prices (Black–Scholes on HV × IV/HV), not traded ones",
                       "IV/HV calibrated on autumn 2026 chains, applied to all history",
                       "exits on daily closes only", "earnings not excluded (conservative vs the live rule)",
                       "today's lists: survivor/momentum bias in absolute numbers"]}


# ── V2 grid ─────────────────────────────────────────────────────────────────
GRID_PLACEMENTS = ("d20", "d30", "support", "cr15", "cr20")
MIN_T_V2 = 2.0


def verdict_v2(cell: dict) -> tuple[str, list[str]]:
    """V1's rules, plus a full-history edge t ≥ 2 (15 cells are tried)."""
    if cell["verdict"] == "INCONCLUSIVE":
        return "INCONCLUSIVE", cell["why"]
    why = list(cell["why"])
    t = cell["full"].get("edge_t")
    if t is None or t < MIN_T_V2:
        why.append(f"full: edge t {t} < {MIN_T_V2} (a 15-cell search)")
    return ("PASS" if not why else "FAIL"), why


def cell_row(r: dict) -> dict:
    v, why = verdict_v2(r)
    row = {"placement": r["placement"], "stop": r["stop"], "verdict": v, "why": why,
           "triggers_not_traded": r["triggers_not_traded"]}
    for h in ("full", "half_1", "half_2"):
        x = r[h]
        row[h] = {k: x.get(k) for k in ("n", "win_rate", "mean_credit_share", "break_even_share",
                                         "credit_over_break_even", "edge_per_trade_share", "edge_t",
                                         "edge_per_spread_usd", "trigger_minus_baseline", "exits", "full_losses")}
    row["macro_inside_edge"] = r["macro_inside"].get("edge_per_trade_share")
    row["macro_clear_edge"] = r["macro_clear"].get("edge_per_trade_share")
    row["worst"] = r["full"].get("worst")
    return row


def run_grid(symbols=None, *, base=None, token=None, load=None, captures=None, adjust: bool = True) -> dict:
    c = run(symbols, base=base, token=token, load=load, captures=captures, adjust=adjust, context_only=True)
    if not c.get("ok"):
        return c
    ctx = c["ctx"]
    cells = []
    for pl in GRID_PLACEMENTS:
        for st in STOPS:
            cells.append(cell_row(evaluate(ctx, placement=pl, stop=st)))
    passing = [f"{x['placement']}/{x['stop']}" for x in cells if x["verdict"] == "PASS"]
    return {"ok": True, "study": "SPREAD_BACKTEST_V2", "gates": "strategies/SPREAD_BACKTEST_GATES_V2.md",
            "model": "iv_hv_adjusted" if adjust else "hv_only", "universe": ctx["groups"],
            "verdict": "PASS" if passing else "FAIL", "passing_cells": passing,
            "note": ("passes in a 15-cell search — read its neighbours" if len(passing) == 1 else None),
            "cells": cells, "placed_orders": 0}


# ── publish + CLI ───────────────────────────────────────────────────────────
KV_KEY = "spread_backtest_v1_result"
MAX_ON_DEMAND = 6


def slim(result: dict) -> dict:
    """What the MCP tool serves: every summary, the worst 10 and latest 20 trades."""
    trades = result.get("trades") or []
    out = {k: v for k, v in result.items() if k != "trades"}
    out["trades_worst_10"] = sorted(trades, key=lambda t: t["pnl_share"])[:10]
    out["trades_latest_20"] = sorted(trades, key=lambda t: t["entry"])[-20:]
    return json.loads(json.dumps(out, default=float))


def publish(results: dict, base: str, token: str | None) -> None:
    import requests
    from datetime import datetime, timezone
    body = {"as_of_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "study": "SPREAD_BACKTEST_V1", "gates": "strategies/SPREAD_BACKTEST_GATES_V1.md",
            "primary_model": "iv_hv_adjusted", "runs": {m: slim(r) for m, r in results.items()}}
    H = {"Authorization": f"Bearer {token}"} if token else {}
    r = requests.put(f"{base}/api/settings-kv/{KV_KEY}", headers=H, timeout=30, json=body)
    if r.status_code == 404:
        r = requests.post(f"{base}/api/settings-kv/", headers=H, timeout=30,
                          json={"key": KV_KEY, "value": body, "valueType": "json", "category": "Research",
                                "label": "SPREAD_BACKTEST_V1 result",
                                "description": "Support-range put spread backtest (pre-registered). Written by spread_backtest --publish."})
    r.raise_for_status()


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="SPREAD_BACKTEST_V1 (pre-registered; places nothing)")
    ap.add_argument("--symbols", default="", help="comma list; default = income seed + momentum non-semis")
    ap.add_argument("--publish", action="store_true", help=f"write the result to settings-kv {KV_KEY}")
    a = ap.parse_args(argv)
    from .mcp.tools import _api_base, _resolve_api_token
    base, token = _api_base(), _resolve_api_token()
    syms = [s.strip().upper() for s in a.symbols.split(",") if s.strip()] or None
    results = {}
    for adj in (True, False):
        r = run(syms, base=base, token=token, adjust=adj)
        if not r.get("ok"):
            print(json.dumps(r))
            return 1
        results[r["model"]] = r
        print(r["model"], r["verdict"], "; ".join(r["why"]))
    if a.publish:
        publish(results, base, token)
        print(f"published → settings-kv {KV_KEY}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
