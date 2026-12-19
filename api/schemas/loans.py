from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from api.schemas.common import DateStr, Money, Rial

LoanKind = Literal["INSTALLMENT", "EXTRA"]


class _LoanModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LoanScheduleRowOut(_LoanModel):
    """One installment. A PAID row shows what was really paid (`paid_day`, `payment_id`); the rows after it are derived from
    the principal still owed, so a split typed by hand or an early repayment moves them (accounting-rules section 27)."""

    number: int
    due_day: str
    amount: Rial
    interest: Rial
    principal: Rial
    remaining_after: Rial
    status: Literal["PAID", "OVERDUE", "DUE_SOON", "FUTURE"]
    paid_day: str | None
    payment_id: int | None


class LoanPaymentOut(_LoanModel):
    id: int
    loan_id: int
    kind: LoanKind
    payment_day: str
    amount: Rial
    principal_part: Rial
    interest_part: Rial
    interest_expense_id: int | None
    note: str | None
    created_at: str
    updated_at: str | None


class LoanSummaryOut(_LoanModel):
    id: int
    lender: str
    received_day: str
    principal: Rial
    upfront_fee: Rial
    deposit_amount: Rial
    deposit_released_day: str | None
    installment_count: int
    installment_amount: Rial
    first_due_day: str
    rate_bps: int | None
    fee_expense_id: int | None
    note: str | None
    created_at: str
    updated_at: str | None
    received_into_bank: Rial
    total_interest: Rial
    implied_annual_rate_bps: int
    principal_paid: Rial
    interest_paid: Rial
    total_paid: Rial
    remaining_principal: Rial
    deposit_held: Rial
    installments_paid: int
    payment_count: int
    status: Literal["OPEN", "PAID_OFF"]
    next_due: LoanScheduleRowOut | None


class LoanOut(LoanSummaryOut):
    schedule: list[LoanScheduleRowOut]
    payments: list[LoanPaymentOut]


class LoanTerms(_LoanModel):
    principal: Money
    installment_count: StrictInt = Field(ge=1, le=360)
    installment_amount: Money
    first_due_day: DateStr
    upfront_fee: Money = 0
    deposit_amount: Money = 0


class LoanPreviewIn(LoanTerms):
    received_day: DateStr | None = None


class LoanPreviewOut(_LoanModel):
    """Read-only: what the terms mean. `total_interest` = installments × amount − principal, exactly."""

    principal: Rial
    received_into_bank: Rial
    total_interest: Rial
    total_to_repay: Rial
    implied_annual_rate_bps: int
    schedule: list[LoanScheduleRowOut]


class LoanCreate(LoanTerms):
    lender: str = Field(min_length=1, max_length=120)
    received_day: DateStr
    rate_bps: StrictInt | None = None
    note: str | None = Field(default=None, max_length=500)


class LoanUpdate(_LoanModel):
    """Only the fields sent change. The terms (everything but lender, note and rate_bps) only while the loan has no payments
    (409 LOAN_HAS_PAYMENTS). A new fee amount or received day on a closed day is 409 PERIOD_CLOSED."""

    lender: str | None = Field(default=None, min_length=1, max_length=120)
    received_day: DateStr | None = None
    principal: Money | None = None
    upfront_fee: Money | None = None
    deposit_amount: Money | None = None
    installment_count: StrictInt | None = Field(default=None, ge=1, le=360)
    installment_amount: Money | None = None
    first_due_day: DateStr | None = None
    rate_bps: StrictInt | None = None
    note: str | None = Field(default=None, max_length=500)


class DepositRelease(_LoanModel):
    """`day` null undoes the release."""

    day: DateStr | None


class PaymentCreate(_LoanModel):
    """Either both parts (the bank's own numbers), or `amount` alone (split at the contract rate; an EXTRA is all principal),
    or nothing for an INSTALLMENT (the next installment as scheduled)."""

    payment_day: DateStr
    kind: LoanKind = "INSTALLMENT"
    amount: Money | None = None
    principal_part: Money | None = None
    interest_part: Money | None = None
    note: str | None = Field(default=None, max_length=500)


class PaymentUpdate(_LoanModel):
    payment_day: DateStr | None = None
    amount: Money | None = None
    principal_part: Money | None = None
    interest_part: Money | None = None
    note: str | None = Field(default=None, max_length=500)


class PaymentSuggestIn(_LoanModel):
    kind: LoanKind = "INSTALLMENT"
    amount: Money | None = None
    payment_day: DateStr | None = None


class PaymentSuggestOut(_LoanModel):
    loan_id: int
    kind: LoanKind
    payment_day: str
    number: int | None
    amount: Rial
    principal_part: Rial
    interest_part: Rial
    remaining_principal: Rial
    remaining_after: Rial


class DueSoonOut(_LoanModel):
    loan_id: int
    lender: str
    number: int
    due_day: str
    amount: Rial
    overdue: bool
    days_left: int
