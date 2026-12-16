# TECHNICAL_SCAN_V1 — pre-registered gates (16 Dec 2026, before any result)

Owner request, 16 Dec: more analysis on the technicals of stocks, to find
short-term trades. Earlier technical ideas were tested one at a time and
failed (register: swing_rule_tests_v1, entry_edge_v1, sr_levels_v1,
orb_vwap_sector_v1 and others). This is one scan of many common setups at
short holding periods, with the choice and the grading on different years.
Harness: `backtests/studies/technical_scan_v1.py`. Test only.

## Data

- S&P 500 members as they stood on each date (the `rotation_pit_v1`
  research cache, daily open, close, adjusted close and volume; no highs or
  lows). Removed companies are included where a price history exists;
  23% of members had none in 2016 and more before that.
- Prices adjusted for splits and dividends. A one-day move above 40% that
  reverses to within 10% the next day is treated as a bad print and the name
  is skipped for the surrounding 10 sessions.
- Signal on the close of day T (member that day, close above $5, 252 prior
  sessions). Entry at the next open. Exit at the close of the 2nd, 5th or
  10th session, the entry session counting as the 1st. A name whose history
  ends inside a trade exits at its last close.
- A signal is the first day its condition becomes true.
- Cost: 0.10% of price for the round trip. Borrow cost on shorts is not
  included and would make them worse.

## The 33 setups

1–4 RSI(2) under 5 or over 95, each above and below the stock's 200-day
average. 5–6 RSI(14) under 30, over 70. 7–8 close below the lower or above
the upper 20-day Bollinger band. 9–10 highest or lowest close of 20
sessions. 11–12 of 252 sessions. 13 252-session high on twice the 20-day
average volume. 14–15 50-day average crossing above or below the 200-day.
16–17 MACD (12, 26, 9) crossing above or below its signal. 18–19 gap up of
3% that closes above, or below, its open. 20–21 gap down of 3% that closes
above, or below, its open. 22 three down closes totalling −5% or worse while
above the 200-day. 23–24 a day of +5% or more, or −5% or worse, on twice
average volume. 25–26 Bollinger width at its 126-session low within the last
5 sessions, then a 20-session high or low close. 27 close back to the 20-day
average while 20-day > 50-day > 200-day. 28–29 cross above, below the 50-day.
30–31 cross above, below the 200-day. 32–33 five-session return 8 points or
more behind, ahead of SPY.

Each is read at 3 holding periods and in 3 market states (all days; SPY
above its 200-day average; SPY below): 297 cells. Direction (buy or short)
is whichever the search years favour.

## Measure

- Excess: the trade's return less the equal-weight average of all members
  over the same entry and exit. This is what the setup adds.
- t: delete-one-month jackknife.

## Search (entries 2008–2017)

A cell is a candidate if it has at least 300 trades, absolute excess above
0.30% (after the 0.10% cost), absolute t of at least 3, and the same sign in
2008–2012 and 2013–2017. One cell per setup (the highest absolute t). The
five highest go forward. With 297 cells, t of 2 would appear about 14 times
by luck; t of 3 less than once.

## Grading (entries 2018 to November 2026), once

A candidate passes only if all hold, in the direction chosen in the search:

- T1: mean excess after cost of at least +0.30% a trade.
- T2: t of at least 2.33 (one-sided 5% shared over five candidates).
- T3: excess above zero in both 2018–2021 and 2022–2026.
- T4: usable on its own. Buy: mean return after cost beats SPY over the same
  dates. Short: mean raw return of the short after cost is above zero.
- T5: no single year gives more than 40% of the total excess.

If no cell becomes a candidate, the result is that no setup qualified. The
grading years are not searched again for replacements.

## Reported, not graded

Every cell in both periods; how many of the search's strongest 20 kept
their sign; win rate, average and worst trade of each candidate; a placebo
in which each setup's trades are moved to random members on the same days.

## Limits known in advance

- Large US companies only, daily closes, fixed holding periods, no stops.
- Missing removed companies flatter buying weak stocks, in the early years
  most. The grading years are the cleaner ones.
- Earlier studies here used 2016–2026 for a few of these ideas (pullback
  buying, shorting rallies), so those years are not wholly unseen.
- A pass earns a paper forward test, not real money.
