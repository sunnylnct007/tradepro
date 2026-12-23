-- 088_ibkr_news_scores.sql
--
-- NEWS_IBKR_V1. Headline scores made on the Mac by a local model
-- (tradepro-news-score). INFORMATION ONLY (owner, 23 Dec 2026): shown beside
-- the headline, never read by a verdict rule or an order path until they have
-- been tested against later price moves. Kept apart from the headlines so
-- nothing that reads a headline picks a score up by accident.

CREATE TABLE IF NOT EXISTS ibkr_news_scores (
    symbol        TEXT        NOT NULL,
    article_id    TEXT        NOT NULL,
    about         TEXT,
    direction     TEXT,
    sentiment     DOUBLE PRECISION,
    material      BOOLEAN,
    themes        TEXT,
    model         TEXT        NOT NULL,
    prompt        TEXT        NOT NULL,
    scored_at_utc TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (symbol, article_id)
);
