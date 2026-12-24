"""A date that does not exist is a 422 on every endpoint that takes one, never a 500 (item: impossible dates).
The endpoints are read from the app's own schema, so a new date filter is covered without touching this file."""

import re

import pytest
from fastapi.testclient import TestClient

from api.deps import get_db
from api.main import app
from db.connection import get_connection, init_db
from db.errors import ValidationError
from db.timeutil import to_utc_range

DATE_PARAM = re.compile(r"(^|_)(date|day|as_of)($|_)|^(from|to|since|until)$")
# Not a real day; no 30 February; the Jalali year typed where a Gregorian day is expected; too early; too late.
BAD = ["2026-13-01", "2026-02-30", "1405/13/01", "1405-01-01", "0001-01-01", "9999-12-31"]


@pytest.fixture
def client(tmp_path):
    path = str(tmp_path / "dates.db")
    init_db(path)

    def open_db():
        conn = get_connection(path)
        try:
            yield conn
        finally:
            conn.close()

    app.dependency_overrides[get_db] = open_db
    yield TestClient(app, raise_server_exceptions=False)
    app.dependency_overrides.pop(get_db, None)


def date_parameters(app):
    """Every (path, query parameter name, required sibling parameters) of a GET that takes a date."""
    found = []
    for path, methods in app.openapi()["paths"].items():
        parameters = methods.get("get", {}).get("parameters", [])
        for p in parameters:
            if p["in"] == "query" and DATE_PARAM.search(p["name"]):
                others = [q["name"] for q in parameters if q["in"] == "query" and q.get("required") and q is not p]
                found.append((path, p["name"], others))
    return found


def test_there_are_date_parameters_to_check(client):
    paths = {path for path, _, _ in date_parameters(client.app)}
    assert len(paths) >= 20
    assert any("consignment/summary" in p for p in paths) and any("audit-log" in p for p in paths)


@pytest.mark.parametrize("value", BAD)
def test_every_date_filter_refuses_an_impossible_date(client, value):
    wrong = []
    for path, name, others in date_parameters(client.app):
        url = re.sub(r"\{[^}]+\}", "1", path)
        params = {other: "1" for other in others} | {name: value}
        response = client.get(url, params=params)
        # RequestValidationError: refused by the shared date type itself, not by a later guard.
        if response.status_code != 422 or response.json()["error"]["type"] != "RequestValidationError":
            wrong.append(f"{path} {name}={value} -> {response.status_code}")
    assert wrong == []


@pytest.mark.parametrize("value", BAD)
def test_a_date_in_a_request_body_is_refused_the_same_way(client, value):
    response = client.post("/expenses", json={"expense_category_id": 1, "amount": 1000, "expense_date": value})
    assert response.status_code == 422, response.text
    assert response.json()["error"]["field"] == "expense_date"


@pytest.mark.parametrize("value", ["1900-01-01", "2999-12-31"])
def test_the_edges_of_the_accepted_years_never_crash(client, value):
    crashed = []
    for path, name, others in date_parameters(client.app):
        url = re.sub(r"\{[^}]+\}", "1", path)
        status = client.get(url, params={other: "1" for other in others} | {name: value}).status_code
        if status >= 500:
            crashed.append(f"{path} {name}={value} -> {status}")
    assert crashed == []


def test_a_real_leap_day_is_still_accepted(client):
    response = client.get("/reports/profit-and-loss", params={"start_date": "2028-02-29", "end_date": "2028-02-29"})
    assert response.status_code == 200, response.text


@pytest.mark.parametrize("start, end, field", [("2026-02-30", None, "start_date"), (None, "9999-12-31", "end_date")])
def test_the_range_helper_refuses_it_too(start, end, field):
    with pytest.raises(ValidationError) as caught:
        to_utc_range(start, end)
    assert caught.value.field == field
