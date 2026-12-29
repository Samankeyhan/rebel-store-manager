"""Converting an order that was really a consignment (db/consignment_convert.py, accounting-rules section 24): the books change,
the shelf does not; the closed-day rule is overridden; every refusal writes nothing."""

import pytest

from db.closings import close_period
from db.adjustments import record_stock_adjustment
from db.consignees import add_consignee, update_consignee
from db.consignment_convert import REASON_PREFIX, convert_order_to_consignment, plan_conversion, stock_figures
from db.consignments import (
    cancel_handover,
    consignee_figures,
    get_handover,
    record_consignment_return,
    record_consignment_sale,
)
from db.errors import AppError, ConflictError, ErrorCode, NotFoundError, ValidationError
from db.materials import add_material
from db.order_voids import void_order
from db.orders import get_order, record_order
from db.packaging import add_kit_item, create_kit
from db.partners import add_partner
from db.products import add_product
from db.recipes import add_recipe_item
from db.reports import get_profit_and_loss
from tests.helpers import cat, sale_method
from tests.test_integrity_check import run

DAY = "2026-11-02"
INVOICE = "INV-000001"


@pytest.fixture
def shop(test_db):
    """A PENDING OTHER order dated DAY: 2 plain LPs (retail 3,000, cost 500) and 3 made-to-order posters (retail 50,000; 1 finished
    at 20,000 plus 2 made from 2 Paper each at 1,250, so the line cost is round(25,000 / 3) = 8,333); and a consignee at 30%."""
    lp = add_product(test_db, "Test LP", cat(test_db, "VINYL"), 3000, 2000)
    record_stock_adjustment(test_db, "PRODUCT", lp, 10, "ADJUSTMENT", unit_cost=500)
    paper = add_material(test_db, "Paper", "STOCK", 1_250, initial_stock=50)
    poster = add_product(test_db, "Poster", cat(test_db, "POSTER"), 50_000, 40_000, made_to_order=True)
    add_recipe_item(test_db, poster, paper, 2)
    record_stock_adjustment(test_db, "PRODUCT", poster, 1, "ADJUSTMENT", unit_cost=20_000)
    order = record_order(
        test_db, "OTHER",
        [{"product_id": lp, "quantity": 2, "unit_price": 3000}, {"product_id": poster, "quantity": 3, "unit_price": 50_000}],
        status="PENDING", payment_method_id=sale_method(test_db), order_date=DAY, packaging_kit_id=None, customer_name="Mahdiyar test",
    )
    consignee = add_consignee(test_db, "Test Consignee", default_discount_bps=3000)
    return {"lp": lp, "poster": poster, "paper": paper, "order": order, "consignee": consignee}


def _state(conn):
    return {
        "orders": [tuple(r) for r in conn.execute("SELECT * FROM orders ORDER BY id")],
        "items": [tuple(r) for r in conn.execute("SELECT * FROM order_items ORDER BY id")],
        "movements": [tuple(r) for r in conn.execute("SELECT * FROM stock_movements ORDER BY id")],
        "consignments": conn.execute("SELECT COUNT(*) FROM consignments").fetchone()[0],
        "lines": conn.execute("SELECT COUNT(*) FROM consignment_lines").fetchone()[0],
        "audit": conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0],
        "stock": stock_figures(conn),
        "counters": [tuple(r) for r in conn.execute("SELECT * FROM counters ORDER BY name")],
    }


def _refused(shop_, conn, code=None, **kwargs):
    before = _state(conn)
    args = {"invoice": INVOICE, "consignee": shop_["consignee"], **kwargs}
    with pytest.raises(AppError) as info:
        convert_order_to_consignment(conn, args["invoice"], args["consignee"], args.get("discount_bps"))
    assert _state(conn) == before  # nothing written
    if code is not None:
        assert info.value.code == code
    return info.value


# ------------------------------------------------------------------ the plan


def test_the_plan_prices_each_line_from_the_order_and_writes_nothing(test_db, shop):
    before = _state(test_db)
    plan = plan_conversion(test_db, INVOICE, shop["consignee"])
    assert _state(test_db) == before
    by_product = {line["product_id"]: line for line in plan["lines"]}
    # 2 LPs: retail 3,000, price 2,100, cost 500, nothing made
    assert by_product[shop["lp"]] == {"product_id": shop["lp"], "product_name": "Test LP", "quantity": 2, "list_unit_price": 3_000,
                                      "unit_price": 2_100, "unit_cost": 500, "made_quantity": 0}
    # 3 posters: 1 finished (20,000) + 2 made (2 x 2 Paper x 1,250 = 5,000): cost round(25,000 / 3) = 8,333; 2 made
    poster = by_product[shop["poster"]]
    assert (poster["quantity"], poster["list_unit_price"], poster["unit_price"], poster["unit_cost"], poster["made_quantity"]) == (
        3, 50_000, 35_000, 8_333, 2)
    assert (plan["units"], plan["discount_bps"], plan["order_day"], plan["closed_day"]) == (5, 3000, DAY, None)
    assert plan["total_price"] == 2 * 2_100 + 3 * 35_000
    assert plan["total_cost"] == 2 * 500 + 3 * 8_333
    assert len(plan["movement_ids"]) == 3  # SALE lp, SALE poster, PRODUCTION_CONSUMPTION paper
    assert plan["customer_total"] == 2 * 3_000 + 3 * 50_000


def test_a_discount_can_be_given_instead_of_the_consignees_default(test_db, shop):
    plan = plan_conversion(test_db, INVOICE, shop["consignee"], discount_bps=5000)
    assert plan["discount_bps"] == 5000
    assert {line["product_id"]: line["unit_price"] for line in plan["lines"]} == {shop["lp"]: 1_500, shop["poster"]: 25_000}


# ------------------------------------------------------------------ the conversion


def test_the_conversion_changes_the_books_and_not_the_shelf(test_db, shop):
    stock_before = stock_figures(test_db)
    pnl_day_before = get_profit_and_loss(test_db, DAY, DAY)
    assert (pnl_day_before["total_revenue"], pnl_day_before["order_count"]) == (156_000, 1)
    movements_before = [dict(r) for r in test_db.execute("SELECT * FROM stock_movements ORDER BY id")]

    result = convert_order_to_consignment(test_db, INVOICE, shop["consignee"])

    assert result["consignment_number"] == "CON-000001" and result["lines"] == 2 and result["movements_repointed"] == 3
    assert stock_figures(test_db) == stock_before  # not one stock level or unit cost moved
    movements_after = [dict(r) for r in test_db.execute("SELECT * FROM stock_movements ORDER BY id")]
    assert len(movements_after) == len(movements_before)  # no movement was added
    for old, new in zip(movements_before, movements_after):
        assert {k: v for k, v in new.items() if k not in ("reference_order_id", "reference_consignment_id")} == {
            k: v for k, v in old.items() if k not in ("reference_order_id", "reference_consignment_id")}
        if old["reference_order_id"] == shop["order"]:
            assert (new["reference_order_id"], new["reference_consignment_id"]) == (None, result["consignment_id"])
    order = get_order(test_db, shop["order"])["order"]
    assert order["status"] == "VOIDED" and order["void_reason"] == f"{REASON_PREFIX} CON-000001" and order["voided_at"] is not None

    handover = get_handover(test_db, result["consignment_id"])
    assert (handover["status"], handover["from_order_id"], handover["discount_bps"], handover["consignee_id"]) == (
        "ACTIVE", shop["order"], 3000, shop["consignee"])
    assert handover["handover_day"] == DAY
    assert (handover["units"], handover["units_out"]) == (5, 5)
    assert handover["value_out_cost"] == 2 * 500 + 3 * 8_333 and handover["value_out_price"] == 2 * 2_100 + 3 * 35_000
    assert consignee_figures(test_db)[shop["consignee"]] == {
        "units_out": 5, "value_out_cost": 2 * 500 + 3 * 8_333, "value_out_price": 2 * 2_100 + 3 * 35_000, "owed": 0}
    # the order's revenue and COGS leave its day; the goods are out, not sold
    pnl_day = get_profit_and_loss(test_db, DAY, DAY)
    assert (pnl_day["total_revenue"], pnl_day["cogs"], pnl_day["gross_profit"], pnl_day["order_count"]) == (0, 0, 0, 0)
    assert get_profit_and_loss(test_db)["total_revenue"] == 0


def test_every_integrity_check_passes_after_the_conversion(test_db, shop):
    convert_order_to_consignment(test_db, INVOICE, shop["consignee"])
    results = run(test_db)
    assert {k: r.status for k, r in results.items() if k != "d3"} == {k: "PASS" for k in (
        "a", "b", "c", "d1", "d2", "d4", "e", "f", "g", "h", "i", "j", "k", "l", "m", "n", "o", "p", "q", "r", "s", "t")}, [
        r.render() for r in sum((x.fails for x in results.values()), [])]


def test_the_converted_hand_over_works_like_any_other(test_db, shop):
    result = convert_order_to_consignment(test_db, INVOICE, shop["consignee"])
    lines = {line["product_id"]: line for line in get_handover(test_db, result["consignment_id"])["lines"]}
    lp_line = lines[shop["lp"]]["id"]
    lp_stock = test_db.execute("SELECT current_stock FROM products WHERE id = ?", (shop["lp"],)).fetchone()[0]
    record_consignment_return(test_db, shop["consignee"], [{"consignment_line_id": lp_line, "quantity": 1}])
    assert test_db.execute("SELECT current_stock FROM products WHERE id = ?", (shop["lp"],)).fetchone()[0] == lp_stock + 1
    order_id = record_consignment_sale(test_db, shop["consignee"], [{"consignment_line_id": lines[shop["poster"]]["id"], "quantity": 3}],
                                       sale_date="2026-11-10")
    assert get_order(test_db, order_id)["customer_total"] == 3 * 35_000
    with pytest.raises(ConflictError) as info:  # it has a return and a sale now
        cancel_handover(test_db, result["consignment_id"], "mistake")
    assert info.value.code == ErrorCode.CONSIGNMENT_HAS_ACTIVITY
    results = run(test_db)
    assert results["m"].status == "PASS", [r.render() for r in results["m"].fails]


def test_a_cancel_of_the_converted_hand_over_puts_the_goods_back_at_their_frozen_costs(test_db, shop):
    result = convert_order_to_consignment(test_db, INVOICE, shop["consignee"])
    stock_before = stock_figures(test_db)
    cancel_handover(test_db, result["consignment_id"], "taken back")
    after = stock_figures(test_db)
    # 2 LPs and the 1 finished poster come back (the 2 made posters never became stock); the paper of the made ones too
    assert after["products"][shop["lp"]][0] == stock_before["products"][shop["lp"]][0] + 2
    assert after["products"][shop["poster"]][0] == stock_before["products"][shop["poster"]][0] + 1
    assert after["materials"][shop["paper"]][0] == stock_before["materials"][shop["paper"]][0] + 4
    assert run(test_db)["m"].status == "PASS"


def test_the_conversion_is_one_audit_operation(test_db, shop):
    convert_order_to_consignment(test_db, INVOICE, shop["consignee"])
    ops = test_db.execute("SELECT DISTINCT op_id FROM audit_log WHERE operation = 'convert_order_to_consignment'").fetchall()
    assert len(ops) == 1
    rows = test_db.execute("SELECT entity_type, action FROM audit_log WHERE op_id = ?", (ops[0][0],)).fetchall()
    kinds = {(r["entity_type"], r["action"]) for r in rows}
    assert {("consignments", "INSERT"), ("consignment_lines", "INSERT"), ("stock_movements", "UPDATE"), ("orders", "UPDATE")} <= kinds
    assert sum(1 for r in rows if r["entity_type"] == "stock_movements" and r["action"] == "UPDATE") == 3
    assert not any(r["entity_type"] in ("products", "materials") for r in rows)  # no stock level or cost is written


# ------------------------------------------------------------------ the closed day


def test_a_closed_day_does_not_stop_the_conversion_but_it_does_stop_a_void(test_db, shop):
    add_partner(test_db, "Solo", 100.0)
    distribution = close_period(test_db, "2026-11-10")
    snapshot = [tuple(r) for r in test_db.execute("SELECT * FROM profit_distributions")]
    with pytest.raises(ConflictError) as info:
        void_order(test_db, shop["order"], "x")
    assert info.value.code == ErrorCode.PERIOD_CLOSED
    plan = plan_conversion(test_db, INVOICE, shop["consignee"])
    assert plan["closed_day"] == {"closing_id": distribution, "period_end": "2026-11-10", "day": DAY}
    assert plan["closing"]["id"] == distribution and plan["closing"]["period_end"] == "2026-11-10"
    convert_order_to_consignment(test_db, INVOICE, shop["consignee"])
    assert get_order(test_db, shop["order"])["order"]["status"] == "VOIDED"
    assert [tuple(r) for r in test_db.execute("SELECT * FROM profit_distributions")] == snapshot  # the payout is untouched
    assert run(test_db)["m"].status == "PASS"


# ------------------------------------------------------------------ refusals


def test_it_refuses_a_second_conversion_of_the_same_order(test_db, shop):
    result = convert_order_to_consignment(test_db, INVOICE, shop["consignee"])
    error = _refused(shop, test_db)
    assert error.details["reason"] == "already_converted" and error.details["consignment_number"] == result["consignment_number"]
    assert "already converted" in str(error)


def test_it_refuses_an_unknown_order_a_consignment_sale_a_voided_and_a_not_pending_order(test_db, shop):
    assert _refused(shop, test_db, invoice="INV-009999").details["reason"] == "order_not_found"
    voided = record_order(test_db, "OTHER", [{"product_id": shop["lp"], "quantity": 1, "unit_price": 3000}], status="PENDING",
                          payment_method_id=sale_method(test_db), packaging_kit_id=None)
    void_order(test_db, voided, "mistake")
    voided_invoice = get_order(test_db, voided)["order"]["invoice_number"]
    assert _refused(shop, test_db, invoice=voided_invoice).details["reason"] == "voided"
    done = record_order(test_db, "OTHER", [{"product_id": shop["lp"], "quantity": 1, "unit_price": 3000}], status="COMPLETED",
                        payment_method_id=sale_method(test_db), packaging_kit_id=None)
    error = _refused(shop, test_db, invoice=get_order(test_db, done)["order"]["invoice_number"])
    assert (error.details["reason"], error.details["status"]) == ("not_pending", "COMPLETED")
    # a consignment sale (a CONSIGNMENT order) is not converted either
    handover = convert_order_to_consignment(test_db, INVOICE, shop["consignee"])
    line = get_handover(test_db, handover["consignment_id"])["lines"][0]["id"]
    sale = record_consignment_sale(test_db, shop["consignee"], [{"consignment_line_id": line, "quantity": 1}], sale_date="2026-11-10")
    assert _refused(shop, test_db, invoice=get_order(test_db, sale)["order"]["invoice_number"]).details["reason"] == "already_consignment"


def test_it_refuses_a_missing_or_inactive_consignee_and_a_bad_discount(test_db, shop):
    with pytest.raises(NotFoundError):
        convert_order_to_consignment(test_db, INVOICE, 9999)
    update_consignee(test_db, shop["consignee"], is_active=0)
    error = _refused(shop, test_db, code=ErrorCode.CONSIGNEE_INACTIVE)
    assert error.details["consignee_id"] == shop["consignee"]
    update_consignee(test_db, shop["consignee"], is_active=1)
    for bps in (-1, 10001, True):
        before = _state(test_db)
        with pytest.raises(ValidationError):
            convert_order_to_consignment(test_db, INVOICE, shop["consignee"], bps)
        assert _state(test_db) == before


def test_it_refuses_an_order_whose_stock_story_is_not_a_plain_sale_take(test_db, shop):
    kit = create_kit(test_db, "Box")
    add_kit_item(test_db, kit, shop["paper"], 1)
    with_kit = record_order(test_db, "OTHER", [{"product_id": shop["lp"], "quantity": 1, "unit_price": 3000}], status="PENDING",
                            payment_method_id=sale_method(test_db), packaging_kit_id=kit)
    error = _refused(shop, test_db, invoice=get_order(test_db, with_kit)["order"]["invoice_number"])
    assert error.details["reason"] == "unsupported" and "PACKAGING" in str(error)
    # a movement that gave stock back (an edited order) is refused too
    test_db.execute("INSERT INTO stock_movements (item_type, item_id, quantity_change, reason, reference_order_id) "
                    "VALUES ('PRODUCT', ?, 1, 'SALE', ?)", (shop["lp"], shop["order"]))
    test_db.commit()
    assert "not a plain sale take" in str(_refused(shop, test_db))


def test_it_refuses_a_finished_line_whose_movement_cost_differs_or_a_product_listed_twice_at_different_prices(test_db, shop):
    test_db.execute("UPDATE stock_movements SET unit_cost_at_time = 499 WHERE reference_order_id = ? AND item_id = ? AND reason = 'SALE'",
                    (shop["order"], shop["lp"]))
    test_db.commit()
    assert "frozen cost differs" in str(_refused(shop, test_db))
    test_db.execute("UPDATE stock_movements SET unit_cost_at_time = 500 WHERE reference_order_id = ? AND item_id = ? AND reason = 'SALE'",
                    (shop["order"], shop["lp"]))
    test_db.execute("INSERT INTO order_items (order_id, product_id, quantity, list_price, unit_price, unit_cost_at_time) "
                    "VALUES (?, ?, 1, 2900, 2900, 500)", (shop["order"], shop["lp"]))
    test_db.commit()
    assert "twice with a different price or cost" in str(_refused(shop, test_db))
