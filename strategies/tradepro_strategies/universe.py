"""THE tradeable universe — a definition, not a directory listing.

This file exists because for months every screen and every backtest decided
what to trade by listing `~/.tradepro/bar_cache/`. The harvester's output WAS
the universe. That is how copper futures (HG=F) and a European index (^STOXX)
came to be published as buyable rows with entry prices and stops, and how the
momentum backtest came to be measured over instruments the screen can no
longer emit.

The patch shipped on 22 Aug — `_tradeable()`, excluding symbols containing
"=", "^", "." or ending "-USD" — is string matching, not a definition. It
would still admit a $0.40 shell company with 900 shares a day traded. This
replaces it.

MEMBERSHIP IS EARNED, on evidence, against criteria written down here. Owner's
rule, 22 Aug: *"we only do this for stocks that are solid and not penny
stocks."* That is encoded below as price and liquidity floors rather than left
as a sentiment.

Every screen reads `load_universe()`. Nothing lists a directory. A symbol that
is not in the universe cannot be published, and the reason it was excluded is
recorded rather than discarded — an absent name should always be explicable.
"""
from __future__ import annotations

import json
import os
import logging
import re
from pathlib import Path

_log = logging.getLogger("tradepro.universe")

# ── criteria ──────────────────────────────────────────────────────────────
# Each is a number a person can argue with, which is the point.

MIN_PRICE = 5.00
"""Below $5 is the conventional penny-stock line, and it is also where
percentage stops stop meaning anything: a $0.80 stock ticking one cent is a
1.25% move, so an -8% stop is six ticks of noise."""

MIN_DOLLAR_VOLUME = 10_000_000
"""Median daily dollar volume. Liquidity is what makes a limit order a real
plan rather than a wish — at $10M/day a few thousand shares is invisible.
Median, not mean, so one earnings-day spike cannot buy membership."""

MIN_SESSIONS = 500
"""~2 years. Below this the per-symbol history in a drill-down is too thin to
say anything, and the analog/backtest work has nothing to stand on."""

MAX_POISON_RATIO = 6.0
"""Historical max vs recent median, used only as a first-pass hint.

NOT sufficient on its own. BILL genuinely traded $256.90 in February 2022 on
1.3M shares and fell to $40 — a real 84% drawdown, and a ratio test calls that
corruption. Meanwhile the actual corruption is not always extreme in price.
See PHANTOM_* below for the test that decides."""

MAX_PHANTOM_BARS = 4

ZERO_VOL_JUMP = 0.20
"""A zero-volume bar whose close moved more than this is CORRUPT, not thin.

20% is far above any real gap a genuinely untraded session could imply, and
far below the 18x WBD printed on 6 Oct 2026. Chosen to separate corruption
from growth: the obvious alternative — a price-ratio ceiling — rejects MU,
LITE, WDC and VICR, which simply went up a lot on real volume."""

PHANTOM_WINDOW = 500
"""How far back the phantom check looks — about two years.

A wrong-contract series shows up in the bars we would actually trade; an ETF's
first illiquid months do not. Counting the whole history conflates them and
throws away good symbols for having been young once."""
"""A PHANTOM bar is an unchanged close on ZERO volume. Count them; more than
a handful means the series is not this instrument.

Chosen by MEASURING candidate tests against symbols whose truth was
established by inspection, rather than by reasoning about what ought to work:

    MTUM 31 · QUAL 34 · USMV 26 · VLUE 15   <- verified wrong-contract
    STX 1 · AMD 1 · everything else 0        <- verified fine

Complete separation, which no price-based test achieved. Two earlier attempts
failed and are recorded so they are not retried:

  * max/recent-median ratio — flags BILL, which really did fall from $256.90
    to $40 on 1.3M shares, and VIXY, whose decay is what a VIX futures ETF
    does. Both are facts about the world, not data faults.
  * "far from the price level AND thin volume" — flags MU, because a stock
    that rose 10x has old bars that are legitimately both cheaper and
    quieter. It quarantined a clean series on the strength of having grown.

The tell is that nobody traded it: a real collapse happens on HEAVY volume,
while a mis-mapped contract sits unchanged because no ticks arrive for it."""

MIN_RECENT_COVERAGE = 0.90
"""Fraction of the last 60 expected sessions actually present. A name the
harvester is quietly failing on must not sit on a screen looking current."""

log = logging.getLogger("tradepro.universe")

_UNIVERSE_PATH = Path(__file__).resolve().parents[1] / "universe" / "tradeable.json"


def universe_path() -> Path:
    return Path(os.environ.get("TRADEPRO_UNIVERSE_PATH", _UNIVERSE_PATH))


def _instrument_ok(sym: str) -> tuple[bool, str | None]:
    """Instrument-type exclusions. Kept from the 22 Aug patch because they are
    still correct — they are simply no longer the whole story."""
    if not sym:
        return False, "empty symbol"
    if "." in sym:
        return False, "foreign listing — no IBKR entitlement and the ticker is unmapped"
    if "=" in sym:
        return False, "futures contract — different mechanics entirely"
    if sym.startswith("^"):
        return False, "index — not directly tradeable"
    if sym.endswith("-USD"):
        return False, "crypto pair"
    return True, None


def load_universe(*, strict: bool = True) -> dict:
    """Load the committed universe. Fails LOUDLY if absent when strict.

    Deliberately no fallback to a directory listing. A missing universe file
    must stop a screen, not silently restore the behaviour this module exists
    to end.
    """
    p = universe_path()
    if not p.exists():
        if strict:
            raise FileNotFoundError(
                f"no universe at {p}. Screens must not fall back to listing the bar "
                f"cache — that is exactly how futures and indices became candidates. "
                f"Build it: python -m tradepro_strategies.cli.build_universe")
        return {"symbols": [], "excluded": [], "as_of": None}
    return json.loads(p.read_text())


def universe_symbols(*, harvested_only: bool = True, **kw) -> list[str]:
    """Names the desk is live on.

    `harvested_only` IS THE DEFAULT, and that is the point. A name whose bars
    are not refreshed goes stale within a session, and a screen that ranks a
    stale name against fresh ones is not comparing like with like — it is
    quietly presenting yesterday as today. The 9 Nov cut exists precisely
    because every screen was doing that; letting the screens keep reading the
    un-harvested tail would have left the symptom in place while fixing the
    cause.

    Pass harvested_only=False for the FULL tracked list — the settings screen
    needs it to show what can be turned on, and tooling that reasons about
    membership rather than freshness wants it too.
    """
    rows = load_universe(**kw)["symbols"]
    if harvested_only:
        rows = apply_harvest_overrides(rows, harvest_overrides())
        # `.get(..., True)` so a universe file written before the flag existed
        # keeps every name rather than silently harvesting nothing. An absent
        # flag means "nobody has chosen yet", never "off".
        rows = [r for r in rows if r.get("harvest", True)]
    return [r["symbol"] for r in rows]


def daily_only_symbols() -> set[str]:
    """Harvested names that get DAILY bars only (`harvest_daily_only` in
    tradeable.json). The 5-minute job leaves them out unless a name is held or
    is a candidate that day: a screen that reads daily closes does not need
    every one of its names in a job that must finish inside ten minutes."""
    try:
        rows = load_universe(strict=False)["symbols"]
    except Exception:  # noqa: BLE001
        return set()
    return {str(r["symbol"]).upper() for r in rows if r.get("harvest_daily_only")}


# ── THE OWNER'S TOGGLES ──────────────────────────────────────────────────────
#
# Owner, 9 Nov 2026: "may be we can have screen that shows all symbols and we
# select which ones to harvest and use ... i can later change that if needed"
# and then "need to be a UI screen".
#
# The seed flag lives in tradeable.json, which a running API cannot write. The
# UI therefore writes OVERRIDES — the existing universe_overrides table, through
# the existing /universes page — under the universe name "harvest", and the
# loaders apply them here over the seed. INCLUDE = on, EXCLUDE = off. One
# mechanism that already existed, not a second one.
#
# FAIL-SAFE IS THE SEED, AND IT IS LOGGED. If the API cannot be reached the
# lane harvests the committed 84 rather than nothing; a toggle made an hour ago
# would be missed for one run, which is recoverable, while an empty harvest is
# not. The warning names the consequence so it is never read as "all clear".
HARVEST_UNIVERSE_NAME = "harvest"
_OVERRIDES_CACHE: "dict[str, bool] | None" = None
_OVERRIDES_LOADED = False


def apply_harvest_overrides(rows: list[dict], overrides: "dict[str, bool] | None") -> list[dict]:
    """Pure: return rows with `harvest` replaced wherever an override exists."""
    if not overrides:
        return rows
    out = []
    for r in rows:
        o = overrides.get(str(r.get("symbol", "")).upper())
        out.append({**r, "harvest": o} if o is not None else r)
    return out


def harvest_overrides() -> "dict[str, bool] | None":
    """ticker -> on/off from GET /api/universes/harvest, or None if unreachable.

    Cached per process: a harvest run calls universe_symbols() more than once
    and must see one consistent answer. Skipped entirely when no API is
    configured (tests, offline tooling) — that is not a failure to report.
    """
    global _OVERRIDES_CACHE, _OVERRIDES_LOADED
    if _OVERRIDES_LOADED:
        return _OVERRIDES_CACHE
    _OVERRIDES_LOADED = True
    if os.environ.get("TRADEPRO_UNIVERSE_OVERRIDES", "").lower() in ("off", "0", "false"):
        return None
    try:
        from .cli.push_to_api import load_credentials
        base, token = load_credentials()
    except Exception:  # noqa: BLE001
        return None
    if not base:
        return None
    try:
        import requests
        r = requests.get(f"{base.rstrip('/')}/api/universes/{HARVEST_UNIVERSE_NAME}",
                         headers={"Authorization": f"Bearer {token}"} if token else {},
                         timeout=(5, 20))
        if r.status_code == 404:
            # Not ingested yet — nothing to apply, and nothing wrong.
            _OVERRIDES_CACHE = {}
            return _OVERRIDES_CACHE
        r.raise_for_status()
        out: dict[str, bool] = {}
        for row in (r.json().get("symbols") or []):
            act = (row.get("overrideAction") or "").upper()
            if act in ("INCLUDE", "EXCLUDE"):
                out[str(row.get("ticker") or "").upper()] = act == "INCLUDE"
        _OVERRIDES_CACHE = out
        return out
    except Exception as exc:  # noqa: BLE001
        log.warning(
            "harvest overrides UNREACHABLE (%s) — harvesting the committed seed "
            "only. Any toggle made on the Universe screen since the last run is "
            "NOT applied this run.", exc)
        return None


# Resolution folder names as the bar store writes them: 1d, 1m, 5m, 15m, 1h.
# The one thing a symbol directory always contains and an asset-class directory
# never does.
_RESOLUTION_DIR = re.compile(r"\d+[a-zA-Z]")


def screened_names() -> tuple[list[str], str]:
    """The names the credit-spread candidate list judges, and a note saying
    which sources were read. Needs the API (settings-kv); every source is
    fail-soft and a source that was not read says NOT READ in the note."""
    try:
        from .spread_candidates import universe as _u
        return _u()
    except Exception as exc:  # noqa: BLE001 — the harvest must still run on the committed universe
        return [], f"NOT READ ({str(exc)[:80]})"


def harvest_symbols(store_dir: "str | os.PathLike | None" = None) -> list[str]:
    """What the daily harvest should REFRESH — the one definition of it.

    Harvesting is not screening, and the two want different sets. A screen must
    only ever consider the committed universe (`universe_symbols`), which is why
    `load_universe` refuses to fall back to a directory listing. A harvest also
    wants to keep refreshing names that have recently DROPPED out of the
    universe, so their history stays current if they qualify again — re-seeding
    years of bars is expensive, and a name near the liquidity floor crosses it in
    both directions.

    So: the union of the committed universe and whatever the store already
    holds, put through the same `_instrument_ok` filter as everything else.

    Why this exists at all. `scripts/bar-cache-harvest-daily.sh` derived its list
    by `ls`-ing the cache directory and re-implementing the exclusions in grep.
    Two consequences:

    1. **A new universe member was never harvested.** No directory yet, so `ls`
       could not see it, so it got no daily bars — silently, until somebody
       noticed and ran a separate seed step. The script's own comment conceded
       this ("adding new symbols is a separate seed step").
    2. **The two filters had already drifted.** The shell pattern
       `^[A-Z0-9.-]+$` admits a `-USD` crypto pair; `_instrument_ok` rejects it.
       Nobody would notice until a crypto directory appeared in the us_etf tree.

    The directory listing also once produced a phantom `US_ETF` "symbol" from a
    mis-nested folder and marked 37 consecutive daily harvests FAILED while every
    real symbol was fine. Anything that is not a plausible ticker is dropped here
    rather than handed to a provider to 404 on.
    """
    # HARD BOUND on how far the store may widen the job. The union exists to
    # keep recently-dropped names fresh, which is worth a handful of extra
    # symbols and nothing like a multiple.
    #
    # 2026-08-25: a broad seed on 24 Aug took the us_etf tree from 250
    # directories to 991, and because this function unions universe with store,
    # the nightly harvest went from 250 symbols to 955 without anyone choosing
    # that. It ran for an hour, served 113 of its first 114 symbols from
    # yfinance rather than IBKR, and died. A lane whose scope is set by whatever
    # happens to be on disk is not a lane anyone controls.
    #
    # Over the bound: harvest the UNIVERSE ONLY and say so. The universe is the
    # definition of what we trade; everything else is nice-to-have and must not
    # be able to take the lane down.
    max_extra = int(os.environ.get("TRADEPRO_HARVEST_MAX_EXTRA", "60"))

    out: dict[str, None] = {}          # ordered set

    # HARVEST ONLY WHAT IS FLAGGED ON. Owner, 9 Nov 2026: "i had said before I
    # dnt need to arvest all symbols" — he had, more than once, and the cost of
    # not acting was measured: the universe went to 956 on 21 Sep and the
    # nightly job went from 18 minutes to 12-61 hours, finishing after the next
    # open every day. A flag rather than a deletion, at his instruction, so the
    # set is his to change from the UI without re-seeding years of bars.
    for sym in universe_symbols(strict=False):
        ok, _ = _instrument_ok(sym)
        if ok:
            out.setdefault(sym.upper(), None)

    # A SCREEN'S UNIVERSE MUST BE HARVESTED (15 Nov 2026). The options screen
    # reads WHEEL_SLEEVE; 26 of its 100 names (CRWD, AMAT, LRCX, KLAC, ...) had
    # their harvest switch off, so their bars were days old and the screen
    # priced puts off stale spots or could not screen them at all. Union it
    # here, the one definition of the harvest, rather than flipping 26 flags by
    # hand and waiting for the two lists to drift apart again.
    for sym in WHEEL_SLEEVE:
        ok, _ = _instrument_ok(sym)
        if ok:
            out.setdefault(sym.upper(), None)

    # THE SPREAD LIST'S NAMES (6 Dec 2026) — the same fault a third time. The
    # credit-spread candidate list judges the income seed, the sector leaders
    # and the owner's extra symbols (settings-kv). Five of those were in no
    # harvested list; three had daily bars that stopped on 9 Nov, and one was
    # listed as a call candidate measured from that four-week-old close. The
    # screen's own universe function is asked, so the two cannot drift.
    names, note = screened_names()
    if "NOT READ" in note:
        import sys
        print(f"harvest_symbols: spread-list names incomplete — {note}", file=sys.stderr)
    for sym in names:
        ok, _ = _instrument_ok(sym)
        if ok:
            out.setdefault(sym.upper(), None)

    # THE DESK VERDICT LISTS (19 Dec 2026) — the same fault, headed off this
    # time. The owner's candidate lists are held in settings-kv and judged
    # nightly; 13 of their 58 names had the harvest switch off on the day they
    # were stored, and a name without current bars can only answer CANNOT TELL.
    try:
        from .desk_verdict import stored_names
        dv, dv_note = stored_names()
    except Exception as exc:  # noqa: BLE001 — the harvest must still run on the committed universe
        dv, dv_note = [], f"NOT READ ({str(exc)[:80]})"
    if "NOT READ" in dv_note:
        import sys
        print(f"harvest_symbols: desk verdict lists incomplete — {dv_note}", file=sys.stderr)
    for sym in dv:
        ok, _ = _instrument_ok(sym)
        if ok:
            out.setdefault(sym.upper(), None)

    # MARKET AND SECTOR GAUGES (16 Nov 2026). Owner, on a tech sell-off with
    # AMD still in the rotation: "can u also harvest SMH and monitor that".
    # The rotation board shows these beside the holdings; they are watched,
    # never traded by the engine.
    for sym in MARKET_GAUGES:
        out.setdefault(sym, None)

    # EVERY BENCHMARK THE DESK COMPARES AGAINST (29 Nov 2026). The trade-fit
    # panel, the chart header and the stress test compare a name with its
    # sector ETF; IGV — the software benchmark and a segment hedge — was never
    # harvested, so every software read compared against nothing. The sector
    # ETFs named in the one symbol→ETF map, plus the market proxies, are
    # harvested whatever their flag says (≈20 ETFs, no single stocks).
    for sym in sorted(_sector_benchmarks() | set(BENCHMARK_EXTRAS)):
        ok, _ = _instrument_ok(sym)
        if ok:
            out.setdefault(sym.upper(), None)

    _store_extra: list[str] = []
    if store_dir is not None:
        p = Path(store_dir)
        if p.is_dir():
            for child in sorted(p.iterdir()):
                if not child.is_dir():
                    continue
                sym = child.name.strip()
                # A directory name is not a ticker just because it is a
                # directory. Reject the asset-class folder appearing inside
                # itself, and anything not ticker-shaped.
                if sym.upper() == p.name.upper():
                    continue
                if not re.fullmatch(r"[A-Za-z0-9.\-^=]+", sym):
                    continue
                # A SYMBOL DIRECTORY HOLDS RESOLUTIONS. An ASSET-CLASS
                # directory holds symbols. Checked structurally because the
                # names alone cannot be told apart: pointed at the bar_cache
                # ROOT, this returned CRYPTO and EVENTS as tickers — they are
                # sibling asset-class folders of us_etf, and both are plain
                # uppercase words that pass every shape test.
                #
                # index_us and uk_equity escaped only because the character
                # class above happens to reject the underscore. That is luck,
                # not a rule, and it is the same shape as the phantom US_ETF
                # that once marked 37 consecutive harvests FAILED.
                kids = list(child.iterdir())
                subdirs = [c for c in kids if c.is_dir()]
                if any(_RESOLUTION_DIR.fullmatch(c.name) for c in subdirs):
                    pass                       # 1d/1m/5m -> a SYMBOL
                elif subdirs:
                    continue                   # holds SYMBOLS -> an asset class
                elif any(c.is_file() for c in kids):
                    continue                   # loose files -> a data folder
                # else: EMPTY. Ambiguous, so keep it. A freshly seeded symbol
                # and one whose local partitions were pruned to S3 both look
                # like this, and dropping them would quietly shrink the harvest
                # -- the exact silent narrowing this function exists to prevent.
                # The first version of this check rejected them; three existing
                # tests caught it, which is why the whole suite gets run.
                ok, _ = _instrument_ok(sym)
                if ok:
                    _store_extra.append(sym.upper())

    universe_only = sorted(out)
    extra = [s for s in _store_extra if s not in out]
    if len(extra) > max_extra:
        _log.warning(
            "harvest scope: store holds %d symbols beyond the %d-name universe "
            "(limit %d) — harvesting the UNIVERSE ONLY. Something seeded the "
            "store without widening the universe; raise TRADEPRO_HARVEST_MAX_EXTRA "
            "deliberately if the wider set really is wanted.",
            len(extra), len(universe_only), max_extra)
        return universe_only
    for s in extra:
        out.setdefault(s, None)
    return sorted(out)


def exclusion_reason(symbol: str) -> str | None:
    """Why is this name not on the screen? Always answerable."""
    u = load_universe(strict=False)
    for r in u.get("excluded", []):
        if r["symbol"] == symbol.upper():
            return r["reason"]
    return None


# The step change that makes a volume RATIO meaningless. A 20x jump between
# one half of a 20-session window and the other is not a busy fortnight; it is
# a units change. Real volume surges are large but they do not move a 10-day
# median by two orders of magnitude.
VOLUME_UNIT_STEP = 20.0


def volume_ratio(volumes, i, window=20):
    """Entry-bar volume against its own recent average — or None, with a reason.

    ONE implementation, imported by both screens. The ratio itself is trivial;
    what is not trivial is knowing when NOT to publish it.

    A ratio is immune to a uniform units error — multiply every bar by 100 and
    it cancels. It is NOT immune to a units error that starts partway through
    the window, and that is exactly what we have. IBKR reports 100-share lots,
    the conversion was applied at two points in one pipeline, and the resulting
    x100 inflation is patchy by month and by source vintage (data lane,
    6c22ebd). The 2026-08 partition is inflated; 2026-07 is not.

    Right now the window sits mostly inside the inflated month, so the ratio
    reads 0.95-1.41 — plausible, and wrong by about 17%. The damage arrives
    the other way round: the first CORRECT bar landing in a window that still
    holds inflated ones reads 0.011, and renders on the momentum screen as a
    99% volume collapse on every symbol at once.

    So: detect the discontinuity and return None. A field that says nothing is
    worth more than a field that says something false with two decimal places,
    and this one is labelled CONTEXT — nothing trades on it, so there is no
    cost to withholding it and a real cost to publishing a fiction.

    Returns (ratio, reason). reason is None when the ratio is trustworthy.
    """
    if not volumes or i < window or i >= len(volumes):
        return None, "not enough history"
    w = [x for x in volumes[i - window + 1:i + 1] if x is not None]
    if len(w) < window or sum(w) <= 0:
        return None, "no volume recorded"

    # Find the STEP, do not assume where it is. Comparing the median of the
    # first half against the second half is the obvious test and it fails on
    # the real case: the units change on 2026-08-03, only four of the twenty
    # bars precede it, and both half-medians land on the inflated side. So
    # locate the largest adjacent jump, split the window there, and compare
    # the two sides. A units change persists; a busy day does not.
    def _med(xs):
        xs = sorted(xs)
        return xs[len(xs) // 2]

    cut, jump = 0, 1.0
    for k in range(1, len(w)):
        a, b = w[k - 1], w[k]
        if a > 0 and b > 0:
            r = max(a / b, b / a)
            if r > jump:
                cut, jump = k, r
    if jump >= VOLUME_UNIT_STEP and cut >= 3 and len(w) - cut >= 3:
        lo, hi = _med(w[:cut]), _med(w[cut:])
        if lo > 0 and hi > 0:
            step = max(hi / lo, lo / hi)
            if step >= VOLUME_UNIT_STEP:
                return None, (
                    f"volume units change {step:.0f}x inside the {window}-session "
                    "window — the stored series is not on one scale, so a ratio "
                    "over it would be arithmetic on two different units"
                )
    avg = sum(w) / window
    return (round(w[-1] / avg, 2), None) if avg > 0 else (None, "no volume recorded")


def poison_check(closes, volumes=None):
    """Is this series really this instrument? Returns (ok, phantom_bar_count).

    ONE implementation, imported by both screens and the universe builder.
    It previously existed as three near-copies, which is how the screens and
    the universe could disagree about whether a symbol was clean.

    See MAX_PHANTOM_BARS for the measurements behind the test and for the two
    earlier approaches that failed.
    """
    import statistics as _st
    if not closes:
        return True, 0
    if volumes and len(volumes) == len(closes):
        # COUNT PHANTOMS IN THE TRADING-RELEVANT WINDOW ONLY.
        #
        # The check was calibrated on wrong-contract splices, where the phantom
        # bars were RECENT — MTUM sat at 6,000 through June 2026. Applied to
        # deep history it produces false positives: when the data lane
        # backfilled USMV to 2011 and VLUE to 2013 overnight, both were
        # quarantined on phantoms dated 2011-12 and 2013-15 respectively —
        # which is when those ETFs had just launched and genuinely did not
        # trade some days. That is real history, not corruption, and dropping
        # a symbol for it is the cry-wolf failure this project has made before.
        #
        # A mis-mapped contract shows up in the bars we would actually trade.
        # Early illiquidity does not. So only the recent window counts, and
        # older ones are returned as information rather than a verdict.
        recent = closes[-PHANTOM_WINDOW:]
        recent_v = volumes[-PHANTOM_WINDOW:]
        # Two kinds of zero-volume bar, and the original check only saw one.
        #
        # REPEATED: vol=0 and the close is unchanged. A handful is tolerable
        # (a young ETF genuinely did not trade some days), hence the budget.
        #
        # JUMPED: vol=0 and the close MOVED hard. There is no benign reading —
        # nothing traded, so nothing can have repriced it. WBD, 6 Oct 2026:
        #
        #     2026-10-05  c=  30.95  vol=93,241,676
        #     2026-10-06  c= 559.50  vol=0          <- an 18x move on no trades
        #
        # The old test required an UNCHANGED close, so it scored that bar as
        # clean and the series passed on one phantom against a budget of four.
        # The replay then reported +$50,742 of fictional profit.
        #
        # A single jumped bar is disqualifying; there is no honest version of
        # it. The price RATIO is deliberately NOT used here: measured across
        # the live universe it rejects MU (6.3x), LITE (6.9x), WDC and VICR —
        # real stocks that really did multiply. Corruption is identified by
        # "no volume yet the price moved", not by "the price moved a lot".
        repeated = jumped = 0
        for i in range(1, len(recent)):
            if recent_v[i] != 0:
                continue
            prev = recent[i - 1]
            if recent[i] == prev:
                repeated += 1
            elif prev > 0 and abs(recent[i] / prev - 1) > ZERO_VOL_JUMP:
                jumped += 1
        # The second element stays a NUMERIC phantom count: callers and tests
        # treat it as one ("assert n > 4"), and returning a string here broke
        # the wrong-contract test immediately. Jumped bars are counted as
        # phantoms too, so a splice still reports its full size.
        if jumped:
            return False, repeated + jumped
        return repeated <= MAX_PHANTOM_BARS, repeated
    recent = closes[-120:] or closes
    med = _st.median(recent)
    if med <= 0:
        return False, 999
    ratio = round(max(closes) / med, 1)
    return ratio <= MAX_POISON_RATIO, ratio


# ── THE WHEEL SLEEVE (moved here 1 Sep 2026) ────────────────────────────────
#
# Owner: "its good to subclassify but we shd have unirkm list".
#
# This list lived inside cli/options_screen.py, which made it a FOURTH
# definition of "what we screen" alongside the committed 244, the DB-backed
# /api/universes/{name}, and a hardcoded 30 in ScreenerEndpoints. A screen
# running on a different list from its neighbours is how "0 of 30" and "21 of
# 82" looked like a strategy disagreement when it was a universe disagreement.
#
# It lives in the module that owns what we trade, is imported by both the screen
# and the universe builder, and is COPIED NOWHERE. Sub-classification (tags) is
# fine; a second list is not.
#
# STILL A HAND LIST, and that is the next thing to fix — it should be derived
# from optionable + liquidity + per-position affordability. Deriving it today
# would silently change which names get screened on a live trading surface, so
# that is a separate reviewable step, not a side effect of consolidation.
#: DERIVED, NOT TYPED — switched 22 Oct 2026.
#:
#: This was 82 hand-typed symbols, and the comment above has asked for this
#: change for weeks. Measured before the switch:
#:
#:     tradeable universe (harvested, bars kept, costs paid)   956
#:     screened for options                                     82
#:     harvested but NEVER looked at                           874
#:
#: The board saw 8.6% of the names we already pay to harvest. The owner noticed
#: because MDB — "best put option i have see is mongo db" — was absent. It was
#: not blocked, not illiquid, not refused. It had never been typed in.
#:
#: `tradepro-wheel-universe` now scans all 956 against the SAME `is_ownable`
#: the router uses — price floor, market-cap floor, currency check — and writes
#: the result to wheel_sleeve.json, which is committed. 642 qualify. Every
#: future change to who gets screened arrives as a reviewable diff with the
#: measurement beside it, rather than as someone remembering to edit a tuple.
#:
#: TWO NAMES LEFT THE BOARD in the switch, both correctly and both checked
#: against the book first (only SLV was held, and it stays):
#:   F     $11.90  — under the $20 price floor
#:   APLD  $6.3bn  — under the $10bn size floor, AND on record as a risk the
#:                   owner ACCEPTED. The gate cannot know that. If APLD belongs
#:                   on the board it is a named exception the owner adds, not
#:                   something quietly re-encoded here.
#:
#: FAILS LOUDLY IF THE FILE IS MISSING. A silent fallback to a stale hand list
#: is how a screen ends up describing the past — which is the whole fault being
#: fixed. No file, no sleeve, and the caller finds out immediately.
def _load_wheel_sleeve() -> tuple[str, ...]:
    import json as _json
    p = Path(__file__).resolve().parents[1] / "universe" / "wheel_sleeve.json"
    if not p.exists():
        raise FileNotFoundError(
            f"{p} is missing — the option sleeve is DERIVED, not typed. "
            f"Run `tradepro-wheel-universe --write` and commit the result. "
            f"Refusing to fall back to a hand list that would silently screen "
            f"the wrong names.")
    syms = _json.loads(p.read_text())["symbols"]
    if not syms:
        raise ValueError(f"{p} contains no symbols — refusing an empty sleeve")
    return tuple(syms)


WHEEL_SLEEVE: tuple[str, ...] = _load_wheel_sleeve()

#: Market and sector ETFs the desk watches (harvested daily; shown on the
#: rotation board). SMH = semiconductors, added 16 Nov 2026 at the owner's
#: request after a tech sell-off.
MARKET_GAUGES: tuple[str, ...] = ("SPY", "QQQ", "SMH")
#: Benchmarks outside the sector map that the desk still reads (daily pack's
#: market proxies; the segment hedge ETFs).
#: 9 Dec 2026: DBC (commodities), IEF and LQD (bonds), VNQ (property) — the
#: asset classes a fund-only rotation test needs beside TLT and GLD.
#: 9 Dec 2026 (later): BIL and SHY (cash and short Treasuries — the "cash"
#: leg of any defensive rule, which was being scored at 0%), TIP (inflation-
#: linked bonds), UUP (dollar) and VIXY (VIX futures). UUP and VIXY sat in the
#: store unharvested since 9 Nov 2026: a month-old series that read as current.
BENCHMARK_EXTRAS: tuple[str, ...] = ("SPY", "QQQ", "IWM", "SMH", "SOXX", "IGV", "DBC", "IEF", "LQD", "VNQ",
                                     "BIL", "SHY", "TIP", "UUP", "VIXY")


def _sector_benchmarks() -> set[str]:
    """Every sector ETF named in the one symbol→ETF map (sector_rs)."""
    try:
        from .sector_rs import SECTOR_ETF, SYMBOL_SECTOR_ETF
        return set(SECTOR_ETF.values()) | set(SYMBOL_SECTOR_ETF.values())
    except Exception:  # noqa: BLE001 — the map is optional for the harvest
        return set()


def universe_by_tag(tag: str, *, strict: bool = False) -> list[str]:
    """Symbols carrying `tag` — the ONE way to ask for a sleeve.

    Owner, 1 Sep 2026: "its good to subclassify but we shd have unirkm list".
    Tags are sub-classification OVER the single committed universe, never a
    second list. `build_universe` derives them (large_50 by median dollar
    volume, high_beta from beta_tier, wheel from WHEEL_SLEEVE) and writes them
    into tradeable.json.

    Returns [] rather than raising when the universe predates tags, so a caller
    can fall back to its own list during the migration and say so — a silently
    empty sleeve would be the screen-evaluates-nobody failure again.
    """
    rows = load_universe(strict=strict).get("symbols") or []
    return [r["symbol"] for r in rows
            if tag in (r.get("tags") or []) and r.get("symbol")]


def universe_tags() -> dict[str, int]:
    """Every tag in the committed universe and how many symbols carry it."""
    from collections import Counter
    c: Counter = Counter()
    for r in (load_universe(strict=False).get("symbols") or []):
        for t in (r.get("tags") or []):
            c[t] += 1
    return dict(sorted(c.items()))
