"""The desk's market light and watchlist momentum top 10 (desk_market.py). Display only.

    tradepro-desk-market            # print
    tradepro-desk-market --push     # publish today-setups/desk-market
"""
from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime

from .. import desk_market as M


def _closes(sym: str, days: int, *, adjusted: bool = False) -> tuple[list[float], str | None]:
    """(daily closes oldest first, last date) from the golden store. `adjusted`
    multiplies by the store's dividend factor, as the momentum engine does; the
    light compares the traded close with its average, so it reads them raw."""
    from ..daily_bars import load_bars
    df = load_bars(sym, "1d", lookback_days=days, fetched_by="desk-market")
    if df is None or not len(df) or "close" not in df.columns:
        return [], None
    s = df["close"].astype(float)
    if adjusted and "adj_factor" in df.columns:
        s = s * df["adj_factor"].fillna(1.0).astype(float)
    s = s.dropna()
    return [float(x) for x in s], (str(s.index[-1])[:10] if len(s) else None)


def build(base: str, token: str | None) -> dict:
    import requests

    from .. import desk_verdict as D
    from ..sector_washout_feed import read_members
    from ..universe import load_universe
    hdr = {"Authorization": f"Bearer {token}"} if token else {}
    root, notes = base.rstrip("/"), {}

    spy, as_of = _closes("SPY", 420)
    qqq, q_as_of = _closes("QQQ", 420)
    if q_as_of != as_of:
        notes["qqq_200d"] = notes["qqq_50d"] = f"QQQ's last close is {q_as_of}, SPY's is {as_of}"
        qqq = []
    vix, vix_src = None, None
    try:
        from ..ivhv_index_spreads import VOL_SOURCES, load_vol
        v = load_vol("^VIX").dropna()
        vix_src = VOL_SOURCES.get("^VIX")
        v = v[[str(i)[:10] <= (as_of or "") for i in v.index]]          # a part-day reading for today is not a close
        last = str(v.index[-1])[:10] if len(v) else None
        if as_of and last != as_of:
            notes["vix_5_sessions"] = f"VIX's last close is {last}, SPY's is {as_of}"
        else:
            vix = [float(x) for x in v.tail(30)]
    except Exception as exc:  # noqa: BLE001
        notes["vix_5_sessions"] = f"VIX not read ({type(exc).__name__}: {str(exc)[:80]})"

    br = None
    try:
        members = read_members(root, token)
        from ..sector_washout_feed import tracked
        tracked_members = tracked(members)   # the names the nightly harvest keeps current (22 Dec 2026)
        from ..daily_bars import load_bars
        from ..sector_washout_feed import _load_member
        # the members' own tree is brought to the session by the sector-washout job earlier in the nightly chain
        loader = lambda sym, asset_class="us_etf", fetched_by="desk-market": load_bars(  # noqa: E731
            sym, "1d", lookback_days=110, asset_class=asset_class, fetched_by=fetched_by)
        above = counted = 0
        for sym in tracked_members:
            df = _load_member(sym, as_of or "", loader)
            if df is None or str(df.index[-1])[:10] != as_of:
                continue
            c = [float(x) for x in df["close"].dropna()]
            if len(c) < 50:
                continue
            counted += 1
            above += c[-1] > sum(c[-50:]) / 50
        br = M.breadth(above, counted, len(members))
        if br is None:
            notes["breadth_50d"] = f"only {counted} of {len(members)} S&P 500 members have a bar for {as_of}; {M.BREADTH_MIN_COUNTED} needed"
    except Exception as exc:  # noqa: BLE001
        notes["breadth_50d"] = f"breadth not read ({type(exc).__name__}: {str(exc)[:80]})"

    macro = None
    try:
        from ..macro_regime import get_market_context, risk_mode_label
        macro = str(risk_mode_label(get_market_context().risk_mode)).upper().split()[0]
    except Exception as exc:  # noqa: BLE001 — a failed read is "not read", never an assumed AMBER
        notes["macro_regime"] = f"macro regime not read ({type(exc).__name__}: {str(exc)[:80]})"
    lt = M.light(spy, qqq, vix, br, macro, notes=notes)

    lists, lists_note = D.read_lists(root, token)
    names = list(D.candidates_from(lists or []))
    sector = {r["symbol"]: r.get("sector") for r in load_universe(strict=False)["symbols"]}
    funds = {s for s in names if s in sector and not sector[s]}
    closes_of = {}
    for s in names:
        c, last = ([], None) if s in funds else _closes(s, 420, adjusted=True)
        closes_of[s] = c if last == as_of else None
    desk_rows, desk_as_of = {}, None
    try:
        art = (requests.get(f"{root}/api/today-setups/{D.ARTIFACT_UNIVERSE}/latest", headers=hdr, timeout=30).json() or {}).get("artifact") or {}
        desk_as_of = art.get("bars_as_of")
        desk_rows = {r["symbol"]: r for r in art.get("rows") or []}
    except Exception:  # noqa: BLE001 — each row then says it has no desk verdict
        pass
    top = M.top10(closes_of, funds=funds, desk_rows=desk_rows, light_colour=lt["light"], lists=lists or [])
    top.update(desk_verdicts_as_of=desk_as_of, lists_note=lists_note,
               desk_note=None if desk_as_of == as_of else f"the desk verdicts are from the {desk_as_of} close, the ranking from {as_of}")
    return {"as_of_utc": datetime.now(UTC).isoformat(timespec="seconds"), "bars_as_of": as_of, "label": M.LABEL,
            "light": {**lt, "vix_source": vix_src}, "top10": top, "placed_orders": 0}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--push", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    from .push_to_api import load_credentials
    base, token = load_credentials()
    art = build(base, token)
    print(art["light"]["line"])
    for r in art["light"]["inputs"]:
        print("  ", r["input"], "|", r.get("value") or f"NOT READ: {r.get('note')}", "|", r.get("flip") or "")
    print(art["top10"]["heading"], f"({art['top10']['ranked']} ranked, {len(art['top10']['left_out'])} left out)")
    for r in art["top10"]["rows"]:
        print(f"  {r['rank']:2} {r['symbol']:6} score {r['score']:6.1f}  3m {r['ret_3m_pct']:6.1f}  6m {r['ret_6m_pct']:6.1f}  12m {r['ret_12m_pct']:6.1f}  "
              f"50d {r['vs_50d_pct']:+5.1f}  200d {r['vs_200d_pct']:+5.1f}  earnings {r['next_earnings']}{' (est)' if r['next_earnings_estimated'] else ''}  "
              f"desk {r['desk_verdict']}")
    for r in art["top10"]["fading"]:
        print(f"  {r['rank']:2} {r['symbol']:6} FADING ({r['fading_why']}): not shown for new buys")
    if a.json:
        print(json.dumps(art, indent=1, default=str))
    if not a.push:
        return 0
    if not art["bars_as_of"]:
        print("not published: no bars were read")
        return 1
    from .income_spreads import _publish
    return _publish(base, token, M.BOARD, art, "tradepro-desk-market")


if __name__ == "__main__":
    raise SystemExit(main())
