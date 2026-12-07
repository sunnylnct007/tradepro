using TradePro.Api.Endpoints;
using Xunit;

namespace TradePro.Api.Tests.Endpoints;

/// <summary>The re-check endpoint invokes a Lambda. Only a ticker, a side, a
/// date and two ordered strikes may reach it.</summary>
public class SpreadRecheckRequestTest
{
    [Fact]
    public void A_put_spread_and_a_call_spread_are_accepted_and_normalised()
    {
        var put = new SpreadRecheckRequest(" aaa ", "p", "2027-01-15", 100, 90);
        Assert.Null(put.Problem());
        Assert.Equal("AAA", put.Sym);
        Assert.Equal("P", put.Right);
        Assert.Null(new SpreadRecheckRequest("BRK-B", "Call", "2027-01-15", 100, 110).Problem());
    }

    [Theory]
    [InlineData("AAA; rm -rf", "P", "2027-01-15", 100.0, 90.0, "not a ticker")]
    [InlineData("AAA", "X", "2027-01-15", 100.0, 90.0, "side must be P or C")]
    [InlineData("AAA", "P", "15 Jan", 100.0, 90.0, "expiry must be")]
    [InlineData("AAA", "P", "2027-01-15", 100.0, 100.0, "must differ")]
    [InlineData("AAA", "P", "2027-01-15", 90.0, 100.0, "long strike is below")]
    [InlineData("AAA", "C", "2027-01-15", 110.0, 100.0, "long strike is below")]
    [InlineData("AAA", "P", "2027-01-15", 0.0, 90.0, "positive numbers")]
    public void A_malformed_request_is_refused_with_its_reason(
        string sym, string side, string expiry, double ks, double kl, string reason)
    {
        Assert.Contains(reason, new SpreadRecheckRequest(sym, side, expiry, ks, kl).Problem());
    }

    [Fact]
    public void Missing_fields_are_refused()
    {
        Assert.NotNull(new SpreadRecheckRequest(null, null, null, null, null).Problem());
    }
}
