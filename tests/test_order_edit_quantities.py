"""Order edit of quantities and lines (db/order_edits.py, db/order_edit_lines.py, db/order_edit_stock.py; accounting-rules
section 20, "Edit: lines and kit"): quantity down / up and a line added or removed, for a normal product and a
made-to-order one (worked numbers of the plan), PER_BATCH, the re-blend of the line cost, the recipe-changed refusal,
option B for items a stocktake counted after the sale, and void / cancel / refund / return-preview after a line edit."""

from datetime import date
from fractions import Fraction

import pytest

import db.orders
import db.settlements
import db.timeutil
from db.audit import list_audit_log, reset_audit_log
from db.errors import ConflictError, ErrorCode, InsufficientStockError, NotFoundError, ValidationError
from db.materials import add_material
from db.order_edits import edit_order, plan_order_edit
from db.order_lots import open_lots
from db.order_voids import plan_void, void_order
from db.orders import get_order, record_order
from db.packaging import add_kit_item, create_kit
from db.products import add_product
from db.recipes import add_recipe_item, remove_recipe_item, update_recipe_item
from db.returns import plan_return, process_return
from db.settlements import record_settlement
from db.stocktake import apply_stocktake
from tests.helpers import cat, sale_method, stocked_product

TODAY = date(2026, 11, 13)
DAY = "2026-11-01"


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    for module in (db.orders, db.timeutil, db.settlements):
        monkeypatch.setattr(module, "today_local", lambda conn=None: TODAY)


def _sell(conn, lines, kit=None, status="COMPLETED", **kwargs):
    kwargs.setdefault("order_date", DAY)
    return record_order(conn, "INSTAGRAM", lines, packaging_kit_id=kit, payment_method_id=sale_method(conn),
                        shipping_charge=0, postage_cost=0, status=status, **kwargs)


def _line(product, quantity, price=1_000_000, **extra):
    return {"product_id": product, "quantity": quantity, "unit_price": price, **extra}


def _items(conn, order_id):
    return [{"product_id": i["product_id"], "quantity": i["quantity"], "unit_price": i["list_unit_price"],
             "discount_amount": i["discount_amount"], "discount_reason": i["discount_reason"]}
            for i in get_order(conn, order_id)["items"]]


def _set_qty(conn, order_id, product, quantity, **changes):
    """The order's lines with `product`'s quantity changed (or, if it is not on the order, added at 1,000,000)."""
    items = _items(conn, order_id)
    for item in items:
        if item["product_id"] == product:
            item["quantity"] = quantity
            item.update(changes)
            return items
    return items + [{"product_id": product, "quantity": quantity, "unit_price": 1_000_000, "discount_amount": 0,
                     "discount_reason": None, **changes}]


def _stock(conn, kind, item_id):
    table = "products" if kind == "PRODUCT" else "materials"
    row = conn.execute(f"SELECT current_stock, unit_cost FROM {table} WHERE id = ?", (item_id,)).fetchone()
    return row["current_stock"], row["unit_cost"]


def _line_row(conn, order_id, product):
    row = conn.execute("SELECT * FROM order_items WHERE order_id = ? AND product_id = ?", (order_id, product)).fetchone()
    return dict(row) if row else None


def _moves(conn, order_id, after=0):
    return [dict(r) for r in conn.execute(
        "SELECT item_type, item_id, quantity_change, reason, unit_cost_at_time FROM stock_movements "
        "WHERE reference_order_id = ? AND id > ? ORDER BY id", (order_id, after))]


def _last_move(conn):
    return conn.execute("SELECT COALESCE(MAX(id), 0) FROM stock_movements").fetchone()[0]


def _blockers(preview):
    return [(b["code"], b["details"]) for b in preview["blockers"]]


# ------------------------------------------------------------------ fixtures


@pytest.fixture
def shop(test_db):
    return {
        "lp": stocked_product(test_db, "Normal LP", stock=50, unit_cost=400_000),
        "other": stocked_product(test_db, "Second LP", stock=50, unit_cost=150_000),
    }


@pytest.fixture
def mto(test_db):
    """The plan's worked example: a made-to-order album (blank 1, ink 0.1 per unit, film 1 per batch, a print service
    1 per unit) with 2 finished units at 360,000; a sale of 5 takes 2 from stock and makes 3 (line cost 355,000)."""
    blank = add_material(test_db, "Blank", "STOCK", 300_000, initial_stock=100)
    ink = add_material(test_db, "Ink", "STOCK", 50_000, unit="L", initial_stock=20)
    film = add_material(test_db, "Film", "STOCK", 20_000, initial_stock=10)
    prints = add_material(test_db, "Print", "SERVICE", 40_000)
    album = add_product(test_db, "Made Album", cat(test_db, "ALBUM"), 570_000, 285_000, made_to_order=True)
    add_recipe_item(test_db, album, blank, 1)
    add_recipe_item(test_db, album, ink, 0.1)
    add_recipe_item(test_db, album, film, 1, "PER_BATCH")
    add_recipe_item(test_db, album, prints, 1)
    test_db.execute("UPDATE products SET current_stock = 2, unit_cost = 360000 WHERE id = ?", (album,))
    test_db.commit()
    order_id = _sell(test_db, [_line(album, 5)])
    assert _line_row(test_db, order_id, album)["unit_cost_at_time"] == 355_000
    return {"album": album, "blank": blank, "ink": ink, "film": film, "prints": prints, "order": order_id}


def _approx_stock(conn, mto, blank, ink, film, album):
    assert _stock(conn, "MATERIAL", mto["blank"])[0] == pytest.approx(blank)
    assert _stock(conn, "MATERIAL", mto["ink"])[0] == pytest.approx(ink)
    assert _stock(conn, "MATERIAL", mto["film"])[0] == pytest.approx(film)
    assert _stock(conn, "PRODUCT", mto["album"])[0] == album


# ------------------------------------------------------------------ a normal product


def test_a_quantity_down_gives_units_back_at_the_frozen_cost_and_blends_the_product(test_db, shop):
    order_id = _sell(test_db, [_line(shop["lp"], 3)])
    invoice = get_order(test_db, order_id)["order"]["invoice_number"]
    test_db.execute("UPDATE products SET unit_cost = 500000 WHERE id = ?", (shop["lp"],))
    mark = _last_move(test_db)
    edit_order(test_db, order_id, items=_set_qty(test_db, order_id, shop["lp"], 1))
    # 47 on the shelf at 500,000 + 2 back at their frozen 400,000
    assert _stock(test_db, "PRODUCT", shop["lp"]) == (49, round(Fraction(47 * 500_000 + 2 * 400_000, 49)))
    assert _moves(test_db, order_id, mark) == [
        {"item_type": "PRODUCT", "item_id": shop["lp"], "quantity_change": 2, "reason": "SALE", "unit_cost_at_time": 400_000}]
    # the line is re-blended: (3 x 400,000 - the 2 x 400,000 that left) / 1
    assert _line_row(test_db, order_id, shop["lp"])["quantity"] == 1
    assert _line_row(test_db, order_id, shop["lp"])["unit_cost_at_time"] == 400_000
    assert get_order(test_db, order_id)["order"]["invoice_number"] == invoice
    assert get_order(test_db, order_id)["customer_total"] == 1_000_000


def test_a_quantity_down_takes_the_newest_lots_first(test_db, shop):
    order_id = _sell(test_db, [_line(shop["lp"], 2)])
    test_db.execute("UPDATE products SET unit_cost = 450000 WHERE id = ?", (shop["lp"],))
    edit_order(test_db, order_id, items=_set_qty(test_db, order_id, shop["lp"], 3))  # +1 at 450,000
    edit_order(test_db, order_id, items=_set_qty(test_db, order_id, shop["lp"], 2))  # the 450,000 lot comes back
    lots = open_lots(test_db, order_id)[("PRODUCT", shop["lp"], "SALE")]
    assert [(lot["quantity"], lot["cost"]) for lot in lots] == [(2, 400_000)]


def test_a_quantity_up_is_taken_at_todays_cost_and_the_line_is_reblended_once(test_db, shop):
    order_id = _sell(test_db, [_line(shop["lp"], 2)])
    test_db.execute("UPDATE products SET unit_cost = 500000 WHERE id = ?", (shop["lp"],))
    mark = _last_move(test_db)
    edit_order(test_db, order_id, items=_set_qty(test_db, order_id, shop["lp"], 3))
    assert _stock(test_db, "PRODUCT", shop["lp"]) == (47, 500_000)
    assert _moves(test_db, order_id, mark) == [
        {"item_type": "PRODUCT", "item_id": shop["lp"], "quantity_change": -1, "reason": "SALE", "unit_cost_at_time": 500_000}]
    assert _line_row(test_db, order_id, shop["lp"])["unit_cost_at_time"] == round(Fraction(2 * 400_000 + 500_000, 3))


@pytest.mark.parametrize("old, now, expected", [(101, 100, 100), (103, 100, 102), (100, 101, 100), (100, 103, 102)])
def test_the_reblend_rounds_half_even(test_db, old, now, expected):
    product = stocked_product(test_db, "Tie LP", stock=10, unit_cost=old)
    order_id = _sell(test_db, [_line(product, 1)])
    test_db.execute("UPDATE products SET unit_cost = ? WHERE id = ?", (now, product))
    edit_order(test_db, order_id, items=_set_qty(test_db, order_id, product, 2))
    assert _line_row(test_db, order_id, product)["unit_cost_at_time"] == expected


def test_a_line_added_is_a_sale_of_that_product_and_the_invoice_number_stays(test_db, shop):
    order_id = _sell(test_db, [_line(shop["lp"], 1)])
    invoice = get_order(test_db, order_id)["order"]["invoice_number"]
    edit_order(test_db, order_id, items=_set_qty(test_db, order_id, shop["other"], 2))
    new = _line_row(test_db, order_id, shop["other"])
    assert (new["quantity"], new["unit_cost_at_time"], new["list_price"], new["unit_price"]) == (2, 150_000, 2_000_000, 1_000_000)
    assert _stock(test_db, "PRODUCT", shop["other"])[0] == 48
    detail = get_order(test_db, order_id)
    assert detail["order"]["invoice_number"] == invoice
    assert detail["customer_total"] == 3_000_000
    assert [i["product_id"] for i in detail["items"]] == [shop["lp"], shop["other"]]


def test_a_line_removed_returns_its_units_and_the_row_stays_in_the_audit_log(test_db, shop):
    order_id = _sell(test_db, [_line(shop["lp"], 2), _line(shop["other"], 3)])
    items = [i for i in _items(test_db, order_id) if i["product_id"] == shop["lp"]]
    edit_order(test_db, order_id, items=items)
    assert _line_row(test_db, order_id, shop["other"]) is None
    assert _stock(test_db, "PRODUCT", shop["other"])[0] == 50
    deleted = [r for r in list_audit_log(test_db, entity_type="order_items", limit=200)["items"] if r["action"] == "DELETE"]
    assert len(deleted) == 1
    assert get_order(test_db, order_id)["customer_total"] == 2_000_000


def test_an_order_keeps_at_least_one_line_and_one_line_per_product(test_db, shop):
    order_id = _sell(test_db, [_line(shop["lp"], 1)])
    with pytest.raises(ValidationError) as empty:
        edit_order(test_db, order_id, items=[])
    assert empty.value.field == "items"
    with pytest.raises(ValidationError) as twice:
        edit_order(test_db, order_id, items=_items(test_db, order_id) * 2)
    assert (twice.value.code, twice.value.details) == (ErrorCode.ORDER_DUPLICATE_ITEM, {"index": 1, "product_id": shop["lp"]})
    with pytest.raises(NotFoundError):
        edit_order(test_db, order_id, items=_set_qty(test_db, order_id, 99_999, 1))


def test_short_stock_refuses_a_quantity_up_and_writes_nothing(test_db, shop):
    order_id = _sell(test_db, [_line(shop["lp"], 2)])
    items = _set_qty(test_db, order_id, shop["lp"], 100)
    preview = plan_order_edit(test_db, order_id, {"items": items})
    assert _blockers(preview) == [("INSUFFICIENT_STOCK", {"item_name": "Normal LP", "needed": 98.0, "available": 48.0})]
    audit = test_db.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    with pytest.raises(InsufficientStockError):
        edit_order(test_db, order_id, items=items)
    assert test_db.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == audit


def test_an_inactive_product_takes_no_more_units_but_may_go_down(test_db, shop):
    order_id = _sell(test_db, [_line(shop["lp"], 2)])
    test_db.execute("UPDATE products SET is_active = 0 WHERE id = ?", (shop["lp"],))
    preview = plan_order_edit(test_db, order_id, {"items": _set_qty(test_db, order_id, shop["lp"], 3)})
    assert _blockers(preview) == [("PRODUCT_INACTIVE", {"index": 0, "product_id": shop["lp"], "product_name": "Normal LP"})]
    with pytest.raises(ValidationError) as refused:
        edit_order(test_db, order_id, items=_set_qty(test_db, order_id, shop["lp"], 3))
    assert (refused.value.code, refused.value.field) == (ErrorCode.PRODUCT_INACTIVE, "items.0.product_id")
    edit_order(test_db, order_id, items=_set_qty(test_db, order_id, shop["lp"], 1))
    assert _stock(test_db, "PRODUCT", shop["lp"])[0] == 49


def test_a_product_with_no_unit_cost_cannot_be_added(test_db, shop):
    order_id = _sell(test_db, [_line(shop["lp"], 1)])
    test_db.execute("UPDATE products SET unit_cost = NULL WHERE id = ?", (shop["other"],))
    preview = plan_order_edit(test_db, order_id, {"items": _set_qty(test_db, order_id, shop["other"], 1)})
    assert [code for code, _ in _blockers(preview)] == ["PRODUCT_NO_UNIT_COST"]


def test_unchanged_lines_preview_nothing_and_write_nothing(test_db, shop, mto):
    for order_id in (mto["order"], _sell(test_db, [_line(shop["lp"], 2), _line(shop["other"], 1)])):
        preview = plan_order_edit(test_db, order_id, {"items": _items(test_db, order_id)})
        assert (preview["lines"], preview["stock"], preview["changes"], preview["blockers"]) == ([], [], [], [])
        audit = test_db.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
        edit_order(test_db, order_id, items=_items(test_db, order_id))
        assert test_db.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == audit


# ------------------------------------------------------------------ made to order: down


def test_made_to_order_down_by_one_gives_back_one_made_unit_and_keeps_the_batch(test_db, mto):
    mark = _last_move(test_db)
    edit_order(test_db, mto["order"], items=_set_qty(test_db, mto["order"], mto["album"], 4))
    _approx_stock(test_db, mto, blank=98, ink=19.8, film=9, album=0)  # film stays: 2 made units are left
    moves = _moves(test_db, mto["order"], mark)
    assert [(m["item_id"], m["reason"]) for m in moves] == [(mto["blank"], "PRODUCTION_CONSUMPTION"), (mto["ink"], "PRODUCTION_CONSUMPTION")]
    assert [m["unit_cost_at_time"] for m in moves] == [300_000, 50_000]
    # (5 x 355,000 - (300,000 + 5,000 + the print service at 40,000)) / 4
    assert _line_row(test_db, mto["order"], mto["album"])["unit_cost_at_time"] == 357_500


def test_made_to_order_down_to_the_finished_units_gives_back_the_batch_and_prices_them_exactly(test_db, mto):
    edit_order(test_db, mto["order"], items=_set_qty(test_db, mto["order"], mto["album"], 2))
    _approx_stock(test_db, mto, blank=100, ink=20, film=10, album=0)
    assert _line_row(test_db, mto["order"], mto["album"])["unit_cost_at_time"] == 360_000
    assert ("MATERIAL", mto["ink"], "PRODUCTION_CONSUMPTION") not in open_lots(test_db, mto["order"])


def test_made_to_order_down_past_the_made_units_takes_finished_units_back_too(test_db, mto):
    mark = _last_move(test_db)
    edit_order(test_db, mto["order"], items=_set_qty(test_db, mto["order"], mto["album"], 1))
    _approx_stock(test_db, mto, blank=100, ink=20, film=10, album=1)
    assert _stock(test_db, "PRODUCT", mto["album"]) == (1, 360_000)
    assert {"item_type": "PRODUCT", "item_id": mto["album"], "quantity_change": 1, "reason": "SALE",
            "unit_cost_at_time": 360_000} in _moves(test_db, mto["order"], mark)
    assert _line_row(test_db, mto["order"], mto["album"])["unit_cost_at_time"] == 360_000


def test_a_made_to_order_line_removed_returns_everything_it_took(test_db, mto):
    other = stocked_product(test_db, "Second LP", stock=5, unit_cost=100)
    edit_order(test_db, mto["order"], items=[{"product_id": other, "quantity": 1, "unit_price": 1_000, "discount_amount": 0,
                                              "discount_reason": None}])
    _approx_stock(test_db, mto, blank=100, ink=20, film=10, album=2)
    assert _stock(test_db, "PRODUCT", mto["album"]) == (2, 360_000)
    assert _line_row(test_db, mto["order"], mto["album"]) is None
    assert open_lots(test_db, mto["order"]).keys() == {("PRODUCT", other, "SALE")}


# ------------------------------------------------------------------ made to order: up


def test_made_to_order_up_makes_the_extra_units_without_a_second_batch(test_db, mto):
    mark = _last_move(test_db)
    edit_order(test_db, mto["order"], items=_set_qty(test_db, mto["order"], mto["album"], 7))
    _approx_stock(test_db, mto, blank=95, ink=19.5, film=9, album=0)  # 2 more made; the film batch is not taken again
    reasons = {(m["item_id"], m["reason"]) for m in _moves(test_db, mto["order"], mark)}
    assert reasons == {(mto["blank"], "PRODUCTION_CONSUMPTION"), (mto["ink"], "PRODUCTION_CONSUMPTION")}
    # (5 x 355,000 + 2 x (300,000 + 5,000 + 40,000)) / 7 = 352,142.857...
    assert _line_row(test_db, mto["order"], mto["album"])["unit_cost_at_time"] == 352_143


def test_made_to_order_up_takes_finished_stock_first(test_db, mto):
    test_db.execute("UPDATE products SET current_stock = 4 WHERE id = ?", (mto["album"],))
    mark = _last_move(test_db)
    edit_order(test_db, mto["order"], items=_set_qty(test_db, mto["order"], mto["album"], 7))
    _approx_stock(test_db, mto, blank=97, ink=19.7, film=9, album=2)
    assert [(m["item_type"], m["quantity_change"], m["unit_cost_at_time"]) for m in _moves(test_db, mto["order"], mark)] == [("PRODUCT", -2, 360_000)]
    assert _line_row(test_db, mto["order"], mto["album"])["unit_cost_at_time"] == round(Fraction(5 * 355_000 + 2 * 360_000, 7))


def test_made_to_order_up_takes_the_batch_again_when_the_line_has_no_made_units_left(test_db, mto):
    edit_order(test_db, mto["order"], items=_set_qty(test_db, mto["order"], mto["album"], 2))  # all made units back, film too
    edit_order(test_db, mto["order"], items=_set_qty(test_db, mto["order"], mto["album"], 4))
    _approx_stock(test_db, mto, blank=98, ink=19.8, film=9, album=0)
    # (2 x 360,000 + (2 x 300,000 + 2 x 5,000 + 20,000 + 2 x 40,000)) / 4
    assert _line_row(test_db, mto["order"], mto["album"])["unit_cost_at_time"] == 357_500


def test_made_to_order_up_with_a_short_material_or_no_recipe_is_refused(test_db, mto):
    test_db.execute("UPDATE materials SET current_stock = 0.1 WHERE id = ?", (mto["ink"],))
    preview = plan_order_edit(test_db, mto["order"], {"items": _set_qty(test_db, mto["order"], mto["album"], 9)})
    assert [code for code, _ in _blockers(preview)] == ["INSUFFICIENT_STOCK"]
    test_db.execute("DELETE FROM product_recipe WHERE product_id = ?", (mto["album"],))
    preview = plan_order_edit(test_db, mto["order"], {"items": _set_qty(test_db, mto["order"], mto["album"], 9)})
    assert [code for code, _ in _blockers(preview)] == ["PRODUCT_NO_RECIPE"]


def test_a_made_to_order_line_added_is_made_from_the_recipe(test_db, mto, shop):
    order_id = _sell(test_db, [_line(shop["lp"], 1)])
    edit_order(test_db, order_id, items=_set_qty(test_db, order_id, mto["album"], 1))
    # no finished unit is left (the fixture sale took both): one is made, with its own film batch
    _approx_stock(test_db, mto, blank=96, ink=19.6, film=8, album=0)
    assert _line_row(test_db, order_id, mto["album"])["unit_cost_at_time"] == 300_000 + 5_000 + 20_000 + 40_000


# ------------------------------------------------------------------ the recipe changed after the sale


def _change_insert(conn, mto):
    extra = add_material(conn, "Sticker", "STOCK", 1_000, initial_stock=10)
    add_recipe_item(conn, mto["album"], extra, 1)


def _change_update(conn, mto):
    update_recipe_item(conn, mto["album"], mto["blank"], 2)


def _change_delete(conn, mto):
    remove_recipe_item(conn, mto["album"], mto["ink"])


def _change_readd(conn, mto):
    remove_recipe_item(conn, mto["album"], mto["ink"])
    add_recipe_item(conn, mto["album"], mto["ink"], 0.1)


@pytest.mark.parametrize("change", [_change_insert, _change_update, _change_delete, _change_readd])
def test_a_recipe_changed_after_the_sale_refuses_giving_back_made_units(test_db, mto, change):
    change(test_db, mto)
    items = _set_qty(test_db, mto["order"], mto["album"], 4)
    preview = plan_order_edit(test_db, mto["order"], {"items": items})
    [(code, details)] = _blockers(preview)
    assert code == "RECIPE_CHANGED_SINCE_SALE"
    assert (details["order_id"], details["product_id"], details["product_name"]) == (mto["order"], mto["album"], "Made Album")
    assert details["changed_at"]
    audit = test_db.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    with pytest.raises(ConflictError) as refused:
        edit_order(test_db, mto["order"], items=items)
    assert refused.value.code == ErrorCode.RECIPE_CHANGED_SINCE_SALE
    assert test_db.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == audit
    # removing the line gives the same materials back: refused too; a price change alone is not
    other = stocked_product(test_db, "Second LP", stock=5, unit_cost=100)
    removal = [i for i in _set_qty(test_db, mto["order"], other, 1) if i["product_id"] != mto["album"]]
    assert [c for c, _ in _blockers(plan_order_edit(test_db, mto["order"], {"items": removal}))] == ["RECIPE_CHANGED_SINCE_SALE"]
    edit_order(test_db, mto["order"], items=_set_qty(test_db, mto["order"], mto["album"], 5, unit_price=900_000))


def test_a_recipe_change_does_not_block_units_that_came_from_finished_stock(test_db, mto):
    stocked = stocked_product(test_db, "Plain", stock=10, unit_cost=100)
    order_id = _sell(test_db, [_line(stocked, 3)])
    update_recipe_item(test_db, mto["album"], mto["blank"], 2)
    edit_order(test_db, order_id, items=_set_qty(test_db, order_id, stocked, 1))
    # a made-to-order line sold wholly from finished stock has no made units to give back
    test_db.execute("UPDATE products SET current_stock = 6, unit_cost = 360000 WHERE id = ?", (mto["album"],))
    whole = _sell(test_db, [_line(mto["album"], 3)])
    update_recipe_item(test_db, mto["album"], mto["blank"], 3)
    edit_order(test_db, whole, items=_set_qty(test_db, whole, mto["album"], 1))
    assert _stock(test_db, "PRODUCT", mto["album"])[0] == 5


def test_an_unknown_recipe_history_refuses_with_no_moment_and_only_for_made_units(test_db, mto, tmp_path):
    reset_audit_log(test_db, archive_path=tmp_path / "archive.jsonl")
    preview = plan_order_edit(test_db, mto["order"], {"items": _set_qty(test_db, mto["order"], mto["album"], 4)})
    [(code, details)] = _blockers(preview)
    assert (code, details["changed_at"]) == ("RECIPE_CHANGED_SINCE_SALE", None)
    # going up needs no history
    assert plan_order_edit(test_db, mto["order"], {"items": _set_qty(test_db, mto["order"], mto["album"], 6)})["blockers"] == []


# ------------------------------------------------------------------ counted after the sale (option B)


def _count(conn, kind, item_id, counted):
    current = _stock(conn, kind, item_id)[0]
    apply_stocktake(conn, [{"item_type": kind, "item_id": item_id, "counted": counted, "system_quantity": current}],
                    stocktake_date="2026-11-05")


def test_a_counted_product_goes_down_with_the_pair_and_stock_stays(test_db, shop):
    order_id = _sell(test_db, [_line(shop["lp"], 3)])
    _count(test_db, "PRODUCT", shop["lp"], 40)
    mark = _last_move(test_db)
    edit_order(test_db, order_id, items=_set_qty(test_db, order_id, shop["lp"], 1))
    assert _stock(test_db, "PRODUCT", shop["lp"]) == (40, 400_000)
    assert [(m["reason"], m["quantity_change"]) for m in _moves(test_db, order_id, mark)] == [("SALE", 2), ("ADJUSTMENT", -2)]
    assert _line_row(test_db, order_id, shop["lp"])["quantity"] == 1


def test_a_counted_product_goes_up_with_the_pair_and_no_shortage(test_db, shop):
    order_id = _sell(test_db, [_line(shop["lp"], 3)])
    _count(test_db, "PRODUCT", shop["lp"], 1)
    mark = _last_move(test_db)
    edit_order(test_db, order_id, items=_set_qty(test_db, order_id, shop["lp"], 6))
    assert _stock(test_db, "PRODUCT", shop["lp"])[0] == 1
    assert [(m["reason"], m["quantity_change"]) for m in _moves(test_db, order_id, mark)] == [("SALE", -3), ("ADJUSTMENT", 3)]


def test_a_counted_recipe_material_keeps_its_stock_and_cost_when_made_units_go_back(test_db, mto):
    _count(test_db, "MATERIAL", mto["blank"], 50)
    mark = _last_move(test_db)
    edit_order(test_db, mto["order"], items=_set_qty(test_db, mto["order"], mto["album"], 4))
    assert _stock(test_db, "MATERIAL", mto["blank"]) == (50, 300_000)
    blank = [(m["reason"], m["quantity_change"]) for m in _moves(test_db, mto["order"], mark) if m["item_id"] == mto["blank"]]
    assert blank == [("PRODUCTION_CONSUMPTION", 1), ("ADJUSTMENT", -1)]
    assert _stock(test_db, "MATERIAL", mto["ink"])[0] == pytest.approx(19.8)  # not counted: moves as usual


# ------------------------------------------------------------------ lines and the kit together


def test_lines_and_a_kit_change_share_one_stock_plan_for_a_material(test_db):
    box = add_material(test_db, "Box", "STOCK", 2_000, initial_stock=10)
    album = add_product(test_db, "Boxed Album", cat(test_db, "ALBUM"), 570_000, 285_000, made_to_order=True)
    add_recipe_item(test_db, album, box, 1)
    small, big = create_kit(test_db, "Small"), create_kit(test_db, "Big")
    add_kit_item(test_db, small, box, 1)
    add_kit_item(test_db, big, box, 2)
    order_id = _sell(test_db, [_line(album, 3)], kit=small)  # 3 made (3 boxes) + the small kit (1 box)
    assert _stock(test_db, "MATERIAL", box)[0] == 6
    edit_order(test_db, order_id, items=_set_qty(test_db, order_id, album, 1), packaging_kit_id=big)
    # 2 boxes back from the made units, the small kit back (1), the big kit out (2)
    assert _stock(test_db, "MATERIAL", box) == (7, 2_000)
    assert get_order(test_db, order_id)["order"]["packaging_cost"] == 4_000
    rows = list_audit_log(test_db, operation="edit_order", limit=200)["items"]
    assert len({r["op_id"] for r in rows}) == 1
    assert plan_void(test_db, order_id)["blockers"] == []


def test_a_line_edit_and_a_kit_change_are_one_operation_with_one_stock_plan(test_db, mto):
    box = add_material(test_db, "Box", "STOCK", 2_000, initial_stock=10)
    kit = create_kit(test_db, "Kit")
    add_kit_item(test_db, kit, box, 1)
    edit_order(test_db, mto["order"], items=_set_qty(test_db, mto["order"], mto["album"], 4), packaging_kit_id=kit)
    rows = list_audit_log(test_db, operation="edit_order", limit=300)["items"]
    assert len({r["op_id"] for r in rows}) == 1
    assert {r["entity_type"] for r in rows} >= {"orders", "order_items", "stock_movements", "materials"}
    assert get_order(test_db, mto["order"])["order"]["packaging_cost"] == 2_000
    assert _stock(test_db, "MATERIAL", box)[0] == 9


# ------------------------------------------------------------------ void, cancel, refund after a line edit


@pytest.mark.parametrize("quantity", [1, 2, 4, 7])
def test_a_void_after_a_line_edit_returns_exactly_what_is_still_out(test_db, mto, quantity):
    edit_order(test_db, mto["order"], items=_set_qty(test_db, mto["order"], mto["album"], quantity))
    plan = plan_void(test_db, mto["order"])
    assert plan["blockers"] == []
    void_order(test_db, mto["order"], "mistake")
    # everything is back as before the sale: 2 finished units, the materials untouched
    assert _stock(test_db, "MATERIAL", mto["blank"])[0] == pytest.approx(100)
    assert _stock(test_db, "MATERIAL", mto["ink"])[0] == pytest.approx(20)
    assert _stock(test_db, "MATERIAL", mto["film"])[0] == pytest.approx(10)
    assert _stock(test_db, "PRODUCT", mto["album"])[0] == 2


def test_a_cancel_after_a_line_edit_matches_its_return_preview(test_db, mto):
    # a cancel needs a PENDING / PAID order
    paid = _sell(test_db, [_line(mto["album"], 1)], status="PAID")
    edit_order(test_db, paid, items=_set_qty(test_db, paid, mto["album"], 2))
    preview = plan_return(test_db, paid, "CANCELLED")
    assert preview["blockers"] == []
    before = {k: _stock(test_db, k[0], k[1])[0] for k in [("PRODUCT", mto["album"]), ("MATERIAL", mto["blank"]), ("MATERIAL", mto["ink"]), ("MATERIAL", mto["film"])]}
    process_return(test_db, paid, "CANCELLED", "x")
    after = {k: _stock(test_db, k[0], k[1])[0] for k in before}
    listed = {("PRODUCT", p["item_id"]): p["quantity"] for p in preview["products"]}
    listed.update({("MATERIAL", m["item_id"]): m["quantity"] for m in preview["materials"]})
    assert {k: pytest.approx(after[k] - before[k]) for k in before if k in listed} == {k: pytest.approx(v) for k, v in listed.items()}


def test_a_refund_after_a_line_edit_returns_the_new_quantities(test_db, shop):
    order_id = _sell(test_db, [_line(shop["lp"], 3), _line(shop["other"], 1)], status="PAID")
    edit_order(test_db, order_id, items=[
        {**_items(test_db, order_id)[0], "quantity": 2}, {"product_id": shop["other"], "quantity": 4, "unit_price": 1_000_000, "discount_amount": 0, "discount_reason": None}])
    preview = plan_return(test_db, order_id, "REFUNDED")
    assert {p["item_id"]: p["quantity"] for p in preview["products"]} == {shop["lp"]: 2, shop["other"]: 4}
    process_return(test_db, order_id, "REFUNDED", "x")
    assert _stock(test_db, "PRODUCT", shop["lp"])[0] == 50 and _stock(test_db, "PRODUCT", shop["other"])[0] == 50


# ------------------------------------------------------------------ refusals and the audit log


def test_a_settled_order_closed_day_or_returned_order_refuse_line_changes(test_db, shop):
    card = test_db.execute("SELECT id FROM payment_methods WHERE name = 'Card to card'").fetchone()
    from db.payment_methods import add_payment_method

    method = add_payment_method(test_db, "Card to card", "IMMEDIATE") if card is None else card["id"]
    order_id = record_order(test_db, "INSTAGRAM", [_line(shop["lp"], 2)], payment_method_id=method, status="PAID",
                            order_date=DAY, paid_date=DAY, shipping_charge=0, postage_cost=0, packaging_kit_id=None)
    record_settlement(test_db, method, "2026-11-02", 2_000_000, order_ids=[order_id])
    with pytest.raises(ConflictError) as settled:
        edit_order(test_db, order_id, items=_set_qty(test_db, order_id, shop["lp"], 1))
    assert settled.value.code == ErrorCode.ORDER_ALREADY_SETTLED
    draft = _sell(test_db, [_line(shop["lp"], 2)], status="DRAFT")
    with pytest.raises(ConflictError) as not_allowed:
        edit_order(test_db, draft, items=_set_qty(test_db, draft, shop["lp"], 1))
    assert not_allowed.value.code == ErrorCode.ORDER_EDIT_NOT_ALLOWED


def test_a_voided_order_refuses_line_changes(test_db, shop):
    order_id = _sell(test_db, [_line(shop["lp"], 2)])
    void_order(test_db, order_id, "x")
    with pytest.raises(ConflictError) as voided:
        edit_order(test_db, order_id, items=_set_qty(test_db, order_id, shop["lp"], 1))
    assert voided.value.code == ErrorCode.ORDER_ALREADY_VOIDED


def test_a_line_edit_is_one_audited_operation(test_db, shop):
    order_id = _sell(test_db, [_line(shop["lp"], 2)])
    edit_order(test_db, order_id, items=_set_qty(test_db, order_id, shop["other"], 1))
    rows = list_audit_log(test_db, operation="edit_order", limit=200)["items"]
    assert len({r["op_id"] for r in rows}) == 1
    assert {r["entity_type"] for r in rows} >= {"order_items", "stock_movements", "products"}


# ------------------------------------------------------------------ integrity check l: lines follow the lots


def test_check_l_passes_after_every_kind_of_line_edit(test_db, mto, shop):
    from tests.test_integrity_check import fails, run

    for quantity in (4, 2, 1, 6):
        edit_order(test_db, mto["order"], items=_set_qty(test_db, mto["order"], mto["album"], quantity))
    order_id = _sell(test_db, [_line(shop["lp"], 3), _line(shop["other"], 1)], status="PAID")
    edit_order(test_db, order_id, items=_set_qty(test_db, order_id, shop["lp"], 1) + [])
    edit_order(test_db, order_id, items=[i for i in _items(test_db, order_id) if i["product_id"] == shop["lp"]])
    results = run(test_db)
    assert fails(results, "l") == []
    assert results["l"].error is None


def test_check_l_names_open_sale_units_above_the_line_and_materials_of_no_made_units(test_db, shop):
    from tests.test_integrity_check import fails, run, writable

    order_id = _sell(test_db, [_line(shop["lp"], 2)])
    test_db.commit()
    raw = writable(test_db)
    raw.execute("INSERT INTO stock_movements (item_type, item_id, quantity_change, reason, reference_order_id) "
                "VALUES ('PRODUCT', ?, -1, 'SALE', ?)", (shop["lp"], order_id))
    raw.execute("INSERT INTO stock_movements (item_type, item_id, quantity_change, reason, reference_order_id) "
                "VALUES ('PRODUCT', ?, -1, 'SALE', ?)", (shop["other"], order_id))
    raw.close()
    rows = fails(run(test_db), "l")
    assert any("open SALE units above the line quantity" in r for r in rows)
    assert sum("above the line quantity" in r for r in rows) == 2  # a product with no line has none open either


def test_check_l_names_made_materials_on_an_order_with_no_made_units(test_db, shop):
    from tests.test_integrity_check import fails, run, writable

    material = add_material(test_db, "Ghost", "STOCK", 100, initial_stock=5)
    order_id = _sell(test_db, [_line(shop["lp"], 1)])
    test_db.commit()
    raw = writable(test_db)
    raw.execute("INSERT INTO stock_movements (item_type, item_id, quantity_change, reason, reference_order_id) "
                "VALUES ('MATERIAL', ?, -1, 'PRODUCTION_CONSUMPTION', ?)", (material, order_id))
    raw.close()
    assert any("no made units" in r for r in fails(run(test_db), "l"))
