"""POST /orders/{id}/edit-preview and PATCH /orders/{id}: the HTTP contract of the light order edit
(accounting-rules section 20, "Light edit")."""

import pytest
from fastapi.testclient import TestClient
from pydantic import TypeAdapter

from api.main import app
from api.schemas.errors import ErrorEnvelope
from tests.helpers import api_sale_method

ENVELOPE = TypeAdapter(ErrorEnvelope)
DAY = "2026-10-10"


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def _error(response):
    ENVELOPE.validate_python(response.json())
    return response.json()["error"]


@pytest.fixture
def order(client):
    category = client.get("/categories", params={"kind": "PRODUCT"}).json()[0]["id"]
    product = client.post("/products", json={"name": "Fictional LP", "category_id": category,
                                             "retail_price": 30_000, "wholesale_price": 20_000}).json()["id"]
    client.post("/adjustments", json={"item_type": "PRODUCT", "item_id": product, "quantity_change": 10,
                                      "reason": "ADJUSTMENT", "unit_cost": 9_000})
    created = client.post("/orders", json={
        "channel": "IN_PERSON", "items": [{"product_id": product, "quantity": 1, "unit_price": 30_000}],
        "order_date": DAY, "packaging_kit_id": None, "payment_method_id": api_sale_method(client),
        "status": "PAID", "postage_cost": 0, "shipping_charge": 0,
    })
    assert created.status_code == 201, created.text
    return created.json()["order"]


def test_patch_changes_the_sent_fields_and_returns_the_detail(client, order):
    response = client.patch(f"/orders/{order['id']}", json={"order_date": "2026-10-11", "shipping_charge": 5_000,
                                                            "customer_name": "Test Customer"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["order"]["order_date"] == "2026-10-11 20:29:59"
    assert body["order"]["shipping_charge"] == 5_000
    assert body["order"]["customer_name"] == "Test Customer"
    assert body["customer_total"] == 35_000
    assert body["order"]["paid_date"] == order["paid_date"]


def test_the_preview_shape_and_no_write(client, order):
    response = client.post(f"/orders/{order['id']}/edit-preview", json={"postage_cost": 7_000, "notes": "n"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["blockers"] == []
    assert body["changes"] == [{"field": "postage_cost", "before": 0, "after": 7_000},
                               {"field": "notes", "before": None, "after": "n"}]
    assert body["figures"]["profit"]["after"] == body["figures"]["profit"]["before"] - 7_000
    assert body["figures"]["order_day"] == {"before": DAY, "after": DAY}
    assert client.get(f"/orders/{order['id']}").json()["order"]["postage_cost"] == 0


def test_the_preview_reports_a_blocker_with_list_details(client, order):
    client.post(f"/orders/{order['id']}/return", json={"status": "CANCELLED", "reason": "x"})
    body = client.post(f"/orders/{order['id']}/edit-preview", json={"postage_cost": 1}).json()
    assert body["blockers"] == [{"code": "ORDER_EDIT_NOT_ALLOWED",
                                 "details": {"order_id": order["id"], "status": "CANCELLED", "fields": ["postage_cost"]}}]


def test_a_refusal_is_a_409_envelope_with_its_details_model(client, order):
    client.post(f"/orders/{order['id']}/return", json={"status": "CANCELLED", "reason": "x"})
    response = client.patch(f"/orders/{order['id']}", json={"shipping_charge": 1})
    assert response.status_code == 409
    error = _error(response)
    assert error["code"] == "ORDER_EDIT_NOT_ALLOWED"
    assert error["details"] == {"order_id": order["id"], "status": "CANCELLED", "fields": ["shipping_charge"]}


@pytest.mark.parametrize("body", [
    {}, {"shipping_charge": 1.5}, {"shipping_charge": "10"}, {"shipping_charge": True}, {"postage_cost": -1},
    {"order_date": "10/11/2026"}, {"payment_method_id": "1"}, {"channel": "WEBSITE"}, {"items": []},
    {"payment_method_id": None}, {"paid_date": None}, {"transaction_fee": 5},
])
def test_bad_bodies_are_422_envelopes_and_write_nothing(client, order, body):
    response = client.patch(f"/orders/{order['id']}", json=body)
    assert response.status_code == 422, response.text
    _error(response)
    assert client.get(f"/orders/{order['id']}").json()["order"] == order | {"payment_method_name": order["payment_method_name"]}


def test_a_future_date_is_422_date_in_future(client, order):
    response = client.patch(f"/orders/{order['id']}", json={"order_date": "2999-01-01"})
    assert response.status_code == 422
    error = _error(response)
    assert (error["code"], error["field"]) == ("DATE_IN_FUTURE", "order_date")


def test_an_unknown_order_is_404(client):
    assert client.patch("/orders/999", json={"notes": "x"}).status_code == 404
    assert client.post("/orders/999/edit-preview", json={"notes": "x"}).status_code == 404


def _kit(client, name="Fictional kit"):
    material = client.post("/materials", json={"name": f"{name} box", "type": "STOCK", "unit_cost": 2_000,
                                               "initial_stock": 10})
    assert material.status_code == 201, material.text
    kit = client.post("/packaging/kits", json={"name": name})
    assert kit.status_code == 201, kit.text
    added = client.post(f"/packaging/kits/{kit.json()['id']}/items",
                        json={"material_id": material.json()["id"], "quantity": 1})
    assert added.status_code in (200, 201), added.text
    return kit.json()["id"], material.json()["id"]


def test_patch_sets_a_kit_and_the_preview_lists_its_stock(client, order):
    kit_id, material_id = _kit(client)
    preview = client.post(f"/orders/{order['id']}/edit-preview", json={"packaging_kit_id": kit_id})
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["figures"]["packaging_cost"] == {"before": 0, "after": 2_000}
    assert body["stock"] == [{"item_type": "MATERIAL", "item_id": material_id, "name": "Fictional kit box",
                              "unit": "piece", "out": 1.0, "returned": 0.0, "unit_cost_before": 2_000,
                              "unit_cost_after": 2_000, "cost_per": 1, "counted_on": None,
                              "reasons": {"PACKAGING": {"out": 1.0, "returned": 0.0}}}]
    response = client.patch(f"/orders/{order['id']}", json={"packaging_kit_id": kit_id})
    assert response.status_code == 200, response.text
    assert response.json()["order"]["packaging_kit_id"] == kit_id
    assert response.json()["order"]["packaging_cost"] == 2_000
    cleared = client.patch(f"/orders/{order['id']}", json={"packaging_kit_id": None})
    assert cleared.json()["order"]["packaging_kit_id"] is None and cleared.json()["order"]["packaging_cost"] == 0


def test_patch_changes_a_line_price_and_the_preview_lists_the_line(client, order):
    item = client.get(f"/orders/{order['id']}").json()["items"][0]
    line = {"product_id": item["product_id"], "quantity": 1, "unit_price": 25_000, "discount_amount": 1_000}
    preview = client.post(f"/orders/{order['id']}/edit-preview", json={"items": [line]}).json()
    assert preview["lines"][0]["after"] == {"quantity": 1, "list_unit_price": 25_000, "discount_amount": 1_000,
                                            "unit_cost_at_time": 9_000}
    response = client.patch(f"/orders/{order['id']}", json={"items": [line]})
    assert response.status_code == 200, response.text
    assert response.json()["customer_total"] == 24_000


@pytest.mark.parametrize("line", [
    {"quantity": 1, "unit_price": 1.5}, {"quantity": 0, "unit_price": 1}, {"quantity": 1, "unit_price": 1, "x": 1},
])
def test_a_bad_line_is_a_422(client, order, line):
    item = client.get(f"/orders/{order['id']}").json()["items"][0]
    response = client.patch(f"/orders/{order['id']}", json={"items": [{"product_id": item["product_id"], **line}]})
    assert response.status_code == 422
    _error(response)


def test_two_lines_of_one_product_are_a_422_with_its_details_model(client, order):
    item = client.get(f"/orders/{order['id']}").json()["items"][0]
    line = {"product_id": item["product_id"], "quantity": 1, "unit_price": 30_000}
    response = client.patch(f"/orders/{order['id']}", json={"items": [line, line]})
    assert response.status_code == 422
    error = _error(response)
    assert (error["code"], error["field"]) == ("ORDER_DUPLICATE_ITEM", "items.1.product_id")
    assert error["details"] == {"index": 1, "product_id": item["product_id"]}


# ------------------------------------------------------------------ lines and quantities


def _line(product, quantity, price=30_000):
    return {"product_id": product, "quantity": quantity, "unit_price": price, "discount_amount": 0}


def test_patch_changes_a_quantity_and_adds_and_removes_lines_and_the_invoice_stays(client, order):
    first = client.get(f"/orders/{order['id']}").json()["items"][0]["product_id"]
    category = client.get("/categories", params={"kind": "PRODUCT"}).json()[0]["id"]
    second = client.post("/products", json={"name": "Second Fictional LP", "category_id": category,
                                            "retail_price": 30_000, "wholesale_price": 20_000}).json()["id"]
    client.post("/adjustments", json={"item_type": "PRODUCT", "item_id": second, "quantity_change": 5,
                                      "reason": "ADJUSTMENT", "unit_cost": 4_000})
    body = {"items": [_line(first, 3), _line(second, 2)]}
    preview = client.post(f"/orders/{order['id']}/edit-preview", json=body).json()
    assert [(l["change"], l["product_id"]) for l in preview["lines"]] == [("changed", first), ("added", second)]
    assert preview["lines"][0]["before"]["quantity"] == 1 and preview["lines"][0]["after"]["quantity"] == 3
    assert preview["lines"][1]["before"] is None and preview["lines"][1]["after"]["unit_cost_at_time"] == 4_000
    out = {row["item_id"]: row for row in preview["stock"]}
    assert out[first]["item_type"] == "PRODUCT" and out[first]["unit"] is None
    assert out[first]["reasons"] == {"SALE": {"out": 2.0, "returned": 0.0}}
    assert preview["blockers"] == []
    response = client.patch(f"/orders/{order['id']}", json=body)
    assert response.status_code == 200, response.text
    detail = response.json()
    assert detail["order"]["invoice_number"] == order["invoice_number"]
    assert [(i["product_id"], i["quantity"]) for i in detail["items"]] == [(first, 3), (second, 2)]
    assert detail["customer_total"] == 150_000
    removed = client.patch(f"/orders/{order['id']}", json={"items": [_line(second, 2)]})
    assert removed.status_code == 200, removed.text
    assert [i["product_id"] for i in removed.json()["items"]] == [second]
    assert client.get("/orders/%d" % order["id"]).json()["order"]["invoice_number"] == order["invoice_number"]


def test_an_inactive_product_added_is_a_422_with_its_details_model(client, order):
    category = client.get("/categories", params={"kind": "PRODUCT"}).json()[0]["id"]
    product = client.post("/products", json={"name": "Archived LP", "category_id": category,
                                             "retail_price": 1, "wholesale_price": 1}).json()["id"]
    client.post("/adjustments", json={"item_type": "PRODUCT", "item_id": product, "quantity_change": 5,
                                      "reason": "ADJUSTMENT", "unit_cost": 1})
    assert client.post(f"/products/{product}/deactivate").status_code == 200
    first = client.get(f"/orders/{order['id']}").json()["items"][0]["product_id"]
    body = {"items": [_line(first, 1), _line(product, 1)]}
    preview = client.post(f"/orders/{order['id']}/edit-preview", json=body).json()
    assert [b["code"] for b in preview["blockers"]] == ["PRODUCT_INACTIVE"]
    response = client.patch(f"/orders/{order['id']}", json=body)
    assert response.status_code == 422
    error = _error(response)
    assert (error["code"], error["field"]) == ("PRODUCT_INACTIVE", "items.1.product_id")
    assert error["details"] == {"index": 1, "product_id": product, "product_name": "Archived LP"}


def test_a_recipe_changed_since_the_sale_is_a_409_with_its_details_model(client):
    import os

    from db.connection import get_connection
    from db.materials import add_material
    from db.orders import record_order
    from db.products import add_product
    from db.recipes import add_recipe_item, update_recipe_item
    from tests.helpers import cat

    conn = get_connection(os.environ["REBEL_DB"])
    try:
        blank = add_material(conn, "Fictional blank", "STOCK", 1_000, initial_stock=10)
        album = add_product(conn, "Fictional made album", cat(conn, "ALBUM"), 5_000, 4_000, made_to_order=True)
        add_recipe_item(conn, album, blank, 1)
        order_id = record_order(conn, "IN_PERSON", [{"product_id": album, "quantity": 3, "unit_price": 5_000}],
                                order_date=DAY, packaging_kit_id=None, payment_method_id=api_sale_method(client),
                                status="PAID", postage_cost=0, shipping_charge=0)
        update_recipe_item(conn, album, blank, 2)
    finally:
        conn.close()
    body = {"items": [_line(album, 1, 5_000)]}
    preview = client.post(f"/orders/{order_id}/edit-preview", json=body).json()
    [blocker] = preview["blockers"]
    assert blocker["code"] == "RECIPE_CHANGED_SINCE_SALE" and blocker["details"]["changed_at"]
    response = client.patch(f"/orders/{order_id}", json=body)
    assert response.status_code == 409
    error = _error(response)
    assert error["code"] == "RECIPE_CHANGED_SINCE_SALE"
    assert (error["details"]["order_id"], error["details"]["product_id"], error["details"]["product_name"]) == (
        order_id, album, "Fictional made album")
    assert client.get(f"/orders/{order_id}").json()["items"][0]["quantity"] == 3
