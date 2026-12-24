"""Stock that orders waiting for materials still need (accounting-rules section 25): no write takes it unasked, a sale
or an edit can wait instead, and the materials check is the same for every payment method."""

from contextlib import contextmanager

import pytest

from db.adjustments import record_stock_adjustment, update_waste
from db.awaiting import fulfil_orders, plan_fulfil
from db.consignees import add_consignee
from db.consignments import record_handover
from db.errors import ConflictError, ErrorCode, InsufficientStockError
from db.order_edits import edit_order
from db.order_lots import open_lots
from db.order_voids import correct_order, void_order
from db.orders import record_order, update_order_status
from db.payment_methods import add_payment_method
from db.production import run_production_batch
from db.products import add_product
from db.recipes import add_recipe_item
from db.stocktake import apply_stocktake
from db.waiting_stock import taking_waiting_stock
from tests.awaiting_helpers import album_line, build_shop, movements, order_row, shirt_line, stock
from tests.helpers import cat
from tools.integrity_check.checks import check_awaiting_orders, check_order_lots, check_voided_orders

RULES = {"IMMEDIATE": None, "DAYS_AFTER": 1, "DAY_OF_NEXT_MONTH": 6}


def _sell(conn, shop, quantity=1, status="PAID", method=None, **kwargs):
    return record_order(conn, "WEBSITE", [album_line(shop, quantity)], status=status, packaging_kit_id=shop["kit"],
                        payment_method_id=method or shop["cash"], **kwargs)


def _wait(conn, shop, quantity=3):
    return _sell(conn, shop, quantity, method=shop["zarinpal"], awaiting_materials=True)


def _snapshot(conn):
    tables = ("orders", "order_items", "stock_movements", "audit_log", "counters", "materials", "products")
    return {t: [tuple(r) for r in conn.execute(f"SELECT * FROM {t}")] for t in tables}


@contextmanager
def _refused(conn, *waiting_ids):
    """The block is refused for exactly these waiting orders, and writes nothing."""
    before = _snapshot(conn)
    with pytest.raises(ConflictError) as raised:
        yield
    assert raised.value.code == ErrorCode.STOCK_WANTED_BY_WAITING
    assert [o["order_id"] for o in raised.value.details["orders"]] == list(waiting_ids)
    assert _snapshot(conn) == before


@pytest.fixture
def shop(test_db):
    return build_shop(test_db)  # one CD case on the shelf


# ------------------------------------------------------------------------------------------- the payment method


@pytest.mark.parametrize("rule", RULES)
@pytest.mark.parametrize("status", ["PENDING", "PAID", "COMPLETED"])
def test_without_the_material_every_payment_method_is_refused(test_db, rule, status):
    shop = build_shop(test_db, case_stock=0)
    method = add_payment_method(test_db, "Fictional method", rule, settlement_days=RULES[rule])
    with pytest.raises(InsufficientStockError):
        _sell(test_db, shop, method=method, status=status)
    assert test_db.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0


@pytest.mark.parametrize("rule", RULES)
@pytest.mark.parametrize("status", ["PENDING", "PAID"])
def test_without_the_material_every_payment_method_can_wait(test_db, rule, status):
    shop = build_shop(test_db, case_stock=0)
    method = add_payment_method(test_db, "Fictional method", rule, settlement_days=RULES[rule])
    order_id = _sell(test_db, shop, method=method, status=status, awaiting_materials=True)
    assert order_row(test_db, order_id)["stock_committed"] == 0
    assert movements(test_db, order_id) == []


# ------------------------------------------------------------------------------------------------- a new sale


def test_a_sale_of_material_that_an_older_order_waits_for_asks_first(test_db, shop):
    older = _wait(test_db, shop)
    card = add_payment_method(test_db, "Fictional card to card", "IMMEDIATE")
    with _refused(test_db, older):
        _sell(test_db, shop, method=card)
    with pytest.raises(ConflictError) as raised:
        _sell(test_db, shop, method=card)
    [order] = raised.value.details["orders"]
    assert order["invoice_number"] == order_row(test_db, older)["invoice_number"]
    [item] = order["items"]
    assert (item["item_name"], item["needed"], item["missing"]) == ("CD case", 3, 3)


def test_that_sale_can_wait_although_the_stock_is_enough(test_db, shop):
    _wait(test_db, shop)
    newer = _sell(test_db, shop, awaiting_materials=True)
    assert order_row(test_db, newer)["stock_committed"] == 0
    assert movements(test_db, newer) == []
    assert stock(test_db, "materials", shop["case"]) == 1


def test_or_it_takes_the_stock_when_told_to(test_db, shop):
    older = _wait(test_db, shop)
    with taking_waiting_stock():
        newer = _sell(test_db, shop)
    assert order_row(test_db, newer)["stock_committed"] == 1
    assert order_row(test_db, older)["stock_committed"] == 0
    assert stock(test_db, "materials", shop["case"]) == 0


def test_every_waiting_order_left_short_is_named_oldest_first(test_db):
    shop = build_shop(test_db, case_stock=10)
    test_db.execute("UPDATE materials SET current_stock = 0 WHERE id = ?", (shop["case"],))
    first, second = _wait(test_db, shop, 3), _wait(test_db, shop, 6)
    test_db.execute("UPDATE materials SET current_stock = 10 WHERE id = ?", (shop["case"],))
    _sell(test_db, shop, 1)  # 9 left: both are still covered, nothing to ask
    with _refused(test_db, second):
        _sell(test_db, shop, 1)  # 8 left: the second is one short
    with _refused(test_db, first, second):
        _sell(test_db, shop, 7)


def test_a_sale_that_touches_nothing_waited_for_is_not_asked_and_cannot_wait(test_db, shop):
    _wait(test_db, shop)
    with pytest.raises(ConflictError) as raised:
        record_order(test_db, "WEBSITE", [shirt_line(shop)], packaging_kit_id=None, payment_method_id=shop["cash"],
                     status="PAID", awaiting_materials=True)
    assert raised.value.code == ErrorCode.ORDER_NOT_SHORT
    record_order(test_db, "WEBSITE", [shirt_line(shop)], packaging_kit_id=None, payment_method_id=shop["cash"])


# ----------------------------------------------------------------------------------- a draft that becomes a sale


def test_a_draft_made_final_asks_and_can_wait(test_db, shop):
    older = _wait(test_db, shop)
    draft = _sell(test_db, shop, status="DRAFT")
    with _refused(test_db, older):
        update_order_status(test_db, draft, "PAID")
    update_order_status(test_db, draft, "PAID", awaiting_materials=True)
    row = order_row(test_db, draft)
    assert (row["status"], row["stock_committed"]) == ("PAID", 0) and row["paid_date"] is not None
    assert movements(test_db, draft) == []


def test_a_draft_made_final_can_take_the_stock(test_db, shop):
    _wait(test_db, shop)
    draft = _sell(test_db, shop, status="DRAFT")
    with taking_waiting_stock():
        update_order_status(test_db, draft, "PAID")
    assert order_row(test_db, draft)["stock_committed"] == 1


# ------------------------------------------------------------------------------------------------------ an edit


def _committed_then_waiting(conn):
    """A sale of one album (case stock 2 -> 1), then an order that waits for three."""
    shop = build_shop(conn, case_stock=2)
    sold = _sell(conn, shop, 1)
    return shop, sold, _wait(conn, shop)


def _two_albums(shop):
    return [album_line(shop, 2)]


def test_an_edit_that_adds_waited_for_material_asks(test_db):
    shop, sold, older = _committed_then_waiting(test_db)
    with _refused(test_db, older):
        edit_order(test_db, sold, items=_two_albums(shop))


def test_an_edit_can_take_the_stock(test_db):
    shop, sold, _ = _committed_then_waiting(test_db)
    with taking_waiting_stock():
        edit_order(test_db, sold, items=_two_albums(shop))
    assert stock(test_db, "materials", shop["case"]) == 0


def test_an_edit_saved_as_waiting_hands_the_stock_back(test_db):
    shop, sold, older = _committed_then_waiting(test_db)
    box = stock(test_db, "materials", shop["box"])
    edit_order(test_db, sold, items=_two_albums(shop), awaiting_materials=True)
    row = order_row(test_db, sold)
    assert (row["status"], row["stock_committed"], row["packaging_cost"], row["postage_cost"]) == ("PAID", 0, 0, 0)
    assert row["order_date"] == row["ordered_at"]
    assert stock(test_db, "materials", shop["case"]) == 2 and stock(test_db, "materials", shop["box"]) == box + 1
    assert sum(m["quantity_change"] for m in movements(test_db, sold) if m["item_id"] == shop["case"]
               and m["item_type"] == "MATERIAL") == 0
    for check in (check_awaiting_orders, check_order_lots):
        assert check(test_db, 20).fails == []
    test_db.execute("UPDATE materials SET current_stock = 10 WHERE id = ?", (shop["case"],))
    fulfil_orders(test_db, [older, sold])
    assert order_row(test_db, sold)["stock_committed"] == 1 and stock(test_db, "materials", shop["case"]) == 5


def test_an_order_put_back_to_waiting_passes_the_checks_when_fulfilled_or_voided(test_db):
    shop, sold, older = _committed_then_waiting(test_db)
    edit_order(test_db, sold, items=_two_albums(shop), awaiting_materials=True)
    test_db.execute("UPDATE materials SET current_stock = 10 WHERE id = ?", (shop["case"],))
    fulfil_orders(test_db, [older, sold])
    assert check_order_lots(test_db, 20).fails == []
    assert open_lots(test_db, older) and open_lots(test_db, sold)
    void_order(test_db, sold, "fictional mistake")
    target = _sell(test_db, shop, 1)
    test_db.execute("UPDATE materials SET current_stock = 1 WHERE id = ?", (shop["case"],))
    _wait(test_db, shop, 3)
    edit_order(test_db, target, items=_two_albums(shop), awaiting_materials=True)
    void_order(test_db, target, "fictional mistake")
    for check in (check_voided_orders, check_order_lots, check_awaiting_orders):
        assert check(test_db, 20).fails == []


def test_the_fulfilment_preview_lists_only_the_new_take(test_db):
    shop, sold, older = _committed_then_waiting(test_db)
    edit_order(test_db, sold, items=_two_albums(shop), awaiting_materials=True)
    test_db.execute("UPDATE materials SET current_stock = 10 WHERE id = ?", (shop["case"],))
    with taking_waiting_stock():
        [order] = plan_fulfil(test_db, [sold])["orders"]
    taken = {m["material_id"]: m["quantity"] for m in order["materials"]}
    assert len(order["materials"]) == len(taken) and taken[shop["case"]] == 2 and min(taken.values()) > 0


def test_a_count_made_while_it_waited_does_not_lock_the_fulfilled_order(test_db):
    shop, sold, older = _committed_then_waiting(test_db)
    edit_order(test_db, sold, items=_two_albums(shop), awaiting_materials=True)
    apply_stocktake(test_db, [{"item_type": "MATERIAL", "item_id": shop["case"], "counted": 10, "system_quantity": 2}])
    fulfil_orders(test_db, [older, sold])
    void_order(test_db, sold, "fictional mistake")
    assert stock(test_db, "materials", shop["case"]) == 7


def test_a_completed_order_cannot_be_put_back_to_waiting(test_db):
    shop, sold, _ = _committed_then_waiting(test_db)
    update_order_status(test_db, sold, "COMPLETED")
    before = _snapshot(test_db)
    with pytest.raises(ConflictError) as raised:
        edit_order(test_db, sold, items=_two_albums(shop), awaiting_materials=True)
    assert raised.value.code == ErrorCode.ORDER_EDIT_NOT_ALLOWED
    assert _snapshot(test_db) == before


# ------------------------------------------------------------------------------------- every other stock taker


def test_fulfilling_a_younger_order_asks_about_the_older_one(test_db, shop):
    test_db.execute("UPDATE materials SET current_stock = 0 WHERE id = ?", (shop["case"],))
    older, younger = _wait(test_db, shop, 3), _wait(test_db, shop, 1)
    test_db.execute("UPDATE materials SET current_stock = 1 WHERE id = ?", (shop["case"],))
    with _refused(test_db, older):
        fulfil_orders(test_db, [younger])
    with taking_waiting_stock():
        fulfil_orders(test_db, [younger])


def test_fulfilling_the_oldest_first_asks_nothing(test_db, shop):
    test_db.execute("UPDATE materials SET current_stock = 0 WHERE id = ?", (shop["case"],))
    older, _ = _wait(test_db, shop, 3), _wait(test_db, shop, 1)
    test_db.execute("UPDATE materials SET current_stock = 3 WHERE id = ?", (shop["case"],))
    fulfil_orders(test_db, [older])


def test_a_hand_over_a_waste_and_a_count_down_ask(test_db, shop):
    older = _wait(test_db, shop)
    consignee = add_consignee(test_db, "Fictional Store")
    with _refused(test_db, older):
        record_handover(test_db, consignee, [{"product_id": shop["album"], "quantity": 1}])
    with _refused(test_db, older):
        record_stock_adjustment(test_db, "MATERIAL", shop["case"], -1, "WASTE")
    with _refused(test_db, older):
        record_stock_adjustment(test_db, "MATERIAL", shop["case"], -1, "ADJUSTMENT")
    record_stock_adjustment(test_db, "MATERIAL", shop["case"], 1, "ADJUSTMENT")  # adding never asks
    with taking_waiting_stock():
        record_stock_adjustment(test_db, "MATERIAL", shop["case"], -1, "WASTE")


def test_editing_a_waste_entry_upwards_asks(test_db):
    shop = build_shop(test_db, case_stock=3)
    test_db.execute("UPDATE materials SET current_stock = 0 WHERE id = ?", (shop["case"],))
    older = _wait(test_db, shop)
    test_db.execute("UPDATE materials SET current_stock = 3 WHERE id = ?", (shop["case"],))
    with taking_waiting_stock():
        record_stock_adjustment(test_db, "MATERIAL", shop["case"], -1, "WASTE")
    waste = test_db.execute("SELECT MAX(id) FROM stock_movements WHERE reason = 'WASTE'").fetchone()[0]
    with _refused(test_db, older):
        update_waste(test_db, waste, quantity=2)


def test_a_production_run_of_something_else_asks(test_db, shop):
    older = _wait(test_db, shop)
    other = add_product(test_db, "Fictional Box Set", cat(test_db, "ALBUM"), 9_000_000, 6_000_000)
    add_recipe_item(test_db, other, shop["case"], 1)
    with _refused(test_db, older):
        run_production_batch(test_db, other, 1)


def test_producing_what_the_order_waits_for_asks_nothing(test_db, shop):
    _wait(test_db, shop)
    run_production_batch(test_db, shop["album"], 1)  # the order is no shorter than before


def test_a_correction_that_takes_what_it_gives_back_asks_nothing(test_db):
    shop, sold, _ = _committed_then_waiting(test_db)
    correct_order(test_db, sold, "fictional mistake", "WEBSITE", [album_line(shop, 1)], packaging_kit_id=shop["kit"],
                  payment_method_id=shop["cash"], status="PAID")
    assert stock(test_db, "materials", shop["case"]) == 1
