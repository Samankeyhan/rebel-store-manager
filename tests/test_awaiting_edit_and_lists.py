"""Build 2 of orders waiting for materials (accounting-rules section 25): editing a waiting order (no stock plan),
the waiting list with its oldest-first «can be sent» flags, and the shopping list."""

import pytest

from db.adjustments import record_stock_adjustment
from db.awaiting import fulfil_orders, list_awaiting, shopping_list
from db.errors import ConflictError, ErrorCode, ValidationError
from db.order_edits import edit_order, plan_order_edit
from db.orders import get_order, record_order
from db.products import add_product
from db.settlements import record_settlement
from db.timeutil import local_day, today_local
from db.waiting_stock import taking_waiting_stock
from tests.awaiting_helpers import album_line, build_shop, movements, order_row, shirt_line, stock
from tests.helpers import cat


@pytest.fixture
def shop(test_db):
    return build_shop(test_db)


def _wait(conn, shop, lines=None, **kwargs):
    args = dict(channel="WEBSITE", items=lines or [album_line(shop, 3)], status="PAID", packaging_kit_id=shop["kit"],
                payment_method_id=shop["zarinpal"], awaiting_materials=True)
    args.update(kwargs)
    return record_order(conn, **args)


def _item(shop, product, quantity, price=9_500_000, **extra):
    return {"product_id": shop[product], "quantity": quantity, "unit_price": price, **extra}


def _set_stock(conn, shop, case=None, disc=None):
    """Move a material to an exact level with an ADJUSTMENT (no cost), the way a purchase would."""
    for key, level in (("case", case), ("disc", disc)):
        if level is not None:
            now = stock(conn, "materials", shop[key])
            if level != now:
                with taking_waiting_stock():  # a count down: the orders that wait are asked about, the test says yes
                    record_stock_adjustment(conn, "MATERIAL", shop[key], level - now, "ADJUSTMENT")
    conn.commit()


def _flags(conn):
    return {o["id"]: o["fifo_fulfillable"] for o in list_awaiting(conn)["orders"]}


# ------------------------------------------------------------------------------------------------ editing


def test_a_waiting_order_edits_lines_prices_kit_shipping_method_fee_dates_and_text_and_moves_nothing(test_db, shop):
    order_id = _wait(test_db, shop)
    before_stock = (stock(test_db, "materials", shop["case"]), stock(test_db, "materials", shop["box"]),
                    stock(test_db, "products", shop["shirt"]))
    edit_order(test_db, order_id, items=[_item(shop, "album", 5, 9_000_000, discount_amount=500_000, discount_reason="friend"),
                                         _item(shop, "shirt", 1, 3_000_000)],
               packaging_kit_id=None, shipping_charge=2_000_000, payment_method_id=shop["cash"],
               paid_date="2026-11-30", customer_name="Fictional", notes="n")
    row = order_row(test_db, order_id)
    detail = get_order(test_db, order_id)
    assert row["status"] == "PAID" and row["stock_committed"] == 0 and detail["order"]["awaiting_materials"] == 1
    assert (stock(test_db, "materials", shop["case"]), stock(test_db, "materials", shop["box"]),
            stock(test_db, "products", shop["shirt"])) == before_stock
    assert movements(test_db, order_id) == []
    assert row["packaging_kit_id"] is None and row["packaging_cost"] == 0 and row["postage_cost"] == 0
    assert row["shipping_charge"] == 2_000_000 and row["payment_method_id"] == shop["cash"] and row["paid_date"] == "2026-11-30"
    assert detail["customer_total"] == 5 * 9_000_000 - 500_000 + 3_000_000 + 2_000_000
    assert row["transaction_fee"] == 0  # the cash method has no fee: recomputed from the new method
    assert {i["product_id"]: (i["quantity"], i["discount_amount"]) for i in detail["items"]} == {
        shop["album"]: (5, 500_000), shop["shirt"]: (1, 0)}
    assert detail["profit"] is None
    assert row["notes"] == "n" and row["customer_name"] == "Fictional"


def test_the_fee_of_a_waiting_order_follows_its_edited_total_and_a_hand_fee_is_kept(test_db, shop):
    order_id = _wait(test_db, shop, lines=[album_line(shop, 3, 1_000_000)])
    old_fee = order_row(test_db, order_id)["transaction_fee"]
    edit_order(test_db, order_id, items=[_item(shop, "album", 3, 2_000_000)])
    new_fee = order_row(test_db, order_id)["transaction_fee"]
    assert new_fee > old_fee
    edit_order(test_db, order_id, shipping_charge=0, transaction_fee=123)
    assert order_row(test_db, order_id)["transaction_fee"] == 123


def test_products_are_added_and_removed_on_a_waiting_order(test_db, shop):
    order_id = _wait(test_db, shop)
    edit_order(test_db, order_id, items=[_item(shop, "shirt", 4, 3_000_000)])  # the album line goes, a shirt line comes
    (line,) = get_order(test_db, order_id)["items"]
    assert line["product_id"] == shop["shirt"] and line["quantity"] == 4 and line["unit_cost_at_time"] == 500
    assert stock(test_db, "products", shop["shirt"]) == 2 and movements(test_db, order_id) == []


def test_an_edit_that_makes_the_order_fit_leaves_it_waiting(test_db, shop):
    order_id = _wait(test_db, shop)
    edit_order(test_db, order_id, items=[_item(shop, "album", 1)])  # 1 case in stock: it now fits
    assert order_row(test_db, order_id)["stock_committed"] == 0
    assert _flags(test_db) == {order_id: 1}


def test_the_edit_preview_of_a_waiting_order_has_no_stock_cost_or_profit_and_no_blocker(test_db, shop):
    order_id = _wait(test_db, shop)
    plan = plan_order_edit(test_db, order_id, {"items": [_item(shop, "album", 6)], "packaging_kit_id": None})
    assert plan["blockers"] == [] and plan["stock"] == []
    assert plan["figures"]["profit"] == {"before": None, "after": None} and plan["figures"]["cogs"] == {"before": None, "after": None}
    (view,) = plan["lines"]
    assert view["before"]["unit_cost_at_time"] is None and view["after"]["unit_cost_at_time"] is None
    assert view["after"]["quantity"] == 6
    assert order_row(test_db, order_id)["packaging_kit_id"] == shop["kit"]  # the preview wrote nothing


def test_postage_stays_refused_and_an_archived_product_takes_no_more_units(test_db, shop):
    order_id = _wait(test_db, shop)
    plan = plan_order_edit(test_db, order_id, {"postage_cost": 700})
    assert [b["code"] for b in plan["blockers"]] == ["ORDER_AWAITING_MATERIALS"]
    test_db.execute("UPDATE products SET is_active = 0 WHERE id = ?", (shop["shirt"],))
    test_db.commit()
    with pytest.raises(ValidationError) as raised:
        edit_order(test_db, order_id, items=[_item(shop, "album", 3), _item(shop, "shirt", 1)])
    assert raised.value.code == ErrorCode.PRODUCT_INACTIVE
    assert [i["product_id"] for i in get_order(test_db, order_id)["items"]] == [shop["album"]]


def test_a_made_to_order_product_without_a_recipe_cannot_be_added(test_db, shop):
    order_id = _wait(test_db, shop)
    bare = add_product(test_db, "No recipe", cat(test_db, "ALBUM"), 1_000_000, 900_000, made_to_order=True)
    with pytest.raises(ValidationError) as raised:
        edit_order(test_db, order_id, items=[_item(shop, "album", 3), {"product_id": bare, "quantity": 1, "unit_price": 1}])
    assert raised.value.code == ErrorCode.PRODUCT_NO_RECIPE


def test_a_closed_day_does_not_refuse_the_edit_of_a_waiting_order(test_db, shop):
    order_id = _wait(test_db, shop, order_date="2026-11-20")
    test_db.execute("INSERT INTO period_closings (period_start, period_end, net_profit_at_closing) "
                    "VALUES ('2026-11-01', '2026-11-30', 0)")
    test_db.commit()
    edit_order(test_db, order_id, shipping_charge=1, order_date="2026-11-25")
    assert order_row(test_db, order_id)["shipping_charge"] == 1


def test_a_settled_waiting_order_keeps_the_settlement_rules(test_db, shop):
    order_id = _wait(test_db, shop)
    row = order_row(test_db, order_id)
    record_settlement(test_db, shop["zarinpal"], today_local(test_db).isoformat(), 1, order_ids=[order_id])
    with pytest.raises(ConflictError) as raised:
        edit_order(test_db, order_id, shipping_charge=0)
    assert raised.value.code == ErrorCode.ORDER_ALREADY_SETTLED
    edit_order(test_db, order_id, notes="still allowed")
    assert order_row(test_db, order_id)["settlement_id"] is not None and row["stock_committed"] == 0


def test_the_sale_day_of_a_waiting_order_moves_both_moments_and_the_fulfilled_order_keeps_it(test_db, shop):
    order_id = _wait(test_db, shop, order_date="2026-11-20")
    edit_order(test_db, order_id, order_date="2026-11-22")
    row = order_row(test_db, order_id)
    assert row["ordered_at"] == row["order_date"] and local_day(row["order_date"], test_db).isoformat() == "2026-11-22"
    _set_stock(test_db, shop, case=10)
    fulfil_orders(test_db, [order_id])
    done = order_row(test_db, order_id)
    assert local_day(done["ordered_at"], test_db).isoformat() == "2026-11-22" and done["order_date"] != done["ordered_at"]
    # a day before the new sale day is refused at fulfilment
    other = _wait(test_db, shop, lines=[album_line(shop, 30)], order_date="2026-11-24")
    _set_stock(test_db, shop, case=40)
    with pytest.raises(ValidationError) as raised:
        fulfil_orders(test_db, [other], fulfil_date="2026-11-23")
    assert raised.value.code == ErrorCode.FULFIL_DATE_BEFORE_ORDER


# ------------------------------------------------------------------------------------------------ the waiting list


def test_the_waiting_list_summary_days_and_money_held(test_db, shop):
    assert list_awaiting(test_db) == {"summary": {"count": 0, "oldest_order_date": None, "money_held": 0}, "orders": []}
    today = today_local(test_db)
    older = _wait(test_db, shop, order_date="2026-11-20")
    pending = _wait(test_db, shop, status="PENDING", lines=[shirt_line(shop, 9)], packaging_kit_id=None)
    result = list_awaiting(test_db)
    assert result["summary"]["count"] == 2 and result["summary"]["oldest_order_date"] == order_row(test_db, older)["order_date"]
    paid = get_order(test_db, older)
    assert result["summary"]["money_held"] == paid["customer_total"] - paid["order"]["transaction_fee"]  # the PENDING one is not money held
    by_id = {o["id"]: o for o in result["orders"]}
    assert by_id[older]["days_waiting"] == (today - local_day(order_row(test_db, older)["order_date"], test_db)).days
    assert by_id[pending]["days_waiting"] == 0 and by_id[older]["awaiting_materials"] == 1 and by_id[older]["profit"] is None
    assert [i["quantity"] for i in by_id[pending]["items"]] == [9]
    assert [o["id"] for o in result["orders"]] == [older, pending] or by_id[older]["order_date"] <= by_id[pending]["order_date"]


def test_the_oldest_order_is_marked_can_be_sent_first_and_the_flags_follow_a_restock_an_edit_and_a_fulfilment(test_db, shop):
    older = _wait(test_db, shop, lines=[album_line(shop, 2)], order_date="2026-11-20", packaging_kit_id=None)
    younger = _wait(test_db, shop, lines=[album_line(shop, 2)], order_date="2026-11-25", packaging_kit_id=None)
    assert [o["id"] for o in list_awaiting(test_db)["orders"]] == [older, younger]
    assert _flags(test_db) == {older: 0, younger: 0}  # 1 case in stock, 2 needed each
    first = list_awaiting(test_db)["orders"][0]
    assert [(s["item_name"], s["missing"]) for s in first["shortages_alone"]] == [("CD case", 1)]

    _set_stock(test_db, shop, case=3)  # a partial restock: enough for one order
    assert _flags(test_db) == {older: 1, younger: 0}  # the oldest fits first and the younger no longer does
    assert [s["missing"] for s in next(o for o in list_awaiting(test_db)["orders"] if o["id"] == younger)["shortages_alone"]] == []
    # the younger one is short only because the older one comes first: against the whole stock it would fit

    edit_order(test_db, younger, items=[_item(shop, "album", 1)])  # the younger one needs less
    assert _flags(test_db) == {older: 1, younger: 1}  # 2 + 1 cases = 3

    fulfil_orders(test_db, [older])
    assert _flags(test_db) == {younger: 1}
    _set_stock(test_db, shop, case=0)
    assert _flags(test_db) == {younger: 0}


def test_an_order_that_would_be_refused_whatever_the_stock_is_never_marked(test_db, shop):
    test_db.execute("UPDATE products SET unit_cost = NULL, current_stock = 0 WHERE id = ?", (shop["shirt"],))
    test_db.commit()
    no_cost = _wait(test_db, shop, lines=[shirt_line(shop, 1)], packaging_kit_id=None)
    result = list_awaiting(test_db)["orders"][0]
    assert result["id"] == no_cost and result["fifo_fulfillable"] == 0 and result["problem"] == "PRODUCT_NO_UNIT_COST"
    test_db.execute("DELETE FROM product_recipe WHERE product_id = ?", (shop["album"],))
    bare = _wait(test_db, shop, lines=[shirt_line(shop, 5)], packaging_kit_id=None)
    test_db.execute("UPDATE products SET made_to_order = 1 WHERE id = ?", (shop["shirt"],))
    test_db.commit()
    by_id = {o["id"]: o for o in list_awaiting(test_db)["orders"]}
    assert by_id[bare]["problem"] == "PRODUCT_NO_RECIPE" and by_id[bare]["fifo_fulfillable"] == 0


# ------------------------------------------------------------------------------------------------ the shopping list


def test_the_shopping_list_sums_every_waiting_order_minus_the_stock(test_db, shop):
    test_db.execute("UPDATE materials SET min_stock = 5 WHERE id = ?", (shop["case"],))
    test_db.commit()
    a = _wait(test_db, shop, lines=[album_line(shop, 3), shirt_line(shop, 1)], order_date="2026-11-20")  # case 3, disc 3, box 1
    b = _wait(test_db, shop, lines=[album_line(shop, 4)], order_date="2026-11-25")  # case 4, disc 4, box 1
    items = {(i["item_type"], i["item_id"]): i for i in shopping_list(test_db)}
    case = items[("MATERIAL", shop["case"])]
    assert (case["needed"], case["in_stock"], case["to_buy"], case["min_stock"], case["to_min"]) == (7, 1, 6, 5, 11)
    assert case["orders"] == [{"order_id": a, "invoice_number": "INV-000001", "quantity": 3},
                              {"order_id": b, "invoice_number": "INV-000002", "quantity": 4}]
    disc = items[("MATERIAL", shop["disc"])]
    assert (disc["needed"], disc["to_buy"], disc["min_stock"], disc["to_min"]) == (7, 0, None, 0)  # 40 in stock
    box = items[("MATERIAL", shop["box"])]
    assert (box["needed"], box["in_stock"], box["to_buy"]) == (2, 5, 0)
    shirt = items[("PRODUCT", shop["shirt"])]
    assert (shirt["needed"], shirt["to_buy"], shirt["no_cost"]) == (1, 0, False)
    assert ("MATERIAL", shop["printing"]) not in items  # a service has no stock
    assert [i["item_id"] for i in shopping_list(test_db)][0] == shop["case"]  # what to buy most comes first


def test_the_shopping_list_gives_finished_stock_to_the_older_order_and_asks_for_a_short_product(test_db, shop):
    record_stock_adjustment(test_db, "PRODUCT", shop["album"], 2, "ADJUSTMENT", unit_cost=1_000)
    test_db.commit()
    older = _wait(test_db, shop, lines=[album_line(shop, 4)], order_date="2026-11-20", packaging_kit_id=None)  # 2 finished + 2 made
    younger = _wait(test_db, shop, lines=[album_line(shop, 2), shirt_line(shop, 5)], order_date="2026-11-25", packaging_kit_id=None)
    items = {(i["item_type"], i["item_id"]): i for i in shopping_list(test_db)}
    case = items[("MATERIAL", shop["case"])]
    assert case["needed"] == 4 and case["orders"] == [{"order_id": older, "invoice_number": "INV-000001", "quantity": 2},
                                                      {"order_id": younger, "invoice_number": "INV-000002", "quantity": 2}]
    assert items[("PRODUCT", shop["album"])]["needed"] == 2 and items[("PRODUCT", shop["album"])]["orders"][0]["order_id"] == older
    shirt = items[("PRODUCT", shop["shirt"])]
    assert (shirt["needed"], shirt["in_stock"], shirt["to_buy"]) == (5, 2, 3)  # a finished product: ask for what is missing


def test_the_shopping_list_updates_after_an_edit_a_restock_and_a_fulfilment(test_db, shop):
    assert shopping_list(test_db) == []
    a = _wait(test_db, shop, lines=[album_line(shop, 3)], packaging_kit_id=None)
    case = lambda: next(i for i in shopping_list(test_db) if i["item_id"] == shop["case"])  # noqa: E731
    assert (case()["needed"], case()["to_buy"]) == (3, 2)
    edit_order(test_db, a, items=[_item(shop, "album", 6)])
    assert (case()["needed"], case()["to_buy"]) == (6, 5)
    _set_stock(test_db, shop, case=6)
    assert case()["to_buy"] == 0
    fulfil_orders(test_db, [a])
    assert shopping_list(test_db) == []


def test_a_product_without_a_cost_is_flagged_in_the_shopping_list(test_db, shop):
    test_db.execute("UPDATE products SET unit_cost = NULL WHERE id = ?", (shop["shirt"],))
    test_db.commit()
    _wait(test_db, shop, lines=[shirt_line(shop, 5)], packaging_kit_id=None)
    (row,) = [i for i in shopping_list(test_db) if i["item_type"] == "PRODUCT"]
    assert row["no_cost"] is True and (row["needed"], row["to_buy"]) == (5, 3)
