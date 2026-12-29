"""Voiding a sale entered by mistake (status VOIDED), docs/accounting-rules.md section 20. Not a customer return: `returns.process_return` stays for those.
`plan_void` (read-only) lists what a void would put back and every rule that refuses it; `void_order` applies it in one transaction. The order row and its lines stay; only status, `void_reason` and `voided_at` change.
Stock comes back by reversing the order's open lots (`order_lots`: its own SALE / PACKAGING / PRODUCTION_CONSUMPTION movements net of an edit's give-backs) as RETURN movements, `reference_order_id` = the order. Each item's cost takes the returned stock at its frozen cost by weighted average (section 2, `order_lots.cost_after_return`; materials treat 0 as "not entered"); a movement with no frozen cost (orders committed before section 20) comes back at the current cost, which then stays. Nothing is written for payment, fee or settlement: VOIDED is in no status list, so the order leaves every figure.
Refused (in this order): ORDER_ALREADY_VOIDED, ORDER_HAS_RETURN, ORDER_NOT_COMMITTED, ORDER_ALREADY_SETTLED, PERIOD_CLOSED (the order's local day is closed), STOCKTAKE_AFTER_SALE (a count recorded after the sale point covered an item the order still holds out).
`correct_order` voids an order and records the right sale in ONE audit operation and transaction (`orders.record_order`: the day picked, today's costs), then sets the new order's `replaces_order_id`; the new day must not be closed either. Any refusal leaves both as they were."""

import sqlite3
from fractions import Fraction

from db import jalali
from db.audit import audited
from db.connection import transaction
from db.costing import exact_quantity
from db.errors import AppError, ConflictError, ErrorCode, NotFoundError, ValidationError
from db.names import stored_form
from db.order_lots import WAITING_NOTE_PREFIX, cost_after_return, open_movements, sale_point
from db.orders import (
    VOIDED,
    _fetch_order_items,
    get_order,
    record_order,
    refuse_awaiting_order,
    refuse_consignment_order,
    replaced_by_order_id,
)
from db.payment_methods import PAID_STATUSES
from db.period_lock import refuse_closed_day
from db.stocktake import stocktake_after
from db.timeutil import local_day, now_utc
from db.waiting_stock import keeps_waiting_stock

VOIDABLE_STATUSES = ("PENDING", "PAID", "COMPLETED")
MAX_REASON_LENGTH = 500
VOID_NOTE_PREFIX = "ابطال سفارش"


def _order_row(conn: sqlite3.Connection, order_id: int) -> sqlite3.Row:
    order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    if order is None:
        raise NotFoundError(f"Order with id {order_id} does not exist")
    return order


def _movements(conn: sqlite3.Connection, order_id: int) -> list[dict]:
    """The order's open lots as movements: what a void gives back."""
    return open_movements(conn, order_id)


# ----------------------------------------------------------------- the rules


def _refuse_status(conn: sqlite3.Connection, order: sqlite3.Row) -> None:
    status = order["status"]
    if status == VOIDED:
        raise ConflictError(
            f"Order #{order['id']} is already voided.",
            code=ErrorCode.ORDER_ALREADY_VOIDED,
            details={
                "order_id": order["id"],
                "voided_at": order["voided_at"],
                "replaced_by_order_id": replaced_by_order_id(conn, order["id"]),
            },
        )
    if status in ("CANCELLED", "REFUNDED"):
        raise ConflictError(
            f"Order #{order['id']} is {status}: a return was recorded, so it cannot be voided.",
            code=ErrorCode.ORDER_HAS_RETURN,
            details={"order_id": order["id"], "status": status},
        )
    # A PENDING / PAID order with stock_committed 0 waits for materials (section 25): nothing to give back, voidable.
    if status not in VOIDABLE_STATUSES:
        raise ConflictError(
            f"Order #{order['id']} is {status} and committed nothing; cancel it instead.",
            code=ErrorCode.ORDER_NOT_COMMITTED,
            details={"order_id": order["id"], "status": status},
        )


def _refuse_settled(order: sqlite3.Row) -> None:
    if order["settlement_id"] is not None:
        raise ConflictError(
            f"Order #{order['id']} is part of settlement #{order['settlement_id']}; it can no longer be voided.",
            code=ErrorCode.ORDER_ALREADY_SETTLED,
            details={"order_id": order["id"], "settlement_id": order["settlement_id"]},
        )


def _refuse_consignment_payments(conn: sqlite3.Connection, order: sqlite3.Row) -> None:
    """A consignment sale with consignee payments allocated to it cannot be voided: delete those payments first (the owed
    balance would otherwise go negative, section 24)."""
    if order["channel"] != "CONSIGNMENT":
        return
    rows = conn.execute(
        "SELECT payment_id, SUM(amount) AS paid FROM consignee_payment_allocations WHERE order_id = ? "
        "GROUP BY payment_id ORDER BY payment_id", (order["id"],),
    ).fetchall()
    if rows:
        raise ConflictError(
            f"Order #{order['id']} has consignee payments allocated to it; delete them before voiding it.",
            code=ErrorCode.CONSIGNMENT_SALE_HAS_PAYMENTS,
            details={"order_id": order["id"], "paid": sum(r["paid"] for r in rows), "payment_ids": [r["payment_id"] for r in rows]},
        )


def _item_name(conn: sqlite3.Connection, item_type: str, item_id: int) -> str:
    table = "products" if item_type == "PRODUCT" else "materials"
    row = conn.execute(f"SELECT name FROM {table} WHERE id = ?", (item_id,)).fetchone()
    return row["name"] if row else ""


def _refuse_stocktake_after(conn: sqlite3.Connection, order: sqlite3.Row, movements: list[sqlite3.Row]) -> None:
    """A stocktake ADJUSTMENT recorded after the sale point, on an item the order still holds out, already
    took that item's stock as the sale left it: returning the stock now would count it twice. A stocktake
    movement is one the audit log labels `apply_stocktake`, or one carrying the stocktake note."""
    if not movements:
        return
    affected = {(m["item_type"], m["item_id"]) for m in movements}
    row = stocktake_after(conn, sale_point(conn, order["id"]), affected)
    if row is not None:
        raise ConflictError(
            f"Order #{order['id']}: a stocktake recorded after this sale counted "
            f"{row['item_type'].lower()} #{row['item_id']}; returning its stock would count it twice.",
            code=ErrorCode.STOCKTAKE_AFTER_SALE,
            details={
                "order_id": order["id"],
                "item_type": row["item_type"],
                "item_id": row["item_id"],
                "item_name": _item_name(conn, row["item_type"], row["item_id"]),
                "stocktake_date": local_day(row["movement_date"], conn).isoformat(),
            },
        )


def refuse_stocktake_after(conn: sqlite3.Connection, order: sqlite3.Row) -> None:
    """STOCKTAKE_AFTER_SALE when a stocktake after the order's sale point counted an item it still holds out (a void
    and a cancel would put that stock back twice)."""
    _refuse_stocktake_after(conn, order, _movements(conn, order["id"]))


def _checks(conn: sqlite3.Connection, order: sqlite3.Row, movements: list[sqlite3.Row]):
    """The refusal rules, in the order they are reported."""
    return (
        lambda: _refuse_status(conn, order),
        lambda: _refuse_settled(order),
        lambda: _refuse_consignment_payments(conn, order),
        # a waiting order is in no figure, so no closed day protects it
        lambda: refuse_closed_day(conn, local_day(order["order_date"], conn)) if order["stock_committed"] else None,
        lambda: _refuse_stocktake_after(conn, order, movements),
    )


def refuse_void(conn: sqlite3.Connection, order: sqlite3.Row) -> None:
    """Raise the first rule that refuses voiding this order (none: it may be voided)."""
    movements = _movements(conn, order["id"])
    for check in _checks(conn, order, movements):
        check()


# ----------------------------------------------------------------- what comes back


def _frozen_product_costs(conn: sqlite3.Connection, order_id: int, sale_qty: dict[int, Fraction]) -> dict[int, int]:
    """For SALE movements committed before section 20 (no cost on the movement): the line's frozen
    unit_cost_at_time, when that is the product's own cost at commit. That holds for a product that is
    not made to order, and for a made-to-order product taken wholly from stock (the blend of section 13
    then equals the product cost). Any other product is absent (its stock comes back at today's cost)."""
    lines: dict[int, list[sqlite3.Row]] = {}
    for item in _fetch_order_items(conn, order_id):
        lines.setdefault(item["product_id"], []).append(item)
    found: dict[int, int] = {}
    for product_id, items in lines.items():
        made_to_order = conn.execute(
            "SELECT made_to_order FROM products WHERE id = ?", (product_id,)
        ).fetchone()["made_to_order"]
        costs = {item["unit_cost_at_time"] for item in items}
        whole_from_stock = sale_qty.get(product_id, Fraction(0)) == sum(item["quantity"] for item in items)
        if len(costs) == 1 and (not made_to_order or whole_from_stock):
            found[product_id] = costs.pop()
    return found


def _plan_items(conn: sqlite3.Connection, order_id: int, movements: list[sqlite3.Row]) -> tuple[list[dict], list[dict]]:
    """(products, materials) the void puts back, with each item's unit cost before and after."""
    sale_qty: dict[int, Fraction] = {}
    for m in movements:
        if m["reason"] == "SALE":
            sale_qty[m["item_id"]] = sale_qty.get(m["item_id"], Fraction(0)) - exact_quantity(m["quantity_change"])
    legacy_costs = _frozen_product_costs(conn, order_id, sale_qty)

    groups: dict[tuple, dict] = {}
    for m in movements:
        key = (m["item_type"], m["item_id"])
        group = groups.setdefault(key, {"movements": [], "reasons": {}})
        quantity = -exact_quantity(m["quantity_change"])
        frozen = m["unit_cost_at_time"]
        if frozen is None and m["item_type"] == "PRODUCT":
            frozen = legacy_costs.get(m["item_id"])
        group["movements"].append(
            {"id": m["id"], "quantity": abs(m["quantity_change"]), "frozen": frozen, "reason": m["reason"]}
        )
        group["reasons"][m["reason"]] = group["reasons"].get(m["reason"], Fraction(0)) + quantity

    products, materials = [], []
    for (item_type, item_id), group in groups.items():
        table = "products" if item_type == "PRODUCT" else "materials"
        columns = "name, current_stock, unit_cost" + (", unit, cost_per" if item_type == "MATERIAL" else "")
        item = conn.execute(f"SELECT {columns} FROM {table} WHERE id = ?", (item_id,)).fetchone()
        cost_before = item["unit_cost"]
        is_material = item_type == "MATERIAL"
        lots = [(exact_quantity(m["quantity"]), m["frozen"]) for m in group["movements"]]
        unknown = any(frozen is None for _, frozen in lots)
        cost_after = cost_after_return(item["current_stock"], cost_before, lots, is_material)
        total = sum((q for q in group["reasons"].values()), Fraction(0))
        row = {
            "item_id": item_id,
            "name": item["name"],
            "quantity": int(total) if item_type == "PRODUCT" else float(total),
            "unit_cost_before": cost_before,
            "unit_cost_after": cost_after,
            "frozen_cost_known": 0 if unknown else 1,
            "movements": group["movements"],
        }
        if is_material:
            row["unit"] = item["unit"]
            row["cost_per"] = item["cost_per"]
            row["reasons"] = {reason: float(q) for reason, q in group["reasons"].items()}
            materials.append(row)
        else:
            products.append(row)
    return products, materials


def _blocker(check) -> dict | None:
    try:
        check()
    except AppError as exc:
        return {"code": str(exc.code), "details": exc.details}
    return None


def plan_void(conn: sqlite3.Connection, order_id: int) -> dict:
    """Read-only: what voiding the order would do, and every rule that refuses it now (`blockers`, empty
    when it may be voided). Products and materials list the quantity put back and the unit cost before and
    after; the money figures are the ones that leave the reports."""
    order = _order_row(conn, order_id)
    movements = _movements(conn, order_id)
    blockers = [b for b in (_blocker(check) for check in _checks(conn, order, movements)) if b is not None]
    products, materials = _plan_items(conn, order_id, movements)
    detail = get_order(conn, order_id)
    day = local_day(order["order_date"], conn)
    jy, jm, _ = jalali.to_jalali(day)
    return {
        "order_id": order_id,
        "invoice_number": order["invoice_number"],
        "status": order["status"],
        "blockers": blockers,
        "products": [_public(p) for p in products],
        "materials": [_public(m) for m in materials],
        "customer_total": detail["customer_total"],
        "profit": detail["profit"],
        "transaction_fee": order["transaction_fee"],
        "pending_settlement": int(
            order["payment_method_id"] is not None
            and order["status"] in PAID_STATUSES
            and order["settlement_id"] is None
        ),
        "order_day": day.isoformat(),
        "order_jalali_year": jy,
        "order_jalali_month": jm,
    }


def _public(row: dict) -> dict:
    return {key: value for key, value in row.items() if key != "movements"}


# ----------------------------------------------------------------- the write


def clean_reason(reason) -> str:
    """The reason as stored (names.stored_form); blank is VOID_REASON_REQUIRED."""
    text = stored_form(reason) if isinstance(reason, str) else ""
    if not text:
        raise ValidationError(
            "A reason is required to void an order", field="reason", code=ErrorCode.VOID_REASON_REQUIRED
        )
    if len(text) > MAX_REASON_LENGTH:
        raise ValidationError(f"reason must be at most {MAX_REASON_LENGTH} characters", field="reason")
    return text


def _return_stock(
    conn: sqlite3.Connection, order: sqlite3.Row, items: list[dict], item_type: str, note: str, keep_reason: bool = False
) -> None:
    """`keep_reason`: each give-back carries its lot's reason, so it closes the lot (an order that lives on); a void
    writes RETURN, which the lot replay does not read."""
    table = "products" if item_type == "PRODUCT" else "materials"
    for item in items:
        for movement in item["movements"]:
            conn.execute(
                f"UPDATE {table} SET current_stock = current_stock + ? WHERE id = ?",
                (movement["quantity"], item["item_id"]),
            )
            conn.execute(
                """
                INSERT INTO stock_movements
                    (item_type, item_id, quantity_change, reason, reference_order_id, notes, unit_cost_at_time)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (item_type, item["item_id"], movement["quantity"], movement["reason"] if keep_reason else "RETURN",
                 order["id"], note, movement["frozen"]),
            )
        if item["unit_cost_after"] != item["unit_cost_before"]:
            conn.execute(f"UPDATE {table} SET unit_cost = ? WHERE id = ?", (item["unit_cost_after"], item["item_id"]))


@audited()
def return_to_waiting(conn: sqlite3.Connection, order: sqlite3.Row) -> None:
    """Put a committed PENDING / PAID order back to waiting for materials (accounting-rules section 25): everything it
    holds comes back to stock as a void returns it, it freezes no cost any more, and it is booked at its sale moment
    again. Refused like a void on a closed day, after a stocktake that counted what it holds, and once settled. Only
    `edit_order` calls it (inside its transaction)."""
    if order["status"] not in ("PENDING", "PAID"):
        raise ConflictError(
            f"Order #{order['id']} is {order['status']}; only a PENDING or PAID order can wait for materials.",
            code=ErrorCode.ORDER_EDIT_NOT_ALLOWED,
            details={"order_id": order["id"], "status": order["status"], "fields": ["awaiting_materials"]},
        )
    _refuse_settled(order)
    refuse_closed_day(conn, local_day(order["order_date"], conn))
    movements = _movements(conn, order["id"])
    _refuse_stocktake_after(conn, order, movements)
    products, materials = _plan_items(conn, order["id"], movements)
    note = f"{WAITING_NOTE_PREFIX} {order['invoice_number'] or '#' + str(order['id'])}"
    _return_stock(conn, order, products, "PRODUCT", note, keep_reason=True)
    _return_stock(conn, order, materials, "MATERIAL", note, keep_reason=True)
    conn.execute(
        "UPDATE orders SET stock_committed = 0, packaging_cost = 0, postage_cost = 0, "
        "order_date = COALESCE(ordered_at, order_date) WHERE id = ?",
        (order["id"],),
    )
    # the placeholder a waiting line carries (section 25)
    conn.execute(
        "UPDATE order_items SET unit_cost_at_time = "
        "COALESCE((SELECT unit_cost FROM products WHERE products.id = order_items.product_id), 0) WHERE order_id = ?",
        (order["id"],),
    )


@audited()
def void_order(conn: sqlite3.Connection, order_id: int, reason: str) -> None:
    """Void a PENDING / PAID / COMPLETED order entered by mistake: its stock comes back (at the frozen cost,
    weighted average), it leaves every report, P&L, settlement and partner figure, and it keeps its row,
    lines, invoice number and frozen figures. Refusals: see the module docstring."""
    text = clean_reason(reason)
    with transaction(conn):
        order = _order_row(conn, order_id)
        refuse_void(conn, order)
        products, materials = _plan_items(conn, order_id, _movements(conn, order_id))
        note = f"{VOID_NOTE_PREFIX} {order['invoice_number'] or '#' + str(order_id)} — {text}"
        _return_stock(conn, order, products, "PRODUCT", note)
        _return_stock(conn, order, materials, "MATERIAL", note)
        conn.execute(
            "UPDATE orders SET status = ?, void_reason = ?, voided_at = ? WHERE id = ?",
            (VOIDED, text, now_utc(), order_id),
        )


@audited()
@keeps_waiting_stock
def correct_order(conn: sqlite3.Connection, order_id: int, reason: str, channel: str, items: list[dict], **order) -> int:
    """Void `order_id` and record the corrected sale in its place; returns the new order's id.
    `channel`, `items` and `order` are `record_order`'s arguments (status PENDING, PAID or COMPLETED; a DRAFT
    would commit nothing). The new order follows every rule of a new or backdated sale; on top, its local
    day must not be closed (PERIOD_CLOSED), as the old one's must not."""
    status = order.get("status", "COMPLETED")
    if status not in VOIDABLE_STATUSES:
        raise ValidationError(
            f"A correction is recorded as PENDING, PAID or COMPLETED, not {status}", field="status"
        )
    clean_reason(reason)
    refuse_consignment_order(_order_row(conn, order_id), "correct")
    refuse_awaiting_order(_order_row(conn, order_id), "correct")
    with transaction(conn):
        void_order(conn, order_id, reason)
        new_id = record_order(conn, channel, items, **order)
        # a sale of the web shop (section 29): its number and its row in the inbox go with it
        conn.execute(
            "UPDATE orders SET sazito_order_number = (SELECT sazito_order_number FROM orders WHERE id = ?) WHERE id = ? AND channel = 'WEBSITE'",
            (order_id, new_id),
        )
        conn.execute(
            "UPDATE sazito_orders SET order_id = ? WHERE order_id = ? AND EXISTS "
            "(SELECT 1 FROM orders WHERE id = ? AND sazito_order_number IS NOT NULL)", (new_id, order_id, new_id),
        )
        new_day = conn.execute("SELECT order_date FROM orders WHERE id = ?", (new_id,)).fetchone()["order_date"]
        refuse_closed_day(conn, local_day(new_day, conn))
        conn.execute("UPDATE orders SET replaces_order_id = ? WHERE id = ?", (order_id, new_id))
    return new_id
