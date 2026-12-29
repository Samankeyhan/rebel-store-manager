"""Manual stock corrections and waste write-offs (WASTE / ADJUSTMENT) for materials or products.
`record_service_waste`: the waste of a SERVICE material (no stock): a WASTE movement with no stock change, valued at the price per unit it stores (accounting rules section 8).
`update_waste` / `undo_waste`: a waste entry can be changed or taken back while its days are open and no stocktake has counted the item since; a note can always be changed."""

import sqlite3
from datetime import date

from db.audit import audited
from db.connection import transaction
from db.costing import blend_unit_cost, check_money, check_quantity, cost_per_sql, exact_quantity, round_half_even
from db.constants import MAX_QUANTITY
from db.errors import ConflictError, ErrorCode, InsufficientStockError, NotFoundError, ValidationError
from db.materials import get_material
from db.period_lock import refuse_closed_day
from db.products import get_product
from db.timeutil import local_day, move_to_local_day, normalize_record_date, refuse_future_day, to_utc_range
from db.waiting_stock import keeps_waiting_stock

VALID_ITEM_TYPES = ("MATERIAL", "PRODUCT")
VALID_REASONS = ("WASTE", "ADJUSTMENT")


def _validate_item_type(item_type: str) -> None:
    if item_type not in VALID_ITEM_TYPES:
        valid = ", ".join(VALID_ITEM_TYPES)
        raise ValidationError(
            f"Invalid item_type '{item_type}'. Must be one of: {valid}",
            field="item_type",
        )


def _validate_reason(reason: str) -> None:
    if reason not in VALID_REASONS:
        valid = ", ".join(VALID_REASONS)
        raise ValidationError(
            f"Invalid reason '{reason}'. Must be one of: {valid}", field="reason"
        )


def _get_and_validate_item(
    conn: sqlite3.Connection, item_type: str, item_id: int, allow_inactive: bool = False
) -> dict:
    if item_type == "MATERIAL":
        material = get_material(conn, item_id)
        if material is None:
            raise NotFoundError(f"Material with id {item_id} does not exist")
        if not material["is_active"] and not allow_inactive:
            raise ValidationError(f"Material '{material['name']}' is not active")
        if material["type"] == "SERVICE":
            raise ValidationError(
                f"Material '{material['name']}' is a SERVICE and has no stock to adjust"
            )
        return material
    else:
        product = get_product(conn, item_id)
        if product is None:
            raise NotFoundError(f"Product with id {item_id} does not exist")
        if not product["is_active"] and not allow_inactive:
            raise ValidationError(f"Product '{product['name']}' is not active")
        return product


@audited()
@keeps_waiting_stock
def record_stock_adjustment(
    conn: sqlite3.Connection,
    item_type: str,
    item_id: int,
    quantity_change: float,
    reason: str,
    unit_cost: int | None = None,
    notes: str | None = None,
    movement_date: str | None = None,
    allow_inactive: bool = False,
) -> int:
    """`allow_inactive` is for the stocktake only (an archived item can still hold stock): every other
    caller keeps refusing an inactive item."""
    _validate_item_type(item_type)
    _validate_reason(reason)

    if quantity_change == 0:
        raise ValidationError("quantity_change must not be 0", field="quantity_change")
    if abs(quantity_change) > MAX_QUANTITY:
        raise ValidationError(
            f"quantity_change must be between -{MAX_QUANTITY} and {MAX_QUANTITY}",
            field="quantity_change",
            code=ErrorCode.QUANTITY_OUT_OF_RANGE,
            details={"min": -MAX_QUANTITY, "max": MAX_QUANTITY},
        )

    if item_type == "PRODUCT":
        if quantity_change != int(quantity_change):
            raise ValidationError(
                f"quantity_change must be a whole number for products, "
                f"got {quantity_change}",
                field="quantity_change",
                code=ErrorCode.QUANTITY_NOT_WHOLE,
            )
        quantity_change = int(quantity_change)

    if reason == "WASTE" and quantity_change >= 0:
        raise ValidationError(
            "WASTE quantity_change must be negative", field="quantity_change"
        )

    if unit_cost is not None:
        if not (reason == "ADJUSTMENT" and quantity_change > 0):
            raise ValidationError(
                "unit_cost is only allowed for a positive ADJUSTMENT",
                field="unit_cost",
            )
        check_money(unit_cost, "unit_cost")
        if unit_cost < 0:
            raise ValidationError(
                f"unit_cost must be >= 0, got {unit_cost}", field="unit_cost"
            )

    item = _get_and_validate_item(conn, item_type, item_id, allow_inactive)

    current_stock = item["current_stock"]
    new_stock = current_stock + quantity_change
    if new_stock < 0:
        raise InsufficientStockError(
            f"Insufficient stock for '{item['name']}': "
            f"need {abs(quantity_change)}, available {current_stock}",
            item_name=item["name"],
            needed=abs(quantity_change),
            available=current_stock,
        )

    if unit_cost is not None:
        new_unit_cost = blend_unit_cost(
            current_stock, item["unit_cost"], quantity_change,
            exact_quantity(quantity_change) * unit_cost,
            zero_is_unknown=item_type == "MATERIAL",
        )
    else:
        new_unit_cost = item["unit_cost"]

    if movement_date is not None:
        given_day = movement_date.strip()[:10]
        movement_date = normalize_record_date(movement_date, conn)
        if reason == "WASTE":
            refuse_future_day(conn, date.fromisoformat(given_day), "movement_date")

    table = "materials" if item_type == "MATERIAL" else "products"

    with transaction(conn):
        if unit_cost is not None:
            conn.execute(
                f"""
                UPDATE {table}
                SET current_stock = current_stock + ?, unit_cost = ?
                WHERE id = ?
                """,
                (quantity_change, new_unit_cost, item_id),
            )
        else:
            conn.execute(
                f"""
                UPDATE {table}
                SET current_stock = current_stock + ?
                WHERE id = ?
                """,
                (quantity_change, item_id),
            )

        if movement_date is not None:
            cursor = conn.execute(
                """
                INSERT INTO stock_movements
                    (item_type, item_id, quantity_change, reason,
                     unit_cost_at_time, movement_date, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item_type,
                    item_id,
                    quantity_change,
                    reason,
                    new_unit_cost,
                    movement_date,
                    notes,
                ),
            )
        else:
            cursor = conn.execute(
                """
                INSERT INTO stock_movements
                    (item_type, item_id, quantity_change, reason,
                     unit_cost_at_time, notes)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (item_type, item_id, quantity_change, reason, new_unit_cost, notes),
            )

        movement_id = cursor.lastrowid

    return movement_id


@audited()
def record_service_waste(
    conn: sqlite3.Connection,
    material_id: int,
    quantity: float,
    unit_cost: int | None = None,
    notes: str | None = None,
    movement_date: str | None = None,
) -> int:
    """Records `quantity` units of a SERVICE wasted (a failed print job): one WASTE movement, `quantity_change` =
    -quantity, `unit_cost_at_time` = `unit_cost` (default: the material's current cost), and no stock change.
    A material at cost 0 ("not entered") is refused: MATERIAL_NO_UNIT_COST. Today or past only."""
    if isinstance(quantity, bool) or not isinstance(quantity, (int, float)):
        raise ValidationError(f"quantity must be a number, got {quantity!r}", field="quantity")
    check_quantity(quantity, "quantity")
    if unit_cost is not None:
        if isinstance(unit_cost, bool) or not isinstance(unit_cost, int):
            raise ValidationError(
                f"unit_cost must be a whole number of Rial, got {unit_cost!r}", field="unit_cost"
            )
        check_money(unit_cost, "unit_cost")
        if unit_cost < 1:
            raise ValidationError(f"unit_cost must be at least 1 Rial, got {unit_cost}", field="unit_cost")

    material = get_material(conn, material_id)
    if material is None:
        raise NotFoundError(f"Material with id {material_id} does not exist")
    if not material["is_active"]:
        raise ValidationError(f"Material '{material['name']}' is not active", field="material_id")
    if material["type"] != "SERVICE":
        raise ValidationError(
            f"Material '{material['name']}' is not a SERVICE: its waste is a stock adjustment",
            field="material_id",
        )
    if material["unit_cost"] == 0:
        raise ValidationError(
            f"Material '{material['name']}' has no unit cost yet: set its price first",
            field="material_id",
            code=ErrorCode.MATERIAL_NO_UNIT_COST,
            details={"material_id": material_id, "material_name": material["name"]},
        )
    price = unit_cost if unit_cost is not None else material["unit_cost"]
    round_half_even(exact_quantity(quantity) * price)  # the amount stays inside MAX_MONEY

    stored_date = None
    if movement_date is not None:
        stored_date = normalize_record_date(movement_date, conn)
        refuse_future_day(conn, date.fromisoformat(movement_date.strip()[:10]), "movement_date")

    with transaction(conn):
        cursor = conn.execute(
            """
            INSERT INTO stock_movements
                (item_type, item_id, quantity_change, reason, unit_cost_at_time,
                 movement_date, notes)
            VALUES ('MATERIAL', ?, ?, 'WASTE', ?, COALESCE(?, datetime('now')), ?)
            """,
            (material_id, -quantity, price, stored_date, notes),
        )
    return cursor.lastrowid


_WASTE_FIELDS = ("quantity", "movement_date", "notes", "unit_cost")


def _waste_row(conn: sqlite3.Connection, movement_id: int) -> dict:
    row = get_stock_movement(conn, movement_id)
    if row is None:
        raise NotFoundError(f"Stock movement with id {movement_id} does not exist")
    if row["reason"] != "WASTE":
        raise ValidationError("only a waste entry can be changed or undone", field="movement_id")
    return row


def _is_service(conn: sqlite3.Connection, row: dict) -> bool:
    return row["item_type"] == "MATERIAL" and get_material(conn, row["item_id"])["type"] == "SERVICE"


def _refuse_counted_since(conn: sqlite3.Connection, row: dict) -> None:
    """A stocktake after the entry counted what was really there: moving its quantity now would count it twice."""
    from db.stocktake import stocktake_after  # db.stocktake writes through this module

    counted = stocktake_after(conn, row["id"], {(row["item_type"], row["item_id"])})
    if counted is None:
        return
    raise ConflictError(
        "A stocktake recorded after this waste entry counted the item; changing the entry would count it twice",
        code=ErrorCode.STOCKTAKE_AFTER_WASTE,
        details={
            "movement_id": row["id"],
            "item_type": row["item_type"],
            "item_id": row["item_id"],
            "item_name": row["item_name"],
            "stocktake_date": local_day(counted["movement_date"], conn).isoformat(),
        },
    )


def _lowest_balance_since(conn: sqlite3.Connection, row: dict, current_stock) -> float:
    """The least stock the item had at or after this movement (in id order, as the stock history is replayed). Wasting
    that much more here keeps every later balance at 0 or above."""
    from db.stocktake import difference

    later = conn.execute(
        "SELECT quantity_change FROM stock_movements WHERE item_type = ? AND item_id = ? AND id > ? ORDER BY id DESC",
        (row["item_type"], row["item_id"], row["id"]),
    ).fetchall()
    balance = lowest = current_stock
    for movement in later:
        balance = float(difference(balance, movement["quantity_change"]))
        lowest = min(lowest, balance)
    return lowest


def _move_stock(conn: sqlite3.Connection, row: dict, returned) -> None:
    """`returned` > 0 comes back into stock at the cost the entry saved (weighted average, as a voided order's stock);
    `returned` < 0 goes out, which leaves the cost as it is."""
    from db.order_lots import cost_after_return  # db.order_lots imports db.stocktake, which imports this module
    from db.stocktake import difference

    is_material = row["item_type"] == "MATERIAL"
    table = "materials" if is_material else "products"
    item = (get_material if is_material else get_product)(conn, row["item_id"])
    cost = item["unit_cost"]
    if returned > 0:
        frozen = row["unit_cost_at_time"]
        if is_material and frozen == 0:
            frozen = None  # "not entered" when it was wasted: it comes back at today's cost
        cost = cost_after_return(item["current_stock"], cost, [(exact_quantity(returned), frozen)], is_material)
    else:
        available = _lowest_balance_since(conn, row, item["current_stock"])
        if difference(available, -returned) < 0:
            raise InsufficientStockError(
                "Insufficient stock for this waste entry",
                item_name=item["name"],
                needed=float(-returned),
                available=float(available),
            )
    stock = difference(item["current_stock"], -returned)
    stock = float(stock) if is_material else int(stock)
    conn.execute(f"UPDATE {table} SET current_stock = ?, unit_cost = ? WHERE id = ?", (stock, cost, row["item_id"]))


@audited()
def undo_waste(conn: sqlite3.Connection, movement_id: int) -> None:
    """Removes a waste entry (the audit log keeps it) and returns its stock at the cost saved on it: exactly as before
    while the item's cost has not moved, by weighted average if it has. A service has no stock: only the entry goes.
    Refused: PERIOD_CLOSED on its day, STOCKTAKE_AFTER_WASTE."""
    with transaction(conn):
        row = _waste_row(conn, movement_id)
        refuse_closed_day(conn, local_day(row["movement_date"], conn))
        _refuse_counted_since(conn, row)
        if not _is_service(conn, row):
            _move_stock(conn, row, -row["quantity_change"])
        conn.execute("DELETE FROM stock_movements WHERE id = ?", (movement_id,))


@audited()
@keeps_waiting_stock
def update_waste(conn: sqlite3.Connection, movement_id: int, **fields) -> None:
    """Changes a waste entry: `quantity` (the units wasted, positive), `movement_date` (a local day, not in the future),
    `notes`, and for a service `unit_cost` (the price per unit). A changed quantity moves the stock by the difference,
    at the entry's own saved cost. Anything but the note is refused on a closed day, old or new (PERIOD_CLOSED), and
    after a stocktake counted the item (STOCKTAKE_AFTER_WASTE). For another item: undo and enter it again."""
    for name, value in fields.items():
        if name not in _WASTE_FIELDS:
            raise ValidationError(f"Unknown field '{name}'", field=name)
        if value is None and name != "notes":
            raise ValidationError(f"{name} cannot be empty", field=name)

    from db.stocktake import difference

    with transaction(conn):
        row = _waste_row(conn, movement_id)
        service = _is_service(conn, row)
        changes: dict = {}
        returned = 0
        if "quantity" in fields:
            quantity = fields["quantity"]
            if isinstance(quantity, bool) or not isinstance(quantity, (int, float)):
                raise ValidationError(f"quantity must be a number, got {quantity!r}", field="quantity")
            check_quantity(quantity, "quantity")
            if row["item_type"] == "PRODUCT":
                if quantity != int(quantity):
                    raise ValidationError(
                        f"quantity must be a whole number for products, got {quantity}",
                        field="quantity",
                        code=ErrorCode.QUANTITY_NOT_WHOLE,
                    )
                quantity = int(quantity)
            if exact_quantity(quantity) != -exact_quantity(row["quantity_change"]):
                changes["quantity_change"] = -quantity
                returned = float(difference(-row["quantity_change"], quantity))
        if "unit_cost" in fields:
            price = fields["unit_cost"]
            if not service:
                raise ValidationError("only a service has a price per unit to change", field="unit_cost")
            if isinstance(price, bool) or not isinstance(price, int):
                raise ValidationError(f"unit_cost must be a whole number of Rial, got {price!r}", field="unit_cost")
            check_money(price, "unit_cost")
            if price < 1:
                raise ValidationError(f"unit_cost must be at least 1 Rial, got {price}", field="unit_cost")
            if price != row["unit_cost_at_time"]:
                changes["unit_cost_at_time"] = price
        old_day = local_day(row["movement_date"], conn)
        new_day = old_day
        if "movement_date" in fields:
            day = fields["movement_date"]
            normalize_record_date(day, conn)  # a real "YYYY-MM-DD"
            new_day = date.fromisoformat(day.strip()[:10])
            if new_day != old_day:  # the same day keeps the stored time of day
                refuse_future_day(conn, new_day, "movement_date")
                changes["movement_date"] = move_to_local_day(row["movement_date"], new_day, conn)
        if changes:
            refuse_closed_day(conn, old_day)
            refuse_closed_day(conn, new_day)
            _refuse_counted_since(conn, row)
        if "notes" in fields:
            notes = (fields["notes"] or "").strip() or None
            if notes != row["notes"]:
                changes["notes"] = notes
        if not changes:
            return

        if service:
            quantity = -changes.get("quantity_change", row["quantity_change"])
            price = changes.get("unit_cost_at_time", row["unit_cost_at_time"])
            if price is not None:
                round_half_even(exact_quantity(quantity) * price)  # the amount stays inside MAX_MONEY
        elif returned:
            _move_stock(conn, row, returned)
        assignments = ", ".join(f"{column} = ?" for column in changes)
        conn.execute(f"UPDATE stock_movements SET {assignments} WHERE id = ?", (*changes.values(), movement_id))


def get_stock_movement(conn: sqlite3.Connection, movement_id: int) -> dict | None:
    row = conn.execute(
        f"""
        SELECT
            stock_movements.*,
            CASE
                WHEN stock_movements.item_type = 'MATERIAL' THEN materials.name
                WHEN stock_movements.item_type = 'PRODUCT' THEN products.name
            END AS item_name,
            COALESCE({cost_per_sql(conn)}, 1) AS cost_per
        FROM stock_movements
        LEFT JOIN materials
            ON stock_movements.item_type = 'MATERIAL'
            AND materials.id = stock_movements.item_id
        LEFT JOIN products
            ON stock_movements.item_type = 'PRODUCT'
            AND products.id = stock_movements.item_id
        WHERE stock_movements.id = ?
        """,
        (movement_id,),
    ).fetchone()
    if row is None:
        return None
    return dict(row)


def list_stock_adjustments(
    conn: sqlite3.Connection,
    item_type: str | None = None,
    reason: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> list[dict]:
    if item_type is not None:
        _validate_item_type(item_type)
    if reason is not None:
        _validate_reason(reason)

    query = f"""
        SELECT
            stock_movements.*,
            CASE
                WHEN stock_movements.item_type = 'MATERIAL' THEN materials.name
                WHEN stock_movements.item_type = 'PRODUCT' THEN products.name
            END AS item_name,
            COALESCE({cost_per_sql(conn)}, 1) AS cost_per
        FROM stock_movements
        LEFT JOIN materials
            ON stock_movements.item_type = 'MATERIAL'
            AND materials.id = stock_movements.item_id
        LEFT JOIN products
            ON stock_movements.item_type = 'PRODUCT'
            AND products.id = stock_movements.item_id
        WHERE stock_movements.reason IN ('WASTE', 'ADJUSTMENT')
    """
    params: list = []

    if item_type is not None:
        query += " AND stock_movements.item_type = ?"
        params.append(item_type)
    if reason is not None:
        query += " AND stock_movements.reason = ?"
        params.append(reason)
    start_utc, end_exclusive_utc = to_utc_range(start_date, end_date, conn)
    if start_utc is not None:
        query += " AND stock_movements.movement_date >= ?"
        params.append(start_utc)
    if end_exclusive_utc is not None:
        query += " AND stock_movements.movement_date < ?"
        params.append(end_exclusive_utc)

    query += " ORDER BY stock_movements.movement_date DESC, stock_movements.id DESC"

    rows = conn.execute(query, params).fetchall()
    return [dict(row) for row in rows]
