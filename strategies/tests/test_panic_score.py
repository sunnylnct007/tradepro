"""The panic score (GATED_DIP_PAPER_V1 §5a): one definition, no look-ahead."""
import numpy as np

from tradepro_strategies import core_candidates as CC
from tradepro_strategies import panic_score as PS
from tradepro_strategies.signals import sector_washout as WO


def _series(n=300, seed=3):
    rng = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.012, n)))
    v = rng.uniform(5e6, 9e6, n)
    return c, v


def test_the_thresholds_are_the_live_rules_own():
    assert PS.FUND_MA is WO.FUND_MA and PS.MIN_BREADTH is WO.MIN_BREADTH and PS.MIN_PRICED is WO.MIN_PRICED
    assert PS.DIP_RSI is CC.DIP_RSI
    assert (PS.VOLUME_MULT, PS.VOLUME_WINDOW, PS.RSI_N) == (1.5, 20, 2)


def test_rsi2_equals_the_live_function_at_every_position():
    c, _ = _series()
    got = PS.rsi2(c)
    for i in range(len(c)):
        want = CC.rsi(c[:i + 1].tolist(), 2)
        assert (want is None and np.isnan(got[i])) or want == got[i]


def test_a_later_bar_changes_no_earlier_reading():
    c, v = _series()
    a = PS.fund_points(c, v)
    c2, v2 = c.copy(), v.copy()
    c2[200:] *= 0.5
    v2[200:] *= 9
    b = PS.fund_points(c2, v2)
    for k in a:
        assert np.array_equal(a[k][:200], b[k][:200], equal_nan=True)
        assert np.array_equal(a[k][:150], PS.fund_points(c[:150], v[:150])[k], equal_nan=True)


def test_the_sector_point_is_a_close_below_the_50_day_average():
    c = np.r_[np.full(60, 100.0), 99.0]
    p = PS.fund_points(c, np.full(61, 1e6))
    assert np.isnan(p["sector"][48]) and p["sector"][49] == 0.0 and p["sector"][60] == 1.0


def test_the_volume_point_holds_on_the_session_and_the_one_after():
    v = np.full(40, 1e6)
    v[30] = 3e6
    p = PS.fund_points(np.linspace(100, 110, 40), v)["volume"]
    assert np.isnan(p[18]) and np.isnan(p[19]) and p[20] == 0.0
    assert p[29] == 0.0 and p[30] == 1.0 and p[31] == 1.0 and p[32] == 0.0


def test_volume_exactly_at_one_and_a_half_times_earns_the_point():
    v = np.full(30, 1e6)
    v[25] = 1.5 * 19e6 / (20 - 1.5)      # x / ((19 + x) / 20) = 1.5
    assert PS.fund_points(np.linspace(100, 101, 30), v)["volume"][25] == 1.0


def test_breadth_needs_three_dipping_and_five_priced():
    assert PS.breadth_point(3, 5) is True
    assert PS.breadth_point(2, 40) is False
    assert PS.breadth_point(4, 4) is False
    assert PS.breadth_point(None, 5) is None


def test_the_index_point_is_the_high_volatility_third():
    assert PS.index_point("high") is True and PS.index_point("med") is False and PS.index_point(None) is None


def test_a_missing_input_makes_the_score_unknown():
    full = dict(index=True, sector=True, breadth=False, oversold=True, volume=False)
    assert PS.score(full) == 3
    assert PS.score({**full, "volume": None}) is None
    assert PS.score({k: v for k, v in full.items() if k != "index"}) is None
    assert PS.score(dict.fromkeys(PS.POINTS, True)) == 5 and PS.score(dict.fromkeys(PS.POINTS, False)) == 0
