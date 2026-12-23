using Dapper;
using Npgsql;

namespace TradePro.Api.Endpoints;

/// <summary>
/// PAPER_SPREAD_BOOK_V1 (strategies/PAPER_SPREAD_BOOK_V1.md): the forward record
/// of put spreads. The job on the nightly host decides every row; this only
/// stores and serves them. Three rules live here because they are the table's,
/// not the job's: an entry is never edited (ON CONFLICT DO NOTHING on the
/// spec's unique key), a session has one mark per spread, and an exit is
/// written once. A re-run therefore adds nothing (acceptance test 9).
/// No route here places, prepares or routes an order.
/// </summary>
public static class PaperSpreadBookEndpoints
{
    private const string EntryCols =
        "book_version, arm, also_control, signal, symbol, kind, entry_at_utc, expiry, dte, " +
        "short_strike, long_strike, width, spot, short_delta, short_iv, short_bid, short_ask, long_bid, long_ask, " +
        "credit_mid, credit_q25, credit_natural, iv_rank, iv_rank_readings, iv_low_1y, iv_high_1y, hv30, " +
        "next_earnings, earnings_basis, trend_label, spy_above_200d, sector, git_sha, iv_now, iv_source";
    private const string MarkCols =
        "spread_id, session, status, reason, short_bid, short_ask, long_bid, long_ask, spot, cost_mid, cost_q25, cost_natural";
    private const string ExitCols = "spread_id, exit, fill, closed_session, reason, pnl_share_of_width";

    public sealed record Book(string Version, List<dynamic> Spreads, List<dynamic> Marks, List<dynamic> Exits);
    public sealed record Stored(List<dynamic> Entered, int Marks, int Exits, int RankedLate = 0);

    /// <summary>Every row of one version of the book.</summary>
    public static async Task<Book> ReadAsync(NpgsqlDataSource db, string? version)
    {
        var v = string.IsNullOrWhiteSpace(version) ? "PAPER_SPREAD_BOOK_V1" : version.Trim();
        await using var conn = await db.OpenConnectionAsync();
        var spreads = (await conn.QueryAsync(
            $"SELECT id, {EntryCols}, ranked_late_utc FROM paper_spread_book WHERE book_version = @v ORDER BY entry_at_utc, id;",
            new { v })).ToList();
        var marks = (await conn.QueryAsync(@"
            SELECT m.spread_id, m.session, m.status, m.reason, m.short_bid, m.short_ask, m.long_bid, m.long_ask,
                   m.spot, m.cost_mid, m.cost_q25, m.cost_natural, m.marked_at_utc
            FROM paper_spread_mark m JOIN paper_spread_book b ON b.id = m.spread_id
            WHERE b.book_version = @v ORDER BY m.session, m.spread_id;", new { v })).ToList();
        var exits = (await conn.QueryAsync(@"
            SELECT x.spread_id, x.exit, x.fill, x.closed_session, x.reason, x.pnl_share_of_width
            FROM paper_spread_exit x JOIN paper_spread_book b ON b.id = x.spread_id
            WHERE b.book_version = @v ORDER BY x.closed_session, x.spread_id;", new { v })).ToList();
        return new Book(v, spreads, marks, exits);
    }

    /// <summary>Store new rows; a row already held is left exactly as it is.</summary>
    public static async Task<Stored> StoreAsync(NpgsqlDataSource db, System.Text.Json.JsonElement payload)
    {
        string? Rows(string name) =>
            payload.TryGetProperty(name, out var a) && a.ValueKind == System.Text.Json.JsonValueKind.Array
            && a.GetArrayLength() > 0 ? a.GetRawText() : null;

        await using var conn = await db.OpenConnectionAsync();
        await using var tx = await conn.BeginTransactionAsync();
        var entered = new List<dynamic>();
        int marks = 0, exits = 0;
        if (Rows("entries") is { } e)
            entered = (await conn.QueryAsync($@"
                INSERT INTO paper_spread_book ({EntryCols})
                SELECT {EntryCols} FROM jsonb_populate_recordset(NULL::paper_spread_book, @rows::jsonb)
                ON CONFLICT (book_version, symbol, expiry, arm) DO NOTHING
                RETURNING id, symbol, expiry, arm;", new { rows = e }, tx)).ToList();
        if (Rows("marks") is { } m)
            marks = await conn.ExecuteAsync($@"
                INSERT INTO paper_spread_mark ({MarkCols})
                SELECT {MarkCols} FROM jsonb_populate_recordset(NULL::paper_spread_mark, @rows::jsonb)
                ON CONFLICT (spread_id, session) DO NOTHING;", new { rows = m }, tx);
        if (Rows("exits") is { } x)
            exits = await conn.ExecuteAsync($@"
                INSERT INTO paper_spread_exit ({ExitCols})
                SELECT {ExitCols} FROM jsonb_populate_recordset(NULL::paper_spread_exit, @rows::jsonb)
                ON CONFLICT (spread_id, exit, fill) DO NOTHING;", new { rows = x }, tx);
        // A row filed UNRANKED because its volatility reading failed may be given its rank
        // ONCE, after the fact, and only while it has no result: the arm and the rank
        // fields change, the row says when, and nothing else on it is touched.
        var late = 0;
        if (Rows("late_ranks") is { } l)
            late = await conn.ExecuteAsync(@"
                UPDATE paper_spread_book b
                SET arm = r.arm, iv_rank = r.iv_rank, iv_rank_readings = r.iv_rank_readings, iv_low_1y = r.iv_low_1y,
                    iv_high_1y = r.iv_high_1y, iv_now = r.iv_now, iv_source = r.iv_source,
                    signal = COALESCE(r.signal, FALSE), ranked_late_utc = NOW()
                FROM jsonb_to_recordset(@rows::jsonb) AS r(id bigint, arm text, iv_rank numeric, iv_rank_readings int,
                     iv_low_1y numeric, iv_high_1y numeric, iv_now numeric, iv_source text, signal boolean)
                WHERE b.id = r.id AND b.arm = 'UNRANKED' AND b.ranked_late_utc IS NULL
                  AND r.arm IN ('RULE', 'CONTROL') AND r.iv_rank IS NOT NULL
                  AND NOT EXISTS (SELECT 1 FROM paper_spread_exit x WHERE x.spread_id = b.id);", new { rows = l }, tx);
        await tx.CommitAsync();
        return new Stored(entered, marks, exits, late);
    }

    public static IEndpointRouteBuilder MapPaperSpreadBookUserEndpoints(this IEndpointRouteBuilder app)
    {
        // GET /api/paper-spread-book?version=PAPER_SPREAD_BOOK_V1 — every row of the book.
        app.MapGet("/paper-spread-book", async (string? version, NpgsqlDataSource db) =>
        {
            var b = await ReadAsync(db, version);
            return Results.Ok(new { version = b.Version, generatedAtUtc = DateTime.UtcNow,
                                    spreads = b.Spreads, marks = b.Marks, exits = b.Exits });
        }).WithTags("PaperSpreadBook");
        return app;
    }

    public static IEndpointRouteBuilder MapPaperSpreadBookIngestEndpoints(this IEndpointRouteBuilder app)
    {
        var group = app.MapGroup("/ingest")
            .WithTags("PaperSpreadBook/Ingest")
            .RequireAuthorization(Auth.IngestTokenAuth.Policy);

        // POST /api/ingest/paper-spread-book
        // Body: { entries?: [...], marks?: [...], exits?: [...] }, each array of rows
        // whose keys are the column names. Rows already held are left as they are.
        group.MapPost("/paper-spread-book", async (System.Text.Json.JsonElement payload, NpgsqlDataSource db) =>
        {
            if (payload.ValueKind != System.Text.Json.JsonValueKind.Object)
                return Results.BadRequest(new { error = "payload must be {entries?, marks?, exits?, late_ranks?}" });
            var r = await StoreAsync(db, payload);
            return Results.Ok(new { accepted = true, entered = r.Entered, marks = r.Marks, exits = r.Exits,
                                    ranked_late = r.RankedLate });
        });
        return app;
    }
}
