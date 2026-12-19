using System.Collections.Generic;
using System.Linq;
using TradePro.Api.Endpoints;
using Xunit;

namespace TradePro.Api.Tests.Endpoints;

/// <summary>
/// A partial fetch must never grade a whole dataset.
///
/// 30 Aug 2026: bars_1d reported "all 1 symbols covered" and usable:true while
/// the nightly harvest had in fact run 244 symbols, 244 GOLD, zero missing. The
/// swing refresh had done a single-symbol cache-miss fetch, and that wrote the
/// newest run_log row. Coverage is missing/(covered+missing), so 1-of-1 scores
/// 0% missing and grades as perfectly healthy.
///
/// It went three runs without an alarm because fail-open is the silent
/// direction — the same shape as the five monitors found green while broken on
/// 17-18 Aug. This is the dataset feeding every regime, Ichimoku, HV and
/// backtest figure in the system.
/// </summary>
public class DataReadinessGradingTests
{
    [Fact]
    public void SingleSymbolFetch_DoesNotGradeTheLane()
    {
        // newest first: a 1-symbol fetch, then the real 244-symbol harvest
        var (index, ignored) = DataReadinessEndpoints.PickGradedRun(
            new[] { 1, 244, 244, 243 });
        Assert.Equal(1, index);      // graded on the harvest, not the fetch
        Assert.Equal(1, ignored);
    }

    [Fact]
    public void SeveralPartialsInARow_AreAllSkipped()
    {
        var (index, ignored) = DataReadinessEndpoints.PickGradedRun(
            new[] { 1, 2, 1, 244, 244 });
        Assert.Equal(3, index);
        Assert.Equal(3, ignored);
    }

    [Fact]
    public void AHealthyLane_GradesOnItsNewestRun()
    {
        var (index, ignored) = DataReadinessEndpoints.PickGradedRun(
            new[] { 244, 244, 243 });
        Assert.Equal(0, index);
        Assert.Equal(0, ignored);
    }

    [Fact]
    public void AHarvestMissingAFewNames_StillGrades()
    {
        // The floor is deliberately generous — this must NOT be treated as a
        // partial fetch just because a handful of delisted names dropped out.
        var (index, _) = DataReadinessEndpoints.PickGradedRun(
            new[] { 230, 244 });
        Assert.Equal(0, index);
    }

    [Fact]
    public void ALaneThatOnlyEverReportsOneSymbol_HasNoNormalToCompareAgainst()
    {
        // Do not invent a baseline; the caller falls back to existing behaviour.
        var (index, ignored) = DataReadinessEndpoints.PickGradedRun(new[] { 1, 1, 1 });
        Assert.Equal(-1, index);
        Assert.Equal(0, ignored);
    }

    [Fact]
    public void ALaneWhoseUniverseLEGITIMATELYSHRANK_IsNotReportedBroken()
    {
        // REGRESSION, caught against the live deployment minutes after shipping
        // the first version of this fix. bars_5m's history still contains runs
        // of 955 symbols from a universe-resolution bug that was deliberately
        // fixed down to 244. With the baseline taken as the all-time MAX, half
        // of 955 is 478, so every correct 244-symbol run scored as a partial
        // fetch, all were discarded, and a healthy lane reported "has not run
        // for 98h".
        //
        // Newest first: current correct runs, then ad-hoc fetches, then the old
        // oversized ones.
        var history = new List<int>();
        history.AddRange(Enumerable.Repeat(244, 15));   // the lane as it is now
        history.AddRange(Enumerable.Repeat(1, 39));     // incidental fetches
        history.AddRange(Enumerable.Repeat(955, 6));    // the old buggy size
        var (index, ignored) = DataReadinessEndpoints.PickGradedRun(history);
        Assert.Equal(0, index);      // grade on today's real run
        Assert.Equal(0, ignored);
    }

    [Fact]
    public void SmallFetchesDoNotDragTheBaselineDown_HoweverManyThereAre()
    {
        // The other direction: the percentile must still sit above a crowd of
        // single-symbol fetches, or they start grading the lane again.
        var history = new List<int> { 1, 1, 1, 1, 1, 1, 244, 244, 244, 244,
                                      244, 244, 244, 244, 244, 244 };
        var (index, ignored) = DataReadinessEndpoints.PickGradedRun(history);
        Assert.Equal(6, index);
        Assert.Equal(6, ignored);
    }

    [Fact]
    public void ALaneRescopedDown_IsGradedOnItsNewSizeAfterThreeRuns()
    {
        // 14 Nov 2026: daily harvest cut from 969 to 180 symbols. With 56 old
        // 969-symbol runs still in the window, the percentile kept 969 as
        // "typical" and reported a lane that ran every night as 109h stale.
        var history = new List<int> { 180, 180, 180, 180 };
        history.AddRange(Enumerable.Repeat(969, 56));
        var (index, ignored) = DataReadinessEndpoints.PickGradedRun(history);
        Assert.Equal(0, index);
        Assert.Equal(0, ignored);
    }

    [Fact]
    public void ALaneResizedSeveralTimesInAWeek_IsStillTheLane()
    {
        // The real 14 Nov history, newest first: 180, 106, 106, 84, then 969s.
        var history = new List<int> { 180, 106, 106, 84 };
        history.AddRange(Enumerable.Repeat(969, 56));
        Assert.Equal((0, 0), DataReadinessEndpoints.PickGradedRun(history));
    }

    [Fact]
    public void TinyFetchesAheadOfTheLane_AreStillSkipped()
    {
        var history = new List<int> { 1, 2 };
        history.AddRange(Enumerable.Repeat(969, 58));
        var (index, ignored) = DataReadinessEndpoints.PickGradedRun(history);
        Assert.Equal(2, index);
        Assert.Equal(2, ignored);
    }

    [Fact]
    public void OneSmallFetchAheadOfARescopedLane_DoesNotBringTheOldSizeBack()
    {
        // The real 19 Dec history, newest first: a 3-symbol fetch from a laptop,
        // the nightly 234-symbol runs (with two small catch-ups among them),
        // then the 969-symbol runs from before the lane was cut on 9 Nov.
        // Readiness said the 18 Dec run "has NOT reported"; it had.
        var history = new List<int> { 3, 234, 234, 234, 234, 234, 234, 229, 10, 224, 4, 220, 216, 211 };
        history.AddRange(Enumerable.Repeat(969, 46));
        var (index, ignored) = DataReadinessEndpoints.PickGradedRun(history);
        Assert.Equal(1, index);      // last night's harvest
        Assert.Equal(1, ignored);    // the laptop fetch, and only that
    }

    [Fact]
    public void ASmallCatchUpAsTheNewestRealRun_IsNotTheLane()
    {
        var history = new List<int> { 10, 234, 233, 225 };
        history.AddRange(Enumerable.Repeat(969, 56));
        Assert.Equal((1, 1), DataReadinessEndpoints.PickGradedRun(history));
    }

    [Fact]
    public void EmptyHistory_IsHandled()
    {
        Assert.Equal(-1, DataReadinessEndpoints.PickGradedRun(System.Array.Empty<int>()).Index);
        Assert.Equal(-1, DataReadinessEndpoints.PickGradedRun(null!).Index);
    }
}

/// <summary>
/// 30 Nov 2026: the 21:30 London daily harvest was refused by AWS and wrote no
/// run_log row. bars_1d stayed green until the next morning because it graded
/// "hours since the last run". It now asks whether tonight's run reported.
/// </summary>
public class DailyHarvestDueTests
{
    static readonly System.TimeSpan At2130 = new(21, 30, 0);
    static readonly System.TimeSpan Grace = System.TimeSpan.FromMinutes(75);

    static System.DateTime Utc(int y, int mo, int d, int h, int mi) =>
        new(y, mo, d, h, mi, 0, System.DateTimeKind.Utc);

    [Fact]
    public void AfterTheGrace_TonightsRunIsDue()
    {
        var due = DataReadinessEndpoints.LastDueRunUtc(Utc(2026, 11, 30, 22, 50), At2130, "Europe/London", Grace);
        Assert.Equal(Utc(2026, 11, 30, 21, 30), due);
    }

    [Fact]
    public void InsideTheGrace_LastSessionsRunIsStillTheOneDue()
    {
        // Monday 22:30Z: tonight's run may still be going — Friday's is what is due.
        var due = DataReadinessEndpoints.LastDueRunUtc(Utc(2026, 11, 30, 22, 30), At2130, "Europe/London", Grace);
        Assert.Equal(Utc(2026, 11, 27, 21, 30), due);
    }

    [Fact]
    public void AtTheWeekend_FridaysRunIsDue()
    {
        var due = DataReadinessEndpoints.LastDueRunUtc(Utc(2026, 12, 5, 12, 0), At2130, "Europe/London", Grace);
        Assert.Equal(Utc(2026, 12, 4, 21, 30), due);
    }

    [Fact]
    public void InSummerTime_TheLondonClockIsUsed()
    {
        // 21:30 BST = 20:30Z; due once 21:45Z has passed.
        var due = DataReadinessEndpoints.LastDueRunUtc(Utc(2026, 7, 1, 21, 50), At2130, "Europe/London", Grace);
        Assert.Equal(Utc(2026, 7, 1, 20, 30), due);
    }
}
