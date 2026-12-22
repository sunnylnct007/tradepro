-- 086_ibkr_news_briefing.sql
--
-- NEWS_IBKR_V1. IBKR's briefing read answers 503 for stretches (22 Dec 2026:
-- failing at 14:09 UTC, the column unreadable on the desk and over MCP). The
-- last column IBKR did serve is kept here and served, with the time it was
-- read, while the live read fails. One row.

CREATE TABLE IF NOT EXISTS ibkr_news_briefing (
    label            TEXT        PRIMARY KEY,
    title            TEXT,
    body             TEXT        NOT NULL,
    provider         TEXT,
    source_code      TEXT,
    published_at_utc TIMESTAMPTZ,
    read_at_utc      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
