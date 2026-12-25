"""The HTTP contract of the order discount, the discount reasons and the discounts report (accounting-rules sections 7 and 9)."""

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


def _error(response, status):
    assert response.status_code == status, response.text
    ENVELOPE.validate_python(response.json())
    return response.json()["error"]


@pytest.fixture
def body(client):
    category = client.get("/categories", params={"kind": "PRODUCT"}).json()[0]["id"]
    product = client.post("/products", json={"name": "Fictional LP", "category_id": category,
                                             "retail_price": 30_000, "wholesale_price": 20_000}).json()["id"]
    client.post("/adjustments", json={"item_type": "PRODUCT", "item_id": product, "quantity_change": 10,
                                      "reason": "ADJUSTMENT", "unit_cost": 9_000})
    return {"channel": "IN_PERSON", "items": [{"product_id": product, "quantity": 2, "unit_price": 30_000}], "order_date": DAY,
            "packaging_kit_id": None, "payment_method_id": api_sale_method(client), "status": "PAID", "postage_cost": 0,
            "shipping_charge": 5_000}


def test_record_read_edit_and_preview(client, body):
    reasons = client.get("/discount-reasons").json()
    assert [r["name"] for r in reasons][:2] == ["خرید اول", "بلک فرایدی"] and "name_key" not in reasons[0]
    created = client.post("/orders", json={**body, "order_discount": {"percent_bps": 1000, "reason_id": reasons[1]["id"]}})
    assert created.status_code == 201, created.text
    detail = created.json()
    discount = {"amount": 6_000, "percent_bps": 1000, "reason_id": reasons[1]["id"], "reason": "بلک فرایدی"}
    assert detail["order"]["order_discount"] == discount and detail["customer_total"] == 59_000
    assert detail["items"][0]["order_discount_share"] == 6_000 and detail["items"][0]["discount_reason_id"] is None
    assert client.get("/orders").json()[0]["order_discount"] == discount

    order_id = detail["order"]["id"]
    preview = client.post(f"/orders/{order_id}/edit-preview", json={"order_discount": {"amount": 1_000}}).json()
    after = {"amount": 1_000, "percent_bps": None, "reason_id": None, "reason": None}
    assert preview["order_discount"] == {"before": discount, "after": after}
    assert preview["figures"]["customer_total"] == {"before": 59_000, "after": 64_000} and preview["changes"] == []
    assert client.patch(f"/orders/{order_id}", json={"notes": "n"}).json()["order"]["order_discount"] == discount  # omitted = kept
    assert client.patch(f"/orders/{order_id}", json={"order_discount": {"amount": 1_000}}).json()["order"]["order_discount"] == after
    assert client.patch(f"/orders/{order_id}", json={"order_discount": None}).json()["order"]["order_discount"] is None


def test_the_errors(client, body):
    error = _error(client.post("/orders", json={**body, "order_discount": {"amount": 60_001}}), 422)
    assert (error["code"], error["field"], error["details"]) == (
        "ORDER_DISCOUNT_TOO_LARGE", "order_discount.amount", {"amount": 60_001, "items_total": 60_000})
    for bad in ({"amount": 1.5}, {"amount": "1"}, {"percent_bps": 0}, {"percent_bps": 10_001}, {"amount": 1, "x": 1}, {},
                {"amount": 1, "percent_bps": 1}, {"amount": 1, "reason_id": 1, "reason": "x"}):
        _error(client.post("/orders", json={**body, "order_discount": bad}), 422)
    assert _error(client.post("/orders", json={**body, "order_discount": {"amount": 1, "reason_id": 99}}), 422)["code"] == (
        "DISCOUNT_REASON_NOT_FOUND")
    client.patch("/discount-reasons/1", json={"is_active": False})
    line = {**body["items"][0], "discount_amount": 1, "discount_reason_id": 1}
    error = _error(client.post("/orders", json={**body, "items": [line]}), 422)
    assert (error["code"], error["field"]) == ("DISCOUNT_REASON_INACTIVE", "items.0.discount_reason_id")


def test_the_reasons(client):
    created = client.post("/discount-reasons", json={"name": "همکار"})
    assert created.status_code == 201 and created.json()["is_active"] == 1
    reason = created.json()["id"]
    assert _error(client.post("/discount-reasons", json={"name": "همكار"}), 409)["details"] == {
        "entity": "discount_reason", "existing_id": reason}
    assert client.patch(f"/discount-reasons/{reason}", json={"name": "همکاران", "is_active": False}).json()["name"] == "همکاران"
    assert reason not in [r["id"] for r in client.get("/discount-reasons").json()]
    assert reason in [r["id"] for r in client.get("/discount-reasons", params={"include_inactive": True}).json()]
    _error(client.patch("/discount-reasons/999", json={"name": "x"}), 404)
    _error(client.post("/discount-reasons", json={"name": " "}), 422)
    assert client.delete(f"/discount-reasons/{reason}").status_code == 405


def test_the_default_of_a_reason(client):
    created = client.post("/discount-reasons", json={"name": "همکار", "default_discount": {"amount": 600_000}}).json()
    assert created["default_discount"] == {"amount": 600_000, "percent_bps": None}
    url = f"/discount-reasons/{created['id']}"
    assert client.patch(url, json={"name": "همکاران"}).json()["default_discount"]["amount"] == 600_000  # not sent = unchanged
    assert client.patch(url, json={"default_discount": {"percent_bps": 1000}}).json()["default_discount"] == {
        "amount": None, "percent_bps": 1000}
    assert client.patch(url, json={"default_discount": None}).json()["default_discount"] is None
    assert client.post("/discount-reasons", json={"name": "ساده"}).json()["default_discount"] is None
    for bad in ({"amount": 0}, {"amount": 1, "percent_bps": 1}, {"percent_bps": 10_001}, {"amount": 1.5}, {}):
        _error(client.patch(url, json={"default_discount": bad}), 422)


def test_the_reports(client, body):
    line = {**body["items"][0], "discount_amount": 2_000, "discount_reason": "typed"}
    assert client.post("/orders", json={**body, "items": [line], "order_discount": {"amount": 3_000}}).status_code == 201
    report = client.get("/reports/discounts", params={"start_date": DAY, "end_date": DAY}).json()
    assert (report["line_amount"], report["order_amount"], report["total"], report["order_count"]) == (2_000, 3_000, 5_000, 1)
    assert [r["name"] for r in report["reasons"]] == [None, "typed"]
    assert report["months"][0]["jalali_month"] == 7 and report["consignment_price_cut"] == 0
    pnl = client.get("/reports/profit-and-loss").json()
    assert (pnl["product_sales_gross"], pnl["product_sales_revenue"]) == (60_000, 55_000)
    comparison = client.get("/reports/profit-and-loss/comparison", params={"start_date": DAY, "end_date": DAY}).json()
    assert [r["current"] for r in comparison["discount_reasons"]] == [3_000, 2_000]
