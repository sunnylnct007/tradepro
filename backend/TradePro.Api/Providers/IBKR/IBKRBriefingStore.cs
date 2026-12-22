using Dapper;
using Npgsql;

namespace TradePro.Api.Providers.IBKR;

/// <summary>What the briefing endpoint answers: the live column, or the last
/// one IBKR served (route "stored", with when it was read and why the live
/// read failed), or a failure that names both.</summary>
public sealed record IBKRBriefingView(bool Ok, string? Reason, string Route, IBKRBriefing Briefing,
                                      DateTimeOffset? ReadAtUtc, string? Note);

/// <summary>
/// Keeps the last Briefing.com column IBKR served (NEWS_IBKR_V1). IBKR's
/// briefing read fails with 503 for stretches; a column read some hours ago,
/// shown with that time, is more use than "could not be read". It is never
/// shown as current: the view carries the read time and the live failure.
/// </summary>
public static class IBKRBriefingStore
{
    /// <summary>A stored column older than this is not served.</summary>
    public const int MaxAgeHours = 24;

    public static IBKRBriefingView Choose(IBKRBriefing live, IBKRBriefing? stored, DateTimeOffset? storedReadAtUtc,
                                          DateTimeOffset now)
    {
        if (live.Ok) return new(true, null, "web_api", live, now, null);
        if (stored is null || storedReadAtUtc is null)
            return new(false, $"{live.Reason ?? "no reason given"}; no earlier column is stored", "none", live, null, null);
        var age = now - storedReadAtUtc.Value;
        var at = $"{storedReadAtUtc.Value.UtcDateTime:yyyy-MM-dd HH:mm} UTC";
        if (age.TotalHours > MaxAgeHours)
            return new(false, $"{live.Reason ?? "no reason given"}; the stored column was read at {at}, " +
                              $"{age.TotalHours:F0} hours ago (limit {MaxAgeHours})", "none", live, storedReadAtUtc, null);
        return new(true, null, "stored", stored, storedReadAtUtc,
                   $"IBKR did not serve the column now ({live.Reason ?? "no reason given"}). " +
                   $"This is the column as read at {at}; a later one may exist.");
    }

    public static async Task SaveAsync(NpgsqlDataSource db, IBKRBriefing b, CancellationToken ct)
    {
        if (!b.Ok || string.IsNullOrWhiteSpace(b.Text)) return;
        await using var conn = await db.OpenConnectionAsync(ct);
        await conn.ExecuteAsync(@"
            INSERT INTO ibkr_news_briefing (label, title, body, provider, source_code, published_at_utc, read_at_utc)
            VALUES ('latest', @title, @body, @provider, @code, @at, NOW())
            ON CONFLICT (label) DO UPDATE SET title = EXCLUDED.title, body = EXCLUDED.body,
                provider = EXCLUDED.provider, source_code = EXCLUDED.source_code,
                published_at_utc = EXCLUDED.published_at_utc, read_at_utc = NOW();",
            new { title = b.Title, body = b.Text, provider = b.Provider, code = b.SourceCode,
                  at = b.PublishedAt?.UtcDateTime });
    }

    public static async Task<(IBKRBriefing? Briefing, DateTimeOffset? ReadAtUtc)> LoadAsync(NpgsqlDataSource db, CancellationToken ct)
    {
        await using var conn = await db.OpenConnectionAsync(ct);
        var r = await conn.QueryFirstOrDefaultAsync<(string? Title, string? Body, string? Provider, string? Code, DateTime? Pub, DateTime? Read)>(
            "SELECT title, body, provider, source_code, published_at_utc, read_at_utc FROM ibkr_news_briefing WHERE label = 'latest';");
        if (r.Body is null || r.Read is null) return (null, null);
        DateTimeOffset U(DateTime d) => new(DateTime.SpecifyKind(d, DateTimeKind.Utc));
        return (new IBKRBriefing(true, null, 200, r.Title, r.Body, r.Provider, r.Code, r.Pub is null ? null : U(r.Pub.Value)),
                U(r.Read.Value));
    }
}
