"""The 5-session exit record (GATED_DIP_PAPER_V1 section 5b): same entries, a second exit."""
from tradepro_strategies import shadow_books as SB
from tradepro_strategies import strategy_trades as ST
from tradepro_strategies.signals import mean_reversion as MR


class Rule:
    """A rule that never exits before its time limit, or exits on a named bar."""
    MAX_HOLD = 20

    def __init__(self, exit_on=None, why="target"):
        self.exit_on, self.why = exit_on, why

    def exit_decision(self, c, j, *, fill_price, bars_held):
        if self.exit_on is not None and j == self.exit_on:
            return True, self.why
        return (True, "timeout") if bars_held >= self.MAX_HOLD else (False, None)


def _bars(n=30):
    dates = [f"2027-01-{d:02d}" for d in range(1, n + 1)]
    o = [100.0 + i for i in range(n)]
    c = [100.5 + i for i in range(n)]
    return dates, o, c


def _trade(dates, o, k=3):
    return {"symbol": "AAA", "kind": "sector_stock", "signal_date": dates[k - 1], "entry_date": dates[k], "entry": o[k]}


def test_it_sells_at_the_open_after_the_fifth_session_held():
    dates, o, c = _bars()
    status, row = SB.capped_exit(Rule(), _trade(dates, o), dates, o, c)
    assert status == "closed" and row["exit_why"] == "5 sessions held"
    assert row["exit_date"] == dates[8] and row["exit"] == o[8] and row["sessions"] == 5   # fill bar 3 is session 1
    assert row["entry"] == o[3] and row["signal_date"] == dates[2]


def test_a_live_exit_inside_five_sessions_is_kept_as_it_is():
    dates, o, c = _bars()
    status, row = SB.capped_exit(Rule(exit_on=5, why="stop"), _trade(dates, o), dates, o, c)
    assert status == "closed" and row["exit_why"] == "stop" and row["exit_date"] == dates[6] and row["sessions"] == 3


def test_a_live_exit_on_the_fifth_session_is_named_as_the_live_exit():
    dates, o, c = _bars()
    _, row = SB.capped_exit(Rule(exit_on=7), _trade(dates, o), dates, o, c)
    assert row["exit_why"] == "target" and row["exit_date"] == dates[8]


def test_a_trade_younger_than_five_sessions_is_open_and_marked_at_the_last_close():
    dates, o, c = _bars(6)
    status, row = SB.capped_exit(Rule(), _trade(dates, o), dates, o, c)
    assert status == "open" and row["mark"] == c[-1] and row["mark_date"] == dates[-1] and row["exit_signalled"] is None


def test_the_fifth_close_with_no_next_open_yet_is_open_with_the_exit_signalled():
    dates, o, c = _bars(8)                      # bars 3..7 are the five sessions; bar 8 has not happened
    status, row = SB.capped_exit(Rule(), _trade(dates, o), dates, o, c)
    assert status == "open" and row["exit_signalled"] == "5 sessions held"


def test_a_bar_after_the_exit_changes_nothing():
    dates, o, c = _bars()
    a = SB.capped_exit(Rule(), _trade(dates, o), dates, o, c)
    c2, o2 = list(c), list(o)
    for i in range(9, len(c)):
        c2[i], o2[i] = 1.0, 1.0
    assert SB.capped_exit(Rule(), _trade(dates, o), dates, o2, c2) == a


def test_a_corrupt_exit_open_drops_the_trade():
    dates, o, c = _bars()
    o[8] = 1.0
    assert SB.capped_exit(Rule(), _trade(dates, o), dates, o, c) == ("dropped", None)


def test_the_exit_is_the_live_rules_own_function_and_the_book_is_registered():
    assert SB.DAILY_BOOKS["swing"]["rule"] is MR
    spec = ST.books_spec()
    assert spec[SB.FIVE_SESSION_BOOK][:2] == ("GATED_DIP_PAPER_V1", "2026-12-30")
    assert SB.FIVE_SESSION_BOOK in ST.GATED_BOOKS and (SB.FIVE_SESSION_LIMIT, MR.MAX_HOLD) == (5, 20)


def _row(sym, sig, status, pct, exit_at=None):
    return {"symbol": sym, "signal_date": sig, "status": status, "pct": pct, "exit_at": exit_at}


def test_pairs_under_thirty_give_a_count_only():
    live = [_row("A", "2027-01-04", "closed", 1.0, "x"), _row("B", "2027-01-04", "open", 0.5), _row("C", "2027-01-05", "closed", 2.0)]
    second = [_row("A", "2027-01-04", "closed", 0.4, "x"), _row("B", "2027-01-04", "closed", -1.0, "y")]
    p = ST.pairs(live, second)
    assert p["matched"] == 2 and p["closed_under_both"] == 1 and p["second_closed_live_still_open"] == 1
    assert p["same_exit"] == 1 and p["live_only"] == 1 and "diff_pct" not in p and "count only" in p["note"]


def test_pairs_compare_the_same_trades_only():
    live = [_row(f"S{i}", "2027-01-04", "closed", 1.0, "a") for i in range(40)]
    second = [_row(f"S{i}", "2027-01-04", "closed", 3.0 if i < 10 else 0.0, "b") for i in range(40)]
    p = ST.pairs(live, second)
    assert p["closed_under_both"] == 40 and p["signal_dates"] == 1
    assert (p["live_avg_pct"], p["second_avg_pct"], p["diff_pct"]) == (1.0, 0.75, -0.25)
    assert p["second_better_pct"] == 25.0 and p["second_worse_pct"] == 75.0
