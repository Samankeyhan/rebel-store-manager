"""Editing and undoing a waste entry (accounting-rules sections 8 and 11)."""

from datetime import date

import pytest
from fastapi.testclient import TestClient

from api.deps import get_db
from api.main import app
from db.adjustments import (
    get_stock_movement,
    record_service_waste,
    record_stock_adjustment,
    undo_waste,
    update_waste,
)
from db.audit import list_audit_log
from db.closings import close_period
from db.connection import get_connection, init_db
from db.errors import ConflictError, ErrorCode, InsufficientStockError, NotFoundError, ValidationError
from db.materials import add_material, correct_material_cost, get_material
from db.partners import add_partner
from db.products import add_product, get_product
from db.reports import get_waste_report
from db.stocktake import apply_stocktake
from db.timeutil import local_day
from tests.helpers import cat
from tests.test_integrity_check import fails, run

TODAY = date(2026, 10, 23)


@pytest.fixture(autouse=True)
def _today(monkeypatch):
    for target in ("db.timeutil.today_local", "db.stocktake.today_local"):
        monkeypatch.setattr(target, lambda conn=None: TODAY)


def material(conn, stock=10.0, cost=100, name="Ink"):
    return add_material(conn, name, "STOCK", cost, "gram", stock)


def product(conn, stock=10, cost=500):
    product_id = add_product(conn, "Record", cat(conn, "VINYL"), 3000, 2000)
    conn.execute("UPDATE products SET current_stock = 0, unit_cost = ? WHERE id = ?", (cost, product_id))
    conn.commit()
    record_stock_adjustment(conn, "PRODUCT", product_id, stock, "ADJUSTMENT")
    return product_id


def waste(conn, item_type, item_id, quantity, day="2026-10-10", notes="torn"):
    return record_stock_adjustment(conn, item_type, item_id, -quantity, "WASTE", notes=notes, movement_date=day)


def state(conn, item_type, item_id):
    row = (get_material if item_type == "MATERIAL" else get_product)(conn, item_id)
    return row["current_stock"], row["unit_cost"]


def movements(conn):
    return conn.execute("SELECT COUNT(*) FROM stock_movements").fetchone()[0]


@pytest.mark.parametrize("item_type, quantity", [("MATERIAL", 0.1), ("MATERIAL", 3.7), ("PRODUCT", 4)])
def test_undo_returns_stock_and_cost_exactly(test_db, item_type, quantity):
    item_id = material(test_db, stock=10.0) if item_type == "MATERIAL" else product(test_db)
    before = state(test_db, item_type, item_id)
    count = movements(test_db)
    movement_id = waste(test_db, item_type, item_id, quantity)
    undo_waste(test_db, movement_id)
    assert state(test_db, item_type, item_id) == before
    assert movements(test_db) == count
    assert get_waste_report(test_db) == []
    entry = list_audit_log(test_db, entity_type="stock_movements", entity_id=movement_id, limit=1)["items"][0]
    assert (entry["action"], entry["operation"]) == ("DELETE", "undo_waste")


def test_undo_after_the_cost_changed_averages_it(test_db):
    ink = material(test_db, stock=10.0, cost=100)
    movement_id = waste(test_db, "MATERIAL", ink, 5)
    correct_material_cost(test_db, ink, 200, expected_unit_cost=100)
    undo_waste(test_db, movement_id)
    assert state(test_db, "MATERIAL", ink) == (10.0, 150)  # 5 at 200 and the 5 returned at 100


def test_a_waste_from_before_the_cost_was_entered_comes_back_at_todays_cost(test_db):
    ink = material(test_db, stock=10.0, cost=0)
    movement_id = waste(test_db, "MATERIAL", ink, 4)
    test_db.execute("UPDATE materials SET unit_cost = 300 WHERE id = ?", (ink,))
    test_db.commit()
    undo_waste(test_db, movement_id)
    assert state(test_db, "MATERIAL", ink) == (10.0, 300)


def test_a_service_waste_can_be_changed_and_undone(test_db):
    printing = add_material(test_db, "Printing", "SERVICE", 1000)
    movement_id = record_service_waste(test_db, printing, 3, movement_date="2026-10-10")
    update_waste(test_db, movement_id, quantity=2.5, unit_cost=1200, notes="again")
    row = get_stock_movement(test_db, movement_id)
    assert (row["quantity_change"], row["unit_cost_at_time"], row["notes"]) == (-2.5, 1200, "again")
    assert get_material(test_db, printing)["unit_cost"] == 1000
    undo_waste(test_db, movement_id)
    assert get_stock_movement(test_db, movement_id) is None
    assert get_material(test_db, printing)["current_stock"] is None


def test_editing_the_quantity_moves_the_difference(test_db):
    ink = material(test_db, stock=10.0)
    movement_id = waste(test_db, "MATERIAL", ink, 4)
    update_waste(test_db, movement_id, quantity=6.5)
    assert state(test_db, "MATERIAL", ink) == (3.5, 100)
    update_waste(test_db, movement_id, quantity=1)
    assert state(test_db, "MATERIAL", ink) == (9.0, 100)
    assert get_stock_movement(test_db, movement_id)["quantity_change"] == -1
    assert list_audit_log(test_db, entity_type="stock_movements", entity_id=movement_id, limit=1)["items"][0]["operation"] == "update_waste"


def test_a_new_day_keeps_the_time_of_day_and_the_same_day_changes_nothing(test_db):
    ink = material(test_db)
    movement_id = waste(test_db, "MATERIAL", ink, 1, day="2026-10-10")
    before = get_stock_movement(test_db, movement_id)["movement_date"]
    update_waste(test_db, movement_id, movement_date="2026-10-10")
    assert get_stock_movement(test_db, movement_id)["movement_date"] == before
    update_waste(test_db, movement_id, movement_date="2026-10-03")
    after = get_stock_movement(test_db, movement_id)["movement_date"]
    assert local_day(after, test_db) == date(2026, 10, 3) and after[11:] == before[11:]


def test_not_enough_stock_is_refused_also_for_a_day_in_the_history(test_db):
    ink = material(test_db, stock=5.0)
    movement_id = waste(test_db, "MATERIAL", ink, 1)
    with pytest.raises(InsufficientStockError):
        update_waste(test_db, movement_id, quantity=6)
    # 4 left, all of them used up, then 10 bought: enough today, but not right after the waste
    record_stock_adjustment(test_db, "MATERIAL", ink, -4, "ADJUSTMENT")
    record_stock_adjustment(test_db, "MATERIAL", ink, 10, "ADJUSTMENT")
    with pytest.raises(InsufficientStockError) as caught:
        update_waste(test_db, movement_id, quantity=2)
    assert caught.value.details["available"] == 0
    assert state(test_db, "MATERIAL", ink) == (10.0, 100)
    update_waste(test_db, movement_id, quantity=0.5)
    assert state(test_db, "MATERIAL", ink) == (10.5, 100)


def test_future_dates_are_refused_on_edit_and_on_a_new_entry(test_db):
    ink = material(test_db)
    movement_id = waste(test_db, "MATERIAL", ink, 1)
    for call in (
        lambda: update_waste(test_db, movement_id, movement_date="2026-10-24"),
        lambda: waste(test_db, "MATERIAL", ink, 1, day="2026-10-24"),
    ):
        with pytest.raises(ValidationError) as caught:
            call()
        assert caught.value.code == ErrorCode.DATE_IN_FUTURE
    waste(test_db, "MATERIAL", ink, 1, day="2026-10-23")


def test_a_closed_day_keeps_everything_but_the_note(test_db):
    ink = material(test_db, stock=10.0)
    closed = waste(test_db, "MATERIAL", ink, 1, day="2026-08-10")
    open_day = waste(test_db, "MATERIAL", ink, 1, day="2026-10-10")
    add_partner(test_db, "Solo", 100.0)
    close_period(test_db, "2026-08-31")
    before = state(test_db, "MATERIAL", ink)
    for call in (
        lambda: undo_waste(test_db, closed),
        lambda: update_waste(test_db, closed, quantity=2),
        lambda: update_waste(test_db, closed, movement_date="2026-10-01"),
        lambda: update_waste(test_db, open_day, movement_date="2026-08-20"),
    ):
        with pytest.raises(ConflictError) as caught:
            call()
        assert caught.value.code == ErrorCode.PERIOD_CLOSED
    assert state(test_db, "MATERIAL", ink) == before
    update_waste(test_db, closed, notes="explained", quantity=1, movement_date="2026-08-10")
    assert get_stock_movement(test_db, closed)["notes"] == "explained"


def test_a_stocktake_afterwards_keeps_everything_but_the_note(test_db):
    ink = material(test_db, stock=10.0)
    movement_id = waste(test_db, "MATERIAL", ink, 1)
    apply_stocktake(test_db, [{"item_type": "MATERIAL", "item_id": ink, "counted": 7, "system_quantity": 9}], "2026-10-12")
    for call in (
        lambda: undo_waste(test_db, movement_id),
        lambda: update_waste(test_db, movement_id, quantity=2),
        lambda: update_waste(test_db, movement_id, movement_date="2026-10-01"),
    ):
        with pytest.raises(ConflictError) as caught:
            call()
        assert caught.value.code == ErrorCode.STOCKTAKE_AFTER_WASTE
        assert caught.value.details["stocktake_date"] == "2026-10-12"
    update_waste(test_db, movement_id, notes="seen")
    assert state(test_db, "MATERIAL", ink) == (7.0, 100)


def test_only_waste_entries_and_known_fields(test_db):
    ink = material(test_db)
    adjustment = record_stock_adjustment(test_db, "MATERIAL", ink, -1, "ADJUSTMENT")
    movement_id = waste(test_db, "MATERIAL", ink, 1)
    with pytest.raises(ValidationError):
        undo_waste(test_db, adjustment)
    with pytest.raises(NotFoundError):
        undo_waste(test_db, 999)
    for fields in ({"item_id": 2}, {"quantity": 0}, {"quantity": -1}, {"quantity": None}, {"unit_cost": 5}):
        with pytest.raises(ValidationError):
            update_waste(test_db, movement_id, **fields)
    record = waste(test_db, "PRODUCT", product(test_db), 1)
    with pytest.raises(ValidationError) as caught:
        update_waste(test_db, record, quantity=1.5)
    assert caught.value.code == ErrorCode.QUANTITY_NOT_WHOLE


def test_the_integrity_check_passes_after_edits_and_undos(tmp_path):
    path = str(tmp_path / "waste.db")
    init_db(path)
    conn = get_connection(path)
    ink = material(conn, stock=10.0)
    record = product(conn)
    printing = add_material(conn, "Printing", "SERVICE", 1000)
    first = waste(conn, "MATERIAL", ink, 2.5)
    second = waste(conn, "PRODUCT", record, 3)
    third = record_service_waste(conn, printing, 2)
    update_waste(conn, first, quantity=4)
    update_waste(conn, second, quantity=1, movement_date="2026-10-02")
    update_waste(conn, third, quantity=1)
    undo_waste(conn, first)
    undo_waste(conn, third)
    results = run(conn)
    conn.close()
    assert {key: fails(results, key) for key in results if results[key].fails} == {}


@pytest.fixture
def client(tmp_path):
    path = str(tmp_path / "waste_api.db")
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
    ink = client.post("/materials", json={"name": "M", "type": "STOCK", "unit": "piece", "unit_cost": 100, "initial_stock": 5}).json()["id"]
    body = {"item_type": "MATERIAL", "item_id": ink, "quantity_change": -2, "reason": "WASTE"}
    movement_id = client.post("/adjustments", json=body).json()["id"]
    assert client.post("/adjustments", json={**body, "movement_date": "2999-01-01"}).json()["error"]["code"] == "DATE_IN_FUTURE"
    url = f"/adjustments/{movement_id}"
    edited = client.patch(url, json={"quantity": 1, "notes": "n"})
    assert edited.status_code == 200 and (edited.json()["quantity_change"], edited.json()["notes"]) == (-1, "n")
    assert client.patch(url, json={"quantity": 99}).status_code == 409
    assert client.patch(url, json={"quantity": None}).status_code == 422
    assert client.patch(url, json={"reason": "x"}).status_code == 422
    assert client.delete(url).status_code == 204
    assert client.delete(url).status_code == 404
    assert client.get("/adjustments").json() == []
