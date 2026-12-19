"""Loans (accounting-rules section 27): the contract, the up-front fee and deposit, payments split into principal and interest,
the linked expense that follows each interest part, the closed-day rules and the audit trail. Fictional data; "today" is
25 December 2026 (4 Dey 1405). The example: 600,000,000 Rial in 18 installments of 40,000,000."""

from datetime import date

import pytest

from db import loans
from db.audit import list_audit_log
from db.closings import close_period
from db.errors import ConflictError, ErrorCode, NotFoundError, ValidationError
from db.expenses import delete_expense, get_expense, get_total_expenses, list_expenses, update_expense
from db.partners import add_partner
from db.period_lock import closing_for_day

TODAY = date(2026, 12, 25)
P, N, A = 600_000_000, 18, 40_000_000


@pytest.fixture(autouse=True)
def _today(monkeypatch):
    monkeypatch.setattr("db.timeutil.today_local", lambda conn=None: TODAY)
    monkeypatch.setattr("db.loans.today_local", lambda conn=None: TODAY)


def _loan(conn, **overrides):
    terms = dict(lender="بانک نمونه", received_day="2026-12-01", principal=P, installment_count=N, installment_amount=A,
                 first_due_day="2026-12-22")
    terms.update(overrides)
    return loans.create_loan(conn, **terms)


def _category(conn):
    return loans.loan_category_id(conn)


# ------------------------------------------------------------------ the contract


def test_a_loan_is_a_debt_it_makes_no_expense_and_no_profit(test_db):
    loan_id = _loan(test_db)
    loan = loans.get_loan(test_db, loan_id)
    assert (loan["principal"], loan["received_into_bank"], loan["remaining_principal"], loan["status"]) == (P, P, P, "OPEN")
    assert loan["total_interest"] == 120_000_000 and loan["implied_annual_rate_bps"] == 2393
    assert get_total_expenses(test_db) == 0
    assert len(loan["schedule"]) == 18 and loan["schedule"][0]["status"] == "OVERDUE"   # 22 Dec has passed
    assert loans.remaining_principal_as_of(test_db, "2026-11-30") == 0
    assert loans.remaining_principal_as_of(test_db, "2026-12-01") == P


def test_the_up_front_fee_is_an_expense_on_the_received_day_and_the_deposit_is_not(test_db):
    loan_id = _loan(test_db, upfront_fee=6_000_000, deposit_amount=30_000_000)
    loan = loans.get_loan(test_db, loan_id)
    assert loan["received_into_bank"] == 564_000_000
    (expense,) = list_expenses(test_db)
    assert (expense["amount"], expense["expense_category_id"], expense["loan_id"]) == (6_000_000, _category(test_db), loan_id)
    assert expense["category_name"] == "سود و کارمزد وام"
    assert get_total_expenses(test_db, "2026-12-01", "2026-12-01") == 6_000_000   # the deposit adds nothing
    assert loans.deposits_held_as_of(test_db, "2026-12-01") == 30_000_000
    assert loans.deposits_held_as_of(test_db, "2026-11-30") == 0
    loans.release_deposit(test_db, loan_id, "2026-12-20")
    assert loans.deposits_held_as_of(test_db, "2026-12-19") == 30_000_000
    assert loans.deposits_held_as_of(test_db, "2026-12-20") == 0
    assert loans.get_loan(test_db, loan_id)["deposit_held"] == 0
    assert get_total_expenses(test_db) == 6_000_000
    loans.release_deposit(test_db, loan_id, None)
    assert loans.get_loan(test_db, loan_id)["deposit_held"] == 30_000_000


def test_bad_terms_are_refused(test_db):
    for overrides, field in (
        ({"lender": "  "}, "lender"), ({"principal": 0}, "principal"), ({"installment_count": 0}, "installment_count"),
        ({"installment_amount": 1_000_000}, "installment_amount"),                 # repays less than lent
        ({"upfront_fee": 400_000_000, "deposit_amount": 200_000_000}, "upfront_fee"),
        ({"first_due_day": "2026-11-30"}, "first_due_day"), ({"received_day": "2027-01-01", "first_due_day": "2027-02-01"}, "received_day"),
    ):
        with pytest.raises((ValidationError, ConflictError)) as exc:
            _loan(test_db, **overrides)
        assert exc.value.field == field or exc.value.code == ErrorCode.DATE_IN_FUTURE
    assert test_db.execute("SELECT COUNT(*) FROM loans").fetchone()[0] == 0


def test_a_loan_can_be_deleted_only_with_no_payments_and_takes_its_fee_with_it(test_db):
    loan_id = _loan(test_db, upfront_fee=6_000_000)
    paid = _loan(test_db)
    loans.record_payment(test_db, paid, "2026-12-22")
    with pytest.raises(ConflictError) as exc:
        loans.delete_loan(test_db, paid)
    assert exc.value.code == ErrorCode.LOAN_HAS_PAYMENTS
    loans.delete_loan(test_db, loan_id)
    assert list_expenses(test_db) == [] or all(e["loan_id"] != loan_id for e in list_expenses(test_db))
    assert get_total_expenses(test_db) == 0 + loans.get_loan(test_db, paid)["interest_paid"]
    with pytest.raises(NotFoundError):
        loans.get_loan(test_db, loan_id)


def test_terms_change_only_while_there_are_no_payments(test_db):
    loan_id = _loan(test_db, upfront_fee=6_000_000)
    loans.update_loan(test_db, loan_id, upfront_fee=7_000_000, lender="بانک دیگر")
    assert get_total_expenses(test_db) == 7_000_000
    assert list_expenses(test_db)[0]["description"] == "کارمزد وام بانک دیگر"
    loans.update_loan(test_db, loan_id, upfront_fee=0)
    assert get_total_expenses(test_db) == 0
    loans.record_payment(test_db, loan_id, "2026-12-22")
    loans.update_loan(test_db, loan_id, lender="بانک سوم", note="n", rate_bps=2400)   # always allowed
    with pytest.raises(ConflictError) as exc:
        loans.update_loan(test_db, loan_id, installment_amount=A + 1)
    assert exc.value.code == ErrorCode.LOAN_HAS_PAYMENTS


# ------------------------------------------------------------------ payments


def test_one_click_pays_the_next_installment_and_its_interest_becomes_an_expense(test_db):
    loan_id = _loan(test_db)
    suggestion = loans.suggest_payment(test_db, loan_id)
    assert (suggestion["number"], suggestion["amount"], suggestion["principal_part"], suggestion["interest_part"]) == (
        1, A, 28_036_259, 11_963_741)
    assert suggestion["payment_day"] == "2026-12-22"
    payment_id = loans.record_payment(test_db, loan_id, "2026-12-22")
    payment = loans.get_payment(test_db, payment_id)
    assert (payment["amount"], payment["principal_part"], payment["interest_part"]) == (A, 28_036_259, 11_963_741)
    (expense,) = list_expenses(test_db)
    assert (expense["amount"], expense["loan_id"], expense["id"]) == (11_963_741, loan_id, payment["interest_expense_id"])
    loan = loans.get_loan(test_db, loan_id)
    assert (loan["remaining_principal"], loan["installments_paid"], loan["interest_paid"]) == (571_963_741, 1, 11_963_741)
    assert [r["status"] for r in loan["schedule"][:2]] == ["PAID", "FUTURE"]
    assert loan["next_due"]["number"] == 2 and loan["next_due"]["interest"] == 11_404_710
    assert get_total_expenses(test_db) == 11_963_741      # the principal part is not an expense


def test_paying_every_installment_repays_the_loan_with_exactly_the_contract_interest(test_db):
    loan_id = _loan(test_db, first_due_day="2026-01-05", received_day="2025-12-01")
    for row in loans.get_loan(test_db, loan_id)["schedule"]:
        if date.fromisoformat(row["due_day"]) <= TODAY:
            loans.record_payment(test_db, loan_id, row["due_day"])
    loan = loans.get_loan(test_db, loan_id)
    paid = loan["installments_paid"]
    assert paid == 12                       # Dey 1404 .. 1405 months due by today
    for _ in range(N - paid):
        loans.record_payment(test_db, loan_id, "2026-12-25")
    loan = loans.get_loan(test_db, loan_id)
    assert (loan["status"], loan["remaining_principal"], loan["interest_paid"], loan["total_paid"]) == (
        "PAID_OFF", 0, 120_000_000, N * A)
    assert loan["next_due"] is None and get_total_expenses(test_db) == 120_000_000


def test_an_early_repayment_of_principal_is_not_an_expense_and_shortens_the_term(test_db):
    loan_id = _loan(test_db, first_due_day="2026-07-05", received_day="2026-06-01")
    for _ in range(6):
        loans.record_payment(test_db, loan_id, "2026-12-01")
    before = get_total_expenses(test_db)
    assert loans.get_loan(test_db, loan_id)["remaining_principal"] == 423_170_686
    extra = loans.record_payment(test_db, loan_id, "2026-12-02", kind="EXTRA", amount=100_000_000)
    payment = loans.get_payment(test_db, extra)
    assert (payment["principal_part"], payment["interest_part"], payment["interest_expense_id"]) == (100_000_000, 0, None)
    assert get_total_expenses(test_db) == before
    loan = loans.get_loan(test_db, loan_id)
    assert loan["installments_paid"] == 6 and loan["remaining_principal"] == 323_170_686
    rest = [r for r in loan["schedule"] if r["status"] != "PAID"]
    assert len(rest) == 9 and rest[-1]["amount"] < A and rest[-1]["remaining_after"] == 0
    assert loan["interest_paid"] + sum(r["interest"] for r in rest) == 95_923_363


def test_a_split_typed_by_hand_is_accepted_and_the_rows_after_it_are_derived_again(test_db):
    loan_id = _loan(test_db)
    payment_id = loans.record_payment(test_db, loan_id, "2026-12-22", principal_part=28_000_000, interest_part=12_000_000)
    payment = loans.get_payment(test_db, payment_id)
    assert (payment["amount"], payment["principal_part"], payment["interest_part"]) == (A, 28_000_000, 12_000_000)
    assert list_expenses(test_db)[0]["amount"] == 12_000_000
    loan = loans.get_loan(test_db, loan_id)
    assert loan["remaining_principal"] == 572_000_000
    second = loan["schedule"][1]
    assert second["interest"] == 11_404_800 + 0 or second["interest"] == loans.loan_schedule.interest_for(
        572_000_000, loans.loan_schedule.implied_monthly_rate(P, N, A))
    assert sum(r["principal"] for r in loan["schedule"]) == P and loan["schedule"][-1]["remaining_after"] == 0
    # the bank's number can also be corrected later
    loans.update_payment(test_db, payment_id, principal_part=27_900_000, interest_part=12_100_000)
    assert list_expenses(test_db)[0]["amount"] == 12_100_000
    assert loans.get_loan(test_db, loan_id)["remaining_principal"] == 572_100_000


def test_refusals_for_a_payment(test_db):
    loan_id = _loan(test_db)
    with pytest.raises(ConflictError) as exc:
        loans.record_payment(test_db, loan_id, "2026-11-30")
    assert exc.value.code == ErrorCode.LOAN_PAYMENT_BEFORE_RECEIVED
    with pytest.raises(ValidationError) as exc:
        loans.record_payment(test_db, loan_id, "2026-12-26")
    assert exc.value.code == ErrorCode.DATE_IN_FUTURE
    with pytest.raises(ConflictError) as exc:
        loans.record_payment(test_db, loan_id, "2026-12-22", kind="EXTRA", amount=P + 1)
    assert exc.value.code == ErrorCode.LOAN_PRINCIPAL_EXCEEDED and exc.value.details["remaining"] == P
    with pytest.raises(ValidationError):
        loans.record_payment(test_db, loan_id, "2026-12-22", kind="EXTRA")                 # an extra needs an amount
    with pytest.raises(ValidationError):
        loans.record_payment(test_db, loan_id, "2026-12-22", amount=5, principal_part=1, interest_part=1)
    assert test_db.execute("SELECT COUNT(*) FROM loan_payments").fetchone()[0] == 0


def test_editing_a_payment_moves_its_expense_and_zero_interest_removes_it(test_db):
    loan_id = _loan(test_db)
    payment_id = loans.record_payment(test_db, loan_id, "2026-12-22")
    expense_id = loans.get_payment(test_db, payment_id)["interest_expense_id"]
    loans.update_payment(test_db, payment_id, payment_day="2026-12-23", interest_part=11_000_000, principal_part=29_000_000)
    expense = get_expense(test_db, expense_id)
    assert expense["amount"] == 11_000_000 and expense["expense_date"][:10] in ("2026-12-22", "2026-12-23")
    assert list_expenses(test_db, start_date="2026-12-23", end_date="2026-12-23")[0]["id"] == expense_id
    loans.update_payment(test_db, payment_id, interest_part=0, principal_part=A)
    assert get_expense(test_db, expense_id) is None
    assert loans.get_payment(test_db, payment_id)["interest_expense_id"] is None
    loans.update_payment(test_db, payment_id, amount=A)             # an amount alone is split at the contract rate again
    assert loans.get_payment(test_db, payment_id)["interest_part"] == 11_963_741
    assert get_total_expenses(test_db) == 11_963_741
    note = loans.update_payment(test_db, payment_id, note="سند ۱۲")
    assert loans.get_payment(test_db, payment_id)["note"] == "سند ۱۲" and note is None


def test_deleting_a_payment_deletes_its_expense(test_db):
    loan_id = _loan(test_db)
    payment_id = loans.record_payment(test_db, loan_id, "2026-12-22")
    loans.delete_payment(test_db, payment_id)
    assert list_expenses(test_db) == [] and loans.get_loan(test_db, loan_id)["remaining_principal"] == P
    with pytest.raises(NotFoundError):
        loans.get_payment(test_db, payment_id)


def test_the_expense_of_a_loan_changes_only_through_the_loan(test_db):
    loan_id = _loan(test_db, upfront_fee=6_000_000)
    payment_id = loans.record_payment(test_db, loan_id, "2026-12-22")
    for expense in list_expenses(test_db):
        for action in (lambda: update_expense(test_db, expense["id"], amount=1), lambda: delete_expense(test_db, expense["id"])):
            with pytest.raises(ConflictError) as exc:
                action()
            assert exc.value.code == ErrorCode.EXPENSE_FROM_LOAN and exc.value.details == {"loan_id": loan_id}
    assert get_total_expenses(test_db) == 6_000_000 + loans.get_payment(test_db, payment_id)["interest_part"]


# ------------------------------------------------------------------ closed days


def _close(conn, period_end):
    add_partner(conn, "Solo", 100.0)
    return close_period(conn, period_end)


def test_a_payment_on_a_closed_day_is_recorded_with_a_warning_but_not_changed_afterwards(test_db):
    loan_id = _loan(test_db, upfront_fee=6_000_000)
    closing_id = _close(test_db, "2026-12-10")
    assert closing_for_day(test_db, "2026-12-05")["id"] == closing_id      # what the screen asks before recording
    payment_id = loans.record_payment(test_db, loan_id, "2026-12-05")     # not refused
    extra_id = loans.record_payment(test_db, loan_id, "2026-12-06", kind="EXTRA", amount=1_000_000)
    for action in (
        lambda: loans.update_payment(test_db, payment_id, interest_part=1, principal_part=A - 1),
        lambda: loans.update_payment(test_db, payment_id, payment_day="2026-12-20"),
        lambda: loans.delete_payment(test_db, payment_id),
    ):
        with pytest.raises(ConflictError) as exc:
            action()
        assert exc.value.code == ErrorCode.PERIOD_CLOSED
    # a payment of principal only changes no profit: never refused
    loans.update_payment(test_db, extra_id, principal_part=2_000_000)
    loans.update_payment(test_db, extra_id, payment_day="2026-12-07")
    loans.delete_payment(test_db, extra_id)
    loans.release_deposit(test_db, loan_id, None)


def test_the_fee_on_a_closed_day_cannot_be_changed_or_deleted(test_db):
    loan_id = _loan(test_db, upfront_fee=6_000_000)
    _close(test_db, "2026-12-10")
    with pytest.raises(ConflictError) as exc:
        loans.update_loan(test_db, loan_id, upfront_fee=5_000_000)
    assert exc.value.code == ErrorCode.PERIOD_CLOSED
    with pytest.raises(ConflictError) as exc:
        loans.delete_loan(test_db, loan_id)
    assert exc.value.code == ErrorCode.PERIOD_CLOSED


# ------------------------------------------------------------------ the reminder, the totals, the audit log


def test_installments_due_within_three_days_or_overdue_are_reminded(test_db):
    soon = _loan(test_db, first_due_day="2026-12-28")      # 3 days ahead
    later = _loan(test_db, lender="دیگر", first_due_day="2026-12-29")
    late = _loan(test_db, lender="معوق", first_due_day="2026-12-20")
    reminders = loans.due_soon(test_db)
    assert [(r["loan_id"], r["overdue"], r["days_left"]) for r in reminders] == [(late, True, -5), (soon, False, 3)]
    assert later not in [r["loan_id"] for r in reminders]
    loans.record_payment(test_db, late, "2026-12-20")      # its next one is a month away
    assert [r["loan_id"] for r in loans.due_soon(test_db)] == [soon]


def test_movement_totals_for_the_money_position(test_db):
    loan_id = _loan(test_db, upfront_fee=6_000_000)
    loans.record_payment(test_db, loan_id, "2026-12-22")
    assert loans.movement_totals(test_db, "2026-12-01", "2026-12-31") == {
        "received": P, "principal_repaid": 28_036_259, "interest_paid": 11_963_741, "fees": 6_000_000}
    assert loans.movement_totals(test_db, "2026-12-02", "2026-12-21") == {
        "received": 0, "principal_repaid": 0, "interest_paid": 0, "fees": 0}


def test_a_payment_and_its_expense_are_one_audited_operation(test_db):
    loan_id = _loan(test_db)
    loans.record_payment(test_db, loan_id, "2026-12-22")
    rows = [r for r in list_audit_log(test_db, operation="record_payment", limit=50)["items"]]
    assert {r["entity_type"] for r in rows} == {"loan_payments", "expenses"}
    assert len({r["op_id"] for r in rows}) == 1
    assert list_audit_log(test_db, operation="create_loan", limit=50)["items"][0]["entity_type"] == "loans"
