"""COMPLETED -> PAID on a single order (db/orders.py update_order_status; accounting-rules section 7): an order marked
completed but not sent goes back to PAID. The status only: no money, stock, date, fee, settlement or cost change; one
audit operation. Fictional data."""

import os
from datetime import date

import pytest
from fastapi.testclient import TestClient

import db.orders
import db.settlements
import db.timeutil
from api.main import app
from db.audit import list_audit_log
from db.connection import get_connection
from db.distributions import record_profit_distribution
from db.errors import ConflictError, ErrorCode, ValidationError
from db.orders import bulk_update_order_status, get_order, record_order, update_order_status
from db.packaging import add_kit_item, create_kit
from db.materials import add_material, get_material
from db.partners import add_partner
from db.payment_methods import add_payment_method
from db.products import get_product
from db.returns import process_return
from db.settlements import get_pending, record_settlement
from tests.helpers import stocked_product
from tests.test_integrity_check import fails, run

TODAY = date(2026, 11, 13)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    for module in (db.orders, db.timeutil, db.settlements):
        monkeypatch.setattr(module, "today_local", lambda conn=None: TODAY)


@pytest.fixture
def shop(test_db):
    box = add_material(test_db, "Box", "STOCK", 2_000, initial_stock=10)
    kit = create_kit(test_db, "Small kit")
    add_kit_item(test_db, kit, box, 1)
    return {
        "product": stocked_product(test_db, stock=50, unit_cost=400_000),
        "kit": kit,
        "box": box,
        "card": add_payment_method(test_db, "Card", "IMMEDIATE"),
        "zarinpal": add_payment_method(test_db, "Zarinpal", "DAYS_AFTER", 1, fee_bps=50, fee_fixed=5_000, fee_cap=160_000),
    }


def _sell(conn, shop, status="COMPLETED", method="zarinpal", **kwargs):
    kwargs.setdefault("order_date", "2026-11-01")
    return record_order(
        conn, "INSTAGRAM", [{"product_id": shop["product"], "quantity": 2, "unit_price": 1_000_000}],
        shipping_charge=300_000, postage_cost=120_000, packaging_kit_id=shop["kit"],
        payment_method_id=shop[method], status=status, **kwargs,
    )


def _row(conn, order_id):
    return dict(conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone())


def _movements(conn):
    return [tuple(r) for r in conn.execute("SELECT * FROM stock_movements ORDER BY id")]


def test_back_to_paid_changes_the_status_and_nothing_else(test_db, shop):
    order_id = _sell(test_db, shop)
    before, movements = _row(test_db, order_id), _movements(test_db)
    stock = (get_product(test_db, shop["product"])["current_stock"], get_material(test_db, shop["box"])["current_stock"])
    pending = get_pending(test_db)
    detail = get_order(test_db, order_id)

    update_order_status(test_db, order_id, "PAID")

    after = _row(test_db, order_id)
    assert after["status"] == "PAID" and before["status"] == "COMPLETED"
    # Every column but the status (and its bookkeeping stamp) is what it was: money, fee, dates, settlement, costs.
    changed = {k for k in before if before[k] != after[k]} - {"updated_at"}
    assert changed == {"status"}
    assert _movements(test_db) == movements
    assert (get_product(test_db, shop["product"])["current_stock"], get_material(test_db, shop["box"])["current_stock"]) == stock
    assert get_pending(test_db) == pending
    new_detail = get_order(test_db, order_id)
    assert new_detail["customer_total"] == detail["customer_total"] and new_detail["profit"] == detail["profit"]
    assert new_detail["items"] == detail["items"]


def test_it_is_one_audit_operation_that_touches_only_the_order(test_db, shop):
    order_id = _sell(test_db, shop)
    update_order_status(test_db, order_id, "PAID")
    rows = list_audit_log(test_db, operation="update_order_status", limit=200)["items"]
    assert len({r["op_id"] for r in rows}) == 1
    assert {(r["entity_type"], r["entity_id"], r["action"]) for r in rows} == {("orders", str(order_id), "UPDATE")}


def test_the_paid_day_and_the_pending_settlement_survive_a_round_trip(test_db, shop):
    order_id = _sell(test_db, shop, status="PAID", paid_date="2026-11-03")
    paid = _row(test_db, order_id)
    update_order_status(test_db, order_id, "COMPLETED")
    update_order_status(test_db, order_id, "PAID")
    update_order_status(test_db, order_id, "COMPLETED")
    update_order_status(test_db, order_id, "PAID")
    again = _row(test_db, order_id)
    assert {k for k in paid if paid[k] != again[k]} <= {"updated_at"}
    assert again["paid_date"] == "2026-11-03"


def test_a_paid_date_is_refused_like_paid_to_completed(test_db, shop):
    order_id = _sell(test_db, shop)
    with pytest.raises(ValidationError) as exc_info:
        update_order_status(test_db, order_id, "PAID", paid_date="2026-11-05")
    assert exc_info.value.code == ErrorCode.PAID_DATE_NOT_ALLOWED
    assert _row(test_db, order_id)["status"] == "COMPLETED"


def test_it_is_allowed_on_a_settled_order(test_db, shop):
    order_id = _sell(test_db, shop, method="card")
    record_settlement(test_db, shop["card"], "2026-11-02", 2_000_000, order_ids=[order_id])
    settled = _row(test_db, order_id)
    assert settled["settlement_id"] is not None
    update_order_status(test_db, order_id, "PAID")
    after = _row(test_db, order_id)
    assert after["status"] == "PAID" and after["settlement_id"] == settled["settlement_id"]


def test_it_is_allowed_on_a_closed_day(test_db, shop):
    order_id = _sell(test_db, shop, order_date="2026-10-05")
    add_partner(test_db, "Solo", 100.0)
    record_profit_distribution(test_db, "2026-10-01", "2026-10-15", 0, allow_exceeding=True)
    update_order_status(test_db, order_id, "PAID")
    assert _row(test_db, order_id)["status"] == "PAID"


@pytest.mark.parametrize("target", ["DRAFT", "PENDING"])
def test_the_other_ways_back_stay_refused(test_db, shop, target):
    order_id = _sell(test_db, shop)
    with pytest.raises(ConflictError, match="Cannot transition"):
        update_order_status(test_db, order_id, target)
    assert _row(test_db, order_id)["status"] == "COMPLETED"


def test_a_bulk_change_still_only_moves_paid_orders(test_db, shop):
    order_id = _sell(test_db, shop)
    with pytest.raises(ConflictError) as exc_info:
        bulk_update_order_status(test_db, [order_id], "COMPLETED")
    assert exc_info.value.code == ErrorCode.ORDER_BULK_NOT_ELIGIBLE


def test_the_purpose_after_going_back_the_order_can_be_cancelled(test_db, shop):
    order_id = _sell(test_db, shop)
    update_order_status(test_db, order_id, "PAID")
    process_return(test_db, order_id, "CANCELLED", "marked completed but not sent")
    assert _row(test_db, order_id)["status"] == "CANCELLED"
    assert get_product(test_db, shop["product"])["current_stock"] == 50
    assert get_material(test_db, shop["box"])["current_stock"] == 10
    assert fails(run(test_db), "l") == []


def test_the_integrity_check_is_unmoved(test_db, shop):
    order_id = _sell(test_db, shop)
    def failures():
        results = run(test_db)
        return {key: fails(results, key) for key in results}

    before = failures()
    update_order_status(test_db, order_id, "PAID")
    assert failures() == before


def test_the_api_moves_a_completed_order_back_and_refuses_other_moves():
    with TestClient(app) as client:
        category = client.get("/categories", params={"kind": "PRODUCT"}).json()[0]["id"]
        product = client.post("/products", json={"name": "Fictional LP", "category_id": category,
                                                 "retail_price": 30_000, "wholesale_price": 20_000}).json()["id"]
        client.post("/adjustments", json={"item_type": "PRODUCT", "item_id": product, "quantity_change": 10,
                                          "reason": "ADJUSTMENT", "unit_cost": 9_000})
        conn = get_connection(os.environ["REBEL_DB"])
        try:
            method = add_payment_method(conn, "Card", "IMMEDIATE")
        finally:
            conn.close()
        created = client.post("/orders", json={
            "channel": "IN_PERSON", "items": [{"product_id": product, "quantity": 1, "unit_price": 30_000}],
            "order_date": "2026-10-10", "packaging_kit_id": None, "payment_method_id": method, "status": "COMPLETED",
        })
        assert created.status_code == 201, created.text
        order_id = created.json()["order"]["id"]
        back = client.post(f"/orders/{order_id}/status", json={"status": "PAID"})
        assert back.status_code == 200 and back.json()["order"]["status"] == "PAID"
        assert back.json()["order"]["paid_date"] == created.json()["order"]["paid_date"]
        refused = client.post(f"/orders/{order_id}/status", json={"status": "PENDING"})
        assert refused.status_code == 409
        withdate = client.post(f"/orders/{order_id}/status", json={"status": "COMPLETED"})
        assert withdate.status_code == 200
        bad = client.post(f"/orders/{order_id}/status", json={"status": "PAID", "paid_date": "2026-10-11"})
        assert bad.status_code == 422 and bad.json()["error"]["code"] == "PAID_DATE_NOT_ALLOWED"
