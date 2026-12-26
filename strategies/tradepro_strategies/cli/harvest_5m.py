"""The 5-minute harvest as ONE job, for the Lambda (21 Nov 2026).

Owner: "I still do not understand why harvest is not off mac. it should be on
lambda". It can be: the 5m bars come from IBKR's Web API through the central
backend (provider `ibkr_web`), the store writes to S3, and the Mac lane's last
run did 214 symbols in 4.5 minutes against Lambda's 900s ceiling. Nothing here
needs a laptop.

What the Mac's bar-cache-harvest.sh did for `--resolution 5m`, reproduced in
Python so there is one definition and no shell to drift:

  scope    harvest_symbols() ∪ candidates on the swing/momentum/preearnings
           boards ∪ the IBKR paper book (TRADEPRO_HARVEST_SCOPE=candidates)
  window   today + the prior session during the day; 7 days once after the
           close (see WINDOW_DAYS / REPAIR_WINDOW_DAYS)
  then     the intraday shadow record and the intraday setups board, each
           --push, each guarded — a failure is NAMED and does not hide the
           other. Market movers is a separate job (see FOLLOW_UPS).

Nothing here places an order. Both this and the Mac lane may run for a day
or two: they write the same bars to the same store, and the later writer
wins with the same data.
"""
from __future__ import annotations

import logging
import os
import sys
from datetime import date, timedelta

log = logging.getLogger("tradepro.harvest_5m")

#: Session runs fetch TODAY plus the prior session (the gap and the previous
#: close need it; the 20-session norms come from the store). Owner, 21 Nov
#: 2026: "if we're running every 10 minutes we have already completed the
#: backfill, so we don't need to rerun 7 days — only the latest". One post-close
#: run uses REPAIR_WINDOW_DAYS so a gap left by a killed cycle is still healed.
WINDOW_DAYS = 2
REPAIR_WINDOW_DAYS = 7

#: TIME LIMITS (2 Dec 2026). The session lane starts every 10 minutes; a run
#: must stop STARTING symbols well before the next one begins, or runs stack.
#: On 30 Nov they did: rate-limit back-offs stretched each run to hours, ~30
#: ran at once, the account's Fargate vCPU limit filled, and AWS refused the
#: 21:30 daily harvest a slot — the daily bar store missed a whole session.
#: Held names go first (see scope), so a run cut short still covers the book;
#: the limit is reported as 'partial', never as ok.
SESSION_MAX_SECONDS = 420
REPAIR_MAX_SECONDS = 1800
BOARDS = ("swing", "momentum", "preearnings")


def candidate_symbols(base: str, token: str) -> set[str]:
    """Names on the candidate boards and in the paper book — the Mac lane's
    SCOPE=candidates, verbatim in intent. Unreadable boards contribute nothing
    and are logged; they never abort the harvest."""
    import requests
    H = {"Authorization": f"Bearer {token}"} if token else {}
    out: set[str] = set()
    for lane in BOARDS:
        try:
            d = requests.get(f"{base}/api/today-setups/{lane}/latest", headers=H, timeout=20).json()
            for r in ((d.get("artifact") or {}).get("candidates_v2") or []):
                s = str(r.get("symbol") or "").upper()
                if s:
                    out.add(s)
        except Exception as exc:  # noqa: BLE001
            log.warning("%s board unreadable (%s) — not in scope this run", lane, str(exc)[:80])
    out |= held_symbols(base, token)
    return out


def held_symbols(base: str, token: str) -> set[str]:
    """The paper book's names. Harvested FIRST: on Lambda the lane was killed at
    900 s partway down an alphabetical list, so TGT's 5-minute bars ended on
    Monday while the screen on Saturday 28 Nov 2026 said "not in yet". A run
    that cannot finish must at least cover what we hold."""
    import requests
    H = {"Authorization": f"Bearer {token}"} if token else {}
    out: set[str] = set()
    try:
        # This read only widens the HARVEST SCOPE (which names get 5m bars); it
        # informs no trading or reconciliation decision, and a fresh IBKR call
        # every 10 minutes would spend the session's request budget on a list
        # that changes once a day.
        # fresh-exempt: scope only, not a position decision
        p = requests.get(f"{base}/api/integrations/ibkr/positions", headers=H, timeout=20).json()
        for r in (p.get("positions") or []):
            if not r.get("isOption"):
                s = str(r.get("ticker") or "").upper()
                if s:
                    out.add(s)
    except Exception as exc:  # noqa: BLE001
        log.warning("IBKR positions unreadable (%s) — held names not in scope this run", str(exc)[:80])
    return out


def scope(base: str, token: str, store_dir=None) -> list[str]:
    from ..universe import daily_only_symbols, harvest_symbols
    flagged = set(harvest_symbols(store_dir))
    if not flagged:
        raise RuntimeError("harvest_symbols() returned nothing — refusing to harvest an empty scope")
    # Names switched on for daily bars only stay out of this job (26 Dec 2026);
    # a held name or a candidate is still added below.
    flagged -= daily_only_symbols()
    cands = candidate_symbols(base, token)
    held = held_symbols(base, token)
    rest = (flagged | cands) - held
    # HELD FIRST, then everything else alphabetically. The union is unchanged;
    # only the order is, so a run cut short still covers the book.
    syms = sorted(held) + sorted(rest)
    log.info("scope: %d held first, then %d candidate ∪ harvest-flagged = %d symbols for 5m",
             len(held), len(rest), len(syms))
    return syms


def max_seconds_for(window_days: int) -> int:
    return REPAIR_MAX_SECONDS if window_days > WINDOW_DAYS else SESSION_MAX_SECONDS


#: ONE NAME MUST NOT COST THE RUN (24 Dec 2026). The harvester's retries were
#: set for a background run with no deadline: 3 attempts a name, each asking 3
#: slices with 5 s + 10 s waits. On 24 Dec IBKR answered "Chart data
#: unavailable" for one held London fund all session; it is read early (held
#: names go first) and took 5 min 30 s of every 7-minute run, so each run
#: reached about 50 of 247 names. The other names took 1.75 s each, 1 s of it
#: the pause between names, which alone put 247 names past 420 s. In the
#: session lane a name is asked once with one short wait, and the pause is
#: 0.25 s: the API's own request limit (5 a second, all jobs) does the pacing.
#: The post-close repair run keeps the generous settings. Each value only
#: fills in when the environment has not set it.
SESSION_ENV = {"TRADEPRO_HARVEST_RETRIES": "1",
               "TRADEPRO_IBKR_WARMUP_BACKOFF": "5",
               "TRADEPRO_HARVEST_PACE_S": "0.25"}


def session_env(window_days: int) -> dict[str, str]:
    return dict(SESSION_ENV) if window_days <= WINDOW_DAYS else {}


def harvest_argv(symbols: list[str], today: date | None = None, window_days: int = WINDOW_DAYS) -> list[str]:
    today = today or date.today()
    return ["--resolution", "5m", "--asset", "us_etf", "--allow-partial", "--verbose",
            "--from", str(today - timedelta(days=window_days)), "--to", str(today),
            "--max-seconds", str(max_seconds_for(window_days)),
            "--symbols", ",".join(symbols)]


def _run_cli(name: str, module: str, argv: list[str]) -> int:
    """Run one CLI in-process with its own argv; a crash is NAMED and returned
    as rc 1 so the remaining steps still run."""
    import importlib
    mod = importlib.import_module(module)
    old = sys.argv
    sys.argv = [name, *argv]
    try:
        rc = int(mod.main() or 0)
    except SystemExit as exc:
        rc = int(exc.code or 0) if isinstance(exc.code, int) else 1
    except Exception as exc:  # noqa: BLE001
        log.error("%s FAILED: %s: %s", name, type(exc).__name__, str(exc)[:200])
        rc = 1
    finally:
        sys.argv = old
    log.info("%s rc=%s", name, rc)
    return rc


#: Market movers is NOT here (21 Nov 2026). The first Lambda run harvested 214
#: symbols in 4m20s and then spent 5m37s in movers reading 400 days of closes
#: for every name from a cold S3 — a slow READER sharing the harvest's 900s
#: budget. Owner: "we need to ensure lambda runs for symbols that do not get
#: completed in 15 mins cycle". Movers runs as its own job (JOBS["market_movers"])
#: on its own schedule, so nothing after the harvest can ever cost it a symbol.
FOLLOW_UPS = (("tradepro-intraday-shadow", "tradepro_strategies.cli.intraday_shadow", ["--push"]),
              ("tradepro-intraday-setups", "tradepro_strategies.cli.intraday_setups", ["--push"]))


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--window-days", type=int, default=WINDOW_DAYS,
                    help=f"calendar days to fetch (default {WINDOW_DAYS}; the post-close repair passes {REPAIR_WINDOW_DAYS})")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    from .push_to_api import load_credentials
    base, token = load_credentials()
    base = base.rstrip("/")
    syms = scope(base, token)
    log.info("window: %d day(s)", a.window_days)
    for k, v in session_env(a.window_days).items():
        os.environ.setdefault(k, v)
    rc = _run_cli("tradepro-bar-cache-harvest", "tradepro_strategies.cli.bar_cache_harvest",
                  harvest_argv(syms, window_days=a.window_days))
    results = {"harvest": rc}
    for name, module, args in FOLLOW_UPS:
        results[name] = _run_cli(name, module, args)
    bad = {k: v for k, v in results.items() if v}
    print(f"harvest_5m: {len(syms)} symbols · " + (f"FAILED steps {bad}" if bad else "all steps ok"))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
