using TradePro.Api.Endpoints;
using Xunit;
using static TradePro.Api.Endpoints.DataReloadEndpoints;

namespace TradePro.Api.Tests.Endpoints;

/// <summary>The desk's reload button (4 Dec 2026) can start only the harvester,
/// for a validated range and symbol list.</summary>
public class DataReloadValidationTests
{
    private static readonly DateOnly Today = new(2026, 12, 4);

    [Fact]
    public void A_5m_backfill_builds_the_harvester_command()
    {
        var (plan, err) = Validate(new ReloadRequest("5m", "2016-01-01", "2024-07-31", "spy, qqq,BRK.B"), Today);
        Assert.Null(err);
        Assert.Equal(new[] { "SPY", "QQQ", "BRK.B" }, plan!.Symbols);
        Assert.Equal("tradepro_strategies.cli.bar_cache_harvest", plan.Command[1]);
        Assert.Contains("--ibkr-only", plan.Command);
        var c = plan.Command.ToList();
        Assert.Equal("2016-01-01", c[c.IndexOf("--from") + 1]);
        Assert.Equal("SPY,QQQ,BRK.B", c[c.IndexOf("--symbols") + 1]);
    }

    [Fact]
    public void No_symbols_means_the_default_scope()
    {
        var (plan, _) = Validate(new ReloadRequest("1d", "2026-11-01", "2026-11-30", null), Today);
        Assert.DoesNotContain("--symbols", plan!.Command);
    }

    [Theory]
    [InlineData("1m", "2026-11-01", "2026-11-02", "resolution")]
    [InlineData("5m", "2026-11-05", "2026-11-01", "after")]
    [InlineData("5m", "2026-11-01", "2027-01-01", "future")]
    [InlineData("5m", "2010-01-01", "2010-02-01", "years")]
    [InlineData("1d", "nope", "2026-11-01", "dates")]
    public void Bad_requests_are_refused_with_a_reason(string res, string from, string to, string word)
    {
        var (plan, err) = Validate(new ReloadRequest(res, from, to, null), Today);
        Assert.Null(plan);
        Assert.Contains(word, err!);
    }

    [Fact]
    public void A_symbol_that_could_inject_an_argument_is_refused()
    {
        var (plan, err) = Validate(new ReloadRequest("1d", "2026-11-01", "2026-11-30", "SPY,--to"), Today);
        Assert.Null(plan);
        Assert.Contains("not a ticker", err!);
    }

    [Fact]
    public void Too_many_symbols_are_refused()
    {
        var many = string.Join(",", Enumerable.Range(0, MaxSymbols + 1).Select(i => $"A{i}"));
        var (plan, err) = Validate(new ReloadRequest("1d", "2026-11-01", "2026-11-30", many), Today);
        Assert.Null(plan);
        Assert.Contains("at most", err!);
    }

    // 4 Dec 2026 is a Friday. 15:00 UTC = 10:00 New York (session open);
    // 21:30 UTC = 16:30 New York (closed).
    private static readonly DateTime InSession = new(2026, 12, 4, 15, 0, 0, DateTimeKind.Utc);
    private static readonly DateTime AfterClose = new(2026, 12, 4, 21, 30, 0, DateTimeKind.Utc);

    [Fact]
    public void A_wide_reload_is_refused_during_the_US_session_with_the_reason()
    {
        var (plan, err) = Validate(new ReloadRequest("5m", "2016-01-01", "2024-07-31", "SPY"), Today, InSession);
        Assert.Null(plan);
        Assert.Contains("session is open", err);
        Assert.Contains("after 16:00 New York", err);
    }

    [Fact]
    public void A_short_reload_is_allowed_during_the_session_and_a_wide_one_after_the_close()
    {
        Assert.Null(Validate(new ReloadRequest("5m", "2026-11-25", "2026-12-04", "SPY"), Today, InSession).error);
        Assert.Null(Validate(new ReloadRequest("5m", "2016-01-01", "2024-07-31", "SPY"), Today, AfterClose).error);
        // the weekend is not a session
        var saturday = new DateTime(2026, 12, 5, 15, 0, 0, DateTimeKind.Utc);
        Assert.Null(Validate(new ReloadRequest("5m", "2016-01-01", "2024-07-31", "SPY"), new DateOnly(2026, 12, 5), saturday).error);
    }
}
