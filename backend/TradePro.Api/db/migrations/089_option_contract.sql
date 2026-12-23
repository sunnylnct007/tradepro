-- 089_option_contract.sql
--
-- LIVE_QUOTES_FAST_READ_V1, Part A (23 Dec 2026). The first live spread run
-- read 9 of 45 names: before any option price was asked for, each name cost
-- up to about 160 contract lookups (one secdef/info a strike), and IBKR
-- answered "Too Many Requests". The resolved contract IDs were held only in
-- the API's memory, so every deploy or restart emptied them.
--
-- option_contract holds each contract IBKR has resolved. The chain route
-- writes it on every read and reads it first, unless the caller asks IBKR
-- afresh (the nightly capture does, so each night confirms the table).
-- option_contract_unlisted holds the strikes IBKR answered "not listed" for,
-- so those are not asked again in the session either.
--
-- Order placement does not read these tables.

CREATE TABLE IF NOT EXISTS option_contract (
    symbol            TEXT        NOT NULL,
    expiry            DATE        NOT NULL,
    strike            NUMERIC     NOT NULL,
    "right"           TEXT        NOT NULL,
    trading_class     TEXT        NOT NULL DEFAULT '',
    conid             BIGINT      NOT NULL,
    multiplier        NUMERIC,
    underlying_conid  BIGINT      NOT NULL,
    month             TEXT        NOT NULL,
    resolved_at_utc   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_seen_at_utc  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (symbol, expiry, strike, "right", trading_class)
);
CREATE INDEX IF NOT EXISTS ix_option_contract_conid ON option_contract (conid);

CREATE TABLE IF NOT EXISTS option_contract_unlisted (
    symbol          TEXT        NOT NULL,
    month           TEXT        NOT NULL,
    strike          NUMERIC     NOT NULL,
    "right"         TEXT        NOT NULL,
    error           TEXT        NOT NULL,
    checked_at_utc  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (symbol, month, strike, "right")
);
