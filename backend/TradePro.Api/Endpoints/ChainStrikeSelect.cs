namespace TradePro.Api.Endpoints;

/// <summary>
/// Which strikes of a month to resolve and quote.
///
/// Each strike costs one secdef/info call, so the chain endpoint keeps at most
/// `cap` per side. Until 5 Dec 2026 that was always "the cap nearest spot",
/// which serves a seller of near-the-money puts and nothing else: on a name
/// with $1 strikes the window reached 3% below the price, so a put spread 5–20%
/// out could not be priced from IBKR and the nightly capture stayed on Yahoo.
///
/// With a window (minPct..maxPct of spot) the strikes inside it are kept. When
/// there are more than `cap`, the ones on the COARSEST strike step that fits are
/// kept, not an even sample: a month's strike list is the union of its weeklies
/// and its monthly, and the round strikes are the ones every expiry lists.
/// </summary>
public static class ChainStrikeSelect
{
    private static readonly decimal[] Steps = { 0.5m, 1m, 2.5m, 5m, 10m, 25m, 50m, 100m, 250m };

    public static List<decimal> Pick(
        IEnumerable<decimal> side, decimal spot, int cap, decimal? minPct = null, decimal? maxPct = null)
    {
        if (minPct is null || maxPct is null || minPct >= maxPct)
            return side.OrderBy(s => Math.Abs(s - spot)).Take(cap).ToList();

        var lo = spot * (1 + minPct.Value);
        var hi = spot * (1 + maxPct.Value);
        var inRange = side.Where(s => s >= lo && s <= hi).Distinct().OrderBy(s => s).ToList();
        if (inRange.Count <= cap) return inRange;
        // The finest step that fits the cap — unless the step just finer than it
        // overshoots by less than half, in which case that finer grid trimmed to
        // the cap nearest spot is the better answer. LLY, 5 Dec 2026: $10 strikes
        // gave 46 in the window (cap 40), so the old rule jumped to $25 strikes,
        // and the monthly, listed on the $10 grid, resolved 5 legs.
        List<decimal>? finer = null;
        foreach (var step in Steps)
        {
            var kept = inRange.Where(s => s % step == 0).ToList();
            if (kept.Count == 0) continue;
            if (kept.Count <= cap)
                return finer is not null && finer.Count * 2 <= cap * 3 ? Trim(finer, spot, cap) : kept;
            finer = kept;
        }
        return Trim(finer ?? inRange, spot, cap);
    }

    private static List<decimal> Trim(List<decimal> strikes, decimal spot, int cap) =>
        strikes.OrderBy(s => Math.Abs(s - spot)).Take(cap).OrderBy(s => s).ToList();

    /// <summary>
    /// Turn the per-strike contract failures into the chain's error, or null.
    ///
    /// A month's strike list covers EVERY expiry in that month, so a strike in the
    /// list is often not listed on the one expiry being priced and IBKR answers
    /// "No Contracts retrieved" for it. That is a strike to skip, not a failed
    /// chain. Until 6 Dec 2026 any one such answer became the chain's error and
    /// the caller threw the whole chain away: with a 27% strike window that sent
    /// QQQ, AMZN, MU, MSFT and AMD to the Yahoo fallback on a night IBKR was up.
    ///
    /// Tolerated: only "No Contracts retrieved", and only while at least two
    /// thirds of the strikes asked for did resolve. Anything else — auth, a 5xx,
    /// most strikes missing — is still the chain's error.
    /// </summary>
    /// <summary>Is this IBKR's "No Contracts retrieved" answer for one strike —
    /// the only failure the chain retries by naming the trading class?</summary>
    public static bool IsUnlisted(string? error)
        => error is not null && error.Contains("No Contracts retrieved", StringComparison.OrdinalIgnoreCase);

    /// <summary>How many strikes in a row may fail the trading-class retry
    /// before the chain stops trying it. A strike that really is not listed
    /// costs one extra call per class; a whole window of them must not double
    /// the chain's call volume.</summary>
    public const int ClassRetryGiveUpAfter = 3;

    public static string? ContractsError(IReadOnlyList<string> errors, int asked)
    {
        if (errors.Count == 0) return null;
        var unlistedOnly = errors.All(e => e.Contains("No Contracts retrieved", StringComparison.OrdinalIgnoreCase));
        if (unlistedOnly && asked > 0 && errors.Count * 3 <= asked) return null;
        return string.Join("; ", errors);
    }
}
