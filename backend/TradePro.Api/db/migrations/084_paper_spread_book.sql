-- 084_paper_spread_book.sql
--
-- PAPER_SPREAD_BOOK_V1 (strategies/PAPER_SPREAD_BOOK_V1.md, registered 22 Dec
-- 2026): a forward record of put spreads at in-session IBKR quotes, marked once
-- a day. No orders. Three tables: the entry (never edited after it is
-- written), one mark per spread per session, one exit per spread, exit rule and
-- fill. Kept apart from the owner's own trades (settings-kv
-- income_put_spreads_manual_trades) and from options_paper_position (050).

CREATE TABLE IF NOT EXISTS paper_spread_book (
    id               BIGSERIAL PRIMARY KEY,
    book_version     TEXT        NOT NULL,
    arm              TEXT        NOT NULL,          -- RULE | CONTROL | UNRANKED
    also_control     BOOLEAN     NOT NULL DEFAULT FALSE,
    signal           BOOLEAN     NOT NULL DEFAULT FALSE,
    symbol           TEXT        NOT NULL,
    kind             TEXT        NOT NULL,          -- single | etf
    entry_at_utc     TIMESTAMPTZ NOT NULL,
    expiry           DATE        NOT NULL,
    dte              INT         NOT NULL,
    short_strike     NUMERIC     NOT NULL,
    long_strike      NUMERIC     NOT NULL,
    width            NUMERIC     NOT NULL,
    spot             NUMERIC     NOT NULL,
    short_delta      NUMERIC,
    short_iv         NUMERIC,
    short_bid        NUMERIC     NOT NULL,
    short_ask        NUMERIC     NOT NULL,
    long_bid         NUMERIC     NOT NULL,
    long_ask         NUMERIC     NOT NULL,
    credit_mid       NUMERIC     NOT NULL,
    credit_q25       NUMERIC     NOT NULL,
    credit_natural   NUMERIC     NOT NULL,
    iv_rank          NUMERIC,
    iv_rank_readings INT,
    iv_low_1y        NUMERIC,
    iv_high_1y       NUMERIC,
    hv30             NUMERIC,
    next_earnings    DATE,
    earnings_basis   TEXT,
    trend_label      TEXT,
    spy_above_200d   BOOLEAN,
    sector           TEXT,
    git_sha          TEXT,
    UNIQUE (book_version, symbol, expiry, arm)
);

CREATE TABLE IF NOT EXISTS paper_spread_mark (
    spread_id    BIGINT  NOT NULL REFERENCES paper_spread_book (id),
    session      DATE    NOT NULL,
    status       TEXT    NOT NULL,                  -- ok | mark_missing
    reason       TEXT,
    short_bid    NUMERIC,
    short_ask    NUMERIC,
    long_bid     NUMERIC,
    long_ask     NUMERIC,
    spot         NUMERIC,
    cost_mid     NUMERIC,
    cost_q25     NUMERIC,
    cost_natural NUMERIC,
    marked_at_utc TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (spread_id, session)
);

CREATE TABLE IF NOT EXISTS paper_spread_exit (
    spread_id          BIGINT  NOT NULL REFERENCES paper_spread_book (id),
    exit               TEXT    NOT NULL,            -- X1 | X2 | X3
    fill               TEXT    NOT NULL,            -- mid | q25 | natural
    closed_session     DATE    NOT NULL,
    reason             TEXT    NOT NULL,
    pnl_share_of_width NUMERIC NOT NULL,
    PRIMARY KEY (spread_id, exit, fill)
);

COMMENT ON TABLE paper_spread_book IS
  'PAPER_SPREAD_BOOK_V1: put spreads recorded at in-session IBKR quotes. No orders. A row is never edited after it is written.';
COMMENT ON TABLE paper_spread_mark IS
  'One mark per spread per US session. mark_missing is counted, never estimated.';
COMMENT ON TABLE paper_spread_exit IS
  'One row per spread, exit rule and fill, written when that exit closes or the spread expires.';
