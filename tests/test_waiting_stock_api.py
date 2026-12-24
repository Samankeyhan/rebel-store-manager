"""The API side of section 25's «stock wanted by waiting orders»: the refusal's shape, the header that takes the stock,
and the three places a sale can be saved as waiting instead."""

from fastapi.testclient import TestClient

from api.main import app
from db.connection import get_connection, init_db
from tests.awaiting_helpers import build_shop

TAKE = {"X-Take-Waiting-Stock": "1"}


def test_refused_then_taken_or_waiting(tmp_path, monkeypatch):
    path = str(tmp_path / "waiting.db")
    monkeypatch.setenv("REBEL_DB", path)
    init_db(path)
    conn = get_connection(path)
    shop = build_shop(conn)
    conn.close()
    body = {"channel": "WEBSITE", "items": [{"product_id": shop["album"], "quantity": 1, "unit_price": 9_500_000}],
            "status": "PAID", "packaging_kit_id": shop["kit"], "payment_method_id": shop["cash"]}
    with TestClient(app) as client:
        older = client.post("/orders", json={**body, "items": [{**body["items"][0], "quantity": 3}],
                                             "awaiting_materials": True})
        assert older.status_code == 201, older.text

        refused = client.post("/orders", json=body)
        assert refused.status_code == 409, refused.text
        error = refused.json()["error"]
        assert error["code"] == "STOCK_WANTED_BY_WAITING"
        [order] = error["details"]["orders"]
        assert order["invoice_number"] == older.json()["order"]["invoice_number"]
        assert order["items"][0]["item_name"] == "CD case"

        waiting = client.post("/orders", json={**body, "awaiting_materials": True})
        assert waiting.status_code == 201 and waiting.json()["order"]["awaiting_materials"] == 1

        draft = client.post("/orders", json={**body, "status": "DRAFT"}).json()["order"]["id"]
        assert client.post(f"/orders/{draft}/status", json={"status": "PAID"}).status_code == 409
        made = client.post(f"/orders/{draft}/status", json={"status": "PAID", "awaiting_materials": True})
        assert made.status_code == 200 and made.json()["order"]["awaiting_materials"] == 1

        taken = client.post("/orders", json=body, headers=TAKE)
        assert taken.status_code == 201 and taken.json()["order"]["stock_committed"] == 1

        # the header is per request: the next write is asked again
        adjust = {"item_type": "MATERIAL", "item_id": shop["disc"], "quantity_change": -39, "reason": "WASTE"}
        asked = client.post("/adjustments", json=adjust)
        assert asked.status_code == 409 and asked.json()["error"]["code"] == "STOCK_WANTED_BY_WAITING"
        assert client.post("/adjustments", json=adjust, headers=TAKE).status_code == 201


def test_an_edit_can_be_saved_as_waiting(tmp_path, monkeypatch):
    path = str(tmp_path / "waiting.db")
    monkeypatch.setenv("REBEL_DB", path)
    init_db(path)
    conn = get_connection(path)
    shop = build_shop(conn, case_stock=2)
    conn.close()
    line = {"product_id": shop["album"], "quantity": 1, "unit_price": 9_500_000}
    body = {"channel": "WEBSITE", "items": [line], "status": "PAID", "packaging_kit_id": shop["kit"],
            "payment_method_id": shop["cash"]}
    with TestClient(app) as client:
        sold = client.post("/orders", json=body).json()["order"]["id"]
        client.post("/orders", json={**body, "items": [{**line, "quantity": 3}], "awaiting_materials": True})
        more = {"items": [{**line, "quantity": 2, "discount_amount": 0}]}
        preview = client.post(f"/orders/{sold}/edit-preview", json={**more, "awaiting_materials": True})
        assert preview.status_code == 200, preview.text
        assert client.patch(f"/orders/{sold}", json=more).status_code == 409
        saved = client.patch(f"/orders/{sold}", json={**more, "awaiting_materials": True})
        assert saved.status_code == 200, saved.text
        assert saved.json()["order"]["awaiting_materials"] == 1
