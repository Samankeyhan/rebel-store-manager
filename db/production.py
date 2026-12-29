"""Production batches: consume recipe materials (STOCK only), increase product stock, freeze a per-batch unit cost.
Stores `total_cost` and `created_at` (when recorded, distinct from a possibly backdated `production_date`); both are NULL for batches before migration 006."""

import sqlite3

from db.audit import audited
from db.connection import transaction
from db.costing import blend_unit_cost, check_quantity, cost_per_sql, per_unit, per_unit_cost, recipe_batch_total
from db.errors import ErrorCode, InsufficientStockError, NotFoundError, ValidationError
from db.products import get_product
from db.timeutil import normalize_record_date, now_utc
from db.waiting_stock import keeps_waiting_stock


def _fetch_recipe_for_production(
    conn: sqlite3.Connection, product_id: int
) -> list[sqlite3.Row]:
    rows = conn.execute(
        f"""
        SELECT
            product_recipe.material_id,
            product_recipe.quantity_needed,
            product_recipe.cost_basis,
            materials.name AS material_name,
            materials.type AS material_type,
            materials.current_stock,
            materials.unit_cost AS material_unit_cost,
            {cost_per_sql(conn)} AS material_cost_per
        FROM product_recipe
        JOIN materials ON materials.id = product_recipe.material_id
        WHERE product_recipe.product_id = ?
        ORDER BY materials.name
        """,
        (product_id,),
    ).fetchall()
    return list(rows)


@audited()
@keeps_waiting_stock
def run_production_batch(
    conn: sqlite3.Connection,
    product_id: int,
    quantity_produced: int,
    notes: str | None = None,
    production_date: str | None = None,
) -> int:
    product = get_product(conn, product_id)
    if product is None:
        raise NotFoundError(f"Product with id {product_id} does not exist")

    check_quantity(quantity_produced, "quantity_produced", whole=True)

    # None keeps the column default (now); the batch's stock movements are
    # dated the same way, like purchases date theirs.
    if production_date is not None:
        production_date = normalize_record_date(production_date, conn)

    with transaction(conn):
        recipe = _fetch_recipe_for_production(conn, product_id)
        if not recipe:
            raise ValidationError(
                f"Product '{product['name']}' has no recipe defined — "
                f"add one before running production.",
                code=ErrorCode.PRODUCT_NO_RECIPE,
                details={"product_id": product["id"], "product_name": product["name"]},
            )

        requirements: list[dict] = []
        for row in recipe:
            if row["cost_basis"] == "PER_BATCH":
                needed = row["quantity_needed"]
            else:
                needed = row["quantity_needed"] * quantity_produced
            requirements.append(
                {
                    "material_id": row["material_id"],
                    "material_name": row["material_name"],
                    "material_type": row["material_type"],
                    "current_stock": row["current_stock"],
                    "unit_cost": row["material_unit_cost"],
                    "needed": needed,
                }
            )

        for req in requirements:
            if req["material_type"] == "STOCK":
                available = req["current_stock"]
                needed = req["needed"]
                if available < needed:
                    raise InsufficientStockError(
                        f"Insufficient stock for '{req['material_name']}': "
                        f"need {needed}, available {available}",
                        item_name=req["material_name"],
                        needed=needed,
                        available=available,
                    )

        batch_total_cost = recipe_batch_total(
            [
                (row["quantity_needed"], row["cost_basis"], per_unit(row["material_unit_cost"], row["material_cost_per"]))
                for row in recipe
            ],
            quantity_produced,
        )
        unit_cost = per_unit_cost(batch_total_cost, quantity_produced)

        cursor = conn.execute(
            """
            INSERT INTO production_batches
                (product_id, quantity_produced, unit_cost, total_cost, notes,
                 production_date, created_at)
            VALUES (?, ?, ?, ?, ?, COALESCE(?, datetime('now')), ?)
            """,
            # total_cost is the batch total unit_cost was divided from;
            # created_at is when the batch was recorded, even if
            # production_date is backdated.
            (
                product_id,
                quantity_produced,
                unit_cost,
                batch_total_cost,
                notes,
                production_date,
                now_utc(),
            ),
        )
        batch_id = cursor.lastrowid

        for req in requirements:
            conn.execute(
                """
                INSERT INTO production_batch_materials
                    (production_batch_id, material_id, quantity_used, unit_cost_at_time)
                VALUES (?, ?, ?, ?)
                """,
                (
                    batch_id,
                    req["material_id"],
                    req["needed"],
                    req["unit_cost"],
                ),
            )

            if req["material_type"] == "STOCK":
                conn.execute(
                    """
                    UPDATE materials
                    SET current_stock = current_stock - ?
                    WHERE id = ?
                    """,
                    (req["needed"], req["material_id"]),
                )
                conn.execute(
                    """
                    INSERT INTO stock_movements
                        (item_type, item_id, quantity_change, reason,
                         reference_production_batch_id, movement_date)
                    VALUES ('MATERIAL', ?, ?, 'PRODUCTION_CONSUMPTION', ?,
                            COALESCE(?, datetime('now')))
                    """,
                    (
                        req["material_id"],
                        -req["needed"],
                        batch_id,
                        production_date,
                    ),
                )

        new_product_unit_cost = blend_unit_cost(
            product["current_stock"],
            product["unit_cost"],
            quantity_produced,
            batch_total_cost,
        )

        conn.execute(
            """
            UPDATE products
            SET current_stock = current_stock + ?, unit_cost = ?
            WHERE id = ?
            """,
            (quantity_produced, new_product_unit_cost, product_id),
        )

        conn.execute(
            """
            INSERT INTO stock_movements
                (item_type, item_id, quantity_change, reason,
                 reference_production_batch_id, movement_date)
            VALUES ('PRODUCT', ?, ?, 'PRODUCTION_OUTPUT', ?,
                    COALESCE(?, datetime('now')))
            """,
            (product_id, quantity_produced, batch_id, production_date),
        )

    return batch_id


def get_production_batch(conn: sqlite3.Connection, batch_id: int) -> dict:
    batch = conn.execute(
        "SELECT * FROM production_batches WHERE id = ?", (batch_id,)
    ).fetchone()
    if batch is None:
        raise NotFoundError(f"Production batch with id {batch_id} does not exist")

    materials = conn.execute(
        f"""
        SELECT
            production_batch_materials.*,
            materials.name AS material_name,
            materials.type AS material_type,
            materials.unit AS material_unit,
            {cost_per_sql(conn)} AS cost_per
        FROM production_batch_materials
        JOIN materials ON materials.id = production_batch_materials.material_id
        WHERE production_batch_materials.production_batch_id = ?
        ORDER BY materials.name
        """,
        (batch_id,),
    ).fetchall()

    return {
        "batch": dict(batch),
        "materials": [dict(row) for row in materials],
    }


def list_production_batches(
    conn: sqlite3.Connection, product_id: int | None = None
) -> list[dict]:
    if product_id is not None:
        rows = conn.execute(
            """
            SELECT
                production_batches.*,
                products.name AS product_name
            FROM production_batches
            JOIN products ON products.id = production_batches.product_id
            WHERE production_batches.product_id = ?
            ORDER BY production_batches.production_date DESC,
                     production_batches.id DESC
            """,
            (product_id,),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT
                production_batches.*,
                products.name AS product_name
            FROM production_batches
            JOIN products ON products.id = production_batches.product_id
            ORDER BY production_batches.production_date DESC,
                     production_batches.id DESC
            """
        ).fetchall()
    return [dict(row) for row in rows]
