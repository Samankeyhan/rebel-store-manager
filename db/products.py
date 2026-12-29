"""Finished goods: add/list/get (with `category_name`, `parent_category_name` joined in, and the display-only `recipe_cost*` fields of `recipes.recipe_costs`; `unit_cost` stays the stored weighted average), update prices, move category, deactivate/reactivate.
`set_product_cost` («ثبت بها»): a product at unit_cost NULL gets its cost, nothing else changes (rules section 2).
Every product has `category_id`. `products.category` is a legacy column (NULL after migration 005); don't read it — it will be dropped."""

import sqlite3

from db.audit import audited
from db.categories import validate_assignable
from db.connection import transaction
from db.costing import check_money
from db.errors import ConflictError, ErrorCode, NotFoundError, ValidationError
from db.name_keys import duplicate_guard
from db.names import name_key, stored_form

# Products carry their category's name (and its parent's, for a subcategory)
# so callers never need a second lookup. products.category is the legacy code
# column from before migration 005; new products store NULL there.
_SELECT = """
    SELECT products.*,
           c.name AS category_name,
           c.parent_id AS parent_category_id,
           pc.name AS parent_category_name
    FROM products
    JOIN categories c ON c.id = products.category_id
    LEFT JOIN categories pc ON pc.id = c.parent_id
"""


def _validate_name(name: str) -> str:
    stored = stored_form(name) if isinstance(name, str) else ""
    if not stored:
        raise ValidationError("name is required and cannot be empty", field="name")
    return stored


def _validate_price(price: int, field_name: str) -> None:
    check_money(price, field_name)
    if price < 0:
        raise ValidationError(f"{field_name} must be >= 0, got {price}", field=field_name)


@audited()
def add_product(
    conn: sqlite3.Connection,
    name: str,
    category_id: int,
    retail_price: int,
    wholesale_price: int,
    made_to_order: bool = False,
) -> int:
    name = _validate_name(name)
    validate_assignable(conn, category_id, "PRODUCT")
    _validate_price(retail_price, "retail_price")
    _validate_price(wholesale_price, "wholesale_price")

    with duplicate_guard(conn, "products", name):
        with transaction(conn):
            cursor = conn.execute(
                """
                INSERT INTO products
                    (name, name_key, category_id, retail_price, wholesale_price, made_to_order)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (name, name_key(name), category_id, retail_price, wholesale_price, int(made_to_order)),
            )
    return cursor.lastrowid


def _with_recipe_costs(conn: sqlite3.Connection, products: list[dict]) -> list[dict]:
    """Adds recipe_cost, recipe_cost_status, recipe_cost_missing (display only, `recipes.recipe_costs`) to each row."""
    from db.recipes import recipe_costs  # db.recipes imports this module

    costs = recipe_costs(conn, [p["id"] for p in products])
    for product in products:
        product.update(costs[product["id"]])
    return products


def list_products(
    conn: sqlite3.Connection, active_only: bool = True
) -> list[dict]:
    if active_only:
        rows = conn.execute(
            f"{_SELECT} WHERE products.is_active = 1 ORDER BY products.name"
        ).fetchall()
    else:
        rows = conn.execute(f"{_SELECT} ORDER BY products.name").fetchall()
    return _with_recipe_costs(conn, [dict(row) for row in rows])


def get_product(conn: sqlite3.Connection, product_id: int) -> dict | None:
    row = conn.execute(f"{_SELECT} WHERE products.id = ?", (product_id,)).fetchone()
    return _with_recipe_costs(conn, [dict(row)])[0] if row is not None else None


@audited()
def update_product_prices(
    conn: sqlite3.Connection,
    product_id: int,
    retail_price: int | None = None,
    wholesale_price: int | None = None,
) -> None:
    if retail_price is None and wholesale_price is None:
        return

    if get_product(conn, product_id) is None:
        raise NotFoundError(f"Product with id {product_id} does not exist")

    updates: list[str] = []
    params: list[int] = []

    if retail_price is not None:
        _validate_price(retail_price, "retail_price")
        updates.append("retail_price = ?")
        params.append(retail_price)

    if wholesale_price is not None:
        _validate_price(wholesale_price, "wholesale_price")
        updates.append("wholesale_price = ?")
        params.append(wholesale_price)

    params.append(product_id)
    with transaction(conn):
        conn.execute(
            f"UPDATE products SET {', '.join(updates)} WHERE id = ?",
            params,
        )


@audited()
def rename_product(conn: sqlite3.Connection, product_id: int, name: str) -> None:
    """A new name. Orders, movements and reports are linked by id, so history follows; an invoice printed again
    shows the new name (accounting rules section 16)."""
    if get_product(conn, product_id) is None:
        raise NotFoundError(f"Product with id {product_id} does not exist")
    stored = _validate_name(name)
    with duplicate_guard(conn, "products", stored, exclude_id=product_id):
        with transaction(conn):
            conn.execute(
                "UPDATE products SET name = ?, name_key = ? WHERE id = ?", (stored, name_key(stored), product_id)
            )


@audited()
def correct_product_cost(conn: sqlite3.Connection, product_id: int, unit_cost: int, expected_unit_cost: int) -> None:
    """«اصلاح بها»: replaces a cost the product already has, from now on. No stock movement; sales keep the cost they
    froze (accounting rules section 2). `expected_unit_cost` is the cost the owner was shown: if it is no longer the
    current one, COST_CHANGED."""
    from db.materials import cost_changed, validate_set_cost

    validate_set_cost(unit_cost)
    product = get_product(conn, product_id)
    if product is None:
        raise NotFoundError(f"Product with id {product_id} does not exist")
    if product["unit_cost"] is None or product["unit_cost"] != expected_unit_cost:
        raise cost_changed("PRODUCT", product)
    if unit_cost == expected_unit_cost:
        return
    with transaction(conn):
        cursor = conn.execute(
            "UPDATE products SET unit_cost = ? WHERE id = ? AND unit_cost = ?",
            (unit_cost, product_id, expected_unit_cost),
        )
        if cursor.rowcount == 0:
            raise cost_changed("PRODUCT", get_product(conn, product_id))


@audited()
def set_product_cost(conn: sqlite3.Connection, product_id: int, unit_cost: int) -> None:
    """Gives a product that has no cost yet (unit_cost NULL) its unit cost. Only that: no stock movement, quantity
    and past rows untouched (accounting rules section 2). Any other cost, 0 included: COST_ALREADY_SET."""
    from db.materials import validate_set_cost

    validate_set_cost(unit_cost)
    product = get_product(conn, product_id)
    if product is None:
        raise NotFoundError(f"Product with id {product_id} does not exist")
    with transaction(conn):
        cursor = conn.execute(
            "UPDATE products SET unit_cost = ? WHERE id = ? AND unit_cost IS NULL", (unit_cost, product_id)
        )
        if cursor.rowcount == 0:
            raise ConflictError(
                f"Product '{product['name']}' already has a unit cost",
                code=ErrorCode.COST_ALREADY_SET,
                details={
                    "item_type": "PRODUCT",
                    "item_id": product_id,
                    "item_name": product["name"],
                    "unit_cost": product["unit_cost"],
                    "cost_per": 1,
                },
            )


@audited()
def deactivate_product(conn: sqlite3.Connection, product_id: int) -> None:
    with transaction(conn):
        conn.execute("UPDATE products SET is_active = 0 WHERE id = ?", (product_id,))


@audited()
def reactivate_product(conn: sqlite3.Connection, product_id: int) -> None:
    with transaction(conn):
        conn.execute("UPDATE products SET is_active = 1 WHERE id = ?", (product_id,))


@audited()
def set_made_to_order(
    conn: sqlite3.Connection, product_id: int, made_to_order: bool
) -> None:
    product = get_product(conn, product_id)
    if product is None:
        raise NotFoundError(f"Product with id {product_id} does not exist")

    if made_to_order:
        has_recipe = conn.execute(
            "SELECT 1 FROM product_recipe WHERE product_id = ? LIMIT 1",
            (product_id,),
        ).fetchone()
        if has_recipe is None:
            raise ValidationError(
                f"Product '{product['name']}' has no recipe — add one before "
                f"marking it made-to-order.",
                field="made_to_order",
                code=ErrorCode.PRODUCT_NO_RECIPE,
                details={"product_id": product["id"], "product_name": product["name"]},
            )

    with transaction(conn):
        conn.execute(
            "UPDATE products SET made_to_order = ? WHERE id = ?",
            (int(made_to_order), product_id),
        )


@audited()
def set_product_category(
    conn: sqlite3.Connection, product_id: int, category_id: int
) -> None:
    if get_product(conn, product_id) is None:
        raise NotFoundError(f"Product with id {product_id} does not exist")
    validate_assignable(conn, category_id, "PRODUCT")
    with transaction(conn):
        conn.execute(
            "UPDATE products SET category_id = ? WHERE id = ?", (category_id, product_id)
        )
