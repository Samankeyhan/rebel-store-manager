"""Taking products out of stock for goods that leave the shelf: the part of a sale's commit (accounting-rules sections 7
and 13) that a consignment hand-over (section 24) shares. Nothing here is specific to an order.

- `plan_takes` checks and prices the products of a list of needs: a normal product is taken from finished stock at its
  unit cost; a made-to-order product takes finished stock first and makes the shortfall from the recipe at today's
  material costs, its line cost being the weighted average of the two, rounded once (section 13). It raises
  ValidationError (PRODUCT_NO_RECIPE, PRODUCT_NO_UNIT_COST) and InsufficientStockError (a product, or a material of a
  recipe) before anything is written.
- `write_takes` writes the stock side of such a plan, in one fixed order: per item a SALE movement (product, frozen at the
  product's unit cost), then per material a PRODUCTION_CONSUMPTION movement (frozen at its unit cost). The movement is
  linked to its owner through `reference_order_id` (a sale) or `reference_consignment_id` (a hand-over).
The kit (packaging) of an order stays in `orders`; it is not a product take."""

import sqlite3

from db.costing import cost_per_sql, exact_quantity, per_unit, recipe_batch_total, round_half_even
from db.errors import ErrorCode, InsufficientStockError, ValidationError
from db.materials import get_material
from db.products import get_product

# The columns a movement may name as its owner. A whitelist: the name is put into SQL.
REFERENCE_COLUMNS = ("reference_order_id", "reference_consignment_id")


def fetch_recipe(conn: sqlite3.Connection, product_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        f"""
        SELECT
            product_recipe.material_id,
            product_recipe.quantity_needed,
            product_recipe.cost_basis,
            materials.name AS material_name,
            materials.type AS material_type,
            materials.unit_cost AS material_unit_cost,
            {cost_per_sql(conn)} AS material_cost_per
        FROM product_recipe
        JOIN materials ON materials.id = product_recipe.material_id
        WHERE product_recipe.product_id = ?
        """,
        (product_id,),
    ).fetchall()


def recipe_requirements(recipe_rows: list[sqlite3.Row], batch_qty: float) -> list[dict]:
    requirements = []
    for row in recipe_rows:
        if row["cost_basis"] == "PER_BATCH":
            needed = row["quantity_needed"]
        else:
            needed = row["quantity_needed"] * batch_qty
        requirements.append(
            {
                "material_id": row["material_id"],
                "material_name": row["material_name"],
                "material_type": row["material_type"],
                "unit_cost": row["material_unit_cost"],
                "needed": needed,
            }
        )
    return requirements


def plan_takes(conn: sqlite3.Connection, needed_by_product: dict[int, float], label: str) -> dict:
    """Check and price the stock needed for `needed_by_product` {product_id: quantity}. `label` names the owner in a
    refusal message ("order #7"). Returns {products_by_id, made_to_order_plan {product_id: {from_stock, to_make,
    unit_cost_at_time}}, material_needed {material_id: quantity}, material_costs {material_id: unit cost now}}."""
    products_by_id: dict[int, dict] = {}
    made_to_order_plan: dict[int, dict] = {}
    material_needed: dict[int, float] = {}
    # Each material's unit_cost at this moment, frozen on its movement (a void returns at it).
    material_costs: dict[int, int] = {}

    for product_id, needed in needed_by_product.items():
        product = get_product(conn, product_id)
        products_by_id[product_id] = product

        if product["made_to_order"]:
            recipe_rows = fetch_recipe(conn, product_id)
            if not recipe_rows:
                raise ValidationError(
                    f"Cannot commit {label}: product '{product['name']}' "
                    f"is made-to-order but has no recipe",
                    field="made_to_order",
                    code=ErrorCode.PRODUCT_NO_RECIPE,
                    details={"product_id": product["id"], "product_name": product["name"]},
                )

            from_stock = min(product["current_stock"], needed)
            to_make = needed - from_stock

            if from_stock > 0 and product["unit_cost"] is None:
                raise ValidationError(
                    f"Cannot commit {label}: product '{product['name']}' "
                    f"has no unit_cost",
                    field="unit_cost",
                    code=ErrorCode.PRODUCT_NO_UNIT_COST,
                    details={"product_id": product["id"], "product_name": product["name"]},
                )

            make_cost = 0
            if to_make > 0:
                requirements = recipe_requirements(recipe_rows, to_make)
                make_cost = recipe_batch_total(
                    [
                        (row["quantity_needed"], row["cost_basis"], per_unit(row["material_unit_cost"], row["material_cost_per"]))
                        for row in recipe_rows
                    ],
                    to_make,
                )
                for req in requirements:
                    if req["material_type"] == "STOCK":
                        material_needed[req["material_id"]] = (
                            material_needed.get(req["material_id"], 0)
                            + req["needed"]
                        )
                        material_costs[req["material_id"]] = req["unit_cost"]

            unit_cost_at_time = round_half_even(
                (exact_quantity(from_stock) * (product["unit_cost"] or 0) + make_cost)
                / exact_quantity(needed)
            )

            made_to_order_plan[product_id] = {
                "from_stock": from_stock,
                "to_make": to_make,
                "unit_cost_at_time": unit_cost_at_time,
            }
        else:
            if product["unit_cost"] is None:
                raise ValidationError(
                    f"Cannot commit {label}: product '{product['name']}' "
                    f"has no unit_cost",
                    field="unit_cost",
                    code=ErrorCode.PRODUCT_NO_UNIT_COST,
                    details={"product_id": product["id"], "product_name": product["name"]},
                )
            if product["current_stock"] < needed:
                raise InsufficientStockError(
                    f"Product '{product['name']}': insufficient stock — "
                    f"need {needed}, available {product['current_stock']}",
                    item_name=product["name"],
                    needed=needed,
                    available=product["current_stock"],
                )

    for material_id, needed_qty in material_needed.items():
        material = get_material(conn, material_id)
        if material["current_stock"] < needed_qty:
            raise InsufficientStockError(
                f"Material '{material['name']}': insufficient stock — "
                f"need {needed_qty}, available {material['current_stock']}",
                item_name=material["name"],
                needed=needed_qty,
                available=material["current_stock"],
            )

    return {
        "products_by_id": products_by_id,
        "made_to_order_plan": made_to_order_plan,
        "material_needed": material_needed,
        "material_costs": material_costs,
    }


def write_takes(conn: sqlite3.Connection, items, plan: dict, reference_column: str, reference_id: int) -> list[dict]:
    """Write the stock side of `plan` (from `plan_takes`) for `items` (mappings with product_id and quantity, in line
    order). Returns, per item, {item, taken (units from finished stock), unit_cost_at_time (the line's frozen cost)}; the
    caller stores that cost on its own line."""
    if reference_column not in REFERENCE_COLUMNS:
        raise ValueError(f"unknown movement reference column {reference_column!r}")
    products_by_id = plan["products_by_id"]
    made_to_order_plan = plan["made_to_order_plan"]
    material_needed = plan["material_needed"]
    material_costs = plan["material_costs"]

    remaining_from_stock = {
        product_id: item_plan["from_stock"] for product_id, item_plan in made_to_order_plan.items()
    }
    written: list[dict] = []

    for item in items:
        product = products_by_id[item["product_id"]]

        if item["product_id"] in made_to_order_plan:
            item_plan = made_to_order_plan[item["product_id"]]
            available = remaining_from_stock[item["product_id"]]
            line_from_stock = min(available, item["quantity"])
            remaining_from_stock[item["product_id"]] -= line_from_stock

            if line_from_stock > 0:
                conn.execute(
                    "UPDATE products SET current_stock = current_stock - ? WHERE id = ?",
                    (line_from_stock, item["product_id"]),
                )
                conn.execute(
                    f"""
                    INSERT INTO stock_movements
                        (item_type, item_id, quantity_change, reason, {reference_column},
                         unit_cost_at_time)
                    VALUES ('PRODUCT', ?, ?, 'SALE', ?, ?)
                    """,
                    (item["product_id"], -line_from_stock, reference_id, product["unit_cost"]),
                )
            written.append(
                {"item": item, "taken": line_from_stock, "unit_cost_at_time": item_plan["unit_cost_at_time"]}
            )
        else:
            conn.execute(
                "UPDATE products SET current_stock = current_stock - ? WHERE id = ?",
                (item["quantity"], item["product_id"]),
            )
            conn.execute(
                f"""
                INSERT INTO stock_movements
                    (item_type, item_id, quantity_change, reason, {reference_column},
                     unit_cost_at_time)
                VALUES ('PRODUCT', ?, ?, 'SALE', ?, ?)
                """,
                (item["product_id"], -item["quantity"], reference_id, product["unit_cost"]),
            )
            written.append(
                {"item": item, "taken": item["quantity"], "unit_cost_at_time": product["unit_cost"]}
            )

    for material_id, needed_qty in material_needed.items():
        conn.execute(
            "UPDATE materials SET current_stock = current_stock - ? WHERE id = ?",
            (needed_qty, material_id),
        )
        conn.execute(
            f"""
            INSERT INTO stock_movements
                (item_type, item_id, quantity_change, reason, {reference_column},
                 unit_cost_at_time)
            VALUES ('MATERIAL', ?, ?, 'PRODUCTION_CONSUMPTION', ?, ?)
            """,
            (material_id, -needed_qty, reference_id, material_costs[material_id]),
        )
    return written
