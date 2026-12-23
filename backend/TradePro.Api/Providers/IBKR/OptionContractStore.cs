using System.Globalization;
using Dapper;
using Npgsql;

namespace TradePro.Api.Providers.IBKR;

/// <summary>
/// The option contracts IBKR has resolved, held in Postgres (migration 089).
///
/// LIVE_QUOTES_FAST_READ_V1, Part A (23 Dec 2026). A chain read asks IBKR one
/// secdef/info per strike before it reads any price, up to about 160 for a
/// name. The answers were held only in memory, so every deploy emptied them
/// and the first live run after one earned "Too Many Requests" on 36 of 45
/// names. The chain route now reads this store first and writes every answer
/// to it. The nightly capture asks IBKR afresh, so the store is confirmed
/// each night and a contract that IBKR stops listing ages out.
///
/// Order placement does not read this store: it resolves through
/// <see cref="IBKRClient.ResolveOptionConidAsync"/> as before.
///
/// Every database fault is a miss, never an error: the caller asks IBKR.
/// </summary>
public sealed class OptionContractStore
{
    /// <summary>A stored answer older than this is not used. Four days covers a
    /// weekend plus one night whose capture failed.</summary>
    public const int DefaultMaxAgeDays = 4;

    private readonly NpgsqlDataSource? _db;
    private readonly ILogger<OptionContractStore> _log;
    private readonly int _maxAgeDays;

    public OptionContractStore(NpgsqlDataSource? db, ILogger<OptionContractStore> log, IConfiguration? config = null)
    {
        _db = db;
        _log = log;
        _maxAgeDays = config?.GetValue<int?>("OptionContracts:MaxAgeDays") is > 0 and var d ? d : DefaultMaxAgeDays;
    }

    /// <summary>What is held for one name and one IBKR month ("JAN27").</summary>
    public sealed class Month
    {
        public static readonly Month Empty = new();
        private readonly Dictionary<(decimal, string), List<IBKROptionContract>> _listed = new();
        private readonly Dictionary<(decimal, string), string> _unlisted = new();

        public int Contracts => _listed.Values.Sum(v => v.Count);

        internal void Add(decimal strike, string right, IBKROptionContract c)
        {
            if (!_listed.TryGetValue((strike, right), out var l)) _listed[(strike, right)] = l = new();
            l.Add(c);
        }

        internal void AddUnlisted(decimal strike, string right, string error) => _unlisted[(strike, right)] = error;

        /// <summary>The stored answer for one strike and right, or null when nothing
        /// usable is held. A listed contract wins over a stored "not listed".</summary>
        public IBKROptionContractsResult? Find(decimal strike, string right)
        {
            if (_listed.TryGetValue((strike, right), out var l) && l.Count > 0)
                return new IBKROptionContractsResult(l, null, 200);
            if (_unlisted.TryGetValue((strike, right), out var err))
                return new IBKROptionContractsResult(Array.Empty<IBKROptionContract>(), err, 200);
            return null;
        }
    }

    /// <summary>First and last day of an IBKR "MMMyy" month, or null if it does not parse.</summary>
    public static (DateOnly First, DateOnly Last)? MonthRange(string? month)
    {
        if (string.IsNullOrWhiteSpace(month)
            || !DateOnly.TryParseExact(month.Trim(), "MMMyy", CultureInfo.InvariantCulture, DateTimeStyles.None, out var d))
            return null;
        var first = new DateOnly(d.Year, d.Month, 1);
        return (first, first.AddMonths(1).AddDays(-1));
    }

    /// <summary>"20270115" → the date, or null.</summary>
    public static DateOnly? Expiry(string? maturity) =>
        maturity is not null && DateOnly.TryParseExact(maturity.Replace("-", ""), "yyyyMMdd",
            CultureInfo.InvariantCulture, DateTimeStyles.None, out var d) ? d : null;

    /// <summary>One row per symbol, expiry, strike, right and trading class: the
    /// first IBKR returned. Rows without an expiry date cannot be keyed and are left out.</summary>
    public static IReadOnlyList<(DateOnly Expiry, IBKROptionContract Contract)> Storable(
        IEnumerable<IBKROptionContract> contracts)
    {
        var seen = new HashSet<(DateOnly, decimal, string)>();
        var keep = new List<(DateOnly, IBKROptionContract)>();
        foreach (var c in contracts)
        {
            if (Expiry(c.MaturityDate) is not { } e) continue;
            if (seen.Add((e, c.Strike, (c.TradingClass ?? string.Empty).ToUpperInvariant())))
                keep.Add((e, c));
        }
        return keep;
    }

    /// <param name="maxAgeHours">Use only answers at most this old. The nightly
    /// resolve pass passes a number under a day, so anything not confirmed that
    /// night is asked of IBKR again. Null is the store's own limit.</param>
    public async Task<Month> LoadAsync(string symbol, string month, CancellationToken ct = default, int? maxAgeHours = null)
    {
        var hours = maxAgeHours is > 0 ? Math.Min(maxAgeHours.Value, _maxAgeDays * 24) : _maxAgeDays * 24;
        if (_db is null || MonthRange(month) is not { } range) return Month.Empty;
        try
        {
            await using var conn = await _db.OpenConnectionAsync(ct);
            var held = new Month();
            var rows = await conn.QueryAsync(@"
                SELECT expiry, strike, ""right"" AS right, trading_class, conid, multiplier
                FROM option_contract
                WHERE symbol = @symbol AND expiry BETWEEN @first AND @last
                  AND resolved_at_utc >= NOW() - make_interval(hours => @age)
                ORDER BY expiry, strike;",
                new { symbol, first = range.First.ToDateTime(TimeOnly.MinValue),
                      last = range.Last.ToDateTime(TimeOnly.MinValue), age = hours });
            foreach (var r in rows)
            {
                var cls = (string)r.trading_class;
                held.Add((decimal)r.strike, (string)r.right, new IBKROptionContract(
                    (long)r.conid, (decimal)r.strike, ((DateTime)r.expiry).ToString("yyyyMMdd"),
                    cls.Length == 0 ? null : cls, (decimal?)r.multiplier));
            }
            var misses = await conn.QueryAsync(@"
                SELECT strike, ""right"" AS right, error FROM option_contract_unlisted
                WHERE symbol = @symbol AND month = @month
                  AND checked_at_utc >= NOW() - make_interval(hours => @age);",
                new { symbol, month = month.Trim().ToUpperInvariant(), age = hours });
            foreach (var r in misses)
                held.AddUnlisted((decimal)r.strike, (string)r.right, (string)r.error);
            return held;
        }
        catch (Exception ex) when (ex is not OperationCanceledException)
        {
            _log.LogWarning(ex, "option contract store not read for {Sym} {Month}: IBKR is asked instead", symbol, month);
            return Month.Empty;
        }
    }

    /// <summary>Store what IBKR answered for one strike and right of a month.</summary>
    public async Task SaveAsync(string symbol, long underlyingConId, string month, decimal strike, string right,
        IReadOnlyList<IBKROptionContract> contracts, CancellationToken ct = default)
    {
        if (_db is null) return;
        var rows = Storable(contracts);
        if (rows.Count == 0) return;
        try
        {
            await using var conn = await _db.OpenConnectionAsync(ct);
            foreach (var (expiry, c) in rows)
                await conn.ExecuteAsync(@"
                    INSERT INTO option_contract
                        (symbol, expiry, strike, ""right"", trading_class, conid, multiplier, underlying_conid, month)
                    VALUES (@symbol, @expiry, @strike, @right, @cls, @conid, @multiplier, @underlying, @month)
                    ON CONFLICT (symbol, expiry, strike, ""right"", trading_class) DO UPDATE SET
                        conid = EXCLUDED.conid,
                        multiplier = COALESCE(EXCLUDED.multiplier, option_contract.multiplier),
                        underlying_conid = EXCLUDED.underlying_conid, month = EXCLUDED.month,
                        resolved_at_utc = NOW(), last_seen_at_utc = NOW();",
                    new { symbol, expiry = expiry.ToDateTime(TimeOnly.MinValue), strike = c.Strike, right,
                          cls = (c.TradingClass ?? string.Empty).ToUpperInvariant(), conid = c.ConId,
                          multiplier = c.Multiplier, underlying = underlyingConId,
                          month = month.Trim().ToUpperInvariant() });
            await conn.ExecuteAsync(@"
                DELETE FROM option_contract_unlisted
                WHERE symbol = @symbol AND month = @month AND strike = @strike AND ""right"" = @right;",
                new { symbol, month = month.Trim().ToUpperInvariant(), strike, right });
        }
        catch (Exception ex) when (ex is not OperationCanceledException)
        {
            _log.LogWarning(ex, "option contracts not stored for {Sym} {Month} {Strike}{Right}", symbol, month, strike, right);
        }
    }

    /// <summary>Store that IBKR lists no contract at this strike in this month.</summary>
    public async Task SaveUnlistedAsync(string symbol, string month, decimal strike, string right, string error,
        CancellationToken ct = default)
    {
        if (_db is null) return;
        try
        {
            await using var conn = await _db.OpenConnectionAsync(ct);
            await conn.ExecuteAsync(@"
                INSERT INTO option_contract_unlisted (symbol, month, strike, ""right"", error)
                VALUES (@symbol, @month, @strike, @right, @error)
                ON CONFLICT (symbol, month, strike, ""right"") DO UPDATE SET
                    error = EXCLUDED.error, checked_at_utc = NOW();",
                new { symbol, month = month.Trim().ToUpperInvariant(), strike, right,
                      error = error.Length > 300 ? error[..300] : error });
        }
        catch (Exception ex) when (ex is not OperationCanceledException)
        {
            _log.LogWarning(ex, "unlisted strike not stored for {Sym} {Month} {Strike}{Right}", symbol, month, strike, right);
        }
    }

    /// <summary>Mark stored contracts as used by a read just now.</summary>
    public async Task TouchAsync(IReadOnlyCollection<long> conids, CancellationToken ct = default)
    {
        if (_db is null || conids.Count == 0) return;
        try
        {
            await using var conn = await _db.OpenConnectionAsync(ct);
            await conn.ExecuteAsync(
                "UPDATE option_contract SET last_seen_at_utc = NOW() WHERE conid = ANY(@ids);",
                new { ids = conids.ToArray() });
        }
        catch (Exception ex) when (ex is not OperationCanceledException)
        {
            _log.LogDebug(ex, "last_seen_at not updated");
        }
    }
}
