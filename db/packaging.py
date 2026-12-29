"""Packaging kits: create/list/get, add/update/remove kit items, deactivate/reactivate.
Items must be active STOCK materials, one row per material (a duplicate is a ConflictError). `calculate_kit_cost` = Σ quantity × the material's price per unit (`costing.per_unit`), rounded half-even to the Rial."""

import sqlite3
from fractions import Fraction

from db.audit import audited
from db.connection import transaction
from db.costing import check_quantity, cost_per_sql, exact_quantity, per_unit, round_half_even
from db.errors import ConflictError, ErrorCode, NotFoundError, ValidationError
from db.name_keys import duplicate_guard
from db.names import name_key, stored_form
from db.materials import get_material


def _validate_quantity(quantity: float) -> None:
    check_quantity(quantity, "quantity")


def _get_kit_row(conn: sqlite3.Connection, kit_id: int) -> dict:
    row = conn.execute(
        "SELECT * FROM packaging_kits WHERE id = ?", (kit_id,)
    ).fetchone()
    if row is None:
        raise NotFoundError(
            f"Packaging kit with id {kit_id} does not exist",
            code=ErrorCode.PACKAGING_KIT_NOT_FOUND,
            details={"packaging_kit_id": kit_id},
        )
    return dict(row)


def _validate_kit_material(conn: sqlite3.Connection, material_id: int) -> dict:
    material = get_material(conn, material_id)
    if material is None:
        raise NotFoundError(f"Material with id {material_id} does not exist")
    if not material["is_active"] or material["type"] != "STOCK":
        raise ValidationError(
            f"Material '{material['name']}' must be an active STOCK material to be "
            f"used in a packaging kit",
            field="material_id",
        )
    return material


@audited()
def create_kit(conn: sqlite3.Connection, name: str) -> int:
    stored = stored_form(name) if isinstance(name, str) else ""
    if not stored:
        raise ValidationError("name is required and cannot be empty", field="name")
    with duplicate_guard(conn, "packaging_kits", stored):
        with transaction(conn):
            cursor = conn.execute(
                "INSERT INTO packaging_kits (name, name_key) VALUES (?, ?)",
                (stored, name_key(stored)),
            )
    return cursor.lastrowid


@audited()
def rename_kit(conn: sqlite3.Connection, kit_id: int, name: str) -> None:
    """A new name for a kit; orders that used it are linked by id."""
    _get_kit_row(conn, kit_id)
    stored = stored_form(name) if isinstance(name, str) else ""
    if not stored:
        raise ValidationError("name is required and cannot be empty", field="name")
    with duplicate_guard(conn, "packaging_kits", stored, exclude_id=kit_id):
        with transaction(conn):
            conn.execute(
                "UPDATE packaging_kits SET name = ?, name_key = ? WHERE id = ?", (stored, name_key(stored), kit_id)
            )


def list_kits(conn: sqlite3.Connection, active_only: bool = True) -> list[dict]:
    if active_only:
        rows = conn.execute(
            "SELECT * FROM packaging_kits WHERE is_active = 1 ORDER BY name"
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM packaging_kits ORDER BY name").fetchall()
    return [dict(row) for row in rows]


def _get_kit_items(conn: sqlite3.Connection, kit_id: int) -> list[dict]:
    rows = conn.execute(
        f"""
        SELECT
            packaging_kit_items.id,
            packaging_kit_items.kit_id,
            packaging_kit_items.material_id,
            packaging_kit_items.quantity,
            materials.name AS material_name,
            materials.unit_cost AS material_unit_cost,
            {cost_per_sql(conn)} AS material_cost_per
        FROM packaging_kit_items
        JOIN materials ON materials.id = packaging_kit_items.material_id
        WHERE packaging_kit_items.kit_id = ?
        ORDER BY materials.name
        """,
        (kit_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def calculate_kit_cost(conn: sqlite3.Connection, kit_id: int) -> int:
    _get_kit_row(conn, kit_id)
    items = _get_kit_items(conn, kit_id)
    total = sum(
        (
            exact_quantity(item["quantity"]) * per_unit(item["material_unit_cost"], item["material_cost_per"])
            for item in items
        ),
        Fraction(0),
    )
    return round_half_even(total)


def get_kit(conn: sqlite3.Connection, kit_id: int) -> dict:
    kit = _get_kit_row(conn, kit_id)
    kit["items"] = _get_kit_items(conn, kit_id)
    kit["kit_cost"] = calculate_kit_cost(conn, kit_id)
    return kit


@audited()
def add_kit_item(
    conn: sqlite3.Connection, kit_id: int, material_id: int, quantity: float
) -> int:
    _validate_quantity(quantity)
    kit = _get_kit_row(conn, kit_id)
    material = _validate_kit_material(conn, material_id)

    try:
        with transaction(conn):
            cursor = conn.execute(
                """
                INSERT INTO packaging_kit_items (kit_id, material_id, quantity)
                VALUES (?, ?, ?)
                """,
                (kit_id, material_id, quantity),
            )
    except sqlite3.IntegrityError:
        raise ConflictError(
            f"Material '{material['name']}' is already in kit '{kit['name']}' — "
            f"use update_kit_item to change its quantity instead."
        ) from None
    return cursor.lastrowid


@audited()
def update_kit_item(
    conn: sqlite3.Connection, kit_id: int, material_id: int, quantity: float
) -> None:
    _validate_quantity(quantity)
    with transaction(conn):
        cursor = conn.execute(
            """
            UPDATE packaging_kit_items
            SET quantity = ?
            WHERE kit_id = ? AND material_id = ?
            """,
            (quantity, kit_id, material_id),
        )
        if cursor.rowcount == 0:
            raise NotFoundError(
                f"No kit item found for kit_id {kit_id} and material_id {material_id}. "
                f"Use add_kit_item to create one first."
            )


@audited()
def remove_kit_item(
    conn: sqlite3.Connection, kit_id: int, material_id: int
) -> None:
    with transaction(conn):
        cursor = conn.execute(
            """
            DELETE FROM packaging_kit_items
            WHERE kit_id = ? AND material_id = ?
            """,
            (kit_id, material_id),
        )
        if cursor.rowcount == 0:
            raise NotFoundError(
                f"No kit item found for kit_id {kit_id} and material_id {material_id}."
            )


@audited()
def deactivate_kit(conn: sqlite3.Connection, kit_id: int) -> None:
    with transaction(conn):
        conn.execute(
            "UPDATE packaging_kits SET is_active = 0 WHERE id = ?", (kit_id,)
        )


@audited()
def reactivate_kit(conn: sqlite3.Connection, kit_id: int) -> None:
    with transaction(conn):
        conn.execute(
            "UPDATE packaging_kits SET is_active = 1 WHERE id = ?", (kit_id,)
        )
