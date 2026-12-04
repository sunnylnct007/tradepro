using TradePro.Api.Endpoints;
using Xunit;

namespace TradePro.Api.Tests.Endpoints;

/// <summary>
/// A published list must say how old it is. On 4 Dec 2026 an agent read
/// 14 Nov lists as if they were today's.
/// </summary>
public class TodaySetupsFreshnessTests
{
    private static DateTime U(string s) => DateTime.SpecifyKind(DateTime.Parse(s), DateTimeKind.Utc);

    [Fact]
    public void Three_week_old_list_is_stale_with_its_age()
    {
        // built Sat 14 Nov 06:40Z (covers Fri 13 Nov); read Fri 4 Dec 16:47Z (last complete Thu 3 Dec)
        var f = TodaySetupsEndpoints.Freshness(U("2026-11-14T06:40:19"), U("2026-12-04T16:47:00"));
        Assert.Equal(new DateOnly(2026, 11, 13), f.CoversSession);
        Assert.Equal(new DateOnly(2026, 12, 3), f.LastCompletedSession);
        Assert.Equal(14, f.AgeSessions);
        Assert.True(f.Stale);
        Assert.StartsWith("STALE", f.Note);
    }

    [Fact]
    public void List_built_after_last_close_is_current()
    {
        // built Thu 3 Dec 21:30Z (after 16:15 ET); read Fri 4 Dec 16:47Z
        var f = TodaySetupsEndpoints.Freshness(U("2026-12-03T21:30:00"), U("2026-12-04T16:47:00"));
        Assert.Equal(0, f.AgeSessions);
        Assert.False(f.Stale);
    }

    [Fact]
    public void Friday_list_read_on_monday_morning_is_current()
    {
        var f = TodaySetupsEndpoints.Freshness(U("2026-12-04T22:00:00"), U("2026-12-07T13:00:00"));
        Assert.Equal(0, f.AgeSessions);
        Assert.False(f.Stale);
    }

    [Fact]
    public void Missing_one_session_is_stale()
    {
        // built Wed 2 Dec after the close; by Fri 4 Dec 16:47Z, Thu 3 Dec has completed
        var f = TodaySetupsEndpoints.Freshness(U("2026-12-02T22:00:00"), U("2026-12-04T16:47:00"));
        Assert.Equal(1, f.AgeSessions);
        Assert.True(f.Stale);
    }

    [Fact]
    public void Retired_list_is_stale_even_when_fresh_and_says_why()
    {
        var f = TodaySetupsEndpoints.Freshness(U("2026-12-03T21:30:00"), U("2026-12-04T16:47:00"), "closed by the owner");
        Assert.True(f.Stale);
        Assert.Equal("closed by the owner", f.Retired);
        Assert.StartsWith("RETIRED", f.Note);
    }
}
