using System.Collections.Concurrent;
using System.Text.Json;
using System.Text.RegularExpressions;
using Dapper;
using Npgsql;
using TradePro.Api.Providers.Finnhub;
using TradePro.Api.Providers.IBKR;
using TradePro.Api.Providers.Trading212;

namespace TradePro.Api.Endpoints;

public static class IntegrationsEndpoints
{
    // Short-TTL cache for the IG realised-history payload, keyed by the
    // requested day-window. IG's demo API enforces a tight per-app key
    // allowance (we have already tripped `exceeded-api-key-allowance`), and
    // anti-abuse can escalate to a 403 session block. The cockpit polls this
    // endpoint, so without a cache every client + refresh hammers IG. On a
    // throttle we serve the last GOOD payload (stale-but-truthful) rather than
    // an empty strip. See memory: IG anti-abuse / broker-session caching.
    private static readonly ConcurrentDictionary<int, (DateTime At, object Payload)> _igHistoryCache = new();
    private static readonly TimeSpan _igHistoryTtl = TimeSpan.FromSeconds(60);

    // ISO-4217 codes for the currencies our FX sleeves trade. Reference data
    // (not strategy config) — used purely to recognise a currency-pair shape
    // like "EURUSD" or "AUD/USD Mini" so a transaction can be tagged FX.
    private static readonly HashSet<string> _iso4217 = new(StringComparer.OrdinalIgnoreCase)
    {
        "USD","EUR","GBP","JPY","CHF","AUD","NZD","CAD","SEK","NOK","DKK",
        "SGD","HKD","ZAR","MXN","PLN","CZK","HUF","TRY","CNH",
    };

    // Asset class of an IG instrument NAME / description or a trading symbol.
    // Currency-pair shapes → "FX"; anything else with text → "EQUITY"; empty
    // → null (unattributed). This reads the instrument as broker data — the
    // same spirit as the frontend's exchangeOf() — it is NOT a hardcoded
    // strategy→class map. Catches both deals ("AUD/USD Mini") and the fee
    // rows whose description embeds the pair ("…FX Interest…AUD/USD Mini…").
    internal static string? AssetClassOf(string? s)
    {
        if (string.IsNullOrWhiteSpace(s)) return null;
        var u = s.ToUpperInvariant();
        // Options / barriers (IG "Weekly EURUSD 11800 PUT", "Daily … CALL") are
        // neither the equity-CFD desk (intraday_flat) nor the spot-FX desk
        // (ichimoku_fx_mr). Without this they fall through to EQUITY →
        // intraday_flat and inflate its loss (one EURUSD PUT was −£1,565).
        // Return null = unattributed so they're excluded from per-strategy P&L.
        if (Regex.IsMatch(u, @"\b(PUT|CALL)\b")) return null;
        if (Regex.IsMatch(u, @"\b[A-Z]{3}/[A-Z]{3}\b")) return "FX";
        var first = u.Split(' ', '\t', '-')[0];
        if (Regex.IsMatch(first, @"^[A-Z]{6}$")
            && _iso4217.Contains(first[..3]) && _iso4217.Contains(first[3..]))
            return "FX";
        return "EQUITY";
    }

    // A clean instrument label for per-symbol P&L grouping: the FX pair if
    // present (deals AND financing rows both mention it), else the company
    // name with IG's noise stripped ("(24 Hours)", commission/financing
    // suffixes). So "NVIDIA Corp (24 Hours) COMM …" and the matching deal
    // both group under "NVIDIA Corp".
    internal static string NormaliseInstrument(string? s)
    {
        if (string.IsNullOrWhiteSpace(s)) return "—";
        var fx = Regex.Match(s.ToUpperInvariant(), @"\b([A-Z]{3}/[A-Z]{3})\b");
        if (fx.Success) return fx.Groups[1].Value;
        var name = s;
        foreach (var marker in new[] { " (24 Hours)", " COMM", " converted at", " - FX Interest", " Commission", " Admin Fee", " Financing" })
        {
            var idx = name.IndexOf(marker, StringComparison.OrdinalIgnoreCase);
            if (idx > 0) name = name[..idx];
        }
        return name.Trim();
    }

    public static IEndpointRouteBuilder MapIntegrationsEndpoints(this IEndpointRouteBuilder app)
    {
        // Surfaces both T212 connections in one envelope — live (reads)
        // and demo (writes). The frontend uses this to render a single
        // "Reading from LIVE • Orders execute on DEMO" banner, and to
        // gate the Approve button on demo.authenticated being true.
        app.MapGet("/integrations/trading212/status",
            async (Trading212Client live, Trading212DemoClient demo,
                   CancellationToken ct) =>
            {
                var liveStatus = await live.GetStatusAsync(ct);
                var demoStatus = await demo.GetStatusAsync(ct);
                // Top-level fields mirror the legacy single-mode shape
                // (consumers reading `mode` / `authenticated` keep
                // working — they get the LIVE side, since reads are
                // the historical default). The `live` and `demo`
                // sub-objects are the new structured view.
                return Results.Ok(new
                {
                    liveStatus.Configured,
                    liveStatus.Mode,
                    liveStatus.Reachable,
                    liveStatus.Authenticated,
                    liveStatus.Detail,
                    liveStatus.RateLimitRemaining,
                    live = liveStatus,
                    demo = demoStatus,
                });
            });

        // Cached T212 instruments registry — loads from
        // /equity/metadata/instruments on first access, refreshes every
        // 24h. Honours the T212 1-req-per-50s rate limit by holding the
        // result in a singleton service and persisting to disk so a
        // restart doesn't wipe the cache.
        app.MapGet("/integrations/trading212/instruments",
            async (
                string? q,
                int? limit,
                Trading212InstrumentsService svc,
                CancellationToken ct) =>
            {
                if (!svc.IsEnabled)
                {
                    return Results.Ok(new
                    {
                        enabled = false,
                        message = "Trading212 integration is disabled. Set Trading212:Mode and credentials.",
                        cachedCount = 0,
                        items = Array.Empty<Trading212Instrument>(),
                    });
                }
                if (string.IsNullOrWhiteSpace(q))
                {
                    var all = await svc.GetAllAsync(ct);
                    return Results.Ok(new
                    {
                        enabled = true,
                        cachedCount = svc.CachedCount,
                        loadedAtUtc = svc.LoadedAtUtc,
                        items = all.Take(Math.Clamp(limit ?? 50, 1, 500)),
                    });
                }
                var hits = await svc.SearchAsync(q, Math.Clamp(limit ?? 25, 1, 100), ct);
                return Results.Ok(new
                {
                    enabled = true,
                    query = q,
                    cachedCount = svc.CachedCount,
                    loadedAtUtc = svc.LoadedAtUtc,
                    items = hits,
                });
            });

        // Open T212 positions with computed unrealised P&L per row
        // and totals. T212's currentPrice is included so the operator
        // can reconcile against the Yahoo close that drives our
        // indicators (handy when the two diverge after a corporate
        // action or a stale Yahoo bar). Also surfaces `mode` on
        // every response — `demo` for paper trading, `live` for real
        // money — so every consumer (UI, email, MCP) can show the
        // user which world they're looking at.
        // Account cash snapshot for the chosen account. Used on the
        // Portfolio header so the operator sees "free £49,500 ·
        // invested £500" before deciding to place an order. T212
        // Invest only — CFD (FX + leveraged) uses different endpoints
        // and is a follow-up task (#39 + cfd cash).

        // GET /api/integrations/ig/positions — IG demo/live open
        // positions. Authoritative source for the Mac strategy-seed
        // path so paper-fx starts with the broker's real position
        // counts, not the OMS-derived projection (which can drift).
        app.MapGet("/integrations/ig/positions", async (
            TradePro.Api.Providers.IG.IGClient ig,
            CancellationToken ct) =>
        {
            if (!ig.IsEnabled)
            {
                return Results.Ok(new
                {
                    enabled = false,
                    mode = "disabled",
                    positions = Array.Empty<object>(),
                });
            }
            var result = await ig.GetPositionsAsync(ct);
            // Pull the per-instrument CONTRACT SIZE (units-per-contract) from the
            // broker — golden source, not a hardcoded constant — to scale P&L to
            // money. /positions only carries lotSize (1 for FX), which is NOT the
            // multiplier, so the dollar pairs showed ~$0. Cached process-wide, so
            // this is one /markets call per epic per process, then free.
            var contractSize = new Dictionary<string, decimal?>();
            foreach (var p in result.Positions)
                if (!contractSize.ContainsKey(p.Epic))
                    contractSize[p.Epic] = await ig.GetContractSizeAsync(p.Epic, ct);
            // FX P&L comes out in the QUOTE currency (the pair's last 3 letters
            // for a CS.D.<6-char>.MINI.IP epic). Convert to USD via IG rates so a
            // JPY-quoted pair isn't shown as if its yen P&L were dollars.
            static string? QuoteCcy(string epic)
            {
                var parts = epic.Split('.');
                return parts.Length >= 4 && parts[2].Length == 6 ? parts[2][3..6] : null;
            }
            var usdRate = new Dictionary<string, decimal?>();
            foreach (var p in result.Positions)
            {
                var q = QuoteCcy(p.Epic);
                if (q != null && !usdRate.ContainsKey(q))
                    usdRate[q] = await ig.GetUsdRateAsync(q, ct);
            }
            var rows = result.Positions.Select(p =>
            {
                var signedQty = p.Direction == "SELL" ? -p.Size : p.Size;
                // Live mark = mid of the broker-provided bid/offer. P&L scales by
                // the broker's contractSize (units/contract); fall back to lotSize
                // then 1 so a missing size never zeroes the row. Same uniform shape
                // (currentPrice/unrealisedAbs/Pct) the desk reads for T212 → any
                // broker that fills FX plugs in identically. NOTE: P&L is in the
                // QUOTE currency; cross/account-ccy conversion is a follow-up.
                decimal? mid = (p.Bid is decimal b && p.Offer is decimal o) ? (b + o) / 2m : null;
                decimal lot = contractSize.GetValueOrDefault(p.Epic) ?? p.LotSize ?? 1m;
                var q = QuoteCcy(p.Epic);
                decimal rate = (q != null ? usdRate.GetValueOrDefault(q) : null) ?? 1m;
                decimal? unrealisedAbs = null, unrealisedPct = null;
                if (mid is decimal m && p.EntryLevel > 0m)
                {
                    // (price move) × size × contractSize → quote-ccy P&L; × rate → USD.
                    unrealisedAbs = (m - p.EntryLevel) * signedQty * lot * rate;
                    unrealisedPct = (m - p.EntryLevel) / p.EntryLevel * 100m
                                    * (p.Direction == "SELL" ? -1m : 1m);
                }
                return new
                {
                    ticker = p.Epic,                              // IG epic
                    quantity = signedQty,
                    averagePricePaid = (decimal?)p.EntryLevel,
                    currentPrice = mid,
                    unrealisedAbs,
                    unrealisedPct,
                    lotSize = p.LotSize,
                    contractSize = contractSize.GetValueOrDefault(p.Epic),
                    quoteCcy = q,
                    usdRate = q != null ? usdRate.GetValueOrDefault(q) : null,
                    instrumentName = p.InstrumentName,
                    dealId = p.DealId,
                };
            }).ToArray();
            return Results.Ok(new
            {
                enabled = true,
                mode = ig.BrokerLabel,
                count = rows.Length,
                positions = rows,
                error = result.Error,
            });
        });

        // POST /api/integrations/ig/positions/flatten — close (net to
        // flat) open IG deals. The duplicate-order bug left many stacked
        // EUR/USD deals; this nets them by closing each deal at market.
        // Body: { "symbol": "EURUSD" } to flatten one instrument, or
        // {} / no body to flatten ALL open IG deals. Mutating + broker-
        // facing, so it's behind the Firebase-auth /api group and the
        // UI gates it with a confirm. Returns a per-deal result so the
        // cockpit can show what closed and what didn't.
        app.MapPost("/integrations/ig/positions/flatten", async (
            TradePro.Api.Providers.IG.IGClient ig,
            FlattenRequest? body,
            CancellationToken ct) =>
        {
            if (!ig.IsEnabled)
            {
                return Results.BadRequest(new { error = "IG client is disabled" });
            }
            var symbol = body?.Symbol?.Trim().ToUpperInvariant();
            var dealId = body?.DealId?.Trim();
            var snapshot = await ig.GetPositionsAsync(ct);
            if (snapshot.Error is not null)
            {
                return Results.Json(new { error = $"could not read IG positions: {snapshot.Error}" }, statusCode: 502);
            }

            // Precedence: a specific dealId closes just that deal; else a
            // symbol closes every deal for that bare pair (CS.D.<pair>.*
            // regardless of contract size); else flatten everything.
            bool Matches(TradePro.Api.Providers.IG.IGPosition p)
            {
                if (!string.IsNullOrEmpty(dealId)) return p.DealId == dealId;
                if (string.IsNullOrEmpty(symbol)) return true;
                var epic = p.Epic.ToUpperInvariant();
                var parts = epic.Split('.');
                var pair = parts.Length >= 4 && (epic.StartsWith("CS.D.") || epic.StartsWith("IX.D."))
                    ? parts[2] : epic;
                return pair == symbol || epic.Contains(symbol);
            }

            var targets = snapshot.Positions.Where(Matches).ToArray();
            var details = new List<object>();
            int closed = 0, failed = 0;
            foreach (var p in targets)
            {
                if (string.IsNullOrEmpty(p.DealId))
                {
                    failed++;
                    details.Add(new { epic = p.Epic, ok = false, error = "no dealId" });
                    continue;
                }
                var r = await ig.CloseDealAsync(p.DealId, p.Direction, p.Size, ct);
                // CloseDealAsync only means IG ACCEPTED the close REQUEST and
                // returned a deal reference — it does NOT mean the position
                // actually closed. Confirm the deal so we report the truth
                // (e.g. weekend FX → "MARKET_CLOSED", position stays open).
                var ok = false;
                string? reason = r.StatusReason ?? r.Status;
                if (r.Status == "ACCEPTED" && r.DealReference is not null)
                {
                    var conf = await ig.ConfirmDealAsync(r.DealReference, ct);
                    ok = conf.Status == "ACCEPTED";
                    reason = ok ? null : (conf.StatusReason ?? conf.Status);
                }
                if (ok) closed++; else failed++;
                details.Add(new
                {
                    epic = p.Epic,
                    dealId = p.DealId,
                    direction = p.Direction,
                    size = p.Size,
                    ok,
                    dealReference = r.DealReference,
                    error = ok ? null : reason,
                });
            }
            return Results.Ok(new
            {
                symbol = symbol ?? "ALL",
                requested = targets.Length,
                closed,
                failed,
                details,
            });
        });

        // GET /api/integrations/cash-summary — cash across every
        // connected broker so the cockpit can render a single strip
        // (T212 demo · T212 live · IG demo · future IBKR …). Each
        // tile is independent; one broker down doesn't black out the
        // others. Always 200 with a status field per row so the UI
        // can render disabled/unreachable as info, not error.
        app.MapGet("/integrations/cash-summary", async (
            Trading212Client t212Live,
            Trading212DemoClient t212Demo,
            Trading212LiveCashCache t212LiveCache,
            Trading212DemoCashCache t212DemoCache,
            TradePro.Api.Providers.IG.IGClient ig,
            TradePro.Api.Providers.IBKR.IBKRClient ibkr,
            IConfiguration config,
            NpgsqlDataSource db,
            CancellationToken ct) =>
        {
            var rows = new List<object>();
            // Captured for the daily account-value snapshot (equity curve).
            var snap = new List<(string Broker, string? Ccy, decimal Value)>();

            // T212 LIVE — cash fetched via the live cache (TTL 30s) so the
            // cockpit's poll loop doesn't hammer T212's /account/cash bucket.
            // On 429 the cache serves the last good snapshot; on first call
            // it fetches fresh. When the live client is disabled we surface
            // the disabled slot so the UI knows it's wired and waiting.
            try
            {
                if (t212Live.IsEnabled)
                {
                    var liveCash = await t212LiveCache.GetAsync(ct);
                    rows.Add(new
                    {
                        broker = "T212_LIVE", label = "Trading 212 LIVE",
                        status = liveCash.Error is null ? "ok" : "down",
                        currency = TradePro.Api.Configuration.BrokerCurrencies.Resolve(config, "T212_LIVE", liveCash.Currency),
                        free = liveCash.Free, invested = liveCash.Invested,
                        total = liveCash.Total, openPnl = liveCash.Ppl,
                        mode = t212Live.Mode,
                        error = liveCash.Error,
                    });
                    if (liveCash.Error is null && liveCash.Total is { } liveTotal)
                        snap.Add(("T212_LIVE", TradePro.Api.Configuration.BrokerCurrencies.Resolve(config, "T212_LIVE", liveCash.Currency), liveTotal));
                }
                else
                {
                    rows.Add(new { broker = "T212_LIVE", label = "Trading 212 LIVE",
                        status = "disabled",
                        note = "Set TRADEPRO_T212_MODE=live + TRADEPRO_T212_API_KEY to enable." });
                }
            }
            catch (Exception ex)
            {
                rows.Add(new { broker = "T212_LIVE", label = "Trading 212 LIVE",
                    status = "down", error = ex.Message });
            }

            // T212 DEMO — algo's primary equity broker.
            try
            {
                if (t212Demo.IsEnabled)
                {
                    var cash = await t212DemoCache.GetAsync(ct);
                    rows.Add(new
                    {
                        broker = "T212_DEMO", label = "Trading 212 DEMO (algo equity)",
                        status = cash.Error is null ? "ok" : "down",
                        currency = TradePro.Api.Configuration.BrokerCurrencies.Resolve(config, "T212_DEMO", cash.Currency),
                        free = cash.Free, invested = cash.Invested,
                        total = cash.Total, openPnl = cash.Ppl,
                        error = cash.Error,
                    });
                    if (cash.Error is null && cash.Total is { } t212Total)
                        snap.Add(("T212_DEMO", TradePro.Api.Configuration.BrokerCurrencies.Resolve(config, "T212_DEMO", cash.Currency), t212Total));
                }
                else
                {
                    rows.Add(new { broker = "T212_DEMO", label = "Trading 212 DEMO (algo equity)",
                        status = "disabled",
                        note = "Set TRADEPRO_T212_DEMO_API_KEY to enable." });
                }
            }
            catch (Exception ex)
            {
                rows.Add(new { broker = "T212_DEMO", label = "Trading 212 DEMO (algo equity)",
                    status = "down", error = ex.Message });
            }

            // IG DEMO/LIVE — FX + equities + CFD. Sleeve for FX strategy.
            try
            {
                if (ig.IsEnabled)
                {
                    var cash = await ig.GetCashAsync(ct);
                    // "Are we making money" for IG = openPnl (IG's OWN running P&L
                    // on open positions — golden source, sane). We deliberately do
                    // NOT derive netSinceStart from (balance − deposit): IG demo
                    // accounts are funded with a huge notional and `deposit` isn't a
                    // real cost baseline, so it came out ~£9.9M (nonsense). Realised
                    // life-to-date P&L needs IG /history (roadmap), not the balance.
                    rows.Add(new
                    {
                        broker = ig.BrokerLabel,
                        label = $"IG {(ig.BrokerLabel.EndsWith("LIVE") ? "LIVE" : "DEMO")} (FX + equities)",
                        status = cash.Error is null ? "ok" : "down",
                        currency = TradePro.Api.Configuration.BrokerCurrencies.Resolve(config, ig.BrokerLabel, cash.Currency),
                        available = cash.Available,
                        balance = cash.Balance,
                        openPnl = cash.ProfitLoss,
                        error = cash.Error,
                    });
                    if (cash.Error is null && cash.Balance is { } igBal)
                        snap.Add((ig.BrokerLabel, TradePro.Api.Configuration.BrokerCurrencies.Resolve(config, ig.BrokerLabel, cash.Currency), igBal));
                }
                else
                {
                    rows.Add(new { broker = "IG", label = "IG (FX + equities)",
                        status = "disabled",
                        note = "Populate AWS Secrets Manager tradepro/ig + restart." });
                }
            }
            catch (Exception ex)
            {
                rows.Add(new { broker = "IG", label = "IG (FX + equities)",
                    status = "down", error = ex.Message });
            }

            // IBKR — OAuth2 Web API. Reports live enabled/disabled from the
            // client's IsEnabled gate (driven by the tradepro/ibkr secret +
            // IBKR:Mode). When enabled, pull cash/net-liquidation from the
            // ledger; when disabled, surface the slot so the UI sets the
            // expectation that it's wired + waiting on secrets.
            try
            {
                if (ibkr.IsEnabled)
                {
                    var cash = await ibkr.GetCashAsync(ct);
                    rows.Add(new
                    {
                        broker = ibkr.BrokerLabel,
                        label = $"IBKR {(ibkr.BrokerLabel.EndsWith("LIVE") ? "LIVE" : "PAPER")} (equities)",
                        status = cash.Error is null ? "ok" : "down",
                        currency = TradePro.Api.Configuration.BrokerCurrencies.Resolve(config, ibkr.BrokerLabel, cash.Currency),
                        free = cash.Cash,
                        total = cash.NetLiquidation,
                        openPnl = cash.UnrealizedPnl,
                        error = cash.Error,
                    });
                    if (cash.Error is null && cash.NetLiquidation is { } ibkrNlv)
                        snap.Add((ibkr.BrokerLabel, TradePro.Api.Configuration.BrokerCurrencies.Resolve(config, ibkr.BrokerLabel, cash.Currency), ibkrNlv));
                }
                else
                {
                    rows.Add(new
                    {
                        broker = "IBKR_PAPER",
                        label = "IBKR Paper (equities)",
                        status = "disabled",
                        note = "Populate AWS Secrets Manager tradepro/ibkr (set mode=paper|live) + restart.",
                    });
                }
            }
            catch (Exception ex)
            {
                rows.Add(new { broker = "IBKR", label = "IBKR (equities)",
                    status = "down", error = ex.Message });
            }

            // Persist today's account value per broker (equity-curve history).
            // Upsert keeps the LATEST value per day, so by EOD the row holds the
            // day's closing value. Best-effort — never fail the cash-summary read.
            if (snap.Count > 0)
            {
                try
                {
                    await using var conn = await db.OpenConnectionAsync(ct);
                    foreach (var (broker, ccy, value) in snap)
                    {
                        await conn.ExecuteAsync(@"
                            INSERT INTO account_value_history (broker, as_of_date, currency, total_value, captured_at_utc)
                            VALUES (@broker, (NOW() AT TIME ZONE 'UTC')::date, @ccy, @value, NOW())
                            ON CONFLICT (broker, as_of_date) DO UPDATE
                                SET total_value = EXCLUDED.total_value,
                                    currency = EXCLUDED.currency,
                                    captured_at_utc = NOW();",
                            new { broker, ccy, value = (double)value });
                    }
                }
                catch { /* non-fatal: the cash summary still returns */ }
            }

            return Results.Ok(new
            {
                utc = DateTime.UtcNow,
                brokers = rows,
            });
        });

        // GET /api/account-value/history?days=N — daily account value per
        // broker for the equity curve. Series starts when capture shipped
        // (we can't backfill un-stored history). Combined curve converts on
        // the read side; here we return per-broker raw value + currency.
        app.MapGet("/account-value/history", async (
            int? days,
            NpgsqlDataSource db,
            CancellationToken ct) =>
        {
            var window = Math.Clamp(days ?? 30, 1, 365);
            try
            {
                await using var conn = await db.OpenConnectionAsync(ct);
                var rows = (await conn.QueryAsync(@"
                    SELECT broker, as_of_date::text AS date, currency, total_value AS value
                    FROM account_value_history
                    WHERE as_of_date >= (NOW() AT TIME ZONE 'UTC')::date - @window
                    ORDER BY as_of_date ASC, broker ASC;",
                    new { window })).AsList();
                return Results.Ok(new { from = window, points = rows });
            }
            catch (Exception ex)
            {
                return Results.Ok(new { from = window, points = Array.Empty<object>(), error = ex.Message });
            }
        });

        // GET /api/integrations/ig/status — IG broker connectivity check.
        // GET /api/integrations/ig/history?days=7 — REALISED P&L from IG's own
        // closed-deal history (golden source; nets spread + financing). Answers
        // "what did we make on each day" — which the OMS can't (pre-2026-06-02
        // IG fills were booked at price 0; today the OMS holds ZERO IG fills).
        // Returns per-day totals, a per-STRATEGY split, and the raw transactions.
        //
        // Per-strategy attribution (the OMS can't help — it has no IG fills):
        //   1. read which strategies route to IG from strategy_broker_map,
        //   2. tag each transaction with an asset class from its instrument
        //      (FX vs EQUITY — broker data, not a hardcoded strategy map),
        //   3. derive each IG strategy's asset class from the symbols it has
        //      actually emitted (orders table); the lone IG strategy with no
        //      derivable symbols absorbs the remaining asset class.
        // This is config-driven: add an IG strategy and it attributes itself
        // as soon as it emits a recognisable symbol.
        app.MapGet("/integrations/ig/history", async (
            int? days,
            TradePro.Api.Providers.IG.IGClient ig,
            NpgsqlDataSource db,
            CancellationToken ct) =>
        {
            if (!ig.IsEnabled)
                return Results.Ok(new { enabled = false, byDay = Array.Empty<object>(), transactions = Array.Empty<object>() });
            var window = Math.Clamp(days ?? 7, 1, 90);

            // Serve a fresh-enough cached payload without touching IG at all.
            if (_igHistoryCache.TryGetValue(window, out var cached)
                && DateTime.UtcNow - cached.At < _igHistoryTtl)
                return Results.Ok(cached.Payload);

            var to = DateOnly.FromDateTime(DateTime.UtcNow);
            var from = to.AddDays(-window);
            var hist = await ig.GetTransactionHistoryAsync(from, to, ct);

            // IG throttled (or otherwise errored) AND we have a prior good
            // payload → serve that rather than flash an empty strip. The
            // realised P&L is closed-deal history; a 60-second-stale copy is
            // honest, an empty one is misleading.
            if ((hist.Error is not null || hist.Transactions.Count == 0)
                && _igHistoryCache.TryGetValue(window, out var stale))
                return Results.Ok(stale.Payload);

            // Realised P&L = TRADING transactions only. IG's full history also
            // carries account FUNDING (DEPO — e.g. the ~£10M demo deposit),
            // which is NOT P&L; summing it produced a nonsense £9.99M
            // "realised". Keep DEAL (trade P&L) + WITH (financing / commission /
            // admin costs on trades); exclude DEPO and any cash movement.
            bool IsTradingTxn(string? type) =>
                string.Equals(type, "DEAL", StringComparison.OrdinalIgnoreCase)
                || string.Equals(type, "WITH", StringComparison.OrdinalIgnoreCase);
            var realisedTxns = hist.Transactions.Where(t => IsTradingTxn(t.Type)).ToList();

            // Realised P&L per UTC date (only rows that carry a P&L).
            var byDay = realisedTxns
                .Where(t => t.Date is not null)
                .GroupBy(t => t.Date!.Length >= 10 ? t.Date![..10] : t.Date!)
                .Select(g => new { date = g.Key, realised = g.Sum(t => t.ProfitAndLoss), trades = g.Count() })
                .OrderBy(x => x.date)
                .ToArray();

            // ── per-strategy attribution ──────────────────────────────
            // assetClass → owning IG strategy. Built from config + emitted
            // symbols; never from a hardcoded strategy list.
            var classToStrategy = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            try
            {
                await using var conn = await db.OpenConnectionAsync(ct);
                // Strategies that route to an IG broker (config-driven).
                var igStrategies = (await conn.QueryAsync<string>(
                    "SELECT strategy_id FROM strategy_broker_map WHERE broker ILIKE 'IG%'"))
                    .ToList();
                // Each IG strategy's asset classes, derived from the distinct
                // symbols it has emitted (e.g. EURUSD → FX). Strategies that
                // have emitted nothing recognisable stay "unknown".
                var derived = new Dictionary<string, HashSet<string>>();
                foreach (var sid in igStrategies)
                {
                    var syms = await conn.QueryAsync<string>(
                        "SELECT DISTINCT symbol FROM orders WHERE strategy_name = @sid", new { sid });
                    var classes = syms.Select(AssetClassOf).Where(c => c is not null)
                        .Select(c => c!).ToHashSet(StringComparer.OrdinalIgnoreCase);
                    derived[sid] = classes;
                    foreach (var c in classes)
                        classToStrategy.TryAdd(c, sid);  // first claimant wins
                }
                // The lone IG strategy with no derivable symbols absorbs every
                // asset class no symbol-derived strategy claimed (here:
                // intraday_flat → EQUITY, since it has no OMS fills/orders).
                var unknownStrategies = derived.Where(kv => kv.Value.Count == 0)
                    .Select(kv => kv.Key).ToList();
                var seenClasses = hist.Transactions.Select(t => AssetClassOf(t.Instrument))
                    .Where(c => c is not null).Select(c => c!).ToHashSet(StringComparer.OrdinalIgnoreCase);
                var unclaimed = seenClasses.Where(c => !classToStrategy.ContainsKey(c)).ToList();
                if (unknownStrategies.Count == 1)
                    foreach (var c in unclaimed) classToStrategy.TryAdd(c, unknownStrategies[0]);
            }
            catch { /* attribution is best-effort; byDay/total still ship */ }

            string? StrategyFor(string? instrument)
            {
                var cls = AssetClassOf(instrument);
                return cls is not null && classToStrategy.TryGetValue(cls, out var sid) ? sid : null;
            }

            var byStrategy = realisedTxns
                .Select(t => new { t, sid = StrategyFor(t.Instrument), cls = AssetClassOf(t.Instrument) })
                .GroupBy(x => new { Strategy = x.sid ?? "unattributed", x.cls })
                .Select(g => new
                {
                    strategyId = g.Key.Strategy,
                    assetClass = g.Key.cls,
                    realised = g.Sum(x => x.t.ProfitAndLoss),
                    trades = g.Count(),
                })
                .OrderByDescending(x => Math.Abs(x.realised))
                .ToArray();

            // Per-desk, per-symbol GROSS → COST → NET (the trade-analysis core):
            // DEAL transactions = gross trade P&L; everything else (WITH:
            // financing, admin, commission) = cost. Net = gross + cost. So a
            // desk's churn shows as "gross ~0, big negative cost" per name.
            var byStrategySymbol = realisedTxns
                .Select(t => new {
                    t,
                    sid = StrategyFor(t.Instrument) ?? "unattributed",
                    sym = NormaliseInstrument(t.Instrument),
                    isDeal = string.Equals(t.Type, "DEAL", StringComparison.OrdinalIgnoreCase),
                })
                .GroupBy(x => new { x.sid, x.sym })
                .Select(g => new
                {
                    strategyId = g.Key.sid,
                    symbol = g.Key.sym,
                    gross = g.Where(x => x.isDeal).Sum(x => x.t.ProfitAndLoss),
                    cost = g.Where(x => !x.isDeal).Sum(x => x.t.ProfitAndLoss),
                    net = g.Sum(x => x.t.ProfitAndLoss),
                    trades = g.Count(x => x.isDeal),
                })
                .OrderBy(x => x.net)  // biggest losers first — what needs attention
                .ToArray();

            var payload = new
            {
                enabled = true,
                from = from.ToString("yyyy-MM-dd"),
                to = to.ToString("yyyy-MM-dd"),
                totalRealised = realisedTxns.Sum(t => t.ProfitAndLoss),
                byDay,
                byStrategy,
                byStrategySymbol,
                attributionBasis = "instrument asset-class → IG strategy (strategy_broker_map + emitted symbols); OMS has no IG fills",
                transactions = hist.Transactions.Take(200),
                error = hist.Error,
            };
            // Only cache a GOOD payload (no error, has rows) so a throttled
            // empty never becomes the served-stale copy.
            if (hist.Error is null && hist.Transactions.Count > 0)
                _igHistoryCache[window] = (DateTime.UtcNow, payload);
            return Results.Ok(payload);
        });

        app.MapGet("/integrations/ig/status", async (
            TradePro.Api.Providers.IG.IGClient ig,
            Microsoft.Extensions.Options.IOptions<TradePro.Api.Providers.IG.IGOptions> opts,
            CancellationToken ct) =>
        {
            if (!ig.IsEnabled)
            {
                // Disambiguate the failure so the operator doesn't have
                // to dig logs: report which specific IGOptions fields are
                // missing when IsEnabled is false. Mode/ApiKey/Username/
                // Password are required; any missing → disabled.
                var o = opts.Value;
                var missing = new List<string>();
                if (string.Equals(o.Mode, "disabled", StringComparison.OrdinalIgnoreCase)
                    || string.IsNullOrWhiteSpace(o.Mode)) missing.Add("Mode");
                if (string.IsNullOrWhiteSpace(o.ApiKey))   missing.Add("ApiKey");
                if (string.IsNullOrWhiteSpace(o.Username)) missing.Add("Username");
                if (string.IsNullOrWhiteSpace(o.Password)) missing.Add("Password");
                return Results.Ok(new
                {
                    enabled = false,
                    mode = string.IsNullOrWhiteSpace(o.Mode) ? "disabled" : o.Mode,
                    reachable = false,
                    missingConfig = missing,
                    note = missing.Count > 0
                        ? $"IG disabled — missing config: {string.Join(", ", missing)}. "
                        + $"Populate AWS Secrets Manager `tradepro/ig` and restart the api container."
                        : "IG disabled — populate AWS Secrets Manager `tradepro/ig` and restart.",
                });
            }
            try
            {
                var cash = await ig.GetCashAsync(ct);
                var ok = cash.Error is null;
                return Results.Ok(new
                {
                    enabled = true,
                    mode = ig.BrokerLabel,
                    reachable = ok,
                    authenticated = ok,
                    available = cash.Available,
                    balance = cash.Balance,
                    currency = cash.Currency,
                    error = cash.Error,
                });
            }
            catch (Exception ex)
            {
                return Results.Ok(new
                {
                    enabled = true,
                    mode = ig.BrokerLabel,
                    reachable = false,
                    authenticated = false,
                    error = ex.Message,
                });
            }
        });

        // GET /api/integrations/ibkr/status — IBKR broker connectivity
        // check. READ-ONLY: runs the full OAuth bring-up (token →
        // sso-sessions → tickle → ssodh/init → iserver/accounts) the moment
        // the tradepro/ibkr secret lands, and returns the visible accounts —
        // WITHOUT placing any order. Reuses the cached session (no per-call
        // re-auth; IBKR rate-limits that). When disabled it does NO network
        // call and reports {enabled:false, reason} so the operator can
        // confirm the dormant guard is intact before secrets are added.
        // On failure the verbatim IBKR error body (e.g. a 401/403 with the
        // IP/credential complaint) is surfaced so the operator can debug
        // against IBKR's error guide.
        // GET /api/integrations/ibkr/price-history?symbol=AAPL&period=1y&bar=1d
        // Central IBKR historical bars via the OAuth Web API — the SINGLE IBKR data
        // path. The Python bar_cache provider consumes THIS over HTTP (no duplicate
        // OAuth). FAIL-LOUD: an unresolved symbol / empty history returns an explicit
        // 502 + reason, NEVER an empty 200 — so the cockpit can FLAG the symbol
        // instead of silently showing "no data".
        // `startTime` (YYYYMMDD-HH:mm:ss) anchors the MOST-RECENT bar; IBKR then
        // returns `period` worth of bars BACKWARD from it. Without it every
        // request is measured from NOW, so INTRADAY HISTORY WAS UNREACHABLE:
        // asking for last May's 5m bars returned the most recent 1000 and the
        // provider correctly reported "none within the requested window".
        // That is why deep 5m coverage never accumulated (22 Aug 2026: median
        // 14 sessions across the tradeable universe, zero symbols with a year)
        // — the client supported the anchor all along; this endpoint just
        // never exposed it.
        app.MapGet("/integrations/ibkr/price-history", async (
            string symbol, string? period, string? bar, string? startTime,
            long? conid, string? barType, string? exchange,
            TradePro.Api.Providers.IBKR.IBKRClient ibkr, HttpContext http, CancellationToken ct) =>
        {
            if (string.IsNullOrWhiteSpace(symbol))
                return Results.BadRequest(new { error = "symbol is required" });
            var p = string.IsNullOrWhiteSpace(period) ? "1y" : period;
            var b = string.IsNullOrWhiteSpace(bar) ? "1d" : bar;
            // conid = one known contract (an option leg); symbol is then a label.
            // barType = Last | Bid | Ask | Midpoint.
            var r = await ibkr.GetPriceHistoryAsync(symbol, p, b, ct, startTime, conid, barType, exchange);
            if (r.Error is not null || r.Bars.Count == 0)
            {
                // 429 is IBKR's pacing limit, not a broken upstream: say so, so
                // the provider backs off instead of falling through to Yahoo.
                var status = r.HttpStatus == 429 ? 429 : 502;
                if (status == 429) http.Response.Headers["Retry-After"] = "15";
                return Results.Json(new
                {
                    symbol = symbol.ToUpperInvariant(), period = p, bar = b,
                    conid = r.ConId, error = r.Error ?? "no bars returned",
                    rateLimited = status == 429,
                    bars = Array.Empty<object>(),
                }, statusCode: status);
            }
            return Results.Ok(new
            {
                symbol = symbol.ToUpperInvariant(), period = p, bar = b, conid = r.ConId,
                count = r.Bars.Count,
                // epoch-ms UTC + OHLCV; the Python provider maps straight to the
                // bar_cache schema.
                bars = r.Bars.Select(x => new
                {
                    t = x.TimeMs, o = x.Open, h = x.High, l = x.Low, c = x.Close, v = x.Volume,
                }),
            });
        });

        // GET /api/integrations/ibkr/futures?symbols=ES,NQ — the listed contracts
        // per root, nearest first. Feed a conid to /price-history for its bars.
        app.MapGet("/integrations/ibkr/futures", async (
            string symbols, TradePro.Api.Providers.IBKR.IBKRClient ibkr, CancellationToken ct) =>
        {
            var roots = (symbols ?? "").Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries)
                .Select(x => x.ToUpperInvariant()).Distinct().ToList();
            if (roots.Count is 0 or > 30)
                return Results.BadRequest(new { error = "symbols: 1 to 30 futures roots, comma separated" });
            try
            {
                var (body, status) = await ibkr.GetFuturesRawAsync(roots, ct);
                if (status != 200)
                    return Results.Json(new { error = body.Length > 300 ? body[..300] : body, ibkrStatus = status },
                        statusCode: status == 429 ? 429 : 502);
                var found = TradePro.Api.Providers.IBKR.IBKRFutures.Parse(body);
                return Results.Ok(new
                {
                    contracts = found.Select(f => new { root = f.Root, conid = f.ConId, expiry = f.Expiry, lastTradingDay = f.LastTradingDay }),
                    notFound = roots.Where(r => found.All(f => f.Root != r)),
                });
            }
            catch (Exception ex) when (ex is not OperationCanceledException)
            {
                return Results.Json(new { error = ex.Message }, statusCode: 502);
            }
        });

        // GET /api/integrations/ibkr/quote?symbol=AAPL[&fields=31,84,86,...] —
        // live L1 + rich snapshot straight from IBKR (resolve symbol→conid via
        // secdef/search, then market-data snapshot). Default fields cover the
        // "latest orderbook/quote" set: last, bid/ask (+sizes), change, volume,
        // day range, 52w range, IV/IV-rank, dividend yield. Leverage IBKR's rich
        // data — this is the live-quote source for the desk + the MCP quote tool.
        app.MapGet("/integrations/ibkr/quote", async (
            string symbol, string? fields, long? conid_override,
            TradePro.Api.Providers.IBKR.IBKRClient ibkr,
            TradePro.Api.Providers.IBKR.IBKRMarketDataLines lines,
            TradePro.Api.Providers.YahooFinanceProvider yahoo,
            ILoggerFactory lf, CancellationToken ct) =>
        {
            var log = lf.CreateLogger("ibkr.quote");
            if (string.IsNullOrWhiteSpace(symbol))
                return Results.BadRequest(new { error = "symbol is required" });
            // 31=last 84=bid 86=ask 85=askSize 88=bidSize 82=changeAbs 83=change%
            // 87=avgVol 70=high 71=low 7295=open 7293=52wHigh 7294=52wLow
            // 7283=IV 7282=IVrank(52w) 7286=divYield
            var f = string.IsNullOrWhiteSpace(fields)
                ? "31,84,86,85,88,82,83,87,70,71,7295,7293,7294,7283,7282,7286"
                : fields;
            try
            {
                // conid_override: a London line must be quoted by contract id. The
                // symbol search prefers a US listing, and EQQQ and SGLN are also US
                // tickers of unrelated instruments (four-asset core, 20 Dec 2026).
                var conid = conid_override is > 0
                    ? conid_override
                    : await ibkr.ResolveConidAsync(symbol, "STK", ct);
                if (conid is null)
                    return Results.Json(new { symbol = symbol.ToUpperInvariant(), error = "symbol not found at IBKR (secdef/search)" }, statusCode: 404);
                // IBKR's snapshot endpoint SUBSCRIBES on the first call and only
                // returns fields on a subsequent one. A cold symbol comes back
                // with nothing but {conid, conidEx} — measured live on 2026-08-24
                // at 17:35 UTC, mid-session:
                //
                //   call 1 (cold)  -> snapshot keys = [conid, conidEx]
                //   call 2 (+3s)   -> live=True, last=91.91
                //
                // Without this retry the endpoint declares MARKET-DATA SESSION
                // UNAVAILABLE on the FIRST request for every symbol — which is
                // every first click a human makes — and sends them off to close
                // an IBKR portal that was never the problem. SPY looked fine only
                // because health probes keep it permanently warm, which is
                // exactly the kind of accident that makes a bug look like a
                // working feature.
                var raw = await ibkr.GetSnapshotRawAsync(conid.Value, f, ct);
                if (TradePro.Api.Providers.IBKR.IbkrLiveFeed.IsColdSnapshot(raw))
                {
                    await Task.Delay(TimeSpan.FromMilliseconds(1200), ct);
                    raw = await ibkr.GetSnapshotRawAsync(conid.Value, f, ct);
                }
                if (string.IsNullOrWhiteSpace(raw))
                    return Results.Json(new { symbol = symbol.ToUpperInvariant(), conid, error = "no snapshot (market data unavailable / not subscribed)" }, statusCode: 502);
                using var doc = System.Text.Json.JsonDocument.Parse(raw);
                var el = doc.RootElement.ValueKind == System.Text.Json.JsonValueKind.Array
                    ? doc.RootElement.EnumerateArray().FirstOrDefault()
                    : doc.RootElement;

                // Is this snapshot actually carrying a price? A 200 with a body
                // full of "N/A" is the most dangerous answer IBKR gives: it
                // looks exactly like success. That is precisely how the health
                // probe certified an all-day market-data outage as healthy on
                // 18 Aug (22a7dcc) — `"N/A" is not None` is True. The same
                // predicate now lives on this side of the wire, because the
                // knowledge existing in the Python probe did not stop the C#
                // endpoint from handing callers a confident empty quote.
                var last = IbkrQuoteFields.RealOrNull(el, "31");
                var bid = IbkrQuoteFields.RealOrNull(el, "84");
                var ask = IbkrQuoteFields.RealOrNull(el, "86");
                var live = last is not null || bid is not null || ask is not null;

                // WHY it is dark, not just THAT it is. The signature of a lost
                // market-data session is unambiguous and worth stating rather
                // than leaving the reader to infer it: the contract RESOLVED
                // (so auth and reference data are fine) while no field carries
                // a price. IBKR grants ONE market-data session per account, so
                // the usual cause is the IBKR portal, TWS, or another client —
                // including an MCP connector — holding it. Saying "market data
                // unavailable / not subscribed" instead sends the reader after
                // an entitlement problem that does not exist; that cost a full
                // trading day once already.
                // Two ways to have no live price, identical from the outside and
                // with completely different remedies. Telling them apart is the
                // whole job — reporting session contention pre-market sends the
                // reader to close a portal that was never the problem, which is
                // the same misdirection as the "not subscribed" wording this
                // replaced. IBKR itself distinguishes them: a "C"-prefixed value
                // IS the previous close, which means the feed is answering and
                // the market is simply shut.
                var lastRead = IbkrQuoteFields.Read(el, "31");
                var availability = el.TryGetProperty("6509", out var av) ? av.GetString() : null;

                // ONE classification of the feed, shared with every caller that must
                // say whether a mark can be trusted (IbkrLiveFeed.Classify).
                var feedState = TradePro.Api.Providers.IBKR.IbkrLiveFeed.Classify(el);
                string? state, reason;
                if (feedState == TradePro.Api.Providers.IBKR.LiveFeedState.Live)
                {
                    state = "live"; reason = null;
                }
                else if (feedState == TradePro.Api.Providers.IBKR.LiveFeedState.Closed)
                {
                    state = "closed";
                    reason = $"NO LIVE PRICE — the market is closed. IBKR is answering "
                           + $"normally and returned the PREVIOUS CLOSE ({lastRead.Value}), "
                           + "which it marks with a 'C' prefix. Nothing is wrong: there is no "
                           + "live print outside the session. This is NOT market-data session "
                           + "contention and there is no portal to close.";
                }
                else if (feedState == TradePro.Api.Providers.IBKR.LiveFeedState.Halted)
                {
                    state = "halted";
                    reason = $"NO LIVE PRICE — IBKR reports this instrument HALTED "
                           + $"(last {lastRead.Value}, 'H' prefixed).";
                }
                else
                {
                    // Contract resolved, and IBKR returned NOTHING at all — not even
                    // a close. Three causes share this signature and have had three
                    // different fixes in this repo, so the text states the FACTS and
                    // the discriminators instead of asserting one cause:
                    //   (a) our own line budget saturated (16 Sep) — `lines` below;
                    //   (b) IBKR serving empty fields and self-healing within the
                    //       hour (12 Sep, and 14:31Z–17:18Z on 11 Nov 2026 while
                    //       the budget peaked at 20/80 — NOT contention);
                    //   (c) another client holding the one market-data session.
                    // Until 11 Nov 2026 this branch LOGGED NOTHING: a dark feed left
                    // no trace unless a human happened to call the endpoint, and the
                    // 15-minute probe lane was the only record of a three-hour outage.
                    state = "dark";
                    var saturated = lines.PeakUtilisation >= 1.0;
                    reason = "NO LIVE PRICE — the contract RESOLVED at IBKR "
                           + $"(conid {conid}), so auth and reference data are fine, but IBKR "
                           + "returned no value at all, not even a previous close, while the "
                           + "market is open. Not an entitlement problem, not an auth problem. "
                           + $"Our market-data lines: {lines.InUse}/{lines.Max} in use, peak "
                           + $"{lines.HighWater.Peak}" + (saturated
                               ? " — SATURATED: this is us oversubscribing our own session."
                               : " — budget fine, so not our oversubscription.")
                           + " If this persists beyond an hour with the budget fine, suspect "
                           + "another client (portal, TWS, MCP connector) holding the account's "
                           + "single market-data session; if it clears by itself, it was IBKR."
                           + (string.IsNullOrWhiteSpace(availability)
                              ? "" : $" IBKR availability code: {availability}.");
                    log.LogWarning(
                        "IBKR quote DARK for {Symbol} (conid {Conid}): availability={Availability} "
                        + "lines {InUse}/{Max} peak {Peak} saturated={Saturated} "
                        + "auth={Auth} authStatusAt={AuthAt:o}",
                        symbol.ToUpperInvariant(), conid, availability ?? "-",
                        lines.InUse, lines.Max, lines.HighWater.Peak, saturated,
                        ibkr.LastAuthenticated, ibkr.LastAuthStatusAtUtc);
                }

                // IBKR first, Yahoo as a VISIBLE fallback (owner, 18 Dec 2026). Only
                // when IBKR is dark: a closed market already carries IBKR's own
                // previous close. It goes under its own key with its source and
                // age, and never into `quote`, so no reader can take a Yahoo price
                // for an IBKR one.
                object? fallback = null;
                if (state == "dark")
                {
                    try
                    {
                        using var cts = CancellationTokenSource.CreateLinkedTokenSource(ct);
                        cts.CancelAfter(TimeSpan.FromSeconds(6));
                        var y = await yahoo.GetLastPriceAsync(symbol, cts.Token);
                        fallback = y is null
                            ? new { source = "yahoo", ok = false, error = "Yahoo has no price for this symbol" }
                            : new
                            {
                                source = "yahoo", ok = true, last = y.Last,
                                asOf = y.MarketTimeUtc.ToString("o"),
                                ageSeconds = (long)Math.Max(0, (DateTime.UtcNow - y.MarketTimeUtc).TotalSeconds),
                                open = y.Open, dayHigh = y.DayHigh, dayLow = y.DayLow, previousClose = y.PreviousClose,
                                note = "Yahoo price, served because IBKR returned none. It can lag by up to "
                                     + "15 minutes and has no bid or ask: use it to check a level, not to time an order.",
                            };
                    }
                    catch (Exception ex) when (!ct.IsCancellationRequested)
                    {
                        fallback = new { source = "yahoo", ok = false, error = $"Yahoo could not be read: {ex.Message}" };
                    }
                }

                return Results.Ok(new
                {
                    symbol = symbol.ToUpperInvariant(), conid, fields = f,
                    // Provenance, so a caller can LABEL what it renders instead of
                    // presenting a quote of unknown age as current.
                    asOf = DateTime.UtcNow.ToString("o"),
                    source = "ibkr_snapshot",
                    live,
                    // state: live | closed | halted | dark. "closed" and "dark"
                    // both mean no live price and mean entirely different things.
                    marketData = new
                    {
                        state, reason, availability,
                        // The discriminator for a dark read, so the probe lane and
                        // the desk can LOG it instead of guessing at the cause.
                        lines = new { inUse = lines.InUse, max = lines.Max, peak = lines.HighWater.Peak },
                    },
                    // The previous close when that is all IBKR has. Useful, and
                    // explicitly NOT presented as `quote` — a caller has to ask
                    // for it by name rather than receive it where it would be
                    // mistaken for a live print.
                    previousClose = lastRead.How == IbkrQuoteFields.Marker.PreviousClose
                        ? lastRead.Value : null,
                    // Named for humans; null when absent rather than "N/A", so a
                    // consumer cannot render the provider's own "I don't have this"
                    // as if it were a number.
                    quote = live ? new { last, bid, ask } : null,
                    // Null unless IBKR is dark. Never merged into `quote`.
                    fallback,
                    // Pass the raw IBKR field map through — callers/LLM read the
                    // documented field ids; never fabricate a missing quote.
                    // UNCHANGED and always present: four consumers read this key
                    // (desk client, MCP tool, health probe, IV-rank), so the
                    // additions above are additive on purpose.
                    snapshot = el.Clone(),
                });
            }
            catch (Exception ex)
            {
                return Results.Json(new { symbol = symbol.ToUpperInvariant(), error = ex.Message }, statusCode: 500);
            }
        });

        // POST /api/integrations/ibkr/orders — CONTROLLED single market order to
        // the PAPER account, to validate the confirmed order path end-to-end
        // (auth → place → reply-confirm → real order id) BEFORE the daemon routes
        // through it. Guarded THREE ways: (1) IsEnabled, (2) the AllowOrders
        // kill-switch (403 when off), (3) the mode-resolved account (a paper
        // secret can only ever place to the paper account). Places exactly ONE
        // order and returns the FULL result — the real broker order id on
        // success, or the rejection reason. FAIL-LOUD: never a silent success.
        app.MapPost("/integrations/ibkr/orders", async (
            IBKROrderRequest req,
            TradePro.Api.Providers.IBKR.IBKRClient ibkr,
            Microsoft.Extensions.Options.IOptions<TradePro.Api.Providers.IBKR.IBKROptions> opts,
            ILoggerFactory lf, CancellationToken ct) =>
        {
            var log = lf.CreateLogger("IBKROrderTest");
            if (!ibkr.IsEnabled)
                return Results.Json(new { error = "IBKR disabled — populate tradepro/ibkr + restart" }, statusCode: 503);
            if (!ibkr.AllowOrders)
                return Results.Json(new
                {
                    error = ibkr.BlockedForLive
                        ? "REFUSED: this is a LIVE account. TradePro places NO orders to "
                        + "live, ever, and there is no setting that enables it. Enabling "
                        + "live placement requires a code change, a review and a deploy."
                        : "IBKR order placement is disabled (read-only kill-switch). "
                        + "Set IBKR:AllowOrders=true on the paper secret to enable.",
                    allowOrders = false, blockedForLive = ibkr.BlockedForLive,
                    mode = opts.Value.Mode, account = opts.Value.AccountId,
                }, statusCode: 403);
            if (req is null || string.IsNullOrWhiteSpace(req.Symbol)
                || string.IsNullOrWhiteSpace(req.Side) || req.Quantity <= 0)
                return Results.BadRequest(new { error = "symbol, side (BUY/SELL), quantity>0 required" });
            var side = req.Side.Trim().ToUpperInvariant();
            if (side is not ("BUY" or "SELL"))
                return Results.BadRequest(new { error = "side must be BUY or SELL" });
            var secType = string.IsNullOrWhiteSpace(req.SecType) ? "STK" : req.SecType!.Trim().ToUpperInvariant();
            log.LogWarning(
                "IBKR TEST ORDER: {Side} {Qty} {Sym} ({SecType}) → mode={Mode} account={Account}",
                side, req.Quantity, req.Symbol, secType, opts.Value.Mode, opts.Value.AccountId);
            // Conid given: place by contract id, no symbol search. Used for the
            // currency conversion inside the paper account (GBP.USD), where a
            // search by symbol could resolve the wrong pair or listing.
            var r = req.Conid is > 0
                ? await ibkr.PlaceMarketOrderConfirmedAsync(req.Conid.Value, side, req.Quantity, ct)
                : await ibkr.PlaceMarketOrderBySymbolAsync(req.Symbol, side, req.Quantity, secType, ct);
            var ok = r.Status == "ACCEPTED" && r.OrderId is not null;
            return Results.Json(new
            {
                placed = ok,
                orderId = r.OrderId,
                status = r.Status,
                reason = r.StatusReason,
                mode = opts.Value.Mode,
                account = opts.Value.AccountId,
                symbol = req.Symbol.ToUpperInvariant(), side, quantity = req.Quantity, secType,
            }, statusCode: ok ? 200 : 502);
        })
        .WithName("PlaceIBKRTestOrder");

        // POST /api/integrations/ibkr/orders/{orderId}/cancel — pull a working
        // order at the broker (DELETE /iserver/.../order/{id}). Behind the same
        // kill-switch. Broker is golden source, so cancelling here is the
        // authoritative action; the OMS row is reflected to CANCELLED afterwards.
        app.MapPost("/integrations/ibkr/orders/{orderId}/cancel", async (
            string orderId,
            TradePro.Api.Providers.IBKR.IBKRClient ibkr,
            CancellationToken ct) =>
        {
            if (!ibkr.IsEnabled)
                return Results.Json(new { error = "IBKR disabled" }, statusCode: 503);
            if (!ibkr.AllowOrders)
                return Results.Json(new { error = "read-only kill-switch (AllowOrders=false)" }, statusCode: 403);
            var r = await ibkr.CancelOrderAsync(orderId, ct);
            var ok = r.Status == "CANCELLED";
            return Results.Json(new { orderId, status = r.Status, reason = r.StatusReason },
                statusCode: ok ? 200 : 502);
        })
        .WithName("CancelIBKROrder");

        // GET /api/integrations/ibkr/probe-fields — WHICH field code carries what?
        //
        // The option field codes were guessed from a third-party client and the
        // code has said "NEEDING LIVE VERIFICATION" ever since: 7633 IV,
        // 7638 open interest. Measured 30 Aug: bid/ask (84/86) return fine on a
        // paper session while 7633/7638 return nothing across repeated primed
        // calls — so the session and entitlement work and the codes are the
        // suspect. This project already mistook 7282 for IV rank when it was
        // average volume, so guessing again is not an option.
        //
        // Read-only passthrough of the RAW snapshot for ONE conid, so a candidate
        // field code can be checked against a KNOWN answer (the MRVL Sep-18 195
        // put reads OI 2,472 / IV 57.2% through the live session).
        app.MapGet("/integrations/ibkr/probe-fields", async (
            long conid, string? fields, IBKRClient ibkr, CancellationToken ct) =>
        {
            var f = string.IsNullOrWhiteSpace(fields)
                ? "31,84,86,7283,7284,7285,7287,7289,7291,7293,7308,7309,7310,7311,7607,7633,7635,7636,7637,7638,7639,7741"
                : fields;
            // Primed: the snapshot SUBSCRIBES, so a single read reports absence
            // that is really just earliness — the whole reason this exists.
            string? raw = null;
            for (var i = 0; i < 4; i++)
            {
                raw = await ibkr.GetSnapshotRawAsync(conid, f, ct);
                if (raw is not null && raw.Contains("\"7", StringComparison.Ordinal)) break;
                await Task.Delay(700, ct);
            }
            return Results.Ok(new
            {
                conid, fieldsRequested = f, raw,
                note = "Raw IBKR response. A field code absent from `raw` was NOT served — "
                     + "which is different from being served empty.",
            });
        })
        .WithName("ProbeIBKRFields");

        // GET /api/integrations/ibkr/probe-news — does THIS session serve news?
        //
        // Read-only. With no `path` it tries a fixed list of candidate paths
        // for one symbol and returns each raw answer; with `path` it tries
        // that one (news / fundamentals prefixes only, see the client guard).
        // A 404 or an empty body means "not served on this path", never "IBKR
        // has no news".
        app.MapGet("/integrations/ibkr/probe-news", async (
            IBKRClient ibkr,
            Microsoft.Extensions.Options.IOptions<TradePro.Api.Providers.IBKR.IBKROptions> opts,
            CancellationToken ct,
            string? symbol, string? path, int maxChars = 3000) =>
        {
            var sym = string.IsNullOrWhiteSpace(symbol) ? "AAPL" : symbol.Trim().ToUpperInvariant();
            maxChars = Math.Clamp(maxChars, 200, 20000);
            long? conid = null;
            string? conidError = null;
            try { conid = await ibkr.ResolveConidAsync(sym, "STK", ct); }
            catch (Exception ex) { conidError = ex.Message; }
            var c = conid?.ToString() ?? "0";
            var paths = !string.IsNullOrWhiteSpace(path)
                ? new[] { path!.Replace("{conid}", c, StringComparison.OrdinalIgnoreCase) }
                : new[]
                {
                    "iserver/news/sources",
                    "iserver/news/briefing",
                    "iserver/news/top",
                    "iserver/news/portfolio",
                    $"iserver/news?conid={c}",
                    $"iserver/news/{c}",
                    "news/sources",
                    "news/briefing",
                    "news/top",
                    $"news/{c}",
                    "news2/meta?bundle=true",
                    $"news2/search?query=conid:{c}&lang=en&tzone=",
                    $"fundamentals/landing/{c}?widgets=news",
                    $"fundamentals/news/{c}",
                    $"iserver/fundamentals/{c}/news",
                    "fyi/unreadnumber",
                    "fyi/settings",
                };
            var results = new List<object>();
            foreach (var p in paths)
            {
                var r = await ibkr.GetNewsProbeRawAsync(p, maxChars, ct);
                results.Add(new { path = p, httpStatus = r.HttpStatus, error = r.Error,
                                  bodyChars = r.Body?.Length ?? 0, body = r.Body });
            }
            return Results.Ok(new
            {
                enabled = ibkr.IsEnabled,
                account = opts.Value.IsLiveMode ? "LIVE" : "PAPER",
                symbol = sym, conid, conidError,
                note = "Raw IBKR answers. A 404 or empty body means this path is not served on "
                     + "this session; it does not mean IBKR has no news.",
                results,
                fetchedAtUtc = DateTimeOffset.UtcNow,
            });
        })
        .WithName("ProbeIBKRNews");

        // GET /api/integrations/ibkr/news/{symbol} — IBKR headlines for one
        // name (NEWS_IBKR_V1). ok=false always carries a reason; an empty list
        // with ok=true means IBKR was read and had nothing. `fresh=true` asks
        // IBKR even when the route was marked down a moment ago.
        app.MapGet("/integrations/ibkr/news/{symbol}", async (
            string symbol, IBKRClient ibkr, Npgsql.NpgsqlDataSource db,
            Microsoft.Extensions.Options.IOptions<TradePro.Api.Providers.IBKR.IBKROptions> opts,
            CancellationToken ct, int limit = 20, bool fresh = false, int? maxAgeHours = null) =>
        {
            var sym = (symbol ?? "").Trim().ToUpperInvariant();
            var account = opts.Value.IsLiveMode ? "LIVE" : "PAPER";
            object Fail(string reason, long? conid, int status) => new
            {
                ok = false, reason, source = "ibkr", symbol = sym, conid, httpStatus = status, account,
                count = 0, items = Array.Empty<object>(), fetchedAtUtc = DateTimeOffset.UtcNow,
            };
            if (sym.Length is 0 or > 15 || !sym.All(ch => char.IsLetterOrDigit(ch) || ch is '.' or '-' or ' '))
                return Results.BadRequest(Fail("symbol must be letters, digits, '.', '-' or a space", null, 0));
            // Route A, the Web API. When it fails, route B: the headlines the
            // Mac read over the Gateway before the open and stored. A stored
            // read older than the limit is not served as news: it fails with
            // both reasons.
            long? conid = null;
            string webReason; var webStatus = 0;
            try
            {
                conid = await ibkr.ResolveConidAsync(sym, "STK", ct);
                if (conid is null) webReason = "IBKR has no contract id for this symbol";
                else
                {
                    var r = await ibkr.GetNewsAsync(conid.Value, limit, fresh, ct);
                    if (r.Ok)
                        return Results.Ok(new
                        {
                            ok = true, reason = (string?)null, source = "ibkr", route = "web_api", symbol = sym, conid,
                            httpStatus = r.HttpStatus, account, count = r.Items.Count, items = r.Items,
                            fetchedAtUtc = DateTimeOffset.UtcNow,
                        });
                    webReason = r.Reason ?? "failed"; webStatus = r.HttpStatus;
                }
            }
            catch (Exception ex) { webReason = "the Web API could not be read: " + ex.Message; }

            IBKRStoredNews stored;
            try { stored = await IBKRNewsStore.ReadAsync(db, sym, Math.Clamp(limit, 1, 100), ct); }
            catch (Exception ex) { return Results.Ok(Fail($"{webReason}; the stored Gateway headlines could not be read: {ex.Message}", conid, webStatus)); }
            var verdict = IBKRNewsStore.Judge(stored.ReadAtUtc, DateTimeOffset.UtcNow, maxAgeHours ?? IBKRNewsStore.DefaultMaxAgeHours);
            if (verdict is not null) return Results.Ok(Fail($"{webReason}; {verdict}", conid, webStatus));
            return Results.Ok(new
            {
                ok = true, reason = (string?)null, source = "ibkr", route = "gateway", symbol = sym, conid,
                httpStatus = webStatus, account = "PAPER", count = stored.Items.Count, items = stored.Items,
                readAtUtc = stored.ReadAtUtc,
                note = $"IBKR headlines read over the Gateway at {stored.ReadAtUtc:yyyy-MM-dd HH:mm} UTC; newer ones are not included. The Web API did not serve them ({webReason}).",
                fetchedAtUtc = DateTimeOffset.UtcNow,
            });
        })
        .WithName("IBKRNewsForSymbol");

        // GET /api/integrations/ibkr/news-scores/{symbol} — the Mac model's
        // scores for stored headlines, keyed by headline id. Information only.
        app.MapGet("/integrations/ibkr/news-scores/{symbol}", async (string symbol, Npgsql.NpgsqlDataSource db, CancellationToken ct) =>
        {
            var sym = (symbol ?? "").Trim().ToUpperInvariant();
            try
            {
                var rows = await IBKRNewsScoreStore.ReadAsync(db, sym, ct);
                return Results.Ok(new
                {
                    ok = true, reason = (string?)null, symbol = sym, use = IBKRNewsScoreStore.Use, count = rows.Count,
                    items = rows.Select(r => new { id = r.Id, about = r.About, direction = r.Direction, sentiment = r.Sentiment,
                                                   material = r.Material, themes = r.Themes, model = r.Model, prompt = r.Prompt,
                                                   scoredAtUtc = r.ScoredAtUtc }),
                });
            }
            catch (Exception ex) when (!ct.IsCancellationRequested)
            {
                return Results.Ok(new { ok = false, reason = "the stored scores could not be read: " + ex.Message, symbol = sym,
                                        use = IBKRNewsScoreStore.Use, count = 0, items = Array.Empty<object>() });
            }
        })
        .WithName("IBKRNewsScoresForSymbol");

        // GET /api/integrations/ibkr/news-read — how the last Gateway headline
        // read ended, and whether a "read now" request is waiting for the Mac.
        static object NewsReadView(IBKRNewsReadStatus st) => new
        {
            request = st.RequestState(DateTimeOffset.UtcNow), requestedAtUtc = st.RequestedAtUtc,
            requestLivesMinutes = IBKRNewsReadStatus.RequestLivesMinutes,
            lastRun = st.FinishedAtUtc is null ? null : new
            {
                finishedAtUtc = st.FinishedAtUtc, ok = st.Ok, detail = st.Detail, names = st.Names, headlines = st.Headlines,
            },
        };
        app.MapGet("/integrations/ibkr/news-read", async (Npgsql.NpgsqlDataSource db, CancellationToken ct) =>
            Results.Ok(NewsReadView(await IBKRNewsStore.StatusAsync(db, ct))))
        .WithName("IBKRNewsReadStatus");

        // POST /api/integrations/ibkr/news-read/request — the desk's "read now"
        // button. It only leaves a request: the Mac job polls for it, applies
        // its own US-session check, and reports back.
        app.MapPost("/integrations/ibkr/news-read/request", async (Npgsql.NpgsqlDataSource db, CancellationToken ct) =>
        {
            await IBKRNewsStore.RequestAsync(db, ct);
            return Results.Ok(NewsReadView(await IBKRNewsStore.StatusAsync(db, ct)));
        })
        .WithName("IBKRNewsReadRequest");

        // GET /api/integrations/ibkr/market-news?category=briefing|top|portfolio
        // briefing = the Briefing.com market column (full text); top = IBKR's
        // top headlines; portfolio = headlines for the PAPER session's holdings.
        app.MapGet("/integrations/ibkr/market-news", async (
            IBKRClient ibkr, Npgsql.NpgsqlDataSource db, CancellationToken ct, string? category, int limit = 30) =>
        {
            var cat = string.IsNullOrWhiteSpace(category) ? "briefing" : category.Trim().ToLowerInvariant();
            if (cat == "briefing")
            {
                // IBKR's briefing read fails for stretches. The last column it
                // served is kept and shown with its read time; a store fault
                // must not hide a good live read, nor turn a failure into a 500.
                var live = await ibkr.GetNewsBriefingAsync(ct);
                IBKRBriefing? kept = null; DateTimeOffset? keptAt = null;
                try
                {
                    if (live.Ok) await IBKRBriefingStore.SaveAsync(db, live, ct);
                    else (kept, keptAt) = await IBKRBriefingStore.LoadAsync(db, ct);
                }
                catch (Exception) when (!ct.IsCancellationRequested) { }
                var v = IBKRBriefingStore.Choose(live, kept, keptAt, DateTimeOffset.UtcNow);
                var b = v.Briefing;
                return Results.Ok(new
                {
                    ok = v.Ok, reason = v.Reason, source = "ibkr", category = cat, httpStatus = live.HttpStatus,
                    route = v.Route, readAtUtc = v.ReadAtUtc, note = v.Note,
                    title = v.Ok ? b.Title : null, text = v.Ok ? b.Text : null,
                    provider = b.Provider, sourceCode = b.SourceCode,
                    publishedAt = v.Ok ? b.PublishedAt : null, fetchedAtUtc = DateTimeOffset.UtcNow,
                });
            }
            if (cat is not ("top" or "portfolio"))
                return Results.BadRequest(new { ok = false, reason = "category must be briefing, top or portfolio" });
            var r = cat == "top" ? await ibkr.GetNewsTopAsync(limit, ct) : await ibkr.GetNewsPortfolioAsync(limit, ct);
            return Results.Ok(new
            {
                ok = r.Ok, reason = r.Reason, source = "ibkr", category = cat, httpStatus = r.HttpStatus,
                count = r.Items.Count, items = r.Items, fetchedAtUtc = DateTimeOffset.UtcNow,
            });
        })
        .WithName("IBKRMarketNews");

        // GET /api/integrations/ibkr/watchlists — the session user's watchlists;
        // with ?id=N, that list's instruments. Read-only. `body` is IBKR's own
        // JSON when it parses, otherwise the raw text in `raw`.
        app.MapGet("/integrations/ibkr/watchlists", async (
            IBKRClient ibkr,
            Microsoft.Extensions.Options.IOptions<TradePro.Api.Providers.IBKR.IBKROptions> opts,
            CancellationToken ct,
            string? id) =>
        {
            var r = await ibkr.GetWatchlistRawAsync(string.IsNullOrWhiteSpace(id) ? null : id!.Trim(), ct);
            System.Text.Json.JsonElement? body = null;
            if (r.Body is not null)
            {
                try { body = System.Text.Json.JsonDocument.Parse(r.Body).RootElement.Clone(); }
                catch (System.Text.Json.JsonException) { /* returned as raw below */ }
            }
            return Results.Ok(new
            {
                enabled = ibkr.IsEnabled,
                account = opts.Value.IsLiveMode ? "LIVE" : "PAPER",
                source = id is null ? "ibkr web api /iserver/watchlists" : "ibkr web api /iserver/watchlist",
                httpStatus = r.HttpStatus, error = r.Error, body,
                raw = body is null ? r.Body : null,
                note = "Watchlists belong to the IBKR user of this session. A list missing here may "
                     + "exist under another user; an empty answer is not proof that it does not exist.",
                fetchedAtUtc = DateTimeOffset.UtcNow,
            });
        })
        .WithName("GetIBKRWatchlists");

        // GET /api/integrations/ibkr/diagnose-fills — WHY is the OMS blind?
        //
        // Row counts cannot separate the three causes of an empty read: IBKR
        // genuinely has nothing, IBKR returned a shape the parser drops, or the
        // session is answering for the wrong account. Each needs a different
        // fix, and three investigations this month have stalled here. Returns
        // the RAW bodies alongside the parsed counts so the three are
        // distinguishable in one call. Read-only; allowlisted paths.
        app.MapGet("/integrations/ibkr/diagnose-fills", async (
            IBKRClient ibkr, CancellationToken ct) =>
        {
            var accounts = await ibkr.GetFillReadRawAsync("accounts", ct);
            var orders = await ibkr.GetFillReadRawAsync("orders", ct);
            var trades = await ibkr.GetFillReadRawAsync("trades", ct);
            var parsedOrders = await ibkr.GetLiveOrdersAsync(ct);
            var parsedTrades = await ibkr.GetTradesAsync(ct);
            return Results.Ok(new
            {
                accountIdConfigured = ibkr.ConfiguredAccountId,
                accountSelected = ibkr.LastAccountSelectOk,
                accountSelectRaw = ibkr.LastAccountSelectRaw,
                accountsHttpStatus = accounts.HttpStatus,
                accountsBody = accounts.Body,
                ordersHttpStatus = orders.HttpStatus,
                ordersBody = orders.Body,
                ordersParsedCount = parsedOrders.Orders.Count,
                tradesHttpStatus = trades.HttpStatus,
                tradesBody = trades.Body,
                tradesParsedCount = parsedTrades.Trades.Count,
            });
        })
        .WithName("DiagnoseIBKRFills");

        // POST /api/integrations/ibkr/bind-account — apply the account binding
        // to the CURRENT session without waiting for the cached token to age
        // out. Session establishment binds too, but a session established
        // before that code shipped skips it for the whole token lifetime.
        app.MapPost("/integrations/ibkr/bind-account", async (
            IBKRClient ibkr, CancellationToken ct) =>
        {
            var r = await ibkr.SelectAccountAsync(ct);
            return Results.Ok(new { httpStatus = r.HttpStatus, body = r.Body, error = r.Error });
        })
        .WithName("BindIBKRAccount");

        // POST /api/integrations/ibkr/reconcile-oms — BROKER IS GOLDEN SOURCE.
        // Fetch the broker's live order blotter and sync the OMS to match: a
        // broker-Filled order → RecordFillAsync (OMS→FILLED), a broker-Cancelled
        // order → CancelAsync. The OMS FOLLOWS the broker, never leads — so an
        // order can't go stale in the OMS (the exact bug that left the old clone
        // orders stuck SUBMITTED). Read-only fetch; the OMS writes go through the
        // proper state machine. Idempotent (records only the fill DELTA).
        app.MapPost("/integrations/ibkr/reconcile-oms", async (
            TradePro.Api.Oms.IBKRFillReconciler reconciler, CancellationToken ct) =>
        {
            // Body lives in IBKRFillReconciler so the scheduled pass and this
            // manual one can never diverge. Extracted 27 Aug 2026 — until then
            // this logic had NO scheduled caller, so it only ever ran when a
            // human poked it.
            var r = await reconciler.RunAsync(ct);
            if (!r.Ok)
                return Results.Json(new { error = r.Error },
                    statusCode: r.Error == "IBKR disabled" ? 503 : 502);
            return Results.Ok(r.Payload);
        })
        .WithName("ReconcileIBKROms");

        // GET /api/integrations/ibkr/orders — the broker's live order blotter
        // (read-only, golden source). The Python position-seed reads this +
        // /positions to build the EFFECTIVE book (held + pending) via the Web
        // API instead of the desktop Gateway :7500.
        app.MapGet("/integrations/ibkr/orders", async (
            TradePro.Api.Providers.IBKR.IBKRClient ibkr, CancellationToken ct) =>
        {
            if (!ibkr.IsEnabled)
                return Results.Ok(new { enabled = false, note = "Populate tradepro/ibkr + restart", orders = Array.Empty<object>() });
            var res = await ibkr.GetLiveOrdersAsync(ct);
            if (res.Error is not null)
                return Results.Json(new { enabled = true, error = res.Error, orders = Array.Empty<object>() }, statusCode: 502);
            return Results.Ok(new
            {
                enabled = true,
                count = res.Orders.Count,
                orders = res.Orders.Select(o => new
                {
                    orderId = o.OrderId, status = o.Status, symbol = o.Symbol, side = o.Side,
                    totalSize = o.TotalSize, filledQty = o.FilledQty,
                    remainingQty = o.RemainingQty, avgPrice = o.AvgPrice,
                }),
            });
        })
        .WithName("GetIBKRLiveOrders");

        // GET /api/integrations/ibkr/pause — whether TradePro has stood down from the IBKR session (portal login).
        // Was served by the harvester status endpoint until the API bar harvester was
        // retired (12 Nov 2026); the pause is the only field anyone still read.
        app.MapGet("/integrations/ibkr/pause",
            (TradePro.Api.Providers.IBKR.IBKRPauseState pause) =>
                Results.Ok(new { paused = pause.Paused, pausedAtUtc = pause.PausedAtUtc, pausedUntilUtc = pause.PausedUntilUtc, reason = pause.Reason }));

        // POST /api/integrations/ibkr/pause — reclaim the single IBKR Web-API
        // session so the user can log into the IBKR portal. Sets the runtime pause
        // (every IBKR call refuses while paused) AND actively logs the
        // brokerage session out so the portal accepts a fresh login.
        app.MapPost("/integrations/ibkr/pause", async (
            TradePro.Api.Providers.IBKR.IBKRPauseState pause,
            TradePro.Api.Providers.IBKR.IBKRClient ibkr,
            string? reason, int? minutes, CancellationToken ct) =>
        {
            // `minutes` makes it a timed pause that ends by itself (capped at
            // IBKRPauseState.MaxLeaseMinutes): the Gateway news read lends the
            // session this way, so a crashed job cannot leave it paused.
            pause.Pause(reason, minutes);
            await ibkr.LogoutAsync(ct);   // release the session for the portal
            return Results.Ok(new { paused = true, pausedAtUtc = pause.PausedAtUtc, pausedUntilUtc = pause.PausedUntilUtc, reason = pause.Reason,
                note = "IBKR usage paused + session logged out — you can log into the IBKR portal now. Resume when done." });
        });

        // POST /api/integrations/ibkr/resume — hand the session back to TradePro.
        app.MapPost("/integrations/ibkr/resume",
            (TradePro.Api.Providers.IBKR.IBKRPauseState pause,
             TradePro.Api.Providers.IBKR.IBKRSessionCache session) =>
            {
                pause.Resume();
                session.AllowAttemptNow();   // a resume is an operator asking for a sign-in now, not after the back-off
                return Results.Ok(new { paused = false, note = "IBKR usage resumed — the next IBKR call re-establishes the session." });
            });

        app.MapGet("/integrations/ibkr/status", async (
            TradePro.Api.Providers.IBKR.IBKRClient ibkr,
            Microsoft.Extensions.Options.IOptions<TradePro.Api.Providers.IBKR.IBKROptions> opts,
            TradePro.Api.Providers.IBKR.IBKRMarketDataLines lines,
            CancellationToken ct) =>
        {
            var o = opts.Value;
            if (!ibkr.IsEnabled)
            {
                // Disambiguate WHY it's disabled so the operator knows which
                // secret field is missing — mirror the IG status pattern.
                var missing = new List<string>();
                if (string.Equals(o.Mode, "disabled", StringComparison.OrdinalIgnoreCase)
                    || string.IsNullOrWhiteSpace(o.Mode)) missing.Add("Mode");
                // Report on the ACTIVE (mode-resolved) triple so the operator
                // sees which environment's field is missing, not the legacy one.
                if (string.IsNullOrWhiteSpace(o.ActiveClientId))   missing.Add("ClientId");
                if (string.IsNullOrWhiteSpace(o.ClientKeyId))      missing.Add("ClientKeyId");
                if (string.IsNullOrWhiteSpace(o.ActiveCredential)) missing.Add("Credential");
                if (string.IsNullOrWhiteSpace(o.PrivateKey))       missing.Add("PrivateKey");
                if (string.IsNullOrWhiteSpace(o.ActiveAccountId))  missing.Add("AccountId");
                return Results.Ok(new
                {
                    enabled = false,
                    authenticated = false,
                    // HARD kill-switch state (default false): order placement is
                    // disabled unless IBKR:AllowOrders=true. Surfaced so the
                    // read-only guarantee is visible/auditable.
                    allowOrders = ibkr.AllowOrders,
                    // Surfaced 30 Aug 2026 so the no-live-orders guarantee is
                    // CHECKABLE from outside, not merely asserted in a commit
                    // message. Without it the only way to confirm the guard was
                    // deployed was reading source and trusting CI — which is
                    // how a six-hour-stale Lambda went unnoticed the same day.
                    blockedForLive = ibkr.BlockedForLive,
                    mode = string.IsNullOrWhiteSpace(o.Mode) ? "disabled" : o.Mode,
                    clientIdInUse = RedactClientId(o.ActiveClientId),
                    accounts = Array.Empty<string>(),
                    accountIdInUse = string.IsNullOrWhiteSpace(o.ActiveAccountId)
                        ? (string?)null : o.ActiveAccountId,
                    missingConfig = missing,
                    reason = missing.Count > 0
                        ? $"IBKR disabled — missing config: {string.Join(", ", missing)}. "
                          + "Populate AWS Secrets Manager `tradepro/ibkr` (set mode=paper|live) + restart the api."
                        : "IBKR disabled — populate AWS Secrets Manager `tradepro/ibkr` and restart.",
                });
            }
            var status = await ibkr.GetStatusAsync(ct);
            return Results.Ok(new
            {
                enabled = status.Enabled,
                authenticated = status.Authenticated,
                // The three flags IBKR actually returns from ssodh/init. Only
                // `authenticated` was surfaced before, which is why the health
                // probe could report "auth VALID but snapshot DARK" and get no
                // further — a 200 means IBKR accepted the request, NOT that this
                // session won the account's single market-data slot.
                competing = ibkr.LastCompeting,
                connected = ibkr.LastConnected,
                // null until ssodh/init has actually reported. Do NOT collapse
                // "unknown" into "false" — that is the ambiguity these fields exist
                // to remove.
                // ALWAYS null (11 Dec 2026). This read `competing == true` as "we
                // hold the slot", the reading IBKRClient discarded in September:
                // `competing` reports ANOTHER session contending, so the healthy
                // state showed as "not held" on every reply. The handshake cannot
                // say who holds market data; a quote request can.
                marketDataSessionHeld = (bool?)null,
                marketDataSessionHeldNote = "not derivable from the handshake flags; request a quote "
                    + "(/api/integrations/ibkr/quote) and read marketData.state",
                authStatusAtUtc = ibkr.LastAuthStatusAtUtc,
                authStatusRaw = ibkr.LastAuthStatusRaw,
                // What the last failed sign-in said, and when the next one may
                // run. The back-off message alone hid a 503 for hours (12 Dec 2026).
                lastAuthFailure = ibkr.LastAuthFailure,
                lastAuthFailureAtUtc = ibkr.LastAuthFailureAtUtc,
                consecutiveAuthFailures = ibkr.ConsecutiveAuthFailures,
                nextAuthAttemptAtUtc = ibkr.NextAuthAttemptAtUtc,
                // null = never attempted, false = the /iserver order and
                // execution reads are answering for NO account and will
                // return [] no matter how many orders are working.
                accountSelected = ibkr.LastAccountSelectOk,
                accountSelectRaw = ibkr.LastAccountSelectRaw,
                // HARD kill-switch state (default false): order placement is
                // disabled unless IBKR:AllowOrders=true. Surfaced so the
                // read-only guarantee on the live account is visible/auditable.
                allowOrders = ibkr.AllowOrders,
                blockedForLive = ibkr.BlockedForLive,
                mode = status.Mode,
                brokerLabel = status.BrokerLabel,
                // Active (mode-resolved) client id, redacted to a hint so the
                // operator can confirm WHICH environment is live without the
                // raw id leaking into logs / the public dashboard.
                clientIdInUse = RedactClientId(o.ActiveClientId),
                accounts = status.Accounts,
                accountIdInUse = status.AccountIdInUse,
                // Which IP went into the sso-sessions claim + whether it was
                // the IBKR:SourceIp override or auto-detected from the egress
                // probe — so the operator can confirm the right IP was sent
                // (and that omitting `ip` from the secret worked).
                ipInUse = status.IpInUse,
                ipSource = status.IpSource,
                useX5c = o.UseX5c,
                certificatePresent = !string.IsNullOrWhiteSpace(o.Certificate),
                // MARKET-DATA LINE BUDGET. /iserver/marketdata/snapshot
                // SUBSCRIBES — it does not read — and over the cap IBKR stops
                // erroring and starts serving EMPTY FIELDS, which looks
                // identical to a session someone else took. 13% of health
                // probes report "auth VALID but snapshot DARK" and until now
                // nothing recorded whether we had exhausted our own budget
                // doing it to ourselves.
                //
                // peakInUse SURVIVES THE DRAIN, which is the whole point:
                // asking "were we saturated at 17:08?" after the leases have
                // returned reads 0 from inUse and tells you nothing.
                // queued > 0 means callers had to wait — the schedule is
                // asking for more than the ceiling allows, and the honest fix
                // is to stagger the jobs, NOT to raise the ceiling until IBKR
                // starts serving blanks again.
                marketDataLines = new
                {
                    inUse = lines.InUse,
                    max = lines.Max,
                    waiting = lines.Waiting,
                    peakInUse = lines.HighWater.Peak,
                    peakAtUtc = lines.HighWater.AtUtc,
                    peakUtilisation = Math.Round(lines.PeakUtilisation, 3),
                    granted = lines.Stats.Granted,
                    queued = lines.Stats.Queued,
                    saturated = lines.PeakUtilisation >= 1.0,
                },
                error = status.Error,
            });
        });

        // GET /api/integrations/ibkr/positions — IBKR open equity
        // positions, READ-ONLY. Mirrors the IG/T212 positions shape so the
        // desk + cockpit can render IBKR holdings with a per-row broker tag,
        // exactly like T212 live positions. Reuses the same cached session as
        // /ibkr/status (no per-call re-auth; IBKR rate-limits that) and
        // places NO order. When the tradepro/ibkr secret is absent the client
        // is disabled and we report {enabled:false, note} so the UI degrades
        // gracefully (renders nothing) rather than erroring the panel.
        //
        // ?fresh=true invalidates IBKR's OWN cache first. IBKR serves this
        // endpoint from a cache that does not clear on its own: on 31 Aug 2026
        // three puts were bought back, all three orders returned Filled with
        // remainingQty 0, and this route reported them still open — with
        // byte-identical P&L — for minutes afterwards. Anything asking "did it
        // actually close?" must pass fresh=true; the default stays cheap for
        // the panels that poll it every minute.
        // IBKR FYIs (Web API v1.0 /fyi/notifications) — alerts about the
        // session's own holdings, labelled with WHICH account they describe.
        app.MapGet("/integrations/ibkr/fyi", async (
            TradePro.Api.Providers.IBKR.IBKRClient ibkr,
            Microsoft.Extensions.Options.IOptions<TradePro.Api.Providers.IBKR.IBKROptions> opts,
            CancellationToken ct,
            int max = 10) =>
        {
            var (items, error, status) = await ibkr.GetFyiNotificationsAsync(max, ct);
            return Results.Ok(new
            {
                enabled = ibkr.IsEnabled,
                account = opts.Value.IsLiveMode ? "LIVE" : "PAPER",
                source = "ibkr web api /fyi/notifications",
                count = items.Count, error, httpStatus = status, items,
                fetchedAtUtc = DateTimeOffset.UtcNow,
            });
        });

        app.MapGet("/integrations/ibkr/positions", async (
            TradePro.Api.Providers.IBKR.IBKRClient ibkr,
            CancellationToken ct,
            bool fresh = false) =>
        {
            if (!ibkr.IsEnabled)
            {
                // Mirror the /status disabled branch — no network call.
                return Results.Ok(new
                {
                    enabled = false,
                    note = "Populate tradepro/ibkr secret + restart",
                    positions = Array.Empty<object>(),
                });
            }
            var result = await ibkr.GetPositionsAsync(ct, forceFresh: fresh);
            if (result.Error is not null)
            {
                // Surface the verbatim IBKR error like the other broker
                // endpoints so the UI shows the real failure, not "0 positions".
                return Results.Ok(new
                {
                    enabled = true,
                    broker = ibkr.BrokerLabel,
                    error = result.Error,
                    positions = Array.Empty<object>(),
                });
            }
            // A CLOSED POSITION IS NOT A POSITION. IBKR keeps returning a row
            // for a contract after it is flattened, with quantity 0 — it is
            // reporting "here is what became of this contract", not "you hold
            // this". Passing those through made three puts that had just been
            // bought back render as three OPEN positions with 0 quantity and 0
            // P&L, moments after the fresh-read fix had correctly proved them
            // closed. One stale-data bug wearing a second costume.
            //
            // Dropped here rather than in each surface, so no consumer has to
            // remember. The flatten sweep and the single-leg guard filter on
            // Quantity < 0 and were never fooled; the UI card and the MCP tool
            // both were.
            var rows = result.Positions.Where(p => p.Quantity != 0m).Select(p =>
            {
                // Compute unrealised % from (mktPrice − avgCost); IBKR carries
                // unrealizedPnl directly (golden) for the absolute. Guard the %
                // against a missing/zero avgCost so we never fabricate a phantom
                // move. Same uniform shape the desk reads for T212/IG.
                // OPTIONS NEED THE MULTIPLIER, and getting this wrong printed
                // "-99.06%" on a position that was UP $38.63 (31 Aug 2026).
                //
                // IBKR reports an option's avgCost as premium x multiplier
                // (a put sold at 6.01 shows 600.95) while mktPrice stays PER
                // SHARE (5.62). Dividing one by the other compares a total
                // against a unit price and reports near-total loss on a
                // winning trade. Normalise the cost to per-share first.
                var isOpt = string.Equals(p.AssetClass, "OPT", StringComparison.OrdinalIgnoreCase);
                var mult = p.Multiplier is decimal m && m > 0 ? m : (isOpt ? 100m : 1m);
                var avgPerShare = p.AvgCost is decimal ac ? ac / mult : (decimal?)null;

                decimal? unrealisedPct = null;
                if (avgPerShare is decimal avg && avg > 0 && p.MarketPrice is decimal cur)
                {
                    // A SHORT position gains when the price FALLS. Signing this
                    // by quantity keeps the percentage pointing the same way as
                    // the absolute P&L, which IBKR reports directly.
                    var raw = (cur - avg) / avg * 100m;
                    unrealisedPct = p.Quantity < 0 ? -raw : raw;
                }
                return new
                {
                    // The contract's OWN identifier, carried through so a CLOSE
                    // never has to re-derive it. Re-resolving symbol+expiry+
                    // strike goes through IBKR's option chain, which is a
                    // progressive snapshot and was failing outright on 1 Sep
                    // 2026 — including for a contract we were holding at that
                    // moment. A close that cannot resolve cannot close, and the
                    // position sits open overnight.
                    conid = p.ConId,
                    ticker = p.Symbol,
                    // The FULL contract for options — "SPY" alone does not say
                    // which strike or expiry you are short.
                    instrumentName = p.ContractDesc ?? p.Symbol,
                    quantity = p.Quantity,
                    averagePricePaid = avgPerShare,
                    currentPrice = p.MarketPrice,
                    unrealisedAbs = p.UnrealizedPnl,
                    unrealisedPct,
                    currency = p.Currency,
                    // Tagged, so an option is never mistaken for a stock again.
                    assetClass = p.AssetClass,
                    isOption = isOpt,
                    multiplier = mult,
                };
            }).ToArray();
            return Results.Ok(new
            {
                enabled = true,
                broker = ibkr.BrokerLabel,
                mode = ibkr.BrokerLabel,
                count = rows.Length,
                positions = rows,
            });
        });

        // GET /api/integrations/ibkr/ledger — the paper account's cash BY CURRENCY.
        // account-summary gives the BASE total only, which cannot say whether the
        // account holds pounds or would borrow them to buy a London line.
        app.MapGet("/integrations/ibkr/ledger", async (
            TradePro.Api.Providers.IBKR.IBKRClient ibkr,
            Microsoft.Extensions.Options.IOptions<TradePro.Api.Providers.IBKR.IBKROptions> opts,
            CancellationToken ct) =>
        {
            if (!ibkr.IsEnabled)
                return Results.Json(new { ok = false, error = "IBKR disabled" }, statusCode: 503);
            var (body, status) = await ibkr.GetLedgerRawAsync(ct);
            if (status is < 200 or >= 300)
                return Results.Json(new { ok = false, error = (body ?? "").Length > 200 ? body![..200] : body, httpStatus = status }, statusCode: 502);
            try
            {
                var rows = TradePro.Api.Providers.IBKR.IBKRResponseParser.ParseLedgerRows(body ?? "");
                return Results.Ok(new { ok = true, broker = opts.Value.BrokerLabel, mode = opts.Value.Mode, rows });
            }
            catch (Exception ex)
            {
                return Results.Json(new { ok = false, error = $"ledger not parsed: {ex.Message}" }, statusCode: 502);
            }
        })
        .WithName("GetIBKRLedger");

        // GET /api/integrations/ibkr/account-summary — the IBKR PAPER clone's OWN
        // account snapshot (NLV / cash / unrealised P&L + position book) via the
        // Web API ONLY — no local Gateway. This is the Web-API replacement for the
        // Mac daemon's account-state read, which previously depended on the
        // 127.0.0.1:7500 Gateway (dead after we moved to the Web API). Combines the
        // ledger (GetCashAsync) + positions (GetPositionsAsync) into the exact
        // shape /api/ingest/account-state expects, so the daemon just forwards it.
        // FAIL-LOUD: any leg's error is surfaced verbatim, never a silent zero.
        app.MapGet("/integrations/ibkr/account-summary", async (
            TradePro.Api.Providers.IBKR.IBKRClient ibkr,
            CancellationToken ct) =>
        {
            if (!ibkr.IsEnabled)
                return Results.Ok(new { enabled = false, note = "Populate tradepro/ibkr secret + restart" });

            var cashTask = ibkr.GetCashAsync(ct);
            var posTask = ibkr.GetPositionsAsync(ct);
            var tradesTask = ibkr.GetTradesAsync(ct);   // today's executions → recorded as ledger fills
            await Task.WhenAll(cashTask, posTask, tradesTask);
            var cash = await cashTask;
            var pos = await posTask;
            var trades = await tradesTask;

            // Position book in the ingest shape (snake_case field names the
            // /api/ingest/account-state handler + broker_account_state store read).
            // AN OPTION IS NOT A STOCK, and this block said it was.
            //
            // secType was hardcoded "STK" with the comment "Web API positions
            // here are equities". True when written; false the moment the desk
            // began booking options. On 31 Oct 2026, 40 of 60 positions were
            // option legs reported as stock, and every downstream surface
            // believed it:
            //
            //   * the cockpit raised "22 equity SHORT ... no strategy or
            //     manual order created it. Reconcile in the broker" — about
            //     trades TradePro had placed itself that afternoon
            //   * P&L% read -99% on legs that were fine
            //   * deployed capital counted an option premium as share value
            //
            // IBKRPosition has carried AssetClass, ContractDesc and Multiplier
            // since 31 Aug 2026, added for precisely this, and its own comment
            // predicted today's symptom: "Comparing them directly produced
            // '-99.06%' on a position that was up $38.63." The fields existed;
            // this endpoint simply never read them.
            //
            // MULTIPLIER IS WHY THE PERCENTAGES WERE NONSENSE. IBKR reports an
            // option's avgCost as premium x multiplier while marketPrice is PER
            // SHARE, so marketValue must apply the multiplier or a $1.57 put
            // shows a market value of $1.57 against a $220 cost basis.
            var positions = pos.Positions.Select(p =>
            {
                var cls = (p.AssetClass ?? "").Trim().ToUpperInvariant();
                var isOpt = cls is "OPT" or "FOP";
                // Default 1 rather than 100: a wrong multiplier silently
                // misstates every figure, and only an option should ever carry
                // one. Unknown asset class stays STK, which is what it was
                // before — this change must not reclassify anything it cannot
                // positively identify.
                var mult = p.Multiplier is decimal m && m > 0 ? m : (isOpt ? 100m : 1m);
                decimal? marketValue = (p.MarketPrice is decimal mp)
                    ? p.Quantity * mp * mult : (decimal?)null;
                return new
                {
                    // The CONTRACT when we have it — "SPY" tells you nothing
                    // about which strike or expiry you are short.
                    symbol = string.IsNullOrWhiteSpace(p.ContractDesc) ? p.Symbol : p.ContractDesc,
                    underlying = p.Symbol,
                    secType = isOpt ? "OPT" : string.IsNullOrWhiteSpace(cls) ? "STK" : cls,
                    multiplier = mult,
                    qty = p.Quantity,
                    mark = p.MarketPrice,
                    marketValue,
                    avgCost = p.AvgCost,
                    unrealisedPnl = p.UnrealizedPnl,
                    currency = p.Currency,
                };
            }).ToArray();

            // Sum the position book when the ledger doesn't carry account-level
            // unrealised — so the row is never blank when we DO hold names.
            decimal? unrl = cash.UnrealizedPnl;
            if (unrl is null && positions.Length > 0)
                unrl = positions.Where(x => x.unrealisedPnl is not null).Sum(x => x.unrealisedPnl ?? 0m);

            return Results.Ok(new
            {
                enabled = true,
                broker = ibkr.BrokerLabel,
                currency = cash.Currency,
                netLiquidation = cash.NetLiquidation,
                cash = cash.Cash,
                unrealisedPnl = unrl,
                positions,
                // Today's executions (Web API /iserver/account/trades) — so the
                // Mac daemon can record them as LEDGER fills (fills_count / markers
                // / realised P&L). side is IBKR raw B/S; the daemon normalises.
                trades = trades.Trades.Select(t => new
                {
                    symbol = t.Symbol,
                    side = t.Side,
                    size = t.Size,
                    price = t.Price,
                    trade_time = t.TradeTime,
                    exec_id = t.ExecId,
                }).ToArray(),
                tradesError = trades.Error,
                // daily_pnl (reqPnL) is Gateway-only; null here.
                dailyPnl = (decimal?)null,
                cashError = cash.Error,
                positionsError = pos.Error,
            });
        });

        // GET /api/integrations/account-state — broker account snapshots the
        // Mac daemons pushed into broker_account_state. This is how the cockpit
        // sees an algo clone's OWN account (e.g. the IBKR PAPER clone DUP656969):
        // net-liquidation, cash, unrealised/daily P&L + the position book. The
        // live IBKRClient (/ibkr/positions) only sees the personal IBKR_LIVE
        // account, so this read is the golden source for the clone's row.
        app.MapGet("/integrations/account-state", async (
            NpgsqlDataSource db, CancellationToken ct) =>
        {
            await using var conn = await db.OpenConnectionAsync(ct);
            var rows = (await conn.QueryAsync(@"
                SELECT broker, account_id, currency, net_liquidation, total_cash,
                       unrealised_pnl, daily_pnl, positions::text AS positions_json,
                       updated_at_utc
                FROM broker_account_state
                ORDER BY broker;")).ToList();
            var accounts = rows.Select(r =>
            {
                string posJson = (string?)r.positions_json ?? "[]";
                using var posDoc = JsonDocument.Parse(
                    string.IsNullOrWhiteSpace(posJson) ? "[]" : posJson);
                return new
                {
                    broker = (string)r.broker,
                    accountId = (string?)r.account_id,
                    currency = (string?)r.currency,
                    netLiquidation = (decimal?)r.net_liquidation,
                    totalCash = (decimal?)r.total_cash,
                    unrealisedPnl = (decimal?)r.unrealised_pnl,
                    dailyPnl = (decimal?)r.daily_pnl,
                    positions = posDoc.RootElement.Clone(),
                    updatedAtUtc = (DateTime)r.updated_at_utc,
                };
            }).ToList();
            return Results.Ok(new { accounts });
        });

        app.MapGet("/integrations/trading212/cash",
            async (
                string? account,
                Trading212Client liveClient,
                Trading212DemoClient demoClient,
                Trading212LiveCashCache liveCashCache,
                Trading212DemoCashCache demoCashCache,
                CancellationToken ct) =>
            {
                var useDemo = !string.Equals(account, "live", StringComparison.OrdinalIgnoreCase);
                if (!useDemo)
                {
                    // Live cash — go through the cache so cockpit polls
                    // don't each hit T212's /account/cash rate-limit
                    // bucket (1 req/1s observed). TTL 30s (configurable
                    // via Trading212:CashCacheSeconds); on 429 the cache
                    // serves the last good snapshot + age footer instead
                    // of surfacing a red error to the user.
                    if (!liveClient.IsEnabled)
                    {
                        return Results.Ok(new
                        {
                            enabled = false,
                            mode = "live",
                            message = "Set Trading212:Mode=live + Trading212:ApiKey to enable.",
                        });
                    }
                    var liveCash = await liveCashCache.GetAsync(ct);
                    var liveCachedAt = liveCashCache.CachedAtUtc ?? DateTime.UtcNow;
                    var liveAge = (DateTime.UtcNow - liveCachedAt).TotalSeconds;
                    return Results.Ok(new
                    {
                        enabled = true,
                        mode = "live",
                        fetchedAtUtc = liveCachedAt,
                        ageSeconds = liveAge,
                        fromCache = liveAge > 1.0,
                        free = liveCash.Free,
                        invested = liveCash.Invested,
                        total = liveCash.Total,
                        blocked = liveCash.Blocked,
                        ppl = liveCash.Ppl,
                        currency = liveCash.Currency,
                        error = liveCash.Error,
                        httpStatus = liveCash.HttpStatus,
                    });
                }
                if (!demoClient.IsEnabled)
                {
                    return Results.Ok(new
                    {
                        enabled = false,
                        mode = "demo",
                        message = "Set Trading212Demo:ApiKey to enable.",
                    });
                }
                // Go through the cache so concurrent renders / poll loops
                // don't each hit T212 — the bucket is ~1 req/2s and the
                // second uncached call always trips 429. Cache TTL is
                // 30s (configurable via Trading212Demo:CashCacheSeconds);
                // on 429 it serves the last good snapshot rather than
                // surfacing an angry red error to the user.
                var cash = await demoCashCache.GetAsync(ct);
                var cachedAt = demoCashCache.CachedAtUtc ?? DateTime.UtcNow;
                var ageSeconds = (DateTime.UtcNow - cachedAt).TotalSeconds;
                return Results.Ok(new
                {
                    enabled = true,
                    mode = "demo",
                    fetchedAtUtc = cachedAt,
                    ageSeconds,
                    fromCache = ageSeconds > 1.0,
                    free = cash.Free,
                    invested = cash.Invested,
                    total = cash.Total,
                    blocked = cash.Blocked,
                    ppl = cash.Ppl,
                    currency = cash.Currency,
                    error = cash.Error,
                    httpStatus = cash.HttpStatus,
                });
            });

        // ?fresh=true bypasses the TTL — mirrors /integrations/ibkr/positions.
        // A caller DECIDING A TRADE must be able to get an uncached book; this
        // endpoint previously offered no way to, so a T212 lane could seed from
        // a book up to 600s old. See the cache class for the 1 Oct incident
        // this mirrors.
        app.MapGet("/integrations/trading212/positions",
            async (
                string? account,
                Trading212Client liveClient,
                Trading212DemoClient demoClient,
                Trading212PositionsCache liveCache,
                Trading212DemoPositionsCache demoCache,
                CancellationToken ct,
                bool fresh = false) =>
            {
                // ?account=live|demo. Demo is the default because that's
                // what every operator looks at unless they explicitly
                // switched the platform into Live mode. Stops the
                // Portfolio page showing real-money positions by accident
                // when only the demo account has trades in it.
                var useDemo = !string.Equals(account, "live", StringComparison.OrdinalIgnoreCase);
                var isEnabled = useDemo ? demoClient.IsEnabled : liveClient.IsEnabled;
                var modeLabel = useDemo ? demoClient.Mode : liveClient.Mode;

                if (!isEnabled)
                {
                    return Results.Ok(new
                    {
                        enabled = false,
                        mode = modeLabel,
                        message = useDemo
                            ? "T212 demo client is disabled. Set Trading212Demo:ApiKey to enable."
                            : "Trading212 integration is disabled. Set Trading212:Mode and credentials.",
                        positions = Array.Empty<object>(),
                    });
                }
                // Both paths now cache — T212's 1 req/sec rate limit
                // hit demo when the drift panel + Portfolio fetch raced,
                // producing 429s on the trader's screen. Same TTL
                // contract for both modes via parallel cache services.
                var result = useDemo
                    ? await demoCache.GetAsync(ct, forceFresh: fresh)
                    : await liveCache.GetAsync(ct, forceFresh: fresh);
                var rows = result.Positions.Select(p =>
                {
                    decimal? unrealisedPct = null;
                    // Prefer T212's OWN per-position P&L (golden — sums to the
                    // account Ppl and prices delisted holdings like LUK
                    // correctly). Only recompute from (currentPrice − avg) when
                    // the broker omits it — and a missing/zero quote there marks
                    // the holding to $0, fabricating a phantom loss, so guard it.
                    decimal? unrealisedAbs = p.Ppl;
                    if (p.AveragePricePaid is decimal avg && avg > 0
                        && p.CurrentPrice is decimal cur)
                    {
                        unrealisedPct = (cur - avg) / avg * 100m;
                        unrealisedAbs ??= (cur - avg) * p.Quantity;
                    }
                    // Derive % from the broker's P&L when we used it (so the %
                    // and $ agree, instead of a −100% on a $0 phantom mark).
                    if (p.Ppl is decimal ppl && p.AveragePricePaid is decimal a
                        && a > 0 && p.Quantity != 0)
                    {
                        unrealisedPct = ppl / (a * p.Quantity) * 100m;
                    }
                    // T212 nests the ticker inside `instrument` on the
                    // /equity/portfolio response; the top-level Ticker
                    // we modelled isn't populated, hence the null seen
                    // in the wild. Fall back to it just in case a future
                    // shape change moves it back.
                    var t212Ticker = p.Instrument?.Ticker ?? p.Ticker;
                    return new
                    {
                        ticker = t212Ticker,
                        // Best-effort Yahoo-symbol derivation. T212
                        // tickers look like "AMZN_US_EQ"; we split on
                        // underscore and take the first part for US
                        // tickers (verified mapping). Other venues need
                        // explicit mapping; null tells the caller to
                        // not cross-reference against the compare cache.
                        yahooSymbol = DeriveYahooSymbol(t212Ticker),
                        instrumentName = p.Instrument?.Name,
                        currency = p.Instrument?.Currency,
                        isin = p.Instrument?.Isin,
                        quantity = p.Quantity,
                        averagePricePaid = p.AveragePricePaid,
                        currentPrice = p.CurrentPrice,
                        unrealisedPct,
                        unrealisedAbs,
                        createdAt = p.CreatedAt,
                    };
                }).ToList();
                return Results.Ok(new
                {
                    enabled = true,
                    mode = modeLabel,
                    fetchedAtUtc = DateTime.UtcNow,
                    positionCount = rows.Count,
                    positions = rows,
                    // Surfaces the underlying T212 failure so the UI
                    // doesn't silently render "0 positions" when the
                    // real story is "401 Unauthorized" or "404 not
                    // found". Null when the call succeeded.
                    error = result.Error,
                    httpStatus = result.HttpStatus,
                    fromCache = result.FromCache,
                    ageSeconds = result.AgeSeconds,
                });
            });

        // Finnhub forward earnings calendar (next ~30 days by default,
        // overridable via `days`). Off by default — returns
        // {enabled: false} until Finnhub__ApiKey is set in config.
        // Used to flag "MSFT reports in 5 days" so the digest can warn
        // the user about position-into-earnings volatility risk.
        app.MapGet("/integrations/finnhub/earnings-calendar",
            async (
                string? symbol,
                int? days,
                FinnhubClient client,
                CancellationToken ct) =>
            {
                if (!client.IsEnabled)
                {
                    return Results.Ok(new
                    {
                        enabled = false,
                        message = "Finnhub integration is disabled. Set Finnhub:ApiKey in config (free tier signup at finnhub.io).",
                        events = Array.Empty<FinnhubEarningsEvent>(),
                    });
                }
                if (string.IsNullOrWhiteSpace(symbol))
                {
                    return Results.BadRequest(new { error = "symbol is required" });
                }
                var from = DateOnly.FromDateTime(DateTime.UtcNow.Date);
                var to = from.AddDays(Math.Clamp(days ?? 30, 1, 90));
                var events = await client.GetEarningsCalendarAsync(symbol, from, to, ct);
                return Results.Ok(new
                {
                    enabled = true,
                    symbol = symbol.ToUpperInvariant(),
                    from = from.ToString("yyyy-MM-dd"),
                    to = to.ToString("yyyy-MM-dd"),
                    eventCount = events.Count,
                    events,
                });
            });

        // Analyst recommendation trends — monthly buy/hold/sell counts
        // from Finnhub's free tier. Pre-computes the headline "month-
        // over-month bullish shift" (rolling 2-month delta of buy +
        // strongBuy minus sell + strongSell) so the worker doesn't
        // have to redo the math per symbol.
        // Headlines, with the read's own error beside them. "items: [], error:
        // null" means the source answered and had nothing; "error: ..." means
        // it could not be read — the two must never look alike (20 Nov 2026).
        app.MapGet("/integrations/finnhub/company-news",
            async (string? symbol, int? days, FinnhubClient client, CancellationToken ct) =>
            {
                if (string.IsNullOrWhiteSpace(symbol))
                    return Results.BadRequest(new { error = "symbol is required" });
                var (items, error) = await client.GetCompanyNewsAsync(symbol, days ?? 7, ct);
                return Results.Ok(new
                {
                    enabled = client.IsEnabled, symbol = symbol.Trim().ToUpperInvariant(),
                    source = "finnhub", count = items.Count, error, items,
                    fetchedAtUtc = DateTimeOffset.UtcNow,
                });
            });

        app.MapGet("/integrations/finnhub/market-news",
            async (string? category, FinnhubClient client, CancellationToken ct) =>
            {
                var cat = string.IsNullOrWhiteSpace(category) ? "general" : category.Trim().ToLowerInvariant();
                var (items, error) = await client.GetMarketNewsAsync(cat, ct);
                return Results.Ok(new
                {
                    enabled = client.IsEnabled, category = cat, source = "finnhub",
                    count = items.Count, error, items, fetchedAtUtc = DateTimeOffset.UtcNow,
                });
            });

        app.MapGet("/integrations/finnhub/recommendations",
            async (
                string? symbol,
                FinnhubClient client,
                CancellationToken ct) =>
            {
                if (!client.IsEnabled)
                {
                    return Results.Ok(new
                    {
                        enabled = false,
                        message = "Finnhub integration is disabled. Set Finnhub:ApiKey in config (free tier signup at finnhub.io).",
                        periods = Array.Empty<FinnhubRecommendationTrend>(),
                    });
                }
                if (string.IsNullOrWhiteSpace(symbol))
                {
                    return Results.BadRequest(new { error = "symbol is required" });
                }
                var periods = await client.GetRecommendationTrendsAsync(symbol, ct);
                int BullScore(FinnhubRecommendationTrend t) =>
                    (t.StrongBuy ?? 0) + (t.Buy ?? 0) - (t.Sell ?? 0) - (t.StrongSell ?? 0);
                int momChange = 0;
                if (periods.Count >= 2)
                    momChange = BullScore(periods[0]) - BullScore(periods[1]);
                var latest = periods.FirstOrDefault();
                return Results.Ok(new
                {
                    enabled = true,
                    symbol = symbol.ToUpperInvariant(),
                    periodCount = periods.Count,
                    latestPeriod = latest?.Period,
                    latestStrongBuy = latest?.StrongBuy ?? 0,
                    latestBuy = latest?.Buy ?? 0,
                    latestHold = latest?.Hold ?? 0,
                    latestSell = latest?.Sell ?? 0,
                    latestStrongSell = latest?.StrongSell ?? 0,
                    bullScoreLatest = latest is null ? 0 : BullScore(latest),
                    momChange,    // positive = analysts getting MORE bullish vs prior month
                    periods,      // newest-first; up to ~12 months
                });
            });

        // Analyst upgrade / downgrade events. Surfaces "Goldman raised
        // BUY → STRONG_BUY on AAPL 3 days ago" type events. `days`
        // defaults to 30; capped 1..180.
        //
        // ⚠ PLAN NOTE: /stock/upgrade-downgrade requires a PAID Finnhub
        // plan. Free-tier API keys always return an empty list (HTTP 200
        // with []). See FinnhubClient.GetRecommendationTrendsAsync for
        // the free-tier alternative (monthly buy/hold/sell counts).
        // When events come back empty the response includes
        // plan_gated=true so callers can surface an honest explanation
        // rather than showing a misleading "0 upgrades" figure.
        app.MapGet("/integrations/finnhub/upgrades",
            async (
                string? symbol,
                int? days,
                FinnhubClient client,
                CancellationToken ct) =>
            {
                if (!client.IsEnabled)
                {
                    return Results.Ok(new
                    {
                        enabled = false,
                        message = "Finnhub integration is disabled. Set Finnhub:ApiKey in config (free tier signup at finnhub.io).",
                        planGated = false,
                        events = Array.Empty<FinnhubUpgradeDowngrade>(),
                    });
                }
                if (string.IsNullOrWhiteSpace(symbol))
                {
                    return Results.BadRequest(new { error = "symbol is required" });
                }
                var to = DateOnly.FromDateTime(DateTime.UtcNow.Date);
                var from = to.AddDays(-Math.Clamp(days ?? 30, 1, 180));
                var events = await client.GetUpgradeDowngradesAsync(symbol, from, to, ct);
                // Compact summary so the worker doesn't have to do
                // anything to derive "net upgrades last 30d".
                var upCount = events.Count(e => string.Equals(e.Action, "up", StringComparison.OrdinalIgnoreCase));
                var downCount = events.Count(e => string.Equals(e.Action, "down", StringComparison.OrdinalIgnoreCase));
                var initCount = events.Count(e => string.Equals(e.Action, "init", StringComparison.OrdinalIgnoreCase));
                // Empty results on a named symbol almost always mean the
                // free-tier plan gate — not genuine zero analyst coverage.
                // Flag it so the UI/MCP can say "not available on free plan"
                // rather than showing a misleading "0 upgrades" figure.
                var planGated = events.Count == 0;
                return Results.Ok(new
                {
                    enabled = true,
                    symbol = symbol.ToUpperInvariant(),
                    from = from.ToString("yyyy-MM-dd"),
                    to = to.ToString("yyyy-MM-dd"),
                    eventCount = events.Count,
                    upgradeCount = upCount,
                    downgradeCount = downCount,
                    initCount,
                    netDelta = upCount - downCount,
                    planGated,
                    events,
                });
            });

        return app;
    }

    /// <summary>
    /// T212 ticker → Yahoo Finance symbol for cross-reference against
    /// the compare cache. T212 uses a few formats:
    ///
    ///   AMZN_US_EQ   → AMZN          (US equity / ETF)
    ///   VUKEl_EQ     → VUKE.L        (LSE — trailing lowercase 'l' is
    ///                                  T212's London exchange marker)
    ///   VOD_L_EQ     → VOD.L         (older LSE format, separate _L_)
    ///   ABCd_EQ      → ABC.DE        (Xetra, lowercase 'd')
    ///   ABCp_EQ      → ABC.PA        (Paris, lowercase 'p')
    ///
    /// The lowercase-suffix shape covers the modern T212 format users
    /// see for European listings; the underscore-segment shape covers
    /// the older format. Returns null for unrecognised venues so the
    /// caller skips the lookup rather than fabricating a wrong symbol.
    /// </summary>
    /// <summary>
    /// Redact an IBKR OAuth client_id down to a short hint so the operator
    /// can confirm WHICH per-env credential is active (paper vs live) from
    /// the /ibkr/status endpoint, WITHOUT the raw id leaking into the public
    /// dashboard or logs (repo is public). Shows the first 4 chars + a
    /// length-masked tail; null/empty in → null out.
    /// </summary>
    private static string? RedactClientId(string? clientId)
    {
        if (string.IsNullOrWhiteSpace(clientId)) return null;
        var id = clientId.Trim();
        if (id.Length <= 4) return new string('*', id.Length);
        return id.Substring(0, 4) + new string('*', Math.Min(id.Length - 4, 8));
    }

    private static string? DeriveYahooSymbol(string? t212Ticker)
    {
        if (string.IsNullOrWhiteSpace(t212Ticker)) return null;
        var parts = t212Ticker.Split('_');
        if (parts.Length < 1) return null;
        var head = parts[0];

        // Modern format: trailing lowercase letter on the head encodes
        // the venue. Example: VUKEl_EQ — root is VUKE, venue is L.
        // Skip when head is already all-caps (US stocks like AMZN, NVDA).
        if (head.Length > 1)
        {
            var lastChar = head[^1];
            if (char.IsLower(lastChar))
            {
                var root = head[..^1];
                var suffix = char.ToUpperInvariant(lastChar);
                return suffix switch
                {
                    'L' => $"{root}.L",     // London Stock Exchange
                    'D' => $"{root}.DE",    // Xetra
                    'P' => $"{root}.PA",    // Paris (Euronext)
                    'F' => $"{root}.AS",    // Amsterdam — heuristic; verify per ticker
                    _ => null,
                };
            }
        }

        // Legacy underscore-segment format: AMZN_US_EQ, VOD_L_EQ.
        if (parts.Length >= 2)
        {
            var venue = parts[1].ToUpperInvariant();
            return venue switch
            {
                "US" => head,            // AMZN_US_EQ → AMZN
                "L"  => $"{head}.L",     // VOD_L_EQ → VOD.L
                "DE" => $"{head}.DE",    // Xetra alternate
                "PA" => $"{head}.PA",    // Paris alternate
                "AS" => $"{head}.AS",    // Amsterdam alternate
                _ => null,
            };
        }
        return null;
    }

}

/// Body for POST /integrations/ig/positions/flatten.
///   DealId set  → close just that one deal (per-row close).
///   Symbol set  → close every deal for that bare pair (e.g. "EURUSD").
///   neither     → flatten every open IG deal.
public sealed record FlattenRequest(string? Symbol, string? DealId);

/// Body for POST /integrations/ibkr/orders — a CONTROLLED single market order
/// used to validate the confirmed IBKR order path end-to-end. SecType defaults
/// to "STK" (equities); pass "CASH" for FX pairs.
public sealed record IBKROrderRequest(string Symbol, string Side, decimal Quantity, string? SecType, long? Conid = null);
