using TradePro.Api.Providers.IBKR;
using Xunit;

namespace TradePro.Api.Tests.Providers;

/// <summary>One request limit for everything sent to IBKR: requests are spaced, in order, and none is dropped.</summary>
public class IbkrRequestLimiterTest
{
    private static readonly DateTime T0 = new(2026, 12, 23, 15, 0, 0, DateTimeKind.Utc);

    [Fact]
    public void A_burst_is_spaced_200_ms_apart_at_five_a_second()
    {
        var l = new IbkrRequestLimiter(5);
        var waits = Enumerable.Range(0, 4).Select(_ => l.Reserve(T0).TotalMilliseconds).ToArray();
        Assert.Equal(new[] { 0d, 200d, 400d, 600d }, waits);
        Assert.Equal(4, l.Sent);
        Assert.Equal(3, l.Waited);
    }

    [Fact]
    public void A_request_after_a_quiet_spell_does_not_wait()
    {
        var l = new IbkrRequestLimiter(5);
        l.Reserve(T0);
        Assert.Equal(TimeSpan.Zero, l.Reserve(T0.AddSeconds(1)));
        Assert.Equal(200, l.Reserve(T0.AddSeconds(1)).TotalMilliseconds);
    }

    [Fact]
    public void A_setting_of_zero_or_less_falls_back_to_five_a_second()
    {
        Assert.Equal(5.0, new IbkrRequestLimiter(0).PerSecond);
        Assert.Equal(2.0, new IbkrRequestLimiter(2).PerSecond);
    }

    [Theory]
    [InlineData("https://localhost:5000/v1/api/iserver/marketdata/snapshot?conids=1,2&fields=31", "iserver/marketdata/snapshot")]
    [InlineData("https://localhost:5000/v1/api/iserver/marketdata/265598/unsubscribe", "iserver/marketdata/unsubscribe")]
    [InlineData("https://localhost:5000/v1/api/iserver/secdef/info?conid=265598&month=JAN27", "iserver/secdef/info")]
    [InlineData("https://localhost:5000/v1/api/portfolio/DU1234567/positions/0", "portfolio/positions")]
    [InlineData("/v1/api/tickle", "tickle")]
    public void A_request_is_counted_under_its_route_with_ids_removed(string url, string kind)
    {
        Assert.Equal(kind, IbkrRequestLimiter.KindOf(new Uri(url, UriKind.RelativeOrAbsolute)));
    }

    [Fact]
    public void Requests_and_too_many_replies_are_counted_by_route_busiest_first()
    {
        var lim = new IbkrRequestLimiter(5);
        lim.NoteKind("iserver/marketdata/history", false);
        lim.NoteKind("iserver/marketdata/snapshot", false);
        lim.NoteKind("iserver/marketdata/history", true);
        var by = lim.ByKind();
        Assert.Equal(("iserver/marketdata/history", 2L, 1L), by[0]);
        Assert.Equal(("iserver/marketdata/snapshot", 1L, 0L), by[1]);
    }
}
