# PUT_SPREADS_ONE_ACCOUNT_V1 — addendum 1: the live maximum-loss limit

25 Dec 2026. Asked for by the owner: "This is the final version: no further
variations, whatever it shows." Written before the script produces a
number. Report only, no rule change.

Everything is as in `PUT_SPREADS_ONE_ACCOUNT_GATES_V1.md` (the 350 trades,
one new spread a day, one open a sector, the ranking, held to expiry,
profit booked the day a spread ends) with **a limit of 5 open**, and:

- **Maximum loss of one contract** = (width less the bid/ask credit) × 100.
- **Line A, the live limit:** a spread whose maximum loss is above $1,500 is
  skipped and the next qualifying spread that day takes its place. One
  contract each.
- **Line B, every trade scaled:** no spread is skipped; each trade's result
  is scaled so that its maximum loss is $1,500 (a fraction or a multiple of
  a contract). The account takes the same trades as the limit-5 account of
  the first run.
- **Line C:** line A's trades, scaled the same way. Reported because "every
  trade scaled" can be read either way; B is the reading taken.

For each line: trades taken, total profit, win rate, worst fall from a
peak, worst month, each year, and t. **t** uses one observation a calendar
month of entry (the mean dollars a trade that month), as in the parent
studies. The count of the 350 above $1,500 is reported.

Closing at half the credit is not repeated: the first run showed these
quotes cannot test it.
