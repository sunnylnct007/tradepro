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
