"""An unconfirmed earnings date reads as unknown, never as "does not cross"."""
import requests

from tradepro_strategies.cli import preearnings_watch as W


def _legs():
    out = []
    for exp in ("2026-12-18", "2027-01-15"):
        for right, delta in (("P", -0.5), ("C", 0.5)):
            out.append({"capture_date": "2026-12-11", "expiry": exp, "strike": 100.0, "right": right,
                        "bid": 4.0, "ask": 4.2, "iv": 0.5, "delta": delta, "open_interest": 500,
                        "spot": 100.0, "source": "g3_chain"})
    return out


def _ctx(monkeypatch, print_date):
    class R:
        status_code = 200

        def json(self):
            return {"quotes": _legs()}

    monkeypatch.setattr(requests, "get", lambda *a, **k: R())
    return W._options_context("http://x", "t", "XYZ", print_date)


def test_a_confirmed_date_marks_the_expiries_on_either_side(monkeypatch):
    out = _ctx(monkeypatch, "2026-12-20")
    flags = {t["expiry"]: t["crosses_print"] for t in out["term_structure"]}
    assert flags == {"2026-12-18": False, "2027-01-15": True} and out["print_date"] == "2026-12-20"


def test_no_confirmed_date_is_unknown_on_every_expiry_and_says_why(monkeypatch):
    out = _ctx(monkeypatch, W.NO_PRINT_DATE)
    assert [t["crosses_print"] for t in out["term_structure"]] == [None, None]
    assert out["print_date"] is None and "unknown" in out["print_date_note"]
