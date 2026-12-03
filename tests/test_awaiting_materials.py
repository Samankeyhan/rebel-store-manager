"""Orders waiting for materials (accounting-rules section 25): recording one, the shortage check, «ساخت و ارسال»
(fulfil, bulk, oldest first, dates, refusals), and what a waiting order does under void, cancel, refund, status, edit."""

import pytest

from db.awaiting import find_shortages, fulfil_orders, plan_fulfil, stock_check
from db.errors import AppError, ConflictError, ErrorCode, NotFoundError, ValidationError
from db.order_edits import edit_order
from db.order_voids import correct_order, plan_void, void_order
from db.orders import (
    bulk_update_order_status,
    get_order,
    list_orders,
    record_order,
    set_paid_date,
    update_order_status,
)
from db.reports import get_profit_and_loss
from db.returns import plan_return, process_return
from db.timeutil import local_day, today_local
from tests.awaiting_helpers import ALBUM_UNIT_COST, album_line, build_shop, movements, order_row, shirt_line, stock


@pytest.fixture
def shop(test_db):
    return build_shop(test_db)


def _wait(conn, shop, lines=None, **kwargs):
    args = dict(channel="WEBSITE", items=lines or [album_line(shop, 3)], status="PAID", packaging_kit_id=shop["kit"],
                payment_method_id=shop["zarinpal"], awaiting_materials=True)
    args.update(kwargs)
    return record_order(conn, **args)


def _restock(conn, shop, case=10, disc=50):
    conn.execute("UPDATE materials SET current_stock = ? WHERE id = ?", (case, shop["case"]))
    conn.execute("UPDATE materials SET current_stock = ? WHERE id = ?", (disc, shop["disc"]))
    conn.commit()


def _code(exc_info):
    return exc_info.value.code


# ------------------------------------------------------------------------------------------------ recording


def test_a_waiting_order_takes_nothing_and_freezes_no_cost(test_db, shop):
    order_id = _wait(test_db, shop)  # 3 albums, 1 case in stock
    row = order_row(test_db, order_id)
    assert row["status"] == "PAID" and row["stock_committed"] == 0
    assert row["packaging_cost"] == 0 and row["postage_cost"] == 0
    assert row["paid_date"] is not None and row["transaction_fee"] > 0  # the fee is frozen with the payment
    assert movements(test_db, order_id) == []
    assert stock(test_db, "materials", shop["case"]) == 1 and stock(test_db, "materials", shop["box"]) == 5
    detail = get_order(test_db, order_id)
    assert detail["order"]["awaiting_materials"] == 1 and detail["profit"] is None
    assert detail["customer_total"] == 3 * 9_500_000 + 1_800_000


def test_the_sale_moment_is_ordered_at_and_equals_order_date(test_db, shop):
    waiting = _wait(test_db, shop)
    normal = record_order(test_db, "WEBSITE", [shirt_line(shop)], packaging_kit_id=None, payment_method_id=shop["cash"])
    backdated = record_order(test_db, "WEBSITE", [shirt_line(shop)], packaging_kit_id=None,
                             payment_method_id=shop["cash"], order_date="2026-11-20")
    for order_id in (waiting, normal, backdated):
        row = order_row(test_db, order_id)
        assert row["ordered_at"] == row["order_date"]
    assert order_row(test_db, backdated)["ordered_at"] == order_row(test_db, backdated)["order_date"]
    assert local_day(order_row(test_db, backdated)["order_date"], test_db).isoformat() == "2026-11-20"


def test_a_backdated_waiting_order_is_stored_at_the_end_of_its_day(test_db, shop):
    order_id = _wait(test_db, shop, order_date="2026-11-20")
    row = order_row(test_db, order_id)
    assert local_day(row["order_date"], test_db).isoformat() == "2026-11-20"
    assert row["ordered_at"] == row["order_date"]
    assert row["paid_date"] == "2026-11-20"


def test_an_order_with_everything_in_stock_cannot_wait(test_db, shop):
    counter = lambda: test_db.execute("SELECT * FROM counters WHERE name = 'INV'").fetchone()[1:]  # noqa: E731
    before = (test_db.execute("SELECT COUNT(*) FROM orders").fetchone()[0], counter())
    with pytest.raises(ConflictError) as raised:
        _wait(test_db, shop, lines=[shirt_line(shop, 1)])
    assert _code(raised) == ErrorCode.ORDER_NOT_SHORT
    assert (test_db.execute("SELECT COUNT(*) FROM orders").fetchone()[0], counter()) == before  # no invoice number used


@pytest.mark.parametrize("status", ["COMPLETED", "DRAFT"])
def test_only_pending_or_paid_orders_wait(test_db, shop, status):
    with pytest.raises(ValidationError) as raised:
        _wait(test_db, shop, status=status)
    assert raised.value.field == "status"


def test_a_waiting_order_takes_no_postage_override(test_db, shop):
    with pytest.raises(ValidationError) as raised:
        _wait(test_db, shop, postage_cost=0)
    assert raised.value.field == "postage_cost"


def test_a_pending_order_can_wait_and_a_normal_product_short_of_stock_waits(test_db, shop):
    pending = _wait(test_db, shop, lines=[shirt_line(shop, 5)], status="PENDING", packaging_kit_id=None)
    assert order_row(test_db, pending)["status"] == "PENDING" and order_row(test_db, pending)["paid_date"] is None
    assert stock(test_db, "products", shop["shirt"]) == 2


def test_a_product_without_a_cost_can_wait(test_db, shop):
    test_db.execute("UPDATE products SET unit_cost = NULL, current_stock = 0 WHERE id = ?", (shop["shirt"],))
    test_db.commit()
    order_id = _wait(test_db, shop, lines=[shirt_line(shop, 1)], packaging_kit_id=None)
    assert order_row(test_db, order_id)["stock_committed"] == 0
    check = find_shortages(test_db, [{"product_id": shop["shirt"], "quantity": 1}], None)
    assert check["no_cost"] == [{"product_id": shop["shirt"], "product_name": "Fictional Shirt"}]


def test_a_kit_material_short_of_stock_makes_the_order_wait(test_db, shop):
    test_db.execute("UPDATE materials SET current_stock = 0 WHERE id = ?", (shop["box"],))
    test_db.commit()
    order_id = _wait(test_db, shop, lines=[shirt_line(shop, 1)])
    assert order_row(test_db, order_id)["stock_committed"] == 0


def test_a_made_to_order_product_without_a_recipe_is_refused(test_db, shop):
    test_db.execute("DELETE FROM product_recipe WHERE product_id = ?", (shop["album"],))
    test_db.commit()
    with pytest.raises(ValidationError) as raised:
        _wait(test_db, shop)
    assert _code(raised) == ErrorCode.PRODUCT_NO_RECIPE


# ------------------------------------------------------------------------------------------------ shortages


def test_the_shortage_list_names_each_item_its_source_and_what_is_missing(test_db, shop):
    result = find_shortages(test_db, [{"product_id": shop["album"], "quantity": 3}], shop["kit"])
    assert result["short"] is True
    (case,) = result["shortages"]  # the disc (40) and the box (5) are enough
    assert (case["item_type"], case["item_id"], case["item_name"]) == ("MATERIAL", shop["case"], "CD case")
    assert (case["needed"], case["available"], case["missing"], case["sources"]) == (3, 1, 2, ["RECIPE"])


def test_a_material_in_the_recipe_and_the_kit_counts_both_needs(test_db, shop):
    test_db.execute("INSERT INTO packaging_kit_items (kit_id, material_id, quantity) VALUES (?, ?, 1)",
                    (shop["kit"], shop["case"]))
    test_db.commit()
    result = find_shortages(test_db, [{"product_id": shop["album"], "quantity": 1}], shop["kit"])
    (case,) = result["shortages"]
    assert (case["needed"], case["missing"], case["sources"]) == (2, 1, ["RECIPE", "KIT"])


def test_the_shortage_check_agrees_with_the_commit(test_db, shop):
    # exactly enough: a normal sale commits, and the check said nothing was short
    lines = [{"product_id": shop["album"], "quantity": 1}]
    assert find_shortages(test_db, lines, shop["kit"])["short"] is False
    record_order(test_db, "WEBSITE", [album_line(shop, 1)], packaging_kit_id=shop["kit"], payment_method_id=shop["cash"])
    # the case is now 0: the check and the commit both say short
    assert find_shortages(test_db, lines, shop["kit"])["short"] is True
    with pytest.raises(AppError) as raised:
        record_order(test_db, "WEBSITE", [album_line(shop, 1)], packaging_kit_id=shop["kit"],
                     payment_method_id=shop["cash"])
    assert _code(raised) == ErrorCode.INSUFFICIENT_STOCK


def test_waiting_demand_is_what_waiting_orders_already_need(test_db, shop):
    _wait(test_db, shop, lines=[album_line(shop, 2)])
    result = find_shortages(test_db, [{"product_id": shop["album"], "quantity": 3}], None)
    (case,) = result["shortages"]
    assert case["waiting_demand"] == 2  # the waiting order's own need of cases (the stock check has no kit here)


def test_stock_check_resolves_the_channel_default_kit_and_validates_the_channel(test_db, shop):
    with pytest.raises(ValidationError) as raised:
        stock_check(test_db, "NOWHERE", [{"product_id": shop["shirt"], "quantity": 1}])
    assert raised.value.field == "channel"
    result = stock_check(test_db, "WEBSITE", [{"product_id": shop["shirt"], "quantity": 1}], None)
    assert result["short"] is False


# ------------------------------------------------------------------------------------------------ fulfil


def test_fulfil_takes_stock_like_a_normal_sale_at_todays_costs_and_books_the_order(test_db, shop):
    order_id = _wait(test_db, shop)
    sold_on = order_row(test_db, order_id)["order_date"]
    # the case gets dearer before the order is made
    _restock(test_db, shop)
    test_db.execute("UPDATE materials SET unit_cost = 900 WHERE id = ?", (shop["case"],))
    test_db.commit()

    (done,) = fulfil_orders(test_db, [order_id])

    row = order_row(test_db, order_id)
    assert row["status"] == "PAID" and row["stock_committed"] == 1
    assert row["ordered_at"] == sold_on and row["order_date"] == done["order_date"] and done["ordered_at"] == sold_on
    assert stock(test_db, "materials", shop["case"]) == 7 and stock(test_db, "materials", shop["disc"]) == 47
    assert stock(test_db, "materials", shop["box"]) == 4
    reasons = {(m["item_id"], m["reason"]): (m["quantity_change"], m["unit_cost_at_time"]) for m in movements(test_db, order_id)}
    assert reasons[(shop["case"], "PRODUCTION_CONSUMPTION")] == (-3, 900)
    assert reasons[(shop["disc"], "PRODUCTION_CONSUMPTION")] == (-3, 750)
    assert reasons[(shop["box"], "PACKAGING")] == (-1, 100)
    (line,) = get_order(test_db, order_id)["items"]
    assert line["unit_cost_at_time"] == 900 + 750 + 400
    assert row["packaging_cost"] == 100 and row["postage_cost"] == 0
    detail = get_order(test_db, order_id)
    assert detail["order"]["awaiting_materials"] == 0
    assert detail["profit"] == detail["customer_total"] - 3 * (900 + 750 + 400) - 100 - row["transaction_fee"]


def test_fulfil_uses_finished_stock_first_then_makes_the_rest(test_db, shop):
    test_db.execute("UPDATE products SET current_stock = 2, unit_cost = 1000 WHERE id = ?", (shop["album"],))
    test_db.commit()
    order_id = _wait(test_db, shop, lines=[album_line(shop, 5)], packaging_kit_id=None)  # 3 to make, 1 case
    _restock(test_db, shop)
    fulfil_orders(test_db, [order_id])
    assert stock(test_db, "products", shop["album"]) == 0
    assert stock(test_db, "materials", shop["case"]) == 7
    (line,) = get_order(test_db, order_id)["items"]
    assert line["unit_cost_at_time"] == round((2 * 1000 + 3 * ALBUM_UNIT_COST) / 5)


def test_fulfil_books_at_the_chosen_past_day(test_db, shop):
    order_id = _wait(test_db, shop, order_date="2026-11-20")
    _restock(test_db, shop)
    fulfil_orders(test_db, [order_id], fulfil_date="2026-11-25")
    row = order_row(test_db, order_id)
    assert local_day(row["order_date"], test_db).isoformat() == "2026-11-25"
    assert local_day(row["ordered_at"], test_db).isoformat() == "2026-11-20"


def test_fulfil_refuses_a_future_day_a_day_before_the_sale_and_a_closed_day(test_db, shop):
    order_id = _wait(test_db, shop, order_date="2026-11-20")
    _restock(test_db, shop)
    with pytest.raises(ValidationError) as raised:
        fulfil_orders(test_db, [order_id], fulfil_date="2999-01-01")
    assert _code(raised) == ErrorCode.DATE_IN_FUTURE and raised.value.field == "fulfil_date"
    with pytest.raises(ValidationError) as raised:
        fulfil_orders(test_db, [order_id], fulfil_date="2026-11-19")
    assert _code(raised) == ErrorCode.FULFIL_DATE_BEFORE_ORDER
    assert raised.value.details == {"order_id": order_id, "order_day": "2026-11-20"}
    test_db.execute("INSERT INTO profit_distributions (period_start, period_end, total_profit_available, "
                    "total_amount_distributed) VALUES ('2026-11-01', '2026-11-22', 0, 0)")
    test_db.commit()
    with pytest.raises(ConflictError) as raised:
        fulfil_orders(test_db, [order_id], fulfil_date="2026-11-22")
    assert _code(raised) == ErrorCode.PERIOD_ALREADY_DISTRIBUTED
    assert order_row(test_db, order_id)["stock_committed"] == 0
    fulfil_orders(test_db, [order_id])  # today is after the payout: allowed
    assert order_row(test_db, order_id)["stock_committed"] == 1


def test_fulfil_refuses_when_the_stock_is_still_short_and_writes_nothing(test_db, shop):
    order_id = _wait(test_db, shop)
    audit_before = test_db.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    with pytest.raises(ConflictError) as raised:
        fulfil_orders(test_db, [order_id])
    assert _code(raised) == ErrorCode.FULFIL_STOCK_SHORT
    (short,) = raised.value.details["orders"]
    assert short["order_id"] == order_id
    assert [(s["item_id"], s["needed"], s["available"], s["missing"]) for s in short["shortages"]] == [
        (shop["case"], 3, 1, 2)]
    assert order_row(test_db, order_id)["stock_committed"] == 0
    assert test_db.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == audit_before


def test_bulk_fulfil_takes_the_oldest_first_and_lists_the_younger_when_stock_is_limited(test_db, shop):
    younger = _wait(test_db, shop, lines=[album_line(shop, 2)], order_date="2026-11-25")  # id 1, made later
    older = _wait(test_db, shop, lines=[album_line(shop, 2)], order_date="2026-11-20")  # id 2, made earlier
    _restock(test_db, shop, case=3)  # enough for one of the two orders (2 each), not both
    with pytest.raises(ConflictError) as raised:
        fulfil_orders(test_db, [younger, older])
    (short,) = raised.value.details["orders"]
    assert short["order_id"] == younger  # the older order takes its 2 cases first
    assert [(s["needed"], s["available"]) for s in short["shortages"]] == [(2, 1)]
    assert order_row(test_db, older)["stock_committed"] == 0 and order_row(test_db, younger)["stock_committed"] == 0
    fulfil_orders(test_db, [older])  # the owner picks the fit one
    assert order_row(test_db, older)["stock_committed"] == 1


def test_bulk_fulfil_books_every_order_in_one_operation_oldest_first(test_db, shop):
    first = _wait(test_db, shop, lines=[album_line(shop, 2)], order_date="2026-11-25")
    second = _wait(test_db, shop, lines=[album_line(shop, 2)], order_date="2026-11-20")
    _restock(test_db, shop)
    rows = fulfil_orders(test_db, [first, second])
    assert [r["id"] for r in rows] == [second, first]
    assert stock(test_db, "materials", shop["case"]) == 6
    operations = test_db.execute(
        "SELECT DISTINCT op_id FROM audit_log WHERE operation = 'fulfil_orders'").fetchall()
    assert len(operations) == 1
    assert test_db.execute("SELECT COUNT(DISTINCT op_id) FROM audit_log WHERE entity_type = 'orders' "
                           "AND action = 'UPDATE' AND op_id = ?", (operations[0]["op_id"],)).fetchone()[0] == 1


def test_a_bulk_fulfil_with_one_bad_order_changes_nothing(test_db, shop):
    waiting = _wait(test_db, shop, lines=[album_line(shop, 2)])
    _restock(test_db, shop)
    normal = record_order(test_db, "WEBSITE", [shirt_line(shop)], packaging_kit_id=None, payment_method_id=shop["cash"])
    with pytest.raises(ConflictError) as raised:
        fulfil_orders(test_db, [waiting, normal])
    assert _code(raised) == ErrorCode.ORDER_NOT_AWAITING
    assert raised.value.details == {"order_id": normal, "status": "COMPLETED", "stock_committed": 1}
    assert order_row(test_db, waiting)["stock_committed"] == 0
    assert stock(test_db, "materials", shop["case"]) == 10


def test_fulfil_input_errors(test_db, shop):
    waiting = _wait(test_db, shop)
    with pytest.raises(NotFoundError):
        fulfil_orders(test_db, [9999])
    for bad in ([], [waiting, waiting], [True], ["1"], list(range(1, 202))):
        with pytest.raises(ValidationError) as raised:
            fulfil_orders(test_db, bad)
        assert raised.value.field == "order_ids"


def test_a_voided_order_and_a_fulfilled_one_cannot_be_fulfilled(test_db, shop):
    waiting = _wait(test_db, shop)
    void_order(test_db, waiting, "entered twice")
    with pytest.raises(ConflictError) as raised:
        fulfil_orders(test_db, [waiting])
    assert _code(raised) == ErrorCode.ORDER_ALREADY_VOIDED
    other = _wait(test_db, shop, lines=[album_line(shop, 2)])
    _restock(test_db, shop)
    fulfil_orders(test_db, [other])
    with pytest.raises(ConflictError) as raised:
        fulfil_orders(test_db, [other])
    assert _code(raised) == ErrorCode.ORDER_NOT_AWAITING


def test_the_fulfil_preview_announces_exactly_what_the_write_does_and_writes_nothing(test_db, shop):
    order_id = _wait(test_db, shop)
    _restock(test_db, shop)
    snapshot = lambda: (  # noqa: E731
        test_db.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0],
        test_db.execute("SELECT COUNT(*) FROM stock_movements").fetchone()[0],
        order_row(test_db, order_id),
        stock(test_db, "materials", shop["case"]),
    )
    before = snapshot()
    plan = plan_fulfil(test_db, [order_id])
    assert snapshot() == before
    assert plan["blockers"] == []
    (figures,) = plan["orders"]
    assert figures["lines"] == [{"product_id": shop["album"], "name": "Fictional Album", "quantity": 3, "from_stock": 0,
                                 "to_make": 3, "unit_cost_at_time": ALBUM_UNIT_COST}]
    assert {(m["material_id"], m["reason"]): m["quantity"] for m in figures["materials"]} == {
        (shop["case"], "PRODUCTION_CONSUMPTION"): 3, (shop["disc"], "PRODUCTION_CONSUMPTION"): 3,
        (shop["box"], "PACKAGING"): 1}
    fulfil_orders(test_db, [order_id])
    detail = get_order(test_db, order_id)
    assert figures["profit"] == detail["profit"] and figures["cogs"] == 3 * ALBUM_UNIT_COST
    assert figures["customer_total"] == detail["customer_total"]
    assert figures["packaging_cost"] == detail["order"]["packaging_cost"] == 100


def test_the_fulfil_preview_lists_every_refusal_as_a_blocker(test_db, shop):
    order_id = _wait(test_db, shop)
    plan = plan_fulfil(test_db, [order_id])
    assert [b["code"] for b in plan["blockers"]] == ["FULFIL_STOCK_SHORT"] and plan["orders"] == []
    plan = plan_fulfil(test_db, [order_id], fulfil_date="2999-01-01")
    assert [b["code"] for b in plan["blockers"]] == ["DATE_IN_FUTURE"]
    _restock(test_db, shop)
    fulfil_orders(test_db, [order_id])
    assert [b["code"] for b in plan_fulfil(test_db, [order_id])["blockers"]] == ["ORDER_NOT_AWAITING"]


# ------------------------------------------------------------------------------------------------ other actions


def test_status_changes_of_a_waiting_order(test_db, shop):
    pending = _wait(test_db, shop, status="PENDING")
    update_order_status(test_db, pending, "PAID")  # the customer paid: still waiting
    row = order_row(test_db, pending)
    assert row["status"] == "PAID" and row["stock_committed"] == 0 and row["paid_date"] is not None
    with pytest.raises(ConflictError) as raised:
        update_order_status(test_db, pending, "COMPLETED")
    assert _code(raised) == ErrorCode.ORDER_AWAITING_MATERIALS
    assert raised.value.details == {"order_id": pending, "action": "status"}
    assert order_row(test_db, pending)["status"] == "PAID"


def test_a_bulk_completion_lists_a_waiting_paid_order_as_ineligible(test_db, shop):
    waiting = _wait(test_db, shop)
    normal = record_order(test_db, "WEBSITE", [shirt_line(shop)], packaging_kit_id=None, payment_method_id=shop["cash"],
                          status="PAID")
    with pytest.raises(ConflictError) as raised:
        bulk_update_order_status(test_db, [normal, waiting])
    assert _code(raised) == ErrorCode.ORDER_BULK_NOT_ELIGIBLE
    (entry,) = raised.value.details["ineligible"]
    assert entry["order_id"] == waiting and entry["awaiting_materials"] == 1
    assert order_row(test_db, normal)["status"] == "PAID"


def test_voiding_a_waiting_order_returns_nothing_and_is_allowed_on_a_closed_day(test_db, shop):
    waiting = _wait(test_db, shop, order_date="2026-11-20")
    test_db.execute("INSERT INTO profit_distributions (period_start, period_end, total_profit_available, "
                    "total_amount_distributed) VALUES ('2026-11-01', '2026-11-30', 0, 0)")
    test_db.commit()
    plan = plan_void(test_db, waiting)
    assert plan["blockers"] == [] and plan["products"] == [] and plan["materials"] == [] and plan["profit"] is None
    void_order(test_db, waiting, "customer asked to cancel")
    row = order_row(test_db, waiting)
    assert row["status"] == "VOIDED" and row["stock_committed"] == 0
    assert movements(test_db, waiting) == []
    assert stock(test_db, "materials", shop["case"]) == 1


def test_cancelling_a_paid_waiting_order_makes_its_fee_a_loss_on_the_cancel_day(test_db, shop):
    waiting = _wait(test_db, shop, order_date="2026-11-20")
    fee = order_row(test_db, waiting)["transaction_fee"]
    sold_on = order_row(test_db, waiting)["order_date"]
    assert get_profit_and_loss(test_db)["refund_fee_losses"] == 0
    process_return(test_db, waiting, "CANCELLED", "customer cancelled")
    row = order_row(test_db, waiting)
    assert row["status"] == "CANCELLED" and row["stock_committed"] == 0
    assert row["ordered_at"] == sold_on and row["order_date"] != sold_on
    assert local_day(row["order_date"], test_db) == today_local(test_db)
    assert movements(test_db, waiting) == []
    today = today_local(test_db).isoformat()
    pnl = get_profit_and_loss(test_db, today, today)
    assert pnl["refund_fee_losses"] == fee and pnl["refund_losses"] == fee and pnl["order_count"] == 0
    assert get_profit_and_loss(test_db, "2026-11-20", "2026-11-20")["refund_fee_losses"] == 0


def test_cancelling_an_unpaid_waiting_order_loses_nothing(test_db, shop):
    waiting = _wait(test_db, shop, status="PENDING")
    sold_on = order_row(test_db, waiting)["order_date"]
    process_return(test_db, waiting, "CANCELLED")
    assert order_row(test_db, waiting)["order_date"] == sold_on
    assert get_profit_and_loss(test_db)["refund_losses"] == 0


def test_a_waiting_order_cannot_be_refunded_or_corrected(test_db, shop):
    waiting = _wait(test_db, shop)
    with pytest.raises(ConflictError) as raised:
        process_return(test_db, waiting, "REFUNDED")
    assert _code(raised) == ErrorCode.ORDER_AWAITING_MATERIALS and raised.value.details["action"] == "refund"
    plan = plan_return(test_db, waiting, "REFUNDED")
    assert [b["code"] for b in plan["blockers"]] == ["ORDER_AWAITING_MATERIALS"]
    assert plan_return(test_db, waiting, "CANCELLED")["blockers"] == []
    with pytest.raises(ConflictError) as raised:
        correct_order(test_db, waiting, "wrong", "WEBSITE", [shirt_line(shop)], packaging_kit_id=None,
                      payment_method_id=shop["cash"], status="PAID")
    assert raised.value.details["action"] == "correct"
    assert order_row(test_db, waiting)["status"] == "PAID"


def test_a_waiting_paid_order_is_pending_settlement_and_takes_a_paid_date(test_db, shop):
    waiting = _wait(test_db, shop)
    pending = list_orders(test_db, settlement_state="pending")
    assert [o["id"] for o in pending] == [waiting]
    set_paid_date(test_db, waiting, "2026-11-18")
    assert order_row(test_db, waiting)["paid_date"] == "2026-11-18"
    assert order_row(test_db, waiting)["expected_settlement_date"] == "2026-11-19"


def test_the_postage_of_a_waiting_order_is_not_edited_but_text_is(test_db, shop):
    waiting = _wait(test_db, shop)
    with pytest.raises(ConflictError) as raised:
        edit_order(test_db, waiting, postage_cost=500)
    assert _code(raised) == ErrorCode.ORDER_AWAITING_MATERIALS
    assert raised.value.details == {"order_id": waiting, "action": "edit_postage"}
    edit_order(test_db, waiting, notes="call the customer")
    assert order_row(test_db, waiting)["notes"] == "call the customer"


def test_an_edited_sale_day_moves_ordered_at_with_it_but_a_fulfilled_order_keeps_it(test_db, shop):
    normal = record_order(test_db, "WEBSITE", [shirt_line(shop)], packaging_kit_id=None, payment_method_id=shop["cash"],
                          status="PAID")
    edit_order(test_db, normal, order_date="2026-11-15")
    row = order_row(test_db, normal)
    assert row["ordered_at"] == row["order_date"] and local_day(row["order_date"], test_db).isoformat() == "2026-11-15"
    waiting = _wait(test_db, shop, lines=[album_line(shop, 2)])
    _restock(test_db, shop)
    fulfil_orders(test_db, [waiting])
    sold = order_row(test_db, waiting)["ordered_at"]
    edit_order(test_db, waiting, order_date=today_local(test_db).isoformat())
    assert order_row(test_db, waiting)["ordered_at"] == sold


def test_the_orders_list_flags_filters_and_hides_the_profit_of_waiting_orders(test_db, shop):
    waiting = _wait(test_db, shop)
    normal = record_order(test_db, "WEBSITE", [shirt_line(shop)], packaging_kit_id=None, payment_method_id=shop["cash"])
    only_waiting = list_orders(test_db, awaiting=True)
    assert [o["id"] for o in only_waiting] == [waiting]
    assert only_waiting[0]["awaiting_materials"] == 1 and only_waiting[0]["profit"] is None
    assert only_waiting[0]["sale_moment"] == only_waiting[0]["order_date"]
    assert [o["id"] for o in list_orders(test_db, awaiting=False)] == [normal]
    everything = {o["id"]: o for o in list_orders(test_db)}
    assert everything[normal]["awaiting_materials"] == 0 and everything[normal]["profit"] is not None
