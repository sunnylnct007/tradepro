using System.Text.Json;
using TradePro.Api.Providers.IBKR;
using Xunit;

namespace TradePro.Api.Tests.Providers;

/// NEWS_IBKR_V1 route B: the stored Gateway headlines and the timed pause that
/// lends the paper login to the Gateway.
public class IBKRNewsStoreTest
{
    private static readonly DateTimeOffset Now = new(2026, 12, 22, 13, 0, 0, TimeSpan.Zero);

    [Fact]
    public void AStoredRead_IsServedOnlyWhileFresh()
    {
        Assert.Null(IBKRNewsStore.Judge(Now.AddHours(-1), Now, 30));
        Assert.Null(IBKRNewsStore.Judge(Now.AddHours(-29), Now, 30));
        var stale = IBKRNewsStore.Judge(Now.AddHours(-49), Now, 30);
        Assert.Contains("49 hours ago", stale);
        Assert.Contains("2026-12-20 12:00 UTC", stale);
    }

    [Fact]
    public void ANameNeverRead_IsNotAnEmptyList()
        => Assert.Contains("not been read", IBKRNewsStore.Judge(null, Now, 30));

    [Fact]
    public void APush_KeepsANameWithNoHeadlines_AndDropsRowsWithoutAnId()
    {
        var p = IBKRNewsStore.ParsePush(JsonDocument.Parse("""
            {"read_at_utc":"2026-12-22T12:31:00Z","providers":"BRFG+DJ-N","symbols":[
              {"symbol":"aaa","items":[
                 {"id":"DJ-N$1","source_code":"DJ-N","provider":"Dow Jones","headline":"A headline","published_at":"2026-12-22T11:00:00Z"},
                 {"source_code":"DJ-N","headline":"no id"}]},
              {"symbol":"BBB","items":[]}]}
            """).RootElement, Now);
        Assert.Null(p.Problem);
        Assert.Equal(new DateTimeOffset(2026, 12, 22, 12, 31, 0, TimeSpan.Zero), p.ReadAtUtc);
        Assert.Equal(2, p.Symbols.Count);
        Assert.Equal("AAA", p.Symbols[0].Symbol);
        var item = Assert.Single(p.Symbols[0].Items);
        Assert.Equal("DJ-N$1", item.Id);
        Assert.Equal(new DateTimeOffset(2026, 12, 22, 11, 0, 0, TimeSpan.Zero), item.PublishedAt);
        Assert.Empty(p.Symbols[1].Items);
    }

    [Theory]
    [InlineData("""[]""", "JSON object")]
    [InlineData("""{"symbols":"AAA"}""", "symbols must be a list")]
    [InlineData("""{"symbols":[]}""", "no symbols")]
    [InlineData("""{"symbols":[{"symbol":"A;DROP"}]}""", "not a ticker")]
    [InlineData("""{"read_at_utc":"2026-12-23T12:00:00Z","symbols":[{"symbol":"AAA"}]}""", "future")]
    public void ABadPush_StoresNothing_AndSaysWhy(string json, string why)
    {
        var p = IBKRNewsStore.ParsePush(JsonDocument.Parse(json).RootElement, Now);
        Assert.Contains(why, p.Problem);
        Assert.Empty(p.Symbols);
    }

    [Fact]
    public void ATimedPause_EndsByItself()
    {
        var clock = new DateTime(2026, 12, 22, 12, 30, 0, DateTimeKind.Utc);
        var pause = new IBKRPauseState { Now = () => clock };
        pause.Pause("news read on the Gateway", minutes: 10);
        Assert.True(pause.Paused);
        Assert.Equal(clock.AddMinutes(10), pause.PausedUntilUtc);
        clock = clock.AddMinutes(9);
        Assert.True(pause.Paused);
        clock = clock.AddMinutes(1);
        Assert.False(pause.Paused);
        Assert.Null(pause.PausedUntilUtc);
        Assert.Null(pause.Reason);
    }

    [Fact]
    public void ATimedPause_IsCapped_AndAnOperatorPauseHasNoExpiry()
    {
        var clock = new DateTime(2026, 12, 22, 12, 30, 0, DateTimeKind.Utc);
        var pause = new IBKRPauseState { Now = () => clock };
        pause.Pause("x", minutes: 600);
        Assert.Equal(clock.AddMinutes(IBKRPauseState.MaxLeaseMinutes), pause.PausedUntilUtc);
        pause.Pause(null);
        Assert.Null(pause.PausedUntilUtc);
        clock = clock.AddDays(2);
        Assert.True(pause.Paused);
        pause.Resume();
        Assert.False(pause.Paused);
    }

    [Fact]
    public void AReadNowRequest_IsPending_ThenAnswered_OrExpires()
    {
        var req = Now.AddMinutes(-3);
        Assert.Equal("none", new IBKRNewsReadStatus(null, Now, true, null, 1, 1).RequestState(Now));
        Assert.Equal("pending", new IBKRNewsReadStatus(req, null, null, null, null, null).RequestState(Now));
        Assert.Equal("pending", new IBKRNewsReadStatus(req, req.AddHours(-20), true, null, 1, 1).RequestState(Now));
        Assert.Equal("none", new IBKRNewsReadStatus(req, req.AddMinutes(2), false, "x", 0, 0).RequestState(Now));
        Assert.Equal("expired", new IBKRNewsReadStatus(Now.AddMinutes(-21), null, null, null, null, null).RequestState(Now));
    }
}
