using System.Globalization;
using System.Text.Json;

namespace TradePro.Api.Providers.IBKR;

public sealed record IBKRFuture(string Root, long ConId, string Expiry, string LastTradingDay);

/// <summary>Parses IBKR's /trsrv/futures answer: {"ES":[{symbol, conid,
/// expirationDate: 20261218, ltd: 20261217, ...}]}. Pure.</summary>
public static class IBKRFutures
{
    private static string? Day(JsonElement e, string name)
    {
        if (!e.TryGetProperty(name, out var v)) return null;
        var raw = v.ValueKind == JsonValueKind.Number ? v.GetRawText() : v.GetString();
        return DateTime.TryParseExact(raw, "yyyyMMdd", CultureInfo.InvariantCulture,
            DateTimeStyles.None, out var d) ? d.ToString("yyyy-MM-dd") : null;
    }

    public static IReadOnlyList<IBKRFuture> Parse(string json)
    {
        var outp = new List<IBKRFuture>();
        using var doc = JsonDocument.Parse(json);
        if (doc.RootElement.ValueKind != JsonValueKind.Object) return outp;
        foreach (var root in doc.RootElement.EnumerateObject())
        {
            if (root.Value.ValueKind != JsonValueKind.Array) continue;
            foreach (var c in root.Value.EnumerateArray())
            {
                if (!c.TryGetProperty("conid", out var id) || !id.TryGetInt64(out var conid)) continue;
                var exp = Day(c, "expirationDate");
                if (exp is null) continue;
                outp.Add(new IBKRFuture(root.Name.ToUpperInvariant(), conid, exp, Day(c, "ltd") ?? exp));
            }
        }
        return outp.OrderBy(f => f.Root).ThenBy(f => f.Expiry, StringComparer.Ordinal).ToList();
    }
}
