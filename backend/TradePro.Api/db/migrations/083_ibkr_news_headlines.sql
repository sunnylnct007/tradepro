-- 083_ibkr_news_headlines.sql
--
-- NEWS_IBKR_V1 route B. The IBKR Web API does not serve per-name headlines on
-- the paper session (503 on four days, in and out of the US session). The
-- Gateway does. The Gateway runs on the Mac and shares the paper login with the
-- Web API, so it is read once before the open and the headlines are stored
-- here; the API serves them when the Web API read fails.
--
-- Two tables because "read and found nothing" must differ from "never read":
-- ibkr_news_reads has one row per name per read, even with zero headlines.

CREATE TABLE IF NOT EXISTS ibkr_news_headlines (
    symbol           TEXT        NOT NULL,
    article_id       TEXT        NOT NULL,
    provider_code    TEXT,
    provider         TEXT,
    headline         TEXT        NOT NULL,
    published_at_utc TIMESTAMPTZ,
    stored_at_utc    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (symbol, article_id)
);

CREATE INDEX IF NOT EXISTS ibkr_news_headlines_symbol_time
    ON ibkr_news_headlines (symbol, published_at_utc DESC);

CREATE TABLE IF NOT EXISTS ibkr_news_reads (
    symbol         TEXT PRIMARY KEY,
    read_at_utc    TIMESTAMPTZ NOT NULL,
    headline_count INT         NOT NULL,
    providers      TEXT
);

COMMENT ON TABLE ibkr_news_headlines IS
  'IBKR headlines read over the Gateway (read-only client) and pushed from the Mac. Served by /api/integrations/ibkr/news/{symbol} when the Web API read fails.';
COMMENT ON TABLE ibkr_news_reads IS
  'When each name was last read over the Gateway, including reads that found no headlines.';

-- One row: the last Gateway read's outcome, and a pending "read now" request
-- from the desk. The Mac polls for the request; it cannot be reached from AWS.
CREATE TABLE IF NOT EXISTS ibkr_news_read_status (
    label            TEXT PRIMARY KEY DEFAULT 'latest',
    requested_at_utc TIMESTAMPTZ,
    finished_at_utc  TIMESTAMPTZ,
    ok               BOOLEAN,
    detail           TEXT,
    names            INT,
    headlines        INT
);
