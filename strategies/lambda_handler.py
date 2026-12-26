"""AWS Lambda entry point for TradePro's light scheduled jobs.

WHY LAMBDA AND NOT THE MAC.

The MacBook was chosen for one reason — it runs the local LLM (Ollama), which
genuinely needs the hardware. Everything else scheduled on it is there by
accident of history, and it inherits the Mac's weaknesses: it must be awake
(hence `com.tradepro.stay-awake`), it sleeps, it travels, and 33 launchd jobs
now depend on a laptop being open.

Owner, 29 Aug 2026: "macbook was choosen for runnign llm", "all these light
scedhued jobs can mive to lambda", "they shd start now going to aws lambda so
not dependent on macbook".

WHY NOT THE EXISTING EC2 BOX. It auto-stops overnight (see
`project_aws_overnight_stop`), and the Indian-market job runs at 04:00 BST when
that box is asleep. Lambda has no such window.

WHICH JOBS CAN MOVE. Only those with no local dependency. Verified by import:

    index_strangle_paper   yfinance, yahoo_session, email_digest   -> YES
    index_strangle_alert   yfinance, yahoo_session, email_digest   -> YES
    post_earnings_puts     BarStore (S3 read-through)              -> YES, needs
                                                                       the bucket
    swing/momentum         BarStore + heavy pandas                 -> later
    ollama / LLM           local model                             -> NEVER

TWO WAYS IN, deliberately:
  * EventBridge, on a schedule — the daily run
  * A direct invoke carrying {"job": "..."} — the UI trigger, because the owner
    asked for it in the same breath: "just remember i need UI function t
    trigger them as I need it"

Both paths run the SAME function. A UI-triggered run and a scheduled run must
never be able to diverge, which is what happens when someone adds a second
entry point "just for the button".
"""
from __future__ import annotations

import json
import logging
import os
import traceback

log = logging.getLogger()
log.setLevel(logging.INFO)

# The run log's `machine` column. Lambda's hostname is an opaque sandbox id, so
# a row from here would be unreadable beside the Mac's; naming the function is
# what lets the Mac-vs-Lambda side-by-side be read off the log. Set at import,
# before any module can read it (the image sets it too; this covers a local
# invoke of the handler).
os.environ.setdefault("TRADEPRO_MACHINE", "lambda:tradepro-jobs")

# An image older than this means aws-lambda-jobs has stopped deploying, since it
# runs on every push touching strategies/. Generous on purpose: a quiet fortnight
# in that directory is plausible, a quiet month is not.
STALE_AFTER_DAYS = 21

# job name -> (module, argv). Nothing here may need local disk beyond /tmp.
# THE FUNDING FIGURE — FUNDING_GATES_V1 D1, closed 16 Sep 2026 by the owner.
#
# One number sets paper NAV, swing --capital-usd and strangle sizing. It is
# named here rather than typed into each job because the swing sleeve's capital
# already lives in TWO places — this table and the Mac's
# com.tradepro.paper-swing-ibkr plist — and a sleeve sized differently in two
# runners is the duplicate-definition failure this project keeps paying for.
#
# $150,000 was chosen because it is what the IBKR paper account already holds,
# which is what let D3 (paper realignment) close with no account reset. It
# clears S5 at the observed XSP monthly credit (8.8 x 1,490 = 13,112 = 8.7% of
# NAV) and correctly FAILS B1 for SPX (90,420 margin = 60% of NAV), which is
# the "XSP scale first" rule working rather than a problem.
#
# THE PLIST IS NOT IN THIS REPO. If this constant changes, change the plist in
# the same breath or the live lane and the Lambda size the same sleeve
# differently.
FUNDING_NAV_USD = 150_000

JOBS: dict[str, tuple[str, list[str]]] = {
    # --place --place-shadow: place EVERY day, including days the volatility
    # gate refused, tagged shadow=true.
    #
    # Owner, 31 Aug 2026: "the whole purpose is to see the effect of the index
    # strangle in paper trading ... i know we have rule saying enter when
    # volatality is less but lets capture execution ... as that will be key to
    # our platform".
    #
    # He is right and it costs nothing. Every published figure for this
    # strategy is Black-Scholes off a volatility index — no skew, no bid-ask,
    # no evidence anyone would be filled there. Real paper fills are the one
    # input no backtest can manufacture, and the days the gate REFUSED are the
    # ones that measure what the gate is actually worth. On paper that
    # measurement is free; skipping it throws away the only honest prices this
    # project will ever have.
    #
    # The gate is NOT weakened — it still decides `status`, and every fill is
    # tagged signal vs shadow so the two populations are never averaged
    # together.
    "index_strangle_paper": ("tradepro_strategies.cli.index_strangle_paper",
                             ["--email", "--place", "--place-shadow", "--quote"]),
    # The exit half: profit target, or the bell. Runs through the session.
    "index_strangle_close": ("tradepro_strategies.cli.index_strangle_close", []),
    "index_strangle_alert": ("tradepro_strategies.cli.index_strangle_alert", ["--email"]),
    "post_earnings_puts":   ("tradepro_strategies.cli.post_earnings_puts", ["--push"]),
    # Pre-earnings per-symbol spec engine (Phase 1, alerts only). State,
    # dedupe keys and config all live in settings-kv, so the Mac schedule and
    # this one can overlap without double-alerting — the fired-key store is
    # shared. Daily bars come from the BarStore via S3 read-through (same as
    # post_earnings_puts); intraday 15m from yfinance, labelled.
    # DID THE DESK ACTUALLY WORK TODAY? Runs after the bell and says so, in a
    # subject line that differs on a bad day. Every failure in the first week —
    # a job that never ran, a close that left four legs overnight, placements
    # 404ing for days — was found by a human querying by hand, days late.
    "index_strangle_eod":   ("tradepro_strategies.cli.index_strangle_eod", ["--email"]),

    # ── Paper sleeves, moving off the MacBook ───────────────────────────
    #
    # Owner, 6 Sep 2026: "we are not leveraging olama so i would prefer all to
    # lambda", and "ensure we do not create more regression".
    #
    # The Mac's one justification was Ollama, which has produced FIVE verdicts,
    # newest 1 August — 35 days stale — while holding 8GB resident. Meanwhile
    # 30 launchd agents depend on a laptop staying awake, two of which PLACE
    # ORDERS.
    #
    # These run here WITHOUT ib_insync: it is imported lazily and the package
    # works without it. Bars come from the shared cache, account state from the
    # IBKR Web API, and orders route through the OMS to the backend — all
    # network calls Lambda makes as well as the Mac does.
    #
    # REGISTERED IN 'manual' PLACEMENT MODE AND WITHOUT --push, DELIBERATELY.
    # The Mac agents are STILL RUNNING. If both fired in auto mode the same
    # signal would be placed TWICE. These exist to be invoked by hand and
    # compared against the Mac's output; they get no EventBridge rule and no
    # auto mode until that comparison passes and the Mac agent is unloaded.
    # Doubling a live order to save a migration step is not a trade anyone
    # chose.
    # paper_equity_dryrun — RETIRED 27 Sep 2026. See RETIRED_JOBS below.

    # ── The 21:15-22:15 evening block, off the laptop ───────────────────
    #
    # Owner, 20 Sep 2026: "mac sleeping can be sorted by moving stuff to
    # lambda ... we need to prioritize other module moving to lambda".
    #
    # WHY THIS BLOCK FIRST, and not the paper sleeves. The ordering is by what
    # a TIMEOUT COSTS, not by importance:
    #
    #   these jobs      produce data or push an artifact. Lambda's 900s kill
    #                   means "no output this cycle" — EXACTLY what a sleeping
    #                   Mac already does. Moving them is strictly better even
    #                   if one occasionally runs long.
    #   paper sleeves   PLACE ORDERS, and measured 579s/658s with a fat tail.
    #                   A kill mid-run can place one leg and die. Those stay on
    #                   the Mac until a resting broker stop exists.
    #
    # And this is the block most exposed to the laptop: fixed times between
    # 21:15 and 22:15, which is precisely when it is asleep. On 19-20 Sep the
    # probe missed ~half its runs to maintenance sleep.
    #
    # One job per iteration rather than a loop inside one job. The shell
    # scripts looped over strategies/universes; as separate jobs each gets its
    # own EventBridge rule, its own failure, and its own line in the run log —
    # a loop that dies on item 1 silently takes item 2 with it.
    "earnings_harvest": ("tradepro_strategies.cli.earnings_harvest", []),
    "live_portfolio": ("tradepro_strategies.cli.live_portfolio",
                       ["--strategy", "ichimoku_equity", "--push"]),
    # --rights PC --strangle-dte 7,21 verbatim from the Mac agent. This is the
    # capture the roll loop and straddle conversion are waiting on, so its
    # reliability is worth more than most of this list.
    "option_chain_capture": ("tradepro_strategies.cli.option_chain_capture",
                             ["--rights", "PC", "--strangle-dte", "7,21"]),

    # ── The live book, read for risk (21 Nov 2026) ──────────────────────
    #
    # Owner, 20 Nov, on a Live card 44 hours old because the laptop lid was
    # down: "this is ridiculous and that why i want these jobs in aws infra",
    # "it could be a simple lambda". It is: READ-ONLY by construction (IBKR
    # Flex, through the API's own client), a few seconds of work, and a kill
    # at the ceiling costs exactly what a sleeping Mac cost — one missing card.
    #
    # --via-api: the book comes through /api/integrations/ibkr/flex/positions,
    # the ONE central IBKR connection. This function holds no Flex credential
    # and the role grants none; the Mac's direct read existed only while the
    # API's Flex client was sending no User-Agent (fixed 20 Nov, #442).
    # NAV comes from TRADEPRO_LIVE_NAV_USD on the function, never from here —
    # an account figure is not repo material.
    "live_risk": ("tradepro_strategies.cli.live_risk", ["--push", "--email", "--via-api"]),
    # The same read WITHOUT mail, for the morning and midday refreshes (24 Nov
    # 2026, owner: "still stale screen" at 07:15 on a card from 22:50). IBKR's
    # Flex report for the prior session is ready by the UK morning; the mail
    # stays with the 22:50 run only.
    "live_risk_refresh": ("tradepro_strategies.cli.live_risk", ["--push", "--via-api"]),

    # ── The 5-minute harvest (21 Nov 2026) ──────────────────────────────
    #
    # Owner: "I still do not understand why harvest is not off mac. it should
    # be on lambda". Bars come from IBKR's Web API through the backend; the
    # store writes to S3; 214 symbols took 4.5 minutes on the Mac. Then the
    # intraday shadow record, the setups board and the market movers, so the
    # intraday screens refresh from AWS, not from a laptop lid. Schedule every
    # 10 minutes through the US session (the Mac did 30).
    # harvest_5m — RETIRED here 28 Nov 2026 (Fargate schedule); see RETIRED_JOBS.
    # Once after the close, a 7-day window heals any gap a killed cycle left.
    # harvest_5m_repair — RETIRED here 28 Nov 2026 (Fargate schedule); see RETIRED_JOBS.
    # Movers reads 400 days of closes for every harvested name — 5m37s cold on
    # the first Lambda run. Its own job so the harvest never shares its budget
    # with a reader; scheduled a few minutes after each harvest.
    "market_movers": ("tradepro_strategies.cli.market_movers", ["--push"]),

    # ── The short Mac lanes (22 Nov 2026) ───────────────────────────────
    #
    # Owner: "we are paying aws and need to leverage their infra", "unless we
    # have some llm to run we dont need [the Mac]". These three are HTTP in,
    # HTTP out, seconds each; nothing about them ever needed a laptop.
    #
    #   ibkr_health_probe  two reads of the API's IBKR status every 15 min,
    #                      one run_log row. A laptop that sleeps punches holes
    #                      in exactly the timeline this probe exists to draw.
    #   refresh_universes  Wikipedia scrape -> /api/ingest/universes, 07:30.
    #   trade_alerts       stop / target / max-hold on paper candidates, every
    #                      15 min. It CLOSES paper positions, so its dedupe
    #                      ledger moved from a file under ~/.tradepro to
    #                      settings-kv first: the Mac lane and this job share
    #                      one memory and may overlap without a second close
    #                      (and the order book itself is checked for an exit
    #                      already enqueued, ledger or no ledger).
    #
    # NOT here, and why: desk-check grades launchd lanes and the Mac checkout
    # (it moves last, rewritten, when the Mac is empty); daily-digest reads
    # the paper lanes' logs on the Mac (moves with the placers); screener-daily
    # runs 21 minutes (Fargate); bar-cache-audit walks a local parquet tree
    # (needs an S3-aware rewrite); the intraday re-source is a long job.
    "ibkr_health_probe": ("tradepro_strategies.cli.ibkr_health_probe", []),
    "refresh_universes": ("tradepro_strategies.cli.refresh_universes", ["--push"]),
    "trade_alerts": ("tradepro_strategies.cli.trade_alerts", []),
    # Options Income Engine, INCOME_PUT_SPREADS_V1 (23 Nov 2026). Live quotes
    # through the API's IBKR chain route; no orders. §8 schedule (London):
    # scan 13:45 + 16:30 on US trading days, monitor 21:15 after the close.
    "income_scan": ("tradepro_strategies.cli.income_spreads", ["scan", "--push"]),
    "income_monitor": ("tradepro_strategies.cli.income_spreads", ["monitor", "--push"]),
    # Spread candidates (5 Dec 2026): the owner's price rule over every chain
    # the nightly capture stored. Runs after the capture (22:15 UTC + ~40 min).
    "spread_candidates": ("tradepro_strategies.cli.spread_candidates", ["--push"]),
    # Floors for short puts carrying earnings (11 Dec 2026). Also run by the
    # spread_candidates job as a follow-up, so it needs no schedule of its own.
    "put_floors": ("tradepro_strategies.cli.put_floors", ["--push"]),
    # Repair scanner (11 Dec 2026): call spreads above underwater short puts.
    # Same follow-up arrangement as put_floors.
    "put_repair": ("tradepro_strategies.cli.put_repair", ["--push"]),
    # Core-building candidates (18 Dec 2026): names in an uptrend, a list.
    # Same follow-up arrangement; reads daily bars under a time budget.
    "core_candidates": ("tradepro_strategies.cli.core_candidates", ["--push"]),
    # Desk verdicts (19 Dec 2026): one BUY / WAIT / NO per candidate. Scheduled
    # by the Fargate daily harvest's follow-ups; this entry is for a manual re-run.
    "desk_verdicts": ("tradepro_strategies.cli.desk_verdicts", ["--push"]),
    # The momentum-rotation paper lane is NOT here: its first Lambda tick read
    # ~180 names' daily history from S3 one object at a time and hit the 900 s
    # ceiling (23 Nov 2026, 22:35 UTC, Status: timeout). It runs as the Fargate
    # schedule `ccit-dev-tradepro-jobs-rotation-tick` (EFS mirror, no ceiling);
    # see RETIRED_JOBS so a stray rule cannot double-tick the book.
}


def _provenance() -> dict:
    """Which commit is running, and is that plausibly current.

    THE BUG THIS EXISTS FOR (31 Aug 2026). This function had a live EventBridge
    schedule — `tradepro-post-earnings-puts`, 23:30 UTC Mon-Fri (20:45 until 26 Dec 2026), which PUSHES to
    the live desk artifact — but no CI deploy path. The image was uploaded by
    hand on 30 Aug; main then moved on twice. The scheduled job kept running
    30 Aug code, would have refused to price every weeknight, and reported that
    refusal in the STRATEGY's voice. Nothing said the deployment was stale.

    WHAT THIS DOES NOT DO, AND WHY (corrected same day). The first version
    compared this image's commit against the API's baked commit and WARNED on
    any difference. That warns permanently under normal operation: aws-build-push
    rebuilds the API only for `backend/` and `frontend/` changes, so every
    strategies-only commit legitimately leaves the two SHAs apart. Verified live
    — jobs at ebaae2d1, API at 1b125351, both correct and current.

    An alarm that fires when nothing is wrong is the cry-wolf failure this repo
    has now had to walk back three times (bar-cache tiers, the 5m harvest
    grading an unopened session, and this). So the API commit is REPORTED as
    context and never raises an alarm on its own.

    What genuinely indicates trouble, using only what the image can know:

      * UNSTAMPED    -> fail. Only a hand build produces this, which is exactly
                       what happened. Provenance is unknowable, not merely
                       different.
      * STALE BY AGE -> warn. The workflow deploys on every strategies/ push,
                       so an image that has not been rebuilt in weeks means the
                       pipeline itself stopped running. That is the condition
                       the original comparison was reaching for, expressed in a
                       way that cannot fire on a healthy day.
    """
    import datetime as _dt

    commit = (os.environ.get("JOBS_COMMIT") or "unknown").strip()
    built = (os.environ.get("JOBS_BUILD_TIME") or "unknown").strip()
    out = {"jobs_commit": commit[:12], "built": built, "api_commit": None,
           "age_days": None, "status": "ok", "detail": None}

    if commit in ("", "unknown"):
        out["status"] = "fail"
        out["detail"] = ("this image carries no JOBS_COMMIT, so it was not built by "
                         "aws-lambda-jobs — its provenance cannot be established")
        return out

    # Age, which is the only staleness signal the image can compute alone.
    if built not in ("", "unknown"):
        try:
            _b = _dt.datetime.fromisoformat(built.replace("Z", "+00:00"))
            if _b.tzinfo is None:
                _b = _b.replace(tzinfo=_dt.timezone.utc)
            age = (_dt.datetime.now(_dt.timezone.utc) - _b).days
            out["age_days"] = age
            if age > STALE_AFTER_DAYS:
                out["status"] = "warn"
                out["detail"] = (
                    f"this image was built {age} days ago ({built[:10]}). "
                    f"aws-lambda-jobs deploys on every strategies/ push, so an "
                    f"image older than {STALE_AFTER_DAYS} days means the deploy "
                    f"pipeline has stopped running")
        except Exception:  # noqa: BLE001 — an unparseable stamp is not an outage
            out["age_days"] = None

    # The API commit is CONTEXT, not a verdict. Recorded so a human comparing
    # two boards can see what each was produced against; never an alarm, because
    # the two pipelines deploy on different path filters by design.
    try:
        import requests
        base = os.environ.get("TRADEPRO_API_URL", "").rstrip("/")
        if base:
            r = requests.get(f"{base}/health/details", timeout=10)
            _j = r.json() or {}
            # NESTED under `deploy`, not at the root. Reading the root returned
            # None and the first version then reported "ok" having compared
            # nothing — a check that fails open certifies what it cannot see.
            api = ((_j.get("deploy") or {}).get("backendCommit")
                   or _j.get("gitSha") or "").strip()
            out["api_commit"] = api[:12] or None
    except (Exception, SystemExit):  # noqa: BLE001 — context must never break the job
        pass
    return out


def _report_provenance(job: str) -> dict:
    """Emit provenance to the central run log. Best-effort, never fatal."""
    prov = _provenance()
    try:
        from tradepro_strategies.run_log import log_run
        log_run(
            "lambda-jobs", "deploy", prov["status"],
            error=prov["detail"] if prov["status"] in ("warn", "fail") else None,
            summary=(f"job={job} image={prov['jobs_commit']} "
                     f"built={prov['built'][:10]} age={prov['age_days']}d "
                     f"api={prov['api_commit'] or 'unknown'}"),
        )
    except (Exception, SystemExit):  # noqa: BLE001 — logging must never fail the job
        # BOTH, and SystemExit is the one that matters. `except Exception` alone
        # took the whole Lambda down on 31 Aug 2026 — every scheduled job and
        # the 15-minute alerts — because log_run -> load_credentials() calls
        # sys.exit() when credentials are absent, and SystemExit derives from
        # BaseException, not Exception. It sailed through a guard whose own
        # docstring said "must never fail the job".
        #
        # Not BaseException: that would also swallow KeyboardInterrupt and
        # GeneratorExit, which should still propagate.
        #
        # The lesson generalises: anything in this codebase reaching
        # load_credentials can EXIT rather than raise, so a best-effort call
        # must name SystemExit explicitly or it is not best-effort.
        pass
    if prov["status"] != "ok":
        log.warning("DEPLOY PROVENANCE %s: %s", prov["status"].upper(), prov["detail"])
    return prov



#: Jobs that were scheduled and are no longer wanted, kept as an explicit
#: RETIREMENT rather than deleted.
#:
#: Deleting a job does not delete its EventBridge rule — the rule keeps firing
#: and the handler answers "unknown job", so a retirement becomes a daily
#: failure in the run log. This desk has spent the week removing exactly that
#: shape of false alarm; creating one while tidying up would be poor.
#:
#: A retired job returns ok=True and says why. When the rule is finally removed
#: this entry goes with it.
RETIRED_JOBS: dict[str, str] = {
    "harvest_5m": (
        "Moved to the Fargate schedule ccit-dev-tradepro-jobs-harvest-5m on 28 Nov 2026: "
        "the 900 s ceiling killed the run partway down a 214-name scope every session, "
        "so held names reached late in the alphabet went days without 5-minute bars "
        "(TGT: Mon 23 on Sat 28) while readiness read 'all 100 symbols covered'. A rule "
        "that still names this job returns here so two hosts never write the 5m store."),
    "harvest_5m_repair": (
        "Moved to the Fargate schedule ccit-dev-tradepro-jobs-harvest-5m-repair on 28 Nov "
        "2026, with harvest_5m (same ceiling, same store)."),
    "paper_momentum_rotation_ibkr": (
        "Moved to the Fargate schedule ccit-dev-tradepro-jobs-rotation-tick on 23 Nov 2026: "
        "on Lambda the first tick timed out at 900 s reading the bar store cold. A rule "
        "that still names this job returns here so two hosts never tick one book."),
    "preearnings_watch": (
        "The watch list (Watchlist / Pre-Earn) was removed 14 Nov 2026: hand-picked "
        "names scored by rules never backtested, on a desk that shows only what "
        "can be trusted (owner: 'Remove it'). Any schedule still firing returns here."),
    "paper_swing_dryrun": (
        "Swing closed 13 Nov 2026 (owner: 'if swing is of no use we close it for "
        "now as opposed to mislead on UI'). It held nothing and placed nothing; "
        "the strategy code remains and can be revived."),
    "paper_equity_dryrun": (
        "Ichimoku is retired on this desk and its T212 account is being handed "
        "to the momentum sleeve, which needs a book nothing else proposes into. "
        "This job pushed ichimoku_equity intents in MANUAL mode — they could "
        "only fill if a human approved them, and 12 did this week. Stopped at "
        "the source so the approval is never offered. The EventBridge rule "
        "should be removed; until it is, this returns cleanly rather than "
        "failing every schedule."),
}

def _run(job: str) -> dict:
    import importlib
    import sys
    if job in RETIRED_JOBS:
        # ok=True on purpose: the schedule fired and was handled. A retirement
        # is not a failure, and reporting it as one trains people to ignore
        # failures.
        return {"ok": True, "job": job, "retired": True,
                "reason": RETIRED_JOBS[job]}
    if job not in JOBS:
        return {"ok": False, "error": f"unknown job {job!r}",
                "known": sorted(JOBS), "retired": sorted(RETIRED_JOBS)}
    module, argv = JOBS[job]
    mod = importlib.import_module(module)
    old = sys.argv
    sys.argv = [job, *argv]
    try:
        rc = mod.main()
        return {"ok": rc == 0, "job": job, "rc": rc}
    finally:
        sys.argv = old


def spread_recheck_job(event: dict) -> dict:
    """Validate the request, then run spread_candidates.recheck. A bad request
    is an answer ({"ok": False, "error": ...}), not an exception."""
    import re
    from datetime import date as _date
    sym = str(event.get("symbol") or "").strip().upper()
    side = str(event.get("side") or "").strip().upper()[:1]
    expiry = str(event.get("expiry") or "")[:10]
    if not re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,9}", sym):
        return {"ok": False, "error": f"symbol {sym!r} is not a ticker"}
    if side not in ("P", "C"):
        return {"ok": False, "error": "side must be P or C"}
    try:
        _date.fromisoformat(expiry)
        ks, kl = float(event.get("short_strike")), float(event.get("long_strike"))
    except (TypeError, ValueError):
        return {"ok": False, "error": "expiry must be YYYY-MM-DD and both strikes numbers"}
    if ks <= 0 or kl <= 0 or ks == kl or (side == "P") != (kl < ks):
        return {"ok": False, "error": "a put spread's long strike is below its short strike; a call spread's is above"}
    from tradepro_strategies import spread_candidates as C
    from tradepro_strategies.cli.push_to_api import load_credentials
    base, token = load_credentials()
    out = C.recheck(base, token, symbol=sym, side=side, expiry=expiry, short_strike=ks, long_strike=kl)
    return {"ok": True, **out}


def handler(event, context):  # noqa: ANN001 — AWS signature
    """EventBridge passes {"job": "..."}; a UI invoke passes the same shape.

    HOME is repointed at /tmp because the package writes its ledger and
    caches under ~/.tradepro, and Lambda's filesystem is read-only apart from
    /tmp. That makes the ledger EPHEMERAL — fine for the alert, which only
    needs today's strikes, and NOT fine for the paper record, which is why that
    job pushes to the API rather than trusting local state.
    """
    os.environ.setdefault("HOME", "/tmp")
    os.makedirs("/tmp/.tradepro/research", exist_ok=True)

    # DATA jobs return a payload instead of running a CLI — the first is the
    # symbol-analysis card, promoted here from the Mac-only sidecar (the EC2
    # API could never reach a laptop on a home network; a stateless
    # request->response computation is exactly Lambda's shape).
    if (event or {}).get("job") == "symbol_analysis":
        sym = str((event or {}).get("symbol") or "").strip().upper()
        if not sym:
            return {"statusCode": 400, "body": json.dumps({"ok": False,
                    "error": "symbol required"})}
        try:
            from tradepro_strategies.core_portfolio.symbol_analysis_card import (
                build_symbol_analysis_card)
            card = build_symbol_analysis_card(
                sym, compare_row=None,
                drawdown_pct=(event or {}).get("drawdown_pct"),
                skip_long_term=bool((event or {}).get("skip_long_term")))
            out = card.to_dict()
            out["_source"] = f"lambda://symbol_analysis/{sym}"
            return {"statusCode": 200, "body": json.dumps(out, default=str)}
        except Exception as exc:  # noqa: BLE001 — a readable reason, always
            log.exception("symbol_analysis failed for %s", sym)
            return {"statusCode": 500, "body": json.dumps({"ok": False,
                    "error": f"{type(exc).__name__}: {exc}"[:300]})}

    # Re-check ONE listed spread at live prices (7 Dec 2026, owner: "a recheck
    # repricing should be available"). Read-only: a live chain read and the
    # list's own rule; the answer goes back to the caller, nothing is published.
    if (event or {}).get("job") == "spread_recheck":
        try:
            out = spread_recheck_job(event or {})
            return {"statusCode": 200 if out.get("ok", True) else 400, "body": json.dumps(out, default=str)}
        except Exception as exc:  # noqa: BLE001 — a readable reason, always
            log.exception("spread_recheck failed")
            return {"statusCode": 500, "body": json.dumps({"ok": False,
                    "error": f"{type(exc).__name__}: {exc}"[:300]})}

    job = (event or {}).get("job") or os.environ.get("TRADEPRO_JOB")
    if not job:
        return {"statusCode": 400,
                "body": json.dumps({"ok": False,
                                    "error": "no job specified",
                                    "known": sorted(JOBS),
                                    "provenance": _provenance()})}
    log.info("running job=%s", job)
    prov = _report_provenance(job)
    try:
        result = _run(job)
    except SystemExit as exc:
        # A JOB THAT EXITS MUST STILL EXPLAIN ITSELF (31 Aug 2026).
        #
        # Several CLIs call sys.exit() for an expected, well-described failure —
        # `push_to_api.load_credentials()` prints exactly which sources it
        # checked and then exits 2. Inside Lambda that terminated the runtime,
        # and the caller saw only:
        #
        #     {"errorType": "Runtime.ExitError",
        #      "errorMessage": "Error: Runtime exited with error: exit status 2"}
        #
        # with no traceback, because nothing raised. The real reason was sitting
        # in CloudWatch two lines earlier and nowhere else — not in the run log,
        # not in the invoke response, not in the UI that triggered it.
        #
        # SystemExit is not an Exception, so the handler below never saw it.
        log.error("job %s exited with status %s", job, exc.code)
        result = {"ok": False, "job": job, "rc": exc.code,
                  "error": (f"the job called sys.exit({exc.code}) — this is usually a "
                            f"missing credential or config; the CLI prints the specific "
                            f"reason to stderr immediately before exiting, see the "
                            f"CloudWatch line above this one")}
    except Exception as exc:  # noqa: BLE001 — a crash must return a READABLE reason
        log.error("job %s failed: %s\n%s", job, exc, traceback.format_exc())
        result = {"ok": False, "job": job, "error": str(exc)[:400]}
    # Provenance rides along on EVERY response, including the smoke test, so
    # "which code produced this board" is answerable without SSM or a redeploy.
    result["provenance"] = prov
    log.info("result: %s", result)
    return {"statusCode": 200 if result.get("ok") else 500,
            "body": json.dumps(result)}
