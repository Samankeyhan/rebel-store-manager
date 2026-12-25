"""db/users.py: creating, changing and resetting users, the last active «مدیر», the mobile number and the audit trail."""

import json
import sqlite3

import pytest

from db import audit, passwords, sessions, users
from db.errors import ConflictError, ErrorCode, NotFoundError, ValidationError

PASSWORD = "copper-lamp-47"


@pytest.fixture
def manager(test_db):
    return users.add_user_with_password(test_db, "amir", "امیر", "MANAGER", PASSWORD)


def _rows(conn, table="audit_log"):
    return [dict(r) for r in conn.execute(f"SELECT * FROM {table} ORDER BY rowid")]


def _refused(code, call, field=None):
    with pytest.raises((ConflictError, ValidationError)) as caught:
        call()
    assert caught.value.code == code
    assert getattr(caught.value, "field", None) == field


def test_a_new_user_gets_a_one_time_password_that_expires(test_db):
    user_id, password = users.add_user(test_db, "sara", "سارا  نمونه", "VIEWER", "0912 000 0000")
    row = users.find_for_login(test_db, "SARA")
    assert row["id"] == user_id and row["display_name"] == "سارا نمونه" and row["mobile"] == "09120000000"
    assert row["must_change_password"] == 1 and row["password_expires_at"] > row["password_changed_at"]
    assert passwords.verify_password(password, row["password_hash"])
    assert "password_hash" not in users.get_user(test_db, user_id)
    assert all("password_hash" not in u for u in users.list_users(test_db))


@pytest.mark.parametrize("name", ["ab", "a" * 33, "سارا", "two words", "a:b", "x/y", ""])
def test_a_username_is_latin_and_simple(test_db, name):
    _refused(ErrorCode.USERNAME_INVALID, lambda: users.add_user(test_db, name, "x", "VIEWER"), "username")


def test_a_username_is_unique_in_any_letter_case_even_after_deactivation(test_db, manager):
    user_id, _ = users.add_user(test_db, "Sara", "سارا", "VIEWER")
    users.update_user(test_db, user_id, is_active=0)
    _refused(ErrorCode.USERNAME_TAKEN, lambda: users.add_user(test_db, "sARA", "x", "VIEWER"))


def test_the_other_input_is_checked(test_db, manager):
    _refused(ErrorCode.VALIDATION_FAILED, lambda: users.add_user(test_db, "reza", "  ", "VIEWER"), "display_name")
    _refused(ErrorCode.VALIDATION_FAILED, lambda: users.add_user(test_db, "reza", "رضا", "OWNER"), "role")
    _refused(ErrorCode.VALIDATION_FAILED, lambda: users.update_user(test_db, manager, username="new"), "username")
    _refused(ErrorCode.VALIDATION_FAILED, lambda: users.update_user(test_db, manager, password_hash="x"), "password_hash")
    with pytest.raises(NotFoundError):
        users.update_user(test_db, 999, display_name="x")
    with pytest.raises(NotFoundError):
        users.reset_password(test_db, 999)


@pytest.mark.parametrize("typed, stored", [
    ("09120000000", "09120000000"), ("۰۹۱۲۰۰۰۰۰۰۰", "09120000000"), ("+98 912 000 0000", "09120000000"),
    ("00989120000000", "09120000000"), ("989120000000", "09120000000"), ("9120000000", "09120000000"),
    ("0912-000-0000", "09120000000"), ("+9809120000000", "09120000000"), ("", None), (None, None), ("  ", None),
])
def test_a_mobile_number_is_stored_in_one_form(typed, stored):
    assert users.normalize_mobile(typed) == stored


@pytest.mark.parametrize("typed", ["0212000000", "0912000000", "091200000000", "0912000000a", "+1 912 000 0000", "12"])
def test_another_number_is_refused(typed):
    _refused(ErrorCode.MOBILE_INVALID, lambda: users.normalize_mobile(typed), "mobile")


def test_the_last_active_manager_stays(test_db, manager):
    other, _ = users.add_user(test_db, "sara", "سارا", "VIEWER")
    for change in ({"is_active": 0}, {"role": "VIEWER"}):
        _refused(ErrorCode.LAST_MANAGER, lambda: users.update_user(test_db, manager, **change))
    users.update_user(test_db, manager, display_name="امیر نمونه", role="MANAGER", is_active=1)  # no change of standing
    users.update_user(test_db, other, role="MANAGER")
    users.update_user(test_db, manager, is_active=0)
    _refused(ErrorCode.LAST_MANAGER, lambda: users.update_user(test_db, other, role="VIEWER"))  # an inactive one does not count
    users.update_user(test_db, manager, is_active=1)
    users.update_user(test_db, other, role="VIEWER")


def test_the_triggers_hold_the_same_rules_for_a_direct_write(test_db, manager):
    for sql in ("UPDATE users SET is_active = 0", "UPDATE users SET role = 'VIEWER'", "DELETE FROM users"):
        with pytest.raises(sqlite3.IntegrityError):
            test_db.execute(sql)
    for column, value in (("username", "سارا"), ("mobile", "12345678901"), ("mobile", "0912000000")):
        with pytest.raises(sqlite3.IntegrityError):
            test_db.execute(f"UPDATE users SET {column} = ?", (value,))


def test_an_unknown_role_may_do_nothing():
    assert users.may("MANAGER", users.MANAGE_USERS) and users.may("VIEWER", users.READ)
    assert not users.may("VIEWER", users.WRITE) and not users.may("VIEWER", users.MANAGE_USERS)
    assert not any(users.may("SOMETHING", p) for p in (users.READ, users.WRITE, users.MANAGE_USERS))


def test_a_reset_ends_the_sessions_and_forces_a_change(test_db, manager):
    token = sessions.login(test_db, "amir", PASSWORD, "10.0.0.1")
    password = users.reset_password(test_db, manager)
    assert sessions.session_user(test_db, token) is None
    row = users.find_for_login(test_db, "amir")
    assert row["must_change_password"] == 1 and passwords.verify_password(password, row["password_hash"])


def test_the_audit_log_names_who_did_it_and_never_holds_a_secret(test_db, manager, monkeypatch):
    moments = (f"2026-12-25 08:00:{s:02d}" for s in range(60))
    monkeypatch.setattr(users, "now_utc", lambda: next(moments))  # a reset in the same second would look unchanged
    reset = audit.current_actor.set("amir")
    try:
        user_id, first = users.add_user(test_db, "sara", "سارا", "VIEWER")
        second = users.reset_password(test_db, user_id)
        users.update_user(test_db, user_id, mobile="09120000000")
    finally:
        audit.current_actor.reset(reset)
    rows = [r for r in _rows(test_db) if r["actor"] == "amir"]
    assert [r["operation"] for r in rows] == ["add_user", "reset_user_password", "update_user"]
    assert json.loads(rows[2]["after_json"]) == {"mobile": "09120000000"}
    assert "password_changed_at" in json.loads(rows[0]["after_json"])
    text = json.dumps(_rows(test_db), ensure_ascii=False)
    hashes = [r["password_hash"] for r in _rows(test_db, "users")]
    assert not any(secret in text for secret in (first, second, PASSWORD, "scrypt", "password_hash", *hashes))
    assert audit.list_audit_log(test_db, actor="amir")["total"] == 3
    assert audit.list_audit_log(test_db, actor="nobody")["total"] == 0


def test_a_command_line_tool_is_named_as_one(test_db):
    reset = audit.current_actor.set(None)
    try:
        audit.set_cli_actor("users")
        users.add_user(test_db, "amir", "امیر", "MANAGER")
    finally:
        audit.current_actor.reset(reset)
    assert _rows(test_db)[-1]["actor"] == "cli:users"
