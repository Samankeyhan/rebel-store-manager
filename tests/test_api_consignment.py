"""The HTTP contract of consignees, hand-overs and returns (api/routers/consignments.py, accounting-rules section 24):
bodies, status codes, previews that write nothing, and the typed error envelope."""

import pytest
from fastapi.testclient import TestClient
from pydantic import TypeAdapter

from api.main import app
from api.schemas.errors import ErrorEnvelope

ENVELOPE = TypeAdapter(ErrorEnvelope)


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def _error(response):
    ENVELOPE.validate_python(response.json())
    return response.json()["error"]


@pytest.fixture
def product(client):
    """A product with retail price 30,000 Rial, 10 in stock at a cost of 9,000."""
    category = client.get("/categories", params={"kind": "PRODUCT"}).json()[0]["id"]
    created = client.post("/products", json={"name": "Fictional LP", "category_id": category,
                                             "retail_price": 30_000, "wholesale_price": 20_000})
    assert created.status_code == 201, created.text
    stocked = client.post("/adjustments", json={"item_type": "PRODUCT", "item_id": created.json()["id"],
                                                "quantity_change": 10, "reason": "ADJUSTMENT", "unit_cost": 9_000})
    assert stocked.status_code == 201, stocked.text
    return created.json()["id"]


@pytest.fixture
def consignee(client):
    created = client.post("/consignees", json={"name": "Fictional Consignee", "default_discount_bps": 3000})
    assert created.status_code == 201, created.text
    return created.json()["id"]


def _stock(client, product):
    return client.get(f"/products/{product}").json()["current_stock"]


def _handover(client, consignee, product, quantity=4, **extra):
    response = client.post("/consignments", json={
        "consignee_id": consignee, "lines": [{"product_id": product, "quantity": quantity}], **extra})
    assert response.status_code == 201, response.text
    return response.json()


# ------------------------------------------------------------------ consignees


def test_consignees_are_created_listed_edited_and_deactivated(client):
    created = client.post("/consignees", json={"name": "  Fictional Person ", "default_discount_bps": 2500, "phone": "0900"})
    assert created.status_code == 201
    body = created.json()
    assert (body["name"], body["default_discount_bps"], body["phone"], body["is_active"]) == ("Fictional Person", 2500, "0900", 1)
    assert "name_key" not in body
    assert (body["units_out"], body["value_out_cost"], body["value_out_price"]) == (0, 0, 0)
    assert (body["open_lines"], body["handovers"], body["returns"]) == ([], [], [])

    patched = client.patch(f"/consignees/{body['id']}", json={"default_discount_bps": 3000, "phone": None})
    assert patched.status_code == 200
    assert (patched.json()["default_discount_bps"], patched.json()["phone"]) == (3000, None)
    assert client.patch(f"/consignees/{body['id']}", json={"is_active": 0}).json()["is_active"] == 0
    assert client.get("/consignees").json() == []
    listed = client.get("/consignees", params={"include_inactive": True}).json()
    assert [c["id"] for c in listed] == [body["id"]] and "open_lines" not in listed[0]
    assert client.get(f"/consignees/{body['id']}").status_code == 200
    assert client.get("/consignees/9999").status_code == 404


def test_consignee_requests_are_validated(client):
    duplicate = {"name": "Same Name"}
    assert client.post("/consignees", json=duplicate).status_code == 201
    error = _error(client.post("/consignees", json={"name": "same  name"}))
    assert (error["code"], error["details"]["entity"]) == ("NAME_DUPLICATE", "consignee")
    for bad in ({"name": "x", "default_discount_bps": 10001}, {"name": "x", "default_discount_bps": 30.5},
                {"name": "x", "default_discount_bps": "3000"}, {"name": "x", "extra": 1}):
        assert client.post("/consignees", json=bad).status_code == 422
    created = client.post("/consignees", json={"name": "Other"}).json()["id"]
    for bad in ({"name": None}, {"default_discount_bps": None}, {"is_active": 2}, {"is_active": None}):
        assert client.patch(f"/consignees/{created}", json=bad).status_code == 422


# ------------------------------------------------------------------ hand-overs


def test_a_handover_over_http_freezes_prices_and_takes_the_stock(client, consignee, product):
    handover = _handover(client, consignee, product, 4, handover_date="2026-10-10", notes="first batch")
    assert (handover["consignment_number"], handover["status"], handover["discount_bps"]) == ("CON-000001", "ACTIVE", 3000)
    assert (handover["handover_day"], handover["notes"]) == ("2026-10-10", "first batch")
    (line,) = handover["lines"]
    assert (line["list_unit_price"], line["unit_price"], line["unit_cost"], line["out"]) == (30_000, 21_000, 9_000, 4)
    assert (handover["value_out_cost"], handover["value_out_price"], handover["total_price"]) == (36_000, 84_000, 84_000)
    assert _stock(client, product) == 6
    pnl = client.get("/reports/profit-and-loss").json()
    assert (pnl["total_revenue"], pnl["cogs"], pnl["order_count"]) == (0, 0, 0)  # nothing reaches the P&L
    detail = client.get(f"/consignees/{consignee}").json()
    assert (detail["units_out"], detail["value_out_cost"], detail["value_out_price"]) == (4, 36_000, 84_000)
    assert [(l["line_id"], l["out"]) for l in detail["open_lines"]] == [(line["id"], 4)]
    assert [h["id"] for h in detail["handovers"]] == [handover["id"]]
    assert "lines" not in detail["handovers"][0]
    assert client.get(f"/consignments/{handover['id']}").json() == handover
    assert [h["id"] for h in client.get("/consignments", params={"consignee_id": consignee}).json()] == [handover["id"]]


def test_the_preview_writes_nothing_and_lists_blockers(client, consignee, product):
    body = {"consignee_id": consignee, "lines": [{"product_id": product, "quantity": 3}]}
    preview = client.post("/consignments/preview", json=body)
    assert preview.status_code == 200
    out = preview.json()
    assert out["blockers"] == [] and out["discount_bps"] == 3000
    (line,) = out["lines"]
    assert (line["unit_price"], line["unit_cost"], line["from_stock"], line["to_make"]) == (21_000, 9_000, 3, 0)
    assert (out["total_price"], out["total_cost"]) == (63_000, 27_000)
    assert client.get("/consignments").json() == [] and _stock(client, product) == 10
    short = client.post("/consignments/preview", json={**body, "lines": [{"product_id": product, "quantity": 11}]}).json()
    assert [b["code"] for b in short["blockers"]] == ["INSUFFICIENT_STOCK"]
    assert short["lines"][0]["unit_cost"] is None


def test_handover_refusals_use_the_typed_envelope(client, consignee, product):
    error = _error(client.post("/consignments", json={"consignee_id": consignee, "lines": [{"product_id": product, "quantity": 11}]}))
    assert error["code"] == "INSUFFICIENT_STOCK"
    error = _error(client.post("/consignments", json={"consignee_id": consignee, "lines": [
        {"product_id": product, "quantity": 1}, {"product_id": product, "quantity": 1}]}))
    assert (error["code"], error["details"]) == ("CONSIGNMENT_DUPLICATE_ITEM", {"index": 1, "product_id": product})
    error = _error(client.post("/consignments", json={"consignee_id": consignee, "handover_date": "2999-01-01",
                                                       "lines": [{"product_id": product, "quantity": 1}]}))
    assert error["code"] == "DATE_IN_FUTURE"
    client.patch(f"/consignees/{consignee}", json={"is_active": 0})
    error = _error(client.post("/consignments", json={"consignee_id": consignee, "lines": [{"product_id": product, "quantity": 1}]}))
    assert (error["code"], error["details"]["consignee_id"]) == ("CONSIGNEE_INACTIVE", consignee)
    for bad in ({"consignee_id": consignee, "lines": []},
                {"consignee_id": consignee, "lines": [{"product_id": product, "quantity": 0}]},
                {"consignee_id": consignee, "lines": [{"product_id": product, "quantity": 1, "unit_price": 1.5}]},
                {"consignee_id": consignee, "discount_bps": 10001, "lines": [{"product_id": product, "quantity": 1}]},
                {"consignee_id": consignee, "lines": [{"product_id": product, "quantity": 1, "x": 1}]}):
        assert client.post("/consignments", json=bad).status_code == 422
    assert client.get("/consignments/9999").status_code == 404
    assert _stock(client, product) == 10


def test_the_handover_sheet_downloads_as_a_pdf(client, consignee, product):
    handover = _handover(client, consignee, product)
    response = client.get(f"/consignments/{handover['id']}/sheet.pdf")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert f"handover_{handover['consignment_number']}.pdf" in response.headers["content-disposition"]
    assert response.content.startswith(b"%PDF")
    assert client.get("/consignments/999/sheet.pdf").status_code == 404


def test_a_handover_is_edited_and_cancelled_over_http(client, consignee, product):
    handover = _handover(client, consignee, product, 4)
    line_id = handover["lines"][0]["id"]
    patched = client.patch(f"/consignments/{handover['id']}", json={
        "handover_date": "2026-10-01", "notes": "moved", "lines": [{"line_id": line_id, "unit_price": 20_000}]})
    assert patched.status_code == 200
    assert (patched.json()["handover_day"], patched.json()["notes"], patched.json()["lines"][0]["unit_price"]) == (
        "2026-10-01", "moved", 20_000)
    assert client.patch(f"/consignments/{handover['id']}", json={"notes": None}).json()["notes"] is None
    assert client.patch(f"/consignments/{handover['id']}", json={"handover_date": None}).status_code == 422
    assert _stock(client, product) == 6

    preview = client.get(f"/consignments/{handover['id']}/cancel-preview").json()
    assert preview["blockers"] == [] and preview["products"][0]["quantity"] == 4
    error = _error(client.post(f"/consignments/{handover['id']}/cancel", json={"reason": "  "}))
    assert error["code"] == "VOID_REASON_REQUIRED"
    cancelled = client.post(f"/consignments/{handover['id']}/cancel", json={"reason": "entered twice"})
    assert cancelled.status_code == 200
    assert (cancelled.json()["status"], cancelled.json()["cancel_reason"], cancelled.json()["units_out"]) == ("CANCELLED", "entered twice", 0)
    assert _stock(client, product) == 10
    error = _error(client.post(f"/consignments/{handover['id']}/cancel", json={"reason": "again"}))
    assert error["code"] == "CONSIGNMENT_ALREADY_CANCELLED"
    assert client.get("/consignments").json() == []
    assert [h["id"] for h in client.get("/consignments", params={"include_cancelled": True}).json()] == [handover["id"]]
    assert _error(client.patch(f"/consignments/{handover['id']}", json={"notes": "x"}))["code"] == "CONSIGNMENT_ALREADY_CANCELLED"


# ------------------------------------------------------------------ returns


def test_a_return_over_http_previews_then_writes(client, consignee, product):
    handover = _handover(client, consignee, product, 4)
    line_id = handover["lines"][0]["id"]
    body = {"lines": [{"consignment_line_id": line_id, "quantity": 3}], "notes": "unsold"}
    preview = client.post(f"/consignees/{consignee}/returns/preview", json=body)
    assert preview.status_code == 200
    (line,) = preview.json()["lines"]
    assert preview.json()["blockers"] == []
    assert (line["quantity"], line["out"], line["stock_before"], line["stock_after"], line["unit_cost_after"]) == (3, 4, 6, 9, 9_000)
    assert _stock(client, product) == 6
    created = client.post(f"/consignees/{consignee}/returns", json=body)
    assert created.status_code == 201
    detail = created.json()
    assert (detail["units_out"], detail["value_out_cost"]) == (1, 9_000)
    assert [(r["quantity"], r["consignment_number"], r["notes"]) for r in detail["returns"]] == [(3, "CON-000001", "unsold")]
    assert detail["open_lines"][0]["returned"] == 3
    assert _stock(client, product) == 9
    assert client.get(f"/consignments/{handover['id']}").json()["returns"][0]["quantity"] == 3


def test_return_refusals_use_the_typed_envelope(client, consignee, product):
    handover = _handover(client, consignee, product, 2)
    line_id = handover["lines"][0]["id"]
    error = _error(client.post(f"/consignees/{consignee}/returns", json={"lines": [{"consignment_line_id": line_id, "quantity": 3}]}))
    assert error["code"] == "CONSIGNMENT_QUANTITY_EXCEEDS_OUT"
    assert error["details"] == {"index": 0, "consignment_line_id": line_id, "product_id": product,
                                "product_name": "Fictional LP", "out": 2, "requested": 3}
    other = client.post("/consignees", json={"name": "Someone Else"}).json()["id"]
    error = _error(client.post(f"/consignees/{other}/returns", json={"lines": [{"consignment_line_id": line_id, "quantity": 1}]}))
    assert error["code"] == "CONSIGNMENT_LINE_MISMATCH"
    error = _error(client.post(f"/consignees/{consignee}/returns", json={
        "return_date": "2000-01-01", "lines": [{"consignment_line_id": line_id, "quantity": 1}]}))
    assert error["code"] == "CONSIGNMENT_DATE_BEFORE_HANDOVER"
    preview = client.post(f"/consignees/{consignee}/returns/preview", json={
        "lines": [{"consignment_line_id": line_id, "quantity": 3}]}).json()
    assert [b["code"] for b in preview["blockers"]] == ["CONSIGNMENT_QUANTITY_EXCEEDS_OUT"]
    for bad in ({"lines": []}, {"lines": [{"consignment_line_id": line_id, "quantity": 0}]},
                {"lines": [{"consignment_line_id": line_id, "quantity": 1}], "x": 1}):
        assert client.post(f"/consignees/{consignee}/returns", json=bad).status_code == 422
    assert client.post("/consignees/9999/returns", json={"lines": [{"consignment_line_id": line_id, "quantity": 1}]}).status_code == 404
    assert _stock(client, product) == 8
