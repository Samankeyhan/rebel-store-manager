"""The repayment schedule of a loan (accounting-rules section 27), pure functions. The worked example is 60,000,000 Toman
(600,000,000 Rial) in 18 installments of 4,000,000 Toman (40,000,000 Rial): total interest exactly 120,000,000 Rial."""

from datetime import date
from decimal import Decimal

import pytest

from db import jalali, loan_schedule as ls
from db.errors import ValidationError

P, N, A = 600_000_000, 18, 40_000_000
FIRST = date(2026, 12, 22)


def test_the_implied_rate_is_about_2_percent_a_month_and_is_the_same_every_time():
    rate = ls.implied_monthly_rate(P, N, A)
    assert Decimal("0.0199395686") < rate < Decimal("0.0199395687")
    assert ls.implied_monthly_rate(P, N, A) == rate
    assert ls.implied_annual_rate_bps(rate) == 2393  # 23.93 % a year, nominal


def test_the_worked_example_adds_up_exactly_and_matches_the_hand_table():
    rate = ls.implied_monthly_rate(P, N, A)
    rows = ls.project(P, rate, N, A, 1, FIRST)
    assert len(rows) == 18
    assert sum(r["interest"] for r in rows) == ls.total_interest(P, N, A) == 120_000_000
    assert sum(r["principal"] for r in rows) == P
    assert all(r["amount"] == A for r in rows)
    assert (rows[0]["interest"], rows[0]["principal"], rows[0]["remaining_after"]) == (11_963_741, 28_036_259, 571_963_741)
    assert (rows[1]["interest"], rows[1]["remaining_after"]) == (11_404_710, 543_368_451)
    assert (rows[8]["interest"], rows[8]["principal"]) == (7_166_621, 32_833_379)
    assert (rows[16]["interest"], rows[16]["principal"]) == (1_548_693, 38_451_307)


def test_the_final_installment_takes_the_remainder():
    rows = ls.project(P, ls.implied_monthly_rate(P, N, A), N, A, 1, FIRST)
    assert (rows[-1]["interest"], rows[-1]["principal"], rows[-1]["amount"], rows[-1]["remaining_after"]) == (
        781_990, 39_218_010, A, 0)


def test_interest_is_rounded_half_even_to_the_rial():
    rate = Decimal("0.5")
    assert ls.interest_for(5, rate) == 2    # 2.5 -> 2
    assert ls.interest_for(7, rate) == 4    # 3.5 -> 4
    assert ls.interest_for(3, Decimal("0.5")) == 2  # 1.5 -> 2


def test_a_loan_with_no_interest_repays_the_principal_in_equal_parts():
    rate = ls.implied_monthly_rate(120, 4, 30)
    assert rate == 0
    rows = ls.project(120, rate, 4, 30, 1, FIRST)
    assert [(r["interest"], r["principal"]) for r in rows] == [(0, 30)] * 4


def test_one_installment():
    rate = ls.implied_monthly_rate(1000, 1, 1100)
    (row,) = ls.project(1000, rate, 1, 1100, 1, FIRST)
    assert (row["principal"], row["interest"], row["amount"]) == (1000, 100, 1100)


def test_terms_that_repay_less_than_the_principal_are_refused():
    with pytest.raises(ValidationError):
        ls.check_terms(1000, 3, 300)
    with pytest.raises(ValidationError):
        ls.check_terms(1000, 0, 300)
    with pytest.raises(ValidationError):
        ls.check_terms(1000, 361, 300)


def test_an_extra_repayment_shortens_the_term_and_the_last_installment_is_smaller():
    rate = ls.implied_monthly_rate(P, N, A)
    rows = ls.project(P, rate, N, A, 1, FIRST)
    after_six = rows[5]["remaining_after"]
    assert after_six == 423_170_686
    rest = ls.project(after_six - 100_000_000, rate, N, A, 7, FIRST)
    assert len(rest) == 9 and rest[0]["number"] == 7 and rest[-1]["number"] == 15
    assert (rest[-1]["interest"], rest[-1]["principal"]) == (702_293, 35_221_070)
    assert rest[-1]["amount"] < A
    interest = sum(r["interest"] for r in rows[:6]) + sum(r["interest"] for r in rest)
    assert interest == 95_923_363   # 24,076,637 Rial less than the plan


def test_split_for_an_amount_never_repays_more_than_is_owed():
    rate = ls.implied_monthly_rate(P, N, A)
    assert ls.split_for_amount(P, A, rate) == (28_036_259, 11_963_741)
    assert ls.split_for_amount(1000, 5000, rate) == (1000, 4000)   # the surplus is interest
    assert ls.split_for_amount(P, 100, rate) == (0, 100)           # less than the interest: all interest


def test_due_days_keep_the_day_of_month_and_stop_at_the_month_end():
    first = jalali.to_gregorian(1405, 6, 31)  # 31 Shahrivar
    days = [jalali.to_jalali(ls.due_day(first, k)) for k in range(0, 9)]
    assert days[0] == (1405, 6, 31)
    assert days[1] == (1405, 7, 30)                      # Mehr has 30 days
    assert days[2] == (1405, 8, 30) and days[5] == (1405, 11, 30)
    assert days[6] == (1405, 12, jalali.month_length(1405, 12))   # Esfand: 29 in a normal year
    assert days[7] == (1406, 1, 31)                      # Farvardin has 31 again
    assert jalali.month_length(1405, 12) == 29
    assert jalali.to_jalali(ls.due_day(jalali.to_gregorian(1403, 11, 30), 1)) == (1403, 12, 30)  # 1403 is a leap year
    assert jalali.to_jalali(ls.due_day(jalali.to_gregorian(1404, 11, 30), 1)) == (1404, 12, 29)


def test_a_year_boundary_is_crossed_without_drift():
    first = jalali.to_gregorian(1405, 11, 15)
    assert [jalali.to_jalali(ls.due_day(first, k)) for k in (0, 1, 2, 3)] == [
        (1405, 11, 15), (1405, 12, 15), (1406, 1, 15), (1406, 2, 15)]
