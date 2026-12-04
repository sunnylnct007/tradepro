using System.Text.RegularExpressions;
using Amazon;
using Amazon.ECS;
using Amazon.ECS.Model;

namespace TradePro.Api.Endpoints;

/// <summary>
/// /api/data/reload — reload or backfill the golden bar store for a date range,
/// from the desk, without a laptop or an AWS login.
///
/// Owner, 4 Dec 2026: *"we shd have button available that can help reload/load
/// data for a range when needed"*. That morning a 2016-2024 5-minute backfill
/// needed an SSO login and a hand-typed `aws ecs run-task`.
///
/// WHY FARGATE, NOT THE LAMBDA in /api/jobs: a range backfill runs for minutes
/// to hours (11 years of 5-minute bars for 31 names is ~7,000 IBKR requests),
/// far past Lambda's 900 s. This starts a ONE-OFF run of the existing jobs task
/// definition — the same image, network and roles as the scheduled harvests —
/// with the harvester's own backfill command.
///
/// GUARDED: one reload at a time (on 30 Nov stacked runs filled the account's
/// vCPU quota and AWS refused the daily harvest), resolution and symbols
/// validated, nothing but the harvester can be run. Not a remote shell.
/// </summary>
public static class DataReloadEndpoints
{
    public const string StartedBy = "desk-reload";
    private const string DefaultRegion = "eu-west-2";
    public static readonly string[] Resolutions = { "1d", "5m" };
    public const int MaxSymbols = 300;
    /// <summary>IBKR serves 5m back to at least Jan 2016 (measured 4 Dec 2026).</summary>
    public const int Max5mYears = 12;
    /// <summary>Widest reload allowed while the US cash session is running. A
    /// backfill shares the account's ONE IBKR session with the desk's live reads;
    /// years of 5-minute history during the session would crowd them out.</summary>
    public const int MaxDaysDuringSession = 10;
    private static readonly Regex Sym = new("^[A-Z][A-Z0-9.\\-]{0,9}$", RegexOptions.Compiled);

    public record ReloadRequest(string? Resolution, string? From, string? To, string? Symbols);

    public record Plan(string Resolution, DateOnly From, DateOnly To, string[] Symbols, string[] Command);

    /// <summary>Validate a request and build the harvester command. Pure — tested.</summary>
    public static (Plan? plan, string? error) Validate(ReloadRequest r, DateOnly today)
        => Validate(r, today, nowUtc: null);

    /// <summary>As above, plus the session guard when `nowUtc` is given.</summary>
    public static (Plan? plan, string? error) Validate(ReloadRequest r, DateOnly today, DateTime? nowUtc)
    {
        var res = (r.Resolution ?? "").Trim().ToLowerInvariant();
        if (!Resolutions.Contains(res))
            return (null, $"resolution must be one of {string.Join(", ", Resolutions)}");
        if (!DateOnly.TryParse(r.From, out var from) || !DateOnly.TryParse(r.To, out var to))
            return (null, "from and to must be dates (YYYY-MM-DD)");
        if (from > to) return (null, "from is after to");
        if (to > today) return (null, "to is in the future");
        if (res == "5m" && from < today.AddYears(-Max5mYears))
            return (null, $"IBKR serves 5-minute bars back about {Max5mYears - 1} years; from is earlier than that");
        var days = to.DayNumber - from.DayNumber + 1;
        if (nowUtc is { } now && days > MaxDaysDuringSession
            && TradePro.Api.Risk.RiskGate.UsEquityMarketOpenUtc(now))
            return (null, $"the US session is open (09:30-16:00 New York): a {days}-day reload would share the "
                + $"account's one IBKR session with the desk's live quotes and crowd them out. During the session "
                + $"reloads are limited to {MaxDaysDuringSession} days; start this one after 16:00 New York.");

        var syms = (r.Symbols ?? "")
            .Split(new[] { ',', ' ', '\n', ';' }, StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries)
            .Select(s => s.ToUpperInvariant()).Distinct().ToArray();
        var bad = syms.Where(s => !Sym.IsMatch(s)).ToArray();
        if (bad.Length > 0) return (null, $"not a ticker: {string.Join(", ", bad.Take(5))}");
        if (syms.Length > MaxSymbols) return (null, $"at most {MaxSymbols} symbols per reload (got {syms.Length})");

        var cmd = new List<string>
        {
            "-m", "tradepro_strategies.cli.bar_cache_harvest",
            "--resolution", res, "--asset", "us_etf", "--allow-partial", "--ibkr-only",
            "--from", from.ToString("yyyy-MM-dd"), "--to", to.ToString("yyyy-MM-dd"),
        };
        // No symbols = the harvester's own default scope (the harvest-flagged universe).
        if (syms.Length > 0) { cmd.Add("--symbols"); cmd.Add(string.Join(",", syms)); }
        return (new Plan(res, from, to, syms, cmd.ToArray()), null);
    }

    private sealed record JobsConfig(string Cluster, string TaskFamily, string Subnet, string SecurityGroup);

    private static JobsConfig? Config(IConfiguration cfg)
    {
        var s = cfg.GetSection("Jobs");
        var c = new JobsConfig(s["Cluster"] ?? "", s["TaskFamily"] ?? "", s["Subnet"] ?? "", s["SecurityGroup"] ?? "");
        return string.IsNullOrWhiteSpace(c.Cluster) || string.IsNullOrWhiteSpace(c.TaskFamily)
               || string.IsNullOrWhiteSpace(c.Subnet) || string.IsNullOrWhiteSpace(c.SecurityGroup) ? null : c;
    }

    private static AmazonECSClient Client() =>
        new(RegionEndpoint.GetBySystemName(System.Environment.GetEnvironmentVariable("AWS_REGION") ?? DefaultRegion));

    private static object Describe(Amazon.ECS.Model.Task t)
    {
        var cmd = t.Overrides?.ContainerOverrides?.FirstOrDefault()?.Command ?? new List<string>();
        string? Arg(string name) { var i = cmd.IndexOf(name); return i >= 0 && i + 1 < cmd.Count ? cmd[i + 1] : null; }
        var c = t.Containers?.FirstOrDefault();
        var symbols = Arg("--symbols");
        return new
        {
            id = t.TaskArn?.Split('/').Last(),
            status = t.LastStatus,
            resolution = Arg("--resolution"),
            from = Arg("--from"),
            to = Arg("--to"),
            symbols = symbols is null ? "default harvest scope" : symbols,
            startedAt = t.StartedAt == default ? t.CreatedAt : t.StartedAt,
            stoppedAt = t.StoppedAt == default ? (DateTime?)null : t.StoppedAt,
            exitCode = c?.ExitCode,
            stoppedReason = t.StoppedReason,
            // the harvester exits 0 when every symbol is gold, 1 when any is
            // partial/pending: a non-zero exit is "look at the log", not "nothing loaded"
            outcome = t.LastStatus != "STOPPED" ? "running"
                    : c?.ExitCode == 0 ? "complete"
                    : c?.ExitCode is null ? "did not run" : "partial — see the log",
            log = $"/ecs/{t.Group?.Replace("family:", "") ?? "jobs"} stream job/jobs/{t.TaskArn?.Split('/').Last()}",
        };
    }

    private static async Task<List<Amazon.ECS.Model.Task>> Recent(AmazonECSClient ecs, JobsConfig c, CancellationToken ct)
    {
        var arns = new List<string>();
        foreach (var st in new[] { DesiredStatus.RUNNING, DesiredStatus.STOPPED })
        {
            var l = await ecs.ListTasksAsync(new ListTasksRequest
            { Cluster = c.Cluster, StartedBy = StartedBy, DesiredStatus = st, MaxResults = 20 }, ct);
            arns.AddRange(l.TaskArns ?? new List<string>());
        }
        if (arns.Count == 0) return new();
        var d = await ecs.DescribeTasksAsync(new DescribeTasksRequest { Cluster = c.Cluster, Tasks = arns }, ct);
        return (d.Tasks ?? new()).OrderByDescending(t => t.CreatedAt).ToList();
    }

    public static IEndpointRouteBuilder MapDataReloadEndpoints(this IEndpointRouteBuilder app)
    {
        var g = app.MapGroup("/data/reload").WithTags("Data");

        // GET /api/data/reload — recent reloads (running first), and the limits.
        g.MapGet("/", async (IConfiguration cfg, CancellationToken ct) =>
        {
            var c = Config(cfg);
            if (c is null) return Results.Json(new { ok = false, error = "Jobs config (Cluster/TaskFamily/Subnet/SecurityGroup) missing" }, statusCode: 500);
            try
            {
                using var ecs = Client();
                var tasks = await Recent(ecs, c, ct);
                return Results.Ok(new
                {
                    ok = true,
                    limits = new { resolutions = Resolutions, maxSymbols = MaxSymbols, max5mYears = Max5mYears, oneAtATime = true,
                                   maxDaysDuringUsSession = MaxDaysDuringSession },
                    runs = tasks.Select(Describe),
                    stoppedRunsKeptByAws = "about 1 hour",
                });
            }
            catch (AmazonECSException ex)
            {
                return Results.Json(new { ok = false, stage = "list", error = ex.Message,
                    hint = "the API's IAM role needs ecs:ListTasks/DescribeTasks on the jobs cluster" }, statusCode: 502);
            }
        }).WithName("ListDataReloads");

        // POST /api/data/reload  {resolution, from, to, symbols?}
        g.MapPost("/", async (ReloadRequest body, IConfiguration cfg, ILoggerFactory lf, CancellationToken ct) =>
        {
            var log = lf.CreateLogger("DataReload");
            var now = DateTime.UtcNow;
            var (plan, err) = Validate(body, DateOnly.FromDateTime(now), now);
            if (plan is null) return Results.BadRequest(new { ok = false, error = err });
            var c = Config(cfg);
            if (c is null) return Results.Json(new { ok = false, error = "Jobs config missing" }, statusCode: 500);
            try
            {
                using var ecs = Client();
                var running = (await Recent(ecs, c, ct)).Where(t => t.LastStatus != "STOPPED").ToList();
                if (running.Count > 0)
                    return Results.Conflict(new { ok = false, error = "a reload is already running — one at a time",
                        running = running.Select(Describe) });

                var run = await ecs.RunTaskAsync(new RunTaskRequest
                {
                    Cluster = c.Cluster,
                    TaskDefinition = c.TaskFamily,
                    LaunchType = LaunchType.FARGATE,
                    StartedBy = StartedBy,
                    NetworkConfiguration = new NetworkConfiguration
                    {
                        AwsvpcConfiguration = new AwsVpcConfiguration
                        {
                            Subnets = new() { c.Subnet },
                            SecurityGroups = new() { c.SecurityGroup },
                            AssignPublicIp = AssignPublicIp.ENABLED,
                        },
                    },
                    Overrides = new TaskOverride
                    {
                        ContainerOverrides = new() { new ContainerOverride { Name = "jobs", Command = plan.Command.ToList() } },
                    },
                }, ct);
                if (run.Failures is { Count: > 0 })
                {
                    var f = run.Failures[0];
                    log.LogError("Reload refused by ECS: {Reason} {Detail}", f.Reason, f.Detail);
                    return Results.Json(new { ok = false, stage = "start", error = f.Reason, detail = f.Detail }, statusCode: 502);
                }
                var t = run.Tasks[0];
                log.LogInformation("Reload started {Task}: {Res} {From}→{To} {N} symbols",
                    t.TaskArn, plan.Resolution, plan.From, plan.To, plan.Symbols.Length);
                return Results.Ok(new { ok = true, run = Describe(t),
                    note = "Runs on AWS Fargate; IBKR only (gaps are reported, never filled from Yahoo). Check progress with GET /api/data/reload." });
            }
            catch (AmazonECSException ex)
            {
                log.LogError(ex, "Could not start a reload");
                return Results.Json(new { ok = false, stage = "start", error = ex.Message,
                    hint = "the API's IAM role needs ecs:RunTask on the jobs task definition and iam:PassRole on its roles" }, statusCode: 502);
            }
        }).WithName("StartDataReload");

        // POST /api/data/reload/{id}/stop
        g.MapPost("/{id}/stop", async (string id, IConfiguration cfg, CancellationToken ct) =>
        {
            var c = Config(cfg);
            if (c is null) return Results.Json(new { ok = false, error = "Jobs config missing" }, statusCode: 500);
            try
            {
                using var ecs = Client();
                // only a desk reload may be stopped from here, never a scheduled job
                var mine = (await Recent(ecs, c, ct)).FirstOrDefault(t => t.TaskArn.EndsWith("/" + id));
                if (mine is null) return Results.NotFound(new { ok = false, error = "no desk reload with that id" });
                await ecs.StopTaskAsync(new StopTaskRequest { Cluster = c.Cluster, Task = mine.TaskArn, Reason = "stopped from the desk" }, ct);
                return Results.Ok(new { ok = true, stopped = id });
            }
            catch (AmazonECSException ex)
            {
                return Results.Json(new { ok = false, error = ex.Message }, statusCode: 502);
            }
        }).WithName("StopDataReload");

        return app;
    }
}
