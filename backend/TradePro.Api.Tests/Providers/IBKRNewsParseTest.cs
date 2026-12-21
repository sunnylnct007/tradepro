using TradePro.Api.Providers.IBKR;
using Xunit;

namespace TradePro.Api.Tests.Providers;

/// <summary>NEWS_IBKR_V1: the item shape is the one iserver/news/portfolio
/// served on 19 Dec 2026; a failed read is ok=false with a reason.</summary>
public class IBKRNewsParseTest
{
    private const string Portfolio = """
        {"news":[
          {"id":"BZ$1","headline":"XYZ - BZ Widget maker &amp; rival agree terms","source":"BZ","tickers":null,"sentiment":0.0,
           "receiptTime":"20261219-20:30:09","receiptTime_r":1797712209000,"displayTime":"20261219-20:30:09","displayTime_r":1797712209000,"provider":"Benzinga","attributes":0},
          {"id":"REUTERS$2","headline":"XYZ - REUTERS WIDGET CO: STATEMENT ON SUPPLY","source":"REUTERS","displayTime_r":1797715202000,"provider":"Reuters News"}
        ]}
        """;

    [Fact]
    public void ThePortfolioShape_GivesIdSourceTimeAndACleanHeadline()
    {
        var r = IBKRNews.Outcome(200, Portfolio);
        Assert.True(r.Ok);
        Assert.Null(r.Reason);
        Assert.Equal(2, r.Items.Count);
        var newest = r.Items[0];
        Assert.Equal("REUTERS$2", newest.Id);                       // newest first
        Assert.Equal("WIDGET CO: STATEMENT ON SUPPLY", newest.Headline);
        Assert.Equal("XYZ", newest.Symbol);
        var bz = r.Items[1];
        Assert.Equal("Widget maker & rival agree terms", bz.Headline);
        Assert.Equal("BZ", bz.SourceCode);
        Assert.Equal("Benzinga", bz.Provider);
        // IBKR stamped 20:30:09 on its Central European clock: 19:30:09 UTC.
        Assert.Equal(new DateTimeOffset(2026, 12, 19, 19, 30, 9, TimeSpan.Zero), bz.PublishedAt);
    }

    [Fact]
    public void ARootArray_IsReadTheSameWay()
    {
        var r = IBKRNews.Outcome(200, """[{"id":"a","headline":"Plain headline","source":"DJ-N","time":"20261221-15:00:00"}]""");
        Assert.True(r.Ok);
        Assert.Equal("Plain headline", r.Items[0].Headline);
        Assert.Null(r.Items[0].Symbol);
        Assert.Equal(15, r.Items[0].PublishedAt!.Value.Hour);      // a plain "time" field is left as sent
    }

    [Fact]
    public void IbkrNewsStamps_AreCentralEuropeanTime_NotUtc()
    {
        // Measured 21 Dec 2026, 11:07 UTC: the newest headline was stamped
        // 12:02:12 (epoch 1797854532000). As UTC it would be in the future.
        var r = IBKRNews.Outcome(200, """{"news":[{"id":"a","headline":"H","source":"S","displayTime":"20261221-12:02:12","displayTime_r":1797854532000}]}""");
        Assert.Equal(new DateTimeOffset(2026, 12, 21, 11, 2, 12, TimeSpan.Zero), r.Items[0].PublishedAt);
        var summer = IBKRNews.FromIbkrNewsClock(new DateTimeOffset(2026, 7, 1, 12, 0, 0, TimeSpan.Zero));
        Assert.Equal(10, summer!.Value.Hour);
    }

    [Theory]
    [InlineData(503, """{"error":"Service Unavailable","statusCode":503}""", "HTTP 503 (Service Unavailable)")]
    [InlineData(503, """{"error":"server id not found","statusCode":503}""", "server id not found")]
    [InlineData(404, "<html><body><h1>Resource not found</h1></body></html>", "HTTP 404")]
    [InlineData(0, null, "not reached")]
    public void AFailedRead_IsNotOk_AndSaysWhy(int status, string? body, string expect)
    {
        var r = IBKRNews.Outcome(status, body);
        Assert.False(r.Ok);
        Assert.Empty(r.Items);
        Assert.Contains(expect, r.Reason);
    }

    [Theory]
    [InlineData("""{"something":"else"}""")]
    [InlineData("""{"news":[{"id":"x","body":"no headline here"}]}""")]
    [InlineData("not json")]
    public void A200WithAShapeWeDoNotKnow_IsAFailure_NotAQuietDay(string body)
    {
        var r = IBKRNews.Outcome(200, body);
        Assert.False(r.Ok);
        Assert.StartsWith("IBKR answered 200 but", r.Reason);
    }

    [Fact]
    public void AnEmptyList_IsAQuietName_NotAFailure()
    {
        var r = IBKRNews.Outcome(200, """{"news":[]}""");
        Assert.True(r.Ok);
        Assert.Empty(r.Items);
    }

    [Fact]
    public void AHeadlineWithoutTheSourcePrefix_IsLeftWhole()
    {
        Assert.Equal(("Fed - what next for rates", null), IBKRNews.CleanHeadline("Fed - what next for rates", "DJ-N"));
    }

    [Fact]
    public void TheBriefingColumn_ComesBackAsText()
    {
        var b = IBKRNews.ParseBriefing(200, """
            {"provider":"Briefing.com General Market Columns","source":"BRFG","title":"Broad advance",
             "content":"<html><body><div class=\"x\"><p>[BRIEFING.COM] Stocks rose.</p><p>Bonds &amp; oil fell.</p></div></body></html>"}
            """);
        Assert.True(b.Ok);
        Assert.Equal("Broad advance", b.Title);
        Assert.Equal("BRFG", b.SourceCode);
        Assert.Equal("[BRIEFING.COM] Stocks rose.\nBonds & oil fell.", b.Text);
    }

    [Fact]
    public void ABriefing503_IsNotOk()
    {
        var b = IBKRNews.ParseBriefing(503, """{"error":"Service Unavailable","statusCode":503}""");
        Assert.False(b.Ok);
        Assert.Contains("503", b.Reason);
        Assert.Null(b.Text);
    }
}
