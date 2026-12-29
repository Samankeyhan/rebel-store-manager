"""Raw materials (STOCK or SERVICE): CRUD, optional category, move category, deactivate/reactivate,
optional minimum stock.

`min_stock` is an optional quantity in the material's own unit (REAL, like `current_stock`);
NULL = no minimum. SERVICE materials hold no stock and never have one. Only `min_stock`
is updatable (`update_material`: omitted = unchanged, None = clear).
Low stock (one rule, `_LOW_STOCK`): an active STOCK material with `current_stock <= 0`,
or with `min_stock` set and `current_stock <= min_stock` (exact `<=` on REAL; 0 is a valid
minimum). Every row carries it as `is_low_stock` (0/1). `get_low_stock_materials()`
without a threshold returns those rows, most urgent first; passing `threshold` is the
legacy flat cut-off (`current_stock <= threshold`, by name) and ignores `min_stock`.
Products have no minimum.
`set_material_cost` («ثبت بها»): a material at unit_cost 0 gets its cost, nothing else changes (rules section 2)."""

import math
import contextlib
import sqlite3

from db.audit import audited
from db.categories import validate_assignable
from db.connection import transaction
from db.costing import check_money
from db.constants import MAX_QUANTITY
from db.errors import ConflictError, ErrorCode, NotFoundError, ValidationError
from db.name_keys import duplicate_guard
from db.names import name_key, stored_form

VALID_TYPES = ("STOCK", "SERVICE")
UPDATABLE_FIELDS = ("min_stock", "name")
COST_PER_CHOICES = (1, 1000)

# The low-stock rule; the is_low_stock column and get_low_stock_materials both use it.
_LOW_STOCK = """
    materials.type = 'STOCK'
    AND materials.is_active = 1
    AND (
        materials.current_stock <= 0
        OR (materials.min_stock IS NOT NULL AND materials.current_stock <= materials.min_stock)
    )
"""

# A material's category is optional (materials had none before migration 005);
# when set, its name and its parent's name come along.
_SELECT = """
    SELECT materials.*,
           CASE WHEN {low} THEN 1 ELSE 0 END AS is_low_stock,
           c.name AS category_name,
           c.parent_id AS parent_category_id,
           pc.name AS parent_category_name
    FROM materials
    LEFT JOIN categories c ON c.id = materials.category_id
    LEFT JOIN categories pc ON pc.id = c.parent_id
""".format(low=_LOW_STOCK)


def _validate_name(name: str) -> str:
    stored = stored_form(name) if isinstance(name, str) else ""
    if not stored:
        raise ValidationError("name is required and cannot be empty", field="name")
    return stored


def _validate_type(material_type: str) -> None:
    if material_type not in VALID_TYPES:
        valid = ", ".join(VALID_TYPES)
        raise ValidationError(
            f"Invalid type '{material_type}'. Must be one of: {valid}", field="type"
        )


def _validate_unit_cost(unit_cost: int) -> None:
    check_money(unit_cost, "unit_cost")
    if unit_cost < 0:
        raise ValidationError(f"unit_cost must be >= 0, got {unit_cost}", field="unit_cost")


def _validate_initial_stock(initial_stock) -> None:
    if initial_stock is None:
        return
    if isinstance(initial_stock, bool) or not isinstance(initial_stock, (int, float)) or not math.isfinite(initial_stock):
        raise ValidationError(
            f"initial_stock must be a number, got {initial_stock!r}", field="initial_stock"
        )
    if not 0 <= initial_stock <= MAX_QUANTITY:
        raise ValidationError(
            f"initial_stock must be between 0 and {MAX_QUANTITY}, got {initial_stock}",
            field="initial_stock",
            code=ErrorCode.QUANTITY_OUT_OF_RANGE,
            details={"min": 0 if initial_stock < 0 else None, "max": None if initial_stock < 0 else MAX_QUANTITY},
        )


def _validate_min_stock(min_stock, material_type: str) -> None:
    if min_stock is None:
        return
    if isinstance(min_stock, bool) or not isinstance(min_stock, (int, float)):
        raise ValidationError(
            f"min_stock must be a number, got {min_stock!r}", field="min_stock"
        )
    if not math.isfinite(min_stock) or min_stock < 0:
        raise ValidationError(
            f"min_stock must be >= 0, got {min_stock}",
            field="min_stock",
            code=ErrorCode.QUANTITY_OUT_OF_RANGE,
            details={"min": 0, "max": None},
        )
    if min_stock > MAX_QUANTITY:
        raise ValidationError(
            f"min_stock must be at most {MAX_QUANTITY}",
            field="min_stock",
            code=ErrorCode.QUANTITY_OUT_OF_RANGE,
            details={"min": None, "max": MAX_QUANTITY},
        )
    if material_type == "SERVICE":
        raise ValidationError(
            "SERVICE materials have no stock and cannot have a min_stock", field="min_stock"
        )


def _validate_cost_per(cost_per, material_type: str) -> None:
    if isinstance(cost_per, bool) or cost_per not in COST_PER_CHOICES:
        raise ValidationError(f"cost_per must be 1 or 1000, got {cost_per!r}", field="cost_per")
    if cost_per != 1 and material_type != "STOCK":
        raise ValidationError("only a STOCK material can have its cost per 1000 units", field="cost_per")


@audited()
def add_material(
    conn: sqlite3.Connection,
    name: str,
    type: str,
    unit_cost: int,
    unit: str = "piece",
    initial_stock: float | None = None,
    category_id: int | None = None,
    min_stock: float | None = None,
    cost_per: int = 1,
) -> int:
    """`unit_cost` is the price of `cost_per` units: 1, or 1000 for a STOCK material counted in ml or grams, whose price
    per unit is no whole Rial (accounting rules section 28). It never changes afterwards."""
    name = _validate_name(name)
    _validate_type(type)
    _validate_initial_stock(initial_stock)
    _validate_unit_cost(unit_cost)
    _validate_min_stock(min_stock, type)
    _validate_cost_per(cost_per, type)
    if category_id is not None:
        validate_assignable(conn, category_id, "MATERIAL")

    if type == "SERVICE":
        if initial_stock is not None:
            raise ValidationError(
                "SERVICE materials cannot have initial_stock", field="initial_stock"
            )
        current_stock = None
    else:
        current_stock = initial_stock if initial_stock is not None else 0

    with duplicate_guard(conn, "materials", name):
        with transaction(conn):
            cursor = conn.execute(
                """
                INSERT INTO materials
                    (name, name_key, type, unit, current_stock, unit_cost, category_id, min_stock, cost_per)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (name, name_key(name), type, unit, current_stock, unit_cost, category_id, min_stock, cost_per),
            )
    return cursor.lastrowid


def list_materials(
    conn: sqlite3.Connection, active_only: bool = True
) -> list[dict]:
    if active_only:
        rows = conn.execute(
            f"{_SELECT} WHERE materials.is_active = 1 ORDER BY materials.name"
        ).fetchall()
    else:
        rows = conn.execute(f"{_SELECT} ORDER BY materials.name").fetchall()
    return [dict(row) for row in rows]


def get_material(conn: sqlite3.Connection, material_id: int) -> dict | None:
    row = conn.execute(f"{_SELECT} WHERE materials.id = ?", (material_id,)).fetchone()
    return dict(row) if row is not None else None


@audited()
def update_material(conn: sqlite3.Connection, material_id: int, **fields) -> None:
    """Partial update of `name` and `min_stock` (None clears the minimum). A rename keeps all history, which is linked
    by id (accounting rules section 16). The updated_at trigger stamps the row."""
    for field_name in fields:
        if field_name not in UPDATABLE_FIELDS:
            raise ValidationError(f"Unknown field '{field_name}'", field=field_name)
    current = get_material(conn, material_id)
    if current is None:
        raise NotFoundError(f"Material with id {material_id} does not exist")
    if not fields:
        return
    if "min_stock" in fields:
        _validate_min_stock(fields["min_stock"], current["type"])
    changes = dict(fields)
    if "name" in changes:
        changes["name"] = _validate_name(changes["name"])
        changes["name_key"] = name_key(changes["name"])

    guard = (
        duplicate_guard(conn, "materials", changes["name"], exclude_id=material_id)
        if "name" in changes
        else contextlib.nullcontext()
    )
    assignments = ", ".join(f"{column} = ?" for column in changes)
    with guard:
        with transaction(conn):
            conn.execute(
                f"UPDATE materials SET {assignments} WHERE id = ?",
                [*changes.values(), material_id],
            )


def validate_set_cost(unit_cost) -> None:
    """The amount of a «ثبت بها»: an integer Rial, at least 1, at most MAX_MONEY (accounting rules section 2)."""
    if isinstance(unit_cost, bool) or not isinstance(unit_cost, int):
        raise ValidationError(f"unit_cost must be a whole number of Rial, got {unit_cost!r}", field="unit_cost")
    check_money(unit_cost, "unit_cost")
    if unit_cost < 1:
        raise ValidationError(f"unit_cost must be at least 1 Rial, got {unit_cost}", field="unit_cost")


def cost_changed(item_type: str, item: dict) -> ConflictError:
    # No name in the message: the screens put their Persian text over a message only when it has no Persian letters.
    return ConflictError(
        "The unit cost is not the one that was shown; nothing was changed",
        code=ErrorCode.COST_CHANGED,
        details={"item_type": item_type, "item_id": item["id"], "item_name": item["name"], "unit_cost": item["unit_cost"],
                 "cost_per": item.get("cost_per", 1)},
    )


@audited()
def correct_material_cost(conn: sqlite3.Connection, material_id: int, unit_cost: int, expected_unit_cost: int) -> None:
    """«اصلاح بها»: replaces a cost the material already has, from now on. No stock movement; purchases, batches, waste
    and sales keep what they hold (accounting rules section 2). `expected_unit_cost` is the cost the owner was shown:
    if it is no longer the current one, COST_CHANGED."""
    validate_set_cost(unit_cost)
    material = get_material(conn, material_id)
    if material is None:
        raise NotFoundError(f"Material with id {material_id} does not exist")
    if material["unit_cost"] != expected_unit_cost:
        raise cost_changed("MATERIAL", material)
    if not material["unit_cost"]:
        raise ValidationError("this material has no cost yet; give it one with «ثبت بها»", field="unit_cost")
    if unit_cost == expected_unit_cost:
        return
    with transaction(conn):
        cursor = conn.execute(
            "UPDATE materials SET unit_cost = ? WHERE id = ? AND unit_cost = ?",
            (unit_cost, material_id, expected_unit_cost),
        )
        if cursor.rowcount == 0:
            raise cost_changed("MATERIAL", get_material(conn, material_id))


@audited()
def set_material_cost(conn: sqlite3.Connection, material_id: int, unit_cost: int) -> None:
    """Gives a material that has no cost yet (unit_cost 0, "not entered") its unit cost. Only that: no stock
    movement, quantity and past rows untouched (accounting rules section 2). Any other cost: COST_ALREADY_SET."""
    validate_set_cost(unit_cost)
    material = get_material(conn, material_id)
    if material is None:
        raise NotFoundError(f"Material with id {material_id} does not exist")
    with transaction(conn):
        cursor = conn.execute(
            "UPDATE materials SET unit_cost = ? WHERE id = ? AND unit_cost = 0", (unit_cost, material_id)
        )
        if cursor.rowcount == 0:
            raise ConflictError(
                f"Material '{material['name']}' already has a unit cost",
                code=ErrorCode.COST_ALREADY_SET,
                details={
                    "item_type": "MATERIAL",
                    "item_id": material_id,
                    "item_name": material["name"],
                    "unit_cost": material["unit_cost"],
                    "cost_per": material["cost_per"],
                },
            )


def get_low_stock_materials(
    conn: sqlite3.Connection, threshold: float | None = None
) -> list[dict]:
    """Without a threshold: every low material (`_LOW_STOCK`), most urgent first —
    current_stock / min_stock ascending (0 when stock <= 0 or there is no or a zero
    minimum), then name, then id. With a threshold: the legacy flat cut-off."""
    if threshold is None:
        rows = conn.execute(
            f"""
            {_SELECT}
            WHERE {_LOW_STOCK}
            ORDER BY
                CASE
                    WHEN materials.current_stock <= 0
                         OR materials.min_stock IS NULL
                         OR materials.min_stock = 0 THEN 0
                    ELSE materials.current_stock / materials.min_stock
                END,
                materials.name,
                materials.id
            """
        ).fetchall()
        return [dict(row) for row in rows]

    rows = conn.execute(
        f"""
        {_SELECT}
        WHERE materials.type = 'STOCK'
          AND materials.is_active = 1
          AND materials.current_stock <= ?
        ORDER BY materials.name
        """,
        (threshold,),
    ).fetchall()
    return [dict(row) for row in rows]


@audited()
def deactivate_material(conn: sqlite3.Connection, material_id: int) -> None:
    with transaction(conn):
        conn.execute("UPDATE materials SET is_active = 0 WHERE id = ?", (material_id,))


@audited()
def reactivate_material(conn: sqlite3.Connection, material_id: int) -> None:
    with transaction(conn):
        conn.execute("UPDATE materials SET is_active = 1 WHERE id = ?", (material_id,))


@audited()
def set_material_category(
    conn: sqlite3.Connection, material_id: int, category_id: int
) -> None:
    if get_material(conn, material_id) is None:
        raise NotFoundError(f"Material with id {material_id} does not exist")
    validate_assignable(conn, category_id, "MATERIAL")
    with transaction(conn):
        conn.execute(
            "UPDATE materials SET category_id = ? WHERE id = ?", (category_id, material_id)
        )
