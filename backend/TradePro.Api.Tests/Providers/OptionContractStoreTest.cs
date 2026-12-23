using TradePro.Api.Providers.IBKR;
using Xunit;

namespace TradePro.Api.Tests.Providers;

/// <summary>
/// LIVE_QUOTES_FAST_READ_V1 Part A. The chain route reads resolved contract
/// IDs from Postgres before it asks IBKR. These are the parts of that which
/// need no database: which rows are kept, which month they belong to, and
/// what a stored answer looks like to the route.
/// </summary>
public class OptionContractStoreTest
{
    [Fact]
    public void A_month_label_gives_its_first_and_last_day()
    {
        Assert.Equal((new DateOnly(2027, 1, 1), new DateOnly(2027, 1, 31)), OptionContractStore.MonthRange("JAN27"));
        Assert.Equal((new DateOnly(2028, 2, 1), new DateOnly(2028, 2, 29)), OptionContractStore.MonthRange("feb28"));
        Assert.Null(OptionContractStore.MonthRange("2027-01"));
        Assert.Null(OptionContractStore.MonthRange(null));
    }

    [Fact]
    public void Only_the_first_contract_for_a_key_is_kept_and_a_row_without_a_date_is_left_out()
    {
        var kept = OptionContractStore.Storable(new[]
        {
            new IBKROptionContract(11, 100m, "20270115", "ABC"),
            new IBKROptionContract(12, 100m, "20270115", "ABC"),     // a second listing of the same contract
            new IBKROptionContract(13, 100m, "20270122", "ABC"),     // a weekly in the same month
            new IBKROptionContract(14, 100m, "20270115", "ABCW"),    // another trading class
            new IBKROptionContract(15, 100m, null, "ABC"),           // no expiry: cannot be keyed
        });
        Assert.Equal(new long[] { 11, 13, 14 }, kept.Select(k => k.Contract.ConId));
        Assert.Equal(new DateOnly(2027, 1, 22), kept[1].Expiry);
    }

    [Fact]
    public void A_stored_contract_is_served_and_wins_over_a_stored_not_listed()
    {
        var held = new OptionContractStore.Month();
        held.AddUnlisted(100m, "P", "IBKR returned NO contract");
        held.AddUnlisted(105m, "P", "IBKR returned NO contract");
        held.Add(100m, "P", new IBKROptionContract(11, 100m, "20270115", "ABC", 100m));

        var listed = held.Find(100m, "P");
        Assert.NotNull(listed);
        Assert.Null(listed!.Error);
        Assert.Equal(11, listed.Contracts.Single().ConId);
        Assert.Equal(100m, listed.Contracts.Single().Multiplier);

        var unlisted = held.Find(105m, "P");
        Assert.NotNull(unlisted);
        Assert.Empty(unlisted!.Contracts);
        Assert.Equal("IBKR returned NO contract", unlisted.Error);

        Assert.Null(held.Find(100m, "C"));       // the other right is not held: IBKR is asked
        Assert.Null(held.Find(110m, "P"));
        Assert.Equal(1, held.Contracts);
    }

    [Fact]
    public void Without_a_database_every_read_is_a_miss_and_nothing_throws()
    {
        var store = new OptionContractStore(null, Microsoft.Extensions.Logging.Abstractions.NullLogger<OptionContractStore>.Instance);
        var held = store.LoadAsync("ABC", "JAN27").GetAwaiter().GetResult();
        Assert.Null(held.Find(100m, "P"));
        store.SaveAsync("ABC", 1, "JAN27", 100m, "P", new[] { new IBKROptionContract(11, 100m, "20270115") }).GetAwaiter().GetResult();
        store.SaveUnlistedAsync("ABC", "JAN27", 100m, "P", "x").GetAwaiter().GetResult();
    }

    [Fact]
    public void The_reply_carries_the_contract_size_when_IBKR_states_it()
    {
        var parsed = IBKRResponseParser.ParseOptionContracts(
            "[{\"conid\":11,\"strike\":100,\"maturityDate\":\"20270115\",\"tradingClass\":\"ABC\",\"multiplier\":\"100\"},"
            + "{\"conid\":12,\"strike\":105,\"maturityDate\":\"20270115\"}]");
        Assert.Equal(100m, parsed[0].Multiplier);
        Assert.Null(parsed[1].Multiplier);
    }
}
