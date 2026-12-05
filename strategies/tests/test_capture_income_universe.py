"""The chain capture walks the income scan's names, and the chain context
states its measured source mix (5 Dec 2026).

The capture walked the wheel sleeve and the watch list only. The income scan
reads live chains and stores nothing, so S, NTSK and DOCU had no captured
chain at all, and NET/BMY/MRNA stopped on 28 Oct when the sleeve was capped
at 100 names. The MCP chain tool also called every capture "mostly
ibkr-sourced" while most rows were Yahoo.
"""
from __future__ import annotations

from tradepro_strategies.cli.option_chain_capture import EXTRA_SYMBOLS_KEY, _income_universe
from tradepro_strategies.cli.preearnings_watch import source_mix, source_mix_note


def test_income_names_seed_index_leaders_then_extras_deduped():
    names, note = _income_universe(
        settings={"single_name_seed": ["ACN", "KO"], "index_symbols": ["SPY"]},
        leaders=["NVDA", "KO"],
        kv=lambda k: ["s", "ntsk", "DOCU", "ACN"] if k == EXTRA_SYMBOLS_KEY else None)
    assert names == ["ACN", "KO", "SPY", "NVDA", "S", "NTSK", "DOCU"]
    assert "seed 2" in note and "index 1" in note and "sector leaders 1" in note
    assert f"extra ({EXTRA_SYMBOLS_KEY}) 3" in note


def test_extra_list_stored_as_json_string_is_read():
    names, _ = _income_universe(settings={}, leaders=[], kv=lambda k: '["S", "NTSK"]')
    assert names == ["S", "NTSK"]


def test_a_dead_source_is_named_not_fatal():
    def boom(_k):
        raise RuntimeError("kv down")
    names, note = _income_universe(settings={"single_name_seed": ["ACN"]}, leaders=[], kv=boom)
    assert names == ["ACN"]
    assert f"{EXTRA_SYMBOLS_KEY} NOT READ" in note


def test_source_mix_is_measured():
    legs = ([{"source": "yfinance_chain", "bid": 1, "ask": 1.2}] * 17
            + [{"source": "g3_chain", "bid": 1, "ask": 1.1}] * 3
            + [{"source": "g3_chain", "bid": None, "ask": None}])
    mix = source_mix(legs)
    assert mix == {"yfinance_chain": {"rows": 17, "with_bid_ask": 17},
                   "g3_chain": {"rows": 4, "with_bid_ask": 3}}
    note = source_mix_note(mix)
    assert note.startswith("mostly Yahoo")
    assert "IBKR 4 rows (3 with bid/ask)" in note


def test_an_even_mix_is_not_called_mostly_anything():
    mix = source_mix([{"source": "g3_chain"}] * 5 + [{"source": "yfinance_chain"}] * 5)
    assert source_mix_note(mix).startswith("mixed sources")
    assert source_mix_note({}).startswith("source mix unknown")
