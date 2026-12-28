using Amazon;
using Amazon.Lambda;
using Amazon.Lambda.Model;

namespace TradePro.Api.Endpoints;

/// <summary>
/// /api/jobs — run a scheduled job ON DEMAND, from the UI, without the Mac.
///
/// Owner, 29 Aug 2026: *"just remember i need UI function t trigger them as I
/// need it"*, alongside moving the scheduled jobs off the laptop — *"macbook
/// was choosen for runnign llm ... all these light scedhued jobs can mive to
/// lambda"*.
///
/// WHY NOT THE EXISTING BUTTON. The desk already has a "Run now" control, but
/// it writes a Firestore document that a MAC-SIDE worker polls. That is the
/// exact dependency the Lambda migration exists to remove: it needs the laptop
/// awake, and it silently does nothing when the laptop is shut or travelling.
/// This path invokes the Lambda directly, so a run works from a phone with the
/// Mac closed.
///
/// SYNCHRONOUS ON PURPOSE. These jobs finish in seconds (the strangle paper run
/// takes ~8s cold), and the useful answer is the job's OWN result — how many
/// candidates, or the reason there were none. Fire-and-forget would return
/// "queued" and leave the operator to guess, which is what the Firestore path
/// already does badly.
///
/// The job name is validated against a fixed allow-list. This endpoint can
/// invoke one specific Lambda with one specific shape of payload and nothing
/// else — it is not a general-purpose AWS console.
/// </summary>
public static class JobsEndpoints
{
    private const string FunctionName = "tradepro-jobs";
    private const string DefaultRegion = "eu-west-2";

    /// <summary>The jobs the UI may trigger. MUST match the JOBS registry in
    /// strategies/lambda_handler.py — an unknown name there returns a readable
    /// error listing what it does know, so a drift shows up as a message rather
    /// than a silent no-op. Kept short deliberately: this is a trigger for the
    /// daily screens, not a remote shell.</summary>
    private static readonly HashSet<string> Allowed = new(StringComparer.OrdinalIgnoreCase)
    {
        "index_strangle_paper",
        "index_strangle_alert",
        "post_earnings_puts",
        "index_strangle_close",
        // The income monitor, so a ledger change (a recorded close) is on the
        // desk at once and not at the next 22:15 UTC run (28 Dec 2026).
        "income_monitor",
        // preearnings_watch removed 14 Nov 2026 with the watch list (owner: "Remove it").
    };

    public static IEndpointRouteBuilder MapJobsEndpoints(this IEndpointRouteBuilder app)
    {
        var g = app.MapGroup("/jobs").WithTags("Jobs");

        // GET /api/jobs — what can be triggered.
        g.MapGet("/", () => Results.Ok(new
        {
            function = FunctionName,
            jobs = Allowed.OrderBy(x => x).ToArray(),
            note = "POST /api/jobs/{job}/run to trigger. Runs in Lambda, not on the Mac.",
        }));

        // POST /api/jobs/{job}/run
        g.MapPost("/{job}/run", async (string job, ILoggerFactory lf, CancellationToken ct) =>
        {
            var log = lf.CreateLogger("JobTrigger");
            if (string.IsNullOrWhiteSpace(job) || !Allowed.Contains(job))
                return Results.BadRequest(new
                {
                    error = $"unknown job '{job}'",
                    known = Allowed.OrderBy(x => x).ToArray(),
                });

            var region = System.Environment.GetEnvironmentVariable("AWS_REGION") ?? DefaultRegion;
            log.LogInformation("UI triggered job {Job} on {Function} ({Region})",
                job, FunctionName, region);
            try
            {
                using var client = new AmazonLambdaClient(RegionEndpoint.GetBySystemName(region));
                var res = await client.InvokeAsync(new InvokeRequest
                {
                    FunctionName = FunctionName,
                    InvocationType = InvocationType.RequestResponse,
                    Payload = System.Text.Json.JsonSerializer.Serialize(new { job }),
                }, ct);

                using var reader = new StreamReader(res.Payload);
                var body = await reader.ReadToEndAsync(ct);

                // FAIL LOUD, and distinguish the two failures that look alike:
                // the invoke not happening at all (permissions, region, wrong
                // function) versus the job running and failing. Reporting both
                // as "failed" is how an IAM problem gets mistaken for a broken
                // screen.
                if (res.FunctionError is not null)
                {
                    log.LogError("Job {Job} raised inside Lambda: {Err} {Body}",
                        job, res.FunctionError, body);
                    return Results.Json(new
                    {
                        ok = false, job, stage = "job",
                        error = res.FunctionError, body,
                    }, statusCode: 502);
                }
                log.LogInformation("Job {Job} returned {Status}", job, res.StatusCode);
                return Results.Json(new
                {
                    ok = true, job, statusCode = res.StatusCode,
                    result = body,
                });
            }
            catch (AmazonLambdaException ex)
            {
                // Permissions/region/function-not-found land here, NOT above.
                log.LogError(ex, "Could not invoke {Function} for job {Job}", FunctionName, job);
                return Results.Json(new
                {
                    ok = false, job, stage = "invoke",
                    error = ex.Message,
                    hint = "the API's IAM role needs lambda:InvokeFunction on "
                         + $"{FunctionName}; check the role, not the job",
                }, statusCode: 502);
            }
        })
        .WithName("RunJobNow");

        // POST /api/jobs/spread-recheck — re-price ONE listed spread at IBKR's
        // live chain and run the list's own rule over it (owner, 7 Dec 2026:
        // "a recheck repricing should be available"). The list is built once a
        // night from stored closing quotes. Read-only: the Lambda reads a chain
        // and returns a verdict; nothing is placed and nothing is published.
        g.MapPost("/spread-recheck", async (SpreadRecheckRequest req, ILoggerFactory lf, CancellationToken ct) =>
        {
            var log = lf.CreateLogger("JobTrigger");
            var bad = req.Problem();
            if (bad is not null) return Results.BadRequest(new { ok = false, error = bad });
            var region = System.Environment.GetEnvironmentVariable("AWS_REGION") ?? DefaultRegion;
            try
            {
                using var client = new AmazonLambdaClient(RegionEndpoint.GetBySystemName(region));
                var res = await client.InvokeAsync(new InvokeRequest
                {
                    FunctionName = FunctionName,
                    InvocationType = InvocationType.RequestResponse,
                    Payload = System.Text.Json.JsonSerializer.Serialize(req.Payload()),
                }, ct);
                using var reader = new StreamReader(res.Payload);
                var body = await reader.ReadToEndAsync(ct);
                if (res.FunctionError is not null)
                {
                    log.LogError("spread_recheck raised inside Lambda: {Err} {Body}", res.FunctionError, body);
                    return Results.Json(new { ok = false, stage = "job", error = res.FunctionError, body }, statusCode: 502);
                }
                // The handler answers {"statusCode": n, "body": "<json>"}; hand the inner answer to the screen.
                using var outer = System.Text.Json.JsonDocument.Parse(body);
                var inner = outer.RootElement.TryGetProperty("body", out var b) && b.ValueKind == System.Text.Json.JsonValueKind.String
                    ? b.GetString() ?? "{}" : body;
                return Results.Content(inner, "application/json");
            }
            catch (AmazonLambdaException ex)
            {
                log.LogError(ex, "Could not invoke {Function} for spread_recheck", FunctionName);
                return Results.Json(new
                {
                    ok = false, stage = "invoke", error = ex.Message,
                    hint = $"the API's IAM role needs lambda:InvokeFunction on {FunctionName}; check the role, not the job",
                }, statusCode: 502);
            }
        })
        .WithName("SpreadRecheck");

        return app;
    }
}

/// <summary>One spread to re-price. Validated here so the Lambda is only ever
/// invoked with a ticker, a side, a date and two strikes — never free text.</summary>
public sealed record SpreadRecheckRequest(string? Symbol, string? Side, string? Expiry, double? ShortStrike, double? LongStrike)
{
    private static readonly System.Text.RegularExpressions.Regex Ticker = new("^[A-Z][A-Z0-9.\\-]{0,9}$");

    public string Sym => (Symbol ?? "").Trim().ToUpperInvariant();
    public string Right => (Side ?? "").Trim().ToUpperInvariant() is { Length: > 0 } s ? s[..1] : "";

    /// <summary>null when the request is usable; otherwise what is wrong with it.</summary>
    public string? Problem()
    {
        if (!Ticker.IsMatch(Sym)) return $"symbol '{Symbol}' is not a ticker";
        if (Right is not ("P" or "C")) return "side must be P or C";
        if (!DateOnly.TryParseExact(Expiry, "yyyy-MM-dd", out _)) return "expiry must be YYYY-MM-DD";
        if (ShortStrike is not > 0 || LongStrike is not > 0) return "both strikes must be positive numbers";
        if (ShortStrike == LongStrike) return "the two strikes must differ";
        if ((Right == "P") != (LongStrike < ShortStrike))
            return "a put spread's long strike is below its short strike; a call spread's is above";
        return null;
    }

    public object Payload() => new
    {
        job = "spread_recheck", symbol = Sym, side = Right, expiry = Expiry,
        short_strike = ShortStrike, long_strike = LongStrike,
    };
}
