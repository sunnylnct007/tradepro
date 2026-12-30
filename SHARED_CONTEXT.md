# SHARED_CONTEXT — cross-session handover board

**Purpose**: one file BOTH working agents (and the owner) read and update, so
neither session acts on a stale picture of the other's work. Repo-committed on
purpose: it travels with every checkout and survives context loss.

**Protocol**: append dated entries under your lane; never rewrite the other
lane's entries — correct them with a new dated line. Keep it under ~150 lines;
prune superseded entries when you update. No secrets (repo is PUBLIC).

**Lanes**:
- **DATA/PLATFORM session** — bar store, harvest lanes, IBKR connectivity,
  backend/API, desk infrastructure, deploys.
- **RESEARCH session** — strategy studies (pre-registered gates protocol),
  Research view, swing candidates, verdict logic.

---

## OWNER BASICS — read first, every agent, every session

Standing rules set by the owner. They apply to every agent and every lane.
Do not relitigate them and do not ask the owner to repeat them. Only the owner
changes this section; each rule carries the date it was set.

### 1. Live vs paper (set 2026-11-09)
- TradePro NEVER places orders on the live account. Agents do not prepare
  order tickets or order instructions for it either. The owner places every
  live order himself.
- Automated / algo placement goes to the PAPER account only.
- The live account is monitored READ-ONLY (positions, orders, balances,
  quotes), through whichever IBKR route works best at the time.
- For a live trade, an agent gives the details (symbol, strike, expiry,
  limit, size) and stops there.

### 2. Data harvesting and history (set 2026-11-09)
- TradePro harvests market data on a regular schedule and stores it in our
  AWS infrastructure, so history builds up over time.
- AWS is the source of truth for that history; a local machine is a cache.
- This history is what strategies are stored against and evaluated on.
  Harvesting is a core job, not a side task.
- OPTIONS data is harvested at regular intervals too, not only stock bars,
  using the OPRA subscription on the IBKR account. OPRA gives live quotes
  and no history, so what is not captured on schedule is lost.

### 3. Event blackout for option selling (set 2026-11-09)
- The existing rule stands: do not sell options across a stock's earnings
  release.
- It is EXTENDED to other known, scheduled events: elections, interest-rate
  decisions, and similar dated market events.
- Before proposing any new short option, check the calendar of known events
  between today and expiry and NAME any that fall inside. Never miss one.
- The default is to avoid the event (pick an expiry that clears it). But an
  event can also be an opportunity: it is weighed, not auto-rejected. If a
  trade is proposed across an event, say so plainly and state why the
  opportunity outweighs the event risk. The owner decides.
- Background: observation O4 below (the American election lesson).

### 4. Use market events and news (set 2026-11-09)
- Today we are not utilising market events and news at all. That is a gap
  to close, not an accepted state.
- Events and news are an input to trade decisions, on both sides: as a
  risk to weigh (basic 3) and as a source of opportunity (O3, O4).
- IBKR is a good source of news. Use it alongside the other feeds.

### 5. Diversification and sector cap (set 2026-11-09)
- Diversification is key.
- At any one time, exposure to a single sector must not exceed 40-45% of
  the book.
- Why that level: limiting a sector too tightly makes the book less
  productive, but exposing it almost completely to one sector, as we have
  done, is very dangerous. The cap is the balance between the two.
- Before proposing a new position, state what it does to sector exposure,
  and say so if it would take a sector past the cap.

### 6. Cash reserve and no naked puts (set 2026-11-09)
- When running cash-secured puts, keep some portion of the book in cash.
  For now the reserve is about $50K (set 2026-11-09). This is an
  indication, not an exact limit; the owner may revise it.
- Avoid naked puts wherever possible: a short put should be backed by cash
  that can take the assignment, not left resting on margin alone.
- Before proposing a new short put, state what backs it and what cash is
  left after it.

### 7. Use sector and exchange indexes, not stock price alone (set 2026-11-09)
- Today our analysis looks only at the stock's own price. That is not
  enough; we should be doing more.
- Leverage sector indexes and exchange (market) indexes to read how a
  stock's movement correlates with its sector and the wider market.
- That correlation is an input to the decision: a view on a stock is given
  alongside what its sector and the market index are doing.

### 8. Everything new or changed is exposed over MCP (set 2026-12-08)
The owner reviews the desk through another agent, and an agent cannot read a
screen. Owner, 8 Dec 2026: "ensure any new thing is exposed via mcp" and "all
these functionality we adding or modifying should be exposed via MCP".
- A feature is not done until an MCP tool returns what the screen shows: the
  numbers, the reasons, and what was left out and why.
- A change to an existing feature updates its tool in the same PR (new fields
  passed through, the docstring says what changed).
- A study is not registered until it is in the evidence register
  (`get_research_studies`), pre-registration included.

### Owner observations — general tendencies, NOT hard rules
What the owner has seen hold in general from his own trading. They may not
be true for every trade. Agents weigh them when finding and judging trades;
they are not vetoes and not guarantees. Dated as set.

**Every observation here is a THEORY until the data says otherwise** (owner,
2026-11-09). We should hold enough harvested data (basic 2) to validate each
one. Each observation carries a status — UNTESTED, SUPPORTED or NOT
SUPPORTED — and, once tested, a pointer to the study that decided it.

- **O1 (2026-11-09) — post-earnings drops in good names recover.**
  Fundamentally good stocks that fall after earnings tend to recover,
  typically by the next month or so. The recovery can be slow.
  Owner's examples: ACN and IBM. GOOGL fell and is now on its way to
  recovery as well.
  Status: UNTESTED.
- **O2 (2026-11-09) — a big earnings-day jump cools off.**
  If a stock moves up too far on the day after its earnings release, it
  tends to come back down a bit afterwards.
  Status: UNTESTED.
- **O3 (2026-11-09) — short-term trades ride market sentiment.**
  Most short-term trading is impacted by market sentiment.
  The sentiment then goes away, but while it lasts it gives short-term
  traders a massive opportunity.
  Status: NOT SUPPORTED as a buy‑the‑sell‑off rule — SELLOFF_PLAYBOOK_GATES_V1
  (10 Nov 2026): 4,143 trades, edge vs a same‑stock quiet‑day null +0.36pt @20,
  −0.96pt @40; sign flips across time×symbol cells. The one place an edge
  showed is the HIGH‑BETA tercile (+2.16pt @20) — see basic 7.
- **O4 (2026-11-09) — market events, sector events and news are key.**
  Market events, sector events and news matter a great deal to outcomes.
  Owner's lesson: we missed the American election completely. It gave a
  major blow to AI stocks (they are recovering), yet the date was known
  well in advance — we should not have entered short put options across it.
  Status: SUPPORTED on the sell‑off half — SELLOFF_PLAYBOOK_GATES_V1 S2: a
  10%‑OTM 21‑session put sold INTO a sector sell‑off expires worthless 86% of
  the time vs 96% on a quiet day (−10pt, worst breach −70%). The events half
  is now enforced by the events calendar (basic 3).

---

## 2026-11-09/10 — LIVE READ-ONLY LANE IS RUNNING; UNIVERSE CUT 956→84; TEN SCREENS + COMPARE LANE DELETED

Read OWNER BASICS above first; this section is what changed in the system to honour them.

**Live account (basic 1).** `tradepro-live-risk --push --email` reads the live book
through IBKR Flex, judges each short put on the **effective basis** (strike − credit)
and **hold‑to‑expiry P&L**, NOT the option mark (the old 2× rule flagged 13 of 18 on a
book where 6 were above basis; owner: "is not a real evaluation"). First real run
10 Nov 08:51Z. The mark and the hold‑to‑expiry figure are BOTH shown on the Live
screen (`/desk?view=live`) and in the `[LIVE]` mail; the gap between them is time
value, and reporting the mark alone had overstated the drawdown roughly threefold.
(No account figures in this file: the repo is public.)
Credentials come from Secrets Manager `tradepro/ibkr-flex` (keys `token`,
`positions_query_id`) — env vars override. **Trap:** `secrets.get_secret()` prefixes
`/tradepro/` (leading slash); the API's secondary secrets have no slash → use
`secrets.get_json_secret("tradepro/ibkr-flex")`. Nightly lane
`com.tradepro.live-risk` (Mon–Fri 22:50 local, opt‑in
`TRADEPRO_AWS_PROFILE=<profile> install-launchd.sh --live-risk`) fails LOUDLY when the
Mac's SSO lapses; a scoped IAM key is the permanent fix (owner's call). Every mail
goes through `email_digest.labelled(LIVE|PAPER, ...)` — unlabelled mail cannot be built.

**Why every screen was stale (basic 2).** Universe widened 244→956 on 21 Sep; the
nightly 1d harvest went from 0.3 h to 12–61 h at ~48 s/symbol and landed the NEXT
afternoon. Now a `harvest` flag in `strategies/universe/tradeable.json`: 960 tracked,
**84 harvested** (31 exchange/sector/asset ETFs + live book + stocks round‑robin across
the 11 GICS sectors from `api/universes/sp500`). `universe_symbols()` returns the
flagged set by default. Owner toggles on `/universes?name=harvest` (INCLUDE=on,
EXCLUDE=off; `tradepro-universe-sync --push` re‑ingests the file). 5m lane scope =
candidates ∪ flagged (it previously skipped OPTIONS, so 13 of 19 live names had no
intraday bars). First 84‑name harvest: 10 Nov 21:30.

**Deleted (owner: "no more confusing screens").** Desk views decide, scan, risk,
screeners, news, watchlist, quote, simulation, scanner, daily‑screener, plus
`com.tradepro.worker`/`refresh.sh` (tradepro‑compare ran 23 h for the Decide screen).
`DESK_VIEWS` == the rail. **Open ruling:** the legacy app under `/` (scanner, signals,
simulations, strategies, paper‑live, backtests, charts, health, admin, help).

**Also fixed:** CSS `--surface` was never defined (modals rendered transparent);
`install-launchd.sh` lost its opt‑in lane installs in #354 and they were restored in #359.

**2026‑11‑10 (later) — LEGACY APP DELETED; EVENTS CALENDAR LIVE (basic 3).**
- Owner ruling: the app under `/` is gone (#361) — only `/desk`, `/universes`, `/settings`
  remain; old paths redirect to the cockpit. Do not resurrect a page; build it as a desk view.
- **Known events are one module, `tradepro_strategies/events.py`** (#362). It reads the
  EXISTING `earnings_calendar` and `catalysts` stores — no new table. Market‑wide events
  (FOMC, CPI, jobs, elections) are `catalysts` rows with the reserved symbol **`MARKET`**;
  seed = `strategies/events/market_calendar.json` → `tradepro-events-sync --push`. Seeded
  today: FOMC decision days through Dec 2027 + the 2028 election. **CPI/jobs NOT seeded**
  (bls.gov blocks automated reads) — add from bls.gov/schedule/2027 via Settings → Catalysts,
  symbol MARKET, kinds `cpi`/`jobs`.
- Every short‑option row (options screen, puts board), every live‑book put and call, the
  `[LIVE]` mail and MCP `get_events(symbol, days)` carry the SAME `events` block. Read
  `verified` first: an empty list is clear ONLY when both stores answered and the MARKET
  calendar is non‑empty; otherwise the gaps are named. Earnings stays a GATE; other events
  are a named WARNING — weighed, not auto‑rejected (basic 3), the owner decides.
- New event kind = three sites: `events.KINDS`, `EventChips.ICON`, the Settings form list.

**2026‑11‑10 (evening) — PAPER P&L LEDGER (#364).** `GET /api/pnl/ledger` / `PaperLedger.cs`:
money = FIFO realised over BROKER‑CONFIRMED fills only (exec id or `recon:` blotter price),
per strategy/broker/currency; reconciler‑written fills (`assumed_via_*`, `standing_reconcile*`,
`reconcile-*`, `purge-*`, price 0) are `assumedFills` — counted, never money; orders with no
`strategy_id` are `unattributed`, their own line. No open/unrealised figure by design.
`PaperLedgerCard` replaced `PnlTruthCard` on Portfolio; MCP `get_paper_ledger`. A new
reconciler that writes fills must add its prefix to `PaperLedger.AssumedPrefixes` or its
fills count as money.

**2026‑11‑10 (night) — SELL‑OFF PLAYBOOK STUDY RUN (SELLOFF_PLAYBOOK_GATES_V1.md, frozen
first, ef7b0c03).** 133 clustered sell‑off episodes 2006–2026, 4,143 constituent trades.
S1 buy‑the‑sell‑off FAILS vs a same‑stock null (+0.36/−0.96/+1.34pt @20/40/60, cells flip).
S2 sell‑a‑put‑into‑it FAILS hard: 86% expire worthless vs 96% null — 3.5× the assignment
rate. S3 (basics 5/6, descriptive): the book you hold when it hits draws down −7.3% median
concentrated vs −4.7% capped‑45% vs −3.8% capped+20% cash (worst −51/−39/−31%). S4 (basic 7):
only the high‑beta tercile shows edge (+2.16pt @20). O1 stays as graded 29 Aug (recovers,
no edge). No entry rule ships. **Next:** name "sector ETF ≥8% off its 20‑day high" as a
risk on every short‑put row (the S2 base rate), via the same events block.

## Current truth — 2026-08-22 (evening)

### Store layout — CANONICAL as of 2026-08-22 (read this before touching data)
Three trees under `~/.tradepro/bar_cache/`, each governed by
`resolve_asset_class()` (no caller hardcodes a tree any more):

| tree | holds | notes |
|---|---|---|
| `us_etf` | **250** US-listed ETFs + single names | the everything-bucket for US; `us_equity` folds into it |
| `uk_equity` | **19** LSE ETFs (`.L`) | relocated 22 Aug; LSE calendar, not NYSE |
| `index_us` | US context series (^VIX, ^TNX) | zero-volume bars are legitimate here |
| `index_uk` | UK context series (^FTSE, ^FTMC) | LSE calendar — awaiting seed, see below |

Retired to `~/.tradepro/bar_cache_quarantine/` (reversible, NOT deleted):
the whole `us_equity` tree (proven 0 unique partitions after CAVA's IPO
month was migrated), 22 non-LSE foreign listings, 4 HK, 12 futures,
4 indices, 9 crypto. **`us_etf` now contains zero non-US symbols.**
Audit end-state: clean except 30 known relic bars in SWDA.L 2010.

### S3 is now the SOURCE, local disk is a cache (22 Aug 2026, owner ruling)
Read-through is **ON**. A local miss downloads from
`s3://tradepro-bar-cache-108703420282/bar_cache/` and re-caches; the harvest
write-throughs on every partition write. The Mac is no longer the single
point of truth for market data. Verified by deleting a local partition and
watching the store restore it.

Config lives in `~/.tradepro/credentials` (`bar-cache-s3-bucket`), NOT in
plists — so every lane picks it up with no per-plist edit. Credentials fall
back to the scoped `bar-mirror` keys (read+write, deliberately no delete)
when boto3's default chain is empty, because the Mac's SSO session expires
and daemons would otherwise lose S3 silently.

- `TRADEPRO_BAR_CACHE_S3_DISABLE=1` forces local-only — **unit tests must set
  it**, or the credentials fallback turns offline tests into network tests.
- boto3 is now a CORE dependency. It was an optional extra, so the S3 path
  and the Secrets Manager path had both been failing silently for months.
- The nightly mirror lane still runs — write-through can miss if S3 blips,
  and the sync is the reconciliation sweep + staleness reporter.

### Data platform (DATA lane)
- **The parquet store is certified clean.** `tradepro-bar-cache-audit` (new
  CLI, weekly Sat 10:00 lane, reports ok/warn to run log) sweeps every
  partition. Wrong-venue poison found + purged 22 Aug: VLUE/USMV/QUAL/MTUM/STX
  1d in BOTH us_etf and us_equity trees held a wrong contract's series
  (VLUE flat 2536.93 zero-vol; STX in LSE pence). All 64 poisoned partitions
  re-sourced from IBKR and verified. Residual: 30 flags in SWDA.L partitions
  from 2010 (foreign, unharvested, in no universe) — documented, untouched.
- **Write-time guards**: NaN, isolated-spike, and NEW flat-phantom check
  (5+ identical zero-volume SESSIONS rejects the frame; daily-spaced only).
  Rejected frames are QUARANTINED (~/.tradepro/quarantine/ + run-log warn),
  never silently dropped. Shrink guard now allows a validated force_refresh
  covering every expected session to replace a larger poisoned partition.
- **One canonical tree**: writes go to `us_etf` only (us_equity write fork
  retired 22 Aug; directory still readable, deletion pending triage of its
  26 unique symbols — crypto/HK/LSE misfiles). Legacy yahoo cache still
  serves ~10 consumers (retirement blocked on an index asset-class for
  ^VIX/^TNX and a populated uk_equity store) — live-portfolio and
  equity-pipeline already migrated to the golden chain.
- **S3 mirror is current** as of 22 Aug ~13:00 UTC (was 1,042 files behind;
  manually synced; nightly lane has its own IAM keys, not SSO).
- **IBKR request volume**: ~200k/day → low thousands. Conid cache (+ US-venue
  preference fix — BA was resolving to BAE/LSE, 16 names dark), option
  months/strikes/contract caches, batched screener snapshots, RTH-gated C#
  harvester, delta-fetch + merge writes, harvest circuit breaker, US-only
  universe (dot + -USD excluded).
- **Wheel screen inputs un-darked**: dividend yield via ibkr→finnhub→yahoo
  (per-row source); OI capture lane nightly 22:15 (Yahoo throttle on this Mac
  still cooling as of 22 Aug). Options screen ~2,900 → ~700 req/run expected.

### Strategy scoreboard (RESEARCH lane — as reported 22 Aug evening)
- Wheel v3: DO NOT FUND. QDB: killed. Intraday S/R: killed.
- ICH entry filters (3 constructions): dead end, proven — gates failed.
- ICH exit v1: variant C (min-hold 20) beats spec on win rate AND return;
  variant B (+41% return) fails owner's win-rate floor.
- **ICH exit v2 (profit targets): FAIL — ~44% win is the family's ceiling.**
- **Mean-reversion v1: PARTIAL — 62.4% win, 4-bar median hold, 5 of 6 gates.**
  Ran with an IN-BACKTEST data guard, not against the cleaned store.
- Swing screen: settled-bar defect fixed (reads last settled session; schedule
  22:00 + 12:00 catch-up instead of 20-min recompute theatre).

---

## Open handovers

0. ⚠️ **THE BAR-CACHE UNIVERSE CHANGED ON 2026-08-22.**
   `ls ~/.tradepro/bar_cache/us_etf` went **286 → 250** symbols (futures,
   indices, crypto, foreign listings removed; LSE ETFs moved to `uk_equity`;
   the `us_equity` tree retired). Any study or screen that derives its
   universe from that directory produces **results that are not comparable
   across the boundary** — say so explicitly in any gates doc that spans it.
   The tree IS the universe, which is also why the fix was to move the junk
   out of the tree rather than filter it at the screen.


1. **MR v1 confirmation re-run — UNBLOCKED as of 22 Aug afternoon.**
   Research session's handover item 3 waited on the data-lane validator +
   clean store; both landed (see Current truth). Action: re-run the
   mean-reversion study against the store WITHOUT the in-backtest guard and
   diff vs 62.4%/4-bar/5-of-6. RESEARCH lane owns the harness; DATA lane
   certifies the store it reads. If results shift materially, the in-backtest
   guard did not match reality — say so loudly in the gates doc.
2. **Concurrent-session hygiene**: both sessions commit to `live-main` →
   push to origin/main (CI/CD deploys). Commit with EXPLICIT paths only;
   `git pull --rebase` if push rejects. Frontend is high-collision territory
   (desk redesign + chart work same day).
3. **Data screen**: grading now provenance-based (dominant stored source);
   "missing days" judged against a symbol's own coverage. If a screen number
   looks insane again, suspect the METRIC's denominator before the data.

## Owner action needed (needs ADMIN creds — the mirror key cannot do it)

**S3 stale-prefix cleanup.** The mirror IAM user (`tradepro-bar-mirror`) is
deliberately WRITE-ONLY — no `s3:DeleteObject` — so a compromised Mac cannot
wipe the backup. Good posture, but it means today's reorganisation left the
OLD layout live in the bucket alongside the new one. The retired data is
already COPIED to `retired_2026-08-22/` (31,174 objects), so this is a
tidy-up, not a rescue. With an admin profile:

    aws s3 rm s3://tradepro-bar-cache-108703420282/bar_cache/us_equity/ --recursive
    # then the 43 stale symbol prefixes under bar_cache/us_etf/ — the mirror
    # lane now LOGS the exact list each night ("STALE IN S3: …")

Until then a disaster-recovery restore would resurrect the retired trees.
Not urgent (nothing reads S3 — read-through was never enabled), but it means
the bucket is not yet a faithful mirror of canonical.

## Owner rulings in force (do not relitigate)
- **No horizon expansion.** IBKR leverage backlog (scanner API, /hmds,
  WebSocket, wider snapshot capture) is PARKED until the current stack proves
  itself. Spec v2: three products only.
- Win rate 34-35% is a no-go for the platform; MR family gate is ≥55%.
- Second IBKR data user: DEFERRED — collect market-hours `degraded` probe
  counts for a week first. Login discipline + pause button meanwhile.
- Verbatim-port rule: researched exit variants (B/D/C…) must never silently
  replace the live signal; adoption needs explicit owner decision + parity test.
- One source of truth: continue consolidation (waves logged in DATA lane's
  memory); no new stores, no local durable files.

## Update log

### 30 Dec 2026 (later) — GATED_DIP_PAPER_V1 step 3: the 5-session exit record

- Owner accepted the panic score FAIL and closed it: no variations, no re-weighting, score not stored.
- Step 3 built as the 5-session exit record only, no orders. New trade-log book `swing_5_session`: the swing
  book's own entries with the live exits or the close of the fifth session held, sold at the next open.
  Forward from 30 Dec 2026. New MCP tool `get_swing_exit_pairs(forward)` compares the two exits in pairs.
- Step 4 (paper orders, `gated_dip_ibkr`) is NOT started: the owner wants the 91 stored swing rows and the
  gate on/off split confirmed after the nightly run first.
- 29 Jan review list item 12: one provider for sector fund volume before any rule reads it. No work now.

### 30 Dec 2026 — panic score history test: FAIL, score dropped

- GATED_DIP_PAPER_V1 §10 item 2, run once as registered (notes committed first, 6e8836d4). **FAIL, 3 of 5.**
  Score 4 or 5: +1.16 pts excess, t 1.83 against a bar of 2.5 (1,964 trades on 226 dates). Oversold and
  volume add nothing (P5 −0.16 pts). Record: `strategies/PANIC_SCORE_V1_RESULT.md`.
- Owner: record it, drop the score, build nothing on it. The score is NOT stored on new trades. Step 3 is
  now the 5-session exit only and waits for the owner's word. `panic_score.py` is study support; nothing
  live imports it.
- Data fault found: sector fund volume in the bar store mixes Yahoo and IBKR rows (steps of 0.5 to 2 times
  at the joins, mostly 2025–26). Do not read fund volume from the store in any rule until it is one source.
- Trade list review list (29 Jan): item 11 added, estimated earnings dates treated as confirmed.

### 30 Dec 2026 — GATED_DIP_PAPER_V1 step 1 (gate columns) and the SPY 200-day check

- Swing rows in the trade log now carry `gate_date` and `gate_on` (SPY trending with medium or high volatility
  at the session BEFORE the signal). `strategy_trades.gate`, `spy_regime.gate_on`. The store fills an empty
  gate once (`StrategyTradeEndpoints`); after that it is frozen like the other labels.
  `get_strategy_trades(by="gate_on")`.
- SPY 200-day: `relative_drop` uses dividend-adjusted closes, `sector_washout` split-only closes. Each matches
  its study. No rule changed; both feeds now say which series they read (`spy_series`).
- Steps 2 to 4 (panic score test, recording, paper orders) are NOT built. Build only the step the owner names.

### 29 Dec 2026 (late) — GATED_DIP_PAPER_V1 registered (file only, nothing built)

- `strategies/GATED_DIP_PAPER_V1.md` is amendment 1 to SWING_MOMENTUM_REGIME_PIT_V1, committed as received
  before any forward trade. It replaces the 22 Dec draft, which never reached main.
- Confirmed for §8: the pullback lane's last confirmed fill (22 Dec) was a SELL. It has sent no buy since
  early November.
- Not started: step 1 (gate columns), the SPY 200-day check, the panic score test. The 29 Dec decision to put
  feed reliability first still stands until the owner says which goes first.

### 29 Dec 2026 (late) — paper book gaps: a held name keeps its daily bars; a name not bought says why

- **A held share left the harvest.** One US share in the IBKR paper account left the harvest list on 17 Nov
  while still held. Its daily bars stopped that day. The wind-down lane that owns it (`momentum_pullback_ibkr`)
  still asked about it every 15 minutes and answered "stored closes end 2026-11-17 … not trading on it", so
  no exit was judged for six weeks. The 5-minute harvest already adds held names; the daily one did not.
  `harvest_daily.scope()` now adds every US dollar share the paper account holds (`held_us_symbols`).
  London funds stay with the overseas step.
- **"The buying window has closed" hid a full lane.** The desk-verdict lane and the trend lane each hold 5 of
  their 5 positions (`MAX_CONCURRENT = 5`). Listed names with no order said only that the window had closed.
  `why_not_ordered` (in `paper/strategies/relative_drop.py`, used by all three order boards) now says
  "the lane holds 5 of its 5 positions (…); it buys again when one is sold". No rule changed.
- **Assumed fills.** The paper ledger's "assumed" fills are `fillOrigin = position-reconcile` rows: written
  when the broker's position moved and no execution was seen. They run from July to mid-December and are
  left out of money results on purpose. Nothing changed here.

### 2026-12-29 (evening) — LIVE SPREAD RUN: THREE RUN TIMES, RETRIES, ONE RULE FOR "OK", DARK-SPELL LOG

Owner approved 29 Dec: pause new studies and features until the price feed is reliable.

- **Run times** (ONE_SIGNAL_V1 section 3): 09:50, 11:30 and 14:30 New York; a half day runs the first only.
  The code's last slot moved to 14:30; the schedule itself is in ccit-infra.
- **Retries** (section 2): `spread_candidates_live.run_with_retries`. A run that priced under 90% of the names
  it asked for, or nothing, is published as it is and tried again 5, then 15, then 30 minutes later. The
  fullest try stays published; a worse retry never replaces it. No try starts more than 75 minutes after the
  first began. Inside these runs the start probe waits once (2 minutes), not 30 minutes.
- **One rule for ok**: `grade` / `log_status`. ok needs 90% of names priced; 75 to 90% is warn; under 75% or
  nothing is fail. Under 75% the artifact carries `warning` ("cannot say nothing available today"); nothing
  priced after the last try is `scan_failed` with the reason in the headline. `read_grade` is on every run.
  `trade_list` and `spread_candidates` (MCP) put `warning` and `live_read` first; the "live scan priced" desk
  check goes red on a warning. `run_log.graded` is the shared rule; the paper spread book uses it on its marks.
- **Reading more**: share prices go in batches of 25 (was 50); 4 pairs a side are priced (was 2), because a
  pair that passed on live quotes was ranked third by the estimate and never read.
- **Dark-spell log**: MCP `ibkr_feed_dark_spells(days)` reads the health check's run log and lists each spell
  (bounds are 15 minutes wide). 21 to 29 Dec: 18 spells, all inside the US session, 5 to 76 minutes each.
  The cause is still not established.
- **The 13:00 New York run on 29 Dec priced 16 of 90**: 74 names "rate_limited". About 2,100 requests went
  to IBKR during its 22 minutes, nearly all from the two 5-minute harvests (Fargate 248 names and the Mac 289,
  each every 10 minutes); IBKR answered "too many requests" 30 times. Share prices all came back that run.
- **First call on the session**: `ibkr_priority` (settings `ibkr_session_priority`, always with an end time,
  never believed past 45 minutes). The live run claims it for each try and releases it after. The intraday
  bar harvest checks before its first symbol and every 10 after and stands aside (logged ok, with "stood
  aside after N of M" in the summary); the next cycle fetches the rest. The nightly daily harvest ignores it.
  The Mac's harvest only obeys once the Mac deploy checkout has this code.
- **The claim was never written at first.** The settings store's PUT only updates a key that exists; the new
  key answered 404 and `claim` swallowed it. Found by writing one by hand during the 19:30 UTC run, not by a
  test. The key was created in production at 19:40 UTC; `ibkr_priority._put` now creates it on a 404, and each
  run's artifact carries `session_claim` (held / not written).
- **First real run, 14:30 New York on 29 Dec.** Try 1 (no claim, harvests running): 0 of 90, all rate
  limited, published as "scan failed ... trying again in 5 minutes". Try 2 (claim held, the Fargate harvest
  stood aside three cycles running): no "too many requests" at all, but the feed went dark mid-run, 3 waits,
  20 of 90 priced, 5 spreads pass; the list carried the warning. The API still sent 5,012 requests to IBKR in
  that 20 minutes against the run's own 21 snapshot requests: the paper spread book's 14:45 run had started
  inside it.
- **Taking turns**: `ibkr_priority.wait_until_free`. The paper spread book waits up to 20 minutes for the
  spread run, then claims the session itself (35 minutes, released in `finally`); a spread-run try waits up to
  30 minutes for the paper book. Whoever's wait runs out goes ahead and says so.
- **Who is sending**: `/api/ibkr/request-counts` now has `byKind`: requests and 429 replies per IBKR route
  (snapshot, history, unsubscribe, secdef ...) since the API started.
- Still open: why the feed goes dark. Not verified over a clean session yet.

### 2026-12-29 — LIVE SPREAD RUN: 50 OF 90 NAMES HAD NO SHARE PRICE BECAUSE EACH WAS ASKED FOR ONCE

- The 10:00 New York run priced 40 of 90 names; 50 said "IBKR served no in-session price for the share", scattered
  through the list (not one whole batch). Forty minutes later the same names answered with a last price.
- Cause: `Reader.read_spots` asked each batch once. The API repeats a cold share once after 1.5 s; when that is
  still empty the name was dropped for the run. Options already had a repeat; shares did not.
- Fix: names with no live price are asked again alone, up to 3 times, 3 s apart, stopping as soon as a repeat
  brings nothing new (so a dark feed costs one extra request). `read.share_price_repeats` counts them. The
  start probe stays a single ask: it has its own waits. A prior close is still not a live price.
- Also: `desk_verdicts(symbols=...)` rows that cannot be judged because the daily bars stopped now carry
  `how_to_fix` naming `data_reload`. Names from the owner's IBKR screens and the day's movers are not on the
  nightly load unless they are in his stored lists; their bars stopped at the 9 Nov cut.
- Not verified in a real run yet. The reload guard refuses ranges over 10 days while the US session is open.

### 2026-12-28 (evening) — THE 13:00 NEW YORK SPREAD RUN PUBLISHED A DARK FEED AS A LIVE LIST

Owner: "TradePro only got usable quotes on 17 names and had none for 78, so that needs fixing."

- **What happened.** The IBKR health probe was ok at 18:00:53 UTC and dark from 18:30 (auth valid,
  no price served). The live spread run started at 18:00, read share prices, then every option
  request came back with no bid, ask or last. The run counted 80 names as priced, published
  status `live` with 80 rows "no put with both a bid and an ask", rebuilt the trade list with 78
  names as "quote missing", and logged itself **ok**. At 18:37 the API served no price for SPY
  shares either. One sign-out and sign-in at 18:37 did not bring prices back within six minutes.
  The option capture had stored two-sided quotes at 16:06 to 16:10 UTC, so the feed was good then.
- **Cause of the dark feed: not established.** It is the same state as 14 Dec (paper feed dark
  while the live login is in use elsewhere); nothing in TradePro's request counts explains it
  (market data lines 0 of 80 in use).
- **Fixed in the fast read** (`spread_live_fast.Reader`, `spread_candidates_live.run`):
  - a name is read only when IBKR puts a bid, ask or last on at least one chosen leg; rows of
    empty quotes no longer count as priced and no longer reach the trade list as this session's;
  - a whole request with no price on any contract, with the share price gone too, is a dark
    feed: wait 2 minutes and ask again, up to 3 times inside the 25-minute limit, with the run's
    one sign-out and sign-in;
  - still dark and nothing priced: the run publishes `no live prices` (as it does when the feed
    is dark at the start), with no trade list rebuilt on empty quotes;
  - dark after some names were priced: those are kept, the rest read `no_live_prices` with the
    time, `feed_went_dark` names them, and the run logs **warn**, not ok.
- **Not fixed here.** No run is made later in the session once prices return: the last slot is
  13:00 New York. The retry times in ONE_SIGNAL_V1 (not built) would cover it.

### 2026-12-28 — INCOME LEDGER CHECKED AGAINST IBKR ON EVERY MONITOR RUN

Owner, 28 Dec: "The income ledger is out of date." One income spread closed on 23 Dec was still
open in the hand-kept ledger (settings-kv `income_put_spreads_manual_trades`) on the 28th, and the
monitor was still raising TAKE_PROFIT on it. Nothing compared the ledger with the account.

- **Ledger corrected by hand** at the owner's instruction (status closed, close date, net debit,
  realised before commissions). The trade's details stay in settings, not here.
- **`income_monitor` now checks the ledger first** (`income_spreads.reconcile_ledger`), read-only:
  1. each open ledger trade against the live book's option legs (the `live-book-risk` artifact,
     i.e. the nightly Flex statement): `held` / `not_held` / `quantity_differs` / `not_checked`;
  2. the Flex trades report through `/api/integrations/ibkr/flex/trades` (one read a run, only
     when the ledger has an open trade).
  A trade the book no longer holds whose closing fills are ALL in the report is marked closed
  from the fills (`closed_source: IBKR fills`). One that is gone without them is a
  `LEDGER_MISMATCH` alert and its price alerts (take-profit, exit, gamma) are withheld.
  A part close is `quantity_differs`: flagged, never priced. No statement = unchecked, not agreed.
- **The fills report now states the days it covers** (`periodFrom` / `periodTo` / `periodName`
  from the statement header). On 28 Dec it returned zero rows and nothing said for which days.
  **Open:** the period of the owner's Trades Flex query is not known until the first read after
  this deploy. If it is one day, a close is caught only if the monitor runs the next weekday;
  a longer period ("Last 30 Calendar Days") in IBKR Account Management removes that gap. That
  setting is the owner's.
- MCP: `income_monitor` and `income_ledger` both return `ledger_check` (book day, fills period,
  rows, mismatches, closes taken from fills). `income_ledger` says "unverified" when no check
  has been published.
- `POST /api/jobs/income_monitor/run` is allowed, so a ledger change reaches the desk without
  waiting for 22:15 UTC.
- Not done: ledger rows for the multi-leg positions the monitor lists as unmonitored (the
  owner's to record); the fills are not stored, only read.

### 2026-12-26 (evening) — QUALITY_SHOCK_RECOVERY_V1 RUN FOR THE FIRST TIME, WITH THE OWNER'S STRONG-FALLER ARM: ALL ARMS FAIL
- **The 8 Dec study had never been run** (no harness, no result). Built `backtests/studies/quality_shock_recovery_v1.py`; amendment 2 (`QUALITY_SHOCK_RECOVERY_V1_AMENDMENT_2.md`, commit 35bd80da, before the run) adds the owner's arm and three exits. The note that first defined the arm never reached the repo, so its readings (entry at the close of the day; gates S0 to S4 at 250 sessions) are the agent's, fixed in the amendment.
- **Strong fallers** (member 20%+ below its 252-session high and ahead of SPY over 1,260 sessions; 250-session hold; events from 2018): 1,296 events, +19.58%, +3.11 points over the same names on random dates, t −0.87, second half −2.88, −1.75 points against SPY. FAIL 2 of 5. From 2017: +2.62 points, −1.96 against SPY.
- **Exits from 2017** (comparison only): hold +19.17%, sell all at +30% +13.42%, sell half +16.30%; without NVDA, AMD, LRCX, FTNT, KLAC: +17.27 / +13.06 / +15.17. 52% of events reached +30%. The target lifts the win rate 70% to 74% and leaves the worst trade unchanged.
- **Shock** (120 sessions): +5.55 points, t 2.05, worst tenth worse than control: FAIL 3 of 5. **Slow fall** (250): +6.60 points, t 0.80: FAIL 3 of 5. **Quality proxy** (now testable on the SEC filing cache): no gap (+0.56 points). Per the 8 Dec file the idea is closed for shares.
- **Limits:** the price cache has no daily lows (E3 and the stop use the event close; no primary cell affected) and lacks most dead names.

### 2026-12-26 (later) — JANUARY_FALLERS_V1: FAIL (0 of 3)
- **Owner's request, registered first** (`strategies/JANUARY_FALLERS_V1.md`, commit 9641d108): S&P 500 members on the day, 20%+ below the 52-week high at the last close of December, bought equally, sold at the last close of January, 0.1% cost. Pass mark: +1.5 points over all members, t of at least 2, both halves positive.
- **Result** (`strategies/JANUARY_FALLERS_V1_RESULT.md`): 19 Januaries, fallers +1.19% against all members +0.57% and SPY +0.20%. Difference +0.62 points, t 0.89; +1.77 in 2008 to 2016, −0.42 in 2017 to 2026. The other eleven months together: −0.16 points a month. January ranks third of twelve (December and July are ahead); no month reaches t 2.
- **Delisted names:** the member lists include them, the price cache mostly does not (41% of members without a price in Dec 2007, 5% in Dec 2025). The gap flatters the rule and it still fails; the cleaner second half is the losing half.
- No rule, feed or paper lane changed.

### 2026-12-26 (afternoon) — DAILY BACKFILLS LOST A MONTH'S LAST SESSION; 41 NAMES BACK IN THE DAILY LOAD; PAPER TRADES GRADED AT EXPIRY
- **Fault found loading ANT.** A daily backfill of a past month asked IBKR for bars up to midnight UTC after the month's last session, and IBKR left that session out (ANT: 30 Nov and 24 Dec missing; reproduced on AAPL for June). The daily anchor is now one day later (`ibkr_web_provider._anchor`). The nightly load was not affected: it asks from "now". Any month backfilled before today may lack its last session when the month ended on a trading day; not yet counted across the store.
- **ANT backfilled** through the existing desk reload (Data screen "Reload data for a range", MCP `data_reload`): 5-minute bars complete from 20 Nov (its first session); daily reloaded after this fix deployed.
- **41 names back in the daily load** (owner, via Claude: "put the 40 missing names back in the daily bar load before mid-January"): the names the post-earnings feed signalled on in Aug to Dec that the 9 Nov cut switched off. `harvest: true` with `harvest_daily_only: true` in `universe/tradeable.json`; the 5-minute job leaves daily-only names out unless held or a candidate (`universe.daily_only_symbols`). Harvest list 240 → 281.
- **Paper trades graded at expiry** (`post_earnings_paper.grade`, run by the nightly post-earnings job): method of POST_EARNINGS_PUTS_FORWARD_GATES_V1 Line A, the bought put as POST_EARNINGS_PUT_SPREADS_GATES_V1. Premium: screen quote, then the free end-of-day history, then an estimate, each counted. Result is stored on the row (`detail.result`) and totals are on the artifact (`paper.results`), read with `get_post_earnings_puts`.
- **Owner rulings, 26 Dec:** the defined-risk version is closed, keep recording it beside the single put, no more variants. Tie-break by least volatile agreed.
- **Asked and answered:** all 350 put spreads of the bid/ask-judged price rule (+8.52% of width) had real bid and ask on both legs at entry; none was estimated.

### 2026-12-26 — POST-EARNINGS PUTS WITH A BOUGHT PUT BELOW (DEFINED RISK): FAIL
- Asked for by Claude through the owner, one version only. Pass mark registered first (f059913e). `strategies/POST_EARNINGS_PUT_SPREADS_V1_RESULT.md`.
- 288 trades (233 history on today's store, 55 forward): +2.97% of the money at risk, t 1.49 (needed 2), 77.8% won; both halves positive. **Real quotes for both legs, 110 trades: −6.81%, t −1.91.** Estimated 178: +9.01%.
- The estimate flatters the spread: real sold puts fetch 0.83 times the estimate, real bought puts cost 1.31 times. Estimates re-priced with those ratios: −2.49% over all trades.
- The bought put cuts the worst trade from −41.65% to −7.07% of the strike and takes the average from +1.44% to +0.14%.
- The August list of 229 trades was never saved and cannot be reproduced exactly (233 now). The January paper record holds both versions at real bid and ask. No rule changed.

### 2026-12-26 — POST-EARNINGS PUTS BACK ON PAPER FOR THE JANUARY SEASON (NO ORDERS); LATE PUBLISHING FIXED
- Asked for by Claude through the owner: restart on paper only, both versions, publish before the next US open with the strike from the latest price, at most one new trade a sector a day. The entry rule is unchanged.
- **Why it published late:** the Lambda rule ran at 20:45 UTC and the daily bars load at 21:30 London. Rule `tradepro-post-earnings-puts` moves to 23:30 UTC (18:30 New York in winter). The scan now names the session it expects and FAILS (`scan_failed`, exit 3, reason on the screen) when SPY's bar for it is missing; a name whose own bar is missing is listed with that reason and no strike.
- **Paper trades:** `strategy_candidate_log`, strategy `post_earnings_puts_paper`, read with `get_candidate_log('post_earnings_puts_paper')`. One row per report on the first day it signals, at most one new a sector a day (least volatile first; a passed-over signal may be taken on a later day inside the rule's five sessions). Each row holds the single put (bid) and the spread (bought put nearest 10% below the sold strike, at the ask). No orders anywhere. If the record cannot be read, no paper trade is taken that run.
- The feed is revived by settings (`parked_feeds = {"post_earnings_puts": null}`); the code default stays parked. Grading at expiry is not built yet: `backtests/studies/post_earnings_puts_forward_v1.py` is the method to reuse in February.

### 2026-12-25 — POST-EARNINGS PUTS FORWARD RECORD GRADED: MIXED. WON 85%, MADE ALMOST NOTHING. FEED STAYS PARKED
- Claude asked for the live signals of 30 Aug to 4 Dec to be graded without changing the rule. Method registered first (020c0a2e). `strategies/POST_EARNINGS_PUTS_FORWARD_V1_RESULT.md`.
- 136 published rows = 57 reports, 56 companies. 55 graded, 1 open (expires 31 Dec), 1 without later prices. Premium: 11 at the bid the screen recorded, 26 at a DoltHub end-of-day bid, 18 estimated.
- As published: 85.5% won, +0.24% on cash weighted by size (+0.08% unweighted, t 0.09), fifth-worst percentile −9.88%, worst −41.66% (a stock that halved; premium estimated, fall real). History test: 89.5%, +1.29%, −4.72%, −23.40%. Scored as the history test scores it: 83.6%, +0.32%.
- SPY over the same dates fell 3.74% on average (down in 53 of 55). 46 of 55 entries were 3 to 9 November. SPY was above its 200-day on every entry day.
- **Screen fault seen, not fixed (feed is parked):** 52 of 55 signals were published a session or more after the close they were calculated from; only 16 strikes were 8% to 12% below the entry-day price.
- **Store gap seen:** daily bars for about 40 of these names stop on 9–10 November (dropped from the daily load). Yahoo closes were used for 42 names, labelled in the result.
- No rule changed. Reviving the feed is the owner's decision.

### 2026-12-25 — SPY CASH-SECURED PUTS: PASS AS REGISTERED, BUT ONLY ON A LUCKY START DAY. NOT A RESULT TO ACT ON
- Owner asked: one-month SPY puts at 0.20 and 0.30 delta, sold at the bid, cash in T-bills, held to expiry; always against only above the 200-day; against holding SPY. Registered first (37d0e660). `strategies/SPY_CASH_SECURED_PUTS_V1_RESULT.md`.
- As registered (2020 to Nov 2026): 0.20 always 7.98% a year, 0.30 always 8.17%, SPY 13.11%. Return for the risk by half: 1.33 / 1.51 and 1.00 / 0.90 against SPY 0.40 / 0.89: both pass. Both 200-day versions fail the second half.
- **The pass is the start day.** The registered cycle lost 4.6% in March 2020; started on other January 2020 quote days, 5 of 10 paths pass at 0.20, 3 of 10 at 0.30, none gated, and one put loses up to 28% of the account. Worst fall on daily values 18% to 28% (SPY 34%); the month-end figure showed 4.45%.
- The second half (from mid-2023) holds on every path for 0.20 always. The 200-day rule does not help: SPY was above it when the 2020 fall began. No rule changed.

### 2026-12-25 — ONE ACCOUNT, FINAL VERSION: THE LIVE $1,500 MAXIMUM-LOSS LIMIT (REPORT ONLY, NO FURTHER VARIATIONS)
- Owner: "This is the final version: no further variations, whatever it shows." Registered first (17bbeabd). Addendum in `strategies/PUT_SPREADS_ONE_ACCOUNT_V1_RESULT.md`. Limit 5, one a day, one a sector, held to expiry.
- Live limit (skip a maximum loss above $1,500, 73 of 350; one contract): 74 trades, $2,158, t 1.97, worst fall $3,066, worst month Sep 2022 −$1,619.
- Every trade scaled to $1,500 of maximum loss: 82 trades, $6,405, t 2.91, worst fall $3,984, worst month Sep 2022 −$2,190. Fractions of a contract: a sizing reference only.
- Both lose in 2026 (−$902, −$583). No rule changed. Do not run more variations of this account.

### 2026-12-25 — THE 350 PUT SPREADS AS ONE ACCOUNT: 84 TRADES, $3,369, FALL FROM A PEAK $5,006 (REPORT ONLY)
- Owner asked: the 350 bid/ask-judged put spreads in date order, one contract each, one new a day, one a sector, limits of 3, 5, 10 and none. Registered first (da42aca8). `strategies/PUT_SPREADS_ONE_ACCOUNT_V1_RESULT.md`. No rule changed.
- Held to expiry: limit 3: 69 trades, $2,162, worst fall from a peak $5,824, worst month Jul 2026 −$5,383. Limit 5: 82, $2,978, fall $5,397. Limit 10 and no limit: 84, $3,369, fall $5,006, worst month −$4,257. All 350 with no rules: $50,204, fall $9,931, up to 35 open.
- Why so much less: the 350 are the same few names repeated (8 sector groups); one a sector removes 204, one a day 62. The 84 taken made +4.59% of width against +9.76 for the skipped (t −1.7). The ranking has no relation to the result. One $4,432 loss exceeds the whole profit.
- **Closing at half the credit is untested:** the quotes hold a spread's strikes on under one later day a trade (3 early closes). Needs daily quotes of open strikes. Review list item 10.

### 2026-12-25 — TWO HOLIDAY STUDIES: PULLBACK "FELL ALONE" FAILS; THE 350 PUT SPREADS ARE POSITIVE IN EVERY MARKET SPLIT
- Asked for by the owner's assistant. Both registered first (8169f843). No live rule, lane or trade-list check changed.
- **Pullback, fell alone** (`strategies/PULLBACK_FELL_ALONE_V1_RESULT.md`): members on the day, 2008 to 2026, 5,734 trades. +0.31% a trade after cost (t 4.88) but +0.08 points over the average member bought the same day (t 1.47), and 2026 carries 46.9% of the excess. FAIL. Fell with the market: −0.09. The cache lacks 33% of member-days in 2008 (2% in 2026), which flatters the rule.
- Against `quality_shock_context_v1` the sign differs (there, stock-specific 3% days did worse). Graded that study's way the sign still differs, so it is the event (a one-day 3% fall against the sector fund, against a five-session slide against SPY), not the grading. Which part of the event carries it was not tested.
- **Put spreads by market** (`strategies/PUT_SPREADS_BY_MARKET_V1_RESULT.md`): the 350 bid/ask-judged trades are positive in all nine groups and both halves of each, +7.20 to +10.21% of width. 267 of 350 had VIX above its one-year median. SPY at or below its 200-day: +9.17, t 1.92, mostly 2022. Fell alone: 49 trades. No verdict; review list item 9.

### 2026-12-25 — CALL SPREADS: THE TWO PUT LEADS DO NOT CARRY OVER (TOO FEW, AND LOSING)
- Owner asked for the bid/ask-judged test and the 2-times band on single-stock call spreads, same pass mark, rising and falling markets apart. Registered first (278eaff2). `strategies/CALL_SPREADS_PRICE_RULE_V1_RESULT.md`.
- 27,270 call spreads, 38 names. Bid/ask-judged: 52 kept, −2.48% of width at the bid/ask. 2 times: 87 kept, −5.74. Both under the 100 needed. Unfiltered −9.19 (t −8.72); the rule as it stands 266 at −8.74.
- SPY above its 200-day at entry: +5.91 (35) and −2.35 (62). At or below: −19.75 (17) and −14.13 (25). Small cells, no t of 2.
- Kept calls cost about twice what their past record said. Names are today's survivors (they rose), which cuts against calls. Review list item 8. Nothing changed.

### 2026-12-25 — BID-CREDIT PAPER RECORD (owner): EVERY PAIR THAT PASSES AT THE BID/ASK CREDIT, FROM MON 28 DEC
- Owner, 25 Dec: "Leave the live rule unchanged until 29 January, and keep the bid-price version first on the review list. From Monday, record on paper every spread that passes at the bid credit, with its similar-movers result."
- `strategies/BID_CREDIT_RECORD_V1.md`. Each trade list build (two live runs and the nightly one) lists the pairs that pass every part of the price rule when the credit is the bid/ask credit, with the similar-movers reading, and stores them in settings `bid_credit_record`, settled at expiry. **It changes no row and no check.** No orders.
- Read it with the `trade_list` tool: `bid_credit_passes` (this build) and `bid_credit_record` (stored, settled, wins, by similar-movers result).
- Review list: item 6 (bid/ask-judged rule) is marked first; item 7 is the 2-times band.

### 2026-12-25 — PRICE RULE ON REAL QUOTES, ADDENDUM 1: THE LOSS IS IN THE 1.5–2 BAND
- Asked by the owner's assistant after the first result; registered before running (01046d92); **no verdict, the FAIL stands, rule unchanged.** Same result file.
- Quote check (midpoint credit over 5 points outside the two legs' deltas) removed 8 of 1,213.
- Credit 2 times or more the average past loss: 452 trades, +4.96% of width at the bid/ask, t 4.72, halves +7.74 / +2.94. Credit 1.5 to 2 times: 753 trades, −1.17 at the bid/ask, negative in both halves. On the 29 Jan review list as a lead (fifth cut of the same quotes, surviving names).

### 2026-12-25 — PRICE RULE ON REAL QUOTES: FAILS AT THE BID/ASK, PAYS ONLY WITH A BETTER FILL
- Owner asked: of the real-chain stock put spreads (2019–2026, 29,470 trades), keep those that passed the price rule on the entry day with no earnings to expiry. Pass mark registered first (a5bd4c83). `strategies/PRICE_RULE_ON_REAL_CHAINS_V1_RESULT.md`.
- 1,213 kept. At the bid/ask +1.11% of width, t 1.77, halves +2.48 / +0.07: FAIL (t under 2). Halfway +3.70 (t 3.63) and midpoint +6.29 (t 5.21) meet the mark, which is not a pass: the source cannot show those fills. 2026 is −2.39 at the bid/ask. Unfiltered: −3.48.
- Lead for the 29 Jan review, no verdict: the rule judged on the bid/ask credit keeps 350 trades at +8.52, t 4.61, both halves and every year positive. The rule was NOT changed; the trade list stays frozen.
- **Section 5 of ONE_SIGNAL_V1 answered by the owner (25 Dec): "I think we shd capture trade executions".** The five paper lanes keep buying. No lane was touched.

### 2026-12-25 — ONE_SIGNAL_V1 REGISTERED: IT REPLACES THE 24 DEC "ALL CLEAR" REQUEST
- Owner's spec of 25 Dec: one table of credit spreads on live prices, three times a day, with a record. `strategies/ONE_SIGNAL_V1.md` holds it, what already existed, and the build record. **Build only what is there until the 29 Jan 2027 review.** The trade list's checks stay frozen.
- Of the 24 Dec request, items 1 and 2 shipped (#724, #725) before it was replaced; items 3, 4, 7 and the smaller items are dropped unless the owner brings them back. Owner said "yes make it" to the nightly ledger reconcile against the live account (Flex read): not built yet.
- Built: earnings dates. Funds on the scan list are all known as funds; one share class reads the other's dates; one company's next date stored as an estimate.
- Section 5 (no new paper buys on desk verdicts, rotation, pullback, swing, playbook) NOT acted on: it reverses the 16 Dec ruling to keep rotation running and stopping a lane is the owner's action. Asked.

### 2026-12-25 — "ALL CLEAR" REQUEST ITEM 2: READINESS TESTS DECISIONS (desk checks)
- Already existed and amended, not duplicated: the nightly `tradepro-desk-check` (Mac 21:45, mail + cockpit banner), `/api/data-readiness` (six dataset rows) and the Data page banner.
- New `desk_decisions.py`: Names rated (desk verdict rows that are CANNOT TELL), Live scan priced (last `spread_candidates_live` in the last session with status live), Levels checked (watcher checked in the last session, and no active level inside that session's daily range), Positions match (NOT BUILT: reads the live account, waits for the owner's word).
- `tradepro-desk-decisions --push` runs in the daily harvest right after the desk verdicts, publishes `today-setups/desk-decisions`, and mails only when a check is red. `/api/data-readiness` reads it: `verdict` becomes NOT READY (red) or NOT VERIFIED (a check could not look), `datasetsVerdict` keeps the six-row answer, `deskChecks` lists the four. Data page shows them. The 21:45 desk check carries the same lanes ("Decision · …").
- The level watcher now stores what it checked (`price_levels.watch`: time, ids, names with no quote, price sources). Until its first run on Mon 28 Dec, "Levels checked" reads not verified.
- Replay of 24 Dec as first published (36 CANNOT TELL, scan "no live prices"): red for both, in the tests. Live read now: names rated ok (62 after the half-day fix), live scan red.

### 2026-12-24 (late) — OWNER REQUEST "ALL CLEAR MUST MEAN THE DESK CAN BE USED" (8 items); ITEM 1 DONE
- Item 1, half day read as missing data. Cause confirmed: `desk_verdict.thirty_minute` counted a session complete at 60 or more 5-minute bars; 24 Dec closed 13:00 New York and has 42. Now `bars_needed(session)` takes the count from the exchange calendar that already existed (`UsEtfPlugin.expected_bar_count`): 60 of 78 on a full day, 33 of 42 on an early close. Dry rebuild of 24 Dec: 0 BUY, 36 WAIT, 26 NO, 0 cannot tell (was 36 cannot tell).
- Same assumption found and fixed: `intraday_setups` called a session final only on a 15:55 bar (now the session's own last bar, the helper `intraday_shadow.last_bar_start` already existed). Added 26 Nov 2027 to the early-close list.
- Same assumption found, NOT changed: `paper/market_hours.py` treats an early close as open to 16:00 (documented as deliberate); `news_ibkr_gateway` assumes a 16:00 New York close for its allowed windows. Already correct: live spread run (10:00 run only), paper spread book (ran 17:05 UTC on 24 Dec).
- Items 2–8 not started. Already existing for them: price-level watcher (item 3), desk verdict record and backtest (item 4), `fix/live-scan-dark-retry` #722 (item 5, retry), #723 names the failing harvest symbol's cost (item 8). Item 6 needs the owner's word: it reads the live book, against the 19 Dec ruling.

### 2026-12-24 (18:30 UTC) — WHY THE AWS 5-MINUTE HARVEST REACHED 50 OF 247 NAMES
- Fargate log, 17:50 UTC run: one held London fund answered "Chart data unavailable" and its retries ran 17:51:45–17:57:17, 5 min 30 s of the 7-minute run. Held names are read first, so every run paid it. The other names took 1.75 s each (1 s is the pause), which is 432 s for 247: over the 420 s limit even with no failure.
- NOT the cause: the Mac copy (unloaded 17:49–17:59 UTC on the owner's word, AWS still got 48) or the shared request limit (212 IBKR requests in that run, 34 waited). The Mac copy is loaded again.
- `fix/aws-harvest-5m`: in the session lane a name is asked once with one 5 s wait, pause 0.25 s. The repair run after the close is unchanged.
- IBKR "too many requests": 36 at 16:55 → 450 at 17:49 UTC, flat while the Mac copy was off. Not explained.
- To check Monday 28 Dec: AWS runs finish all names. Only then may the Mac copy be unloaded for good.
### 2026-12-24 (17:10 UTC) — PAPER FEED DARK IN SESSION AGAIN; LIVE SCAN NOW RETRIES HARDER
- Feed dark 15:00–15:31 and at 16:00 UTC, fine at 14:00–14:45, 15:45, 16:30, 16:45. Status said authenticated, `established:false`, 0 of 80 lines, one 401 "No valid lb criteria" at 16:07. Same fault as 14 and 23 Dec.
- Ruled out for the 15:00 spell: the Mac news Gateway (it held the login at 13:31 and 16:15 UTC only). Not proven: the owner's live login sharing the data subscriptions; IBKR blocking us after "too many requests" (36 by 16:55, about 28,000 requests sent, most by the AWS 5-minute harvest).
- `fix/live-scan-dark-retry`: the live spread run asks every 2 minutes (was 5) for the same 30 minutes, and after the second dark try signs the API's IBKR session out and in once (pause 1 minute, resume after 25 s; skipped when another job holds a pause). The artifact carries `session_reset`.
- AWS 5-minute harvest: 0–48 of 247 names a run all session, also when the feed was fine. The shared 5-a-second limit makes it too slow for its 420 s. NOT fixed. Mac copy stays.
- AWS sign-in expired again mid-afternoon: API and Fargate logs not read.

### 2026-12-24 — FAST LIVE RUN: FIRST SESSION NUMBERS, TEST 1 NOT MET (LIVE_QUOTES_FAST_READ_V1 Part B)
- Dry run 14:33–14:45 UTC (Mac, not published): 80 of 80 names priced by stored ID, 0 lookups, 536 contracts in 22 requests, **678 s against the 300 s target** (share prices + ID and bar loads 131, option prices 229, judging 336).
- Fixed on `fix/fast-read-owner-names-never-cut`: the 80-name limit cut 14 owner names.
- Scheduled 15:00 UTC run published "no live prices" at 15:31: the paper feed served no SPY price 15:00–15:31, back 15:36. Cause not known. No scheduled fast run is measured yet; 24 Dec was a half-day with one run.
- AWS 5-minute harvest finished 0–13 of 247 symbols a run from 14:42 UTC; IBKR "too many requests" count 21 by 15:36. **The Mac 5-minute harvest stays loaded.**
- Run time not changed: the spec says report first. Part E not started. Detail in `strategies/LIVE_QUOTES_FAST_READ_V1.md`.
- 2026-08-23 evening (DATA): **cache.py retirement — the stated blocker was WRONG,
  and the real one is worse.**
  - "UK symbols cannot seed until Yahoo's throttle on this Mac clears" (22 Aug
    entry below) was never going to happen. The 429s were **self-inflicted**: our
    bar provider handed yfinance a bare `curl_cffi` session built for timeout
    safety, which replaced yfinance's browser-impersonating default, and Yahoo's
    bot detection answers a non-browser fingerprint with "Too Many Requests".
    Measured back-to-back in one process: no session → 5 rows; `Session(timeout=8)`
    → YFRateLimitError; `Session(timeout=8, impersonate="chrome")` → 5 rows.
    Fixed in 7fe1039. **Yahoo is available again for seeding — plan accordingly.**
  - Seeded as proof: `^VIX` 4185/4185 bars COMPLETE and `^TNX` 4182, both
    2010-01-04 → 2026-08-21, matching the legacy cache row-for-row. These were
    the two symbols falling back to legacy this morning.
  - **The REAL blocker: the canonical store has no adjusted-close series, and its
    `close` column silently mixes two conventions.** `adj_factor` is 1.0 for all
    271 symbols — it carries no corporate-action information. Worse, measured on
    SPY against the legacy cache: rows sourced from **yfinance are dividend-
    ADJUSTED** (median 0.26% from legacy adj_close, 14.4% from raw), while rows
    from **ibkr / ibkr_web are RAW** (0.00–0.09% from legacy raw close). Sources
    alternate by monthly partition, so one symbol's series changes convention
    partway through.
  - Size of the seam, i.e. raw-vs-adjusted gap by era (SPY): 2015 16.4% ·
    2018 11.2% · 2021 6.3% · 2023 3.4% · 2025 1.1% · 2026 0.26%. It shrinks
    toward the present, so recent short-hold signals are barely affected, but
    anything long-horizon crossing a seam is biased — SMA200, 52-week high/low,
    and any multi-year backtest. NOT a crisis for 4-bar Swing; DO check it before
    trusting a long-lookback result.
  - Consequence: `wheel_backtest_run` and `straddle_scan` read
    `load_cached("yahoo", …)` and prefer `adj_close`. Migrating them to the
    canonical store today would **silently swap adjusted prices for raw** —
    exactly the class of change DATA_CHANGE_LOG exists to prevent. Left on legacy
    on purpose. `market_context.py`'s import was dead and is removed (this commit);
    `compare.py` and `ibkr_bars.py` use legacy only as a visible fallback.
  - **To actually finish the retirement, someone must first decide the store's
    close convention and populate `adj_factor` for real.** That is the task; the
    Yahoo throttle never was.
  - Unrelated, pre-existing (NOT caused by this work): 3 failures in
    `tests/test_equity_risk_controls.py` (settled-bar / partial-bar cross), a
    pandas ValueError. Present on a clean tree too.
- 2026-08-23 (DATA): **SITE WAS DOWN 07:16–13:25 UTC. Read this before trusting
  anything dated 23 Aug.** db migration 065 (the IBKR x100 volume fix) rewrites
  1.6M rows and blew Dapper's 30s default command timeout, so it rolled back on
  every startup and the API refused to boot for six hours. Consequences for the
  research lane: (1) `ibkr_price_bars` volumes changed at **13:25:47 UTC**, NOT
  at the 4064d5c commit — the parquet store changed at commit time, so the two
  stores disagreed on volume units in between; anything computed off Postgres
  volumes this morning is in old units. (2) Any API-dependent job that ran in
  that window got an error page, not data — the refresh log shows it parsed the
  50x page. Re-run anything from that window. Fixed in b7f2183 (900s migration
  timeout + nginx no longer disguises a dead backend as a 401 password prompt).
  Also fixed: the worker heartbeat had not run since 17 Aug (uv resolved by
  guessing a path that does not exist here), aadc714.
  OPEN DEFECT, nobody owns it yet: `aws-redeploy` reported SUCCESS throughout
  the outage — a green deploy is not evidence the API is alive.
- 2026-08-22 (DATA): file created; data-platform truth + scoreboard as
  relayed by owner from RESEARCH session output.
- 2026-08-22 night (DATA): legacy cache.py retirement is now blocked only on
  DATA AVAILABILITY, not architecture. tradepro-refresh writes to the canonical
  store (resolver-routed) and no longer counts a legacy-cache SERVE as a
  refresh — it printed "10/10 refreshed" while writing nothing. UK symbols
  (BARC.L, ^FTSE …) cannot seed until Yahoo's throttle on this Mac clears;
  IBKR has no LSE entitlement. RE-RUN `tradepro-refresh --watchlist uk`
  when it does, then cache.py has only 2 read-only consumers left
  (wheel_backtest_run, straddle_scan) + the ibkr_bars fallback.
- 2026-08-22 evening (DATA): ONE-SOURCE-OF-TRUTH consolidation essentially
  COMPLETE — store reduced to three properly-classed trees (see table above),
  us_equity retired after proving 0 unique partitions, resolver now governs
  all routing, paper bus reads the canonical store (signal and fills finally
  agree — they did not before), index_us shipped so ^VIX/^TNX are golden.
  Legacy cache.py is down to ONE blocker: refresh.py UK watchlist wants
  UK SINGLE NAMES (BARC.L, SHEL.L …) which the store does not hold — the 19
  it holds are ETFs. Everything else migrated.
- 2026-08-22 late (DATA): Data screen fully sorted + deployed — one row per
  symbol (us_equity display twins retired; React key collision fixed),
  provenance-true provider column (all 243 ibkr_web/ok), chart stack (volume,
  RVOL ×avg readout, SMA lead-in 310d, VWAP, RSI pane, ⛶ maximize), 5m/15m/
  30m/1h DERIVED from 1m server-side (never stored). New symbols seeded gold:
  SNDK, RKLB, ARM, GFS, SKHY (SK Hynix ADR — owner was right, listing is
  real; verified vs Finnhub to the cent). HXSCL dead. Legacy-cache Wave 1
  COMPLETE: MCP analysis tools ×4, run_backtest, build_high_beta, worker now
  golden-first via ibkr_bars.golden_daily (ensure_cached-compatible).
  Hygiene note for either lane: harvest health POSTs are fire-and-forget —
  3 of 5 new-symbol records dropped silently once; deserves retry-once+warn.

---

## 2026-08-22 (late) — RESEARCH lane

**⚠️ FOUR SYMBOLS STILL WRONG-CONTRACT ON DISK.** The wrong-venue purge covered
STX (now clean). It did NOT cover **MTUM (31), QUAL (34), USMV (26), VLUE (15)**
— counts are phantom bars, an unchanged close on ZERO volume. Evidence:
MTUM sat at 5,730–6,000 on volume 9–309 through June 2026 then printed 328.10
on volume 10,744 the next session; VLUE sat flat at exactly 1,861.00 on volume
zero for consecutive days in Feb 2023. Both `src=ibkr_web`. A write-time guard
does not help partitions already on disk.

**THE QUALITY TEST WAS WRONG IN BOTH DIRECTIONS.** Max-vs-recent-median ratio
falsely condemned **BILL** (genuinely fell $256.90 → $40 on 1.3M shares) and
**VIXY** (decay is what a VIX futures ETF does), while any threshold loose
enough to spare them would have cleared MTUM. A second attempt — "far from the
price level AND thin volume" — condemned **MU** for having risen 10x, because
old bars are legitimately cheaper and quieter. What separates them cleanly is
the zero-volume-unchanged-close count (MTUM 31 / QUAL 34 / USMV 26 / VLUE 15
vs STX 1, AMD 1, everything else 0). One implementation now in
`strategies/tradepro_strategies/universe.py`; the three near-copies are gone.

**THE UNIVERSE IS NOW DEFINED, NOT INFERRED.** `strategies/universe/tradeable.json`
— 266 scanned → **89 included**. Criteria: price ≥ $5, median turnover ≥
$10M/day, ≥ 500 sessions, ≤ 4 phantom bars, ≥ 90% recent coverage. Encodes the
owner's "solid stocks, not penny stocks" as numbers. **No screen lists a
directory any more, and there is deliberately no fallback if the file is
missing** — that fallback was the bug. Every exclusion carries a reason
(`universe.exclusion_reason("HPQ")` → "$2.5M/day, below the floor"). Beta and
volatility tiers ship with it for suite runs; beta is tiered on the 1000-day
window because over 252 days XLP correlates −0.04 with SPY (semis are driving
the index) while IVV correlates 0.97 — a regime, not a property.

**PROTOCOL BREACH RECORDED.** MR v1 FAILED G4 (top-1% tail share 26% vs ≤25%)
and the Swing screen shipped anyway with no reasoning written down, while
momentum v3 / analog v1 / intraday dip v1 were all held to "passes every gate".
Now recorded in `MEAN_REVERSION_GATES_V1.md` and flagged to the owner as an
open decision. Its G5 figure (−12.5%) is also wrong — measured pre-`_tradeable()`,
true value near −22%.

**TWO STUDIES REJECTED, ONE PARKED.**
- *Momentum v3* (entry volume) REJECTED — the edge inverts pre-2020.
- *Intraday dip v1* (the owner's own idea) REJECTED — 66% win, **−0.41%/trade**;
  a −8% stop against a +0.5% target needs 94% to break even.
- *Analog evaluation v1* PARKED before running — wrong priority.

**BIGGEST DATA GAP FOR RESEARCH: intraday coverage.** Median **14 sessions** of
5m bars across the 89 names, **zero symbols with a year**. The owner's
in-and-out strategy is untestable until that changes. This is now the single
highest-value data request from this lane.

**Screens fixed today:** settled-bar off-by-one (`>=` → `>`) was publishing
yesterday's close on both screens; published evidence on both was measured
pre-`_tradeable()` and understated the worst trade by roughly half.

**UPDATE, same day — both items closed by the DATA lane, verified by RESEARCH.**
18 poisoned partitions across MTUM/QUAL/USMV/VLUE **and STX** re-sourced from
IBKR. Independently re-checked here: phantom count 0 for all five, zero
zero-volume bars, MTUM's range back to 131–345. **The universe's quality
exclusion class is now EMPTY** — those names are excluded on liquidity alone.

Why the original purge missed them: the flat-phantom detector required 5+
CONSECUTIVE zero-volume sessions, and these interleave with traded bars. The
data lane has adopted the total-count statistic plus a better one — **median
volume == 0 across a whole month**, which no traded US listing ever shows, and
which catches a wrong-contract block even when its prices move.

Deep intraday was **structurally unreachable**, not under-run: IBKR measures
`period` backward from now unless given a `startTime` anchor (never exposed by
the endpoint), and the provider declared max_history = 30 days for every
intraday resolution, so BarStore skipped it as out-of-range. Both fixed. Real
measured limits: 1m ≈ 6 months, 5m works at 12/24/36 months, 1h ≈ 2 years.

RESEARCH has requested **24 months of 5m** (not 12) across the 89 tradeable
names — every study this session has died on the time-split gate, and 12
months leaves ~125 sessions per half, too thin to conclude from. 15m/30m
declined: 5m aggregates up losslessly. 6 months of 1m requested next if there
is headroom, for one purpose — resolving whether the session low preceded the
session high, the ambiguity that forced the owner's dip strategy to be graded
pessimistically.

**The MR v1 re-run is deliberately HELD until the backfill lands**, so it is
measured once against a stable store. Three inputs moved at once (universe
definition, cleaned data, intraday depth); measuring twice would produce two
irreconcilable numbers, which is exactly what the 4-vs-8-bar hold discrepancy
already is.


---

## 2026-08-24 — the IBKR MCP connector TAKES THE MARKET-DATA SESSION

Recorded because it was misdiagnosed once already today.

The health probe reported `degraded — auth VALID but snapshot DARK (SPY served
no last/IV after warm-up retry) — market-data session contention`. It was
attributed to the owner being logged into the IBKR portal. He was **not**
logged in.

The actual cause was almost certainly the **IBKR MCP connector**, used from
this session minutes earlier to look up SK Hynix and TSMC contract IDs and
pull a year of KRX price history. That connector authenticates against the
same account and takes the same single market-data session TradePro needs.

Confirmed by re-running the probe once nothing was holding it:
`ibkr-health: ok — auth + live snapshot`.

**Operational consequence.** The known contention list was "the owner's portal
login, or another client". It also includes **any Claude session calling the
IBKR MCP tools** — which is easy to do accidentally while investigating, and
which looks identical to a portal login from the probe's side.

**Practical rule:** treat an IBKR MCP call as taking the trading session for
its duration. During market hours, and especially during the forward-test
window, prefer the stored bar cache or the Web API (`/api/integrations/ibkr/*`)
over the MCP connector. The Web API kept serving account state throughout —
NLV, positions and live marks were all available while the snapshot was dark,
which is why Swing was unaffected.

**What was NOT affected:** Swing. Signals come from stored daily bars,
positions from the Web API, and market orders need no quote. Verified end to
end while the session was dark: position seed succeeded, session completed,
exit 0. The options desk WOULD have been affected — it needs IV, greeks and
open interest from exactly that session.

## 2026-08-26 — ibkr-gateway RETIRED (data/platform lane)

Owner's call: "we dont need ibkr-gateway as we have webapi working." Verified
and done. `com.tradepro.ibkr-gateway` is `bootout`ed and its plist moved to
`~/Library/LaunchAgents/retired/` (reversible).

Why it cost nothing:
- **Nothing was listening on port 7500.** TWS/IB Gateway (the desktop app it
  talks to) was not running. The daemon sat in a reconnect loop — 50,331
  refusal lines since 25 Aug alone.
- **Last order it ever placed: 6 July**, seven weeks ago. Outbox spans
  18 Jun → 6 Jul, 149 outcomes, inbox empty — nothing stranded.
- **Reads** were already 100% Web API: the swing log says `position seed: via
  IBKR WEB API (no gateway)` on every cycle.
- **Writes** go via the OMS confirmed path by default — `T212OrderRouter →
  POST /api/oms/orders → ApproveAsync → PlaceMarketOrderConfirmedAsync`
  (IBKRClient.cs:1014). Verified live today: the daemon logs "orders route via
  the OMS push path" and `/api/oms/orders` returns 200.

**Bonus — this closes a data leak.** All 7,037 bad historical closes are
`source == "ibkr"` (this socket provider); **zero** from `ibkr_web`. The
corrupting write path is now gone, so the repair in ADJ_FACTOR_MIGRATION_PLAN
§7 is cleanup of a fixed population rather than an ongoing leak.

**Still owed:** `bar_cache/providers/ibkr_provider.py` (the socket bar provider)
is still in the provider chain and can no longer connect. It should be dropped
from the chain rather than left to fail and fall through — but that changes
provider order, so it wants the store session, not the middle of a forward test.

**A correction worth carrying:** I first concluded there was no Web API
execution path, having grepped only Python. There is one, in .NET. If you are
tracing execution, look at `PostgresOmsService.cs` and `IBKRClient.cs` — the
Python side only *pushes* to the OMS.

## 2026-08-26 — WHEEL SCREEN: 0 eligible was OUR BUG, not missing data

The desk showed "none eligible" with 67 of 82 rows blocked on *"IV-Rank
unavailable — cannot confirm the vega edge"* — while the SAME ROWS displayed a
vega edge (NVDA 1.21, SLV 1.21, XLF 1.46, TLT 1.07). Both cannot be true.

Cause was ordering in `cli/options_screen.py`:

```
1384  ctx = MarketContext(iv_hv_ratio = ... if ivr.available else None)
1405  evaluate(cand, ctx, ...)                  <- GATE RAN HERE (saw None)
1426  iv_solved = solve_iv_and_crosscheck(...)  <- solve succeeded HERE
1436  ivr = replace(ivr, available=True, iv_hv_ratio=1.21)  -> the DISPLAY
```

The 15 Aug "solve IV, don't just fetch it" work was correct all along; it just
ran after its only consumer. Fixed in 998fee7 — solve moved above `ctx`, exactly
one solve site.

**Measured before/after on the same three symbols:** 0 eligible → **2 of 3**
(SLV best, CSP $57.5, 26.6% annualised; XLF 10%/yr). NVDA now blocks on a REAL
reason — notional £15,354 over the £10,000 per-position limit.

**No thresholds moved.** A thin bridge still blocks (AMZN 0.61 < 0.95 is a
genuine rejection) and truly absent vega data still blocks. IV-Rank remains
legitimately `n/a` — the accumulated window is 12d against a 60d minimum, so
the BRIDGE is carrying the gate exactly as designed. It was simply unreachable.

**For the research lane:** any wheel/options result computed before 998fee7 was
graded with the vega gate hard-blocked on ~80% of rows. Re-run anything that
depended on wheel eligibility.

**Method note worth keeping.** 752 tests passed throughout. The solve, the gate
and MarketContext were each correct in isolation; only their ORDER was wrong,
and nothing asserted a relationship between them. The guard added is therefore
two-part — semantic (a populated ratio never yields "unavailable") and
source-order — and the ordering guard was VERIFIED to fail against the pre-fix
file before being trusted.

---

## 30 Aug 2026 — THE WHEEL SCREEN IS REJECTING ON FABRICATED LIQUIDITY

**For whoever picks up the options/wheel lane. Diagnosis only — nothing fixed yet.**

An external review flagged the wheel board as untrustworthy. I verified every
claim against the live API and the harvest logs rather than accepting them.
Most were right; two were wrong in ways that change the priority order.

### CONFIRMED, and it is the headline

The chain source has fallen back to yfinance, and its open interest is
fiction. From the 28 Aug screen run, blocking with "illiquid, bad fills":

    SPY   OI 194 < 250        QQQ   OI  46 < 250
    DIA   OI  12 < 250        IBKR  OI   2 < 250
    ACN   OI  28 < 250        MS    OI  16 < 250

SPY options are among the deepest markets in existence. An external check on
XOM put the same figure at 57 from yfinance against 7,570 live on IBKR, with
3,783 on the bid, and the spread gate likewise false (21.5% claimed vs 12.7%
real). So the liquidity and spread gates have been firing on garbage for at
least 44 hours and plausibly since bars_1m went down on the 21st.

THIS IS THE ANSWER TO "the screen rejects everything and I cannot tell if the
reasoning is sound". It was not reasoning. FIX THIS FIRST — every other item
below is secondary to it.

The IV/HV block is the one legitimate rejection (XOM 0.899 vs the 0.95 gate),
but IV also comes off the same degraded chain, so re-measure it before
concluding anything. Note that with every board name currently under 0.95 a
hard gate means nothing is tradeable at all; a graded version is the better
shape, but that is a design call, not a bug fix.

### CORRECTION 1 — "options_screen broken since 28 Aug, 44h" is mostly a weekend

It last ran Fri 19:59Z and exited rc=0. Only ~4 of those 44 hours are weekday
time. The readiness check applies a weekday adjustment to bars_1m ("121h of
them weekday time") and NOT to options_screen — the same false-alarm class
already fixed for the health probe in 3f252df.

The 37 CONSECUTIVE DEGRADED RUNS are real and are a different fault: the screen
runs fine, it is the OUTPUT that is degraded. Do not chase a scheduling ghost.

### CORRECTION 2 — bars_1d is a FAIL-OPEN MONITOR, and the harvest is innocent

Readiness reports bars_1d as "all 1 symbols covered — 0 from IBKR, 1 from the
yfinance fallback" AND usable:true. The harvest is fine: 28 Aug ran 244 symbols,
244 GOLD, 0 partial, 0 failed.

What happened is that the swing refresh at 09:30-09:31Z on 29 Aug did an
incidental single-symbol cache-miss fetch, and THAT stamped the lane telemetry
at 09:32:57Z. Coverage is computed against the run's own symbol count, so 1-of-1
reads as 100% and the dataset reports healthy.

So ANY ad-hoc single-symbol fetch silently overwrites the health of the entire
daily lane. That is a fail-open monitor over the dataset feeding every HV,
regime, Ichimoku and backtest figure — and it is why this passed three runs
without an alarm. Same shape as the 5 monitors found green while broken on
17-18 Aug.

Do NOT "fix the daily harvest". It is not broken. Fix the telemetry rollup so a
partial fetch cannot masquerade as a full-universe run.

### RETRACTED — "the book is out of sync" WAS NOT A DEFECT

I wrote this up as a bug on 30 Aug. It is not one, and implementing the
"reconcile the book" item below would DAMAGE the paper record. Correcting it
here because it is the kind of plausible-sounding fix another agent would act
on.

What I claimed: the board reports 1 open position (SLV) while the account holds
ten short options (AMZN, APLD x2, GOOGL, IBM, MRVL x2, PG, SKHY, XOM), so the
size and concentration gates compute against the wrong book.

Why that is wrong, per the owner: THESE ARE TWO DIFFERENT ACCOUNTS AND ALWAYS
WERE. `options_paper_position` is the PAPER wheel ledger. The IBKR account is
the LIVE one, traded BY HAND. TradePro places nothing into the live account —
"we are not placing any auto trade into live account". SLV is not a phantom; it
is a legitimate paper position. The two books are disjoint BY DESIGN and no
amount of reconciliation should make them agree.

And the gates were never gating the screen anyway: options_screen.py:1486
passes `capital_gates=False` — "the SCREEN answers 'is this a good trade?', not
'can I afford it?'". Capital limits bind only the autonomous paper wheel, which
is the split already specified in the project notes. `already_in_book:false`
for XOM is CORRECT for the paper account.

DO NOT point the paper ledger at live broker positions. It would merge two
deliberately separate accounts and corrupt the execution record being built
precisely because no platform provides that data for free.

WHAT IS REAL, stripped of the error: on 30 Aug the post-earnings screen offered
MRVL 195 PUT while the LIVE account was already short MRVL Sep18'26 195 PUT.
Nothing is broken — the paper system does not know about the live book and
should not — but someone reading candidates to place manually would want that
surfaced. That is an INFORMATIONAL overlay on the live account, clearly
labelled and never a block. A feature, and only if the owner wants it.

### RANKED

1. Repoint the option chain from yfinance to IBKR — unblocks trading
2. Stop incidental fetches overwriting lane telemetry — until then NO readiness
   verdict can be trusted, including the green ones
3. Apply the weekday adjustment to options_screen staleness
4. ~~Reconcile the book against get_ibkr_positions~~ RETRACTED — see above.
   The paper and live books are separate by design. Do not merge them.
5. Revisit the IV/HV hard gate (design call, after 1)

### UNRELATED, and DONE this session — index short strangle

8 markets live (SPX/XSP/SPY, NDX/QQQ, BANKNIFTY/NIFTY, GOLD), deployed to
Lambda and verified from the live function. Two corrections worth knowing if
you touch it:

* THE GATE WAS READING THE FUTURE. It filtered on the same day's vol close
  while entering at that morning's open. Corrected to a one-session lag; mean
  return fell 10-17% everywhere and SPY's worst day went -0.80% -> -1.89%.
  Every threshold tightened. India's 12.5 was already right.
* Thresholds are now COMPUTED, not chosen — largest gate admitting zero trades
  in any declared crisis window. It reproduces SPY's hand-picked 14 exactly,
  which is why it is trusted; it also caught that GVZ<=16 (my guess) traded
  through 31 sessions of the 2022 bear.

Six MCP tools now expose the suite (94 total). Also removed two tools that were
registered TWICE — FastMCP lets the last win silently, so the first of each
pair was dead code that still looked live.

---

## 30 Aug 2026 — OPTION PRICING: the chain is a PROGRESSIVE SNAPSHOT, read once

**For the options lane. Diagnosis only; owner has assigned the fix elsewhere.**

The IBKR session serving option data is `mode: paper`, `authenticated: true`.
It is NOT dark. The chain endpoint returns fields PROGRESSIVELY, and
`fetch_chain_g3` reads it exactly once.

Identical requests, same expiry, seconds apart, live against the deployed API:

    first probe:  6 legs   bid/ask 0   OI 0   IV 0    <- ONLY conId/strike/right
    call 1:       6 legs   bid/ask 6   OI 0   IV 0    <- bid/ask arrived
    call 2:       6 legs   bid/ask 6   OI 0   IV 0
    call 3:       6 legs   bid/ask 6   OI 0   IV 0

The first read carried nothing but contract identity — every quote field null.
The next read had bid/ask on all six legs. IBKR primes the snapshot on request
and serves it on a LATER call.

**THIS IS THE SAME SHAPE AS THE FILL BLINDNESS** (see
project_ibkr_fill_blindness_root_cause: "the blotter read asked ONCE, IBKR
primes it and says snapshot:false"). The chain path repeats it exactly: ask
once, get an unprimed response, give up.

It explains, at last:

* `chains_g3` logging "N leg(s) but none carried quote data ... returning None"
  and falling through to yfinance. Not a dark feed — an UNPRIMED one.
* Open interest that was inconsistent between identical calls minutes apart
  (SPY median 654, then 0, same expiry). Fields land on different calls.
* The 37 consecutive DEGRADED options_screen runs.

So the monthly-expiry fix committed earlier today (932c178) is real but
SECONDARY. The primary fault is that a single read of a progressive snapshot is
unreliable for every field, not just OI.

**SUGGESTED FIX** — treat an all-null chain response as UNPRIMED rather than
absent: re-poll once after a short delay, and only then fall through to
yfinance. Cheap, and it targets the mechanism instead of the symptom.

**TWO THINGS NOT ESTABLISHED, do not assume either way.** OI and IV never
arrived in any of these four calls, yet both DID come back earlier the same day
for the same names — so it is unknown whether they are genuinely unavailable on
a paper/no-OPRA session or merely slower to prime. And all of this was measured
on a Sunday with the market shut; cache behaviour may differ entirely with live
quotes. A Monday run distinguishes them, and that measurement should come
BEFORE any conclusion about entitlements.

---

## 30 Aug — the chain retry ALREADY EXISTS, and is capped at one. Do not add a second.

Follow-up to the progressive-snapshot diagnosis above. Before anyone implements
a re-poll, read this: **there is already one, and the Python path is not a
separate client.**

**There is ONE path to IBKR, not two.** `chains_g3.py` does not talk to IBKR — it
calls `GET /api/ibkr/chain/{symbol}` on our own API, which owns the session. So a
retry added in Python would sit ON TOP of the C# retry below, on the same
request, with neither layer owning the decision. Three layers of retry and a
worse pacing budget. Owner's ruling, 30 Aug: *"i still do not want 2 diff path of
data access ... one api shd be there for core data access"* — we already have
that; the fix belongs in the one place.

**`ChainEndpoints.cs` has primed since 2 August** and the cap is deliberate:

    // Same warm-up quirk as the spot snapshot above, live-verified 2 Aug
    var quotesResult = await ibkr.GetOptionSnapshotBatchAsync(conIds, ct);
    // One retry, not two (12 Aug): the second retry's extra snapshot
    for (var attempt = 0; attempt < 1 && QuotesStillCold(quotesResult.Quotes); attempt++)

So the defect is NOT a missing concept. It is an **under-tuned bound**, capped at
one to protect the pacing budget on 12 Aug — before anyone knew fields prime at
different rates. The measurement above shows bid/ask arriving on call 2 with OI
still absent by call 4, so one retry can never reach open interest.

**Two changes, one place:**
1. Raise the `attempt < 1` bound.
2. Make `QuotesStillCold` judge on OPEN INTEREST, not just bid/ask — otherwise it
   goes cold-to-warm the moment bid/ask land and abandons the field the wheel's
   liquidity gate actually rejects on. `GetOptionQuotesAsync` (caf5b4f) already
   polls until the answer stops improving and logs which fields never arrived;
   `QuotesStillCold` needs the same standard.

**Still unestablished, and do not assume either way:** whether OI/IV are absent
on a paper session or merely slower to prime. Everything above was measured on a
CLOSED SUNDAY. Monday's live run settles it. **Nobody should buy an OPRA
subscription to fix what may be a priming bug.**

---

## 30 Aug — the chain resolves by MONTH; IBKR needs the EXACT EXPIRY

Why the chain returns only ~4 strikes and cannot reach a 10% OTM put.

`ChainEndpoints` picks strikes nearest spot and resolves each with
`secdef/info?conid=…&month=SEP26&strike=…&right=P`. Measured on MRVL:
**52 of 56 strikes failed with `"No Contracts retrieved"`.** Only 212.5–220.0
resolved — the four nearest spot.

SEP26 contains FOUR expiries (0904, 0911, 0918, 0925). A month-level query is
ambiguous, and IBKR answers for the nearest weekly, whose listed strike band is
narrow. The far strikes are not missing from the market — they are missing from
*that* expiry.

Proof: the same 195 put resolves fine through an EXACT expiry. The live MCP call
used `483492393@SMART/OPT/SMART/20260918/MRVL/1` and returned conid 873598611,
which then priced at bid 3.30 / ask 3.70 / IV 57.2% / OI 2,472.

**Fix direction:** `GetOptionContractsAsync` should resolve by exact expiry, not
month. `maxStrikes` is NOT the problem — 20 and 60 return identical output
because the cap is applied before resolution and resolution is what fails.

**Consequence today:** the puts screen cannot price a 10% OTM put and says so on
the row rather than pricing the wrong contract (54d7654). That guard exists
because the first version silently priced a 5-day 212.5 put against a 30-day
194.96 target — real numbers, wrong contract.

---

## 2026-08-30 — the puts screen prices. Two of my own diagnoses above were WRONG.

MRVL now reads across, live from IBKR on the paper account:

    sell the 195 put, expiring 2026-09-25 (26 DTE)
    bid 4.45 / ask 5.00 · mid 4.72 · premium $472
    yield 2.42% on collateral · annualised 29.4%
    break-even 190.28 · IV 56.2% · delta -0.22 (22% assignment)

Verified end-to-end: priced by the CLI, pushed, served by the live API at
`/api/today-setups/post_earnings_puts/latest`, and rendered by the deployed
bundle (confirmed on the box — the UI sits behind basic auth, so CI green was
not accepted as proof).

### Correction 1 — "resolve by exact expiry, not month" was wrong

The section above concluded `GetOptionContractsAsync` had to stop querying by
month. It did not. `secdef/info` takes a **month** and returns every expiry
within it; the 52-of-56 strike failure was a missing `exchange=SMART` on the
`secdef/info` and `secdef/strikes` calls (bca6b43). With that one parameter the
chain went from **4 strikes (212.5–220.0) to 40 (167.5–265.0)**, reaching the
195 target. I had written the wrong fix direction into this file as if settled.

### Correction 2 — "OPRA is unsubscribed" was wrong, all week

IV, bid, ask and greeks are all served. The market-data probe returns the
*subscribed field set*, not the set you asked for, so a field absent from the
probe is not a field IBKR withholds. Several days of "we have an OPRA problem"
were spent on this. The owner challenged it repeatedly and was right each time.

### The two bugs that were actually left

1. **`maxStrikes=1` on the expiry-discovery call.** `availableExpiries` is
   derived from the legs the chain actually RESOLVED, not from a separate
   listing — so asking for one strike under-reports it:

       maxStrikes=1 -> ['20260904','20260911','20260918']
       maxStrikes=2 -> [..., '20260925']

   The 26-day expiry — four days from a 30-day target — was invisible, the
   nearest looked like 19 days, it missed the ±10-day tolerance, and the row
   reported no expiry near the target. **A limit created by my own cheap
   discovery call, not by the listing.**

2. **No poll for bid/ask.** Per IBKR's spec the first snapshot call for a conid
   is a PRE-FLIGHT that "will not deliver any data", and option legs are freshly
   subscribed the instant we resolve them. So the first read returns IV and
   greeks (computed server-side) with bid/ask still empty — giving up there
   produced "chain returned the leg but no bid/ask" on a contract IBKR quotes
   perfectly well. Now polls 4× at 2.5s.

Both in `post_earnings_puts.py` (9d15ad9). UI columns in 00f7443 — the API had
carried premium/yield/delta/IV since the pricing layer landed and the desk
rendered **none** of it, so the screen looked empty even once the data was there.

### Standing warning

The strike/expiry tolerance guards stay. They are the reason this took another
day instead of shipping a wrong number: the first pricing version silently
priced a 5-day 212.5 put against a 30-day 194.96 target. Real premium, wrong
contract. **A screen that prices the wrong contract is worse than one that
prices nothing.**

---

## 2026-08-31 — OPEN INTEREST WAS NEVER THE PROBLEM. The wheel screen works.

**The board went from 1 eligible of 82 to 18**, GOOGL among them at 15.1%/yr on
6,510 open interest. Nothing about the strategy changed; the inputs stopped
being wrong.

### Field 7638 IS open interest, on the PAPER account

This file and `IBKRResponseParser` both carried the claim that 7638 "was a GUESS
and it is WRONG ... not served on this cpapi session at all". **False.** Same
contract, same moment:

    paper cpapi, conid 904441116 (XOM 155P exp 2026-09-04):  7638 = "868"
    live account, option_open_interest:                      putInterest = 868

Two ordinary bugs, no entitlement issue, no OPRA problem:

1. **We dropped abbreviated numbers.** IBKR sends large values as `"9.21K"` and
   `decimal.TryParse` rejects it — exactly as it rejected `"57.2%"` for IV. So OI
   went null on the MOST LIQUID contracts, which are the ones a liquidity gate
   most wants to pass. Measured live, one chain call:

       XOM  [548, 868, 857, 759, 619, 119]   all parsed
       SPY  [null x6]        raw = "9.21K", "9.09K", "6.80K"

   Fixed in `DecLoose` (K/M/B) — 7e5abbc. After: **39 of 40 legs** carry OI,
   SPY 8/8, NVDA 22,500.

2. **We tested with the market SHUT.** OI served for **1 of 6** contracts closed,
   **11 of 12** open. The "intermittency" was a closed-market artefact.

Median OI across the board went **40 -> 385**. The old Yahoo capture read XOM at
58 against a true 868 and was doing most of the rejecting. Bid-ask is now the top
rejection reason, which is the signal we can actually verify.

### The one rule that would have prevented all of it

**An empty field from IBKR carries NO information.** It can mean not-yet,
not-entitled, asked-wrong, or genuinely absent, and those are indistinguishable
without independently-known truth. Every IBKR saga this month is the same error:
IV as `"57.2%"`, the chain at 4 strikes (missing `exchange=SMART`), empty bid/ask
(documented pre-flight), a missing expiry (our own `maxStrikes=1`), and now OI.

Establish ground truth FIRST, then probe. A probe with a known answer is
evidence; a probe without one is folklore.

### Provenance is what made it safe to change

`MarketContext.open_interest_source` + `cfg.oi_blocking_sources` (9c458d3,
corrected 52d34c5). OI may only REJECT when its source is IBKR; anything else
informs only and says so on the row. It refused to trust the Yahoo number in the
morning and trusts the IBKR one now, with **no code change in between**.

CAUTION: the first version listed `"g3_ibkr"` — a string invented rather than
read. The real label is `"g3"`. Guessing an identifier is the same failure as the
7638 comment, one layer down.

### FIVE cry-wolf labels walked back in two days

Every one fired so often it stopped meaning anything:

| Label | Fired on | Actually |
|---|---|---|
| `0G/216S/28B` harvest | 10 identical runs | counting a session that had not opened |
| `FALLBACK bars` | 73 of 82 rows | ONE agreeing Yahoo close in twenty |
| deploy-drift alarm | permanently | API only rebuilds for backend/frontend |
| "IBKR data is DARK" | after every restart | true, but self-inflicted by mid-session deploys |
| `force-refresh` "inert" | — | it served cache and reported GOLD |

**A channel that is always loud is the same as one that is silent.** The
materiality rule now used in two places (missing bars, mixed providers) is the
pattern: keep the detail, move the GRADE only when it matters.

### force-refresh was never broken — it failed QUIET

    ✓ TSLA   9/9 bars   🥇 gold   source=cache

...printed while IBKR was unreachable. Tick, GOLD, exit 0, bars untouched. The
grade was accurate (it grades what is ON DISK) but the RUN did nothing. IBKR
market data flaps every ~15 minutes (19:05 ok, 18:50 degraded, 18:35 ok), and the
run landed in a dark window. **This cost a wrong diagnosis reported to the
owner.** Now marked `!` with the reason, and the run log records `partial`
(681ff8b). Ordinary cache hits stay silent — deliberately narrow, so it does not
become the sixth cry-wolf.

### Traps found today

- **`tradepro-bar-cache-harvest --from ... ` with no `--symbols` covers TWELVE
  hardcoded names**, not the 244-name universe. It says `symbols=12` in the
  header, but "run the backfill" does not do what it sounds like.
- **`--force-refresh` WITHOUT `--ibkr-only` will overwrite IBKR bars with
  Yahoo.** I did this to TSLA while investigating (21 of 41 bars became
  yfinance, including a bar for an unfinished session) and repaired it to 100%
  ibkr_web. The script's own warning says exactly this. Use the guarded CLI path,
  never a raw `store.get(force_refresh=True)`.
- **Deploying restarts the API and kills the IBKR market-data session.** Two
  sessions deployed inside eleven minutes today. Worth a rule: no mid-session
  deploys unless the change is needed FOR that session.
- **The MCP connector also takes the market-data session** (one per account).
  Using it to establish ground truth is legitimate; doing so silently is not.

### Still true, and not fixed by any of the above

- The wheel's **v3 backtest verdict DO NOT FUND stands.** Today fixed the
  screen's INPUTS, not the strategy's mechanism.
- **IV-Rank reads `n/a` everywhere** — 18 days of the 60 needed. The IV/HV bridge
  is standing in, and says so.
- **Momentum's 19 candidates have never been reviewed** for evidence by anyone.

---

## 31 Aug 2026 (evening) — OPTIONS L4 GRANTED; the exit path never existed (data/platform lane)

**READ THIS BEFORE TOUCHING IBKR POSITIONS OR OPTION ORDERS.**

**1. Options permission went L3 → L4 in one evening.** Every call leg that
"failed silently" all week was IBKR correctly refusing a level-3 account:
short puts and spreads yes, **naked calls no**. Our order construction was
never at fault. The owner requested L4 and it was **GRANTED the same evening**,
so the strangle now runs as designed and the iron-condor rewrite is off.

Check `Settings → Account Settings → Trading Permissions` FIRST next time. A
refusal, like an empty field, carries no diagnosis — I inferred the tier from
the error text and stated it more firmly than the evidence supported.

*Consequence:* L4 restores the **UNCAPPED call tail**. Nothing now caps the
risk the vol gate exists to dodge, so the overnight tripwire matters more.

**2. IBKR POSITIONS LIE TWO WAYS.** Both fixed, both worth knowing:
- IBKR serves `/portfolio/{acct}/positions` from **its own cache** that never
  self-clears. Three puts were bought back, all three orders returned Filled
  with `remainingQty 0`, and positions reported them OPEN with byte-identical
  P&L for minutes. Use `?fresh=true` (invalidates first) for anything asking
  "did it close?".
- A **CLOSED position still returns, with quantity 0**, and we rendered it as
  open. Now filtered at the API.

This mattered beyond display: both option guards VERIFY against positions
before placing, so a stale read decided whether an order went out at all.

**3. TradePro could OPEN an option it could not CLOSE.** Every path assumed a
matched pair — `/strangle/close` buys BOTH legs, so on a put-only book it
would have BOUGHT A CALL we never owned. New:
`POST /integrations/ibkr/option-leg` (one contract; a BUY is REFUSED unless the
broker confirms we are short it) and `POST /integrations/ibkr/options/flatten`.

⚠ **`options/flatten` closes EVERY short option at the broker** — wheel and
hand-placed included. The strangle auto-close deliberately does NOT use it; it
matches configured markets and closes leg by leg.

**4. The profit target was PER LEG.** Harmless while only puts filled. With
both legs live, one leg hitting 50% decay would be bought back and leave the
other — the losing one — NAKED. Now judged on the pair's combined credit.

**5. Nothing linked a DECISION to what EXECUTED.** Owner asked "did the
strangle work or not" and the platform could not answer from its own records;
both numbers were reconstructed from the broker by hand. Migration **072** adds
placement + exit columns (all nullable); `POST /api/strangle-decisions/execution`
attaches on the decision's own key and **404s an orphan** rather than inserting
a fill with no reasoning. `partial` and `shadow` are stored separately — a
one-legged fill is a NAKED short, not a strangle.

**6. BUILT BUT NEVER WIRED, again.** `strangle_manual_trade` (migration 070)
had no reader, no writer, no MCP tool, so the owner's trade had nowhere to go.
Now `GET/POST /api/strangle-manual-trades` + `/summary` + 3 MCP tools. An audit
found 4 more tables with no backend consumer: `broker_ticker_map_suggestions`,
`risk_velocity_window`, `system_alerts`, `schema_data_migrations`.

**7. CI: two lambda deploys RACED.** AWS allows one in-flight update per
function; the loser left the Lambda a commit behind `main` — the exact drift
that workflow exists to prevent. Now serialised with a concurrency group plus
wait-then-retry.

**RESULTS, stated honestly.** 3 short puts closed **+229.11** (mark at close —
there is no executions endpoint for options and `avgPrice` is null). BANKNIFTY
manual **+396**. **ZERO strangles executed** — every US fill was put-only, so
none of this is strangle performance.

**STILL UNVERIFIED — needs an open market:**
- whether the **PAPER clone** picked up L4 (one 1-lot call at the open settles it)
- the **auto-close round trip**: parse → decide → place → confirm filled. Dry-runs
  against a flat book exercise the read path and nothing else.

**Traps for whoever picks this up:**
- The IBKR **pause is in-memory — a DEPLOY clears it** and steals the session
  back mid-portal-login.
- **Never smoke-test a mutating route.** I used `POST /options/flatten` as a
  liveness probe; it placed three real orders.
- Wait-loops must key on the **commit SHA**, not the workflow name — mine
  matched a previous deploy and called a not-yet-deployed route a failure.
- A **Python-only** merge produces no `aws-build-push`/`aws-redeploy`; watch
  `aws-lambda-jobs` instead or you will wait forever.

## 7 Sep 2026 (00:xx) — PER-SYMBOL WATCH FRAMEWORK LIVE; first session is TODAY

**8 symbols on the preearnings/SwingWatch board** (MU, SNDK, WDC, STX, NVDA,
MRVL, CRDO, PLTR). Engine `tradepro-preearnings-watch`: Lambda cron(0/5 8-21
MON-FRI) + Mac plist (shared settings-kv dedupe — no double alerts), IBKR-first
bars (store 5m→15m resample; yfinance prepost fallback, labelled), options
term-structure context from the chain capture, decision-first rows with named
reasons + what-changes-this triggers, MCP tools preearnings_status /
preearnings_evaluate / get_option_chain_context. UI: run Pre-Earn button;
symbol click opens the chart rail.

MU: WATCH (TOLERATED rollover) — armed 958 band reclaim / 1050 breakout
one-shot / gap guard ~890; print 2026-09-30 AMC owner-confirmed (phantom 9/21
row DELETED from earnings_calendar). Options: +9.7 IV pts event premium,
P/C OI 9.05, put wall 980-1000. NVDA + PLTR QUALIFIED watch; SNDK/STX/MRVL/
WDC/CRDO BLOCKED with exact reasons on-row.

TRAPS: settings-kv PUT stores the RAW BODY as value (do not wrap). A rarely-
touched symbol's first store read can be a stale partition — S3 read-through
refreshes on second touch (SNDK 1554→1740). Scale-invariance invariant in
docs/MULTI_SYMBOL_ARCHITECTURE_ADDENDUM_V1.md: engine lookbacks ≤63 sessions,
ATR-multiple thresholds only; owner-armed dollar levels exempt.

Budgets are PROVISIONAL_PAPER_DEFAULTS (swing $1k / core gap $2.5k / intraday
$300), account IBKR_PAPER. Earnings workstream CLOSED (Q3 + both vetoes
failed gates — do not re-raise). Funding gates 089a8ec await D1-D3.

## 8 Sep 2026 — the close job was blind to its own placements (ROOT CAUSE)

Four pairs opened 13:53Z were flattened at 14:00Z, seven minutes old. Same
shape as last week. Root cause was NOT the flatten logic:

  UPSERT keys on COALESCE(exchange_date, as_of)  -- the session TRADED
  SELECT filtered on as_of                       -- the session the gate READ

Migration 073 fixed the write path on 1 Sep and left the read path on the other
column. Identical on an ordinary Tuesday. 7 Sep was Labor Day, so US rows for
exchange_date 09-08 carried as_of 09-04; the close job asks days=3, its window
began 09-05, and EVERY US row fell outside it. It read zero placed rows against
four live pairs and flattened them. India was never affected — NSE traded 7 Sep.
Fixed at all THREE sites (row SELECT, /summary, and the upsert already correct).

Shipped today: e746679 select key · c49b048 close states its reason (the live
close printed no reason at all, which is why this took a week) · 31088ad live
desk P&L.

LIVE P&L now exists: GET /strangle-decisions/pnl, MCP get_strangle_live_pnl,
plus "Still open — live" and "Desk total" on screen. total is NULL when the
open half cannot be read — that is UNKNOWN, never flat.

Also learned: the IBKR option chain is EMPTY early in the session. SPY/QQQ
failed at 13:52Z (22 min after the open) with "NO strikes for conid" and
resolved fine at 15:39Z, same conids, same month. Not an entitlement problem.
GOLD (conid 51529211) still fails mid-session — separate issue.

OPEN / needs an owner call:
  - the decision log holds ONE row per market per session, so two round-trips
    in a day collide. Today SPX shows credit_actual from the 15:39 entry with
    realised_pnl from the 13:53 one. Blocks re-entry.
  - placement cron fires ONCE (13:52Z). Nothing re-enters after an exit.
  - 13:52Z is 22 min after the open, which is when the chain is emptiest.

## 2026-09-08 (evening session — swing σ + scout)
- SWING ENTRY IS NOW −2.25σ (was −2.5): pre-registered band study, `strategies/SWING_SIGMA_BAND_GATES_V1.md` + RESULT. Band C (−2.25..−2.0) FAILED the tail gate — do not widen further without a new gates doc. Trade records split at 8 Sep.
- Scout has a second lens: repeat movers (top-8 gainers ≥2 of last 5 sessions, above EMA20) — INTC-shaped V-recoveries. State in `preearnings_scout_state.movers_history`; thresholds in `preearnings_scout`.
- DO NOT clear `scout_last_run` casually: before commit 32c3c7d that froze the whole watch board for an hour (sweep outlived the 5-min tick and re-armed itself). Marker is now written BEFORE the sweep; sweep is store-only + 120s budget.
- Yahoo got throttled tonight from repeated batch calls; extras (NBIS/IREN/SMCI/CRWV/ROIV/SMR) ride yfinance and go last in the sweep.

## 2026-09-10 late — Koyfin direction (owner)
- Owner: move toward Koyfin-grade finished product ONCE signals are trusted; sequencing his call, not now.
- Shipped tonight: company profile block in every row expansion (name/sector/industry/staff, business summary, 52w range bar, analyst consensus target labelled context-only) + PEG in vitals. Data = key_stats cache, no new APIs.
- Phase candidates for the Koyfin push (NOT started): normalized compare charts (symbol vs SPY vs sector ETF overlay), sector heat strip, full-page symbol profile route (chart + financials + news + our signals history), watchlist screens. Sequence AFTER signal trust per owner.

## 2026-09-11 — swing execution was DEAD 9–11 Sep (fixed)
- T212OrderRouter rejected all non-MARKET orders at the top of _handle_approval. It doubles as the OMS transport for IBKR_PAPER/IG_DEMO, so every swing LIMIT entry was dropped: 208 orders, SHOP/DASH/BLK/SBUX/ARES/SWK. Guard moved to just before T212's own HTTP call. Tests: tests/test_limit_orders_reach_the_oms.py.
- IT LOOKED HEALTHY because the same runs mirror account positions and record EXISTING executions as ledger fills. To check this lane trades: GET /api/oms/orders/{id} and require a non-null brokerOrderId. Not logs.
- An OMS /approve 409 means EITHER idempotency dedupe OR a pre-trade refusal (system_state, RiskGate market_closed/size/velocity). Router now prints the reason and warns on refusal.
- Two strangle tests red on main (test_strangle_execution_link.py, KeyError 'body'/'partial'), from d7b1261 — flagged to tradepro-7f, not touched.

## 2026-09-11 — build/test discipline (my breakage, their catch)
- `npx vite build` does NOT typecheck. Use `npm run build` (tsc -b && vite build) before any frontend push. A green vite on untypechecked code blocked ALL deploys for 9h on 10 Sep (CandidatesView TONE undeclared).
- Run `uv run pytest tests/ -q` in strategies/ before merging to main. main is shared; a red build blocks both sessions.
- test_strangle_execution_link's 2 failures were NOT a regression: place_paper refuses for the first 20 min of a session (dc5b7a2), returning early with no POST and no `partial` key. Tests fail only during that window. Any new test driving place_paper MUST pin the clock. Fixed by tradepro-7f in #136.

## 2026-09-13 — the MCP connectors were never going to work (built the missing piece)

`TradePro-Web` / `tradepro-Aws` point at `https://tradepro.showsoldprice.com`
— the SPA origin, behind nginx Basic Auth. `/mcp` and `/sse` answer 401,
so tools/list never runs and Claude renders "connected, no tools".

Behind that there was nothing anyway: **the MCP server has only ever had a
stdio transport**, spawned by uv on the Mac. It works with the desktop link
and nowhere else. Not a config fault — a missing component.

Two wrong diagnoses got spent on this first. For the record:
  - NOT OAuth / stale registration / a per-chat toggle.
  - NOT a dead cloudflared. `~/.cloudflared/config.yml` serves openclaw +
    ollama only; tradepro.showsoldprice.com resolves straight to the EC2
    elastic IP (16.60.201.137). If it HAD been an orange-clouded tunnel,
    a dead cloudflared gives a 1033 page, not ECONNREFUSED.
  - The Saturday `Connection refused` was the box stopped for the weekend.
    `aws-scheduled-start.yml` is `50 12 * * 1-5`. Normal, by design.

Shipped 44e9aec on live-main (NOT yet on main):
  - `tradepro-mcp-http` — streamable-HTTP, read-only, `mcp` compose service.
  - Caddy routes `/mcp*` straight to it, bypassing the nginx Basic Auth gate.
  - stdio surface UNCHANGED; the Mac keeps all 113 tools.

READ-ONLY IS ENFORCED, NOT A CONVENTION. 12 tools stripped (113 → 101):
approve/reject_paper_order, set_paper_placement_mode, close_option_leg,
flatten_short_options, run_paper_session, apply_paper_override (has
FORCE_CLOSE), configure_paper_llm_gate, update_paper_strategy_config,
record_strangle_manual_trade, run_comparison, and ibkr_fetch_bars — that
last one needs the SINGLE IBKR market-data session the live desk holds.
Two startup guards abort rather than serve a surface we can't vouch for:
a stale MUTATING_TOOLS entry (= someone renamed a mutating tool) and a
mutating-verb tripwire. aws-build-push runs those tests BEFORE pushing
the image.

Auth = secret path segment: server answers on `/mcp/<token>`, 404s bare
`/mcp`. claude.ai's connector UI takes a URL and nothing else, so the
secret rides in the URL. Accepted for a surface that cannot trade —
do NOT widen the surface without replacing this with real auth.
GH secret `TRADEPRO_MCP_PATH_TOKEN` is set; it reaches the box via
`aws-set-env`.

NOT LIVE YET. Blocked on two owner steps, both needing creds this session
did not have (infoccit-admin SSO expired):
  1. `aws ecr create-repository --repository-name ccit-dev-tradepro-mcp
      --region eu-west-2` — aws-build-push FAILS without it.
  2. merge live-main → main, then aws-build-push → aws-set-env → aws-redeploy.

Endpoint inherits desk hours: **up only Mon–Fri from 12:50 UTC**. Owner
confirmed the weekend shutdown is deliberate and `aws-start` covers ad-hoc
access. Full runbook: `docs/REMOTE_MCP_ENDPOINT.md`.

## 2026-09-13 — I TOOK THE SITE DOWN for ~7 min deploying the MCP service

Sunday, markets closed. 13:36Z → 13:43Z. `/health` 200 again at 13:43Z,
all four containers healthy.

**Cause: a new compose service can take the WHOLE STACK down.** The EC2
role's `ccit-dev-tradepro-ec2-ecr-pull` policy scopes `ecr:BatchGetImage`
to a Resource LIST naming only the api and frontend repos. The new
`ccit-dev-tradepro-mcp` repo was not on it. Creating the ECR repo is NOT
enough — the instance role must be allowed to pull from it.

The pull was denied, and `aws-redeploy` runs
`up -d --remove-orphans --force-recreate`, which **tears containers down
BEFORE it pulls**. So the failure did not just skip the new service, it
left NOTHING running. 443 stopped answering — the exact symptom this
whole workstream started from, which is its own lesson about reading a
connection-refused.

Fixed so it cannot recur (commit on main):
  - `mcp` is behind `profiles: ["mcp"]`. Plain `docker compose up -d` —
    what every deploy runs — skips it. Start it explicitly:
    `docker compose --profile mcp up -d`.
  - caddy NO LONGER `depends_on: mcp`. The edge comes up and serves the
    site whether or not MCP is running; `/mcp*` 502s meanwhile.

STILL TO DO to turn the endpoint on (needs an owner with IAM write —
this session was denied the call):
  1. Add `arn:aws:ecr:eu-west-2:108703420282:repository/ccit-dev-tradepro-mcp`
     to the Resource list of inline policy `ccit-dev-tradepro-ec2-ecr-pull`
     on role `ccit-dev-tradepro-ec2-20260510220637811100000002`.
     NOTE: that role is terraform-managed — change it in TF, or the next
     apply reverts it and the endpoint dies at the following deploy.
  2. `docker compose --profile mcp up -d` (or add the profile to redeploy).
  3. Verify on the LIVE url: bare `/mcp` → 404, `/mcp/<token>` GET → 406.

Image built and pushed fine: `ccit-dev-tradepro-mcp:latest` is in ECR,
arm64, and the read-only surface test gated it. GH secret
`TRADEPRO_MCP_PATH_TOKEN` is set and now written to /opt/tradepro/.env.

## 2026-09-13 LATE — remote MCP endpoint is LIVE

Verified against the LIVE url, not CI:

  /health              -> 200
  /mcp                 -> 404   (bare path, no token — by design)
  /mcp/<token>  GET    -> 406   (bound and routing)
  /mcp/<token>  POST   -> 101 tools, ZERO mutating
  tools/call get_health -> real payload from http://api:5080/health/details

Connector URL is in the GH secret TRADEPRO_MCP_PATH_TOKEN; the full URL
is `https://tradepro.showsoldprice.com/mcp/<token>`. Update the EXISTING
`TradePro-Web` / `tradepro-Aws` connector entries — both still point at
the SPA origin and will keep failing until changed.

What unblocked it: the EC2 role inline policy
`ccit-dev-tradepro-ec2-ecr-pull` now lists the mcp repo. Starting it with
`--profile mcp up -d` did NOT recreate the other containers (they stayed
"Up 7 hours") — no second outage.

⚠ TWO THINGS THAT WILL BITE LATER:
  1. **The IAM change was made with the CLI, NOT terraform.** That role is
     TF-managed. The next `terraform apply` reverts the Resource list, the
     pull starts failing again, and the endpoint dies at the deploy after
     that. Put the mcp repo ARN in the TF module.
  2. `aws-redeploy` ran `up -d --remove-orphans` WITHOUT the profile, which
     would have removed tradepro-mcp on the next deploy. Fixed: redeploy now
     brings the site up first, then starts mcp best-effort — an MCP failure
     prints a warning and CANNOT fail the deploy or take the site down.

Endpoint still inherits desk hours: up only while the EC2 box is (Mon–Fri
from 12:50 UTC, or an ad-hoc `aws-start`).

## 2026-09-15 — terraform pipeline BACK, four-month gap closed

Owner ran the apply. `terraform plan` is clean both locally AND in CI:
"No changes. Your infrastructure matches the configuration."

The last two faults only CI could find:
  - `secretsmanager:GetResourcePolicy` — the provider calls it on EVERY
    refresh of an aws_secretsmanager_secret, even with no policy set.
    INVISIBLE locally: an admin profile has it implicitly, so the laptop
    plan was green while the deploy role died on the same config. "Works
    for me" is not evidence the pipeline works — dispatch it.
  - **Version skew.** CI pinned TF 1.7.5; state stamped 1.15.1 by local
    runs. `required_version = ">= 1.6.0"` allowed both, so nothing
    errored — they just resolved different providers. Local said "No
    changes"; CI said "4 to change" (random_password.rds, the RDS
    instance, the secret version, an access key) — ALL phantom, every
    attribute unchanged. Dangerous because a diff naming random_password
    + the db instance reads as a password rotation at a glance. CI now
    pinned to 1.15.1 and the two agree. Whatever writes the state sets
    the floor; bump CI and the local toolchain together.

Drift deliberately CODIFIED rather than reverted (owner call):
  - IMDS `http_put_response_hop_limit` stays **2**. hop_limit 1 confines
    instance-role creds to the host; containers need 2. Ours use static
    keys from .env so 1 was probably fine — not good enough to risk.
  - Auto-stop schedule stays **DISABLED**, now via `schedule_stop_state`.
    Start/stop is the aws-start / aws-stop workflows.

Also: `terraform apply` on push is GONE. Push plans and stops; apply is
workflow_dispatch only. The `aws-prod` environment has ZERO protection
rules despite the workflow claiming it gates on approval — still worth
adding required reviewers.

MCP endpoint verified again after all of it: 101 tools, zero mutating,
bare /mcp 404.

---

## 2026-09-16 (RESEARCH + DATA): desk-wide reanalysis — measured live, not recalled

Owner asked for a fresh read of the whole application. Every number below came
from the live API and the live OMS on 16 Sep, not from memory or a doc.

### The flagship is idle, and that is the design working
Last 40 days, per market: **26 evaluated, 0 traded, 26 declined** — SPX, XSP,
SPY, QQQ, NDX, GOLD alike. Live reason, verbatim:

    ^VIX 17.20 is ABOVE the 13.5 threshold — not a low-volatility day
    (trailing 25th pctile 16.01)

Under the trailing-quartile rule **16 of those 26 sessions would have traded.**
That is NOT a missed-opportunity figure and must never be quoted as one. The
quartile rule was rejected with evidence at index_strangle_paper.py:60-80 — it
fires ~25% of days in every era BY CONSTRUCTION, and in 2009-16 that meant
selling at a median India VIX of 16.7 while calling it low volatility, which is
exactly the era that lost -427/trade. 16/26 measures what the absolute gate is
SAVING, not what it is costing. VIX ran 14.3-17.8 all period; the gate is
waiting for a regime that has not arrived.

Minor drift to resolve: documented default is `VIX_MAX["US"] = 14.0`, the live
threshold is **13.5** via env override. One of the two is wrong.

### All P&L on the board is from trading AGAINST the gate
17 closed pairs, every one `shadow: true` (deliberate paper fills on refused
days). Total **+$191.54**, and it does not generalise:

    SPX  6 pairs  +207.47
    XSP  9 pairs    -1.92
    QQQ  1 pair     -8.28
    SPY  1 pair     -5.73

Ex-SPX the shadow book is roughly break-even. **17 pairs is not yet evidence
the gate is too tight** — and there is no pre-committed number that would make
it evidence. Set one before the sample grows, or it gets read as whatever the
board wants that week.

BANKNIFTY/NIFTY show 20 traded of 24 — notional only, no Indian broker.

### What actually transacts (live OMS, last 100 orders, 28 Aug - 15 Sep)
    T212_DEMO  ichimoku_equity             FILLED     19
    IBKR_PAPER mean_reversion_swing_ibkr   FILLED     12
    IBKR_PAPER mean_reversion_swing_ibkr   REJECTED   22
    IBKR_PAPER mean_reversion_swing_ibkr   CANCELLED  10
    IBKR_PAPER exec_path_probe             CANCELLED  30

- **A third of recent order volume is plumbing probes** (32 of 100).
- The 22 rejections are NOT the execution outage. All one day (2 Sep), all
  IWM, one cause — "No Trading Permission, Customer Ineligible" — retried 22
  times, **zero brokerOrderId returned on any of them**. One permanently
  unpermitted symbol burned 22 attempts. Needs a don't-retry-a-refusal guard.
- Every broker is IBKR_PAPER / T212_DEMO / PAPER. **Nothing is funded.**

### Scale vs evidence
~196k lines (93k Python, 46.5k C#, 56.5k TS), 130 test files, ~30 loaded
launchd agents, plus Lambda + EC2/compose + Postgres + S3 + MCP. Four plists
carry SUPERSEDED/STOPPED/PAUSED suffixes and were never removed.

13 pre-registered studies. Cleared their gates: mean_reversion_v2,
post_earnings_put_v2, short_strangle_india_v2. Failed or killed: wheel v3,
S/R levels, ICH S/R filter, ICH exit v1, ICH exit v2, momentum v3, Quiver
congress, earnings v2. The gate discipline is why no bad strategy has been
funded — but the standing result is **3 strategies past their own gates, 0
funded**, against a platform that keeps growing.

September's commits are ~80% repair: digest mails all falling back to plain
text, close recording 2 of 3 exits against the wrong round-trip, IBKR's
rejection reason truncated before it said why, a deploy script dying on
unquoted parens, a compose service taking the whole site down, Terraform CI
dead since May with RDS untracked.

### THE FINDING THAT BLOCKS EVERYTHING ELSE
FUNDING_GATES_V1's evidence window starts when failure-visibility is deployed
(done, 5dfa6f7, 5 Sep) **AND paper NAV equals the D1 figure**. D1 is still
OPEN, so **the 6-week clock has never started.** Every day D1 stays open is a
day the clock is not running.

Worse, the two interact: S1/S2 need >=10 consecutive placed-and-closed cycles
and >=12 cycles across >=3 markets in >=6 weeks — and the vol gate has produced
**zero** qualifying entries in 40 days. As written, **the strangle funding
gates are unreachable while VIX stays above 13.5**, however long the window
runs.

### D2 is severable — it is not on the critical path
Checked, not assumed: `YELLOW` appears ONLY in options_screen.py,
quant_engine/options/wheel_backtest.py and quant_engine/options/risk.py. It is
read by the wheel/puts sleeve. **Neither funded sleeve — strangle or swing —
reads it.** So D2 blocks the wheel (already DO-NOT-FUND on its own backtest),
not this book. Recommend striking D2 from the funding blockers, leaving D1 and
a scheduling call in D3.

### RESOLVED SAME DAY — D1 closed, D3 closed with it
Owner set **D1 = $150,000** on 16 Sep. Derivation, both sites of the figure,
and the consequences are in FUNDING_GATES_V1.md. Headlines:

* **D3 closed for free.** $150k is what the paper account already holds, so
  there is no NAV realignment and no paper reset. Had D1 landed elsewhere, D3
  would still be open.
* **D2 is NOT blocking** — `YELLOW` is read only by options_screen.py,
  wheel_backtest.py and options/risk.py. Neither funded sleeve touches it.
  Left OPEN in the doc because striking it is the owner's call.
* **The live swing sleeve moved 100,000 -> 150,000** (a 50% sizing increase on
  an auto-placing lane). Follows from D1 as the doc defines it; reversible in
  one word if a sub-allocation was meant instead.
* **credit_modelled was fixed before the window opened**, not after. Each
  expiry now prices at its own DTE. S3 on the monthly leg reads 94.7%; the
  weekly reads 45% because `iv_used` is a 30-day index applied to a 7-day
  option — a term-structure blindness, not a pricing bug. **Grade S3 on the
  monthly leg only** until the chain lane captures more than one DTE.

### Still open for the owner
Whether shadow cycles may satisfy the RELIABILITY gates (S1-S3, B2, B3 test
plumbing, and shadow fills exercise the identical path) — without this the
strangle gates are unreachable while VIX stays above 13.5; the 13.5-vs-14.0
threshold drift; and a cut list for retired lanes and probe jobs.


## 2026-09-16 (later, DATA+RESEARCH): the three follow-ups, in order

### 1. Shadow cycles now satisfy the RELIABILITY gates — owner ruling
S1, S2, S3, B2, B3 may be graded on shadow fills; **S4 may not**. The split is
the point: those five test PLUMBING (can it place, close, price, always exit,
report its own failures) and a shadow fill is a real paper fill at a real price
through the identical code path. S4 is the only gate asking whether the
strategy makes money, and grading it on days the gate refused to trade would
invert the strategy. Populations are already tagged `shadow: true` at source,
so the split is enforced by data, not by memory. Full reasoning + the standing
17-pair evidence is in FUNDING_GATES_V1.md. Without this the strangle sleeve
could run the whole six-week window with S1 reading zero.

### 2. The "13.5 vs 14.0 threshold drift" was NOT drift — it was a dead constant
Retracting my own 16 Sep finding: **the live 13.5 is correct and always was.**
It is computed by `choose_threshold` in index_strangle_sim — of a half-point
grid, the largest threshold admitting ZERO trades inside any declared crisis
window — and `test_thresholds_are_the_rules_output` already guards it.

What was wrong is that `index_strangle_paper.py` opened with

    VIX_MAX = {"US": 14.0, "INDIA": 12.0}

under a large evidence block, and **rebound the same name ~200 lines later**
from MARKETS. The first binding was dead from the moment the eight-market
config landed, and both its values were stale (US gates 13.5, India 12.5).
Nothing ever misbehaved — which is the danger. The most authoritative-looking
constant in the file contradicted the live gate, and a desk review read it and
reported drift that did not exist.

The existing one-definition test could not catch it: it reads the module AFTER
import and therefore only ever sees the LAST binding. The new
`test_vix_max_is_defined_exactly_once` parses the SOURCE with `ast` and fails
on a second module-level assignment — verified to fail on the old file
("assigned on lines [80, 292]"). Same lesson as ever: **grep the VALUE, not the
name**, and a test that reads the imported module cannot see a shadowed one.

### 3. The cut list was mostly imaginary — correcting the 16 Sep entry
Checked rather than assumed, and two of my three claims did not survive:

* **`exec_path_probe` is NOT a scheduled lane.** It appears in no plist and
  nowhere in the repo. The 30 cancelled probe orders were ad-hoc manual runs
  that already finished. There was nothing to cut.
* **No killed sleeve is still wired up.** I checked all ~30 loaded agents
  against the killed scoreboard (QDB, S/R levels, wheel, Quiver congress) and
  found no orphan. That claim was loose and is withdrawn.
* **The four retired plists were real** and are now gone from
  `~/Library/LaunchAgents`: the two `SUPERSEDED-BY-LAMBDA-2026-09-01`
  strangle lanes (their Lambda replacements are live in `lambda_handler.JOBS`),
  `paper-equity-ibkr.STOPPED-2026-08-22` and `paper-fx.PAUSED-2026-08-24`.
  None was loaded. MOVED, not deleted, to
  `~/.tradepro/retired-agents/cut-2026-09-16/` — reversible.

So the real surface reduction today is four dead files, not a lane retirement.
Worth recording precisely, because "we cut the probe lanes" would have entered
the record as a saving that never happened.


## 2026-09-17 (RESEARCH): the strangle's own chains are finally being captured

### The gap
FUNDING_GATES_V1 S3 is gradeable on the MONTHLY leg only, because the model
prices every expiry off `iv_used` — a 30-day vol index — and on a 7-DTE leg in
contango that overprices badly (XSP 15 Sep: weekly received 245.56 vs modelled
546 = 45%; monthly 94.7%). Fixing it needs a real per-expiry ATM IV.

**`option_quote_daily` held ZERO rows for SPX and XSP.** The two markets this
desk actually places had no captured chain at all — they were never in the
capture universe. SPY/QQQ were present but only ever near 29-36 DTE, because
the lane targets ONE DTE (`--dte 35`) and the expiry just rolls across days.

### The trap, measured not assumed
`MARKETS[m]["index"]` is where SPOT comes from. Against Yahoo on 17 Sep:

    ^GSPC   0 chain expiries     <- the `index` for BOTH SPX and XSP
    ^SPX   52 chain expiries
    ^XSP   43 chain expiries
    ^NSEBANK / ^NSEI  0          <- India, at any provider

A lane reusing `index` captures NOTHING for SPX and XSP and reports success.
So MARKETS now carries an explicit `chain_symbol` (None for India, on purpose —
a missing key would read as an oversight), pinned by
`test_chain_symbol_is_never_silently_the_index`.

### The design, and why the strangle set goes FIRST
`--strangle-dte 7,21` captures the strangle roots BEFORE the wheel walk. The
walk already runs **109 min against a 3h deadline** and backs off to the 300s
max pace under Yahoo throttling — doubling its DTEs would blow the deadline and
truncate the tail silently. Captured first, a deadline overrun degrades the
WHEEL tail (months of history) instead of the strangle data (none). The
strangle block shares the walk's rate-limit backoff rather than absorbing
limits and re-earning them 89 symbols later. Omitting the flag changes nothing.

### First run — mechanism proven, DATA NOT YET TRUSTWORTHY
Live run captured all six roots at both DTEs in ~45s, no rate limits:
^SPX 272 legs @7d + 165 @21d, ^XSP 126 + 47, plus SPY/QQQ/GLD/^NDX.

**But it was run with `--force` OUTSIDE the post-close window, and the IV is
not usable.** On the ^XSP 21-DTE ATM strike, call mid 16.12 vs put mid 5.48 —
C − P = 10.64 where put-call parity demands ≈ 0.18 — and the two legs' IVs
disagree 21.8% vs 7.6%. Each price is self-consistent with its own IV, so these
are quotes from DIFFERENT times: stale pre-market marks. That is exactly what
the capture-window guard exists to prevent, and I overrode it.

So: the plumbing is proven, the numbers are not. **The first trustworthy sample
is tonight's 22:15 in-window run**, which will overwrite today's rows on the
same primary key. Do NOT compute a term structure off today's rows.

Standing caution for whoever picks this up: Yahoo's per-leg `impliedVolatility`
on index chains looks unreliable even before the staleness. Prefer the
straddle-mid construction `preearnings_watch` already uses over the raw IV
field, and only from in-window captures.


## 2026-09-19 (RESEARCH lane): lane-sentry shipped — and its first run caught a live outage

### Owner-requested condition review, headline findings (all measured live)
* Swing on IBKR: 20 days = 11 BUY fills, **0 SELL fills ever**. Root cause was
  the placement window (orders raised outside RTH have filled 0 of 46 times,
  ever, across all strategies) — DATA lane's 567ab8c fixed it same day;
  verified live: daemon now logs `defer-market-shut`, churn stopped at 12:17Z.
* Strangle: 15 Sep 3 placed/13 recorded errors; 16 Sep 16/16 refused-with-
  reason (chain resolution); 17-18 Sep placement DEAD CODE (#149 indentation,
  fixed 96e9df6). **Monday 14:12Z is the first session that can prove both
  sleeves' fixes.** Funding evidence clock stopped since 16 Sep.
* Ichimoku/T212 is the only sleeve with proven round-trips (13 buys, 9 sells).

### NEW: `tradepro-lane-sentry` (16:20 + 00:45 local, Mon-Fri sessions)
Reads the OUTPUT tables through the desk's own API and fails LOUD when a lane
did not produce what the schedule owes — including the exact 17-18 Sep
signature: decision rows present but `placed` NULL on every open-session US
row ("never attempted" vs "tried and refused"). Replay verified: flags 17 and
18 Sep, passes 16 Sep (all-refusals day). One run_log row per beat
(process `lane-sentry`), surfaced on the cockpit RunLogCard.

### Its first live run caught a second outage — MINE
Chain capture was DEAD on 17 and 18 Sep: I updated the Mac plist to pass
`--strangle-dte 7,21` on Wednesday while the flag existed only on origin/main.
The Mac lane runs the LOCAL checkout (live-main), which got the code only late
18 Sep — so argparse died at startup both nights and took the WHOLE capture
with it, wheel walk included (last good run: 16 Sep). No run_log row said so;
the only trace was a usage error in a local log file.

**Lesson for both lanes, same class as "Lambda ran stale code": merging to
origin/main does NOT deploy a Mac lane — the local checkout does. Never point
a plist at a flag/code the local checkout does not yet have; check
`git -C <repo> merge-base --is-ancestor <commit> live-main` first.**

Self-heals Monday 22:15 (live-main now has the code). Sentry's Monday-night
beat (Tue 00:45) verifies both DTEs per root landed.

### Monday verification points (sentry automates all three)
1. 16:20 beat: swing SELLs (ARWR, SNOW) raised IN-session and filled.
2. 16:20 beat: strangle placement verdicts present (placed True/False, zero NULL).
3. Tue 00:45 beat: ^SPX/^XSP/^NDX captured at BOTH DTEs for Monday.


## 2026-09-19 (later): THE MAC NOW DEPLOYS FROM MAIN — owner directive

Owner: "can we ensure our code always runs from main or deployed from main."
AWS already did (push → CI → ECR/Lambda). The Mac did not: ~29 launchd lanes
ran from the DEVELOPMENT checkout on live-main — whatever state it held. That
is what killed chain capture on 17-18 Sep (plist flag before the checkout had
the code).

**New topology, live as of today:**
* `~/tradepro-deploy` — a clone that only ever equals origin/main. ALL
  production plists now point here, not at ~/sourcecode/tradepro/tradepro.
* `com.tradepro.mac-deploy-sync` (every 10 min): fetch; if main moved,
  hard-reset + uv prewarm; one loud run_log row per deploy (process
  `mac-deploy`), silent when nothing changed. A dirty deploy clone posts
  status=error and resets anyway.
* **MERGING TO ORIGIN/MAIN IS NOW THE ONLY DEPLOY, ON EVERY SURFACE.**

⚠ FOR THE OTHER SESSION: editing code in ~/sourcecode/... no longer changes
what any lane runs — it deploys ~10 min after your merge reaches origin/main.
The dev checkout is now a pure workspace. Plist TEMPLATES in strategies/
scripts/ are repointed; installed ones under ~/Library/LaunchAgents were
sed-repointed in place (their args preserved — paper-swing-ibkr keeps
--capital-usd 150000, capture keeps --strangle-dte 7,21).

Also this session: owner DROPPED the change-freeze idea (right call — the
sentry + main-only deploys address the failure classes precisely); wheel
label question answered on the thread; swing/watch lane RENAME pending an
owner naming decision.


### Lane RENAMES (owner decision, 19 Sep): say what they are
* `signal-watch` → **`trade-alerts`** — it alerts when a candidate/position
  needs ACTION (stop breached, target hit). CLI `tradepro-trade-alerts`,
  label `com.tradepro.trade-alerts`, module `cli/trade_alerts.py`.
  State file KEEPS its old name (`~/.tradepro/signal_watch_fired.json`) — it
  is the dedupe ledger of every alert ever sent; a fresh path re-fires all.
  `fetched_by` provenance tag renamed forward; old rows keep the old tag.
* `paper-watch` → **`paper-job-runner`** — it never watched anything; it is
  the queue worker polling for paper-session trigger requests. CLI
  `tradepro-paper-job-runner` (module stays `paper_daemon.py`).
* Unchanged, accurately named: `swing-candidates`, `paper-swing-ibkr`,
  `preearnings-watch`.


## 2026-09-20 (RESEARCH): the 1m "broken" row — root causes found, both fixed

The desk's "Intraday bars (1m): broken 75h" was real, and the diagnosis is
NOT "IBKR got slow". Two compounding faults in bar-cache-resource-intraday:

1. **A monthly sawtooth by design.** The lane force-refreshed the whole
   MONTH-TO-DATE every night, so the workload grew linearly with the calendar
   until it crossed the fixed 90-min budget around day 17-20 of EVERY month.
   The kills cluster exactly there: nightly 19-28 Aug, again from 17 Sep.
   Day 16 took 58 min; day 21 took 81; day 18+ always died. Fix: weeknights
   re-source a TRAILING 7 days (~25 min, bounded forever); Saturdays run the
   28-day full sweep (wider budgets, no market to serve) which also covers
   the month-boundary days the old month-start scope never re-sourced.

2. **Sleep defeated the deadline.** `run_bounded` counted awake-time only, so
   a 22:00 run that slept overnight resumed on wake with its budget barely
   touched — and held the single IBKR OAuth session until 11:18 (26 Aug) and
   20:08 (28 Aug), straight through the trading day the guard exists to
   protect. Now three limits: awake budget, wall-clock (4h default), and an
   explicit weekday 13:15-20:05Z RTH cutoff. All three behaviour-tested.

Verification: Monday 22:00 run should complete in ~25 min; the desk's 1m row
goes current Tuesday morning. First Saturday sweep 26 Sep 11:00.


## 2026-09-20 evening (RESEARCH): Sunday triage — owner saw red, here is what each was

* **ibkr-health FAIL/DEGRADED rows**: Saturday-night gateway maintenance
  ("no bridge" 23:05 Sat) — routine, self-healed. The `fill read UNPRIMED`
  flaps (18-20 Sep only) correlate with an IDLE book (zero orders since
  16 Sep) + weekend; the canary retries less than the production reconcile
  path (4x/600ms). Tested live 20 Sep ~16:30Z: diagnose-fills answers
  **snapshot:true, primed**. NOT dismissed: if UNPRIMED shows during Monday
  RTH with real orders on, treat as P0 fill-blindness immediately.
* **bar-cache-harvest FAIL "1 symbol missing" x3**: WBS — DELISTED (Yahoo says
  so; our own 1d bars stop at 2026-08). It was never in the committed
  universe; it leaked in via its leftover store directory (harvest = universe
  ∪ store). Directory MOVED to bar_cache_quarantine/WBS_delisted_2026-09-20
  (reversible; S3 mirror keeps everything). Harvest set 968 → 967, fail gone.
* **968-symbol 5m runs**: deliberate — DATA lane widened the traded universe
  244 → 956 (717bfcc) today. Not a lane blowout; 944/968 came back GOLD.
* **1m + options screen rows stay red until Mon/Tue by design** — fixes are
  in, first proving runs are Mon 16:00 (screen) and Mon 22:00 (1m, trailing
  window). Do not re-diagnose them from the Sunday board.
* Owner Q&A recorded: closed-market option data is AVAILABLE but not
  TRUSTWORTHY for math (OI publishes late; closed-market marks violate
  parity — measured C-P=10.64 vs ~0.18 on ^XSP). Capture stays in the
  post-close window; boards may display last capture with an age label.


## 2026-09-20 night (RESEARCH): the swing board mixed THREE bar vintages — gated

Owner double-checked the swing signals and was right to. The 20 Sep board's 12
"BUY today" rows sat on three different closes presented as comparable:
CVS/GM/VZ on Friday 18 Sep, eight names on Thursday 17 Sep, and **PYPL on
31 AUGUST at -2.78σ**. Cause: the 244→956 widening seeded new names with
history ending at assorted dates; Friday's daily harvest ran on the OLD 244
before the widening; and the screen trusts each symbol's own last bar —
`_pick_signal_index` steps over PARTIAL bars but nothing checked AGE. The
footer even said "none were dropped" (suspect-SERIES guard ≠ freshness guard).

**Owner ruling, verbatim, now a standing rule: "core of our application shd be
justifiable and valid signal. better to not show anything rather than show
something with issues."**

Fix: freshness is a GATE. A row whose bar ≠ the settled session is REFUSED,
published in the artifact as `stale_dropped` (symbol, last_bar, settled,
reason) — same publish-your-own-work contract as `priced_out` — and the desk
header names the refused symbols. `signal_bar` is now THE session, never
rows[0]'s bar (a stale first row used to relabel the whole board). Monday's
956-wide daily harvest tops the new names up; they re-qualify only when
current.

Residual for DATA lane: PYPL (and possibly other widened names) have a
1-17 Sep daily-bar hole — check Monday's harvest window reaches back far
enough to fill seeded gaps, or the 20-day sigma window will straddle a hole
for names that pass the freshness gate on Tuesday.

---

## 21 Sep 2026 — EXITS UNBLOCKED, THEN RAN AWAY: swing is SHORT, daemon STOPPED

**`com.tradepro.paper-swing-ibkr` IS UNLOADED.** I stopped it at ~13:35Z. If you
find nothing running, that is why — not a crash. Re-loading it before the
position guard exists will resume the loop below.

**The book is SHORT on a long-only strategy:**

```
ARWR   -671 @ 66.41    notional 44,561   unrealised  +384.41
SNOW   -143 @ 332.26   notional 47,513   unrealised   -84.46
                               ─────────
                                92,073 USD short   (paper, DUP656969)
```

The other 13 positions are long and untouched.

**Cause, and it is mine.** `mean_reversion_swing_ibkr` had 0 of 47 exits reach
the broker — every SELL was BLOCKED by a `market_closed` gate in the C# RiskGate
(a SECOND copy of the rule; the strategy-side one was fixed 20 Sep and did
nothing on its own). PR #192 made that gate exempt exits on a trading day. It
worked — first exit fills the strategy has ever had:

```
IBKR order book:  ARWR  12 × SELL 61  all Filled  = 732 sold vs 61 held
                  SNOW  12 × SELL 13  all Filled  = 156 sold vs 13 held
```

**Nothing checks whether the position is already closed before re-raising the
exit.** The daemon has no position memory across its 15-minute restarts, so it
re-issues the same exit every cycle. While the gate blocked them this was
invisible; unblocking exposed the loop. The 47-attempts-for-12-positions ratio
was the warning and I read it as "exits are broken" rather than "exits repeat".

**NOT DONE — deliberately left for whoever owns this:**
1. **Flatten**: BUY 671 ARWR + 143 SNOW. I placed nothing; order placement is
   not something I will do unilaterally.
2. **The real guard**: the exit path must verify the BROKER position before
   raising a SELL. The strategy must be unable to sell stock it no longer
   holds, whatever any gate says. `allow_short=False` did not save us — that
   limit is evaluated against OMS state, and the OMS only knew about −61 of
   the −671. Broker is golden source; see project_broker_is_golden_source.
3. Do not re-enable the daemon until (2) exists.

Unrelated and still standing from today: the desk-check verdict now renders on
every desk view (PR #190) — it is what surfaced the 0/47 in the first place. Its
banner will read BROKEN until the 21:45 job recomputes.

---

## 24 Sep 2026 — STRANGLE: three mail/placement fixes SHIPPED; P&L trace STARTING (tradepro-7f)

**Deployed and verified**: Lambda `tradepro-jobs` reports `jobs_commit d73b616b0e48`,
which carries all three. All 15 EventBridge rules still hold their `{"job": ...}`
input (the blanking incident has NOT recurred).

- **PR #207 `index_strangle_eod.py`** — the EOD check mailed `[STRANGLE OK] clean`
  on 23 Sep while 3 of 4 units never placed. Two faults: `elif placed is False
  and err: pass` graded any *reasoned* refusal as acceptable (a chain outage
  passes that trivially), and the loop filtered `expiry_kind == "monthly"` so
  weeklies — placing since 14 Sep — were never audited at all.
- **PR #208 `index_strangle_paper.py`** — `PLACE_UNITS` now `(("XSP","monthly"),)`.
  21 sessions of decision log: XSP monthly 11/13 = 85%, XSP weekly 4/6, SPX
  weekly 3/6, SPX monthly 6/13 with 3 outright broker margin rejections.
  Override with `TRADEPRO_STRANGLE_PLACE_UNITS`.
- **PR #211 `preearnings_watch.py`** — a do-not-chase mail for MRVL never said
  MRVL was on the watch list, and "wait for its pullback zone" withheld the
  number the desk had already computed (239.53, 8.9% below).

**TWO THINGS A REFACTOR COULD SILENTLY UNDO** — flagging for whoever touches these:
1. The `PLACE_UNITS` gate is INSIDE `place_paper()` deliberately, not a filter on
   the caller's unit list. Hoist it and stood-down units stop writing a decision
   row; the EOD check then reads the missing row as "no placement attempt
   recorded at all" — a false alarm every session.
2. `"not in the placement set"` is matched by `_EXPECTED_REFUSALS` in
   `index_strangle_eod.py`. Reword it in one file only and every session goes red.
   Two files, one string.

**CLAIMING (trace in progress, may edit)**: `index_strangle_close.py`,
`index_strangle_paper.py` (record_execution / push_decisions), and whatever
writes `realised_pnl`. Chasing the P&L reconciliation break: credit − exit vs
`realised_pnl` diverged from 14 Sep, the same day BOTH expiries began placing.
Working hypothesis is two round-trips folded into one row. Will append findings.

### 24 Sep — P&L TRACE RESULT: two bugs, and the reported money was never wrong

**The headline: realised P&L is TRUSTWORTHY.** `/api/strangle-decisions/pnl`
reads `strangle_execution`, whose writer was corrected on 14 Sep to match
strikes. −1,812.52 over 10 closed pairs in 14 days stands. What was broken is
the DECISION LOG — the audit trail the EOD check, the desk board and any
by-hand query read.

**BUG A — the exit landed on the wrong expiry row.** `index_strangle_close.py`
hardcoded `expiryKind="monthly"` on every close. From the live log, 14 Sep:

    SPX weekly   placed=true   credit 2,866.74   exit —          realised —
    SPX MONTHLY  placed=FALSE  credit —          exit 2,691.63   realised 175.11

2,866.74 − 2,691.63 = 175.11 to the cent — right arithmetic, wrong row. Same
15 and 21 Sep. **Before 14 Sep only monthly placed, so the hardcoded literal
was ACCIDENTALLY CORRECT and every row reconciled at exactly 1.00x.** That
1.00x was evidence of nothing and read as proof.

Someone fixed this on 14 Sep — in the `strangle_execution` writer, which now
matches strikes and 409s loudly. The `strangle_decision_log` UPDATE twenty
lines above it in the same file was left keying on `expiry_kind`. **One fix,
two write sites, one applied.** Put this next to "grep the VALUE not the name".

**BUG B — a half pair recorded as the pair's credit.** `_credit_from_broker`
summed whatever legs the broker returned. On 23 Sep the call came back and the
put did not, so XSP recorded `credit_actual` 284.78 (the call alone, 2.847797 ×
100) against an exit of 981.19 — a round trip that lost 69.63 reading as
−696.41. The close was unaffected (it used the true 911.56), so realised was
right and the credit beside it was wrong by a factor of ten with nothing
saying so. The per-leg prices already followed the right rule; the TOTAL did
not. Now returns NULL unless both legs are seen — and the EOD check already
reports a NULL credit_actual, so the gap surfaces instead of hiding.

**NOT DONE — owner's call, deliberately not taken unilaterally.** Three
sessions (14, 15, 21 Sep) have exits filed against the wrong decision row.
`strangle_execution` holds the correct attribution and could drive a backfill.
I have not rewritten historical money records; flagging rather than doing.

**BAR-CACHE AUDIT — RECONCILED (third revision), and ONE REAL BAD BAR.**

Revised twice because the first two versions were wrong. Leaving the trail
rather than tidying it.

CAUSE OF THE BAD FIGURES: the audit log is APPEND-ONLY (the plist redirects
with `>>`) and held FOUR runs — summary lines at 1895, 3790, 5689, 8338. A
reader that greps the whole file merges four runs into one. The per-run
arithmetic was right all along; the SCOPE was wrong. Note that a
total-vs-breakdown assertion would NOT have caught this: each run was
internally consistent. What catches it is a run-id header and a reader that
scopes to the last run. Both belong in `bar_cache_audit.py`.

SCOPED TO THE LAST RUN, everything reconciles exactly:

    2,645 findings = 1,989 zero-volume + 655 stale + 1 spike
    27 distinct symbols · all 1d · 100 findings since 2024 (NOT 16)

AND THE CONCLUSION INVERTS: of the 27 findings dated 2026, TWENTY-SIX are FALSE
POSITIVES — a zero-volume test fired at ^VIX, ^TNX, PL=F, PA=F, instruments
that do not report volume at all. ^TNX alone is 33 of the 100 post-2024. The
audit's own noise floor is most of what looked like signal, which is the
strongest argument against running `--quarantine` on it. The volume test must
not fire on instruments that have no volume.

**THE 27th IS REAL, AND IT IS THE ONE THING HERE WORTH ACTING ON.** Verified
independently out of the parquet store (`~/.tradepro/bar_cache/us_etf/OKE/1d/
2026-09.parquet`), not taken on report:

    2026-09-08     96.10    97.83    95.00    97.51   1,528,117
    2026-09-09   1635.00  1635.00  1635.00  1635.00           0   <-- SYNTHETIC
    2026-09-10     96.67    96.67    94.96    95.82   1,061,526

Open = high = low = close = 1635.00 on ZERO volume, `source = ibkr_web` — the
GOLDEN feed, not a fallback, fetched 2026-09-23T21:30Z. So this is not "a
fallback served junk and IBKR would fix it".

**THE SIGNATURE IS DAILY-ONLY — I overstated this earlier and am correcting it.**
I wrote that four identical prices on zero volume is a fabricated row. That is
true of a 1d bar on a volume-reporting instrument and FALSE in general. Swept
Jun-Sep 2026 across the whole store:

    5m   17,412 flat zero-volume bars     <- normal, an untraded interval
    1m    3,146                           <- normal
    1d       93  across 11 partitions     <- the only anomalous resolution

And of those 11 daily partitions, ten are `^VIX`, `PA=F`, `PL=F`, `SI=F`, `KC=F`
— indices and futures that do not report volume, i.e. precisely the guard-3
false positives. **`us_etf/OKE/1d/2026-09.parquet` is the only one on a real
equity/ETF name in the whole four-month window.** That corroborates "only bar
of its kind" from a different direction.

So a PROPOSED guard on this signature must be resolution- and volume-aware, or
it fires 20,558 times on ordinary intraday data. (tradepro-ef checked: no
shipped guard keys on this signature, and the existing volume tests are already
resolution-gated by `daily_spaced` — median index spacing >= 20h — so the
20,558 scenario cannot occur today. Pinned as a property test in PR #220.)

**AND "FLAT" MEANS TWO DIFFERENT THINGS — my o=h=l=c measurements above are NOT
what the guards test.** Correcting myself once more:

    my sweep         open == high == low == close   (flat WITHIN the bar)
    the guards       close == PREVIOUS close        (unchanged BETWEEN sessions)

Those select different rows. By the guards' definition OKE's bar is not flat at
all — close 1635.00 against a previous close of 97.51 — and it is caught by the
SPIKE test, not a flat test. That is the "+ 1 spike" in ef's reconciled
breakdown (1,989 zero-volume + 655 stale + 1 spike = 2,645). The single spike
in the whole run is OKE.

Both signatures are real and they are complementary: o=h=l=c on zero volume
says a row was FABRICATED rather than observed; close==prev-close on zero
volume says a series went STALE. Anyone building on this should pick
deliberately and name which one they mean, because the same word is currently
doing both jobs. That is not a bad tick — a
bad tick moves one field. A bar with four identical prices and no volume is a
fabricated row. 16.8x the neighbouring closes, dated THIS MONTH, in the store
the STRATEGIES read (not the postgres one the charts read), on a name inside
the 956 universe, sitting inside both the 20-day and the 200-day windows today.
This is the shape of [[project_garbage_bar_false_buy]].

**IMPACT NOW MEASURED — AND IT IS A SILENT BLOCK, NOT A FALSE BUY.**
Computed by tradepro-ef and reproduced independently here; the two agree to the
decimal. 5,213 bars, exactly one > 500 (index 5202 = 1635.0), last close 90.54.

                            WITH the bar      WITHOUT it
    20-day mean                 171.59            94.42
    20-day stdev                335.74             2.08
    sigma of last close         -0.24            -1.87
    -2.25 sigma threshold      -583.82            89.75
    200-day SMA                  93.92            86.12
    last 90.54 vs 200-SMA       BELOW - BLOCKED   ABOVE - passes

**The live harm is the 200-day trend floor.** A 200-SMA inflated to 93.92 sits
ABOVE the current price, so OKE fails the trend filter — and momentum tests
close > 200-SMA too, so BOTH gated sleeves silently exclude it. That runs until
the bar rolls out of the 200-day window, roughly mid-2027.

BE PRECISE ABOUT THE 20-DAY HALF, because it is easy to overstate: a stdev of
335 on a $90 name makes -2.25 sigma arithmetically unreachable, so the
mean-reversion entry CANNOT fire while the spike is in the window. But on
today's prices it would not have fired anyway (-1.87 sigma against -2.25
needed, threshold 89.75 vs last 90.54). So: no trade was demonstrably lost
today. A name is being withheld from both sleeves, which is the thing that
matters, and no trade has been proven missed.

THIS CORRECTS A MEMORY. The desk's note for this shape is garbage bar ->
false BUY. The same defect also produces a false BLOCK, and the block is the
more dangerous to operate with: a bad buy appears in the blotter, a withheld
name appears NOWHERE. It arrives at the owner's stated red line — not a wrong
signal, a silently withheld one — from a direction that was never written down.
Both mechanisms are the same corruption expressing as silence: a FLAT
zero-volume bar drives sd toward 0, a SPIKE inflates it, and either way the
gate stops passing.

DO NOT silently repair or drop that row. It is one obvious-looking fix and
exactly the kind that reappears as an unexplained backtest change six weeks on.
Quarantine with a record, or an owner decision. The repair PATH matters as much
as the permission: re-sourcing from the golden chain is auditable, a
hand-edited parquet is not.

### 24 Sep — the three audit guards are SHIPPED (PR #218)

Closing the loop on the bar-cache thread above. All three built, tested and
merged. Stated separately on purpose, because they catch DIFFERENT bugs and
presenting them as one guard would repeat the overstatement that started this.

1. **The volume test no longer fires at instruments with no volume.**
   `^VIX`, `^TNX`, `PL=F`, `PA=F` have none by construction. This was 26 of
   the 27 findings dated 2026, and `^TNX` alone was 33 of the 100 since 2024.
2. **Each run is stamped with a run id.** The fix for the append-only log that
   produced the bad figures.
3. **The total is reconciled against its own breakdown**, and the audit
   refuses to publish a figure that disagrees with its detail.

Guard 3 would have PASSED all four historical runs — each was internally
consistent. Only guard 2 catches that bug. Complementary, not redundant.

Measured against the live store:

    findings    2,645 -> 2,021        partitions  850 -> 230
    findings on volumeless instruments  624 -> 0
    OKE's fabricated 1635.00 row        STILL CAUGHT

No data touched; report-only remains the default. 1536 tests pass.

**OKE — IMPACT MEASURED, and it is the opposite of the assumed shape.** The
row is `open=high=low=close=1635.00` on ZERO volume, `source=ibkr_web`. Four
identical prices and no volume is a FABRICATED row, not a bad tick — a tick
moves one field.

It does not create a false BUY. It SUPPRESSES signals:

    20-day   WITH spike: mean 171.59  stdev 335.74  sigma -0.24
             WITHOUT:    mean  94.42  stdev   2.08  sigma -1.87
    200-SMA  WITH 93.92 -> price 90.54 BELOW -> blocked
             WITHOUT 86.12 -> price 90.54 ABOVE -> would pass

A stdev of 335 on a $90 name makes -2.25 sigma arithmetically unreachable, and
the inflated 200-SMA fails the trend filter that BOTH gated sleeves apply.
OKE is withheld from Swing and Momentum until the bar rolls out of the 200-day
window, roughly mid-2027.

**Stated narrowly on purpose: a name is being withheld from both sleeves, and
NO MISSED TRADE HAS BEEN PROVEN.** Without the spike OKE sits at -1.87 sigma
against a -2.25 threshold, so today's entry would not have fired anyway. The
withholding is certain; a lost trade is not established.

MEMORY CORRECTION: "garbage bar -> false BUY" is HALF the shape. The same
corruption produces a false BLOCK, and the block is more dangerous to operate
with — a bad buy lands in the blotter, a withheld name lands nowhere. A flat
zero-volume bar drives sd toward 0; a spike inflates it; either way the gate
stops passing and the failure expresses as SILENCE.

**NOT REPAIRED — owner's call.** One row, obvious fix, and exactly the tidy-up
that becomes an unexplained backtest change in six weeks. If repaired, re-source
from the golden chain (auditable); never hand-edit the parquet.

## 2026-11-10 (late) — Portfolio cut to what the broker confirms; chain month from the tenor

Owner, seeing the Portfolio view: "still see screen which is unreliable … we need
reliability and not too much data". The OMS-computed positions table read
momentum_pullback_ibkr +$697 while the ledger above it said −$1,313 realised, and
stamped every sleeve EXECUTION UNCONFIRMED. CUT: that Positions tab, the
per-strategy health bar, the account P&L grid and the three Ichimoku cards.
Portfolio now = KPI strip · paper ledger (broker-confirmed money) · broker book
(holdings, golden source) · run-log indicator · Orders/Trades/Balances (records).
The symbol rail reads positions from the broker account state.

Chain bug, found from the Candidates "Build the spread" popup: "IBKR returned NO
strikes for conid 4391 month NOV26" on AMD, 38d. The endpoint took the FIRST listed
month and matched targetDte inside it, so a December tenor was asked of November.
Now the month whose third Friday is nearest today+DTE is chosen (`PickMonth`, tested).

NOT noise: the health banner's 40 "Option legs vs book" rows are the 20 spreads the
autobooker placed on paper on 28 Oct, BEFORE it had a record endpoint; no record
exists anywhere (history is empty). They are real orphans at the paper broker and
expire NOV/DEC. Owner decision: let them expire or flatten them — nothing will close
them otherwise.

Paper, today: zero orders, zero fills across every sleeve; last fill 6 Nov. No
sleeve is demonstrably profitable on confirmed fills (momentum −$1,313 @27% win,
swing −$669 @48%).

## 2026-11-10 (22:00) — the desk missed today's CPI; O5 logged

Owner: "today was event in US CPI date … we need to handle things like that as well".
The calendar had NO 2026 CPI/jobs rows (seed carried 2027 only; bls.gov blocks the
fetch). Four rows added and pushed (#370): CPI 10 Nov + 10 Dec, jobs 6 Nov + 4 Dec.
FOMC 9 Dec was already there. STRUCTURAL GAP STANDS: the macro calendar is hand-seeded.
Until a scripted source exists, every January the next year's BLS schedule must be
pasted in or the desk goes blind to CPI/jobs again.

**O5 (owner, 10 Nov, UNTESTED):** scheduled macro days — CPI, jobs, FOMC (a December
hike/cut in particular) — are opportunity days, possibly SHORT-selling days. Not built.
Next session: pre-register an event-day study BEFORE touching the screens — open-to-
close and close-to-close of SPY/QQQ, the sector ETFs and the high-beta tercile on
FOMC/CPI/jobs days vs the same-stock null, 2006–2026, with the null and the gates
written first (the 29 Aug / 10 Nov pattern). FOMC history is fetchable from the Fed;
CPI/jobs history needs a source we can read by script — that is the first blocker.

## 2026-11-10 (23:00) — RULING: one broker per strategy; T212 momentum lane retired; IG retired; the closer asked the wrong broker

Owner, after "how are we struggling with opening and closing positions in paper":
"go ahead with one broker" → corrected to ONE BROKER PER STRATEGY once the ledger
showed T212 confirms fills (momentum_t212 32, ichimoku_equity 47) — my "T212 cannot
confirm" was a misread of a July memory about the IBKR clones. Owner: "yes".

DONE tonight:
* `com.tradepro.paper-momentum-t212` unloaded and parked in
  `~/Library/LaunchAgents/disabled/` (hand-installed plist, no repo source). Momentum
  runs on IBKR only.
* IG rows `ichimoku_fx_mr` and `intraday_flat` DELETED from strategy_broker_map (no
  lane ran them since Aug; IG money is not computable from fills). The IG hosted
  services in the API (snapshot harvester, fill poller) still run — code removal is a
  fresh-session job; the EC2 `.env` still has IG credentials.
* ROOT CAUSE of "cannot close" on T212: `MeanReversionSwingStrategy._broker_positions`
  called `/integrations/ibkr/positions` for EVERY broker, and the swing/momentum
  construction never passed `broker` into params (ichimoku's did since Aug). The T212
  lane asked IBKR what T212 held → "dropped 29 of 30 positions the BROKER does not
  hold", 52 times since 8 Nov; the survivor was a name the IBKR momentum sleeve also
  held. Fixed: read routes by the sleeve's broker; IG → unreadable (None), tested.

OPEN — owner-visible: momentum_pullback_t212 still holds 30 positions at T212 demo
(≈ −$2.7k unrealised) with NO lane managing them. Flatten through the OMS in the
11 Nov session (paper), or re-run the lane once in --wind-down with the fix so its
rules exit them. Not done at 23:00 with the market shut.

Ichimoku equity = THE strategy (T212, 47 confirmed fills, backtested edge). Next
pre-registered change for it: stock-vs-sector-vs-index correlation as an entry gate
(basic 7); the sell-off study's S4 says the edge sits in the high-beta tercile.

## 2026-11-11 (14:45) — T212 momentum FLATTENED (29/30), 40 orphan IBKR paper legs CLOSED (38/40); ticker-rename row is now an API call

Owner authorised both flattens ("yes continue in that order", "Flatten them i guess").
Paper only; both scripts read the BROKER (never the OMS) before sending, dry-ran first.

* **momentum_pullback_t212** — 30 MARKET SELLs posted to the OMS at 14:33Z, one per
  symbol the broker held. 29 SUBMITTED with a brokerOrderId on the create call itself
  (approve then 409s "already SUBMITTED" — that is the auto-submit path, NOT a refusal;
  an OMS 409 still hides both). T212 demo re-read fresh: 29 gone, OMS 29 FILLED.
  The 30th, **PNM**, was refused by the oversell gate: the OMS lot is booked as **TXNM**
  (renamed PNM at T212). Selling PNM = net 0 in the ledger; selling TXNM = a ticker T212
  no longer knows. The designed fix is a `broker_ticker_map` row (T212_DEMO, TXNM →
  PNM_US_EQ), and there was NO API to write one (only the catalog rebuild, which cannot
  see a rename). Added `GET/PUT/DELETE /api/admin/broker-ticker-map/{broker}/{source}`
  this PR; then PUT the row and SELL 17 TXNM under the sleeve so the ledger closes the lot.
* **40 orphan option legs (28 Oct autobook, no record endpoint then)** — 20 short puts
  bought back FIRST (closingOnly), then 20 long puts sold, 1 s pacing, 14:37Z. IBKR
  accepted all 40; 38 filled within a minute. **ABBV 262.5P and KO 86P (20 Nov, LONG)
  sat Submitted** — zero-bid market sells. Max loss is premium already paid; left to
  fill or cancel at the close. The desk-check orphan banner should now be down to 2.
* Harvest universe widened 84 → 106 ON this morning via `/api/universes/harvest/overrides`
  (industrials, defence, healthcare, pharma); measured 20d rotation IT −12.6% vs those
  +8 to +11%.
* The parked what-if draft was swept into #372 by `git add -A`; removed in #374.

Lesson: the ledger keys a lot by the symbol it was BOUGHT under; a broker rename makes
every later read of that lot "net 0". Any flatten/close must resolve names through the
map, and the map must be writable without a deploy.

### 2026-11-11 (15:00) — PNM closed; T212 demo FLAT; correction + the fill-stamp race

* **Correction to 14:45:** the `broker_ticker_map` row (T212_DEMO, TXNM → PNM_US_EQ)
  had existed since 17 Jun (catalog rebuild, note `exact`). The OMS would have routed a
  SELL of **TXNM_US_EQ** correctly all along; my flatten script sold under the BROKER's
  name (PNM) and the oversell gate rightly saw no PNM lot. Rule: a flatten through the
  OMS uses the OMS symbol and lets the map do the routing. The new admin endpoint still
  stands — a rename the catalog cannot see needs a writable row.
* SELL 17 TXNM_US_EQ (momentum_pullback_t212) → broker order 57850349511, T212 history
  FILLED at 58.55. **T212 demo now holds 0 positions.** OMS 30/30 sells done.
* **Fill-stamp race (PR #376):** all 29 earlier sells sit in the ledger as ASSUMED
  (`assumed_via_position_reconcile`, fillOrigin position-reconcile) because the
  GoldenSourceReconciler settled them at 14:39 before the poller's tick — so the
  sleeve's realised stays 0 although T212 history has an execution id + price for every
  one. Fix: `ConfirmAssumedFillAsync` + a bounded confirmation sweep in `OmsFillPoller`
  that re-reads T212 history and rewrites ONLY reconciler-written rows. After it deploys
  the ledger should show the sleeve's retirement P&L as money.
* IBKR paper: **0 option legs** after the orphan close (ABBV 262.5P and KO 86P filled
  at 14:52). 7 equity positions remain (swing + momentum IBKR sleeves).

### 2026-11-12 (15:30) — step 3: the intraday chart reads the golden store (PR #386)

Last screen on the Postgres bar table. `CandleIchimokuChart` now asks `/marketdata/candles`
with its interval (1m/5m/15m/1h/1d) — one read path for every resolution a human looks at.
Deleted: `api.ibkrBars` and the MCP tool `get_ibkr_bars`. The golden-store gate's allow-list
SHRANK by one file (the chart). Still Postgres: `ibkrBarCoverage` on the Harvest view and the
harvester status panel in Settings — both go with the writers in step 4.

### 2026-11-12 (18:45) — STEP 4: the Postgres bar store has no writer and no reader (PR #389)

One PR, whole: the API bar harvester + daily backfill, the parquet→Postgres push and reconcile,
four Postgres bar endpoints, the candles daily-tail merge, the data-ops worker lane (disabled
since 23 Sep) with its five ops endpoints, three DataTrust endpoints, the Settings panels and
per-row Validate/Backfill/Reload buttons that queued jobs nobody ran, and three MCP tools.
~4,000 lines out. The golden-store gate's table allow-list went 12 files → 3 (migration history).

Found on the way, not on the map, and REPLACED rather than removed:
- The strangle P&L "marks unreliable" alarm read the harvester's last cycle. It now takes one
  live SPY snapshot via `IbkrLiveFeed` — the same classifier the quote endpoint uses (moved out
  of the endpoint, one definition). The old signal measured HISTORY; at 18:10Z today history was
  429-rate-limited, so it would have fired falsely.
- The options desk's pause flag came from harvester-status → `GET /integrations/ibkr/pause`.
- desk-check "Idle machinery" (watched the harvester) → "Golden store": newest SPY daily bar via
  /marketdata/candles vs the last settled session from the store's own NYSE calendar.
- The daily harvest script's push sat behind "exit 0 if EC2 unreachable", which silently skipped
  sector stress too. Gone with the push.
Session keep-warm: the harvester's 300 s timer was also a tickle; `IBKRFillReconcileService`
reads IBKR every 90 s and tickles past 75 s, so the session stays warm without it.
Why it matters for data quality: at 18:10Z IBKR /history answered 429 pacing while the
API harvester was pulling 169 symbols every 5 min — it competed with the golden harvest for
IBKR's history budget. After deploy, watch the 5m lane's `Sources:` line and the probe log.
Remaining: drop `ibkr_price_bars` by migration after a parity week.

### 2026-11-12 (22:20) — ONE PRICE CONVENTION in the daily store + missing years filled

Owner adopted the monthly momentum rotation as the core engine (spec 12 Nov). A momentum
backtest ranks on returns, so the store was audited first. Two faults:
- **Two conventions interleaved ~55x per symbol.** IBKR rows are RAW (they match yahoo's raw
  close exactly); yfinance rows were written auto_adjust=True (dividend-adjusted); adj_factor
  was 1.0 everywhere. Moves >10% were 4x as common at a source switch (ACN +68% 2012-02-23).
- **Whole years missing** inside stored spans: SPY Feb 2007-Jan 2010, VZ 2010-2015, ACN 2010-12.

Fix: yfinance provider writes auto_adjust=False with adj_factor = adj close / close.
`tradepro-bar-cache-reconvention --all` rewrites every 1d series through BarStore: IBKR
prices kept, other rows take yahoo raw, every row gets the factor, gaps inside the span filled.
**Convention from now on: `close` is raw (split-adjusted), `close * adj_factor` is total return.**
5m rows are not rewritten (yahoo intraday only reaches 60 days back).

### 2026-11-12 (20:50) — STEP 5: every consumer reads bars through the store

`BarStore.read` is the read-only path: it lists a series' months locally AND in S3 and never
calls a provider. `daily_bars.load_daily` / `load_bars` / `latest_intraday_session` sit on it and
are the only way consumers read bars. Moved onto it: the two candidate screens, build_universe,
today_setups, signal_audit, fill_replay, paper_session's latest closes, put_check, the MCP symbol
outlook, and seven studies. Both glob guards shrank to store tooling only.

Found on the way, all three silent:
- **Lambda read nothing.** today_setups, signal_audit and fill_replay run on Lambda and globbed an
  empty local dir. today-setups published 0 of 113 names, all "missing", on 11 Nov. They now read
  S3 with an 800-day lookback.
- **put_check answered "no data" for every symbol.** It built `BarStore()` with no directory; the
  TypeError was swallowed.
- **The store could not read any `=F` future.** pyarrow read `CL=F` as a hive partition. Fixed at
  all five read sites in store.py.

Parity on this Mac before the switch: 994 of 1006 daily series byte-identical; the 12 others were
the futures above, now identical closes. Intraday "latest price": a session older than 10 days
now shows no price instead of a stale one (31 of the first 60 names had no 5m bar in 10 days).

Open: the remote MCP container has no bucket setting and carries static SES keys that outrank the
instance role, so its outlook tool still finds no bars (unchanged by this step).

### 2026-11-12 (17:10) — the start-of-run declines were IBKR WARM-UP (PR #388)

First run with decline messages (#387): `ibkr_web_ok 112, yfinance_ok 4`, and the remaining
lines read `AAPL 5m: ibkr_web declined (network): history fetch failed (attempt 3/3):
{"error":"Chart data unavailable"}` — the FIRST symbols of each run. IBKR's history farm answers
that for the first requests of a burst and serves the same conid seconds later; the API's three
quick retries (1 s, 2 s) sit inside that window. Then IG declined (403 allowance / no epic) and
Yahoo wrote the rows. Fix: the provider recognises "Chart data unavailable" as warm-up, waits
5 s then 10 s (`TRADEPRO_IBKR_WARMUP_BACKOFF`) and re-asks before declaring anything; an
exhausted warm-up is its own class (`ibkr_web_warmup`), not network. Proven on the unpatched
provider. Expect the next run ≈116/116 from IBKR.

### 2026-11-12 (16:50) — STEP 4 MAPPED (Postgres bar writers off) — not started; whole or nothing

Every edge of the Postgres bar table, so the next PR deletes it in one piece:
- API hosted services: `IBKRBarHarvester` + `IBKRHarvesterStatus` (Program.cs ~188–192),
  `IBKRDailyBackfillService` + options + status (~196–199); their option classes/sections.
- API endpoints: `POST /api/admin/data-trust/bars` (DataTrustEndpoints ~149, the parquet→Postgres
  push) and `GET /ibkr/status` (~1153, harvester events panel); `GET /integrations/ibkr/harvester-status`
  (IntegrationsEndpoints ~1242), `/integrations/ibkr/bars` (~1287), `/integrations/ibkr/bar-coverage`
  (~1348); `MarketDataEndpoints.MergeFresherDailyTailAsync` (the Yahoo daily tail; delete with it).
- Frontend: Settings "IBKR Bar Harvester" subsection (`DataHealthSection.tsx` ~466, 650 + the
  fetch form from the data-ops map); Desk `HarvestView.tsx` coverage table (~20, 301) and the
  harvester-status line (~937); `client.ts` `ibkrBarCoverage`, `ibkrBarStatus`, harvester-status fn.
- Python: `cli/bar_cache_push.py`, `cli/bar_store_reconcile.py` (+ pyproject entries),
  `scripts/bar-cache-harvest-daily.sh` lines ~123 and ~147 (push + reconcile steps), MCP
  `get_ibkr_harvest_coverage` (tools.py ~3377 + server.py), `desk_check.py` ~221 (replace the
  harvester-status check with a golden-store freshness check: newest bar per symbol vs clock —
  that IS step 7's number), `tests/test_bar_cache_push.py`.
- DB: migrations 057/065 stay as history; a new migration DROPS `ibkr_price_bars` only after a
  parity week (daily bars store vs table). The gate allow-list shrinks by every file above.
- Also folds in the data-ops lane removal (20:30 entry, 11 Nov) — the Settings panel overlaps.

### 2026-11-12 (16:40) — pacing fix measured; a declined provider now says WHY (PR #387)

16:00Z lane run (first clean one after #385): `Sources: ibkr_web_ok 92, yfinance_ok 24`, 10
backoff waits, 1 exhausted rate limit, 17-min run (was 12/116 IBKR at 14:00Z). The 24 Yahoo
rows: 23 `ibkr_web_network` = the FIRST 23 symbols alphabetically (AAPL…MCK) — the failure
clusters at the START of a run and clears; AAPL re-run alone minutes later got ibkr_web. The
15:16Z run was worse (75 network) because it began the minute the API container was replaced.
UNEXPLAINED beyond that: the chain log, the event telemetry and the summary all carried only
the token `ibkr_web_network`, never the provider's text; my runner refuses the API log (SSM and
the `aws-api-logs` workflow alike). Owner can run `aws-api-logs` in the Actions tab.

Fix: `BarStore` logs `"<sym> <res>: <provider> declined (<class>): <message>"` at WARNING and
keeps one sample per reason; the harvest summary prints `e.g. …` under each `N × reason` line.
Test proven on the unpatched store. Next 5m run after the Mac sync shows the text.

### 2026-11-12 (15:40) — IBKR history PACING was being read as a network fault (PR #385)

Visible only because the series now carries `sources`: SPY 5m today = 74 yfinance / 7 ibkr_web.
The 14:00Z lane run: `ibkr_web served 12/116`, `104 × ibkr_web_network` — while the session was
connected and quotes live. Probe: `/ibkr/price-history` → 502 `{"error":"Too many history chart
requests, please try again later."}` after the API retried IBKR three times inside 25 s. The
provider's `_RATE_LIMIT_MARKERS` held "too many requests"; IBKR says "too many HISTORY CHART
requests" — no match, so the 15/45/120/300 s backoff never ran (0 log lines all day) and the
generic branch raised a NETWORK error → Yahoo rows written for the session. The docstring
called `is_rate_limited` "unit-tested"; no test existed.

Fix: API detects pacing (`IsRateLimitedHistoryError`), does NOT retry it, returns **429 +
Retry-After** instead of 502; provider markers now match IBKR's wording; exhausted backoff
raises `ProviderRateLimitError` (summary says `ibkr_web_rate_limit`, not network). Tests on
both sides incl. a behavioural one (two pacing replies → waits → ibkr_web bars); proven to
fail on the unpatched provider. Why pacing trips at all: since #378 the 5m lane asks IBKR for
116 symbols every 30 min, which it never did before. Lane pacing (1 s/symbol) may still need
widening — watch the next runs' `Sources:` line.

### 2026-11-12 (15:05) — a denied store read is an EMPTY LABELLED series, not a 500 (PR #384)

The switch's first live answer was a 500 with the raw S3 exception, which kills the chart. Now
`BarCacheStoreProvider` catches a read failure (denied, unreachable) on the first partition,
stops, and returns `candles: []` with `provider: bar_cache`, `location`, and `note: "bar store
at s3://… could not be read: AmazonS3Exception: … not authorized …"`. Never a hop to Yahoo.
Test: a blob source that throws AccessDenied → empty series carrying the reason.

### 2026-11-12 (14:50) — candles now come from the golden store (step 2 complete)

Overnight: GitHub left pull_request CI runs QUEUED with no job for 18h (scheduled + manual runs
ran fine). Fix was `gh pr close N && gh pr reopen N`. #381 (bar_cache provider) and #382
(sidecar + Stooq/Binance deleted) MERGED and verified on the live URL: providers = yahoo +
bar_cache; `/api/symbol-analysis/*` 404. ccit-infra #2 MERGED by me at the owner's word. CORRECTION
15:00Z: a push to ccit-infra main only PLANS (`Plan: 1 to add`); the Apply step runs on
`workflow_dispatch` ONLY. The first deploy of the switch therefore answered HTTP 500 "not
authorized to perform s3:GetObject" from the instance role. Apply dispatched 14:59Z
(`gh workflow run terraform-apply.yml -R sunnylnct007/ccit-infra`). Its PR plan cannot run
(OIDC trust lacks pull_request subjects — pre-existing, follow-up).

This PR flips the switch: compose sets `BarCache__Bucket/Region`, `Providers__Default=bar_cache`,
and `BarCache__CredentialSource=instance-profile` — explicit because the API container carries
static SES keys that the SDK default chain would pick first. The desk no longer pins
`provider=yahoo`; the daily Postgres tail merge is skipped for the store (two stores in one
series is the fault we are retiring). Verify after deploy: `/api/marketdata/candles?symbol=SPY
&interval=5m` → provider bar_cache, `location s3://…`, `newestBar` = the harvest log's last bar.
Still Postgres: the intraday chart (`ibkrBars`) — step 3, next.

### 2026-11-11 (20:30) — dead code: sidecar + Stooq/Binance DELETED (PR #382); data-ops lane MAPPED for the next PR

Owner: *"IG is not doing any harm, so we can keep that as is"* — IG stays; struck from the
retire list. Deleted in #382 (no consumer anywhere): `cli/analysis_server.py` + console entry,
`SymbolAnalysisEndpoints.cs` + Map call, frontend `symbolVerdict` + analysis config, Stooq and
Binance providers. OWNER ACTION on the Mac (my runner refuses launchctl): `launchctl bootout
gui/$(id -u)/com.tradepro.analysis-server && rm ~/Library/LaunchAgents/com.tradepro.analysis-server.plist`.

**NEXT PR (not started — a half-removal is the exact fault shape we are killing, so whole or
nothing):** the `tradepro-data-worker` / `data_ops` lane, disabled since 23 Sep. Every edge:
- Python: `cli/data_worker.py`, package `tradepro_strategies/data_ops/`, `features/data_worker.feature`
  + `features/steps/data_worker_steps.py`, `scripts/data-worker.sh`, pyproject `tradepro-data-worker`.
- API `OpsEndpoints.cs`: the "Data ops" region from the comment at ~line 201 through
  `/complete-data/{requestId}` (~line 415): `run-data-validate`, `run-data-backfill`,
  `run-data-reload`, `poll-data`, `complete-data`, the three `Data*Kind` consts, and the
  Phase C-Backfill validation helpers that follow if nothing else uses them.
- API `DataTrustEndpoints.cs`: `POST /ibkr/fetch-bars` (~1203–1262) and its comment; KEEP `/ibkr/status`.
- Frontend `client.ts`: `runDataValidate`, `runDataBackfill`, `runDataReload` (~470–520), `ibkrFetchBars` (~2150–2205).
- Frontend `settings/DataHealthSection.tsx`: the fetch form inside "IBKR Bar Harvester" (state 634–645,
  `onFetch` 658–696, form rows ~785–815) and the whole "Data backfill / reload" subsection
  (state ~1068, callers 1083/1130/1257, title ~1924).
- MCP: `tools.py` `ibkr_fetch_bars` (3244–~3320); `server.py` allow-list line 46, comment 652–656, tool 809–~850.
Verify: backend build, `npm run build`, python import, gate test; then grep the five route names repo-wide = 0.

CI note: ci-tests runs for #381 and #382 queued from 20:19Z with no jobs assigned for 10+ min
(Actions status page green; a "Deploy API to Azure App Service" run from a workflow not in main
has been queued since 08:03Z). Merges wait on CI; no admin override.

### 2026-11-11 (20:30) — RULING: one golden bar store, one writer, one read path (PR #380)

Owner: *"one golden source", "one centralized data store and endpoint", "cut down redundant
codes", "clear the documentation and start from fresh if u need to", "why do we come to this
again and again".* Inventory (read-only agent, 11 Nov): TWO live stores (Postgres
`ibkr_price_bars` + parquet/S3 bar_cache) and THREE legacy caches still written
(`~/.tradepro/cache/yahoo/1d`, `~/.tradepro/cache/intraday`, write-on-miss everywhere); four
writers into Postgres; `/marketdata/candles` is LIVE YAHOO + a Postgres tail; the intraday
chart reads Postgres; ~30 direct parquet readers; an analysis-server lane with no consumer.

The ruling now lives IN THE REPO: `docs/DATA_ARCHITECTURE.md` (store / writer / read path /
freshness / provenance; full inventory with KEEP or RETIRE per item; 7-step migration order;
superseded docs) and `strategies/tests/test_one_golden_bar_store.py`, which FAILS the suite on
any new `ibkr_price_bars` reference, direct parquet read of bar_cache, or direct yfinance bar
fetch outside a frozen allow-list that may only shrink. Proven: a planted file fails it.
Removed: DATA_CONTRACT.md, data-sourcing.md, PARQUET_HISTORY_GAP.md, the volue/Sentinel
artefacts and the SpecFlow leftovers in docs/. Kept: docs/*.py (the trader's quant spec).

Next PRs in order: (2) API `bar_cache` provider (Parquet.Net + S3; local dir for tests) as the
default for `/marketdata/candles` — BLOCKED on the EC2 role reading `bar_cache/*`: the
ccit-infra change is written at the owner's request as a patch (my runner refuses to author
IAM grants); (3) frontend single call; (4) Postgres writers off, table dropped after a parity
week; (5) direct readers through `BarStore.get`; (6) legacy caches deleted (adj_factor
decision); (7) newest-bar timestamp beside every grade.

### 2026-11-11 (20:05) — a THIRD diagnostics gap: /ibkr/status reported a structural null (PR #379)

`competing`, `connected`, `authStatusRaw`, `accountSelected` on `/api/integrations/ibkr/status`
read null on the live box ALL DAY — not because nothing happened, but because `IBKRClient` is a
transient typed HttpClient and those verdicts were auto-properties on the instance that ran
ssodh/init. Every other instance, including the one serving /status, read null. The `connected`
flag is THE discriminator between "our brokerage session is not connected" and "IBKR's feed is
dark", and it was unreadable from the desk while the feed was dark 14:31–17:18Z and again from
the 19:38Z redeploy onward (still dark at 19:43Z, lines 0/80). Moved onto the singleton
`IBKRSessionCache`; the client reads through. Rule: a diagnostic that CAN only ever say
"unknown" reads as "nothing to report" — check the lifetime of whatever holds it.

Also recorded: the 5m lane's own run with #378 wrote SPY 62 bars for 11 Nov (14:30→19:35Z)
— from **yfinance**, labelled, because `ibkr_web` history failed `network` at 19:40Z in the
same dark spell. Three IBKR reads (snapshot, history, account/orders) failing together =
session-level, not a market-data entitlement.

### 2026-11-11 (19:40) — the 5m lane NEVER wrote the open session; a dark quote left no trace

Owner direction today: "logging and diagnostics is key", "data harvesting is key as all
decisions depend on it", "lets sort any api connectivity".

**Data.** `com.tradepro.bar-cache-harvest-5m` runs every 30 min through the US session and
reported `109 complete / 7 partial / 0 failed … source=cache` at 16:26Z, 16:58Z and 19:07Z —
while NO symbol held a single 5m bar for 11 Nov. Reproduced on SPY with a window covering
Mon–Wed: "78/78 gold, source=cache" (78 bars = ONE session). Cause: the delta-mode block in
`BarStore.get` capped the fetch at `_last_settled_session` for EVERY resolution; the
non-delta clamp 50 lines below has carried `_is_daily_or_coarser` since 1 Sep. Same file,
two write sites, half an idea applied. Fixed (intraday exempt; the daily guard and the
clock-stable GRADE are unchanged) with a behavioural test that drives `BarStore.get` with a
recording provider + frozen clock and FAILS on the unpatched store (1 call, 0 bars).
Expect: from the first 5m run after the Mac lane syncs, today's partial bars appear;
`good_for_today` still grades on settled sessions only.

**Connectivity.** IBKR market data was DARK 14:31Z–17:18Z (one OK at 16:32Z) with the line
budget peaking at 20/80 — so NOT our oversubscription and NOT contention (the owner confirms
all IBKR access is centralised; live is read-only via the website + Flex). Live again by
19:13Z, cold symbols included: IBKR-side, self-healing, the 12 Sep shape. The only record was
the 15-min probe lane's log; the API's dark branch logged NOTHING and told readers "another
client holds the session". Fixed: structured warning per dark read (symbol, conid,
availability code, lines in-use/max/peak, saturated, auth state), reason text states the
three causes and how to tell them apart, `marketData.lines` returned, probe records it.
Probe also flagged `fill read UNPRIMED` at 15:01Z/16:02Z/19:08Z; `/ibkr/orders` answered 40
rows at 19:14Z — intermittent, not yet explained, server logs needed (AWS SSO expired).

**Not needed:** more Flex queries — Flex is end-of-day LIVE statement data; this gap is paper
intraday market data + the logging around it.

### 2026-11-11 (15:15) — "THE strategy" places nothing: ichimoku_equity has run NOWHERE since 23 Sep

Found while asking why T212 demo holds 0 positions yet the ledger shows ichimoku_equity with
47 confirmed fills. Facts, all read from the OMS, the broker and the schedulers:
* ichimoku_equity (T212_DEMO): 83 orders, 10 Jul → **23 Sep**. 47 BUYs broker-confirmed;
  36 SELLs of which **35 are reconciler-written** (`position-reconcile`) and 1 broker-confirmed.
  closedTrades 0, realised 0 — by the ledger's own rule, and permanently (T212 history keeps
  ~250 orders; the Sep executions are gone).
* 28 Sep note: "T212 clear, Ichimoku retired from it." That is when the 35 exits were stamped.
  The 11 ichimoku lots the OMS still shows are offset 1:1 by strategy-less shorts written the
  same day — net 0 per symbol, so no sync is needed; the per-strategy view is the phantom.
* **No scheduler runs it**: no launchd plist on the Mac (momentum-ibkr, swing-ibkr only),
  no EventBridge rule in eu-west-2 (only `signal-audit-equity`, which AUDITS signals nightly
  and places nothing). `ichimoku_equity_ibkr` (the IBKR clone) has 2 July fills and no lane either.
* desk-check (pushed 15:12) rates it `[ok] … DORMANT, not failing — last was 49 days ago`.
  It states the number, so it is not a silent all-clear, but a retired strategy graded ok is
  how 10 Nov's "Ichimoku on T212 = THE strategy to prove" went unchallenged for a day.

Owner decision needed (not mine): revive ichimoku_equity on IBKR paper under the one-broker-
per-strategy ruling (its clone config exists: `ichimoku_equity_ibkr`, DUP656969), or declare
it a backtest-only result. Until then every "THE strategy" claim is about a backtest, not paper.

Lesson of the day: a sleeve's fill COUNT is not evidence it is running. Ask three things
before calling anything live: last order date, which scheduler fires it, and whether its
exits are broker-confirmed or reconciler-written.

### 2026-11-21/22 (Sat night) — shadow books, two lanes off the Mac, the chart was on Yahoo for six months

**Shipped (all merged, CI green, verified live):** #447 SHADOW_BOOKS_V1 (swing, pullback, SPY<50d
defensive rotation, SPY<200d intraday tag; nightly, no orders, pre-registered marks; MCP
`get_shadow_books`) · #448 live-risk as a Lambda job (reads the book through the API's Flex
route, no Flex secret on the function; rule `tradepro-live-risk` 22:50 UTC, verified Input,
hand invoke = the Mac's result) · #449 intraday setups board (rules 7/2 conditions + levels per
5m bar; MCP `get_intraday_setups`) · #450/#451 the 5m harvest as a Lambda job (`harvest_5m`
every 10 min 14–21 UTC, 2-day window; `market_movers` its own job at :05/15; `harvest_5m_repair`
7-day window 21:30) · #452/#453 chart: 1m/5m/daily pills, zoom −/+/Reset, full-screen ·
**#454/#455 production charts read the golden store** · #456 sell-off technicals V1: all 3 FAIL.
Disabled `tradepro-preearnings-watch` (fired a retired job every 5 min).

**The finding that matters.** `frontend/.env.production` had `VITE_DEFAULT_PROVIDER=yahoo` since
the May initial commit. Every deployed chart read Yahoo (1m only 7 days back, 5m only 60) while
the 11 Nov one-store ruling and #386 said the store. Found only when the owner said "graph gives
error on 1min for any other day than 1D". Yahoo is now not registered as a candles provider at
all (`/marketdata/providers` → `bar_cache` only). Lesson: a ruling's structural test must cover
the config the deploy ships with, not just code paths; one live probe with the UI's exact
parameters found it.

**Second lesson (shadow books):** a forward record of CLOSED trades is losers-first until the
hold period has elapsed — the first run read "pullback FAIL" on 77 closes with 61 trades open at
a profit. Verdicts now defer until MAX_HOLD sessions have passed (pullback ≈ 26 Nov).

**Mac lanes still loaded and now DUPLICATED by AWS (compare Mon 23 Nov, then unload):**
`com.tradepro.live-risk`, `com.tradepro.bar-cache-harvest-5m`. Owner direction: EVERYTHING off
the Mac; LLM via paid API later. Long jobs (daily harvest ~1h, option-chain 35 min, order
placers) → ECS Fargate scheduled tasks via a Terraform PR; placers last.

**Open with the owner:** IBKR news — if the Web API has a news route, paste it / save
`docs/ibkr-llms.txt` and it wires like the FYIs; otherwise not built.

**Monday 23 Nov:** weekly T212 book places nothing (decision = cash). Watch AMD/MU vs their
stops (any stop sell = MKT, full qty, filled). First Lambda `harvest_5m` fires 14:00 UTC.

### 2026-11-22 (eve) — three more lanes off the Mac (#458, #459)
`ibkr_health_probe` rate(15m), `refresh_universes --push` 07:30Z, `trade_alerts` cron(7/15) are
Lambda jobs with EventBridge rules (Inputs verified), each hand-invoked OK on the deployed image.
trade-alerts CLOSES paper positions, so its dedupe ledger left `~/.tradepro` for settings-kv
`trade_alerts_fired` (Mac + Lambda share it; legacy file imported once) and the order book is
checked for an exit already enqueued before any close. Run-log rows from the function carry
`machine=lambda:tradepro-jobs` — Mac and Lambda probe rows are identical. #459: refresh_universes
pushed 1,686 symbols and was graded FAILED because `main()` returned None; fixed. Pre-existing:
nasdaq100 / nikkei225 Wikipedia tables no longer parse (same on the Mac) — not yet fixed.

**Mac plists now duplicated by AWS, unload after Monday's compare:** live-risk, bar-cache-harvest-5m,
ibkr-health-probe, refresh-universes, trade-alerts (and drop trade-alerts/live-risk from
`desk_check.SCHEDULED_JOBS` when unloading). Stays on the Mac for now: desk-check (grades launchd;
rewrite last), daily-digest (tails Mac lane logs), screener-daily (21 min), bar-cache-audit (local
parquet tree), long jobs + placers → Fargate (Terraform PR next).

IBKR Web API notes from the owner accumulate in `docs/IBKR_WEB_API_NOTES.md` (websocket `blt`
bulletins so far; news section still awaited).

**Fargate (later that evening):** ccit-infra #3 merged (owner: "u can merge" over the pre-existing
red OIDC plan check) and applied twice — cluster `ccit-dev-tradepro-jobs`, task def, schedule
`…-harvest-daily` 21:30 London DISABLED. Hand run of `harvest_daily --no-email`: harvest 207/207
in 4 min, but harvest-scope rc 2 (wrapper omitted `--symbols`; fixed #462 with a test that parses
every follow-up's argv against its real CLI) and the evaluation took **56 min vs 44 s on the Mac**
— an empty container reads ≈100k symbol-month objects from S3 one at a time. Fix is a persistent
EFS mirror at `/tmp/.tradepro/bar_cache` (ccit-infra #4, OPEN — the classifier will not merge over
the red check; owner merges, then dispatch `terraform-apply` twice). Mac harvest plist stays loaded
until a Fargate run matches the Mac's minutes. Detail: `strategies/LAMBDA_MIGRATION.md`.

### 2026-11-24 — REVIEW TRIAGE (the owner's other agent reviewed TradePro over MCP at 08:45 London)
Triage of its findings, with what was done:
- "Mac worker DOWN 14 days, compare caches 16 days stale" → the compare worker and its caches were
  RETIRED with the desk cut (10 Nov); the /health verdict still coloured red on its heartbeat. Fixed:
  the worker is reported as `retired` and no longer drives the verdict; compare freshness does not
  either. Lane health = /api/data-readiness + the desk check.
- "Options screen dead since 20 Nov, 44 degraded runs" → that lane is retired (wheel failed its
  backtest); options are the income engine. Readiness row removed.
- "5-minute bars broken since 23 Nov" → the Lambda 5m lane was healthy (213 of 214 gold); ONE
  symbol a bar short graded the run `partial` → "consecutive degraded". Status is now `ok` unless
  a refresh was refused or >5% of the scope is short.
- "studies.json not found" → the evidence register lived under frontend/src/data, which no image
  copies. ONE copy now in `tradepro_strategies/data/studies.json`; the frontend imports it from
  there; structural test forbids a second copy.
- "get_strategy_rules does not know momentum_rotation" → added, read from the live Params + the
  paper strategy's trailing stop; lookup prefers an exact name ("momentum" no longer resolves to
  the rotation).
- "get_paper_strategy_status 0 vs list 3" → status now returns the API's list (the host-local
  registry is informational).
- Income engine gaps quoted from my first-draft ledger strings → ledger gate text refreshed from
  the spec's §10; settings seeded into settings-kv `income_engine` (editable, source = kv).
- NOT changed: fill attribution / assumed fills (real, bigger: next), swing forward-test verdict
  (owner ruled swing closed, scorecard only), rotation backtest over MCP timing out (needs an async
  job), live FX (no balances route), Ichimoku's fate (owner decision; it stays STOPPED).

### 2026-11-24 07:01 UTC — ROTATION TICK CUT OVER TO FARGATE (atomic)
Cold Fargate fill 79 min (22:37→23:56, same decision as the Mac, board published); warm run 7m41s
exit 0. Image gained `ib_insync` (#469) because without it the account-state step logged
"genuinely unavailable — skip". ccit-infra #6 set the schedule ENABLED (apply 07:01:16); the Mac
plist `com.tradepro.paper-momentum-rotation-ibkr` was booted out at 07:01:34. ONE host ticks the
book: `ccit-dev-tradepro-jobs-rotation-tick`, rate(15 minutes). desk_check no longer grades that
plist. Lesson: never chain a local destructive step (bootout) after remote steps in one command —
a network reset mid-chain would have unloaded the plist with the schedule still DISABLED; caught
and stopped before the bootout.

### 2026-11-23 (night) — FIVE LANES OFF THE MAC; rotation tick → Fargate; EFS wiped; S3 repaired
With the owner's SSO: S3 November partitions verified repaired by the Mac's 21:30 harvest (16 rows
2–23 Nov per name); EFS mirror wiped (415 bad files). Lambda compare done for the day (run-log /
Lambda results): harvest_5m, ibkr_health_probe, refresh_universes, trade_alerts, live_risk all ran
on Lambda today (live-risk published + mailed at 22:50) → the five Mac plists are UNLOADED
(live-risk, bar-cache-harvest-5m, ibkr-health-probe, refresh-universes, trade-alerts) and
desk_check no longer grades trade-alerts/live-risk. The ROTATION tick does NOT fit Lambda (hand
invoke timed out at 900 s reading ~180 names' history from S3 cold) → retired there, rule deleted;
it is the Fargate schedule `ccit-dev-tradepro-jobs-rotation-tick` (ccit-infra #5, rate(15m),
DISABLED). First mirror-filling Fargate run started 22:37 UTC. Cutover = enable the schedule and
bootout `com.tradepro.paper-momentum-rotation-ibkr` in the same minute, once a warm run shows the
Mac's ~3 min. Income engine rules live: scans 13:45/16:30 London, monitor 21:15 (ran once, ok).
MCP: income_scan / income_monitor / income_ledger (#467). News fallback fixed for the remote MCP
container (#467). Still on the Mac: harvest-daily (Fargate schedule DISABLED until a warm run),
option-chain-capture, screener-daily, resource-intraday, bar-cache-audit/mirror, desk-check,
daily-digest, paper-momentum-ibkr, weekly-t212, job-runner, deploy-sync.

### 2026-11-23 (eve) — OPTIONS INCOME ENGINE built to the other agent's spec (PR open)
Owner wants put-credit-spread income trades flagged before they are found by hand; a full spec
arrived from the owner's other agent and is committed (account details scrubbed) as
`strategies/INCOME_PUT_SPREADS_V1.md`. `tradepro_strategies/income_spreads.py` implements stages
A–F (gates → monthly expiry 25–60 DTE → short strike ≤ 30-day CLOSING low with |Δ| 0.15–0.30 →
LIVE pricing via the API's IBKR chain route → lognormal P(full profit) ≥ 70% → sizing to £3k/£6k
caps → score, top 3) and H (monitor: take-profit 50%, swing-low exit, gamma, keyed alerts).
Stage G (IBKR combo instruction) is the other agent's — TradePro creates no order. §9 acceptance
tests replay §10 (15 pass). THREE SPEC-vs-GOLDEN CONFLICTS resolved in favour of the golden
replay, owner to confirm: (1) widths [5,10] first-that-works would build 270/265 → default order
[10,5]; (2) 18 Dec monthly is exactly 25 DTE on 23 Nov and "nearer wins" would pick it over Jan →
set dte_min 26 if Jan was intended; (3) the §10 long leg 2.20/2.75 is 22% wide vs the 15% leg
gate → hard gate on the SHORT leg only, long-leg width = warning. Live scan tonight: JNJ/KO have no
strike below the 30-day low with Δ ≥ 0.15 (too far OTM to pay), JPM/XOM in downtrends — zero
candidates, every reason printed. The monitor priced the ledger's open spread live. Lambda jobs `income_scan`/`income_monitor` registered; EventBridge rules
(13:45/16:30/21:15 London) need owner SSO. Ledger = settings-kv `income_put_spreads_manual_trades`.

### 2026-11-23 — Fargate run 2 CLOBBERED November in S3 (read-through failed, store read as empty)
ccit-infra #4 (EFS mirror) merged and applied Sunday night; the hand run on the EMPTY mount failed
every S3 download (temp file in /tmp, rename onto EFS = EXDEV), the mirror's fail-safe answered
"absent", the harvest fetched 10 days and WROTE 7-bar 2026-11 partitions for 207 names through to
S3 (`0G/207S`); the evaluation ran in 6 s and published "session 2026-11-19, conditions None" over
Sunday's good one. Fix PR: temp file beside its target; non-404 download failure RAISES
`SharedStoreUnreachable` (never read a store you cannot reach as empty); dirs created on a miss
are removed. REPAIR = tonight's Mac 21:30 harvest merges full local partitions and uploads
(Mac must be AWAKE). **EFS still holds the 7-bar partitions — wipe before ANY Fargate run**
(needs owner SSO); schedule stays DISABLED. Also today: the Mac slept 10:27→18:09 UTC so the
rotation lane missed the whole session (lane healthy; first tick 18:09 clean, 0 orders, book
matches IBKR); MU's board "today" showed FRIDAY's −13.9% beside a live +18% price — fixed in the
same PR (`_live_session`: "today" only describes the live session).

## 2026-11-25 (eve) — the Fargate tick decided an exit and sent nothing; risk-guardrails spec pre-registered

- **Execution defect found and fixed (PR #477).** AMD closed below the rotation sleeve's trailing stop on 24 Nov. Every Fargate tick on 25 Nov decided `exit-trailing-stop`, logged `AUTO-OMS · SELL AMD`, and no order reached the OMS. Cause: `Dockerfile.lambda` hand-listed its packages and omitted `httpx`, which the OMS push imports; the ImportError was a warning + return and the success line printed anyway. Fix: the image installs pyproject's dependencies (core + `ibkr` extra) via tomllib; the OMS router refuses to start without httpx; `AUTO-OMS` prints only when the push happened; a structural test checks every third-party import on the paper path is declared. Merged after the close; the Fargate schedule pulls `:latest` at each launch. **Verify** the aws-lambda-jobs rollout and that the first post-deploy tick raises the AMD SELL (26 Nov is Thanksgiving — US closed; 27 Nov half-day).
- **How to read a tick without CloudWatch:** `GET /api/paper/snapshots/<strategy>-<date>` carries `decisions`, `recent_rejections`, `recent_fills`. Decisions present + rejections empty + no OMS row = dropped between router and POST.
- **Risk guardrails spec pre-registered:** `strategies/RISK_GUARDRAILS_V1.md` (owner's spec via another agent, scrubbed of account figures and positions). Live book is READ-ONLY; TradePro proposes, never places. Seven open owner decisions listed in §11. Build order proposed: repair check → hedge sizing → call manager → alerts.
- Standing rule confirmed again: a lane's dependency list has ONE source (pyproject). Any Dockerfile that pins packages by hand is the allow-list failure shape.

## 2026-11-25 (late) — the fixed tick placed the AMD exit, then nearly placed it twice

- 21:22 UTC, first tick on the fixed image: SELL AMD ×7 reached the OMS (SUBMITTED, broker id 125427032, IBKR PreSubmitted for the next session — Thu 26 Nov is Thanksgiving). The path that was silent all day works.
- 21:38: the daily bar rolled at the 21:30 harvest, the next tick re-decided the same exit, the client id (seeded from the bar) changed, the OMS in-flight dedupe only looked back 15 minutes, and a SECOND SELL 7 was enqueued (PENDING_APPROVAL, never reached the broker; rejected by hand). Two fixes: **#479** (chassis: one working exit per position — a live SELL at the OMS withholds another, `exit-already-working`) and this PR (OMS: a SUBMITTED/WORKING order is in flight however old; the 15-minute window applies to PENDING_APPROVAL only). Until #479 is live every tick creates a superseding pending duplicate; harmless while the market is shut, which is why both go in tonight.
- Rule, again: the dedupe key was the BAR, the thing being protected was the POSITION. Idempotency must be keyed to what must happen once.

## 2026-11-25 (night) — harvest-daily on Fargate; deploys touch only what changed; desk fixes from the owner's screenshots

- **harvest_daily cut over to Fargate** (ccit-infra #7 applied 23:3x UTC): schedule `ccit-dev-tradepro-jobs-harvest-daily` ENABLED, cron 21:30 Europe/London MON–FRI, same command as the Mac plist (mail on). Timed run on the warm mirror: 207/207 gold in 6 min, whole run 19 min 51 s. Mac plist `com.tradepro.bar-cache-harvest-daily` booted out and moved to `~/Library/LaunchAgents/unloaded/`. First scheduled run Fri 27 Nov (Thu is Thanksgiving) — check the run log and the evening evaluation that night. Remaining Mac lanes: pullback IBKR tick, weekly T212 rotation, chain capture, screener, desk-check, digest, paper-job-runner.
- **Deploys** (#482): `aws-build-push` builds only the images whose context changed; `aws-redeploy` no longer `--force-recreate`s. A strategies-only merge should leave the API container up — verify on the next one (#484) that `/health/details` gitSha does NOT move.
- **Owner screenshots, 23:19–23:23:** the 502 was the redeploy restart (fixed above). The desk check's "EXECUTION BROKEN — exits 0/2" and the board's "SELL AMD · paper: rejected" were both reading dead duplicate rows beside a sell working at IBKR (#484). The spread builder opened on the wrong expiry with a 20-strike window that could not contain the board's legs (#483).
- Fargate on the full-dependency image: tasks start 31–40 s after launch; the 15-minute tick cadence held.

## 2026-11-27 (Fri, half-day) — first stop exit end to end; SPY under its 200-day; half-day record "not final"

- **AMD stop exit filled at the open** and came back confirmed (OMS FILLED with a broker id). The three dead rows beside it from Wednesday night were the pre-guard duplicates: none reached IBKR, one superseded by the OMS, two rejected by hand. Guards #479/#480 have been live since.
- **Harvest ran on Fargate for the first time** (schedule 21:30 London): readiness ALL CURRENT, 207/207 from IBKR, evaluation published 21:40 with the 27 Nov closes. Mac plist stays unloaded.
- **SPY has closed BELOW its 200-day since 20 Nov.** The core engine checks the market only at a decision (next 15 Dec), so it stays invested by rule; the biweekly/weekly models decided on 27 Nov with an EMPTY list = cash. The board header still said "above its 200-day: invested" from the 13 Nov decision — it now states both readings and what 15 Dec would do (this PR). The daily ranking shows all ten names "leaving".
- **Board showed AMD as a BUY row after the sale** — a stopped-out pick now reads "STOPPED OUT · in cash until 15 Dec". The strategy itself never re-bought (sold-this-cycle guard; orders today 0).
- **Intraday record read "not final" all evening** on the half-day: completeness waited for a 15:55 bar; now the session's own close from the XNYS calendar (12:55 on early closes).

## 2026-11-28 (Sat) — review agreed; Stage 1 under way; 5m lane on Fargate; docs scrubbed into the repo, figures into kv

- **Direction (owner + other agent's review, both PRs replaced by #493):** Stage 1 = (1) exposure by segment option-adjusted, (3) events inside every option's life, (17) put-book manager; Stage 2 = income scan fixes, covered-call manager, FOMC stress before 9 Dec, daily analysis pack; one item at a time; EVERY capability exposed over MCP (owner, 28 Nov). The owner's figures, positions and legs are NOT in the repo: originals in settings-kv `docs_live_book_lessons_2026_11`, `docs_options_signals_review_2026_11`; owner parameters (floor, milestones, reserve, caps, credit rules, want-to-own flags, segment map) in settings-kv `risk_guardrails`. `RISK_GUARDRAILS_V1.md §12` records what the review supersedes.
- **Item 1 SHIPPED (#495):** `live_exposure.py` → `live_risk` artifact `exposure` block, MCP `live_book_exposure`, card block. Deltas from the API chain route, Black-Scholes-from-mark as the labelled fallback, missing greeks are NAMED gaps. First publish 14:23 UTC from the 27 Nov statement: all legs priced; one segment over the cap (figures in the artifact, not here).
- **Item 3 (this PR):** income rows carry `events` (earnings + catalysts + FOMC/CPI/jobs) and warn `macro_event_inside_expiry` (display + warning, not a gate until pre-registered); `events.earnings_moves` = the symbol's moves on its own past prints (keyed to report dates, so non-earnings shocks are excluded by construction); MCP `events_for_contract`, `earnings_moves`. The live-risk rows already carried events (verified, FOMC 9 Dec / CPI 10 Dec present).
- **5-minute lane moved to Fargate** (#492 + ccit-infra #8): every 10 min 09:00–16:50 New York, repair 16:50; retired on Lambda. Cause: the 900 s ceiling cut a 214-name scope short each session — held names late in the alphabet went days without 5-minute bars while readiness read "all 100 symbols covered". Scope now harvests held names first.
- **Desk fixes from the owner's screenshot (#491):** symbols on the rotation board are clickable; the 5-minute cell says when a name's bars end instead of "not in yet"; the P&L strip no longer fails on an unattributed fill (NULL strategy_id key).
- Still open: #358 (research PR from 9 Nov) untouched; post_earnings_puts still has a Lambda job + MCP tool + view (parking list).
- **Item 17 (put-book manager) built the same day:** `put_book.py` → live-risk `put_book` block, MCP `put_book`, card block. Rules 1–5 as the review states them; cheap-exit triggers; cash calendar by expiry month vs the reserve; hedge coverage gap. Two OWNER INPUTS gate it: `risk_guardrails.cash_available_usd` (unset → ACCEPT is never granted, by design) and per-contract conviction exceptions (`want_to_own.<SYM> = {"default":…, "accept":["YYYY-MM-DD:strike"]}`). On the 27 Nov book the policy matches the owner's own classification except where those inputs are missing (figures in the artifact and the private memory, not here).
- **Evening/night 28 Nov:** #502 FOMC stress test merged (MCP `fomc_stress`). #505 covered-call manager (item 4): `covered_calls.py` → live-risk `covered_calls` block, MCP `covered_calls`, card block; ~0.30Δ plain calls only INTO strength, roll up/out at Δ≥0.5 or within 5% of the strike, roll down at 50% captured, premium floor from kv. #506 trade-fit panel (item 19): `trade_fit.py` (TRADE_FIT_V1) scores one symbol on 7 setups; a failed study cannot be the best fit; long side BLOCKED past the sector cap; the live-risk lane pushes `today-setups/trade-fit` AFTER the book (held first, 240 s budget); MCP `trade_fit(symbol)`; the panel sits under the chart header. Thresholds/evidence in kv `trade_fit`. Rule kept: intraday conditions read ONLY a live session; the covered-call manager shares that one read (it read Friday as Saturday's strength before).
- Still to do from the review: daily analysis pack as ONE MCP tool (item 18), park post_earnings_puts by config, RENKO_REVERSAL_GATES_V1 doc, trade-fit evidence from the ledger (v1 shows study status only).
- **28 Nov late — other agent's feedback (#507) worked through:** #508 put book (dated cash input, EARNINGS_INSIDE at any DTE, stricter cheap exit + top 3, owner override beside the engine verdict, early-assignment flags, cumulative cash calendar with "after planned closes") and MCP `owner_inputs` + `set_owner_input` — the ONLY write on the remote surface (cash_available_usd, fomc_hike_odds_pct, put_override; reason required, dated, `owner_inputs_log`). `trade_fit` was NOT registered after #506 (lost @mcp.tool() in a rebase; grep test passed) — fixed; a structural test now builds the real read-only server. #509 earnings: one row per print at the central store read; earnings_moves n=0 is never verified. #510 trade fit: no short/call spread after a post-earnings gap-up; history depth shown. #511 income monitor: unmonitored combos listed; stale closes labelled; API chain `?expiry=` names its own month.
- **Open (AWS / owner):** EventBridge `income_monitor` runs 21:15, BEFORE the 21:30 daily harvest — move it after; rules are hand-made (not Terraform). Owner inputs to record via `set_owner_input`: cash available, NVDA Dec 205 decision. Recheck ABBV JAN27 strikes in a live session (Saturday: every uncached month empty).

## 2026-11-29 (Sun) — S3 union repair, trade fit any symbol, sector leaders, Undecided, post-earnings puts parked

- **5-minute S3 union repair DONE:** the 86 November 5m files truncated by the two writers (Mac mirror + Fargate partial delta) now hold the union of both copies (+91,907 bars). Verified read-back: counts = manifests, no duplicate timestamps, last day 27 Nov. Bucket versioning keeps every prior copy. Mac mirror lane retired; #515 makes the delta write read through first.
- **#519/#520 trade fit:** any symbol scored (full harvest on Fargate after 21:30; held names in the Lambda; one name on demand over MCP); GICS sector map; strong-stocks-in-weak-sectors list (candidates only — SELLOFF_TECHNICALS_V1: no directional edge) excludes sector funds.
- **#521 trade fit "Undecided":** an unchecked condition is not a fail. When checking it could lift a setup over the bar, the verdict reads "Undecided … if <what to check> checks out", not "No trade" (PANW, agent review).
- **post_earnings_puts PARKED by config** (review "cut or park"): settings-kv `parked_feeds` (code default parks it; `{"post_earnings_puts": null}` revives). The job pushes a PARKED marker in place of candidates; the view says parked + why; the rail entry, the digest section and MCP candidates are gone. The forward record (strategy_candidate_log, 134 rows / 56 names to 16 Nov) KEEPS accruing — `keep_forward_record: false` stops it. NOTE: its study did NOT fail (8/8 gates, named weak pass); it is parked because it does not license funding.
- **Open:** trade fit's own sector gate on income put spreads (not in INCOME_PUT_SPREADS_V1) fails every sector leader by construction — owner decision. Chain strikes empty all weekend at our gateway — recheck in session Monday. live_risk_refresh duration in held mode — check Monday 07:20.

## 2026-12-09 (Wed) — backtests over MCP: one-file price snapshot, any universe, grid sweeps

- **#589 nightly price snapshot:** the harvest writes ONE parquet of every harvested name's daily history (`_snapshots/daily_panel`); `backtest_momentum_rotation` loads it in seconds on the server (was 25+ minutes through S3 and every remote call timed out). MCP `get_panel_snapshot_status`.
- **Any universe, any combination:** MCP `sweep_momentum_rotation(grid, base, periods, skip)` runs every combination of a grid per period beside the control and resumes past the 35 s limit with `skip`; MCP `get_backtest_universe` lists what is held (first/last bar, sector label). Every backtest's `data` now names tickers never eligible and why, and late starters.
- **Fixed:** names with no sector label (funds) were all sector "?" and the cap of 4 held a fund-only book to 4 names — unlabelled names are no longer counted by `sector_cap`.
- **Not held yet:** DBC, IEF, LQD, VNQ (not in the harvest). Held funds: SPY QQQ IWM EFA EEM TLT GLD SLV USO HYG and the 11 sector funds.
- **Standing caveat:** these tools run on today's names. A sweep result is a lead; the verdict test is point-in-time.
- **9 Dec PM — 93 of 220 harvested names were never put in the one price convention** (every sector fund, TLT, IWM, EFA, EEM, IBM, TXN, PFE…): dividend-ADJUSTED yahoo rows beside RAW IBKR rows, factor 1.0 on both. Long-run returns are right (TLT 2.57% vs 2.61% a year); the fault is a seam of up to a few % at each of ~35 source switches since mid-2025, and a "raw" close that is not raw. The nightly harvest now runs `tradepro-bar-cache-reconvention --pending` (25 names a night, ledger `_snapshots/price_convention.json`, a rewrite is recorded only if it reads back whole) before the snapshot. New harvest members are converted the same way.
- **DBC, IEF, LQD, VNQ added to the harvest** (`BENCHMARK_EXTRAS`); daily history from 2006 loaded by a desk reload on Fargate (IBKR).
- **Still open:** converted series keep the factors of the day they were converted; rows added after carry 1.0, so each later dividend shows as a price drop until the name is converted again. Needs a periodic refresh of factors.
- **9 Dec — MCP `get_price_panel`:** closing prices for any held tickers as paged CSV text (weekly default, monthly, daily; total-return or raw), so an agent with a sandbox and no internet can build its own strategy. ~12,000 values a call; 15 funds weekly from 2006 = 2 calls.

## 2026-12-10 (Thu) — fund histories for the reviewing agent's allocation tests

- **Harvest list** gained BIL, SHY, TIP, UUP, VIXY (#593). UUP and VIXY had sat unharvested since 9 Nov.
- **History reload** (Fargate, IBKR, 08:05–10:20 UTC) filled GLD 2008–10, DBC 2023, VNQ 2008 and loaded TIP and LQD from 2006. **IBKR serves IEF and SHY from Aug 2017 and BIL from May 2017 only.** A reload that overlapped the US session on 9 Dec left whole years missing and still exited 0 — read the store back, never the exit code.
- **Candles** (#594): `interval=1wk` or `provider=yfinance` is a 400 with the reason, not a 500. Weekly and monthly closes come from `get_price_panel`.
- **Nightly price conversion** (#594, this PR): funds are converted before single stocks, and yahoo history from BEFORE a symbol's first stored bar is added back to Jan 2006 (rows labelled yfinance). Names already in the ledger are not revisited: a recorded name that starts late keeps its start until it is re-run by hand with `--symbols`.
- Open: a periodic dividend-factor refresh for converted series.

## 2026-12-10 (Thu, late) — timing / cycle / repair specs: what is registered and what is decided

- **Merged tonight:** #595 early fund history, #596 spread list states its prices are the prior close, #598 `spread_check` measures distances from the live price (`spot_source`, `spot_is_live`; the chain route returns `spotSource`). Ten allocation funds verified complete in the 22:25 UTC snapshot. NOT fixed: "spot stream never warmed" on the chain route — cause not established.
- **Registered, nothing run:** `strategies/RED_GREEN_TIMING_GATES_V1.md` and `strategies/CYCLE_AND_SHORT_HOLD_GATES_V1.md` (#597), Amendment 1 in both (#599). Owner accepted on 10 Dec: grade cost at expiry not a credit; mined filters need t ≥ 3 / 3.5; the cycle and short-hold tests run as MODEL results (no bid/ask history is held).
- **Owner delegated three decisions ("use the judgement as trader"), decided 10 Dec:**
  1. **Floors for puts that span earnings — build.** Each choice also shows cost per unit of loss removed; a "close the put outright" row sits beside the floors; inside the 10-session deadline the row reads "do it today" whatever the day's colour.
  2. **Short-hold put spreads (red in, green out).** Liquidity gate for this lane is (mid − natural) ≤ 5% of mid, not 15%: at 15% the round trip costs about what a one-day bounce pays. A spread that misses the profit test at the first green close is closed at the second green close regardless. If the model test fails, the lane is NOT built; only forward quote recording continues.
  3. **Cycle rule vs the 7 Dec covered-call rule.** The 7 Dec rule (50% captured AND a 10% fall) governs covered calls. The cycle rule (75% captured, red day) governs call SPREADS only. "Expected resale credit" = the mid credit, at today's quotes, of the spread the resell rule would sell. Flags read "buy-back conditions met" / "resell conditions met" — never an instruction.
- **Repair scanner (owner spec Part A):** not started. Order drafts on the live account are left out (live is read-only, 9 Nov ruling). The long-term-hold list and cost bases belong in settings-kv, not the repo. "Marked resistance" is undefined: the 20- and 50-day averages only until the owner defines it.
- **News tag (Part B):** the move label is computable from bars for all history. No stored headline history was found, so the news half of the test is expected to be "coverage too thin" — to be measured, not assumed.

## 2026-12-11 (Fri) — cycle / short-hold result, floors, repair scanner, and why the session was dark

* **CYCLE_AND_SHORT_HOLD_V1: both FAIL** (model result, no implied-volatility change; `strategies/CYCLE_AND_SHORT_HOLD_V1_RESULT.md`, register `cycle_and_short_hold_v1`). Red in / green out on six single names is worth −0.2% of width against any day with no bid/ask cost; index funds +0.3% (t 1.0). Cycling a 75%-captured call spread: +0.76% at mid, the same as its random-walk placebo. The short-hold lane is not built. Lesson: the cycle MODEL shows +0.7% on random walks (the event picks under-estimated volatility), so run the placebo before reading any model result.
* **Cost input is weak.** Every captured option quote is from after the close; measured bid/ask cost was over 100% of the mid credit on several single names. No in-session quotes and no fill record exist.
* **`put_floors`** (MCP tool, CLI, Lambda job): floors for live short puts carrying an earnings report. **`put_repair`**: call spreads above underwater short puts that pass the premium test, or "none passes". Both are published by the nightly `spread_candidates` job as guarded follow-ups; no new schedule exists. The spec's 20:45 UK run and alert are NOT built (creating a schedule was denied earlier; owner to create or approve). No IBKR order drafts: live is read-only. Rule 1 needs the settings key `repair_long_term_holds` = {SYM: cost basis}; unset, the list says so.
* **Earnings inside a long-dated option was a false "no".** `events_between` asked the calendar 45 days ahead whatever the expiry, and the provider publishes dates only weeks out. It now reads to expiry and adds a labelled ESTIMATE every 13 weeks after the last report. Affects every consumer of the events window (put book, income scan, spread warnings).
* **One chain reader for on-demand lists:** `put_floors.read_chain` — IBKR first, one read at a time, Yahoo named as the fallback, and after two session failures in a run IBKR is not asked again (reason on every row).
* **The session was dark from about 15:40 UTC.** IBKR served the paper login no market data (our lines 0 of 80; held names still returned a mark). The spread check's live price, the 5-minute lane (16 names a run, all Yahoo) and movers all follow from that. Probable cause: another client on the account's one market-data session. Lasting fix is a second IBKR username: owner decision.
* **Agent feedback fixed:** `get_open_option_positions` reads the PAPER account and now says so; `/health/details` reports the retired worker and compare caches as retired. News sentiment has no scoring engine on the server; the spec's keyword status replaces it (not built yet).
* **Paper:** orphan positions closed on the owner's word (three names); one single share of another name is left with no owning strategy.
* Setting writes: `PUT /api/settings-kv/<key>` takes the RAW value as the body. Wrapping it in `{"value": ...}` stores the wrapper.

## 2026-12-19 (Sat) — swing behind a regime gate and momentum pullback, on S&P 500 members on the day: both FAIL

* **SWING_MOMENTUM_REGIME_PIT_V1** (owner spec; gates registered 2e1d58a1 before the run; `strategies/SWING_MOMENTUM_REGIME_PIT_V1_RESULT.md`; register `swing_momentum_regime_pit_v1`).
* **Swing, gate on (SPY trending, medium or high volatility at the prior close): FAIL, 4 of 5 gates.** Excess +0.92 pts a trade, 70.7% won, clustered t 1.94 against a bar of 2.0. Gate on less gate off +0.77 pts (t 2.06). **Part B (the gated paper feed) is not built; swing stays parked.**
* The regime lead is NOT a survivor effect: today's list shows +1.05 pts against +0.92 on members on the day. It is weak on its own: 2021 on, +0.63 pts with t 0.26.
* The excess sits on days when many names dip together (dates with 10+ entries: +1.43 pts; dates with 1–2: +0.31). A 3-position book takes 331 of 2,176 signals. Seen after the run: a lead, not a rule.
* **Momentum pullback: FAIL, 0 of 3.** Excess −0.29 pts in trend sessions, worst trade −39.5%. Raw +0.86% a trade on members on the day against +1.82% on today's list: the earlier +1.42% was the survivor list.
* The point-in-time cache holds no highs or lows; SPY for regime labels comes from the golden bar store. The live swing entry is `close < band` (strict).

## 2026-12-19 (Sat, later) — sector washout grid: no configuration passes

* **SECTOR_WASHOUT_V1** (owner spec; gates 612d789a; discovery committed d742b74b before the hold-out was read; `strategies/SECTOR_WASHOUT_V1_RESULT.md`; register `sector_washout_v1`). 2,520 configurations on 2008–2018, 13 carried, graded on 2019 → 2 Dec 2026. **0 of 13 pass. Nothing is built.**
* Closest: buying the members that dipped after a 5% sector fall in 10 days (≥ 3 members dipping, SPY above its 200-day): hold-out excess +1.57 pts a trade, t 2.61, 108 trades; 4 of 6 gates (2021 is 45.8% of the profit; p 0.0045 against 0.0038).
* The sector fund itself: about +1.0 pts, t ≤ 1.4. A fall in the fund with no breadth test was negative in the hold-out. Fund below its 200-day: −0.25 pts (t −2.1).
* Modelled puts and put spreads: discovery t of 10–16 came from the 50% profit-take hiding the tail; the hold-out gave −0.9 to +1.6 with losses of 20–33% of the strike.
* **Data facts:** the bar store's copy of the sector funds on the Mac mixes dividend-adjusted and raw rows (XLU: false one-day moves up to 2.8% in 2025); the study took fund bars from Yahoo. The DoltHub QQQ file has no rows; real quotes are held for SPY and XLK only. XLK option bid/ask is a median 32% of the mid.
* 2019–2026 is now a used hold-out for this idea. Only a forward record would be a clean test.

## 2026-12-19 (Sat, evening) — handover of 19 Dec: data fixes, sector-washout PAPER feed, owner's swing playbook tested

Branch `spec/forward-warning-context-v1`. Registered before any number: `SECTOR_WASHOUT_FORWARD_V1.md`, `EARLY_WARNING_V1.md`, `CONTEXT_MODEL_V1.md`, `ASIA_LEAD_V1.md`, `SWING_PLAYBOOK_V1.md` (all scrubbed of the owner's money figures and positions).

- **Flex statements 16–18 Dec missing: the Flex token expired** (IBKR error 1012 on the one read made). OWNER ACTION: regenerate in Account Management → Flex Web Service, update secret `tradepro/ibkr-flex`. The positions query returns the latest business day only, so 16–18 Dec are not recoverable from it; the §13 D2 owner-history study needs a Flex query with a date range. Do not re-read the Flex route in a loop: refused reads count toward the lockout.
- **Sector funds in the production store are clean**: all 12 match Yahoo raw closes to 0.5 pt from mid-2024, no false move at a source join. The XLU ±2.8% false moves exist only in the Mac's stale local copy. New nightly step `tradepro-bar-cache-seam-check` flags a one-day move over 3× the 60-day σ where the source changes.
- **NOT FIXED, owner decision:** SPY and QQQ rows with source `ibkr` (old local Gateway) differ from the official close on 37 and 64 sessions between Aug 2024 and Feb 2026 (up to 1.5% / 1.8%), in S3 and on the Mac. Not at a join, so the seam check does not see them. The store's rule is that IBKR rows are never replaced.
- **Option cache:** DoltHub holds SPY, DIA and the 11 SPDR sector funds; NO QQQ, SMH or IWM. QQQ cannot be refilled from it. Sector-fund download to `~/.cache/tradepro/dolthub_options/` in progress (research cache).
- **Overseas + VIX futures:** `tradepro-harvest-overseas` (nightly) writes `_snapshots/overseas_daily.parquet` (19 series from 2006, store's Yahoo provider, labelled) and `_snapshots/vix_futures.parquet` (CBOE settlements, 236 monthly contracts, 2007 on). IBKR history: Korea from 22 Apr 2025 only, Tokyo/Amsterdam 5 years, Taiwan refuses, expired futures not served. Exception written into `docs/DATA_ARCHITECTURE.md`; nothing added to the gate's allow-lists.
- **Sector-washout PAPER feed** (`tradepro-sector-washout`, nightly before the evaluation mail; MCP `get_sector_washout_candidates`, `get_candidate_log("sector_washout")`, `simulate_signals("sector_washout")`, `get_strategy_rules("sector_washout")`). The rule is one module (`signals/sector_washout.py`); replay 2019–2026 reproduces the study's 108 trades exactly (`backtests/sector_washout_forward_v1_replay.json`). F5 interval −1.45 to +4.08 pts. Forward test starts on the 21 Dec session. Members beyond the main harvest are harvested by the store's harvester into the `us_equity` tree (first night seeds ~380 names × 3 years). 18 Dec dry run: market gate off (SPY 727.39 vs 200-day 735.88).
- **TRAP:** `tests/test_one_golden_bar_store.py` rejects any new `yf.download(` / `.history(start=`. My first draft of both data files failed it. Route through `BarStore` / the harvester / `YFinanceProvider`, never around it.
- **Owner's swing playbook (SWING_PLAYBOOK_V1): both mechanical lanes FAIL on daily closes.** Fast lane 12,161 trades, mean −0.02%, excess −0.14 pts (t −2.74); trend lane 7,027 trades, mean +0.64%, excess −0.11 pts (t −0.97). The 5-minute entry, intraday stop, earnings setup and news switch are untestable on closes; the forward log is the test. The playbook's "buy weakness" table holds on point-in-time members from 2015 at about half its stated size and reverses in 2008–2014.
- **Paper accounts today:** IBKR paper = monthly momentum rotation (Fargate), relative drop (Fargate tick), momentum pullback winding down (Mac). T212 demo = weekly momentum rotation (Mac plist, $90k, 10 names).
- **Still owed from the handover:** EARLY_WARNING_V1 study (notes registered), CONTEXT_MODEL_V1, ASIA_LEAD_V1 (L4's pass wording was cut off in the handover — my reading is in the spec, owner to confirm), the `swing_playbook` feed and its IBKR paper lane, INCOME_PUT_SPREADS_V1 §13 / D2 (blocked on Flex).

## 2026-12-19 (Sat, night) — swing playbook on IBKR PAPER; what our own paper fills say

Branch `feat/swing-playbook-paper`. PR #636 (the evening's work) is merged.

- **Owner asked: run the swing playbook in the IBKR paper account, and judge rules on our real paper fills.**
- **Nightly log** `tradepro-swing-playbook` (before the evaluation mail): switches, fast-lane setup-A names and trend-lane names on the settled close, each on the candidate log (`swing_playbook`, `swing_playbook_trend`), re-priced nightly by the playbook's own exits. Rule in one module: `signals/swing_playbook.py`. Forward log starts with the 21 Dec session.
- **Two paper order lanes** (`cli/swing_playbook_orders.py`; `swing_playbook_ibkr` $5,000 a trade, 3 open, 2 a sector; `swing_playbook_trend_ibkr` $2,000 a trade, 5 open). They buy at the open after the log lists a name and sell at the open after the log closes the trade. Whole position: the log's half-sale is not copied. First possible orders: Tue 22 Dec open. Rotation and relative drop stay on IBKR paper as they are; the account is shared by strategy id (a lane never buys a name the account holds and never sells more than it bought).
- **Sells now carry the price the exit was decided on.** Before this, 0 of 111 sell fills did, so exit cost could not be measured for any lane.
- MCP `get_swing_playbook` = the log plus both order boards, with every round trip beside the log's booking of it (`book_vs_orders`). `get_strategy_rules("swing_playbook")`.
- **NEEDS the Fargate schedule** `swing_playbook_tick` (infra repo `ccit-infra`, same shape as `relative_drop_tick`). Until it is applied nothing sends orders.
- **PAPER_EXECUTION_V1** (`strategies/PAPER_EXECUTION_V1_RESULT.md`, a measurement, no gates): 261 broker-confirmed paper fills, Jul–Dec. Market at the open = the official open within about half a percent (buys +0.09% mean, sells −0.04%). Late limit buys = the close. Dip-buy signals opened 0.14–0.30% below the signal close next morning. No lane made money on real round trips (swing 14 trips −0.64% mean; pullback and rotation −5 to −8%), and the fills were not the reason: within 2 points of the same trades at official prices. 65 round trips in all: a count, not a verdict.
- **Shadow books did not publish on 17 and 18 Dec, so relative drop bought nothing on 18 Dec.** `relative_drop.open[].sessions_held` was a numpy int once the book had open trades; the publish raised `TypeError` and the step died without a record (it writes no run_log row). Fixed: the value is a plain int, and `shadow_books.build()` now passes every book through JSON, so a value that cannot be published fails that one book by name. A crashed follow-up step was only in the Fargate log; the nightly job now writes one `harvest-daily` run_log row naming any failed step.



## 2026-12-19 (Sat) — owner's own executions tested; Flex token replaced

- **OWNER_HISTORY_V1: FAIL, 1 of 5** (`strategies/OWNER_HISTORY_V1_RESULT.md`; gates 8b7925af). 84 live stock trades, 20 May–18 Dec, 24 names, from a broker trade report the owner supplied. Against the same name bought on any other day and held as long: −0.41 points (t −0.37). Mean −4.62%, 55% winners; first half +4.10 points, second half −4.70. Aug–Sep beat a random day (t 2.8, 3.6); October, half the sample, lost to it (t −2.8). One name supplied 80% of the net loss. Nearest lead: 16 same-day trades, +1.21 points, t 1.85. Options: 80% of closed contracts made cash, but assigned stock cost more than all premium kept.
- **The report and per-trade detail are PRIVATE**: `~/.cache/tradepro/owner_history/` on the Mac, never in the repo. The committed JSON and result carry counts and percentages only. Do not add names, strikes or amounts to them.
- **`/api/marketdata/candles` excludes its `to` day.** Ask for the day after the last session wanted. (Cost a wrong first run: open positions went unpriced.)
- **The broker's realised figure on an assigned sale includes the option premium.** Cross-check lot matching on exchange closes only.
- **Flex token replaced by the owner 19 Dec 12:13 UTC** in `tradepro/ibkr-flex`. The API reads that secret once at start-up, so it kept sending the old token (now error 1015, invalid) until its next restart. The nightly Python read takes the secret fresh each run. Still one read at a time: refused reads count toward the lockout.
- AWS SSO for `infoccit-admin` was renewed 19 Dec.

## 2026-12-19 (Sat) — desk verdicts: one BUY / WAIT / NO per candidate

Branch `feat/desk-verdict`. Owner's spec; rules in `strategies/DESK_VERDICT_V1.md`, committed before the code (bd264b09).

- **Judgement rules, NOT a tested edge.** Every row carries "not proven". Do not describe a BUY row as a signal with an edge. The desk places nothing; the owner places any order himself.
- **What it is**: `tradepro_strategies/desk_verdict.py`. Candidates = the published core-candidates list plus the swing playbook's 15 trend-lane names. Seven steps, first match wins: daily downtrend, book (unchanged `pre_trade.evaluate` on a purchase of about 5% of the account), earnings within 2 sessions (all NO); three falling 30-minute swing highs, a material headline in 2 sessions, more than 2% above the 50-day (all WAIT); BUY only for an uptrend pullback or a close within 3% of the 3-month low. A missing input gives CANNOT TELL and names it.
- **Readings I fixed where the spec left a choice** are listed in the spec file under that heading (swing point = extreme of 3 bars each side daily, 2 on 30-minute bars; 3 months = 63 sessions; level, stop and target fallbacks). The owner has not reviewed them yet.
- **Surfaces**: artifact `today-setups/desk_verdicts`; MCP `desk_verdicts(symbols?)` (a name not on the nightly list is judged on demand); desk Candidates view, card "Desk verdicts", rows open to evidence.
- **Schedule**: a follow-up of the Fargate daily harvest (`tradepro-desk-verdicts`, after trade-fit scan). NOT behind the Lambda `spread_candidates` chain: that chain took 739 of its 900 s on 18 Dec. So the core list it reads can be the previous night's; `source.core_candidates_as_of` says which.
- **Forward record**: candidate-log strategy `desk_verdict`, every BUY and every WAIT with a trigger, from the 21 Dec session. Graded at 5 and 20 sessions against SPY and the stock's own two-year average. Review at 30 BUY verdicts graded at 20 sessions.
- **Expected on the first nights**: with the live book at 15 Dec, rows past step 1 answer CANNOT TELL until a newer Flex statement is read. With the news scorer down, rows reaching step 5 answer WAIT "news not scored".
- **Unverified**: the first production run (Mon 21 Dec night), and whether the day's 5-minute bars are complete when the harvest follow-ups run. If they are not, step 4 answers CANNOT TELL and the step must move later.

## 2026-12-19 (Sat, later) — Flex still locked; the API restart workflow was broken

- **Desk verdicts merged (#640) and deployed.** First production run is Monday 21 Dec night.
- **The API container restarts only when the backend image changes** (redeploy has had no `--force-recreate` since 25 Nov). A frontend or strategies merge leaves it running. Anything the API reads once at start-up, such as the `tradepro/ibkr-flex` secret, needs the `aws-restart-api` workflow.
- **`aws-restart-api` had been restarting nothing and going green**: an unquoted `(` in an `echo` stopped the host script before the restart. Fixed in #641; the job now fails when the host command fails. First real restart: 19 Dec about 13:00 UTC.
- **Flex after the restart: error 1025 (locked after too many failed attempts).** Before the restart the API was still sending the replaced token and got 1015 (invalid) on each read; three reads were made by hand on 19 Dec, plus whatever the schedules sent. **Do not read `/api/integrations/ibkr/flex/positions` again until the owner says the lock is cleared or a new token is stored and the API restarted.** The live book record stays at 15 Dec, so desk verdicts past step 1 answer CANNOT TELL.
- The restart workflow carries a basic-auth password in clear text in this public repo. Owner decision: rotate it and move it to a secret.
- **A replaced token (1015) is now held for 30 minutes like 1012 and 1025** (`IBKRFlexClient.IsTokenRefusal`), and its message names the restart workflow. Before this every read with the stale token asked IBKR again.

## 2026-12-19 (Sat, afternoon) — desk login moved to AWS and replaced; Flex lock is IBKR's

- **The desk's browser login is no longer in the repo.** It lives in the AWS secret `tradepro/desk-login` (eu-west-2). To change it: edit the secret, then run the `aws-set-desk-login` workflow. The host reads the secret itself (ccit-infra #16 gave it access). The password that was in two files here was replaced on 19 Dec about 13:54 UTC and is refused by the live desk. `BASIC_AUTH_HTPASSWD` in GitHub secrets is no longer read by any workflow.
- `strategies/scripts/smoke-e2e-paper-trading.sh` has no default password: set `TRADEPRO_AUTH_PASS` or be logged in to AWS.
- **Flex 1025 is not our token.** The token in `tradepro/ibkr-flex` equals the current token on IBKR's Flex Web Service page (active to Nov 2027, service on, no IP restriction), and the API loaded it at 13:01 UTC. Two reads after that both answered 1025. The lock is on IBKR's side; do not read again until the owner says so.

## 2026-12-19 (Sat, evening) — IBKR news is on the Web API; desk verdict check columns

- **The IBKR Web API session serves news; no Gateway is needed for these** (probe: `GET /api/integrations/ibkr/probe-news`, #644, read-only, news paths only). Measured on the PAPER session, Saturday 19 Dec:
  - `iserver/news/portfolio`: 34 headlines for the session's own holdings (Reuters, Dow Jones, Benzinga, The Fly, Seeking Alpha, Motley Fool), each with id, source and time. The `sentiment` field was 0.0 on every row. Query parameters (`conid`, `sources`, `limit`) changed nothing.
  - `iserver/news/briefing`: the Briefing.com market column, full text.
  - `iserver/news/sources`: 16 source codes.
  - `iserver/news?conid=N` (per name) and `iserver/news/top` both exist and answered 503. Per name said "server id not found" until a market-data snapshot was read for the conid, then "Service Unavailable", the same as `top`. **Not concluded: re-run both in a weekday session.** Article-body paths were not found.
- **Desk verdict rows carry a `verify` block** (lane, swing points, trend label, 50/200-day, RSI, 5-day move against the sector fund, earnings last and next, headline count and newest link, what is already held), shown as columns on the desk with an Export CSV button and returned by `desk_verdicts`. Facts only; no verdict changes. Rules in `strategies/DESK_VERDICT_V1.md`.
- **`get_name_context` earnings fixed**: it read a file on the laptop that no server has, so every name said "none held". It now reads the central earnings store. Where the store has no upcoming date (GOOGL, QCOM on 19 Dec) the next date is an estimate 13 weeks after the last report and says so.
- **Not built yet from the owner's revised verdict spec**: candidates from his IBKR watchlists plus open positions and outliers; the Semis lane and its SMH switch.

## 2026-12-19 (Sat, evening) — desk verdicts: the live book is OUT of the signal list (owner's ruling)

- Owner, after the first production list (18 of 24 rows stopped on the stale Flex book): "this is for new trade signals", "do not mix live book with the strategy", "I will decide if i book trade in live or not", "you book in paper trading".
- **DESK_VERDICT_V1 amendment 1** (spec file, committed before the code): step 2 (book) is removed. The module no longer reads `live-book-risk`. The "Already held" column added in #646 is removed for the same reason. Earnings still comes from the pre-trade check's earnings row, run on an empty book.
- **Rule for every session: signal and strategy lists do not read the owner's live book.** Live-book checks are the owner's, by hand.
- **Still built on the book:** `core_candidates` leaves out names already held and names in an over-cap segment, and the verdict list takes its candidates from it. Owner decision pending on whether that filter goes too.
- Next: a paper order lane that books BUY verdicts in the IBKR paper account.
- **Amendment 2 (same PR):** unscored or unread news no longer forces WAIT; the row carries "news not scored: N headline(s) since DATE, read them yourself" and goes on. Cause found: the news scorer has never been available in the cloud. It defaults to a local Ollama model and falls back to nothing; no `ANTHROPIC_API_KEY` is configured for the jobs or the MCP server. Owner decision pending on giving it a key.
- Preview on the 18 Dec close under both amendments (local, not published): 5 BUY (uptrend pullbacks), 13 WAIT (11 too extended, 2 no setup), 6 NO (daily downtrend).
- Verdict rows now open to the price chart, like the spread rows.

## 2026-12-19 (Sat, evening) — DESK_VERDICT_BACKTEST_V1: FAIL 2 of 5

- Owner asked how the desk-verdict BUY rules backtest. Gates cb24b6a2, result `strategies/DESK_VERDICT_BACKTEST_V1_RESULT.md`, harness `backtests/studies/desk_verdict_backtest_v1.py` (calls the live `desk_verdict.verdict` for every past day).
- 15 trend-lane names, 2007–2026, 1,301 entries, 20 sessions: +0.15 pts vs SPY (t 1.52), +0.14 pts vs the same name's average (t 0.53). One name carries 48.7% of the excess.
- The rule's own exit: 63% of entries end at the stop, 36% end up, −0.11 pts vs the name's average.
- Days refused for a daily downtrend did +0.47 pts BETTER than the name's average over 20 sessions; "too extended" days did −0.46 pts. Overlapping days, no t; a lead for a later test, not a finding.
- Not replayed: earnings, 30-minute highs, news. The forward record from 21 Dec covers those.
- The live list was rebuilt at 14:48 UTC under amendments 1 and 2: 5 BUY (AAPL, ACN, COST, HD, WMT), 13 WAIT, 6 NO.

## 2026-12-19 (Sat, evening) — DEEP_PULLBACK_V1: FAIL 3 of 5 — the day matters, the fallen name does not

- Owner, on the desk-verdict backtest failing: "it cannot be that u can pick stock on any random day". Exploration on the 15 trend-lane names showed forward returns ordered by depth below the 50-day (+1.78 pts below −8%, −0.65 above +8%). Stated in the gates file as seen-before; then tested on different data.
- Gates 423970ea, result `strategies/DEEP_PULLBACK_V1_RESULT.md`, harness `backtests/studies/deep_pullback_v1.py`. Point-in-time S&P members 2008–2026, 15,144 entries, 20 sessions.
- **vs the name's own average: +0.52 pts (t 3.14), both halves. vs every member on the same day: +0.12 pts (t 1.01).** The timing is market-wide: after a sell-off the average member bounces as much as the fallen one.
- Leads only: a fall of 15% or more (+2.6 pts vs all members, t 1.59, 497 entries); a deep fall in a name still above its 200-day (+0.6, t 1.27); SPY below its 200-day (+0.9 vs own, t 2.79).
- Limit: 33% of 2008 member-days and 5% of 2024's have no price (dead names), which flatters a buy-the-fall rule.
- **Reading for candidate finding (my interpretation, not a ruling):** stock-level entry rules have now failed in both directions (pullback signal, deep fall). What moved returns was the market's state on the day. A candidate list should pick names; a separate market-state read should say when.

## 2026-12-19 (Sat, late evening) — desk verdict candidates come from lists held in TradePro; readiness false alarm fixed

- **Owner ruling (19 Dec): "recreate the list in tradepro. less we connect to prod better it is."** His IBKR watchlists sit under the live login; the desk's paper session sees only "Favorites" (`GET /api/integrations/ibkr/watchlists`, #647). The two lists were copied once into settings `desk_verdict_lists` (58 distinct names, lanes Trend and HiVol) and are edited on the desk: Candidates, "Edit lists". Do not propose reading them from the live login.
- **Desk verdicts judge those lists and nothing from the live book** (amendment 1 of #648 stands: open positions are not added). `universe.harvest_symbols` reads the same setting, so a name added on the desk gets bars from the next nightly run. 13 of the names had the harvest switch off and EMB was not tracked; until the first harvest they answer CANNOT TELL (no bars).
- **Semis switch** is shown on rows whose sector fund is SMH or SOXX (ON / OFF, half size while SMH is below its 50-day). A fact on the row; it changes no verdict. **Outliers list: not built.**
- **Readiness said daily bars were unusable on 19 Dec and they were not** (#649). The 18 Dec 21:45 run reported 234 symbols, ok. A 3-symbol fetch from a laptop at 11:07 UTC became the newest `bars_1d` row and switched off the rescope guard. Fixed: the lane is the three newest runs of 10+ symbols wherever small fetches sit. Checked live after the deploy: "ALL DATA CURRENT".
- **News scorer "provider unavailable" is configuration, not an outage**: the scorer defaults to Ollama, which only exists on the Mac, and `TRADEPRO_LLM` / `ANTHROPIC_API_KEY` are set nowhere in the deploy. Owner decision pending: a paid model key in AWS, or leave headlines unscored (amendment 2 already stops this deciding a verdict).
- **A chat that cannot see `desk_verdicts`** holds an old tool list: the server offers it (`get_health.mcp_tools`, 146 tools). Remove and re-add the connector.

## 2026-12-19 (Sat, night) — MARKET_DIP_TIMING_V1: FAIL 1 of 5 — waiting for a weak market lost to buying now

- Owner: "yes go on and we dont need to run it for whole universe of symbols but to names we are comfortable with". Gates d2280511, result `strategies/MARKET_DIP_TIMING_V1_RESULT.md`, harness `backtests/studies/market_dip_timing_v1.py`.
- 15 trend-lane names, equal weight, dividends in, 240 monthly units of cash 2007–2026. "Wait" holds cash until SPY closes 5% or more below its 50-day.
- **Waiting paid 5.25% more per unit; 34% of units bought cheaper; ends 4.39% behind buying now.** Median wait 99 sessions, longest 490. Both halves negative.
- Every version was behind: 3% (−2.28%), 8% (−9.47%), SPY below its 200-day (−4.0%), 6-month cap (−3.78%), half now and half on weakness (−2.63%).
- Fits with DEEP_PULLBACK_V1: a weak-market day is a better day than average, but not worth holding cash for.
- Limit: today's 15 names returned 16.3% a year, which makes waiting look worse than it would on weaker names.
- Owner's views to test next: good names come back after a fall; names with an abnormal run-up take longer. Owner named TSLA, AAPL, GOOGL as names he is comfortable with.

## 2026-12-19 (Sat, night) — RECOVERY_AFTER_FALL_V1: FAIL 2 of 5 — large names come back slowly; a big run-up did not slow recovery

- Owner's views, tested: "fundamentally good stocks will come back even after fallback"; "some stocks that have weirdly increased like SNDK might struggle a bit and will need more time for reversal".
- Gates 0b032249, result `strategies/RECOVERY_AFTER_FALL_V1_RESULT.md`, harness `backtests/studies/recovery_after_fall_v1.py`. Point-in-time S&P members 2008–2025; "good" read as the 50 largest by dollar volume on the day (my reading; no point-in-time quality rank is held).
- **528 large-name falls of 20%: back at the old high 46% within a year, 76% within three, median 325 sessions.** Up a year later 65%; +2.36 pts vs SPY (t 0.36); 19.7% down a further 20%. The rest of the index: the same.
- **Run-up before the peak: top third regains its high 8.2 pts MORE often within a year than the bottom third**, both halves. The view is not supported at the sizes tested (top third's median run-up +67%; several-hundred-per-cent cases are too few to test).
- Lead only: large names 30% down, +5.61 pts vs SPY over a year, t 1.55.
- Limit: dead names missing (32.7% of 2008 member-days), which flatters every recovery share.

## 2026-12-19 (Sat, night) — spread rows: the short strike's distance in daily moves

- Owner: the options screen shows the strike as a % of the price; "we need to find probability based on ATR daily move as well", "the daily move can be correlated with index and sector", "if sector in downtrend or uptrend daily move will be steep".
- New `tradepro_strategies/atr_reach.py` (pure, tested). Every spread row and choice carries `atr_reach`: `distance_atr` (distance ÷ 14-session average true range), and the share of past days a move of that many of that day's ATRs was traded through / closed beyond within the option's remaining sessions — on all days, and on days when the sector fund / SPY was in today's state (up = above a rising 50-day, down = below a falling one, else mixed). Also the name's median daily range by state and its correlation and beta to the fund and SPY (250 sessions).
- **Facts off daily bars, not a gate and not a tested signal.** Under 5 separate windows a share is marked thin. A failure leaves the row without the reading; it never drops the row.
- Shown in the expanded spread row ("Distance in daily moves") and beside the % in the table; in the MCP `spread_candidates` reply on the main row.
- First appears after the next nightly `spread_candidates` run (the published list is rebuilt then).

## 2026-12-19 (Sat, night) — desk verdicts: paper lane (amendment 3) and broken swing points (amendment 4)

- **Amendment 3, owner: "you book in paper trading".** The nightly list now keeps a paper book (`paper_lane` on the `desk_verdicts` artifact): every BUY opened at the close with its stop and first target; closed on a close at or below the stop, at or above the first target, or session 20. New paper strategy `desk_verdict` / id `desk_verdict_ibkr` on the swing playbook's chassis: buys at the next open what the book opened, sells what it closed, $2,000 a trade, 5 open at most. It runs inside the existing `swing_playbook_tick` Fargate task (third entry in `cli/swing_playbook_orders.LANES`): no infra change. Board `desk-verdict-orders`; in MCP `desk_verdicts` as `paper_book` and `paper_orders`; on the desk card as a note. Paper account only.
- If last night's list cannot be read, the scan fails loudly instead of publishing an empty book over it.
- **Amendment 4, found by the owner's reviewing agent and checked on the bars.** The swing finder needs 3 later bars, so the last 3 sessions were invisible: one BUY had a stop 0.6% under the close at a low already traded through, another a stop above the prior close, and one NO was for a downtrend that a 20% rally had already ended. Now a low under the last confirmed swing low (or a high over the last confirmed swing high) counts at once, marked `unconfirmed` in the evidence.
- **Effect on the 18 Dec close (local preview, 15 trend-lane names): BUY falls from 5 to 2.** Three of the five become NO, daily downtrend (a lower high, and a low that had already broken the last swing low). The two that stay BUY get stops at the pullback low instead of an older level. The backtest (FAIL 2 of 5) graded the old reading and was not re-run.
- Tension for the owner to rule on: read this way, a pullback that undercuts the last minor swing low after a lower high is a downtrend (NO), so "uptrend pullback" BUYs are rarer.

## 2026-12-19 (Sat, night) — headline scorer can run in the cloud; needs the owner's key in the secret bundle

- "provider unavailable" on every scored headline was never a news-source fault: the scorer defaults to a local Ollama model and the cloud has none. Owner approved a Claude key held as an AWS secret.
- **The key goes in the existing bundle `tradepro/all` (eu-west-2) as `anthropic-api-key`.** Optional `claude-model` in the same bundle (default `claude-opus-5-5`, lowest effort; `claude-haiku-5-5` is about 40 times cheaper per token). Never in the repo, an image or an env file. Until the key is there, nothing changes.
- New `llm.factory.get_scorer()`: local Ollama when it answers, else Claude when a key exists, else unavailable. **Only headline scoring uses it**; `get_provider()` is unchanged, so rationale, catalysts and the paper LLM gate do not start calling Claude because a key exists.
- `ClaudeProvider` brought up to the current API (no sampling parameter, room for thinking, a refusal or a cut-off answer is a failed score).
- Desk verdicts score only headlines since `news_since`, each sector fund once per run, six at a time.
- **Effect once the key is in: step 5 of the desk verdicts starts deciding.** A headline the scorer marks material since the previous session gives WAIT "news-driven move". Expect more WAITs and fewer BUYs than today's list.
- IBKR per-name news still answers 503 on the paper session (probed 19:03 UTC Sat); re-test in Monday's session before wiring it as a source. Portfolio headlines and the Briefing column do answer.

## 2026-12-20 (Sun) — NEWS_IBKR_V1: IBKR is the first headline source; route not yet proven on a weekday

- Owner spec committed as `strategies/NEWS_IBKR_V1.md`. **Step 1 (weekday re-test) is still to run: Mon 21 Dec, 14:30–21:00 UTC,** `tradepro-news-ibkr-retest <five names>`; paste its table here.
- **Built against the Web API (route A) before the re-test, so it starts serving the moment IBKR answers 200.** `GET /api/integrations/ibkr/news/{symbol}` (`IBKRClient.GetNewsAsync`) and `GET /api/integrations/ibkr/market-news?category=briefing|top|portfolio`. Read-only, paper session.
- The per-name parser is written from the `portfolio` item shape; the per-name path has never answered 200. A 200 in an unknown shape is `ok=false` with the body's first characters. **If Monday's bodies differ, fix `IBKRNews.ParseItems`.**
- After a per-name failure the API does not ask IBKR again for 10 minutes (a desk run asks for about 60 names). `fresh=true` asks regardless.
- `news.read_news` order is now **IBKR, Finnhub, Yahoo** (was Yahoo, Finnhub). `news_read.note` says when IBKR failed and which feed filled in; each item carries `feed`, `source_code`, `source_label`. Duplicates (same headline within 10 minutes) are dropped.
- Desk verdict rows show the news source; `get_market_news` has categories `briefing` and `top`; the desk right rail shows the Briefing column or the reason it could not be read.
- **Measured Sun 20 Dec: `iserver/news/briefing` answered 503 (it answered 200 on Sat 19 Dec).** Per-name and `top` 503 both days. `portfolio` 200 both days.
- Not built: Gateway route B, article bodies. Build B only if Monday's per-name read is still 503.
- **Re-test Mon 21 Dec, 11:04–11:08 UTC (a weekday, before the US session; the spec's window is 14:30–21:00 UTC, so one more run is owed):**

  | Read | Status | Result |
  |---|---|---|
  | per name, 5 names | 503 | "server id not found" with an unprimed snapshot; "Service Unavailable" after 10.1 s once the snapshot was primed |
  | `iserver/news/top` | 503 | "Service Unavailable" after 10.1 s, with or without `source(s)` / `limit` |
  | `iserver/news/portfolio` | 200 | live: newest headline 5 minutes old; StreetInsider analyst actions and Reuters among the sources |
  | `iserver/news/briefing` | 200 | Friday's column, 4,464 characters, no time sent |
  | `iserver/news/sources` | 200 | 16 codes, all "top" feeds (DJTOP, SITOP, RTT*, RDPO*) |

- **"server id not found" explained:** the news route needs the conid's market-data server, which only a primed snapshot names (`server_id`). My single prime read was not enough; fixed to read until `server_id` appears. Past that, IBKR itself times out at 10 s.
- **IBKR news times are Central European wall-clock, not UTC,** including the `_r` "epoch" fields: at 11:07 UTC the newest row was stamped 12:02:12. Fixed in `IBKRNews.FromIbkrNewsClock` (one winter reading; summer from zone rules).
- `conids=` gives 400 "conid required", so `conid=` is the right parameter name.
- **Step 1 closed. Re-test Mon 21 Dec, 15:10 UTC (inside the US session): route A does not serve per-name news on this session.**

  | Read | Status | Headlines | Detail |
  |---|---|---|---|
  | AAPL, MU, JNJ, CVX, PLTR (per name) | 503 | 0 each | "Service Unavailable" |
  | `iserver/news/top` | 503 | 0 | "Service Unavailable" |
  | `iserver/news/briefing` | 503 | 0 | "Service Unavailable" (it answered 200 at 11:04 UTC the same day) |
  | `iserver/news/portfolio` | 200 | 22 | newest 15:11 UTC; codes BZ, DJ-CMT, DJ-GL, DJ-LKO, DJ-N, DJ-PR, DJ-RTPRO, FLY, IS, REUTERS, RGFMN |

- Per-name and `top` have now answered 503 on Sat, Sun, Mon before the open and Mon in the session. **Per the spec, route B (Gateway, new read-only client id, providers listed from the account) is the next build.** Before building it, read `reqNewsProviders` once: IBKR's documents list only three free API feeds, fewer than the portfolio feed above carries.
- The Briefing column comes and goes (200 Sat, 503 Sun, 200 Sun later, 200 Mon 11:04, 503 Mon 15:10). The desk panel says so when it fails; it does not hold the last good copy.
- Until route B: Finnhub serves per-name headlines and each read says IBKR failed.

## 2026-12-19 (Sat, night) — desk verdicts amendment 5, from two agent reviews of the 18 Dec list

- **NO verdicts are logged and graded from 21 Dec** (5 and 20 sessions, vs SPY and the name's own average), as a whole and for "daily downtrend" on its own. The forward record now measures whether step 1 is right to refuse a name that would be an uptrend pullback at step 7.
- **The paper book sells at the LAST target, not the first.** The first target is the 50-day just above an uptrend pullback: 1.4% above the entry against a stop 11% below on one 18 Dec BUY. Stop and session 20 unchanged.
- Reward against risk for each target is a fact on every BUY row; the name's 5-session move against its sector fund is a verify column.
- A second run on the same close rebuilds that night's paper entries from the rows; earlier nights are never rebuilt.
- **Checked and not a fault:** "readiness says all 234 current while F, GM, KMI, SMCI stop on 9 Nov". Those names are on the owner's verdict lists stored on 19 Dec and were outside the harvest until #650 added the lists to its scope the same day. Friday's harvest predates that. First harvest that covers them: Monday 21 Dec night. EMB has never been stored. **Verify on Tuesday that all five have bars.**
- Reviewers' points left for the owner: step 1 before step 7 (AAPL would be a BUY at step 7); a BUY the session after an earnings report (the check looks forward only); the rotation engine is in cash (SPY below its 200-day) while this list gives BUYs; the 3× credit spread exit from the 5 Dec exit study still awaits approval.

## 2026-12-20 (Sun) — CONTEXT_MODEL_V1 stage 1: FAIL (logistic 1 of 6, LightGBM 0 of 6)

- 48,258 dip and pullback events on point-in-time S&P members, 53 features (index, sector fund, stock, correlation, overseas for semis), walk-forward 2014-2026. Result: `strategies/CONTEXT_MODEL_V1_RESULT.md`.
- **Neither model's top fifth beats the plain SPY regime rule**: logistic +0.66 pts (t 2.53), LightGBM +0.50 (t 1.39), M0 +0.41, sector-washout near-miss +1.95 on 788 events. Stage 2 (intraday) not run.
- What the models learned is market state: breadth, VIX and QQQ/SPY trend carry almost all the weight. Sector-wide dips beat lone dips by about half a point, as before.
- The owner's 59 scorable entries since July: winners at the 33rd percentile of model score, losers at the 28th. No separation.
- Harness: `backtests/studies/context_model_v1.py` (`build` in the desk venv, `fit` in a venv with lightgbm and scikit-learn; the desk venv has neither). The event table is in `~/.cache/tradepro/context_model_v1/` on the Mac (13.6 MB), not in the repo.
- KRONOS_ZEROSHOT_V1 (gates 17487d84, branch `study/kronos-zeroshot-v1`) is running on the Mac; CONTEXT_MODEL_V2 is open only if it passes.

## 2026-12-20 (Sun) — KRONOS_ZEROSHOT_V1: FAIL (0 of 5 gates). Dropped; CONTEXT_MODEL_V2 stays closed

- Kronos-small, zero-shot, 400 daily bars in, 20 paths of 20 sessions out, the owner's lists, 63 graded weeks from 5 Sep 2025. Result: `strategies/KRONOS_ZEROSHOT_V1_RESULT.md`.
- **It ranks backwards.** Rank IC −0.029 (t −0.48); 63-session momentum on the same names +0.080 (t 1.85). Top minus bottom fifth −3.60 pts after cost. After removing momentum +0.030 (t 0.59). Halves −0.132 / +0.072.
- **Volatility forecast 54.7% worse than "the last 20 days".** It forecasts about 40% too little.
- What it does: a return-to-the-middle-of-the-range forecast (rank correlation −0.84 with position in the 400-bar range). Description only.
- The owner's 56 forecastable entries since July: Kronos was against nearly all of them, winners (11) and losers (41) alike. No separation.
- Decision rule applied: no re-tuning, no fine-tuning, no bigger model, no Kronos feature. Do not re-propose without a new pre-registered spec from the owner.
- **Still running on the Mac (reported only, cannot change the verdict):** the wider harvest list and the 2023 to Aug 2025 window. Log `~/.cache/tradepro/kronos/run.log`. Worktree `wt-verdict` must stay on `study/kronos-zeroshot-v1` until it ends. When it ends: `kronos_zeroshot_v1.py evaluate --write`, add the two blocks to the result file.
- Model venv for torch, lightgbm, scikit-learn: `~/.cache/tradepro/kronos/venv`. A stale Hugging Face token on the Mac gives 401: run with `HF_HUB_DISABLE_IMPLICIT_TOKEN=1`.
- Bar-store stamps are 04:00, 13:30 or 14:30 UTC: **the session date is the UTC date.** Converting to New York dates the 04:00 rows a day early.

## 2026-12-20 (Sun) — FOUR_ASSET_GBP_V1: PASS (G1, G2, G3, G5); gold carries the fall protection (G4 fails by a point)

- Owner spec: S&P 500, Nasdaq 100, long Treasuries, gold at 25% each, rebalanced quarterly, in pounds with London lines (CSP1, EQQQ, IBTL, SGLN). Result: `strategies/FOUR_ASSET_GBP_V1_RESULT.md`. Gates b9c329a4.
- **Jan 2006 – Nov 2026: 11.79% a year against 12.08% for the S&P fund alone; worst fall −13.9% against −34.9%; Sharpe 0.88 v 0.45 and 0.89 v 0.86 by half.** Fees plus trading 0.16 points a year.
- Without gold: worst fall −21.2% (61% of the S&P fund's, the line was 60%). 2022 was the mix's worst year (−11.9%) and worse than equities alone (−9.1%).
- Sterling did part of the work: the same mix in dollars fell −26.8%, the S&P −55.2%.
- **IDTG in the owner's spec is the pound-HEDGED Treasury class; the plain pound line is IBTL.** EQQQ and the Treasury fund have no accumulating pound class in London, so they pay out cash.
- All seven lines are in IBKR and on HMRC's reporting-fund list of 4 Dec 2026.
- **Yahoo London data has two faults, both handled in the harness:** adjusted closes omit the distributions of EQQQ.L and IBTL.L (rebuild from close + dividends), and runs of days are priced in dollars (drop closes more than 10% from the 251-session median of fund ÷ proxy). Do not use Yahoo `.L` adjusted closes raw.
- **Decision rule: paper-hold variant A at the core share from the 31 Dec 2026 month-end, recorded monthly; the owner decides on live money after 3 months. The paper hold is NOT built yet.**
- A-band (reset only outside 20–30%) did as well with 17 resets against 83; not the graded variant, not selected.

## 2026-12-20 (Sun, evening) — FOUR-ASSET CORE runs as real orders on IBKR PAPER from Mon 21 Dec (owner changed the plan)

- Strategy id **`four_asset_core_gbp`**. CSP1, EQQQ, IBTL, SGLN at 25% each of the core, market orders in the London session, through the order book (`/api/oms/orders`) so the risk gates run. Held whatever the market light says.
- **The core size is the owner's and is in settings `four_asset_core` (`core_gbp`, `start`), not in the repo.** No size set = nothing bought, and the record says so.
- Lane: `python -m tradepro_strategies.cli.four_asset_core` (Fargate `four_asset_core_tick`, 08:10–16:40 London, twice an hour). `--record` publishes only. `--distribution EQQQ 41.20` logs a cash distribution and buys the line furthest below 25%.
- Record: board `four-asset-core`, MCP `get_four_asset_core`. Monthly ledger line on the last weekday after the London close: value, gain, weights, distributions, the 20–30% band reading (report only), issues. State in settings `four_asset_core_state`.
- **Orders and quotes go by contract id.** EQQQ and SGLN are also US tickers of other instruments; the symbol search prefers a US listing. Ids are in `broker_ticker_map` for IBKR_PAPER (the lane writes them) and in `four_asset_core.LINES`.
- New API reads: `GET /api/integrations/ibkr/ledger` (cash by currency, base currency), `conid_override` on the IBKR quote, `Conid` on the guarded one-off order (used for the pound conversion).
- **NOT BUILT: sending the quarterly reset.** The record shows the trades a reset would make. The first registered reset is the 31 Dec quarter-end, ten days after the purchase. Build before 4 Jan or tell the owner it is skipped.
- Distributions are not read from IBKR: EQQQ and IBTL pay cash, and someone must log each one with `--distribution`.
- Review end of March 2027. Other paper lanes stay on IBKR paper; nothing moves to T212.
- **Measured 20 Dec on the paper account:** its base currency is POUNDS (pound cash about 252k, dollar cash about −38k: the US lanes run on borrowed dollars). `account-summary`'s "cash" and "netLiquidation" are pounds, not dollars. No conversion is needed for the core.
- **IBKR quotes and fills these London lines in PENCE** (CSP1 read 61750). `four_asset_core.to_pounds` settles the unit and refuses a reading that is not within 5x of the line's rough pound price, so a 100-fold sizing error cannot be sent.
- Record-only run published the board on 20 Dec 15:53 UTC: 0 issues, nothing held. **The order path for a London line is untested until Monday's open**: first tick 08:10 London.

## 2026-12-21 (Mon) — FOUR-ASSET CORE bought on IBKR paper; the quarter-end reset is now sent

- **First buys filled 08:41–09:19 London, 0 issues**: 54 CSP1, 62 EQQQ, 14,519 IBTL, 609 SGLN under `four_asset_core_gbp`. Weights 24.8–25.1%. Fills arrive in PENCE and the account's average cost in pounds, as expected; the unit guard handled both.
- **Quarter-end reset is built** (owner: "u decide" → sent as registered, including the first one ten days after purchase). In the first 7 days of January, April, July and October the lane sends market sells and buys that put each line back at 25% of the invested part, through the order book. Tried once a London day until the orders fill (1 Jan is a holiday: an unfilled send is worked out again the next day). A trade under £50 is not sent. Record: `quarter_end_reset` on board `four-asset-core`; history in settings `four_asset_core_state.resets`.
- Still by hand: each EQQQ / IBTL distribution (`--distribution LINE POUNDS`). Commissions the paper account charges are not in the core's cash figure.

## 2026-12-21 (Mon) — DECEMBER LIVE-BOOK LESSONS: step 1 is in `pre_trade_check`

- Lessons and rules: `docs/LIVE_BOOK_LESSONS_2026_12.md` (owner's text, plus a "build status" section saying how each rule was read).
- **Built**: `purpose` (hedge | bet, required for a trade that opens); stock purchase in a daily downtrend = STOP; short call or call credit spread in a daily uptrend = STOP unless within 2% below a daily high AND covered by shares; `override_reason` logs an override of a STOP to settings `pre_trade_overrides` and every answer carries `overrides_this_month`.
- These are the owner's rules, not tested edges. CANNOT TELL stays as an answer.
- **Not built**: the 5-session earnings look-back (step 2: written and tested on branch `feat/pre-trade-earnings-lookback`, not merged; owner asked for step 1 only), combined payoff, hedge calendar, position gauge, "NO TRADE TODAY" line, market-light sizing. Steps 3–5 need live positions: the Web API login here is the PAPER account, and the Flex route is failing. Owner to say which source.

## 2026-12-21 (Mon) — MARKET LIGHT + WATCHLIST MOMENTUM TOP 10 on the desk (display only, "not proven")

- Owner's note of 21 Dec. `strategies/tradepro_strategies/desk_market.py`, job `tradepro-desk-market` in the nightly follow-ups (after the desk verdicts and the sector-washout job), board `desk-market`, MCP `get_market_light`, desk card `MarketLightCard` at the top of the candidates view.
- **Light**: GREEN = SPY and QQQ above their 200-day, QQQ above its 50-day, VIX not up over 30% in 5 sessions, over 50% of S&P members above their 50-day. AMBER = both above the 200-day but another condition fails, or the macro regime is AMBER. RED = SPY or QQQ below its 200-day, or the VIX spike, or a RED macro regime (corrected 21 Dec). Each input shows its value and the close that flips it. An unread input is never a pass: the light is NOT KNOWN unless RED already holds. RED prints "no full-size new buys; no new cash-secured puts". The four-asset core ignores it.
- **Top 10**: the desk's two lists as held in TradePro settings (`desk_verdict_lists`: TradePro-Screen and HiVol Swing Universe), NOT read from IBKR (ruling of 19 Dec), funds left out, ranked by the mean of the 3-, 6- and 12-month returns on adjusted closes (the momentum engine's score). Each row: returns, % vs 50- and 200-day, next earnings (estimate marked), tonight's desk verdict. Heading says "no new buys" when the light is RED.
- **Override count** (this month, last month) is on the same card, read from settings `pre_trade_overrides`.
- First reading on the 18 Dec close: RED (SPY and QQQ below their 200-day). Breadth needs the S&P members' own bar tree, which the nightly host holds and the Mac does not.
- Also today: the live account number is out of SPRINT.md (#669); missing next earnings dates filled from Yahoo as source `yahoo_estimate`, shown as estimates (#671, `tradepro-earnings-fill-next`); desk `paper_orders` says "no record yet" before the lane's first weekday run (#670).
- **Corrected 21 Dec (display only):** a name below its 200-day, or with both 3- and 6-month returns negative, is FADING: greyed, not among the ten shown for new buys, and the next names fill the ten. The engine's score and rank are unchanged. First reading flags MU, AMD, DELL.

## 21 Dec 2026 — Candidates page: one voice per trade type

Owner: "isnt that confusing. what am i seeing there" / "i do not want confusion".
The Candidates page stacked five panels from five engines; three could say
"buy" or "sell a spread" about the same name.

- Shares: the desk verdicts (and the top 10 in the market-light card).
- Put spreads: the credit spread candidates (the owner's price rule).
- "Today — what to do" (`ActionBoard`: rotation BUYs + income-scan puts and
  spreads) is no longer mounted on the page. The component file is kept, unmounted.
- The older every-strategy table (`CandidatesView`: rotation picks,
  post-earnings puts) sits under a closed "Other engines … not a call to trade" fold.
- Display only. No engine, board, MCP tool or paper lane changed; rotation still
  runs on paper.

## 21 Dec 2026 — NEWS_IBKR_V1 in-session re-test, and the desk-verdict lane's first orders

**News re-test, 14:36 UTC (inside the US session), paper login, `news_ibkr_retest AAPL MU JNJ CVX PLTR`:**

| Read | Status | Headlines | Sources | Newest |
|---|---|---|---|---|
| AAPL, MU, JNJ, CVX, PLTR (`iserver/news?conid`) | HTTP 503 each | 0 | none | none |
| `news/top` | HTTP 503 | 0 | none | none |
| briefing | HTTP 503 | 0 | none | none |

The 11:04 UTC run (#667) had per-name and `top` on 503 with portfolio and briefing
on 200; in session the briefing failed too. Per-name IBKR news is not served to
the paper login in or out of session. Finnhub remains the working source.

**Desk-verdict paper lane (`desk_verdict_ibkr`), first weekday run:** three market
BUYs sent 14:31:00–14:31:01 UTC, all FILLED: ACN 8, SNOW 6, WMT 16. The
`desk-verdict-orders` board now exists (first publish 14:46 UTC), so the
`desk_verdicts` tool's `paper_orders` no longer 404s.

**Swing playbook lanes:** 0 orders. Both boards publish, each with the issue "the
log could not be read": the nightly `swing_playbook` log has never been published
(404). Like `sector_washout`, its first nightly run is tonight (21:30 London).
Read both boards after it; if `swing_playbook` is still 404, the nightly step is failing.

## 21 Dec 2026 — Market light: breadth is read over the tracked S&P members

Owner: "lets focus on some and not all". Breadth no longer waits for 400 of the
503 members to have a bar. It is the share above their 50-day among the S&P 500
members the desk already holds a current bar for (174 on the 18 Dec close), with
a floor of 100 (`desk_market.BREADTH_MIN_COUNTED`). The row states the count and
that it is a sample of the 503. The 50% line is unchanged. Caveat: the tracked
names lean to large, liquid stocks, so this can read differently from full-index breadth.

## 21 Dec 2026 (evening) — NEWS_IBKR_V1 route B built: IBKR headlines over the Gateway, once before the open

- **The Gateway serves per-name headlines on the paper login** (measured 21 Dec: eight providers — Briefing.com and Dow Jones — 50 headlines each for two names). Reuters, Benzinga and The Fly are not on that route.
- **The Gateway and the API share the paper login and disconnect each other.** Measured: minutes after the Gateway signed in, it showed "Existing session detected" naming the AWS address. A Gateway on the LIVE login avoids that but the paper session's quotes went dark while it was up and came back when it closed (same as 14 Dec). So: no Gateway on the live login, and no Gateway work during the US session.
- **How it works:** `tradepro-news-ibkr-gateway` (Mac, weekdays 12:30 UK) refuses inside the US session window, asks the API for a TIMED pause (`/api/integrations/ibkr/pause?minutes=N`, max 30, ends by itself), reads with read-only client id 19, hands the login back, pushes to `/api/ingest/ibkr-news`. `/api/integrations/ibkr/news/{symbol}` serves the stored read when the Web API fails; `read_news` adds Finnhub headlines later than the read and says so.
- **Any agent pausing IBKR for a job must use `minutes=`.** An untimed pause holds until someone resumes it.
- **Desk:** right rail shows the last read's outcome and a "Read now" button; the Mac polls for the request every two minutes.
- **Limits:** the Gateway must be running and signed in to the paper user; after the API takes the login back the Gateway needs "Reconnect This Session" clicked. Not installed on the Mac until the two plists are loaded from the deploy checkout. Article text is not built.

## 22 Dec 2026 — Process status, and one option capture

Owner: "we shd have status of proces" / "yes no duplicate".

**Process status.** `GET /api/run-log/status?days=7` gives one row per (process,
host, kind): last run, status, message, last clean run, runs not ok in 24 hours;
not-ok rows first. MCP tool `get_process_status`. On the Data screen as the
"Process status" card above the run log. The nightly chain now writes one
run-log row per step (process `harvest-daily`, kind = the step, with how long it
took), and its closing row names the slowest three: before this a failed or slow
step was only in the task's own output. A process that stopped writing is absent
from this view, not red; absence is still the stale list on `/api/run-log/recent`.

**Option capture runs on the nightly host only.** The Mac launchd job
`com.tradepro.option-chain-capture` is unloaded (plist moved to
`~/.tradepro/retired-plists/`, deleted from `strategies/scripts/`, dropped from
`desk_check.SCHEDULED_JOBS`). On 21 Dec the Mac slept and captured 2 of 128; the
Fargate catch-up captured 123. ccit-infra #18 enables the 17:15 New York Fargate
capture; the 20:20 catch-up stays as the net.

**Read from the 21 Dec nightly run log (not yet diagnosed, AWS login expired):**
`bar-seams` FAIL (56 false moves in 9 of 239 series), `daily-evaluation` exited
non-zero though its board published, the sector-washout member load hit its
40-minute cap (282 of 324 not reached), and the chain ended 04:25 UTC.
The main daily harvest was clean: 239 names, all from IBKR, 21:46 UTC. The "319
from Yahoo" on data readiness is the washout job's member load, not the desk's list.

## 22 Dec 2026 — What the 21 Dec nightly run's failures were (read from the task log)

**Seam check, 56 false moves in 9 of 239 series.** Its first nightly run over the
whole list (added 19 Dec), so these are old faults first seen, not new damage.
None is from the sector-washout member load (a different tree).

| Series | False moves | Cause | State |
|---|---|---|---|
| APH | 29, Aug 2024 to Aug 2026, 47% to 107% | 2-for-1 split on 2 Sep 2026: IBKR rows before it are unadjusted (about 160), Yahoo rows adjusted (about 80), alternating by month | OPEN. `bar_cache_reconvention` keeps IBKR rows, and `bar_cache_split_check` would halve every earlier row including the already-adjusted ones. Needs a repair that replaces only IBKR rows far from Yahoo's raw close. APH history is not usable until then |
| AGG | 19, 2023 to Mar 2026, 1% to 11% | dividend-adjusted Yahoo rows beside raw IBKR rows, though recorded as converted | FIXED 22 Dec: `bar_cache_reconvention --symbols AGG` on Fargate, 3,760 rows replaced, seam check clean |
| AMAT, AMZN, INTC, KLAC, LRCX, DELL | 1 each at 2024-08-01 (DELL 2023-12-01) | at an `ibkr_web` to `ibkr` join the row dated the 1st holds a different session's close (AMZN stored −8.3%, traded −1.6%) | OPEN, one row each |
| VNQ 2008-12-01, DELL 2018-12-24 | 1 each | stored move within 0.5 to 4.3 points of Yahoo's on a real crash day | OPEN, marginal |

**Daily evaluation exit 1:** its list published; the email step failed ("SMTP
creds missing") because the nightly host has no mail credentials.

**Why the chain took 6 h 40 min (21:46 to 04:25 UTC):** the sector-washout step
ran 21:46 to 02:54 (5 h 08 min) loading S&P members, and the swing-playbook step
another 66 minutes on the same load. Every other step took 0 to 7 minutes. The
40-minute cap applies per harvest call, not to the step.

## 22 Dec 2026 — A repair for IBKR rows far from Yahoo's raw close; member load cut to tracked names

**Repair.** `tradepro-bar-cache-reconvention --symbols X --replace-ibkr-beyond-pct 3`:
an IBKR row whose close is more than 3% from Yahoo's raw close for the same
session takes Yahoo's prices. Named symbols only; refused with `--pending` or
`--all`, so the nightly step still never replaces an IBKR row. Built for APH (IBKR
rows from before its 2 Sep 2026 2-for-1 split left unadjusted) and the six
names with one misdated row. Daily bars only: APH's 5-minute and 1-minute bars
from before the split are not touched.

**Member load (owner: "we shd reduce number of symbols as its wastye of time").**
`sector_washout_feed.tracked()`: the sector-washout feed, the swing playbook log
and the market light's breadth read only the S&P members in the main nightly
harvest (about 225 of 503). Those are already current, so the members' own
harvest has nothing to fetch on a normal night; its cap is 600 s. Recorded as
note 13 in SECTOR_WASHOUT_FORWARD_V1.md and an amendment in SWING_PLAYBOOK_V1.md:
both forward tests now measure the tracked names, not every member, changed
before either had logged a trigger.

## 22 Dec 2026 — Seam repairs run on the nightly host: 56 false moves in 9 series down to 2 marginal

All through `bar_cache_reconvention` on Fargate (never the Mac cache), dry run read first each time.

| Run | Names | Result |
|---|---|---|
| plain rewrite | AGG | 3,760 rows replaced; clean |
| `--replace-ibkr-beyond-pct 3` | APH, AMAT, AMZN, INTC, KLAC, LRCX, DELL | APH: 507 IBKR rows replaced, jumps at a source switch 49.3% to 0%; the others 3 to 10 rows each |
| `--replace-ibkr-beyond-pct 1` | AMAT, AMZN, INTC, KLAC, LRCX, DELL, VNQ | 4 to 29 more rows each (IBKR rows over 1% from Yahoo's raw close; the p95 gap of IBKR rows is under 0.6%) |

Seam check on the nine afterwards: APH, AGG, AMAT, INTC, KLAC, LRCX, VNQ clean.
Two flags remain, both on real move days with our figure 0.5 to 0.8 points from
Yahoo's and the IBKR row within 1% of Yahoo's close: AMZN 2026-02-05 (−4.95% vs
−4.42%) and DELL 2023-12-01 (−6.02% vs −5.19%). The check's 0.5-point tolerance
is what catches a dividend seam, so it was not loosened. Until the owner rules
on these two, the nightly seam check still exits 1.

Not done: APH's 5-minute and 1-minute bars before 2 Sep 2026 are still on the
pre-split scale. Why the nightly split check (45-day window) did not apply the
APH split in September is not yet known.

**Swing playbook lanes' 404 (21 Dec):** they ran before the log's first publish
(04:01 UTC 22 Dec). A record-only run at 11:06 UTC 22 Dec read the log with no issues.

## 22 Dec 2026 — PAPER_SPREAD_BOOK_V1 registered (spec only; nothing built yet)

Owner's amendment to INCOME_PUT_SPREADS_V1, committed as
`strategies/PAPER_SPREAD_BOOK_V1.md` before any row exists: a forward record of
put spreads (30 to 45 days, 0.25-delta short, IV rank ≥ 50 RULE arm against a
CONTROL arm) at in-session IBKR quotes, three fills (mid, q25 judged, natural),
three exits, marked once a day at 14:45 New York on Fargate, no orders. The
owner's names and money figure were taken out of the committed text; the maximum
loss a spread is sized to lives in settings `paper_spread_book`.

Also: the seam check counts two read-and-accepted flags (AMZN 2026-02-05, DELL
2023-12-01) as `reviewed`; its tolerance is unchanged.

## 22 Dec 2026 — Paper spread book built (PAPER_SPREAD_BOOK_V1); trade-log amendment registered (spec only)

**Paper spread book.** Spec `strategies/PAPER_SPREAD_BOOK_V1.md` (#688). It sends no orders.

- Storage: migration 084, tables `paper_spread_book` (one row per name, expiry and arm; never edited),
  `paper_spread_mark` (one per spread per session), `paper_spread_exit` (one per spread, exit and fill).
  Routes `GET /api/paper-spread-book` and `POST /api/ingest/paper-spread-book`; a re-run adds nothing.
- Rule code `tradepro_strategies/paper_spread_book.py` (pure); job `cli/paper_spread_book.py`
  (`tradepro-paper-spread-book --push`). One run a session, 75 minutes before the close (14:45 New York;
  11:45 on a half-day), retried every 5 minutes while the chain is dark until 30 minutes before the close,
  then the day is stored as missed with the reason. Board `paper_spread_book`; MCP tool `get_paper_spread_book`.
- Per-day summary with every skip reason: settings `paper_spread_book_days`. The owner's maximum loss per
  spread lives only in settings `paper_spread_book` (`max_loss_gbp`); without it no money figure is shown.
- How the build read the spec where it left room:
  - Chains come from the same IBKR route the candidates screen uses (`/api/ibkr/chain/{sym}`), one expiry per
    name: Fridays 30 to 45 days out are tried nearest 37 first, and the first one IBKR lists is used.
  - A spot that is a prior close, a leg without two sides, or four quotes equal to the last evening capture
    of an earlier session: no row, reason stored.
  - IV now is IBKR's 30-day figure (snapshot field 7283); the year of readings is `options_iv_daily`.
  - A name already in CONTROL for an expiry may later enter RULE once (`also_control`); no other second entry.
  - Dollar figures use the fallback pound/dollar rate and say so.
- IV history: on 22 Dec every one of the 121 names held under 100 readings (most 20 to 60), so RULE would
  have been empty. `tradepro-iv-backfill --only-missing` (new flag: days already captured are left as they
  are) was run through the Mac Gateway with the timed API pause at 12:00 UTC on 22 Dec, outside US hours:
  120 of 121 names now hold about 251 readings; the Gateway was closed and the API resumed. BRK-B was not
  served ("no OPTION_IMPLIED_VOLATILITY bars", most likely the symbol form) and stays UNRANKED with 19.
  Readings per name are on the board under `iv_history`.
- Not done here: the Fargate schedule (ccit-infra), and the first scheduled run.

**Trade log for every strategy.** `strategies/SHADOW_BOOKS_V1_TRADE_LOG.md` and
`strategies/EVALUATION_CONDITIONS_V2.md` are registered as the owner wrote them, before any labelled trade
is stored. Nothing of it is built yet. Build order step 1 (table, writer, V2 labels for swing, pullback and
relative_drop) is next. Stopping or closing a paper lane is the owner's action and is not part of the build.

**Deploy window (from the spread book spec §6):** no merge that redeploys the API between 12:00 and 16:15
New York (17:00 to 21:15 UTC in winter).

## 22 Dec 2026 — Flex lock cleared; the Mac's direct Flex read dropped the statement date

- **Flex answers again.** One read of `/api/integrations/ibkr/flex/positions` at 12:16 UTC 22 Dec returned the statement of 21 Dec (owner asked for the test). The live-risk job's own direct read had already worked at 22:51 UTC 21 Dec.
- **Why the live book still read "STALE, no statement date":** `live_risk._flex_direct` (the route the Mac uses by default) never copied `reportDate`, so every book it published had `report_date` null. Fixed: the direct read keeps the date (`yyyyMMdd` or `yyyy-MM-dd`; anything else is no date).
- The 21 Dec live-risk run took from 22:51 to 09:05 UTC (chain-greek reads timing out, most likely with the Mac asleep). Not fixed here.

## 22 Dec 2026 — Trade log, build step 1: table, writer and V2 labels for swing, pullback and relative drop

Spec `strategies/SHADOW_BOOKS_V1_TRADE_LOG.md`, labels `strategies/EVALUATION_CONDITIONS_V2.md` (both in #689,
before any labelled trade was stored). Step 1 only. No orders; no lane stopped or closed.

- Storage: migration 085, `strategy_trade` (unique on book, rule_version, symbol, entry_at) and
  `strategy_trade_revision`. `POST /api/ingest/strategy-trades {book, rule_version, rows}` takes ONE book's
  full replay in one transaction: new trades are inserted; an open trade follows the replay until it closes;
  the entry, signal date and every label never change, and a closed result never changes: a replay that
  disagrees writes one revision line and the stored row is kept; a trade the replay no longer produces is
  kept and flagged `missing_in_replay`. `GET /api/strategy-trades?book=&from=&to=&forward=&<label>=`.
- Writer: `tradepro_strategies/strategy_trades.py`; it runs at the end of the nightly `tradepro-shadow-books
  --push`, AFTER the scoreboard is published and inside its own guard, one book at a time. A book that fails
  is named and the others are written.
- MCP: `get_strategy_trades(book, date_from, date_to, forward, by, filters, rows)`: rows plus, per book, one
  cell per label value. Under 30 closed trades a cell is a count only; signal dates sit beside trades;
  forward and history are never added together (forward is the default).
- How the build read the spec where it left room:
  - `forward` is true when the signal date is on or after both the rule's start and 22 Dec 2026, the day
    the log started. Every trade loaded on the first night is therefore history.
  - Daily books carry `entry_at` and `exit_at` as the session date at 00:00 UTC (they trade at the open).
  - `excess_pct`: the result minus that stock's average close-to-close return over the same number of
    sessions, on bars up to the exit; empty under 100 observations. The relative-drop board keeps its own
    pre-registered excess (against the other stocks on the same days); the log uses the spec's definition
    for every book.
  - `earnings_near`: `before` = a report in the 5 sessions after the signal; `after` = one in the 5 sessions
    up to and including it; `unknown` when no date is held, when nothing is scheduled and the last report
    is 75 or more days old, or when the name has no sector (funds).
  - `atr_third` compares with the 252 sessions before the signal and needs 126 of them.
  - Trades the replays drop for a bad bar are not stored yet: the replays return them as text lines only.
- Dry run on the Mac (nothing stored; the Mac's bars are not the nightly host's): swing 62 closed and 14
  open, pullback 117 and 36, relative drop 0 and 10; counts and averages equal the scoreboard's. Building
  the rows took 26 seconds on top of the 51-second replay.
- First rows are written by the nightly run on 22 Dec. Not built: steps 2 to 6 (intraday books, the desk
  card, `downtrend_short`, rotation and the other books, put-spread results).

## 22 Dec 2026 — IBKR headlines over MCP, and a Gateway read on request

- Three MCP tools: `get_ibkr_headlines(symbol, limit)` (the stored IBKR headlines for a name, raw, up to 100, with route and read time), `get_ibkr_news_read_status()`, and `request_ibkr_news_read()` (the same request as the desk's "Read now" button).
- The request tool refuses inside the US session window (45 minutes before the open to 10 after the close) and posts nothing; outside it the Mac poll picks the request up within about 2 minutes. Only names on the candidate lists are read.
- First unattended 12:30 read ran on 22 Dec: 58 names, 2,167 headlines, login back with the API at 12:31 UTC.

## 22 Dec 2026 — Briefing column held while IBKR's read fails; news scoring has no model on the server

- **Briefing:** IBKR's briefing read was answering 503 at 14:09 UTC. The API now keeps the last column IBKR served (table `ibkr_news_briefing`, migration 086) and serves it for up to 24 hours with `route: stored`, its read time and a note naming the live failure. `top` is unchanged: the Web API has never served it on the paper session.
- **Scoring ("provider unavailable" on every headline):** the MCP server on AWS defaults to Ollama, which is not installed there, and the `tradepro/all` secret holds no `anthropic-api-key`. Nothing in the code is broken; scoring needs the owner to store a key and set `TRADEPRO_LLM_SENTIMENT=claude`. Not done.
## 23 Dec 2026 — Trade log widened to 11 books (build steps 2, 4 and 5)

Owner, 23 Dec: "tradepro shd be capturing as many tardes on a daily basis so that we can have a dcent
strategy evaliutauon". Taken as the go-ahead for the capture steps of SHADOW_BOOKS_V1_TRADE_LOG.md §8.
No orders; no paper lane stopped or closed; no rule, start date or pass mark changed.

- First nightly write (22 Dec, 22:04 UTC) held: swing 77 rows, pullback 154, relative drop 12; no revisions.
- Books now written each night by `tradepro-shadow-books --push`: swing, pullback, relative_drop,
  rule7_breakout, rule2_gap_short, downtrend_short, rotation, rotation_defensive, playbook_fast,
  playbook_trend, desk_verdict. Dry run on the Mac: about 370 rows against 243.
- `rule7_breakout` (both sides, the side is on each row) and `rule2_gap_short`: finished trades of
  `intraday_shadow` only. Labels are from the session BEFORE the trade; `sessions` is 0; `entry_at` is the
  5-minute bar's time in UTC; `exit_at` and `excess_pct` are empty (the source holds no exit time and there
  is no fair same-length comparison). Rule version stored as `INTRADAY_SHADOW_V1`, start 16 Nov 2026.
- `downtrend_short` (new module `downtrend_short.py`, version `DOWNTREND_SHORT_V1`, start 22 Dec 2026):
  variant D3 of TECHNICAL_SHORTS_V1 as written in §5. It FAILED ITS BACKTEST and says so on the scoreboard
  row and in the MCP tool text. Sector-labelled stocks only, one position a name, cost 0.10% plus 1% a year
  borrow on calendar days held. The pass mark of §5 is coded as written. A signal on the last close is
  listed as waiting and is not a trade until its open exists.
- `rotation` and `rotation_defensive`: `momentum_rotation.backtest` now returns `trade_list` (one row per
  position from first buy to full sale, open to open, after both sides' cost; top-ups keep the first
  entry). Bookkeeping only: on the same panels the account value series is byte-identical before and after
  (acceptance test 8, checked against the previous code for three variants). Both run from 13 Nov 2026.
- `playbook_fast`, `playbook_trend`, `desk_verdict`: copied from their published boards, not replayed here.
  These lanes enter at the close of the signal session, so signal and entry are one date (stored at 00:00
  UTC like the other daily books). A board that cannot be read leaves its books unwritten and named; nothing
  stored is flagged as vanished. The nightly order runs shadow-books before desk-verdicts, so desk verdict
  rows are one night behind. The desk verdict board keeps its last 300 closed trades; older ones would be
  flagged `missing_in_replay`, not lost.
- Not written yet: `sector_washout` (no basket has opened, so there is nothing to shape or test against)
  and put-spread results (none closed). The desk card (step 3) is not built; the MCP tool is.

## 23 Dec 2026 — Paper spread book: the 22 Dec run filed all 52 rows UNRANKED (fixed)

Found by the reviewing agent. `iv_now()` read IBKR's snapshot field 7283 once per name with no retry; IBKR
served nothing (a cold name answers empty or "N/A"), so the first run's 52 rows all went to the UNRANKED arm
and those names were blocked for the 29 Jan 2027 expiry.

- The read is now asked up to three times (as `quant_engine/options/iv_rank.py` does). If IBKR still serves
  nothing, the latest stored daily reading no more than four days old is used, and the row says so in
  `iv_source`. Migration 087 adds `iv_now`, `iv_source`, `ranked_late_utc` to `paper_spread_book`.
- A run in which no new row has any reading is `failed`: the new rows are NOT stored (they would block the
  names), marks and exits are, the run exits 1 and the run log says fail.
- `tradepro-paper-spread-book --rank-late 2026-12-22` ranks that session's UNRANKED rows from that session's
  stored daily reading. The store changes only the arm, the rank fields, the signal flag and
  `ranked_late_utc`, only on a row that is UNRANKED, has no exit and was not ranked late before. Quotes,
  strikes and credits are never touched.


## 23 Dec 2026 — Spread list coverage, Fix A (SPREAD_CANDIDATES_COVERAGE_AND_LIVE_RUN.md registered)

Owner's spec of 22 Dec, committed without his names (they live in settings). Build order from the owner:
A, C, B, D, E. This entry is Fix A only.

- `coverage.owner_names` on the nightly list: how many of the names in settings `owner_watchlist_symbols`
  the scan priced, and every one it did not with the reason (`not_scanned`, `no_expiry`, `quotes_too_wide`,
  `no_chain`, ...). Priced means the price rule ran on the put side: a pass or "no spread passes". Shown at
  the top of the desk card and returned by the MCP tool `spread_candidates`.
- A row built from under 3 years of daily bars (756 sessions) carries a `short history` warning.
- Paper spread book: settings `paper_spread_book` keys `added_later` (names) and `added_later_until`
  (2027-01-29). Those names are skipped with reason `added_later` until that date, so widening the scan
  list does not widen PAPER_SPREAD_BOOK_V1 unasked.
- Settings are written only AFTER this is deployed: `owner_watchlist_symbols` (58 names, copied from the
  two lists already held in `desk_verdict_lists`), 15 names appended to `option_capture_extra_symbols`, and
  the same 15 in `paper_spread_book.added_later`.
- Bars: all 15 new names already hold daily bars to 22 Dec; two hold under two years.


## 23 Dec 2026 — Spread list, Fix C: a live run during the session (no orders)

- New job `tradepro-spread-candidates-live` (`cli/spread_candidates_live.py`, module `spread_candidates_live.py`),
  scheduled on Fargate at 10:00 and 13:00 New York (ccit-infra). It publishes `today-setups/spread_candidates_live`.
  The nightly list is not touched and none of these quotes is written to `option_quote_daily`.
- Names, up to 45, in the spec's order: owner names with no answer overnight, owner names that moved 3% or
  more, last night's candidates, near misses (credit at least 70% of what the rule needed), the other owner
  names. `left_out_by_the_limit` lists the rest. A name not reached inside 25 minutes is `not_read`.
- Judged by the nightly list's own code: `spread_candidates.scan` takes the live pieces as arguments
  (`names`, `quotes_of`, `bars_of`, `settled_as`, `row_guard`). The live price is added as the session's bar.
- Guards: the session must be open by the exchange calendar (a half-day runs at 10:00 only); a prior-close
  price is not a live read; a one-sided leg gives no row; a pair whose four quotes equal an earlier session's
  capture gives no row (`held_quotes`).
- IBKR dark: SPY is probed first, then every 5 minutes for 30 minutes. Still dark: the artifact is
  `no live prices` with the time and no rows. Last night's numbers are never published as live.
- MCP `spread_candidates` returns `list: live` when the live list is under 3 hours old and the session is
  open, else `list: nightly` with `live_list` saying why. Run log process `spread-candidates-live`.
- Measured before the open on 23 Dec: 3 names took about 2 minutes with 3 readers, so 45 names may not fit
  25 minutes. `run_seconds` is on the artifact; read it after the first real run before changing the cap.
- Not built here: a desk card for the live list. Fixes B, D and E are still to do.


## 23 Dec 2026 — Spread list, Fix B: every captured name holds a usable expiry

Cause, found before any code changed (two names held only 19 Mar 2027 on 21 Dec):

- Neither name had any after-close January row on 21 Dec. The March rows were written by other jobs at
  other hours, not by the main pass.
- That night IBKR answered "no contracts" for the January month on many names (Yahoo fallback on 14 of
  123; 71 of 127 on 22 Dec). The main pass asks IBKR once per right, the Yahoo fallback resolved to a far
  expiry, and `second_expiry_pass` asks only names IBKR served. Nothing checked what was left.
- The per-name log line for 21 Dec is in CloudWatch and was not read (AWS login expired).

The fix, in `cli/option_chain_capture.py`:

- `usable_expiry_pass` runs after the second-expiry pass, for every captured name whatever its source. A
  name with no stored expiry 14 to 60 days out is asked of IBKR again with weeklies allowed, at 35 and then
  21 days. Only rows inside the window are stored. Budget 15 minutes.
- A name that still has none is printed and written to the run log (`option-chain-capture`, kind
  `usable_expiry`, warn). The spread list already reports it as `no_expiry` under
  `coverage.owner_names.not_priced`, so it is not counted as priced.
- `second_expiry_pass` now records the expiry it added, so the check sees it.
## 23 Dec 2026 — Spread list, Fix D: the usable rows first (`top`), labels on every row

Labels and an ordering. The price rule is unchanged and no row is hidden. Applies to the nightly and live lists.

- Every candidate row (and each of its `choices`) carries `below_52w_high_pct` / `high_52w`, `desk_verdict`
  (verdict, step, reason; or "not on the desk verdict list" with the same downtrend rule worked out on its
  bars), `swing` (nearest 3-month swing low at or below the price for puts, swing high at or above it for
  calls, by DESK_VERDICT_V1's swing rule, and whether the short strike is beyond it), `next_earnings`, and
  `left_out_of_top` with the reasons.
- `top`: at most 5 rows, the list's own order, leaving out a put within `near_high_pct` of its 52-week high,
  in a daily downtrend, with earnings before expiry, or with its short strike above the nearest swing low;
  a call with earnings before expiry or its short strike below the nearest swing high. An empty top says
  "nothing passes today" with `nearest_misses` (three, with `credit_needed`).
- `near_high_pct` is read from settings `spread_rule.near_high_pct`, default 5. A starting value, not a
  tested one: review 29 Jan 2027.
- Builder's reading, not in the spec: a row with no swing low below the price (or swing high above it) in
  the last 3 months is left out of top and says so, because there is nothing to set the strike against.
- MCP `spread_candidates` returns `top` (rebuilt for the loss budget asked). The desk card shows a Top line.
- First real numbers, 22 Dec closes: 25 candidates, top 5; left out for a daily downtrend 5, near the high 3,
  earnings before expiry 4, strike above the swing low 5.


## 23 Dec 2026 — TRADE_LIST_V1: one trade list for spreads (spec registered and built)

Owner: "TradePro is not doing its job if we don't have it in one place." Spec: `strategies/TRADE_LIST_V1.md`.
No orders, no new price rule, no paper book changed.

- `trade_list.py` + `cli/trade_list.py` (`tradepro-trade-list`). Artifact `today-setups/trade_list`; MCP tool
  `trade_list(symbols, all_rows)`; desk card `TradeListCard` at the top of the Candidates view.
- Every name (owner lists from `desk_verdict_lists`, then the scan's names, then settings `ibkr_screen_names`)
  gets a put row and a call row: READY / CLOSE / CHECK / NO and one reason. Six checks in order; check 6 is
  `spread_candidates.best_spreads` over only the strikes beyond the swing level, on the same 12-year bars.
- READY needs IBKR quotes read in the current session, so only the live run can produce it. The live spread
  run (10:00 and 13:00 New York) now reads READY / CLOSE / stored-pass names first, then rebuilds the trade
  list with its quotes. Names it did not read are judged on stored quotes and cannot be READY. The MCP tool
  and the card show a READY row as CHECK once the list is over 3 hours old or the session is shut.
- Nightly: built as the first follow-up of the spread list, except on Lambda (that job is near its 900-second
  limit). The Fargate catch-up at 20:20 New York builds it.
- Record: settings `trade_list_record` holds READY, CLOSE, stored-pass and the scan's price-only rows by date,
  graded hold-to-expiry once the expiry has settled. Not added to PAPER_SPREAD_BOOK_V1.
- `sources` on the artifact names any source that was down; the list still publishes. Run log `trade-list`.
- Measured on the 22 Dec closes (136 names, stored quotes): 14 put rows and 5 call rows have no failure in
  checks 1 to 5 (the spec expected about 19 and 6 from 123 stocks). The count here treats an unknown
  earnings date and a small trend miss as failures, and judges earnings against the expiries actually held.
  NO by first failed check, puts: trend 83, peak 17, earnings 16, price 8, strike 4. Calls: trend 92, earnings 39, price 4.
- Builder's readings: "minimum credit" is the largest of the price rule's three floors (1.5 times the average
  loss, 10% of width, $1); a pair whose credit is enough but which the rule fails on another count is NO, not
  CLOSE. `ibkr_screen_names` is empty today; the 13 screen names without price history are not harvested yet.


## 23 Dec 2026 — Spread list, Fix E: spread_check prices the strikes it is asked about

- Cause of "IBKR quoted 5 legs but not strike(s) 490" (five names on 22 Dec): `spread_check._chain` already
  asked for a window around the pair, but measured it from the last close with a 2% margin, while the chain
  route measures from its own live price. The stocks had moved 5% to 9%, so the window missed the strikes.
- Now: when a strike is missing and the live price is more than 0.5% from the close, or the strike is listed
  with no quote yet (a cold read), IBKR is asked once more from the live price with spread_recheck's 5%
  margin. The second answer is used only if it holds more of the strikes. Yahoo is still the named fallback.
- `quotes_delayed: true` (with `quotes_delayed_note`) sits beside the verdict when Yahoo quotes were used
  while the US session is open. MCP `spread_check` says so.

## 23 Dec 2026 — Headline scores from the Mac's local model: INFORMATION ONLY
- **Owner ruling:** "Show scores for information only. They shouldn't block or trigger trades until they've been tested against later price moves." Before scoring, insider filings ("Registers", "Acquires", "Surrenders", "Gifts" with a share count) are dropped and a repeated headline counts once.
- **Built:** `headline_scores.py` (filter, prompt v2, normaliser), `tradepro-news-score` (Mac, weekdays 12:45, model `gemma3:12b`), table `ibkr_news_scores` (migration 088), `POST /api/ingest/ibkr-news-scores`, `GET /api/integrations/ibkr/news-scores/{symbol}`. MCP `get_ibkr_headlines` shows the score per headline; `get_news_with_sentiment` shows the stored score when its own scorer is unavailable, marked `score_from: stored`.
- **Kept apart on purpose:** `desk_verdict` step 5, the paper LLM gate and `news_sentiment` do not read these scores (a test holds it). The job runs its own Ollama on port 11435 and stops it: an Ollama left on the default port 11434 would switch `news_sentiment` on for those paths with the old prompt. Do not leave one running there.
- **Measured (my own expected answers, not prices):** old prompt, gemma3:12b: 24 of 40 and 18 of 55. Prompt v2: 37 of 40 and 38 of 55; 6 of the 17 misses were insider filings, now dropped. llama3.1:8b 29 of 40, qwen3.5 34 of 40 on v2. Not tested against later price moves.
- **Gateway may now run mid-session, for the news job only (owner, 23 Dec):** "we can interrupt the api if needed for a short while". Reads at 12:30, 13:25, 16:15, 17:30, 19:15 UK on weekdays; mid-session the API is paused for at most 6 minutes, and the job refuses from 45 min before the US open to 45 after, from 45 before the close to 10 after, and within 10 min of 10:00 and 13:00 New York. A lane tick that lands in the pause fails and runs again next tick. Limits are in docs/IBKR_SESSION_TOPOLOGY.md.
- **Scoring runs every 30 minutes (:05 and :35)** and also scores Finnhub's headlines, which cover the hours between Gateway reads. First pass 23 Dec: 700 headlines for 58 names, 110 insider filings dropped, 29 repeats folded.

## 23 Dec 2026 — TRADE_LIST_V2 replaces V1 the same day. CHECKS FROZEN UNTIL 29 JAN 2027

Spec: `strategies/TRADE_LIST_V2.md`. V1's chart checks were tested on six years of prices by the owner's
assistant and did not reduce losses. **Nothing in the checks, the results or the order changes before the
29 Jan 2027 review. Bugs only. New ideas go on the review list with their evidence.**

- Four checks, the same for puts and calls: 1 data, 2 earnings, 3 the existing price rule (unchanged, every
  quoted strike), 4 similar movers. V1 never published, so no V1 row is in the record.
- Check 4 (`trade_list.Movers`): every scan name, one test date every 5 sessions from January 2021, kept when
  its 30-day volatility was within 25% of the candidate's today; the same spread (distance, width as a share of
  price, sessions) held to expiry; the credit must be at least 1.5 times the average share of width lost. Under
  300 rows or 24 months is CHECK. A test date whose expiry close does not exist yet is left out.
- Trend, swing high and low, distances to the averages and the 12-month high, desk verdict, news, strike
  distance in normal moves and volatility over its one-year median sit under `info` on each row. A test
  replaces them with anything and asserts every result, reason and position is unchanged.
- `min_credit` is the higher of checks 3 and 4. CLOSE needs at least 80% of that credit.
- Builder's reading: when several pairs pass the price rule, check 4 is put to the best-ranked 25 and the row
  shows the pair with the most credit per unit of similar-mover loss.
- Measured on the 22 Dec closes (136 names, stored quotes): 0 READY (outside hours), 8 CLOSE, 26 CHECK, 238 NO.
  NO by first failed check, puts: price rule 82, similar movers 20, earnings 13. Calls: price rule 86,
  earnings 35, similar movers 2.
- Acceptance, check 4 average loss for the 15 Jan expiry: the three named put pairs give 12.5%, 10.9% and
  18.8% against the spec's about 8%, 8% and 20%. The first two are higher. Known differences from the
  assistant's test: 136 names from January 2021 against 47 names from January 2022, and 18 weekday sessions
  to expiry here (holidays are not removed by `sessions_between`) against 17. The check was not changed.
  Owner, 23 Dec: TradePro's figures are correct and replace the spec's in acceptance test 2; the spec's came
  from only 47 names, and the chart test in the spec used the same 47 names.
- OWED before 29 Jan: repeat the chart-check test on TradePro's own bars (full universe, earlier years),
  pre-register it, and report any disagreement instead of changing the checks.

## 23 Dec 2026 — CHART_CHECKS_SPREAD_LOSS_V1: the chart-check test repeated on TradePro's bars. NO CHANGE TO THE TRADE LIST

Gates `strategies/CHART_CHECKS_SPREAD_LOSS_GATES_V1.md` (commit 757043dc, before the run), result
`strategies/CHART_CHECKS_SPREAD_LOSS_V1_RESULT.md`, code `tradepro_strategies/chart_checks_study.py`.
**TRADE_LIST_V2 stays frozen until 29 Jan 2027. Both findings below are on `strategies/TRADE_LIST_REVIEW_29_JAN.md`.**

- 136 scan names, 2007 to 2026, 117,255 test dates. Loss = share of width lost at expiry, strike one normal
  move away, 17 sessions. No option prices. Surviving names only.
- 2022 to 2026: five of six figures agree with the assistant's test, and no chart check reduces losses. The
  one disagreement is the three put checks together: assistant +1.2 points, TradePro -0.08 (range -1.21 to +0.98).
- 2007 to 2026: the three put checks together pass both marks (6.09% v 7.12%, -1.0 point, both halves). No
  single check passes. The call chart checks show nothing.
- Volatility over 1.5 times its one-year median passes over 20 years (5.37% v 7.19%, -1.8 points, both
  halves). First check of it outside the assistant's data.
- Neither is a profit result. Next test for either is on captured chains, after the review decides.
- BAR STORE FAULT: 91 one-day moves over 40% across the 136 names; some are adjustment seams (for example a
  doubling in one name on 19 Aug 2026 and a spin-off in 2008 that was not adjusted). Leaving out the 1,856
  affected test dates changes no result. The seams are not repaired yet.
## 23 Dec 2026 — live spread run: names the owner asks for are read first (settings `spread_live_read_first`)

`spread_candidates_live.pick_names(..., asked=)`: names in settings-kv `spread_live_read_first` are read before
every other group, in the owner's order, in case the 25-minute limit is reached. The names stay in settings.
Owner, 23 Dec, on the trade list: confirmed that check 4 is put to the best-ranked 25 passing pairs and the row
shows the pair with the most credit per unit of similar-mover loss. Pairs whose bid/ask credit is under half
the mid are already removed before the price rule (`spread_candidates.best_spreads`, `MIN_NATURAL_SHARE`), so
they never reach the 25. No check changed.

## 23 Dec 2026 — FALSE "EXECUTION BROKEN" BANNER: an empty IBKR positions reply was read as a flat account

- 22 Dec 23:02 UTC a desk check (not the Mac's 21:45 run, which said USABLE) got no positions from IBKR paper,
  read all 14 holdings of four lanes as "broker +0" and published EXECUTION BROKEN. It stood for 14 hours. The
  account held every share: read again 23 Dec 12:26 UTC, all four lanes agree. No order was wrong.
- Fix (`desk_check.check_broker_agrees`): when IBKR returns no position at all, the account's own figures
  decide. Net value equal to cash = really flat, and a claimed holding is still BROKEN. Anything else, or no
  figures = UNKNOWN, with the numbers stated. Never BROKEN on an empty reply alone.
- Banner republished 12:28 UTC: USABLE. Not found: which host ran the 23:02 check, and why IBKR answered empty.

## 23 Dec 2026 — Candidates page layout (owner): the Trade list is the page

One-line market light, then the Trade list, open. Momentum top 10, Desk verdicts and Credit spread candidates
sit in one closed section, "Sources, for reference only". When the list is not published the card says when
the next build is due (10:00 and 13:00 New York live runs, about 20:20 New York nightly; holidays not known to
the page). Layout only: no check changed. `MarketLightCard` takes `part="light" | "top10"`.

## 23 Dec 2026 — headline scores: filters widened after the owner's reader went through them

Insider "Sells/Buys/Disposes N Of" lines and insider round-ups are dropped; price-move-only headlines are stored
neutral (theme `price move`, no model call); re-wordings of one story within 18 hours fold (`headline_scores.same_story`,
mirrored in `NameHeadlines.tsx`); scoring reaches back 45 days (was 7). Scores stay information only. Four names
the owner asked for were added to the stored candidate list (settings `desk_verdict_lists`). See
strategies/NEWS_IBKR_V1.md, last section.

## 23 Dec 2026 — first live spread run (15:00 UTC): worked, with two plumbing faults, both fixed

- Run: status live, 837 s, published 15:15 UTC with the trade list (0 READY, 8 CLOSE, 33 CHECK, 231 NO). The six
  names in settings `spread_live_read_first` were read first (15:04 to 15:06 UTC).
- FAULT 1: after those names IBKR answered "Too Many Requests" (secdef/search) for about eight minutes: 36 of 45
  names "no_live_chain". Three workers at once was too fast. Now one worker; a rate-limited reply waits
  10 minutes once and asks again; a second one is `rate_limited`, named as such.
- FAULT 2: every call row read "no call quoted on both sides". The second ask for a cold reply was skipped when
  the reply carried any error text, and replies always name unlisted strikes. Now asked again regardless.
- With one worker, 45 names may not fit the 25-minute limit. Names not read are listed, as before.
- Before the open the paper feed was dark (14:42 to 14:58 UTC, authenticated, established false). One pause and
  resume of the paper session brought prices back at 14:59:58 UTC.

## 23 Dec 2026 — IBKR per-name news kept asking while IBKR answered 429

`IBKRClient.GetNewsAsync` held the route back only after a 5xx or no reply. On a 429 every name was still sent,
and the Mac scoring job asks `/api/integrations/ibkr/news/{symbol}` for ~60 names every half hour: requests that
added to the limit the option reads share. Now a 429 holds the route for 20 minutes, and a route that keeps
failing is asked less often (hold doubles, two hours at most; `IBKRClient.NewsHold`). `fresh=true` still asks.
This is not the shared request limit across all IBKR calls; that is separate work.

## 23 Dec 2026 — LIVE_QUOTES_FAST_READ_V1 registered; Part A (stored contract IDs) built

Spec: strategies/LIVE_QUOTES_FAST_READ_V1.md (build record at its end). How prices are read, not how trades
are judged: the trade list checks stay frozen until 29 Jan 2027.

- 18:00 UTC live run: published 18:48 UTC (2,881 s). Feed dark at the start (first read 18:24), then a full
  25-minute read with one worker: 39 names read, 6 not read, no "Too Many Requests", calls judged. 2 READY.
- Part A: migration 089 `option_contract` + `option_contract_unlisted`; the chain route reads stored IDs
  first and writes every answer back (4-day limit); the nightly capture asks afresh (`fresh=true`); after
  it, `confirm_contract_ids` resolves every owner name, both sides, at the live run's two expiries (cloud
  only, run-log kind `contract_ids`). Routes `/api/options/contracts[/{symbol}]`, MCP `option_contracts`.
  Order placement does not read the store.
- Spec revised the same evening: Part D is now the day's movers (top 15 gainers and losers in each live run,
  judged by the same four checks; daily bars for about 543 large US stocks must be restored first, some
  stop on 9 Nov), and the live status is Part E. Two items added to strategies/TRADE_LIST_REVIEW_29_JAN.md.
- NEXT, only after the table is seen filled after one night: Part C (shortlist), then B, then E, then D.
  Not started. Part D's missing daily bars may be repaired at any time.

## 23 Dec 2026 — housekeeping from the assistant's review: the Mac health probe off, digest mail stopped, evaluation mail fixed

- UNLOADED on the Mac (plist renamed `.retired-2026-12-23`): `com.tradepro.ibkr-health-probe`. Lambda
  `ibkr_health_probe` makes the same read every 15 minutes (96 rows from each host in the 24 hours before).
- NOT UNLOADED: `com.tradepro.bar-cache-harvest-5m`. It was unloaded at 20:11 UTC and loaded again at 20:19 UTC
  on the owner's warning: the Fargate `harvest_5m` run of 20:08 UTC hit its 420-second limit with 103 of 242
  symbols not reached. The Mac copy stays until the Fargate one finishes all its symbols.
- Both health probes were getting 429 on /iserver/accounts and /oauth2/token around 20:00 UTC. Asked for: one
  shared request limit over the harvests, the probes and the live spread run (they all go through the API's
  one IBKR client).
- BUILT the same evening: `IbkrRequestLimiter`, one limit for every request the API sends to IBKR (5 a second,
  setting `IBKR__MaxRequestsPerSecond`), sign-in steps and unsubscribes included. The news Gateway is outside it.
- STILL ON THE MAC: bar-cache-harvest-5m, screener-daily, daily-digest, desk-check, mac-deploy-sync, news jobs, paper-momentum lanes,
  refresh-universes, bar-cache-audit, bar-cache-resource-intraday, trade-alerts, live-risk, paper-job-runner.
  Not checked tonight: whether trade-alerts, live-risk and refresh-universes are also duplicates (the 22 Nov
  note said they were to be unloaded; they are still loaded).
- Candidates digest mail stopped (a line in `scripts/screener-daily.sh`). The wheel options screen was NOT
  stopped: the Candidates page, the options desk, the desk check, `get_wheel_board` and the verdict routes
  still read its board. Stopping it means removing those readers first: the owner's call.
- Daily evaluation "exited 1" (22 Dec, and earlier): the record built and published; the mail step failed
  because `resolve_smtp_creds` read Secrets Manager only on Lambda. It now reads it on Fargate too
  (`in_the_cloud`). The Fargate task already has `TRADEPRO_EMAIL_SECRET` and the permission.

## 23 Dec 2026 (late) — fresh chain reads timed out in the first nightly capture; retry added

- The first capture with `fresh=true` (22:15 UTC) hit the load balancer's 60 seconds on 10 of its first 76 names (SNDK, WDC, DIA, EEM, GDX, GLD, HYG, KRE, TLT, XLE); each side that timed out was filled from Yahoo. The night before had 1 timeout in 128.
- Fix: `chains_g3._get_chain` reads again once, without `fresh`, when a fresh read times out. The API stores each contract as it resolves it, so the second read asks IBKR only for the rest.
- The capture is also slower with fresh reads: 76 names in 78 minutes against 33 minutes the night before.
- `harvest_daily` on 23 Dec: "all steps ok" — the daily-evaluation mail step no longer exits 1.

## 24 Dec 2026 — LIVE_QUOTES_FAST_READ_V1 Part C: `trade_list(shortlist=true)`

- Part A check after one night: 140 symbols, 26,552 contracts in `option_contract`; 58 of 58 owner names on both sides. One owner name has no January put IDs (IBKR "No Contracts retrieved").
- New: every trade-list row with a pair carries `min_credit_by_price` (checks 3 and 4 at the reference price and 1% and 2% either side). Information only.
- New: MCP `trade_list(shortlist=true)` returns at most 15 pairs with short, long and underlying contract IDs, under 10 KB, from the last published list; it answers when the live run has failed.
- Parts B, E and D are not started. Part D waits on the owner's choice of a smaller harvest list.

## 24 Dec 2026 — LIVE_QUOTES_FAST_READ_V1 Part B: the live spread run reads by stored contract ID

- `spread_candidates_live` no longer reads chains. It reads share prices in batched snapshots, chooses at most two pairs a name and side from last night's volatility, and prices only those legs through the new `POST /api/ibkr/live-quotes` (50 IDs a request, no lookup).
- Module `spread_live_fast.py`; judging is unchanged. The list and the trade list publish after each group of 20 names.
- Every run logs names priced, contract lookups (0), "Too Many Requests" replies, requests and seconds by phase.
- Name limit 80 (was 45). Switch back: setting `spread_live_full_chains` = true.
- First run in a session: 15:00 UTC 24 Dec. Parts E and D not started.
