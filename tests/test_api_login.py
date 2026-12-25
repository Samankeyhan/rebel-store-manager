"""Login over HTTP: the cookie, CSRF, the lockout, both expiries, forced change of password, users, the audit actor, and the
app behind nginx."""

import json
import logging

import pytest
from fastapi.testclient import TestClient

from api import access
from api.main import app
from api.serve import create_app
from db import sessions
from db.connection import get_connection
from db.timeutil import now_utc, shift_moment
from tests.login_helpers import PASSWORD, browser, error, log_in, make_people

pytestmark = pytest.mark.real_login


@pytest.fixture
def path():
    return make_people(("amir", "MANAGER"), ("sara", "VIEWER"))


@pytest.fixture
def manager(path):
    return log_in(browser(app), "amir")


def _rows(path, sql, *params):
    conn = get_connection(path)
    try:
        return [dict(r) for r in conn.execute(sql, params)]
    finally:
        conn.close()


def _supplier(client, name="Fictional Print Co", **headers):
    return client.post("/suppliers", json={"name": name}, headers=headers)


# ---------------------------------------------------------------- the cookie and the session


def test_the_login_sets_a_cookie_scripts_cannot_read_and_answers_who_it_is(path):
    client = browser(app)
    response = client.post("/auth/login", json={"username": "AMIR", "password": PASSWORD})
    cookie = response.headers["set-cookie"].lower()
    assert cookie.startswith("session=") and "httponly" in cookie and "samesite=strict" in cookie and "path=/" in cookie
    assert "secure" not in cookie and "domain" not in cookie  # http on the laptop
    body = response.json()
    assert body["user"]["username"] == "amir" and body["permissions"] == ["manage_users", "read", "write"]
    assert client.cookies["session"] not in response.text and "scrypt" not in response.text
    me = client.get("/auth/me")
    assert me.json() == body
    assert me.headers["cache-control"] == "no-store"


def test_the_cookie_name_has_the_port_so_a_practice_copy_keeps_its_own_login(path):
    client = browser(app, "http://localhost:8360")
    response = client.post("/auth/login", json={"username": "amir", "password": PASSWORD})
    assert response.headers["set-cookie"].startswith("session_8360=")
    assert client.get("/auth/me").status_code == 200


def test_logout_ends_the_session_on_the_server_too(manager):
    token = manager.cookies["session"]
    assert manager.post("/auth/logout").status_code == 204
    assert "session" not in manager.cookies
    manager.cookies.set("session", token)
    assert error(manager.get("/orders"), 401)["code"] == "AUTH_REQUIRED"


def test_a_new_login_replaces_the_one_before_in_this_browser(path, manager):
    old = manager.cookies["session"]
    log_in(manager, "sara")
    assert manager.cookies["session"] != old and manager.get("/auth/me").json()["user"]["username"] == "sara"
    assert len(_rows(path, "SELECT 1 FROM sessions")) == 1


@pytest.mark.parametrize("quiet, total", [(sessions.IDLE_SECONDS, 0), (0, sessions.MAX_SECONDS)])
def test_an_expired_session_is_refused(path, manager, quiet, total):
    assert manager.get("/orders").status_code == 200
    now = now_utc()
    conn = get_connection(path)
    conn.execute(
        "UPDATE sessions SET last_seen_at = ?, expires_at = ?",
        (shift_moment(now, -quiet - 1 if quiet else 0), shift_moment(now, -1 if total else sessions.MAX_SECONDS)),
    )
    conn.close()
    assert error(manager.get("/orders"), 401)["code"] == "AUTH_REQUIRED"


def test_a_made_up_cookie_opens_nothing(path):
    client = browser(app)
    for value in ("", "x", "a" * 5000, sessions.token_hash("x")):
        assert client.get("/orders", headers={"cookie": f"session={value}"}).status_code == 401


def test_without_a_user_the_answer_says_so():
    make_people()
    client = browser(app)
    refusal = error(client.get("/auth/me"), 401)
    assert (refusal["code"], refusal["details"]) == ("AUTH_REQUIRED", {"no_users": True})
    assert error(client.post("/auth/login", json={"username": "amir", "password": PASSWORD}), 409)["code"] == "NO_USERS_YET"


def test_with_a_user_it_says_only_to_log_in(path):
    assert error(browser(app).get("/auth/me"), 401)["details"] == {"no_users": False}


# ---------------------------------------------------------------- CSRF


def test_a_write_needs_the_token_and_the_right_origin(path, manager):
    token = manager.headers["x-csrf-token"]
    assert _supplier(manager).status_code == 201
    for headers in (
        {"x-csrf-token": ""}, {"x-csrf-token": "wrong"}, {"x-csrf-token": token[:-1]},
        {"origin": "http://evil.example"}, {"origin": "null"}, {"origin": ""}, {"origin": "http://testserver.evil.example"},
        {"origin": "http://testserver:81"},
    ):
        assert error(_supplier(manager, "Never", **headers), 403)["code"] == "CSRF_FAILED", headers
    for header in ("origin", "x-csrf-token"):
        value = manager.headers.pop(header)
        assert error(_supplier(manager, "Never"), 403)["code"] == "CSRF_FAILED", header
        manager.headers[header] = value
    assert [r["name"] for r in _rows(path, "SELECT name FROM suppliers")] == ["Fictional Print Co"]


def test_another_sessions_token_does_not_fit(path, manager):
    other = log_in(browser(app), "amir")
    refusal = error(_supplier(manager, **{"x-csrf-token": other.headers["x-csrf-token"]}), 403)
    assert refusal["code"] == "CSRF_FAILED"


def test_a_login_from_another_site_is_refused(path):
    client = browser(app)
    refusal = client.post("/auth/login", json={"username": "amir", "password": PASSWORD}, headers={"origin": "http://evil.example"})
    assert error(refusal, 403)["code"] == "CSRF_FAILED" and "set-cookie" not in refusal.headers


def test_reading_needs_no_token(manager):
    del manager.headers["x-csrf-token"], manager.headers["origin"]
    assert manager.get("/orders").status_code == 200


# ---------------------------------------------------------------- guessing


def test_the_lockout_answers_429_with_the_time_to_wait(path):
    client = browser(app)
    wrong = {"username": "amir", "password": "wrong-password"}
    for _ in range(5):
        assert error(client.post("/auth/login", json=wrong), 401)["code"] == "LOGIN_FAILED"
    response = client.post("/auth/login", json={"username": "amir", "password": PASSWORD})
    refusal = error(response, 429)
    assert refusal["code"] == "LOGIN_LOCKED" and 890 <= refusal["details"]["retry_after_seconds"] <= 900
    assert response.headers["retry-after"] == str(refusal["details"]["retry_after_seconds"])
    conn = get_connection(path)
    sessions.unlock(conn, "amir")
    conn.close()
    log_in(client, "amir")


def test_nothing_typed_at_the_login_reaches_an_answer_or_the_log(path, caplog):
    client = browser(app)
    with caplog.at_level(logging.DEBUG, logger="rebel"):
        answers = [
            client.post("/auth/login", json={"username": "amir-secret", "password": "typed-secret"}).text,
            client.post("/auth/login", json={"username": "amir", "password": ["typed-secret"]}).text,
            client.post("/auth/login", json={"username": "amir", "password": "typed-secret" * 100}).text,
        ]
    assert "secret" not in "".join(answers) + caplog.text


# ---------------------------------------------------------------- one-time password, own account


def test_a_new_user_can_only_change_the_password_first(path, manager):
    made = manager.post("/users", json={"username": "reza", "display_name": "رضا نمونه", "role": "MANAGER", "mobile": "۰۹۱۲۰۰۰۰۰۰۰"})
    assert made.status_code == 201
    assert made.json()["user"]["mobile"] == "09120000000" and made.json()["valid_days"] == 3
    password = made.json()["one_time_password"]
    client = log_in(browser(app), "reza", password)
    assert client.get("/auth/me").json()["user"]["must_change_password"] == 1
    for method, url in (("GET", "/orders"), ("GET", "/users"), ("POST", "/suppliers"), ("PATCH", "/auth/me"), ("GET", "/openapi.json")):
        assert error(client.request(method, url, json={}), 403)["code"] == "PASSWORD_CHANGE_REQUIRED", url
    changed = client.post("/auth/password", json={"current_password": password, "new_password": "silver-door-88"})
    assert changed.status_code == 200 and changed.json()["user"]["must_change_password"] == 0
    assert client.get("/orders").status_code == 200
    assert error(browser(app).post("/auth/login", json={"username": "reza", "password": password}), 401)["code"] == "LOGIN_FAILED"


def test_the_own_account_of_a_viewer(path):
    client = log_in(browser(app), "sara")
    assert client.patch("/auth/me", json={"mobile": "+98 912 000 0000"}).json()["user"]["mobile"] == "09120000000"
    assert error(client.patch("/auth/me", json={"mobile": "123"}), 422)["code"] == "MOBILE_INVALID"
    assert client.patch("/auth/me", json={"mobile": None}).json()["user"]["mobile"] is None
    assert client.patch("/auth/me", json={"mobile": None, "role": "MANAGER"}).status_code == 422
    assert client.get("/auth/me").json()["permissions"] == ["read"]
    wrong = client.post("/auth/password", json={"current_password": "wrong-password", "new_password": "silver-door-88"})
    assert error(wrong, 422)["code"] == "CURRENT_PASSWORD_WRONG"
    weak = client.post("/auth/password", json={"current_password": PASSWORD, "new_password": "1234567890"})
    assert error(weak, 422)["details"] == {"min_length": 10, "reason": "common"}
    assert client.post("/auth/password", json={"current_password": PASSWORD, "new_password": "silver-door-88"}).status_code == 200


# ---------------------------------------------------------------- user management


def test_the_manager_changes_resets_and_deactivates(path, manager):
    sara = log_in(browser(app), "sara")
    listed = manager.get("/users").json()
    assert {u["username"] for u in listed} == {"amir", "sara"}
    assert not any("password_hash" in u for u in listed)
    sara_id = next(u["id"] for u in listed if u["username"] == "sara")

    assert manager.patch(f"/users/{sara_id}", json={"role": "MANAGER"}).json()["role"] == "MANAGER"
    assert _supplier(sara).status_code == 201  # the new role counts from the next request
    assert manager.patch(f"/users/{sara_id}", json={"role": "VIEWER", "mobile": "09120000000"}).json()["mobile"] == "09120000000"
    assert error(_supplier(sara, "Never"), 403)["code"] == "ROLE_NOT_ALLOWED"

    reset = manager.post(f"/users/{sara_id}/reset-password").json()
    assert sara.get("/orders").status_code == 401
    log_in(sara, "sara", reset["one_time_password"])
    assert manager.patch(f"/users/{sara_id}", json={"is_active": 0}).json()["is_active"] == 0
    assert sara.get("/auth/me").status_code == 401
    assert error(manager.patch("/users/999", json={"is_active": 0}), 404)["code"] == "NOT_FOUND"
    assert manager.patch(f"/users/{sara_id}", json={"username": "new"}).status_code == 422


def test_the_last_active_manager_stays(manager):
    own_id = manager.get("/auth/me").json()["user"]["id"]
    for change in ({"is_active": 0}, {"role": "VIEWER"}):
        assert error(manager.patch(f"/users/{own_id}", json=change), 409)["code"] == "LAST_MANAGER"
    assert manager.get("/users").status_code == 200


def test_a_username_is_taken_once(manager):
    body = {"username": "Sara", "display_name": "x", "role": "VIEWER"}
    assert error(manager.post("/users", json=body), 409)["code"] == "USERNAME_TAKEN"
    assert error(manager.post("/users", json={**body, "username": "سارا"}), 422)["code"] == "USERNAME_INVALID"


# ---------------------------------------------------------------- the audit actor


def test_every_write_says_who_did_it(path, manager):
    log_in(browser(app), "sara")
    before = _rows(path, "SELECT MAX(id) AS id FROM audit_log")[0]["id"]
    supplier = _supplier(manager).json()["id"]
    manager.patch(f"/suppliers/{supplier}", json={"phone": "021"})
    manager.post("/materials", json={"name": "Fictional Box", "type": "STOCK", "unit_cost": 1000})
    manager.put("/settings/default_shipping_charge", json={"value": "5000"})
    manager.post("/users", json={"username": "reza", "display_name": "رضا", "role": "VIEWER"})
    rows = _rows(path, "SELECT actor, operation FROM audit_log WHERE id > ?", before)
    assert len(rows) >= 5 and {r["actor"] for r in rows} == {"amir"}
    page = manager.get("/audit-log", params={"actor": "amir"}).json()
    assert page["total"] == len(rows)


def test_the_audit_log_tells_a_viewer_nothing_about_users(path, manager):
    """/users is for a manager; the log of the users table holds the same mobile numbers and roles."""
    mobile = "09120000000"
    manager.post("/users", json={"username": "reza", "display_name": "رضا", "role": "VIEWER", "mobile": mobile})
    _supplier(manager)
    viewer = log_in(browser(app), "sara")
    everything = viewer.get("/audit-log", params={"limit": 500})
    assert everything.status_code == 200 and mobile not in everything.text
    kinds = {row["entity_type"] for row in everything.json()["items"]}
    assert "suppliers" in kinds and "users" not in kinds
    assert everything.json()["total"] == len(everything.json()["items"])
    assert viewer.get("/audit-log", params={"entity_type": "users"}).json() == {"items": [], "total": 0, "limit": 50, "offset": 0}
    assert mobile in manager.get("/audit-log", params={"entity_type": "users"}).text


# ---------------------------------------------------------------- where the app is served


def test_the_laptop_answers_only_at_localhost(path, tmp_path):
    for application, prefix in ((app, ""), (create_app(tmp_path / "missing"), "/api")):
        for host in ("http://localhost:8000", "http://127.0.0.1:8001", "http://[::1]:8000"):
            assert browser(application, host).get(f"{prefix}/auth/me").status_code == 401, host
        for host in ("http://panel.example.ir", "http://192.168.1.5:8000", "http://localhost.evil.example"):
            assert browser(application, host).get(f"{prefix}/auth/me").status_code == 403, host
            assert browser(application, host).get(f"{prefix}/health").status_code == 200, host
    assert browser(create_app(tmp_path / "missing"), "http://panel.example.ir").get("/").status_code == 403


def test_a_server_without_the_public_address_shows_nothing_through_its_proxy(path):
    client = browser(app, "http://127.0.0.1:8000")  # nginx passes its own Host unless told otherwise
    for name in access.PROXY_HEADERS:
        assert error(client.get("/auth/me", headers={name: "203.0.113.9"}), 403)["code"] == "HOST_NOT_ALLOWED", name


@pytest.fixture
def public(monkeypatch):
    monkeypatch.setenv("REBEL_PUBLIC_URL", "https://panel.example.ir/")


def test_behind_nginx_the_cookie_is_secure_and_locked_to_the_host(path, public):
    client = browser(app, "https://panel.example.ir")
    response = client.post("/auth/login", json={"username": "amir", "password": PASSWORD}, headers={"x-forwarded-proto": "https"})
    cookie = response.headers["set-cookie"]
    assert cookie.startswith("__Host-session=") and "Secure" in cookie and "HttpOnly" in cookie and "Path=/" in cookie
    client.headers["x-csrf-token"] = response.json()["csrf_token"]
    assert _supplier(client).status_code == 201
    assert error(_supplier(client, "Never", origin="https://www.example.ir"), 403)["code"] == "CSRF_FAILED"  # a sister site
    assert error(_supplier(client, "Never", origin="http://panel.example.ir"), 403)["code"] == "CSRF_FAILED"
    for host in ("https://other.example.ir", "http://localhost:8000", "http://127.0.0.1:8000"):
        assert error(browser(app, host).get("/orders"), 403)["code"] == "HOST_NOT_ALLOWED"


def test_the_visitors_address_comes_from_nginx_and_only_from_it(path, public):
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

    def guess(peer, forwarded):
        client = TestClient(ProxyHeadersMiddleware(app, "127.0.0.1"), base_url="https://panel.example.ir", client=(peer, 5000))
        headers = {"origin": "https://panel.example.ir", "x-forwarded-for": forwarded}
        client.post("/auth/login", json={"username": "amir", "password": "wrong-password"}, headers=headers)
        return _rows(path, "SELECT address FROM login_failures ORDER BY id DESC LIMIT 1")[0]["address"]

    assert guess("127.0.0.1", "203.0.113.9") == "203.0.113.9"
    assert guess("127.0.0.1", "1.2.3.4, 203.0.113.9") == "203.0.113.9"  # what the visitor wrote himself does not count
    assert guess("198.51.100.7", "203.0.113.9") == "198.51.100.7"


@pytest.mark.parametrize("value", ["http://panel.example.ir", "panel.example.ir", "https://", "https://panel.example.ir/app", "https://a@b.ir"])
def test_a_wrong_public_address_stops_the_start(value, monkeypatch):
    monkeypatch.setenv("REBEL_PUBLIC_URL", value)
    with pytest.raises(ValueError, match="REBEL_PUBLIC_URL"):
        with TestClient(app):
            pass


def test_the_development_origins_are_off_unless_asked_for_and_never_on_a_server(monkeypatch):
    assert access.dev_origins() == []
    monkeypatch.setenv("REBEL_DEV_ORIGINS", "http://localhost:3000/, http://127.0.0.1:3000")
    assert access.dev_origins() == ["http://localhost:3000", "http://127.0.0.1:3000"]
    monkeypatch.setenv("REBEL_PUBLIC_URL", "https://panel.example.ir")
    assert access.dev_origins() == []


def test_the_screens_open_without_a_login_and_cannot_be_framed(path, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "index.html").write_text("<html>page</html>", encoding="utf-8")
    client = browser(create_app(out))
    response = client.get("/")
    assert response.status_code == 200 and response.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert client.get("/api/health").json() == {"status": "ok", "db": "ok"}


def test_an_unexpected_error_in_the_check_is_a_500_not_an_open_door(path, monkeypatch):
    def broken(*args):
        raise RuntimeError("secret detail")

    monkeypatch.setattr("api.auth.session_user", broken)
    client = browser(app, raise_server_exceptions=False)
    response = client.get("/orders", headers={"cookie": "session=x"})
    assert response.status_code == 500 and "secret" not in json.dumps(response.json())


def test_users_never_leave_with_their_hash(path, manager):
    stored = [r["password_hash"] for r in _rows(path, "SELECT password_hash FROM users")]
    text = manager.get("/users").text + manager.get("/auth/me").text + manager.get("/audit-log").text
    assert stored and not any(h in text for h in stored) and "scrypt" not in text
