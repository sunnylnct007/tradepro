using System;
using TradePro.Api.Endpoints;
using Xunit;

namespace TradePro.Api.Tests.Endpoints;

/// <summary>Option quotes are filed under the session they belong to, and a
/// lost evening is never graded as current (16 Dec 2026).</summary>
public class OptionQuoteSessionTests
{
    private static DateTime Utc(string s) =>
        DateTime.Parse(s, null, System.Globalization.DateTimeStyles.RoundtripKind);

    [Theory]
    [InlineData("2026-12-11T22:15:00Z", "2026-12-11")] // Friday evening
    [InlineData("2026-12-12T00:30:00Z", "2026-12-11")] // same run past midnight UTC
    [InlineData("2026-12-12T15:00:00Z", "2026-12-11")] // Saturday
    [InlineData("2026-12-14T07:00:00Z", "2026-12-11")] // Monday 02:00 New York
    [InlineData("2026-12-14T15:00:00Z", "2026-12-14")] // Monday, in session
    [InlineData("2026-07-15T03:00:00Z", "2026-07-14")] // summer time
    public void RowsAreFiledUnderTheirSession(string now, string session)
        => Assert.Equal(session, OptionQuoteSession.DefaultFor(Utc(now)).ToString("yyyy-MM-dd"));

    [Theory]
    [InlineData("2026-12-12")] // weekend
    [InlineData("2026-12-17")] // future
    [InlineData("2026-12-01")] // too old
    [InlineData("16/12/2026")]
    public void AnImpossibleDateIsRefused(string supplied)
    {
        var (session, error) = OptionQuoteSession.Resolve(supplied, Utc("2026-12-16T23:00:00Z"));
        Assert.Null(session);
        Assert.NotNull(error);
    }

    [Fact]
    public void AHolidayWriterMayNameTheDayBefore()
    {
        var (session, _) = OptionQuoteSession.Resolve("2026-11-25", Utc("2026-11-26T23:00:00Z"));
        Assert.Equal(new DateTime(2026, 11, 25), session);
    }

    [Fact]
    public void TheMorningAfterGradesThePreviousEvening()
    {
        var (session, from, to) = OptionQuoteSession.LastDueWindow(Utc("2026-12-16T13:46:00Z"));
        Assert.Equal(new DateTime(2026, 12, 15), session);
        Assert.Equal(Utc("2026-12-15T21:30:00Z"), from);
        Assert.Equal(Utc("2026-12-16T09:00:00Z"), to);
        // The row that read "usable, 0h ago" on 16 Dec was written at 13:36 UTC.
        Assert.True(Utc("2026-12-16T13:36:51Z") >= to);
    }

    [Theory]
    [InlineData(0, 0, false)]
    [InlineData(10, 120, false)]
    [InlineData(93, 129, true)]
    public void ALostEveningIsNotCovered(int got, int usual, bool ok)
        => Assert.Equal(ok, OptionQuoteSession.Covered(got, usual));
}
