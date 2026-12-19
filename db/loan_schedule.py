"""The repayment schedule of a loan, pure functions (docs/accounting-rules.md section 27). No database access.
A loan is: principal P, `count` installments of `amount`, the first due on `first_due`. The bank's rate is IMPLIED by those three
integers: the monthly rate r solves  amount × (1 − (1 + r)^−count) / r = P  (an annuity), found once by bisection in `Decimal`
at fixed precision, so every machine gets the same r. Each installment then splits as
  interest = round_half_even(remaining principal × r),  principal part = amount − interest.
The contract's last installment (number `count`) absorbs the rounding drift, so on the plan the interest adds up to
count × amount − P exactly (never more than `count` Rial of drift is absorbed; beyond that the row is computed like the others).
Whatever was really paid changes the remaining principal, and every row after it is derived again from that remaining principal
with the same r and the same installment amount: an early repayment shortens the term, a split typed by hand (the bank's own
table) moves the rows that follow. Money is integer Rial; r is never stored."""

from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal, localcontext

from db import jalali
from db.errors import ValidationError

MAX_INSTALLMENTS = 360
_PRECISION = 60
_RATE_PLACES = Decimal(1).scaleb(-24)


def _round_half_even(value: Decimal) -> int:
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_EVEN))


def check_terms(principal: int, count: int, amount: int) -> None:
    """The terms must be an ordinary loan: a positive principal, 1..360 installments, and installments that repay at least the
    principal (a loan that repays less than it lent is refused)."""
    if not isinstance(count, int) or not 1 <= count <= MAX_INSTALLMENTS:
        raise ValidationError(f"installment_count must be 1..{MAX_INSTALLMENTS}, got {count!r}", field="installment_count")
    if principal <= 0:
        raise ValidationError("principal must be above 0", field="principal")
    if amount <= 0:
        raise ValidationError("installment_amount must be above 0", field="installment_amount")
    if count * amount < principal:
        raise ValidationError(
            "the installments add up to less than the principal", field="installment_amount"
        )


def total_interest(principal: int, count: int, amount: int) -> int:
    """count × installment − principal: what the loan costs in interest, exact."""
    return count * amount - principal


def implied_monthly_rate(principal: int, count: int, amount: int) -> Decimal:
    """The monthly rate the terms imply (0 when the installments only repay the principal). Deterministic."""
    check_terms(principal, count, amount)
    interest = count * amount - principal
    if interest == 0:
        return Decimal(0)
    with localcontext() as ctx:
        ctx.prec = _PRECISION
        low, high = Decimal(0), Decimal(interest) / Decimal(principal)  # the first month's interest cannot exceed the total
        target = Decimal(principal)
        payment = Decimal(amount)
        for _ in range(240):
            mid = (low + high) / 2
            present = payment * (1 - (1 + mid) ** -count) / mid
            if present > target:
                low = mid
            else:
                high = mid
        return ((low + high) / 2).quantize(_RATE_PLACES)


def implied_annual_rate_bps(rate: Decimal) -> int:
    """The nominal yearly rate (12 × the monthly rate) in basis points, for display only."""
    with localcontext() as ctx:
        ctx.prec = _PRECISION
        return _round_half_even(rate * 12 * 10000)


def due_day(first_due: date, index: int) -> date:
    """The due day of installment `index` + 1 (index 0 = the first): the first due day's Jalali day of month, `index` months later,
    capped at that month's length (31 Shahrivar → 30 Mehr, 29 Esfand in a normal year, 31 Farvardin the year after)."""
    jy, jm, jd = jalali.to_jalali(first_due)
    total = jm - 1 + index
    jy += total // 12
    jm = total % 12 + 1
    return jalali.to_gregorian(jy, jm, min(jd, jalali.month_length(jy, jm)))


def interest_for(remaining: int, rate: Decimal) -> int:
    with localcontext() as ctx:
        ctx.prec = _PRECISION
        return _round_half_even(Decimal(remaining) * rate)


def split_for_amount(remaining: int, amount: int, rate: Decimal) -> tuple[int, int]:
    """(principal part, interest part) of a payment of `amount` against `remaining` principal: interest first at the contract
    rate, the rest principal; never more principal than remains (the surplus is interest). Used for the suggestion; the owner can
    type the bank's own numbers instead."""
    interest = min(amount, interest_for(remaining, rate))
    principal = amount - interest
    if principal > remaining:
        principal = remaining
        interest = amount - principal
    return principal, interest


def project(
    remaining: int, rate: Decimal, count: int, amount: int, first_number: int, first_due: date, *, limit: int = 2 * MAX_INSTALLMENTS
) -> list[dict]:
    """The rows still to pay: numbers `first_number`.. until the remaining principal is 0. Each row is
    {number, due_day, amount, interest, principal, remaining_after}; the last one is smaller than the installment when the
    remaining principal runs out early. When more than `count` rows are needed (a hand-typed split left more principal than the
    plan expects) the rows past the contract's end are still listed."""
    rows: list[dict] = []
    number = first_number
    while remaining > 0 and len(rows) < limit:
        interest = interest_for(remaining, rate)
        if remaining <= amount - interest:  # the last payment: pay it off
            principal = remaining
            if number == count and abs((amount - remaining) - interest) <= count:
                interest = amount - remaining  # the contract's last row absorbs the rounding drift
        else:
            principal = amount - interest
            if principal <= 0:  # interest alone eats the installment: nothing would ever be repaid
                raise ValidationError("the installment does not cover the interest", field="installment_amount")
        remaining -= principal
        rows.append(
            {
                "number": number,
                "due_day": due_day(first_due, number - 1),
                "amount": principal + interest,
                "interest": interest,
                "principal": principal,
                "remaining_after": remaining,
            }
        )
        number += 1
    return rows
