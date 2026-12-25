"""db/sessions.py: login, both expiries, logout, the change of password, and the limits on guessing."""

import json

import pytest

from db import passwords, sessions, users
from db.errors import AppError, ErrorCode
from db.timeutil import shift_moment

PASSWORD = "copper-lamp-47"
HOME, AWAY = "10.0.0.1", "10.0.0.2"


class Clock:
    now = "2026-12-25 08:00:00"

    def forward(self, seconds):
        self.now = shift_moment(self.now, seconds)


@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    for module in (sessions, users):
        monkeypatch.setattr(module, "now_utc", lambda: clock.now)
    return clock


@pytest.fixture
def db(test_db, clock):
    users.add_user_with_password(test_db, "amir", "امیر", "MANAGER", PASSWORD)
    return test_db


def _code(call):
    with pytest.raises(AppError) as caught:
        call()
    return caught.value.code


def _wrong(db, times, username="amir", address=HOME):
    return [_code(lambda: sessions.login(db, username, "wrong-password", address)) for _ in range(times)]


def test_a_login_opens_a_session_and_the_database_never_holds_the_token(db):
    token = sessions.login(db, " AMIR ", PASSWORD, HOME)
    user = sessions.session_user(db, token)
    assert (user["username"], user["role"]) == ("amir", "MANAGER") and "password_hash" not in user
    stored = json.dumps([dict(r) for r in db.execute("SELECT * FROM sessions")])
    assert token not in stored and sessions.token_hash(token) in stored
    assert sessions.csrf_token(token) not in stored
    assert sessions.session_user(db, "something-else") is None


def test_no_user_yet_is_its_own_answer(test_db, clock):
    assert _code(lambda: sessions.login(test_db, "amir", PASSWORD, HOME)) == ErrorCode.NO_USERS_YET


def test_wrong_name_wrong_password_and_deactivated_look_the_same(db):
    user_id, password = users.add_user(db, "sara", "سارا", "VIEWER")
    users.update_user(db, user_id, is_active=0)
    answers = {
        (e.code, str(e), json.dumps(e.details)) for e in (
            pytest.raises(AppError, sessions.login, db, name, given, HOME).value
            for name, given in (("nobody", PASSWORD), ("amir", "wrong-password"), ("sara", password))
        )
    }
    assert len(answers) == 1 and next(iter(answers))[0] == ErrorCode.LOGIN_FAILED


def test_an_unknown_name_still_costs_a_hash(db, monkeypatch):
    checked = []
    real = passwords.verify_password
    monkeypatch.setattr(passwords, "verify_password", lambda *a: checked.append(a) or real(*a))
    _wrong(db, 1, "nobody")
    assert len(checked) == 1


def test_a_session_ends_after_three_quiet_days(db, clock):
    token = sessions.login(db, "amir", PASSWORD, HOME)
    clock.forward(3 * 86400 - 60)
    assert sessions.session_user(db, token) is not None  # a visit starts the three days again
    clock.forward(3 * 86400 - 60)
    assert sessions.session_user(db, token) is not None
    clock.forward(3 * 86400 + 1)
    assert sessions.session_user(db, token) is None


def test_a_session_ends_after_thirty_days_in_any_case(db, clock):
    token = sessions.login(db, "amir", PASSWORD, HOME)
    for _ in range(29):
        clock.forward(86400)
        assert sessions.session_user(db, token) is not None
    clock.forward(86400)
    assert sessions.session_user(db, token) is None


def test_a_visit_is_written_at_most_every_five_minutes(db, clock):
    token = sessions.login(db, "amir", PASSWORD, HOME)
    seen = lambda: db.execute("SELECT last_seen_at FROM sessions").fetchone()[0]  # noqa: E731
    first = seen()
    clock.forward(299)
    sessions.session_user(db, token)
    assert seen() == first
    clock.forward(1)
    assert sessions.session_user(db, token)["last_seen_at"] == seen() == clock.now


def test_logout_ends_only_this_session(db):
    one, two = (sessions.login(db, "amir", PASSWORD, HOME) for _ in range(2))
    sessions.logout(db, one)
    assert sessions.session_user(db, one) is None and sessions.session_user(db, two) is not None


def test_a_deactivation_and_a_new_role_count_at_once(db):
    user_id, password = users.add_user(db, "sara", "سارا", "MANAGER")
    token = sessions.login(db, "sara", password, HOME)
    users.update_user(db, user_id, role="VIEWER")
    assert sessions.session_user(db, token)["role"] == "VIEWER"
    users.update_user(db, user_id, is_active=0)
    assert sessions.session_user(db, token) is None
    users.update_user(db, user_id, is_active=1)
    assert sessions.session_user(db, token) is None  # the session is gone, not asleep


def test_changing_the_password_keeps_this_session_and_ends_the_others(db):
    here, there = (sessions.login(db, "amir", PASSWORD, HOME) for _ in range(2))
    user_id = sessions.session_user(db, here)["id"]
    change = lambda old, new: sessions.change_password(db, user_id, old, new, here, HOME)  # noqa: E731
    assert _code(lambda: change("wrong-password", "silver-door-88")) == ErrorCode.CURRENT_PASSWORD_WRONG
    assert _code(lambda: change(PASSWORD, "short")) == ErrorCode.PASSWORD_WEAK
    assert _code(lambda: change(PASSWORD, PASSWORD)) == ErrorCode.PASSWORD_UNCHANGED
    change(PASSWORD, "silver-door-88")
    assert sessions.session_user(db, here) is not None and sessions.session_user(db, there) is None
    assert _code(lambda: sessions.login(db, "amir", PASSWORD, AWAY)) == ErrorCode.LOGIN_FAILED
    assert sessions.login(db, "amir", "silver-door-88", HOME)


def test_guessing_the_current_password_is_limited_too(db):
    token = sessions.login(db, "amir", PASSWORD, HOME)
    codes = [_code(lambda: sessions.change_password(db, 1, "wrong-password", "silver-door-88", token, HOME)) for _ in range(6)]
    assert codes == [ErrorCode.CURRENT_PASSWORD_WRONG] * 5 + [ErrorCode.LOGIN_LOCKED]


def test_a_one_time_password_opens_a_session_until_it_expires(db, clock):
    user_id, password = users.add_user(db, "sara", "سارا", "VIEWER")
    token = sessions.login(db, "sara", password, HOME)
    assert sessions.session_user(db, token)["must_change_password"] == 1
    sessions.change_password(db, user_id, password, "silver-door-88", token, HOME)
    assert sessions.session_user(db, token)["must_change_password"] == 0
    clock.forward(4 * 86400)
    assert sessions.login(db, "sara", "silver-door-88", HOME)  # a chosen password does not expire

    password = users.reset_password(db, user_id)
    clock.forward(3 * 86400)
    assert _code(lambda: sessions.login(db, "sara", password, HOME)) == ErrorCode.ONE_TIME_PASSWORD_EXPIRED
    assert _code(lambda: sessions.login(db, "sara", "wrong-password", HOME)) == ErrorCode.LOGIN_FAILED


# ---------------------------------------------------------------- guessing


def test_five_wrong_tries_lock_the_name_at_that_address_for_fifteen_minutes(db, clock):
    session = sessions.login(db, "amir", PASSWORD, HOME)
    assert _wrong(db, 6) == [ErrorCode.LOGIN_FAILED] * 5 + [ErrorCode.LOGIN_LOCKED]
    error = pytest.raises(AppError, sessions.login, db, "Amir", PASSWORD, HOME).value  # the right password waits too
    assert error.code == ErrorCode.LOGIN_LOCKED and error.details == {"retry_after_seconds": 900}
    assert sessions.session_user(db, session) is not None  # who is in stays in
    assert sessions.login(db, "amir", PASSWORD, AWAY)  # elsewhere the owner can still log in
    clock.forward(899)
    assert _code(lambda: sessions.login(db, "amir", PASSWORD, HOME)) == ErrorCode.LOGIN_LOCKED
    clock.forward(1)
    assert sessions.login(db, "amir", PASSWORD, HOME)


def test_tries_spread_over_time_do_not_lock_and_a_right_password_starts_again(db, clock):
    for _ in range(12):
        assert _wrong(db, 1) == [ErrorCode.LOGIN_FAILED]
        clock.forward(240)
    clock.forward(900)
    _wrong(db, 4)
    assert sessions.login(db, "amir", PASSWORD, HOME)
    assert _wrong(db, 5) == [ErrorCode.LOGIN_FAILED] * 5


def test_twenty_wrong_tries_lock_an_address_whatever_the_name(db):
    for number in range(20):
        assert _wrong(db, 1, f"name{number}") == [ErrorCode.LOGIN_FAILED]
    assert _code(lambda: sessions.login(db, "amir", PASSWORD, HOME)) == ErrorCode.LOGIN_LOCKED
    assert sessions.login(db, "amir", PASSWORD, AWAY)


def test_fifty_wrong_tries_in_an_hour_lock_a_name_everywhere(db, clock):
    for number in range(50):
        assert _wrong(db, 1, address=f"10.1.0.{number}") == [ErrorCode.LOGIN_FAILED]
        clock.forward(60)
    assert _code(lambda: sessions.login(db, "amir", PASSWORD, "10.9.9.9")) == ErrorCode.LOGIN_LOCKED
    clock.forward(900)
    assert sessions.login(db, "amir", PASSWORD, "10.9.9.9")


def test_unlock_forgets_the_tries(db):
    _wrong(db, 6)
    assert sessions.unlock(db, "AMIR") == 5
    assert sessions.login(db, "amir", PASSWORD, HOME)
    assert sessions.unlock(db, "nobody") == 0


def test_the_typed_name_is_never_stored_and_old_tries_are_dropped(db, clock):
    _wrong(db, 3, "my-secret-password")
    rows = json.dumps([dict(r) for r in db.execute("SELECT * FROM login_failures")])
    assert "secret" not in rows
    clock.forward(2 * 3600)
    _wrong(db, 1)
    assert db.execute("SELECT COUNT(*) FROM login_failures").fetchone()[0] == 1


def test_a_login_renews_a_hash_made_with_an_older_cost(db, monkeypatch):
    monkeypatch.setattr(passwords, "COST", (32, 8, 1))
    before = db.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    assert sessions.login(db, "amir", PASSWORD, HOME)
    assert users.find_for_login(db, "amir")["password_hash"].startswith("scrypt$32$8$1$")
    assert db.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == before
