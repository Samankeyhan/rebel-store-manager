"""Stock side of an order edit (docs/accounting-rules.md section 20, "Edit: packaging kit"), used by `order_edits`.

A kit change gives back the order's open PACKAGING lots (`order_lots`) and takes the new kit at today's material costs:
- give-back: one positive PACKAGING movement per lot, at the lot's frozen cost; the stock comes back and the material's
  cost blends by weighted average (`order_lots.cost_after_return`, as a void does);
- take: one negative PACKAGING movement per kit material at its unit cost now; the stock must cover it
  (INSUFFICIENT_STOCK), counting what the same edit gives back first.
A material a stocktake counted after the order's sale point (`order_lots.counted_after`) already shows what is really on
the shelf, so its stock does not move: the PACKAGING movement is written (the order's lots stay right) together with an
ADJUSTMENT of the opposite quantity, `reference_order_id` = the order and the note «ویرایش سفارش INV — شمرده‌شده در
شمارش <day>»; net stock 0, its unit cost unchanged. An ADJUSTMENT never reaches the P&L (section 8), so the packaging
cost change is the only P&L effect. `packaging_cost` becomes the new kit's cost at the moment it is taken
(Σ quantity × the cost each material is taken at, after this edit's own give-back; rounded once), 0 for no kit."""

import sqlite3
from datetime import date
from fractions import Fraction

from db import jalali
from db.costing import exact_quantity, round_half_even
from db.errors import InsufficientStockError
from db.materials import get_material
from db.order_lots import cost_after_return, counted_after, open_lots
from db.packaging import get_kit

EDIT_NOTE_PREFIX = "ویرایش سفارش"
_PERSIAN_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def _jalali_text(day_iso: str) -> str:
    jy, jm, jd = jalali.to_jalali(date.fromisoformat(day_iso))
    return f"{jy}/{jm:02d}/{jd:02d}".translate(_PERSIAN_DIGITS)


def edit_note(invoice: str) -> str:
    return f"{EDIT_NOTE_PREFIX} {invoice}"


def counted_note(invoice: str, stocktake_date: str) -> str:
    return f"{edit_note(invoice)} — شمرده‌شده در شمارش {_jalali_text(stocktake_date)}"


def _num(value: Fraction) -> float:
    return float(value)


def plan_kit_change(conn: sqlite3.Connection, order: sqlite3.Row, new_kit_id: int | None) -> dict:
    """What changing the order's kit to `new_kit_id` (None: no kit) does to stock, without writing:
    {returns: {material_id: [lot]}, takes: {material_id: (quantity, unit cost)}, counted: {material_id: {...}},
    rows (the preview's stock lines), cost_after: {material_id: unit cost}, packaging_cost, shortage (an
    InsufficientStockError or None)}."""
    returns: dict[int, list[dict]] = {}
    for (item_type, item_id, reason), bucket in open_lots(conn, order["id"]).items():
        if reason == "PACKAGING" and item_type == "MATERIAL":
            returns[item_id] = [dict(lot) for lot in bucket]
    takes: dict[int, tuple[Fraction, int]] = {}
    packaging_cost = 0
    if new_kit_id is not None:
        for kit_item in get_kit(conn, new_kit_id)["items"]:
            quantity, cost = takes.get(kit_item["material_id"], (Fraction(0), kit_item["material_unit_cost"]))
            takes[kit_item["material_id"]] = (quantity + exact_quantity(kit_item["quantity"]), cost)

    materials = sorted(set(returns) | set(takes))
    counted_items = counted_after(conn, order["id"], {("MATERIAL", m) for m in materials})
    counted = {item_id: info for (_, item_id), info in counted_items.items()}

    rows, cost_after, shortage = [], {}, None
    for material_id in materials:
        material = get_material(conn, material_id)
        back = sum((lot["quantity"] for lot in returns.get(material_id, [])), Fraction(0))
        out = takes.get(material_id, (Fraction(0), None))[0]
        cost = material["unit_cost"]
        if material_id not in counted and material_id in returns:
            cost = cost_after_return(
                material["current_stock"], material["unit_cost"],
                [(lot["quantity"], lot["cost"]) for lot in returns[material_id]], True,
            )
        cost_after[material_id] = cost
        if material_id not in counted and out > 0 and shortage is None:
            available = exact_quantity(material["current_stock"]) + back
            if available < out:
                shortage = InsufficientStockError(
                    f"Material '{material['name']}': insufficient stock — need {_num(out)}, available {_num(available)}",
                    item_name=material["name"], needed=_num(out), available=_num(available),
                )
        if material_id in takes:
            # Taken at the material's cost at the moment of taking: after this edit's own give-back blended it.
            takes[material_id] = (out, cost)
        rows.append({
            "item_type": "MATERIAL",
            "item_id": material_id,
            "name": material["name"],
            "unit": material["unit"],
            "out": _num(out),
            "returned": _num(back),
            "unit_cost_before": material["unit_cost"],
            "unit_cost_after": cost,
            "counted_on": counted[material_id]["stocktake_date"] if material_id in counted else None,
        })
    if new_kit_id is not None:
        # The kit's cost at the moment it is taken: Σ quantity × the cost each material is taken at, rounded once.
        packaging_cost = round_half_even(sum((q * c for q, c in takes.values()), Fraction(0)))
    return {
        "returns": returns, "takes": takes, "counted": counted, "rows": rows, "cost_after": cost_after,
        "packaging_cost": packaging_cost, "shortage": shortage,
    }


def _insert(conn, item_id: int, quantity: float, reason: str, order_id: int, note: str, cost: int | None) -> None:
    conn.execute(
        """
        INSERT INTO stock_movements
            (item_type, item_id, quantity_change, reason, reference_order_id, notes, unit_cost_at_time)
        VALUES ('MATERIAL', ?, ?, ?, ?, ?, ?)
        """,
        (item_id, quantity, reason, order_id, note, cost),
    )


def apply_kit_change(conn: sqlite3.Connection, order: sqlite3.Row, plan: dict) -> None:
    """Write `plan_kit_change`'s movements (inside the caller's transaction): give-backs first, then takes."""
    invoice = order["invoice_number"] or f"#{order['id']}"
    note = edit_note(invoice)
    for material_id, lots in plan["returns"].items():
        counted = plan["counted"].get(material_id)
        total = Fraction(0)
        for lot in lots:
            quantity = lot["raw"] if lot["raw"] is not None else _num(lot["quantity"])
            _insert(conn, material_id, quantity, "PACKAGING", order["id"], note, lot["cost"])
            total += lot["quantity"]
        if counted:
            _insert(conn, material_id, -_num(total), "ADJUSTMENT", order["id"],
                    counted_note(invoice, counted["stocktake_date"]), None)
            continue
        conn.execute("UPDATE materials SET current_stock = current_stock + ? WHERE id = ?", (_num(total), material_id))
        new_cost = plan["cost_after"][material_id]
        if new_cost != get_material(conn, material_id)["unit_cost"]:
            conn.execute("UPDATE materials SET unit_cost = ? WHERE id = ?", (new_cost, material_id))
    for material_id, (quantity, cost) in plan["takes"].items():
        _insert(conn, material_id, -_num(quantity), "PACKAGING", order["id"], note, cost)
        counted = plan["counted"].get(material_id)
        if counted:
            _insert(conn, material_id, _num(quantity), "ADJUSTMENT", order["id"],
                    counted_note(invoice, counted["stocktake_date"]), None)
        else:
            conn.execute("UPDATE materials SET current_stock = current_stock - ? WHERE id = ?", (_num(quantity), material_id))
