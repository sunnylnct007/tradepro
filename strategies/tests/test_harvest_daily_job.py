"""The nightly daily-bar chain as one job (22 Nov 2026), for Fargate. Pins:
the Mac script's steps in the Mac script's order; a failed harvest stops the
chain; --no-email drops exactly the mail flag; nothing else changes."""
from __future__ import annotations

import datetime as dt
import sys

import pytest

from tradepro_strategies.cli import harvest_daily as HD


def test_harvest_argv_is_the_mac_scripts_call():
    argv = HD.harvest_argv(["SPY", "QQQ"], dt.date(2026, 11, 22), api_base="http://api.test")
    assert argv[:6] == ["--resolution", "1d", "--asset", "us_etf", "--allow-partial", "--verbose"]
    assert argv[argv.index("--from") + 1] == "2026-11-12"      # trailing 10 days
    assert argv[argv.index("--to") + 1] == "2026-11-22"
    assert argv[argv.index("--symbols") + 1] == "SPY,QQQ"
    assert argv[-2:] == ["--api-base", "http://api.test"]


def test_the_follow_ups_are_the_scripts_in_the_scripts_order():
    names = [n for n, _, _ in HD.FOLLOW_UPS]
    assert names == ["tradepro-harvest-scope", "tradepro-sector-washout", "tradepro-swing-playbook",
                     "tradepro-daily-evaluation", "tradepro-shadow-books", "tradepro-sector-stress", "tradepro-trade-fit-scan", "tradepro-desk-verdicts", "tradepro-desk-decisions", "tradepro-desk-market",
                     "tradepro-bar-cache-reconvention", "tradepro-bar-cache-seam-check",
                     "tradepro-harvest-overseas", "tradepro-panel-snapshot"]
    assert HD.FOLLOW_UPS[3][2] == ["--push", "--email"]


def test_no_email_drops_only_the_mail_flag():
    quiet = dict((n, a) for n, _, a in HD.follow_ups(email=False, symbols=["SPY"]))
    assert quiet["tradepro-daily-evaluation"] == ["--push"]
    assert quiet["tradepro-shadow-books"] == ["--push"]


def test_harvest_scope_receives_the_harvested_symbols():
    # First Fargate run (22 Nov 2026): "error: the following arguments are
    # required: --symbols", rc 2. The scope is what was harvested, joined.
    args = dict((n, a) for n, _, a in HD.follow_ups(email=True, symbols=["SPY", "QQQ"]))
    assert args["tradepro-harvest-scope"] == ["--symbols", "SPY,QQQ", "--push"]


def test_every_follow_up_argv_parses_against_its_real_cli(monkeypatch):
    """The wrapper must speak each script's actual argument list — a grep of
    the shell script cannot see a required flag. Parse only; nothing runs."""
    import argparse, importlib, inspect
    seen = {}
    real_parse = argparse.ArgumentParser.parse_args
    def spy(self, argv=None, ns=None):
        out = real_parse(self, argv, ns)
        seen["ok"] = True
        raise SystemExit(0)  # parsed cleanly; do not run the body
    monkeypatch.setattr(argparse.ArgumentParser, "parse_args", spy)
    for name, module, args in HD.follow_ups(email=True, symbols=["SPY"]):
        seen.clear()
        m = importlib.import_module(module)
        monkeypatch.setattr(sys, "argv", [name, *args])  # for mains that read sys.argv
        call = (lambda: m.main(args)) if inspect.signature(m.main).parameters else m.main
        with pytest.raises(SystemExit) as e:
            call()
        assert e.value.code == 0 and seen.get("ok"), f"{name}: argv {args} rejected by its CLI"


def _wire(monkeypatch, harvest_rc: int):
    calls = []
    def fake_run(name, module, argv):
        calls.append(name)
        return harvest_rc if name == "tradepro-bar-cache-harvest" else 0
    from tradepro_strategies.cli import harvest_5m
    monkeypatch.setattr(harvest_5m, "_run_cli", fake_run)
    monkeypatch.setattr(HD, "scope", lambda: ["SPY"])
    from tradepro_strategies.cli import push_to_api
    monkeypatch.setattr(push_to_api, "load_credentials", lambda: ("http://api.test", "t"))
    from tradepro_strategies import run_log
    LOGGED.clear()
    monkeypatch.setattr(run_log, "log_run", lambda *a, **kw: LOGGED.append((a, kw)))
    return calls


LOGGED: list = []


def test_a_follow_up_that_fails_is_named_on_the_run_log(monkeypatch, capsys):
    """17–18 Dec 2026: shadow books crashed two nights and only stdout knew."""
    _wire(monkeypatch, harvest_rc=0)
    from tradepro_strategies.cli import harvest_5m
    monkeypatch.setattr(harvest_5m, "_run_cli", lambda name, module, argv: 1 if name == "tradepro-shadow-books" else 0)
    assert HD.main(["--no-email"]) == 1
    args, kw = LOGGED[-1]                                # the chain's own row comes last
    assert args[:3] == ("harvest-daily", "follow-ups", "fail") and "tradepro-shadow-books" in kw["summary"]
    steps = {a[1]: a[2] for a, _ in LOGGED[:-1]}         # one row per step (22 Dec 2026)
    assert steps["shadow-books"] == "fail" and steps["desk-market"] == "ok"


def test_a_failed_harvest_stops_the_chain(monkeypatch, capsys):
    calls = _wire(monkeypatch, harvest_rc=3)
    assert HD.main([]) == 3
    assert calls == ["tradepro-bar-cache-harvest"]
    assert "nothing below it ran" in capsys.readouterr().err


def test_a_good_harvest_runs_every_follow_up(monkeypatch, capsys):
    calls = _wire(monkeypatch, harvest_rc=0)
    assert HD.main(["--no-email"]) == 0
    assert calls == ["tradepro-bar-cache-harvest", "tradepro-harvest-scope", "tradepro-sector-washout",
                     "tradepro-swing-playbook", "tradepro-daily-evaluation", "tradepro-shadow-books", "tradepro-sector-stress",
                     "tradepro-trade-fit-scan", "tradepro-desk-verdicts", "tradepro-desk-decisions", "tradepro-desk-market", "tradepro-bar-cache-reconvention", "tradepro-bar-cache-seam-check",
                     "tradepro-harvest-overseas", "tradepro-panel-snapshot"]
    assert "all steps ok" in capsys.readouterr().out
    assert LOGGED[-1][0][:3] == ("harvest-daily", "follow-ups", "ok")


def test_an_empty_scope_is_fatal(monkeypatch, capsys):
    _wire(monkeypatch, harvest_rc=0)
    monkeypatch.setattr(HD, "scope", lambda: [])
    assert HD.main([]) == 2
    assert "returned nothing" in capsys.readouterr().err


def test_each_nightly_step_is_logged_with_its_time(monkeypatch):
    """22 Dec 2026: a failed or slow step was only in the task's own output."""
    from tradepro_strategies import run_log
    from tradepro_strategies.cli import harvest_daily as hd
    seen = []
    monkeypatch.setattr(run_log, "log_run", lambda *a, **k: seen.append((a, k)) or True)
    hd._log_step("tradepro-desk-market", 0, 125)
    hd._log_step("tradepro-bar-cache-seam-check", 1, 9)
    assert seen[0][0] == ("harvest-daily", "desk-market", "ok") and seen[0][1]["summary"] == "took 2 min 5 s"
    assert seen[1][0][2] == "fail" and seen[1][1]["error"] == "exited 1"
    assert hd.step_minutes({"tradepro-a": 600, "tradepro-b": 3000, "c": 60}, n=2) == "b 50 min, a 10 min"


def test_a_held_us_share_stays_in_the_daily_harvest(monkeypatch):
    # WST: off the harvest list 17 Nov 2026, still held, bars stopped, no lane
    # could judge its exit. Dollar shares only; London funds, options and
    # closed (zero) rows stay out.
    import requests
    rows = [{"ticker": "HELD", "currency": "USD", "assetClass": "STK", "isOption": False, "quantity": 8},
            {"ticker": "LONDONFUND", "currency": "GBP", "assetClass": "STK", "isOption": False, "quantity": 600},
            {"ticker": "GONE", "currency": "USD", "assetClass": "STK", "isOption": False, "quantity": 0},
            {"ticker": "OPT", "currency": "USD", "assetClass": "OPT", "isOption": True, "quantity": 1}]

    class R:
        def json(self):
            return {"positions": rows}
    monkeypatch.setattr(requests, "get", lambda *a, **k: R())
    assert HD.held_us_symbols("http://api.test", "t") == {"HELD"}

    from tradepro_strategies import trade_fit_run, universe
    from tradepro_strategies.cli import push_to_api
    monkeypatch.setattr(universe, "harvest_symbols", lambda *a, **k: ["SPY"])
    monkeypatch.setattr(push_to_api, "load_credentials", lambda: ("http://api.test", "t"))
    monkeypatch.setattr(trade_fit_run, "_kv", lambda *a, **k: {})
    assert HD.scope() == ["SPY", "HELD"]

    def boom(*a, **k):
        raise OSError("down")
    monkeypatch.setattr(requests, "get", boom)
    assert HD.scope() == ["SPY"]            # positions unreadable: the harvest still runs
