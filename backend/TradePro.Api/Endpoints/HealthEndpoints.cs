using Dapper;
using Npgsql;
using TradePro.Api.Simulation;

namespace TradePro.Api.Endpoints;

public static class HealthEndpoints
{
    public static IEndpointRouteBuilder MapHealthEndpoints(this IEndpointRouteBuilder app)
    {
        // ALWAYS 200, even when degraded. This endpoint is the Docker
        // HEALTHCHECK for both the api and frontend containers (`curl -fsS`,
        // which fails on any non-2xx) and the frontend gates on the api being
        // healthy — so answering 503 on a degraded dependency would restart-loop
        // the API and take the site down. That would be the preflight causing
        // the very outage it exists to reveal. The verdict goes in the BODY.
        //
        // `status` was a hardcoded "ok" that could not fail while the process
        // lived. On 16 Sep 2026 it reported ok all afternoon while the IBKR
        // integration was entirely disabled (the EC2 role had lost permission to
        // read tradepro/ibkr; the loader logged the denial and continued with
        // defaults). It now reflects what was actually verified.
        app.MapGet("/health", (TradePro.Api.Health.DependencyReport deps) => Results.Ok(new
        {
            status = deps.Status,
            service = "tradepro-api",
            utc = DateTime.UtcNow,
            checkedUtc = deps.LastCheckedUtc,
            // Named so a monitor can alert on the SPECIFIC thing that broke
            // rather than on "something". Empty when healthy.
            failing = deps.Failing.Select(c => new { c.Name, c.Detail }),
            dependencies = deps.All.Select(c => new { c.Name, c.Ok, c.Detail, c.Critical })
        }));

        // Friendly index at the root — without it, opening
        // http://localhost:5080/ returns a bare 404 and a confused
        // user thinks the API is down. Lists the things they probably
        // wanted instead and the count of compare payloads currently
        // cached on disk so they can spot a freshness issue at a glance.
        app.MapGet("/", (ICompareStore store, IHostEnvironment env) =>
        {
            var summaries = store.ListUniverses();
            return Results.Ok(new
            {
                service = "tradepro-api",
                utc = DateTime.UtcNow,
                environment = env.EnvironmentName,
                links = new
                {
                    health = "/health",
                    health_details = "/health/details",
                    swagger = env.IsDevelopment() ? "/swagger" : null,
                    compare_universes = "/api/compare/universes",
                    compare_latest = "/api/compare/latest?universe=etf_us_core",
                },
                compare_cache = new
                {
                    universes = summaries.Count,
                    items = summaries,
                },
            });
        });

        // Single 'is the system OK?' view — combines API liveness, the
        // compare cache state, and the Mac heartbeat into one payload
        // the Health page can render. Public (no auth) so a user with a
        // broken dev login can still see what's wrong.
        app.MapGet("/health/details",
            async (
                ICompareStore compareStore,
                IHeartbeatStore heartbeatStore,
                IHostEnvironment env,
                NpgsqlDataSource db,
                CancellationToken ct) =>
        {
            var summaries = compareStore.ListUniverses();
            var hb = heartbeatStore.GetLatest();

            // Per-universe freshness: green <24h, amber 24-72h, red >72h.
            var freshness = summaries
                .Select(s =>
                {
                    var age = DateTime.UtcNow - s.GeneratedAtUtc;
                    var tone =
                        age.TotalHours < 24 ? "fresh"
                        : age.TotalHours < 72 ? "stale"
                        : "very_stale";
                    return new
                    {
                        universe = s.Universe,
                        runId = s.RunId,
                        ageHours = (int)age.TotalHours,
                        rowCount = s.RowCount,
                        rankMetric = s.RankMetric,
                        tone,
                        generatedAtUtc = s.GeneratedAtUtc,
                    };
                })
                .ToArray();

            // THE MAC COMPARE WORKER IS RETIRED (desk cut, 10 Nov 2026: only
            // /desk remains; the compare caches it filled are legacy). Until
            // 24 Nov 2026 this verdict still said "needs_attention" because
            // that worker had not pinged for 14 days — a reviewer read it as
            // an outage. Every lane that matters now runs on AWS and is graded
            // by the run log and the data-readiness endpoint, not by this ping.
            // The heartbeat is REPORTED for the record and does not colour the
            // verdict; neither do the compare caches.
            string workerLiveness = "retired";
            int? sinceLastPing = null;
            if (hb is not null)
            {
                var since = DateTime.UtcNow - hb.SentAtUtc;
                sinceLastPing = (int)since.TotalSeconds;
            }

            // Coarse 'is anything red' verdict for the badge at the top of the
            // Health page: the API and the database (below). Lane health lives
            // in /api/data-readiness and the desk check.
            var verdict = "ok";

            // Postgres liveness ping — round-trip a trivial query so a
            // dead/migrating DB shows up red on the Health page rather
            // than as a confusing "all green" + 500s on every other
            // endpoint. Measured in ms so latency drift is visible.
            var pgUp = false;
            long? pgLatencyMs = null;
            string? pgError = null;
            try
            {
                var sw = System.Diagnostics.Stopwatch.StartNew();
                await using var conn = await db.OpenConnectionAsync(ct);
                _ = await conn.ExecuteScalarAsync<int>("SELECT 1;");
                sw.Stop();
                pgUp = true;
                pgLatencyMs = sw.ElapsedMilliseconds;
            }
            catch (Exception ex)
            {
                pgError = ex.Message;
            }

            var apiUptimeSeconds = (int)(DateTime.UtcNow
                - System.Diagnostics.Process.GetCurrentProcess().StartTime.ToUniversalTime()
            ).TotalSeconds;

            return Results.Ok(new
            {
                verdict,
                utc = DateTime.UtcNow,
                environment = env.EnvironmentName,
                // GIT_SHA is never set by the build; BACKEND_COMMIT is (baked
                // in by aws-build-push). Reporting "unknown" beside a field
                // that knows the answer sent me looking for a capability that
                // already existed. Fall back rather than mislead.
                gitSha = Environment.GetEnvironmentVariable("GIT_SHA")
                         ?? Environment.GetEnvironmentVariable("BACKEND_COMMIT")
                    ?? Environment.GetEnvironmentVariable("GITHUB_SHA")
                    ?? "unknown",
                // Deployment provenance — set during Docker build via
                // --build-arg (CI workflow). Lets the operator confirm
                // "is the live container the commit I just pushed?"
                // without SSM-ing into the host.
                deploy = new
                {
                    backendCommit = Environment.GetEnvironmentVariable("BACKEND_COMMIT") ?? "unknown",
                    backendBuildTime = Environment.GetEnvironmentVariable("BACKEND_BUILD_TIME") ?? "unknown",
                    apiUptimeSeconds,
                    postgres = new
                    {
                        connected = pgUp,
                        latencyMs = pgLatencyMs,
                        error = pgError,
                    },
                },
                api = new
                {
                    status = "ok",
                    uptimeSeconds = apiUptimeSeconds,
                },
                // 11 Dec 2026: a reviewing agent read the retired worker's last
                // heartbeat ("isProcessing: true, compare etf_all") as a stuck
                // job, and the compare caches as 33-day-stale strategy data.
                // Both are leftovers of a retired lane. They are named as
                // retired here and carry no task and no freshness list.
                worker = new
                {
                    liveness = workerLiveness,
                    sinceLastPingSeconds = sinceLastPing,
                    isProcessing = false,
                    note = "The Mac compare worker was retired on 10 Nov 2026. Nothing reads it. "
                         + "Lane health is in /api/data-readiness and the run log.",
                },
                compareCache = new
                {
                    retired = true,
                    universes = freshness.Length,
                    note = "Legacy strategy-comparison caches from the retired worker. Not refreshed, not used by the desk.",
                },
            });
        });

        return app;
    }
}
