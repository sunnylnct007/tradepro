using TradePro.Api.Providers.IBKR;
using Xunit;

namespace TradePro.Api.Tests.Providers;

/// <summary>The ledger by currency (four-asset core, 20 Dec 2026): the lane must
/// know the base currency and the pounds held before it buys a London line.</summary>
public class LedgerRowsParseTest
{
    private const string Ledger = """
    {
      "USD": {"currency": "USD", "cashbalance": 1000.5, "settledcash": 1000.5, "netliquidationvalue": 1500.0, "stockmarketvalue": 499.5, "exchangerate": 1},
      "GBP": {"currency": "GBP", "cashbalance": -250.0, "settledcash": -250.0, "netliquidationvalue": 750.0, "stockmarketvalue": 1000.0, "exchangerate": 1.27},
      "BASE": {"currency": "USD", "cashbalance": 683.0, "netliquidationvalue": 2452.5, "exchangerate": 1}
    }
    """;

    [Fact]
    public void Every_currency_is_a_row_and_BASE_names_the_base_currency()
    {
        var rows = IBKRResponseParser.ParseLedgerRows(Ledger);
        Assert.Equal(3, rows.Count);
        var gbp = rows.Single(r => r.Key == "GBP");
        Assert.Equal(-250.0m, gbp.Cash);
        Assert.Equal(1.27m, gbp.ExchangeRate);
        Assert.Equal("USD", rows.Single(r => r.Key == "BASE").Currency);
    }

    [Fact]
    public void A_body_that_is_not_an_object_gives_no_rows()
    {
        Assert.Empty(IBKRResponseParser.ParseLedgerRows("[]"));
    }
}
