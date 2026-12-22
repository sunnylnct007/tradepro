-- SHADOW_BOOKS_V1_TRADE_LOG (strategies/SHADOW_BOOKS_V1_TRADE_LOG.md): one trade
-- log for every recorded strategy, labelled with EVALUATION_CONDITIONS_V2.
-- One row per trade. The entry and the labels never change once written; a
-- replay that disagrees is logged in strategy_trade_revision and the stored
-- row is kept. No order is placed from these rows.
CREATE TABLE IF NOT EXISTS strategy_trade (
    id                  BIGSERIAL PRIMARY KEY,
    -- identity
    book                TEXT        NOT NULL,
    rule_version        TEXT        NOT NULL,
    symbol              TEXT        NOT NULL,
    side                TEXT        NOT NULL CHECK (side IN ('long', 'short')),
    kind                TEXT,
    signal_date         DATE        NOT NULL,
    entry_at            TIMESTAMPTZ NOT NULL,
    git_sha             TEXT,
    -- result
    status              TEXT        NOT NULL CHECK (status IN ('open', 'closed', 'dropped')),
    entry               NUMERIC,
    exit                NUMERIC,
    exit_at             TIMESTAMPTZ,
    exit_why            TEXT,
    sessions            INTEGER,
    pct                 NUMERIC,
    excess_pct          NUMERIC,
    mark                NUMERIC,
    mark_date           DATE,
    -- labels (EVALUATION_CONDITIONS_V2); a missing input is 'unknown'
    conditions_version  TEXT        NOT NULL,
    market_trend        TEXT,
    volatility          TEXT,
    day_type            TEXT,
    sector_selloff      TEXT,
    spy_state           TEXT,
    spy_vol_third       TEXT,
    sector_trend        TEXT,
    atr_pct             NUMERIC,
    atr_third           TEXT,
    stock_trend         TEXT,
    earnings_near       TEXT,
    gate_date           DATE,
    gate_on             BOOLEAN,
    -- record
    forward             BOOLEAN     NOT NULL,
    missing_in_replay   BOOLEAN     NOT NULL DEFAULT FALSE,
    first_written_utc   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_utc         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (book, rule_version, symbol, entry_at)
);
CREATE INDEX IF NOT EXISTS ix_strategy_trade_book_signal ON strategy_trade (book, signal_date);

-- One line per disagreement between a later replay and the stored row.
CREATE TABLE IF NOT EXISTS strategy_trade_revision (
    id            BIGSERIAL PRIMARY KEY,
    trade_id      BIGINT      NOT NULL REFERENCES strategy_trade(id),
    field         TEXT        NOT NULL,
    stored_value  TEXT        NOT NULL,
    replay_value  TEXT        NOT NULL,
    seen_utc      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (trade_id, field, replay_value)
);
