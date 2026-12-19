using TradePro.Api.Providers.IBKR;
using Xunit;

namespace TradePro.Api.Tests.Providers;

/// <summary>
/// The news probe takes its path from the caller, so the guard is the whole
/// safety story: only news / fundamentals paths, never an account, portfolio
/// or order path, and no way to climb out of the prefix.
/// </summary>
public class IBKRNewsProbePathTest
{
    [Theory]
    [InlineData("iserver/news/sources", "v1/api/iserver/news/sources")]
    [InlineData("/v1/api/news/briefing", "v1/api/news/briefing")]
    [InlineData("news2/search?query=conid:265598", "v1/api/news2/search?query=conid:265598")]
    [InlineData("fundamentals/landing/265598?widgets=news", "v1/api/fundamentals/landing/265598?widgets=news")]
    [InlineData("fyi/settings", "v1/api/fyi/settings")]
    public void News_paths_are_allowed(string raw, string expected)
    {
        var (path, refusal) = IBKRClient.NormaliseNewsProbePath(raw);
        Assert.Null(refusal);
        Assert.Equal(expected, path);
    }

    [Theory]
    [InlineData("iserver/account/orders")]
    [InlineData("iserver/accounts")]
    [InlineData("portfolio/U1/positions/0")]
    [InlineData("iserver/marketdata/snapshot?conids=1")]
    [InlineData("newsletter")]
    [InlineData("news/../iserver/account/orders")]
    [InlineData("news/%2e%2e/iserver/accounts")]
    [InlineData("news//evil")]
    [InlineData("news@evil.example/x")]
    [InlineData("logout")]
    [InlineData("")]
    public void Anything_else_is_refused(string raw)
    {
        var (path, refusal) = IBKRClient.NormaliseNewsProbePath(raw);
        Assert.Null(path);
        Assert.NotNull(refusal);
    }
}
