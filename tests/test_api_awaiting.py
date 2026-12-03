"""Orders waiting for materials over HTTP (accounting-rules section 25): POST /orders/stock-check, POST /orders with
awaiting_materials, GET /orders?awaiting=, POST /orders/fulfil-preview and /orders/fulfil, and the typed refusals."""

import pytest
from fastapi.testclient import TestClient
from pydantic import TypeAdapter

from api.main import app
from api.schemas.errors import ErrorEnvelope
from tests.helpers import api_sale_method

ENVELOPE = TypeAdapter(ErrorEnvelope)


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def shop(client):
    """A made-to-order album (recipe: 1 CD case, 1 blank CD) with 1 case and 40 discs, and a shirt with 2 in stock."""
    category = client.get("/categories", params={"kind": "PRODUCT"}).json()[0]["id"]

    def post(url, body, status=201):
        response = client.post(url, json=body)
        assert response.status_code == status, response.text
        return response.json()

    case = post("/materials", {"name": "CD case", "type": "STOCK", "unit_cost": 800, "initial_stock": 1})["id"]
    disc = post("/materials", {"name": "Blank CD", "type": "STOCK", "unit_cost": 750, "initial_stock": 40})["id"]
    album = post("/products", {"name": "Fictional Album", "category_id": category, "retail_price": 9_500_000,
                               "wholesale_price": 7_000_000, "made_to_order": True})["id"]
    for material in (case, disc):
        post(f"/products/{album}/recipe/items", {"material_id": material, "quantity_needed": 1})
    shirt = post("/products", {"name": "Fictional Shirt", "category_id": category, "retail_price": 3_000_000,
                               "wholesale_price": 2_000_000})["id"]
    post("/adjustments", {"item_type": "PRODUCT", "item_id": shirt, "quantity_change": 2, "reason": "ADJUSTMENT",
                          "unit_cost": 500})
    return {"case": case, "disc": disc, "album": album, "shirt": shirt, "method": api_sale_method(client)}


def _body(shop, product, quantity, **extra):
    body = {"channel": "WEBSITE", "items": [{"product_id": shop[product], "quantity": quantity, "unit_price": 9_500_000}],
            "packaging_kit_id": None, "payment_method_id": shop["method"], "status": "PAID"}
    body.update(extra)
    return body


def _error(response, status):
    assert response.status_code == status, response.text
    ENVELOPE.validate_python(response.json())
    return response.json()["error"]


def _waiting(client, shop, quantity=3):
    response = client.post("/orders", json=_body(shop, "album", quantity, awaiting_materials=True))
    assert response.status_code == 201, response.text
    return response.json()


def _restock(client, shop):
    response = client.post("/adjustments", json={"item_type": "MATERIAL", "item_id": shop["case"], "quantity_change": 20,
                                                 "reason": "ADJUSTMENT"})
    assert response.status_code == 201, response.text


def test_stock_check_lists_what_is_short_and_writes_nothing(client, shop):
    response = client.post("/orders/stock-check", json={
        "channel": "WEBSITE", "items": [{"product_id": shop["album"], "quantity": 3}], "packaging_kit_id": None})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["short"] == 1 and body["no_cost"] == []
    (case,) = body["shortages"]
    assert case == {"item_type": "MATERIAL", "item_id": shop["case"], "item_name": "CD case", "unit": "piece",
                    "needed": 3, "available": 1, "missing": 2, "sources": ["RECIPE"], "waiting_demand": 0}
    assert client.get("/orders").json() == []
    ok = client.post("/orders/stock-check", json={"channel": "WEBSITE", "items": [{"product_id": shop["shirt"], "quantity": 1}],
                                                  "packaging_kit_id": None}).json()
    assert ok == {"short": 0, "shortages": [], "no_cost": []}


def test_stock_check_rejects_an_unknown_channel_and_a_bad_quantity(client, shop):
    bad_channel = _error(client.post("/orders/stock-check", json={
        "channel": "NOWHERE", "items": [{"product_id": shop["shirt"], "quantity": 1}]}), 422)
    assert bad_channel["field"] == "channel"
    _error(client.post("/orders/stock-check", json={"channel": "WEBSITE", "items": [{"product_id": shop["shirt"], "quantity": 0}]}), 422)


def test_a_waiting_order_is_recorded_flagged_and_listed(client, shop):
    created = _waiting(client, shop)
    order = created["order"]
    assert order["awaiting_materials"] == 1 and order["stock_committed"] == 0 and created["profit"] is None
    assert order["ordered_at"] == order["order_date"] == order["sale_moment"]
    normal = client.post("/orders", json=_body(shop, "shirt", 1)).json()["order"]
    assert normal["awaiting_materials"] == 0
    waiting_list = client.get("/orders", params={"awaiting": "true"}).json()
    assert [o["id"] for o in waiting_list] == [order["id"]] and waiting_list[0]["profit"] is None
    assert [o["id"] for o in client.get("/orders", params={"awaiting": "false"}).json()] == [normal["id"]]
    assert {o["id"] for o in client.get("/orders").json()} == {order["id"], normal["id"]}
    assert client.get(f"/orders/{order['id']}").json()["order"]["awaiting_materials"] == 1


def test_recording_a_waiting_order_that_is_not_short_is_a_409(client, shop):
    error = _error(client.post("/orders", json=_body(shop, "shirt", 1, awaiting_materials=True)), 409)
    assert error["code"] == "ORDER_NOT_SHORT" and error["details"] == {}
    assert client.get("/orders").json() == []


def test_the_fulfil_preview_and_the_fulfil(client, shop):
    waiting = _waiting(client, shop)["order"]
    short = client.post("/orders/fulfil-preview", json={"order_ids": [waiting["id"]]}).json()
    assert short["orders"] == [] and [b["code"] for b in short["blockers"]] == ["FULFIL_STOCK_SHORT"]
    error = _error(client.post("/orders/fulfil", json={"order_ids": [waiting["id"]]}), 409)
    assert error["code"] == "FULFIL_STOCK_SHORT"
    (short_order,) = error["details"]["orders"]
    assert short_order["order_id"] == waiting["id"] and short_order["shortages"][0]["missing"] == 2

    _restock(client, shop)
    preview = client.post("/orders/fulfil-preview", json={"order_ids": [waiting["id"]]})
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["blockers"] == [] and body["fulfil_date"] is not None
    (figures,) = body["orders"]
    assert figures["lines"][0]["to_make"] == 3 and figures["cogs"] == 3 * (800 + 750)
    assert client.get(f"/orders/{waiting['id']}").json()["order"]["awaiting_materials"] == 1  # the preview wrote nothing

    done = client.post("/orders/fulfil", json={"order_ids": [waiting["id"]]})
    assert done.status_code == 200, done.text
    assert done.json()["count"] == 1 and done.json()["orders"][0]["ordered_at"] == waiting["ordered_at"]
    detail = client.get(f"/orders/{waiting['id']}").json()
    assert detail["order"]["awaiting_materials"] == 0 and detail["order"]["stock_committed"] == 1
    assert detail["profit"] == figures["profit"]
    assert detail["order"]["ordered_at"] == waiting["ordered_at"] and detail["order"]["order_date"] >= waiting["order_date"]
    assert _error(client.post("/orders/fulfil", json={"order_ids": [waiting["id"]]}), 409)["code"] == "ORDER_NOT_AWAITING"


def test_fulfil_dates_and_input_errors(client, shop):
    waiting = _waiting(client, shop, 2)["order"]
    _restock(client, shop)
    future = _error(client.post("/orders/fulfil", json={"order_ids": [waiting["id"]], "fulfil_date": "2999-01-01"}), 422)
    assert future["code"] == "DATE_IN_FUTURE" and future["field"] == "fulfil_date"
    _error(client.post("/orders/fulfil", json={"order_ids": []}), 422)
    _error(client.post("/orders/fulfil", json={"order_ids": [waiting["id"], waiting["id"]]}), 422)
    assert client.post("/orders/fulfil", json={"order_ids": [9999]}).status_code == 404


def test_a_waiting_paid_order_cannot_be_completed_in_bulk_or_refunded(client, shop):
    waiting = _waiting(client, shop)["order"]
    bulk = _error(client.post("/orders/bulk-status", json={"order_ids": [waiting["id"]], "status": "COMPLETED"}), 409)
    assert bulk["code"] == "ORDER_BULK_NOT_ELIGIBLE" and bulk["details"]["ineligible"][0]["awaiting_materials"] == 1
    status = _error(client.post(f"/orders/{waiting['id']}/status", json={"status": "COMPLETED"}), 409)
    assert status["code"] == "ORDER_AWAITING_MATERIALS" and status["details"] == {"order_id": waiting["id"], "action": "status"}
    refund = _error(client.post(f"/orders/{waiting['id']}/return", json={"status": "REFUNDED"}), 409)
    assert refund["code"] == "ORDER_AWAITING_MATERIALS" and refund["details"]["action"] == "refund"
    preview = client.get(f"/orders/{waiting['id']}/return-preview", params={"status": "REFUNDED"}).json()
    assert [b["code"] for b in preview["blockers"]] == ["ORDER_AWAITING_MATERIALS"]


def test_a_waiting_order_can_be_voided_and_the_preview_has_no_profit(client, shop):
    waiting = _waiting(client, shop)["order"]
    preview = client.get(f"/orders/{waiting['id']}/void-preview").json()
    assert preview["blockers"] == [] and preview["profit"] is None and preview["products"] == []
    voided = client.post(f"/orders/{waiting['id']}/void", json={"reason": "customer cancelled"})
    assert voided.status_code == 200, voided.text
    assert voided.json()["order"]["status"] == "VOIDED" and voided.json()["profit"] is None


# ------------------------------------------------------------------------------------------------ Build 2


def test_the_waiting_list_and_the_shopping_list(client, shop):
    assert client.get("/orders/awaiting").json() == {
        "summary": {"count": 0, "oldest_order_date": None, "money_held": 0}, "orders": []}
    assert client.get("/orders/awaiting/shopping-list").json() == {"items": []}
    older = _waiting(client, shop, 2)["order"]
    younger = _waiting(client, shop, 2)["order"]
    body = client.get("/orders/awaiting").json()
    assert body["summary"]["count"] == 2 and body["summary"]["oldest_order_date"] == older["sale_moment"]
    assert body["summary"]["money_held"] > 0
    assert [o["id"] for o in body["orders"]] == [older["id"], younger["id"]]
    first = body["orders"][0]
    assert first["awaiting_materials"] == 1 and first["profit"] is None and first["problem"] is None
    assert first["fifo_fulfillable"] == 0 and first["days_waiting"] == 0
    assert first["items"] == [{"product_id": shop["album"], "name": "Fictional Album", "quantity": 2}]
    assert [(s["item_name"], s["missing"], s["sources"]) for s in first["shortages_alone"]] == [("CD case", 1, ["RECIPE"])]

    items = client.get("/orders/awaiting/shopping-list").json()["items"]
    case = next(i for i in items if i["item_id"] == shop["case"])
    assert (case["needed"], case["in_stock"], case["to_buy"], case["to_min"], case["min_stock"]) == (4, 1, 3, 3, None)
    assert [o["order_id"] for o in case["orders"]] == [older["id"], younger["id"]]

    _restock(client, shop)  # 21 cases: both fit
    flags = {o["id"]: o["fifo_fulfillable"] for o in client.get("/orders/awaiting").json()["orders"]}
    assert flags == {older["id"]: 1, younger["id"]: 1}
    assert client.post("/orders/fulfil", json={"order_ids": [older["id"]]}).status_code == 200
    assert [o["id"] for o in client.get("/orders/awaiting").json()["orders"]] == [younger["id"]]


def test_a_waiting_order_is_edited_over_http(client, shop):
    waiting = _waiting(client, shop, 3)["order"]
    body = {"items": [{"product_id": shop["album"], "quantity": 1, "unit_price": 9_000_000}], "shipping_charge": 0,
            "notes": "less"}
    preview = client.post(f"/orders/{waiting['id']}/edit-preview", json=body)
    assert preview.status_code == 200, preview.text
    shown = preview.json()
    assert shown["blockers"] == [] and shown["stock"] == [] and shown["figures"]["profit"] == {"before": None, "after": None}
    assert shown["lines"][0]["after"]["unit_cost_at_time"] is None
    done = client.patch(f"/orders/{waiting['id']}", json=body)
    assert done.status_code == 200, done.text
    detail = done.json()
    assert detail["order"]["awaiting_materials"] == 1 and detail["order"]["stock_committed"] == 0
    assert detail["customer_total"] == 9_000_000 and detail["profit"] is None
    postage = _error(client.patch(f"/orders/{waiting['id']}", json={"postage_cost": 500}), 409)
    assert postage["code"] == "ORDER_AWAITING_MATERIALS" and postage["details"]["action"] == "edit_postage"
    blockers = client.post(f"/orders/{waiting['id']}/edit-preview", json={"postage_cost": 500}).json()["blockers"]
    assert [b["code"] for b in blockers] == ["ORDER_AWAITING_MATERIALS"]
