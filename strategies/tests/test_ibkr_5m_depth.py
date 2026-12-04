"""IBKR's Web API serves 5-minute bars from at least Jan 2016 (measured 4 Dec
2026). The store clips every fetch to the provider's max_history, so a cap
shorter than that makes the older months silently unreachable — which is
what stopped the 2016-2024 intraday backfill."""
from datetime import timedelta

from tradepro_strategies.bar_cache.providers.ibkr_web_provider import IBKRWebProvider


def _p():
    return IBKRWebProvider.__new__(IBKRWebProvider)


def test_5m_reaches_back_past_2016():
    assert _p().max_history("5m") >= timedelta(days=365 * 11)


def test_1m_is_still_bounded():
    assert _p().max_history("1m") <= timedelta(days=365)
