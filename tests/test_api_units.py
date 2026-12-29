"""Units over HTTP (accounting-rules section 28): what the screens send for a material counted in ml, what every answer says of a cost
(`cost_per`), and that a tab left open over the update cannot write. Fictional data only."""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.auth import SCREENS_HEADER, SCREENS_OUTDATED_MESSAGE, SCREENS_VERSION
from api.deps import get_db
from api.main import app
from db.connection import get_connection, init_db
from tests.login_helpers import PASSWORD, browser, error, log_in, make_people

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def client(tmp_path):
    path = str(tmp_path / "units.db")
    init_db(path)

    def override():
        conn = get_connection(path)
        try:
            yield conn
        finally:
            conn.close()

    app.dependency_overrides[get_db] = override
    yield TestClient(app)
    app.dependency_overrides.clear()


def ink(client, **more) -> dict:
    body = {"name": "Ink", "type": "STOCK", "unit": "میلی‌لیتر", "unit_cost": 123_453_698, "initial_stock": 68.5, "cost_per": 1000, **more}
    response = client.post("/materials", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_a_purchase_of_100_ml_for_1234000_toman(client):
    """What the purchase form sends: 100, and the total in Rial. 12,340 Toman a ml, kept as 123,400,000 Rial per 1000."""
    material = ink(client, initial_stock=None, unit_cost=0)
    response = client.post("/purchases", json={
        "lines": [{"kind": "MATERIAL", "item_id": material["id"], "quantity_bought": 100, "total_paid": 12_340_000}]})
    assert response.status_code == 201, response.text
    line = response.json()["lines"][0]
    assert (line["quantity_bought"], line["total_paid"], line["unit_cost"], line["cost_per"]) == (100, 12_340_000, 123_400_000, 1000)
    after = client.get(f"/materials/{material['id']}").json()
    assert (after["current_stock"], after["unit_cost"], after["cost_per"]) == (100, 123_400_000, 1000)


def test_a_purchase_joins_the_average_of_the_stock(client):
    material = ink(client)
    client.post("/purchases", json={"lines": [{"kind": "MATERIAL", "item_id": material["id"], "quantity_bought": 100, "total_paid": 12_340_000}]})
    after = client.get(f"/materials/{material['id']}").json()
    # (68.5 × 123,453.698 + 12,340,000) ÷ 168.5 = 123,421.8297… Rial a ml
    assert (after["current_stock"], after["unit_cost"]) == (168.5, 123_421_830)


def test_a_material_says_what_its_cost_is_the_price_of(client):
    material = ink(client)
    assert material["cost_per"] == 1000
    assert client.post("/materials", json={"name": "Box", "type": "STOCK", "unit_cost": 5}).json()["cost_per"] == 1
    for bad in (0, 10, "x"):
        assert client.post("/materials", json={"name": "Bad", "type": "STOCK", "unit_cost": 5, "cost_per": bad}).status_code == 422
    service = client.post("/materials", json={"name": "Printing", "type": "SERVICE", "unit_cost": 5, "cost_per": 1000})
    assert service.status_code == 422 and service.json()["error"]["field"] == "cost_per"


def test_the_screens_send_the_version_the_server_asks_for():
    session = (ROOT / "frontend" / "lib" / "session.ts").read_text(encoding="utf-8")
    assert re.search(r'SCREENS_VERSION = "([^"]+)"', session).group(1) == SCREENS_VERSION
    assert re.search(r'SCREENS_HEADER = "([^"]+)"', session).group(1).lower() == SCREENS_HEADER


@pytest.mark.real_login
def test_a_tab_from_before_the_update_reads_but_cannot_write(tmp_path, monkeypatch):
    make_people(("saman", "MANAGER"))
    tab = log_in(browser(app), "saman")
    body = {"name": "Box", "type": "STOCK", "unit_cost": 5}
    for old in (None, "1", "3"):
        del tab.headers[SCREENS_HEADER]
        if old is not None:
            tab.headers[SCREENS_HEADER] = old
        assert tab.get("/materials").status_code == 200
        refused = error(tab.post("/materials", json=body), 409)
        assert refused["code"] == "SCREENS_OUTDATED" and refused["message"] == SCREENS_OUTDATED_MESSAGE
        tab.headers[SCREENS_HEADER] = SCREENS_VERSION
    assert tab.get("/materials").json() == []
    assert tab.post("/materials", json=body).status_code == 201


@pytest.mark.real_login
def test_an_old_tab_can_still_log_in_and_out():
    make_people(("saman", "MANAGER"))
    tab = browser(app)
    del tab.headers[SCREENS_HEADER]
    log_in(tab, "saman", PASSWORD)
    assert tab.post("/auth/logout").status_code < 300
