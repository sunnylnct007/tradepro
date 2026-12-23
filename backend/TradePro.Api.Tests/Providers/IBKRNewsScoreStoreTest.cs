using System.Text.Json;
using TradePro.Api.Providers.IBKR;
using Xunit;

namespace TradePro.Api.Tests.Providers;

public class IBKRNewsScoreStoreTest
{
    private static JsonElement J(string s) => JsonDocument.Parse(s).RootElement;

    [Fact]
    public void A_good_push_parses()
    {
        var (problem, scores) = IBKRNewsScoreStore.ParsePush(J(
            """{"scores":[{"symbol":"abc","id":"DJ-N$1","about":"subject","direction":"negative","sentiment":-0.6,"material":true,"themes":["export curbs","china"],"model":"gemma3:12b","prompt":"v2"}]}"""));
        Assert.Null(problem);
        var s = Assert.Single(scores);
        Assert.Equal("ABC", s.Symbol); Assert.Equal(-0.6, s.Sentiment); Assert.True(s.Material);
        Assert.Equal("export curbs,china", s.Themes); Assert.Equal("gemma3:12b", s.Model);
    }

    [Theory]
    [InlineData("""{"scores":"x"}""", "list")]
    [InlineData("""{"scores":[{"symbol":"A","id":"1","model":"m"}]}""", "prompt")]
    [InlineData("""{"scores":[{"symbol":"A","id":"1","model":"m","prompt":"v2","sentiment":1.4}]}""", "outside")]
    public void A_bad_push_is_refused_whole(string body, string says)
    {
        var (problem, scores) = IBKRNewsScoreStore.ParsePush(J(body));
        Assert.Contains(says, problem); Assert.Empty(scores);
    }

    [Fact]
    public void A_score_with_no_number_is_kept_as_unscored()
    {
        var (problem, scores) = IBKRNewsScoreStore.ParsePush(J("""{"scores":[{"symbol":"A","id":"1","model":"m","prompt":"v2","about":"other"}]}"""));
        Assert.Null(problem); Assert.Null(Assert.Single(scores).Sentiment); Assert.Null(scores[0].Material);
    }

    [Fact]
    public void The_use_line_says_information_only() => Assert.StartsWith("information only", IBKRNewsScoreStore.Use);
}
