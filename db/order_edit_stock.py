"""Stock side of an order edit (docs/accounting-rules.md section 20, "Edit: lines and kit"), used by `order_edits`.

One `StockPlan` per edit collects, over the order's lines and its packaging kit together:
- give-backs: units / quantities that come back, closing the order's open lots of that reason newest first
  (`order_lots`): finished units (SALE), materials a made-to-order line consumed (PRODUCTION_CONSUMPTION) and kit
  materials (PACKAGING). Each lot comes back as one positive movement of its reason at its frozen cost; an item's stock
  comes back and its cost blends by weighted average over everything it gets back (`order_lots.cost_after_return`, as a
  void does);
- takes: one negative movement per item and reason, at the item's unit cost AFTER this edit's own give-backs blended
  it (a product's SALE take at the cost the line is priced with), the stock covering it (INSUFFICIENT_STOCK, counting
  what the same edit gives back first).
An item a stocktake counted after the order's sale point (`order_lots.counted_after`) already shows what is really on
the shelf, so its stock does not move: the movement is written (the order's lots stay right) together with an
ADJUSTMENT of the opposite quantity, `reference_order_id` = the order and the note «ویرایش سفارش INV — شمرده‌شده در
شمارش <day>»; net stock 0, its unit cost unchanged, no shortage. An ADJUSTMENT never reaches the P&L (section 8).
Give-backs must all be registered before the first cost is asked for or a take is priced."""

import sqlite3
from datetime import date
from fractions import Fraction

from db import jalali
from db.costing import exact_quantity, per_unit, round_half_even
from db.errors import InsufficientStockError
from db.order_lots import cost_after_return, counted_after, open_lots
from db.packaging import get_kit

EDIT_NOTE_PREFIX = "ویرایش سفارش"
_PERSIAN_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
# Quantities compare to 1e-9 (section 17): a lot left with less than this is closed whole.
_EPS = Fraction(1, 1_000_000_000)


def _jalali_text(day_iso: str) -> str:
    jy, jm, jd = jalali.to_jalali(date.fromisoformat(day_iso))
    return f"{jy}/{jm:02d}/{jd:02d}".translate(_PERSIAN_DIGITS)


def edit_note(invoice: str) -> str:
    return f"{EDIT_NOTE_PREFIX} {invoice}"


def counted_note(invoice: str, stocktake_date: str) -> str:
    return f"{edit_note(invoice)} — شمرده‌شده در شمارش {_jalali_text(stocktake_date)}"


def _num(value: Fraction) -> float:
    return float(value)


class LotsShort(Exception):
    """A give-back is larger than the order's open lots of that item and reason."""


class StockPlan:
    """What one edit does to stock (module docstring). Read-only until `apply`."""

    def __init__(self, conn: sqlite3.Connection, order: sqlite3.Row):
        self.conn = conn
        self.order = order
        # Working copies of the open lots, per (item_type, item_id, reason), oldest first.
        self._open = {
            key: [{"id": lot["id"], "quantity": lot["quantity"], "raw": lot["raw"], "cost": lot["cost"]} for lot in bucket]
            for key, bucket in open_lots(conn, order["id"]).items()
        }
        self._closed: dict[tuple, list[dict]] = {}
        self._takes: dict[tuple, list] = {}  # key -> [quantity, explicit cost or None]
        self._info: dict[tuple, dict] = {}
        self._frozen = False

    # ------------------------------------------------------------- the items

    def _item(self, item_type: str, item_id: int) -> dict:
        key = (item_type, item_id)
        if key not in self._info:
            table = "products" if item_type == "PRODUCT" else "materials"
            columns = "name, current_stock, unit_cost" + (", unit, cost_per" if item_type == "MATERIAL" else "")
            row = self.conn.execute(f"SELECT {columns} FROM {table} WHERE id = ?", (item_id,)).fetchone()
            counted = counted_after(self.conn, self.order["id"], {key}).get(key)
            self._info[key] = {
                "name": row["name"], "stock": row["current_stock"], "cost": row["unit_cost"],
                "unit": row["unit"] if item_type == "MATERIAL" else None,
                "cost_per": row["cost_per"] if item_type == "MATERIAL" else 1, "counted": counted, "cost_after": None,
            }
        return self._info[key]

    def open_quantity(self, item_type: str, item_id: int, reason: str) -> Fraction:
        """What the order still holds out of this item for this reason (before this edit's give-backs)."""
        return sum((lot["quantity"] for lot in self._open.get((item_type, item_id, reason), [])), Fraction(0))

    # ------------------------------------------------------------- give-backs

    def give_back(self, item_type: str, item_id: int, reason: str, quantity: Fraction | None) -> list[dict]:
        """Close `quantity` (None: everything open) of the order's open lots, newest first; returns the closings
        [{id, quantity, raw (the stored REAL when the lot closes whole), cost}]. LotsShort when there is less open."""
        if self._frozen:
            raise RuntimeError("give-backs must be registered before costs are asked for")
        key = (item_type, item_id, reason)
        bucket = self._open.get(key, [])
        total = sum((lot["quantity"] for lot in bucket), Fraction(0))
        need = total if quantity is None else Fraction(quantity)
        if need > total + _EPS:
            raise LotsShort(f"{key}: need {need}, open {total}")
        closings = []
        while need > 0 and bucket:
            lot = bucket[-1]
            take = min(lot["quantity"], need)
            if lot["quantity"] - take < _EPS:
                take = lot["quantity"]  # no dust is left open
            whole = take == lot["quantity"]
            closings.append({"id": lot["id"], "quantity": take, "raw": lot["raw"] if whole else None, "cost": lot["cost"]})
            lot["quantity"] -= take
            lot["raw"] = None
            need -= take
            if lot["quantity"] == 0:
                bucket.pop()
        self._closed.setdefault(key, []).extend(closings)
        self._item(item_type, item_id)
        return closings

    def _closed_total(self, item_type: str, item_id: int) -> Fraction:
        return sum(
            (c["quantity"] for (t, i, _), closings in self._closed.items() if (t, i) == (item_type, item_id) for c in closings),
            Fraction(0),
        )

    def cost_now(self, item_type: str, item_id: int) -> int | None:
        """The item's unit cost once this edit's give-backs have blended it (a counted item keeps its cost)."""
        self._frozen = True
        info = self._item(item_type, item_id)
        if info["cost_after"] is None:
            info["cost_after"] = ("set", self._cost_after(item_type, item_id, info))
        return info["cost_after"][1]

    def _cost_after(self, item_type: str, item_id: int, info: dict) -> int | None:
        lots = [
            (c["quantity"], c["cost"])
            for (t, i, _), closings in self._closed.items() if (t, i) == (item_type, item_id)
            for c in closings
        ]
        if info["counted"] or not lots:
            return info["cost"]
        return cost_after_return(info["stock"], info["cost"], lots, item_type == "MATERIAL")

    def available(self, item_type: str, item_id: int) -> Fraction:
        """Stock the item has for takes: its stock plus what this edit gives back."""
        info = self._item(item_type, item_id)
        return exact_quantity(info["stock"] or 0) + self._closed_total(item_type, item_id)

    # ------------------------------------------------------------- takes

    def take(self, item_type: str, item_id: int, reason: str, quantity: Fraction, cost: int | None = None) -> None:
        """Take `quantity` out. `cost` is the frozen cost of the movement; None = the item's cost after the give-backs."""
        entry = self._takes.setdefault((item_type, item_id, reason), [Fraction(0), cost])
        entry[0] += Fraction(quantity)
        self._item(item_type, item_id)

    # ------------------------------------------------------------- the result

    def finish(self) -> dict:
        """{closed, takes: {key: (quantity, cost)}, counted, cost_after, rows, shortage}: the shortage is the first
        InsufficientStockError (None: the stock covers every take), `rows` the preview's stock lines."""
        self._frozen = True
        items = sorted(set(self._info), key=lambda k: (k[0] != "PRODUCT", k[1]))
        takes: dict[tuple, tuple[Fraction, int | None]] = {}
        for key, (quantity, cost) in self._takes.items():
            takes[key] = (quantity, cost if cost is not None else self.cost_now(key[0], key[1]))
        rows, shortage, counted, cost_after = [], None, {}, {}
        for item_type, item_id in items:
            info = self._item(item_type, item_id)
            after = self.cost_now(item_type, item_id)
            cost_after[(item_type, item_id)] = after
            if info["counted"]:
                counted[(item_type, item_id)] = info["counted"]
            out_by_reason = {r: q for (t, i, r), (q, _) in takes.items() if (t, i) == (item_type, item_id)}
            back_by_reason = {
                r: sum((c["quantity"] for c in closings), Fraction(0))
                for (t, i, r), closings in self._closed.items() if (t, i) == (item_type, item_id)
            }
            out, back = sum(out_by_reason.values(), Fraction(0)), sum(back_by_reason.values(), Fraction(0))
            if not info["counted"] and out > 0 and shortage is None:
                available = exact_quantity(info["stock"] or 0) + back
                if available < out:
                    label = "Product" if item_type == "PRODUCT" else "Material"
                    shortage = InsufficientStockError(
                        f"{label} '{info['name']}': insufficient stock — need {_num(out)}, available {_num(available)}",
                        item_name=info["name"], needed=_num(out), available=_num(available),
                    )
            rows.append({
                "item_type": item_type,
                "item_id": item_id,
                "name": info["name"],
                "unit": info["unit"],
                "out": _num(out),
                "returned": _num(back),
                "unit_cost_before": info["cost"],
                "unit_cost_after": after,
                "cost_per": info["cost_per"],
                "counted_on": info["counted"]["stocktake_date"] if info["counted"] else None,
                "reasons": {
                    reason: {"out": _num(out_by_reason.get(reason, Fraction(0))), "returned": _num(back_by_reason.get(reason, Fraction(0)))}
                    for reason in sorted(set(out_by_reason) | set(back_by_reason))
                },
            })
        return {
            "cost_per": {i: self._item(t, i)["cost_per"] for t, i in items if t == "MATERIAL"},
            "closed": self._closed, "takes": takes, "counted": counted, "cost_after": cost_after,
            "rows": rows, "shortage": shortage, "empty": not self._closed and not self._takes,
        }


# ----------------------------------------------------------------- the kit


def register_kit_change(conn: sqlite3.Connection, plan: StockPlan, new_kit_id: int | None) -> None:
    """Give back the order's open PACKAGING lots (register before anything asks for a cost)."""
    for (item_type, item_id, reason) in list(plan._open):
        if reason == "PACKAGING" and item_type == "MATERIAL" and plan.open_quantity(item_type, item_id, reason) > 0:
            plan.give_back(item_type, item_id, reason, None)


def register_kit_takes(conn: sqlite3.Connection, plan: StockPlan, new_kit_id: int | None) -> None:
    """Take the new kit, one PACKAGING take per material."""
    if new_kit_id is None:
        return
    for kit_item in get_kit(conn, new_kit_id)["items"]:
        plan.take("MATERIAL", kit_item["material_id"], "PACKAGING", exact_quantity(kit_item["quantity"]))


def packaging_cost(result: dict) -> int:
    """The kit's cost at the moment it is taken: Σ quantity × the cost each material is taken at, rounded once."""
    return round_half_even(sum(
        (q * per_unit(c, result["cost_per"][i]) for (t, i, reason), (q, c) in result["takes"].items() if t == "MATERIAL" and reason == "PACKAGING"),
        Fraction(0),
    ))


# ----------------------------------------------------------------- the write


def _insert(conn, item_type: str, item_id: int, quantity, reason: str, order_id: int, note: str, cost: int | None) -> None:
    conn.execute(
        """
        INSERT INTO stock_movements
            (item_type, item_id, quantity_change, reason, reference_order_id, notes, unit_cost_at_time)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (item_type, item_id, quantity, reason, order_id, note, cost),
    )


def _quantity(item_type: str, value: Fraction):
    """A stored quantity: whole for a product, a REAL for a material."""
    return int(value) if item_type == "PRODUCT" else _num(value)


def _stock_change(conn, item_type: str, item_id: int, delta: Fraction) -> None:
    table = "products" if item_type == "PRODUCT" else "materials"
    conn.execute(f"UPDATE {table} SET current_stock = current_stock + ? WHERE id = ?", (_quantity(item_type, delta), item_id))


def apply_stock(conn: sqlite3.Connection, order: sqlite3.Row, result: dict) -> None:
    """Write `StockPlan.finish()`'s movements (inside the caller's transaction): give-backs first, then takes."""
    invoice = order["invoice_number"] or f"#{order['id']}"
    note = edit_note(invoice)
    by_item: dict[tuple, list[tuple[str, dict]]] = {}
    for (item_type, item_id, reason), closings in result["closed"].items():
        by_item.setdefault((item_type, item_id), []).extend((reason, c) for c in closings)
    for (item_type, item_id), closings in sorted(by_item.items(), key=lambda kv: (kv[0][0] != "PRODUCT", kv[0][1])):
        total = Fraction(0)
        for reason, lot in closings:
            quantity = lot["raw"] if lot["raw"] is not None else _quantity(item_type, lot["quantity"])
            if item_type == "PRODUCT":
                quantity = int(quantity)
            _insert(conn, item_type, item_id, quantity, reason, order["id"], note, lot["cost"])
            total += lot["quantity"]
        counted = result["counted"].get((item_type, item_id))
        if counted:
            _insert(conn, item_type, item_id, -_quantity(item_type, total), "ADJUSTMENT", order["id"],
                    counted_note(invoice, counted["stocktake_date"]), None)
            continue
        _stock_change(conn, item_type, item_id, total)
        table = "products" if item_type == "PRODUCT" else "materials"
        new_cost = result["cost_after"][(item_type, item_id)]
        current = conn.execute(f"SELECT unit_cost FROM {table} WHERE id = ?", (item_id,)).fetchone()["unit_cost"]
        if new_cost != current:
            conn.execute(f"UPDATE {table} SET unit_cost = ? WHERE id = ?", (new_cost, item_id))
    for (item_type, item_id, reason), (quantity, cost) in sorted(
        result["takes"].items(), key=lambda kv: (kv[0][0] != "PRODUCT", kv[0][1], kv[0][2])
    ):
        _insert(conn, item_type, item_id, -_quantity(item_type, quantity), reason, order["id"], note, cost)
        counted = result["counted"].get((item_type, item_id))
        if counted:
            _insert(conn, item_type, item_id, _quantity(item_type, quantity), "ADJUSTMENT", order["id"],
                    counted_note(invoice, counted["stocktake_date"]), None)
        else:
            _stock_change(conn, item_type, item_id, -quantity)
