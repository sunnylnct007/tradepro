"""Names switched on for daily bars only stay out of the 5-minute job (26 Dec 2026)."""
from tradepro_strategies import universe as U
from tradepro_strategies.cli import harvest_5m


def test_daily_only_names_are_harvested_daily():
    d = U.daily_only_symbols()
    assert d and d <= set(U.universe_symbols(strict=False))


def test_the_5_minute_scope_leaves_them_out_unless_held_or_a_candidate(monkeypatch):
    d = sorted(U.daily_only_symbols())
    monkeypatch.setattr(U, "harvest_symbols", lambda store_dir=None: ["SPY", d[0], d[1]])
    monkeypatch.setattr(harvest_5m, "candidate_symbols", lambda b, t: {d[1]})
    monkeypatch.setattr(harvest_5m, "held_symbols", lambda b, t: set())
    assert harvest_5m.scope("http://x", "t") == sorted(["SPY", d[1]])
