"""The integrity checks. Each takes (conn, schema_number) with a read-only connection and returns a CheckResult.
Every formula is a db/ function (costing, orders, settlements, payment_methods, jalali, distributions, name_keys,
supplier_payments); nothing is
re-implemented here: a check only compares what is stored with what db/ computes, or sums stored rows.
Money is exact integer Rial. Quantities are REAL: they are read as the decimal they were entered as (`exact_quantity`) and
compared with an explicit tolerance (`stock_tolerance`)."""

import json
import re
import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from fractions import Fraction
from typing import Callable

from db import cash_profit, jalali
from db.consignments import get_consignment_summary
from db.costing import cost_per_sql, exact_quantity, per_unit, per_unit_cost, recipe_batch_total, round_half_even
from db.distributions import compute_share_amounts, get_distributable_by_month, get_profit_distribution
from db import loans as loans_db
from db.discount_reasons import reason_names
from db.discount_report import get_discount_report
from db.money_position import get_money_position
from db.name_keys import find_name_collisions
from db.order_discount import allocate, amount_of, line_net, line_revenue
from db.order_lots import LOT_REASONS, replay
from db.partner_balances import get_partner_balances
from db.partner_shares import load_share_sets, set_in_force
from db.order_voids import VOID_NOTE_PREFIX
from db.orders import REVENUE_ELIGIBLE_STATUSES, get_order, list_orders
from db.payment_methods import compute_expected_settlement_date, compute_fee, get_payment_method
from db.purchases import list_purchases
from db.reports import get_profit_and_loss, get_purchases_summary
from db.sazito_snapshot import dump, fingerprint
from db.settlements import get_settlement
from db.stock_value import stock_value_as_of
from db.supplier_payments import get_payables, payables_as_of, payables_outstanding
from db.timeutil import local_day, today_local
from tools.integrity_check.report import CheckResult, Row

PAID_STATUSES = ("PAID", "COMPLETED")
EXAMPLE_LIMIT = 10


def stock_tolerance(stored, movements_abs) -> Fraction:
    """max(1e-6, 1e-9 x the larger of |stock| and the sum of |movements|). SQLite adds REAL stock in binary floating point
    (about 1e-16 relative per addition), so 1e-9 relative is millions of times above the drift of any real history, and
    1e-6 absolute is far below the smallest meaningful step (0.001 of a unit)."""
    scale = max(abs(Fraction(stored)), abs(Fraction(movements_abs)))
    return max(Fraction(1, 10**6), scale / 10**9)


def _exact(value) -> Fraction:
    return exact_quantity(value)


def _money_row(table, row_id, field, stored, expected, note="") -> Row:
    return Row(table, row_id, field, stored, expected, stored - expected, note)


# ------------------------------------------------------------------ a. database health


def check_database_health(conn: sqlite3.Connection, schema: int) -> CheckResult:
    result = CheckResult("a", "Database health")
    messages = [row[0] for row in conn.execute("PRAGMA integrity_check")]
    if messages != ["ok"]:
        for message in messages[:50]:
            result.fails.append(Row("database", "-", "integrity_check", message, "ok"))
    violations = list(conn.execute("PRAGMA foreign_key_check"))
    for row in violations:
        result.fails.append(
            Row(row["table"], row["rowid"], f"foreign key -> {row['parent']}", "no such row", "an existing row")
        )
    result.summary = f"integrity_check {'ok' if messages == ['ok'] else 'FAILED'}; {len(violations)} foreign-key violations"
    return result


# ------------------------------------------------------------------ b. settlements


def check_settlements(conn: sqlite3.Connection, schema: int) -> CheckResult:
    result = CheckResult("b", "Settlements")
    ids = [row[0] for row in conn.execute("SELECT id FROM settlements ORDER BY id")]
    for settlement_id in ids:
        settlement = get_settlement(conn, settlement_id)
        orders = settlement["orders"]
        expected = sum(order["expected_amount"] for order in orders)
        if settlement["expected_amount"] != expected:
            result.fails.append(
                _money_row("settlements", settlement_id, "expected_amount", settlement["expected_amount"], expected,
                           f"sum of its {len(orders)} orders' customer_total - transaction_fee")
            )
        if not orders:
            result.fails.append(Row("settlements", settlement_id, "order_count", 0, ">= 1"))
        if settlement["amount_received"] < 0:
            result.fails.append(Row("settlements", settlement_id, "amount_received", settlement["amount_received"], ">= 0"))
        for order in conn.execute(
            "SELECT id, payment_method_id, paid_date, paid_jalali_year, paid_jalali_month FROM orders "
            "WHERE settlement_id = ? ORDER BY id",
            (settlement_id,),
        ):
            if order["payment_method_id"] != settlement["payment_method_id"]:
                result.fails.append(Row("orders", order["id"], "payment_method_id", order["payment_method_id"],
                                        settlement["payment_method_id"], note=f"in settlement {settlement_id}"))
            if order["paid_date"] is None or order["paid_date"] > settlement["settled_date"]:
                result.fails.append(Row("orders", order["id"], "paid_date", order["paid_date"],
                                        f"<= {settlement['settled_date']}", note=f"in settlement {settlement_id}"))
            if settlement["settlement_rule"] == "DAY_OF_NEXT_MONTH":
                stored = (order["paid_jalali_year"], order["paid_jalali_month"])
                wanted = (settlement["jalali_year"], settlement["jalali_month"])
                if stored != wanted:
                    result.fails.append(Row("orders", order["id"], "paid_jalali_year/month", list(stored), list(wanted),
                                            note=f"in monthly settlement {settlement_id}"))
    result.summary = f"{len(ids)} settlements checked"
    return result


# ------------------------------------------------------------------ c. orders


def check_orders(conn: sqlite3.Connection, schema: int) -> CheckResult:
    result = CheckResult("c", "Orders")
    methods: dict[int, dict] = {}

    def method_of(method_id):
        if method_id not in methods:
            methods[method_id] = get_payment_method(conn, method_id)
        return methods[method_id]

    legacy_unpaid_date: list[int] = []
    orders = list_orders(conn, include_voided=True)
    for order in orders:
        order_id = order["id"]
        detail = get_order(conn, order_id)
        if detail["customer_total"] != order["customer_total"]:
            result.fails.append(_money_row("orders", order_id, "customer_total", detail["customer_total"],
                                           order["customer_total"], "get_order vs list_orders"))
        customer_total = order["customer_total"]

        for item in detail["items"]:
            if item["quantity"] <= 0 or item["list_price"] % item["quantity"] != 0:
                result.fails.append(Row("order_items", item["id"], "list_price", item["list_price"],
                                        f"a multiple of quantity {item['quantity']}", note=f"order {order_id}"))
            if not 0 <= item["discount_amount"] <= item["list_price"]:
                result.fails.append(Row("order_items", item["id"], "discount_amount", item["discount_amount"],
                                        f"0 .. {item['list_price']}", note=f"order {order_id}"))

        fee = order["transaction_fee"]
        if fee < 0:
            result.fails.append(Row("orders", order_id, "transaction_fee", fee, ">= 0"))
        elif fee > customer_total:
            result.warns.append(Row("orders", order_id, "transaction_fee", fee, f"<= customer_total {customer_total}",
                                    fee - customer_total, "fee larger than the order total"))

        method = method_of(order["payment_method_id"]) if order["payment_method_id"] is not None else None
        if method is not None and fee >= 0:
            rule_fee = compute_fee(customer_total, method)
            if fee != rule_fee:
                result.warns.append(Row("orders", order_id, "transaction_fee", fee, rule_fee, fee - rule_fee,
                                        f"differs from method {method['id']}'s current rule: a hand-entered fee or a "
                                        f"rule edited later"))

        if order["status"] in PAID_STATUSES:
            if order["paid_date"] is None:
                if method is None:
                    legacy_unpaid_date.append(order_id)  # created before migration 008 added paid_date; never backfilled
                else:
                    result.fails.append(Row("orders", order_id, "paid_date", None, "a date", note=f"status {order['status']}, method {method['id']}"))
                continue
            try:
                paid_day = date.fromisoformat(order["paid_date"])
            except ValueError:
                result.fails.append(Row("orders", order_id, "paid_date", order["paid_date"], "YYYY-MM-DD"))
                continue
            year, month, _ = jalali.to_jalali(paid_day)
            if (order["paid_jalali_year"], order["paid_jalali_month"]) != (year, month):
                result.fails.append(Row("orders", order_id, "paid_jalali_year/month",
                                        [order["paid_jalali_year"], order["paid_jalali_month"]], [year, month],
                                        note=f"paid_date {order['paid_date']}"))
            if method is not None and order["settlement_id"] is None:
                wanted = compute_expected_settlement_date(paid_day, method).isoformat()
                if order["expected_settlement_date"] != wanted:
                    result.fails.append(Row("orders", order_id, "expected_settlement_date",
                                            order["expected_settlement_date"], wanted,
                                            note=f"pending order, method {method['id']}'s rule"))
    if legacy_unpaid_date:
        result.infos.append(
            f"orders ids={sorted(legacy_unpaid_date)}: PAID/COMPLETED with no payment method and no paid_date (legacy, created "
            f"before migration 008); a new id in this list after go-live must be reported"
        )
    result.summary = f"{len(orders)} orders checked"
    return result


# ------------------------------------------------------------------ d. stock


@dataclass
class _Item:
    kind: str  # PRODUCT | MATERIAL
    id: int
    table: str
    stock: object


def _stock_items(conn) -> list[_Item]:
    items = [_Item("PRODUCT", r["id"], "products", r["current_stock"])
             for r in conn.execute("SELECT id, current_stock FROM products ORDER BY id")]
    items += [_Item("MATERIAL", r["id"], "materials", r["current_stock"])
              for r in conn.execute("SELECT id, current_stock FROM materials WHERE type = 'STOCK' ORDER BY id")]
    return items


def _audit_opening(conn, table: str, item_id: int, schema: int):
    """The stock an item was created with, from its audit INSERT row (schema >= 012), else None. A material created before
    migration 023 (no cost_per in the row) was logged in its old unit: 1 of it is `cost_per` of today's (section 28)."""
    if schema < 12:
        return None
    row = conn.execute(
        "SELECT after_json FROM audit_log WHERE entity_type = ? AND entity_id = ? AND action = 'INSERT' "
        "ORDER BY id LIMIT 1",
        (table, str(item_id)),
    ).fetchone()
    if row is None or row["after_json"] is None:
        return None
    logged = json.loads(row["after_json"])
    opening = logged.get("current_stock")
    if opening is None or table != "materials" or "cost_per" in logged:
        return opening
    cost_per = conn.execute(f"SELECT {cost_per_sql(conn)} FROM materials WHERE id = ?", (item_id,)).fetchone()[0]
    return opening if cost_per == 1 else float(_exact(opening) * cost_per)


def check_stock_replay(conn: sqlite3.Connection, schema: int) -> CheckResult:
    result = CheckResult("d1", "Stock vs movement history")
    movements = defaultdict(list)
    for row in conn.execute("SELECT id, item_type, item_id, quantity_change FROM stock_movements ORDER BY id"):
        movements[(row["item_type"], row["item_id"])].append((row["id"], _exact(row["quantity_change"])))
    items = _stock_items(conn)
    for item in items:
        history = movements.get((item.kind, item.id), [])
        total = sum((q for _, q in history), Fraction(0))
        total_abs = sum((abs(q) for _, q in history), Fraction(0))
        stock = _exact(item.stock)
        opening = stock - total
        tolerance = Fraction(0) if item.kind == "PRODUCT" else stock_tolerance(stock, total_abs)
        audit_opening = _audit_opening(conn, item.table, item.id, schema) if item.kind == "MATERIAL" else None

        if item.kind == "PRODUCT":
            # A product can only get stock through a movement, so its history must add up to its stock exactly.
            if abs(opening) > tolerance:
                result.fails.append(Row(item.table, item.id, "current_stock", item.stock, total, stock - total,
                                        "sum of stock_movements; a product starts at 0"))
                continue
        elif audit_opening is not None:
            if abs(opening - _exact(audit_opening)) > tolerance:
                result.fails.append(Row(item.table, item.id, "current_stock", item.stock,
                                        _exact(audit_opening) + total, stock - (_exact(audit_opening) + total),
                                        f"created with {audit_opening} (audit log) plus its movements"))
                continue
        else:
            if opening < -tolerance:
                result.fails.append(Row(item.table, item.id, "implied_opening_balance", opening, ">= 0",
                                        note="current_stock minus the sum of stock_movements is negative"))
                continue
            if abs(opening) > tolerance:
                result.infos.append(
                    f"{item.table} id={item.id}: implied opening balance {float(opening):.12g} "
                    f"(stock {float(stock):.12g} - movements {float(total):.12g}); created with stock, not in the ledger"
                )

        running = opening
        for movement_id, quantity in history:
            running += quantity
            if running < -tolerance:
                result.fails.append(Row("stock_movements", movement_id, "running_balance", running, ">= 0",
                                        note=f"{item.table} id {item.id} went below zero in its history"))
                break
    result.summary = f"{len(items)} products and stock materials checked"
    return result


def check_stock_documents(conn: sqlite3.Connection, schema: int) -> CheckResult:
    result = CheckResult("d2", "Stock movements vs purchases and production batches")

    def compare(table, key, field, stored, expected, kind, note):
        tolerance = Fraction(0) if kind == "PRODUCT" else stock_tolerance(expected, abs(stored))
        if abs(stored - expected) > tolerance:
            result.fails.append(Row(table, key, field, stored, expected, stored - expected, note))

    count = 0
    # a SERVICE line has no stock and writes no movement (section 22): it is left out of the sums and has no link.
    # A cancelled invoice's stock lines (section 23) have their +qty and -qty PURCHASE movements, which net to 0: only
    # the lines of ACTIVE invoices are bought.
    active = (
        "JOIN purchase_invoices AS pi ON pi.id = p.purchase_invoice_id AND pi.status = 'ACTIVE'" if schema >= 16 else ""
    )
    for kind, table, name, stock_only in (
        ("MATERIAL", "material_purchases", "material_id", "JOIN materials AS m ON m.id = p.material_id AND m.type = 'STOCK'"),
        ("PRODUCT", "product_purchases", "product_id", ""),
    ):
        bought = defaultdict(Fraction)
        for row in conn.execute(f"SELECT p.{name} AS item, p.quantity_bought FROM {table} AS p {stock_only} {active}"):
            bought[row["item"]] += _exact(row["quantity_bought"])
        moved = defaultdict(Fraction)
        for row in conn.execute("SELECT item_id, quantity_change FROM stock_movements WHERE item_type = ? AND reason = 'PURCHASE'", (kind,)):
            moved[row["item_id"]] += _exact(row["quantity_change"])
        for item in sorted(set(bought) | set(moved)):
            count += 1
            compare("stock_movements", item, "sum PURCHASE quantity", moved[item], bought[item], kind,
                    f"{kind.lower()} id {item}: movements vs {table}.quantity_bought")
    if schema >= 16:
        for row in conn.execute(
            "SELECT p.id, p.stock_movement_id, p.cancel_movement_id FROM material_purchases AS p "
            "JOIN materials AS m ON m.id = p.material_id WHERE m.type = 'SERVICE' ORDER BY p.id"
        ):
            count += 1
            if row["stock_movement_id"] is not None or row["cancel_movement_id"] is not None:
                result.fails.append(Row("material_purchases", row["id"], "stock_movement_id",
                                        row["stock_movement_id"], None, note="a SERVICE line writes no movement"))

    output = defaultdict(Fraction)
    for row in conn.execute(
        "SELECT reference_production_batch_id AS batch, quantity_change FROM stock_movements "
        "WHERE reason = 'PRODUCTION_OUTPUT' AND reference_production_batch_id IS NOT NULL"
    ):
        output[row["batch"]] += _exact(row["quantity_change"])
    consumed = defaultdict(Fraction)
    for row in conn.execute(
        "SELECT reference_production_batch_id AS batch, item_id, quantity_change FROM stock_movements "
        "WHERE reason = 'PRODUCTION_CONSUMPTION' AND item_type = 'MATERIAL' AND reference_production_batch_id IS NOT NULL"
    ):
        consumed[(row["batch"], row["item_id"])] -= _exact(row["quantity_change"])
    batches = conn.execute("SELECT id, quantity_produced FROM production_batches ORDER BY id").fetchall()
    for batch in batches:
        count += 1
        compare("production_batches", batch["id"], "quantity_produced vs PRODUCTION_OUTPUT movements",
                output[batch["id"]], _exact(batch["quantity_produced"]), "PRODUCT", "")
        for used in conn.execute(
            "SELECT pbm.material_id, pbm.quantity_used FROM production_batch_materials pbm "
            "JOIN materials m ON m.id = pbm.material_id WHERE pbm.production_batch_id = ? AND m.type = 'STOCK'",
            (batch["id"],),
        ):
            count += 1
            compare("production_batches", batch["id"], f"material {used['material_id']} consumed",
                    consumed[(batch["id"], used["material_id"])], _exact(used["quantity_used"]), "MATERIAL",
                    "PRODUCTION_CONSUMPTION movements vs production_batch_materials.quantity_used")
    result.summary = f"{count} comparisons"
    return result


def check_service_waste(conn: sqlite3.Connection, schema: int) -> CheckResult:
    result = CheckResult("d4", "Service waste")
    services = conn.execute("SELECT id, current_stock FROM materials WHERE type = 'SERVICE' ORDER BY id").fetchall()
    for service in services:
        if service["current_stock"] not in (None, 0):
            result.fails.append(Row("materials", service["id"], "current_stock", service["current_stock"], "NULL or 0",
                                    note="a SERVICE holds no stock"))
    count = 0
    for row in conn.execute(
        "SELECT sm.id, sm.reason, sm.quantity_change, sm.unit_cost_at_time FROM stock_movements sm "
        "JOIN materials m ON m.id = sm.item_id WHERE sm.item_type = 'MATERIAL' AND m.type = 'SERVICE' ORDER BY sm.id"
    ):
        count += 1
        if row["reason"] != "WASTE":
            result.fails.append(Row("stock_movements", row["id"], "reason", row["reason"], "WASTE",
                                    note="WASTE is the only movement a SERVICE can have"))
        elif row["quantity_change"] >= 0:
            result.fails.append(Row("stock_movements", row["id"], "quantity_change", row["quantity_change"], "< 0"))
        elif row["unit_cost_at_time"] is None or row["unit_cost_at_time"] < 1:
            result.fails.append(Row("stock_movements", row["id"], "unit_cost_at_time", row["unit_cost_at_time"], ">= 1",
                                    note="a service waste is valued at its price per unit"))
    result.summary = f"{len(services)} services and {count} service movements checked"
    return result


def check_stock_orders(conn: sqlite3.Connection, schema: int) -> CheckResult:
    result = CheckResult("d3", "Stock movements per order (SALE / RETURN / PACKAGING)")
    result.skipped = ("not checked: what each order should move is the order-commit logic (made-to-order split, kits, "
                      "cancellations) and db/ has no read-only helper for it")
    return result


# ------------------------------------------------------------------ e. costs


def check_costs(conn: sqlite3.Connection, schema: int) -> CheckResult:
    result = CheckResult("e", "Unit costs vs purchases and production batches")
    count = 0
    for table in ("material_purchases", "product_purchases"):
        cost_per = "1" if table == "product_purchases" else f"(SELECT {cost_per_sql(conn)} FROM materials WHERE materials.id = material_id)"
        for row in conn.execute(f"SELECT id, total_paid, quantity_bought, unit_cost, {cost_per} AS cost_per FROM {table} ORDER BY id"):
            count += 1
            expected = per_unit_cost(row["total_paid"], row["quantity_bought"], row["cost_per"])
            if row["unit_cost"] != expected:
                result.fails.append(_money_row(table, row["id"], "unit_cost", row["unit_cost"], expected,
                                               "total_paid / quantity_bought"))
    legacy = 0
    has_total = any(r["name"] == "total_cost" for r in conn.execute("PRAGMA table_info(production_batches)"))
    columns = "id, quantity_produced, unit_cost" + (", total_cost" if has_total else "")
    for batch in conn.execute(f"SELECT {columns} FROM production_batches ORDER BY id").fetchall():
        total = batch["total_cost"] if has_total else None
        if total is None:
            legacy += 1
            continue
        count += 1
        expected_unit = per_unit_cost(total, batch["quantity_produced"])
        if batch["unit_cost"] != expected_unit:
            result.fails.append(_money_row("production_batches", batch["id"], "unit_cost", batch["unit_cost"],
                                           expected_unit, "total_cost / quantity_produced"))
        lines = [(r["quantity_used"], "PER_BATCH", per_unit(r["unit_cost_at_time"], r["cost_per"])) for r in conn.execute(
            f"SELECT quantity_used, unit_cost_at_time, {cost_per_sql(conn)} AS cost_per FROM production_batch_materials "
            "JOIN materials ON materials.id = material_id WHERE production_batch_id = ?",
            (batch["id"],))]
        expected_total = recipe_batch_total(lines, 1)
        if total != expected_total:
            result.fails.append(_money_row("production_batches", batch["id"], "total_cost", total, expected_total,
                                           "sum of quantity_used x unit_cost_at_time of its materials"))
    if legacy:
        result.infos.append(f"{legacy} production batches were recorded before total_cost was stored; only their rows are skipped")
    result.summary = f"{count} purchases and batches checked"
    return result


# ------------------------------------------------------------------ f. invoice numbers


def _numbers(conn, table, prefix, result, column="invoice_number"):
    pattern = re.compile(rf"^{prefix}-(\d{{6,}})$")
    found = defaultdict(list)
    for row in conn.execute(f"SELECT id, {column} FROM {table} WHERE {column} IS NOT NULL ORDER BY id"):
        number = row[column]
        match = pattern.match(number)
        if match is None:
            result.fails.append(Row(table, row["id"], column, number, f"{prefix}-nnnnnn"))
            continue
        found[int(match.group(1))].append((table, row["id"], number))
    return found


def check_invoice_numbers(conn: sqlite3.Connection, schema: int) -> CheckResult:
    result = CheckResult("f", "Invoice numbers")
    counters = {r["name"]: r["value"] for r in conn.execute("SELECT name, value FROM counters")}

    inv = _numbers(conn, "orders", "INV", result)
    if schema >= 16:  # one PUR number per purchase invoice (section 22)
        pur = _numbers(conn, "purchase_invoices", "PUR", result)
    else:
        pur = _numbers(conn, "material_purchases", "PUR", result)
        for number, rows in _numbers(conn, "product_purchases", "PUR", result).items():
            pur[number].extend(rows)

    numbered = [("INV", inv), ("PUR", pur)]
    if schema >= 17:  # one CON number per hand-over (section 24)
        numbered.append(("CON", _numbers(conn, "consignments", "CON", result, "consignment_number")))
    for prefix, found in numbered:
        for number, rows in sorted(found.items()):
            if len(rows) > 1:
                for table, row_id, text in rows[1:]:
                    result.fails.append(Row(table, row_id, "invoice_number", text, "unique",
                                            note=f"also used by {rows[0][0]} id {rows[0][1]}"))
        highest = max(found, default=0)
        counter = counters.get(prefix)
        if counter is None:
            if highest:
                result.fails.append(Row("counters", prefix, "value", None, f">= {highest}"))
        elif counter < highest:
            result.fails.append(Row("counters", prefix, "value", counter, f">= {highest}", counter - highest,
                                    "the counter is behind the highest number in use"))
        gaps = [n for n in range(1, highest + 1) if n not in found]
        if gaps:
            shown = ", ".join(f"{prefix}-{n:06d}" for n in gaps[:EXAMPLE_LIMIT])
            result.infos.append(f"{len(gaps)} {prefix} numbers below the highest are unused (e.g. {shown})")
    result.summary = f"{sum(map(len, inv.values()))} order and {sum(map(len, pur.values()))} purchase numbers"
    return result


# ------------------------------------------------------------------ g. partner distributions


def check_distributions(conn: sqlite3.Connection, schema: int) -> CheckResult:
    result = CheckResult("g", "Partner distributions")
    rows = conn.execute("SELECT id, period_start, period_end FROM profit_distributions ORDER BY period_start, id").fetchall()
    for position, row in enumerate(rows):
        if row["period_start"] > row["period_end"]:
            result.fails.append(Row("profit_distributions", row["id"], "period", f"{row['period_start']}..{row['period_end']}", "start <= end"))
        for earlier in rows[:position]:
            if earlier["period_end"] >= row["period_start"] and row["period_end"] >= earlier["period_start"]:
                result.fails.append(Row("profit_distributions", row["id"], "period", f"{row['period_start']}..{row['period_end']}",
                                        f"no overlap with distribution {earlier['id']}"))
    for row in rows:
        distribution = get_profit_distribution(conn, row["id"])
        shares = distribution["shares"]
        paid = sum(share["amount"] for share in shares)
        if paid != distribution["total_amount_distributed"]:
            result.fails.append(_money_row("profit_distributions", row["id"], "total_amount_distributed",
                                           distribution["total_amount_distributed"], paid, "sum of its shares"))
        percent = sum((_exact(share["percentage_at_time"]) for share in shares), Fraction(0))
        if percent != 100:
            result.infos.append(
                f"profit_distributions id={row['id']}: percentages sum to {float(percent):.12g}, not exactly 100; "
                f"the leftover rule is not specified, so shares were not recomputed"
            )
            continue
        planned = compute_share_amounts(
            [{"id": s["partner_id"], "current_percentage": s["percentage_at_time"]} for s in shares],
            distribution["total_amount_distributed"],
        )
        by_partner = {p["partner_id"]: p["amount"] for p in planned}
        for share in shares:
            if share["amount"] != by_partner[share["partner_id"]]:
                result.fails.append(_money_row("distribution_shares", share["id"], "amount", share["amount"],
                                               by_partner[share["partner_id"]],
                                               f"distribution {row['id']}, partner {share['partner_id']}"))
    if schema >= 19:
        _converted_payouts(conn, result)
    result.summary = f"{len(rows)} distributions checked"
    return result


def _converted_payouts(conn: sqlite3.Connection, result: CheckResult) -> None:
    """Migration 019: each share (above 0) is exactly one withdrawal, each distribution exactly one closing."""
    for share in conn.execute(
        "SELECT s.id, s.partner_id, s.amount, d.distribution_date FROM distribution_shares AS s "
        "JOIN profit_distributions AS d ON d.id = s.distribution_id WHERE s.amount > 0 ORDER BY s.id"
    ).fetchall():
        made = conn.execute(
            "SELECT partner_id, kind, amount, movement_date FROM partner_movements WHERE distribution_share_id = ?",
            (share["id"],),
        ).fetchall()
        expected = (share["partner_id"], "WITHDRAWAL", share["amount"], share["distribution_date"])
        if [tuple(row) for row in made] != [expected]:
            result.fails.append(Row("distribution_shares", share["id"], "withdrawal", [tuple(r) for r in made], expected,
                                    "converted into one withdrawal by migration 019"))
    for row in conn.execute("SELECT id, period_start, period_end, total_profit_available FROM profit_distributions").fetchall():
        made = conn.execute(
            "SELECT period_start, period_end, net_profit_at_closing FROM period_closings WHERE distribution_id = ?",
            (row["id"],),
        ).fetchall()
        expected = (row["period_start"], row["period_end"], row["total_profit_available"])
        if [tuple(r) for r in made] != [expected]:
            result.fails.append(Row("profit_distributions", row["id"], "closing", [tuple(r) for r in made], expected,
                                    "converted into one closing by migration 019"))


# ------------------------------------------------------------------ p. partner money


def check_partner_money(conn: sqlite3.Connection, schema: int) -> CheckResult:
    """Section 11: share sets are whole, each month's earnings add up to its distributable profit, each partner's shown balance
    is earned − withdrawals + deposits from the stored rows, the balances add up to what is available, and closings do not
    overlap."""
    result = CheckResult("p", "Partner money")
    sets = load_share_sets(conn)
    for share_set in sets:
        if jalali.to_jalali(share_set["effective_from"])[2] != 1:
            result.fails.append(Row("partner_share_sets", share_set["id"], "effective_from",
                                    share_set["effective_from"].isoformat(), "the first day of a Jalali month"))
        total = sum(line["basis_points"] for line in share_set["lines"])
        if total != 10000:
            result.fails.append(Row("partner_share_sets", share_set["id"], "basis_points", total, 10000))

    table = get_distributable_by_month(conn)
    earned: dict = defaultdict(int)
    for month in table["months"]:
        share_set = set_in_force(sets, date.fromisoformat(month["start_date"]))
        if share_set is None:
            continue
        shares = compute_share_amounts(
            [{"id": x["partner_id"], "current_percentage": x["basis_points"] / 100} for x in share_set["lines"]],
            month["distributable_profit"],
        )
        total = sum(share["amount"] for share in shares)
        if total != month["distributable_profit"]:
            result.fails.append(_money_row("partner_money", month["start_date"], "earned", total,
                                           month["distributable_profit"], "the month's shares do not add up to its profit"))
        for share in shares:
            earned[share["partner_id"]] += share["amount"]

    taken = {row["partner_id"]: row["net"] for row in conn.execute(
        "SELECT partner_id, SUM(CASE WHEN kind = 'WITHDRAWAL' THEN amount ELSE -amount END) AS net "
        "FROM partner_movements GROUP BY partner_id")}
    balances = get_partner_balances(conn)
    for partner in balances["partners"]:
        expected = earned.get(partner["partner_id"], 0) - taken.get(partner["partner_id"], 0)
        if partner["balance"] != expected:
            result.fails.append(_money_row("partners", partner["partner_id"], "balance", partner["balance"], expected,
                                           "earned − withdrawals + deposits"))
    if sets:
        total = sum(partner["balance"] for partner in balances["partners"])
        if total != table["total"]["available"]:
            result.fails.append(_money_row("partner_money", "all time", "balances", total, table["total"]["available"],
                                           "the balances do not add up to what is available to distribute"))
    elif balances["partners"]:
        result.infos.append("there is no share set yet: no partner has earned anything")

    previous = None
    for row in conn.execute(
        "SELECT id, period_start, period_end, distribution_id FROM period_closings WHERE reopened_at IS NULL "
        "ORDER BY period_end, id"
    ).fetchall():
        period = f"{row['period_start']}..{row['period_end']}"
        if previous is not None:
            if row["period_start"] <= previous["period_end"]:
                result.fails.append(Row("period_closings", row["id"], "period", period, f"after closing {previous['id']}"))
            elif row["distribution_id"] is None:
                next_day = (date.fromisoformat(previous["period_end"]) + timedelta(days=1)).isoformat()
                if row["period_start"] != next_day:
                    result.fails.append(Row("period_closings", row["id"], "period_start", row["period_start"], next_day))
        previous = row
    result.summary = f"{len(sets)} share sets, {len(balances['partners'])} partners checked"
    return result


# ------------------------------------------------------------------ h. name collisions


def check_name_collisions(conn: sqlite3.Connection, schema: int) -> CheckResult:
    result = CheckResult("h", "Name collisions")
    collisions = find_name_collisions(conn)
    for collision in collisions:
        result.warns.append(Row(collision["table"], collision["ids"], "name", collision["names"], "one row per name",
                                note=f"{collision['reason']}; these rows have no name_key yet"))
    result.summary = f"{len(collisions)} collision groups"
    return result


# ------------------------------------------------------------------ i. voided orders


def check_voided_orders(conn: sqlite3.Connection, schema: int) -> CheckResult:
    """Section 20: a VOIDED order has its reason and moment, was committed, is in no settlement, and its stock
    came back (its movements net to zero per item); a correction points at a voided order; and no voided
    order is counted: the all-time P&L order count and revenue are those of the PENDING / PAID / COMPLETED
    orders `list_orders` returns."""
    result = CheckResult("i", "Voided orders and corrections")
    every_order = list_orders(conn, include_voided=True)
    by_id = {order["id"]: order for order in every_order}
    voided = [order for order in every_order if order["status"] == "VOIDED"]
    for order in voided:
        if not (order["void_reason"] or "").strip():
            result.fails.append(Row("orders", order["id"], "void_reason", order["void_reason"], "a reason"))
        if order["voided_at"] is None:
            result.fails.append(Row("orders", order["id"], "voided_at", None, "a moment"))
        if order["settlement_id"] is not None:
            result.fails.append(Row("orders", order["id"], "settlement_id", order["settlement_id"], None,
                                    note="a voided order is in no settlement"))
        # A voided order that waited for materials (section 25) held no stock when it was voided, so the void gave none
        # back (an edit may have put it back to waiting, which leaves movements netting to zero).
        waited = order["stock_committed"] == 0 and conn.execute(
            "SELECT 1 FROM stock_movements WHERE reference_order_id = ? AND notes LIKE ?",
            (order["id"], f"{VOID_NOTE_PREFIX}%"),
        ).fetchone() is None
        if order["stock_committed"] != 1 and not waited:
            result.fails.append(Row("orders", order["id"], "stock_committed", order["stock_committed"], 1))
        net = defaultdict(Fraction)
        moved_abs = defaultdict(Fraction)
        # An order-linked ADJUSTMENT is the stock side of an edit on a counted item (section 20), not order stock.
        for row in conn.execute(
            "SELECT item_type, item_id, quantity_change FROM stock_movements "
            "WHERE reference_order_id = ? AND reason <> 'ADJUSTMENT'",
            (order["id"],),
        ):
            net[(row["item_type"], row["item_id"])] += _exact(row["quantity_change"])
            moved_abs[(row["item_type"], row["item_id"])] += abs(_exact(row["quantity_change"]))
        for (item_type, item_id), total in sorted(net.items()):
            tolerance = Fraction(0) if item_type == "PRODUCT" else stock_tolerance(0, moved_abs[(item_type, item_id)])
            if abs(total) > tolerance:
                result.fails.append(Row("stock_movements", f"order {order['id']}", f"{item_type.lower()} {item_id}",
                                        total, 0, total, "a voided order's movements must net to zero"))
    for order in every_order:
        replaced = order["replaces_order_id"]
        if replaced is not None and by_id.get(replaced, {}).get("status") != "VOIDED":
            result.fails.append(Row("orders", order["id"], "replaces_order_id", replaced, "a VOIDED order"))
    # Booked orders only: one that waits for materials (stock_committed 0, section 25) is in no figure yet.
    eligible = [order for order in every_order
                if order["status"] in REVENUE_ELIGIBLE_STATUSES and order["stock_committed"] == 1]
    pnl = get_profit_and_loss(conn)
    if pnl["order_count"] != len(eligible):
        result.fails.append(Row("profit_and_loss", "all time", "order_count", pnl["order_count"], len(eligible),
                                pnl["order_count"] - len(eligible), "booked PENDING / PAID / COMPLETED orders"))
    revenue = sum(order["customer_total"] for order in eligible)
    if pnl["total_revenue"] != revenue:
        result.fails.append(_money_row("profit_and_loss", "all time", "total_revenue", pnl["total_revenue"], revenue,
                                       "sum of customer_total over PENDING / PAID / COMPLETED orders"))
    corrections = sum(1 for order in every_order if order["replaces_order_id"] is not None)
    result.summary = f"{len(voided)} voided orders, {corrections} corrections checked"
    return result


# ------------------------------------------------------------------ j. supplier payables


def check_supplier_payables(conn: sqlite3.Connection, schema: int) -> CheckResult:
    """Sections 21 and 22: every payment is wholly allocated; every allocation pays an ACTIVE purchase invoice of the
    payment's own supplier, on or after its day; no invoice is paid more than its total (Σ its lines); every invoice has
    at least one line; per supplier, `get_payables` owes exactly Σ (total − paid) over its ACTIVE invoices as the
    purchase list gives them; the all-time purchases summary's payments equal the stored payments."""
    result = CheckResult("j", "Supplier payables")
    payments = conn.execute("SELECT id, supplier_id, payment_date, amount FROM supplier_payments ORDER BY id").fetchall()
    allocated = defaultdict(int)
    for row in conn.execute("SELECT payment_id, amount FROM supplier_payment_allocations"):
        allocated[row["payment_id"]] += row["amount"]
    for payment in payments:
        if payment["amount"] <= 0:
            result.fails.append(Row("supplier_payments", payment["id"], "amount", payment["amount"], "> 0"))
        if allocated[payment["id"]] != payment["amount"]:
            result.fails.append(_money_row("supplier_payments", payment["id"], "amount", payment["amount"],
                                           allocated[payment["id"]], "sum of its allocations"))
    by_id = {payment["id"]: payment for payment in payments}

    purchases = {p["id"]: p for p in list_purchases(conn, include_cancelled=True)}
    count = 0
    for row in conn.execute("SELECT id, payment_id, purchase_invoice_id AS purchase_id, amount FROM supplier_payment_allocations ORDER BY id"):
        count += 1
        purchase, payment = purchases.get(row["purchase_id"]), by_id.get(row["payment_id"])
        if purchase is None or payment is None:
            result.fails.append(Row("supplier_payment_allocations", row["id"], "purchase / payment",
                                    f"{row['purchase_id']} / {row['payment_id']}", "existing rows"))
            continue
        if purchase["status"] != "ACTIVE":
            result.fails.append(Row("supplier_payment_allocations", row["id"], "purchase status", purchase["status"],
                                    "ACTIVE", note=f"purchase {row['purchase_id']}"))
        if payment["supplier_id"] != purchase["supplier_id"]:
            result.fails.append(Row("supplier_payment_allocations", row["id"], "supplier_id", payment["supplier_id"],
                                    purchase["supplier_id"], note=f"payment {payment['id']} vs purchase {row['purchase_id']}"))
        payment_day, purchase_day = local_day(payment["payment_date"], conn), local_day(purchase["purchase_date"], conn)
        if payment_day < purchase_day:
            result.fails.append(Row("supplier_payments", payment["id"], "payment_date", payment_day.isoformat(),
                                    f">= {purchase_day.isoformat()}", note=f"pays purchase {row['purchase_id']}"))

    owed = defaultdict(int)
    for purchase_id, purchase in sorted(purchases.items()):
        if not purchase["lines"]:
            result.fails.append(Row("purchase_invoices", purchase_id, "lines", 0, ">= 1", note="a purchase without a line"))
        if purchase["paid"] > purchase["total"]:
            result.fails.append(_money_row("purchase_invoices", purchase_id, "paid", purchase["paid"],
                                           purchase["total"], "allocations above the invoice total"))
        if purchase["status"] == "ACTIVE" and purchase["total"] > purchase["paid"]:
            owed[purchase["supplier_id"]] += purchase["total"] - purchase["paid"]
    payables = {row["supplier_id"]: row["outstanding"] for row in get_payables(conn)["suppliers"]}
    for supplier_id in sorted(set(owed) | set(payables), key=lambda s: (s is None, s or 0)):
        if payables.get(supplier_id, 0) != owed[supplier_id]:
            result.fails.append(_money_row("suppliers", supplier_id, "outstanding", payables.get(supplier_id, 0),
                                           owed[supplier_id], "sum of total - paid over its ACTIVE purchases"))
    summary = get_purchases_summary(conn)
    stored = sum(payment["amount"] for payment in payments)
    if summary["supplier_payments_total"] != stored:
        result.fails.append(_money_row("purchases_summary", "all time", "supplier_payments_total",
                                       summary["supplier_payments_total"], stored, "sum of supplier_payments.amount"))
    if summary["payables_outstanding"] != sum(owed.values()):
        result.fails.append(_money_row("purchases_summary", "now", "payables_outstanding", summary["payables_outstanding"],
                                       sum(owed.values()), "sum over suppliers"))
    result.summary = f"{len(purchases)} purchases, {len(payments)} payments, {count} allocations, {len(payables)} suppliers owed"
    return result


# ------------------------------------------------------------------ k. cancelled and corrected purchases


def _cancelled_line_rows(conn, purchase_id: int) -> list[dict]:
    rows = []
    for kind, table, column in (("MATERIAL", "material_purchases", "material_id"), ("PRODUCT", "product_purchases", "product_id")):
        item_type = "m.type" if kind == "MATERIAL" else "'PRODUCT'"
        join = "JOIN materials AS m ON m.id = l.material_id" if kind == "MATERIAL" else ""
        for row in conn.execute(
            f"SELECT l.id, l.{column} AS item_id, l.quantity_bought, l.stock_movement_id, l.cancel_movement_id, {item_type} AS item_type "
            f"FROM {table} AS l {join} WHERE l.purchase_invoice_id = ? ORDER BY l.id",
            (purchase_id,),
        ):
            rows.append({"kind": kind, "table": table, **dict(row)})
    return rows


def check_cancelled_purchases(conn: sqlite3.Connection, schema: int) -> CheckResult:
    """Section 23: a CANCELLED invoice has its reason and moment, no allocation, and each of its stock and product lines
    has its own PURCHASE movement and a cancel movement, of its item, that net to zero (+qty, −qty); its service lines
    have neither. A line of an ACTIVE invoice has no cancel movement; `replaces_invoice_id` points at a CANCELLED
    invoice; a line recorded with its cost history (its audit INSERT holds an `item_cost_after`) still has it and, for
    a stock or product line, its movement link; the all-time purchases summary is the sum over the lines of ACTIVE
    invoices as `list_purchases` gives them. Older lines without a history are INFO: they cannot be cancelled."""
    result = CheckResult("k", "Cancelled and corrected purchases")
    invoices = {p["id"]: p for p in list_purchases(conn, include_cancelled=True)}
    cancelled = [p for p in invoices.values() if p["status"] == "CANCELLED"]
    for invoice in cancelled:
        if not (invoice["cancel_reason"] or "").strip():
            result.fails.append(Row("purchase_invoices", invoice["id"], "cancel_reason", invoice["cancel_reason"], "a reason"))
        if invoice["cancelled_at"] is None:
            result.fails.append(Row("purchase_invoices", invoice["id"], "cancelled_at", None, "a moment"))
        if invoice["paid"] != 0:
            result.fails.append(_money_row("purchase_invoices", invoice["id"], "paid", invoice["paid"], 0,
                                           "a cancelled purchase has no allocations"))
        for line in _cancelled_line_rows(conn, invoice["id"]):
            if line["item_type"] == "SERVICE":
                if line["stock_movement_id"] is not None or line["cancel_movement_id"] is not None:
                    result.fails.append(Row(line["table"], line["id"], "cancel_movement_id", line["cancel_movement_id"], None,
                                            note="a SERVICE line has no movement"))
                continue
            moved = {}
            for field in ("stock_movement_id", "cancel_movement_id"):
                movement = conn.execute(
                    "SELECT item_type, item_id, quantity_change, reason FROM stock_movements WHERE id = ?", (line[field],)
                ).fetchone() if line[field] is not None else None
                if movement is None or movement["reason"] != "PURCHASE" or (movement["item_type"], movement["item_id"]) != (line["kind"], line["item_id"]):
                    result.fails.append(Row(line["table"], line["id"], field, line[field], f"a PURCHASE movement of {line['kind'].lower()} {line['item_id']}"))
                else:
                    moved[field] = _exact(movement["quantity_change"])
            if len(moved) == 2:
                qty = _exact(line["quantity_bought"])
                if moved["stock_movement_id"] != qty or moved["cancel_movement_id"] != -qty:
                    result.fails.append(Row(line["table"], line["id"], "movements", f"{moved['stock_movement_id']} / {moved['cancel_movement_id']}",
                                            f"{qty} / {-qty}", note="a cancelled line's movements net to zero"))
    for table in ("material_purchases", "product_purchases"):
        for row in conn.execute(
            f"SELECT l.id FROM {table} AS l JOIN purchase_invoices AS pi ON pi.id = l.purchase_invoice_id "
            f"WHERE pi.status = 'ACTIVE' AND l.cancel_movement_id IS NOT NULL ORDER BY l.id"
        ):
            result.fails.append(Row(table, row["id"], "cancel_movement_id", "set", None, note="the invoice is ACTIVE"))
    for invoice in invoices.values():
        replaced = invoice["replaces_invoice_id"]
        if replaced is not None and invoices.get(replaced, {}).get("status") != "CANCELLED":
            result.fails.append(Row("purchase_invoices", invoice["id"], "replaces_invoice_id", replaced, "a CANCELLED invoice"))
    unknown = 0
    for kind, table in (("MATERIAL", "material_purchases"), ("PRODUCT", "product_purchases")):
        item_type = "(SELECT type FROM materials WHERE id = l.material_id)" if kind == "MATERIAL" else "'PRODUCT'"
        for row in conn.execute(
            f"""
            SELECT l.id, l.stock_movement_id, l.item_cost_after, {item_type} AS item_type,
                   EXISTS (SELECT 1 FROM audit_log AS a WHERE a.entity_type = ? AND a.entity_id = CAST(l.id AS TEXT)
                           AND a.action = 'INSERT' AND json_extract(a.after_json, '$.item_cost_after') IS NOT NULL) AS kept
            FROM {table} AS l ORDER BY l.id
            """,
            (table,),
        ):
            known = row["item_cost_after"] is not None and (row["item_type"] == "SERVICE" or row["stock_movement_id"] is not None)
            if known:
                continue
            if row["kept"]:
                field = "item_cost_after" if row["item_cost_after"] is None else "stock_movement_id"
                result.fails.append(Row(table, row["id"], field, None, "set", note="recorded with its cost history"))
            else:
                unknown += 1
    if unknown:
        result.infos.append(f"{unknown} purchase lines were recorded before their cost history was kept: they cannot be cancelled")
    summary = get_purchases_summary(conn)
    expected = defaultdict(int)
    for invoice in invoices.values():
        if invoice["status"] != "ACTIVE":
            continue
        expected["purchase_invoices_count"] += 1
        for line in invoice["lines"]:
            prefix = {"STOCK": "material", "SERVICE": "service", "PRODUCT": "product"}[line["item_type"]]
            expected[f"{prefix}_purchases_total"] += line["total_paid"]
            expected[f"{prefix}_purchases_count"] += 1
    for key in ("material_purchases_total", "material_purchases_count", "service_purchases_total", "service_purchases_count",
                "product_purchases_total", "product_purchases_count", "purchase_invoices_count"):
        if summary[key] != expected[key]:
            result.fails.append(Row("purchases_summary", "all time", key, summary[key], expected[key], summary[key] - expected[key],
                                    "the lines of ACTIVE invoices"))
    corrections = sum(1 for p in invoices.values() if p["replaces_invoice_id"] is not None)
    result.summary = f"{len(cancelled)} cancelled purchases, {corrections} corrections checked"
    return result


# ------------------------------------------------------------------ registry


# ------------------------------------------------------------------ l. order lots and edits


def check_order_lots(conn: sqlite3.Connection, schema: int) -> CheckResult:
    """Section 20 (lots and edits): per order, replaying its SALE / PACKAGING / PRODUCTION_CONSUMPTION movements
    (`order_lots.replay`) never closes more than was open; every ADJUSTMENT that names an order was written by
    `edit_order` (the stock side of an edit on a counted item); and a PENDING / PAID / COMPLETED order holds no open
    PACKAGING lot without a kit, and with a kit its packaging_cost equals Σ quantity × frozen cost of its open PACKAGING
    lots, rounded once (when every open lot has a frozen cost; older lots have none and are not compared). Lines follow
    the lots (a line edit moves both): per product the open SALE units are at most the line quantity (none for a product
    with no line), and an order with no line holding made units (open SALE units below its quantity) has no open
    PRODUCTION_CONSUMPTION lot."""
    result = CheckResult("l", "Order lots and edits")
    placeholders = ", ".join("?" for _ in LOT_REASONS)
    by_order = defaultdict(list)
    for row in conn.execute(
        f"SELECT id, item_type, item_id, quantity_change, reason, unit_cost_at_time, reference_order_id "
        f"FROM stock_movements WHERE reference_order_id IS NOT NULL AND reason IN ({placeholders}) ORDER BY id",
        LOT_REASONS,
    ):
        by_order[row["reference_order_id"]].append(row)
    orders = {row["id"]: row for row in conn.execute(
        "SELECT id, status, stock_committed, packaging_kit_id, packaging_cost FROM orders")}
    cost_pers = {r["id"]: r["cost_per"] for r in conn.execute(f"SELECT id, {cost_per_sql(conn)} AS cost_per FROM materials")}
    line_quantity: dict[int, dict[int, int]] = defaultdict(dict)
    for row in conn.execute("SELECT order_id, product_id, SUM(quantity) AS quantity FROM order_items GROUP BY order_id, product_id"):
        line_quantity[row["order_id"]][row["product_id"]] = row["quantity"]
    compared = 0
    for order_id, rows in sorted(by_order.items()):
        lots, excess = replay(rows)
        for (item_type, item_id, reason), quantity in sorted(excess.items()):
            result.fails.append(Row("stock_movements", f"order {order_id}", f"{reason} {item_type.lower()} {item_id}",
                                    quantity, 0, quantity, "given back more than the order holds out"))
        order = orders.get(order_id)
        if order is None or order["status"] not in REVENUE_ELIGIBLE_STATUSES or not order["stock_committed"]:
            continue
        sold = line_quantity.get(order_id, {})
        made_any = False
        for (item_type, item_id, reason), bucket in sorted(lots.items()):
            if reason != "SALE" or item_type != "PRODUCT":
                continue
            open_units = sum((lot["quantity"] for lot in bucket), Fraction(0))
            if open_units > sold.get(item_id, 0):
                result.fails.append(Row("order_items", f"order {order_id}", f"SALE product {item_id}", float(open_units),
                                        f"<= {sold.get(item_id, 0)}", note="open SALE units above the line quantity"))
        for product_id, quantity in sold.items():
            open_units = sum((lot["quantity"] for lot in lots.get(("PRODUCT", product_id, "SALE"), [])), Fraction(0))
            made_any = made_any or open_units < quantity
        consumed = [lot for (item_type, _, reason), bucket in lots.items()
                    if item_type == "MATERIAL" and reason == "PRODUCTION_CONSUMPTION" for lot in bucket]
        if consumed and not made_any:
            result.fails.append(Row("orders", order_id, "PRODUCTION_CONSUMPTION", len(consumed), 0,
                                    note="open materials of made units on an order with no made units"))
        packaging = [{**lot, "cost_per": cost_pers.get(item_id, 1)} for (_, item_id, reason), bucket in lots.items()
                     if reason == "PACKAGING" for lot in bucket]
        if order["packaging_kit_id"] is None:
            if packaging:
                result.fails.append(Row("orders", order_id, "packaging_kit_id", None, "a kit",
                                        note="open PACKAGING lots on an order with no kit"))
            continue
        if packaging and all(lot["cost"] is not None for lot in packaging):
            compared += 1
            expected = round_half_even(sum((lot["quantity"] * per_unit(lot["cost"], lot["cost_per"]) for lot in packaging), Fraction(0)))
            if order["packaging_cost"] != expected:
                result.fails.append(_money_row("orders", order_id, "packaging_cost", order["packaging_cost"], expected,
                                               "Σ quantity × frozen cost of the open PACKAGING lots"))
    adjustments = conn.execute(
        "SELECT m.id, m.reference_order_id, "
        "(SELECT a.operation FROM audit_log a WHERE a.entity_type = 'stock_movements' "
        " AND a.entity_id = CAST(m.id AS TEXT) AND a.action = 'INSERT') AS operation "
        "FROM stock_movements m WHERE m.reason = 'ADJUSTMENT' AND m.reference_order_id IS NOT NULL ORDER BY m.id"
    ).fetchall()
    for row in adjustments:
        if row["operation"] != "edit_order":
            result.fails.append(Row("stock_movements", row["id"], "audit operation", row["operation"], "edit_order",
                                    note=f"an ADJUSTMENT naming order {row['reference_order_id']}"))
    result.summary = (f"{len(by_order)} orders replayed, {compared} packaging costs compared, "
                      f"{len(adjustments)} order-linked adjustments")
    return result


def check_awaiting_orders(conn: sqlite3.Connection, schema: int) -> CheckResult:
    """Section 25 (orders waiting for materials): an order with stock_committed 0 is DRAFT, PENDING, PAID, CANCELLED or
    VOIDED (never COMPLETED, REFUNDED or a consignment sale), holds no stock (its movements, if an edit put it back to
    waiting, net to zero per item), and froze no packaging or postage;
    a PENDING / PAID one (waiting) has `ordered_at` empty or equal to its order_date; and on every order `ordered_at`,
    when set, is not after `order_date` (the booking moment never precedes the sale)."""
    result = CheckResult("n", "Orders waiting for materials")
    waiting = uncommitted = 0
    for order in conn.execute(
        "SELECT id, status, channel, stock_committed, packaging_cost, postage_cost, order_date, ordered_at FROM orders"
    ).fetchall():
        if order["ordered_at"] is not None and order["ordered_at"] > order["order_date"]:
            result.fails.append(Row("orders", order["id"], "ordered_at", order["ordered_at"], f"<= {order['order_date']}",
                                    note="a sale moment after its booking moment"))
        if order["stock_committed"] == 1:
            continue
        uncommitted += 1
        if order["status"] not in ("DRAFT", "PENDING", "PAID", "CANCELLED", "VOIDED") or order["channel"] == "CONSIGNMENT":
            result.fails.append(Row("orders", order["id"], "stock_committed", 0, 1,
                                    note=f"a {order['status']} order on channel {order['channel']} that took no stock"))
            continue
        held = defaultdict(Fraction)
        moved = defaultdict(Fraction)
        for row in conn.execute(
            "SELECT item_type, item_id, quantity_change FROM stock_movements "
            "WHERE reference_order_id = ? AND reason <> 'ADJUSTMENT'", (order["id"],)
        ):
            held[(row["item_type"], row["item_id"])] += _exact(row["quantity_change"])
            moved[(row["item_type"], row["item_id"])] += abs(_exact(row["quantity_change"]))
        for (item_type, item_id), total in sorted(held.items()):
            tolerance = Fraction(0) if item_type == "PRODUCT" else stock_tolerance(0, moved[(item_type, item_id)])
            if abs(total) > tolerance:
                result.fails.append(Row("stock_movements", f"order {order['id']}", f"{item_type.lower()} {item_id}",
                                        total, 0, total, "an order that holds no stock has movements that do not net to zero"))
        for column in ("packaging_cost", "postage_cost"):
            if order[column] != 0:
                result.fails.append(_money_row("orders", order["id"], column, order[column], 0,
                                               "an order that took no stock froze no cost"))
        if order["status"] in ("PENDING", "PAID"):
            waiting += 1
            if order["ordered_at"] is not None and order["ordered_at"] != order["order_date"]:
                result.fails.append(Row("orders", order["id"], "ordered_at", order["ordered_at"], order["order_date"],
                                        note="a waiting order is booked at the moment of its sale"))
    result.summary = f"{waiting} orders waiting for materials, {uncommitted} orders that took no stock"
    return result


def check_cash_profit(conn: sqlite3.Connection, schema: int) -> CheckResult:
    """Section 9, cash basis: for all time and every Jalali month, the bridge from the cash statement back to the accrual
    P&L closes, the months' distributable profit adds up to the all-time figure, and the money still to come reconciles
    with the P&L today and at the end of every ended month."""
    result = CheckResult("o", "Distributable profit (cash basis)")
    ledger = cash_profit.load_ledger(conn)
    table = get_distributable_by_month(conn)
    months, today = table["months"], table["today"]
    ranges = [("all time", None, None)] + [
        (f"{m['jalali_year']}-{m['jalali_month']:02d}", m["start_date"], m["end_date"]) for m in months]
    for label, start, end in ranges:
        left_over = cash_profit.statement(conn, ledger, start, end)["bridge"]["bridge_difference"]
        if left_over:
            result.fails.append(_money_row("cash_profit", label, "bridge_difference", left_over, 0,
                                           "the cash statement and the accrual P&L do not reconcile"))
    total = cash_profit.statement(conn, ledger)["distributable_profit"]
    by_month = sum(m["distributable_profit"] for m in months)
    if by_month != total:
        result.fails.append(_money_row("cash_profit", "all time", "distributable_profit", by_month, total,
                                       "the months do not add up to the all-time figure"))
    for day in [m["end_date"] for m in months if m["end_date"] < today] + [today]:
        left_over = cash_profit.reconciliation(conn, ledger, date.fromisoformat(day))["difference"]
        if left_over:
            result.fails.append(_money_row("cash_profit", day, "difference", left_over, 0,
                                           "profit counted and profit still to come do not add up to the P&L"))
    result.summary = f"{len(months)} months reconciled with the P&L"
    return result


def check_consignments(conn: sqlite3.Connection, schema: int) -> CheckResult:
    """Section 24 (hand-overs and returns): per line, sold (units on active sale orders) + returned never exceed the
    quantity, and a cancelled hand-over has neither; an ACTIVE hand-over's SALE movements add up, per product, to
    Σ (quantity − made_quantity) of its line, a line that was not made carries the SALE movement's frozen cost, and its
    PRODUCTION_CONSUMPTION movements exist only when some line has made units; the positive movements of an ACTIVE
    hand-over are exactly its returns (each with its item, quantity, hand-over and the line's frozen cost); a CANCELLED
    hand-over's movements net to zero per item; no movement names both an order and a hand-over, and no CONSIGNMENT order
    has a stock movement (what it sells left the shelf at the hand-over). Sales and payments: every CONSIGNMENT order has
    items, each naming a line of a hand-over of the order's own consignee, for the same product; one that is not VOIDED is
    also at the line's frozen cost, with list price − discount = quantity × the line's price, on or after the hand-over day
    (a VOIDED one keeps its own frozen values, and the line may be edited after the void); each consignee payment equals
    the sum of its allocations; every allocation pays an open (PENDING) CONSIGNMENT sale of the payment's own consignee, on
    or after that sale's day; no sale is paid more than its total; and `get_consignment_summary` (owed, sales and payments
    totals) equals the stored rows. Reads stored rows only."""
    result = CheckResult("m", "Consignments")
    consignments = {row["id"]: row for row in conn.execute("SELECT * FROM consignments")}
    lines = {row["id"]: row for row in conn.execute("SELECT * FROM consignment_lines")}
    by_consignment: dict[int, list] = defaultdict(list)
    for line in lines.values():
        by_consignment[line["consignment_id"]].append(line)
    placeholders = ", ".join("?" for _ in REVENUE_ELIGIBLE_STATUSES)
    sold = {row["consignment_line_id"]: row["quantity"] for row in conn.execute(
        f"SELECT oi.consignment_line_id, SUM(oi.quantity) AS quantity FROM order_items AS oi "
        f"JOIN orders AS o ON o.id = oi.order_id WHERE oi.consignment_line_id IS NOT NULL "
        f"AND o.status IN ({placeholders}) GROUP BY oi.consignment_line_id", REVENUE_ELIGIBLE_STATUSES)}
    returns = {row["id"]: row for row in conn.execute("SELECT * FROM consignment_returns")}
    returned: dict[int, int] = defaultdict(int)
    for ret in returns.values():
        returned[ret["consignment_line_id"]] += ret["quantity"]
    movements: dict[int, list] = defaultdict(list)
    for row in conn.execute(
        "SELECT id, item_type, item_id, quantity_change, reason, unit_cost_at_time, reference_order_id, "
        "reference_consignment_id FROM stock_movements WHERE reference_consignment_id IS NOT NULL ORDER BY id"
    ):
        movements[row["reference_consignment_id"]].append(row)
        if row["reference_order_id"] is not None:
            result.fails.append(Row("stock_movements", row["id"], "reference_order_id", row["reference_order_id"], None,
                                    note="a movement names both an order and a hand-over"))

    for line_id, line in sorted(lines.items()):
        consignment = consignments.get(line["consignment_id"])
        if consignment is None:
            result.fails.append(Row("consignment_lines", line_id, "consignment_id", line["consignment_id"], "a hand-over"))
            continue
        used = sold.get(line_id, 0) + returned.get(line_id, 0)
        limit = line["quantity"] if consignment["status"] == "ACTIVE" else 0
        if used > limit:
            result.fails.append(Row("consignment_lines", line_id, "sold + returned", used, f"<= {limit}",
                                    note="units sold or returned above what the hand-over holds out"))

    for consignment_id, consignment in sorted(consignments.items()):
        rows = movements.get(consignment_id, [])
        mine = by_consignment.get(consignment_id, [])
        if consignment["status"] == "CANCELLED":
            net: dict[tuple, Fraction] = defaultdict(Fraction)
            for row in rows:
                net[(row["item_type"], row["item_id"])] += _exact(row["quantity_change"])
            for (item_type, item_id), total in sorted(net.items()):
                if total != 0:
                    result.fails.append(Row("stock_movements", f"consignment {consignment_id}", f"{item_type.lower()} {item_id}",
                                            float(total), 0, float(total), "a cancelled hand-over's movements must net to zero"))
            continue
        units_out: dict[int, Fraction] = defaultdict(Fraction)
        made_any = any(line["made_quantity"] > 0 for line in mine)
        positive_ids = set()
        for row in rows:
            quantity = _exact(row["quantity_change"])
            if quantity < 0 and row["reason"] == "SALE" and row["item_type"] == "PRODUCT":
                units_out[row["item_id"]] -= quantity
            elif quantity < 0 and row["reason"] == "PRODUCTION_CONSUMPTION" and row["item_type"] == "MATERIAL":
                if not made_any:
                    result.fails.append(Row("stock_movements", row["id"], "reason", row["reason"], None,
                                            note=f"materials taken for made units on hand-over {consignment_id}, which has none"))
            elif quantity > 0 and row["reason"] == "RETURN" and row["item_type"] == "PRODUCT":
                positive_ids.add(row["id"])
            else:
                result.fails.append(Row("stock_movements", row["id"], "reason", row["reason"], "SALE / PRODUCTION_CONSUMPTION / RETURN",
                                        note=f"unexpected movement on hand-over {consignment_id}"))
        for line in mine:
            expected = line["quantity"] - line["made_quantity"]
            stored = units_out.pop(line["product_id"], Fraction(0))
            if stored != expected:
                result.fails.append(Row("consignment_lines", line["id"], "SALE units", float(stored), expected,
                                        float(stored) - expected, "finished units taken = quantity − made_quantity"))
            if line["made_quantity"] == 0:
                for row in rows:
                    if (row["reason"] == "SALE" and row["item_id"] == line["product_id"]
                            and row["unit_cost_at_time"] != line["unit_cost"]):
                        result.fails.append(_money_row("stock_movements", row["id"], "unit_cost_at_time",
                                                       row["unit_cost_at_time"], line["unit_cost"], "the line's frozen cost"))
        for product_id, stored in sorted(units_out.items()):
            result.fails.append(Row("stock_movements", f"consignment {consignment_id}", f"SALE product {product_id}",
                                    float(stored), 0, note="finished units taken for a product with no line"))
        linked = {ret["stock_movement_id"] for ret in returns.values()
                  if (lines.get(ret["consignment_line_id"]) or {"consignment_id": None})["consignment_id"] == consignment_id}
        for movement_id in sorted(positive_ids - linked):
            result.fails.append(Row("stock_movements", movement_id, "consignment_returns", None, "a return row",
                                    note=f"a positive movement on hand-over {consignment_id} that no return explains"))

    by_id = {row["id"]: row for rows in movements.values() for row in rows}
    for return_id, ret in sorted(returns.items()):
        line = lines.get(ret["consignment_line_id"])
        movement = by_id.get(ret["stock_movement_id"])
        if line is None or movement is None:
            result.fails.append(Row("consignment_returns", return_id, "stock_movement_id", ret["stock_movement_id"],
                                    "a RETURN movement of the same hand-over"))
            continue
        problems = []
        if movement["reason"] != "RETURN" or movement["item_type"] != "PRODUCT" or movement["item_id"] != line["product_id"]:
            problems.append("item or reason")
        if movement["reference_consignment_id"] != line["consignment_id"]:
            problems.append("hand-over")
        if _exact(movement["quantity_change"]) != ret["quantity"]:
            problems.append("quantity")
        if movement["unit_cost_at_time"] != line["unit_cost"]:
            problems.append("frozen cost")
        if problems:
            result.fails.append(Row("consignment_returns", return_id, "stock_movement_id", ret["stock_movement_id"],
                                    "the return's own movement", note="differs in " + ", ".join(problems)))

    for row in conn.execute(
        "SELECT m.id, m.reference_order_id FROM stock_movements AS m JOIN orders AS o ON o.id = m.reference_order_id "
        "WHERE o.channel = 'CONSIGNMENT' ORDER BY m.id"
    ):
        result.fails.append(Row("stock_movements", row["id"], "reference_order_id", row["reference_order_id"], None,
                                note="a CONSIGNMENT order has no stock movements"))
    # ---- sales (CONSIGNMENT orders) and the consignee payments (section 24)
    sale_orders = {row["id"]: row for row in conn.execute(
        "SELECT id, status, consignee_id, order_date FROM orders WHERE channel = 'CONSIGNMENT' ORDER BY id")}
    items_of: dict[int, list] = defaultdict(list)
    for row in conn.execute(
        "SELECT oi.* FROM order_items AS oi JOIN orders AS o ON o.id = oi.order_id WHERE o.channel = 'CONSIGNMENT' ORDER BY oi.id"
    ):
        items_of[row["order_id"]].append(row)
    totals: dict[int, int] = {}
    for order_id, order in sale_orders.items():
        order_items = items_of.get(order_id, [])
        totals[order_id] = sum(item["list_price"] - item["discount_amount"] for item in order_items)
        if not order_items:
            result.fails.append(Row("orders", order_id, "items", 0, ">= 1", note="a consignment sale with no items"))
        for item in order_items:
            line = lines.get(item["consignment_line_id"]) if item["consignment_line_id"] is not None else None
            hand_over = consignments.get(line["consignment_id"]) if line is not None else None
            if line is None or hand_over is None:
                result.fails.append(Row("order_items", item["id"], "consignment_line_id", item["consignment_line_id"],
                                        "a hand-over line", note=f"item of consignment sale {order_id}"))
                continue
            problems = []
            if hand_over["consignee_id"] != order["consignee_id"]:
                problems.append("consignee")
            if item["product_id"] != line["product_id"]:
                problems.append("product")
            if problems:
                result.fails.append(Row("order_items", item["id"], "consignment_line_id", item["consignment_line_id"],
                                        "a line of the sale's own consignee and product", note="differs in " + ", ".join(problems)))
            if order["status"] == "VOIDED":
                continue  # keeps its own frozen values: the line's price and day may have been edited since the void
            if item["unit_cost_at_time"] != line["unit_cost"]:
                result.fails.append(_money_row("order_items", item["id"], "unit_cost_at_time", item["unit_cost_at_time"],
                                               line["unit_cost"], "the hand-over line's frozen cost"))
            net = item["list_price"] - item["discount_amount"]
            if net != item["quantity"] * line["unit_price"]:
                result.fails.append(_money_row("order_items", item["id"], "list_price - discount_amount", net,
                                               item["quantity"] * line["unit_price"], "quantity × the line's frozen price"))
            if local_day(order["order_date"], conn) < local_day(hand_over["handover_date"], conn):
                result.fails.append(Row("orders", order_id, "order_date", order["order_date"],
                                        f">= hand-over {line['consignment_id']} day", note="a sale before its hand-over"))

    allocations = conn.execute("SELECT * FROM consignee_payment_allocations ORDER BY id").fetchall()
    payments = {row["id"]: row for row in conn.execute("SELECT * FROM consignee_payments ORDER BY id")}
    allocated_to_payment: dict[int, int] = defaultdict(int)
    allocated_to_order: dict[int, int] = defaultdict(int)
    for allocation in allocations:
        allocated_to_payment[allocation["payment_id"]] += allocation["amount"]
        allocated_to_order[allocation["order_id"]] += allocation["amount"]
        payment = payments.get(allocation["payment_id"])
        order = sale_orders.get(allocation["order_id"])
        if order is None or payment is None:
            result.fails.append(Row("consignee_payment_allocations", allocation["id"], "order_id", allocation["order_id"],
                                    "a CONSIGNMENT sale", note="an allocation that pays no consignment sale"))
            continue
        if order["status"] != "PENDING":
            result.fails.append(Row("consignee_payment_allocations", allocation["id"], "order_id", allocation["order_id"],
                                    "an open sale", note=f"pays a {order['status']} sale"))
        if order["consignee_id"] != payment["consignee_id"]:
            result.fails.append(Row("consignee_payment_allocations", allocation["id"], "order_id", allocation["order_id"],
                                    f"a sale of consignee {payment['consignee_id']}", note="pays another consignee's sale"))
        if local_day(payment["payment_date"], conn) < local_day(order["order_date"], conn):
            result.fails.append(Row("consignee_payment_allocations", allocation["id"], "payment_date", payment["payment_date"],
                                    f">= sale day of order {allocation['order_id']}", note="a payment before the sale it pays"))
    for payment_id, payment in payments.items():
        if allocated_to_payment.get(payment_id, 0) != payment["amount"]:
            result.fails.append(_money_row("consignee_payments", payment_id, "amount", payment["amount"],
                                           allocated_to_payment.get(payment_id, 0), "sum of its allocations"))
    for order_id, paid in sorted(allocated_to_order.items()):
        if order_id in totals and paid > totals[order_id]:
            result.fails.append(_money_row("orders", order_id, "paid", paid, totals[order_id],
                                           "a consignment sale paid more than its total"))
    summary = get_consignment_summary(conn)
    expected_owed = sum(totals[i] - allocated_to_order.get(i, 0) for i, o in sale_orders.items() if o["status"] == "PENDING")
    if summary["owed"] != expected_owed:
        result.fails.append(_money_row("consignment summary", "all", "owed", summary["owed"], expected_owed,
                                       "Σ (total − paid) over the PENDING consignment sales"))
    stored_payments = sum(p["amount"] for p in payments.values())
    if summary["payments_total"] != stored_payments:
        result.fails.append(_money_row("consignment summary", "all", "payments_total", summary["payments_total"],
                                       stored_payments, "Σ consignee payments"))
    stored_sales = sum(totals[i] for i, o in sale_orders.items() if o["status"] in REVENUE_ELIGIBLE_STATUSES)
    if summary["sales_total"] != stored_sales:
        result.fails.append(_money_row("consignment summary", "all", "sales_total", summary["sales_total"], stored_sales,
                                       "Σ the PENDING / PAID / COMPLETED consignment sales"))
    result.summary = (f"{len(consignments)} hand-overs, {len(lines)} lines, {len(returns)} returns, "
                      f"{sum(len(v) for v in movements.values())} movements, {len(sale_orders)} sales, {len(payments)} payments")
    return result


# ------------------------------------------------------------------ q. money position


def check_money_position(conn: sqlite3.Connection, schema: int) -> CheckResult:
    """Section 26: each saved bank balance sits on the last day of its Jalali month and was valued after the month ended; per
    month has − owes = worth with has and owes adding up from their parts; the change since the previous saved month is its
    explained part plus the unexplained rest; and, as of today, payables and stock at cost equal what the payables list and
    the current stock say."""
    result = CheckResult("q", "Money position")
    for entry in conn.execute("SELECT * FROM bank_balances ORDER BY jalali_year, jalali_month").fetchall():
        last = jalali.month_range(entry["jalali_year"], entry["jalali_month"])[1].isoformat()
        if entry["balance_day"] != last:
            result.fails.append(Row("bank_balances", entry["id"], "balance_day", entry["balance_day"], last,
                                    note="the last day of its Jalali month"))
        if local_day(entry["stock_valued_at"], conn).isoformat() <= entry["balance_day"]:
            result.fails.append(Row("bank_balances", entry["id"], "stock_valued_at", entry["stock_valued_at"],
                                    f"after {entry['balance_day']}", note="the stock is valued once the month has ended"))

    rows = get_money_position(conn)["rows"]
    for row in rows:
        month = f"{row['jalali_year']}-{row['jalali_month']:02d}"
        parts = {
            "has": row["bank_balance"] + row["to_come_cash"] + row["stock_at_cost"] + row["goods_out_at_cost"]
            + row["loan_deposits_held"],
            "owes": row["payables"] + row["advances"] + row["loan_principal_owed"],
            "stock_at_cost": row["stock_materials_at_cost"] + row["stock_products_at_cost"],
            "worth": row["has"] - row["owes"],
        }
        for field, expected in parts.items():
            if row[field] != expected:
                result.fails.append(_money_row("money_position", month, field, row[field], expected, "its parts"))
        change = row["change"]
        if change is not None:
            explained = (change["accrual_net_profit"] + change["settlement_differences"] - change["withdrawn"]
                         + change["deposited"])
            for field, stored, expected in (
                ("expected", change["expected"], explained),
                ("change", change["change"], change["expected"] + change["unexplained"]),
            ):
                if stored != expected:
                    result.fails.append(_money_row("money_position", month, field, stored, expected, "explained + unexplained"))

    today = today_local(conn)
    if payables_as_of(conn, today) != payables_outstanding(conn):
        result.fails.append(_money_row("supplier_payments", "today", "payables_as_of", payables_as_of(conn, today),
                                       payables_outstanding(conn), "payables as of today = payables outstanding"))
    stock_now = sum(
        (round_half_even(_exact(r["current_stock"]) * per_unit(r["unit_cost"], r["cost_per"]))
         for r in conn.execute(f"SELECT current_stock, unit_cost, {cost_per_sql(conn)} AS cost_per FROM materials WHERE type = 'STOCK' AND current_stock > 0")),
        0,
    ) + sum(
        r["current_stock"] * r["unit_cost"]
        for r in conn.execute("SELECT current_stock, unit_cost FROM products WHERE current_stock > 0 AND unit_cost IS NOT NULL")
    )
    stock_as_of = stock_value_as_of(conn, today)["total"]
    if stock_as_of != stock_now:
        result.fails.append(_money_row("stock", "today", "stock_value_as_of", stock_as_of, stock_now,
                                       "stock at cost as of today = current stock × unit cost"))
    result.summary = f"{len(rows)} saved months checked"
    return result


# ------------------------------------------------------------------ r. loans


def check_loans(conn: sqlite3.Connection, schema: int) -> CheckResult:
    """Section 27: per loan, the remaining principal = principal − Σ principal parts and is not below 0; each payment's parts add
    up to its amount; each interest part has exactly one linked expense (category «سود و کارمزد وام») with the same amount and
    local day, and a payment with no interest has none; the up-front fee likewise on the received day; no expense is linked
    twice; no payment or deposit release is before the received day; the installments repay at least the principal."""
    result = CheckResult("r", "Loans")
    category = conn.execute("SELECT value FROM settings WHERE key = 'loan_expense_category_id'").fetchone()
    category_id = int(category[0]) if category is not None else None
    linked: dict[int, str] = {}

    def expense_matches(label: str, owner, expense_id, amount: int, day: str) -> None:
        if expense_id is None:
            if amount > 0:
                result.fails.append(Row(label, owner, "expense", None, "one linked expense", note="an amount above 0 has no expense"))
            return
        if amount == 0:
            result.fails.append(Row(label, owner, "expense", expense_id, None, note="no amount, yet a linked expense"))
            return
        if expense_id in linked:
            result.fails.append(Row(label, owner, "expense", expense_id, "linked once", note=f"also linked from {linked[expense_id]}"))
        linked[expense_id] = f"{label} {owner}"
        expense = conn.execute("SELECT * FROM expenses WHERE id = ?", (expense_id,)).fetchone()
        if expense is None:
            result.fails.append(Row(label, owner, "expense", expense_id, "an existing expense", note="the linked expense is gone"))
            return
        if expense["amount"] != amount:
            result.fails.append(_money_row("expenses", expense_id, "amount", expense["amount"], amount, f"{label} {owner}"))
        if local_day(expense["expense_date"], conn).isoformat() != day:
            result.fails.append(Row("expenses", expense_id, "expense_date", local_day(expense["expense_date"], conn).isoformat(),
                                    day, note=f"the day of {label} {owner}"))
        if category_id is not None and expense["expense_category_id"] != category_id:
            result.fails.append(Row("expenses", expense_id, "expense_category_id", expense["expense_category_id"], category_id,
                                    note="the loan expense category"))

    loans = conn.execute("SELECT * FROM loans ORDER BY id").fetchall()
    payment_count = 0
    for loan in loans:
        if loan["installment_count"] * loan["installment_amount"] < loan["principal"]:
            result.fails.append(Row("loans", loan["id"], "installments", loan["installment_count"] * loan["installment_amount"],
                                    f">= {loan['principal']}", note="the installments repay less than the principal"))
        expense_matches("loan fee", loan["id"], loan["fee_expense_id"], loan["upfront_fee"], loan["received_day"])
        if loan["deposit_released_day"] is not None and loan["deposit_released_day"] < loan["received_day"]:
            result.fails.append(Row("loans", loan["id"], "deposit_released_day", loan["deposit_released_day"],
                                    f">= {loan['received_day']}", note="released before it was received"))
        payments = conn.execute("SELECT * FROM loan_payments WHERE loan_id = ? ORDER BY payment_day, id", (loan["id"],)).fetchall()
        payment_count += len(payments)
        for payment in payments:
            if payment["amount"] != payment["principal_part"] + payment["interest_part"]:
                result.fails.append(_money_row("loan_payments", payment["id"], "amount", payment["amount"],
                                               payment["principal_part"] + payment["interest_part"], "principal + interest"))
            if payment["payment_day"] < loan["received_day"]:
                result.fails.append(Row("loan_payments", payment["id"], "payment_day", payment["payment_day"],
                                        f">= {loan['received_day']}", note="paid before the loan was received"))
            expense_matches("loan payment", payment["id"], payment["interest_expense_id"], payment["interest_part"],
                            payment["payment_day"])
        loan_state = loans_db.get_loan(conn, loan["id"])
        expected = loan["principal"] - sum(p["principal_part"] for p in payments)
        if loan_state["remaining_principal"] != expected or expected < 0:
            result.fails.append(_money_row("loans", loan["id"], "remaining_principal", loan_state["remaining_principal"],
                                           expected, "principal − Σ principal parts (not below 0)"))
    stray = conn.execute(
        "SELECT id FROM expenses WHERE expense_category_id = ?", (category_id,)
    ).fetchall() if category_id is not None else []
    for row in stray:  # an expense in the loan category that no loan owns is only a note: the owner may have typed one by hand
        if row["id"] not in linked:
            result.infos.append(f"expense {row['id']} is in the loan category but no loan owns it")
    result.summary = f"{len(loans)} loans, {payment_count} payments"
    return result


# ------------------------------------------------------------------ s. order discounts


def check_order_discounts(conn: sqlite3.Connection, schema: int) -> CheckResult:
    """Section 7: the lines' shares are what the allocation gives and add up to the order discount; a percent gives its amount;
    reasons name an existing preset; none on a consignment sale; the discounts report equals the P&L's discounts."""
    result = CheckResult("s", "Order discounts")
    presets = reason_names(conn)
    items_of: dict[int, list] = defaultdict(list)
    for item in conn.execute("SELECT * FROM order_items ORDER BY id"):
        items_of[item["order_id"]].append(item)
        if item["discount_reason_id"] is not None and item["discount_reason_id"] not in presets:
            result.fails.append(Row("order_items", item["id"], "discount_reason_id", item["discount_reason_id"], "an existing reason"))
    discounted = 0
    for order in conn.execute("SELECT * FROM orders ORDER BY id"):
        amount, bps, items = order["order_discount_amount"], order["order_discount_bps"], items_of[order["id"]]
        discounted += amount > 0
        base = sum(line_net(item) for item in items)
        if not 0 <= amount <= base:
            result.fails.append(Row("orders", order["id"], "order_discount_amount", amount, f"0 .. {base}"))
            continue
        if bps is not None and amount != amount_of(base, None, bps):
            result.fails.append(_money_row("orders", order["id"], "order_discount_amount", amount, amount_of(base, None, bps),
                                           f"{bps} basis points of {base}"))
        if amount == 0 and (bps, order["order_discount_reason_id"], order["order_discount_reason"]) != (None, None, None):
            result.fails.append(Row("orders", order["id"], "order_discount", "a percent or a reason", None, note="no discount amount"))
        if order["order_discount_reason_id"] is not None and order["order_discount_reason_id"] not in presets:
            result.fails.append(Row("orders", order["id"], "order_discount_reason_id", order["order_discount_reason_id"],
                                    "an existing reason"))
        if amount and order["channel"] == "CONSIGNMENT":
            result.fails.append(Row("orders", order["id"], "order_discount_amount", amount, 0, amount, "a consignment sale"))
        shares = sum(item["order_discount_share"] for item in items)
        if shares != amount:
            result.fails.append(_money_row("orders", order["id"], "sum of the lines' shares", shares, amount, "the order discount"))
        for item, share in zip(items, allocate(amount, [line_net(item) for item in items])):
            if item["order_discount_share"] != share:
                result.fails.append(_money_row("order_items", item["id"], "order_discount_share", item["order_discount_share"],
                                               share, f"the allocation of order {order['id']}"))
            if line_revenue(item) < 0 or item["order_discount_share"] < 0:
                result.fails.append(Row("order_items", item["id"], "order_discount_share", item["order_discount_share"],
                                        f"0 .. {line_net(item)}"))
    pnl, report = get_profit_and_loss(conn), get_discount_report(conn)
    for field, stored in (("line_amount", pnl["customer_line_discounts"]), ("order_amount", pnl["customer_order_discounts"])):
        for label, total in (("total", report[field]), ("sum of reasons", sum(r[field] for r in report["reasons"])),
                             ("sum of months", sum(m[field] for m in report["months"]))):
            if total != stored:
                result.fails.append(_money_row("discounts report", label, field, total, stored, "the P&L's customer discounts"))
    net = pnl["product_sales_gross"] - pnl["customer_line_discounts"] - pnl["customer_order_discounts"]
    if net != pnl["product_sales_revenue"]:
        result.fails.append(_money_row("profit_and_loss", "all time", "gross - discounts", net, pnl["product_sales_revenue"],
                                       "product_sales_revenue"))
    result.summary = f"{discounted} orders with an order discount"
    return result


# ------------------------------------------------------------------ t. orders of the web shop


def check_sazito_orders(conn: sqlite3.Connection, schema: int) -> CheckResult:
    """Section 29: a confirmed row and its order name each other, one order per number, and the stored fingerprints are those of the
    stored versions. Amounts are not compared: an order may be edited after the confirmation."""
    result = CheckResult("t", "Sazito orders")
    orders = {row["id"]: row for row in conn.execute("SELECT id, channel, status, sazito_order_number FROM orders")}
    rows = conn.execute("SELECT * FROM sazito_orders ORDER BY sazito_id").fetchall()
    confirmed = {row["order_id"]: row for row in rows if row["state"] == "CONFIRMED"}
    for row in rows:
        for version, stored in ((row["snapshot"], row["fingerprint"]), (row["decided_snapshot"], row["decided_fingerprint"])):
            if version is None:
                continue
            snapshot = json.loads(version)
            if fingerprint(snapshot) != stored or dump(snapshot) != version:
                result.fails.append(Row("sazito_orders", row["sazito_id"], "fingerprint", stored, fingerprint(snapshot)))
        if row["state"] == "CONFIRMED":
            number = orders[row["order_id"]]["sazito_order_number"] if row["order_id"] in orders else None
            if number != row["order_number"]:
                result.fails.append(Row("sazito_orders", row["sazito_id"], "order_number", row["order_number"], number,
                                        note=f"the number on order {row['order_id']}"))
    for order in orders.values():
        if order["sazito_order_number"] is None:
            continue
        if order["channel"] != "WEBSITE":
            result.fails.append(Row("orders", order["id"], "channel", order["channel"], "WEBSITE", note="it has a Sazito number"))
        if order["status"] != "VOIDED" and order["id"] not in confirmed:
            result.fails.append(Row("orders", order["id"], "sazito_order_number", order["sazito_order_number"], "a confirmed Sazito order"))
    waiting = sum(row["state"] == "NEW" for row in rows)
    result.summary = f"{len(rows)} Sazito orders, {len(confirmed)} with an order, {waiting} waiting for a decision"
    return result


@dataclass(frozen=True)
class Check:
    key: str
    name: str
    min_schema: int
    run: Callable[[sqlite3.Connection, int], CheckResult]
    why: str


CHECKS = [
    Check("a", "Database health", 0, check_database_health, ""),
    Check("b", "Settlements", 9, check_settlements, "money is stored in Rial from migration 009"),
    Check("c", "Orders", 10, check_orders, "the fee rule has fee_cap from migration 010"),
    Check("d1", "Stock vs movement history", 3, check_stock_replay, "stock movements are complete from migration 003"),
    Check("d2", "Stock movements vs purchases and production batches", 3, check_stock_documents, "stock movements are complete from migration 003"),
    Check("d3", "Stock movements per order (SALE / RETURN / PACKAGING)", 0, check_stock_orders, ""),
    Check("d4", "Service waste", 3, check_service_waste, "stock movements are complete from migration 003"),
    Check("e", "Unit costs vs purchases and production batches", 9, check_costs, "money is stored in Rial from migration 009"),
    Check("f", "Invoice numbers", 3, check_invoice_numbers, "invoice counters exist from migration 003"),
    Check("g", "Partner distributions", 9, check_distributions, "money is stored in Rial from migration 009"),
    Check("h", "Name collisions", 13, check_name_collisions, "name_key exists from migration 013"),
    Check("i", "Voided orders and corrections", 14, check_voided_orders, "VOIDED exists from migration 014"),
    Check("j", "Supplier payables", 16, check_supplier_payables, "supplier payments are per purchase invoice from migration 016"),
    Check("k", "Cancelled and corrected purchases", 16, check_cancelled_purchases, "purchase invoices exist from migration 016"),
    Check("l", "Order lots and edits", 14, check_order_lots, "frozen costs on order movements and VOIDED exist from migration 014"),    Check("m", "Consignments", 17, check_consignments, "consignments exist from migration 017"),
    Check("n", "Orders waiting for materials", 18, check_awaiting_orders, "ordered_at exists from migration 018"),
    Check("o", "Distributable profit (cash basis)", 19, check_cash_profit, "its figures subtract the withdrawals of migration 019"),
    Check("p", "Partner money", 19, check_partner_money, "withdrawals, share sets and closings exist from migration 019"),
    Check("q", "Money position", 20, check_money_position, "has and owes include loans from migration 020"),
    Check("r", "Loans", 20, check_loans, "loans exist from migration 020"),
    Check("s", "Order discounts", 21, check_order_discounts, "order discounts exist from migration 021"),
    Check("t", "Sazito orders", 24, check_sazito_orders, "Sazito orders exist from migration 024"),
]


def run_checks(conn: sqlite3.Connection, schema: int) -> list[CheckResult]:
    results = []
    for check in CHECKS:
        if schema < check.min_schema:
            result = CheckResult(check.key, check.name)
            result.skipped = f"needs migration {check.min_schema:03d} ({check.why}); the database is at {schema:03d}"
        else:
            try:
                result = check.run(conn, schema)
            except Exception as exc:  # a check that cannot run must not hide the others
                result = CheckResult(check.key, check.name)
                result.error = f"{type(exc).__name__}: {exc}"
        results.append(result)
    return results
