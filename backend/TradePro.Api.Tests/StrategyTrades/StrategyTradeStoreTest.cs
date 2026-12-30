using Dapper;
using TradePro.Api.Endpoints;
using TradePro.Api.Tests.Infrastructure;
using Xunit;

namespace TradePro.Api.Tests.StrategyTrades;

/// <summary>
/// SHADOW_BOOKS_V1_TRADE_LOG on a real Postgres: a re-run adds nothing (test 5),
/// history is fixed and a disagreeing replay writes one revision row (test 4),
/// an open trade follows the replay until it closes, and a trade that vanishes
/// from a later replay is kept and flagged.
/// </summary>
[Collection("postgres")]
public sealed class StrategyTradeStoreTest
{
    private readonly PostgresFixture _fx;

    public StrategyTradeStoreTest(PostgresFixture fx)
    {
        _fx = fx;
        using var conn = _fx.Db.OpenConnection();
        conn.Execute("DELETE FROM strategy_trade_revision; DELETE FROM strategy_trade;");
    }

    private static string Row(string symbol, string status, string entry = "100.00", string tail = "",
                              string stockTrend = "above") =>
        "{\"book\":\"swing\",\"rule_version\":\"SHADOW_BOOKS_V1\",\"symbol\":\"" + symbol + "\",\"side\":\"long\","
        + "\"kind\":\"sector_stock\",\"signal_date\":\"2026-12-22\",\"entry_at\":\"2026-12-23T00:00:00Z\","
        + "\"git_sha\":\"abc1234\",\"status\":\"" + status + "\",\"entry\":" + entry + ","
        + "\"conditions_version\":\"EVALUATION_CONDITIONS_V2\",\"market_trend\":\"down\",\"volatility\":\"normal\","
        + "\"day_type\":\"Flat\",\"sector_selloff\":\"no\",\"spy_state\":\"range\",\"spy_vol_third\":\"medium\","
        + "\"sector_trend\":\"below\",\"atr_pct\":2.31,\"atr_third\":\"low\",\"stock_trend\":\"" + stockTrend + "\","
        + "\"earnings_near\":\"none\",\"forward\":true" + tail + "}";

    private const string Open = ",\"pct\":1.2,\"mark\":101.3,\"mark_date\":\"2026-12-24\"";
    private const string Closed = ",\"pct\":2.9,\"exit\":103.0,\"exit_at\":\"2026-12-30T00:00:00Z\",\"exit_why\":\"target\",\"sessions\":4";

    private Task<StrategyTradeEndpoints.Stored> Store(params string[] rows) =>
        StrategyTradeEndpoints.StoreAsync(_fx.Db, "swing", "SHADOW_BOOKS_V1", "[" + string.Join(",", rows) + "]");

    [Fact]
    public async Task Running_twice_adds_no_rows()
    {
        var a = await Store(Row("AAA", "open", tail: Open), Row("BBB", "closed", tail: Closed));
        var b = await Store(Row("AAA", "open", tail: Open), Row("BBB", "closed", tail: Closed));
        Assert.Equal((2, 0, 0, 0), (a.Inserted, a.Updated, a.Revisions, a.Missing));
        Assert.Equal((0, 0, 0, 0), (b.Inserted, b.Updated, b.Revisions, b.Missing));
    }

    [Fact]
    public async Task A_replay_that_disagrees_keeps_the_stored_entry_and_labels_and_writes_one_revision_row()
    {
        await Store(Row("AAA", "open", tail: Open));
        // a repaired bar: the replay now enters at 98.50 and reads a different label
        var changed = Row("AAA", "open", entry: "98.50", tail: Open, stockTrend: "below");
        var first = await Store(changed);
        var again = await Store(changed);
        Assert.Equal(2, first.Revisions);              // entry and stock_trend, one line each
        Assert.Equal(0, again.Revisions);              // the same disagreement is not logged twice

        using var conn = _fx.Db.OpenConnection();
        var t = conn.QuerySingle("SELECT entry, stock_trend FROM strategy_trade WHERE symbol = 'AAA';");
        Assert.Equal(100.00m, (decimal)t.entry);
        Assert.Equal("above", (string)t.stock_trend);
        var rev = conn.Query("SELECT field, stored_value, replay_value FROM strategy_trade_revision ORDER BY field;").ToList();
        Assert.Equal(new[] { "entry", "stock_trend" }, rev.Select(r => (string)r.field).ToArray());
        Assert.Equal("below", (string)rev[1].replay_value);
    }

    [Fact]
    public async Task An_open_trade_follows_the_replay_until_it_closes_and_is_then_fixed()
    {
        await Store(Row("AAA", "open", tail: Open));
        var closing = await Store(Row("AAA", "closed", tail: Closed));
        Assert.Equal((0, 1, 0), (closing.Inserted, closing.Updated, closing.Revisions));

        // a later replay books a different exit: the closed result stays, the difference is logged
        var later = await Store(Row("AAA", "closed", tail: Closed.Replace("103.0", "104.5").Replace("2.9", "4.4")));
        Assert.Equal(0, later.Updated);
        Assert.Equal(2, later.Revisions);              // exit and pct
        using var conn = _fx.Db.OpenConnection();
        var t = conn.QuerySingle("SELECT status, exit, pct FROM strategy_trade WHERE symbol = 'AAA';");
        Assert.Equal(("closed", 103.0m, 2.9m), ((string)t.status, (decimal)t.exit, (decimal)t.pct));
    }

    [Fact]
    public async Task A_trade_that_vanishes_from_a_later_replay_is_kept_and_flagged_and_other_books_are_untouched()
    {
        await Store(Row("AAA", "open", tail: Open), Row("BBB", "closed", tail: Closed));
        await StrategyTradeEndpoints.StoreAsync(_fx.Db, "pullback", "SHADOW_BOOKS_V1",
            "[" + Row("CCC", "open", tail: Open).Replace("\"book\":\"swing\"", "\"book\":\"pullback\"") + "]");

        var next = await Store(Row("BBB", "closed", tail: Closed));
        Assert.Equal(1, next.Missing);
        using var conn = _fx.Db.OpenConnection();
        var rows = conn.Query("SELECT book, symbol, missing_in_replay FROM strategy_trade ORDER BY symbol;").ToList();
        Assert.Equal(3, rows.Count);
        Assert.Equal(new[] { true, false, false }, rows.Select(r => (bool)r.missing_in_replay).ToArray());

        var back = await Store(Row("AAA", "open", tail: Open), Row("BBB", "closed", tail: Closed));
        Assert.Equal(0, back.Missing);
        Assert.False(conn.QuerySingle<bool>("SELECT missing_in_replay FROM strategy_trade WHERE symbol = 'AAA';"));
    }

    [Fact]
    public async Task A_gate_is_filled_once_into_a_stored_row_and_is_frozen_after_that()
    {
        const string on = ",\"gate_date\":\"2026-12-21\",\"gate_on\":true";
        const string off = ",\"gate_date\":\"2026-12-21\",\"gate_on\":false";
        await Store(Row("AAA", "closed", tail: Closed));                       // stored before the gate existed
        var fill = await Store(Row("AAA", "closed", tail: Closed + on));
        using var conn = _fx.Db.OpenConnection();
        Assert.Equal(0, fill.Revisions);                                       // a first value is not a disagreement
        Assert.True(conn.ExecuteScalar<bool>("SELECT gate_on FROM strategy_trade WHERE symbol = 'AAA';"));
        var later = await Store(Row("AAA", "closed", tail: Closed + off));
        Assert.Equal(1, later.Revisions);                                      // a different gate later is logged
        Assert.True(conn.ExecuteScalar<bool>("SELECT gate_on FROM strategy_trade WHERE symbol = 'AAA';"));   // and not applied
    }
}
