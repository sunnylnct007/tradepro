-- 087_paper_spread_book_iv_source.sql
--
-- PAPER_SPREAD_BOOK_V1, fault of 22 Dec 2026: the first run read IBKR's 30-day
-- implied volatility once per name, got nothing on all 52 rows, and filed every
-- row as UNRANKED. The row now carries the reading its rank was taken from and
-- where it came from (the live snapshot, or the latest stored daily reading),
-- and a row ranked after the fact says when. An entry's quotes, strikes and
-- credits are still never edited.

ALTER TABLE paper_spread_book ADD COLUMN IF NOT EXISTS iv_now          NUMERIC;
ALTER TABLE paper_spread_book ADD COLUMN IF NOT EXISTS iv_source       TEXT;
ALTER TABLE paper_spread_book ADD COLUMN IF NOT EXISTS ranked_late_utc TIMESTAMPTZ;
