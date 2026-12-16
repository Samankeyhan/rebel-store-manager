"""Converting an order that was really a consignment into a hand-over (docs/accounting-rules.md section 24, "Converting an
order"). Used ONLY by `python -m tools.convert_to_consignment`; no API route or screen calls it.

The owner once recorded a consignment as an ordinary order (INV-000144: OTHER channel, PENDING, full retail price). Voiding
it would put its stock back (and be refused: its day is closed, and stocktakes counted its items since).
The goods are in fact still out, so the conversion changes the BOOKS and leaves the SHELF alone:
- a new hand-over (number CON-…, `from_order_id` = the order) dated with the order, for the consignee given, one line per
  product: the retail price is the order line's list unit price, the price is the default for the discount (the consignee's
  default or the one asked for), the cost is the line's frozen cost, `made_quantity` = line quantity − the finished units
  its SALE movements took;
- the order's SALE and PRODUCTION_CONSUMPTION movements are re-pointed to the hand-over (`reference_order_id` NULL,
  `reference_consignment_id` set): not one stock level, unit cost or movement quantity changes;
- the order becomes VOIDED with a reason naming the hand-over, so its revenue and COGS leave every report.
All in ONE audit operation (`convert_order_to_consignment`, one op_id). The closed-day rule (section 11) is NOT applied: the
order's day is closed and its profit leaves a closed period, which is the point; `plan_conversion` reports it
(`closed_day`) and the tool prints it. Nothing else of the closed period changes (the closing's snapshot stays).
Refused (nothing written): no such order; already converted; a consignment sale; not PENDING; in a settlement or paid; no
items; a movement other than SALE of a product / PRODUCTION_CONSUMPTION of a material, or a positive one (an edited order);
SALE units above the line quantity; a finished line whose SALE movement cost differs from the line's cost (or has none); a
product twice with a different price or cost; a consignee that is missing or not active."""

import sqlite3
from collections import defaultdict
from datetime import date
from fractions import Fraction

from db import jalali

from db.audit import audited
from db.connection import next_counter, transaction
from db.consignees import check_bps, require_consignee
from db.consignments import default_unit_price
from db.costing import check_money, exact_quantity
from db.errors import ConflictError, ErrorCode
from db.orders import CONSIGNMENT_CHANNEL, get_order
from db.period_lock import closing_for_day, latest_closing
from db.timeutil import local_day, now_utc

CONVERTIBLE_STATUS = "PENDING"
_PERSIAN_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def closed_period_warning(closing: dict) -> str:
    """The warning the screens show for a day inside a closed period (section 11), for the tool to print."""
    def day(iso: str) -> str:
        jy, jm, jd = jalali.to_jalali(date.fromisoformat(iso))
        return f"{jy}/{jm:02d}/{jd:02d}".translate(_PERSIAN_DIGITS)

    return (f"این روز در دورهٔ بسته‌شدهٔ {day(closing['period_start'])} تا {day(closing['period_end'])} است؛ "
            "ثبت آن سود آن دوره را تغییر می‌دهد")
NOTE_PREFIX = "تبدیل‌شده از سفارش"
REASON_PREFIX = "تبدیل به تحویل امانی"


def _refuse(message: str, reason: str, **details) -> ConflictError:
    return ConflictError(message, details={"reason": reason, **details})


def plan_conversion(conn: sqlite3.Connection, invoice_number: str, consignee_id: int, discount_bps: int | None = None) -> dict:
    """Read-only: what converting the order would create, or the first rule that refuses it (module docstring). The result:
    order and consignee facts, the hand-over lines, the totals, the movements to re-point, `closed_day` (the closing
    that closes the order's day, or None) and `closing` (the closing whose period contains that day, or None)."""
    order = conn.execute("SELECT * FROM orders WHERE invoice_number = ?", (invoice_number,)).fetchone()
    if order is None:
        raise _refuse(f"There is no order {invoice_number}.", "order_not_found", invoice_number=invoice_number)
    done = conn.execute(
        "SELECT consignment_number FROM consignments WHERE from_order_id = ?", (order["id"],)).fetchone()
    if done is not None:
        raise _refuse(f"{invoice_number} was already converted to hand-over {done['consignment_number']}.", "already_converted",
                      invoice_number=invoice_number, consignment_number=done["consignment_number"])
    if order["channel"] == CONSIGNMENT_CHANNEL:
        raise _refuse(f"{invoice_number} is already a consignment sale.", "already_consignment", invoice_number=invoice_number)
    if order["status"] == "VOIDED":
        raise _refuse(f"{invoice_number} is voided.", "voided", invoice_number=invoice_number)
    if order["status"] != CONVERTIBLE_STATUS:
        raise _refuse(f"{invoice_number} is {order['status']}; only a PENDING order can be converted.", "not_pending",
                      invoice_number=invoice_number, status=order["status"])
    if order["settlement_id"] is not None or order["paid_date"] is not None:
        raise _refuse(f"{invoice_number} is paid or in a settlement; it cannot be converted.", "paid", invoice_number=invoice_number)

    consignee = require_consignee(conn, consignee_id)
    if not consignee["is_active"]:
        raise ConflictError(
            f"Consignee '{consignee['name']}' is not active",
            code=ErrorCode.CONSIGNEE_INACTIVE,
            details={"consignee_id": consignee["id"], "consignee_name": consignee["name"]},
        )
    bps = consignee["default_discount_bps"] if discount_bps is None else check_bps(discount_bps, "discount_bps")

    items = conn.execute(
        "SELECT oi.*, p.name AS product_name FROM order_items AS oi JOIN products AS p ON p.id = oi.product_id "
        "WHERE oi.order_id = ? ORDER BY oi.id", (order["id"],)).fetchall()
    if not items:
        raise _refuse(f"{invoice_number} has no items.", "no_items", invoice_number=invoice_number)
    movements = conn.execute(
        "SELECT id, item_type, item_id, quantity_change, reason, unit_cost_at_time FROM stock_movements "
        "WHERE reference_order_id = ? ORDER BY id", (order["id"],)).fetchall()

    problems: list[str] = []
    sale_units: dict[int, Fraction] = defaultdict(Fraction)
    sale_costs: dict[int, set] = defaultdict(set)
    materials_taken = 0
    for m in movements:
        quantity = exact_quantity(m["quantity_change"])
        if quantity < 0 and m["reason"] == "SALE" and m["item_type"] == "PRODUCT":
            sale_units[m["item_id"]] += -quantity
            sale_costs[m["item_id"]].add(m["unit_cost_at_time"])
        elif quantity < 0 and m["reason"] == "PRODUCTION_CONSUMPTION" and m["item_type"] == "MATERIAL":
            materials_taken += 1
        else:
            problems.append(f"movement {m['id']} ({m['reason']} {m['item_type'].lower()} {m['item_id']}, {m['quantity_change']}) "
                            f"is not a plain sale take; an edited or returned order cannot be converted")

    groups: dict[int, dict] = {}
    for item in items:
        if item["list_price"] % item["quantity"] != 0:
            problems.append(f"{item['product_name']}: the line price is not a whole price per unit")
            continue
        key = (item["list_price"] // item["quantity"], item["unit_cost_at_time"])
        group = groups.setdefault(item["product_id"], {"name": item["product_name"], "quantity": 0, "keys": set()})
        group["quantity"] += item["quantity"]
        group["keys"].add(key)
    unknown = set(sale_units) - set(groups)
    if unknown:
        problems.append(f"SALE movements of product(s) {sorted(unknown)} that the order has no line for")

    lines = []
    for product_id, group in groups.items():
        if len(group["keys"]) != 1:
            problems.append(f"{group['name']} is on the order twice with a different price or cost")
            continue
        (list_unit, cost), = group["keys"]
        taken = sale_units.get(product_id, Fraction(0))
        if taken.denominator != 1 or taken > group["quantity"]:
            problems.append(f"{group['name']}: {float(taken)} finished units were taken for a line of {group['quantity']}")
            continue
        made = group["quantity"] - int(taken)
        if made == 0 and sale_costs.get(product_id, set()) not in (set(), {cost}):
            problems.append(f"{group['name']}: the stock movement's frozen cost differs from the line's cost ({cost})")
            continue
        price = default_unit_price(list_unit, bps)
        check_money(group["quantity"] * price, "total_price")
        lines.append({
            "product_id": product_id, "product_name": group["name"], "quantity": group["quantity"],
            "list_unit_price": list_unit, "unit_price": price, "unit_cost": cost, "made_quantity": made,
        })
    if materials_taken and not any(line["made_quantity"] for line in lines):
        problems.append("materials were taken for made units, but no line has made units")
    if problems:
        raise _refuse(f"{invoice_number} cannot be converted: " + "; ".join(problems), "unsupported",
                      invoice_number=invoice_number, problems=problems)

    day = local_day(order["order_date"], conn)
    latest = latest_closing(conn)
    closed = None
    if latest is not None and day.isoformat() <= latest["period_end"]:
        closed = {"closing_id": latest["id"], "period_end": latest["period_end"], "day": day.isoformat()}
    detail = get_order(conn, order["id"])
    return {
        "order_id": order["id"], "invoice_number": invoice_number, "order_date": order["order_date"], "order_day": day.isoformat(),
        "customer_total": detail["customer_total"], "profit": detail["profit"],
        "consignee_id": consignee["id"], "consignee_name": consignee["name"], "discount_bps": bps,
        "lines": lines,
        "units": sum(line["quantity"] for line in lines),
        "total_price": sum(line["quantity"] * line["unit_price"] for line in lines),
        "total_cost": sum(line["quantity"] * line["unit_cost"] for line in lines),
        "movement_ids": [m["id"] for m in movements],
        "closed_day": closed,
        "closing": closing_for_day(conn, day),
    }


def stock_figures(conn: sqlite3.Connection) -> dict:
    """Every product's and material's current_stock and unit_cost, to prove a conversion changed none."""
    return {
        table: {r["id"]: (r["current_stock"], r["unit_cost"]) for r in conn.execute(f"SELECT id, current_stock, unit_cost FROM {table}")}
        for table in ("products", "materials")
    }


@audited()
def convert_order_to_consignment(conn: sqlite3.Connection, invoice_number: str, consignee_id: int, discount_bps: int | None = None) -> dict:
    """Do the conversion (module docstring) in one transaction and one audit operation. The closed-day rule is deliberately not
    applied. Returns {consignment_id, consignment_number, order_id, lines, movements_repointed}."""
    with transaction(conn):
        plan = plan_conversion(conn, invoice_number, consignee_id, discount_bps)
        conn.execute("INSERT OR IGNORE INTO counters (name, value) VALUES ('CON', 0)")
        number = f"CON-{next_counter(conn, 'CON'):06d}"
        consignment_id = conn.execute(
            """
            INSERT INTO consignments (consignment_number, consignee_id, handover_date, discount_bps, notes, from_order_id)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (number, consignee_id, plan["order_date"], plan["discount_bps"], f"{NOTE_PREFIX} {invoice_number}", plan["order_id"]),
        ).lastrowid
        for line in plan["lines"]:
            conn.execute(
                """
                INSERT INTO consignment_lines
                    (consignment_id, product_id, quantity, list_unit_price, unit_price, unit_cost, made_quantity)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (consignment_id, line["product_id"], line["quantity"], line["list_unit_price"], line["unit_price"],
                 line["unit_cost"], line["made_quantity"]),
            )
        for movement_id in plan["movement_ids"]:
            conn.execute(
                "UPDATE stock_movements SET reference_order_id = NULL, reference_consignment_id = ? WHERE id = ?",
                (consignment_id, movement_id),
            )
        conn.execute(
            "UPDATE orders SET status = 'VOIDED', void_reason = ?, voided_at = ? WHERE id = ?",
            (f"{REASON_PREFIX} {number}", now_utc(), plan["order_id"]),
        )
    return {
        "consignment_id": consignment_id, "consignment_number": number, "order_id": plan["order_id"],
        "lines": len(plan["lines"]), "movements_repointed": len(plan["movement_ids"]),
    }
