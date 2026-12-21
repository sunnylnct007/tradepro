using System.Text.Json;
using Dapper;
using Npgsql;

namespace TradePro.Api.Providers.IBKR;

/// <summary>Stored Gateway headlines for one name. <c>ReadAtUtc</c> null means
/// the name was never read over the Gateway.</summary>
public sealed record IBKRStoredNews(DateTimeOffset? ReadAtUtc, IReadOnlyList<IBKRNewsItem> Items);

/// <summary>One name in a Gateway push.</summary>
public sealed record IBKRNewsPushSymbol(string Symbol, IReadOnlyList<IBKRNewsItem> Items);

/// <summary>A parsed Gateway push. <c>Problem</c> set means nothing is stored.</summary>
public sealed record IBKRNewsPush(string? Problem, DateTimeOffset ReadAtUtc, string? Providers,
                                  IReadOnlyList<IBKRNewsPushSymbol> Symbols);

/// <summary>The last Gateway read and any "read now" request from the desk.</summary>
public sealed record IBKRNewsReadStatus(DateTimeOffset? RequestedAtUtc, DateTimeOffset? FinishedAtUtc, bool? Ok,
                                        string? Detail, int? Names, int? Headlines)
{
    /// <summary>How long the Mac has to pick a request up. Past this the
    /// request is dead: it must not fire hours later.</summary>
    public const int RequestLivesMinutes = 20;

    /// <summary>"pending", "expired" (the Mac did not pick it up) or "none".</summary>
    public string RequestState(DateTimeOffset now) =>
        RequestedAtUtc is null || (FinishedAtUtc is not null && FinishedAtUtc >= RequestedAtUtc) ? "none"
        : (now - RequestedAtUtc.Value).TotalMinutes > RequestLivesMinutes ? "expired" : "pending";
}

/// <summary>
/// NEWS_IBKR_V1 route B: headlines the Mac read over the Gateway before the
/// open (tradepro-news-ibkr-gateway) and pushed here. This is storage of what
/// IBKR served; no IBKR call is made from this class.
/// </summary>
public static class IBKRNewsStore
{
    /// <summary>A stored read older than this is not served as news. The read
    /// runs once before the open, so one day plus slack.</summary>
    public const int DefaultMaxAgeHours = 30;
    public const int KeepDays = 30;

    /// <summary>Null when the stored read may be served; otherwise why not.</summary>
    public static string? Judge(DateTimeOffset? readAtUtc, DateTimeOffset now, int maxAgeHours)
    {
        if (readAtUtc is null) return "this name has not been read over the Gateway";
        var age = now - readAtUtc.Value;
        return age.TotalHours > Math.Max(1, maxAgeHours)
            ? $"the Gateway headlines were last read at {readAtUtc.Value.UtcDateTime:yyyy-MM-dd HH:mm} UTC, {age.TotalHours:F0} hours ago (limit {Math.Max(1, maxAgeHours)})"
            : null;
    }

    public static IBKRNewsPush ParsePush(JsonElement payload, DateTimeOffset now)
    {
        IBKRNewsPush Bad(string why) => new(why, now, null, Array.Empty<IBKRNewsPushSymbol>());
        if (payload.ValueKind != JsonValueKind.Object) return Bad("payload must be a JSON object");
        if (!payload.TryGetProperty("symbols", out var syms) || syms.ValueKind != JsonValueKind.Array)
            return Bad("symbols must be a list");
        var readAt = now;
        if (payload.TryGetProperty("read_at_utc", out var ra) && ra.ValueKind == JsonValueKind.String
            && DateTimeOffset.TryParse(ra.GetString(), null, System.Globalization.DateTimeStyles.AssumeUniversal, out var parsed))
            readAt = parsed.ToUniversalTime();
        if (readAt > now.AddMinutes(5)) return Bad("read_at_utc is in the future");
        string? providers = payload.TryGetProperty("providers", out var pv) && pv.ValueKind == JsonValueKind.String
            ? pv.GetString() : null;

        static string? Str(JsonElement e, string k) =>
            e.TryGetProperty(k, out var v) && v.ValueKind == JsonValueKind.String && !string.IsNullOrWhiteSpace(v.GetString())
                ? v.GetString()!.Trim() : null;

        var outSyms = new List<IBKRNewsPushSymbol>();
        foreach (var s in syms.EnumerateArray())
        {
            if (s.ValueKind != JsonValueKind.Object) return Bad("each symbol must be an object");
            var sym = Str(s, "symbol")?.ToUpperInvariant();
            if (sym is null || sym.Length > 15 || !sym.All(ch => char.IsLetterOrDigit(ch) || ch is '.' or '-' or ' '))
                return Bad("a symbol is missing or not a ticker");
            var items = new List<IBKRNewsItem>();
            if (s.TryGetProperty("items", out var its) && its.ValueKind == JsonValueKind.Array)
                foreach (var it in its.EnumerateArray())
                {
                    if (it.ValueKind != JsonValueKind.Object) continue;
                    var id = Str(it, "id"); var headline = Str(it, "headline");
                    if (id is null || headline is null) continue;   // a row without an id cannot be deduplicated
                    DateTimeOffset? at = Str(it, "published_at") is { } t
                        && DateTimeOffset.TryParse(t, null, System.Globalization.DateTimeStyles.AssumeUniversal, out var p)
                        ? p.ToUniversalTime() : null;
                    items.Add(new IBKRNewsItem(id, Str(it, "source_code"), Str(it, "provider"),
                        headline.Length > 500 ? headline[..500] : headline, at, sym, null));
                }
            outSyms.Add(new IBKRNewsPushSymbol(sym, items));
        }
        return outSyms.Count == 0 ? Bad("no symbols in the push") : new IBKRNewsPush(null, readAt, providers, outSyms);
    }

    public static async Task<int> SaveAsync(NpgsqlDataSource db, IBKRNewsPush push, CancellationToken ct)
    {
        await using var conn = await db.OpenConnectionAsync(ct);
        await using var tx = await conn.BeginTransactionAsync(ct);
        var stored = 0;
        foreach (var s in push.Symbols)
        {
            foreach (var i in s.Items)
                stored += await conn.ExecuteAsync(@"
                    INSERT INTO ibkr_news_headlines (symbol, article_id, provider_code, provider, headline, published_at_utc)
                    VALUES (@symbol, @id, @code, @provider, @headline, @at)
                    ON CONFLICT (symbol, article_id) DO UPDATE SET
                        headline = EXCLUDED.headline, provider_code = EXCLUDED.provider_code,
                        provider = EXCLUDED.provider, published_at_utc = EXCLUDED.published_at_utc;",
                    new { symbol = s.Symbol, id = i.Id, code = i.SourceCode, provider = i.Provider,
                          headline = i.Headline, at = i.PublishedAt?.UtcDateTime }, tx);
            await conn.ExecuteAsync(@"
                INSERT INTO ibkr_news_reads (symbol, read_at_utc, headline_count, providers)
                VALUES (@symbol, @readAt, @n, @providers)
                ON CONFLICT (symbol) DO UPDATE SET
                    read_at_utc = EXCLUDED.read_at_utc, headline_count = EXCLUDED.headline_count,
                    providers = EXCLUDED.providers;",
                new { symbol = s.Symbol, readAt = push.ReadAtUtc.UtcDateTime, n = s.Items.Count, providers = push.Providers }, tx);
        }
        await conn.ExecuteAsync(
            "DELETE FROM ibkr_news_headlines WHERE COALESCE(published_at_utc, stored_at_utc) < NOW() - make_interval(days => @d);",
            new { d = KeepDays }, tx);
        await tx.CommitAsync(ct);
        return stored;
    }

    public static async Task<IBKRStoredNews> ReadAsync(NpgsqlDataSource db, string symbol, int limit, CancellationToken ct)
    {
        await using var conn = await db.OpenConnectionAsync(ct);
        var readAt = await conn.ExecuteScalarAsync<DateTime?>(
            "SELECT read_at_utc FROM ibkr_news_reads WHERE symbol = @symbol;", new { symbol });
        if (readAt is null) return new IBKRStoredNews(null, Array.Empty<IBKRNewsItem>());
        var rows = await conn.QueryAsync<(string Id, string? Code, string? Provider, string Headline, DateTime? At)>(@"
            SELECT article_id, provider_code, provider, headline, published_at_utc
            FROM ibkr_news_headlines WHERE symbol = @symbol
            ORDER BY published_at_utc DESC NULLS LAST LIMIT @limit;", new { symbol, limit });
        var items = rows.Select(r => new IBKRNewsItem(r.Id, r.Code, r.Provider, r.Headline,
            r.At is null ? null : new DateTimeOffset(DateTime.SpecifyKind(r.At.Value, DateTimeKind.Utc)), symbol, null)).ToList();
        return new IBKRStoredNews(new DateTimeOffset(DateTime.SpecifyKind(readAt.Value, DateTimeKind.Utc)), items);
    }

    private static DateTimeOffset? Utc(DateTime? d) =>
        d is null ? null : new DateTimeOffset(DateTime.SpecifyKind(d.Value, DateTimeKind.Utc));

    public static async Task<IBKRNewsReadStatus> StatusAsync(NpgsqlDataSource db, CancellationToken ct)
    {
        await using var conn = await db.OpenConnectionAsync(ct);
        var r = await conn.QueryFirstOrDefaultAsync<(DateTime? Req, DateTime? Fin, bool? Ok, string? Detail, int? Names, int? Headlines)>(
            "SELECT requested_at_utc, finished_at_utc, ok, detail, names, headlines FROM ibkr_news_read_status WHERE label = 'latest';");
        return new IBKRNewsReadStatus(Utc(r.Req), Utc(r.Fin), r.Ok, r.Detail, r.Names, r.Headlines);
    }

    public static async Task RequestAsync(NpgsqlDataSource db, CancellationToken ct)
    {
        await using var conn = await db.OpenConnectionAsync(ct);
        await conn.ExecuteAsync(@"
            INSERT INTO ibkr_news_read_status (label, requested_at_utc) VALUES ('latest', NOW())
            ON CONFLICT (label) DO UPDATE SET requested_at_utc = NOW();");
    }

    /// <summary>The job's outcome. Finishing also answers any request made before it.</summary>
    public static async Task FinishAsync(NpgsqlDataSource db, bool ok, string? detail, int? names, int? headlines, CancellationToken ct)
    {
        await using var conn = await db.OpenConnectionAsync(ct);
        await conn.ExecuteAsync(@"
            INSERT INTO ibkr_news_read_status (label, finished_at_utc, ok, detail, names, headlines)
            VALUES ('latest', NOW(), @ok, @detail, @names, @headlines)
            ON CONFLICT (label) DO UPDATE SET finished_at_utc = NOW(), ok = EXCLUDED.ok, detail = EXCLUDED.detail,
                names = EXCLUDED.names, headlines = EXCLUDED.headlines;",
            new { ok, detail = detail is { Length: > 600 } ? detail[..600] : detail, names, headlines });
    }
}
