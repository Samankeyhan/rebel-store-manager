"""The real login for tests marked `real_login`: a browser-like client that keeps the cookie, sends `Origin` as a browser does
and repeats the CSRF token on every write."""

import os

from fastapi.testclient import TestClient

from api.auth import SCREENS_HEADER, SCREENS_VERSION
from db import users
from db.connection import get_connection, init_db

PASSWORD = "copper-lamp-47"
ORIGIN = "http://testserver"


def make_people(*people: tuple[str, str]) -> str:
    """A fresh database at $REBEL_DB (conftest: a temp file) with these (username, role); each has PASSWORD."""
    path = os.environ["REBEL_DB"]
    init_db(path)
    conn = get_connection(path)
    try:
        for username, role in people:
            users.add_user_with_password(conn, username, f"کاربر {username}", role, PASSWORD)
    finally:
        conn.close()
    return path


def browser(app, base_url: str = ORIGIN, prefix: str = "", **kwargs) -> TestClient:
    client = TestClient(app, base_url=base_url, **kwargs)
    client.headers["origin"] = base_url
    client.headers[SCREENS_HEADER] = SCREENS_VERSION
    client.prefix = prefix
    return client


def log_in(client: TestClient, username: str, password: str = PASSWORD) -> TestClient:
    response = client.post(f"{client.prefix}/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    client.headers["x-csrf-token"] = response.json()["csrf_token"]
    return client


def error(response, status: int) -> dict:
    assert response.status_code == status, f"{response.status_code}: {response.text[:300]}"
    return response.json()["error"]
