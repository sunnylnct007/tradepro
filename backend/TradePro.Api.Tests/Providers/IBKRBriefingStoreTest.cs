using TradePro.Api.Providers.IBKR;
using Xunit;

namespace TradePro.Api.Tests.Providers;

public class IBKRBriefingStoreTest
{
    private static readonly DateTimeOffset Now = new(2026, 12, 22, 14, 0, 0, TimeSpan.Zero);
    private static readonly IBKRBriefing Good = new(true, null, 200, "Title", "Body", "Briefing.com", "BRFG", null);
    private static readonly IBKRBriefing Down = new(false, "IBKR answered HTTP 503", 503, null, null, null, null, null);

    [Fact]
    public void A_live_column_is_served_as_live()
    {
        var v = IBKRBriefingStore.Choose(Good, null, null, Now);
        Assert.True(v.Ok); Assert.Equal("web_api", v.Route); Assert.Null(v.Note); Assert.Equal("Body", v.Briefing.Text);
    }

    [Fact]
    public void A_failed_read_serves_the_stored_column_and_says_when_it_was_read()
    {
        var v = IBKRBriefingStore.Choose(Down, Good, Now.AddHours(-3), Now);
        Assert.True(v.Ok); Assert.Equal("stored", v.Route); Assert.Equal("Body", v.Briefing.Text);
        Assert.Equal(Now.AddHours(-3), v.ReadAtUtc);
        Assert.Contains("2026-12-22 11:00 UTC", v.Note); Assert.Contains("503", v.Note);
    }

    [Fact]
    public void A_failed_read_with_nothing_stored_fails_with_the_reason()
    {
        var v = IBKRBriefingStore.Choose(Down, null, null, Now);
        Assert.False(v.Ok); Assert.Contains("503", v.Reason); Assert.Contains("no earlier column", v.Reason);
    }

    [Fact]
    public void A_stored_column_past_the_limit_is_not_served()
    {
        var v = IBKRBriefingStore.Choose(Down, Good, Now.AddHours(-25), Now);
        Assert.False(v.Ok); Assert.Contains("25 hours ago", v.Reason); Assert.Contains("503", v.Reason);
    }
}
