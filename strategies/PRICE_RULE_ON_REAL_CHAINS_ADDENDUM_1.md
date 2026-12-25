# PRICE_RULE_ON_REAL_CHAINS_V1 — addendum 1 (25 Dec 2026, registered before it was run)

Asked by the owner's assistant after the first result was read
(`PRICE_RULE_ON_REAL_CHAINS_V1_RESULT.md`: FAIL at the bid/ask). Two more
cuts of the same kept trades. **The verdict does not change.** These cuts
were chosen after a result was seen, so they carry no verdict of their own
and are evidence for the 29 Jan 2027 review only. The rule is not changed.

## 1. A check on the quote

A put spread's price as a share of its width should lie between the two
legs' deltas (the long put's and the short put's, as positive numbers). A
trade is left out when its midpoint credit, as a share of width, is

- more than 5 points above the short leg's delta, or
- more than 5 points below the long leg's delta.

A trade whose long leg has no delta in the source cannot be checked. It is
left out and counted.

## 2. Two bands of the price rule

The kept trades (all four parts of the rule, as registered) that pass the
quote check, split by the midpoint credit over the average past loss. The
past loss is the largest of the full record and its two halves, as the
rule uses it.

- **1.5 to 2 times** (2 not included).
- **2 times or more.** A past loss of zero counts here; how many is stated.

## Reported for each band and for the two together

At the bid/ask, halfway and at the midpoint: number of trades, win rate,
average result, monthly-block t, each half (split 11 Feb 2023), the worst
calendar month and each year. Whether each line meets the original pass
mark is stated as a fact, not as a verdict. Also: how many trades the
quote check removed, on which side, and their result.
