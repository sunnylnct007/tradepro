"""The nightly daily-bar chain as ONE job, for a container that is not a laptop.

    tradepro-harvest-daily              # harvest 1d, then scope, evaluation (+mail), shadow books, sector stress
    tradepro-harvest-daily --no-email   # the same chain, evaluation not mailed (a verification run)

This is `scripts/bar-cache-harvest-daily.sh` in Python, step for step, so the
job can run as an ECS Fargate scheduled task (no 900 s ceiling; the harvest
alone takes ~1 h). Owner, 22 Nov 2026: "we are paying aws and need to leverage
their infra to have our process running".

WHAT IT RUNS, IN ORDER, AND WHY THE ORDER

    1. tradepro-bar-cache-harvest --resolution 1d    the golden store, trailing
       10-day window (latest sessions + any small gap). A FAILURE HERE STOPS
       THE CHAIN: everything below reads the bars this step writes, and a
       verdict computed on yesterday's bars and published as tonight's is the
       settled-row-shown-as-current bug in a new coat.
    2. tradepro-harvest-scope --push                 what was harvested (Data screen)
    3. tradepro-daily-evaluation --push --email      the nightly mail
    4. tradepro-shadow-books --push                  the forward records
    5. tradepro-sector-stress --push                 the events windows

Steps 2-5 each run even if an earlier one failed, and each failure is NAMED in
the exit line; the job exits non-zero if any step did. The Mac script logged
"WARNING ... see $LOG" into a file nobody opened; here the failure is the
task's exit code and its last line, which is what CloudWatch and the run log
show.

ONE WRITER. The store has one writer (11 Nov ruling), and this is it for daily
bars. It must not run on the Mac and here on the same night: the Mac plist
`com.tradepro.bar-cache-harvest-daily` is unloaded the evening the Fargate
schedule is enabled, not run alongside.
"""
from __future__ import annotations

import logging
import os
import sys
import time
from datetime import date, timedelta

log = logging.getLogger("tradepro.harvest_daily")

#: Trailing calendar days the harvest refreshes — verbatim from the Mac script.
WINDOW_DAYS = 10

#: ``SYMBOLS`` is replaced with the comma-joined harvested scope — harvest-scope
#: requires ``--symbols`` (first Fargate run, 22 Nov 2026, exited 2 without it).
SYMBOLS = "<symbols>"

FOLLOW_UPS = (
    ("tradepro-harvest-scope", "tradepro_strategies.cli.harvest_scope", ["--symbols", SYMBOLS, "--push"]),
    # The sector-washout paper feed (19 Dec 2026): before the evaluation, whose
    # mail carries its line. It rebuilds the S&P member bars file it reads.
    ("tradepro-sector-washout", "tradepro_strategies.cli.sector_washout", ["--push"]),
    # The swing playbook's nightly log (19 Dec 2026): the paper order lanes buy
    # and sell from it at the next open, so it too runs before the evaluation.
    ("tradepro-swing-playbook", "tradepro_strategies.cli.swing_playbook", ["--push"]),
    ("tradepro-daily-evaluation", "tradepro_strategies.cli.daily_evaluation", ["--push", "--email"]),
    ("tradepro-shadow-books", "tradepro_strategies.cli.shadow_books", ["--push"]),
    ("tradepro-sector-stress", "tradepro_strategies.cli.sector_stress", ["--push"]),
    # Every harvested name scored for the trade-fit panel + the sector-leaders
    # list (29 Nov 2026) — here because it needs the warm disk and no 900 s cap.
    ("tradepro-trade-fit-scan", "tradepro_strategies.cli.trade_fit_scan", ["--push"]),
    # Desk verdicts (19 Dec 2026): one BUY / WAIT / NO per candidate. Here, not
    # behind the Lambda candidate lists: that chain already uses 739 of its
    # 900 s (18 Dec run). It reads the latest published core-candidates list
    # and says on the artifact which close that list is from.
    ("tradepro-desk-verdicts", "tradepro_strategies.cli.desk_verdicts", ["--push", "--budget-seconds", "1200"]),
    # Can the desk be used tonight (24 Dec 2026)? After the verdicts it reads. Mails only when a check is red.
    ("tradepro-desk-decisions", "tradepro_strategies.cli.desk_decisions", ["--push"]),
    # The desk's market light and the watchlist momentum top 10 (21 Dec 2026).
    # After the desk verdicts (each top-10 row shows tonight's verdict) and after
    # the sector-washout job (it brings the S&P members' bars to the session,
    # which the light's breadth reading needs). Display only.
    ("tradepro-desk-market", "tradepro_strategies.cli.desk_market", ["--push"]),
    # Names not yet in the one price convention (raw close + dividend factor)
    # are rewritten a few a night and recorded (9 Dec 2026): 93 of 220 were
    # never converted and nothing converted a new harvest member. Before the
    # snapshot, so the snapshot carries the result.
    ("tradepro-bar-cache-reconvention", "tradepro_strategies.cli.bar_cache_reconvention",
     ["--pending", "--symbols", SYMBOLS]),
    # A false one-day move where two price sources join (19 Dec 2026): a stale
    # copy of XLU moved 2.8% in a session that never traded that way, and a
    # "fund fell 5% in 10 days" rule would fire on it. After the rewrite above,
    # so tonight's conversions are checked too. Fails loudly; changes nothing.
    ("tradepro-bar-cache-seam-check", "tradepro_strategies.cli.bar_cache_seam_check", ["--symbols", SYMBOLS]),
    # Overseas semis, their indices, FX, index futures and CBOE VIX futures
    # settlements as two files beside the store (19 Dec 2026), for the
    # pre-market context line and the early-warning and Asia-lead studies.
    ("tradepro-harvest-overseas", "tradepro_strategies.cli.harvest_overseas", []),
    # One file of every harvested name's daily history (9 Dec 2026). Readers
    # without the store on disk — the MCP server's backtests — load this
    # instead of ~32,000 monthly partitions. Last, so a failure here costs
    # nothing above it.
    ("tradepro-panel-snapshot", "tradepro_strategies.cli.panel_snapshot", ["--symbols", SYMBOLS]),
)


def scope() -> list[str]:
    """What the daily harvest refreshes: the ONE definition, `universe.harvest_symbols`,
    plus the symbols the owner asked trade fit to score (settings-kv
    trade_fit.extra_symbols) — a name you want read must have current bars."""
    from ..universe import _instrument_ok, harvest_symbols
    syms = list(harvest_symbols())
    try:
        from .push_to_api import load_credentials
        from ..trade_fit_run import _kv, extra_symbols
        base, tok = load_credentials()
        for x in extra_symbols(_kv(base, tok, "trade_fit")) if base else []:
            if x not in syms and _instrument_ok(x)[0]:
                syms.append(x)
        for x in sorted(held_us_symbols(base, tok)) if base else []:
            if x not in syms and _instrument_ok(x)[0]:
                syms.append(x)
    except Exception:  # noqa: BLE001 — the harvest never fails on the extras
        pass
    return syms


def held_us_symbols(base: str, token: str) -> set[str]:
    """US shares the IBKR paper account holds. A held name must keep its daily
    bars whatever list it is on: WST left the harvest list on 17 Nov 2026 while
    the paper account still held 8 shares, its daily bars stopped that day, and
    the lane that owned it refused (rightly) to judge an exit on closes six
    weeks old. So nothing was managing it until 29 Dec. Dollar lines only: the
    London funds are read by the overseas step, and asking for their tickers
    here would fetch a different instrument. Scope only, not a position decision."""
    import requests
    out: set[str] = set()
    try:
        # fresh-exempt: scope only, not a position decision
        p = requests.get(f"{base.rstrip('/')}/api/integrations/ibkr/positions",
                         headers={"Authorization": f"Bearer {token}"} if token else {}, timeout=20).json()
        for r in p.get("positions") or []:
            s = str(r.get("ticker") or "").upper()
            if (s and not r.get("isOption") and str(r.get("assetClass") or "STK").upper() == "STK"
                    and str(r.get("currency") or "").upper() == "USD" and float(r.get("quantity") or 0) != 0):
                out.add(s)
    except Exception as exc:  # noqa: BLE001
        print(f"harvest_daily: paper positions unreadable ({str(exc)[:80]}); held names not added tonight", flush=True)
    return out


def harvest_argv(symbols: list[str], today: date | None = None, *, api_base: str | None = None,
                 window_days: int = WINDOW_DAYS) -> list[str]:
    today = today or date.today()
    argv = ["--resolution", "1d", "--asset", "us_etf", "--allow-partial", "--verbose",
            "--from", (today - timedelta(days=window_days)).isoformat(), "--to", today.isoformat(),
            "--symbols", ",".join(symbols)]
    if api_base:
        argv += ["--api-base", api_base]
    return argv


def follow_ups(*, email: bool, symbols: list[str] = ()) -> list[tuple[str, str, list[str]]]:
    out = []
    joined = ",".join(symbols)
    for name, module, args in FOLLOW_UPS:
        args = [joined if a == SYMBOLS else a for a in args if email or a != "--email"]
        out.append((name, module, args))
    return out


def step_minutes(took: dict[str, int], n: int = 3) -> str:
    """The n slowest steps as 'name 41 min, name 12 min'."""
    top = sorted(took.items(), key=lambda kv: -kv[1])[:n]
    return ", ".join(f"{k.removeprefix('tradepro-')} {v // 60} min" for k, v in top) or "none"


def _log_step(name: str, rc: int, seconds: int) -> None:
    """One run-log row per nightly step (owner, 22 Dec 2026: "we shd have status
    of proces"). Before this the run log held one row for the whole chain, so a
    failed or slow step was only in the task's own output."""
    try:
        from ..run_log import log_run
        log_run("harvest-daily", name.removeprefix("tradepro-"), "fail" if rc else "ok",
                error=(f"exited {rc}" if rc else None), summary=f"took {seconds // 60} min {seconds % 60} s")
    except Exception:  # noqa: BLE001 — the log is extra; the chain goes on
        pass


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--no-email", action="store_true",
                    help="run the evaluation without mailing it (a verification run beside the Mac)")
    ap.add_argument("--window-days", type=int, default=WINDOW_DAYS)
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    from .harvest_5m import _run_cli
    from .push_to_api import load_credentials
    base, _token = load_credentials()
    base = base.rstrip("/")

    syms = scope()
    if not syms:
        # Fail LOUD and stop. Harvesting nothing while reporting success is how
        # a lane goes quietly dark (the Mac script's words).
        print("harvest_daily: FATAL — harvest_symbols() returned nothing (universe file "
              "missing, or the store is gone)", file=sys.stderr)
        return 2
    log.info("daily 1d harvest: %d symbols, %d-day window, machine=%s",
             len(syms), a.window_days, os.environ.get("TRADEPRO_MACHINE") or "host")
    rc = _run_cli("tradepro-bar-cache-harvest", "tradepro_strategies.cli.bar_cache_harvest",
                  harvest_argv(syms, api_base=base, window_days=a.window_days))
    if rc:
        print(f"harvest_daily: FATAL — harvest exited {rc}; nothing below it ran "
              f"(a verdict on stale bars must not be published as tonight's)", file=sys.stderr)
        return rc
    results, took = {}, {}
    for name, module, args in follow_ups(email=not a.no_email, symbols=syms):
        t0 = time.monotonic()
        results[name] = _run_cli(name, module, args)
        took[name] = int(time.monotonic() - t0)
        _log_step(name, results[name], took[name])
    bad = {k: v for k, v in results.items() if v}
    print(f"harvest_daily: {len(syms)} symbols harvested · "
          + (f"FAILED steps {bad}" if bad else "all steps ok"))
    # ON THE RECORD, not only in the task log. Shadow books crashed on 17 and
    # 18 Dec 2026 and the only trace was this process's stdout: the order lane
    # that reads its record bought nothing and nobody was told why.
    try:
        from ..run_log import log_run
        log_run("harvest-daily", "follow-ups", "fail" if bad else "ok",
                summary=(f"FAILED: {', '.join(sorted(bad))}" if bad else f"all {len(results)} steps ok")
                + f" · {sum(took.values()) // 60} min; slowest {step_minutes(took)}")
    except Exception:  # noqa: BLE001 — the log is extra; the exit code still says it
        pass
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
