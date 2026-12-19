# EARLY_WARNING_V1 — which indicators would have warned us before news-driven sector downtrends

Version 1.0 · 19 Dec 2026 · Owner request.
Status: test only. Committed before any number is computed.
Revised the same day, before any number was computed: the "Overseas lead
(Asia)" alarm was added by the owner's revised handover.

## 0. Why

Some of the worst damage came from moves driven by news and politics that no
chart predicts: the AI/semis downtrend around the US election period in late
2026, the memory/storage crash in early November, and a single-name episode in
late 2026. We cannot predict the news. We can ask a narrower question: once
such a downtrend starts, which measurable indicator would have flagged it
earliest, with the fewest false alarms? That indicator then drives the
downtrend playbook (cut, collar, hedge, stop selling puts) instead of
judgement after the fact.

**Hindsight guard.** Choosing indicators by looking only at the episodes we
remember would flatter whichever one happened to fire. So every indicator is
graded on every qualifying downtrend in history, defined mechanically, and on
its false alarms in all other periods. The owner's named episodes are reported
as worked examples, not as the test.

## 1. Data

- Sector funds (XLK, SMH, XLC, XLY, XLF, XLI, XLV, XLE, XLP, XLU, XLB, XLRE)
  and SPY, QQQ — after the bar-store repair of mixed adjusted/raw rows (or
  Yahoo, as SECTOR_WASHOUT_V1 did; state which).
- Point-in-time S&P 500 members and bars (`rotation_pit_v1` cache) for
  breadth.
- VIX, VIX3M (term structure), HYG/IEF (credit), from the golden store or a
  labelled external source.
- News sentiment (`get_news_with_sentiment` store): May 2026 → only, reported
  for the 2026 episodes, not graded.
- Forward pricing: ES/NQ futures bars (IBKR serves futures history; there is
  no live CME data on the account, so use history or the cash-open proxy);
  CBOE VIX futures settlement history (free download) for the curve; DoltHub
  SPY/XLK option chains for skew (2019 →). State for each which source was
  used and where a proxy stood in.
- Period: 2008 → latest bar.

## 2. What counts as a downtrend (the events)

A sector downtrend event starts on day D0 when a sector fund closes ≥ 15%
below its 252-day high for the first time after having been within 5% of that
high in the prior 60 sessions. One event per fund per 120 sessions. The true
start T0 = the date of that 252-day high (the peak). Report the event list
with dates and depth.

The same definition is applied to a fixed list of single names (NVDA, MU,
SNDK, MRVL, AMD, STX, WDC, DELL, GOOGL, ORCL, CRDO, AVGO, TSM, SMCI) as a
separate, reported-only set.

Owner-named episodes, located by the definition above and reported as worked
examples:

- AI/semis around the late-2026 US election period (SMH, XLK, NVDA, AMD)
- Memory/storage, early Nov 2026 (MU, SNDK, STX, WDC)
- NVDA's late-2026 episode
- For calibration: Q4 2018, Feb–Mar 2020, 2022, and the Jan 2025 AI selloff

## 3. Candidate indicators (fixed list; each is a yes/no alarm on a day)

| Group | Alarm |
|---|---|
| Trend | fund close < 50-day; 20-day crosses below 50-day; close < 200-day |
| Breadth | share of sector members above their 50-day falls below 50%; falls 20 points in 10 sessions |
| Relative strength | fund's 20-day return vs SPY ≤ −5 points |
| Leadership | ≥ 3 of the sector's 5 largest members close below their 50-day |
| Volume | ≥ 4 "distribution days" (down ≥ 0.2% on higher volume than the day before) in 15 sessions on the fund |
| Volatility | VIX ≥ 20 and VIX > VIX3M (inverted term structure); fund's 10-day realised vol ≥ 1.5× its 60-day |
| Credit | HYG/IEF ratio 20-day change ≤ −2% |
| Correlation | average 20-day pairwise correlation among sector members up ≥ 0.15 in 20 sessions (everything moving together) |
| Momentum | fund RSI(14) < 40 after being > 60 within 20 sessions |
| Forward pricing — futures | NQ (or ES) overnight move ≤ −1% on ≥ 2 of the last 5 sessions (overnight = 16:00 → 09:30 ET; from futures bars if held, else QQQ/SPY open vs prior close as the proxy, labelled) |
| Forward pricing — VIX futures curve | front-month VIX future above the second month (backwardation) on 2 consecutive closes (CBOE settlement history; if not held, VIX > VIX3M as the proxy, labelled) |
| Forward pricing — option skew | SPY (and XLK where quotes exist) 25-delta put IV minus at-the-money IV rises ≥ 3 vol points in 10 sessions (DoltHub chains, 2019 → only: graded on that window, reported separately) |
| Overseas lead (Asia) | for SMH/memory names: SK Hynix and Samsung (KRX) both down ≥ 3% on ≥ 2 of the last 5 sessions, or the KRX/TWSE/TSE semis basket (ASIA_LEAD_V1) 5-day return ≤ −6%, while SMH is still within 5% of its high |
| Forward pricing — sector implied vol | sector fund 30-day implied vol (or, where no chain, its options-implied proxy) jumps ≥ 30% relative in 10 sessions while the fund is still within 5% of its high (the options market pricing risk before price moves) |
| Combination (pre-named) | trend (close < 50-day) and breadth (< 50% above 50-day) and relative strength (≤ −5 vs SPY), same day |

No other indicators may be added after results are seen.

## 4. Measures, per indicator

- **Lead time:** sessions from T0 (peak) to the first alarm, and how far the
  fund had already fallen at the alarm (% from peak). Smaller fall = earlier
  warning.
- **Saved:** fall from alarm to the event's eventual low (what acting on the
  alarm would have avoided).
- **Hit rate:** share of events where the alarm fired before the fund was 10%
  off its peak.
- **False alarms:** alarms that were not followed by a ≥ 10% further fall
  within 60 sessions, per year.
- **Cost of acting:** if the alarm meant "exit the fund, re-enter on a close
  back above the 50-day", the return given up versus holding, over all history
  (whipsaw cost).

## 5. Grading (fixed now)

| # | Test | Pass |
|---|---|---|
| E1 | Median fall at alarm across all events | ≤ 8% from peak |
| E2 | Hit rate (fired before −10%) | ≥ 70% of events |
| E3 | Saved vs cost | average "saved" per event × events per year > whipsaw cost per year |
| E4 | False alarms | ≤ 3 per fund per year |
| E5 | Holds in both halves (2008–2016, 2017 → latest) | E1–E4 in each |

An indicator that passes becomes the downtrend trigger for the owner's
playbook. If none passes, report the best trade-off (lead time vs false
alarms) as a frontier chart and leave the trigger as judgement.

## 6. Reported, not graded

- Per owner-named episode: which alarms fired, on which date, at what fall
  from the peak, and what the news feed said in the week before (2026 only).
- Single-name events: same table; for names, whether the sector alarm fired
  before the stock fell 10% (does the sector warn about the stock?).
- Overlap: how often the best alarm fired while the book held ≥ 40% of its
  daily risk in that sector (from `book_risk` history where available).

## 7. Outputs

`backtests/early_warning_v1_events.json`,
`backtests/early_warning_v1_result.json`,
`strategies/EARLY_WARNING_V1_RESULT.md` (house format).

## 8. Owner decision after the run

A passing indicator is wired into the daily brief and `book_risk` as
"downtrend alarm: <sector>", with the playbook action attached (no new short
puts in that sector; collar or trim the largest holding; add the index hedge
on the next green day). It proposes; it never places orders.

## 9. Implementation notes (fixed by the building agent before any number was computed, 19 Dec 2026)

Where the spec leaves a choice open it is closed here, once, and not revisited
after results.

**Sources, as §1 asks to be stated**

1. Fund, SPY, QQQ, HYG and IEF bars: Yahoo, unadjusted OHLC and volume with
   splits applied (as SECTOR_WASHOUT_V1). The production bar store was checked
   on 19 Dec 2026 and matches Yahoo on all twelve funds from mid-2024, but it
   does not reach 2008 for every fund, so one source is used throughout.
2. Members and breadth: the `rotation_pit_v1` point-in-time cache (closes
   split-adjusted, not dividend-adjusted; ends 2 Dec 2026). "Latest bar" for
   every fund-level measure is therefore 2 Dec 2026.
3. VIX and VIX3M: Yahoo (`^VIX`, `^VIX3M`; VIX3M starts 17 Jul 2006).
4. Futures overnight move: **proxy, labelled.** IBKR does not serve expired
   contracts and a continuous daily bar has no 16:00 → 09:30 leg, so the
   alarm uses QQQ open ÷ prior QQQ close − 1 (the spec's stated proxy).
5. VIX futures curve: **real** — CBOE's daily settlements, monthly contracts,
   26 Mar 2007 on (`tradepro_strategies/vix_futures.py`). Front month = the
   nearest contract not yet expired; backwardation = front settle > second.
6. Option skew: DoltHub chains for SPY and XLK, 2019 → 11 Dec 2026, which
   hold a snapshot on Mondays, Wednesdays and Fridays only. Skew on a
   snapshot day = implied vol of the put nearest −0.25 delta minus that of the
   put nearest −0.50 delta, on the expiry nearest 30 days (14–60 days
   allowed). "Rises ≥ 3 vol points in 10 sessions" compares a snapshot with
   the latest snapshot at least 10 sessions earlier; the alarm holds its value
   between snapshots.
7. Sector implied vol: the same chains; 30-day implied vol = the −0.50-delta
   put's implied vol on the expiry nearest 30 days. Held for XLK and for
   whichever other sector funds the DoltHub download (started 19 Dec 2026)
   has completed when the study runs; the funds covered are listed in the
   result. SMH has no chain in the source and no proxy is invented for it:
   this alarm is not evaluated for SMH. Graded on 2019 → only, reported
   separately, as §3 says for skew.
8. Overseas lead: the Asian semis file (Yahoo, labelled;
   `tradepro_strategies/overseas_bars.py`). A Seoul/Taipei/Tokyo session dated
   D closed before the US open of D, so it is known at the US close of D. The
   alarm applies to SMH events only.

**Events**

9. 252-day high = the highest close of the last 252 sessions including today.
   D0 = first close ≤ 0.85 × that high, provided some close in the prior 60
   sessions was ≥ 0.95 × the 252-day high as it stood on that earlier day.
   After a D0 the fund cannot start another event for 120 sessions. T0 = the
   date of the 252-day high that D0 is measured from (latest date if tied).
10. The event's eventual low = the lowest close from D0 to 120 sessions after
    D0 (the same 120 sessions in which no new event may start).
11. Single names: the fixed list, same definition, on Yahoo closes adjusted
    for splits only; names without 252 sessions of history are skipped and
    named.

**Alarms**

12. An alarm is a yes/no state per fund per day, known at that day's close.
    Market-wide alarms (VIX, credit, futures, VIX curve, SPY skew) take the
    same value for every fund.
13. "First alarm" for an event = the first session after T0 on which the alarm
    is on. If the alarm never comes on between T0 and the eventual low, the
    event counts as a miss for E2 and the fall at alarm is taken as the fall
    at the eventual low for E1 (a late or absent warning is scored as the full
    fall, not dropped).
14. An alarm **instance** (for false alarms and for the cost of acting) = a
    session on which the alarm is on after being off for each of the 10
    sessions before. An instance is false when the fund's lowest close in the
    next 60 sessions is above 0.90 × its close on the instance day. False
    alarms per fund per year = false instances ÷ fund-years with the alarm
    computable.
15. Breadth uses the fund's point-in-time S&P members (GICS sector map; SMH =
    the 19-name list of SECTOR_WASHOUT_V1); at least 5 priced members are
    required, else the alarm is off. "Falls 20 points in 10 sessions" is the
    share above the 50-day today minus the share 10 sessions ago ≤ −20.
16. The sector's "5 largest members" = the five with the largest 60-session
    median dollar volume that day (the cache holds no market value).
17. Distribution day = close down ≥ 0.2% on volume above the previous
    session's. RSI(14) is Wilder's. Realised vol = standard deviation of daily
    close-to-close returns. Pairwise correlation = mean off-diagonal 20-day
    return correlation among the fund's priced members (at most the 30 with
    the largest dollar volume, for run time), today minus 20 sessions ago.
18. The overseas alarm's "SMH within 5% of its high" uses the 252-day high.
    The sector-implied-vol alarm uses the same test on its own fund.

**Measures and gates**

19. Fall at alarm = 1 − close on the alarm day ÷ close at T0. Saved = 1 −
    eventual low ÷ close on the alarm day (0 when the alarm came at or after
    the low).
20. Cost of acting, per fund over its whole history: hold the fund; on an
    alarm instance sell at that close; buy back at the first later close above
    the 50-day average. Whipsaw cost per year = the annualised return of
    holding minus the annualised return of that rule, averaged over funds (it
    can be negative, meaning the rule beat holding; then E3 passes on that
    side). 0.05% a side.
21. E3 compares, per fund-year, (mean saved per event × events per fund-year)
    with the whipsaw cost per year, both in percent of the fund's price.
22. E1–E4 are computed over all sector-fund events pooled; E5 repeats them for
    events with T0 in 2008–2016 and in 2017 → latest. An alarm with fewer than
    5 events in a half cannot pass E5.
23. If none passes, the frontier is reported as a table (median fall at alarm
    against false alarms per fund per year), not a picture.
24. §6's overlap with `book_risk` history: `book_risk` was first published in
    December 2026, so there is no history to overlap with; stated, not
    computed.
