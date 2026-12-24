"""Open stock lots of an order (docs/accounting-rules.md section 20, "Lots"): what an order still holds out of stock, read
from its own movements. Read-only; `order_voids`, `returns` and `order_edits` build on it.

- Buckets: per item and reason, for SALE, PACKAGING and PRODUCTION_CONSUMPTION (`LOT_REASONS`). Replayed in id order, a
  negative movement opens a lot (its quantity and frozen `unit_cost_at_time`, NULL on orders committed before section
  20); a positive movement of the same reason (an edit's give-back) closes lots, newest first (LIFO). The lots left open
  are what a void or a cancel returns. For an order never edited the open lots are exactly its movements.
- Sale point: the id of the order's first movement (of an order put back to waiting: the first one after that). A stocktake recorded after it on an item ("counted after the sale",
  `counted_after`) already took that item's stock as the sale left it, so stock must not move for it again: a void or a
  cancel is refused (STOCKTAKE_AFTER_SALE) and an edit changes only the order's books (an order movement plus an
  ADJUSTMENT pair with net stock 0, `order_edits`). For an order never edited this is the same as checking after its last
  movement: all of an order's commit movements are written in one transaction.
- `summarize_returns` / `returned_items` list per item what the open lots put back (products, and materials with the reason): the void, the cancel and the previews that announce them read them, so what is announced is what is written.
- `cost_after_return` is the weighted average of returned lots (section 2), shared by the void and the edit."""

import sqlite3
from fractions import Fraction

from db.costing import blend_unit_cost_exact, exact_quantity
from db.stocktake import stocktake_after
from db.timeutil import local_day

LOT_REASONS = ("SALE", "PACKAGING", "PRODUCTION_CONSUMPTION")
# The note of the give-backs of an order put back to waiting for materials (section 25): what it took before them no
# longer counts for its sale point.
WAITING_NOTE_PREFIX = "بازگشت به انتظار متریال"


def _movements(conn: sqlite3.Connection, order_id: int) -> list[sqlite3.Row]:
    placeholders = ", ".join("?" for _ in LOT_REASONS)
    return conn.execute(
        f"""
        SELECT id, item_type, item_id, quantity_change, reason, unit_cost_at_time
        FROM stock_movements
        WHERE reference_order_id = ? AND reason IN ({placeholders})
        ORDER BY id
        """,
        (order_id, *LOT_REASONS),
    ).fetchall()


def replay(rows) -> tuple[dict[tuple, list[dict]], dict[tuple, Fraction]]:
    """(open lots per (item_type, item_id, reason), quantity closed beyond what was open per bucket). Each lot: id (the
    movement that opened it), quantity (open, exact), raw (the stored REAL when the lot is still whole, else None) and
    cost (its frozen unit cost or None). Rows must be in id order."""
    lots: dict[tuple, list[dict]] = {}
    excess: dict[tuple, Fraction] = {}
    for row in rows:
        key = (row["item_type"], row["item_id"], row["reason"])
        quantity = exact_quantity(row["quantity_change"])
        bucket = lots.setdefault(key, [])
        if quantity < 0:
            bucket.append({"id": row["id"], "quantity": -quantity, "raw": -row["quantity_change"], "cost": row["unit_cost_at_time"]})
            continue
        left = quantity
        while left > 0 and bucket:
            lot = bucket[-1]
            take = min(lot["quantity"], left)
            lot["quantity"] -= take
            lot["raw"] = None
            left -= take
            if lot["quantity"] == 0:
                bucket.pop()
        if left > 0:
            excess[key] = excess.get(key, Fraction(0)) + left
    return {key: bucket for key, bucket in lots.items() if bucket}, excess


def open_lots(conn: sqlite3.Connection, order_id: int) -> dict[tuple, list[dict]]:
    """The order's open lots per (item_type, item_id, reason), oldest first."""
    return replay(_movements(conn, order_id))[0]


def open_movements(conn: sqlite3.Connection, order_id: int) -> list[dict]:
    """The open lots as movement-like rows (id, item_type, item_id, quantity_change < 0, reason, unit_cost_at_time), in
    id order: what a void or a cancel gives back. A whole lot keeps its stored quantity exactly."""
    rows = []
    for (item_type, item_id, reason), bucket in open_lots(conn, order_id).items():
        for lot in bucket:
            quantity = lot["raw"] if lot["raw"] is not None else float(lot["quantity"])
            if item_type == "PRODUCT" and lot["raw"] is None:
                quantity = int(lot["quantity"])
            rows.append({
                "id": lot["id"], "item_type": item_type, "item_id": item_id, "quantity_change": -quantity,
                "reason": reason, "unit_cost_at_time": lot["cost"],
            })
    return sorted(rows, key=lambda r: r["id"])


def summarize_returns(conn: sqlite3.Connection, rows) -> tuple[list[dict], list[dict]]:
    """(products, materials) that open-lot movements `rows` (`open_movements`) put back, one entry per item: a product
    {item_id, name, quantity}; a material {item_id, name, unit, quantity, reasons: {reason: quantity}}. A void, a cancel
    and the screens that announce them read this one summary of the same rows, so what is announced is what is written."""
    reasons: dict[tuple, dict[str, Fraction]] = {}
    for row in rows:
        bucket = reasons.setdefault((row["item_type"], row["item_id"]), {})
        bucket[row["reason"]] = bucket.get(row["reason"], Fraction(0)) - exact_quantity(row["quantity_change"])
    products, materials = [], []
    for (item_type, item_id), by_reason in reasons.items():
        total = sum(by_reason.values(), Fraction(0))
        if item_type == "PRODUCT":
            item = conn.execute("SELECT name FROM products WHERE id = ?", (item_id,)).fetchone()
            products.append({"item_id": item_id, "name": item["name"], "quantity": int(total)})
        else:
            item = conn.execute("SELECT name, unit FROM materials WHERE id = ?", (item_id,)).fetchone()
            materials.append({
                "item_id": item_id, "name": item["name"], "unit": item["unit"], "quantity": float(total),
                "reasons": {reason: float(quantity) for reason, quantity in by_reason.items()},
            })
    return products, materials


def returned_items(conn: sqlite3.Connection, order_id: int) -> tuple[list[dict], list[dict]]:
    """What a void or a cancel of the order puts back, from its open lots: `summarize_returns(open_movements)`."""
    return summarize_returns(conn, open_movements(conn, order_id))


def sale_point(conn: sqlite3.Connection, order_id: int) -> int | None:
    """The id of the order's first movement since it last handed everything back to wait (None: it moved nothing)."""
    placeholders = ", ".join("?" for _ in LOT_REASONS)
    row = conn.execute(
        f"""
        SELECT MIN(id) FROM stock_movements WHERE reference_order_id = ? AND reason IN ({placeholders})
        AND id > COALESCE((SELECT MAX(id) FROM stock_movements WHERE reference_order_id = ? AND notes LIKE ?), 0)
        """,
        (order_id, *LOT_REASONS, order_id, f"{WAITING_NOTE_PREFIX}%"),
    ).fetchone()
    return row[0]


def counted_after(conn: sqlite3.Connection, order_id: int, items: set[tuple[str, int]]) -> dict[tuple, dict]:
    """{(item_type, item_id): {stocktake_movement_id, stocktake_date (local day)}} for each of `items` a stocktake counted
    after the order's sale point. A count that found no difference writes nothing and so cannot be seen here."""
    point = sale_point(conn, order_id)
    found: dict[tuple, dict] = {}
    if point is None:
        return found
    for item in items:
        row = stocktake_after(conn, point, {item})
        if row is not None:
            found[item] = {"stocktake_movement_id": row["id"], "stocktake_date": local_day(row["movement_date"], conn).isoformat()}
    return found


def cost_after_return(
    current_stock, cost_before: int | None, lots: list[tuple[Fraction, int | None]], is_material: bool
) -> int | None:
    """The item's unit cost after `lots` [(quantity, frozen cost or None)] come back into stock: their frozen costs by
    weighted average (section 2; materials treat 0 as "not entered"); a lot with no frozen cost comes back at today's
    cost. No known cost at all leaves the cost as it is."""
    known = [(q, c) for q, c in lots if c is not None]
    unknown = sum((q for q, c in lots if c is None), Fraction(0))
    if not known:
        return cost_before
    qty = sum((q for q, _ in known), Fraction(0))
    value = sum((q * c for q, c in known), Fraction(0))
    cost_known = cost_before is not None and not (is_material and cost_before == 0)
    if unknown and cost_known:
        qty += unknown
        value += unknown * cost_before
    return blend_unit_cost_exact(current_stock, cost_before, qty, value, zero_is_unknown=is_material)
