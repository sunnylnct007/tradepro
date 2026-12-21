namespace TradePro.Api.Providers.IBKR;

/// <summary>
/// Runtime pause switch for ALL of TradePro's IBKR usage (bar harvester, daily
/// backfill, account-state push). IBKR allows only ONE active Web-API session per
/// account, so while TradePro holds + tickles the session the user CANNOT log into
/// the IBKR Client Portal for that same paper account. Pausing lets the user take
/// the session back (e.g. to reset the paper account / reconcile positions).
///
/// On PAUSE the pause endpoint also calls IBKRClient.LogoutAsync() to actively
/// release the brokerage session; the harvester/backfill then skip all IBKR calls
/// so nothing re-auths behind the user's back. RESUME clears the flag and the next
/// tick re-establishes the session. In-memory only (a pause is operator intent for
/// "right now", not a durable config) — an API restart clears it, harvesting resumes.
/// </summary>
public sealed class IBKRPauseState
{
    private volatile bool _paused;
    private long _untilTicks;   // 0 = no expiry (an operator pause holds until Resume)

    /// <summary>The longest a timed pause may run. A job that lends the session
    /// to the Gateway (NEWS_IBKR_V1 route B) must not be able to leave the paper
    /// lanes without a session if it crashes before it resumes.</summary>
    public const int MaxLeaseMinutes = 30;

    /// <summary>True while paused. A timed pause ends by itself at
    /// <see cref="PausedUntilUtc"/>: nothing has to call Resume.</summary>
    public bool Paused
    {
        get
        {
            if (!_paused) return false;
            var until = Interlocked.Read(ref _untilTicks);
            if (until != 0 && Now().Ticks >= until) { Resume(); return false; }
            return true;
        }
    }
    public DateTime? PausedAtUtc { get; private set; }
    public DateTime? PausedUntilUtc
    {
        get
        {
            var t = Interlocked.Read(ref _untilTicks);
            return _paused && t != 0 ? new DateTime(t, DateTimeKind.Utc) : null;
        }
    }
    public string? Reason { get; private set; }

    /// <summary>The clock, replaceable in tests.</summary>
    public Func<DateTime> Now { get; set; } = () => DateTime.UtcNow;

    public void Pause(string? reason, int? minutes = null)
    {
        PausedAtUtc = Now();
        Interlocked.Exchange(ref _untilTicks,
            minutes is > 0 ? PausedAtUtc.Value.AddMinutes(Math.Min(minutes.Value, MaxLeaseMinutes)).Ticks : 0);
        Reason = string.IsNullOrWhiteSpace(reason) ? "operator paused (free the IBKR portal)" : reason;
        _paused = true;
    }

    public void Resume()
    {
        _paused = false;
        Interlocked.Exchange(ref _untilTicks, 0);
        PausedAtUtc = null;
        Reason = null;
    }
}
