using System.Text.Json;
using Dapper;
using Npgsql;
using TradePro.Api.Alerts;
using TradePro.Api.Auth;
using TradePro.Api.Data.Stores;
using TradePro.Api.Simulation;

namespace TradePro.Api.Endpoints;

/// Receives result payloads pushed from the local Mac (`tradepro-push`).
/// Auth: `Authorization: Bearer <Ingest:Token>` — separate from the
/// Firebase login the frontend uses, because there's no human at the Mac.
public static class IngestEndpoints
{
    public static IEndpointRouteBuilder MapIngestEndpoints(this IEndpointRouteBuilder app)
    {
        var group = app.MapGroup("/ingest")
            .WithTags("Ingest")
            .RequireAuthorization(IngestTokenAuth.Policy);

        // The Python tradepro-push expects the POST to succeed with any 2xx
        // and prints HTTP/text on failure. Return a small JSON ack so logs
        // are useful on both ends.
        group.MapPost("/compare", (JsonElement payload, ICompareStore store) =>
        {
            if (payload.ValueKind != JsonValueKind.Object)
            {
                return Results.BadRequest(new { error = "payload must be a JSON object" });
            }
            var env = store.Put(payload);
            return Results.Ok(new
            {
                accepted = true,
                universe = env.Universe,
                runId = env.RunId,
                rowCount = env.RowCount,
                generatedAtUtc = env.GeneratedAtUtc,
                receivedAtUtc = env.ReceivedAtUtc,
            });
        });

        // Mac → API liveness ping. Cheap (~1 KB), called every 15 min by
        // launchd and opportunistically at the start + end of each
        // tradepro-compare run so the UI sees state changes in real time.
        group.MapPost("/heartbeat", (JsonElement payload, IHeartbeatStore store) =>
        {
            if (payload.ValueKind != JsonValueKind.Object)
            {
                return Results.BadRequest(new { error = "payload must be a JSON object" });
            }
            var env = store.Put(payload);
            return Results.Ok(new
            {
                accepted = true,
                host = env.Host,
                receivedAtUtc = env.ReceivedAtUtc,
                currentTask = env.CurrentTask,
            });
        });

        // Paper-trading backtest report (single-strategy walk-forward
        // OR multi-strategy comparator). The Mac runs the validator/
        // comparator locally and pushes the JSON; UI reads via
        // /api/paper/backtest/reports. In-memory store today —
        // restart clears history, which is fine for "show me my last
        // N backtests" while the feature is brand-new.
        group.MapPost("/paper-backtest", (JsonElement payload, IPaperBacktestStore store) =>
        {
            if (payload.ValueKind != JsonValueKind.Object)
            {
                return Results.BadRequest(new { error = "payload must be a JSON object" });
            }
            var env = store.Put(payload);
            return Results.Ok(new
            {
                accepted = true,
                reportId = env.ReportId,
                kind = env.Kind,
                symbol = env.Symbol,
                entryCount = env.EntryCount,
                receivedAtUtc = env.ReceivedAtUtc,
            });
        });

        // Paper-trading PENDING ORDER — Mac pushes this when running
        // in --placement-mode manual. We hold the order in a queue and
        // surface it on the Paper page for human Approve/Reject; the
        // human click is what triggers the actual T212 placement
        // (done by /api/paper/pending-orders/{id}/approve via the
        // .NET Trading212Client — no Mac round-trip needed).
        group.MapPost("/paper-pending-order",
            (JsonElement payload, IPendingOrdersStore store, OrdersRepository ordersRepo, ILoggerFactory lf) =>
        {
            if (payload.ValueKind != JsonValueKind.Object)
            {
                return Results.BadRequest(new { error = "payload must be a JSON object" });
            }
            // 1) Existing projection: pending_orders gets the row that
            //    the UI's queue page reads from.
            var order = store.Put(payload);

            // 2) New: also write to the event-sourced orders table.
            //    Order id matches the pending_orders id so the two
            //    rows are joinable.
            //    Tag-along event_emitted goes onto the events log
            //    inside the repo's transaction.
            //
            //    If the orders write fails we DO NOT roll back the
            //    pending_orders insert — the pending queue is the
            //    user's actionable view, and dropping intent would
            //    be the worse failure. Log it loudly instead.
            try
            {
                ordersRepo.Insert(new NewOrder(
                    OrderId: order.OrderId,
                    StrategyName: order.StrategyId,
                    StrategyVersion: "unversioned",
                    ParamsHash: "",
                    Mode: "paper_manual",
                    Broker: order.Broker,
                    Symbol: order.Symbol,
                    Side: order.Side,
                    Quantity: order.Quantity,
                    OrderType: order.OrderType,
                    BarAtEmitClose: order.BarAtEmitClose is null ? null : (decimal)order.BarAtEmitClose.Value,
                    BarAtEmitTime: DateTime.TryParse(order.BarAtEmitTime, out var bt) ? bt : null,
                    Tag: order.Tag,
                    EmittedAtUtc: order.ReceivedAtUtc));
            }
            catch (Exception ex)
            {
                lf.CreateLogger("IngestEndpoints").LogError(ex,
                    "orders event-log write failed for {orderId} — pending queue still has the row",
                    order.OrderId);
            }

            return Results.Ok(new
            {
                accepted = true,
                orderId = order.OrderId,
                state = order.State.ToString().ToLowerInvariant(),
                receivedAtUtc = order.ReceivedAtUtc,
            });
        });

        // Paper-trading SESSION SNAPSHOT — pushed at the end of every
        // `tradepro-paper --push` run. Carries per-strategy open
        // positions + recent fills. The Live tab on the Paper page
        // reads these to show "what just happened" without a separate
        // backtest-report flow. Snapshots are keyed by session_label
        // (typically "<symbol>-<date>") so a re-run overwrites.
        group.MapPost("/paper-snapshot", (JsonElement payload, IPaperSnapshotStore store) =>
        {
            if (payload.ValueKind != JsonValueKind.Object)
            {
                return Results.BadRequest(new { error = "payload must be a JSON object" });
            }
            var env = store.Put(payload);
            return Results.Ok(new
            {
                accepted = true,
                sessionLabel = env.SessionLabel,
                broker = env.Broker,
                strategyCount = env.StrategyCount,
                totalFills = env.TotalFills,
                receivedAtUtc = env.ReceivedAtUtc,
            });
        });

        // Broker account-state push from the Mac daemons (the IBKR PAPER
        // clone DUP656969 first). Upserts net-liquidation / cash /
        // unrealised+daily P&L + the full position book into
        // broker_account_state so the cockpit can render the algo clone's
        // OWN account row + per-position P&L. The live IBKRClient only sees
        // the personal IBKR_LIVE account, so without this push the clone is
        // invisible (£0/n.a). Keyed by broker — a re-push overwrites.
        group.MapPost("/account-state", async (JsonElement payload, NpgsqlDataSource db) =>
        {
            if (payload.ValueKind != JsonValueKind.Object)
                return Results.BadRequest(new { error = "payload must be a JSON object" });
            if (!payload.TryGetProperty("broker", out var brokerEl)
                || brokerEl.ValueKind != JsonValueKind.String
                || string.IsNullOrWhiteSpace(brokerEl.GetString()))
                return Results.BadRequest(new { error = "broker is required" });

            var broker = brokerEl.GetString()!.ToUpperInvariant();
            string? Str(string k) =>
                payload.TryGetProperty(k, out var v) && v.ValueKind == JsonValueKind.String
                    ? v.GetString() : null;
            decimal? Num(string k) =>
                payload.TryGetProperty(k, out var v) && v.ValueKind == JsonValueKind.Number
                    ? v.GetDecimal() : (decimal?)null;
            var positionsJson =
                payload.TryGetProperty("positions", out var posEl)
                && posEl.ValueKind == JsonValueKind.Array
                    ? posEl.GetRawText() : "[]";

            await using var conn = await db.OpenConnectionAsync();
            await conn.ExecuteAsync(@"
                INSERT INTO broker_account_state
                    (broker, account_id, currency, net_liquidation, total_cash,
                     unrealised_pnl, daily_pnl, positions, updated_at_utc)
                VALUES
                    (@broker, @account_id, @currency, @net_liquidation, @total_cash,
                     @unrealised_pnl, @daily_pnl, @positions::jsonb, NOW())
                ON CONFLICT (broker) DO UPDATE SET
                    account_id      = EXCLUDED.account_id,
                    currency        = EXCLUDED.currency,
                    net_liquidation = EXCLUDED.net_liquidation,
                    total_cash      = EXCLUDED.total_cash,
                    unrealised_pnl  = EXCLUDED.unrealised_pnl,
                    daily_pnl       = EXCLUDED.daily_pnl,
                    positions       = EXCLUDED.positions,
                    updated_at_utc  = NOW();",
                new
                {
                    broker,
                    account_id = Str("account_id"),
                    currency = Str("currency"),
                    net_liquidation = Num("net_liquidation"),
                    total_cash = Num("total_cash"),
                    unrealised_pnl = Num("unrealised_pnl"),
                    daily_pnl = Num("daily_pnl"),
                    positions = positionsJson,
                });
            return Results.Ok(new { accepted = true, broker });
        });

        // IBKR headlines read over the Gateway on the Mac (NEWS_IBKR_V1 route
        // B, tradepro-news-ibkr-gateway). One row per name per read is kept
        // even when a name had no headlines, so "read, nothing found" differs
        // from "never read".
        group.MapPost("/ibkr-news", async (JsonElement payload, NpgsqlDataSource db, CancellationToken ct) =>
        {
            var push = TradePro.Api.Providers.IBKR.IBKRNewsStore.ParsePush(payload, DateTimeOffset.UtcNow);
            if (push.Problem is not null) return Results.BadRequest(new { error = push.Problem });
            var stored = await TradePro.Api.Providers.IBKR.IBKRNewsStore.SaveAsync(db, push, ct);
            return Results.Ok(new { accepted = true, symbols = push.Symbols.Count, headlines = stored, readAtUtc = push.ReadAtUtc });
        });

        // Headline scores from the Mac's local model (tradepro-news-score).
        // Information only: stored apart from the headlines, read by no rule.
        group.MapPost("/ibkr-news-scores", async (JsonElement payload, NpgsqlDataSource db, CancellationToken ct) =>
        {
            var (problem, scores) = TradePro.Api.Providers.IBKR.IBKRNewsScoreStore.ParsePush(payload);
            if (problem is not null) return Results.BadRequest(new { error = problem });
            var stored = await TradePro.Api.Providers.IBKR.IBKRNewsScoreStore.SaveAsync(db, scores, ct);
            return Results.Ok(new { accepted = true, scores = stored });
        });

        // The Gateway news job reports how its run ended (also when it did not
        // run), so the desk can show it and a "read now" request is answered.
        group.MapPost("/ibkr-news-run", async (JsonElement payload, NpgsqlDataSource db, CancellationToken ct) =>
        {
            if (payload.ValueKind != JsonValueKind.Object
                || !payload.TryGetProperty("ok", out var okEl) || okEl.ValueKind is not (JsonValueKind.True or JsonValueKind.False))
                return Results.BadRequest(new { error = "ok (true/false) is required" });
            int? Int(string k) => payload.TryGetProperty(k, out var v) && v.ValueKind == JsonValueKind.Number ? v.GetInt32() : null;
            var detail = payload.TryGetProperty("detail", out var d) && d.ValueKind == JsonValueKind.String ? d.GetString() : null;
            await TradePro.Api.Providers.IBKR.IBKRNewsStore.FinishAsync(db, okEl.GetBoolean(), detail, Int("names"), Int("headlines"), ct);
            return Results.Ok(new { accepted = true });
        });

        // Paper-trading strategies catalog — Mac introspects its registry
        // and pushes the list so the UI can show "what's available".
        // One-slot store: new push overwrites prior. Run once per deploy
        // (or whenever a new @register_strategy class lands).
        group.MapPost("/paper-strategies", (JsonElement payload, IPaperStrategiesStore store) =>
        {
            if (payload.ValueKind != JsonValueKind.Object)
            {
                return Results.BadRequest(new { error = "payload must be a JSON object" });
            }
            store.Put(payload);
            var count = payload.TryGetProperty("count", out var c) ? c.GetInt32() : 0;
            return Results.Ok(new { accepted = true, count, receivedAtUtc = DateTime.UtcNow });
        });

        // Document upload — Mac extracts the file (PDF / HTML / TXT) and
        // pushes the structured manifest. Raw files stay on the Mac;
        // only the extracted text + structural metadata ship to the API.
        group.MapPost("/document", (JsonElement payload, IDocumentStore store) =>
        {
            if (payload.ValueKind != JsonValueKind.Object)
            {
                return Results.BadRequest(new { error = "payload must be a JSON object" });
            }
            var env = store.Put(payload);
            return Results.Ok(new
            {
                accepted = true,
                docId = env.DocId,
                title = env.Title,
                charCount = env.CharCount,
                linkedSymbols = env.LinkedSymbols,
                receivedAtUtc = env.ReceivedAtUtc,
            });
        });

        // Operational alert from a Mac daemon — surfaced in the cockpit
        // alert banner. First producer: a paper session that ABORTED
        // because it could not confirm its current position from the
        // broker (fail-closed). dedupKey collapses repeats into one row.
        group.MapPost("/alert", (JsonElement payload, IAlertStore store) =>
        {
            if (payload.ValueKind != JsonValueKind.Object)
            {
                return Results.BadRequest(new { error = "payload must be a JSON object" });
            }
            var title = JsonbHelpers.ReadString(payload, "title");
            if (string.IsNullOrWhiteSpace(title))
            {
                return Results.BadRequest(new { error = "alert requires a non-empty 'title'" });
            }
            var input = new AlertInput(
                Source: JsonbHelpers.ReadString(payload, "source") ?? "unknown",
                Severity: JsonbHelpers.ReadString(payload, "severity") ?? "warn",
                Code: JsonbHelpers.ReadString(payload, "code") ?? "",
                Title: title,
                Detail: JsonbHelpers.ReadString(payload, "detail") ?? "",
                StrategyId: JsonbHelpers.ReadString(payload, "strategyId"),
                Broker: JsonbHelpers.ReadString(payload, "broker"),
                Symbols: JsonbHelpers.ReadStringArray(payload, "symbols"),
                DedupKey: JsonbHelpers.ReadString(payload, "dedupKey"));
            var id = store.Raise(input);
            return Results.Ok(new { accepted = true, id, receivedAtUtc = DateTime.UtcNow });
        });

        // Auto-resolve: a producer clears its own alert when the underlying
        // condition self-heals (e.g. a paper session that aborted on a broker
        // blip and then seeded cleanly on its next run). Resolves every OPEN
        // alert with the given dedupKey so a transient critical doesn't leave
        // a sticky banner.
        group.MapPost("/alert/resolve", (JsonElement payload, IAlertStore store) =>
        {
            var dedupKey = JsonbHelpers.ReadString(payload, "dedupKey");
            if (string.IsNullOrWhiteSpace(dedupKey))
                return Results.BadRequest(new { error = "resolve requires a non-empty 'dedupKey'" });
            var resolvedBy = JsonbHelpers.ReadString(payload, "resolvedBy") ?? "producer:auto-resolve";
            var n = store.ResolveByDedupKey(dedupKey, resolvedBy);
            return Results.Ok(new { resolved = n, dedupKey });
        });

        return app;
    }
}
