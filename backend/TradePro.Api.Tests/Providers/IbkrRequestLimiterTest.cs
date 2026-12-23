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
}
