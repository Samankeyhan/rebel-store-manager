"""The money position (accounting-rules section 26): stock at cost on a day, payables on a day, the bank balance of an ended
month, has / owes / worth and the explanation of how worth moved, the reminder, each partner's share of the profit still to
come (section 11), and integrity check q. Fictional data worked out by hand; "today" is 8 December 2026 (17 Azar 1405).
Month edges are Tehran time: the end of Aban 1405 is 2026-11-21 23:59 local = 20:29 UTC, 1 Azar 00:00 local = 20:30 UTC."""

from datetime import date

import pytest
from fastapi.testclient import TestClient

import db.bank_balances
import db.cash_profit
import db.distributions
import db.orders
import db.partner_shares
import db.timeutil
from api.main import app
from db.adjustments import record_stock_adjustment
from db.bank_balances import list_bank_balances, list_bank_months, missing_last_month, save_bank_balance
from db.errors import ConflictError, ErrorCode, ValidationError
from db.expenses import add_expense, add_expense_category
from db.materials import add_material
from db.money_position import get_money_position
from db.orders import record_order
from db.partner_balances import get_profit_to_come_shares
from db.partner_money import movement_totals, record_partner_movement
from db.partner_shares import set_partner_shares
from db.partners import add_partner
from db.products import add_product
from db.purchases import record_material_purchase
from db.purchase_cancel import cancel_purchase
from db.stock_value import stock_value_as_of
from db.suppliers import add_supplier
from db.supplier_payments import payables_as_of, payables_outstanding, record_supplier_payment
from tests.helpers import cat, sale_method, stocked_product
from tests.test_cash_profit import shop  # noqa: F401  (a fixture)
from tools.integrity_check.checks import run_checks

TODAY = date(2026, 12, 8)
SHAHRIVAR, MEHR, ABAN, AZAR = (1405, 6), (1405, 7), (1405, 8), (1405, 9)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    for module in (db.bank_balances, db.cash_profit, db.distributions, db.orders, db.partner_shares, db.timeutil):
        monkeypatch.setattr(module, "today_local", lambda conn=None: TODAY)


def _movement(conn, kind, item_id, quantity, moment, item_type="PRODUCT"):
    conn.execute(
        "INSERT INTO stock_movements (item_type, item_id, quantity_change, reason, movement_date) VALUES (?, ?, ?, 'ADJUSTMENT', ?)",
        (item_type, item_id, quantity, moment),
    )
    conn.commit()


def _unit(conn, name, stock, cost):
    product = add_product(conn, name, cat(conn), 3000, 2000)
    conn.execute("UPDATE products SET current_stock = ?, unit_cost = ? WHERE id = ?", (stock, cost, product))
    conn.commit()
    return product


# ------------------------------------------------------------------ stock at cost


def test_stock_at_cost_is_products_with_a_cost_and_stock_materials(test_db):
    conn = test_db
    _unit(conn, "A", 10, 400)                                      # 4 000
    inactive = _unit(conn, "B", 1, 100)                            # 100: an inactive product with stock still counts
    conn.execute("UPDATE products SET is_active = 0 WHERE id = ?", (inactive,))
    no_cost = add_product(conn, "C", cat(conn), 3000, 2000)        # stock but no cost yet: counted apart, not valued
    conn.execute("UPDATE products SET current_stock = 5 WHERE id = ?", (no_cost,))
    _unit(conn, "D", 0, 900)                                       # no stock: nothing
    add_material(conn, "paper", "STOCK", 1000, initial_stock=2.5)  # 2 500
    add_material(conn, "box", "STOCK", 300, initial_stock=3)       # 900 (packaging is a stock material too)
    add_material(conn, "design", "SERVICE", 5000)                  # a service has no stock
    conn.commit()
    assert stock_value_as_of(conn, "2026-12-08") == {
        "day": "2026-12-08",
        "materials": {"item_count": 2, "value": 3400},
        "products": {"item_count": 2, "value": 4100, "without_cost_count": 1},
        "total": 7500,
    }


def test_stock_on_a_past_day_takes_back_the_later_movements_with_the_tehran_edge(test_db):
    conn = test_db
    product = _unit(conn, "A", 10, 400)
    # 20:29 UTC is 23:59 on 30 Aban (2026-11-21) in Tehran: inside the day; 20:31 UTC is already 1 Azar
    _movement(conn, "ADJUSTMENT", product, -3, "2026-11-21 20:29:00")
    _movement(conn, "ADJUSTMENT", product, -2, "2026-11-21 20:31:00")
    assert stock_value_as_of(conn, "2026-11-21")["products"]["value"] == 12 * 400
    assert stock_value_as_of(conn, "2026-11-22")["products"]["value"] == 10 * 400
    assert stock_value_as_of(conn, "2026-11-20")["products"]["value"] == 15 * 400


def test_a_real_quantity_is_exact_to_the_day(test_db):
    conn = test_db
    material = add_material(conn, "paper", "STOCK", 1000, initial_stock=0)
    # 0.1 + 0.2 is 0.30000000000000004 in binary floating point; the stock is exactly what the movements add up to
    conn.execute("UPDATE materials SET current_stock = 0.30000000000000004 WHERE id = ?", (material,))
    _movement(conn, "ADJUSTMENT", material, 0.1, "2026-12-01 08:00:00", "MATERIAL")
    _movement(conn, "ADJUSTMENT", material, 0.2, "2026-12-02 08:00:00", "MATERIAL")
    assert stock_value_as_of(conn, "2026-11-30")["materials"] == {"item_count": 0, "value": 0}
    assert stock_value_as_of(conn, "2026-12-01")["materials"] == {"item_count": 1, "value": 100}   # 0.1 × 1000
    assert stock_value_as_of(conn, "2026-12-02")["materials"]["value"] == 300


# ------------------------------------------------------------------ payables on a day


def test_payables_on_a_day(test_db):
    conn = test_db
    supplier = add_supplier(conn, "Paper Co")
    paper = add_material(conn, "paper", "STOCK", 1000, initial_stock=0)
    record_material_purchase(conn, paper, 5, 5000, supplier_id=supplier, purchase_date="2026-11-03", payment={"mode": "NONE"})
    record_material_purchase(conn, paper, 2, 2000, supplier_id=supplier, purchase_date="2026-11-10", payment={"mode": "NONE"})
    record_supplier_payment(conn, supplier, "2026-11-12", 4000, "CASH")      # oldest first: 4 000 of the first purchase
    record_supplier_payment(conn, supplier, "2026-11-21", 1500, "CASH")      # 1 000 more of it, 500 of the second
    owed = lambda day: payables_as_of(conn, day)
    assert [owed(d) for d in ("2026-11-02", "2026-11-03", "2026-11-09", "2026-11-10", "2026-11-11", "2026-11-12", "2026-11-20", "2026-11-21")] == [
        0, 5000, 5000, 7000, 7000, 3000, 3000, 1500]
    assert owed("2026-12-08") == payables_outstanding(conn) == 1500


def test_a_cancelled_purchase_owes_nothing_on_any_day(test_db):
    conn = test_db
    supplier = add_supplier(conn, "Paper Co")
    paper = add_material(conn, "paper", "STOCK", 1000, initial_stock=0)
    line = record_material_purchase(conn, paper, 5, 5000, supplier_id=supplier, purchase_date="2026-11-03", payment={"mode": "NONE"})
    invoice = conn.execute("SELECT purchase_invoice_id FROM material_purchases WHERE id = ?", (line,)).fetchone()[0]
    cancel_purchase(conn, invoice, "entered twice")
    assert payables_as_of(conn, "2026-11-10") == 0 == payables_outstanding(conn)


# ------------------------------------------------------------------ bank balances


def test_a_bank_balance_is_for_an_ended_month_and_freezes_the_stock_once(test_db):
    conn = test_db
    product = _unit(conn, "A", 10, 400)
    for month in (AZAR, (1405, 10)):     # this month, a month that has not started
        with pytest.raises(ConflictError) as refused:
            save_bank_balance(conn, *month, 1000)
        assert refused.value.code == ErrorCode.BANK_MONTH_NOT_ENDED
        assert refused.value.details["month_end"] == ("2026-12-21" if month == AZAR else "2027-01-20")
    with pytest.raises(ValidationError):
        save_bank_balance(conn, *ABAN, -1)
    with pytest.raises(ValidationError):
        save_bank_balance(conn, 1405, 13, 1000)

    first = save_bank_balance(conn, *ABAN, 5000, "sample")
    (entry,) = list_bank_balances(conn)
    assert (entry["balance_day"], entry["amount"], entry["note"]) == ("2026-11-21", 5000, "sample")
    assert (entry["materials_value_at_cost"], entry["products_value_at_cost"], entry["stock_value_at_cost"]) == (0, 4000, 4000)

    conn.execute("UPDATE products SET unit_cost = 800 WHERE id = ?", (product,))       # a later cost change
    again = save_bank_balance(conn, *ABAN, 6000, None)
    (entry,) = list_bank_balances(conn)
    assert again == first
    assert (entry["amount"], entry["note"], entry["stock_value_at_cost"]) == (6000, None, 4000)     # stock value kept
    save_bank_balance(conn, *MEHR, 100)
    assert [e["stock_value_at_cost"] for e in list_bank_balances(conn)] == [8000, 4000]            # a new month: today's costs


def test_the_months_list_and_the_reminder(test_db, monkeypatch):
    conn = test_db
    assert list_bank_months(conn) == [] and missing_last_month(conn) is None      # an empty shop: nothing to remind about
    product = stocked_product(conn)
    record_order(conn, "IN_PERSON", [{"product_id": product, "quantity": 1, "unit_price": 3000}],
                 payment_method_id=sale_method(conn), packaging_kit_id=None, status="PAID", order_date="2026-10-01")
    months = list_bank_months(conn)
    assert [(m["jalali_year"], m["jalali_month"], m["balance_day"], m["entry"]) for m in months] == [
        (1405, 7, "2026-10-22", None), (1405, 8, "2026-11-21", None)]
    # listed from the month of the first activity (Mehr here); the reminder is for the month that just ended
    assert missing_last_month(conn) == {"jalali_year": 1405, "jalali_month": 8, "balance_day": "2026-11-21"}
    save_bank_balance(conn, *ABAN, 1000)
    assert missing_last_month(conn) is None
    assert list_bank_months(conn)[-1]["entry"]["amount"] == 1000

    # on 30 Aban the month that just ended is Mehr, on 1 Azar it is Aban
    for today, expected in (("2026-11-21", (1405, 7)), ("2026-11-22", (1405, 8))):
        for module in (db.bank_balances, db.timeutil):
            monkeypatch.setattr(module, "today_local", lambda conn=None, d=date.fromisoformat(today): d)
        assert db.bank_balances.last_ended_month(conn) == expected


# ------------------------------------------------------------------ has, owes, worth


@pytest.fixture
def clean(test_db):
    """A shop whose books are exact: 10 units at 400 in stock at the end of Mehr; in Aban one unit sold for 3000 paid
    at once, an expense of 100, a withdrawal of 500, and 5 sheets of paper (1000 each) bought on credit."""
    conn = test_db
    product = stocked_product(conn, "LP", stock=10, unit_cost=400)
    paper = add_material(conn, "paper", "STOCK", 1000, initial_stock=0)
    supplier = add_supplier(conn, "Paper Co")
    partner = add_partner(conn, "Ali", 100)
    sale = record_order(conn, "IN_PERSON", [{"product_id": product, "quantity": 1, "unit_price": 3000}],
                        payment_method_id=sale_method(conn), packaging_kit_id=None, status="PAID", order_date="2026-10-27")
    # a sale's stock movement is stamped with the moment it was recorded; here that is the day of the sale
    conn.execute("UPDATE stock_movements SET movement_date = '2026-10-27 08:00:00' WHERE reference_order_id = ?", (sale,))
    add_expense(conn, add_expense_category(conn, "rent"), 100, expense_date="2026-11-02")
    record_material_purchase(conn, paper, 5, 5000, supplier_id=supplier, purchase_date="2026-11-03", payment={"mode": "NONE"})
    record_partner_movement(conn, partner, "WITHDRAWAL", 500, "2026-11-10")
    return conn, {"product": product, "paper": paper, "supplier": supplier, "partner": partner}


def _rows(conn):
    return {(r["jalali_year"], r["jalali_month"]): r for r in get_money_position(conn)["rows"]}


def test_worth_and_its_explanation(clean):
    conn, _ = clean
    save_bank_balance(conn, *MEHR, 100000, "sample")
    save_bank_balance(conn, *ABAN, 102400, "sample")     # 100 000 + 3 000 sold − 100 expense − 500 withdrawn
    rows = _rows(conn)

    mehr = rows[MEHR]
    assert (mehr["bank_balance"], mehr["stock_at_cost"], mehr["to_come_cash"], mehr["goods_out_at_cost"]) == (100000, 4000, 0, 0)
    assert (mehr["has"], mehr["payables"], mehr["advances"], mehr["owes"], mehr["worth"]) == (104000, 0, 0, 0, 104000)
    assert mehr["change"] is None

    aban = rows[ABAN]
    # stock: 9 units of the LP (3 600) and 5 sheets of paper (5 000); the paper is owed to the supplier
    assert (aban["stock_materials_at_cost"], aban["stock_products_at_cost"], aban["stock_at_cost"]) == (5000, 3600, 8600)
    assert (aban["has"], aban["payables"], aban["owes"], aban["worth"]) == (102400 + 8600, 5000, 5000, 106000)
    assert aban["change"] == {
        "previous_balance_day": "2026-10-22", "previous_worth": 104000, "change": 2000,
        "accrual_net_profit": 2500,           # 3 000 − 400 cost − 100 expense
        "settlement_differences": 0, "withdrawn": 500, "deposited": 0,
        "expected": 2000, "unexplained": 0,
        "loan_received": 0, "loan_principal_repaid": 0, "loan_interest_and_fees": 0,
        "distributable_profit": 2500, "net_withdrawn": 500, "withdrawn_over_profit": -2000,
    }
    results = {r.key: r for r in run_checks(conn, 20)}
    assert results["q"].status == "PASS", results["q"].fails


def test_money_spent_without_being_recorded_is_unexplained(clean):
    conn, _ = clean
    save_bank_balance(conn, *MEHR, 100000)
    save_bank_balance(conn, *ABAN, 102100)       # 300 less in the bank than the books say
    change = _rows(conn)[ABAN]["change"]
    assert (change["change"], change["expected"], change["unexplained"]) == (1700, 2000, -300)


def test_a_deposit_and_paying_a_supplier_change_nothing_but_the_bank(clean):
    conn, ids = clean
    record_partner_movement(conn, ids["partner"], "DEPOSIT", 200, "2026-11-15")
    record_supplier_payment(conn, ids["supplier"], "2026-11-16", 2000, "CASH")     # bank −2 000, payables −2 000
    save_bank_balance(conn, *MEHR, 100000)
    save_bank_balance(conn, *ABAN, 100000 + 3000 - 100 - 500 + 200 - 2000)
    aban = _rows(conn)[ABAN]
    assert (aban["payables"], aban["worth"]) == (3000, 106200)
    assert (aban["change"]["withdrawn"], aban["change"]["deposited"], aban["change"]["expected"], aban["change"]["unexplained"]) == (
        500, 200, 2200, 0)
    assert aban["change"]["net_withdrawn"] == 300 and aban["change"]["withdrawn_over_profit"] == 300 - 2500


def test_a_span_over_a_month_without_a_balance(clean):
    conn, _ = clean
    save_bank_balance(conn, *SHAHRIVAR, 100000)       # Mehr has none: the span is 1 Mehr .. 30 Aban
    save_bank_balance(conn, *ABAN, 102400)
    aban = _rows(conn)[ABAN]
    assert aban["change"]["previous_balance_day"] == "2026-09-22"
    assert (aban["change"]["change"], aban["change"]["expected"], aban["change"]["unexplained"]) == (2000, 2000, 0)


def test_the_frozen_stock_value_does_not_follow_later_cost_changes(clean):
    conn, ids = clean
    save_bank_balance(conn, *MEHR, 100000)
    conn.execute("UPDATE products SET unit_cost = 800 WHERE id = ?", (ids["product"],))
    save_bank_balance(conn, *ABAN, 102400)
    rows = _rows(conn)
    assert rows[MEHR]["stock_products_at_cost"] == 4000
    assert rows[ABAN]["stock_products_at_cost"] == 7200
    save_bank_balance(conn, *MEHR, 100500)           # changing the amount keeps the 4 000
    assert _rows(conn)[MEHR]["stock_products_at_cost"] == 4000 and _rows(conn)[MEHR]["worth"] == 104500


def test_receivables_goods_out_and_advances(shop):  # noqa: F811
    conn, ids = shop
    save_bank_balance(conn, *ABAN, 7777)
    row = _rows(conn)[ABAN]
    # figures of test_money_to_come as of 30 Aban: 16 940 to come (nothing waiting without profit), 7 units out at cost
    # 2 800, 3 000 received for the waiting order, no supplier debt
    assert (row["to_come_cash"], row["to_come_unknown_cash"], row["goods_out_at_cost"]) == (16940, 0, 2800)
    assert (row["advances"], row["payables"], row["owes"]) == (3000, 0, 3000)
    assert row["has"] - row["owes"] == row["worth"]
    assert row["has"] == 7777 + 16940 + row["stock_at_cost"] + 2800


def test_an_order_not_yet_made_is_not_a_receivable(shop):  # noqa: F811
    conn, ids = shop
    scarce = conn.execute("SELECT id FROM products WHERE name = 'کالای ناموجود'").fetchone()[0]
    conn.execute("UPDATE products SET current_stock = 0 WHERE id = ?", (scarce,))
    conn.commit()
    from tests.test_cash_profit import _sell
    _sell(conn, scarce, ids["gateway"], "2026-11-16", awaiting_materials=True)      # paid at the gateway, not made
    save_bank_balance(conn, *ABAN, 1000)
    row = _rows(conn)[ABAN]
    assert row["to_come_unknown_cash"] == 2970
    assert row["to_come_cash"] == 16940           # the order's 2 970 is taken out of the 19 910 the to-come total shows


def test_check_q_names_a_bank_balance_on_the_wrong_day(clean):
    conn, _ = clean
    save_bank_balance(conn, *ABAN, 1000)
    conn.execute("UPDATE bank_balances SET balance_day = '2026-11-20'")
    result = next(r for r in run_checks(conn, 20) if r.key == "q")
    assert result.status == "FAIL" and result.fails[0].field == "balance_day"


# ------------------------------------------------------------------ the profit still to come, per partner


def test_each_partners_share_of_the_profit_to_come(shop):  # noqa: F811
    conn, _ = shop
    ali, sara = add_partner(conn, "Ali", 60), add_partner(conn, "Sara", 40)
    set_partner_shares(conn, *AZAR, [{"partner_id": ali, "basis_points": 6000}, {"partner_id": sara, "basis_points": 4000}])
    report = get_profit_to_come_shares(conn)
    # the profit still to come today is 7 841 (test_money_to_come): 60% = 4 704.6 → 4 705, 40% = 3 136.4 → 3 136
    assert (report["as_of"], report["profit_to_come"], report["has_share_set"]) == ("2026-12-08", 7841, 1)
    assert {p["name"]: (p["share_bp"], p["amount"]) for p in report["partners"]} == {"Ali": (6000, 4705), "Sara": (4000, 3136)}

    # a partner who is not in the set in force this month has no share of it
    add_partner(conn, "Carol", 1)
    assert {p["name"]: p["amount"] for p in get_profit_to_come_shares(conn)["partners"]}["Carol"] == 0
    balances_before = [p["balance"] for p in __import__("db.partner_balances", fromlist=["x"]).get_partner_balances(conn)["partners"]]
    get_profit_to_come_shares(conn)
    assert balances_before == [p["balance"] for p in __import__("db.partner_balances", fromlist=["x"]).get_partner_balances(conn)["partners"]]


def test_a_partner_who_left_keeps_the_share_they_held_in_the_gap_line(shop):  # noqa: F811
    conn, _ = shop
    ali, sara = add_partner(conn, "Ali", 60), add_partner(conn, "Sara", 40)
    set_partner_shares(conn, *ABAN, [{"partner_id": ali, "basis_points": 6000}, {"partner_id": sara, "basis_points": 4000}])
    # from this month Ali alone: Sara is out of the set in force, but the gap line shows what she held (40% of 7 841)
    set_partner_shares(conn, *AZAR, [{"partner_id": ali, "basis_points": 10000}])
    report = {p["name"]: p for p in get_profit_to_come_shares(conn)["partners"]}
    assert (report["Sara"]["share_bp"], report["Sara"]["amount"]) == (0, 0)
    assert (report["Sara"]["last_share_bp"], report["Sara"]["last_amount"]) == (4000, 3136)
    assert (report["Ali"]["share_bp"], report["Ali"]["amount"]) == (10000, 7841)
    assert (report["Ali"]["last_share_bp"], report["Ali"]["last_amount"]) == (10000, 7841)


def test_no_share_set_gives_nobody_a_share(shop):  # noqa: F811
    conn, _ = shop
    add_partner(conn, "Ali", 100)
    report = get_profit_to_come_shares(conn)
    assert report["has_share_set"] == 0 and all(p["amount"] == 0 and p["share_bp"] == 0 for p in report["partners"])


# ------------------------------------------------------------------ movement totals


def test_movement_totals_follow_local_days(clean):
    conn, ids = clean
    record_partner_movement(conn, ids["partner"], "DEPOSIT", 200, "2026-11-15")
    assert movement_totals(conn, "2026-11-10", "2026-11-14") == {"withdrawn": 500, "deposited": 0}
    assert movement_totals(conn, "2026-11-11", "2026-11-15") == {"withdrawn": 0, "deposited": 200}
    assert movement_totals(conn, "2026-11-01", "2026-12-08") == {"withdrawn": 500, "deposited": 200}


# ------------------------------------------------------------------ the API


def test_the_api(clean, monkeypatch):
    conn, _ = clean
    monkeypatch.setenv("REBEL_DB", conn.execute("PRAGMA database_list").fetchone()["file"])
    with TestClient(app) as client:
        first = client.get("/bank-balances").json()
        assert first["missing_month"] == {"jalali_year": 1405, "jalali_month": 8, "balance_day": "2026-11-21"}
        assert [m["entry"] for m in first["months"]] == [None]

        refused = client.put("/bank-balances/1405/9", json={"amount": 5})
        assert refused.status_code == 409 and refused.json()["error"]["code"] == "BANK_MONTH_NOT_ENDED"
        assert client.put("/bank-balances/1405/8", json={"amount": -5}).status_code == 422
        assert client.put("/bank-balances/1405/8", json={"amount": "5"}).status_code == 422

        saved = client.put("/bank-balances/1405/7", json={"amount": 100000, "note": "sample"})
        assert saved.status_code == 200 and saved.json()["amount"] == 100000 and saved.json()["balance_day"] == "2026-10-22"
        client.put("/bank-balances/1405/8", json={"amount": 102400})
        assert client.get("/bank-balances").json()["missing_month"] is None

        position = client.get("/reports/money-position").json()
        assert [r["worth"] for r in position["rows"]] == [104000, 106000]
        assert position["rows"][0]["change"] is None and position["rows"][1]["change"]["unexplained"] == 0

        shares = client.get("/partners/profit-to-come")
        assert shares.status_code == 200 and shares.json()["has_share_set"] == 0
