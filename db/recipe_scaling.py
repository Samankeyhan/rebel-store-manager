"""Multiply the amount of ONE material in every recipe that uses it by ONE factor (docs/accounting-rules.md section 28), for when
the amounts were guessed and a real one is known. Used ONLY by `python -m tools.scale_recipe`; no API route or screen calls it.
Only `product_recipe.quantity_needed` is written, in one transaction and one audit operation: production batches, sales, stock and
movements stay as recorded, and the material's cost does not change. Packaging kits are not recipes and are left alone.
The same factor on the same material a second time is refused (it would be applied twice) unless the caller says `again`."""

import json
import sqlite3
from decimal import Decimal, InvalidOperation
from fractions import Fraction

from db.audit import audited
from db.connection import transaction
from db.costing import check_quantity, exact_quantity
from db.errors import ConflictError, NotFoundError, ValidationError
from db.materials import get_material

OPERATION = "scale_recipe"
MIN_FACTOR, MAX_FACTOR = Decimal("0.1"), Decimal("10")
# amounts are kept to this many decimals, as migration 023 left them: takes away binary noise, never a real digit
DECIMALS = 9


def parse_factor(value) -> Decimal:
    """The factor as an exact decimal. ValidationError unless it is a number from 0.1 to 10 other than 1."""
    try:
        factor = Decimal(str(value).strip())
    except InvalidOperation:
        raise ValidationError(f"The factor must be a number such as 0.5, got '{value}'", field="factor") from None
    if not factor.is_finite() or not MIN_FACTOR <= factor <= MAX_FACTOR:
        raise ValidationError(f"The factor must be from {MIN_FACTOR} to {MAX_FACTOR}, got {value}", field="factor")
    if factor == 1:
        raise ValidationError("A factor of 1 changes nothing", field="factor")
    return factor


def _scaled(quantity: float, factor: Decimal) -> float:
    return float(round(exact_quantity(quantity) * Fraction(factor), DECIMALS))


def _done_before(conn: sqlite3.Connection, material_id: int, factor: Decimal) -> str | None:
    """When this material was scaled by this factor before (UTC), read from the audit log, or None."""
    for row in conn.execute(
        "SELECT a.ts, a.before_json, a.after_json FROM audit_log AS a JOIN product_recipe AS r ON r.id = CAST(a.entity_id AS INTEGER) "
        "WHERE a.operation = ? AND a.entity_type = 'product_recipe' AND a.action = 'UPDATE' AND r.material_id = ? ORDER BY a.id",
        (OPERATION, material_id),
    ):
        before, after = json.loads(row["before_json"]), json.loads(row["after_json"])
        if _scaled(before["quantity_needed"], factor) == after["quantity_needed"]:
            return row["ts"]
    return None


def plan_scale(conn: sqlite3.Connection, material_id: int, factor, again: bool = False) -> dict:
    """What `scale_recipe` would write (read-only): {material, factor, lines: [{recipe_id, product_id, product_name, is_active,
    cost_basis, before, after}], kits: [names of the kits that use the material and stay as they are]}."""
    factor = parse_factor(factor)
    material = get_material(conn, material_id)
    if material is None:
        raise NotFoundError(f"Material with id {material_id} does not exist")
    done = _done_before(conn, material_id, factor)
    if done is not None and not again:
        raise ConflictError(f"'{material['name']}' was already multiplied by {factor} in the recipes (on {done} UTC); a second time "
                            "would apply it twice")
    lines = []
    for row in conn.execute(
        "SELECT r.id AS recipe_id, r.product_id, p.name AS product_name, p.is_active, r.cost_basis, r.quantity_needed AS before "
        "FROM product_recipe AS r JOIN products AS p ON p.id = r.product_id WHERE r.material_id = ? ORDER BY p.name, r.id",
        (material_id,),
    ):
        line = dict(row)
        line["after"] = _scaled(line["before"], factor)
        check_quantity(line["after"], "quantity_needed", prefix=f"{line['product_name']}: ")
        lines.append(line)
    if not lines:
        raise ConflictError(f"No recipe uses '{material['name']}'")
    kits = [r["name"] for r in conn.execute(
        "SELECT k.name FROM packaging_kit_items AS i JOIN packaging_kits AS k ON k.id = i.kit_id WHERE i.material_id = ? ORDER BY k.name",
        (material_id,),
    )]
    return {"material": material, "factor": factor, "lines": lines, "kits": kits}


@audited(OPERATION)
def scale_recipe(conn: sqlite3.Connection, material_id: int, factor, again: bool = False) -> dict:
    """Write `plan_scale` in one transaction. Returns the plan it wrote."""
    with transaction(conn):
        plan = plan_scale(conn, material_id, factor, again)
        for line in plan["lines"]:
            conn.execute("UPDATE product_recipe SET quantity_needed = ? WHERE id = ?", (line["after"], line["recipe_id"]))
    return plan


def rows_but_the_amounts(conn: sqlite3.Connection, material_id: int) -> dict[str, list[tuple]]:
    """Every row of every table, the audit log aside, without the amounts `scale_recipe` writes: what must stay exactly as it was."""
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
    rows = {}
    for table in sorted(set(tables) - {"audit_log", "audit_context", "product_recipe"}):
        rows[table] = [tuple(r) for r in conn.execute(f'SELECT * FROM "{table}" ORDER BY rowid')]
    rows["product_recipe"] = [
        tuple(r) for r in conn.execute(
            "SELECT id, product_id, material_id, cost_basis, CASE WHEN material_id = ? THEN NULL ELSE quantity_needed END "
            "FROM product_recipe ORDER BY id", (material_id,))
    ]
    return rows
