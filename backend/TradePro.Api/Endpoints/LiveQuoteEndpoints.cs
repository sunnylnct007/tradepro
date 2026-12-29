using TradePro.Api.Providers.IBKR;

namespace TradePro.Api.Endpoints;

/// <summary>
/// Prices for contract IDs the caller already holds (LIVE_QUOTES_FAST_READ_V1
/// Part B, 24 Dec 2026). The live spread run used to read whole chains: four
/// reads a name, 40 strikes each, with a contract lookup for every strike not
/// in memory. This route looks nothing up. It takes stock and option contract
/// IDs, asks IBKR for their snapshots in batches of 50, and answers.
///
/// Every request goes through the one shared limiter; the market-data lines
/// are leased and handed back per batch by the client, as for a chain read.
/// </summary>
public static class LiveQuoteEndpoints
{
    public const int MaxPerRequest = 50;

    public sealed record LiveQuotesBody(long[]? Stocks, long[]? Options);

    public sealed record StockQuote(long ConId, decimal? Spot, string? SpotSource);

    public static IEndpointRouteBuilder MapLiveQuoteEndpoints(this IEndpointRouteBuilder app)
    {
        // POST /api/ibkr/live-quotes {"stocks":[conid…], "options":[conid…]}: at most 50 of each.
        app.MapPost("/ibkr/live-quotes", async (LiveQuotesBody body, IBKRClient ibkr, CancellationToken ct) =>
        {
            var stocks = (body.Stocks ?? Array.Empty<long>()).Where(c => c > 0).Distinct().ToArray();
            var options = (body.Options ?? Array.Empty<long>()).Where(c => c > 0).Distinct().ToArray();
            if (stocks.Length > MaxPerRequest || options.Length > MaxPerRequest)
                return Results.BadRequest(new { error = $"at most {MaxPerRequest} stocks and {MaxPerRequest} options a request" });
            var tooManyBefore = IBKRClient.Limiter?.TooMany ?? 0;
            var started = DateTime.UtcNow;

            var stockRows = new List<StockQuote>();
            string? error = null;
            if (stocks.Length > 0)
            {
                var parsed = IBKRResponseParser.ParseStockSnapshots(
                    await ibkr.GetSnapshotRawBatchAsync(stocks, "31,7635,7741", ct));
                // The first snapshot of a cold contract is IBKR's pre-flight and
                // carries no price. Ask once more, only when something is missing.
                if (NeedsSecondAsk(stocks, parsed))
                {
                    await Task.Delay(TimeSpan.FromSeconds(1.5), ct);
                    parsed = Merge(parsed, IBKRResponseParser.ParseStockSnapshots(
                        await ibkr.GetSnapshotRawBatchAsync(stocks, "31,7635,7741", ct)));
                }
                stockRows = StockRows(stocks, parsed);
            }

            IReadOnlyList<IBKROptionQuote> quotes = Array.Empty<IBKROptionQuote>();
            if (options.Length > 0)
            {
                var r = await ibkr.GetOptionSnapshotBatchAsync(options, ct);
                if (r.Error is null && ChainEndpoints.QuotesStillCold(r.Quotes))
                {
                    await Task.Delay(TimeSpan.FromSeconds(1.2), ct);
                    var again = await ibkr.GetOptionSnapshotBatchAsync(options, ct);
                    if (again.Error is null) r = again;
                }
                quotes = r.Quotes;
                error = r.Error;
            }

            var lim = IBKRClient.Limiter;
            var tooMany = (lim?.TooMany ?? 0) - tooManyBefore;
            return Results.Ok(new
            {
                stocks = stockRows,
                options = quotes.Select(q => new
                {
                    conId = q.ConId, bid = q.Bid, ask = q.Ask, last = q.Last, delta = q.Delta,
                    impliedVolPct = q.ImpliedVolPct, openInterest = q.OpenInterest,
                }),
                error,
                tooManyRequests = tooMany > 0,
                seconds = Math.Round((DateTime.UtcNow - started).TotalSeconds, 1),
                requests = Counts(lim),
            });
        });

        // GET /api/ibkr/request-counts: what this API has sent to IBKR since it started.
        app.MapGet("/ibkr/request-counts", () => Results.Ok(Counts(IBKRClient.Limiter)));
        return app;
    }

    private static object Counts(IbkrRequestLimiter? lim) => new
    {
        sent = lim?.Sent ?? 0, waited = lim?.Waited ?? 0, tooMany = lim?.TooMany ?? 0,
        perSecond = lim?.PerSecond ?? IbkrRequestLimiter.DefaultPerSecond,
        // Which IBKR routes the requests went to, busiest first: the answer to "who is sending".
        byKind = (lim?.ByKind() ?? Array.Empty<(string Kind, long Sent, long TooMany)>())
            .Select(k => new { kind = k.Kind, sent = k.Sent, tooMany = k.TooMany }).ToArray(),
    };

    /// <summary>True when any asked contract has no last trade yet.</summary>
    public static bool NeedsSecondAsk(IReadOnlyList<long> asked, IReadOnlyList<IBKRStockSnapshot> got)
    {
        var last = got.Where(g => g.Last is not null).Select(g => g.ConId).ToHashSet();
        return asked.Any(c => !last.Contains(c));
    }

    /// <summary>The second answer fills what the first lacked; a served field is never dropped.</summary>
    public static IReadOnlyList<IBKRStockSnapshot> Merge(IReadOnlyList<IBKRStockSnapshot> first, IReadOnlyList<IBKRStockSnapshot> second)
    {
        var by = first.ToDictionary(f => f.ConId, f => f);
        foreach (var s in second)
            by[s.ConId] = by.TryGetValue(s.ConId, out var f)
                ? new IBKRStockSnapshot(s.ConId, s.Last ?? f.Last, s.Mark ?? f.Mark, s.PriorClose ?? f.PriorClose)
                : s;
        return by.Values.ToList();
    }

    /// <summary>One row per asked contract, with the field the price came from. A
    /// prior close is named as one: the caller must not treat it as a live price.</summary>
    public static List<StockQuote> StockRows(IReadOnlyList<long> asked, IReadOnlyList<IBKRStockSnapshot> got)
    {
        var by = got.GroupBy(g => g.ConId).ToDictionary(g => g.Key, g => g.Last());
        return asked.Select(c =>
        {
            if (!by.TryGetValue(c, out var g)) return new StockQuote(c, null, null);
            var (spot, source) = ChainSpot.Pick(g.Last, g.Mark, g.PriorClose);
            return new StockQuote(c, spot, source);
        }).ToList();
    }
}
