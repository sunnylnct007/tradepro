"""Point-in-time fundamentals (FUNDAMENTALS_PIT_V1). The company here is made up."""
from __future__ import annotations

from datetime import date

from tradepro_strategies import fundamentals_pit as F


def fact(start, end, val, filed, form="10-Q"):
    return {"start": start, "end": end, "val": val, "filed": filed, "form": form}


def inst(end, val, filed):
    return {"end": end, "val": val, "filed": filed, "form": "10-Q"}


def company():
    rev = [
        fact("2023-01-01", "2023-12-31", 400, "2024-02-10", "10-K"),
        fact("2023-01-01", "2023-03-31", 90, "2023-05-01"),
        fact("2024-01-01", "2024-03-31", 110, "2024-05-01"),
        fact("2023-01-01", "2023-06-30", 190, "2023-08-01"),
        fact("2024-01-01", "2024-06-30", 230, "2024-08-01"),
        fact("2024-04-01", "2024-06-30", 120, "2024-08-01"),        # the 3-month figure: not the year to date
        fact("2024-01-01", "2024-12-31", 480, "2025-02-10", "10-K"),
        fact("2023-01-01", "2023-12-31", 395, "2025-02-10", "10-K"),  # restated a year later
    ]
    ni = [fact("2023-01-01", "2023-12-31", 40, "2024-02-10", "10-K"),
          fact("2024-01-01", "2024-12-31", 60, "2025-02-10", "10-K")]
    return {"entityName": "Made Up Co", "facts": {
        "us-gaap": {
            "Revenues": {"units": {"USD": rev[:1]}},                                    # the old tag, 2023 only
            "RevenueFromContractWithCustomerExcludingAssessedTax": {"units": {"USD": rev[1:]}},
            "NetIncomeLoss": {"units": {"USD": ni}},
            "EarningsPerShareDiluted": {"units": {"USD/shares": [fact("2024-01-01", "2024-12-31", 3.0, "2025-02-10", "10-K")]}},
            "NetCashProvidedByUsedInOperatingActivities": {"units": {"USD": [fact("2024-01-01", "2024-12-31", 80, "2025-02-10", "10-K")]}},
            "PaymentsToAcquirePropertyPlantAndEquipment": {"units": {"USD": [fact("2024-01-01", "2024-12-31", 20, "2025-02-10", "10-K")]}},
            "StockholdersEquity": {"units": {"USD": [inst("2023-12-31", 200, "2024-02-10"), inst("2024-12-31", 300, "2025-02-10")]}},
            "Assets": {"units": {"USD": [inst("2024-12-31", 600, "2025-02-10")]}},
            "LongTermDebt": {"units": {"USD": [inst("2024-12-31", 150, "2025-02-10")]}},
        },
        "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": [inst("2025-01-31", 20, "2025-02-10")]}}},
    }}


def test_a_full_year_is_used_as_it_stands_and_only_once_it_is_filed():
    c = company()
    before = F.as_of(c, "2024-02-09")
    assert "revenue" in before["missing"]                    # the 10-K was filed the next day
    after = F.as_of(c, "2024-02-10")["figures"]["revenue"]
    assert after["value"] == 400 and after["method"] == "full year" and after["known_on"] == "2024-02-10"


def test_mid_year_is_year_to_date_plus_last_year_minus_the_same_stretch_a_year_before():
    q1 = F.as_of(company(), "2024-05-02")["figures"]["revenue"]
    assert q1["value"] == 110 + 400 - 90 and q1["period_end"] == "2024-03-31"
    q2 = F.as_of(company(), "2024-08-02")["figures"]["revenue"]
    assert q2["value"] == 230 + 400 - 190                    # the six-month figure, not the 3-month one
    assert q2["known_on"] == "2024-08-01"


def test_a_restatement_is_not_seen_before_it_is_filed():
    rows, tags = F.merged_rows(company(), "revenue")
    assert len(tags) == 2                                    # the old tag and the new, read together
    assert F.known(rows, date(2024, 12, 31))[(date(2023, 1, 1), date(2023, 12, 31))]["val"] == 400
    assert F.known(rows, date(2025, 3, 1))[(date(2023, 1, 1), date(2023, 12, 31))]["val"] == 395


def test_levels_ratios_and_valuation():
    s = F.as_of(company(), "2025-03-01")
    f, r = s["figures"], s["ratios"]
    assert f["equity"]["value"] == 300 and f["shares"]["value"] == 20 and f["revenue"]["value"] == 480
    assert r["net_margin_pct"] == 12.5 and r["return_on_equity_pct"] == 20.0 and r["free_cash_flow"] == 60
    assert r["debt_to_equity"] == 0.5 and s["stale"] is False and s["last_filing_used"] == "2025-02-10"
    v = F.valuation(s, 45.0)
    assert v["pe"] == 15.0 and v["market_value"] == 900 and v["price_to_book"] == 3.0
    assert v["free_cash_flow_yield_pct"] == round(60 / 900 * 100, 2) and v["price_to_sales"] == round(900 / 480, 2)
    assert F.valuation(s, None)["available"] is False


def test_missing_is_named_never_zero_and_an_old_report_is_stale():
    s = F.as_of(company(), "2025-03-01")
    assert "operating_income" in s["missing"] and "no value under any tag" in s["missing"]["operating_income"]
    assert s["ratios"]["operating_margin_pct"] is None
    assert F.as_of(company(), "2026-06-01")["stale"] is True
    assert F.as_of({"facts": {}}, "2025-01-01")["stale"] is True


def test_negative_earnings_give_no_pe():
    c = company()
    c["facts"]["us-gaap"]["EarningsPerShareDiluted"]["units"]["USD/shares"][0]["val"] = -1.0
    v = F.valuation(F.as_of(c, "2025-03-01"), 45.0)
    assert v["pe"] is None and "negative" in v["pe_note"]


def test_fetch_names_why_a_company_cannot_be_read():
    assert "ticker list" in F.fetch("ZZZZ", cik_for=lambda s: None)[1]
    assert "no reported figures" in F.fetch("AAA", cik_for=lambda s: "0000000001", get=lambda u: None)[1]
    data, why = F.fetch("AAA", cik_for=lambda s: "0000000001", get=lambda u: company())
    assert why is None and data["entityName"] == "Made Up Co"


def test_a_company_with_no_cover_page_share_count_uses_the_diluted_average_and_says_so():
    c = company()
    del c["facts"]["dei"]
    c["facts"]["us-gaap"]["WeightedAverageNumberOfDilutedSharesOutstanding"] = {"units": {"shares": [
        fact("2024-01-01", "2024-12-31", 21, "2025-02-10", "10-K"), fact("2024-10-01", "2024-12-31", 22, "2025-02-10", "10-K")]}}
    s = F.as_of(c, "2025-03-01")
    assert s["figures"]["shares"]["value"] == 22 and "diluted average" in s["figures"]["shares"]["basis"]
    assert "shares" not in s["missing"]


def test_the_tool_answers_as_of_a_day_and_refuses_a_future_or_bad_date(monkeypatch):
    import pathlib

    from tradepro_strategies.mcp import tools as T
    monkeypatch.setattr(F, "fetch", lambda sym, **k: (company(), None))
    import tradepro_strategies.daily_bars as DB
    monkeypatch.setattr(DB, "load_daily", lambda *a, **k: None)
    out = T.fundamentals_as_of("made", "2025-03-01")
    assert list(out)[0] == "headline" and out["ok"] and out["figures"]["revenue"]["value"] == 480
    assert out["valuation"]["available"] is False and "operating_income" in out["headline"]
    assert T.fundamentals_as_of("made", "2999-01-01")["ok"] is False
    assert T.fundamentals_as_of("made", "yesterday")["ok"] is False
    monkeypatch.setattr(F, "fetch", lambda sym, **k: (None, "not in the SEC's current ticker list"))
    assert "ticker list" in T.fundamentals_as_of("ZZZZ")["error"]
    assert '@instrumented("fundamentals_as_of")' in (pathlib.Path(T.__file__).parent / "server.py").read_text()
