"""What consignees pay the shop (docs/accounting-rules.md section 24), the same pattern as supplier payables (section 21).
A consignee payment (`consignee_payments`) is money RECEIVED from one consignee: a day (store-local, today or past), an
amount (integer Rial, 1..MAX_MONEY), a method (the supplier payment list: cash, card, bank transfer, cheque, other), an
optional reference and note. It is split over that consignee's open CONSIGNMENT sales by `consignee_payment_allocations`.
- Owed, paid and outstanding are computed on read from the allocations, never stored (`db/consignments.py` `list_sales`,
  `consignee_figures`): a sale is PAID when nothing is outstanding, UNPAID when nothing is paid, PARTIAL otherwise. A VOIDED
  sale owes nothing and cannot hold an allocation (voiding one with payments is CONSIGNMENT_SALE_HAS_PAYMENTS).
- `record_consignee_payment`: the allocations given ({order_id, amount}, adding up to the amount exactly:
  CONSIGNEE_PAYMENT_ALLOCATION_MISMATCH) or, omitted, the amount spread oldest sale first (sale day, then id), each sale up
  to what it still owes (`allocate_oldest_first`, the same as the allocation preview). No advances: an amount above
  everything owed is CONSIGNEE_PAYMENT_EXCEEDS_BALANCE; an allocation above what its sale owes is
  CONSIGNEE_PAYMENT_EXCEEDS_DUE (re-checked inside the transaction); an order that is not an open sale of that consignee is
  CONSIGNEE_PAYMENT_ORDER_MISMATCH; a payment day before the sale it pays is CONSIGNEE_PAYMENT_BEFORE_SALE.
- `update_consignee_payment` changes only the day, method, reference and note; the amount and the allocations never change:
  `delete_consignee_payment` removes a mistaken payment with its allocations (the audit log keeps every row) and it is
  recorded again.
Payments are cash: they never reach the P&L, a settlement (section 14) or a partner figure, and a closed day (section 11)
never refuses them. A consignee that is not active can still pay."""

import sqlite3

from db.audit import audited
from db.connection import transaction
from db.consignees import require_consignee
from db.consignments import list_sales, open_sales
from db.costing import check_money
from db.errors import ConflictError, ErrorCode, NotFoundError, ValidationError
from db.supplier_payments import METHODS
from db.timeutil import local_day, normalize_record_date, refuse_future_day, to_utc_range

UPDATABLE_FIELDS = ("payment_date", "method", "reference", "note")


def _check_amount(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(f"{field} must be an integer amount of Rial, got {value!r}", field=field)
    check_money(value, field)
    if value < 1:
        raise ValidationError(f"{field} must be at least 1 Rial, got {value}", field=field)
    return value


def _check_method(method) -> str:
    if method not in METHODS:
        raise ValidationError(f"method must be one of {', '.join(METHODS)}, got {method!r}", field="method")
    return method


def _payment_moment(conn: sqlite3.Connection, payment_date) -> str:
    if not isinstance(payment_date, str):
        raise ValidationError(f"payment_date must be 'YYYY-MM-DD', got {payment_date!r}", field="payment_date")
    try:
        moment = normalize_record_date(payment_date, conn)
    except ValidationError as exc:
        raise ValidationError(str(exc), field="payment_date") from None
    refuse_future_day(conn, local_day(moment, conn), "payment_date")
    return moment


def _clean_allocations(allocations) -> list[dict]:
    if not isinstance(allocations, (list, tuple)) or not allocations:
        raise ValidationError("allocations must list at least one sale", field="allocations")
    cleaned, seen = [], set()
    for position, allocation in enumerate(allocations):
        order_id = allocation.get("order_id")
        if isinstance(order_id, bool) or not isinstance(order_id, int):
            raise ValidationError(f"order_id must be an integer, got {order_id!r}", field=f"allocations.{position}.order_id")
        if order_id in seen:
            raise ValidationError(f"Order {order_id} is listed twice", field="allocations")
        seen.add(order_id)
        cleaned.append({"order_id": order_id, "amount": _check_amount(allocation.get("amount"), f"allocations.{position}.amount")})
    return cleaned


# ---------------------------------------------------------------- reads


def allocate_oldest_first(conn: sqlite3.Connection, consignee_id: int, amount: int) -> list[dict]:
    """Split `amount` over the consignee's open sales, oldest first, each up to what it still owes. An amount above
    everything owed is CONSIGNEE_PAYMENT_EXCEEDS_BALANCE (no advances)."""
    _check_amount(amount, "amount")
    require_consignee(conn, consignee_id)
    sales = open_sales(conn, consignee_id)
    owed = sum(sale["outstanding"] for sale in sales)
    if amount > owed:
        raise ConflictError(
            f"The payment ({amount}) is more than everything this consignee owes ({owed})",
            code=ErrorCode.CONSIGNEE_PAYMENT_EXCEEDS_BALANCE,
            details={"consignee_id": consignee_id, "amount": amount, "balance": owed},
        )
    allocations, left = [], amount
    for sale in sales:
        if left == 0:
            break
        share = min(left, sale["outstanding"])
        allocations.append({
            "order_id": sale["order_id"], "invoice_number": sale["invoice_number"], "order_day": sale["order_day"],
            "outstanding": sale["outstanding"], "amount": share,
        })
        left -= share
    return allocations


def _allocation_rows(conn: sqlite3.Connection, payment_id: int) -> list[dict]:
    return [dict(r) for r in conn.execute(
        """
        SELECT a.id, a.order_id, a.amount, o.invoice_number, o.order_date
        FROM consignee_payment_allocations AS a JOIN orders AS o ON o.id = a.order_id
        WHERE a.payment_id = ? ORDER BY o.order_date, a.id
        """,
        (payment_id,),
    )]


def _with_days(conn: sqlite3.Connection, payment: dict) -> dict:
    payment["payment_day"] = local_day(payment["payment_date"], conn).isoformat()
    for allocation in payment["allocations"]:
        allocation["order_day"] = local_day(allocation.pop("order_date"), conn).isoformat()
    return payment


_PAYMENT_SQL = """
    SELECT consignee_payments.*, consignees.name AS consignee_name
    FROM consignee_payments JOIN consignees ON consignees.id = consignee_payments.consignee_id
"""


def get_consignee_payment(conn: sqlite3.Connection, payment_id: int) -> dict:
    row = conn.execute(f"{_PAYMENT_SQL} WHERE consignee_payments.id = ?", (payment_id,)).fetchone()
    if row is None:
        raise NotFoundError(f"Consignee payment #{payment_id} does not exist")
    return _with_days(conn, {**dict(row), "allocations": _allocation_rows(conn, payment_id)})


def list_consignee_payments(
    conn: sqlite3.Connection,
    consignee_id: int | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> list[dict]:
    """Newest first, each with its allocations. Dates are local calendar days on payment_date (section 1)."""
    query = f"{_PAYMENT_SQL} WHERE 1=1"
    params: list = []
    if consignee_id is not None:
        query += " AND consignee_payments.consignee_id = ?"
        params.append(consignee_id)
    start_utc, end_exclusive_utc = to_utc_range(start_date, end_date, conn)
    if start_utc is not None:
        query += " AND consignee_payments.payment_date >= ?"
        params.append(start_utc)
    if end_exclusive_utc is not None:
        query += " AND consignee_payments.payment_date < ?"
        params.append(end_exclusive_utc)
    query += " ORDER BY consignee_payments.payment_date DESC, consignee_payments.id DESC"
    return [
        _with_days(conn, {**dict(r), "allocations": _allocation_rows(conn, r["id"])}) for r in conn.execute(query, params).fetchall()
    ]


# ---------------------------------------------------------------- writes


def _sale_for(conn: sqlite3.Connection, consignee_id: int, order_id: int) -> dict | None:
    return next((s for s in list_sales(conn, consignee_id) if s["order_id"] == order_id), None)


def _write_allocations(conn: sqlite3.Connection, payment_id: int, consignee_id: int, payment_day, allocations: list[dict]) -> None:
    """Check each allocation against its sale (inside the caller's transaction, so the outstanding is current) and write it."""
    for index, allocation in enumerate(allocations):
        order_id = allocation["order_id"]
        sale = _sale_for(conn, consignee_id, order_id)
        if sale is None or sale["status"] != "PENDING":
            raise ValidationError(
                f"Order {order_id} is not an open consignment sale of this consignee",
                field=f"allocations.{index}.order_id",
                code=ErrorCode.CONSIGNEE_PAYMENT_ORDER_MISMATCH,
                details={"index": index, "order_id": order_id},
            )
        if payment_day.isoformat() < sale["order_day"]:
            raise ValidationError(
                f"The payment day {payment_day} is before the sale day of order #{order_id} ({sale['order_day']})",
                field="payment_date",
                code=ErrorCode.CONSIGNEE_PAYMENT_BEFORE_SALE,
                details={"index": index, "order_id": order_id, "sale_date": sale["order_day"],
                         "payment_date": payment_day.isoformat()},
            )
        if allocation["amount"] > sale["outstanding"]:
            raise ConflictError(
                f"{allocation['amount']} is more than order #{order_id} still owes ({sale['outstanding']})",
                code=ErrorCode.CONSIGNEE_PAYMENT_EXCEEDS_DUE,
                details={"index": index, "order_id": order_id, "due": sale["outstanding"], "requested": allocation["amount"]},
            )
        conn.execute(
            "INSERT INTO consignee_payment_allocations (payment_id, order_id, amount) VALUES (?, ?, ?)",
            (payment_id, order_id, allocation["amount"]),
        )


@audited()
def record_consignee_payment(
    conn: sqlite3.Connection,
    consignee_id: int,
    payment_date: str,
    amount: int,
    method: str,
    reference: str | None = None,
    note: str | None = None,
    allocations: list[dict] | None = None,
) -> int:
    """Record money received from a consignee and allocate it: to the `allocations` given ({order_id, amount}, adding up to
    `amount` exactly), or oldest sale first when None. Returns the payment id."""
    _check_amount(amount, "amount")
    _check_method(method)
    require_consignee(conn, consignee_id)
    moment = _payment_moment(conn, payment_date)
    if allocations is not None:
        allocations = _clean_allocations(allocations)
        allocated = sum(a["amount"] for a in allocations)
        if allocated != amount:
            raise ValidationError(
                f"The allocations add up to {allocated}, not the payment's {amount}",
                field="allocations",
                code=ErrorCode.CONSIGNEE_PAYMENT_ALLOCATION_MISMATCH,
                details={"amount": amount, "allocated": allocated},
            )
    with transaction(conn):
        if allocations is None:
            allocations = [{"order_id": a["order_id"], "amount": a["amount"]} for a in allocate_oldest_first(conn, consignee_id, amount)]
        payment_id = conn.execute(
            "INSERT INTO consignee_payments (consignee_id, payment_date, amount, method, reference, note) VALUES (?, ?, ?, ?, ?, ?)",
            (consignee_id, moment, amount, method, reference, note),
        ).lastrowid
        _write_allocations(conn, payment_id, consignee_id, local_day(moment, conn), allocations)
    return payment_id


@audited()
def update_consignee_payment(conn: sqlite3.Connection, payment_id: int, **fields) -> None:
    """Correct the day, method, reference or note. The amount and the allocations never change: delete the payment and
    record it again instead. A new day is re-checked (not in the future, not before a sale it pays); the same local day keeps
    the stored time."""
    old = get_consignee_payment(conn, payment_id)
    for name in fields:
        if name not in UPDATABLE_FIELDS:
            raise ValidationError(f"Unknown field '{name}'", field=name)
    changes: dict = {}
    if "method" in fields:
        changes["method"] = _check_method(fields["method"])
    for name in ("reference", "note"):
        if name in fields:
            changes[name] = fields[name]
    if "payment_date" in fields:
        moment = _payment_moment(conn, fields["payment_date"])
        day = local_day(moment, conn)
        if day.isoformat() != old["payment_day"]:
            for index, allocation in enumerate(old["allocations"]):
                if day.isoformat() < allocation["order_day"]:
                    raise ValidationError(
                        f"The payment day {day} is before the sale day of order #{allocation['order_id']} ({allocation['order_day']})",
                        field="payment_date",
                        code=ErrorCode.CONSIGNEE_PAYMENT_BEFORE_SALE,
                        details={"index": index, "order_id": allocation["order_id"], "sale_date": allocation["order_day"],
                                 "payment_date": day.isoformat()},
                    )
            changes["payment_date"] = moment
    if not changes:
        return
    with transaction(conn):
        conn.execute(
            f"UPDATE consignee_payments SET {', '.join(f'{name} = ?' for name in changes)} WHERE id = ?",
            [*changes.values(), payment_id],
        )


@audited()
def delete_consignee_payment(conn: sqlite3.Connection, payment_id: int) -> None:
    """Remove a payment entered by mistake, with its allocations; the audit log keeps every row. The consignee owes it again."""
    get_consignee_payment(conn, payment_id)
    with transaction(conn):
        conn.execute("DELETE FROM consignee_payments WHERE id = ?", (payment_id,))
