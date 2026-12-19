"""Loans («وام‌ها», docs/accounting-rules.md section 27). A loan is a DEBT, never income or profit.
`loans` holds the contract (principal, up-front fee, held deposit, installments, first due day); `loan_payments` each payment split
into a principal part (lowers the debt, not an expense) and an interest part. The interest part and the up-front fee are real rows
in `expenses` (category «سود و کارمزد وام», id in settings `loan_expense_category_id`), linked from the loan side
(`interest_expense_id`, `fee_expense_id`) and read-only in the expense module (EXPENSE_FROM_LOAN), so the P&L, distributable
profit, reports and closings need no special case. A held deposit (سپرده) is an asset until released, never an expense.
The schedule is computed on read (`db/loan_schedule.py`) from the integers and the payments, never stored: installment k is paid by
the k-th INSTALLMENT payment (in payment day, id order), every later row is derived again from what is still owed.
Closed days (section 11): recording is never refused (the screens warn); editing or deleting a payment with interest, or a loan's
fee, on a closed day is refused (PERIOD_CLOSED); a principal-only payment and a deposit release change no profit and are never refused."""

import sqlite3
from datetime import date, timedelta

from db import loan_schedule
from db.audit import audited
from db.connection import transaction
from db.costing import check_money
from db.errors import ConflictError, ErrorCode, NotFoundError, ValidationError
from db.expenses import add_expense, delete_loan_expense, update_loan_expense
from db.period_lock import refuse_closed_day
from db.timeutil import parse_calendar_date, refuse_future_day, today_local

KINDS = ("INSTALLMENT", "EXTRA")
DUE_SOON_DAYS = 3
_TERM_FIELDS = (
    "received_day", "principal", "upfront_fee", "deposit_amount", "installment_count", "installment_amount", "first_due_day",
)
_FREE_FIELDS = ("lender", "note", "rate_bps")


# ----------------------------------------------------------------------------- helpers


def loan_category_id(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT value FROM settings WHERE key = 'loan_expense_category_id'").fetchone()
    if row is None:
        raise NotFoundError("The loan expense category is missing (migration 020)")
    return int(row[0])


def _loan_row(conn: sqlite3.Connection, loan_id: int) -> dict:
    row = conn.execute("SELECT * FROM loans WHERE id = ?", (loan_id,)).fetchone()
    if row is None:
        raise NotFoundError(f"Loan with id {loan_id} does not exist")
    return dict(row)


def _payment_rows(conn: sqlite3.Connection, loan_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM loan_payments WHERE loan_id = ? ORDER BY payment_day, id", (loan_id,)
    ).fetchall()
    return [dict(r) for r in rows]


def _day(value, field: str) -> date:
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        raise ValidationError(f"{field} must be a day", field=field)
    try:
        return parse_calendar_date(value)
    except ValueError as exc:
        raise ValidationError(f"{field}: {exc}", field=field) from exc


def _money(value, field: str, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(f"{field} must be a whole number of Rial", field=field)
    check_money(value, field)
    if value < minimum:
        raise ValidationError(f"{field} must be at least {minimum}", field=field)
    return value


def _lender(value) -> str:
    text = " ".join(str(value or "").split())
    if not text:
        raise ValidationError("lender is required", field="lender")
    if len(text) > 120:
        raise ValidationError("lender is too long", field="lender")
    return text


def _check_terms(terms: dict) -> None:
    check_terms = loan_schedule.check_terms
    _money(terms["principal"], "principal", 1)
    _money(terms["upfront_fee"], "upfront_fee")
    _money(terms["deposit_amount"], "deposit_amount")
    _money(terms["installment_amount"], "installment_amount", 1)
    check_terms(terms["principal"], terms["installment_count"], terms["installment_amount"])
    if terms["upfront_fee"] + terms["deposit_amount"] >= terms["principal"]:
        raise ValidationError("the fee and the deposit must be less than the principal", field="upfront_fee")
    received, first_due = _day(terms["received_day"], "received_day"), _day(terms["first_due_day"], "first_due_day")
    if first_due < received:
        raise ValidationError("the first due day is before the day the loan was received", field="first_due_day")
    if terms.get("rate_bps") is not None and not (isinstance(terms["rate_bps"], int) and 0 <= terms["rate_bps"] <= 100000):
        raise ValidationError("rate_bps must be 0..100000", field="rate_bps")


def _fee_description(lender: str) -> str:
    return f"کارمزد وام {lender}"


def _interest_description(lender: str) -> str:
    return f"سود وام {lender}"


def _refuse_has_payments(loan_id: int, count: int) -> None:
    raise ConflictError(
        f"Loan {loan_id} has {count} payment(s); the terms cannot change",
        code=ErrorCode.LOAN_HAS_PAYMENTS,
        details={"loan_id": loan_id, "payment_count": count},
    )


# ----------------------------------------------------------------------------- reading


def preview_terms(
    principal: int,
    installment_count: int,
    installment_amount: int,
    first_due_day: str,
    upfront_fee: int = 0,
    deposit_amount: int = 0,
    received_day: str | None = None,
) -> dict:
    """What the terms mean, nothing written: the money that reaches the bank, the total interest (exactly count × installment −
    principal), the implied rate and the whole schedule from a fresh start."""
    first_due = _day(first_due_day, "first_due_day")
    _check_terms(
        {
            "principal": principal, "upfront_fee": upfront_fee, "deposit_amount": deposit_amount,
            "installment_count": installment_count, "installment_amount": installment_amount,
            "received_day": received_day or first_due.isoformat(), "first_due_day": first_due.isoformat(),
        }
    )
    rate = loan_schedule.implied_monthly_rate(principal, installment_count, installment_amount)
    rows = loan_schedule.project(principal, rate, installment_count, installment_amount, 1, first_due)
    return {
        "principal": principal,
        "received_into_bank": principal - upfront_fee - deposit_amount,
        "total_interest": loan_schedule.total_interest(principal, installment_count, installment_amount),
        "total_to_repay": installment_count * installment_amount,
        "implied_annual_rate_bps": loan_schedule.implied_annual_rate_bps(rate),
        "schedule": [
            {**r, "due_day": r["due_day"].isoformat(), "status": "FUTURE", "paid_day": None, "payment_id": None} for r in rows
        ],
    }


def _build(loan: dict, payments: list[dict], today: date) -> dict:
    """The derived figures and the schedule of one loan."""
    rate = loan_schedule.implied_monthly_rate(loan["principal"], loan["installment_count"], loan["installment_amount"])
    first_due = date.fromisoformat(loan["first_due_day"])
    remaining = loan["principal"]
    paid_rows: list[dict] = []
    for payment in payments:
        remaining -= payment["principal_part"]
        if payment["kind"] == "INSTALLMENT":
            number = len(paid_rows) + 1
            paid_rows.append(
                {
                    "number": number,
                    "due_day": loan_schedule.due_day(first_due, number - 1),
                    "amount": payment["amount"],
                    "interest": payment["interest_part"],
                    "principal": payment["principal_part"],
                    "remaining_after": remaining,
                    "status": "PAID",
                    "paid_day": payment["payment_day"],
                    "payment_id": payment["id"],
                }
            )
    future = loan_schedule.project(
        remaining, rate, loan["installment_count"], loan["installment_amount"], len(paid_rows) + 1, first_due
    )
    soon = today + timedelta(days=DUE_SOON_DAYS)
    rows = list(paid_rows)
    for row in future:
        status = "OVERDUE" if row["due_day"] < today else ("DUE_SOON" if row["due_day"] <= soon else "FUTURE")
        rows.append({**row, "status": status, "paid_day": None, "payment_id": None})
    for row in rows:
        row["due_day"] = row["due_day"].isoformat()
    principal_paid = sum(p["principal_part"] for p in payments)
    next_row = next((r for r in rows if r["status"] != "PAID"), None)
    return {
        **loan,
        "received_into_bank": loan["principal"] - loan["upfront_fee"] - loan["deposit_amount"],
        "total_interest": loan_schedule.total_interest(loan["principal"], loan["installment_count"], loan["installment_amount"]),
        "implied_annual_rate_bps": loan_schedule.implied_annual_rate_bps(rate),
        "principal_paid": principal_paid,
        "interest_paid": sum(p["interest_part"] for p in payments),
        "total_paid": sum(p["amount"] for p in payments),
        "remaining_principal": loan["principal"] - principal_paid,
        "deposit_held": loan["deposit_amount"] if loan["deposit_released_day"] is None else 0,
        "installments_paid": len(paid_rows),
        "payment_count": len(payments),
        "status": "PAID_OFF" if loan["principal"] - principal_paid == 0 else "OPEN",
        "next_due": next_row,
        "schedule": rows,
        "payments": [dict(p) for p in payments],
    }


def get_loan(conn: sqlite3.Connection, loan_id: int) -> dict:
    """The loan with its derived figures, the schedule (paid rows as paid, the rest derived from what is still owed) and the
    payments, oldest first."""
    return _build(_loan_row(conn, loan_id), _payment_rows(conn, loan_id), today_local(conn))


def list_loans(conn: sqlite3.Connection) -> list[dict]:
    """Every loan, newest first, without the schedule and payments (the `next_due` row is there)."""
    today = today_local(conn)
    rows = conn.execute("SELECT * FROM loans ORDER BY received_day DESC, id DESC").fetchall()
    out = []
    for row in rows:
        built = _build(dict(row), _payment_rows(conn, row["id"]), today)
        built.pop("schedule")
        built.pop("payments")
        out.append(built)
    return out


def suggest_payment(
    conn: sqlite3.Connection, loan_id: int, kind: str = "INSTALLMENT", amount: int | None = None, day: str | None = None
) -> dict:
    """What recording a payment would write, nothing written: INSTALLMENT with no amount = the next installment as scheduled; with
    an amount = that amount split at the contract rate; EXTRA = all principal. `day` defaults to the next due day, or today
    when that is still ahead."""
    if kind not in KINDS:
        raise ValidationError(f"kind must be one of {KINDS}", field="kind")
    loan = get_loan(conn, loan_id)
    remaining = loan["remaining_principal"]
    today = today_local(conn)
    nxt = loan["next_due"]
    if day is None:
        due = date.fromisoformat(nxt["due_day"]) if nxt is not None and kind == "INSTALLMENT" else today
        day_value = min(due, today)
    else:
        day_value = _day(day, "payment_day")
    rate = loan_schedule.implied_monthly_rate(loan["principal"], loan["installment_count"], loan["installment_amount"])
    if kind == "EXTRA":
        pay = remaining if amount is None else _money(amount, "amount", 1)
        principal_part, interest_part = min(pay, remaining), 0
        pay = principal_part
    elif amount is None:
        if nxt is None:
            raise ValidationError("the loan is paid off", field="amount")
        pay, principal_part, interest_part = nxt["amount"], nxt["principal"], nxt["interest"]
    else:
        pay = _money(amount, "amount", 1)
        principal_part, interest_part = loan_schedule.split_for_amount(remaining, pay, rate)
    return {
        "loan_id": loan_id,
        "kind": kind,
        "payment_day": day_value.isoformat(),
        "number": nxt["number"] if kind == "INSTALLMENT" and nxt is not None else None,
        "amount": pay,
        "principal_part": principal_part,
        "interest_part": interest_part,
        "remaining_principal": remaining,
        "remaining_after": remaining - principal_part,
    }


def remaining_principal_as_of(conn: sqlite3.Connection, day: date | str) -> int:
    """What is still owed on loans on a local day: Σ over loans received on or before it of principal − principal parts paid by it."""
    iso = day.isoformat() if isinstance(day, date) else day
    row = conn.execute(
        """
        SELECT COALESCE(SUM(l.principal), 0)
             - COALESCE((SELECT SUM(p.principal_part) FROM loan_payments AS p
                         JOIN loans AS l2 ON l2.id = p.loan_id
                         WHERE l2.received_day <= :d AND p.payment_day <= :d), 0)
        FROM loans AS l WHERE l.received_day <= :d
        """,
        {"d": iso},
    ).fetchone()
    return int(row[0])


def deposits_held_as_of(conn: sqlite3.Connection, day: date | str) -> int:
    """Deposits the bank holds on a local day: received on or before it and not released by it."""
    iso = day.isoformat() if isinstance(day, date) else day
    row = conn.execute(
        "SELECT COALESCE(SUM(deposit_amount), 0) FROM loans "
        "WHERE received_day <= ? AND (deposit_released_day IS NULL OR deposit_released_day > ?)",
        (iso, iso),
    ).fetchone()
    return int(row[0])


def movement_totals(conn: sqlite3.Connection, start_day: date | str, end_day: date | str) -> dict:
    """{received, principal_repaid, interest_paid, fees} over the days start..end inclusive: the loan lines of the money
    position's explanation (section 26). They change what the business owes and holds but not what it is worth."""
    start = start_day.isoformat() if isinstance(start_day, date) else start_day
    end = end_day.isoformat() if isinstance(end_day, date) else end_day
    received, fees = conn.execute(
        "SELECT COALESCE(SUM(principal), 0), COALESCE(SUM(upfront_fee), 0) FROM loans WHERE received_day BETWEEN ? AND ?",
        (start, end),
    ).fetchone()
    repaid, interest = conn.execute(
        "SELECT COALESCE(SUM(principal_part), 0), COALESCE(SUM(interest_part), 0) FROM loan_payments "
        "WHERE payment_day BETWEEN ? AND ?",
        (start, end),
    ).fetchone()
    return {"received": int(received), "principal_repaid": int(repaid), "interest_paid": int(interest), "fees": int(fees)}


def due_soon(conn: sqlite3.Connection, today: date | None = None, days: int = DUE_SOON_DAYS) -> list[dict]:
    """The next unpaid installment of every open loan that is overdue or due within `days` days, soonest first."""
    today = today or today_local(conn)
    limit = today + timedelta(days=days)
    out = []
    for loan in list_loans(conn):
        nxt = loan["next_due"]
        if loan["status"] != "OPEN" or nxt is None:
            continue
        due = date.fromisoformat(nxt["due_day"])
        if due <= limit:
            out.append(
                {
                    "loan_id": loan["id"], "lender": loan["lender"], "number": nxt["number"], "due_day": nxt["due_day"],
                    "amount": nxt["amount"], "overdue": due < today, "days_left": (due - today).days,
                }
            )
    return sorted(out, key=lambda r: (r["due_day"], r["loan_id"]))


# ----------------------------------------------------------------------------- writing a loan


@audited()
def create_loan(
    conn: sqlite3.Connection,
    lender: str,
    received_day: str,
    principal: int,
    installment_count: int,
    installment_amount: int,
    first_due_day: str,
    upfront_fee: int = 0,
    deposit_amount: int = 0,
    rate_bps: int | None = None,
    note: str | None = None,
) -> int:
    """Record a loan. `principal` is the contract amount (the debt); the money that reaches the bank is principal − fee − deposit.
    The up-front fee becomes an expense on the received day. The received day may be a closed one (the screen warns)."""
    lender = _lender(lender)
    terms = {
        "received_day": received_day, "principal": principal, "upfront_fee": upfront_fee, "deposit_amount": deposit_amount,
        "installment_count": installment_count, "installment_amount": installment_amount, "first_due_day": first_due_day,
        "rate_bps": rate_bps,
    }
    _check_terms(terms)
    received = _day(received_day, "received_day")
    refuse_future_day(conn, received, "received_day")
    with transaction(conn):
        fee_id = None
        if upfront_fee > 0:
            fee_id = add_expense(conn, loan_category_id(conn), upfront_fee, _fee_description(lender), received.isoformat())
        cursor = conn.execute(
            """
            INSERT INTO loans (lender, received_day, principal, upfront_fee, deposit_amount, installment_count,
                               installment_amount, first_due_day, rate_bps, fee_expense_id, note)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (lender, received.isoformat(), principal, upfront_fee, deposit_amount, installment_count, installment_amount,
             _day(first_due_day, "first_due_day").isoformat(), rate_bps, fee_id, (note or None)),
        )
    return cursor.lastrowid


@audited()
def update_loan(conn: sqlite3.Connection, loan_id: int, **fields) -> None:
    """Partial update. The lender, note and typed rate always change; the terms (received day, principal, fee, deposit,
    installments, first due day) only while the loan has no payments (LOAN_HAS_PAYMENTS). The fee expense follows the fee; a
    change of the fee amount or day on a closed day is refused (PERIOD_CLOSED)."""
    unknown = sorted(set(fields) - set(_TERM_FIELDS) - set(_FREE_FIELDS))
    if unknown:
        raise ValidationError(f"Cannot update: {', '.join(unknown)}", field=unknown[0])
    old = _loan_row(conn, loan_id)
    merged = {**old, **fields}
    merged["lender"] = _lender(merged["lender"])
    terms_changed = {k for k in _TERM_FIELDS if k in fields and fields[k] != old[k]}
    count = conn.execute("SELECT COUNT(*) FROM loan_payments WHERE loan_id = ?", (loan_id,)).fetchone()[0]
    if terms_changed and count:
        _refuse_has_payments(loan_id, count)
    _check_terms(merged)
    if merged["deposit_amount"] == 0:
        merged["deposit_released_day"] = None
    if "received_day" in terms_changed:
        refuse_future_day(conn, _day(merged["received_day"], "received_day"), "received_day")

    with transaction(conn):
        fee_id = old["fee_expense_id"]
        new_day = _day(merged["received_day"], "received_day").isoformat()
        if merged["upfront_fee"] > 0 and fee_id is None:
            fee_id = add_expense(conn, loan_category_id(conn), merged["upfront_fee"], _fee_description(merged["lender"]), new_day)
        elif merged["upfront_fee"] == 0 and fee_id is not None:
            conn.execute("UPDATE loans SET fee_expense_id = NULL, upfront_fee = 0 WHERE id = ?", (loan_id,))
            delete_loan_expense(conn, fee_id)
            fee_id = None
        elif fee_id is not None:
            changes: dict = {}
            if merged["upfront_fee"] != old["upfront_fee"]:
                changes["amount"] = merged["upfront_fee"]
            if new_day != old["received_day"]:
                changes["expense_date"] = new_day
            if merged["lender"] != old["lender"]:
                changes["description"] = _fee_description(merged["lender"])
            if changes:
                update_loan_expense(conn, fee_id, **changes)
        if merged["lender"] != old["lender"]:
            for payment in _payment_rows(conn, loan_id):  # no payments when terms change, but the lender may change any time
                if payment["interest_expense_id"] is not None:
                    update_loan_expense(conn, payment["interest_expense_id"], description=_interest_description(merged["lender"]))
        conn.execute(
            """
            UPDATE loans SET lender = ?, received_day = ?, principal = ?, upfront_fee = ?, deposit_amount = ?,
                   deposit_released_day = ?, installment_count = ?, installment_amount = ?, first_due_day = ?, rate_bps = ?,
                   fee_expense_id = ?, note = ?
            WHERE id = ?
            """,
            (merged["lender"], new_day, merged["principal"], merged["upfront_fee"], merged["deposit_amount"],
             merged["deposit_released_day"], merged["installment_count"], merged["installment_amount"],
             _day(merged["first_due_day"], "first_due_day").isoformat(), merged["rate_bps"], fee_id, merged["note"] or None,
             loan_id),
        )


@audited()
def release_deposit(conn: sqlite3.Connection, loan_id: int, day: str | None) -> None:
    """The bank gave the deposit back (or used it for the last installments) on `day`; `None` undoes it. The deposit was an asset,
    so this changes no profit and a closed day does not refuse it."""
    loan = _loan_row(conn, loan_id)
    if day is None:
        released = None
    else:
        if loan["deposit_amount"] <= 0:
            raise ValidationError("this loan has no deposit", field="deposit_released_day")
        released = _day(day, "deposit_released_day")
        refuse_future_day(conn, released, "deposit_released_day")
        if released.isoformat() < loan["received_day"]:
            _refuse_before_received(loan, "deposit_released_day")
    with transaction(conn):
        conn.execute(
            "UPDATE loans SET deposit_released_day = ? WHERE id = ?", (released.isoformat() if released else None, loan_id)
        )


@audited()
def delete_loan(conn: sqlite3.Connection, loan_id: int) -> None:
    """Only a loan with no payments; its fee expense goes with it (the old rows stay in the audit log)."""
    loan = _loan_row(conn, loan_id)
    count = conn.execute("SELECT COUNT(*) FROM loan_payments WHERE loan_id = ?", (loan_id,)).fetchone()[0]
    if count:
        _refuse_has_payments(loan_id, count)
    if loan["fee_expense_id"] is not None:
        refuse_closed_day(conn, date.fromisoformat(loan["received_day"]))
    with transaction(conn):
        conn.execute("DELETE FROM loans WHERE id = ?", (loan_id,))
        if loan["fee_expense_id"] is not None:
            delete_loan_expense(conn, loan["fee_expense_id"])


# ----------------------------------------------------------------------------- payments


def _refuse_before_received(loan: dict, field: str) -> None:
    raise ConflictError(
        f"{field} is before the day loan {loan['id']} was received ({loan['received_day']})",
        code=ErrorCode.LOAN_PAYMENT_BEFORE_RECEIVED,
        details={"loan_id": loan["id"], "received_day": loan["received_day"]},
    )


def _check_payment_day(conn: sqlite3.Connection, loan: dict, value) -> date:
    day = _day(value, "payment_day")
    refuse_future_day(conn, day, "payment_day")
    if day.isoformat() < loan["received_day"]:
        _refuse_before_received(loan, "payment_day")
    return day


def _check_parts(loan: dict, principal_part: int, interest_part: int, other_principal: int) -> None:
    _money(principal_part, "principal_part")
    _money(interest_part, "interest_part")
    if principal_part + interest_part <= 0:
        raise ValidationError("a payment must be above 0", field="amount")
    remaining = loan["principal"] - other_principal
    if principal_part > remaining:
        raise ConflictError(
            f"The principal part {principal_part} is more than the {remaining} still owed",
            code=ErrorCode.LOAN_PRINCIPAL_EXCEEDED,
            details={"loan_id": loan["id"], "remaining": remaining},
        )
    check_money(principal_part + interest_part, "amount")


def _resolve_parts(
    loan: dict, remaining: int, kind: str, amount, principal_part, interest_part, default_next: dict | None
) -> tuple[int, int]:
    """(principal part, interest part) from what the caller gave: both parts typed (the bank's numbers), or an amount split at the
    contract rate, or nothing (the next installment as scheduled)."""
    if principal_part is not None or interest_part is not None:
        principal_part = 0 if principal_part is None else principal_part
        interest_part = 0 if interest_part is None else interest_part
        _money(principal_part, "principal_part")
        _money(interest_part, "interest_part")
        if amount is not None and amount != principal_part + interest_part:
            raise ValidationError("amount is not the sum of the principal and interest parts", field="amount")
        return principal_part, interest_part
    rate = loan_schedule.implied_monthly_rate(loan["principal"], loan["installment_count"], loan["installment_amount"])
    if amount is None:
        if kind == "INSTALLMENT" and default_next is not None:
            return default_next["principal"], default_next["interest"]
        raise ValidationError("amount is required", field="amount")
    _money(amount, "amount", 1)
    if kind == "EXTRA":
        return amount, 0
    return loan_schedule.split_for_amount(remaining, amount, rate)


@audited()
def record_payment(
    conn: sqlite3.Connection,
    loan_id: int,
    payment_day: str,
    kind: str = "INSTALLMENT",
    amount: int | None = None,
    principal_part: int | None = None,
    interest_part: int | None = None,
    note: str | None = None,
) -> int:
    """Record a payment. The split: both parts given (the bank's own numbers); or `amount` alone (INSTALLMENT: interest at the
    contract rate, the rest principal; EXTRA: all principal); or nothing, for an INSTALLMENT (the next installment as scheduled).
    The interest part becomes an expense on the payment day. A closed payment day is not refused (the screen warns)."""
    if kind not in KINDS:
        raise ValidationError(f"kind must be one of {KINDS}", field="kind")
    loan = get_loan(conn, loan_id)
    day = _check_payment_day(conn, loan, payment_day)
    principal_part, interest_part = _resolve_parts(
        loan, loan["remaining_principal"], kind, amount, principal_part, interest_part, loan["next_due"]
    )
    _check_parts(loan, principal_part, interest_part, loan["principal_paid"])
    with transaction(conn):
        expense_id = None
        if interest_part > 0:
            expense_id = add_expense(
                conn, loan_category_id(conn), interest_part, _interest_description(loan["lender"]), day.isoformat()
            )
        cursor = conn.execute(
            """
            INSERT INTO loan_payments (loan_id, kind, payment_day, amount, principal_part, interest_part, interest_expense_id, note)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (loan_id, kind, day.isoformat(), principal_part + interest_part, principal_part, interest_part, expense_id,
             (note or None)),
        )
    return cursor.lastrowid


def get_payment(conn: sqlite3.Connection, payment_id: int) -> dict:
    row = conn.execute("SELECT * FROM loan_payments WHERE id = ?", (payment_id,)).fetchone()
    if row is None:
        raise NotFoundError(f"Loan payment with id {payment_id} does not exist")
    return dict(row)


@audited()
def update_payment(conn: sqlite3.Connection, payment_id: int, **fields) -> None:
    """Partial update of a payment: payment_day, amount, principal_part, interest_part, note. Typed parts win; an `amount` alone is
    split again at the contract rate. The linked expense follows (created, changed or removed with the interest part). A payment
    with interest on a closed day, or moved to one, is refused (PERIOD_CLOSED); a principal-only payment never is."""
    unknown = sorted(set(fields) - {"payment_day", "amount", "principal_part", "interest_part", "note"})
    if unknown:
        raise ValidationError(f"Cannot update: {', '.join(unknown)}", field=unknown[0])
    old = get_payment(conn, payment_id)
    loan = _loan_row(conn, old["loan_id"])
    other_principal = conn.execute(
        "SELECT COALESCE(SUM(principal_part), 0) FROM loan_payments WHERE loan_id = ? AND id <> ?", (loan["id"], payment_id)
    ).fetchone()[0]
    day = _check_payment_day(conn, loan, fields["payment_day"]) if "payment_day" in fields else date.fromisoformat(old["payment_day"])
    if any(k in fields for k in ("amount", "principal_part", "interest_part")):
        if "principal_part" in fields or "interest_part" in fields:
            principal_part = fields.get("principal_part", old["principal_part"])
            interest_part = fields.get("interest_part", old["interest_part"])
            if fields.get("amount") is not None and fields["amount"] != principal_part + interest_part:
                raise ValidationError("amount is not the sum of the principal and interest parts", field="amount")
        else:
            principal_part, interest_part = _resolve_parts(
                loan, loan["principal"] - other_principal, old["kind"], fields["amount"], None, None, None
            )
    else:
        principal_part, interest_part = old["principal_part"], old["interest_part"]
    _check_parts(loan, principal_part, interest_part, other_principal)

    old_day = date.fromisoformat(old["payment_day"])
    profit_changed = interest_part != old["interest_part"] or day != old_day
    if profit_changed and old["interest_part"] > 0:
        refuse_closed_day(conn, old_day)
    if profit_changed and interest_part > 0:
        refuse_closed_day(conn, day)
    note = fields["note"] if "note" in fields else old["note"]
    with transaction(conn):
        expense_id = old["interest_expense_id"]
        drop_expense = None
        if interest_part > 0 and expense_id is None:
            expense_id = add_expense(
                conn, loan_category_id(conn), interest_part, _interest_description(loan["lender"]), day.isoformat()
            )
        elif interest_part == 0 and expense_id is not None:
            drop_expense, expense_id = expense_id, None
        elif expense_id is not None and profit_changed:
            changes: dict = {}
            if interest_part != old["interest_part"]:
                changes["amount"] = interest_part
            if day != old_day:
                changes["expense_date"] = day.isoformat()
            update_loan_expense(conn, expense_id, **changes)
        conn.execute(
            """
            UPDATE loan_payments SET payment_day = ?, amount = ?, principal_part = ?, interest_part = ?,
                   interest_expense_id = ?, note = ? WHERE id = ?
            """,
            (day.isoformat(), principal_part + interest_part, principal_part, interest_part, expense_id, note or None, payment_id),
        )
        if drop_expense is not None:  # after the payment let go of it
            delete_loan_expense(conn, drop_expense)


@audited()
def delete_payment(conn: sqlite3.Connection, payment_id: int) -> None:
    """Delete a payment and its interest expense (the audit log keeps the old rows). A payment with interest on a closed day is
    refused (PERIOD_CLOSED)."""
    old = get_payment(conn, payment_id)
    if old["interest_expense_id"] is not None:
        refuse_closed_day(conn, date.fromisoformat(old["payment_day"]))
    with transaction(conn):
        conn.execute("DELETE FROM loan_payments WHERE id = ?", (payment_id,))
        if old["interest_expense_id"] is not None:
            delete_loan_expense(conn, old["interest_expense_id"])
