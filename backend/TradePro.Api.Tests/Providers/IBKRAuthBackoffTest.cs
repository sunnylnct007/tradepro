using System;
using TradePro.Api.Providers.IBKR;
using Xunit;

namespace TradePro.Api.Tests.Providers;

/// <summary>
/// A failed IBKR sign-in must slow down, and must say why it failed.
///
/// THE DEFECT, 12 Dec 2026. IBKR's brokerage side answered 503 to
/// ssodh/init for hours. The back-off was a flat 60 seconds, so TradePro ran
/// the full sign-in about once a minute throughout. Every caller in between
/// got "backing off (cooldown)", so the 503 itself was never visible from
/// outside the server.
/// </summary>
public sealed class IBKRAuthBackoffTest
{
    [Theory]
    [InlineData(0, 0)]
    [InlineData(1, 60)]
    [InlineData(2, 120)]
    [InlineData(3, 240)]
    [InlineData(5, 960)]
    [InlineData(6, 1800)]      // capped at 30 minutes
    [InlineData(50, 1800)]
    public void The_wait_doubles_with_each_failure_and_stops_at_thirty_minutes(int failures, int seconds)
    {
        Assert.Equal(TimeSpan.FromSeconds(seconds), IBKRSessionCache.CooldownFor(failures));
    }

    [Fact]
    public void Repeated_failures_are_counted_and_push_the_next_attempt_out()
    {
        var s = new IBKRSessionCache();
        Assert.True(s.MayAttemptAuth);
        Assert.Null(s.NextAuthAttemptAtUtc);

        s.RecordFailure();
        var first = s.NextAuthAttemptAtUtc!.Value;
        s.RecordFailure();
        s.RecordFailure();

        Assert.Equal(3, s.ConsecutiveFailures);
        Assert.False(s.MayAttemptAuth);
        Assert.True(s.NextAuthAttemptAtUtc!.Value > first.AddSeconds(100));
    }

    [Fact]
    public void A_token_step_that_succeeds_does_not_end_the_back_off()
    {
        // The token step passed on every one of the failing attempts; only the
        // brokerage session was refused.
        var s = new IBKRSessionCache();
        s.RecordFailure();
        s.SetTokenAccess("token", 3600);
        Assert.Equal(1, s.ConsecutiveFailures);
        Assert.False(s.MayAttemptAuth);
    }

    [Fact]
    public void A_completed_sign_in_clears_the_count_and_keeps_the_last_reason_for_the_record()
    {
        var s = new IBKRSessionCache();
        s.RecordFailure();
        s.NoteFailureReason("IBKR /iserver/auth/ssodh/init failed 503");
        s.MarkIserverReady();

        Assert.Equal(0, s.ConsecutiveFailures);
        Assert.True(s.MayAttemptAuth);
        Assert.Null(s.NextAuthAttemptAtUtc);
        Assert.Contains("503", s.LastFailureReason);
        Assert.NotNull(s.LastFailureAtUtc);
    }

    [Fact]
    public void A_resume_allows_one_attempt_now_without_forgetting_the_failures()
    {
        var s = new IBKRSessionCache();
        s.RecordFailure(); s.RecordFailure(); s.RecordFailure();
        s.AllowAttemptNow();
        Assert.True(s.MayAttemptAuth);
        Assert.Equal(3, s.ConsecutiveFailures);
        s.RecordFailure();                       // it failed again: straight back to a long wait
        Assert.False(s.MayAttemptAuth);
        Assert.Equal(TimeSpan.FromSeconds(480), IBKRSessionCache.CooldownFor(s.ConsecutiveFailures));
    }
}
