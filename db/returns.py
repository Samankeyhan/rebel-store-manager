"""Cancels/refunds an order (CANCELLED/REFUNDED), restores stock, records RETURN stock movements. A cancel returns the order's open lots (order_lots) and is refused with STOCKTAKE_AFTER_SALE when a stocktake after the sale point counted an item still out (accounting-rules section 20).
`plan_return` (read-only) lists what a cancel or a refund would put back and every rule that refuses it now; a cancel's products come from the same open-lot summary (`order_lots.summarize_returns`) the plan lists, so the screen announces what is written."""

import sqlite3
from datetime import date

from db.audit import audited
from db.connection import transaction
from db.costing import blend_unit_cost, exact_quantity
from db.errors import AppError, ConflictError, ErrorCode, NotFoundError, ValidationError
from db.order_lots import open_movements, summarize_returns
from db.order_voids import refuse_stocktake_after
from db.orders import (
    _fetch_order_items,
    refuse_awaiting_order,
    refuse_consignment_order,
    replaced_by_order_id as _replaced_by,
)
from db.period_lock import closing_for_day
from db.products import get_product
from db.timeutil import local_day, now_utc, today_local

RETURN_STATUSES = ("CANCELLED", "REFUNDED")

_CANCELLED_ALLOWED_FROM = {"DRAFT", "PENDING", "PAID"}
_REFUNDED_ALLOWED_FROM = {"PAID", "COMPLETED"}


def _check_target(new_status: str) -> None:
    if new_status not in RETURN_STATUSES:
        valid = ", ".join(RETURN_STATUSES)
        raise ValidationError(
            f"new_status must be one of: {valid}. "
            f"Use update_order_status for other status changes.",
            field="new_status",
        )


def _refuse_status(conn: sqlite3.Connection, order: sqlite3.Row, new_status: str) -> None:
    """The status rules of a cancel or a refund (the same for the write and for its plan)."""
    order_id = order["id"]
    current_status = order["status"]
    if current_status == "VOIDED":
        raise ConflictError(
            f"Order #{order_id} was voided (entered by mistake); it has nothing to return.",
            code=ErrorCode.ORDER_ALREADY_VOIDED,
            details={
                "order_id": order_id,
                "voided_at": order["voided_at"],
                "replaced_by_order_id": _replaced_by(conn, order_id),
            },
        )
    refused = {"order_id": order_id, "status": current_status, "target": new_status}
    if current_status in RETURN_STATUSES:
        raise ConflictError(
            f"Order #{order_id} is already {current_status}.",
            code=ErrorCode.ORDER_RETURN_NOT_ALLOWED,
            details=refused,
        )
    if new_status == "CANCELLED" and current_status not in _CANCELLED_ALLOWED_FROM:
        raise ConflictError(
            f"Cannot cancel order #{order_id} from status {current_status}.",
            code=ErrorCode.ORDER_RETURN_NOT_ALLOWED,
            details=refused,
        )
    if new_status == "REFUNDED" and current_status not in _REFUNDED_ALLOWED_FROM:
        raise ConflictError(
            f"Cannot refund order #{order_id} from status {current_status}.",
            code=ErrorCode.ORDER_RETURN_NOT_ALLOWED,
            details=refused,
        )
    if new_status == "REFUNDED":
        refuse_awaiting_order(order, "refund")  # nothing was sent; cancel it instead


def plan_return(conn: sqlite3.Connection, order_id: int, new_status: str) -> dict:
    """Read-only: what cancelling (CANCELLED) or refunding (REFUNDED) the order would put back, and every rule that
    refuses it now (`blockers`: the code and details the write would answer with; empty when it may be done).
    `closing` is the closing whose profit the cancel or refund would change (a warning, never a blocker), or None.
    A cancel lists the order's open lots: products back to stock, and materials (made at the sale, packaging) with
    the reason. A refund lists the line products only (packaging and materials are used up). A DRAFT put nothing out,
    so a cancel of it lists nothing. Nothing is listed while the status refuses."""
    _check_target(new_status)
    order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    if order is None:
        raise NotFoundError(f"Order with id {order_id} does not exist")
    blockers: list[dict] = []
    products: list[dict] = []
    materials: list[dict] = []

    def blocked(check) -> bool:
        try:
            check()
        except AppError as exc:
            blockers.append({"code": str(exc.code), "details": exc.details})
            return True
        return False

    if blocked(lambda: refuse_consignment_order(order, "return")):
        pass
    elif not blocked(lambda: _refuse_status(conn, order, new_status)) and order["stock_committed"]:
        if new_status == "CANCELLED":
            if not blocked(lambda: refuse_stocktake_after(conn, order)):
                products, materials = summarize_returns(conn, open_movements(conn, order_id))
        else:
            products = [
                {"item_id": item["product_id"], "name": item["product_name"], "quantity": item["quantity"]}
                for item in _fetch_order_items(conn, order_id)
            ]
    day = None if blockers else _profit_day(conn, order, new_status)
    return {
        "order_id": order_id,
        "invoice_number": order["invoice_number"],
        "status": order["status"],
        "target": new_status,
        "blockers": blockers,
        "products": products,
        "materials": materials,
        "closing": closing_for_day(conn, day) if day is not None else None,
    }


def _profit_day(conn: sqlite3.Connection, order: sqlite3.Row, new_status: str) -> date | None:
    """The local day whose profit a cancel or a refund changes: a committed sale leaves (or turns into a loss on) its own
    day; a paid order that waited for materials books its fee as a loss today; anything else is in no figure."""
    if order["stock_committed"]:
        return local_day(order["order_date"], conn)
    if new_status == "CANCELLED" and order["status"] != "DRAFT" and order["paid_date"] is not None:
        return today_local(conn)
    return None


@audited()
def process_return(
    conn: sqlite3.Connection,
    order_id: int,
    new_status: str,
    reason: str | None = None,
) -> None:
    _check_target(new_status)

    with transaction(conn):
        order = conn.execute(
            "SELECT * FROM orders WHERE id = ?", (order_id,)
        ).fetchone()
        if order is None:
            raise NotFoundError(f"Order with id {order_id} does not exist")

        refuse_consignment_order(order, "return")
        _refuse_status(conn, order, new_status)

        if order["stock_committed"]:
            items = _fetch_order_items(conn, order_id)

            # Assumes returned items are always resellable (undamaged). If a returned
            # item is actually damaged, the correct follow-up is to separately log a
            # WASTE-equivalent movement to remove it from stock again.
            if new_status == "REFUNDED":
                for item in items:
                    product = get_product(conn, item["product_id"])
                    if product["made_to_order"]:
                        # A returned made-to-order item is now finished stock —
                        # blend it into the product's unit_cost (section 13),
                        # unlike a normal product's return which never touches cost.
                        new_unit_cost = blend_unit_cost(
                            product["current_stock"],
                            product["unit_cost"],
                            item["quantity"],
                            exact_quantity(item["quantity"]) * item["unit_cost_at_time"],
                        )
                        conn.execute(
                            """
                            UPDATE products
                            SET current_stock = current_stock + ?, unit_cost = ?
                            WHERE id = ?
                            """,
                            (item["quantity"], new_unit_cost, item["product_id"]),
                        )
                        conn.execute(
                            """
                            INSERT INTO stock_movements
                                (item_type, item_id, quantity_change, reason,
                                 reference_order_id, notes, unit_cost_at_time)
                            VALUES ('PRODUCT', ?, ?, 'RETURN', ?, ?, ?)
                            """,
                            (
                                item["product_id"],
                                item["quantity"],
                                order_id,
                                reason,
                                new_unit_cost,
                            ),
                        )
                    else:
                        conn.execute(
                            """
                            UPDATE products
                            SET current_stock = current_stock + ?
                            WHERE id = ?
                            """,
                            (item["quantity"], item["product_id"]),
                        )
                        conn.execute(
                            """
                            INSERT INTO stock_movements
                                (item_type, item_id, quantity_change, reason,
                                 reference_order_id, notes)
                            VALUES ('PRODUCT', ?, ?, 'RETURN', ?, ?)
                            """,
                            (
                                item["product_id"],
                                item["quantity"],
                                order_id,
                                reason,
                            ),
                        )
            else:
                # A stocktake after the sale already counted an item still out: putting it back would count it twice
                # (accounting-rules section 20, the same rule as a void).
                refuse_stocktake_after(conn, order)
                open_lot_rows = open_movements(conn, order_id)
                # CANCELLED: restore exactly what this order's commit actually
                # deducted from finished stock, by reversing its own SALE
                # movements — not the raw line quantity, since a made-to-order
                # line may have been partly or wholly manufactured rather than
                # taken from stock, and no finished units were ever removed
                # for that manufactured portion.
                products, _ = summarize_returns(conn, [m for m in open_lot_rows if m["item_type"] == "PRODUCT"])
                for product in products:
                    conn.execute(
                        """
                        UPDATE products
                        SET current_stock = current_stock + ?
                        WHERE id = ?
                        """,
                        (product["quantity"], product["item_id"]),
                    )
                    conn.execute(
                        """
                        INSERT INTO stock_movements
                            (item_type, item_id, quantity_change, reason,
                             reference_order_id, notes)
                        VALUES ('PRODUCT', ?, ?, 'RETURN', ?, ?)
                        """,
                        (
                            product["item_id"],
                            product["quantity"],
                            order_id,
                            reason,
                        ),
                    )

                # Restore exactly what this order's commit actually deducted, by
                # reversing its own PACKAGING movements — not by re-reading the
                # kit's current items, which may have changed since commit.
                # Only the open lots: an edit may have given part back already (order_lots).
                packaging_movements = [m for m in open_lot_rows if m["reason"] == "PACKAGING"]
                for movement in packaging_movements:
                    restored_quantity = abs(movement["quantity_change"])
                    conn.execute(
                        """
                        UPDATE materials
                        SET current_stock = current_stock + ?
                        WHERE id = ?
                        """,
                        (restored_quantity, movement["item_id"]),
                    )
                    conn.execute(
                        """
                        INSERT INTO stock_movements
                            (item_type, item_id, quantity_change, reason,
                             reference_order_id, notes)
                        VALUES ('MATERIAL', ?, ?, 'RETURN', ?, ?)
                        """,
                        (
                            movement["item_id"],
                            restored_quantity,
                            order_id,
                            reason,
                        ),
                    )

                # Restore materials consumed manufacturing made-to-order lines,
                # by reversing this order's own PRODUCTION_CONSUMPTION movements.
                production_movements = [m for m in open_lot_rows if m["reason"] == "PRODUCTION_CONSUMPTION"]
                for movement in production_movements:
                    restored_quantity = abs(movement["quantity_change"])
                    conn.execute(
                        """
                        UPDATE materials
                        SET current_stock = current_stock + ?
                        WHERE id = ?
                        """,
                        (restored_quantity, movement["item_id"]),
                    )
                    conn.execute(
                        """
                        INSERT INTO stock_movements
                            (item_type, item_id, quantity_change, reason,
                             reference_order_id, notes)
                        VALUES ('MATERIAL', ?, ?, 'RETURN', ?, ?)
                        """,
                        (
                            movement["item_id"],
                            restored_quantity,
                            order_id,
                            reason,
                        ),
                    )

        if new_status == "CANCELLED" and not order["stock_committed"] and order["paid_date"] is not None:
            # A paid order that waited for materials: its gateway fee is a loss on the cancel day (section 25), so the
            # order is booked at the cancel moment; ordered_at keeps the sale moment.
            conn.execute(
                "UPDATE orders SET status = ?, order_date = ?, ordered_at = COALESCE(ordered_at, order_date) WHERE id = ?",
                (new_status, now_utc(), order_id),
            )
        else:
            conn.execute(
                "UPDATE orders SET status = ? WHERE id = ?",
                (new_status, order_id),
            )
