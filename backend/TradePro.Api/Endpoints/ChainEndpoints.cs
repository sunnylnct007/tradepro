using TradePro.Api.Providers.IBKR;

namespace TradePro.Api.Endpoints;

/// <summary>
/// G3 chain feed (TRADEPRO_SPEC_V2.md — "THE blocking build" for Product 1,
/// Wheel Companion): real bid/ask/delta/OI option-chain data proxied live from
/// IBKR, ONE implementation for every consumer (Wheel Companion candidates,
/// the Symbol Lab options panel, and the existing OptionsDesk wheel-candidate
/// UI) instead of three separate integrations. Pure live proxy, same pattern
/// as <c>IBKRClient.GetPriceHistoryAsync</c> for equities — no persistence,
/// nothing to migrate.
///
/// LIVE-VERIFIED against the real IBKR paper account 2 Aug 2026 (SPY: real
/// conid, real strikes, real delta/gamma/theta/vega/OI from IBKR's tick
/// greeks). bid/ask/last were null in that check — plausibly just the
/// market being closed at the time rather than a feed bug; re-verify
/// in-session before trusting bid/ask for real premium sizing. The field
/// codes themselves are still cross-checked against an open-source client
/// rather than IBKR's own docs (their field-reference page 403's from this
/// environment).
/// </summary>
public static class ChainEndpoints
{
    public static IEndpointRouteBuilder MapChainEndpoints(this IEndpointRouteBuilder app)
    {
        var group = app.MapGroup("/ibkr/chain").WithTags("IBKR Chain");

        // GET /api/ibkr/chain/{symbol}/months — cheap first call: underlying conid +
        // available expiration months, for a month picker before the fuller (and
        // more IBKR-call-expensive) chain request below.
        group.MapGet("/{symbol}/months", async (string symbol, IBKRClient ibkr, CancellationToken ct) =>
        {
            var r = await ibkr.GetOptionMonthsAsync(symbol, ct);
            return Results.Ok(new
            {
                symbol = symbol.Trim().ToUpperInvariant(),
                underlyingConId = r.ConId,
                months = r.Months,
                error = r.Error,
            });
        });

        // GET /api/ibkr/chain/{symbol}?month=AUG26&right=P&maxStrikes=20
        // Full chain for one expiration: strikes -> contracts -> batched quote
        // snapshot. `right` = "C", "P", or omitted for both. `maxStrikes` bounds
        // IBKR call volume by keeping only the N strikes nearest spot per side —
        // a wheel candidate never needs the full chain, just near-the-money.
        group.MapGet("/{symbol}", async (
            string symbol, string? month, string? right, int? maxStrikes, string? expiry,
            int? targetDte, decimal? minPct, decimal? maxPct, bool? fresh, bool? resolveOnly, int? maxAgeHours,
            IBKRClient ibkr, OptionContractStore store, CancellationToken ct) =>
        {
            var sym = symbol.Trim().ToUpperInvariant();
            // Optional exact-expiry filter (yyyyMMdd or yyyy-MM-dd) — the weekly
            // discriminator the short-dated tier needs (SPEC §1: Aug21 clears the
            // MRVL print, Sep04 holds through it — same month, different trade).
            var expiryFilter = string.IsNullOrWhiteSpace(expiry)
                ? null : expiry.Replace("-", "").Trim();
            if (expiryFilter is not null && (expiryFilter.Length != 8 || !expiryFilter.All(char.IsDigit)))
                return Results.BadRequest(new { error = $"expiry must be yyyyMMdd, got '{expiry}'" });

            var monthsResult = await ibkr.GetOptionMonthsAsync(sym, ct);
            if (monthsResult.Error is not null || monthsResult.ConId is null)
                return Results.Ok(new ChainResponse(
                    sym, monthsResult.ConId, null, null, Array.Empty<ChainLeg>(),
                    monthsResult.Error ?? $"no underlying contract for {sym}"));
            var underlyingConId = monthsResult.ConId.Value;

            // THE MONTH MUST COME FROM THE TENOR, NOT THE LIST ORDER (10 Nov 2026).
            // With no explicit month this took Months.First() — the NEAREST listed
            // month — and only then looked for the expiry closest to targetDte
            // INSIDE it. A 38-day spread asked on 10 Nov was therefore priced off
            // NOV26, a month that cannot hold a December expiry, and the desk
            // reported "IBKR returned NO strikes for conid 4391 month NOV26" on AMD
            // — a symbol with a full chain. Pick the month whose standard expiry
            // (third Friday) is nearest today + targetDte; the per-expiry pick
            // below then chooses the weekly inside it.
            // AN EXPLICIT EXPIRY NAMES ITS MONTH (28 Nov 2026). Exposure, covered
            // calls and the put book ask ?expiry=20270115 with no month; the month
            // then came from targetDte (unset → the FIRST listed month, DEC26),
            // which cannot hold a 15 Jan expiry — "no contracts resolved for ABBV
            // DEC26". The expiry's own month is the only month that can.
            var monthFromExpiry = expiryFilter is null ? null : MonthOfExpiry(expiryFilter);
            var chosenMonth = string.IsNullOrWhiteSpace(month) && monthFromExpiry is not null
                ? (monthsResult.Months.FirstOrDefault(m => string.Equals(m, monthFromExpiry, StringComparison.OrdinalIgnoreCase)) ?? monthFromExpiry)
                : string.IsNullOrWhiteSpace(month)
                ? PickMonth(monthsResult.Months, DateOnly.FromDateTime(DateTime.UtcNow), targetDte)
                : monthsResult.Months.FirstOrDefault(
                      m => string.Equals(m, month, StringComparison.OrdinalIgnoreCase))
                  ?? month;
            if (string.IsNullOrWhiteSpace(chosenMonth))
                return Results.Ok(new ChainResponse(
                    sym, underlyingConId, null, null, Array.Empty<ChainLeg>(),
                    $"no expiration months available for {sym}"));

            var rights = string.IsNullOrWhiteSpace(right)
                ? new[] { "C", "P" }
                : new[] { right.Trim().ToUpperInvariant() };

            // Spot, for near-the-money filtering. Unlike the equity-history path,
            // this ISN'T optional here: secdef/info needs a strike per call (see
            // GetOptionContractsAsync), so without a spot to rank by we'd have to
            // resolve EVERY listed strike individually — a null spot fails the
            // whole request rather than silently doing that.
            //
            // Live-verified 2 Aug 2026: IBKR's marketdata/snapshot needs a
            // "warm-up" — the FIRST request against a conid that isn't already
            // subscribed often comes back with the field still empty, and a
            // second request ~1s later returns the real value (documented IBKR
            // behaviour, confirmed here by hand: an immediate retry against SPY
            // succeeded where the first call returned nothing). One retry only.
            decimal? spot = null;
            // Which field the price came from (10 Dec 2026). A caller measuring
            // distance-to-strike must know a last trade from a prior close:
            // spread_check priced QQQ's distances off 653.69 with the tape at ~634.
            string? spotSource = null;
            var spotRaw = await ibkr.GetSnapshotRawAsync(underlyingConId, "31", ct);
            if (spotRaw is not null)
                spot = IBKRResponseParser.ParseSnapshotLast(spotRaw);
            if (spot is not null) spotSource = "last";
            // One retry at 1.2s was not enough, and the shortfall was invisible
            // because the failure reports as "this symbol has no chain".
            // Measured live on 2026-08-24, mid-session, CVX:
            //
            //   chain call 1        -> spot=null, 0 legs, "after warm-up retry"
            //   chain call 2 (+5s)  -> spot=203.21, 40 legs, no error
            //
            // The subscription simply had not warmed inside 1.2s. That single
            // gap produced 87 "IBKR returned NO strikes for … month SEP26"
            // warnings in one options-screen run — against CVX, XOM, ABBV, JNJ,
            // names that obviously HAVE September options. IBKR was reporting
            // the month fine (AUG26, SEP26, OCT26 …); we were asking before it
            // was ready and then blaming the exchange for the answer.
            //
            // Escalating waits, and only paid when cold: a warm symbol still
            // returns on the first call with no delay at all.
            // IBKR's spec makes the mechanism explicit: /iserver/marketdata/snapshot
            // requires a PRE-FLIGHT request which "will not deliver any data, but
            // rather makes the stream available for future snapshot requests", and
            // fields "computed on an interval may not be delivered immediately, and
            // instead will be returned when updated".
            //
            // So a first empty answer is the protocol working, not a failure — and
            // the escalation below is the documented wait, not a workaround.
            //
            // ALSO ASK FOR A CLOSE. Spot here is only used to pick near-the-money
            // strikes, and for that yesterday's close is entirely adequate. Refusing
            // the whole chain because there is no LIVE tick is the same mistake as
            // the health probe calling a shut market "session contention": on a
            // Sunday, field 31 legitimately never arrives, and we returned
            // "could not read MRVL spot price" on a name IBKR was answering fine.
            // 7635 (mark) and 7741 (prior close) fill that gap.
            foreach (var waitSeconds in new[] { 1.2, 2.5, 4.0, 6.0, 8.0 })
            {
                if (spot is not null) break;
                await Task.Delay(TimeSpan.FromSeconds(waitSeconds), ct);
                spotRaw = await ibkr.GetSnapshotRawAsync(underlyingConId, "31,7635,7741", ct);
                if (spotRaw is not null)
                    (spot, spotSource) = ChainSpot.Pick(
                        IBKRResponseParser.ParseSnapshotLast(spotRaw),
                        IBKRResponseParser.ParseSnapshotField(spotRaw, "7635"),
                        IBKRResponseParser.ParseSnapshotField(spotRaw, "7741"));
            }
            if (spot is null)
                return Results.Ok(new ChainResponse(
                    sym, underlyingConId, chosenMonth, null, Array.Empty<ChainLeg>(),
                    $"could not read {sym} spot after 5 primed attempts over ~22s — tried last (31), "
                    + "mark (7635) and prior close (7741). Per IBKR's spec the first snapshot call is a "
                    + "pre-flight that returns no data; this means the stream never warmed, NOT that the "
                    + "symbol has no chain."));

            // Strikes for the chosen month, narrowed to maxStrikes nearest spot
            // PER SIDE before any per-contract resolution — each selected strike
            // costs one secdef/info call, so this bounds IBKR call volume (and
            // pacing-limit risk) up front rather than after the fact.
            var strikesResult = await ibkr.GetOptionStrikesAsync(underlyingConId, chosenMonth, ct);
            if (strikesResult.Error is not null && strikesResult.Calls.Count == 0 && strikesResult.Puts.Count == 0)
                return Results.Ok(new ChainResponse(
                    sym, underlyingConId, chosenMonth, spot, Array.Empty<ChainLeg>(), strikesResult.Error));

            var wanted = new List<(decimal Strike, string Right)>();
            var cap = maxStrikes is > 0 ? maxStrikes.Value : 20;
            foreach (var r in rights)
            {
                var side = r == "C" ? strikesResult.Calls : strikesResult.Puts;
                // minPct/maxPct (fractions of spot, e.g. -0.27 and 0.05) ask for a
                // strike WINDOW instead of the nearest-to-spot default — see
                // ChainStrikeSelect.
                wanted.AddRange(
                    ChainStrikeSelect.Pick(side, spot.Value, cap, minPct, maxPct).Select(s => (Strike: s, Right: r)));
            }
            if (wanted.Count == 0)
                return Results.Ok(new ChainResponse(
                    sym, underlyingConId, chosenMonth, spot, Array.Empty<ChainLeg>(),
                    $"no strikes for {sym} {chosenMonth}"));

            // Resolve each selected (strike, right) to its tradeable conid.
            // Sequential, not parallel: IBKR's Web API rate-limits aggressively and
            // this whole flow already shares one session-cached client (see
            // IBKRClient's SESSION MODEL doc) — bursting these would risk the same
            // pacing lockouts already seen on the historical-data path.
            // Live-verified 2 Aug 2026: secdef/info for one (month, strike, right)
            // can return SEVERAL conids, not one — different listings/routings of
            // what a trader thinks of as "the same contract" (seen: 13 conids for
            // a single SPY strike). Only the first is kept; a wheel candidate
            // needs one tradeable contract per strike, not every routing variant.
            var contracts = new List<IBKROptionContract>();
            var contractRight = new Dictionary<long, string>();
            var availableExpiries = new SortedSet<string>();
            var candidates = new List<(IBKROptionContract Contract, string Right)>();
            var contractErrors = new List<string>();
            // NAME THE CHAIN BEFORE BELIEVING "NOT LISTED" (8 Dec 2026). The
            // order resolver has done this since October; the chain read never
            // did. Measured with the market open: a stock's JAN27 puts 27% to
            // 11% below spot all answered "No Contracts retrieved" while the
            // CALLS at the same strikes resolved — and US options list in
            // pairs. That block was more than a third of the window, so the
            // whole chain was thrown away and the capture fell back to Yahoo.
            // Strictly additive: reached only after the unqualified request
            // returned nothing, and abandoned once it has failed three strikes
            // running, so strikes that really are unlisted stay cheap.
            IReadOnlyList<string>? classes = null;
            var classRetryMisses = 0;
            // STORED CONTRACT IDS FIRST (LIVE_QUOTES_FAST_READ_V1 Part A). Each
            // strike below cost one secdef/info, up to 160 for a name across its
            // four chain reads, and the answers lived only in memory. They are
            // now read from option_contract and written back to it. `fresh=true`
            // (the nightly capture) asks IBKR for every strike and so confirms
            // the table each night.
            var held = fresh == true ? OptionContractStore.Month.Empty : await store.LoadAsync(sym, chosenMonth, ct, maxAgeHours);
            var fromStore = 0;
            var secdefCalls = 0;
            foreach (var (strike, r) in wanted)
            {
                if (held.Find(strike, r) is { } stored)
                {
                    fromStore++;
                    if (stored.Error is not null)
                        contractErrors.Add(stored.Error);
                    foreach (var c0 in stored.Contracts)
                    {
                        if (c0.MaturityDate is not null) availableExpiries.Add(c0.MaturityDate);
                        candidates.Add((c0, r));
                    }
                    continue;
                }
                secdefCalls++;
                var cr = await ibkr.GetOptionContractsAsync(underlyingConId, chosenMonth, strike, r, ct, fresh: fresh == true);
                if (cr.Contracts.Count == 0 && ChainStrikeSelect.IsUnlisted(cr.Error)
                    && classRetryMisses < ChainStrikeSelect.ClassRetryGiveUpAfter)
                {
                    classes ??= await ibkr.GetOptionTradingClassesAsync(sym, underlyingConId, ct);
                    var found = false;
                    foreach (var cls in classes)
                    {
                        secdefCalls++;
                        var byClass = await ibkr.GetOptionContractsAsync(
                            underlyingConId, chosenMonth, strike, r, ct, tradingClass: cls, fresh: fresh == true);
                        if (byClass.Contracts.Count == 0) continue;
                        cr = byClass;
                        found = true;
                        break;
                    }
                    classRetryMisses = found ? 0 : classRetryMisses + 1;
                }
                if (cr.Contracts.Count > 0)
                    await store.SaveAsync(sym, underlyingConId, chosenMonth, strike, r, cr.Contracts, ct);
                else if (ChainStrikeSelect.IsUnlisted(cr.Error))
                    await store.SaveUnlistedAsync(sym, chosenMonth, strike, r, cr.Error!, ct);
                if (cr.Error is not null)
                    contractErrors.Add(cr.Error);
                foreach (var c0 in cr.Contracts)
                    if (c0.MaturityDate is not null)
                        availableExpiries.Add(c0.MaturityDate);
                // Defer the pick: a month lists SEVERAL weeklies and
                // secdef/info returns a contract per expiry, so taking
                // FirstOrDefault silently selected the nearest weekly — the
                // screen then priced a ~22 DTE contract for a 35 DTE target
                // and failed its own 25-50 DTE gate (live-caught 13 Aug).
                // Collect everything now, choose the expiry once below, and
                // filter to it so every leg describes ONE contract.
                foreach (var c0 in cr.Contracts)
                {
                    candidates.Add((c0, r));
                }
            }

            // Choose the expiry: explicit filter wins; else the listed
            // maturity closest to targetDte; else the earliest (legacy).
            string? chosenExpiry = expiryFilter;
            if (chosenExpiry is null && targetDte is > 0 && availableExpiries.Count > 0)
            {
                var todayUtc = DateOnly.FromDateTime(DateTime.UtcNow);
                chosenExpiry = availableExpiries
                    .Select(m => (m, ok: DateOnly.TryParseExact(m, "yyyyMMdd", out var d), d))
                    .Where(x => x.ok)
                    .OrderBy(x => Math.Abs(x.d.DayNumber - todayUtc.DayNumber - targetDte.Value))
                    .Select(x => x.m)
                    .FirstOrDefault();
            }
            // Legacy safety: with neither an expiry filter nor a targetDte,
            // keep the historical one-contract-per-(strike,right) behaviour so
            // existing consumers never start receiving multi-expiry legs.
            var seenStrikeRight = new HashSet<(decimal, string)>();
            foreach (var (c0, r) in candidates)
            {
                if (chosenExpiry is not null)
                {
                    if (c0.MaturityDate is not null && c0.MaturityDate != chosenExpiry)
                        continue;
                }
                else if (!seenStrikeRight.Add((c0.Strike, r)))
                {
                    continue;
                }
                if (contractRight.ContainsKey(c0.ConId))
                    continue;
                contracts.Add(c0);
                contractRight[c0.ConId] = r;
            }
            // A strike not listed on this expiry is skipped; see ContractsError.
            var contractsError = contracts.Count == 0 && contractErrors.Count > 0
                ? string.Join("; ", contractErrors)
                : ChainStrikeSelect.ContractsError(contractErrors, wanted.Count);
            if (contracts.Count == 0)
                return Results.Ok(new ChainResponse(
                    sym, underlyingConId, chosenMonth, spot, Array.Empty<ChainLeg>(),
                    contractsError ?? $"no contracts resolved for {sym} {chosenMonth}",
                    ContractsFromStore: fromStore, SecdefCalls: secdefCalls));
            if (fromStore > 0)
                await store.TouchAsync(contracts.Select(c => c.ConId).ToArray(), ct);

            // Contract IDs only: the nightly resolve pass fills the store for
            // names whose prices came from elsewhere. No option price is asked
            // for, so no market-data line is taken.
            if (resolveOnly == true)
                return Results.Ok(new ChainResponse(
                    sym, underlyingConId, chosenMonth, spot,
                    contracts.Select(c => new ChainLeg(
                            c.ConId, c.Strike, contractRight.GetValueOrDefault(c.ConId, "?"),
                            null, null, null, null, null, null, null, null, null, null, c.MaturityDate))
                        .OrderBy(l => l.Right).ThenBy(l => l.Strike).ToList(),
                    contractsError, availableExpiries.Count > 0 ? availableExpiries.ToList() : null, spotSource,
                    ContractsFromStore: fromStore, SecdefCalls: secdefCalls));

            // Same warm-up quirk as the spot snapshot above, live-verified 2 Aug
            // 2026 on a month never requested before (SEP26): every leg came back
            // with delta/bid/ask/OI all null on the first call, populated on an
            // immediate retry. Detect "still cold" as ALL legs missing delta (the
            // field that's cheapest for IBKR to warm and most load-bearing for
            // strike selection) and retry the whole batch once.
            var conIds = contracts.Select(c => c.ConId).ToArray();
            var quotesResult = await ibkr.GetOptionSnapshotBatchAsync(conIds, ct);
            // Two cold signatures, up to two retries (still pacing-safe — the
            // flow is sequential and bounded per symbol):
            //   • ALL legs missing delta — the never-subscribed month (2 Aug).
            //   • MAJORITY of legs missing both bid and ask — the mid-session
            //     partial-cold batch (11 Aug): the sweep looked "warm" so no
            //     retry fired, but the one leg the wheel SELECTS was often
            //     among the cold ones → premium null → whole symbols rotated
            //     into carry-forward pricing DURING regular hours.
            // One retry, not two (12 Aug): the second retry's extra snapshot
            // volume across an 82-symbol sweep helped exhaust IBKR's pacing
            // budget ~18 names in — the IV snapshots for every later symbol
            // starved (the 62/82 iv-dark run). One retry keeps most of the
            // partial-cold recovery at half the budget cost.
            for (var attempt = 0; attempt < 1 && QuotesStillCold(quotesResult.Quotes); attempt++)
            {
                await Task.Delay(TimeSpan.FromSeconds(1.2), ct);
                quotesResult = await ibkr.GetOptionSnapshotBatchAsync(conIds, ct);
            }
            var byConId = quotesResult.Quotes.ToDictionary(q => q.ConId, q => q);

            var legs = contracts
                .Select(c =>
                {
                    byConId.TryGetValue(c.ConId, out var q);
                    return new ChainLeg(
                        c.ConId, c.Strike, contractRight.GetValueOrDefault(c.ConId, "?"),
                        q?.Bid, q?.Ask, q?.Last, q?.Delta, q?.Gamma, q?.Theta, q?.Vega,
                        q?.ImpliedVolPct, q?.OpenInterest, q?.PriorClose, c.MaturityDate);
                })
                .OrderBy(l => l.Right).ThenBy(l => l.Strike)
                .ToList();

            // FAIL-LOUD (NO FALSE POSITIVES): a chain whose every leg is
            // quote-less after the warm-up retry is NOT a tradeable chain —
            // without an error here it flowed downstream as "success", where
            // consumers zero-filled the nulls into fabricated $0-premium /
            // 0-IV quotes (the Route-B gap flagged 8 Aug 2026). Legs are still
            // returned (strikes/conids are real); the error tells the caller
            // the QUOTES are not.
            var error = quotesResult.Error ?? contractsError;
            if (error is null && AllLegsQuoteless(legs))
                error = $"option quotes still cold after warm-up retry for {sym} {chosenMonth} — "
                    + "every leg returned null bid/ask/delta (market closed or IBKR quote cache cold); "
                    + "strikes are real but this is NOT a tradeable chain";
            return Results.Ok(new ChainResponse(sym, underlyingConId, chosenMonth, spot, legs, error,
                availableExpiries.Count > 0 ? availableExpiries.ToList() : null, spotSource,
                ContractsFromStore: fromStore, SecdefCalls: secdefCalls));
        });

        return app;
    }

    /// <summary>True when a non-empty chain carries NO quote data at all —
    /// every leg's bid, ask AND delta are null. One populated field on one
    /// leg is enough to call the chain warm (partial coverage is normal:
    /// far-from-the-money legs legitimately have no bid).</summary>
    public static bool AllLegsQuoteless(IReadOnlyList<ChainLeg> legs)
        => legs.Count > 0
           && legs.All(l => l.Bid is null && l.Ask is null && l.Delta is null);

    /// <summary>True when the quote batch deserves a warm-up retry: every
    /// quote missing delta (never-subscribed month) OR more than half missing
    /// BOTH bid and ask (mid-session partial-cold). Far-OTM legs legitimately
    /// have no bid — hence majority, not any.</summary>
    public static bool QuotesStillCold(IReadOnlyList<IBKROptionQuote> quotes)
        => quotes.Count > 0
           && (quotes.All(q => q.Delta is null)
               || quotes.Count(q => q.Bid is null && q.Ask is null) * 2 > quotes.Count);

    /// <summary>The listed month (IBKR "MMMyy", e.g. NOV26) whose third-Friday
    /// expiry is nearest <paramref name="today"/> + <paramref name="targetDte"/>.
    /// Without a tenor, the first listed month (legacy). A month that does not
    /// parse is skipped; if none parse, the first listed month.</summary>
    /// <summary>IBKR month token (e.g. "JAN27") for a yyyyMMdd expiry; null when unparseable.</summary>
    public static string? MonthOfExpiry(string yyyymmdd)
    {
        if (!DateOnly.TryParseExact(yyyymmdd, "yyyyMMdd", System.Globalization.CultureInfo.InvariantCulture,
                System.Globalization.DateTimeStyles.None, out var d))
            return null;
        return d.ToString("MMMyy", System.Globalization.CultureInfo.InvariantCulture).ToUpperInvariant();
    }

    public static string? PickMonth(IReadOnlyList<string> months, DateOnly today, int? targetDte)
    {
        if (months.Count == 0) return null;
        if (targetDte is not > 0) return months[0];
        var target = today.AddDays(targetDte.Value);
        string? best = null; var bestGap = int.MaxValue;
        foreach (var m in months)
        {
            var exp = ThirdFriday(m);
            if (exp is null) continue;
            var gap = Math.Abs(exp.Value.DayNumber - target.DayNumber);
            if (gap < bestGap) { bestGap = gap; best = m; }
        }
        return best ?? months[0];
    }

    /// <summary>Third Friday of an IBKR "MMMyy" month, or null if it does not parse.</summary>
    public static DateOnly? ThirdFriday(string month)
    {
        if (!DateOnly.TryParseExact(month.Trim(), "MMMyy",
                System.Globalization.CultureInfo.InvariantCulture,
                System.Globalization.DateTimeStyles.None, out var first))
            return null;
        first = new DateOnly(first.Year, first.Month, 1);
        var offset = ((int)DayOfWeek.Friday - (int)first.DayOfWeek + 7) % 7;
        return first.AddDays(offset + 14);
    }
}

public sealed record ChainLeg(
    long ConId, decimal Strike, string Right,
    decimal? Bid, decimal? Ask, decimal? Last,
    decimal? Delta, decimal? Gamma, decimal? Theta, decimal? Vega,
    decimal? ImpliedVolPct, decimal? OpenInterest,
    // Prior-session close premium — the honest between-sessions indicative
    // value (options have no pre-market). Labeled, never a live quote.
    decimal? PriorClose = null,
    // Exact expiry (yyyyMMdd) — weekly discriminator; null when IBKR omitted it.
    string? MaturityDate = null);

public sealed record ChainResponse(
    string Symbol, long? UnderlyingConId, string? Month, decimal? Spot,
    IReadOnlyList<ChainLeg> Legs, string? Error,
    // Every distinct expiry (yyyyMMdd) seen in this month's contracts — lets
    // a caller pick a specific weekly and re-request with ?expiry=.
    IReadOnlyList<string>? AvailableExpiries = null,
    // "last" (a trade), "mark", or "prior_close". Null when no price was read.
    string? SpotSource = null,
    // How many of the asked strikes were answered from option_contract, and how
    // many secdef/info calls this read made. Null on replies that end earlier.
    int? ContractsFromStore = null, int? SecdefCalls = null);

public static class ChainSpot
{
    /// <summary>The first price IBKR served, with the field it came from.</summary>
    public static (decimal? Spot, string? Source) Pick(decimal? last, decimal? mark, decimal? priorClose) =>
        last is not null ? (last, "last")
        : mark is not null ? (mark, "mark")
        : priorClose is not null ? (priorClose, "prior_close")
        : (null, null);
}
