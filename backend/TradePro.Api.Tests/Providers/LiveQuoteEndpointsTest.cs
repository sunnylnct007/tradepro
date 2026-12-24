using TradePro.Api.Endpoints;
using TradePro.Api.Providers.IBKR;
using Xunit;

namespace TradePro.Api.Tests.Providers;

public class LiveQuoteEndpointsTest
{
    [Fact]
    public void A_batched_stock_snapshot_parses_one_row_per_contract_and_leaves_unserved_fields_null()
    {
        var json = """[{"conid":1,"31":"101.5","7741":"100"},{"conid":"2","conidEx":"2"},{"conid":3,"31":"C55.25","7635":"55.3"}]""";
        var rows = IBKRResponseParser.ParseStockSnapshots(json);
        Assert.Equal(3, rows.Count);
        Assert.Equal(101.5m, rows[0].Last);
        Assert.Null(rows[1].Last);
        Assert.Null(rows[1].PriorClose);
        Assert.Equal(55.3m, rows[2].Mark);
        Assert.Null(rows[2].Last);                       // "C55.25" is a closing price, not a trade this session
        Assert.Equal(55.25m, rows[2].PriorClose);
        Assert.Empty(IBKRResponseParser.ParseStockSnapshots(null));
        Assert.Empty(IBKRResponseParser.ParseStockSnapshots("not json"));
    }

    [Fact]
    public void A_contract_without_a_last_trade_is_asked_for_once_more_and_the_answers_are_merged()
    {
        var first = new[] { new IBKRStockSnapshot(1, 10m, null, 9m), new IBKRStockSnapshot(2, null, null, 20m) };
        Assert.True(LiveQuoteEndpoints.NeedsSecondAsk(new long[] { 1, 2 }, first));
        Assert.False(LiveQuoteEndpoints.NeedsSecondAsk(new long[] { 1 }, first));
        var merged = LiveQuoteEndpoints.Merge(first, new[] { new IBKRStockSnapshot(2, 21m, null, null), new IBKRStockSnapshot(1, null, null, null) });
        var rows = LiveQuoteEndpoints.StockRows(new long[] { 1, 2, 3 }, merged);
        Assert.Equal((10m, "last"), (rows[0].Spot!.Value, rows[0].SpotSource));
        Assert.Equal((21m, "last"), (rows[1].Spot!.Value, rows[1].SpotSource));
        Assert.Null(rows[2].Spot);
    }

    [Fact]
    public void A_prior_close_is_named_as_one_and_never_passed_off_as_a_last_trade()
    {
        var rows = LiveQuoteEndpoints.StockRows(new long[] { 7 }, new[] { new IBKRStockSnapshot(7, null, null, 50m) });
        Assert.Equal("prior_close", rows[0].SpotSource);
    }

    [Fact]
    public void Too_many_requests_replies_are_counted()
    {
        var lim = new IbkrRequestLimiter(5);
        Assert.Equal(0, lim.TooMany);
        lim.NoteTooMany();
        Assert.Equal(1, lim.TooMany);
    }
}
