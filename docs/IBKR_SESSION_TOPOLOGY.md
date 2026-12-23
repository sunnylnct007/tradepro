# IBKR session topology — one Gateway, multiple clients

**Decision (2026-06-11): ONE Gateway, shared by trading + harvesting.** A single
IB Gateway accepts up to ~32 simultaneous API clients, each with a distinct
`clientId`. So the harvester and the trading daemon both connect to the **one
DUP656969 Gateway on port 7500** — which is how it already works. **No separate
account needed.**

> Earlier this doc recommended a separate user + 2nd Gateway. That was
> over-engineered. The "one session per account" limit applies to **logins**
> (you can't run *two Gateways* on the same username — the 2nd kicks out the
> 1st), NOT to API clients. Multiple clients on **one** Gateway is fine, so a
> "session conflict" is almost always a **clientId collision** (two procs on the
> same id, or a crashed proc holding one) — not an account problem. Also: port
> **4002 is already taken** by the local `ecos-strategy` Docker container.

## Topology

| Role | clientId | Gateway | Notes |
|---|---|---|---|
| **Trading** | 21 · seed +100 (121) · acct-state +200 (221) | 7500 | full (orders) |
| **Live bar bus** | 17 | 7500 | read |
| **Harvester** | 18 | 7500 | readonly (`readonly=True`) — can't place orders |
| **News read** | 19 | 7500 | read-only: raw handshake, asks for news providers and headlines only (`tradepro-news-ibkr-gateway`, NEWS_IBKR_V1 route B) |

The harvester connects `readonly=True`, so it physically cannot trade even
sharing the Gateway — that's the safety guardrail without a separate account.

## clientId map (keep non-colliding)
`17` live bar bus · `18` harvester · `21` trade main · `+100` position seed ·
`+200` account-state push · `19` news read. Distinct per family; never overlap.

## The Gateway and the Web API share the paper login (measured 21 Dec 2026)

The API on AWS holds the paper user's Web API session. A Gateway signed in with
the same user is a second login: whichever signs in last disconnects the other
(the Gateway showed "Existing session detected" naming the AWS address within
minutes). So a Gateway client can only work while the API has stood down:
`POST /api/integrations/ibkr/pause?minutes=N` (a timed pause, at most 30
minutes, that ends by itself) and `POST /api/integrations/ibkr/resume`. The
news read does this once before the US open and refuses to run inside the
session, when the paper lanes need the login. Signing the Gateway in with the
LIVE user instead avoids the clash but took the paper session's prices away
while it was up (same day, and 14 Dec), so it is not used.

The news read starts the Gateway through IBC (`~/ibc`, paper mode, read-only
API, `primaryoverride` so it yields when the API returns) and closes it when
done. Do not start that Gateway during the US session: its sign-in takes the
paper login from the API (21 Dec, 20:51 UTC: a test start did exactly that for
five seconds).

## Setup — nothing to provision

The harvester already defaults to clientId **18** and connects to **7500**
(the trading Gateway), so it just works alongside the trader (21) and bus (17).
Keep one IB Gateway running on 7500 logged into DUP656969.

## Avoiding the only real shared-Gateway risks
1. **Distinct clientIds** (17 bus / 18 harvest / 21 trade / +100 seed / +200
   acct-state) — never let two procs grab the same id. A "session conflict" is
   almost always this.
2. **Clean `disconnect()`** on every path (provider/seed/acct-state use `finally`
   disconnects) so a crashed proc doesn't hold a clientId.
3. **Pacing is per-account** — keep the *heavy* backfill **post-close**
   (`com.tradepro.bar-cache-harvest`, 21:15 UTC ✔). 82 daily symbols is light;
   no contention with live trading.

## Optional future isolation (NOT needed now)
If you ever DO want a fully isolated data session (separate pacing budget),
the code already supports it via `TRADEPRO_IBKR_DATA_HOST/PORT/CLIENT_ID` on the
harvest + data-worker plists (falls back to the shared `TRADEPRO_IBKR_*` when
unset). It needs a **separate IBKR *user* login** (not a sub-account — pacing is
per login) on its **own** Gateway. Pick a free port (**not 4002** — taken by the
`ecos-strategy` Docker container). Unset = shares 7500 (current, recommended).

See memory `project_ibkr_harvest_session_isolation`, `project_ibkr_paper_clone`.

### Mid-session news reads (owner, 23 Dec 2026)

The rule above was loosened by the owner: "we can interrupt the api if needed
for a short while" to fetch news. The news job (and only it) may start the
Gateway mid-session with its intraday flag. It then holds the API for at most
6 minutes (a read has taken about 3) and still refuses:

- from 45 minutes before the US open to 45 minutes after it;
- from 45 minutes before the close to 10 minutes after it;
- within 10 minutes of 10:00 and 13:00 New York, when timed jobs need the API.

Scheduled mid-session reads: 16:15, 17:30 and 19:15 UK. During those minutes
the paper quote feed is dark and a lane tick that lands there fails and runs
again on its next tick. Any other job that wants the Gateway mid-session needs
the owner's word first.
