using System.Net;
using System.Text.Json;
using Dapper;
using Npgsql;
using TradePro.Api.Oms;
using TradePro.Api.Providers.Trading212;

namespace TradePro.Api.Risk;

/// <summary>
/// Risk module Phase 2 — pre-trade gate. Sits between order approval
/// and broker dispatch. Each order goes through every gate in
/// sequence; ANY blocker → refused; all-pass → allowed (with optional
/// warnings).
///
/// Gates wired here (cheap — no external indicator data yet):
///   1. symbol_blacklist  — operator-curated do-not-trade list
///   2. order_size_cap    — qty + notional caps from settings
///   3. velocity_gate     — too many orders per strategy per minute
///   4. cash_check        — order cost vs T212 free × safety margin
///
/// Multi-indicator vetoes (RSI extreme, Bollinger touch, volume
/// divergence, LLM sentiment) come in a follow-up commit — they need
/// the indicator snapshot service to read latest values per symbol.
///
/// Every decision (allowed OR blocked) writes one row to risk_events
/// so the audit trail is complete. Fail-closed: if a gate's data
/// source is unreachable (DB blip, T212 down) and risk_fail_closed
/// is TRUE, the order is BLOCKED — better to refuse than to dispatch
/// blind.
/// </summary>
public sealed class RiskGate
{
    private readonly NpgsqlDataSource _db;
    private readonly Trading212DemoCashCache _cashCache;
    private readonly ILogger<RiskGate> _log;

    public RiskGate(
        NpgsqlDataSource db,
        Trading212DemoCashCache cashCache,
        ILogger<RiskGate> log)
    {
        _db = db;
        _cashCache = cashCache;
        _log = log;
    }

    public async Task<RiskCheckResult> EvaluateAsync(
        OmsOrder order, CancellationToken ct)
    {
        var failures = new List<RiskFailure>();
        var warnings = new List<RiskFailure>();
        var context = new Dictionary<string, object>();

        // Load settings once — single round-trip.
        var settings = await ReadSettingsAsync();
        context["settings_snapshot"] = settings;

        try
        {
            // Gate 1: blacklist
            var blacklisted = await IsBlacklistedAsync(order.Symbol);
            if (blacklisted is not null)
            {
                failures.Add(new RiskFailure(
                    "blacklist",
                    $"symbol {order.Symbol} is blacklisted: {blacklisted}"));
            }

            // Gate 2: order size cap (qty + notional)
            if (settings.MaxOrderQty > 0 && order.Qty > settings.MaxOrderQty)
            {
                failures.Add(new RiskFailure(
                    "order_size_cap",
                    $"qty {order.Qty} > cap {settings.MaxOrderQty}"));
            }
            // Notional needs a price. ApproveAsync ran BEFORE this with
            // an approval row that has the broker price — for now we
            // estimate as qty × avg_fill_price if filled, else skip.
            // (We can wire current_price from T212 positions cache later
            // if we want pre-fill notional caps.)
            if (settings.MaxOrderNotionalUsd > 0
                && order.AvgFillPrice is > 0m)
            {
                var notional = order.Qty * order.AvgFillPrice.Value;
                if (notional > settings.MaxOrderNotionalUsd)
                {
                    failures.Add(new RiskFailure(
                        "order_size_cap",
                        $"notional {notional:C0} > cap {settings.MaxOrderNotionalUsd:C0}"));
                }
            }

            // Gate 3: velocity
            if (settings.MaxOrdersPerMinute > 0
                && !string.IsNullOrWhiteSpace(order.StrategyId))
            {
                var perMin = await CountOrdersInLastMinuteAsync(order.StrategyId);
                if (perMin >= settings.MaxOrdersPerMinute)
                {
                    failures.Add(new RiskFailure(
                        "velocity_gate",
                        $"strategy {order.StrategyId} has {perMin} orders in the last minute "
                        + $"(cap {settings.MaxOrdersPerMinute}) — runaway protection"));
                }
            }

            // Gate 3c: strategy capital backstop (position-count cap).
            // A true dollar-notional cap needs a pre-fill price the OMS
            // doesn't have for market orders, so we cap the number of
            // concurrent open+pending positions per strategy instead. Under
            // the fixed-slot sizing model each position is ~capital/slots, so
            // capping the COUNT caps deployed capital. This is the OMS-level
            // backstop for the "full universe emitted, too_large_for_capital"
            // incident: the strategy-side top-N selection is the primary
            // control; this catches a runaway emission regardless of the
            // strategy (manual flood, bad config, replay bug). Counts BUYs
            // only — exits/sells reduce exposure and must never be blocked.
            if (settings.MaxOpenPositionsPerStrategy > 0
                && order.Side.Equals("BUY", StringComparison.OrdinalIgnoreCase)
                && !string.IsNullOrWhiteSpace(order.StrategyId))
            {
                var openCount = await CountOpenPositionsAsync(order.StrategyId, order.Id);
                if (openCount >= settings.MaxOpenPositionsPerStrategy)
                {
                    failures.Add(new RiskFailure(
                        "strategy_position_cap",
                        $"strategy {order.StrategyId} already has {openCount} open/pending "
                        + $"positions (cap {settings.MaxOpenPositionsPerStrategy}) — capital "
                        + "backstop; the universe is too large for the configured capital"));
                }
            }

            // Gate 3b: market hours — never send an order into a CLOSED
            // venue. Spot FX is 24/5; reject FX orders on the weekend
            // regardless of which strategy/path emitted them or what the
            // (possibly stale, replayed) bar timestamp said. This is the
            // universal backstop for the "weekend duplicate flood": the
            // strategy-level guard can be bypassed (manual trigger,
            // replayed Friday bars); the risk engine cannot. Wall-clock
            // (UTC now), NOT the bar/order timestamp.
            if (IsFxSymbol(order.Symbol) && !FxMarketOpenUtc(DateTime.UtcNow))
            {
                failures.Add(new RiskFailure(
                    "market_closed",
                    $"FX market is closed (weekend) — refusing {order.Symbol}"));
            }

            // Gate 3b-ii: US equity market hours. Orders placed after the
            // cash-session close (or pre-open / weekend) don't fill — they
            // sit SUBMITTED queued for the next open (the exact cause of the
            // 10 stuck ichimoku_equity orders placed at 20:47 UTC, after the
            // 20:00 UTC EDT close). The trader's rule: "if market is closed,
            // don't send the order." Wall-clock now, converted to NY so it's
            // DST-correct (close is 20:00 UTC in summer, 21:00 UTC in winter).
            // AN EXIT IS NOT AN ENTRY, and conflating them cost 47 exits.
            //
            // Owner, 20 Sep 2026: "som of the orders execute outsode us hours
            // as well so tey ca close." IBKR works exits in the extended
            // session; refusing them strands a position someone wanted out of.
            //
            // The damage, measured 21 Sep: mean_reversion_swing_ibkr had
            // 12 positions open and had closed NONE — 47 exit attempts, zero
            // reaching the broker, every one BLOCKED here as "market_closed"
            // and then cancelled "superseded by newer order" when the */15
            // daemon raised a replacement to be blocked in turn.
            //
            // The strategy-side guard was fixed on 20 Sep (Strategy.placeable_now
            // grew is_exit). THIS gate is a second, independent copy of the same
            // rule — the duplicate-definition shape that is this codebase's most
            // common bug. One site was fixed and the other kept refusing.
            //
            // The asymmetry is deliberate and is the same one Gate 3c already
            // states ("exits/sells reduce exposure and must never be blocked"):
            // an entry deferred is a missed opportunity; an EXIT deferred is an
            // open risk nobody chose to keep.
            //
            //   NON-TRADING DAY (weekend/holiday)  -> refuse BOTH. Nothing fills.
            //   TRADING DAY, outside the session   -> allow the EXIT, hold the entry.
            //
            // SELL counts as an exit because every sleeve routed here is
            // long-only. If a shorting strategy is ever added, a SELL could
            // OPEN a position and this must consult the book instead.
            if (IsUsEquitySymbol(order.Symbol))
            {
                var isExit = order.Side.Equals("SELL", StringComparison.OrdinalIgnoreCase);
                if (!UsEquityTradingDayUtc(DateTime.UtcNow))
                {
                    failures.Add(new RiskFailure(
                        "market_closed",
                        $"US equity has no session at all today (weekend/holiday) — "
                        + $"refusing {order.Symbol} {order.Side}. Nothing fills, and a "
                        + "*/15 daemon would raise a replacement every tick."));
                }
                else if (!isExit && !UsEquityMarketOpenUtc(DateTime.UtcNow))
                {
                    failures.Add(new RiskFailure(
                        "market_closed",
                        $"US equity is outside its regular session — holding the ENTRY "
                        + $"{order.Symbol} (would queue unfilled until next open). An "
                        + "EXIT would be allowed through: the exchange trades today."));
                }
            }

            // Gate 3c: broker capability — Trading 212's public API is
            // Invest-only (equities + ETFs); it CANNOT trade FX/CFD. An FX
            // order routed to T212 (mis-config, or a manual trigger that
            // picked the default broker) can never fill — reject it here so
            // it doesn't sit PENDING or get rejected noisily downstream.
            // FX belongs on IG. (This is the "T212 ✗ FX" the UI flags.)
            if (IsFxSymbol(order.Symbol)
                && order.Broker.StartsWith("T212", StringComparison.OrdinalIgnoreCase))
            {
                failures.Add(new RiskFailure(
                    "broker_capability",
                    $"T212 cannot trade FX ({order.Symbol}) — its API is equity-only; route FX to IG"));
            }

            // Gate 3d: OVERSELL GUARD — you may not sell what you do not hold.
            //
            // THE INCIDENT, 1 Oct 2026. mean_reversion_swing_ibkr sold ESNT
            // twenty-three times between 00:15 and 06:43, 118 shares each
            // time, turning a +118 long into a -2,596 SHORT. momentum_pullback
            // did the same to CLF nine times: +261 -> -2,088. Both sleeves are
            // long-only; neither can hold a short by design.
            //
            // The cause was not the exit rule. Fill recording had been broken
            // since 29 Sep, so the OMS never learned the sells had filled, the
            // strategy kept reading "ESNT 118 open", and it re-sold the full
            // size every cycle. Every order logged qty=118 held=2, identical,
            // all night.
            //
            // Gate 3b-ii above already predicted this exact hole:
            //   "SELL counts as an exit because every sleeve routed here is
            //    long-only. If a shorting strategy is ever added, a SELL could
            //    OPEN a position and this must consult the book instead."
            // No shorting strategy was added. A broken feedback loop was
            // enough to make a long-only sleeve behave like one.
            //
            // WHY THE LEDGER AND NOT THE BROKER. The obvious check is "ask the
            // broker what we hold", but the broker snapshot is pushed by the
            // very daemon whose failure caused this — a guard that depends on
            // the thing that broke is not a guard. oms_orders is local, is
            // written before dispatch, and recorded all twenty-three. Measured
            // 1 Oct, the ledger net and the broker agreed exactly:
            //     ESNT  ledger -2596   broker -2596
            //     CLF   ledger -2088   broker -2088
            // So the cheap, dependency-free source is also the accurate one.
            //
            // This is a BACKSTOP, not the fix. The exit path should still read
            // the broker and fill recording still has to work. But those are
            // call sites, and this desk's recurring failure is a rule applied
            // at one call site and missed at the next. Every order passes
            // through here, so this cannot be bypassed by a new strategy, a
            // replayed bar, or a manual curl.
            if (string.Equals(order.Side, "SELL", StringComparison.OrdinalIgnoreCase))
            {
                var held = await LedgerNetPositionAsync(
                    order.Broker, order.StrategyId, order.Symbol, order.Id);
                context["ledger_net_position"] = held;

                var verdict = OversellVerdict(
                    order.Qty, held, order.Symbol, order.StrategyId, order.Broker);
                if (verdict is not null) failures.Add(verdict);
            }

            // Gate 4a: sentiment veto on BUYs. Reads the latest score
            // from sentiment_scores; vetoes new entries when the LLM
            // says the recent news is materially negative. Never blocks
            // SELLs (those are defensive exits — we WANT out when
            // sentiment turns). No-op when no score exists or the
            // score is too old (max_age setting).
            if (settings.SentimentBuyVetoScore < 0
                && string.Equals(order.Side, "BUY", StringComparison.OrdinalIgnoreCase))
            {
                var sent = await ReadLatestSentimentAsync(order.Symbol);
                if (sent is not null
                    && sent.Value.ageMinutes <= settings.SentimentMaxAgeMinutes
                    && sent.Value.score < settings.SentimentBuyVetoScore)
                {
                    failures.Add(new RiskFailure(
                        "sentiment_negative",
                        $"sentiment {sent.Value.score:F2} ({sent.Value.classification}) "
                        + $"on {order.Symbol} below veto threshold "
                        + $"{settings.SentimentBuyVetoScore:F2}; "
                        + $"scored {sent.Value.ageMinutes:F0}min ago"));
                }
            }

            // Gate 4-floor: hard minimum free cash. Runs even PRE-FILL (no
            // price needed), unlike the notional cash_check below which is
            // skipped until an order has a price. A near-empty demo account
            // blocks new BUYs LOCALLY with a clear reason instead of firing
            // a whole basket that T212 rejects en masse with
            // insufficient-free-for-stocks (the zero-fill root cause). 0
            // disables it (operator-tunable via risk_min_free_to_trade_usd).
            //
            // BUY-ONLY BY DESIGN: capital gates never block SELLs. A SELL is
            // a defensive exit / de-risk — it FREES capital and must always
            // be allowed to fill even when buying power is exhausted. Only
            // new BUYs (which CONSUME capital) are gated here and in
            // cash_check below. Do not add Side-agnostic capital checks.
            if (settings.MinFreeToTradeUsd > 0
                && string.Equals(order.Broker, "T212_DEMO", StringComparison.OrdinalIgnoreCase)
                && string.Equals(order.Side, "BUY", StringComparison.OrdinalIgnoreCase))
            {
                try
                {
                    var cash = await _cashCache.GetAsync(ct);
                    if (cash.Free is decimal free)
                    {
                        context["t212_free"] = free;
                        if (free < (decimal)settings.MinFreeToTradeUsd)
                        {
                            failures.Add(new RiskFailure(
                                "buying_power_floor",
                                $"T212 demo free {free:C0} below minimum {settings.MinFreeToTradeUsd:C0} "
                                + "to trade — top up / reset the demo account"));
                        }
                    }
                }
                catch (Exception ex)
                {
                    _log.LogWarning(ex, "buying_power_floor failed to evaluate");
                }
            }

            // Gate 4: cash check (T212 demo only — we only know its cash)
            if (settings.CashSafetyMargin > 0
                && string.Equals(order.Broker, "T212_DEMO", StringComparison.OrdinalIgnoreCase)
                && string.Equals(order.Side, "BUY", StringComparison.OrdinalIgnoreCase)
                && order.AvgFillPrice is > 0m)
            {
                var orderCost = order.Qty * order.AvgFillPrice.Value;
                try
                {
                    var cash = await _cashCache.GetAsync(ct);
                    if (cash.HttpStatus == (int)HttpStatusCode.TooManyRequests
                        && cash.Free is null)
                    {
                        if (settings.FailClosed)
                            failures.Add(new RiskFailure(
                                "cash_check",
                                "T212 cash unavailable (rate-limited, no cache) and risk_fail_closed=TRUE"));
                        else
                            warnings.Add(new RiskFailure(
                                "cash_check",
                                "T212 cash unavailable; risk_fail_closed=FALSE so allowed"));
                    }
                    else
                    {
                        var available = (cash.Free ?? 0m) * (decimal)settings.CashSafetyMargin;
                        context["t212_free"] = cash.Free ?? 0m;
                        context["available_after_margin"] = available;
                        context["order_cost"] = orderCost;
                        if (orderCost > available)
                        {
                            failures.Add(new RiskFailure(
                                "cash_check",
                                $"order cost {orderCost:C0} > available {available:C0} "
                                + $"(T212 free {cash.Free:C0} × safety {settings.CashSafetyMargin:P0})"));
                        }
                    }
                }
                catch (Exception ex)
                {
                    _log.LogWarning(ex, "cash_check failed to evaluate");
                    if (settings.FailClosed)
                        failures.Add(new RiskFailure(
                            "cash_check",
                            $"cash gate errored and risk_fail_closed=TRUE: {ex.Message}"));
                }
            }
        }
        catch (Exception ex) when (settings.FailClosed)
        {
            _log.LogError(ex, "risk gate evaluation errored — failing closed");
            failures.Add(new RiskFailure(
                "gate_internal",
                $"risk gate internal error and fail_closed=TRUE: {ex.Message}"));
        }

        var passed = failures.Count == 0;
        var decision = passed ? "ALLOWED" : "BLOCKED";

        // Write one risk_events row per failure (so each gate has its
        // own audit line) + one ALLOWED row when everything passed.
        await PersistEventsAsync(order, decision, failures, warnings, context);

        return new RiskCheckResult(passed, failures, warnings, context);
    }

    // ─────────────────────────────────────────────────────────────────

    // FX symbol = IG epic "CS.D.<PAIR>.<size>.IP" or a bare 6-letter
    // currency pair. Used by the market-hours gate.
    private static bool IsFxSymbol(string symbol)
    {
        var s = (symbol ?? "").ToUpperInvariant();
        if (s.StartsWith("CS.D."))
        {
            var parts = s.Split('.');
            if (parts.Length >= 4
                && System.Text.RegularExpressions.Regex.IsMatch(parts[2], "^[A-Z]{6}$"))
                return true;
        }
        return System.Text.RegularExpressions.Regex.IsMatch(s, "^[A-Z]{6}$");
    }

    // Spot FX is 24/5: opens Sun ~21:00 UTC, closes Fri ~21:00 UTC,
    // closed all Saturday. Wall-clock (UTC now), not the order timestamp.
    private static bool FxMarketOpenUtc(DateTime nowUtc) => nowUtc.DayOfWeek switch
    {
        DayOfWeek.Saturday => false,
        DayOfWeek.Sunday => nowUtc.Hour >= 21,
        DayOfWeek.Friday => nowUtc.Hour < 21,
        _ => true,
    };

    // US equity = T212 "AAPL_US_EQ" / any "<TICKER>_EQ" form. NOT FX
    // (6-letter pairs are caught by IsFxSymbol first). Bare tickers are
    // ambiguous (could be UK/other), so we only gate the explicit US_EQ
    // form the equity strategies actually emit — conservative on purpose.
    private static bool IsUsEquitySymbol(string symbol)
    {
        var s = (symbol ?? "").ToUpperInvariant();
        return s.EndsWith("_US_EQ") || s.EndsWith("_EQ");
    }

    private static readonly TimeZoneInfo? _nyTz = ResolveNyTz();
    private static TimeZoneInfo? ResolveNyTz()
    {
        foreach (var id in new[] { "America/New_York", "Eastern Standard Time" })
        {
            try { return TimeZoneInfo.FindSystemTimeZoneById(id); }
            catch { /* try next */ }
        }
        return null;
    }

    // US cash session: 09:30–16:00 America/New_York, weekdays. Converting
    // UTC→NY keeps it DST-correct without hardcoding the seasonal UTC
    // offset. Holidays are not modelled — a holiday order just queues,
    // which is a minor, safe degradation. If the tz database is missing
    // (shouldn't happen on the EC2 image), fall back to the EDT window so
    // we still gate the common (summer) case rather than failing open.
    /// <summary>
    /// Does the NYSE have a session on this DATE at all — clock ignored.
    ///
    /// Distinct from UsEquityMarketOpenUtc, which answers "is the regular
    /// session running". That is the right question for an entry and the wrong
    /// one for an exit, which IBKR will work pre/post-market. What nothing can
    /// do is fill on a Saturday.
    ///
    /// Holidays are NOT modelled here and that is stated rather than implied:
    /// this is a weekday check. A holiday slips through as "trading day", so an
    /// exit may be raised and sit unfilled — the same outcome as before this
    /// change, and strictly better than refusing every real out-of-hours exit
    /// for the ten days a year a holiday falls on a weekday.
    /// </summary>
    private static bool UsEquityTradingDayUtc(DateTime nowUtc)
    {
        DateTime ny;
        if (_nyTz is not null)
            ny = TimeZoneInfo.ConvertTimeFromUtc(
                DateTime.SpecifyKind(nowUtc, DateTimeKind.Utc), _nyTz);
        else
            ny = nowUtc.AddHours(-4);
        return ny.DayOfWeek is not (DayOfWeek.Saturday or DayOfWeek.Sunday);
    }

    /// <summary>Public so the desk's data-reload guard asks the SAME session
    /// question as the order gate — one definition, not two.</summary>
    public static bool UsEquityMarketOpenUtc(DateTime nowUtc)
    {
        DateTime ny;
        if (_nyTz is not null)
            ny = TimeZoneInfo.ConvertTimeFromUtc(
                DateTime.SpecifyKind(nowUtc, DateTimeKind.Utc), _nyTz);
        else
            ny = nowUtc.AddHours(-4); // EDT fallback

        if (ny.DayOfWeek is DayOfWeek.Saturday or DayOfWeek.Sunday) return false;
        var mins = ny.Hour * 60 + ny.Minute;
        return mins >= 9 * 60 + 30 && mins < 16 * 60;
    }

    private async Task<string?> IsBlacklistedAsync(string symbol)
    {
        await using var conn = await _db.OpenConnectionAsync();
        // Match both the natural ticker and the T212 broker form
        // (AAPL vs AAPL_US_EQ) — blacklist applies regardless of
        // how the order was named.
        var bareTicker = symbol;
        var underscore = symbol.IndexOf('_');
        if (underscore > 0) bareTicker = symbol[..underscore];
        return await conn.QueryFirstOrDefaultAsync<string>(@"
            SELECT reason FROM symbol_blacklist
            WHERE ticker = @symbol OR ticker = @bareTicker
            LIMIT 1;",
            new { symbol, bareTicker });
    }

    private async Task<int> CountOrdersInLastMinuteAsync(string strategyId)
    {
        await using var conn = await _db.OpenConnectionAsync();
        // Look at the actual oms_orders table — simpler than maintaining
        // risk_velocity_window for Day 1 (and accurate even when the
        // worker crashes and misses the bucket bump).
        return await conn.ExecuteScalarAsync<int>(@"
            SELECT COUNT(*) FROM oms_orders
            WHERE strategy_id = @strategyId
              AND created_at_utc >= NOW() - INTERVAL '1 minute';",
            new { strategyId });
    }

    /// <summary>
    /// Count this strategy's concurrent IN-FLIGHT buy orders — the
    /// non-terminal orders simultaneously tying up capital. Deliberately
    /// excludes FILLED: a filled BUY later closed by a SELL is flat, but both
    /// rows persist, so counting FILLED would inflate over a trading day and
    /// false-block. The incident this guards against is a single-cycle FLOOD
    /// (125 PENDING at once), which the in-flight count catches exactly.
    /// Excludes the order under evaluation (already SUBMITTED when the gate
    /// runs) so the cap admits exactly N concurrent positions.
    /// </summary>
    private async Task<int> CountOpenPositionsAsync(string strategyId, Guid excludeId)
    {
        await using var conn = await _db.OpenConnectionAsync();
        return await conn.ExecuteScalarAsync<int>(@"
            SELECT COUNT(*) FROM oms_orders
            WHERE strategy_id = @strategyId
              AND id <> @excludeId
              AND side = 'BUY'
              AND state IN ('PENDING_APPROVAL', 'SUBMITTED', 'WORKING', 'PARTIALLY_FILLED');",
            new { strategyId, excludeId });
    }

    /// <summary>
    /// The oversell decision, as a pure function of (qty, ledger net).
    ///
    /// Deliberately separated from the database read so it can be tested as
    /// BEHAVIOUR rather than as source text. The sibling market-hours gate is
    /// covered by a source-slice test, and this desk has already been bitten
    /// by exactly that: a retry made placement unreachable for two sessions
    /// while every source-slice assertion still passed. A test that reads code
    /// cannot see a branch that never runs.
    ///
    /// Returns null to allow, or the RiskFailure that refuses.
    /// </summary>
    public static RiskFailure? OversellVerdict(
        decimal qty, decimal ledgerNet,
        string symbol, string? strategyId, string broker)
    {
        if (ledgerNet <= 0m)
            return new RiskFailure(
                "oversell",
                $"REFUSING to sell {qty} {symbol}: the order ledger shows a net "
                + $"position of {ledgerNet} for {strategyId} on {broker}. Selling "
                + "now OPENS a short, and every sleeve routed here is long-only. "
                + "If the position really is open, the fill feed is broken — fix "
                + "that rather than relaxing this.");

        if (qty > ledgerNet)
            return new RiskFailure(
                "oversell",
                $"REFUSING to sell {qty} {symbol}: the ledger shows only "
                + $"{ledgerNet} held by {strategyId} on {broker}. Sell the held "
                + "size or less.");

        return null;
    }

    /// <summary>
    /// How much of <paramref name="symbol"/> this strategy can still sell:
    ///
    ///     FILLED net  (what actually executed)
    ///   − in-flight SELLs (what we have already committed to selling)
    ///
    /// WHY FILLS AND NOT ORDER QUANTITIES (fixed 5 Oct 2026). The first
    /// version summed oms_orders.qty by state, which counts what we ASKED
    /// for. A submitted-but-unfilled BUY therefore inflated the holding:
    /// after the covers landed the guard read AAPL +9 against 1 actually
    /// held, and MET +31 against 1 — it would have permitted selling thirty
    /// shares we did not own. That is the guard being LOOSE, which is the
    /// quiet failure: it refuses nothing and protects nothing.
    ///
    /// oms_positions (ListPositionsAsync) has always summed oms_fills, so
    /// the guard and the positions view disagreed by construction, and
    /// sync-from-broker could reconcile one while the other stayed wrong.
    /// Same source now, so reconciling the book reconciles the guard.
    ///
    /// WHY IN-FLIGHT SELLS ARE SUBTRACTED RATHER THAN IGNORED. Fills alone
    /// are not enough: the 1 Oct runaway re-sold every ~17 minutes, far
    /// faster than IBKR confirmed fills, so a fills-only check would have
    /// waved the entire flood through. Subtracting what is already working
    /// makes the SECOND sell see zero remaining and refuse — which is
    /// exactly where it had to stop.
    ///
    /// Soft-deleted orders are excluded, matching ListPositionsAsync: an OMS
    /// reset stamps deleted_at and those fills no longer describe the book.
    /// </summary>
    private async Task<decimal> LedgerNetPositionAsync(
        string broker, string? strategyId, string symbol, Guid excludeId)
    {
        await using var conn = await _db.OpenConnectionAsync();
        return await conn.ExecuteScalarAsync<decimal>(@"
            WITH filled AS (
                SELECT COALESCE(SUM(
                           CASE WHEN o.side = 'BUY' THEN f.qty ELSE -f.qty END), 0) AS net
                FROM oms_orders o
                JOIN oms_fills f ON f.order_id = o.id
                WHERE o.broker = @broker
                  AND o.symbol = @symbol
                  AND o.id <> @excludeId
                  AND o.deleted_at IS NULL
                  AND (o.strategy_id = @strategyId
                       OR (@strategyId IS NULL AND o.strategy_id IS NULL))
            ),
            working AS (
                SELECT COALESCE(SUM(GREATEST(o.qty - COALESCE(o.filled_qty, 0), 0)), 0) AS pending
                FROM oms_orders o
                WHERE o.broker = @broker
                  AND o.symbol = @symbol
                  AND o.id <> @excludeId
                  AND o.deleted_at IS NULL
                  AND o.side = 'SELL'
                  AND o.state IN ('SUBMITTED', 'WORKING', 'PARTIALLY_FILLED')
                  AND (o.strategy_id = @strategyId
                       OR (@strategyId IS NULL AND o.strategy_id IS NULL))
            )
            SELECT filled.net - working.pending FROM filled, working;",
            new { broker, symbol, strategyId, excludeId });
    }

    private async Task<RiskSettings> ReadSettingsAsync()
    {
        await using var conn = await _db.OpenConnectionAsync();
        var rows = (await conn.QueryAsync<(string key, string value_text)>(@"
            SELECT key, value::text AS value_text
            FROM app_settings_kv
            WHERE key IN (
                'risk_max_order_qty',
                'risk_max_order_notional_usd',
                'risk_max_orders_per_minute',
                'risk_cash_safety_margin',
                'risk_min_free_to_trade_usd',
                'risk_fail_closed',
                'risk_sentiment_buy_veto_score',
                'risk_sentiment_max_age_minutes',
                'risk_max_open_positions_per_strategy'
            );")).ToDictionary(r => r.key, r => r.value_text);

        T Parse<T>(string key, T fallback)
        {
            if (!rows.TryGetValue(key, out var raw) || string.IsNullOrEmpty(raw)) return fallback;
            try { return JsonSerializer.Deserialize<T>(raw)!; }
            catch { return fallback; }
        }

        return new RiskSettings(
            MaxOrderQty: Parse("risk_max_order_qty", 0m),
            MaxOrderNotionalUsd: Parse("risk_max_order_notional_usd", 0m),
            MaxOrdersPerMinute: Parse("risk_max_orders_per_minute", 0),
            CashSafetyMargin: Parse("risk_cash_safety_margin", 0.0),
            // 0 disables the floor (operator opts in). When set, blocks new
            // BUYs whenever T212 demo free cash is below this — the local
            // backstop for buying-power exhaustion.
            MinFreeToTradeUsd: Parse("risk_min_free_to_trade_usd", 0.0),
            FailClosed: Parse("risk_fail_closed", true),
            // 0 disables the sentiment veto entirely (useful while the
            // local LLM is calibrating + we haven't seen real signal
            // quality yet — per the paper-eval methodology in
            // project_overnight_risk_options).
            SentimentBuyVetoScore: Parse("risk_sentiment_buy_veto_score", -0.5),
            SentimentMaxAgeMinutes: Parse("risk_sentiment_max_age_minutes", 60),
            // Capital backstop: max concurrent in-flight BUYs per strategy.
            // 0 disables (operator opts in, like the other caps). Seeded to 80
            // in migration 037 — comfortably above the equity sleeves' 51
            // legitimate slots, so it only ever trips on a runaway emission.
            MaxOpenPositionsPerStrategy: Parse("risk_max_open_positions_per_strategy", 0));
    }

    private async Task<(double score, string classification, double ageMinutes)?>
        ReadLatestSentimentAsync(string symbol)
    {
        var bare = symbol.Trim().ToUpperInvariant();
        var underscore = bare.IndexOf('_');
        if (underscore > 0) bare = bare[..underscore];
        await using var conn = await _db.OpenConnectionAsync();
        var row = await conn.QueryFirstOrDefaultAsync<(double score, string classification, DateTime scored_at_utc)?>(@"
            SELECT score, classification, scored_at_utc
            FROM sentiment_scores
            WHERE symbol = @bare OR symbol = @symbol
            ORDER BY scored_at_utc DESC
            LIMIT 1;",
            new { bare, symbol });
        if (row is null) return null;
        var age = (DateTime.UtcNow - row.Value.scored_at_utc).TotalMinutes;
        return (row.Value.score, row.Value.classification, age);
    }

    private async Task PersistEventsAsync(
        OmsOrder order, string decision,
        List<RiskFailure> failures, List<RiskFailure> warnings,
        Dictionary<string, object> context)
    {
        var ctxJson = JsonSerializer.Serialize(context);
        await using var conn = await _db.OpenConnectionAsync();
        if (failures.Count == 0)
        {
            // ALLOWED — one row that captures "every gate passed."
            await conn.ExecuteAsync(@"
                INSERT INTO risk_events
                    (order_id, strategy_id, symbol, side, qty, broker,
                     decision, gate, reason, detail_json)
                VALUES (@orderId, @strategyId, @symbol, @side, @qty, @broker,
                        @decision, 'all_gates', 'all gates passed', @ctxJson::jsonb);",
                new
                {
                    orderId = order.Id, strategyId = order.StrategyId ?? "",
                    symbol = order.Symbol, side = order.Side, qty = order.Qty,
                    broker = order.Broker, decision, ctxJson,
                });
            return;
        }
        // BLOCKED — one row per failure + warnings as separate rows so
        // the /risk audit panel can show each one with its own
        // (gate, reason) pair.
        foreach (var f in failures)
        {
            await conn.ExecuteAsync(@"
                INSERT INTO risk_events
                    (order_id, strategy_id, symbol, side, qty, broker,
                     decision, gate, reason, detail_json)
                VALUES (@orderId, @strategyId, @symbol, @side, @qty, @broker,
                        @decision, @gate, @reason, @ctxJson::jsonb);",
                new
                {
                    orderId = order.Id, strategyId = order.StrategyId ?? "",
                    symbol = order.Symbol, side = order.Side, qty = order.Qty,
                    broker = order.Broker, decision,
                    gate = f.Gate, reason = f.Reason, ctxJson,
                });
        }
        foreach (var w in warnings)
        {
            await conn.ExecuteAsync(@"
                INSERT INTO risk_events
                    (order_id, strategy_id, symbol, side, qty, broker,
                     decision, gate, reason, detail_json)
                VALUES (@orderId, @strategyId, @symbol, @side, @qty, @broker,
                        'ALLOWED', @gate, @reason, @ctxJson::jsonb);",
                new
                {
                    orderId = order.Id, strategyId = order.StrategyId ?? "",
                    symbol = order.Symbol, side = order.Side, qty = order.Qty,
                    broker = order.Broker,
                    gate = w.Gate, reason = "WARN: " + w.Reason, ctxJson,
                });
        }
    }

    private sealed record RiskSettings(
        decimal MaxOrderQty,
        decimal MaxOrderNotionalUsd,
        int MaxOrdersPerMinute,
        double CashSafetyMargin,
        double MinFreeToTradeUsd,
        bool FailClosed,
        double SentimentBuyVetoScore,
        int SentimentMaxAgeMinutes,
        int MaxOpenPositionsPerStrategy);
}

public sealed record RiskFailure(string Gate, string Reason);

public sealed record RiskCheckResult(
    bool Passed,
    IReadOnlyList<RiskFailure> Failures,
    IReadOnlyList<RiskFailure> Warnings,
    IReadOnlyDictionary<string, object> Context);
