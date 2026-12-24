"""«اصلاح بها» (accounting-rules section 2): replaces an existing unit cost from now on."""

import pytest
from fastapi.testclient import TestClient

from api.deps import get_db
from api.main import app
from db.audit import list_audit_log
from db.connection import get_connection, init_db
from db.errors import ConflictError, ErrorCode, NotFoundError, ValidationError
from db.materials import add_material, correct_material_cost, get_material
from db.orders import record_order
from db.products import add_product, correct_product_cost, get_product
from db.purchase_cancel import cancel_purchase
from db.purchases import record_purchase
from db.reports import get_profit_and_loss
from tests.helpers import cat, sale_method
from tests.test_integrity_check import fails, run


def line(kind, item_id, quantity, total):
    return {"kind": kind, "item_id": item_id, "quantity_bought": quantity, "total_paid": total}


def material(conn, kind="STOCK", cost=100, stock=10):
    return add_material(conn, f"{kind} thing", kind, cost, "piece", stock if kind == "STOCK" else None)


def product(conn, cost=500, stock=10):
    product_id = add_product(conn, "Record", cat(conn, "VINYL"), 3000, 2000)
    conn.execute("UPDATE products SET current_stock = ?, unit_cost = ? WHERE id = ?", (stock, cost, product_id))
    conn.commit()
    return product_id


@pytest.mark.parametrize("kind", ["STOCK", "SERVICE"])
def test_a_material_cost_is_replaced_and_nothing_else(test_db, kind):
    material_id = material(test_db, kind)
    before = get_material(test_db, material_id)
    movements = test_db.execute("SELECT COUNT(*) FROM stock_movements").fetchone()[0]
    correct_material_cost(test_db, material_id, 250, expected_unit_cost=100)
    after = get_material(test_db, material_id)
    assert after["unit_cost"] == 250 and after["current_stock"] == before["current_stock"]
    assert test_db.execute("SELECT COUNT(*) FROM stock_movements").fetchone()[0] == movements
    entry = list_audit_log(test_db, entity_type="materials", entity_id=material_id, limit=1)["items"][0]
    assert entry["operation"] == "correct_material_cost" and "100" in str(entry) and "250" in str(entry)


def test_a_product_cost_changes_but_past_profit_does_not(test_db):
    product_id = product(test_db)
    record_order(
        test_db, "INSTAGRAM", [{"product_id": product_id, "quantity": 2, "unit_price": 3000}],
        customer_name="Test Customer", payment_method_id=sale_method(test_db),
    )
    profit = get_profit_and_loss(test_db)
    correct_product_cost(test_db, product_id, 900, expected_unit_cost=500)
    assert get_product(test_db, product_id)["unit_cost"] == 900
    assert get_profit_and_loss(test_db) == profit


def test_a_product_with_a_real_cost_of_zero_can_be_corrected(test_db):
    product_id = product(test_db, cost=0)
    correct_product_cost(test_db, product_id, 70, expected_unit_cost=0)
    assert get_product(test_db, product_id)["unit_cost"] == 70


def test_a_cost_that_moved_meanwhile_is_refused(test_db):
    material_id = material(test_db)
    product_id = product(test_db)
    for call, item_id, read, item_type in (
        (correct_material_cost, material_id, get_material, "MATERIAL"),
        (correct_product_cost, product_id, get_product, "PRODUCT"),
    ):
        current = read(test_db, item_id)["unit_cost"]
        with pytest.raises(ConflictError) as caught:
            call(test_db, item_id, 999, expected_unit_cost=current + 1)
        assert caught.value.code == ErrorCode.COST_CHANGED
        assert caught.value.details["unit_cost"] == current and caught.value.details["item_type"] == item_type
        assert read(test_db, item_id)["unit_cost"] == current
        # The screens translate by code only when the message has no Persian letters, so no name goes into it.
        assert str(caught.value) == "The unit cost is not the one that was shown; nothing was changed"


def test_an_item_without_a_cost_is_not_corrected(test_db):
    material_id = material(test_db, cost=0)
    with pytest.raises(ValidationError):
        correct_material_cost(test_db, material_id, 5, expected_unit_cost=0)
    product_id = product(test_db, cost=None)
    with pytest.raises(ConflictError) as caught:
        correct_product_cost(test_db, product_id, 5, expected_unit_cost=0)
    assert caught.value.details["unit_cost"] is None
    with pytest.raises(NotFoundError):
        correct_material_cost(test_db, 999, 5, expected_unit_cost=5)


@pytest.mark.parametrize("bad", [0, -1, 1.5, True])
def test_the_new_cost_follows_the_set_cost_rule(test_db, bad):
    material_id = material(test_db)
    with pytest.raises(ValidationError):
        correct_material_cost(test_db, material_id, bad, expected_unit_cost=100)


def test_after_a_correction_the_last_purchase_cannot_be_cancelled(test_db):
    material_id = material(test_db, cost=0, stock=0)
    record_purchase(test_db, [line("MATERIAL", material_id, 4, 400)])
    purchase_id = test_db.execute("SELECT MAX(purchase_invoice_id) FROM material_purchases").fetchone()[0]
    correct_material_cost(test_db, material_id, 130, expected_unit_cost=100)
    with pytest.raises(ConflictError) as caught:
        cancel_purchase(test_db, purchase_id, "wrong", with_payments=True)
    assert caught.value.code == ErrorCode.PURCHASE_COST_CHANGED_SINCE
    assert get_material(test_db, material_id)["unit_cost"] == 130


def test_the_integrity_check_still_passes(tmp_path):
    path = str(tmp_path / "cost.db")
    init_db(path)
    conn = get_connection(path)
    material_id = material(conn, cost=0, stock=0)
    record_purchase(conn, [line("MATERIAL", material_id, 4, 400)])
    product_id = product(conn, stock=0, cost=None)
    record_purchase(conn, [line("PRODUCT", product_id, 3, 900)])
    record_order(
        conn, "INSTAGRAM", [{"product_id": product_id, "quantity": 1, "unit_price": 3000}],
        customer_name="Test Customer", payment_method_id=sale_method(conn),
    )
    correct_material_cost(conn, material_id, 130, expected_unit_cost=100)
    correct_product_cost(conn, product_id, 450, expected_unit_cost=300)
    results = run(conn)
    conn.close()
    assert {key: fails(results, key) for key in results if results[key].fails} == {}


@pytest.fixture
def client(tmp_path):
    path = str(tmp_path / "cost_api.db")
    init_db(path)

    def open_db():
        conn = get_connection(path)
        try:
            yield conn
        finally:
            conn.close()

    app.dependency_overrides[get_db] = open_db
    yield TestClient(app)
    app.dependency_overrides.pop(get_db, None)


def test_the_api(client):
    created = client.post("/materials", json={"name": "M", "type": "STOCK", "unit": "piece", "unit_cost": 100, "initial_stock": 5}).json()
    url = f"/materials/{created['id']}/cost-correction"
    done = client.post(url, json={"unit_cost": 120, "expected_unit_cost": 100})
    assert done.status_code == 200 and done.json()["unit_cost"] == 120
    stale = client.post(url, json={"unit_cost": 130, "expected_unit_cost": 100})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "COST_CHANGED"
    assert stale.json()["error"]["details"]["unit_cost"] == 120
    assert client.post(url, json={"unit_cost": 130}).status_code == 422
    assert client.post("/products/999/cost-correction", json={"unit_cost": 1, "expected_unit_cost": 1}).status_code == 404
