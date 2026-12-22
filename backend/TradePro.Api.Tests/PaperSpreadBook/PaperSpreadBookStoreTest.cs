using System.Text.Json;
using Dapper;
using TradePro.Api.Endpoints;
using TradePro.Api.Tests.Infrastructure;
using Xunit;

namespace TradePro.Api.Tests.PaperSpreadBook;

/// <summary>
/// PAPER_SPREAD_BOOK_V1 on a real Postgres: the migration applies, a run
/// repeated in one session adds nothing (acceptance test 9), and an entry is
/// never edited after it is written.
/// </summary>
[Collection("postgres")]
public sealed class PaperSpreadBookStoreTest
{
    private readonly PostgresFixture _fx;

    public PaperSpreadBookStoreTest(PostgresFixture fx)
    {
        _fx = fx;
        using var conn = _fx.Db.OpenConnection();
        conn.Execute("DELETE FROM paper_spread_exit; DELETE FROM paper_spread_mark; DELETE FROM paper_spread_book;");
    }

    private static JsonElement J(string s) => JsonDocument.Parse(s).RootElement.Clone();

    private const string Entry = """
        {"book_version":"PAPER_SPREAD_BOOK_V1","arm":"RULE","also_control":false,"signal":true,
         "symbol":"AAA","kind":"single","entry_at_utc":"2026-12-23T19:45:00Z","expiry":"2027-01-29","dte":37,
         "short_strike":100,"long_strike":95,"width":5,"spot":108.2,"short_delta":-0.25,"short_iv":0.41,
         "short_bid":1.40,"short_ask":1.60,"long_bid":0.60,"long_ask":0.80,
         "credit_mid":0.80,"credit_q25":0.75,"credit_natural":0.60,
         "iv_rank":61.5,"iv_rank_readings":240,"iv_low_1y":0.22,"iv_high_1y":0.55,"hv30":0.33,
         "next_earnings":"2027-02-10","earnings_basis":"scheduled (earnings store)",
         "trend_label":"up","spy_above_200d":false,"sector":"Information Technology","git_sha":"abc1234"}
        """;

    [Fact]
    public async Task A_second_run_in_one_session_adds_nothing_and_changes_nothing()
    {
        var first = await PaperSpreadBookEndpoints.StoreAsync(_fx.Db, J("{\"entries\":[" + Entry + "]}"));
        Assert.Single(first.Entered);
        long id = (long)first.Entered[0].id;

        // the same spread again, with a different credit: the stored entry must not move
        var again = await PaperSpreadBookEndpoints.StoreAsync(
            _fx.Db, J("{\"entries\":[" + Entry.Replace("\"credit_mid\":0.80", "\"credit_mid\":9.99") + "]}"));
        Assert.Empty(again.Entered);

        var rows = "{\"marks\":[{\"spread_id\":" + id + ",\"session\":\"2026-12-24\",\"status\":\"ok\",\"short_bid\":1.0,"
                 + "\"short_ask\":1.2,\"long_bid\":0.4,\"long_ask\":0.6,\"spot\":109,\"cost_mid\":0.6,\"cost_q25\":0.65,\"cost_natural\":0.8},"
                 + "{\"spread_id\":" + id + ",\"session\":\"2026-12-28\",\"status\":\"mark_missing\",\"reason\":\"held_quotes\"}],"
                 + "\"exits\":[{\"spread_id\":" + id + ",\"exit\":\"X1\",\"fill\":\"mid\",\"closed_session\":\"2026-12-24\","
                 + "\"reason\":\"cost 0.60 at or under half the credit\",\"pnl_share_of_width\":0.036}]}";
        var a = await PaperSpreadBookEndpoints.StoreAsync(_fx.Db, J(rows));
        var b = await PaperSpreadBookEndpoints.StoreAsync(_fx.Db, J(rows));
        Assert.Equal((2, 1), (a.Marks, a.Exits));
        Assert.Equal((0, 0), (b.Marks, b.Exits));

        var book = await PaperSpreadBookEndpoints.ReadAsync(_fx.Db, null);
        Assert.Single(book.Spreads);
        Assert.Equal(0.80m, (decimal)book.Spreads[0].credit_mid);
        Assert.True((bool)book.Spreads[0].signal);
        Assert.Equal(2, book.Marks.Count);
        Assert.Null((object?)book.Marks[1].cost_mid);          // a missing mark is counted, never estimated
        Assert.Single(book.Exits);
    }

    [Fact]
    public async Task The_same_name_and_expiry_may_hold_a_control_row_and_a_rule_row()
    {
        var control = Entry.Replace("\"arm\":\"RULE\"", "\"arm\":\"CONTROL\"").Replace("\"signal\":true", "\"signal\":false");
        var rule = Entry.Replace("\"also_control\":false", "\"also_control\":true");
        var r = await PaperSpreadBookEndpoints.StoreAsync(_fx.Db, J("{\"entries\":[" + control + "," + rule + "]}"));
        Assert.Equal(2, r.Entered.Count);
    }
}
