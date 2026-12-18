using System.Text.Json;
using TradePro.Api.Providers;
using Xunit;

namespace TradePro.Api.Tests.Providers;

/// <summary>
/// Yahoo's last price is the labelled fallback for a dark IBKR quote. A price
/// that cannot be given a time is not served at all.
/// </summary>
public sealed class YahooLastPriceTest
{
    private static JsonElement El(string json) => JsonDocument.Parse(json).RootElement.Clone();

    [Fact]
    public void Reads_price_time_previous_close_and_the_first_open()
    {
        var y = YahooFinanceProvider.ParseLastPrice(El(
            "{\"chart\":{\"result\":[{\"meta\":{\"regularMarketPrice\":101.5,\"regularMarketTime\":1797604320,"
            + "\"chartPreviousClose\":99.0,\"regularMarketDayHigh\":102.0,\"regularMarketDayLow\":98.5},"
            + "\"timestamp\":[1,2,3],\"indicators\":{\"quote\":[{\"open\":[null,100.25,100.5]}]}}]}}"));
        Assert.NotNull(y);
        Assert.Equal(101.5m, y!.Last);
        Assert.Equal(DateTimeOffset.FromUnixTimeSeconds(1797604320).UtcDateTime, y.MarketTimeUtc);
        Assert.Equal(99.0m, y.PreviousClose);
        Assert.Equal(100.25m, y.Open);
        Assert.Equal(102.0m, y.DayHigh);
    }

    [Theory]
    [InlineData("{\"chart\":{\"result\":[]}}")]
    [InlineData("{\"chart\":{\"result\":null}}")]
    [InlineData("{\"chart\":{\"result\":[{\"meta\":{\"regularMarketTime\":1797604320}}]}}")]
    [InlineData("{\"chart\":{\"result\":[{\"meta\":{\"regularMarketPrice\":101.5}}]}}")]
    [InlineData("{\"chart\":{\"result\":[{\"meta\":{\"regularMarketPrice\":0,\"regularMarketTime\":1797604320}}]}}")]
    public void No_price_or_no_time_is_no_answer(string json)
        => Assert.Null(YahooFinanceProvider.ParseLastPrice(El(json)));

    [Theory]
    [InlineData("brk b", "BRK-B")]
    [InlineData("BRK.B", "BRK-B")]
    [InlineData("AAPL", "AAPL")]
    public void Share_classes_use_Yahoos_dash(string given, string want)
        => Assert.Equal(want, YahooFinanceProvider.ToYahooSymbol(given));
}
