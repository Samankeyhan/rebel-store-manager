"""Every route of the app, found by walking the app itself, so a new route is covered the day it is added:
nothing answers without a session but the login and the health check; «بازدیدکننده» can write nothing and reads everything
but the users; what that role reads changes nothing."""

import re

import pytest
from fastapi.routing import APIRoute
from starlette.routing import Mount

from api.auth import OPEN, OWN_ACCOUNT, TOKEN_ONLY
from api.main import app
from api.serve import create_app
from db.connection import get_connection
from tests.login_helpers import browser, error, log_in, make_people

pytestmark = pytest.mark.real_login

READS = {"GET", "HEAD"}


def _walk(routes, prefix=""):
    """(method, path) of everything the app can answer, whatever way it was added (routers, mounts, plain routes)."""
    for route in routes:
        nested = getattr(route, "routes", None) or getattr(getattr(route, "original_router", None), "routes", None)
        if isinstance(route, Mount) or (nested and not isinstance(route, APIRoute)):
            yield from _walk(nested or [], prefix + getattr(route, "path", ""))
            continue
        for method in sorted(getattr(route, "methods", None) or ()):
            yield method, prefix + route.path


ROUTES = sorted(set(_walk(app.routes)))


def _url(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "1", path)


def _in_openapi() -> set[tuple[str, str]]:
    return {(method.upper(), path) for path, item in app.openapi()["paths"].items() for method in item}


def test_the_walk_sees_every_route():
    assert _in_openapi() <= set(ROUTES)
    assert len([r for r in ROUTES if r[0] not in READS]) > 90 and len(ROUTES) > 170
    assert {("GET", "/openapi.json"), ("GET", "/docs"), ("GET", "/users"), ("POST", "/orders")} <= set(ROUTES)


def test_only_the_login_and_the_health_check_answer_without_a_session():
    make_people(("amir", "MANAGER"))
    client = browser(app)
    reached = set()
    for method, path in ROUTES:
        response = client.request(method, _url(path))
        if response.status_code != 401:
            reached.add((method, path))
        elif method != "HEAD":
            assert response.json()["error"]["code"] == "AUTH_REQUIRED", (method, path)
    assert reached == OPEN == {("GET", "/health"), ("POST", "/auth/login")}


def test_an_address_that_does_not_exist_is_closed_too():
    make_people(("amir", "MANAGER"))
    client = browser(app)
    for method in ("GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD", "TRACE"):
        for path in ("/nothing", "/users/", "//orders", "/health/", "/auth/login/x", "/HEALTH"):
            assert client.request(method, path, follow_redirects=False).status_code == 401, (method, path)


def test_the_same_holds_under_api_on_the_one_process_server(tmp_path):
    make_people(("amir", "MANAGER"))
    client = browser(create_app(tmp_path / "missing"))
    assert client.get("/api/health").status_code == 200
    for method, path in ROUTES:
        if (method, path) not in OPEN:
            assert client.request(method, "/api" + _url(path)).status_code == 401, (method, path)


def test_the_viewer_can_write_nothing():
    make_people(("amir", "MANAGER"), ("sara", "VIEWER"))
    client = log_in(browser(app), "sara")
    allowed = {r for r in OWN_ACCOUNT | OPEN if r[0] not in READS}
    assert allowed == {("POST", "/auth/login"), ("POST", "/auth/logout"), ("POST", "/auth/password"), ("PATCH", "/auth/me")}
    assert TOKEN_ONLY == {("POST", "/hooks/sazito")}  # no login helps there (tests/test_sazito_api.py)
    writes = [r for r in ROUTES if r[0] not in READS and r not in allowed | TOKEN_ONLY]
    assert len(writes) > 90
    for method, path in writes:
        refusal = error(client.request(method, _url(path), json={}), 403)
        assert (refusal["code"], refusal["details"]) == ("ROLE_NOT_ALLOWED", {"role": "VIEWER"}), (method, path)


def _dump(path: str) -> dict:
    conn = get_connection(path)
    try:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        return {t: [tuple(r) for r in conn.execute(f'SELECT * FROM "{t}"')] for t in tables if t not in ("sessions", "users")}
    finally:
        conn.close()


def test_the_viewer_reads_every_route_but_the_users_and_that_changes_nothing():
    path = make_people(("amir", "MANAGER"), ("sara", "VIEWER"))
    client = log_in(browser(app, raise_server_exceptions=False), "sara")
    before = _dump(path)
    for method, route in ROUTES:
        if method not in READS:
            continue
        response = client.request(method, _url(route), params={"start_date": "2026-01-01", "end_date": "2026-12-01"})
        if route.startswith("/users"):
            assert response.status_code == 403, route
        else:
            assert response.status_code not in (401, 403) and response.status_code < 500, (route, response.text[:200])
    assert _dump(path) == before


def test_a_role_the_code_does_not_know_may_do_nothing():
    path = make_people(("amir", "MANAGER"), ("sara", "VIEWER"))
    conn = get_connection(path)
    conn.execute("UPDATE users SET role = 'SOMETHING' WHERE username = 'sara'")
    conn.close()
    client = browser(app)
    response = client.post("/auth/login", json={"username": "sara", "password": "copper-lamp-47"})
    client.headers["x-csrf-token"] = response.json()["csrf_token"]
    assert response.json()["permissions"] == []
    for method, route in ROUTES:
        if (method, route) not in OWN_ACCOUNT | OPEN | TOKEN_ONLY:
            assert client.request(method, _url(route)).status_code == 403, (method, route)


def test_the_connection_of_a_get_cannot_write():
    """A route that writes on a GET (none does) would fail rather than pass the role check."""
    import sqlite3

    from starlette.requests import Request

    from api.deps import get_db

    make_people(("amir", "MANAGER"))
    for method, may_write in (("GET", False), ("HEAD", False), ("POST", True)):
        connection = get_db(Request({"type": "http", "method": method, "headers": []}))
        conn = next(connection)
        try:
            if may_write:
                conn.execute("UPDATE suppliers SET name = name")
            else:
                with pytest.raises(sqlite3.OperationalError):
                    conn.execute("UPDATE suppliers SET name = name")
        finally:
            connection.close()
