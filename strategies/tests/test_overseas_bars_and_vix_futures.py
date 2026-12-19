"""The overseas file and the VIX futures file: what is dropped, what is
labelled, and what the two derived series mean. No network: fetches are fakes."""
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from tradepro_strategies import overseas_bars as OB
from tradepro_strategies import vix_futures as VX


def _raw(dates, closes):
    return pd.DataFrame({"Open": closes, "High": closes, "Low": closes, "Close": closes,
                         "Adj Close": closes, "Volume": [1.0] * len(closes)},
                        index=pd.to_datetime(dates))


def test_a_zero_close_row_is_dropped():
    out = OB.clean(_raw(["2025-12-17", "2025-12-18", "2025-12-19"], [100.0, 0.0, 102.0]), "SKHYNIX")
    assert list(out["session_date"].dt.strftime("%Y-%m-%d")) == ["2025-12-17", "2025-12-19"]
    assert set(out["source"]) == {"yfinance"} and set(out["currency"]) == {"KRW"}


def test_an_fx_bad_tick_is_dropped_and_a_real_move_is_kept():
    d = pd.bdate_range("2011-10-17", periods=9)
    out = OB.clean(_raw(d, [30.1, 30.0, 30.2, 30.1, 29.3, 1.8, 30.1, 30.1, 30.0]), "USDTWD")
    assert 1.8 not in out["close"].tolist() and len(out) == 8
    trend = OB.clean(_raw(d, [30.0, 30.3, 30.6, 31.0, 31.5, 32.0, 32.4, 32.9, 33.3]), "USDTWD")
    assert len(trend) == 9


def test_usd_return_divides_by_the_dollar_rate_and_the_basket_uses_who_traded():
    d = pd.to_datetime(["2020-01-02", "2020-01-03", "2020-01-06"])
    fake = {"000660.KS": _raw(d, [100.0, 105.0, 105.0]), "KRW=X": _raw(d, [1000.0, 1050.0, 1050.0]),
            "8035.T": _raw(d[[0, 2]], [200.0, 220.0]), "JPY=X": _raw(d, [100.0, 100.0, 100.0])}
    df, meta = OB.build(fetch=lambda t: fake.get(t), now=datetime(2026, 12, 19, tzinfo=timezone.utc))
    assert "SAMSUNG" in meta["missing"] and meta["coverage"]["SKHYNIX"][2] == 3
    r = OB.usd_returns(df)
    assert r.loc["2020-01-03", "SKHYNIX"] == pytest.approx(0.0)      # +5% in won, the won 5% weaker
    b = OB.asia_basket(df)
    assert b.loc["2020-01-03"] == pytest.approx(0.0)                 # only Hynix traded
    assert b.loc["2020-01-06"] == pytest.approx((0.0 + 0.10) / 2)    # Hynix flat, Tokyo Electron +10%


def test_the_file_round_trips_beside_the_store(tmp_path: Path):
    d = pd.to_datetime(["2020-01-02", "2020-01-03"])
    df, meta = OB.build(fetch=lambda t: _raw(d, [1.0, 2.0]) if t == "^KS11" else None)
    store = SimpleNamespace(base_dir=tmp_path, _s3=None)
    out = OB.write(df, meta, store=store)
    assert out["shared_store"] is False and out["series"] == 1
    back, label = OB.read(store=store)
    assert len(back) == 2 and label["source"] == "yfinance"


def test_an_empty_harvest_refuses_to_write():
    with pytest.raises(RuntimeError):
        OB.build(fetch=lambda t: None)


CSV = (b"Trade Date,Futures,Open,High,Low,Close,Settle,Change,Total Volume,EFP,Open Interest\n"
       b"2020-03-16,H (Mar 2020),0,0,0,0,72.625,0,10,0,5\n"
       b"2020-03-17,H (Mar 2020),0,0,0,0,68.825,0,10,0,5\n"
       b"2020-03-18,H (Mar 2020),0,0,0,0,0,0,0,0,0\n")
CSV2 = (b"Trade Date,Futures,Open,High,Low,Close,Settle,Change,Total Volume,EFP,Open Interest\n"
        b"2020-03-16,J (Apr 2020),0,0,0,0,59.15,0,10,0,5\n"
        b"2020-03-17,J (Apr 2020),0,0,0,0,61.425,0,10,0,5\n")


def test_a_row_without_a_settlement_is_dropped_and_the_term_is_m2_over_m1():
    a, b = VX.parse(CSV, "2020-03-18"), VX.parse(CSV2, "2020-04-15")
    assert len(a) == 2
    t = VX.term(pd.concat([a, b]))
    assert t.loc["2020-03-16", "m1"] == 72.625 and t.loc["2020-03-16", "days_to_m1"] == 2
    assert t.loc["2020-03-16", "contango"] == pytest.approx(59.15 / 72.625 - 1)


def test_prices_from_before_the_rescale_are_not_kept():
    old = (b"Trade Date,Futures,Open,High,Low,Close,Settle,Change,Total Volume,EFP,Open Interest\n"
           b"03/23/2007,F (Jan 08),0,0,0,0,150.0,0,1,0,1\n03/26/2007,F (Jan 08),0,0,0,0,15.1,0,1,0,1\n")
    assert VX.parse(old)["settle"].tolist() == [15.1]
