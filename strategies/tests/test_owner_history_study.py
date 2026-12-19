"""OWNER_HISTORY_V1 harness: lot matching, the split factor, assignment lots
kept out of the graded set, and nothing private in the public summary.
Made-up names and prices only."""
import csv
import json

from backtests.studies import owner_history_v1 as m

HEAD = ["AssetClass", "CurrencyPrimary", "Symbol", "UnderlyingSymbol", "TradeDate", "DateTime", "Quantity",
        "TradePrice", "IBCommission", "Multiplier", "TransactionType", "Notes/Codes", "Open/CloseIndicator",
        "FifoPnlRealized", "ClosePrice", "MtmPnl", "Proceeds", "Put/Call", "IBOrderID", "LevelOfDetail", "Buy/Sell"]


def row(sym, day, qty, px, oc, close, realised=0.0, book=False, codes="", cls="STK", ccy="USD"):
    return [cls, ccy, sym, sym, day.replace("-", ""), day.replace("-", "") + ";100000", qty, px, -1.0, 1,
            "BookTrade" if book else "ExchTrade", codes, oc, realised, close, 0, -qty * px, "", "1", "EXECUTION",
            "BUY" if qty > 0 else "SELL"]


def days(n=40):
    out, d = [], 0
    import datetime as dt
    t = dt.date(2026, 6, 1)
    while len(out) < n:
        if t.weekday() < 5:
            out.append(t.isoformat())
        t += dt.timedelta(days=1)
    return out


def bars_for(D, start, step, split_before=None, factor=1.0):
    b = {}
    for i, d in enumerate(D):
        c = start + step * i
        b[d] = {"open": c - step / 2, "close": c}
    return b


def report(tmp_path, rows):
    p = tmp_path / "r.csv"
    with p.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["BOF", "x"])
        w.writerow(HEAD)
        w.writerows(rows)
    return m.read_report(p)


def test_fifo_split_assignment_and_privacy(tmp_path, monkeypatch):
    D = days()
    monkeypatch.setattr(m, "START", D[0])
    monkeypatch.setattr(m, "END", D[-1])
    bars = {"AAA": bars_for(D, 100, 1.0), "BBB": bars_for(D, 50, 0.0), "CCC": bars_for(D, 20, 0.0),
            "SPY": bars_for(D, 400, 0.5)}
    rows = [
        # AAA: stored bars are split-adjusted 4:1 before day 10; the report is not.
        row("AAA", D[2], 10, 408.0, "O", 4 * bars["AAA"][D[2]]["close"]),
        row("AAA", D[12], -40, 112.0, "C", bars["AAA"][D[12]]["close"], realised=40 * (112 - 102) - 2),
        # BBB: a flat name, bought and sold the same day at a gain.
        row("BBB", D[5], 10, 49.0, "O", 50.0),
        row("BBB", D[5], -10, 50.0, "C", 50.0, realised=8.0),
        # CCC: received through assignment, still held.
        row("CCC", D[7], 100, 25.0, "O", 20.0, book=True, codes="A"),
        # a London fund and a currency conversion: out of scope
        row("FUND", D[3], 5, 100.0, "O", 100.0, ccy="GBP"),
        row("GBP.USD", D[3], -1000, 1.3, "", 0, cls="CASH"),
    ]
    public, private = m.evaluate(report(tmp_path, rows), bars)
    g = public["graded"]
    assert g["trades"] == 2                                   # the assigned lot is not graded
    assert public["cross_check"]["matched_vs_broker_realised_difference_pct"] == 0.0
    aaa = next(t for t in private["trades"] if t["sym"] == "AAA")
    assert round(aaa["pnl"], 2) == 398.0 and aaa["held"] == 10
    # AAA rises 1 a session: ten sessions earn about 10 on any day, so little excess
    assert abs(aaa["excess"]) < 0.02
    bbb = next(t for t in private["trades"] if t["sym"] == "BBB")
    assert bbb["held"] == 0 and bbb["excess"] > 0.01          # flat name, bought below the close
    assert public["reported"]["assigned_stock"]["positions"] == 1
    assert public["reported"]["assigned_stock"]["mean_return_from_the_strike_pct"] < 0
    text = json.dumps(public)
    assert not any(s in text for s in ("AAA", "BBB", "CCC", "FUND"))
    assert [x["id"] for x in public["gates"]] == ["O1", "O2", "O3", "O4", "O5"]
    assert public["gates"][0]["pass"] is False                # 2 trades is not 30


def test_committed_result_names_no_instrument():
    """The result in the repository is aggregates only."""
    if not m.OUT.exists():
        return
    d = json.loads(m.OUT.read_text())
    assert set(d) <= {"study", "window", "passed", "of", "gates", "graded", "cross_check", "reported", "as_of_utc"}
    assert "trades" not in d and "by_name_net" not in d
