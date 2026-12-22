using Dapper;
using Npgsql;
using TradePro.Api.Data.Stores;

namespace TradePro.Api.Endpoints;

/// <summary>
/// /api/run-log — the CENTRAL run-log every process (Mac daemons, EC2 API, harvest,
/// audits) writes to, so operational issues surface in ONE place, loud, across
/// machines. Append via /api/ingest/run-log; the cockpit reads the recent slice and
/// highlights failures/stale. Covers ALL ops (kind) + ALL brokers (broker).
/// </summary>
public static class RunLogEndpoints
{
    // Processes that SHOULD run on a cadence — if the last run is older than MaxAgeHours
    // the process is STALE/dead (the absence the cockpit flags loud). Daily jobs get ~30h
    // (a day + slack + the overnight box stop); the 15-min paper daemons get a few hours.
    // Add a process here the moment it starts writing run_log heartbeats.
    //
    // THE HOURS ARE WEEKDAY HOURS, NOT WALL HOURS (20 Sep 2026). Every process
    // here is a Mon-Fri lane, so a flat wall-clock limit fired every single
    // Sunday morning: Friday 21:00 + 30h = Sunday 03:00, and the owner opened
    // the desk to "Dead / stale processes: live-portfolio, signal-audit,
    // today-setups" — three lanes that had each exited 0 on Friday evening and
    // were simply not owed again until Monday. A false alarm that cries every
    // weekend is how a real Monday death gets ignored. The dataset rows above
    // this banner already counted weekday time ("44h of them weekday time");
    // this check now uses the same clock.
    private static readonly (string Process, double MaxAgeHours)[] _expected = new[]
    {
        ("bar-cache-harvest", 30.0),
        // live-portfolio REMOVED 28 Sep 2026. It has no launchd lane and it
        // cannot run on Lambda either — the job exceeds the 900s limit, which
        // is why it was cut. Watching a lane that CANNOT run produces a
        // permanent "Dead / stale process" banner, and the owner read it for
        // five days as a live fault.
        //
        // A cut lane must not leave an alarm behind. The same rule applied to
        // the retired Lambda job earlier today: a retirement that keeps firing
        // is worse than no retirement, because it teaches the reader to scroll
        // past the banner that will one day be real.
        //
        // If live-portfolio is ever restored, add it back here AND give it a
        // runner — the entry without the lane is what caused this.
        // signal-audit and today-setups REMOVED 12 Nov 2026 with their jobs
        // (Ichimoku retired). Same rule as live-portfolio above: a cut lane
        // must not leave an alarm behind.
        // TODO: add the paper-* session daemons once they write run_log heartbeats.
    };

    /// <summary>
    /// Hours elapsed between two instants counting ONLY weekday time — Saturdays
    /// and Sundays (UTC) contribute nothing. A Mon-Fri lane that last ran Friday
    /// evening therefore ages ~3h by Sunday morning, not ~34h, and still trips
    /// its 30h limit by late Tuesday if Monday's run never happens.
    /// </summary>
    public static double WeekdayHoursBetween(DateTime fromUtc, DateTime toUtc)
    {
        if (toUtc <= fromUtc) return 0;
        double hours = 0;
        var cursor = fromUtc;
        while (cursor < toUtc)
        {
            // step to the next midnight (or the end), one day-slice at a time
            var nextMidnight = cursor.Date.AddDays(1);
            var sliceEnd = nextMidnight < toUtc ? nextMidnight : toUtc;
            if (cursor.DayOfWeek is not (DayOfWeek.Saturday or DayOfWeek.Sunday))
                hours += (sliceEnd - cursor).TotalHours;
            cursor = sliceEnd;
        }
        return hours;
    }

    public static IEndpointRouteBuilder MapRunLogUserEndpoints(this IEndpointRouteBuilder app)
    {
        var group = app.MapGroup("/run-log").WithTags("RunLog");

        // GET /api/run-log/recent?limit=100&status=fail&process=...
        group.MapGet("/recent", async (
            int? limit, string? status, string? process, NpgsqlDataSource db) =>
        {
            var lim = Math.Clamp(limit ?? 100, 1, 1000);
            await using var conn = await db.OpenConnectionAsync();
            var rows = (await conn.QueryAsync(@"
                SELECT id, process, machine, kind, broker, symbol, status, error, summary,
                       started_at_utc, finished_at_utc, created_at_utc
                FROM run_log
                WHERE (@status IS NULL OR status = @status)
                  AND (@process IS NULL OR process = @process)
                ORDER BY created_at_utc DESC
                LIMIT @lim;",
                new { status, process, lim })).ToList();

            // Small health rollup so the cockpit can badge without a 2nd call:
            // counts by status over the last 24h.
            var health = (await conn.QueryAsync(@"
                SELECT status, COUNT(*) AS n
                FROM run_log
                WHERE created_at_utc > NOW() - INTERVAL '24 hours'
                GROUP BY status;")).ToDictionary(
                    r => (string)r.status, r => (long)r.n);

            // ABSENCE DETECTION — a process that STOPPED writes nothing, so failure
            // rollups can't see it. Check each EXPECTED process's last run against its
            // cadence; anything overdue is STALE/dead and gets flagged loud. (The
            // strategy_decisions uploader was dead 5 weeks with no signal — this is
            // the class of failure this catches.)
            var lastRuns = (await conn.QueryAsync(@"
                SELECT process, MAX(created_at_utc) AS last_run
                FROM run_log GROUP BY process;"))
                .ToDictionary(r => (string)r.process, r => (DateTime)r.last_run);

            var processes = _expected.Select(e =>
            {
                lastRuns.TryGetValue(e.Process, out var last);
                var has = last != default;
                var ageH = has ? (DateTime.UtcNow - last).TotalHours : (double?)null;
                // Staleness runs on the WEEKDAY clock — see the note on _expected.
                var weekdayAgeH = has ? WeekdayHoursBetween(last, DateTime.UtcNow) : (double?)null;
                var stale = !has || (weekdayAgeH ?? double.MaxValue) > e.MaxAgeHours;
                return new
                {
                    process = e.Process,
                    lastRunUtc = has ? last : (DateTime?)null,
                    ageHours = ageH,
                    weekdayAgeHours = weekdayAgeH,
                    maxAgeHours = e.MaxAgeHours,
                    stale,
                };
            }).ToList();

            return Results.Ok(new { rows, health24h = health, processes });
        });

        // GET /api/run-log/status?days=7 — ONE ROW PER PROCESS (owner, 22 Dec 2026:
        // "we shd have status of proces"). The recent stream answers "what just
        // happened"; this answers "is each process all right": the latest run of
        // every (process, host, kind) seen in the window, when it last ran clean,
        // and how many runs in the last 24 hours did not. A process that has
        // stopped writing drops out after `days`, so absence is still the
        // `processes` list on /recent, not this.
        group.MapGet("/status", async (int? days, NpgsqlDataSource db) =>
        {
            var d = Math.Clamp(days ?? 7, 1, 30);
            await using var conn = await db.OpenConnectionAsync();
            var rows = (await conn.QueryAsync(@"
                WITH w AS (
                    SELECT process, COALESCE(machine, '') AS machine, kind, status, error, summary, created_at_utc
                    FROM run_log
                    WHERE created_at_utc > NOW() - make_interval(days => @d)
                ), latest AS (
                    SELECT DISTINCT ON (process, machine, kind) *
                    FROM w ORDER BY process, machine, kind, created_at_utc DESC
                ), agg AS (
                    SELECT process, machine, kind,
                           MAX(created_at_utc) FILTER (WHERE status = 'ok') AS last_ok_utc,
                           COUNT(*) FILTER (WHERE status <> 'ok' AND created_at_utc > NOW() - INTERVAL '24 hours') AS not_ok_24h,
                           COUNT(*) FILTER (WHERE created_at_utc > NOW() - INTERVAL '24 hours') AS runs_24h
                    FROM w GROUP BY process, machine, kind
                )
                SELECT l.process, l.machine, l.kind, l.status, l.error, l.summary,
                       l.created_at_utc AS last_run_utc, a.last_ok_utc, a.not_ok_24h, a.runs_24h
                FROM latest l JOIN agg a USING (process, machine, kind)
                ORDER BY (l.status = 'ok'), l.process, l.machine, l.kind;",
                new { d })).ToList();
            return Results.Ok(new { generatedAtUtc = DateTime.UtcNow, days = d, rows });
        });

        return app;
    }

    public static IEndpointRouteBuilder MapRunLogIngestEndpoints(this IEndpointRouteBuilder app)
    {
        var group = app.MapGroup("/ingest")
            .WithTags("RunLog/Ingest")
            .RequireAuthorization(Auth.IngestTokenAuth.Policy);

        // POST /api/ingest/run-log
        // Body: a single event OR { "events": [ ... ] }. Each event:
        //   { process, machine?, kind, broker?, symbol?, status, error?, summary?,
        //     started_at_utc?, finished_at_utc? }
        group.MapPost("/run-log", async (
            System.Text.Json.JsonElement payload, NpgsqlDataSource db) =>
        {
            var events = new List<System.Text.Json.JsonElement>();
            if (payload.ValueKind == System.Text.Json.JsonValueKind.Object
                && payload.TryGetProperty("events", out var arr)
                && arr.ValueKind == System.Text.Json.JsonValueKind.Array)
            {
                foreach (var e in arr.EnumerateArray()) events.Add(e);
            }
            else if (payload.ValueKind == System.Text.Json.JsonValueKind.Object)
            {
                events.Add(payload);
            }
            else
            {
                return Results.BadRequest(new { error = "payload must be an event object or {events:[...]}" });
            }

            await using var conn = await db.OpenConnectionAsync();
            int inserted = 0;
            foreach (var e in events)
            {
                var process = JsonbHelpers.ReadString(e, "process");
                var kind = JsonbHelpers.ReadString(e, "kind");
                var status = JsonbHelpers.ReadString(e, "status");
                if (string.IsNullOrWhiteSpace(process) || string.IsNullOrWhiteSpace(kind)
                    || string.IsNullOrWhiteSpace(status))
                    continue; // skip malformed rather than fail the whole batch
                await conn.ExecuteAsync(@"
                    INSERT INTO run_log
                      (process, machine, kind, broker, symbol, status, error, summary,
                       started_at_utc, finished_at_utc)
                    VALUES (@process, @machine, @kind, @broker, @symbol, @status, @error, @summary,
                            @started, @finished);",
                    new
                    {
                        process,
                        machine = JsonbHelpers.ReadString(e, "machine"),
                        kind,
                        broker = JsonbHelpers.ReadString(e, "broker"),
                        symbol = JsonbHelpers.ReadString(e, "symbol"),
                        status,
                        error = JsonbHelpers.ReadString(e, "error"),
                        summary = JsonbHelpers.ReadString(e, "summary"),
                        started = ParseTs(e, "started_at_utc"),
                        finished = ParseTs(e, "finished_at_utc"),
                    });
                inserted++;
            }
            return Results.Ok(new { accepted = true, inserted });
        });

        return app;
    }

    private static DateTime? ParseTs(System.Text.Json.JsonElement e, string prop) =>
        e.TryGetProperty(prop, out var v)
        && v.ValueKind == System.Text.Json.JsonValueKind.String
        && DateTime.TryParse(v.GetString(), out var d)
            ? d.ToUniversalTime() : null;
}
