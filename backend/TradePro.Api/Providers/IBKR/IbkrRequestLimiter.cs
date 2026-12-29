namespace TradePro.Api.Providers.IBKR;

/// <summary>
/// ONE request limit for everything this API sends to IBKR (23 Dec 2026).
///
/// The 5-minute harvest, the health probes, the option capture, the paper
/// lanes and the live spread run all reach IBKR through this one client and
/// one login, and nothing spaced them. On 23 Dec IBKR answered "Too Many
/// Requests" to chain lookups at 15:06 UTC and to the sign-in itself around
/// 20:00 UTC. <see cref="IBKRMarketDataLines"/> limits open market-data
/// lines; it says itself that it is not a rate limiter.
///
/// Requests are spaced evenly: at 5 a second, one every 200 ms, in the order
/// they arrive. A caller waits its turn; nothing is dropped. Unsubscribes and
/// sign-in steps count too.
/// </summary>
public sealed class IbkrRequestLimiter
{
    public const double DefaultPerSecond = 5.0;

    private readonly object _gate = new();
    private readonly TimeSpan _gap;
    private DateTime _next = DateTime.MinValue;
    private long _sent;
    private long _waited;

    public IbkrRequestLimiter(double perSecond)
    {
        PerSecond = perSecond > 0 ? perSecond : DefaultPerSecond;
        _gap = TimeSpan.FromSeconds(1.0 / PerSecond);
    }

    public double PerSecond { get; }

    /// <summary>Requests let through since the API started.</summary>
    public long Sent => Interlocked.Read(ref _sent);

    /// <summary>How many of those had to wait for their turn.</summary>
    public long Waited => Interlocked.Read(ref _waited);

    private long _tooMany;

    /// <summary>"Too Many Requests" (HTTP 429) replies from IBKR since the API started.</summary>
    public long TooMany => Interlocked.Read(ref _tooMany);

    public void NoteTooMany() => Interlocked.Increment(ref _tooMany);

    /// <summary>Take the next free slot. Returns how long the caller must wait for it.</summary>
    public TimeSpan Reserve(DateTime nowUtc)
    {
        lock (_gate)
        {
            var at = _next > nowUtc ? _next : nowUtc;
            _next = at + _gap;
            Interlocked.Increment(ref _sent);
            var wait = at - nowUtc;
            if (wait > TimeSpan.Zero) Interlocked.Increment(ref _waited);
            return wait;
        }
    }

    // ── who is sending (29 Dec 2026) ──
    // With the bar harvest standing aside, 5,012 requests still reached IBKR during one
    // 20-minute spread run whose own count was 21. The total could not say which calls they
    // were, so each request is also counted by the kind of IBKR route it went to.
    private readonly System.Collections.Concurrent.ConcurrentDictionary<string, long[]> _byKind = new();

    /// <summary>The IBKR route with ids removed: "iserver/marketdata/snapshot", "iserver/secdef/info".</summary>
    public static string KindOf(Uri? uri)
    {
        var path = uri is null ? "" : (uri.IsAbsoluteUri ? uri.AbsolutePath : uri.OriginalString.Split('?')[0]);
        var parts = path.Split('/', StringSplitOptions.RemoveEmptyEntries)
            .SkipWhile(p => p is "v1" or "api")
            .Where(p => !p.Any(char.IsDigit))
            .Take(3).ToArray();
        return parts.Length == 0 ? "other" : string.Join('/', parts).ToLowerInvariant();
    }

    public void NoteKind(string kind, bool tooMany)
    {
        var c = _byKind.GetOrAdd(kind, _ => new long[2]);
        Interlocked.Increment(ref c[0]);
        if (tooMany) Interlocked.Increment(ref c[1]);
    }

    /// <summary>Requests and "Too Many Requests" replies by route since the API started, busiest first.</summary>
    public IReadOnlyList<(string Kind, long Sent, long TooMany)> ByKind() =>
        _byKind.Select(kv => (kv.Key, Interlocked.Read(ref kv.Value[0]), Interlocked.Read(ref kv.Value[1])))
               .OrderByDescending(x => x.Item2).ToList();

    public async Task WaitAsync(CancellationToken ct = default)
    {
        var wait = Reserve(DateTime.UtcNow);
        if (wait > TimeSpan.Zero) await Task.Delay(wait, ct);
    }
}
