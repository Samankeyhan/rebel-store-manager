"""Order edit of the packaging kit and of line prices (db/order_edits.py, db/order_edit_stock.py, db/order_lots.py;
accounting-rules section 20 "Lots" and "Edit: lines and kit"): open lots, the kit swap and its costs, counted materials
(stock stays, only the order's books move), void / cancel after an edit, and integrity check l."""

from datetime import date
from fractions import Fraction

import pytest

import db.orders
import db.settlements
import db.timeutil
from db.audit import list_audit_log
from db.distributions import record_profit_distribution
from db.errors import ConflictError, ErrorCode, InsufficientStockError, NotFoundError, ValidationError
from db.materials import add_material, get_material
from db.order_edits import edit_order, plan_order_edit
from db.order_lots import cost_after_return, counted_after, open_lots, replay, sale_point
from db.order_voids import plan_void, void_order
from db.orders import get_order, record_order
from db.packaging import add_kit_item, create_kit, deactivate_kit
from db.partners import add_partner
from db.payment_methods import add_payment_method
from db.reports import get_profit_and_loss
from db.returns import process_return
from db.settlements import get_pending, record_settlement
from db.stocktake import apply_stocktake
from tests.helpers import stocked_product
from tests.test_integrity_check import fails, run

TODAY = date(2026, 11, 13)
DAY = "2026-11-01"


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    for module in (db.orders, db.timeutil, db.settlements):
        monkeypatch.setattr(module, "today_local", lambda conn=None: TODAY)


@pytest.fixture
def shop(test_db):
    box = add_material(test_db, "Box", "STOCK", 2_000, initial_stock=10)
    tape = add_material(test_db, "Tape", "STOCK", 300, unit="m", initial_stock=20)
    sticker = add_material(test_db, "Sticker", "STOCK", 100, initial_stock=50)
    small = create_kit(test_db, "Small kit")
    add_kit_item(test_db, small, box, 1)
    add_kit_item(test_db, small, tape, 0.5)
    big = create_kit(test_db, "Big kit")
    add_kit_item(test_db, big, box, 2)
    add_kit_item(test_db, big, sticker, 3)
    return {
        "product": stocked_product(test_db, stock=50, unit_cost=400_000),
        "other": stocked_product(test_db, "Second LP", stock=50, unit_cost=150_000),
        "card": add_payment_method(test_db, "Card", "IMMEDIATE"),
        "zarinpal": add_payment_method(test_db, "Zarinpal", "DAYS_AFTER", 1, fee_bps=50, fee_fixed=5_000, fee_cap=160_000),
        "box": box, "tape": tape, "sticker": sticker, "small": small, "big": big,
    }


def _sell(conn, shop, kit="small", method="zarinpal", lines=None, **kwargs):
    kwargs.setdefault("order_date", DAY)
    kwargs.setdefault("shipping_charge", 0)
    kwargs.setdefault("postage_cost", 0)
    kwargs.setdefault("status", "PAID")
    lines = lines or [{"product_id": shop["product"], "quantity": 2, "unit_price": 1_000_000}]
    return record_order(conn, "INSTAGRAM", lines, packaging_kit_id=shop[kit] if kit else None,
                        payment_method_id=shop[method], **kwargs)


def _row(conn, order_id):
    return dict(conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone())


def _stock(conn, material_id):
    m = get_material(conn, material_id)
    return m["current_stock"], m["unit_cost"]


def _items(conn, order_id):
    return [{"product_id": i["product_id"], "quantity": i["quantity"], "unit_price": i["list_unit_price"],
             "discount_amount": i["discount_amount"], "discount_reason": i["discount_reason"]}
            for i in get_order(conn, order_id)["items"]]


def _count(conn, item_type, item_id, counted, day="2026-11-05"):
    current = conn.execute(
        f"SELECT current_stock FROM {'materials' if item_type == 'MATERIAL' else 'products'} WHERE id = ?", (item_id,)
    ).fetchone()[0]
    apply_stocktake(conn, [{"item_type": item_type, "item_id": item_id, "counted": counted, "system_quantity": current}],
                    stocktake_date=day)


# ------------------------------------------------------------------ lots


def _mv(id, qty, reason="PACKAGING", cost=10, item=1):
    return {"id": id, "item_type": "MATERIAL", "item_id": item, "quantity_change": qty, "reason": reason,
            "unit_cost_at_time": cost}


def test_replay_opens_lots_on_negatives_and_closes_newest_first():
    lots, excess = replay([_mv(1, -2, cost=10), _mv(2, -3, cost=20), _mv(3, 4)])
    assert excess == {}
    assert [(lot["id"], lot["quantity"], lot["cost"]) for lot in lots[("MATERIAL", 1, "PACKAGING")]] == [(1, 1, 10)]
    assert lots[("MATERIAL", 1, "PACKAGING")][0]["raw"] is None  # partly closed


def test_replay_keeps_whole_lots_exact_and_reports_excess():
    lots, excess = replay([_mv(1, -0.0005, reason="PRODUCTION_CONSUMPTION"), _mv(2, 0.5, reason="SALE")])
    assert lots[("MATERIAL", 1, "PRODUCTION_CONSUMPTION")][0]["raw"] == 0.0005
    assert excess == {("MATERIAL", 1, "SALE"): Fraction(1, 2)}


def test_buckets_are_per_reason_so_a_material_in_recipe_and_kit_stays_apart():
    lots, _ = replay([_mv(1, -1, reason="PRODUCTION_CONSUMPTION"), _mv(2, -2), _mv(3, 2)])
    assert ("MATERIAL", 1, "PACKAGING") not in lots
    assert lots[("MATERIAL", 1, "PRODUCTION_CONSUMPTION")][0]["quantity"] == 1


def test_an_unedited_order_has_its_movements_as_open_lots(test_db, shop):
    order_id = _sell(test_db, shop)
    lots = open_lots(test_db, order_id)
    assert set(lots) == {("PRODUCT", shop["product"], "SALE"), ("MATERIAL", shop["box"], "PACKAGING"),
                         ("MATERIAL", shop["tape"], "PACKAGING")}
    first = test_db.execute("SELECT MIN(id) FROM stock_movements WHERE reference_order_id = ?", (order_id,)).fetchone()[0]
    assert sale_point(test_db, order_id) == first


def test_cost_after_return_blends_known_costs_and_keeps_an_unknown_one():
    assert cost_after_return(10, 1_000, [(Fraction(2), 1_600)], False) == 1_100
    assert cost_after_return(10, 1_000, [(Fraction(2), None)], False) == 1_000
    assert cost_after_return(0, 0, [(Fraction(1), 700)], True) == 700  # a material at 0 = not entered


# ------------------------------------------------------------------ kit edit


def test_a_kit_swap_returns_the_old_lots_takes_the_new_kit_and_reprices(test_db, shop):
    order_id = _sell(test_db, shop)
    assert _stock(test_db, shop["box"])[0] == 9 and _stock(test_db, shop["tape"])[0] == 19.5
    assert _row(test_db, order_id)["packaging_cost"] == 2_150
    profit = get_order(test_db, order_id)["profit"]

    edit_order(test_db, order_id, packaging_kit_id=shop["big"])

    assert _stock(test_db, shop["box"])[0] == 8  # 9 + 1 back − 2
    assert _stock(test_db, shop["tape"])[0] == 20
    assert _stock(test_db, shop["sticker"])[0] == 47
    row = _row(test_db, order_id)
    assert (row["packaging_kit_id"], row["packaging_cost"]) == (shop["big"], 4_300)
    assert get_order(test_db, order_id)["profit"] == profit - 2_150
    lots = open_lots(test_db, order_id)
    assert {k: sum(l["quantity"] for l in v) for k, v in lots.items() if k[2] == "PACKAGING"} == {
        ("MATERIAL", shop["box"], "PACKAGING"): 2, ("MATERIAL", shop["sticker"], "PACKAGING"): 3}
    back = test_db.execute(
        "SELECT item_id, quantity_change, unit_cost_at_time, notes FROM stock_movements "
        "WHERE reference_order_id = ? AND reason = 'PACKAGING' AND quantity_change > 0 ORDER BY id", (order_id,)
    ).fetchall()
    assert [(r[0], r[1], r[2]) for r in back] == [(shop["box"], 1, 2_000), (shop["tape"], 0.5, 300)]
    assert back[0][3].startswith("ویرایش سفارش INV-")


def test_returned_stock_comes_back_at_its_frozen_cost_by_weighted_average(test_db, shop):
    order_id = _sell(test_db, shop)
    test_db.execute("UPDATE materials SET unit_cost = 2900 WHERE id = ?", (shop["box"],))
    edit_order(test_db, order_id, packaging_kit_id=None)
    # 9 boxes at 2,900 plus 1 back at its frozen 2,000 → 2,810
    assert _stock(test_db, shop["box"]) == (10, 2_810)
    row = _row(test_db, order_id)
    assert (row["packaging_kit_id"], row["packaging_cost"]) == (None, 0)
    assert not [k for k in open_lots(test_db, order_id) if k[2] == "PACKAGING"]


def test_a_kit_added_to_an_order_without_one_is_taken_at_todays_cost(test_db, shop):
    order_id = _sell(test_db, shop, kit=None)
    edit_order(test_db, order_id, packaging_kit_id=shop["small"])
    assert _row(test_db, order_id)["packaging_cost"] == 2_150
    assert _stock(test_db, shop["box"])[0] == 9


def test_the_same_kit_is_no_change_and_writes_nothing(test_db, shop):
    order_id = _sell(test_db, shop)
    count = test_db.execute("SELECT COUNT(*) FROM stock_movements").fetchone()[0]
    edit_order(test_db, order_id, packaging_kit_id=shop["small"], notes="x")
    assert test_db.execute("SELECT COUNT(*) FROM stock_movements").fetchone()[0] == count


def test_a_short_material_refuses_the_kit_and_the_preview_names_it(test_db, shop):
    order_id = _sell(test_db, shop)
    test_db.execute("UPDATE materials SET current_stock = 1 WHERE id = ?", (shop["sticker"],))
    preview = plan_order_edit(test_db, order_id, {"packaging_kit_id": shop["big"]})
    assert preview["blockers"] == [{"code": "INSUFFICIENT_STOCK",
                                    "details": {"item_name": "Sticker", "needed": 3.0, "available": 1.0}}]
    before = _row(test_db, order_id)
    with pytest.raises(InsufficientStockError):
        edit_order(test_db, order_id, packaging_kit_id=shop["big"])
    assert _row(test_db, order_id) == before and _stock(test_db, shop["sticker"])[0] == 1


def test_stock_given_back_by_the_same_edit_counts_for_the_new_kit(test_db, shop):
    order_id = _sell(test_db, shop)  # holds 1 box out
    test_db.execute("UPDATE materials SET current_stock = 1 WHERE id = ?", (shop["box"],))
    edit_order(test_db, order_id, packaging_kit_id=shop["big"])  # 1 + 1 back = 2 needed
    assert _stock(test_db, shop["box"])[0] == 0


def test_an_inactive_or_unknown_kit_is_refused(test_db, shop):
    order_id = _sell(test_db, shop)
    deactivate_kit(test_db, shop["big"])
    with pytest.raises(ValidationError) as exc_info:
        edit_order(test_db, order_id, packaging_kit_id=shop["big"])
    assert exc_info.value.code == ErrorCode.PACKAGING_KIT_INACTIVE
    with pytest.raises(NotFoundError):
        edit_order(test_db, order_id, packaging_kit_id=9999)


def test_the_preview_lists_stock_and_packaging_cost_and_writes_nothing(test_db, shop):
    order_id = _sell(test_db, shop)
    count = test_db.execute("SELECT COUNT(*) FROM stock_movements").fetchone()[0]
    preview = plan_order_edit(test_db, order_id, {"packaging_kit_id": shop["big"]})
    assert test_db.execute("SELECT COUNT(*) FROM stock_movements").fetchone()[0] == count
    assert preview["figures"]["packaging_cost"] == {"before": 2_150, "after": 4_300}
    assert {(r["name"], r["out"], r["returned"], r["counted_on"]) for r in preview["stock"]} == {
        ("Box", 2.0, 1.0, None), ("Tape", 0.0, 0.5, None), ("Sticker", 3.0, 0.0, None)}
    assert preview["changes"] == [{"field": "packaging_kit_id", "before": shop["small"], "after": shop["big"]}]


# ------------------------------------------------------------------ counted after the sale (option B)


def test_a_counted_material_keeps_its_stock_and_only_the_books_move(test_db, shop):
    order_id = _sell(test_db, shop)
    _count(test_db, "MATERIAL", shop["box"], 9)  # a count after the sale that found the shelf as the system had it
    _count(test_db, "MATERIAL", shop["tape"], 19)  # tape counted lower
    assert counted_after(test_db, order_id, {("MATERIAL", shop["box"])}) == {}  # no difference: no trace
    assert set(counted_after(test_db, order_id, {("MATERIAL", shop["tape"])})) == {("MATERIAL", shop["tape"])}
    tape_before = _stock(test_db, shop["tape"])
    pnl_before = get_profit_and_loss(test_db, DAY, DAY)["packaging_cost"]

    preview = plan_order_edit(test_db, order_id, {"packaging_kit_id": None})
    assert {r["name"]: r["counted_on"] for r in preview["stock"]} == {"Box": None, "Tape": "2026-11-05"}
    edit_order(test_db, order_id, packaging_kit_id=None)

    assert _stock(test_db, shop["tape"]) == tape_before  # stays as counted, cost unchanged
    assert _stock(test_db, shop["box"])[0] == 10  # not counted after: comes back
    pair = test_db.execute(
        "SELECT reason, quantity_change, notes FROM stock_movements WHERE reference_order_id = ? AND item_id = ? "
        "AND id > (SELECT MAX(id) FROM stock_movements WHERE notes LIKE 'شمارش موجودی%') ORDER BY id",
        (order_id, shop["tape"]),
    ).fetchall()
    assert [(r[0], r[1]) for r in pair] == [("PACKAGING", 0.5), ("ADJUSTMENT", -0.5)]
    assert pair[1][2].endswith("شمرده‌شده در شمارش ۱۴۰۵/۰۸/۱۴")
    assert get_profit_and_loss(test_db, DAY, DAY)["packaging_cost"] == pnl_before - 2_150  # once, in the P&L
    results = run(test_db)
    assert results["l"].status == "PASS"
    assert not [r for r in fails(results, "d1") if "materials" in r]  # products here are stocked without a movement


def test_a_counted_material_taken_by_a_new_kit_writes_the_pair_and_no_stock(test_db, shop):
    order_id = _sell(test_db, shop, kit=None)
    _count(test_db, "MATERIAL", shop["sticker"], 48)
    edit_order(test_db, order_id, packaging_kit_id=shop["big"])
    assert _stock(test_db, shop["sticker"])[0] == 48
    assert _stock(test_db, shop["box"])[0] == 8
    adjustments = test_db.execute(
        "SELECT quantity_change FROM stock_movements WHERE reason = 'ADJUSTMENT' AND reference_order_id = ?", (order_id,)
    ).fetchall()
    assert [r[0] for r in adjustments] == [3.0]
    # The counted sticker is still out on the order and a stocktake came after the sale: a void is refused.
    assert [b["code"] for b in plan_void(test_db, order_id)["blockers"]] == ["STOCKTAKE_AFTER_SALE"]
    assert run(test_db)["l"].status == "PASS"


def test_a_count_with_no_difference_leaves_no_trace(test_db, shop):
    order_id = _sell(test_db, shop)
    _count(test_db, "MATERIAL", shop["box"], 9)
    assert test_db.execute("SELECT COUNT(*) FROM stock_movements WHERE notes LIKE 'شمارش موجودی%'").fetchone()[0] == 0
    assert counted_after(test_db, order_id, {("MATERIAL", shop["box"])}) == {}


# ------------------------------------------------------------------ void and cancel after an edit


def test_a_void_after_a_kit_edit_returns_only_what_is_still_out(test_db, shop):
    order_id = _sell(test_db, shop)
    edit_order(test_db, order_id, packaging_kit_id=shop["big"])
    void_order(test_db, order_id, "entered by mistake")
    assert _stock(test_db, shop["box"])[0] == 10
    assert _stock(test_db, shop["tape"])[0] == 20
    assert _stock(test_db, shop["sticker"])[0] == 50
    results = run(test_db)
    assert {k: results[k].status for k in ("i", "l")} == {"i": "PASS", "l": "PASS"}
    assert not [r for r in fails(results, "d1") if "materials" in r]


def test_a_void_after_a_counted_give_back_still_nets_to_zero(test_db, shop):
    order_id = _sell(test_db, shop)
    _count(test_db, "MATERIAL", shop["tape"], 19)
    edit_order(test_db, order_id, packaging_kit_id=None)  # tape counted: book-only give-back
    _count(test_db, "PRODUCT", shop["product"], 48, day="2026-11-06")  # unchanged product: a count with no difference
    void_order(test_db, order_id, "entered by mistake")
    assert _stock(test_db, shop["tape"])[0] == 19
    assert run(test_db)["i"].status == "PASS"


def test_a_cancel_after_a_kit_edit_returns_the_new_kit_only(test_db, shop):
    order_id = _sell(test_db, shop)
    edit_order(test_db, order_id, packaging_kit_id=shop["big"])
    process_return(test_db, order_id, "CANCELLED", "customer cancelled")
    assert (_stock(test_db, shop["box"])[0], _stock(test_db, shop["tape"])[0], _stock(test_db, shop["sticker"])[0]) == (10, 20, 50)
    assert test_db.execute("SELECT current_stock FROM products WHERE id = ?", (shop["product"],)).fetchone()[0] == 50


def test_a_cancel_is_refused_when_a_count_after_the_sale_covered_an_item_still_out(test_db, shop):
    order_id = _sell(test_db, shop)
    _count(test_db, "MATERIAL", shop["box"], 8)
    with pytest.raises(ConflictError) as exc_info:
        process_return(test_db, order_id, "CANCELLED", "customer cancelled")
    assert exc_info.value.code == ErrorCode.STOCKTAKE_AFTER_SALE
    assert exc_info.value.details["item_id"] == shop["box"]
    assert _row(test_db, order_id)["status"] == "PAID"
    process_return(test_db, order_id, "REFUNDED", "came back")  # a refund puts back products only: unchanged
    assert _row(test_db, order_id)["status"] == "REFUNDED"


# ------------------------------------------------------------------ line prices and discounts


def test_a_line_price_and_discount_edit_moves_revenue_fee_and_pending_amount(test_db, shop):
    order_id = _sell(test_db, shop)
    cost_before = get_order(test_db, order_id)["items"][0]["unit_cost_at_time"]
    items = _items(test_db, order_id)
    items[0].update(unit_price=900_000, discount_amount=100_000, discount_reason="  loyal ")

    edit_order(test_db, order_id, items=items)

    detail = get_order(test_db, order_id)
    item = detail["items"][0]
    assert (item["list_price"], item["discount_amount"], item["discount_reason"]) == (1_800_000, 100_000, "loyal")
    assert item["list_unit_price"] == 900_000 and item["unit_price"] == 850_000
    assert item["unit_cost_at_time"] == cost_before
    assert detail["customer_total"] == 1_700_000
    assert detail["order"]["transaction_fee"] == 8_500 + 5_000
    expected = sum(o["expected_amount"] for g in get_pending(test_db)[0]["groups"] for o in g["orders"])
    assert expected == 1_700_000 - 13_500


def test_a_hand_fee_can_come_with_items(test_db, shop):
    order_id = _sell(test_db, shop)
    items = _items(test_db, order_id)
    items[0]["unit_price"] = 900_000
    edit_order(test_db, order_id, items=items, transaction_fee=7)
    assert _row(test_db, order_id)["transaction_fee"] == 7


def test_unchanged_lines_write_nothing(test_db, shop):
    order_id = _sell(test_db, shop)
    audit = test_db.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    edit_order(test_db, order_id, items=_items(test_db, order_id))
    assert test_db.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == audit


@pytest.mark.parametrize("change, field", [
    (lambda items, shop: items[0].update(quantity=3), "items.0.quantity"),
    (lambda items, shop: items.append({"product_id": shop["other"], "quantity": 1, "unit_price": 5}), "items"),
    (lambda items, shop: items[0].update(discount_amount=2_000_001), "items.0.discount_amount"),
    (lambda items, shop: items[0].update(unit_price=-1), "items.0.unit_price"),
])
def test_lines_cannot_be_resized_added_or_overdiscounted(test_db, shop, change, field):
    order_id = _sell(test_db, shop)
    items = _items(test_db, order_id)
    change(items, shop)
    with pytest.raises(ValidationError) as exc_info:
        edit_order(test_db, order_id, items=items)
    assert exc_info.value.field == field


def test_two_lines_of_one_product_are_refused(test_db, shop):
    order_id = _sell(test_db, shop)
    items = _items(test_db, order_id)
    with pytest.raises(ValidationError) as exc_info:
        edit_order(test_db, order_id, items=items + items)
    assert exc_info.value.code == ErrorCode.ORDER_DUPLICATE_ITEM
    assert exc_info.value.details == {"index": 1, "product_id": shop["product"]}


def test_the_preview_lists_changed_lines(test_db, shop):
    order_id = _sell(test_db, shop, lines=[
        {"product_id": shop["product"], "quantity": 2, "unit_price": 1_000_000},
        {"product_id": shop["other"], "quantity": 1, "unit_price": 300_000},
    ])
    items = _items(test_db, order_id)
    items[1]["discount_amount"] = 50_000
    preview = plan_order_edit(test_db, order_id, {"items": items})
    assert preview["lines"] == [{
        "product_id": shop["other"], "product_name": "Second LP",
        "before": {"quantity": 1, "list_unit_price": 300_000, "discount_amount": 0, "unit_cost_at_time": 150_000},
        "after": {"quantity": 1, "list_unit_price": 300_000, "discount_amount": 50_000, "unit_cost_at_time": 150_000},
    }]
    assert preview["figures"]["cogs"] == {"before": 950_000, "after": 950_000}
    assert preview["figures"]["customer_total"] == {"before": 2_300_000, "after": 2_250_000}


def test_lines_and_kit_are_one_audited_operation(test_db, shop):
    order_id = _sell(test_db, shop)
    items = _items(test_db, order_id)
    items[0]["unit_price"] = 950_000
    edit_order(test_db, order_id, items=items, packaging_kit_id=shop["big"])
    rows = list_audit_log(test_db, operation="edit_order", limit=200)["items"]
    assert len({r["op_id"] for r in rows}) == 1
    assert {r["entity_type"] for r in rows} == {"orders", "order_items", "stock_movements", "materials"}


# ------------------------------------------------------------------ refusals


def test_a_settled_order_refuses_lines_and_kit_but_takes_postage(test_db, shop):
    order_id = _sell(test_db, shop, method="card")
    record_settlement(test_db, shop["card"], "2026-11-02", 2_000_000, order_ids=[order_id])
    items = _items(test_db, order_id)
    items[0]["unit_price"] = 1
    for changes in ({"items": items}, {"packaging_kit_id": None}):
        with pytest.raises(ConflictError) as exc_info:
            edit_order(test_db, order_id, **changes)
        assert exc_info.value.code == ErrorCode.ORDER_ALREADY_SETTLED
    edit_order(test_db, order_id, postage_cost=5)


def test_a_closed_day_refuses_a_kit_change(test_db, shop):
    order_id = _sell(test_db, shop, order_date="2026-10-05")
    add_partner(test_db, "Solo", 100.0)
    record_profit_distribution(test_db, "2026-10-01", "2026-10-15", 0, allow_exceeding=True)
    with pytest.raises(ConflictError) as exc_info:
        edit_order(test_db, order_id, packaging_kit_id=None)
    assert exc_info.value.code == ErrorCode.PERIOD_ALREADY_DISTRIBUTED


@pytest.mark.parametrize("status", ["DRAFT", "CANCELLED"])
def test_draft_and_returned_orders_refuse_the_kit(test_db, shop, status):
    order_id = _sell(test_db, shop, status="DRAFT" if status == "DRAFT" else "PAID")
    if status == "CANCELLED":
        process_return(test_db, order_id, "CANCELLED", "x")
    with pytest.raises(ConflictError) as exc_info:
        edit_order(test_db, order_id, packaging_kit_id=shop["big"])
    assert exc_info.value.code == ErrorCode.ORDER_EDIT_NOT_ALLOWED


# ------------------------------------------------------------------ integrity check l


def test_check_l_names_a_give_back_larger_than_what_is_out(test_db, shop):
    from tests.test_integrity_check import writable

    order_id = _sell(test_db, shop)
    test_db.commit()
    raw = writable(test_db)
    raw.execute("INSERT INTO stock_movements (item_type, item_id, quantity_change, reason, reference_order_id) "
                "VALUES ('MATERIAL', ?, 5, 'PACKAGING', ?)", (shop["box"], order_id))
    raw.execute("UPDATE materials SET current_stock = current_stock + 5 WHERE id = ?", (shop["box"],))
    raw.close()
    rows = fails(run(test_db), "l")
    assert any("given back more" in r for r in rows)


def test_check_l_names_an_order_adjustment_not_written_by_an_edit_and_a_wrong_packaging_cost(test_db, shop):
    from tests.test_integrity_check import writable

    order_id = _sell(test_db, shop)
    test_db.commit()
    raw = writable(test_db)
    raw.execute("INSERT INTO stock_movements (item_type, item_id, quantity_change, reason, reference_order_id) "
                "VALUES ('MATERIAL', ?, 0, 'ADJUSTMENT', ?)", (shop["box"], order_id))
    raw.execute("UPDATE orders SET packaging_cost = 1 WHERE id = ?", (order_id,))
    raw.close()
    rows = fails(run(test_db), "l")
    assert any("edit_order" in r for r in rows)
    assert any("packaging_cost" in r for r in rows)
