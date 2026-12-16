using System.Globalization;

namespace TradePro.Api.Endpoints;

/// <summary>
/// Which US trading session an option quote belongs to.
///
/// Until 16 Dec 2026 the store stamped every row with the database's own
/// CURRENT_DATE (UTC). The evening capture runs past midnight UTC, so Friday
/// 11 Dec's closing quotes were filed under SATURDAY 12 Dec, and a run that
/// stalled overnight filed pre-market quotes as a new day's capture.
///
/// The writer knows the exchange calendar and sends the session. This class
/// checks that date, and supplies one for writers that send none. Holidays are
/// not modelled here: a writer that cares sends the date.
/// </summary>
public static class OptionQuoteSession
{
    private static readonly TimeZoneInfo Ny = TimeZoneInfo.FindSystemTimeZoneById("America/New_York");

    /// <summary>After this New York time the previous session's quotes are gone.</summary>
    public static readonly TimeSpan PreviousSessionEnds = new(4, 0, 0);
    /// <summary>The capture window opens here (options close 16:15).</summary>
    public static readonly TimeSpan WindowOpens = new(16, 30, 0);
    /// <summary>By here the evening run (17:15 plus up to 3 h) must have landed.</summary>
    public static readonly TimeSpan RunDue = new(20, 30, 0);

    private static DateTime WeekdayOnOrBefore(DateTime d)
    {
        while (d.DayOfWeek is DayOfWeek.Saturday or DayOfWeek.Sunday) d = d.AddDays(-1);
        return d;
    }

    private static DateTime ToUtc(DateTime nyLocal) =>
        TimeZoneInfo.ConvertTimeToUtc(DateTime.SpecifyKind(nyLocal, DateTimeKind.Unspecified), Ny);

    public static DateTime DefaultFor(DateTime nowUtc)
    {
        var ny = TimeZoneInfo.ConvertTimeFromUtc(DateTime.SpecifyKind(nowUtc, DateTimeKind.Utc), Ny);
        var day = ny.TimeOfDay < PreviousSessionEnds ? ny.Date.AddDays(-1) : ny.Date;
        return WeekdayOnOrBefore(day);
    }

    /// <summary>The session to store, or null with a reason when the supplied
    /// date cannot be right (unreadable, a weekend, in the future, or older
    /// than a long holiday weekend).</summary>
    public static (DateTime? Session, string? Error) Resolve(string? supplied, DateTime nowUtc)
    {
        var fallback = DefaultFor(nowUtc);
        if (string.IsNullOrWhiteSpace(supplied)) return (fallback, null);
        if (!DateTime.TryParseExact(supplied.Trim(), "yyyy-MM-dd", CultureInfo.InvariantCulture,
                DateTimeStyles.None, out var d))
            return (null, $"captureDate '{supplied}' is not yyyy-MM-dd");
        if (d.DayOfWeek is DayOfWeek.Saturday or DayOfWeek.Sunday)
            return (null, $"captureDate {supplied} is a weekend, not a trading session");
        if (d > fallback || d < fallback.AddDays(-5))
            return (null, $"captureDate {supplied} is not a recent session (expected about {fallback:yyyy-MM-dd})");
        return (d, null);
    }

    /// <summary>The newest evening whose capture must have landed by now, and
    /// the UTC window its rows were written in.</summary>
    public static (DateTime Session, DateTime FromUtc, DateTime ToUtc) LastDueWindow(DateTime nowUtc)
    {
        var ny = TimeZoneInfo.ConvertTimeFromUtc(DateTime.SpecifyKind(nowUtc, DateTimeKind.Utc), Ny);
        var day = WeekdayOnOrBefore(ny.TimeOfDay >= RunDue ? ny.Date : ny.Date.AddDays(-1));
        return (day, ToUtc(day + WindowOpens), ToUtc(day.AddDays(1) + PreviousSessionEnds));
    }

    /// <summary>Did that evening collect a usable set? Half the usual number
    /// of names, so an ordinary patchy night passes and a lost one does not.</summary>
    public static bool Covered(int symbolsInWindow, int usualSymbols) =>
        symbolsInWindow > 0 && symbolsInWindow * 2 >= usualSymbols;
}
