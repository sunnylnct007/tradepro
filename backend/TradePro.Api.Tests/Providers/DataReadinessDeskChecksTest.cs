using TradePro.Api.Endpoints;
using Xunit;

namespace TradePro.Api.Tests.Providers;

/// <summary>24 Dec 2026: readiness said ALL DATA CURRENT while 36 of 62 desk names could not be rated.</summary>
public class DataReadinessDeskChecksTest
{
    private const string Art = """
        {"headline":"NOT READY: Names rated: 36 of 62","checks":[
          {"key":"names_rated","label":"Names rated","status":"red","reason":"36 of 62 desk names could not be rated","names":["AAA","BBB"]},
          {"key":"live_scan_priced","label":"Live scan priced","status":"red","reason":"no live prices","names":[]},
          {"key":"positions_match","label":"Positions match","status":"not built","reason":"waits","names":[]},
          {"key":"levels_checked","label":"Levels checked","status":"ok","reason":"none reached","names":[]}]}
        """;

    [Fact]
    public void A_red_desk_check_is_the_headline_with_its_reason()
    {
        var (checks, _) = DataReadinessEndpoints.ParseDeskChecks(Art);
        Assert.Equal(4, checks.Count);
        Assert.Equal(new[] { "AAA", "BBB" }, checks[0].Names);
        var v = DataReadinessEndpoints.DeskVerdict("ALL DATA CURRENT", checks, null);
        Assert.StartsWith("NOT READY — Names rated: 36 of 62", v);
        Assert.Contains("Live scan priced: no live prices", v);
    }

    [Fact]
    public void With_no_red_check_the_dataset_headline_stands_and_not_built_is_not_red()
    {
        var (checks, _) = DataReadinessEndpoints.ParseDeskChecks(Art.Replace("\"red\"", "\"ok\""));
        Assert.Equal("ALL DATA CURRENT", DataReadinessEndpoints.DeskVerdict("ALL DATA CURRENT", checks, null));
        Assert.Equal("ALL DATA CURRENT", DataReadinessEndpoints.DeskVerdict("ALL DATA CURRENT", DataReadinessEndpoints.ParseDeskChecks(null).checks, null));
    }

    [Fact]
    public void A_check_that_could_not_look_is_not_verified()
    {
        var (checks, _) = DataReadinessEndpoints.ParseDeskChecks(Art.Replace("\"red\"", "\"unknown\""));
        Assert.StartsWith("NOT VERIFIED — ", DataReadinessEndpoints.DeskVerdict("ALL DATA CURRENT", checks, null));
    }
}
