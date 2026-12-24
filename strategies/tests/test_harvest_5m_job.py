"""The 5m harvest as a Lambda job: scope = flagged ∪ candidates ∪ held, a
7-day window, follow-ups that cannot hide each other."""
from __future__ import annotations

import pathlib
import sys
from datetime import date

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import lambda_handler as H  # noqa: E402

from tradepro_strategies.cli import harvest_5m as J  # noqa: E402


def test_the_5m_lane_is_retired_on_lambda_and_lives_on_fargate():
    """28 Nov 2026: the 900 s ceiling cut the 214-name scope short every session;
    held names late in the alphabet went days without 5-minute bars."""
    assert "harvest_5m" not in H.JOBS and "harvest_5m_repair" not in H.JOBS
    assert "harvest-5m" in H.RETIRED_JOBS["harvest_5m"]
    assert "harvest-5m-repair" in H.RETIRED_JOBS["harvest_5m_repair"]


def test_argv_is_the_mac_lanes_5m_call_with_a_two_day_window_and_a_7_day_repair():
    a = J.harvest_argv(["QQQ", "AMD"], today=date(2026, 11, 21))
    assert a[:6] == ["--resolution", "5m", "--asset", "us_etf", "--allow-partial", "--verbose"]
    assert a[a.index("--from") + 1] == "2026-11-19" and a[a.index("--to") + 1] == "2026-11-21"
    assert a[-1] == "QQQ,AMD"
    r = J.harvest_argv(["QQQ"], today=date(2026, 11, 21), window_days=J.REPAIR_WINDOW_DAYS)
    assert r[r.index("--from") + 1] == "2026-11-14"


def test_scope_is_the_union_and_refuses_an_empty_universe(monkeypatch):
    import tradepro_strategies.universe as U
    monkeypatch.setattr(U, "harvest_symbols", lambda d=None: ["AAPL", "QQQ"])
    monkeypatch.setattr(J, "candidate_symbols", lambda b, t: {"AMD", "QQQ"})
    monkeypatch.setattr(J, "held_symbols", lambda b, t: set())
    assert J.scope("http://x", "t") == ["AAPL", "AMD", "QQQ"]
    monkeypatch.setattr(U, "harvest_symbols", lambda d=None: [])
    try:
        J.scope("http://x", "t")
    except RuntimeError as exc:
        assert "empty scope" in str(exc)
    else:
        raise AssertionError("an empty universe must refuse, not harvest nothing")


def test_a_failing_follow_up_is_named_and_does_not_stop_the_others(monkeypatch):
    calls = []

    def fake_run(name, module, argv):
        calls.append(name)
        return 1 if name == "tradepro-intraday-shadow" else 0
    monkeypatch.setattr(J, "_run_cli", fake_run)
    monkeypatch.setattr(J, "scope", lambda b, t: ["QQQ"])
    import tradepro_strategies.cli.push_to_api as P
    monkeypatch.setattr(P, "load_credentials", lambda: ("http://x/", "t"))
    rc = J.main([])
    assert rc == 1
    assert calls == ["tradepro-bar-cache-harvest", "tradepro-intraday-shadow", "tradepro-intraday-setups"]


def test_movers_is_its_own_job_not_a_follow_up():
    """A slow reader must never share the harvest's time budget (21 Nov 2026:
    5m37s of cold S3 reads after a 4m20s harvest)."""
    assert "tradepro-market-movers" not in [n for n, _, _ in J.FOLLOW_UPS]
    assert H.JOBS["market_movers"] == ("tradepro_strategies.cli.market_movers", ["--push"])


def test_held_names_are_harvested_first(monkeypatch):
    """A run killed partway must still have covered the book."""
    import tradepro_strategies.universe as U
    monkeypatch.setattr(U, "harvest_symbols", lambda d=None: ["AAPL", "QQQ", "ZTS"])
    monkeypatch.setattr(J, "candidate_symbols", lambda b, t: {"AMD", "TGT"})
    monkeypatch.setattr(J, "held_symbols", lambda b, t: {"TGT", "VLO"})
    assert J.scope("http://x", "t") == ["TGT", "VLO", "AAPL", "AMD", "QQQ", "ZTS"]


def test_session_runs_carry_a_time_limit_shorter_than_the_10_minute_cadence():
    a = J.harvest_argv(["QQQ"], today=date(2026, 11, 21))
    assert 0 < float(a[a.index("--max-seconds") + 1]) < 600
    r = J.harvest_argv(["QQQ"], today=date(2026, 11, 21), window_days=J.REPAIR_WINDOW_DAYS)
    assert float(r[r.index("--max-seconds") + 1]) == J.REPAIR_MAX_SECONDS


def test_in_the_session_one_failing_name_cannot_take_the_run():
    """24 Dec 2026: one name's retries took 5 min 30 s of each 7-minute run."""
    from tradepro_strategies.cli import harvest_5m as H
    env = H.session_env(H.WINDOW_DAYS)
    assert env["TRADEPRO_HARVEST_RETRIES"] == "1" and env["TRADEPRO_IBKR_WARMUP_BACKOFF"] == "5"
    # 247 names at the measured 0.75 s a fetch plus the pause must fit the 420 s limit
    assert 247 * (0.75 + float(env["TRADEPRO_HARVEST_PACE_S"])) < H.SESSION_MAX_SECONDS
    assert H.session_env(H.REPAIR_WINDOW_DAYS) == {}          # the repair run after the close keeps its retries
