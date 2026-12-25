using Dapper;
using Npgsql;

namespace TradePro.Api.Endpoints;

/// <summary>
/// /api/data-readiness — ONE answer to "is the data there or not, and since
/// when".
///
/// Owner, 15 Aug 2026: *"I don't need noise of failure. I need to know if data
/// is there or not and since when. The screen should be loud and clear if it
/// is usable or not. If I go to the data screen I have no proper clue."*
///
/// The existing surfaces answer the wrong question: each job reports on
/// ITSELF (run_log rows, per-lane grades, coverage matrices), so a reader has
/// to assemble the verdict by hand — which is how a 19-run 5-minute outage and
/// a four-day-stale price cache both went unnoticed while every panel looked
/// busy and green-ish.
///
/// This endpoint reports on the DATASET instead: for each one, is it usable
/// right now, what is the newest data in it, and — when it is not usable —
/// since when. No stream of warnings; one row per dataset and one headline
/// verdict.
///
/// It REPLACES the need to read run-log/bar-cache panels to decide whether
/// today's numbers can be traded on. Those panels stay for forensics.
/// </summary>
public static class DataReadinessEndpoints
{
    public sealed record DeskCheckRow(string Key, string Label, string Status, string Reason, string[] Names);

    /// <summary>The desk checks out of the published artifact. Pure.</summary>
    public static (List<DeskCheckRow> checks, string? headline) ParseDeskChecks(string? artifactJson)
    {
        var outp = new List<DeskCheckRow>();
        if (string.IsNullOrWhiteSpace(artifactJson)) return (outp, null);
        try
        {
            using var doc = System.Text.Json.JsonDocument.Parse(artifactJson);
            var root = doc.RootElement;
            string? Str(System.Text.Json.JsonElement e, string k) =>
                e.TryGetProperty(k, out var v) && v.ValueKind == System.Text.Json.JsonValueKind.String ? v.GetString() : null;
            if (root.TryGetProperty("checks", out var arr) && arr.ValueKind == System.Text.Json.JsonValueKind.Array)
                foreach (var c in arr.EnumerateArray())
                {
                    var names = c.TryGetProperty("names", out var n) && n.ValueKind == System.Text.Json.JsonValueKind.Array
                        ? n.EnumerateArray().Select(x => x.GetString() ?? "").Where(x => x.Length > 0).ToArray()
                        : Array.Empty<string>();
                    outp.Add(new DeskCheckRow(Str(c, "key") ?? "", Str(c, "label") ?? "", Str(c, "status") ?? "unknown",
                        Str(c, "reason") ?? "", names));
                }
            return (outp, Str(root, "headline"));
        }
        catch
        {
            return (outp, null);
        }
    }

    /// <summary>The headline: a red or unverified desk check outranks "all data current". Pure.</summary>
    public static string DeskVerdict(string datasetsVerdict, IReadOnlyList<DeskCheckRow> checks, string? headline)
    {
        var red = checks.Where(c => c.Status == "red").ToList();
        if (red.Count > 0)
            return "NOT READY — " + string.Join("; ", red.Select(c => c.Label + ": " + c.Reason));
        var unknown = checks.Where(c => c.Status == "unknown").ToList();
        if (unknown.Count > 0)
            return "NOT VERIFIED — " + string.Join("; ", unknown.Select(c => c.Label + ": " + c.Reason));
        return datasetsVerdict;
    }

    // A dataset is judged against the cadence it is SUPPOSED to have, not
    // against a generic timeout — daily bars may legitimately be ~3 days old
    // over a long weekend, while a 30-minute intraday lane is broken after 2h
    // of market time.
    private sealed record DatasetSpec(
        string Key, string Label, string Purpose, double MaxAgeHours, bool MarketHoursOnly);

    /// <summary>
    /// The start of the most recent scheduled run that should have REPORTED by
    /// now: the latest weekday whose <paramref name="localTime"/> (in
    /// <paramref name="timeZoneId"/>) plus <paramref name="grace"/> is at or
    /// before <paramref name="nowUtc"/>. Null when none in the last 8 days.
    ///
    /// 30 Nov 2026 the 21:30 London daily harvest never started (AWS refused
    /// the task: the account's Fargate vCPU limit was full). This lane was
    /// graded on "weekday hours since the last run ≤ 30", which stayed green
    /// until ~05:00 the next morning — after every evening screen had already
    /// been built on Friday's closes. The question that catches it within the
    /// hour is "has tonight's scheduled run reported?", and it needs no market
    /// calendar: the schedule fires Mon–Fri, holidays included.
    /// </summary>
    public static DateTime? LastDueRunUtc(DateTime nowUtc, TimeSpan localTime,
                                          string timeZoneId, TimeSpan grace)
    {
        var tz = TimeZoneInfo.FindSystemTimeZoneById(timeZoneId);
        var nowLocal = TimeZoneInfo.ConvertTimeFromUtc(
            DateTime.SpecifyKind(nowUtc, DateTimeKind.Utc), tz);
        for (var i = 0; i <= 8; i++)
        {
            var day = nowLocal.Date.AddDays(-i);
            if (day.DayOfWeek is DayOfWeek.Saturday or DayOfWeek.Sunday) continue;
            var startUtc = TimeZoneInfo.ConvertTimeToUtc(
                DateTime.SpecifyKind(day + localTime, DateTimeKind.Unspecified), tz);
            if (startUtc + grace <= nowUtc) return startUtc;
        }
        return null;
    }

    /// <summary>
    /// Pick which run in a lane's history should GRADE the lane, given each
    /// run's covered-symbol count, newest first.
    ///
    /// Exists because an incidental single-symbol fetch was overwriting the
    /// health of an entire dataset (30 Aug 2026): bars_1d reported "all 1
    /// symbols covered" and usable:true while the real nightly harvest had run
    /// 244 symbols with zero missing. Coverage is a missing/total ratio, so a
    /// 1-of-1 run scores 0% missing and grades as perfect — the fail-open
    /// direction, which is the silent one.
    ///
    /// Returns the index of the newest run covering at least half the lane's
    /// own recent maximum, plus how many newer partial runs were skipped.
    /// Returns (-1, 0) when nothing qualifies, and the caller falls back to
    /// grading the newest row as before.
    /// </summary>
    public static (int Index, int PartialsIgnored) PickGradedRun(
        IReadOnlyList<int> coveredNewestFirst)
    {
        if (coveredNewestFirst is null || coveredNewestFirst.Count == 0) return (-1, 0);

        // A RESCOPED LANE IS ITS NEW SIZE AFTER THREE RUNS, NOT AFTER FORTY-FIVE.
        // 14 Nov 2026: the daily harvest was cut from 969 symbols to the 180
        // the engine and screens read. The percentile below sits over a 60-row
        // window, so it would have kept 969 as "typical" for ~45 more runs —
        // about eleven weeks of "last FULL-LANE harvest was 109h ago" on a
        // lane that had run every night, and a DEGRADED banner over a store
        // whose newest SPY bar was the previous close. The guard below exists
        // for ad-hoc fetches of one or two symbols; three newest runs that
        // each cover a real universe (>= 10 symbols) are the lane, whatever
        // their size. NOT "three runs that agree": the first version required
        // agreement within 10% and never fired, because that week the lane
        // grew 84 -> 106 -> 180 as the engine's names were added.
        //
        // 19 Dec 2026: that guard asked the three NEWEST rows to all be real,
        // so one 3-symbol fetch from a laptop on a Saturday morning switched it
        // off. The percentile below then found 969 again in the old rows,
        // threw away every nightly 234-symbol run since 9 Nov, and reported
        // "the 21:30 run due 18 Dec has NOT reported" for a run that had
        // written its row at 21:45. The lane is the three newest REAL runs,
        // wherever the small fetches sit among them: its size is their median,
        // and the run graded is the newest one at least half that size.
        var real = coveredNewestFirst.Where(n => n >= 10).Take(3).OrderBy(n => n).ToList();
        if (real.Count == 3)
        {
            var half = (int)Math.Ceiling(real[1] * 0.5);
            for (var i = 0; i < coveredNewestFirst.Count; i++)
                if (coveredNewestFirst[i] >= half) return (i, i);
        }

        // THE BASELINE IS A PERCENTILE, NOT THE MAXIMUM — and that distinction
        // is load-bearing. Using the all-time max broke bars_5m within minutes
        // of shipping: that lane's history still contains runs of 955 symbols
        // from a universe-resolution bug that was deliberately fixed down to
        // 244. Half of 955 is 478, so every CORRECT 244-symbol run scored as a
        // partial fetch, all of them were discarded, and a healthy lane
        // reported "has not run for 98h". A monitor that cries wolf after a
        // legitimate universe change is no better than one that fails open.
        //
        // The 75th percentile is robust in both directions at once: small
        // ad-hoc fetches sit below it however many there are, and a shrunken
        // universe moves it down with the lane instead of pinning it to a size
        // the lane no longer has.
        var sorted = coveredNewestFirst.OrderBy(x => x).ToList();
        var laneSize = sorted[(int)Math.Min(sorted.Count - 1,
                                            Math.Floor(sorted.Count * 0.75))];
        // A lane that has only ever reported one symbol has no "normal" to
        // compare against — do not invent one.
        if (laneSize <= 1) return (-1, 0);
        // Half the lane's typical size. Deliberately generous: the aim is to
        // exclude 1-of-244 fetches, not to police a harvest that legitimately
        // skipped a few delisted names.
        var floor = (int)Math.Ceiling(laneSize * 0.5);
        for (var i = 0; i < coveredNewestFirst.Count; i++)
            if (coveredNewestFirst[i] >= floor) return (i, i);
        return (-1, 0);
    }

    public static IEndpointRouteBuilder MapDataReadinessEndpoints(this IEndpointRouteBuilder app)
    {
        var g = app.MapGroup("/data-readiness").WithTags("DataReadiness");

        g.MapGet("/", async (NpgsqlDataSource db) =>
        {
            await using var conn = await db.OpenConnectionAsync();
            var now = DateTime.UtcNow;
            var rows = new List<object>();

            // ── PG-backed datasets: ask the DATA, not the job ──────────
            async Task<(DateTime? newest, long count, int symbols)> StoreStateAsync(
                string table, string tsCol, string symCol)
            {
                try
                {
                    var r = await conn.QuerySingleAsync($@"
                        SELECT MAX({tsCol}) AS newest, COUNT(*)::bigint AS n,
                               COUNT(DISTINCT {symCol})::int AS syms FROM {table};");
                    return ((DateTime?)r.newest, (long)r.n, (int)r.syms);
                }
                catch
                {
                    return (null, 0, 0);
                }
            }

            void Add(string key, string label, string purpose, bool usable,
                     DateTime? asOf, string detail, string? brokenSince = null,
                     object? extra = null)
                => rows.Add(new
                {
                    key,
                    label,
                    purpose,
                    usable,
                    asOfUtc = asOf,
                    ageHours = asOf is null ? (double?)null
                        : Math.Round((now - asOf.Value).TotalHours, 1),
                    brokenSince,
                    detail,
                    extra,
                });

            // Earnings calendar — the wheel's event gate depends on it.
            var earn = await StoreStateAsync("earnings_calendar", "uploaded_at", "symbol");
            // WEEKDAY HOURS, like the bar lanes. The earnings harvest runs on
            // weekday evenings; graded on wall-clock hours it went STALE every
            // Sunday evening ("last harvest 49h ago") with nothing wrong.
            var earnUsable = earn.newest is not null && ExpectedRunHours(earn.newest.Value, now) <= 48;
            Add("earnings_calendar", "Earnings dates",
                "blocks selling premium across a print",
                earnUsable, earn.newest,
                earn.newest is null
                    ? "EMPTY — no earnings dates stored; every proximity check reads UNVERIFIED"
                    : $"{earn.count:N0} dates across {earn.symbols:N0} symbols; last harvest "
                      + $"{(now - earn.newest.Value).TotalHours:F0}h ago"
                      + (earnUsable ? "" : " — STALE, nightly harvest has not run"),
                earnUsable ? null : earn.newest?.ToString("u"));

            // IV history — the vega gate graduates from the bridge only when
            // this matures, so "how many days deep" is the real question.
            var iv = await StoreStateAsync("options_iv_daily", "captured_at_utc", "symbol");
            int ivDepth = 0;
            try
            {
                ivDepth = await conn.ExecuteScalarAsync<int>(
                    "SELECT COALESCE(MAX(c),0) FROM (SELECT COUNT(*) c FROM options_iv_daily GROUP BY symbol) t;");
            }
            catch { /* table absent */ }
            var ivUsable = iv.newest is not null && (now - iv.newest.Value).TotalHours <= 96;
            Add("options_iv_daily", "IV history",
                "needed for a real IV-Rank; until ~60 days the screen uses the IV/HV bridge",
                ivUsable, iv.newest,
                iv.newest is null
                    ? "EMPTY — no IV points captured"
                    : $"deepest symbol has {ivDepth} day(s) of {60} needed; {iv.symbols} symbols; "
                      + $"newest point {(now - iv.newest.Value).TotalHours:F0}h ago"
                      + (ivUsable ? "" : " — STALE, no new points"),
                ivUsable ? null : iv.newest?.ToString("u"),
                new { depthDays = ivDepth, neededDays = 60 });

            // Own option quotes — the forward dataset for future backtests.
            var oq = await StoreStateAsync("option_quote_daily", "captured_at_utc", "symbol");
            // GRADED ON THE LAST EVENING'S CAPTURE, not on "a row arrived
            // lately". On 15 Dec 2026 the run stalled overnight and finished at
            // 13:36 UTC the next day; the closing quotes were lost and this row
            // read "newest 0h ago, usable".
            var (oqSession, oqFrom, oqTo) = OptionQuoteSession.LastDueWindow(now);
            int oqGot = 0, oqUsual = 0;
            string? oqError = null;
            try
            {
                const string windowSql = @"
                    SELECT COUNT(DISTINCT symbol)::int FROM option_quote_daily
                    WHERE captured_at_utc >= @winStart AND captured_at_utc < @winEnd
                      AND bid IS NOT NULL AND ask IS NOT NULL;";
                oqGot = await conn.ExecuteScalarAsync<int>(windowSql, new { winStart = oqFrom, winEnd = oqTo });
                for (var back = 1; back <= 10; back++)
                {
                    var prior = await conn.ExecuteScalarAsync<int>(windowSql,
                        new { winStart = oqFrom.AddDays(-back), winEnd = oqTo.AddDays(-back) });
                    oqUsual = Math.Max(oqUsual, prior);
                }
            }
            catch (Exception ex) { oqError = ex.Message; }
            var oqUsable = oq.newest is not null && oqError is null
                && OptionQuoteSession.Covered(oqGot, oqUsual);
            Add("option_quote_daily", "Option quotes (own capture)",
                "the only source for a future options backtest — IBKR serves no expired-contract history",
                oqUsable, oq.newest,
                oq.newest is null
                    ? "EMPTY — capture has never run"
                    : oqError is not null
                    ? $"could not be graded: {oqError}"
                    : $"{oqSession:ddd d MMM} evening: {oqGot} symbols with a bid and an ask (usual {oqUsual})"
                      + $"; {oq.count:N0} contract-days held across {oq.symbols} symbols"
                      + (oqUsable ? "" : " — that session's closing quotes were NOT captured and cannot be fetched later"),
                oqUsable ? null : oqTo.ToString("u"),
                new { session = oqSession.ToString("yyyy-MM-dd"), symbols = oqGot, usualSymbols = oqUsual });

            // ── run_log-derived lanes: consecutive-degradation detection ──
            // A single "partial" is noise; N in a row with no improvement is
            // an outage. This is what turns 19 unnoticed 5m runs into one
            // sentence with a start time.
            // Hours of EXPECTED-RUN time between two instants. Weekend hours do
            // not count for lanes whose harvest is scheduled Mon-Fri only:
            // measuring those in raw wall-clock makes Friday's perfectly good
            // run read as an outage all weekend, every weekend. Same cry-wolf
            // class as grading on the status word (fixed 9255cc5) — a banner
            // that is red for reasons the operator cannot act on trains them to
            // ignore the one that matters.
            static double ExpectedRunHours(DateTime from, DateTime to)
            {
                if (to <= from) return 0;
                double hours = 0;
                var cursor = from;
                while (cursor < to)
                {
                    var next = cursor.Date.AddDays(1);
                    if (next > to) next = to;
                    if (cursor.DayOfWeek != DayOfWeek.Saturday &&
                        cursor.DayOfWeek != DayOfWeek.Sunday)
                        hours += (next - cursor).TotalHours;
                    cursor = next;
                }
                return hours;
            }

            // Hours the US cash session was OPEN between two instants (weekdays,
            // 14:00–21:30 UTC — the 5-minute lane's own window). An intraday lane
            // graded on wall-clock hours read "has not run for 11h" every morning
            // and all weekend (24 Nov 2026 review: "5-minute bars broken"); it had
            // simply stopped at the close, as it should.
            static double ExpectedSessionHours(DateTime from, DateTime to)
            {
                if (to <= from) return 0;
                double hours = 0;
                var cursor = from;
                while (cursor < to)
                {
                    var dayStart = cursor.Date.AddHours(14);
                    var dayEnd = cursor.Date.AddHours(21).AddMinutes(30);
                    var next = cursor.Date.AddDays(1);
                    if (next > to) next = to;
                    if (cursor.DayOfWeek != DayOfWeek.Saturday && cursor.DayOfWeek != DayOfWeek.Sunday)
                    {
                        var a = cursor > dayStart ? cursor : dayStart;
                        var b = next < dayEnd ? next : dayEnd;
                        if (b > a) hours += (b - a).TotalHours;
                    }
                    cursor = next;
                }
                return hours;
            }

            async Task AddLaneAsync(string key, string label, string purpose,
                                    string process, string match, double maxAgeH,
                                    bool weekdayOnly = false, bool sessionOnly = false,
                                    TimeSpan? dueLondon = null)
            {
                var lane = (await conn.QueryAsync(@"
                    SELECT status, summary, created_at_utc
                    FROM run_log
                    WHERE process = @process
                      AND (@match = '' OR summary LIKE '%' || @match || '%')
                    ORDER BY created_at_utc DESC
                    LIMIT 60;", new { process, match })).AsList();

                if (lane.Count == 0)
                {
                    Add(key, label, purpose, false, null,
                        "NO RUNS RECORDED — this lane has never reported");
                    return;
                }

                var newest = (DateTime)lane[0].created_at_utc;
                var ageH = (now - newest).TotalHours;
                // Walk back to the last genuinely healthy run.
                DateTime? lastGood = null;
                var consecutiveBad = 0;
                foreach (var r in lane)
                {
                    var st = ((string)r.status ?? "").ToLowerInvariant();
                    var good = st == "ok";
                    if (good) { lastGood = (DateTime)r.created_at_utc; break; }
                    consecutiveBad++;
                }

                // Judge staleness against the schedule the lane ACTUALLY has.
                var effectiveAgeH = sessionOnly ? ExpectedSessionHours(newest, now)
                                  : weekdayOnly ? ExpectedRunHours(newest, now) : ageH;
                var ranRecently = effectiveAgeH <= maxAgeH;

                // GRADE THE DATA, NOT THE JOB'S STATUS WORD. The harvest
                // summary carries the only thing that answers "is the data
                // there": "1d 179 sym -> 162G/0S/17B/0M". M = symbols with NO
                // data. B(ronze) means the bars ARE complete but came from the
                // yfinance fallback rather than IBKR — a provenance note, not
                // an absence. Grading on status='partial' reported an 11-day
                // daily-bar outage when 177 of 179 symbols were complete and
                // ZERO were missing: precisely the false alarm this endpoint
                // exists to prevent.
                // AN INCIDENTAL FETCH IS NOT A LANE HEALTH REPORT.
                //
                // 30 Aug 2026: bars_1d reported "all 1 symbols covered" and
                // usable:true while the actual nightly harvest had run 244
                // symbols, 244 GOLD, zero missing. What happened is that the
                // swing refresh did a single-symbol cache-miss fetch, and THAT
                // wrote the newest run_log row for the lane. Coverage below is
                // computed as missing/(covered+missing), so a 1-of-1 run scores
                // 0% missing and grades as perfectly healthy.
                //
                // So ANY ad-hoc single-symbol fetch silently overwrote the
                // health of the dataset feeding every regime, Ichimoku, HV and
                // backtest figure — and it did so for three runs without an
                // alarm, because the fail-open direction is the silent one.
                //
                // Fix: grade the newest run that actually covered a
                // LANE-SIZED universe. A run covering a small fraction of what
                // this lane normally does is a partial fetch, not a harvest,
                // and is skipped for grading (it is still reported, so the
                // operator can see one happened).
                var parsed = new List<(DateTime At, string Status, string Summary,
                                       int G, int S, int B, int M, int Total)>();
                foreach (var r in lane)
                {
                    var txt = (string?)r.summary ?? "";
                    var mm = System.Text.RegularExpressions.Regex.Match(
                        txt, @"(\d+)G/(\d+)S/(\d+)B/(\d+)M");
                    if (!mm.Success) continue;
                    int g = int.Parse(mm.Groups[1].Value), s = int.Parse(mm.Groups[2].Value);
                    int b = int.Parse(mm.Groups[3].Value), mis = int.Parse(mm.Groups[4].Value);
                    parsed.Add(((DateTime)r.created_at_utc, ((string)r.status ?? ""),
                                txt, g, s, b, mis, g + s + b + mis));
                }
                var laneSize = parsed.Count > 0 ? parsed.Max(p => p.Total) : 0;
                var pick = PickGradedRun(parsed.Select(p => p.Total).ToList());
                var graded = pick.Index >= 0 ? parsed[pick.Index] : default;
                var partialSkipped = pick.PartialsIgnored;
                if (graded.Total > 0)
                {
                    if (partialSkipped > 0)
                    {
                        // Re-age against the last REAL harvest, not the fetch.
                        newest = graded.At;
                        ageH = (now - newest).TotalHours;
                        effectiveAgeH = weekdayOnly ? ExpectedRunHours(newest, now) : ageH;
                        ranRecently = effectiveAgeH <= maxAgeH;
                    }
                }

                var summaryText = graded.Total > 0
                    ? graded.Summary
                    : (string?)lane[0].summary ?? "";
                var m = System.Text.RegularExpressions.Regex.Match(
                    summaryText, @"(\d+)G/(\d+)S/(\d+)B/(\d+)M");
                int? missing = null, gold = null, bronze = null, silver = null;
                if (m.Success)
                {
                    gold = int.Parse(m.Groups[1].Value);
                    silver = int.Parse(m.Groups[2].Value);
                    bronze = int.Parse(m.Groups[3].Value);
                    missing = int.Parse(m.Groups[4].Value);
                }
                var covered = (gold ?? 0) + (silver ?? 0) + (bronze ?? 0);
                var totalSyms = covered + (missing ?? 0);
                // Unusable only when the data is genuinely absent for a
                // meaningful slice, or the lane has stopped running.
                var missingShare = totalSyms > 0 ? (double)(missing ?? 0) / totalSyms : 0.0;
                // MISSED TONIGHT'S RUN (2 Dec 2026). See LastDueRunUtc.
                DateTime? dueStart = dueLondon is null ? null
                    : LastDueRunUtc(now, dueLondon.Value, "Europe/London", TimeSpan.FromMinutes(75));
                var missedDue = dueStart is not null && newest < dueStart.Value;
                if (missedDue) ranRecently = false;
                var usable = ranRecently && (missing is null || missingShare <= 0.10);

                string detail;
                string? since = null;
                if (missedDue)
                {
                    detail = $"the {dueLondon:hh\\:mm} London run due {dueStart:yyyy-MM-dd HH:mm}Z has NOT reported "
                           + $"(last run {newest:yyyy-MM-dd HH:mm}Z, status '{lane[0].status}') — "
                           + "the last session's bars are not in the store; check the jobs cluster "
                           + "(a refused or crashed task writes no run_log row)";
                    since = dueStart.Value.ToString("u");
                }
                else if (!ranRecently)
                {
                    // SAY WHAT IS TRUE. When partials were skipped, the lane
                    // HAS run — repeatedly — and only its last full-lane
                    // harvest is old. "has not run for 24h" while it ran ten
                    // minutes ago is the kind of false statement that teaches
                    // an operator to stop reading the banner.
                    //
                    // Seen 22 Sep 2026: the 5m lane was legitimately rescoped
                    // from 969 symbols to the 12 that consume 5m data. Every
                    // correct new-size run sat under the 75th-percentile floor
                    // and was skipped, so the lane reported "has not run for
                    // 24h" while running every 30 minutes. The PERCENTILE IS
                    // RIGHT and self-heals as the window fills with new-size
                    // runs; only this sentence was wrong.
                    detail = (partialSkipped > 0
                              ? $"last FULL-LANE harvest was {ageH:F0}h ago "
                                + $"({partialSkipped} smaller run(s) since — "
                                + "the lane IS running)"
                              : $"has not run for {ageH:F0}h")
                           + (weekdayOnly && effectiveAgeH < ageH - 1
                                ? $" ({effectiveAgeH:F0}h of them weekday time)" : "")
                           + $" (expected within {maxAgeH:F0}h) — "
                           + $"last status '{lane[0].status}'";
                    since = newest.ToString("u");
                }
                else if (missing is > 0 && missingShare > 0.10)
                {
                    since = lastGood?.ToString("u");
                    detail = $"{missing} of {totalSyms} symbols have NO data"
                           + (lastGood is null ? "" : $"; last fully-covered run {lastGood:yyyy-MM-dd HH:mm}Z");
                }
                else if (missing is not null)
                {
                    var fallbackNote = bronze > 0
                        ? $", {bronze} from the yfinance fallback (complete, lower provenance)"
                        : "";
                    detail = $"all {totalSyms} symbols covered — {gold} from IBKR{fallbackNote}"
                           + (missing > 0 ? $"; {missing} missing (within tolerance)" : "")
                           + $"; last run {ageH:F1}h ago";
                }
                else
                {
                    detail = $"ran {ageH:F1}h ago — {Trim(summaryText)}";
                }
                if (partialSkipped > 0)
                {
                    // Do NOT call these "single-symbol cache misses". That was
                    // true of the ad-hoc fetches this guard was built for, and
                    // is false of a lane that has been deliberately rescoped —
                    // naming the cause wrongly sends the reader hunting a bug
                    // that is not there.
                    detail += $"; {partialSkipped} newer run(s) covered fewer symbols "
                            + $"than this lane's typical {laneSize} and were not graded "
                            + "(an ad-hoc fetch, or a lane that has been rescoped — "
                            + "if the latter, this clears itself as the window fills)";
                }
                Add(key, label, purpose, usable, newest, detail, since,
                    new { gold, silver, bronzeFallback = bronze, missing,
                          consecutiveDegradedRuns = consecutiveBad,
                          laneSize, partialRunsIgnored = partialSkipped });
            }

            // maxAgeH must match each lane's REAL launchd cadence, or the banner
            // reports an outage the operator cannot fix because none exists:
            //   1d  com.tradepro.bar-cache-harvest-daily  21:30 Mon-Fri  (once daily)
            //   5m  com.tradepro.bar-cache-harvest-5m     StartInterval 1800 (continuous)
            //   1m  com.tradepro.bar-cache-resource-intraday 22:30 Mon-Fri, SECOND
            //       pass after 5m in a SHARED deadline. 30 Aug 2026: the plist
            //       this line used to name (com.tradepro.bar-cache-harvest) had
            //       been repointed at a tradepro-laneB checkout that no longer
            //       exists — launchctl exit 127, every Saturday, silently. It
            //       is retired. The 1m work now rides the intraday re-source,
            //       which is being KILLED by its 5400s budget (rc=124) before
            //       the harvest can write its run_log row — so this lane reads
            //       "has not run for 368h" while 207 symbols of 1m data sit on
            //       disk, refreshed Friday. The lane is starved, not dead.
            // 1m was registered at 6h against a job that runs every 24h — it was
            // therefore RED for 18 hours out of every 24, and all weekend, while
            // the harvest was in fact completing normally (15 Aug: 251/251
            // symbols, 0 failed). Corrected to 30h + weekday-only, matching 1d.
            await AddLaneAsync("bars_1d", "Daily bars (1d)",
                "every regime, Ichimoku, HV and backtest figure", "bar-cache-harvest", "1d", 30,
                weekdayOnly: true, dueLondon: new TimeSpan(21, 30, 0));
            // weekdayOnly: no 5m bars exist on a weekend, so weekend hours must
            // not age the lane. Sunday 15 Nov it read "has not run for 3h" while
            // the Mac slept between runs on a closed market.
            await AddLaneAsync("bars_5m", "Intraday bars (5m)",
                "intraday strategies + microstructure", "bar-cache-harvest", "5m", 3,
                weekdayOnly: true, sessionOnly: true);
            // PRICE INTEGRITY (4 Dec 2026). A split left months of a daily series in
            // pre-split units (an 8-for-1 split read as a 90% crash in every EMA/RSI). The
            // nightly 1d harvest now repairs those and logs 'bar-cache-split-check':
            // status 'warn' = a >50% close-to-close move NO split explains (a data
            // fault or a real crash — a person should look), or a split record
            // that could not be read. Never graded 'ok' on a warn.
            {
                var pi = (await conn.QueryAsync(@"
                    SELECT status, summary, error, created_at_utc
                    FROM run_log WHERE process = 'bar-cache-split-check'
                    ORDER BY created_at_utc DESC LIMIT 1;")).AsList();
                if (pi.Count == 0)
                {
                    Add("price_integrity", "Price integrity (splits)",
                        "daily bars in one unit — no split left as a fake crash",
                        false, null,
                        "NO RUNS RECORDED — the check runs after the nightly daily harvest");
                }
                else
                {
                    var r = pi[0];
                    var at = (DateTime)r.created_at_utc;
                    var st = ((string?)r.status ?? "").ToLowerInvariant();
                    var fresh = ExpectedRunHours(at, now) <= 30;
                    var ok = st == "ok" && fresh;
                    var err = (string?)r.error;
                    Add("price_integrity", "Price integrity (splits)",
                        "daily bars in one unit — no split left as a fake crash",
                        ok, at,
                        (fresh ? "" : "STALE — the check has not run with the daily harvest; ")
                        + ((string?)r.summary ?? "(no summary)")
                        + (string.IsNullOrWhiteSpace(err) ? "" : $" — {err}"),
                        ok ? null : at.ToString("u"),
                        new { status = st });
                }
            }
            // bars_1m RETIRED 20 Sep 2026 — owner's call, recorded here rather
            // than deleted quietly. The dataset had NO producer and NO consumer:
            // no 1-minute harvest job is loaded in launchd, and the only lane
            // that ever read these bars, intraday_flat, is not among the running
            // paper daemons (paper-equity and paper-swing-ibkr are). So this
            // lane graded a feed nobody fills against a deadline nobody meets,
            // and reported a permanent BROKEN into the nightly desk check.
            //
            // A check that cries wolf every night is worse than no check: it
            // teaches the reader to skip the mail, which is exactly how the
            // real faults this fortnight went unseen for days. Removed rather
            // than silenced — if intraday trading is ever revived, the harvest
            // job and this lane come back together, in one commit.
            //
            // await AddLaneAsync("bars_1m", ... "1m", 30, weekdayOnly: true);
            // weekdayOnly, like the bar lanes. Without it a Friday-evening run
            // reads as "has not run for 44h" by Sunday afternoon, of which only
            // ~4h is weekday time — the same weekend false alarm already fixed
            // for the IBKR health probe in 3f252df. It sent an external reviewer
            // chasing a scheduling outage that did not exist while the REAL
            // fault (37 consecutive degraded runs) sat untouched.
            // The options screen lane (wheel candidates) is RETIRED: the wheel
            // failed its backtest and the screen stopped running on 20 Nov 2026;
            // options are now the income engine (today-setups/income_put_spreads,
            // scans 13:45/16:30 London). A row that could only ever be red is not
            // readiness information (24 Nov 2026 review: "dead 88 h, 44 degraded runs").

            var usableCount = rows.Count(r => (bool)r.GetType().GetProperty("usable")!.GetValue(r)!);
            var total = rows.Count;
            // The headline: one word the owner can act on without reading rows.
            var verdict = usableCount == total ? "ALL DATA CURRENT"
                : usableCount >= total - 1 ? "USABLE WITH GAPS"
                : "DEGRADED — CHECK BEFORE TRADING";

            // DESK CHECKS (24 Dec 2026). The six rows above say a file arrived. On 24 Dec they
            // read "ALL DATA CURRENT, 6 of 6" while 36 of 62 desk names could not be rated and the
            // day's only live spread scan had no prices. The nightly `tradepro-desk-decisions` job
            // publishes whether the desk's DECISIONS could be made; a red one there is the headline.
            var datasetsVerdict = verdict;
            var (deskChecks, deskHeadline, deskAsOf) = await ReadDeskChecksAsync(conn);
            verdict = DeskVerdict(verdict, deskChecks, deskHeadline);

            return Results.Ok(new
            {
                generatedAtUtc = now,
                verdict,
                datasetsVerdict,
                deskChecks,
                deskChecksAsOfUtc = deskAsOf,
                usable = usableCount,
                total,
                datasets = rows,
                note = "One row per DATASET (not per job). 'usable' answers whether the data "
                     + "is there and current enough to act on; 'brokenSince' says when it "
                     + "stopped. Forensics live in the run-log panel.",
            });
        });

        return app;

        static async Task<(List<DeskCheckRow> checks, string? headline, DateTime? asOf)> ReadDeskChecksAsync(
            System.Data.Common.DbConnection conn)
        {
            try
            {
                var r = await conn.QueryFirstOrDefaultAsync(@"
                    SELECT artifact::text AS artifact_text, as_of_utc
                    FROM today_setups_results
                    WHERE universe = 'desk-decisions' AND label = 'latest' LIMIT 1;");
                if (r is null) return (new List<DeskCheckRow>(), null, null);
                var (checks, headline) = ParseDeskChecks((string)r.artifact_text);
                return (checks, headline, (DateTime?)r.as_of_utc);
            }
            catch
            {
                return (new List<DeskCheckRow>(), null, null);
            }
        }

        static string Trim(string? s)
            => string.IsNullOrWhiteSpace(s) ? "(no summary)"
               : (s.Length <= 90 ? s : s[..90] + "…");
    }
}
