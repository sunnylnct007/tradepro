"""A harvest past its time limit stops starting symbols, names the ones it did
not reach, and exits non-zero (2 Dec 2026). See harvest_5m.SESSION_MAX_SECONDS
for the 30 Nov incident this bounds."""
import sys

from tradepro_strategies.bar_cache import BarStore
from tradepro_strategies.cli import bar_cache_harvest as H


def test_the_limit_stops_the_run_and_names_what_was_skipped(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("TRADEPRO_BAR_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("TRADEPRO_BAR_CACHE_S3_DISABLE", "1")
    monkeypatch.delenv("TRADEPRO_BAR_CACHE_S3_BUCKET", raising=False)
    monkeypatch.setenv("TRADEPRO_API_URL", "http://127.0.0.1:9")   # nothing listens: pushes fail fast
    clock = {"t": 0.0}
    monkeypatch.setattr(H.time, "monotonic", lambda: clock["t"])
    fetched = []

    def slow_get(self, canonical, *a, **k):
        fetched.append(canonical)
        clock["t"] += 100.0           # each symbol "takes" 100 s
        raise RuntimeError("stub provider")

    monkeypatch.setattr(BarStore, "get", slow_get)
    monkeypatch.setattr(sys, "argv", ["h", "--resolution", "5m", "--asset", "us_etf", "--no-ibkr",
                                      "--allow-partial", "--from", "2026-11-30", "--to", "2026-12-01",
                                      "--max-seconds", "150", "--symbols", "AAA,BBB,CCC,DDD"])
    rc = H.main()
    out = capsys.readouterr().out
    assert fetched == ["AAA", "BBB"]
    assert rc == 1
    assert "TIME LIMIT" in out and "CCC, DDD" in out


def test_no_limit_means_every_symbol_is_tried(tmp_path, monkeypatch):
    monkeypatch.setenv("TRADEPRO_BAR_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("TRADEPRO_BAR_CACHE_S3_DISABLE", "1")
    monkeypatch.delenv("TRADEPRO_BAR_CACHE_S3_BUCKET", raising=False)
    monkeypatch.setenv("TRADEPRO_API_URL", "http://127.0.0.1:9")
    fetched = []
    monkeypatch.setattr(BarStore, "get", lambda self, canonical, *a, **k: (fetched.append(canonical), (_ for _ in ()).throw(RuntimeError("x")))[1])
    monkeypatch.setattr(sys, "argv", ["h", "--resolution", "5m", "--asset", "us_etf", "--no-ibkr",
                                      "--allow-partial", "--from", "2026-11-30", "--to", "2026-12-01",
                                      "--symbols", "AAA,BBB,CCC"])
    H.main()
    assert fetched == ["AAA", "BBB", "CCC"]


def test_an_intraday_harvest_stands_aside_when_the_live_spread_run_claims_the_session(tmp_path, monkeypatch, capsys):
    """29 Dec 2026: the harvests sent ~2,100 requests during a 22-minute live run. The claim is
    checked before the first symbol and every few after; the rest wait for the next cycle."""
    from tradepro_strategies import ibkr_priority as P
    from tradepro_strategies.cli import push_to_api
    monkeypatch.setenv("TRADEPRO_BAR_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("TRADEPRO_BAR_CACHE_S3_DISABLE", "1")
    monkeypatch.delenv("TRADEPRO_BAR_CACHE_S3_BUCKET", raising=False)
    monkeypatch.setenv("TRADEPRO_API_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("TRADEPRO_HARVEST_PRIORITY_EVERY", "2")
    monkeypatch.setattr(push_to_api, "load_credentials", lambda: ("http://127.0.0.1:9", "t"))
    fetched, checks = [], []

    def held(base, token, now=None):
        checks.append(len(fetched))
        return {"holder": "spread-candidates-live", "until_utc": "2026-12-29T18:30:00+00:00"} if len(fetched) >= 2 else None

    monkeypatch.setattr(P, "held", held)
    monkeypatch.setattr(BarStore, "get", lambda self, canonical, *a, **k: (fetched.append(canonical), (_ for _ in ()).throw(RuntimeError("x")))[1])
    argv = ["h", "--resolution", "5m", "--asset", "us_etf", "--no-ibkr", "--allow-partial",
            "--from", "2026-11-30", "--to", "2026-12-01", "--symbols", "AAA,BBB,CCC,DDD"]
    monkeypatch.setattr(sys, "argv", argv)
    rc = H.main()
    out = capsys.readouterr().out
    assert fetched == ["AAA", "BBB"] and checks == [0, 2]
    assert "STOOD ASIDE after 2/4 symbols" in out and "until 18:30 UTC" in out and "TIME LIMIT" not in out
    assert rc == 0                                   # a planned pause is not a failed run

    # the nightly daily harvest never stands aside
    fetched.clear()
    monkeypatch.setattr(sys, "argv", [x if x != "5m" else "1d" for x in argv])
    H.main()
    assert set(fetched) == {"AAA", "BBB", "CCC", "DDD"}          # every symbol reached
