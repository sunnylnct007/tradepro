# NEWS_IBKR_V1: IBKR as the main news source

Owner spec, 20 Dec 2026. Builds on the read-only news probe (#644), the 19 Dec
SHARED_CONTEXT entry "IBKR news is on the Web API", and DESK_VERDICT_V1
amendment 2 (unscored news is a note, not a WAIT).

Does not change: every IBKR call goes through `IBKRClient.cs`; the Web API
comes first, the Gateway second.

## Why

The owner reads IBKR's news on screen. TradePro should read the same feed, so
the desk and the owner see the same headlines. Before this, per-name headlines
came from Yahoo and Finnhub, and Yahoo was down on 20 Dec.

## What the probe showed (paper session)

| Path | Sat 19 Dec | Sun 20 Dec |
|---|---|---|
| `iserver/news/portfolio` | 200, 34 headlines for the session's holdings | 200 |
| `iserver/news/briefing` | 200, Briefing.com market column, full text | 503 |
| `iserver/news/sources` | 200, 16 source codes | 200 |
| `iserver/news?conid=N` | 503 ("server id not found" before a snapshot read) | 503 |
| `iserver/news/top` | 503 | 503 |
| article bodies | no path found | not tried |

Mon 21 Dec, 11:04 UTC (weekday, before the US session): per-name and `top`
503 after a 10-second wait at IBKR; `portfolio` and `briefing` 200. Times on
IBKR news rows are Central European wall-clock, not UTC.

Mon 21 Dec, 15:10 UTC (inside the US session): per-name 503 for five names,
`top` 503, `briefing` 503, `portfolio` 200 with 22 headlines. **Route A does
not serve per-name news on this session; route B is the next build.**

## Step 1: weekday re-test (decides the route)

Run `tradepro-news-ibkr-retest` with five names between 14:30 and 21:00 UTC on
a trading day. It asks IBKR afresh for each name, for the top headlines and
for the Briefing column, and prints status, headline count, source codes and
newest time. Record the table in SHARED_CONTEXT.

## Step 2: per-name headlines

Route A, the Web API (built 20 Dec, not yet seen answering 200):

- `IBKRClient.GetNewsAsync(conid, limit)` and `GET /api/integrations/ibkr/news/{symbol}`.
- On "server id not found" it reads one snapshot for the conid and tries once more.
- After a failure it does not ask IBKR again for 10 minutes; calls in that
  time return the same reason and the retry time.
- The parser is written against the `portfolio` item shape. A 200 body in a
  shape it does not know is a failure with the body's first characters, not an
  empty list.

Route B, only if route A still answers 503 on a weekday: the existing IB
Gateway with a new read-only client id, `reqNewsProviders` then
`reqHistoricalNews`, providers listed from the account and not hard-coded.
Same Python schema and the same fallback. Not built.

Either route:

- Each item keeps id, source code, published time, headline and link if any.
- Python reads IBKR first, then Finnhub, then Yahoo. Finnhub fills in only
  when IBKR fails or has nothing, and the read says which feed served and why
  IBKR did not.
- Duplicates are removed by headline and time (within 10 minutes).
- The desk shows the source ("IBKR · Dow Jones" or "Finnhub").
- A failed read is `ok=false` with a reason, never a quiet day.

## Step 3: market column

- `get_market_news` category `briefing` serves `iserver/news/briefing` (title,
  full text, time when IBKR sends one). Category `top` serves IBKR's top
  headlines. `general` stays as it was.
- The desk's right rail shows the column, or the reason it could not be read.

## Step 4: article text

Route B only (`reqNewsArticle`), and only for headlines the scorer marks
material. Route A has no body path. Not built.

## Step 5: scoring

IBKR's own `sentiment` field was 0.0 on every row and is ignored. Headlines
are scored by the existing scorer.

## Out of scope

- FYI alerts on the live account. News reads use the paper session.
- Any verdict rule. News stays a fact column; NEWS_SHOCK_GATES_V1 is the study
  for whether news should gate a verdict.

## Done when

- `get_news_with_sentiment` for a US name on a weekday shows IBKR headlines with source codes.
- Finnhub fills in only when IBKR fails, and says so.
- The market panel shows the Briefing.com column.
- Tests: the path guard refuses non-news paths; a 503 gives `ok=false` with a
  reason; de-duplication; the Gateway client is read-only (route B, when built).

## Route B as built (21 Dec 2026)

Measured on the paper Gateway, 21 Dec: eight providers (BRFG, BRFUPDN, DJ-N,
DJ-RTA, DJ-RTE, DJ-RTG, DJ-RTPRO, DJNL) and 50 headlines each for two names.
Reuters, Benzinga and The Fly are not on this route.

The Gateway and the Web API share the paper login and disconnect each other
(see docs/IBKR_SESSION_TOPOLOGY.md), and a Gateway on the live login takes the
paper session's prices away. So route B is not a live ticker. It is one read
before the US open (owner, 21 Dec: "we can harvest news before market opens"):

- `tradepro-news-ibkr-gateway` (Mac, launchd `com.tradepro.news-ibkr-gateway`,
  weekdays 12:30 UK time): refuses inside the US session window; asks the API
  for a timed pause; connects with read-only client id 19, retrying while the
  Gateway signs in; lists the providers (not hard-coded); reads each candidate
  name; hands the login back; pushes to `POST /api/ingest/ibkr-news`.
- Stored rows drop the `{A:...:L:en}` tag, non-English items, and repeated
  numbered parts of one story. Times are UTC.
- `GET /api/integrations/ibkr/news/{symbol}` tries the Web API, then the
  stored read (`route: "gateway"`, `readAtUtc`). A stored read older than 30
  hours, or a name never read, fails with both reasons.
- `read_news` adds Finnhub headlines later than the Gateway read and the note
  says so; if Finnhub fails the note says later news is unknown.

- The desk right rail shows how the last read ended and has a "Read now"
  button (owner, 21 Dec). The button leaves a request
  (`POST /api/integrations/ibkr/news-read/request`); the Mac polls for it every
  two minutes (`com.tradepro.news-ibkr-gateway-poll`), applies the same session
  check, and reports the outcome (`POST /api/ingest/ibkr-news-run`). A request
  not picked up in 20 minutes expires and the desk says so.

Catch-up (owner, 22 Dec: "a process that picks up the job in case it didn't run
due to power or something"): the two-minute poll also runs the read when today's
scheduled one has not succeeded by 12:45 local time. Inside the US session
window it waits without reporting and runs after the close. After a finished
attempt it waits 45 minutes, so a read that keeps failing is tried a few times
a day. Its outcome line ends "(catch-up for the missed scheduled read)". Only
one read runs at a time on the Mac (a lock), whichever of the three started it.
It cannot help while the Mac is off: it runs once the Mac is back on.

Gateway sign-in without a click (owner, 21 Dec: "install ibc with paper password
stored"): IBC 3.24.2 is installed on the Mac in `~/ibc` (not in this repo; the
paper login is in `~/ibc/config.ini`, mode 600). When no Gateway is running the
job starts it through IBC after the API has stood down, and closes it before
the login goes back. IBC is set to `TradingMode=paper`, API port 7500,
`ReadOnlyApi=yes` and `ExistingSessionDetectedAction=primaryoverride`: it takes
the login when it starts and yields when the API returns (seen 21 Dec: the API
re-authenticated and IBC clicked Cancel). A Gateway the owner started by hand
is used as it is and left running.

Limits: a Gateway version change needs `TWS_MAJOR_VRSN` updated in
`~/ibc/gatewaystartmacos.sh`. IBC renames the Gateway app to
"IB Gateway 10.54-1.app" so it is not started without IBC by accident. Article
text (step 4) is not built.

## MCP (22 Dec 2026)

`get_ibkr_headlines` reads the stored headlines for one name; `get_ibkr_news_read_status` reports the last Gateway read; `request_ibkr_news_read` leaves a read request for the Mac and is refused inside the US session window.

## Headline scores (23 Dec 2026): information only

A local model on the Mac scores stored headlines after the read (`tradepro-news-score`). Insider filings are dropped and repeats folded first. Scores are stored apart from headlines and shown by the MCP read tools; no verdict rule and no order path reads them until they have been tested against later price moves. Step 5 of this spec (ignore IBKR's own sentiment) is unchanged.

## Before the open and mid-session (23 Dec 2026)

Gateway reads on weekdays at 12:30 and 13:25 UK (before the open) and at 16:15, 17:30 and 19:15 UK (mid-session, a short API pause the owner allowed; see docs/IBKR_SESSION_TOPOLOGY.md for the windows it refuses). Scoring runs every 30 minutes at :05 and :35 and also scores Finnhub's headlines, which carry the hours between Gateway reads. A headline both feeds carry is scored once.

## Filters after the first read-through (23 Dec 2026)

From the owner's reader, on the stored headlines. Insider lines now also cover "Sells", "Buys", "Disposes" and the round-ups ("Substantial Insider Sales", "Insider Review For Week Ended ..."). A headline that only reports a price move ("X Climbs 8.4%", "X Inc. Stock Slides 5.8%, Underperforms Peers", the Dow point-move lines) is stored neutral with the theme `price move` and the model is not asked; a move with its cause is still scored. Another wording of one story published within 18 hours is folded (one is the cut-off start of the other, or four shared telling words making 60% of the shorter); two brokers' rating changes stay two items. On the 23 Dec store this folded 461 of 2,327 headlines; six versions of one drug-review story became two, because wire and newspaper wordings share too few words. Scoring now reaches back 45 days, not 7. The desk panel mirrors the same rules in `NameHeadlines.tsx`.
