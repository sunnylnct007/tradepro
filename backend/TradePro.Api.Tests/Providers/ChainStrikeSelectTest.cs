using TradePro.Api.Endpoints;
using Xunit;

namespace TradePro.Api.Tests.Providers;

/// <summary>
/// The strike window the nightly option capture asks IBKR for. Without it the
/// endpoint served only the strikes nearest the price, and a put spread 5–20%
/// below could be priced from Yahoo alone.
/// </summary>
public class ChainStrikeSelectTest
{
    private static List<decimal> Dollars(int from, int to) =>
        Enumerable.Range(from, to - from + 1).Select(x => (decimal)x).ToList();

    [Fact]
    public void No_window_keeps_the_strikes_nearest_the_price()
    {
        var got = ChainStrikeSelect.Pick(Dollars(600, 700), 650m, 5);
        Assert.Equal(new[] { 648m, 649m, 650m, 651m, 652m }, got.OrderBy(x => x));
    }

    [Fact]
    public void A_window_on_dollar_strikes_keeps_the_round_ones_and_reaches_25_percent_below()
    {
        // $1 strikes, price 650, puts from 27% below to 5% above: 208 strikes, cap 40.
        var got = ChainStrikeSelect.Pick(Dollars(400, 800), 650m, 40, -0.27m, 0.05m);
        Assert.True(got.Count <= 40);
        Assert.All(got, s => Assert.Equal(0m, s % 5m));
        Assert.True(got.Min() <= 650m * 0.75m, "must reach at least 25% below the price");
        Assert.True(got.Max() >= 650m);
    }

    [Fact]
    public void A_grid_just_over_the_cap_is_trimmed_not_swapped_for_a_much_coarser_one()
    {
        // $10 strikes, price 1424: 46 in the window, cap 40. The $25 grid would
        // fit (19) but the monthly is listed on the $10 grid.
        var tens = Enumerable.Range(90, 71).Select(x => x * 10m).ToList();      // 900..1600
        var got = ChainStrikeSelect.Pick(tens, 1424m, 40, -0.27m, 0.05m);
        Assert.Equal(40, got.Count);
        Assert.All(got, s => Assert.Equal(0m, s % 10m));
        Assert.True(got.Min() <= 1424m * 0.80m);
    }

    [Fact]
    public void A_window_holding_fewer_strikes_than_the_cap_keeps_them_all()
    {
        var fives = Enumerable.Range(60, 41).Select(x => x * 5m).ToList();     // 300..500
        var got = ChainStrikeSelect.Pick(fives, 446m, 40, -0.27m, 0.05m);
        Assert.Equal(fives.Where(s => s >= 446m * 0.73m && s <= 446m * 1.05m), got);
    }
}
