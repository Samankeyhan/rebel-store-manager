"""A test shop with every kind of data the go-live reset has to clear or keep (fictional names only)."""

import sqlite3

from db.jalali import to_jalali
from db.partner_money import record_partner_movement
from db.partner_shares import set_partner_shares
from db.expenses import add_expense, add_expense_category
from db.materials import add_material
from db.orders import record_order
from db.packaging import add_kit_item, create_kit
from db.partners import add_partner, list_partners
from db.payment_methods import add_payment_method
from db.postage import record_postage_batch
from db.production import run_production_batch
from db.products import add_product
from db.purchases import record_material_purchase, record_product_purchase
from db.recipes import add_recipe_item
from db.settlements import record_settlement
from db.suppliers import add_supplier
from db.timeutil import today_local
from tests.helpers import cat, old_payout


def build_shop(conn: sqlite3.Connection) -> dict:
    """Setup data (kept) and test transactions (cleared), including the DigiPay / digipay duplicate."""
    ids: dict = {}
    ids["supplier"] = add_supplier(conn, "Test Supplier")
    ids["partner_a"] = add_partner(conn, "Partner A", 60)
    ids["partner_b"] = add_partner(conn, "Partner B", 40)
    ids["expense_category"] = add_expense_category(conn, "Courier")

    ids["paper"] = add_material(conn, "Paper", "STOCK", 1000, initial_stock=50)
    ids["ink"] = add_material(conn, "Ink", "STOCK", 2000, initial_stock=10)
    ids["labour"] = add_material(conn, "Labour", "SERVICE", 5000)
    ids["kit"] = create_kit(conn, "Box")
    add_kit_item(conn, ids["kit"], ids["paper"], 1)

    ids["lp"] = add_product(conn, "Test LP", cat(conn, "VINYL"), 3000000, 2000000)
    ids["shirt"] = add_product(conn, "Test Shirt", cat(conn, "OTHER"), 1000000, 800000)
    ids["made"] = add_product(conn, "Made To Order", cat(conn, "OTHER"), 900000, 700000)
    add_recipe_item(conn, ids["lp"], ids["paper"], 2)
    add_recipe_item(conn, ids["lp"], ids["labour"], 1, "PER_BATCH")
    add_recipe_item(conn, ids["made"], ids["ink"], 1)
    conn.execute("UPDATE products SET made_to_order = 1 WHERE id = ?", (ids["made"],))
    conn.execute("UPDATE products SET current_stock = 20, unit_cost = 300000 WHERE id = ?", (ids["shirt"],))

    # the same payment method typed twice: neither has a name_key, as in the real database
    ids["zarinpal"] = add_payment_method(conn, "ZarinPal", "DAYS_AFTER", 1, fee_bps=50, fee_fixed=5000)
    ids["digipay"] = add_payment_method(conn, "DigiPay", "DAY_OF_NEXT_MONTH", 7, fee_bps=1300)
    ids["card"] = add_payment_method(conn, "Card to card", "IMMEDIATE")
    conn.execute("UPDATE payment_methods SET name_key = NULL WHERE id = ?", (ids["digipay"],))
    cursor = conn.execute(
        "INSERT INTO payment_methods (name, fee_bps, fee_fixed, settlement_rule) VALUES ('digipay', 0, 0, 'IMMEDIATE')"
    )
    ids["digipay_dup"] = cursor.lastrowid
    conn.execute("UPDATE channel_settings SET default_payment_method_id = ? WHERE channel = 'WEBSITE'", (ids["digipay_dup"],))

    # transactions
    record_material_purchase(conn, ids["paper"], 20, 30000, supplier_id=ids["supplier"])
    record_product_purchase(conn, ids["shirt"], 5, 2000000, supplier_id=ids["supplier"])
    run_production_batch(conn, ids["lp"], 5)
    day = today_local(conn).isoformat()
    ids["orders"] = [
        record_order(conn, "WEBSITE", [{"product_id": ids["shirt"], "quantity": 2, "unit_price": 1000000}], payment_method_id=ids["zarinpal"],
                     status="PAID"),
        record_order(conn, "WEBSITE", [{"product_id": ids["lp"], "quantity": 1, "unit_price": 3000000}], payment_method_id=ids["digipay_dup"],
                     status="PAID"),
        record_order(conn, "IN_PERSON", [{"product_id": ids["made"], "quantity": 1, "unit_price": 900000}], status="COMPLETED", payment_method_id=ids["card"]),
    ]
    ids["settlement"] = record_settlement(conn, ids["zarinpal"], day, 100, order_ids=[ids["orders"][0]])
    add_expense(conn, ids["expense_category"], 400000, "courier", day)
    record_postage_batch(conn, 1000000, 3, day)
    ids["distribution"] = old_payout(conn, day, day, 1000)
    set_partner_shares(conn, *to_jalali(today_local(conn))[:2],
                       [{"partner_id": p["id"], "basis_points": round(p["current_percentage"] * 100)}
                        for p in list_partners(conn)])
    record_partner_movement(conn, list_partners(conn)[0]["id"], "DEPOSIT", 500, day)
    conn.execute("INSERT INTO bank_balances (jalali_year, jalali_month, balance_day, amount, materials_value_at_cost, "
                 "products_value_at_cost, stock_valued_at) VALUES (1405, 6, '2026-09-22', 1000, 0, 0, '2026-09-23 08:00:00')")
    from db.loans import create_loan, record_payment

    loan_id = create_loan(conn, "Fictional Bank", day, 6_000_000, 6, 1_100_000, day, upfront_fee=10_000)
    record_payment(conn, loan_id, day)
    return ids


def add_consignment_data(conn: sqlite3.Connection, ids: dict) -> dict:
    """A consignee, a hand-over with a return, one reported sale (a CONSIGNMENT order written as the sold-record build
    will write it) and a payment allocated to it, so every consignment table holds a row the reset must clear or keep."""
    from db.consignees import add_consignee
    from db.consignments import get_handover, record_consignment_return, record_handover

    ids["consignee"] = add_consignee(conn, "Test Consignee", default_discount_bps=3000)
    ids["handover"] = record_handover(conn, ids["consignee"], [{"product_id": ids["shirt"], "quantity": 4}])
    line = get_handover(conn, ids["handover"])["lines"][0]
    record_consignment_return(conn, ids["consignee"], [{"consignment_line_id": line["id"], "quantity": 1}])
    order_id = conn.execute(
        "INSERT INTO orders (status, channel, consignee_id) VALUES ('PENDING', 'CONSIGNMENT', ?)", (ids["consignee"],)
    ).lastrowid
    conn.execute(
        "INSERT INTO order_items (order_id, product_id, quantity, list_price, discount_amount, unit_price, unit_cost_at_time, "
        "consignment_line_id) VALUES (?, ?, 2, ?, ?, ?, ?, ?)",
        (order_id, ids["shirt"], 2 * line["list_unit_price"], 2 * (line["list_unit_price"] - line["unit_price"]),
         line["unit_price"], line["unit_cost"], line["id"]),
    )
    payment = conn.execute(
        "INSERT INTO consignee_payments (consignee_id, payment_date, amount, method) VALUES (?, '2026-10-05', ?, 'CASH')",
        (ids["consignee"], line["unit_price"]),
    ).lastrowid
    conn.execute(
        "INSERT INTO consignee_payment_allocations (payment_id, order_id, amount) VALUES (?, ?, ?)",
        (payment, order_id, line["unit_price"]),
    )
    ids["consignment_order"] = order_id
    return ids


def dump(conn: sqlite3.Connection, tables: list[str]) -> dict:
    return {t: [tuple(r) for r in conn.execute(f'SELECT * FROM "{t}" ORDER BY 1')] for t in tables}


def db_file(conn: sqlite3.Connection) -> str:
    return next(row["file"] for row in conn.execute("PRAGMA database_list") if row["name"] == "main")
