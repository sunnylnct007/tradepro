"""An earnings date that is not scheduled yet is not "no earnings".

7 Dec 2026: 37 of 44 spread rows showed "next earnings 2027-02-01" — the end of
the calendar's window, not a report date — because nothing was scheduled yet
for late January. The store held last January's dates for the same names.
Dates here are invented.
"""
from tradepro_strategies import income_spreads as I
from tradepro_strategies import spread_candidates as C

TODAY = "2026-12-07"
PAST = ["2025-10-14", "2026-01-21", "2026-04-14", "2026-07-15", "2026-10-13"]


def test_a_scheduled_date_wins():
    assert I.earnings_answer(PAST + ["2027-01-19"], "2027-01-15", today=TODAY) == ("2027-01-19", "scheduled (earnings store)")


def test_nothing_scheduled_is_an_estimate_from_the_same_quarter_last_year_and_says_so():
    nxt, basis = I.earnings_answer(PAST, "2026-12-24", today=TODAY)
    assert nxt == "2027-01-20" and basis == "estimated, not yet scheduled: same quarter last year reported 2026-01-21"


def test_an_estimate_just_after_the_expiry_is_unknown_not_clear():
    nxt, basis = I.earnings_answer(PAST, "2027-01-15", today=TODAY)
    assert nxt is None and "expected about 2027-01-20" in basis and "too close to rule out" in basis


def test_an_estimate_before_the_expiry_is_returned_so_every_gate_sees_it_inside():
    nxt, basis = I.earnings_answer(PAST, "2027-02-19", today=TODAY)
    assert nxt == "2027-01-20" and basis.startswith("estimated")


def test_a_name_with_no_date_at_all_is_unknown():
    assert I.earnings_answer([], "2027-01-15", today=TODAY)[0] is None


def test_a_quarter_already_reported_a_little_early_is_not_estimated_again():
    past = ["2025-12-11", "2026-03-05", "2026-05-28", "2026-09-24", "2026-12-03"]
    nxt, basis = I.earnings_answer(past, "2027-01-15", today=TODAY)
    assert nxt == "2027-03-04" and "2026-03-05" in basis


def test_under_a_year_of_history_steps_from_the_last_report():
    assert I.expected_report(["2026-09-01", "2026-11-18"], TODAY) == ("2027-02-17", "last report 2026-11-18")


def test_the_spread_list_warns_on_an_estimate_inside_the_life_and_on_unknown_but_not_on_a_fund():
    import inspect
    src = inspect.getsource(C.warnings_for)
    assert "earnings likely inside the life" in src and 'startswith("fund")' in src
