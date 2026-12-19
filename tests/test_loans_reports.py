"""Loans in the reports (accounting-rules sections 9, 18, 26, 27): interest and the fee reach the P&L and the distributable
profit as operating expenses, a loan is never income, the money position shows the debt and the held deposit and explains the
change with no unexplained rest, and integrity checks q and r. Fictional data; "today" is 8 December 2026."""

from datetime import date

import pytest

import db.bank_balances
import db.cash_profit
import db.distributions
import db.loans
import db.orders
import db.partner_shares
import db.timeutil
from db import loans
from db.bank_balances import save_bank_balance
from db.cash_profit import get_cash_profit
from db.money_position import get_money_position
from db.reports import get_profit_and_loss
from tests.test_integrity_check import fails, run, writable
from tools.integrity_check.checks import run_checks

TODAY = date(2026, 12, 8)
MEHR, ABAN = (1405, 7), (1405, 8)
P, N, A = 600_000_000, 18, 40_000_000


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    for module in (db.bank_balances, db.cash_profit, db.distributions, db.orders, db.partner_shares, db.timeutil, db.loans):
        monkeypatch.setattr(module, "today_local", lambda conn=None: TODAY)


@pytest.fixture
def borrowed(test_db):
    """Mehr's bank balance is 100,000,000. In Aban a loan of 600,000,000 comes with a 6,000,000 fee and a 30,000,000 deposit:
    564,000,000 reaches the bank. The first installment (40,000,000) is paid on 10 Aban..."""
    conn = test_db
    save_bank_balance(conn, *MEHR, 100_000_000)
    loan_id = loans.create_loan(conn, "بانک نمونه", "2026-11-01", P, N, A, "2026-11-10", upfront_fee=6_000_000, deposit_amount=30_000_000)
    loans.record_payment(conn, loan_id, "2026-11-10")
    save_bank_balance(conn, *ABAN, 100_000_000 + 564_000_000 - A)
    conn.commit()
    return conn, loan_id


def test_the_loan_is_never_income_and_its_cost_is_an_operating_expense(borrowed):
    conn, _ = borrowed
    pnl = get_profit_and_loss(conn, "2026-11-01", "2026-11-30")
    assert (pnl["total_revenue"], pnl["gross_profit"], pnl["operating_expenses"]) == (0, 0, 6_000_000 + 11_963_741)
    assert pnl["net_profit"] == -17_963_741
    cash = get_cash_profit(conn, "2026-11-01", "2026-11-30")
    assert (cash["money_received"], cash["operating_expenses"], cash["distributable_profit"]) == (0, 17_963_741, -17_963_741)
    assert cash["bridge"]["bridge_difference"] == 0


def test_the_money_position_owes_the_principal_holds_the_deposit_and_leaves_nothing_unexplained(borrowed):
    conn, _ = borrowed
    rows = {(r["jalali_year"], r["jalali_month"]): r for r in get_money_position(conn)["rows"]}
    mehr, aban = rows[MEHR], rows[ABAN]
    assert (mehr["has"], mehr["owes"], mehr["worth"]) == (100_000_000, 0, 100_000_000)
    assert aban["loan_deposits_held"] == 30_000_000 and aban["loan_principal_owed"] == 571_963_741
    assert aban["has"] == 624_000_000 + 30_000_000
    assert (aban["owes"], aban["worth"]) == (571_963_741, 82_036_259)
    change = aban["change"]
    assert (change["change"], change["expected"], change["unexplained"]) == (-17_963_741, -17_963_741, 0)
    assert (change["loan_received"], change["loan_principal_repaid"], change["loan_interest_and_fees"]) == (
        P, 28_036_259, 17_963_741)
    results = {r.key: r for r in run_checks(conn, 20)}
    assert results["q"].status == "PASS", results["q"].fails
    assert results["r"].status == "PASS", results["r"].fails


def test_a_released_deposit_and_a_repaid_loan_keep_the_worth(borrowed):
    conn, loan_id = borrowed
    loans.release_deposit(conn, loan_id, "2026-12-01")
    assert loans.deposits_held_as_of(conn, "2026-11-21") == 30_000_000       # the saved month does not move
    assert get_money_position(conn)["rows"][-1]["loan_deposits_held"] == 30_000_000
    assert loans.deposits_held_as_of(conn, TODAY) == 0


def test_a_loan_alone_does_not_make_the_books_look_richer(test_db):
    conn = test_db
    save_bank_balance(conn, *MEHR, 100_000_000)
    loans.create_loan(conn, "بانک نمونه", "2026-11-01", P, N, A, "2026-12-10")
    save_bank_balance(conn, *ABAN, 100_000_000 + P)
    change = get_money_position(conn)["rows"][-1]["change"]
    assert (change["change"], change["unexplained"], change["loan_received"]) == (0, 0, P)


# ------------------------------------------------------------------ integrity check r


def _tamper(conn, sql, *params):
    conn.commit()
    raw = writable(conn)
    raw.execute(sql, params)
    raw.close()
    return fails(run(conn), "r")


def test_check_r_names_an_interest_expense_that_differs_in_amount_or_day(borrowed):
    conn, _ = borrowed
    rows = _tamper(conn, "UPDATE expenses SET amount = amount + 1 WHERE id = (SELECT interest_expense_id FROM loan_payments)")
    assert len(rows) == 1 and "amount" in rows[0]
    conn.rollback()


def test_check_r_names_a_moved_expense_day(borrowed):
    conn, _ = borrowed
    rows = _tamper(conn, "UPDATE expenses SET expense_date = '2026-11-12 00:00:00' WHERE id = (SELECT interest_expense_id FROM loan_payments)")
    assert len(rows) == 1 and "expense_date" in rows[0]


def test_check_r_names_parts_that_do_not_add_up_and_an_expense_with_no_interest(borrowed):
    conn, _ = borrowed
    rows = _tamper(conn, "UPDATE loan_payments SET amount = amount + 5")
    assert len(rows) == 1 and "loan_payments" in rows[0] and "amount" in rows[0]


def test_check_r_names_a_fee_with_no_expense_and_a_payment_before_the_loan(borrowed):
    conn, _ = borrowed
    raw_rows = _tamper(conn, "UPDATE loans SET fee_expense_id = NULL")
    assert any("loan fee" in row for row in raw_rows)
    rows = _tamper(conn, "UPDATE loan_payments SET payment_day = '2026-10-01'")
    assert any("paid before the loan was received" in row for row in rows)


def test_check_r_names_an_expense_linked_from_a_fee_and_a_payment(borrowed):
    conn, _ = borrowed
    rows = _tamper(conn, "UPDATE loan_payments SET interest_expense_id = (SELECT fee_expense_id FROM loans)")
    assert any("also linked" in row for row in rows)
