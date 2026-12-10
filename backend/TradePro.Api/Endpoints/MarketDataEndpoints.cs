using TradePro.Api.Models;
using TradePro.Api.Providers;

namespace TradePro.Api.Endpoints;

public static class MarketDataEndpoints
{

    /// <summary>Why a candles request cannot be served, or null when it can. Pure — tested.</summary>
    public static string? CandleRefusal(string? provider, string interval, IMarketDataRegistry registry)
    {
        if (!string.IsNullOrWhiteSpace(provider)
            && !registry.AvailableProviders.Contains(provider.Trim(), StringComparer.OrdinalIgnoreCase))
            return $"provider '{provider}' is not a candles provider. The golden bar store is the only one "
                 + $"({string.Join(", ", registry.AvailableProviders)}); leave provider out. Yahoo is not served here.";
        try { TradePro.Api.Providers.BarCache.BarCacheStoreProvider.ResolveStorage(interval); }
        catch (ArgumentException ex)
        {
            return ex.Message + ". Weekly and monthly closes: the MCP tool get_price_panel (freq W or M), "
                 + "or ask for 1d and group the bars.";
        }
        return null;
    }
    public static IEndpointRouteBuilder MapMarketDataEndpoints(this IEndpointRouteBuilder app)
    {
        var group = app.MapGroup("/marketdata").WithTags("MarketData");

        group.MapGet("/providers", (IMarketDataRegistry registry) =>
            Results.Ok(new { providers = registry.AvailableProviders }));

        group.MapGet("/candles", async (
            string symbol,
            string? provider,
            string? interval,
            DateTime? from,
            DateTime? to,
            IMarketDataRegistry registry,
            CancellationToken ct) =>
        {
            if (string.IsNullOrWhiteSpace(symbol))
                return Results.BadRequest(new { error = "symbol is required" });

            var iv = interval ?? "1d";
            // A request the store cannot serve is the CALLER's error and says
            // why (10 Dec 2026: interval=1wk and provider=yfinance each threw
            // and came back as a bare 500, which an agent read as an outage).
            if (CandleRefusal(provider, iv, registry) is { } refusal)
                return Results.BadRequest(new { ok = false, error = refusal });
            var p = registry.Resolve(provider);
            var fromDate = from ?? DateTime.UtcNow.AddYears(-1);
            var toDate = to ?? DateTime.UtcNow;
            // One read path (docs/DATA_ARCHITECTURE.md): the series is exactly what
            // the resolved provider returned. The Postgres "fresher daily tail"
            // merge that used to be spliced onto Yahoo here was retired with the
            // Postgres bar table (step 4, 12 Nov 2026).
            var series = await p.GetCandlesAsync(symbol, iv, fromDate, toDate, ct);
            return Results.Ok(series);
        });

        // Historical earnings announcements for the PriceHistoryChart overlay.
        // Returns reported earnings only (EPS actual present); excludes upcoming.
        // Defaults to 5-year lookback (1825 days) — matches the chart default.
        // Empty on any failure so the chart degrades to "no markers" cleanly.
        group.MapGet("/earnings", async (
            string symbol,
            int? lookbackDays,
            YahooFinanceProvider yahoo,
            CancellationToken ct) =>
        {
            if (string.IsNullOrWhiteSpace(symbol))
                return Results.BadRequest(new { error = "symbol is required" });

            var days = lookbackDays is > 0 ? lookbackDays.Value : 1825;
            var markers = await yahoo.GetEarningsMarkersAsync(symbol, days, ct);

            // Serialise with snake_case field names to match the Python layer's
            // historical_earnings shape (date / eps_actual / eps_estimate / surprise_pct).
            var payload = markers.Select(m => new
            {
                date = m.Date,
                eps_actual = m.EpsActual,
                eps_estimate = m.EpsEstimate,
                surprise_pct = m.SurprisePct,
            });

            return Results.Ok(new
            {
                symbol,
                lookback_days = days,
                earnings = payload,
            });
        });

        // Insider purchase overlay for PriceHistoryChart. Only BUY transactions
        // are surfaced — insider sales are too noisy (10b5-1 auto-sell plans,
        // tax, diversification). "I" green chips on the chart at each buy date.
        // Default 365d lookback (insider data is recent by nature).
        group.MapGet("/insiders", async (
            string symbol,
            int? lookbackDays,
            YahooFinanceProvider yahoo,
            CancellationToken ct) =>
        {
            if (string.IsNullOrWhiteSpace(symbol))
                return Results.BadRequest(new { error = "symbol is required" });

            var days = lookbackDays is > 0 ? lookbackDays.Value : 365;
            var trades = await yahoo.GetInsiderBuysAsync(symbol, days, ct);

            var payload = trades.Select(t => new
            {
                date = t.Date,
                name = t.Name,
                title = t.Title,
                shares = t.Shares,
                value = t.Value,
            });

            return Results.Ok(new
            {
                symbol,
                lookback_days = days,
                trades = payload,
            });
        });

        // Corporate actions overlay (dividends + splits) for PriceHistoryChart.
        // Returns events oldest-first within lookbackDays (default 1825 d = 5y).
        // Dividends show as "D" chips, splits as "S" chips on the price chart.
        group.MapGet("/corporate-actions", async (
            string symbol,
            int? lookbackDays,
            YahooFinanceProvider yahoo,
            CancellationToken ct) =>
        {
            if (string.IsNullOrWhiteSpace(symbol))
                return Results.BadRequest(new { error = "symbol is required" });

            var days = lookbackDays is > 0 ? lookbackDays.Value : 1825;
            var actions = await yahoo.GetCorporateActionsAsync(symbol, days, ct);

            var payload = actions.Select(a => new
            {
                date = a.Date,
                type = a.Type,
                amount = a.Amount,
                ratio = a.Ratio,
            });

            return Results.Ok(new
            {
                symbol,
                lookback_days = days,
                actions = payload,
            });
        });

        return app;
    }
}
