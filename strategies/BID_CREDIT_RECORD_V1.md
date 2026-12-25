# BID_CREDIT_RECORD_V1 — a paper record (registered 25 Dec 2026, before the first row)

Owner, 25 Dec 2026: "Leave the live rule unchanged until 29 January, and
keep the bid-price version first on the review list. From Monday, record
on paper every spread that passes at the bid credit, with its
similar-movers result."

Why: `PRICE_RULE_ON_REAL_CHAINS_V1_RESULT.md`. On old end-of-day quotes the
price rule judged on the bid/ask credit kept 350 trades at +8.52% of width.
That cut had no verdict. This record collects the same thing going forward,
on quotes TradePro reads itself.

**A record only. No orders, paper or live. It changes no row, no check and
no ranking on the trade list, which stays frozen until 29 Jan 2027.**

## What is recorded

At every trade list build (the live runs in the US session and the nightly
build), for every name and both sides, every pair the build judges
(14 to 60 days, short strike 3% to 25% from the price, earnings check
passed) that passes **every part of the price rule in force when the
credit is the bid/ask credit** (sell the bid, buy the ask):

- credit at least 1.5 times the average past loss, full record and each half,
- at least 10% of width and at least $1,
- maximum loss within the rule's limit.

The numbers are read from the rule in force (`spread_rule`), not typed here.

Each row keeps: date, name, side, expiry, both strikes, the bid/ask credit,
the midpoint credit, the credit the price rule needs, the share price, the
quote time, whether the quotes were read in the session or are stored
closing quotes, and the **similar-movers result**: the average loss, rows
and months behind it, the credit it needs, and whether the bid/ask credit
and the midpoint credit clear it. Not enough similar-mover history is
recorded as that, never as a pass.

The first session recorded is Monday 28 Dec 2026.

One row per date, pair and kind of quote. A later run on the same date
replaces the row. The same pair passing on another date is another row.

## How it is settled

Held to expiry: the bid/ask credit less what the spread is worth at the
expiry close. The same figure at the midpoint credit is kept beside it. No
early exit and no daily value in this version.

## Where

- Settings `bid_credit_record`: the rows and a summary (stored, settled,
  wins, sums, average % of width), all together and split by the
  similar-movers result at the bid/ask credit.
- The `trade_list` tool: `bid_credit_passes` (this build's pairs) and
  `bid_credit_record` (the summary).
- Code: `trade_list.bid_credit_passes`, `bid_record_rows`,
  `merge_bid_record`, `bid_record_summary`; stored by
  `cli/trade_list.store_bid_record`.

## Limits

- Rows overlap: the same pair can pass on many days and several pairs of
  one name pass together. The count of rows is not a count of independent
  trades. The review must group by name and expiry.
- The record holds 6,000 rows. If it fills, settled rows are dropped first
  and the number dropped is stored and shown.
- Nightly rows use stored closing quotes, which are wider than session
  quotes. They are labelled.
- No judgement before the 29 Jan 2027 review, and none on fewer than 100
  settled rows over fewer than 12 expiry dates.
