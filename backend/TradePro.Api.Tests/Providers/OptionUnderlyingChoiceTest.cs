using TradePro.Api.Providers.IBKR;
using Xunit;

namespace TradePro.Api.Tests.Providers;

/// <summary>
/// Picking the OPTIONS underlying out of a symbol search.
///
/// 10 Sep 2026: GOLD had failed to place on every session since it was added,
/// always reported as "GLD has no listed option chain". GLD is one of the most
/// liquid ETF option chains there is. We had resolved the wrong instrument:
/// secdef/search returns Hong Kong "Gold Futures" (an IND, no options) under
/// the same ticker, and the parser took the first row it saw.
/// </summary>
public class OptionUnderlyingChoiceTest
{
    // Shaped like the real secdef/search reply, wrong row first.
    private const string GldSearch = """
    [
      {"conid":54927692,"symbol":"GLD","description":"Gold Futures",
       "sections":[{"secType":"IND"}]},
      {"conid":51529211,"symbol":"GLD","description":"SPDR GOLD SHARES",
       "sections":[{"secType":"STK"},{"secType":"OPT","months":"SEP26;OCT26;NOV26"}]}
    ]
    """;

    [Fact]
    public void TheUnderlyingIsTheOneThatActuallyHasOptions()
    {
        var (conId, months) = IBKRResponseParser.ParseOptionMonths(GldSearch);
        Assert.Equal(51529211L, conId);
        Assert.Contains("SEP26", months);
    }

    [Fact]
    public void AFirstRowWithNoOptionsIsNotChosen()
    {
        var (conId, _) = IBKRResponseParser.ParseOptionMonths(GldSearch);
        Assert.NotEqual(54927692L, conId);
    }

    // 5 Dec 2026: "STX" — the Euro STOXX 50 index on EUREX has options and is
    // listed first; Seagate on NASDAQ is the one meant.
    private const string StxSearch = """
    [
      {"conid":4221510,"symbol":"STX","description":"EUREX","companyName":"STOXX50",
       "sections":[{"secType":"IND"},{"secType":"OPT","months":"DEC26;JAN27"}]},
      {"conid":491932113,"symbol":"STX","description":"NASDAQ","companyName":"SEAGATE TECHNOLOGY HOLDINGS",
       "sections":[{"secType":"STK"},{"secType":"OPT","months":"DEC26;JAN27;MAR27"}]}
    ]
    """;

    [Fact]
    public void AUsListingWithOptionsBeatsAForeignOneRankedFirst()
    {
        var (conId, months) = IBKRResponseParser.ParseOptionMonths(StxSearch);
        Assert.Equal(491932113L, conId);
        Assert.Contains("MAR27", months);
    }

    [Fact]
    public void AForeignUnderlyingIsStillChosenWhenNoUsListingHasOptions()
    {
        const string onlyForeign = """
        [
          {"conid":4221510,"symbol":"ESTX50","description":"EUREX",
           "sections":[{"secType":"IND"},{"secType":"OPT","months":"DEC26"}]},
          {"conid":999,"symbol":"ESTX50","description":"NYSE","sections":[{"secType":"STK"}]}
        ]
        """;
        var (conId, _) = IBKRResponseParser.ParseOptionMonths(onlyForeign);
        Assert.Equal(4221510L, conId);
    }

    [Fact]
    public void WhenNothingHasOptionsTheErrorStillNamesAContract()
    {
        // An error naming no instrument is what made this take five sessions
        // to find: "has no listed option chain" was true of the contract we
        // looked at, and said nothing about which one that was.
        const string noneHaveOptions = """
        [{"conid":54927692,"symbol":"GLD","sections":[{"secType":"IND"}]}]
        """;
        var (conId, months) = IBKRResponseParser.ParseOptionMonths(noneHaveOptions);
        Assert.Equal(54927692L, conId);
        Assert.Empty(months);
    }
}
