using System.Text.Json;
using Dapper;
using Npgsql;

namespace TradePro.Api.Providers.IBKR;

/// <summary>One headline's score from the Mac's local model.</summary>
public sealed record IBKRNewsScore(string Symbol, string Id, string? About, string? Direction, double? Sentiment,
                                   bool? Material, string? Themes, string Model, string Prompt, DateTimeOffset? ScoredAtUtc);

/// <summary>
/// Headline scores pushed by tradepro-news-score. INFORMATION ONLY (owner,
/// 23 Dec 2026): served beside headlines for a reader; no verdict rule and no
/// order path reads this class. Storage only; no model is called here.
/// </summary>
public static class IBKRNewsScoreStore
{
    public const string Use = "information only: not tested against later price moves; no rule or order reads it";
    public const int MaxPerPush = 2000;

    public static (string? Problem, IReadOnlyList<IBKRNewsScore> Scores) ParsePush(JsonElement payload)
    {
        if (payload.ValueKind != JsonValueKind.Object || !payload.TryGetProperty("scores", out var arr)
            || arr.ValueKind != JsonValueKind.Array)
            return ("scores must be a list", Array.Empty<IBKRNewsScore>());
        if (arr.GetArrayLength() > MaxPerPush) return ($"at most {MaxPerPush} scores a push", Array.Empty<IBKRNewsScore>());
        string? S(JsonElement e, string k) => e.TryGetProperty(k, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString()?.Trim() : null;
        var list = new List<IBKRNewsScore>();
        foreach (var e in arr.EnumerateArray())
        {
            if (e.ValueKind != JsonValueKind.Object) return ("each score must be an object", Array.Empty<IBKRNewsScore>());
            var sym = S(e, "symbol")?.ToUpperInvariant(); var id = S(e, "id"); var model = S(e, "model"); var prompt = S(e, "prompt");
            if (string.IsNullOrEmpty(sym) || string.IsNullOrEmpty(id) || string.IsNullOrEmpty(model) || string.IsNullOrEmpty(prompt))
                return ("each score needs symbol, id, model and prompt", Array.Empty<IBKRNewsScore>());
            double? sent = e.TryGetProperty("sentiment", out var sv) && sv.ValueKind == JsonValueKind.Number ? sv.GetDouble() : null;
            if (sent is < -1 or > 1) return ($"sentiment for {sym} {id} is outside -1..1", Array.Empty<IBKRNewsScore>());
            bool? mat = e.TryGetProperty("material", out var mv) && mv.ValueKind is JsonValueKind.True or JsonValueKind.False ? mv.GetBoolean() : null;
            var themes = e.TryGetProperty("themes", out var tv) && tv.ValueKind == JsonValueKind.Array
                ? string.Join(",", tv.EnumerateArray().Where(t => t.ValueKind == JsonValueKind.String).Select(t => t.GetString()!.Trim()).Where(t => t.Length > 0).Take(4))
                : null;
            list.Add(new IBKRNewsScore(sym!, id!, S(e, "about"), S(e, "direction"), sent, mat, themes, model!, prompt!, null));
        }
        return (null, list);
    }

    public static async Task<int> SaveAsync(NpgsqlDataSource db, IReadOnlyList<IBKRNewsScore> scores, CancellationToken ct)
    {
        await using var conn = await db.OpenConnectionAsync(ct);
        await using var tx = await conn.BeginTransactionAsync(ct);
        var n = 0;
        foreach (var s in scores)
            n += await conn.ExecuteAsync(@"
                INSERT INTO ibkr_news_scores (symbol, article_id, about, direction, sentiment, material, themes, model, prompt, scored_at_utc)
                VALUES (@Symbol, @Id, @About, @Direction, @Sentiment, @Material, @Themes, @Model, @Prompt, NOW())
                ON CONFLICT (symbol, article_id) DO UPDATE SET about = EXCLUDED.about, direction = EXCLUDED.direction,
                    sentiment = EXCLUDED.sentiment, material = EXCLUDED.material, themes = EXCLUDED.themes,
                    model = EXCLUDED.model, prompt = EXCLUDED.prompt, scored_at_utc = NOW();", s, tx);
        // A score outlives its headline by nothing: the headline table is trimmed to 30 days.
        await conn.ExecuteAsync("DELETE FROM ibkr_news_scores WHERE scored_at_utc < NOW() - make_interval(days => 45);", transaction: tx);
        await tx.CommitAsync(ct);
        return n;
    }

    public static async Task<IReadOnlyList<IBKRNewsScore>> ReadAsync(NpgsqlDataSource db, string symbol, CancellationToken ct)
    {
        await using var conn = await db.OpenConnectionAsync(ct);
        var rows = await conn.QueryAsync<(string Id, string? About, string? Direction, double? Sentiment, bool? Material,
                                          string? Themes, string Model, string Prompt, DateTime At)>(@"
            SELECT article_id, about, direction, sentiment, material, themes, model, prompt, scored_at_utc
            FROM ibkr_news_scores WHERE symbol = @symbol;", new { symbol });
        return rows.Select(r => new IBKRNewsScore(symbol, r.Id, r.About, r.Direction, r.Sentiment, r.Material, r.Themes,
            r.Model, r.Prompt, new DateTimeOffset(DateTime.SpecifyKind(r.At, DateTimeKind.Utc)))).ToList();
    }
}
