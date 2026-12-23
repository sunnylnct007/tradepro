using System;
using TradePro.Api.Providers.IBKR;
using Xunit;

namespace TradePro.Api.Tests;

/// <summary>23 Dec 2026: while IBKR answered 429 the per-name news route was
/// still sent every request, adding to the limit the option reads share.</summary>
public class IBKRNewsHoldTest
{
    [Fact]
    public void A_rate_limit_reply_holds_the_route_and_for_longer_than_a_server_error()
    {
        Assert.Equal(TimeSpan.FromMinutes(10), IBKRClient.NewsHold(1, 503));
        Assert.Equal(TimeSpan.FromMinutes(20), IBKRClient.NewsHold(1, 429));
    }

    [Fact]
    public void A_route_that_keeps_failing_is_asked_less_often_up_to_two_hours()
    {
        Assert.Equal(TimeSpan.FromMinutes(20), IBKRClient.NewsHold(2, 503));
        Assert.Equal(TimeSpan.FromMinutes(80), IBKRClient.NewsHold(4, 503));
        Assert.Equal(TimeSpan.FromHours(2), IBKRClient.NewsHold(5, 503));
        Assert.Equal(TimeSpan.FromHours(2), IBKRClient.NewsHold(500, 429));
        Assert.Equal(TimeSpan.FromMinutes(10), IBKRClient.NewsHold(0, 0));
    }
}
