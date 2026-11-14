"""Cancels/refunds an order (CANCELLED/REFUNDED), restores stock, records RETURN stock movements. A cancel returns the order's open lots (order_lots) and is refused with STOCKTAKE_AFTER_SALE when a stocktake after the sale point counted an item still out (accounting-rules section 20)."""

import sqlite3

from db.audit import audited
from db.connection import transaction
from db.costing import blend_unit_cost, exact_quantity
from db.errors import ConflictError, ErrorCode, NotFoundError, ValidationError
from db.order_lots import open_movements
from db.order_voids import refuse_stocktake_after
from db.orders import _fetch_order_items, replaced_by_order_id as _replaced_by
from db.products import get_product

RETURN_STATUSES = ("CANCELLED", "REFUNDED")

_CANCELLED_ALLOWED_FROM = {"DRAFT", "PENDING", "PAID"}
_REFUNDED_ALLOWED_FROM = {"PAID", "COMPLETED"}


@audited()
def process_return(
    conn: sqlite3.Connection,
    order_id: int,
    new_status: str,
    reason: str | None = None,
) -> None:
    if new_status not in RETURN_STATUSES:
        valid = ", ".join(RETURN_STATUSES)
        raise ValidationError(
            f"new_status must be one of: {valid}. "
            f"Use update_order_status for other status changes.",
            field="new_status",
        )

    with transaction(conn):
        order = conn.execute(
            "SELECT * FROM orders WHERE id = ?", (order_id,)
        ).fetchone()
        if order is None:
            raise NotFoundError(f"Order with id {order_id} does not exist")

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
        if current_status in RETURN_STATUSES:
            raise ConflictError(
                f"Order #{order_id} is already {current_status}."
            )

        if new_status == "CANCELLED" and current_status not in _CANCELLED_ALLOWED_FROM:
            raise ConflictError(
                f"Cannot cancel order #{order_id} from status {current_status}."
            )
        if new_status == "REFUNDED" and current_status not in _REFUNDED_ALLOWED_FROM:
            raise ConflictError(
                f"Cannot refund order #{order_id} from status {current_status}."
            )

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
                sale_movements = conn.execute(
                    """
                    SELECT item_id, SUM(-quantity_change) AS restored_quantity
                    FROM stock_movements
                    WHERE reason = 'SALE' AND reference_order_id = ?
                    GROUP BY item_id
                    HAVING SUM(-quantity_change) > 0
                    """,
                    (order_id,),
                ).fetchall()
                for movement in sale_movements:
                    conn.execute(
                        """
                        UPDATE products
                        SET current_stock = current_stock + ?
                        WHERE id = ?
                        """,
                        (movement["restored_quantity"], movement["item_id"]),
                    )
                    conn.execute(
                        """
                        INSERT INTO stock_movements
                            (item_type, item_id, quantity_change, reason,
                             reference_order_id, notes)
                        VALUES ('PRODUCT', ?, ?, 'RETURN', ?, ?)
                        """,
                        (
                            movement["item_id"],
                            movement["restored_quantity"],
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

        conn.execute(
            "UPDATE orders SET status = ? WHERE id = ?",
            (new_status, order_id),
        )
