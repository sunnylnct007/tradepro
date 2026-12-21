"""The market light and the watchlist top 10. Display only; a missing input is never a pass."""
from __future__ import annotations

from tradepro_strategies import desk_market as M

UP = [100.0 + i * 0.1 for i in range(260)]            # rising: above both averages
DOWN = [200.0 - i * 0.3 for i in range(260)]          # falling: below both
CALM = [15.0] * 10
BR = M.breadth(300, 480, 503)


def colour(**kw):
    a = {"spy": UP, "qqq": UP, "vix": CALM, "breadth_": BR, "macro": "GREEN", **kw}
    return M.light(a["spy"], a["qqq"], a["vix"], a["breadth_"], a["macro"])


def test_green_needs_all_five_and_a_green_macro_regime():
    assert colour()["light"] == "GREEN" and colour()["desk_line"] is None


def test_red_on_either_200_day_or_a_vix_spike():
    assert colour(spy=DOWN)["light"] == "RED" and colour(qqq=DOWN)["light"] == "RED"
    spike = colour(vix=[15.0] * 6 + [20.0])
    assert spike["light"] == "RED" and M.RED_LINE in spike["line"].lower() and spike["desk_line"] == M.RED_LINE
    assert colour(vix=[15.0] * 6 + [19.4])["light"] == "GREEN"              # +29.3%: under the line


def test_amber_when_a_softer_condition_fails():
    below_50 = UP[:-1] + [UP[-1] - 4.0]                                     # above the 200-day, below the 50-day
    assert M.average_line(below_50, 200)["above"] and not M.average_line(below_50, 50)["above"]
    assert colour(qqq=below_50)["light"] == "AMBER"
    assert colour(breadth_=M.breadth(200, 480, 503))["light"] == "AMBER"
    assert colour(macro="AMBER")["light"] == "AMBER"


def test_a_red_macro_regime_makes_the_light_red():
    r = colour(macro="RED")
    assert r["light"] == "RED" and "macro regime RED" in r["why"] and r["desk_line"] == M.RED_LINE


def test_an_unread_input_is_never_a_pass():
    assert colour(vix=None)["light"] == "NOT KNOWN"
    assert colour(breadth_=None)["light"] == "NOT KNOWN" and colour(macro=None)["light"] == "NOT KNOWN"
    assert colour(spy=DOWN, vix=None, breadth_=None)["light"] == "RED"      # red already holds
    assert M.breadth(40, 90, 503) is None                                   # too few members with bars
    b = M.breadth(100, 174, 503)                                            # the tracked sample is enough (21 Dec)
    assert b and b["counted"] == 174 and "a sample of the 503" in next(r for r in colour(breadth_=b)["inputs"] if r["input"] == "breadth_50d")["value"]


def test_the_flip_close_is_the_close_that_changes_the_reading():
    a = M.average_line(UP, 200)
    x = a["flip_close"]
    assert not M.average_line(UP + [x - 0.01], 200)["above"] and M.average_line(UP + [x + 0.01], 200)["above"]
    v = M.vix_line(CALM)
    assert not M.vix_line(CALM + [v["flip_close"] - 0.01])["spiked"] and M.vix_line(CALM + [v["flip_close"] + 0.01])["spiked"]
    flips = colour()["flips"]
    assert any(f.startswith("SPY close < ") and f.endswith("→ red") for f in flips) and any("VIX close > " in f for f in flips)
    assert any(f.startswith("SPY close > ") and "out of red" in f for f in colour(spy=DOWN)["flips"])


def test_top_ten_ranks_by_the_mean_of_three_six_and_twelve_month_returns():
    flat = [100.0] * 253
    def series(r3, r6, r12):
        c = list(flat)
        c[-1 - 252], c[-1 - 126], c[-1 - 63] = 100 / (1 + r12), 100 / (1 + r6), 100 / (1 + r3)
        return c
    closes = {"AAA": series(0.3, 0.3, 0.3), "BBB": series(0.1, 0.1, 0.1), "SHORT": [100.0] * 100, "FUND": flat, "GONE": None}
    desk = {"AAA": {"verdict": "WAIT", "reason": "too extended", "verify": {"earnings": {"next": "2027-02-03", "next_estimated": True}}}}
    t = M.top10(closes, funds={"FUND"}, desk_rows=desk, light_colour="RED", lists=[{"name": "L", "symbols": list(closes)}])
    assert [r["symbol"] for r in t["rows"]] == ["AAA", "BBB"] and t["rows"][0]["rank"] == 1 and t["rows"][0]["score"] == 30.0
    assert t["rows"][0]["next_earnings_estimated"] is True and t["rows"][0]["desk_verdict"] == "WAIT"
    assert t["rows"][1]["desk_note"] and t["rows"][1]["earnings_note"]
    assert t["left_out"] == {"SHORT": "100 closes held, 253 needed for the 12-month return", "FUND": "a fund", "GONE": "bars not read"}
    assert t["no_new_buys"] and "no new buys" in t["heading"]
    assert not M.top10(closes, funds=set(), desk_rows={}, light_colour="GREEN", lists=[])["no_new_buys"]


def test_a_fading_name_is_set_apart_and_the_next_names_fill_the_ten():
    def series(r3, r6, r12, last=100.0):
        c = [100.0] * 253
        c[-1 - 252], c[-1 - 126], c[-1 - 63], c[-1] = 100 / (1 + r12), 100 / (1 + r6), 100 / (1 + r3), last
        return c
    closes = {f"N{i:02}": series(0.10, 0.10, 0.50 - i * 0.01) for i in range(12)}
    closes["FADE"] = series(-0.2, -0.1, 3.0)                                # top score, 3m and 6m both negative
    closes["LOW"] = [200.0] * 252 + [100.0]                                 # below its 200-day
    t = M.top10(closes, funds=set(), desk_rows={}, light_colour="GREEN", lists=[])
    assert len(t["rows"]) == 10 and all(not r["fading"] for r in t["rows"]) and "FADE" not in [r["symbol"] for r in t["rows"]]
    assert t["rows"][0]["rank"] == 2 and t["rows"][-1]["rank"] == 11        # the engine's ranks are kept
    f = {r["symbol"]: r for r in t["fading"]}
    assert f["FADE"]["rank"] == 1 and "3- and 6-month returns both negative" in f["FADE"]["fading_why"]
    assert "LOW" not in f                                                   # ranks below the ten shown: not listed
    assert M.momentum_row("LOW", closes["LOW"])["fading_why"].startswith("below its 200-day")
