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
        foreach (var step in Steps)
        {
            var kept = inRange.Where(s => s % step == 0).ToList();
            if (kept.Count > 0 && kept.Count <= cap) return kept;
        }
        return inRange.OrderBy(s => Math.Abs(s - spot)).Take(cap).OrderBy(s => s).ToList();
    }
}
