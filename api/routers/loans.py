import sqlite3

from fastapi import APIRouter, Depends, Response

from api.deps import get_db
from api.schemas.loans import (
    DepositRelease,
    DueSoonOut,
    LoanCreate,
    LoanOut,
    LoanPaymentOut,
    LoanPreviewIn,
    LoanPreviewOut,
    LoanSummaryOut,
    LoanUpdate,
    PaymentCreate,
    PaymentSuggestIn,
    PaymentSuggestOut,
    PaymentUpdate,
)
from db import loans

router = APIRouter(tags=["loans"])


@router.get("/loans", response_model=list[LoanSummaryOut])
def read_loans(conn: sqlite3.Connection = Depends(get_db)) -> list[LoanSummaryOut]:
    """Every loan, newest first, with what was paid, what is still owed and the next installment (accounting-rules section 27)."""
    return [LoanSummaryOut.model_validate(loan) for loan in loans.list_loans(conn)]


@router.get("/loans/due-soon", response_model=list[DueSoonOut])
def read_due_soon(conn: sqlite3.Connection = Depends(get_db)) -> list[DueSoonOut]:
    """The next installment of every open loan that is overdue or due within 3 days (the dashboard reminder)."""
    return [DueSoonOut.model_validate(row) for row in loans.due_soon(conn)]


@router.post("/loans/preview", response_model=LoanPreviewOut)
def preview_loan(body: LoanPreviewIn, conn: sqlite3.Connection = Depends(get_db)) -> LoanPreviewOut:
    """Read-only: the money that reaches the bank, the total interest, the implied rate and the schedule of these terms."""
    return LoanPreviewOut.model_validate(loans.preview_terms(**body.model_dump()))


@router.post("/loans", response_model=LoanOut, status_code=201)
def create_loan(body: LoanCreate, conn: sqlite3.Connection = Depends(get_db)) -> LoanOut:
    loan_id = loans.create_loan(conn, **body.model_dump())
    return LoanOut.model_validate(loans.get_loan(conn, loan_id))


@router.get("/loans/{loan_id}", response_model=LoanOut)
def read_loan(loan_id: int, conn: sqlite3.Connection = Depends(get_db)) -> LoanOut:
    return LoanOut.model_validate(loans.get_loan(conn, loan_id))


@router.patch("/loans/{loan_id}", response_model=LoanOut)
def patch_loan(loan_id: int, body: LoanUpdate, conn: sqlite3.Connection = Depends(get_db)) -> LoanOut:
    loans.update_loan(conn, loan_id, **body.model_dump(exclude_unset=True))
    return LoanOut.model_validate(loans.get_loan(conn, loan_id))


@router.delete("/loans/{loan_id}", status_code=204)
def remove_loan(loan_id: int, conn: sqlite3.Connection = Depends(get_db)) -> Response:
    """Only a loan with no payments (409 LOAN_HAS_PAYMENTS); its fee expense goes with it."""
    loans.delete_loan(conn, loan_id)
    return Response(status_code=204)


@router.post("/loans/{loan_id}/release-deposit", response_model=LoanOut)
def release_loan_deposit(loan_id: int, body: DepositRelease, conn: sqlite3.Connection = Depends(get_db)) -> LoanOut:
    loans.release_deposit(conn, loan_id, body.day)
    return LoanOut.model_validate(loans.get_loan(conn, loan_id))


@router.post("/loans/{loan_id}/payments/suggest", response_model=PaymentSuggestOut)
def suggest_loan_payment(
    loan_id: int, body: PaymentSuggestIn, conn: sqlite3.Connection = Depends(get_db)
) -> PaymentSuggestOut:
    """Read-only: what recording this payment would write (the next installment as scheduled, or an amount split at the rate)."""
    return PaymentSuggestOut.model_validate(
        loans.suggest_payment(conn, loan_id, body.kind, body.amount, body.payment_day)
    )


@router.post("/loans/{loan_id}/payments", response_model=LoanPaymentOut, status_code=201)
def create_loan_payment(
    loan_id: int, body: PaymentCreate, conn: sqlite3.Connection = Depends(get_db)
) -> LoanPaymentOut:
    """The interest part becomes an expense on the payment day; a closed day is not refused (the screen warns)."""
    payment_id = loans.record_payment(conn, loan_id, **body.model_dump())
    return LoanPaymentOut.model_validate(loans.get_payment(conn, payment_id))


@router.patch("/loan-payments/{payment_id}", response_model=LoanPaymentOut)
def patch_loan_payment(
    payment_id: int, body: PaymentUpdate, conn: sqlite3.Connection = Depends(get_db)
) -> LoanPaymentOut:
    loans.update_payment(conn, payment_id, **body.model_dump(exclude_unset=True))
    return LoanPaymentOut.model_validate(loans.get_payment(conn, payment_id))


@router.delete("/loan-payments/{payment_id}", status_code=204)
def remove_loan_payment(payment_id: int, conn: sqlite3.Connection = Depends(get_db)) -> Response:
    loans.delete_payment(conn, payment_id)
    return Response(status_code=204)
