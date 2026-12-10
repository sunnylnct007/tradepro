using TradePro.Api.Endpoints;
using TradePro.Api.Providers;
using Xunit;

namespace TradePro.Api.Tests.Endpoints;

/// <summary>A candles request the store cannot serve is refused with the
/// reason (10 Dec 2026: weekly and Yahoo requests came back as a bare 500).</summary>
public class CandleRefusalTests
{
    private sealed class OneProvider : IMarketDataRegistry
    {
        public IReadOnlyCollection<string> AvailableProviders => new[] { "bar_cache" };
        public IMarketDataProvider Resolve(string? name) => throw new NotSupportedException();
    }

    private static string? Refusal(string? provider, string interval) =>
        MarketDataEndpoints.CandleRefusal(provider, interval, new OneProvider());

    [Theory]
    [InlineData(null, "1d")]
    [InlineData("", "5m")]
    [InlineData("BAR_CACHE", "1h")]
    public void A_served_request_is_not_refused(string? provider, string interval) =>
        Assert.Null(Refusal(provider, interval));

    [Theory]
    [InlineData("1wk")]
    [InlineData("1w")]
    [InlineData("1mo")]
    public void A_weekly_or_monthly_interval_names_what_is_served_and_where_to_go(string interval)
    {
        var r = Refusal(null, interval);
        Assert.Contains("not served by the bar store", r);
        Assert.Contains("get_price_panel", r);
    }

    [Fact]
    public void Yahoo_is_refused_by_name()
    {
        var r = Refusal("yfinance", "1d");
        Assert.Contains("'yfinance' is not a candles provider", r);
        Assert.Contains("bar_cache", r);
    }
}
