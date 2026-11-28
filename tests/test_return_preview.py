"""What a cancel, a refund and a void put back is listed from the same open lots the operation writes
(db/order_lots.py summarize_returns, db/returns.py plan_return, db/order_voids.py plan_void): the INV-000178 case
(fictional data): a made-to-order product that mostly had finished stock, so the sale took product stock (SALE) and
only a little material (PRODUCTION_CONSUMPTION)."""

import os
from datetime import date

import pytest
from fastapi.testclient import TestClient

import db.orders
import db.settlements
import db.timeutil
from api.main import app
from db.connection import get_connection
from db.errors import ConflictError, ErrorCode, NotFoundError, ValidationError
from db.materials import add_material, get_material
from db.order_edits import edit_order
from db.order_lots import returned_items
from db.order_voids import plan_void, void_order
from db.orders import record_order
from db.packaging import add_kit_item, create_kit
from db.payment_methods import add_payment_method
from db.products import add_product, get_product
from db.recipes import add_recipe_item
from db.returns import plan_return, process_return
from db.stocktake import apply_stocktake
from tests.helpers import cat

TODAY = date(2026, 11, 13)
DAY = "2026-11-01"


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    for module in (db.orders, db.timeutil, db.settlements):
        monkeypatch.setattr(module, "today_local", lambda conn=None: TODAY)


@pytest.fixture
def shop(test_db):
    """A postcard made to order with 92 finished units in stock, a recipe of paper (1 per card) and varnish (0.01 L per
    card), and an envelope kit."""
    paper = add_material(test_db, "Card paper", "STOCK", 500, initial_stock=100)
    varnish = add_material(test_db, "Varnish", "STOCK", 40_000, unit="L", initial_stock=2)
    envelope = add_material(test_db, "Envelope", "STOCK", 1_000, initial_stock=50)
    bag = add_material(test_db, "Bag", "STOCK", 700, initial_stock=50)
    kit = create_kit(test_db, "Envelope kit")
    add_kit_item(test_db, kit, envelope, 1)
    other_kit = create_kit(test_db, "Bag kit")
    add_kit_item(test_db, other_kit, bag, 2)
    card = add_product(test_db, "Postcard", cat(test_db, "OTHER"), 30_000, 20_000, made_to_order=True)
    add_recipe_item(test_db, card, paper, 1)
    add_recipe_item(test_db, card, varnish, 0.01)
    test_db.execute("UPDATE products SET current_stock = 92, unit_cost = 3000 WHERE id = ?", (card,))
    test_db.commit()
    sticker = add_product(test_db, "Sticker sheet", cat(test_db, "OTHER"), 10_000, 5_000)
    test_db.execute("UPDATE products SET current_stock = 20, unit_cost = 2000 WHERE id = ?", (sticker,))
    test_db.commit()
    return {
        "card": card, "sticker": sticker, "paper": paper, "varnish": varnish, "envelope": envelope, "bag": bag,
        "kit": kit, "other_kit": other_kit, "method": add_payment_method(test_db, "Card", "IMMEDIATE"),
    }


def _sell(conn, shop, quantity=95, kit=True, status="PAID", lines=None, **kwargs):
    lines = lines or [{"product_id": shop["card"], "quantity": quantity, "unit_price": 30_000}]
    kwargs.setdefault("order_date", DAY)
    kwargs.setdefault("shipping_charge", 0)
    kwargs.setdefault("postage_cost", 0)
    return record_order(conn, "INSTAGRAM", lines, packaging_kit_id=shop["kit"] if kit else None,
                        payment_method_id=shop["method"], status=status, **kwargs)


def _stock(conn, item_type, item_id):
    table = "products" if item_type == "PRODUCT" else "materials"
    return conn.execute(f"SELECT current_stock FROM {table} WHERE id = ?", (item_id,)).fetchone()[0]


def _returned_by_item(conn, order_id):
    """{(item_type, item_id): total RETURN quantity} the operation wrote."""
    rows = conn.execute(
        "SELECT item_type, item_id, SUM(quantity_change) AS q FROM stock_movements "
        "WHERE reference_order_id = ? AND reason = 'RETURN' GROUP BY item_type, item_id", (order_id,)
    ).fetchall()
    return {(r["item_type"], r["item_id"]): r["q"] for r in rows}


def _listed(plan):
    """The plan as {(item_type, item_id): quantity}."""
    listed = {("PRODUCT", p["item_id"]): p["quantity"] for p in plan["products"]}
    listed.update({("MATERIAL", m["item_id"]): m["quantity"] for m in plan["materials"]})
    return listed


# ----------------------------------------------------------------- the INV-000178 case


def test_the_order_took_product_stock_and_a_little_material(test_db, shop):
    order_id = _sell(test_db, shop)
    reasons = {
        (r["reason"], r["item_type"], r["item_id"]): r["q"]
        for r in test_db.execute(
            "SELECT reason, item_type, item_id, SUM(quantity_change) AS q FROM stock_movements "
            "WHERE reference_order_id = ? GROUP BY reason, item_type, item_id", (order_id,)
        )
    }
    assert reasons[("SALE", "PRODUCT", shop["card"])] == -92
    assert reasons[("PRODUCTION_CONSUMPTION", "MATERIAL", shop["paper"])] == -3
    assert reasons[("PRODUCTION_CONSUMPTION", "MATERIAL", shop["varnish"])] == pytest.approx(-0.03)
    assert reasons[("PACKAGING", "MATERIAL", shop["envelope"])] == -1


def test_the_cancel_preview_lists_the_product_stock_and_the_materials_with_their_reasons(test_db, shop):
    order_id = _sell(test_db, shop)
    plan = plan_return(test_db, order_id, "CANCELLED")
    assert plan["blockers"] == []
    assert plan["products"] == [{"item_id": shop["card"], "name": "Postcard", "quantity": 92}]
    by_id = {m["item_id"]: m for m in plan["materials"]}
    assert set(by_id) == {shop["paper"], shop["varnish"], shop["envelope"]}
    assert by_id[shop["paper"]]["quantity"] == 3 and by_id[shop["paper"]]["reasons"] == {"PRODUCTION_CONSUMPTION": 3.0}
    assert by_id[shop["varnish"]]["quantity"] == pytest.approx(0.03)
    assert by_id[shop["varnish"]]["unit"] == "L"
    assert by_id[shop["envelope"]]["reasons"] == {"PACKAGING": 1.0}


def test_the_cancel_writes_exactly_what_the_preview_lists(test_db, shop):
    order_id = _sell(test_db, shop)
    plan = plan_return(test_db, order_id, "CANCELLED")
    before = {key: _stock(test_db, *key) for key in _listed(plan)}
    process_return(test_db, order_id, "CANCELLED", reason="customer changed their mind")
    written = _returned_by_item(test_db, order_id)
    assert set(written) == set(_listed(plan))
    for key, quantity in _listed(plan).items():
        assert written[key] == pytest.approx(quantity)
        assert _stock(test_db, *key) == pytest.approx(before[key] + quantity)


def test_the_void_preview_and_the_cancel_preview_list_the_same_items(test_db, shop):
    order_id = _sell(test_db, shop)
    void = plan_void(test_db, order_id)
    cancel = plan_return(test_db, order_id, "CANCELLED")
    assert [(p["item_id"], p["quantity"]) for p in void["products"]] == [(p["item_id"], p["quantity"]) for p in cancel["products"]]
    assert [(m["item_id"], m["quantity"], m["reasons"]) for m in void["materials"]] == [
        (m["item_id"], m["quantity"], m["reasons"]) for m in cancel["materials"]
    ]


def test_the_void_writes_exactly_what_the_preview_lists(test_db, shop):
    order_id = _sell(test_db, shop)
    plan = plan_void(test_db, order_id)
    listed = {("PRODUCT", p["item_id"]): p["quantity"] for p in plan["products"]}
    listed.update({("MATERIAL", m["item_id"]): m["quantity"] for m in plan["materials"]})
    void_order(test_db, order_id, "entered twice")
    written = _returned_by_item(test_db, order_id)
    assert set(written) == set(listed)
    for key, quantity in listed.items():
        assert written[key] == pytest.approx(quantity)


def test_a_fully_manufactured_sale_lists_no_product_stock(test_db, shop):
    test_db.execute("UPDATE products SET current_stock = 0, unit_cost = NULL WHERE id = ?", (shop["card"],))
    test_db.commit()
    order_id = _sell(test_db, shop, quantity=4, kit=False)
    plan = plan_return(test_db, order_id, "CANCELLED")
    assert plan["products"] == []
    assert {m["item_id"]: m["quantity"] for m in plan["materials"]} == {shop["paper"]: 4, shop["varnish"]: pytest.approx(0.04)}


def test_a_sale_wholly_from_stock_lists_no_material_made_at_the_sale(test_db, shop):
    order_id = _sell(test_db, shop, quantity=10, kit=False)
    plan = plan_return(test_db, order_id, "CANCELLED")
    assert plan["products"] == [{"item_id": shop["card"], "name": "Postcard", "quantity": 10}]
    assert plan["materials"] == []


def test_a_sale_of_a_plain_product_lists_its_units_and_the_kit(test_db, shop):
    order_id = _sell(test_db, shop, lines=[{"product_id": shop["sticker"], "quantity": 3, "unit_price": 10_000}])
    plan = plan_return(test_db, order_id, "CANCELLED")
    assert plan["products"] == [{"item_id": shop["sticker"], "name": "Sticker sheet", "quantity": 3}]
    assert [(m["item_id"], m["reasons"]) for m in plan["materials"]] == [(shop["envelope"], {"PACKAGING": 1.0})]


def test_after_a_kit_edit_only_what_is_still_out_is_listed_and_written(test_db, shop):
    order_id = _sell(test_db, shop, quantity=10)
    edit_order(test_db, order_id, packaging_kit_id=shop["other_kit"])
    plan = plan_return(test_db, order_id, "CANCELLED")
    assert [(m["item_id"], m["quantity"]) for m in plan["materials"]] == [(shop["bag"], 2)]
    before_envelope = _stock(test_db, "MATERIAL", shop["envelope"])
    before_bag = _stock(test_db, "MATERIAL", shop["bag"])
    process_return(test_db, order_id, "CANCELLED")
    assert _stock(test_db, "MATERIAL", shop["envelope"]) == before_envelope  # given back by the edit already
    assert _stock(test_db, "MATERIAL", shop["bag"]) == before_bag + 2


def test_summarize_returns_is_what_returned_items_reads(test_db, shop):
    order_id = _sell(test_db, shop)
    products, materials = returned_items(test_db, order_id)
    plan = plan_return(test_db, order_id, "CANCELLED")
    assert (products, materials) == (plan["products"], plan["materials"])


# ----------------------------------------------------------------- refund


def test_the_refund_preview_lists_the_line_products_only_and_the_refund_writes_them(test_db, shop):
    order_id = _sell(test_db, shop, quantity=95)
    plan = plan_return(test_db, order_id, "REFUNDED")
    assert plan["blockers"] == []
    assert plan["products"] == [{"item_id": shop["card"], "name": "Postcard", "quantity": 95}]
    assert plan["materials"] == []
    before = _stock(test_db, "PRODUCT", shop["card"])
    process_return(test_db, order_id, "REFUNDED")
    assert _stock(test_db, "PRODUCT", shop["card"]) == before + 95
    assert set(_returned_by_item(test_db, order_id)) == {("PRODUCT", shop["card"])}
    assert get_material(test_db, shop["paper"])["current_stock"] == 97  # used up, as the dialog says


# ----------------------------------------------------------------- blockers and the typed code


def test_a_draft_cancel_lists_nothing(test_db, shop):
    order_id = _sell(test_db, shop, status="DRAFT")
    plan = plan_return(test_db, order_id, "CANCELLED")
    assert (plan["blockers"], plan["products"], plan["materials"]) == ([], [], [])


def test_a_refund_of_a_pending_order_is_refused_with_the_typed_code(test_db, shop):
    order_id = _sell(test_db, shop, status="PENDING")
    plan = plan_return(test_db, order_id, "REFUNDED")
    assert plan["blockers"] == [
        {"code": "ORDER_RETURN_NOT_ALLOWED", "details": {"order_id": order_id, "status": "PENDING", "target": "REFUNDED"}}
    ]
    assert (plan["products"], plan["materials"]) == ([], [])
    with pytest.raises(ConflictError, match="Cannot refund order") as exc_info:
        process_return(test_db, order_id, "REFUNDED")
    assert exc_info.value.code == ErrorCode.ORDER_RETURN_NOT_ALLOWED
    assert exc_info.value.details == {"order_id": order_id, "status": "PENDING", "target": "REFUNDED"}


def test_a_cancel_of_a_completed_order_and_a_second_cancel_are_refused(test_db, shop):
    done = _sell(test_db, shop, quantity=2, status="COMPLETED")
    assert [b["code"] for b in plan_return(test_db, done, "CANCELLED")["blockers"]] == ["ORDER_RETURN_NOT_ALLOWED"]
    paid = _sell(test_db, shop, quantity=2)
    process_return(test_db, paid, "CANCELLED")
    again = plan_return(test_db, paid, "CANCELLED")
    assert again["blockers"][0]["code"] == "ORDER_RETURN_NOT_ALLOWED"
    assert again["blockers"][0]["details"]["status"] == "CANCELLED"
    with pytest.raises(ConflictError, match="is already CANCELLED") as exc_info:
        process_return(test_db, paid, "CANCELLED")
    assert exc_info.value.code == ErrorCode.ORDER_RETURN_NOT_ALLOWED


def test_a_voided_order_has_nothing_to_return(test_db, shop):
    order_id = _sell(test_db, shop, quantity=2)
    void_order(test_db, order_id, "mistake")
    plan = plan_return(test_db, order_id, "CANCELLED")
    assert [b["code"] for b in plan["blockers"]] == ["ORDER_ALREADY_VOIDED"]
    assert (plan["products"], plan["materials"]) == ([], [])


def test_a_count_after_the_sale_blocks_the_cancel_preview_like_the_write(test_db, shop):
    order_id = _sell(test_db, shop, quantity=10)
    current = _stock(test_db, "MATERIAL", shop["envelope"])
    apply_stocktake(test_db, [{"item_type": "MATERIAL", "item_id": shop["envelope"], "counted": current + 5,
                               "system_quantity": current}], stocktake_date="2026-11-05")
    plan = plan_return(test_db, order_id, "CANCELLED")
    assert [b["code"] for b in plan["blockers"]] == ["STOCKTAKE_AFTER_SALE"]
    assert plan["blockers"][0]["details"]["item_name"] == "Envelope"
    assert (plan["products"], plan["materials"]) == ([], [])
    with pytest.raises(ConflictError) as exc_info:
        process_return(test_db, order_id, "CANCELLED")
    assert exc_info.value.code == ErrorCode.STOCKTAKE_AFTER_SALE
    # A refund does not read stock lots, so the count does not block it.
    assert plan_return(test_db, order_id, "REFUNDED")["blockers"] == []


def test_the_plan_refuses_a_wrong_target_and_an_unknown_order(test_db, shop):
    order_id = _sell(test_db, shop, quantity=2)
    with pytest.raises(ValidationError) as exc_info:
        plan_return(test_db, order_id, "VOIDED")
    assert exc_info.value.field == "new_status"
    with pytest.raises(NotFoundError):
        plan_return(test_db, 9999, "CANCELLED")


def test_the_preview_writes_nothing(test_db, shop):
    order_id = _sell(test_db, shop)
    before = [tuple(r) for r in test_db.execute("SELECT * FROM stock_movements ORDER BY id")]
    audit = test_db.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    plan_return(test_db, order_id, "CANCELLED")
    plan_return(test_db, order_id, "REFUNDED")
    assert [tuple(r) for r in test_db.execute("SELECT * FROM stock_movements ORDER BY id")] == before
    assert test_db.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == audit
    assert get_product(test_db, shop["card"])["current_stock"] == 0


# ----------------------------------------------------------------- the API


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def test_api_return_preview_shape_and_errors(client):
    conn = get_connection(os.environ["REBEL_DB"])
    try:
        paper = add_material(conn, "Card paper", "STOCK", 500, initial_stock=100)
        card = add_product(conn, "Postcard", cat(conn, "OTHER"), 30_000, 20_000, made_to_order=True)
        add_recipe_item(conn, card, paper, 1)
        conn.execute("UPDATE products SET current_stock = 5, unit_cost = 3000 WHERE id = ?", (card,))
        conn.commit()
        method = add_payment_method(conn, "Card", "IMMEDIATE")
        order_id = record_order(conn, "INSTAGRAM", [{"product_id": card, "quantity": 7, "unit_price": 30_000}],
                                order_date="2026-10-10", shipping_charge=0, postage_cost=0, packaging_kit_id=None,
                                payment_method_id=method, status="PAID")
    finally:
        conn.close()
    response = client.get(f"/orders/{order_id}/return-preview", params={"status": "CANCELLED"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["target"] == "CANCELLED" and body["blockers"] == []
    assert body["products"] == [{"item_id": card, "name": "Postcard", "quantity": 5}]
    assert body["materials"] == [{"item_id": paper, "name": "Card paper", "unit": "piece", "quantity": 2.0,
                                  "reasons": {"PRODUCTION_CONSUMPTION": 2.0}}]
    refused = client.get(f"/orders/{order_id}/return-preview", params={"status": "REFUNDED"})
    assert refused.status_code == 200 and refused.json()["products"][0]["quantity"] == 7
    assert client.get(f"/orders/{order_id}/return-preview", params={"status": "VOIDED"}).status_code == 422
    assert client.get(f"/orders/{order_id}/return-preview").status_code == 422
    missing = client.get("/orders/9999/return-preview", params={"status": "CANCELLED"})
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "NOT_FOUND"
    # The write answers a wrong status with the typed code the preview lists.
    pending = client.post(f"/orders/{order_id}/return", json={"status": "CANCELLED"})
    assert pending.status_code == 200
    again = client.post(f"/orders/{order_id}/return", json={"status": "CANCELLED"})
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "ORDER_RETURN_NOT_ALLOWED"
    assert again.json()["error"]["details"] == {"order_id": order_id, "status": "CANCELLED", "target": "CANCELLED"}
