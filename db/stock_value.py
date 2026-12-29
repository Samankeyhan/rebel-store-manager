"""Stock at cost on a day (docs/accounting-rules.md section 26). Read-only.
Quantities are exact to the day: the quantity now minus every stock movement after the day (`stock_movements`, the same
ledger check d1 replays). The price is the unit cost **now**: the money position freezes the result when a bank balance is
first saved (`db/bank_balances.py`), so an old month does not shift when costs change later.
Included: every product with stock and a unit cost, and every STOCK material (raw materials, packaging) with stock, active or
not. Not included: a product with stock but no unit cost yet (counted in `without_cost_count`), SERVICE materials (they have
no stock) and goods a consignee holds (shown apart, section 24)."""

import sqlite3
from collections import defaultdict
from datetime import date
from fractions import Fraction

from db.costing import cost_per_sql, exact_quantity, per_unit, round_half_even
from db.timeutil import to_utc_range, validate_calendar_date


_STEP = Fraction(1, 1_000_000_000)


def _clean(quantity: Fraction) -> Fraction:
    """A quantity rounded to 1e-9 (REAL stock carries binary noise), never below 0."""
    return max(Fraction(0), round(quantity / _STEP) * _STEP)


def _movements_after(conn: sqlite3.Connection, day: str) -> dict[tuple[str, int], Fraction]:
    _, end_utc = to_utc_range(None, day, conn)
    later: dict[tuple[str, int], Fraction] = defaultdict(Fraction)
    for row in conn.execute("SELECT item_type, item_id, quantity_change FROM stock_movements WHERE movement_date >= ?", (end_utc,)):
        later[(row["item_type"], row["item_id"])] += exact_quantity(row["quantity_change"])
    return later


def stock_value_as_of(conn: sqlite3.Connection, day: str | date) -> dict:
    """{day, materials: {item_count, value}, products: {item_count, value, without_cost_count}, total} at the end of the
    local day, in integer Rial: per item round_half_even(quantity × the price of one unit), then summed."""
    day = validate_calendar_date(day.isoformat() if isinstance(day, date) else day)
    later = _movements_after(conn, day)

    materials = {"item_count": 0, "value": 0}
    for row in conn.execute(
        f"SELECT id, current_stock, unit_cost, {cost_per_sql(conn)} AS cost_per FROM materials WHERE type = 'STOCK' ORDER BY id"
    ):
        quantity = _clean(exact_quantity(row["current_stock"]) - later.get(("MATERIAL", row["id"]), 0))
        if quantity > 0:
            materials["item_count"] += 1
            materials["value"] += round_half_even(quantity * per_unit(row["unit_cost"], row["cost_per"]))

    products = {"item_count": 0, "value": 0, "without_cost_count": 0}
    for row in conn.execute("SELECT id, current_stock, unit_cost FROM products ORDER BY id"):
        quantity = _clean(Fraction(row["current_stock"]) - later.get(("PRODUCT", row["id"]), 0))
        if quantity <= 0:
            continue
        if row["unit_cost"] is None:
            products["without_cost_count"] += 1
            continue
        products["item_count"] += 1
        products["value"] += round_half_even(quantity * row["unit_cost"])

    return {"day": day, "materials": materials, "products": products, "total": materials["value"] + products["value"]}
