using TradePro.Api.Endpoints;
using Xunit;

namespace TradePro.Api.Tests.Endpoints;

/// <summary>
/// 10 Dec 2026: the chain route fell back from a last trade to the mark and
/// then the PRIOR CLOSE without saying which it returned. spread_check needs
/// to know, because a prior close is not a live price.
/// </summary>
public class ChainSpotSourceTests
{
    [Fact]
    public void A_last_trade_wins_and_is_named()
        => Assert.Equal((634.10m, "last"), ChainSpot.Pick(634.10m, 634.00m, 653.69m));

    [Fact]
    public void With_no_trade_the_mark_is_used_and_named()
        => Assert.Equal((634.00m, "mark"), ChainSpot.Pick(null, 634.00m, 653.69m));

    [Fact]
    public void A_prior_close_is_never_passed_off_as_live()
        => Assert.Equal((653.69m, "prior_close"), ChainSpot.Pick(null, null, 653.69m));

    [Fact]
    public void Nothing_served_is_nothing()
        => Assert.Equal(((decimal?)null, (string?)null), ChainSpot.Pick(null, null, null));
}
