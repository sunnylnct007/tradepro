using System.Globalization;
using System.Net;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace TradePro.Api.Providers.IBKR;

/// <summary>One IBKR headline. <c>SourceCode</c> is IBKR's feed code (DJ-N,
/// REUTERS, BZ...), <c>Provider</c> its readable name when IBKR sends one.</summary>
public sealed record IBKRNewsItem(string? Id, string? SourceCode, string? Provider, string Headline,
                                  DateTimeOffset? PublishedAt, string? Symbol, string? Link);

/// <summary>A headline read. <c>Ok</c> false always carries a <c>Reason</c>:
/// a read that failed is never an empty list (NEWS_IBKR_V1).</summary>
public sealed record IBKRNewsRead(bool Ok, string? Reason, int HttpStatus, IReadOnlyList<IBKRNewsItem> Items);

/// <summary>The Briefing.com market column, HTML stripped to text.</summary>
public sealed record IBKRBriefing(bool Ok, string? Reason, int HttpStatus, string? Title, string? Text,
                                  string? Provider, string? SourceCode, DateTimeOffset? PublishedAt);

/// <summary>
/// Pure parsing for the Web API news answers (NEWS_IBKR_V1). The item shape is
/// the one <c>iserver/news/portfolio</c> served on 19 and 20 Dec 2026:
/// <c>{"news":[{id, headline:"AAPL - BZ text", source, provider, displayTime_r}]}</c>.
/// The per-name path had not answered 200 when this was written, so the parser
/// accepts the same fields under a root array or a "news" / "items" /
/// "headlines" array, and says so when a 200 body holds none of them.
/// </summary>
public static class IBKRNews
{
    private static readonly string[] ListKeys = { "news", "items", "headlines", "data", "results" };
    private static readonly Regex Prefix = new(@"^\s*([A-Z0-9][A-Z0-9.\- ]{0,11}?) - (\S+) (.+)$", RegexOptions.Compiled | RegexOptions.Singleline);
    private static readonly Regex Tag = new("<[^>]+>", RegexOptions.Compiled);
    private static readonly Regex BlankLines = new(@"\n{3,}", RegexOptions.Compiled);
    private static readonly Regex Spaces = new(@"[ \t\u00A0]+", RegexOptions.Compiled);

    private static string? Str(JsonElement e, params string[] keys)
    {
        if (e.ValueKind != JsonValueKind.Object) return null;
        foreach (var k in keys)
            if (e.TryGetProperty(k, out var v) && v.ValueKind is not (JsonValueKind.Null or JsonValueKind.Undefined))
            {
                var s = v.ValueKind == JsonValueKind.String ? v.GetString() : v.ToString();
                if (!string.IsNullOrWhiteSpace(s)) return s;
            }
        return null;
    }

    /// <summary>Epoch seconds or milliseconds, "yyyyMMdd-HH:mm:ss", or an ISO
    /// time, read as UTC. IBKR's news stamps then go through FromIbkrNewsClock.</summary>
    public static DateTimeOffset? ParseTime(string? raw)
    {
        if (string.IsNullOrWhiteSpace(raw)) return null;
        raw = raw.Trim();
        if (double.TryParse(raw, NumberStyles.Float, CultureInfo.InvariantCulture, out var n) && n > 1e8)
        {
            try { return n > 1e11 ? DateTimeOffset.FromUnixTimeMilliseconds((long)n) : DateTimeOffset.FromUnixTimeSeconds((long)n); }
            catch (ArgumentOutOfRangeException) { return null; }
        }
        if (DateTime.TryParseExact(raw, new[] { "yyyyMMdd-HH:mm:ss", "yyyyMMdd HH:mm:ss", "yyyy-MM-dd HH:mm:ss.f", "yyyy-MM-dd HH:mm:ss" },
                                   CultureInfo.InvariantCulture, DateTimeStyles.AssumeUniversal | DateTimeStyles.AdjustToUniversal, out var d))
            return new DateTimeOffset(d, TimeSpan.Zero);
        return DateTimeOffset.TryParse(raw, CultureInfo.InvariantCulture, DateTimeStyles.AssumeUniversal, out var iso) ? iso.ToUniversalTime() : null;
    }

    /// <summary>
    /// IBKR stamps news rows (<c>displayTime</c> and its <c>_r</c> "epoch") in
    /// Central European wall-clock time, not UTC. Measured 21 Dec 2026 at
    /// 11:07 UTC: the newest portfolio headline read 12:02:12, 55 minutes in
    /// the future as UTC and 5 minutes old as Zurich time. One reading, in
    /// winter; summer time is taken from the zone rules, not measured.
    /// </summary>
    public static DateTimeOffset? FromIbkrNewsClock(DateTimeOffset? stamped)
    {
        if (stamped is null) return null;
        var wall = DateTime.SpecifyKind(stamped.Value.UtcDateTime, DateTimeKind.Unspecified);
        TimeSpan offset;
        try
        {
            var zone = TimeZoneInfo.FindSystemTimeZoneById("Europe/Zurich");
            offset = zone.IsInvalidTime(wall) ? TimeSpan.FromHours(1) : zone.GetUtcOffset(wall);
        }
        catch (Exception ex) when (ex is TimeZoneNotFoundException or InvalidTimeZoneException)
        {
            offset = TimeSpan.FromHours(1);   // no zone data on this host: winter offset
        }
        return new DateTimeOffset(wall, offset).ToUniversalTime();
    }

    /// <summary>"AAPL - BZ Apple does X" with source BZ gives ("Apple does X", "AAPL").
    /// A headline without that prefix comes back whole. HTML entities are decoded.</summary>
    public static (string Headline, string? Symbol) CleanHeadline(string raw, string? source)
    {
        var text = WebUtility.HtmlDecode(raw ?? "").Trim();
        var m = Prefix.Match(text);
        if (m.Success && !string.IsNullOrEmpty(source) && m.Groups[2].Value.Equals(source, StringComparison.OrdinalIgnoreCase))
            return (m.Groups[3].Value.Trim(), m.Groups[1].Value.Trim());
        return (text, null);
    }

    /// <summary>Items from a 200 body, newest first. <c>Problem</c> is set when
    /// the body is not JSON or holds no list this parser knows.</summary>
    public static (IReadOnlyList<IBKRNewsItem> Items, string? Problem) ParseItems(string? body)
    {
        var list = new List<IBKRNewsItem>();
        if (string.IsNullOrWhiteSpace(body)) return (list, "empty body");
        JsonDocument doc;
        try { doc = JsonDocument.Parse(body); }
        catch (JsonException) { return (list, "body is not JSON: " + Head(body)); }
        using (doc)
        {
            var root = doc.RootElement;
            JsonElement arr = default;
            var found = false;
            if (root.ValueKind == JsonValueKind.Array) { arr = root; found = true; }
            else if (root.ValueKind == JsonValueKind.Object)
                foreach (var k in ListKeys)
                    if (root.TryGetProperty(k, out var v) && v.ValueKind == JsonValueKind.Array) { arr = v; found = true; break; }
            if (!found) return (list, "no headline list in the body: " + Head(body));
            foreach (var e in arr.EnumerateArray())
            {
                var rawHead = Str(e, "headline", "title", "head");
                if (rawHead is null) continue;
                var source = Str(e, "source", "providerCode", "provider_code", "sourceCode");
                var (headline, sym) = CleanHeadline(rawHead, source);
                if (headline.Length == 0) continue;
                // IBKR's own news clock first (see FromIbkrNewsClock), then any
                // other time field read as it stands.
                var at = FromIbkrNewsClock(ParseTime(Str(e, "displayTime_r", "receiptTime_r", "displayTime", "receiptTime")))
                         ?? ParseTime(Str(e, "time", "dateTime", "datetime", "published", "timestamp", "date"));
                list.Add(new IBKRNewsItem(
                    Str(e, "id", "newsId", "articleId", "article_id"), source, Str(e, "provider", "providerName"), headline,
                    at, sym ?? Str(e, "symbol", "ticker"), Str(e, "url", "link")));
            }
            if (list.Count == 0 && arr.GetArrayLength() > 0)
                return (list, "rows had no headline field: " + Head(body));
            list.Sort((a, b) => Nullable.Compare(b.PublishedAt, a.PublishedAt));
            return (list, null);
        }
    }

    /// <summary>Status and body to a read. Anything but a parsed 200 is
    /// ok=false with the reason; IBKR's own error text is kept.</summary>
    public static IBKRNewsRead Outcome(int status, string? body, int limit = 50)
    {
        if (status != 200) return new IBKRNewsRead(false, FailReason(status, body), status, Array.Empty<IBKRNewsItem>());
        var (items, problem) = ParseItems(body);
        return problem is not null
            ? new IBKRNewsRead(false, "IBKR answered 200 but " + problem, status, Array.Empty<IBKRNewsItem>())
            : new IBKRNewsRead(true, null, status, items.Take(Math.Clamp(limit, 1, 200)).ToList());
    }

    public static string FailReason(int status, string? body)
    {
        string? said = null;
        try
        {
            if (!string.IsNullOrWhiteSpace(body))
            {
                using var doc = JsonDocument.Parse(body);
                said = Str(doc.RootElement, "error", "message");
            }
        }
        catch (JsonException) { /* an HTML error page: the status says enough */ }
        return status == 0 ? "IBKR was not reached" + (body is null ? "" : ": " + Head(body))
                           : $"IBKR answered HTTP {status}" + (said is null ? "" : $" ({said})");
    }

    public static IBKRBriefing ParseBriefing(int status, string? body)
    {
        if (status != 200) return new IBKRBriefing(false, FailReason(status, body), status, null, null, null, null, null);
        try
        {
            using var doc = JsonDocument.Parse(string.IsNullOrWhiteSpace(body) ? "null" : body);
            var e = doc.RootElement;
            var text = HtmlToText(Str(e, "content", "body", "text", "article"));
            if (string.IsNullOrWhiteSpace(text))
                return new IBKRBriefing(false, "IBKR answered 200 but the column had no text: " + Head(body ?? ""), status, null, null, null, null, null);
            return new IBKRBriefing(true, null, status, WebUtility.HtmlDecode(Str(e, "title", "headline") ?? ""), text,
                Str(e, "provider"), Str(e, "source"),
                FromIbkrNewsClock(ParseTime(Str(e, "displayTime_r", "receiptTime_r", "displayTime", "receiptTime")))
                ?? ParseTime(Str(e, "time", "dateTime", "published", "date")));
        }
        catch (JsonException) { return new IBKRBriefing(false, "IBKR answered 200 but the body is not JSON: " + Head(body ?? ""), status, null, null, null, null, null); }
    }

    public static string HtmlToText(string? html)
    {
        if (string.IsNullOrWhiteSpace(html)) return "";
        var t = Regex.Replace(html, @"<\s*(br|/p|/div|/li|/h\d|/tr)\s*/?>", "\n", RegexOptions.IgnoreCase);
        t = WebUtility.HtmlDecode(Tag.Replace(t, ""));
        t = Spaces.Replace(t, " ");
        t = string.Join("\n", t.Split('\n').Select(l => l.Trim()));
        return BlankLines.Replace(t, "\n\n").Trim();
    }

    private static string Head(string s) => s.Length <= 160 ? s : s[..160] + "…";
}
