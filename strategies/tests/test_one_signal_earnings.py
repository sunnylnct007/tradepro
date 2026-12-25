"""ONE_SIGNAL_V1 section 2: every company name has dates; a fund has no earnings."""
from tradepro_strategies import income_spreads as I
from tradepro_strategies import trade_list as T
from tradepro_strategies.cli.swing_candidates import ETFS


def test_the_scan_lists_funds_are_all_known_as_funds():
    funds = set(ETFS) | set(I.DEFAULTS["index_symbols"])
    for s in ("DIA", "EEM", "EMB", "GDX", "GLD", "HYG", "IWM", "KRE", "QQQ", "SLV", "SPY", "TLT", "XLE", "XLF", "XLI", "XLU"):
        assert s in funds, s
    assert T.earnings_check(None, "fund: no earnings report", ["2027-01-15"], "2027-02-28") == (None, ["2027-01-15"])


def test_goog_reads_googls_report_dates(monkeypatch):
    import requests
    asked = []

    class R:
        status_code = 200

        def json(self):
            return {"events": [{"report_date": "2026-10-27T00:00:00"}, {"report_date": "2027-02-02T00:00:00"}]}

    monkeypatch.setattr(requests, "get", lambda url, **k: asked.append(url) or R())
    nxt, basis = I._earnings("http://x", "", "GOOG")
    assert asked == ["http://x/api/earnings-calendar/GOOGL"] and nxt is not None
