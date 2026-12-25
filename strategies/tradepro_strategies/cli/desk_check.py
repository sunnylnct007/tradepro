"""Is the desk actually working today? One verdict per lane, loud on failure.

    uv run tradepro-desk-check              # print + mail if anything is wrong
    uv run tradepro-desk-check --always-mail   # what the 21:45 job runs
    uv run tradepro-desk-check --quiet      # exit code only, for cron

WHY THIS EXISTS. Owner, 19 Sep 2026: *"how come we are having continuus
issues"*. The honest answer was that he WAS the monitoring — every defect this
fortnight surfaced because he asked a precise question, not because anything
reported it. A sample of what was running unnoticed on the day this was
written:

  · the option-chain capture had been hard-failing for two days with
    `unrecognized arguments: --strangle-dte`, exit status 2, logged every run
  · the wheel board was 49 hours old and its prices had drifted far enough
    that a reviewer mistook the drift for a broken delta gate
  · the swing strategy had opened 12 positions and closed NONE, ever, because
    the exit path could not run
  · 136 symbols of option chain were fetched and discarded in a single run,
    each printing a ✓

Every one of those was visible in data the desk already had. Nothing looked.

THE ONE RULE HERE: a check may only report OK when it has POSITIVE evidence.
Anything it could not establish is UNKNOWN and reads as a problem, never as
silence. That is the opposite of how the rest of this system failed — with
success markers printed over work that never happened — and it is why this
file refuses to be clever about missing data. See
[[feedback_no_false_positives]] and [[feedback_never_infer_from_an_absence]].
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
import json
import logging
import os
import pathlib
import plistlib
import subprocess
from dataclasses import dataclass, field

log = logging.getLogger("tradepro.desk_check")

OK, WARN, BROKEN, UNKNOWN = "OK", "WARN", "BROKEN", "UNKNOWN"
# Sort order for display and for choosing the mail subject: worst first.
RANK = {BROKEN: 0, UNKNOWN: 1, WARN: 2, OK: 3}

# Artifacts the desk publishes, and how old each may be before it is a
# problem. Hours, not "sessions": a board that has not refreshed since
# Wednesday is stale on Friday whatever the calendar says.
BOARDS = {
    "wheel": ("Wheel (put selling)", 30),
    "momentum_rotation": ("Momentum rotation (core engine)", 6),
    "relative-drop-orders": ("Relative drop (paper orders)", 6),
    "swing-playbook-orders": ("Swing playbook, fast lane (paper orders)", 6),
    "swing-playbook-trend-orders": ("Swing playbook, trend lane (paper orders)", 6),
    "desk-verdict-orders": ("Desk verdicts (paper orders)", 6),
    # London hours (08:05-16:50): its last run is about 5 New York lane hours
    # before the New York lanes stop, hence the wider limit.
    "four-asset-core": ("Four-asset core (paper holding)", 8),
}

# Boards whose lane runs on WEEKDAYS only (3 Dec 2026: the rotation tick runs
# 09:00–16:45 New York, Mon–Fri, for cost). Their age counts only the hours the
# lane was due to run. Counting all weekday hours read Friday's last run as
# "11h old — DO NOT TRADE" at 08:53 on a Monday (7 Dec 2026), hours before the
# lane's first tick of the week: a board cannot be late for a run not yet due.
WEEKDAY_ONLY_BOARDS = {"momentum_rotation", "relative-drop-orders", "swing-playbook-orders", "swing-playbook-trend-orders",
                       "desk-verdict-orders", "four-asset-core"}
LANE_WINDOW_NY = ((9, 0), (16, 45))

# When a board's lane was added. A board that has never been published is not
# a fault until its lane has had a run window: on Saturday 19 Dec 2026 three
# lanes added that day read "could not be read (HTTP 404)" two days before
# their first tick. Once the lane's window has passed with nothing published,
# the same 404 is BROKEN.
BOARD_ADDED_UTC = {
    "swing-playbook-orders": "2026-12-19T12:00:00Z",
    "swing-playbook-trend-orders": "2026-12-19T12:00:00Z",
    "desk-verdict-orders": "2026-12-19T12:00:00Z",
    "four-asset-core": "2026-12-20T18:00:00Z",
}


def _never_published(label: str, human: str, max_h: float, now=None) -> "Check | None":
    """The row for a board that answers 404, when we know when its lane was added."""
    added = BOARD_ADDED_UTC.get(label)
    if not added:
        return None
    due = _lane_hours_since(added, now=now) if now is not None else _lane_hours_since(added)
    day = dt.datetime.fromisoformat(added.replace("Z", "+00:00"))
    if due is not None and due <= max_h:
        return Check(f"Board · {human}", OK,
                     f"nothing published yet — lane added {day:%d %b}, its first run is the next weekday open")
    return Check(f"Board · {human}", BROKEN,
                 f"never published — lane added {day:%d %b} and {due:.0f}h of its weekday run window have passed",
                 "the order tick for this lane is not running")


def _lane_hours_since(iso: str | None, now=None) -> float | None:
    """Hours of the lane's own run window (weekdays, New York) since `iso`."""
    import datetime as _dt
    from zoneinfo import ZoneInfo
    if not iso:
        return None
    try:
        t = _dt.datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=_dt.timezone.utc)
    now = now or _dt.datetime.now(_dt.timezone.utc)
    ny = ZoneInfo("America/New_York")
    (oh, om), (ch, cm) = LANE_WINDOW_NY
    hours, day = 0.0, t.astimezone(ny).date()
    while day <= now.astimezone(ny).date():
        if day.weekday() < 5:
            start = _dt.datetime(day.year, day.month, day.day, oh, om, tzinfo=ny)
            end = _dt.datetime(day.year, day.month, day.day, ch, cm, tzinfo=ny)
            lo, hi = max(start, t), min(end, now)
            if hi > lo:
                hours += (hi - lo).total_seconds() / 3600
        day += _dt.timedelta(days=1)
    return hours


# Live strategies whose execution we can verify against the OMS.
LIVE_STRATEGIES = ("momentum_rotation_ibkr", "momentum_pullback_ibkr", "relative_drop_ibkr",
                   "swing_playbook_ibkr", "swing_playbook_trend_ibkr", "desk_verdict_ibkr")

# Below these, an execution lane is losing most of its orders and must not
# read as healthy. Set from the measured split on 19 Sep: the lanes that work
# reach the broker on ~100% of orders (T212 71/71, IG 82/83) while the broken
# one managed 9 of 48 — there is no ambiguous middle to tune against.
MIN_REACH_RATE = 0.60
MIN_EXIT_RATE = 0.50

# HOW FAR BACK AN EXECUTION RATE MAY LOOK.
#
# 24 Sep 2026. This check read /api/oms/orders?limit=500 with NO time bound and
# divided over the lot, so it reported "190 orders · 76 reached the broker" —
# 40% — and WARNed. Windowed by day, the same data reads:
#
#     19 Sep   34 orders    0 reached ( 0%)     <- the outage, since fixed
#     21 Sep   45 orders   35 reached (78%)
#     22 Sep   48 orders   26 reached (54%)
#     23 Sep    6 orders    3 reached (50%)
#
# The 40% was mostly a fault that had ALREADY BEEN FIXED, averaged in forever.
# A rate over an unbounded window cannot distinguish "broken now" from "was
# broken once", so it can never go green again however well the desk behaves —
# and a warning that cannot clear is one a reader learns to skip.
EXEC_WINDOW_DAYS = 7

# Past this, a strategy is not failing — it is not trading.
# ichimoku_equity_ibkr showed WARN at 19% off orders whose last one was 20 Aug,
# five weeks dead. Reporting that as an execution failure is a false alarm about
# a strategy that has nothing to execute.
DORMANT_AFTER_DAYS = 10

# launchd jobs that must exit 0. `launchctl list` reports the LAST exit
# status, which is how the --strangle-dte breakage sat unnoticed: status 2,
# every run, for two days.
# DELIBERATELY hand-maintained: this list is the ASSERTION of what should be
# running, so a job that disappears is caught rather than silently forgiven.
# Deriving it from launchctl would make removals invisible, which is the one
# thing it exists to detect. Reviewed 20 Sep, when a lane rename removed
# preearnings-watch and today-setups-push — the check flagged both as
# "not scheduled at all" the same evening, which is exactly its job.
SCHEDULED_JOBS = (
    # com.tradepro.option-chain-capture left the Mac on 22 Dec 2026 (owner: "no
    # duplicate"): the evening capture is the Fargate schedule
    # ccit-dev-tradepro-jobs-option-chain-capture; the plist is unloaded and deleted.
    # com.tradepro.bar-cache-harvest-daily — moved to the Fargate schedule
    # ccit-dev-tradepro-jobs-harvest-daily on 25 Nov 2026 (plist moved aside).
    # trade-alerts and live-risk left the Mac on 23 Nov 2026 (Lambda rules
    # tradepro-trade-alerts / tradepro-live-risk; plists unloaded after a
    # same-day compare). Grading an unloaded plist would be a false red.
    # The rotation tick (com.tradepro.paper-momentum-rotation-ibkr) left too,
    # 24 Nov 2026 07:01 UTC: Fargate schedule ccit-dev-tradepro-jobs-rotation-tick.
    "com.tradepro.paper-momentum-ibkr",
    "com.tradepro.screener-daily",
    "com.tradepro.mac-deploy-sync",
    "com.tradepro.paper-momentum-rotation-weekly-t212",
    # The live card (com.tradepro.live-risk) was here 18–23 Nov 2026; it now
    # runs on Lambda at 22:50 UTC and its freshness is read from the artifact.
    # This check watches itself. A dead checker is the worst failure mode in
    # this file, because it is indistinguishable from a healthy desk unless
    # something says otherwise. Between this line and --always-mail in the
    # plist, silence at 21:45 on a weekday is unambiguous: the check did not
    # run, and that IS the alarm.
    "com.tradepro.desk-check",
)

# Named so check_jobs can tell its OWN exit code apart from a job's. Exit 1
# from this process means "ran, found problems" — the contract with cron —
# and must never be read as the checker being broken.
SELF_JOB = "com.tradepro.desk-check"


# Worst first in the published payload, so the banner can take checks[0] as the
# headline without re-deriving severity in TypeScript.
_SEVERITY_ORDER = {BROKEN: 0, UNKNOWN: 1, WARN: 2, OK: 3}


@dataclass
class Check:
    """One verdict. `detail` must carry the NUMBER that justifies it.

    Owner's standing rule: a warning that does not state its number is not a
    warning, it is a mood ([[feedback_a_warning_must_state_the_number]]).
    """

    lane: str
    status: str
    detail: str
    fix: str = ""

    @property
    def bad(self) -> bool:
        return self.status in (BROKEN, UNKNOWN)


def _hours_since(iso: str | None) -> float | None:
    """Age in MARKET hours — weekend time does not count (27 Sep 2026).

    A board whose producer runs on weekdays holds FRIDAY's signal all weekend.
    There is no newer data for it to have. Counting calendar hours made every
    Sunday read:

        [FAIL] Board · Watch / pre-earnings: 42h old (limit 30h)
        [FAIL] Board · Wheel (put selling):  32h old (limit 30h)

    …and the desk reported BROKEN — do not trade — for boards that were
    working exactly as designed. A check that cries wolf every weekend is a
    check people learn to skip on Monday, which is the day it matters.

    The frontend already counts this way and says why: "a signal published at
    Friday's close is not stale on Sunday". This is that rule, applied to the
    check that actually gates the banner.

    Saturday and Sunday contribute ZERO. A genuinely stale board still fails:
    Friday's close to Monday lunchtime is only a few market hours, but a board
    that missed Monday's own run crosses the limit on Monday evening as it
    should.
    """
    if not iso:
        return None
    try:
        t = dt.datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=dt.UTC)
    except (ValueError, TypeError):
        return None

    now = dt.datetime.now(dt.UTC)
    if t >= now:
        return 0.0

    total = 0.0
    cur = t
    while cur < now:
        # Walk to the next midnight, or to `now`, whichever comes first.
        nxt = min(now, (cur + dt.timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0))
        if cur.weekday() < 5:                      # Mon-Fri only
            total += (nxt - cur).total_seconds() / 3600
        cur = nxt
    return total


def _get(base: str, token: str | None, path: str, timeout: int = 30):
    import requests
    r = requests.get(f"{base.rstrip('/')}{path}",
                     headers={"Authorization": f"Bearer {token}"} if token else {},
                     timeout=timeout)
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}")
    return r.json()


# ── the checks ────────────────────────────────────────────────────────────
def check_golden_store(base: str, token: str | None, now_utc=None) -> list[Check]:
    """Is the ONE bar store current, as the desk itself reads it?

    Replaces the "idle machinery" check, which watched the API bar harvester —
    retired 12 Nov 2026 with the Postgres bar table (docs/DATA_ARCHITECTURE.md
    step 4). Asks the live candles endpoint (the read path every screen uses)
    for SPY's daily series and compares the newest bar with the last SETTLED
    session from the store's own calendar, so a holiday is never a warning.
    """
    import datetime as _dt
    now = now_utc or _dt.datetime.now(_dt.timezone.utc)
    frm = (now - _dt.timedelta(days=14)).strftime("%Y-%m-%d")
    to = (now + _dt.timedelta(days=1)).strftime("%Y-%m-%d")
    try:
        s = _get(base, token, f"/api/marketdata/candles?symbol=SPY&interval=1d&from={frm}&to={to}",
                 timeout=60)
    except Exception as exc:  # noqa: BLE001
        return [Check("Golden store", UNKNOWN,
                      f"could not read candles ({str(exc)[:60]})",
                      "the API may be down — check /health")]
    if not isinstance(s, dict):
        return [Check("Golden store", UNKNOWN, "candles reply was not an object")]
    where = s.get("location") or "?"
    if s.get("provider") != "bar_cache":
        return [Check("Golden store", WARN,
                      f"candles are served by '{s.get('provider')}', not the golden store",
                      "Providers__Default should be bar_cache (docker-compose.aws.yaml)")]
    newest = s.get("newestBar")
    if s.get("note") or not newest:
        return [Check("Golden store", BROKEN,
                      f"no SPY daily bars from {where}: {(s.get('note') or 'empty series')[:90]}",
                      "the API cannot read the store — check the EC2 role and the bucket")]
    from tradepro_strategies.bar_cache.asset_classes import UsEtfPlugin
    today = now.date()
    sessions = [d for d in UsEtfPlugin().expected_session_dates(today - _dt.timedelta(days=14), today)
                if d < today]
    expected = max(sessions) if sessions else None
    got = _dt.date.fromisoformat(str(newest)[:10])
    srcs = s.get("sources") or {}
    tail = f"newest SPY daily bar {got} (expected ≥ {expected}) · {where} · sources {srcs}"
    if expected and got < expected:
        return [Check("Golden store", WARN, tail,
                      "the daily harvest did not land the last settled session — see bar-cache-harvest-daily")]
    return [Check("Golden store", OK, tail)]


def check_code_version() -> list[Check]:
    """Is the Mac running the code that is on main?

    The lanes and every scheduled job execute from /Users/skumar/tradepro-deploy,
    synced by mac-deploy-sync every 600s. A MERGE DOES NOT UPDATE A LANE, and
    nothing has ever reported the gap — on 2 Oct a fix sat merged-but-not-running
    until it was noticed by hand. Jobs were checked for their exit code and never
    for which code produced it.
    """
    import subprocess
    try:
        local = subprocess.run(
            ["git", "-C", "/Users/skumar/tradepro-deploy", "rev-parse", "HEAD"],
            capture_output=True, text=True, timeout=20).stdout.strip()[:8]
        remote = subprocess.run(
            ["git", "-C", "/Users/skumar/tradepro-deploy", "ls-remote", "origin", "main"],
            capture_output=True, text=True, timeout=45).stdout.split()[0][:8]
    except Exception as exc:  # noqa: BLE001
        return [Check("Code version", UNKNOWN,
                      f"could not compare the deploy checkout to main ({str(exc)[:60]})",
                      "unverified code version — a lane may be running anything")]
    if not local or not remote:
        return [Check("Code version", UNKNOWN, "empty SHA from the deploy checkout")]
    # A checkout at the right SHA can still run different code: an edit made
    # in place would be live in every lane and on no branch (owner, 13 Nov:
    # "ensure we do not end up with code running locally with diff versions").
    try:
        dirty = [ln for ln in subprocess.run(
            ["git", "-C", "/Users/skumar/tradepro-deploy", "status", "--porcelain",
             "--untracked-files=no"], capture_output=True, text=True,
            timeout=20).stdout.splitlines() if ln.strip()]
    except Exception:  # noqa: BLE001
        dirty = []
    if dirty:
        return [Check("Code version", BROKEN,
                      f"the deploy checkout has {len(dirty)} uncommitted edit(s) "
                      f"({', '.join(d[3:] for d in dirty[:3])}) — the lanes run code "
                      "that is on no branch",
                      "git -C ~/tradepro-deploy diff; commit it via a PR, then "
                      "git -C ~/tradepro-deploy checkout -- .")]
    if local == remote:
        return [Check("Code version", OK, f"Mac lanes run {local} — same as origin/main")]
    return [Check("Code version", WARN,
                  f"Mac deploy checkout is {local} but origin/main is {remote} — "
                  "the lanes and jobs are running code that is NOT on main",
                  "launchctl start com.tradepro.mac-deploy-sync (runs every 600s anyway)")]


def check_deployed_api(base: str) -> list[Check]:
    """Was the API on AWS built from the code on main?

    The API reports the commit it was built from. A different SHA is NOT drift
    by itself: since 25 Nov 2026 the API image is rebuilt only when backend/,
    the compose file or the Caddyfile change, so any other merge leaves the
    API on an older commit with identical API code. Drift is when THOSE paths
    differ. The frontend ships as its own image and bakes no commit, so it is
    not graded here; it used to be in this diff, which read a frontend-only
    deploy as "the site runs code that is not on main".
    """
    import subprocess

    import requests
    try:
        dep = (requests.get(f"{base.rstrip('/')}/health/details", timeout=15).json()
               .get("deploy") or {})
        built = str(dep.get("backendCommit") or "")[:12]
    except Exception as exc:  # noqa: BLE001
        return [Check("Deployed API", UNKNOWN, f"could not read /health/details ({str(exc)[:60]})")]
    if not built:
        return [Check("Deployed API", UNKNOWN, "the API reports no build commit")]
    repo = "/Users/skumar/tradepro-deploy"
    try:
        subprocess.run(["git", "-C", repo, "fetch", "-q", "origin"], timeout=60)
        diff = subprocess.run(
            ["git", "-C", repo, "diff", "--name-only", built, "origin/main", "--",
             "backend", "docker-compose.aws.yaml", "Caddyfile"],   # the frontend bakes no commit; see docstring
            capture_output=True, text=True, timeout=30)
    except Exception as exc:  # noqa: BLE001
        return [Check("Deployed API", UNKNOWN, f"could not diff {built} ({str(exc)[:60]})")]
    if diff.returncode != 0:
        return [Check("Deployed API", UNKNOWN, f"commit {built} is not in the deploy checkout")]
    changed = [f for f in diff.stdout.splitlines() if f.strip()]
    if not changed:
        return [Check("Deployed API", OK, f"built from {built[:8]}; no API code has changed since")]
    return [Check("Deployed API", BROKEN,
                  f"built from {built[:8]}, and {len(changed)} API file(s) changed on main since "
                  f"({', '.join(changed[:3])}) — the site runs code that is not on main",
                  "gh workflow run aws-build-push.yml")]


def check_lane_locations() -> list[Check]:
    """Every installed lane runs from the deploy checkout, never a dev folder.
    A lane pointed at a working copy runs whatever branch that copy is on."""
    import plistlib
    bad = []
    for f in sorted(LAUNCH_AGENTS.glob("com.tradepro.*.plist")):
        try:
            cmd = " ".join(plistlib.loads(f.read_bytes()).get("ProgramArguments") or [])
        except Exception:  # noqa: BLE001
            continue
        if "/sourcecode/" in cmd or "/tradepro/tradepro" in cmd:
            bad.append(f.stem.replace("com.tradepro.", ""))
    if bad:
        return [Check("Lane locations", BROKEN,
                      f"{len(bad)} lane(s) run from a development folder: {', '.join(bad)}",
                      "point them at /Users/skumar/tradepro-deploy")]
    return [Check("Lane locations", OK, "every installed lane runs from the deploy checkout")]


DEPLOY_SCRIPTS = pathlib.Path("/Users/skumar/tradepro-deploy/strategies/scripts")
LAUNCH_AGENTS = pathlib.Path.home() / "Library" / "LaunchAgents"


def check_host_power() -> list[Check]:
    """Is the machine every lane runs on actually going to stay awake?

    WHAT THIS MISSED, 19-28 Oct 2026. Four boards were lost and I diagnosed it
    three times — a DNS blink, then a DNS outage, then a monotonic() bug — and
    all three were downstream of one fact nothing reported: THE LAPTOP WAS ON
    BATTERY.

    On battery this Mac sleeps after ONE MINUTE idle (pmset: `sleep 1`), and
    the caffeinate we hold is `-s -i`, which prevents system sleep only on AC.
    So the 27 Oct screen run limped across a night of Sleep/DarkWake cycles at
    3% charge, took 16h48m of wall clock for ~3h of work, and finished the next
    morning in a different network state — which surfaced as a DNS failure and
    sent me chasing the network twice.

    Every scheduled lane on this desk assumes a machine that is awake at 16:00
    and still awake an hour later. Nothing checked whether that was true.

    Reports the charge and the source, because a warning without its number is
    a mood. Discharging is a WARNING rather than a block: a laptop on battery
    mid-afternoon is normal and will probably be plugged in by the evening —
    but it is the single fact that most reliably predicts a lane failing, and
    it has to be visible before the run rather than inferred from the wreckage.
    """
    import subprocess
    try:
        out = subprocess.run(["pmset", "-g", "batt"], capture_output=True,
                             text=True, timeout=10).stdout
    except Exception as exc:  # noqa: BLE001
        return [Check("Host power", UNKNOWN,
                      f"could not read the power source ({type(exc).__name__})",
                      "run this on the Mac that hosts the lanes")]
    if not out.strip():
        return [Check("Host power", UNKNOWN, "pmset returned nothing")]

    on_ac = "'AC Power'" in out
    m = re.search(r"(\d+)%", out)
    pct = int(m.group(1)) if m else None
    charging = "discharging" not in out

    # AC ATTACHED IS NOT THE SAME AS KEEPING UP, and reading it that way was a
    # false OK in the first version of this check — caught within minutes of
    # shipping it, on the very machine it was written for. An underpowered
    # adapter leaves the host on mains AND still draining, which ends in the
    # same sleep as no adapter at all, reported as healthy on the way down.
    if on_ac and not charging and pct is not None and pct <= 20:
        return [Check(
            "Host power", WARN,
            f"on mains but still DISCHARGING at {pct}% — the adapter is not "
            f"keeping up, so the host will sleep anyway. Being plugged in is "
            f"not the same as being powered.",
            "check the adapter and the cable — a low-wattage charger will not "
            "hold this machine through a screen run")]
    if on_ac or charging:
        return [Check("Host power", OK,
                      f"on mains{f' at {pct}%' if pct is not None else ''} — "
                      f"the lanes can stay awake")]

    detail = (f"running on BATTERY at {pct}%" if pct is not None
              else "running on BATTERY")
    rem = re.search(r"(\d+:\d\d) remaining", out)
    if rem:
        detail += f", about {rem.group(1)} h left"
    # READ THE SETTING, DO NOT ASSUME IT. This line used to say "sleeps after
    # 1 minute idle (pmset `sleep 1`)" as a fixed string; on 14 Nov the owner
    # set `pmset -b sleep 0` and the check kept reporting the old value.
    idle = _battery_idle_sleep_minutes(subprocess)
    if idle == 0:
        return [Check(
            "Host power", WARN,
            f"{detail} — battery idle sleep is OFF (pmset -b `sleep 0`), so the "
            f"lanes stay awake until the charge runs out or the lid is closed; "
            f"then the Mac shuts down mid-run.",
            "plug the Mac in before the next session — staying awake drains "
            "the battery faster")]
    sleep_text = (f"sleeps after {idle} minute(s) idle (pmset -b `sleep {idle}`)"
                  if idle is not None else "may sleep when idle (battery sleep "
                  "setting could not be read)")
    return [Check(
        "Host power", WARN,
        f"{detail} — on battery this Mac {sleep_text}, and our caffeinate only "
        f"prevents sleep on AC. A scheduled run WILL be interrupted: the 27 Oct "
        f"screen took 16h48m of wall clock for ~3h of work and lost its publish.",
        "plug the Mac in — no code change substitutes for this")]


def _battery_idle_sleep_minutes(subprocess) -> int | None:
    """The `sleep` value in pmset's Battery Power profile, or None if unread."""
    try:
        out = subprocess.run(["pmset", "-g", "custom"], capture_output=True,
                             text=True, timeout=10).stdout
    except Exception:  # noqa: BLE001
        return None
    section = out.split("Battery Power:", 1)
    if len(section) < 2:
        return None
    body = section[1].split("AC Power:", 1)[0]
    m = re.search(r"^\s*sleep\s+(\d+)", body, re.M)
    return int(m.group(1)) if m else None


def check_lane_schedules() -> list[Check]:
    """Does launchd run the schedule that is in the repo?

    `check_code_version` above compares git SHAs, and its docstring names this
    exact failure — A MERGE DOES NOT UPDATE A LANE. But a SHA can never catch
    this one, because launchd does not read the checkout. It reads
    ~/Library/LaunchAgents, which mac-deploy-sync has never touched.

    WHAT THIS MISSED, 5-20 Oct 2026. PR #266 fixed option-chain-capture's
    schedule, moving it to 22:15 so it would land inside Yahoo's post-close
    window (16:30 ET - 04:00 ET). The merge went green. The installed plist
    stayed at 19:00 = 14:00 ET, and the job refused EVERY run for twelve
    trading days:

        REFUSED: 2026-10-20 14:00 ET is outside the post-close capture window

    It refused loudly, into a local log nobody reads. Twelve days of option
    chains and IV history were never captured, and that data cannot be
    backfilled — Yahoo serves open interest for the CURRENT session only. The
    IV-percentile gate the desk needs is blocked on exactly that history.

    THIS REPORTS, IT DOES NOT SYNC, and the distinction is the whole design.
    Neither side is authoritative:

      * paper-swing-ibkr   the INSTALLED copy is newer — it carries --wind-down
                           and --capital-usd 150000; the repo copy would revert
                           both. Auto-syncing from the repo would have silently
                           un-wound-down a live sleeve.
      * worker             the REPO copy is a TEMPLATE ({{PROJECT_DIR}}), never
                           meant to be installed verbatim.
      * option-chain-capture  the REPO copy was the correct one.

    So a tool that copied either direction would be wrong a third of the time.
    What was missing was never the sync; it was anyone NOTICING. This names the
    files that differ and leaves the decision where it belongs.

    NOT-INSTALLED IS NOT DRIFT. Seventeen repo plists have no installed
    counterpart and that is usually deliberate — options-screen.plist was
    retired in favour of screener-daily running it. Reporting those would make
    this check cry wolf on its first run, and a check that cries wolf is worse
    than no check.
    """
    if not DEPLOY_SCRIPTS.is_dir() or not LAUNCH_AGENTS.is_dir():
        return [Check("Lane schedules", UNKNOWN,
                      f"cannot read {DEPLOY_SCRIPTS} or {LAUNCH_AGENTS}",
                      "run this on the Mac that hosts the lanes")]

    drifted: list[str] = []
    checked = 0
    for repo_plist in sorted(DEPLOY_SCRIPTS.glob("com.tradepro.*.plist")):
        installed = LAUNCH_AGENTS / repo_plist.name
        if not installed.is_file():
            continue                      # deliberate retirement, not drift
        try:
            repo_raw = repo_plist.read_bytes()
            if b"{{" in repo_raw:
                continue                  # a template, not a deployable plist
            # COUNTED BEFORE IT IS PARSED. This increment used to sit after the
            # comparison, so an unreadable plist added itself to `drifted` and
            # left `checked` at zero — and the "nothing comparable" branch below
            # then returned UNKNOWN and threw the finding away. The one file
            # that could not be read was reported as "no lanes to compare",
            # which is how a check loses the very thing it exists to catch.
            checked += 1
            # EnvironmentVariables is excluded: it carries keys and account ids
            # that live ONLY in the installed copy (the repo is public), so
            # including it made every keyed lane drift forever and taught the
            # reader to ignore this line.
            def _shape(raw: bytes) -> dict:
                d = plistlib.loads(raw)
                d.pop("EnvironmentVariables", None)
                return d
            if _shape(repo_raw) != _shape(installed.read_bytes()):
                drifted.append(repo_plist.name.replace("com.tradepro.", "")
                               .replace(".plist", ""))
        except Exception:  # noqa: BLE001 — an unreadable plist is not a pass
            drifted.append(f"{repo_plist.name} (unreadable)")

    if not checked:
        return [Check("Lane schedules", UNKNOWN,
                      "no installed lane plists could be compared",
                      "check that the lanes are installed on this machine")]
    if not drifted:
        return [Check("Lane schedules", OK,
                      f"{checked} installed lane(s) match the repo")]
    return [Check("Lane schedules", WARN,
                  f"{len(drifted)} of {checked} installed lane(s) differ from the "
                  f"repo: {', '.join(drifted)} — launchd may be running a "
                  f"schedule or flags that were changed and never deployed, or "
                  f"live tuning the repo would revert",
                  "diff each against strategies/scripts/ and install the correct "
                  "side BY HAND — neither side is automatically right")]


def check_data(base: str, token: str | None) -> list[Check]:
    """The platform's own readiness report, promoted to a verdict.

    This endpoint already said DEGRADED while five separate things were
    broken. It was computed, served, and read by nobody.
    """
    try:
        d = _get(base, token, "/api/data-readiness")
    except Exception as exc:  # noqa: BLE001
        return [Check("Data", UNKNOWN,
                      f"could not read the readiness report ({str(exc)[:60]})",
                      "the API may be down — check /health")]
    out = []
    verdict = str(d.get("verdict") or "")
    usable, total = d.get("usable"), d.get("total")
    # JUDGE THE COUNT, NOT THE WORDING. This matched the verdict STRING,
    # requiring it to start with "USABLE". When every dataset came good and the
    # API switched wording to "ALL DATA CURRENT", a 6/6 result rendered as a
    # WARNING pointing at per-dataset lines that were all fine. Two definitions
    # of one fact, disagreeing — the shape this desk keeps tripping over.
    # usable/total is the fact; the sentence is decoration.
    if usable is not None and total:
        status = OK if usable >= total else (WARN if usable >= total - 1 else BROKEN)
    else:
        status = UNKNOWN
    out.append(Check(
        "Data", status, f"{verdict} — {usable}/{total} datasets usable",
        "" if status == OK else "see the per-dataset lines below"))
    for x in d.get("datasets") or []:
        det = str(x.get("detail") or "")
        key = str(x.get("key"))
        # The readiness detail already says "has not run for Nh" when a feed
        # has stalled. Promote exactly that to a verdict rather than
        # re-deriving it and risking a second, disagreeing definition.
        if "has not run" in det:
            out.append(Check(f"Data · {key}", BROKEN, det[:120],
                             "the job that fills this has stopped"))
    return out


def check_boards(base: str, token: str | None) -> list[Check]:
    """Every board the owner reads must be fresh, and say so in hours."""
    out = []
    for label, (human, max_h) in BOARDS.items():
        try:
            d = _get(base, token, f"/api/today-setups/{label}/latest")
        except Exception as exc:  # noqa: BLE001
            first = _never_published(label, human, max_h) if "404" in str(exc) else None
            out.append(first or Check(f"Board · {human}", UNKNOWN,
                                      f"could not be read ({str(exc)[:50]})"))
            continue
        age = _hours_since(d.get("asOfUtc"))
        if label in WEEKDAY_ONLY_BOARDS and age is not None:
            age = _lane_hours_since(d.get("asOfUtc"))
        if age is None:
            out.append(Check(f"Board · {human}", UNKNOWN,
                             "published with no timestamp — age unknowable"))
            continue
        art = d.get("artifact") or {}
        rows = (art.get("candidates_v2") or art.get("rows") or [])
        n_elig = sum(1 for r in rows if r.get("eligible") or r.get("action") in ("BUY", "SELL"))
        if age > max_h:
            out.append(Check(
                f"Board · {human}", BROKEN,
                f"{age:.0f}h {'of its weekday run window without a refresh' if label in WEEKDAY_ONLY_BOARDS else 'old'} (limit {max_h}h) — {len(rows)} rows, "
                f"{n_elig} marked eligible",
                "DO NOT TRADE these rows: the prices behind them have moved"))
        else:
            out.append(Check(f"Board · {human}", OK,
                             f"{age:.0f}h old — {len(rows)} rows, {n_elig} eligible"))
    return out


#: When the live card is rebuilt: weekdays at this LOCAL time (the launchd
#: plist com.tradepro.live-risk). Grace covers the run itself.
LIVE_BOOK_RUN = (22, 50)
LIVE_BOOK_GRACE_MIN = 20
LIVE_RISK_LOG_DIR = os.path.expanduser("~/.tradepro/logs")


def _last_live_book_run(now_local):
    """The most recent scheduled weekday run that should have finished."""
    _td = dt.timedelta
    t = now_local.replace(hour=LIVE_BOOK_RUN[0], minute=LIVE_BOOK_RUN[1], second=0, microsecond=0)
    if now_local < t + _td(minutes=LIVE_BOOK_GRACE_MIN):
        t -= _td(days=1)
    while t.weekday() >= 5:
        t -= _td(days=1)
    return t


def _live_risk_failure(day: str) -> str | None:
    """The reason the live-risk run on `day` gave, from its own log, or None."""
    path = os.path.join(LIVE_RISK_LOG_DIR, f"live-risk-{day}.log")
    try:
        lines = open(path, errors="replace").read().splitlines()
    except OSError:
        return None
    if not any("live-risk FAILED" in l for l in lines):
        return None
    text = "\n".join(lines)
    if "Token has expired" in text or "Unable to locate credentials" in text:
        return "the AWS sign-in on the Mac expired, so the IBKR Flex secret could not be read"
    errs = [l for l in lines if re.search(r"error|failed|denied|403", l, re.I) and "live-risk FAILED" not in l]
    return (errs[-1].strip()[:140] if errs else "see the log") + f" ({path})"


def check_live_book(base: str, token: str | None, now_local=None) -> list[Check]:
    """The live card must be from the last scheduled run, and when it is not,
    say WHY — the reason sits in the run's own log on this Mac."""
    now_local = now_local or dt.datetime.now().astimezone()
    due = _last_live_book_run(now_local)
    today_run = now_local.replace(hour=LIVE_BOOK_RUN[0], minute=LIVE_BOOK_RUN[1], second=0, microsecond=0)
    if due < today_run <= now_local and _live_risk_failure(now_local.strftime("%Y-%m-%d")):
        due = today_run        # tonight's run already failed: no grace to wait out
    name = "Board · Live book (real account)"
    try:
        d = _get(base, token, "/api/today-setups/live-book-risk/latest")
    except Exception as exc:  # noqa: BLE001
        return [Check(name, UNKNOWN, f"could not be read ({str(exc)[:50]})")]
    as_of = d.get("asOfUtc")
    if not as_of:
        return [Check(name, UNKNOWN, "published with no timestamp — age unknowable")]
    built = dt.datetime.fromisoformat(str(as_of).replace("Z", "+00:00")).astimezone(now_local.tzinfo)
    _td = dt.timedelta
    if built >= due - _td(minutes=5):
        return [Check(name, OK, f"built {built:%d %b %H:%M} — the last scheduled run")]
    why = _live_risk_failure(due.strftime("%Y-%m-%d")) or "the run did not publish"
    fix = ("run: aws sso login --profile infoccit-admin — the next scheduled run refreshes it"
           if "AWS sign-in" in why else "read the live-risk log for that day")
    return [Check(name, BROKEN,
                  f"built {built:%d %b %H:%M}, missed the {due:%d %b %H:%M} run: {why} — "
                  f"days to expiry and prices on the card are from {built:%d %b}", fix)]


# fillOrigin values the OMS writes for a bookkeeping close (OmsTypes.cs).
BOOK_CORRECTION_ORIGINS = ("position-reconcile", "purge")


def check_execution(base: str, token: str | None) -> list[Check]:
    """Did orders reach the BROKER — not the OMS, the broker.

    brokerOrderId is the only honest evidence. An order can sit in the OMS
    looking placed and never have been sent; that is precisely how swing
    raised 47 sells and filled none
    ([[project_swing_execution_outage_limit_orders]]).
    """
    try:
        orders = _get(base, token, "/api/oms/orders?limit=500", timeout=45)
        if isinstance(orders, dict):
            orders = orders.get("orders") or orders.get("items") or []
    except Exception as exc:  # noqa: BLE001
        return [Check("Execution", UNKNOWN,
                      f"could not read the OMS ({str(exc)[:60]})")]

    def _age_days(o: dict) -> float | None:
        raw = str(o.get("createdAtUtc") or o.get("createdAt") or "")
        if not raw:
            return None
        try:
            t = dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
        if t.tzinfo is None:
            t = t.replace(tzinfo=dt.UTC)
        return (dt.datetime.now(dt.UTC) - t).total_seconds() / 86400.0

    def _reached_broker(o: dict) -> bool:
        """Did this order actually get to IBKR?

        brokerOrderId ALONE says no for an order the broker itself REJECTED,
        which is backwards: a rejection quoting IBKR's own words is proof it
        arrived. On 22 Sep 2026 twenty-two orders carried

            "Your account has a minimum of 15 orders working on either the buy
             or sell side for this particular contract"

        — IBKR refusing a 16th working order. Those reached the broker and were
        turned away with a reason. Counting them as "dropped before the broker
        saw them" pointed the reader at the router, which was not the fault.
        """
        if o.get("brokerOrderId"):
            return True
        why = str(o.get("cancelledReason") or "")
        # A broker refusal is prose from IBKR. Our own failures are short codes
        # or a JSON error body ("no bridge", "expired_no_broker_ack").
        return bool(why) and len(why) > 60 and not why.lstrip().startswith("{")

    def _key(o: dict) -> tuple:
        return (str(o.get("strategyId")), str(o.get("symbol") or "").split("_")[0].upper(),
                str(o.get("side") or "").upper())

    # (strategy, symbol, side) -> when its earliest FILLED or broker-working
    # order was raised. A superseded/duplicate row beside one of these never
    # was an attempt; a dead sell raised AFTER one of these is the same exit
    # again. A dead sell raised BEFORE the one that eventually worked is a real
    # miss (ichimoku_equity_ibkr, Sep 2026: 24 exits lost before 3 filled).
    covered: dict = {}
    for o in orders:
        st = str(o.get("state") or "").upper()
        if st == "FILLED" or (o.get("brokerOrderId") and st in ("SUBMITTED", "WORKING", "PARTIALLY_FILLED")):
            when = str(o.get("createdAtUtc") or o.get("createdAt") or "")
            k = _key(o)
            if k not in covered or (when and when < covered[k]):
                covered[k] = when

    def _dead_duplicate(o: dict) -> bool:
        """A row that never was an attempt: the OMS superseded it with a newer
        intent for the same trade, or an operator rejected it as a duplicate —
        AND the same trade has a filled or working order. Without that sibling
        a superseded row is still an order that never left (the window test).
        25 Nov 2026: the AMD stop exit was SUBMITTED (working at IBKR for the
        next session) and two later ticks enqueued the same exit again; those
        rows were superseded/rejected, and this check graded the lane
        "exits 0/2 — never CLOSED one" over a working exit."""
        if str(o.get("state") or "").upper() not in ("CANCELLED", "REJECTED"):
            return False
        if _key(o) not in covered:
            return False
        why = str(o.get("cancelledReason") or "").lower()
        if "superseded" in why or "duplicate" in why:
            return True
        # A dead SELL with no broker id beside a working/filled SELL of the
        # same name: these sleeves are long-only, so it can only be the same
        # exit again. The operator's reject reason lives in the order's EVENT,
        # not on the row, so the reason text alone cannot be relied on.
        if _reached_broker(o):
            return False                      # a broker refusal is a real attempt
        raised = str(o.get("createdAtUtc") or o.get("createdAt") or "")
        since = covered.get(_key(o)) or ""
        return (str(o.get("side") or "").upper() == "SELL"
                and bool(raised) and bool(since) and raised > since)

    def _working_at_broker(o: dict) -> bool:
        return bool(o.get("brokerOrderId")) and str(o.get("state") or "").upper() in (
            "SUBMITTED", "WORKING", "PARTIALLY_FILLED")

    def _book_correction(o: dict) -> bool:
        """A row the OMS wrote itself to match the broker's positions: FILLED
        the instant it was created, no broker id, fillOrigin says so. It was
        never an order, so it can neither reach the broker nor fail to.
        7 Dec 2026: one such row was the lane's only "order" of the week and
        the banner read "EXECUTION BROKEN — NOTHING has ever reached the
        broker" beside "1 filled · exits 1/1"."""
        return (not o.get("brokerOrderId")
                and str(o.get("fillOrigin") or "") in BOOK_CORRECTION_ORIGINS)

    out = []
    for sid in LIVE_STRATEGIES:
        everything = [o for o in orders if o.get("strategyId") == sid]
        if not everything:
            continue
        recent = [o for o in everything
                  if (_age_days(o) or 0) <= EXEC_WINDOW_DAYS and not _dead_duplicate(o)]
        corrections = [o for o in recent if _book_correction(o)]
        mine = [o for o in recent if not _book_correction(o)]
        # Not an execution failure, and not nothing: the broker stopped holding
        # a position the book still had, with no order of ours behind it.
        corrected = (f"{len(corrections)} position(s) closed in the book to match the broker, "
                     f"with no order of ours behind the change" if corrections else "")
        if not mine:
            # NOT FAILING — NOT TRADING. Say which.
            real = [o for o in everything if not _book_correction(o)]
            ages = [a for a in (_age_days(o) for o in real) if a is not None]
            last = min(ages) if ages else None
            out.append(Check(
                f"Execution · {sid}", WARN if corrections else OK,
                (f"no orders in the last {EXEC_WINDOW_DAYS} days"
                 + (f" — last was {last:.0f} days ago" if last is not None else "")
                 + (" · DORMANT, not failing"
                    if last is not None and last >= DORMANT_AFTER_DAYS else "")
                 + (f" · {corrected}" if corrected else "")),
                "find what closed it at the broker (a manual trade, or a fill the OMS never saw)"
                if corrections else ""))
            continue
        reached = [o for o in mine if _reached_broker(o)]
        refused = [o for o in mine
                   if not o.get("brokerOrderId") and _reached_broker(o)]
        filled = [o for o in mine if str(o.get("state")) == "FILLED"]
        sells = [o for o in mine if str(o.get("side", "")).upper() == "SELL"]
        sells_filled = [o for o in sells if str(o.get("state")) == "FILLED"]
        # An exit the broker holds for the next session (after hours, a
        # holiday ahead) is placed, not failed. It is neither a fill nor a
        # miss until that session; it is reported and left out of the rate.
        sells_working = [o for o in sells if _working_at_broker(o)]
        detail = (f"last {EXEC_WINDOW_DAYS}d: {len(mine)} orders · "
                  f"{len(reached)} reached the broker"
                  + (f" ({len(refused)} of them REFUSED by it)" if refused else "")
                  + f" · {len(filled)} filled · exits {len(sells_filled)}/{len(sells)}"
                  + (f" ({len(sells_working)} working at the broker, awaiting the session)"
                     if sells_working else ""))
        if corrected:
            detail += f" · also {corrected}"
        reach_rate = len(reached) / len(mine)
        judged_sells = len(sells) - len(sells_working)
        exit_rate = (len(sells_filled) / judged_sells) if judged_sells > 0 else None
        if not reached:
            out.append(Check(f"Execution · {sid}", BROKEN,
                             detail + " — NOTHING has ever reached the broker",
                             "brokerOrderId is null on every order"))
        elif sells and not sells_filled and not sells_working:
            # The exact shape that hid for weeks: entries fill, exits never do,
            # so the book can only accumulate.
            out.append(Check(f"Execution · {sid}", BROKEN, detail,
                             "it can OPEN positions and has never CLOSED one"))
        elif reach_rate < MIN_REACH_RATE or (exit_rate is not None
                                             and exit_rate < MIN_EXIT_RATE):
            # A MAJORITY LOST IS NOT A PASS. The first draft of this file
            # printed OK beside "9 reached the broker · exits 3/27" — a green
            # tick over 24 exits that never left the OMS, which is the exact
            # defect this whole file exists to catch. A partial success rate
            # must read as a problem until someone explains it.
            out.append(Check(
                f"Execution · {sid}", WARN, detail,
                f"only {reach_rate:.0%} of orders reached the broker"
                + (f" and {exit_rate:.0%} of exits filled" if exit_rate is not None else "")
                + f" in the last {EXEC_WINDOW_DAYS} days — the rest never "
                  f"reached it at all (a REFUSAL by the broker is counted as "
                  f"reached, so this is our side)"))
        else:
            out.append(Check(f"Execution · {sid}", OK, detail))
    if not out:
        out.append(Check("Execution", UNKNOWN,
                         "no orders found for any live strategy"))
    return out


def check_jobs() -> list[Check]:
    """launchd's last exit status per job. Non-zero means it is failing NOW.

    This is the check that would have caught `unrecognized arguments:
    --strangle-dte` on the first run instead of the third day.
    """
    try:
        raw = subprocess.run(["launchctl", "list"], capture_output=True,
                             text=True, timeout=20).stdout
    except Exception as exc:  # noqa: BLE001
        return [Check("Jobs", UNKNOWN, f"could not read launchctl ({str(exc)[:50]})")]
    status: dict[str, str] = {}
    for line in raw.splitlines():
        parts = line.split("\t")
        if len(parts) >= 3:
            status[parts[2].strip()] = parts[1].strip()
    out = []
    for job in SCHEDULED_JOBS:
        code = status.get(job)
        short = job.replace("com.tradepro.", "")
        if code is None:
            out.append(Check(f"Job · {short}", UNKNOWN,
                             "not loaded in launchd — it is not scheduled at all"))
        elif job == SELF_JOB and code == "1":
            # EXIT 1 IS THIS CHECK WORKING, NOT THIS CHECK FAILING.
            #
            # desk_check returns 1 whenever any lane is bad — that is its
            # contract with cron. Reading its own exit code as a job failure
            # made it flag ITSELF the moment anything else broke, which then
            # kept the verdict bad, which kept the exit code at 1. A
            # self-sustaining alarm that says nothing about the desk.
            #
            # Seen 22 Sep 2026: "[BROKEN] Job · desk-check: last run exited 1"
            # appeared alongside a real bars_5m fault and added a second
            # BROKEN lane that did not exist.
            #
            # The watch itself STAYS — a dead checker is the worst failure in
            # this file. Not-loaded still fails above, and any code other than
            # 0 or 1 (a crash, a kill) still fails here.
            out.append(Check(f"Job · {short}", OK,
                             "last run exited 1 — it ran and reported problems, "
                             "which is this check working"))
        elif code not in ("0", "-"):
            out.append(Check(f"Job · {short}", BROKEN,
                             f"last run exited {code}",
                             f"run it by hand to see the error: {short}"))
        else:
            out.append(Check(f"Job · {short}", OK, "last run exited 0"))
    return out


def check_broker_agrees(base: str, token: str | None) -> list[Check]:
    """Does the BROKER agree with the OMS about what we hold?

    21 Sep 2026: it did not, by 732 shares, and nothing said a word. The OMS
    had the swing sleeve LONG 61 ARWR and 13 SNOW; IBKR had it SHORT 671 and
    143. Eleven exit lots had filled at the broker and the OMS recorded two.
    The strategy kept re-selling a position it no longer owned.

    Every board, scorecard and verdict downstream of that was describing the
    OMS rather than the account — including a week of "the exit path has never
    run", which was false. This check exists so that divergence can never
    again be invisible.

    The OMS is an intent log. The broker is the golden source. Where they
    disagree, the broker is right and the desk is broken.
    """
    try:
        orders = _get(base, token, "/api/oms/orders?limit=500", timeout=45)
        if isinstance(orders, dict):
            orders = orders.get("orders") or orders.get("items") or []
        # fresh=true, or this check grades a CACHED book and reports agreement
        # it has not actually verified. On 1 Oct the cached read returned
        # "ESNT 118" all night while the real position fell to -2,596 short;
        # a reconciliation against that would have said "all positions agree"
        # at the exact moment the desk was most broken. A health check that
        # can emit a false all-clear is worse than no health check.
        raw = _get(base, token,
                   "/api/integrations/ibkr/positions?fresh=true", timeout=60)
        rows = raw if isinstance(raw, list) else (raw.get("positions") or [])
    except Exception as exc:  # noqa: BLE001
        return [Check("Broker vs OMS", UNKNOWN,
                      f"could not compare ({str(exc)[:60]})",
                      "an unverified book is an unsafe one")]

    broker: dict[str, float] = {}
    for r in rows:
        sym = str(r.get("symbol") or r.get("ticker") or "").split("_")[0].upper()
        if sym:
            broker[sym] = broker.get(sym, 0.0) + float(
                r.get("position") or r.get("quantity") or 0)

    # AN EMPTY REPLY IS NOT A FLAT ACCOUNT. 22 Dec 2026, 23:02 UTC: IBKR
    # answered with no positions at all, this check read every holding as
    # "broker +0" and the banner said EXECUTION BROKEN for 14 hours while the
    # account held every share (the 21:45 run had all four lanes agreeing).
    # When no position comes back, the account's own figures decide: net
    # value equal to cash means it really is flat; anything else, or no
    # figures, means the positions were not read.
    empty_note = None
    if not any(abs(v) > 0.5 for v in broker.values()):
        empty_note = _empty_reply_is_not_flat(base, token)

    # Which strategies have ever filled each symbol at IBKR — a hand trade is
    # attributed only where exactly one strategy owns the name.
    _ibkr_owners: dict[str, set[str]] = {}
    for o in orders:
        if (o.get("strategyId") and str(o.get("state")) == "FILLED"
                and str(o.get("broker") or "").startswith("IBKR")):
            _ibkr_owners.setdefault(
                str(o.get("symbol") or "").split("_")[0].upper(), set()).add(o["strategyId"])

    out = []
    for sid in LIVE_STRATEGIES:
        # ONLY IBKR LANES. ichimoku_equity routes to T212 and ichimoku_fx_mr to
        # IG; comparing their books against an IBKR position list reported ten
        # and seven "divergences" on the first run — a check that cries wolf on
        # two of four lanes would be ignored by the third week, which is the
        # failure this whole file exists to avoid.
        _brokers = {str(x.get("broker") or "") for x in orders
                    if x.get("strategyId") == sid}
        if not any(bk.startswith("IBKR") for bk in _brokers):
            continue
        net: dict[str, float] = {}
        for o in sorted((x for x in orders if x.get("strategyId") == sid
                         and str(x.get("state")) == "FILLED"),
                        key=lambda x: str(x.get("createdAtUtc"))):
            sym = str(o.get("symbol") or "").split("_")[0].upper()
            q = float(o.get("filledQty") or 0)
            net[sym] = net.get(sym, 0.0) + (q if str(o.get("side", "")).upper() == "BUY" else -q)
        # HAND TRADES AT THE BROKER COUNT TOO. On 9 Oct MET 30, IQV 10 and
        # ABBV 2 were sold by hand at IBKR paper. The OMS recorded them as
        # broker-origin fills with NO strategy, so this check kept netting
        # only the sleeve's own buys and reported "broker +1 vs OMS +31" for
        # five weeks: the books agreed and the check said they did not. An
        # untagged fill on this sleeve's broker for a name ONLY this sleeve
        # trades is applied to it; anything ambiguous is left out, so a real
        # divergence still shows.
        _hand: list[str] = []
        for o in orders:
            if o.get("strategyId") or str(o.get("state")) != "FILLED":
                continue
            if not str(o.get("broker") or "").startswith("IBKR"):
                continue
            sym = str(o.get("symbol") or "").split("_")[0].upper()
            if sym not in net or _ibkr_owners.get(sym, set()) != {sid}:
                continue
            q = float(o.get("filledQty") or 0)
            side = str(o.get("side", "")).upper()
            net[sym] += q if side == "BUY" else -q
            _hand.append(f"{side} {q:.0f} {sym}")
        owned = {k: v for k, v in net.items() if abs(v) > 0.5}
        if not owned:
            continue
        # Only names the OMS claims: positions belonging to OTHER strategies
        # legitimately appear at the broker and are not this lane's business.
        bad = {k: (broker.get(k, 0.0), v) for k, v in owned.items()
               if abs(broker.get(k, 0.0) - v) > 0.5}
        if bad:
            worst = max(bad.items(), key=lambda kv: abs(kv[1][0] - kv[1][1]))
            k, (bq, oq) = worst
            total = sum(abs(b - o) for b, o in bad.values())
            out.append(Check(
                f"Broker vs OMS · {sid}", BROKEN,
                f"{len(bad)} symbol(s) disagree, {total:.0f} shares total — "
                f"worst {k}: broker {bq:+.0f} vs OMS {oq:+.0f}",
                "the BROKER is right. The sleeve is acting on a position that "
                "may not exist — do not trust its board until this is flat"))
        else:
            out.append(Check(f"Broker vs OMS · {sid}", OK,
                             f"all {len(owned)} position(s) agree with IBKR"
                             + (f" (counting {len(_hand)} hand trade(s) at the "
                                f"broker: {', '.join(_hand[:4])})" if _hand else "")))
    if empty_note and any(c.status == BROKEN for c in out):
        claimed = sum(1 for c in out if c.status == BROKEN)
        return [Check("Broker vs OMS", UNKNOWN,
                      f"IBKR returned 0 positions while {claimed} lane(s) claim holdings — {empty_note}",
                      "not proof of anything: read the positions again before trusting or doubting a board")]
    if not out:
        out.append(Check("Broker vs OMS", UNKNOWN,
                         "no strategy claims a position — nothing to reconcile"))
    return out


def _empty_reply_is_not_flat(base: str, token: str | None) -> str | None:
    """IBKR returned no positions. → None when the account's own figures say it is flat (net
    value equals cash), else why the empty reply cannot be taken as flat."""
    try:
        acct = _get(base, token, "/api/integrations/ibkr/account-summary", timeout=60)
        net, cash = float(acct["netLiquidation"]), float(acct["cash"])
    except Exception:  # noqa: BLE001
        return "the account's net value and cash could not be read either, so the positions were not read"
    if net <= 0:
        return f"the account reports a net value of {net:,.0f}, so the positions were not read"
    if abs(net - cash) > 0.01 * net:
        return (f"the account's net value {net:,.0f} is not its cash {cash:,.0f}, so it holds "
                f"positions that were not read")
    return None


def check_round_trips(base: str, token: str | None) -> list[Check]:
    """A forward test with no completed round trip cannot judge anything.

    The scorecard said exactly this in plain English for weeks while the owner
    was asking whether the strategy worked.
    """
    out = []
    # Swing closed 13 Nov 2026 and its scorecard counted 18 "open" positions the
    # broker did not hold. Add the core engine here once it has a scorecard.
    for sid in ():
        try:
            d = _get(base, token, f"/api/today-setups/scorecard-{sid}/latest")
        except Exception as exc:  # noqa: BLE001
            out.append(Check(f"Results · {sid}", UNKNOWN,
                             f"no scorecard ({str(exc)[:50]})"))
            continue
        res = (d.get("artifact") or {}).get("results") or {}
        closed = res.get("closed_trades")
        still = res.get("still_open")
        if closed is None:
            out.append(Check(f"Results · {sid}", UNKNOWN,
                             "scorecard carries no closed-trade count"))
        elif closed == 0:
            out.append(Check(
                f"Results · {sid}", WARN,
                f"0 completed round trips, {still} open — nothing to judge yet",
                "the strategy cannot be evaluated until positions close"))
        else:
            out.append(Check(f"Results · {sid}", OK,
                             f"{closed} closed, {still} open · live mean "
                             f"{res.get('live_mean_pct')}%"))
    return out



def check_option_legs_vs_book(base: str, token: str | None) -> list[Check]:
    """Every short option leg the BROKER holds must be one the book claims.

    24 Sep 2026. Two SHORT XSP legs sat open in the paper account:

        XSP OCT2026 780 C   qty -1   avg 4.7278   now 5.1700   -44.22
        XSP OCT2026 758 P   qty -1   avg 5.2278   now 5.2199    +0.79

    Twenty-three days old on a strategy whose entire design is a SAME-DAY
    close, expiring 16 Oct — and the strangle's own /pnl reported
    "open legs: 0". No decision row claims them: the nearest is a 3 Sep XSP
    weekly at exactly 758/780 with placed=None, the shape left behind when
    placements 404'd for days in early September. The trade happened, the
    record did not, and nothing has looked at the broker since.

    Every other check on this desk reads OUR records. This one reads the
    BROKER and asks whether our records explain it, because an unrecorded
    short option is the one position that cannot be found by reading the book
    — it is absent from it by definition. Broker is the golden source
    ([[project_broker_is_golden_source]]).
    """
    try:
        pos = _get(base, token,
                   "/api/integrations/ibkr/positions?fresh=true", timeout=60)
        rows = (pos or {}).get("positions") or []
    except Exception as exc:  # noqa: BLE001
        return [Check("Option legs vs book", UNKNOWN,
                      f"could not read broker positions ({str(exc)[:60]})")]
    legs = [p for p in rows
            if p.get("isOption") and abs(float(p.get("quantity") or 0)) > 0]
    if not legs:
        return [Check("Option legs vs book", OK,
                      "no option legs open at the broker")]
    try:
        dec = _get(base, token, "/api/strangle-decisions?days=45", timeout=60)
        drows = (dec or {}).get("rows") or []
    except Exception as exc:  # noqa: BLE001
        return [Check("Option legs vs book", UNKNOWN,
                      f"could not read the decision log ({str(exc)[:60]})")]

    # THE STRANGLE IS NO LONGER THE ONLY THING THAT PLACES OPTIONS.
    #
    # This check knew one record source, which was correct when it was written
    # and became wrong on 28 Oct 2026, when the autobooker placed twenty
    # spreads. Forty legs were then reported as orphans — "the broker holds a
    # position the desk has no record of opening" — on every dashboard load.
    #
    # The legs WERE orphans: the autobooker posted its record to an endpoint
    # that 404s. But a check that can only be satisfied by one lane will keep
    # crying wolf as soon as a second lane exists, and a banner that is always
    # red is one nobody reads. Both halves needed fixing; this is the half
    # that stops the alarm being structural.
    booked: set[tuple[str, float, str]] = set()
    try:
        ab = _get(base, token, "/api/today-setups/options-autobook/latest",
                  timeout=45) or {}
        for t in ((ab.get("artifact") or {}).get("placed") or []):
            sym = str(t.get("symbol") or "").upper()
            for k in ("short_strike", "long_strike"):
                if t.get(k) is not None:
                    booked.add((sym, round(float(t[k]), 2), "P"))
    except Exception:  # noqa: BLE001 — absent record is not a claim
        pass

    def _occ(desc: str):
        """(strike, right) from an IBKR contract description, via OCC."""
        m = re.search(r"\d{6}([PC])(\d{8})", (desc or "").upper())
        return (int(m.group(2)) / 1000.0, m.group(1)) if m else (None, None)

    today = dt.date.today().isoformat()
    out: list[Check] = []
    for p in legs:
        desc = str(p.get("instrumentName") or p.get("ticker") or "")
        strike, right = _occ(desc)
        qty = float(p.get("quantity") or 0)
        short = "SHORT" if qty < 0 else "long"
        pnl = p.get("unrealisedAbs")
        who = f"{desc.split()[0]} {strike:.0f}{right}" if strike else desc[:40]
        if strike is None:
            out.append(Check("Option legs vs book", UNKNOWN,
                             f"could not parse a strike from {desc[:50]}"))
            continue
        field = "put_strike" if right == "P" else "call_strike"
        # MATCH THE MARKET, NOT JUST THE NUMBER. SPY and XSP are both about a
        # tenth of the S&P and quote nearly identical strikes, so a strike-only
        # match lets a SPY row vouch for an XSP leg and vice versa — the check
        # would then confirm exactly the orphan it exists to find.
        mkt = desc.split()[0].upper() if desc.split() else ""
        if (mkt, round(strike, 2), right) in booked:
            continue          # the autobooker recorded placing this leg
        claiming = [r for r in drows
                    if r.get("placed") is True
                    and str(r.get("market") or "").upper() == mkt
                    and r.get(field) is not None
                    and abs(float(r[field]) - strike) < 0.5]
        if not claiming:
            out.append(Check(
                "Option legs vs book", BROKEN,
                f"{who} {short} {abs(qty):.0f} · unrealised "
                f"{(f'{float(pnl):+,.2f}' if pnl is not None else 'unknown')} "
                f"— NO placement record claims this leg",
                "the broker holds a position the desk has no record of opening; "
                "it is not in any P&L, not in any risk total, and nothing will "
                "ever close it"))
            continue
        open_rows = [r for r in claiming if not r.get("close_trigger")]
        if not open_rows:
            out.append(Check(
                "Option legs vs book", BROKEN,
                f"{who} {short} {abs(qty):.0f} — the book says CLOSED, "
                f"the broker still holds it",
                "a close was recorded that did not happen at the broker"))
            continue
        stale = [r for r in open_rows
                 if str(r.get("exchange_date") or "")[:10] < today]
        if stale:
            when = min(str(r.get("exchange_date"))[:10] for r in stale)
            out.append(Check(
                "Option legs vs book", WARN,
                f"{who} {short} {abs(qty):.0f} · opened {when} and still open",
                "this strategy closes same-day; a leg carried overnight is the "
                "exposure the time exit exists to prevent"))
    if not out:
        out.append(Check("Option legs vs book", OK,
                         f"{len(legs)} open leg(s), all claimed by today's book"))
    return out


# ── assembly ──────────────────────────────────────────────────────────────
def check_decisions(base: str, token: str | None, read=None) -> list[Check]:
    """Could the desk's DECISIONS be made (24 Dec 2026)? The same four checks the readiness
    headline shows (`desk_decisions`), so this mail and that page cannot disagree."""
    from .. import desk_decisions as DD
    art = (read or DD.read)(base, token)
    status = {DD.OK: OK, DD.RED: BROKEN, DD.UNKNOWN: UNKNOWN}
    out = []
    for r in art["checks"]:
        if r["status"] == DD.NOT_BUILT:
            continue
        names = f" Names: {', '.join(r['names'])}." if r.get("names") else ""
        out.append(Check(f"Decision · {r['label']}", status[r["status"]], r["reason"] + names))
    return out


def run_checks(base: str, token: str | None) -> list[Check]:
    checks: list[Check] = []
    for fn in (lambda: check_data(base, token),
               lambda: check_decisions(base, token),
               lambda: check_boards(base, token),
               lambda: check_live_book(base, token),
               lambda: check_execution(base, token),
               check_jobs,
               lambda: check_broker_agrees(base, token),
               lambda: check_round_trips(base, token),
               lambda: check_option_legs_vs_book(base, token),
               lambda: check_golden_store(base, token),
               check_code_version,
               lambda: check_deployed_api(base),
               check_lane_locations,
               check_lane_schedules,
               check_host_power):
        try:
            checks.extend(fn())
        except Exception as exc:  # noqa: BLE001
            # A CHECK THAT CRASHED IS NOT A PASS. Report it as unknown, which
            # reads as a problem, rather than letting the lane vanish from the
            # report entirely and look fine by absence.
            checks.append(Check("Check harness", UNKNOWN,
                                f"a check raised {type(exc).__name__}: {str(exc)[:70]}"))
    return checks


def verdict_of(checks: list[Check]) -> str:
    """Say what is broken, not that everything is.

    The first version escalated ANY broken line to
    "do not trade from these boards". On 21 Sep that fired because one
    intraday data feed was stale — while all four boards were fresh and every
    execution lane and job was fine. The owner read a verdict that told him to
    stop trading and a body that said nothing was wrong with the trading.

    An instruction that overstates its cause gets ignored, and then the night
    it means it, it is ignored too. So the verdict names the part that is
    broken: the boards are what he trades FROM, and they have their own
    answer, separate from feeds and plumbing.
    """
    broken = [c for c in checks if c.status == BROKEN]
    boards_broken = [c for c in broken if c.lane.startswith("Board")]
    trading_broken = [c for c in broken
                      if c.lane.startswith(("Execution", "Broker vs OMS"))]
    decisions_broken = [c for c in broken if c.lane.startswith("Decision")]
    if decisions_broken and not boards_broken:
        return ("NOT READY — " + ", ".join(c.lane.split("·")[1].strip() for c in decisions_broken)
                + ": the desk's decisions could not all be made")
    if boards_broken:
        return ("BROKEN — do not trade from these boards until fixed "
                f"({len(boards_broken)} board(s) stale or wrong)")
    if trading_broken:
        return ("EXECUTION BROKEN — the boards are readable but orders are not "
                "reaching the broker as intended")
    if broken:
        what = ", ".join(sorted({c.lane.split("·")[0].strip() for c in broken}))
        return (f"BOARDS USABLE — but {len(broken)} supporting lane(s) are "
                f"broken ({what}); the screens are fine, the plumbing is not")
    if any(c.status == UNKNOWN for c in checks):
        return "UNVERIFIED — something could not be checked, treat as suspect"
    if any(c.status == WARN for c in checks):
        return "USABLE WITH CAVEATS — read the warnings"
    return "USABLE — every lane checked out"


def render_text(checks: list[Check], verdict: str) -> str:
    lines = [f"TradePro desk check — {dt.datetime.now(dt.UTC):%Y-%m-%d %H:%M} UTC",
             "", verdict, ""]
    for c in sorted(checks, key=lambda c: (RANK[c.status], c.lane)):
        mark = {OK: "ok  ", WARN: "warn", BROKEN: "FAIL", UNKNOWN: "????"}[c.status]
        lines.append(f"  [{mark}] {c.lane}: {c.detail}")
        if c.fix:
            lines.append(f"         → {c.fix}")
    return "\n".join(lines)


def render_html(checks: list[Check], verdict: str) -> str:
    colour = {OK: "#1f7a3d", WARN: "#a86b00", BROKEN: "#b3261e", UNKNOWN: "#6a4fb3"}
    head = ("#b3261e" if verdict.startswith("BROKEN")
            else "#6a4fb3" if verdict.startswith("UNVERIFIED")
            else "#a86b00" if verdict.startswith("USABLE WITH") else "#1f7a3d")
    parts = [f'<div style="max-width:620px;font:14px/1.5 -apple-system,sans-serif">',
             f'<p style="font-size:16px;font-weight:600;color:{head};margin:0 0 14px">'
             f'{verdict}</p>']
    for c in sorted(checks, key=lambda c: (RANK[c.status], c.lane)):
        parts.append(
            f'<div style="border-left:3px solid {colour[c.status]};'
            f'padding:6px 10px;margin:0 0 8px;background:#fafafa">'
            f'<div style="font-weight:600">{c.lane}'
            f'<span style="color:{colour[c.status]};font-weight:500"> · {c.status}'
            f'</span></div>'
            f'<div style="color:#333">{c.detail}</div>'
            + (f'<div style="color:#666;font-size:13px">→ {c.fix}</div>' if c.fix else "")
            + '</div>')
    parts.append('<p style="color:#888;font-size:12px">A lane reports OK only on '
                 'positive evidence. Anything unverifiable is shown as ???? and '
                 'must be treated as a problem, not as silence.</p></div>')
    return "".join(parts)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--always-mail", action="store_true",
                    help="mail even when everything passes")
    ap.add_argument("--no-mail", action="store_true")
    ap.add_argument("--quiet", action="store_true", help="exit code only")
    ap.add_argument("--push", action="store_true",
                    help="publish the verdict to the desk so it shows on the "
                         "cockpit banner (what the 21:45 job does)")
    args = ap.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")

    from .push_to_api import load_credentials
    base, token = load_credentials()
    checks = run_checks(base or "", token)
    verdict = verdict_of(checks)
    text = render_text(checks, verdict)
    if not args.quiet:
        print(text)

    # PUBLISH BEFORE MAILING. Owner, 20 Sep 2026: "we shd be highlighting that
    # on our dashboard if we are not able to action certian things so we can fix
    # it. observability and diagnostic is key."
    #
    # This check already knew the desk was broken — the first hand-run reported
    # the swing sleeve had opened 12 positions and closed NONE, 47 exit attempts
    # and zero reaching the broker — and said so only to a terminal. A verdict
    # nobody can see is not observability.
    #
    # Pushed FIRST because mail is the flakier leg (SMTP creds, a Lambda without
    # them, a full mailbox). The screen should not go stale because the mailer
    # had a bad night.
    if args.push:
        try:
            from .push_to_api import push
            if not base or not token:
                raise RuntimeError("no API credentials on this runtime")
            push("desk-check", {
                "label": "latest",
                "uploaded_by": "tradepro-desk-check",
                "artifact": {
                    "as_of_utc": dt.datetime.now(dt.UTC).isoformat(),
                    "verdict": verdict,
                    "n_broken": sum(1 for c in checks if c.status == BROKEN),
                    "n_warn": sum(1 for c in checks if c.status == WARN),
                    "n_ok": sum(1 for c in checks if c.status == OK),
                    # The whole list, worst first, so the banner can show the
                    # headline and the drill-down needs no second call.
                    "checks": [
                        {"lane": c.lane, "status": c.status,
                         "detail": c.detail, "fix": c.fix}
                        for c in sorted(checks, key=lambda x: _SEVERITY_ORDER.get(x.status, 9))
                    ],
                },
            }, base, token)
        except Exception as exc:  # noqa: BLE001
            # Same rule as the mailer below: failing to PUBLISH a failure is
            # itself a failure worth shouting about.
            print(f"WARNING: desk check could not be published: {str(exc)[:140]}")

    bad = [c for c in checks if c.bad or c.status == WARN]
    if not args.no_mail and (bad or args.always_mail):
        try:
            from types import SimpleNamespace

            from .email_digest import resolve_smtp_creds, send_email
            cfg = resolve_smtp_creds()
            if not cfg.get("smtp_host"):
                raise RuntimeError("no SMTP credentials on this runtime")
            n_bad = sum(1 for c in checks if c.bad)
            subject = (f"[TradePro] {verdict.split('—')[0].strip()}"
                       + (f" — {n_bad} lane(s) failing" if n_bad else ""))
            send_email(SimpleNamespace(subject=subject, text_body=text,
                                       html_body=render_html(checks, verdict),
                                       pdf_bytes=None), cfg)
        except Exception as exc:  # noqa: BLE001
            # Failing to MAIL a failure is itself a failure worth shouting
            # about — a silent alerter is the thing this file exists to
            # prevent.
            print(f"WARNING: desk check could not be mailed: {str(exc)[:120]}")

    return 1 if any(c.bad for c in checks) else 0


if __name__ == "__main__":
    raise SystemExit(main())
