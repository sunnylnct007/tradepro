using System.Linq;
using TradePro.Api.Providers.IBKR;
using Xunit;

namespace TradePro.Api.Tests.Providers;

public class IBKRFuturesParseTest
{
    [Fact]
    public void ContractsComeBackNearestFirstPerRoot()
    {
        var got = IBKRFutures.Parse("""
            {"ES":[{"symbol":"ES","conid":649180684,"underlyingConid":11004968,"expirationDate":20270319,"ltd":20270318},
                   {"symbol":"ES","conid":515416632,"underlyingConid":11004968,"expirationDate":20261218,"ltd":20261217}],
             "CL":[{"symbol":"CL","conid":304037415,"expirationDate":20270120}]}
            """);
        Assert.Equal(new long[] { 304037415, 515416632, 649180684 }, got.Select(f => f.ConId));
        Assert.Equal("2026-12-17", got[1].LastTradingDay);
        Assert.Equal("2027-01-20", got[0].LastTradingDay); // no ltd served: the expiry
    }

    [Fact]
    public void AnEmptyOrOddAnswerIsNoContractsNotACrash()
    {
        Assert.Empty(IBKRFutures.Parse("{}"));
        Assert.Empty(IBKRFutures.Parse("[]"));
        Assert.Empty(IBKRFutures.Parse("""{"ES":[{"symbol":"ES"}]}"""));
    }
}
