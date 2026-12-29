"""Integrity check m (consignments, accounting-rules sections 18 and 24) and the CON numbers of check f: a shop with a
hand-over, a return and a cancelled hand-over passes every check, and each corruption is named."""

import pytest

from db.consignees import add_consignee
from db.consignments import (
    cancel_handover,
    get_handover,
    record_consignment_return,
    record_consignment_sale,
    record_handover,
    update_handover,
)
from db.adjustments import record_stock_adjustment
from db.errors import ConflictError, ErrorCode
from db.order_voids import void_order
from db.products import add_product
from tests.helpers import cat
from tests.test_integrity_check import fails, run, writable


def stocked_product(conn, name="Test LP", stock=100, unit_cost=500):
    """A product whose opening stock is a real ADJUSTMENT movement, so the stock replay (check d1) agrees."""
    product = add_product(conn, name, cat(conn, "VINYL"), 3000, 2000)
    record_stock_adjustment(conn, "PRODUCT", product, stock, "ADJUSTMENT", unit_cost=unit_cost)
    return product


@pytest.fixture
def shop(test_db):
    """Hand-over A (4 units, 1 returned) and hand-over B (2 units, cancelled), all stock movements consistent."""
    consignee = add_consignee(test_db, "Fictional Consignee", default_discount_bps=3000)
    product = stocked_product(test_db, stock=20, unit_cost=500)
    a = record_handover(test_db, consignee, [{"product_id": product, "quantity": 4}], handover_date="2026-10-10")
    line = get_handover(test_db, a)["lines"][0]["id"]
    (return_id,) = record_consignment_return(test_db, consignee, [{"consignment_line_id": line, "quantity": 1}])
    b = record_handover(test_db, consignee, [{"product_id": product, "quantity": 2}], handover_date="2026-10-12")
    cancel_handover(test_db, b, "mistake")
    test_db.commit()
    return {"consignee": consignee, "product": product, "a": a, "b": b, "line": line, "return": return_id}


def _movements(test_db, consignment_id, reason):
    return [dict(r) for r in test_db.execute(
        "SELECT * FROM stock_movements WHERE reference_consignment_id = ? AND reason = ? ORDER BY id", (consignment_id, reason))]


def test_a_shop_with_hand_overs_returns_and_a_cancel_passes_every_check(shop, test_db):
    results = run(test_db)
    assert results["m"].status == "PASS", [r.render() for r in results["m"].fails]
    assert results["m"].summary == "2 hand-overs, 2 lines, 1 returns, 4 movements, 0 sales, 0 payments"
    assert {key: r.status for key, r in results.items() if key != "d3"} == {
        key: "PASS" for key in ("a", "b", "c", "d1", "d2", "d4", "e", "f", "g", "h", "i", "j", "k", "l", "m", "n", "o", "p", "q", "r", "s", "t")}


def test_an_empty_shop_passes_check_m(test_db):
    result = run(test_db)["m"]
    assert result.status == "PASS" and result.summary == "0 hand-overs, 0 lines, 0 returns, 0 movements, 0 sales, 0 payments"


def test_units_sold_and_returned_above_the_quantity_fail(shop, test_db):
    raw = writable(test_db)
    order_id = raw.execute(
        "INSERT INTO orders (status, channel, consignee_id) VALUES ('PENDING', 'CONSIGNMENT', ?)", (shop["consignee"],)).lastrowid
    raw.execute(
        "INSERT INTO order_items (order_id, product_id, quantity, list_price, unit_price, unit_cost_at_time, consignment_line_id) "
        "VALUES (?, ?, 4, 8400, 2100, 500, ?)", (order_id, shop["product"], shop["line"]))  # 4 sold + 1 returned > 4
    raw.close()
    rows = fails(run(test_db), "m")
    assert len(rows) == 1 and "sold + returned" in rows[0] and f"id={shop['line']}" in rows[0]


def test_a_cancelled_hand_over_with_a_sale_fails(shop, test_db):
    raw = writable(test_db)
    line_b = raw.execute("SELECT id FROM consignment_lines WHERE consignment_id = ?", (shop["b"],)).fetchone()[0]
    order_id = raw.execute(
        "INSERT INTO orders (status, channel, consignee_id) VALUES ('PENDING', 'CONSIGNMENT', ?)", (shop["consignee"],)).lastrowid
    raw.execute(
        "INSERT INTO order_items (order_id, product_id, quantity, list_price, unit_price, unit_cost_at_time, consignment_line_id) "
        "VALUES (?, ?, 1, 2100, 2100, 500, ?)", (order_id, shop["product"], line_b))
    raw.close()
    rows = fails(run(test_db), "m")
    assert len(rows) == 1 and "sold + returned" in rows[0] and "<= 0" in rows[0]


def test_a_missing_hand_over_movement_is_named(shop, test_db):
    raw = writable(test_db)
    raw.execute("DELETE FROM stock_movements WHERE reference_consignment_id = ? AND reason = 'SALE'", (shop["a"],))
    raw.close()
    rows = fails(run(test_db), "m")
    assert len(rows) == 1 and "SALE units" in rows[0] and f"id={shop['line']}" in rows[0]


def test_a_movement_of_a_product_with_no_line_is_named(shop, test_db):
    other = stocked_product(test_db, name="Other LP", stock=5)
    raw = writable(test_db)
    raw.execute(
        "INSERT INTO stock_movements (item_type, item_id, quantity_change, reason, reference_consignment_id, unit_cost_at_time) "
        "VALUES ('PRODUCT', ?, -1, 'SALE', ?, 500)", (other, shop["a"]))
    raw.close()
    rows = fails(run(test_db), "m")
    assert len(rows) == 1 and f"SALE product {other}" in rows[0] and "no line" in rows[0]


def test_a_positive_movement_that_no_return_explains_is_named(shop, test_db):
    raw = writable(test_db)
    raw.execute(
        "INSERT INTO stock_movements (item_type, item_id, quantity_change, reason, reference_consignment_id, unit_cost_at_time) "
        "VALUES ('PRODUCT', ?, 1, 'RETURN', ?, 500)", (shop["product"], shop["a"]))
    raw.close()
    assert any("no return explains" in row for row in fails(run(test_db), "m"))


def test_materials_taken_for_made_units_on_a_hand_over_with_none_are_named(shop, test_db):
    raw = writable(test_db)
    material = raw.execute(
        "INSERT INTO materials (name, type, unit, current_stock, unit_cost) VALUES ('Paper', 'STOCK', 'piece', 5, 10)").lastrowid
    raw.execute(
        "INSERT INTO stock_movements (item_type, item_id, quantity_change, reason, reference_consignment_id, unit_cost_at_time) "
        "VALUES ('MATERIAL', ?, -2, 'PRODUCTION_CONSUMPTION', ?, 10)", (material, shop["a"]))
    raw.close()
    assert any("which has none" in row for row in fails(run(test_db), "m"))


def test_a_cancelled_hand_over_that_does_not_net_to_zero_is_named(shop, test_db):
    raw = writable(test_db)
    raw.execute("DELETE FROM stock_movements WHERE reference_consignment_id = ? AND reason = 'RETURN'", (shop["b"],))
    raw.close()
    rows = fails(run(test_db), "m")
    assert len(rows) == 1 and f"consignment {shop['b']}" in rows[0] and "net to zero" in rows[0]


def test_a_return_that_differs_from_its_movement_is_named(shop, test_db):
    raw = writable(test_db)
    raw.execute("UPDATE consignment_returns SET quantity = 2 WHERE id = ?", (shop["return"],))
    raw.close()
    rows = fails(run(test_db), "m")
    assert any("differs in quantity" in row and f"id={shop['return']}" in row for row in rows)


def test_a_return_with_a_changed_frozen_cost_or_hand_over_is_named(shop, test_db):
    raw = writable(test_db)
    movement = raw.execute("SELECT stock_movement_id FROM consignment_returns WHERE id = ?", (shop["return"],)).fetchone()[0]
    raw.execute("UPDATE stock_movements SET unit_cost_at_time = 499, reference_consignment_id = ? WHERE id = ?", (shop["b"], movement))
    raw.close()
    rows = fails(run(test_db), "m")
    assert any("differs in hand-over, frozen cost" in row for row in rows)


def test_a_sale_movement_that_lost_its_frozen_cost_is_named(shop, test_db):
    raw = writable(test_db)
    raw.execute("UPDATE stock_movements SET unit_cost_at_time = 450 WHERE reference_consignment_id = ? AND reason = 'SALE' "
                "AND quantity_change = -4", (shop["a"],))
    raw.close()
    rows = fails(run(test_db), "m")
    assert len(rows) == 1 and "unit_cost_at_time" in rows[0] and "stored=450" in rows[0] and "expected=500" in rows[0]


def test_a_consignment_order_with_a_stock_movement_is_named(shop, test_db):
    raw = writable(test_db)
    order_id = raw.execute(
        "INSERT INTO orders (status, channel, consignee_id) VALUES ('PENDING', 'CONSIGNMENT', ?)", (shop["consignee"],)).lastrowid
    raw.execute(
        "INSERT INTO stock_movements (item_type, item_id, quantity_change, reason, reference_order_id) "
        "VALUES ('PRODUCT', ?, -1, 'SALE', ?)", (shop["product"], order_id))
    raw.close()
    rows = fails(run(test_db), "m")
    assert any("no stock movements" in row for row in rows)


def test_a_movement_naming_an_order_and_a_hand_over_is_named(shop, test_db):
    raw = writable(test_db)
    order_id = raw.execute("INSERT INTO orders (status, channel) VALUES ('PENDING', 'WEBSITE')").lastrowid
    raw.execute("UPDATE stock_movements SET reference_order_id = ? WHERE reference_consignment_id = ? AND reason = 'SALE'",
                (order_id, shop["a"]))
    raw.close()
    assert any("both an order and a hand-over" in row for row in fails(run(test_db), "m"))


def test_hand_over_numbers_are_checked_with_the_invoice_numbers(shop, test_db):
    raw = writable(test_db)
    raw.execute("DROP INDEX ux_consignments_number")
    raw.execute("UPDATE consignments SET consignment_number = 'CON-000001' WHERE id = ?", (shop["b"],))
    raw.close()
    rows = fails(run(test_db), "f")
    assert len(rows) == 1 and "invoice_number" in rows[0] and "also used by consignments" in rows[0]
    raw = writable(test_db)
    raw.execute("UPDATE consignments SET consignment_number = 'CON-12' WHERE id = ?", (shop["b"],))
    raw.execute("UPDATE counters SET value = 0 WHERE name = 'CON'")
    raw.close()
    rows = fails(run(test_db), "f")
    assert any("consignment_number" in row and "CON-nnnnnn" in row for row in rows)
    assert any("counters" in row and "CON" in row for row in rows)


# ------------------------------------------------------------------ sales and payments


@pytest.fixture
def sold(shop, test_db):
    """The shop plus a sale of 2 units on hand-over A (price 2,100, cost 500) paid in part."""
    from db.consignee_payments import record_consignee_payment

    order = record_consignment_sale(test_db, shop["consignee"], [{"consignment_line_id": shop["line"], "quantity": 2}],
                                    sale_date="2026-11-20")
    payment = record_consignee_payment(test_db, shop["consignee"], "2026-11-21", 3_000, "CASH")
    test_db.commit()
    return {**shop, "order": order, "payment": payment}


def test_a_shop_with_a_sale_and_a_payment_passes_every_check(sold, test_db):
    results = run(test_db)
    assert results["m"].status == "PASS", [r.render() for r in results["m"].fails]
    assert results["m"].summary.endswith("1 sales, 1 payments")
    assert {k: r.status for k, r in results.items() if k != "d3"} == {k: "PASS" for k in (
        "a", "b", "c", "d1", "d2", "d4", "e", "f", "g", "h", "i", "j", "k", "l", "m", "n", "o", "p", "q", "r", "s", "t")}


def test_a_sale_item_that_differs_from_its_line_is_named(sold, test_db):
    raw = writable(test_db)
    raw.execute("UPDATE order_items SET unit_cost_at_time = 499, discount_amount = discount_amount - 1 WHERE order_id = ?", (sold["order"],))
    raw.close()
    rows = fails(run(test_db), "m")
    assert any("unit_cost_at_time" in row and "stored=499" in row and "expected=500" in row for row in rows)
    assert any("list_price - discount_amount" in row for row in rows)


def test_a_sale_item_of_another_consignee_or_product_or_with_no_line_is_named(sold, test_db):
    other = add_consignee(test_db, "Other Consignee")
    other_product = stocked_product(test_db, name="Other LP", stock=5)
    raw = writable(test_db)
    raw.execute("UPDATE orders SET consignee_id = ? WHERE id = ?", (other, sold["order"]))
    raw.execute("UPDATE order_items SET product_id = ? WHERE order_id = ?", (other_product, sold["order"]))
    raw.close()
    rows = fails(run(test_db), "m")
    assert any("differs in consignee, product" in row for row in rows)
    raw = writable(test_db)
    raw.execute("UPDATE order_items SET consignment_line_id = NULL WHERE order_id = ?", (sold["order"],))
    raw.close()
    assert any("a hand-over line" in row for row in fails(run(test_db), "m"))


def test_a_sale_with_no_items_or_before_its_hand_over_is_named(sold, test_db):
    raw = writable(test_db)
    raw.execute("UPDATE orders SET order_date = '2026-10-01 08:00:00' WHERE id = ?", (sold["order"],))
    raw.close()
    assert any("a sale before its hand-over" in row for row in fails(run(test_db), "m"))
    raw = writable(test_db)
    raw.execute("DELETE FROM order_items WHERE order_id = ?", (sold["order"],))
    raw.close()
    assert any("no items" in row for row in fails(run(test_db), "m"))


def test_a_payment_that_differs_from_its_allocations_or_overpays_a_sale_is_named(sold, test_db):
    raw = writable(test_db)
    raw.execute("UPDATE consignee_payments SET amount = 3001 WHERE id = ?", (sold["payment"],))
    raw.close()
    rows = fails(run(test_db), "m")
    assert any("sum of its allocations" in row and f"id={sold['payment']}" in row for row in rows)
    raw = writable(test_db)
    raw.execute("UPDATE consignee_payments SET amount = 5000 WHERE id = ?", (sold["payment"],))
    raw.execute("UPDATE consignee_payment_allocations SET amount = 5000 WHERE payment_id = ?", (sold["payment"],))
    raw.close()
    rows = fails(run(test_db), "m")
    assert any("paid more than its total" in row for row in rows)  # the sale is worth 4,200


def test_an_allocation_to_a_voided_or_foreign_sale_or_before_the_sale_is_named(sold, test_db):
    raw = writable(test_db)
    raw.execute("UPDATE orders SET status = 'VOIDED', void_reason = 'x', voided_at = '2026-11-22 08:00:00' WHERE id = ?", (sold["order"],))
    raw.close()
    assert any("pays a VOIDED sale" in row for row in fails(run(test_db), "m"))
    raw = writable(test_db)
    raw.execute("UPDATE orders SET status = 'PENDING', void_reason = NULL, voided_at = NULL WHERE id = ?", (sold["order"],))
    raw.execute("UPDATE consignee_payments SET payment_date = '2026-11-10 08:00:00' WHERE id = ?", (sold["payment"],))
    raw.close()
    assert any("a payment before the sale it pays" in row for row in fails(run(test_db), "m"))
    other = add_consignee(test_db, "Other Consignee")
    raw = writable(test_db)
    raw.execute("UPDATE consignee_payments SET payment_date = '2026-11-21 08:00:00', consignee_id = ? WHERE id = ?", (other, sold["payment"]))
    raw.close()
    assert any("pays another consignee's sale" in row for row in fails(run(test_db), "m"))
    raw = writable(test_db)
    raw.execute("UPDATE consignee_payment_allocations SET order_id = 999999 WHERE payment_id = ?", (sold["payment"],))
    raw.close()
    assert any("pays no consignment sale" in row for row in fails(run(test_db), "m"))


# ------------------------------------------------------------------ voided sales keep their own frozen values


@pytest.fixture
def repriced(test_db):
    """A line handed over at 840,000 with two sales on it, the shape of the live shop's case."""
    consignee = add_consignee(test_db, "Fictional Consignee")
    product = stocked_product(test_db, stock=20, unit_cost=500)
    handover = record_handover(test_db, consignee, [{"product_id": product, "quantity": 5, "unit_price": 840_000}],
                               handover_date="2026-10-10")
    line = get_handover(test_db, handover)["lines"][0]["id"]
    sales = [record_consignment_sale(test_db, consignee, [{"consignment_line_id": line, "quantity": 1}], sale_date="2026-11-20")
             for _ in range(2)]
    test_db.commit()
    return {"consignee": consignee, "product": product, "handover": handover, "line": line, "sales": sales}


def _reprice(conn, repriced, price=700_000):
    update_handover(conn, repriced["handover"], lines=[{"line_id": repriced["line"], "unit_price": price}])


def _void_all(conn, repriced):
    for order_id in repriced["sales"]:
        void_order(conn, order_id, "entered by mistake")
    conn.commit()


def test_the_price_of_a_line_with_an_active_sale_cannot_change(repriced, test_db):
    void_order(test_db, repriced["sales"][0], "entered by mistake")  # the other sale is still active
    with pytest.raises(ConflictError) as info:
        _reprice(test_db, repriced)
    assert info.value.code == ErrorCode.CONSIGNMENT_HAS_ACTIVITY
    assert get_handover(test_db, repriced["handover"])["lines"][0]["unit_price"] == 840_000


def test_voided_sales_keep_their_price_after_the_line_is_repriced(repriced, test_db):
    _void_all(test_db, repriced)
    _reprice(test_db, repriced)
    test_db.commit()
    assert get_handover(test_db, repriced["handover"])["lines"][0]["unit_price"] == 700_000
    result = run(test_db)["m"]
    assert result.status == "PASS", [r.render() for r in result.fails]


def test_a_voided_sale_is_not_compared_with_the_line_cost_or_day(repriced, test_db):
    _void_all(test_db, repriced)
    update_handover(test_db, repriced["handover"], handover_date="2026-11-25")  # after the voided sales' day
    test_db.commit()
    raw = writable(test_db)
    raw.execute("UPDATE consignment_lines SET unit_cost = 499 WHERE id = ?", (repriced["line"],))
    raw.execute("UPDATE stock_movements SET unit_cost_at_time = 499 WHERE reference_consignment_id = ?", (repriced["handover"],))
    raw.close()
    result = run(test_db)["m"]
    assert result.status == "PASS", [r.render() for r in result.fails]


def test_a_voided_sale_must_still_name_a_line_of_its_own_consignee_and_product(repriced, test_db):
    _void_all(test_db, repriced)
    other = add_consignee(test_db, "Other Consignee")
    other_product = stocked_product(test_db, name="Other LP", stock=5)
    order_id = repriced["sales"][0]
    raw = writable(test_db)
    raw.execute("UPDATE orders SET consignee_id = ? WHERE id = ?", (other, order_id))
    raw.execute("UPDATE order_items SET product_id = ? WHERE order_id = ?", (other_product, order_id))
    raw.close()
    assert any("differs in consignee, product" in row for row in fails(run(test_db), "m"))
    raw = writable(test_db)
    raw.execute("UPDATE order_items SET consignment_line_id = NULL WHERE order_id = ?", (order_id,))
    raw.close()
    assert any("a hand-over line" in row for row in fails(run(test_db), "m"))
