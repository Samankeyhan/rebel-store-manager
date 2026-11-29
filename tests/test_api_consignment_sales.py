"""The HTTP contract of consignment sales, consignee payments and the summary (api/routers/consignments.py, accounting-rules
section 24), and the typed refusals of the ordinary order routes for a consignment sale."""

import pytest
from fastapi.testclient import TestClient
from pydantic import TypeAdapter

from api.main import app
from api.schemas.errors import ErrorEnvelope
from tests.helpers import api_sale_method

ENVELOPE = TypeAdapter(ErrorEnvelope)
HANDOVER_DAY = "2026-11-01"


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def _error(response):
    ENVELOPE.validate_python(response.json())
    return response.json()["error"]


@pytest.fixture
def shop(client):
    """A consignee with 10 units of a 30,000 product (cost 9,000) out since 2026-11-01 at 30% off: 21,000 each."""
    category = client.get("/categories", params={"kind": "PRODUCT"}).json()[0]["id"]
    product = client.post("/products", json={"name": "Fictional LP", "category_id": category,
                                             "retail_price": 30_000, "wholesale_price": 20_000}).json()["id"]
    assert client.post("/adjustments", json={"item_type": "PRODUCT", "item_id": product, "quantity_change": 20,
                                             "reason": "ADJUSTMENT", "unit_cost": 9_000}).status_code == 201
    consignee = client.post("/consignees", json={"name": "Fictional Consignee", "default_discount_bps": 3000}).json()["id"]
    handover = client.post("/consignments", json={"consignee_id": consignee, "handover_date": HANDOVER_DAY,
                                                  "lines": [{"product_id": product, "quantity": 10}]})
    assert handover.status_code == 201, handover.text
    return {"product": product, "consignee": consignee, "line": handover.json()["lines"][0]["id"]}


def _sell(client, shop, quantity=4, day="2026-11-05", **extra):
    response = client.post(f"/consignees/{shop['consignee']}/sales", json={
        "sale_date": day, "lines": [{"consignment_line_id": shop["line"], "quantity": quantity}], **extra})
    assert response.status_code == 201, response.text
    return response.json()


# ------------------------------------------------------------------ sales


def test_a_sale_over_http_is_a_consignment_order_with_its_payment_status(client, shop):
    body = {"sale_date": "2026-11-05", "notes": "four sold", "lines": [{"consignment_line_id": shop["line"], "quantity": 4}]}
    preview = client.post(f"/consignees/{shop['consignee']}/sales/preview", json=body)
    assert preview.status_code == 200
    assert preview.json()["blockers"] == [] and (preview.json()["revenue"], preview.json()["cogs"], preview.json()["profit"]) == (84_000, 36_000, 48_000)
    assert client.get("/orders").json() == []  # a preview writes nothing

    created = client.post(f"/consignees/{shop['consignee']}/sales", json=body)
    assert created.status_code == 201, created.text
    detail = created.json()
    order = detail["order"]
    assert (order["channel"], order["status"], order["consignee_id"], order["notes"], order["payment_method_id"]) == (
        "CONSIGNMENT", "PENDING", shop["consignee"], "four sold", None)
    assert order["consignment_payment"] == {"paid": 0, "outstanding": 84_000, "status": "UNPAID"}
    assert (detail["customer_total"], detail["profit"]) == (84_000, 48_000)
    assert detail["items"][0]["consignment_line_id"] == shop["line"]
    assert client.get(f"/orders/{order['id']}").json() == detail
    listed = client.get("/orders").json()
    assert [(o["id"], o["channel"], o["consignee_id"]) for o in listed] == [(order["id"], "CONSIGNMENT", shop["consignee"])]

    consignee = client.get(f"/consignees/{shop['consignee']}").json()
    assert (consignee["units_out"], consignee["value_out_price"], consignee["owed"]) == (6, 126_000, 84_000)
    assert [(s["order_id"], s["total"], s["payment_status"]) for s in consignee["sales"]] == [(order["id"], 84_000, "UNPAID")]
    assert client.get("/consignees").json()[0]["owed"] == 84_000
    pnl = client.get("/reports/profit-and-loss").json()
    assert (pnl["total_revenue"], pnl["cogs"], pnl["order_count"]) == (84_000, 36_000, 1)
    channels = client.get("/reports/channels").json()
    assert [(c["channel"], c["total_revenue"]) for c in channels] == [("CONSIGNMENT", 84_000)]


def test_sale_refusals_use_the_typed_envelope(client, shop):
    url = f"/consignees/{shop['consignee']}/sales"
    line = {"consignment_line_id": shop["line"], "quantity": 11}
    error = _error(client.post(url, json={"lines": [line]}))
    assert (error["code"], error["details"]["out"], error["details"]["requested"]) == ("CONSIGNMENT_QUANTITY_EXCEEDS_OUT", 10, 11)
    error = _error(client.post(url, json={"sale_date": "2026-10-01", "lines": [{**line, "quantity": 1}]}))
    assert error["code"] == "CONSIGNMENT_DATE_BEFORE_HANDOVER"
    error = _error(client.post(url, json={"sale_date": "2999-01-01", "lines": [{**line, "quantity": 1}]}))
    assert error["code"] == "DATE_IN_FUTURE"
    error = _error(client.post(url, json={"lines": [{"consignment_line_id": 9999, "quantity": 1}]}))
    assert error["code"] == "CONSIGNMENT_LINE_MISMATCH"
    preview = client.post(f"{url}/preview", json={"lines": [line], "sale_date": "2999-01-01"}).json()
    assert [b["code"] for b in preview["blockers"]] == ["DATE_IN_FUTURE", "CONSIGNMENT_QUANTITY_EXCEEDS_OUT"]
    for bad in ({"lines": []}, {"lines": [{**line, "quantity": 0}]}, {"lines": [{**line, "quantity": 1}], "x": 1}):
        assert client.post(url, json=bad).status_code == 422
    assert client.post("/consignees/9999/sales", json={"lines": [{**line, "quantity": 1}]}).status_code == 404
    assert client.get("/orders").json() == []


def test_undoing_a_sale_is_a_void_and_it_is_refused_while_payments_exist(client, shop):
    order = _sell(client, shop)["order"]["id"]
    payment = client.post("/consignee-payments", json={"consignee_id": shop["consignee"], "payment_date": "2026-11-06",
                                                      "amount": 30_000, "method": "CASH"}).json()
    preview = client.get(f"/orders/{order}/void-preview").json()
    assert [b["code"] for b in preview["blockers"]] == ["CONSIGNMENT_SALE_HAS_PAYMENTS"]
    assert preview["blockers"][0]["details"] == {"order_id": order, "paid": 30_000, "payment_ids": [payment["id"]]}
    error = _error(client.post(f"/orders/{order}/void", json={"reason": "mistake"}))
    assert error["code"] == "CONSIGNMENT_SALE_HAS_PAYMENTS"
    assert error["details"]["payment_ids"] == [payment["id"]]
    assert client.delete(f"/consignee-payments/{payment['id']}").status_code == 204
    assert client.get(f"/orders/{order}/void-preview").json()["blockers"] == []
    voided = client.post(f"/orders/{order}/void", json={"reason": "mistake"})
    assert voided.status_code == 200 and voided.json()["order"]["status"] == "VOIDED"
    assert client.get("/reports/profit-and-loss").json()["total_revenue"] == 0
    assert client.get(f"/consignees/{shop['consignee']}").json()["owed"] == 0


# ------------------------------------------------------------------ the guards over HTTP


def test_every_ordinary_order_route_refuses_a_consignment_sale(client, shop):
    order = _sell(client, shop)["order"]["id"]
    before = client.get(f"/orders/{order}").json()

    def locked(response, action):
        assert response.status_code == 409, response.text
        error = _error(response)
        assert (error["code"], error["details"]) == ("CONSIGNMENT_ORDER_LOCKED", {"order_id": order, "action": action})

    locked(client.post(f"/orders/{order}/status", json={"status": "PAID"}), "status")
    locked(client.post("/orders/bulk-status", json={"order_ids": [order], "status": "COMPLETED"}), "bulk_status")
    locked(client.patch(f"/orders/{order}", json={"shipping_charge": 100}), "edit")
    locked(client.post(f"/orders/{order}/edit-preview", json={"shipping_charge": 100}), "edit")
    locked(client.post(f"/orders/{order}/return", json={"status": "CANCELLED"}), "return")
    locked(client.post(f"/orders/{order}/return", json={"status": "REFUNDED"}), "return")
    locked(client.patch(f"/orders/{order}/paid-date", json={"paid_date": "2026-11-06"}), "paid_date")
    locked(client.post(f"/orders/{order}/correct", json={"reason": "wrong", "order": {
        "channel": "WEBSITE", "items": [{"product_id": shop["product"], "quantity": 1, "unit_price": 1}],
        "payment_method_id": api_sale_method(client), "status": "PENDING"}}), "correct")
    preview = client.get(f"/orders/{order}/return-preview", params={"status": "CANCELLED"}).json()
    assert [b["code"] for b in preview["blockers"]] == ["CONSIGNMENT_ORDER_LOCKED"]
    assert client.get(f"/orders/{order}").json() == before
    assert [o["status"] for o in client.get("/orders").json()] == ["PENDING"]

    # only the text fields are editable
    edited = client.patch(f"/orders/{order}", json={"notes": "checked", "payment_reference": "r-1"})
    assert edited.status_code == 200, edited.text
    assert (edited.json()["order"]["notes"], edited.json()["order"]["payment_reference"]) == ("checked", "r-1")


def test_creating_an_order_with_the_consignment_channel_is_refused(client, shop):
    response = client.post("/orders", json={"channel": "CONSIGNMENT", "status": "PENDING", "payment_method_id": api_sale_method(client),
                                            "items": [{"product_id": shop["product"], "quantity": 1, "unit_price": 1}]})
    assert response.status_code == 422, response.text
    assert _error(response)["field"] == "channel"
    assert client.get("/orders").json() == []


# ------------------------------------------------------------------ payments


def test_payments_over_http_allocate_oldest_first_and_can_be_corrected_and_deleted(client, shop):
    a = _sell(client, shop, 4, "2026-11-05")["order"]["id"]
    b = _sell(client, shop, 2, "2026-11-09")["order"]["id"]
    preview = client.get("/consignee-payments/allocation-preview", params={"consignee_id": shop["consignee"], "amount": 100_000})
    assert preview.status_code == 200
    assert [(p["order_id"], p["outstanding"], p["amount"]) for p in preview.json()] == [(a, 84_000, 84_000), (b, 42_000, 16_000)]
    error = _error(client.get("/consignee-payments/allocation-preview", params={"consignee_id": shop["consignee"], "amount": 200_000}))
    assert (error["code"], error["details"]["balance"]) == ("CONSIGNEE_PAYMENT_EXCEEDS_BALANCE", 126_000)

    created = client.post("/consignee-payments", json={"consignee_id": shop["consignee"], "payment_date": "2026-11-12",
                                                      "amount": 100_000, "method": "BANK_TRANSFER", "reference": "tx-1"})
    assert created.status_code == 201, created.text
    payment = created.json()
    assert (payment["amount"], payment["method"], payment["payment_day"], payment["consignee_name"]) == (
        100_000, "BANK_TRANSFER", "2026-11-12", "Fictional Consignee")
    assert [(x["order_id"], x["amount"]) for x in payment["allocations"]] == [(a, 84_000), (b, 16_000)]
    assert client.get(f"/consignee-payments/{payment['id']}").json() == payment
    assert [p["id"] for p in client.get("/consignee-payments", params={"consignee_id": shop["consignee"]}).json()] == [payment["id"]]
    assert client.get("/consignee-payments", params={"start_date": "2026-11-13"}).json() == []
    assert client.get(f"/orders/{b}").json()["order"]["consignment_payment"] == {"paid": 16_000, "outstanding": 26_000, "status": "PARTIAL"}
    detail = client.get(f"/consignees/{shop['consignee']}").json()
    assert (detail["owed"], [p["id"] for p in detail["payments"]]) == (26_000, [payment["id"]])

    patched = client.patch(f"/consignee-payments/{payment['id']}", json={"method": "CASH", "note": "counted", "reference": None})
    assert patched.status_code == 200 and (patched.json()["method"], patched.json()["note"], patched.json()["reference"]) == ("CASH", "counted", None)
    assert patched.json()["amount"] == 100_000
    for bad in ({"amount": 5}, {"method": None}, {"payment_date": None}, {"method": "BITCOIN"}):
        assert client.patch(f"/consignee-payments/{payment['id']}", json=bad).status_code == 422
    error = _error(client.patch(f"/consignee-payments/{payment['id']}", json={"payment_date": "2026-11-01"}))
    assert error["code"] == "CONSIGNEE_PAYMENT_BEFORE_SALE"
    assert client.delete(f"/consignee-payments/{payment['id']}").status_code == 204
    assert client.get(f"/consignees/{shop['consignee']}").json()["owed"] == 126_000
    assert client.delete(f"/consignee-payments/{payment['id']}").status_code == 404
    assert client.get(f"/consignee-payments/{payment['id']}").status_code == 404


def test_payment_refusals_use_the_typed_envelope(client, shop):
    a = _sell(client, shop, 4)["order"]["id"]
    base = {"consignee_id": shop["consignee"], "payment_date": "2026-11-06", "method": "CASH"}
    error = _error(client.post("/consignee-payments", json={**base, "amount": 84_001}))
    assert error["code"] == "CONSIGNEE_PAYMENT_EXCEEDS_BALANCE"
    error = _error(client.post("/consignee-payments", json={**base, "amount": 100, "allocations": [{"order_id": a, "amount": 50}]}))
    assert (error["code"], error["details"]) == ("CONSIGNEE_PAYMENT_ALLOCATION_MISMATCH", {"amount": 100, "allocated": 50})
    error = _error(client.post("/consignee-payments", json={**base, "amount": 84_001, "allocations": [{"order_id": a, "amount": 84_001}]}))
    assert error["code"] == "CONSIGNEE_PAYMENT_EXCEEDS_DUE"
    error = _error(client.post("/consignee-payments", json={**base, "amount": 100, "allocations": [{"order_id": 9999, "amount": 100}]}))
    assert error["code"] == "CONSIGNEE_PAYMENT_ORDER_MISMATCH"
    error = _error(client.post("/consignee-payments", json={**base, "payment_date": "2026-11-04", "amount": 100}))
    assert error["code"] == "CONSIGNEE_PAYMENT_BEFORE_SALE"
    error = _error(client.post("/consignee-payments", json={**base, "payment_date": "2999-01-01", "amount": 100}))
    assert error["code"] == "DATE_IN_FUTURE"
    for bad in ({"amount": 0}, {"amount": 1.5}, {"amount": "100"}, {"amount": 100, "method": "BITCOIN"},
                {"amount": 100, "extra": 1}, {"amount": 100, "allocations": [{"order_id": a, "amount": 100.5}]}):
        assert client.post("/consignee-payments", json={**base, **bad}).status_code == 422
    assert client.post("/consignee-payments", json={**base, "consignee_id": 9999, "amount": 100}).status_code == 404
    assert client.get("/consignee-payments").json() == []


# ------------------------------------------------------------------ summary


def test_the_summary_over_http(client, shop):
    _sell(client, shop, 4, "2026-11-05")
    _sell(client, shop, 2, "2026-11-09")
    client.post("/consignee-payments", json={"consignee_id": shop["consignee"], "payment_date": "2026-11-10",
                                            "amount": 50_000, "method": "CARD"})
    summary = client.get("/consignment/summary")
    assert summary.status_code == 200, summary.text
    body = summary.json()
    (row,) = body["consignees"]
    assert (row["units_out"], row["value_out_cost"], row["value_out_price"], row["owed"]) == (4, 36_000, 84_000, 76_000)
    assert (row["sales_count"], row["sales_total"], row["payments_count"], row["payments_total"]) == (2, 126_000, 1, 50_000)
    assert (body["owed"], body["payments_total"], body["sales_total"]) == (76_000, 50_000, 126_000)
    early = client.get("/consignment/summary", params={"start_date": "2026-11-01", "end_date": "2026-11-07"}).json()
    assert (early["sales_count"], early["sales_total"], early["payments_total"], early["owed"]) == (1, 84_000, 0, 76_000)


def test_the_orders_list_over_http_shows_the_payment_status_and_filters_the_channel(client, shop):
    a = _sell(client, shop, 4, "2026-11-05")["order"]["id"]
    b = _sell(client, shop, 2, "2026-11-09")["order"]["id"]
    client.post("/consignee-payments", json={"consignee_id": shop["consignee"], "payment_date": "2026-11-12",
                                            "amount": 100_000, "method": "CASH"})
    rows = {o["id"]: o for o in client.get("/orders", params={"channel": "CONSIGNMENT"}).json()}
    assert set(rows) == {a, b}
    assert rows[a]["consignment_payment"] == {"paid": 84_000, "outstanding": 0, "status": "PAID"}
    assert rows[b]["consignment_payment"] == {"paid": 16_000, "outstanding": 26_000, "status": "PARTIAL"}
    assert rows[a]["consignee_id"] == shop["consignee"]
    assert client.get("/orders", params={"channel": "NOWHERE"}).status_code == 422
