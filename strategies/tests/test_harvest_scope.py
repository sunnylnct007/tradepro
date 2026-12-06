from tradepro_strategies.cli import harvest_scope as hs


def test_scope_is_the_harvested_list_deduped_and_sorted():
    art = hs.build(["msft", "AAPL", " MSFT ", ""])
    assert art["symbols"] == ["AAPL", "MSFT"] and art["count"] == 2


def test_an_empty_list_is_refused_not_published():
    assert hs.main(["--symbols", " , "]) == 1


def test_every_options_screen_name_is_harvested():
    """15 Nov: 26 of the options screen's names were not harvested, so it
    priced puts off days-old spots (CRWD's last bar was the 12th)."""
    from tradepro_strategies.universe import WHEEL_SLEEVE, harvest_symbols
    missing = set(WHEEL_SLEEVE) - set(harvest_symbols(None))
    assert not missing, sorted(missing)


def test_the_spread_lists_names_are_harvested(monkeypatch):
    from tradepro_strategies import universe as U
    monkeypatch.setattr(U, "screened_names", lambda: (["ZZTOP", "SPY"], "seed 2"))
    assert "ZZTOP" in U.harvest_symbols(None)


def test_an_unreadable_spread_list_does_not_stop_the_harvest(monkeypatch, capsys):
    from tradepro_strategies import universe as U
    monkeypatch.setattr(U, "screened_names", lambda: ([], "income settings NOT READ (boom)"))
    assert "SPY" in U.harvest_symbols(None)
    assert "spread-list names incomplete" in capsys.readouterr().err
