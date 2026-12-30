using Dapper;
using Npgsql;

namespace TradePro.Api.Endpoints;

/// <summary>
/// SHADOW_BOOKS_V1_TRADE_LOG (strategies/SHADOW_BOOKS_V1_TRADE_LOG.md): one trade
/// log for every recorded strategy. The nightly job replays each book from its
/// start and posts the whole book; the writing rules live here because they are
/// the table's:
///   - a new trade is inserted;
///   - an OPEN stored trade takes the replay's result (mark, then the exit);
///   - the entry, the signal date and every label never change, and a CLOSED
///     trade's result never changes: where the replay disagrees the stored row
///     is kept and one line goes to strategy_trade_revision;
///   - a stored trade the replay no longer produces is kept and flagged.
/// One book is one transaction. No route here places or prepares an order.
/// </summary>
public static class StrategyTradeEndpoints
{
    private const string Cols =
        "book, rule_version, symbol, side, kind, signal_date, entry_at, git_sha, " +
        "status, entry, exit, exit_at, exit_why, sessions, pct, excess_pct, mark, mark_date, " +
        "conditions_version, market_trend, volatility, day_type, sector_selloff, spy_state, spy_vol_third, " +
        "sector_trend, atr_pct, atr_third, stock_trend, earnings_near, gate_date, gate_on, forward";

    /// <summary>Never change once written.</summary>
    public static readonly string[] Frozen =
    {
        "side", "kind", "signal_date", "entry", "conditions_version", "market_trend", "volatility", "day_type",
        "sector_selloff", "spy_state", "spy_vol_third", "sector_trend", "atr_pct", "atr_third", "stock_trend",
        "earnings_near", "gate_date", "gate_on", "forward",
    };

    /// <summary>The entry gate: filled once when nothing is stored, frozen after that.</summary>
    public static readonly string[] Gate = { "gate_date", "gate_on" };

    /// <summary>Follow the replay while the trade is open; fixed once it is closed.</summary>
    public static readonly string[] Result =
    {
        "status", "exit", "exit_at", "exit_why", "sessions", "pct", "excess_pct", "mark", "mark_date",
    };

    /// <summary>Label columns a reader may filter on.</summary>
    public static readonly string[] Filters =
    {
        "market_trend", "volatility", "day_type", "sector_selloff", "spy_state", "spy_vol_third", "sector_trend",
        "atr_third", "stock_trend", "earnings_near", "status", "side", "kind", "symbol",
    };

    public sealed record Stored(string Book, string RuleVersion, int Inserted, int Updated, int Revisions, int Missing);

    /// <summary>Store one book's full replay in one transaction.</summary>
    public static async Task<Stored> StoreAsync(NpgsqlDataSource db, string book, string ruleVersion, string rowsJson)
    {
        await using var conn = await db.OpenConnectionAsync();
        await using var tx = await conn.BeginTransactionAsync();
        var p = new { book, rv = ruleVersion, rows = rowsJson, frozen = Frozen, result = Result, gate = Gate };

        var revisions = await conn.ExecuteAsync(@"
            WITH inc AS (
                SELECT * FROM jsonb_populate_recordset(NULL::strategy_trade, @rows::jsonb)
            )
            INSERT INTO strategy_trade_revision (trade_id, field, stored_value, replay_value)
            SELECT t.id, k.key, COALESCE(tj.j ->> k.key, 'null'), COALESCE(ij.j ->> k.key, 'null')
            FROM strategy_trade t
            JOIN inc i ON i.symbol = t.symbol AND i.entry_at = t.entry_at
            CROSS JOIN LATERAL (SELECT to_jsonb(t) AS j) tj
            CROSS JOIN LATERAL (SELECT to_jsonb(i) AS j) ij
            CROSS JOIN LATERAL jsonb_object_keys(ij.j) AS k(key)
            WHERE t.book = @book AND t.rule_version = @rv
              AND (k.key = ANY(@frozen) OR (t.status = 'closed' AND k.key = ANY(@result)))
              AND (tj.j -> k.key) IS DISTINCT FROM (ij.j -> k.key)
              -- A gate column with nothing stored is filled below, once. That is a first
              -- value, not a disagreement; a different value later is a revision as usual.
              AND NOT (k.key = ANY(@gate) AND t.gate_on IS NULL AND t.gate_date IS NULL)
            ON CONFLICT (trade_id, field, replay_value) DO NOTHING;", p, tx);

        // GATED_DIP_PAPER_V1 step 1: rows stored before the gate was computed carry no
        // gate. Fill it once, only where nothing is stored; a stored gate is never changed.
        await conn.ExecuteAsync(@"
            WITH inc AS (
                SELECT * FROM jsonb_populate_recordset(NULL::strategy_trade, @rows::jsonb)
            )
            UPDATE strategy_trade t SET gate_date = i.gate_date, gate_on = i.gate_on, updated_utc = NOW()
            FROM inc i
            WHERE t.book = @book AND t.rule_version = @rv AND i.symbol = t.symbol AND i.entry_at = t.entry_at
              AND t.gate_on IS NULL AND t.gate_date IS NULL AND i.gate_on IS NOT NULL;", p, tx);

        var updated = await conn.ExecuteAsync(@"
            WITH inc AS (
                SELECT * FROM jsonb_populate_recordset(NULL::strategy_trade, @rows::jsonb)
            )
            UPDATE strategy_trade t
            SET status = i.status, exit = i.exit, exit_at = i.exit_at, exit_why = i.exit_why, sessions = i.sessions,
                pct = i.pct, excess_pct = i.excess_pct, mark = i.mark, mark_date = i.mark_date, updated_utc = NOW()
            FROM inc i
            WHERE t.book = @book AND t.rule_version = @rv AND i.symbol = t.symbol AND i.entry_at = t.entry_at
              AND t.status = 'open'
              AND (t.status, t.exit, t.exit_at, t.exit_why, t.sessions, t.pct, t.excess_pct, t.mark, t.mark_date)
                  IS DISTINCT FROM
                  (i.status, i.exit, i.exit_at, i.exit_why, i.sessions, i.pct, i.excess_pct, i.mark, i.mark_date);", p, tx);

        var inserted = await conn.ExecuteAsync($@"
            INSERT INTO strategy_trade ({Cols})
            SELECT {Cols} FROM jsonb_populate_recordset(NULL::strategy_trade, @rows::jsonb)
            WHERE book = @book AND rule_version = @rv
            ON CONFLICT (book, rule_version, symbol, entry_at) DO NOTHING;", p, tx);

        // Present again after being missing: the flag comes off. Absent: kept and flagged.
        await conn.ExecuteAsync(@"
            WITH inc AS (
                SELECT * FROM jsonb_populate_recordset(NULL::strategy_trade, @rows::jsonb)
            )
            UPDATE strategy_trade t SET missing_in_replay = FALSE, updated_utc = NOW()
            FROM inc i
            WHERE t.book = @book AND t.rule_version = @rv AND t.missing_in_replay
              AND i.symbol = t.symbol AND i.entry_at = t.entry_at;", p, tx);
        var missing = await conn.ExecuteAsync(@"
            WITH inc AS (
                SELECT * FROM jsonb_populate_recordset(NULL::strategy_trade, @rows::jsonb)
            )
            UPDATE strategy_trade t SET missing_in_replay = TRUE, updated_utc = NOW()
            WHERE t.book = @book AND t.rule_version = @rv AND NOT t.missing_in_replay
              AND NOT EXISTS (SELECT 1 FROM inc i WHERE i.symbol = t.symbol AND i.entry_at = t.entry_at);", p, tx);

        await tx.CommitAsync();
        return new Stored(book, ruleVersion, inserted, updated, revisions, missing);
    }

    public static IEndpointRouteBuilder MapStrategyTradeUserEndpoints(this IEndpointRouteBuilder app)
    {
        // GET /api/strategy-trades?book=&from=&to=&forward=&<label>=<value>...
        // Rows of the trade log, oldest signal first, and the revisions logged against them.
        app.MapGet("/strategy-trades", async (HttpRequest req, string? book, DateOnly? from, DateOnly? to,
                                               bool? forward, int? limit, NpgsqlDataSource db) =>
        {
            var where = new List<string> { "TRUE" };
            var args = new DynamicParameters();
            if (!string.IsNullOrWhiteSpace(book)) { where.Add("book = @book"); args.Add("book", book.Trim()); }
            if (from is { } f) { where.Add("signal_date >= @from"); args.Add("from", f.ToDateTime(TimeOnly.MinValue)); }
            if (to is { } t) { where.Add("signal_date <= @to"); args.Add("to", t.ToDateTime(TimeOnly.MinValue)); }
            if (forward is { } fw) { where.Add("forward = @fw"); args.Add("fw", fw); }
            foreach (var col in Filters)        // a fixed list: the column name never comes from the caller
                if (req.Query.TryGetValue(col, out var v) && !string.IsNullOrWhiteSpace(v))
                {
                    where.Add($"{col} = @f_{col}");
                    args.Add($"f_{col}", v.ToString().Trim());
                }
            args.Add("lim", Math.Clamp(limit ?? 5000, 1, 20000));
            await using var conn = await db.OpenConnectionAsync();
            var rows = (await conn.QueryAsync($@"
                SELECT id, {Cols}, missing_in_replay, first_written_utc, updated_utc
                FROM strategy_trade WHERE {string.Join(" AND ", where)}
                ORDER BY signal_date, book, symbol LIMIT @lim;", args)).ToList();
            var books = (await conn.QueryAsync(@"
                SELECT book, rule_version, COUNT(*) AS trades,
                       COUNT(*) FILTER (WHERE forward) AS forward_trades,
                       COUNT(*) FILTER (WHERE missing_in_replay) AS missing_in_replay,
                       MIN(first_written_utc) AS first_written_utc, MAX(updated_utc) AS updated_utc
                FROM strategy_trade GROUP BY book, rule_version ORDER BY book, rule_version;")).ToList();
            var revisions = (await conn.QueryAsync(@"
                SELECT r.trade_id, t.book, t.symbol, t.entry_at, r.field, r.stored_value, r.replay_value, r.seen_utc
                FROM strategy_trade_revision r JOIN strategy_trade t ON t.id = r.trade_id
                ORDER BY r.seen_utc DESC LIMIT 200;")).ToList();
            return Results.Ok(new { generatedAtUtc = DateTime.UtcNow, count = rows.Count, rows, books, revisions });
        }).WithTags("StrategyTrades");
        return app;
    }

    public static IEndpointRouteBuilder MapStrategyTradeIngestEndpoints(this IEndpointRouteBuilder app)
    {
        var group = app.MapGroup("/ingest")
            .WithTags("StrategyTrades/Ingest")
            .RequireAuthorization(Auth.IngestTokenAuth.Policy);

        // POST /api/ingest/strategy-trades
        // Body: { book, rule_version, rows: [...] }: ONE book's full replay; keys are column names.
        group.MapPost("/strategy-trades", async (System.Text.Json.JsonElement payload, NpgsqlDataSource db) =>
        {
            if (payload.ValueKind != System.Text.Json.JsonValueKind.Object
                || !payload.TryGetProperty("book", out var b) || string.IsNullOrWhiteSpace(b.GetString())
                || !payload.TryGetProperty("rule_version", out var rv) || string.IsNullOrWhiteSpace(rv.GetString())
                || !payload.TryGetProperty("rows", out var rows)
                || rows.ValueKind != System.Text.Json.JsonValueKind.Array)
                return Results.BadRequest(new { error = "payload must be {book, rule_version, rows:[...]}" });
            var r = await StoreAsync(db, b.GetString()!.Trim(), rv.GetString()!.Trim(), rows.GetRawText());
            return Results.Ok(new { accepted = true, book = r.Book, rule_version = r.RuleVersion, inserted = r.Inserted,
                                    updated = r.Updated, revisions = r.Revisions, missing_in_replay = r.Missing });
        });
        return app;
    }
}
