"""Logging in: sessions, and the limits on guessing a password. The API layer (api/auth.py) carries the token in a cookie.
A session is a random token; the database holds only its SHA-256, so a stolen backup opens nothing. It ends after IDLE_SECONDS
without use or MAX_SECONDS in all, at logout, when the user is deactivated or reset, and when they change their password
elsewhere. The user row is read on every request, so a new role or a deactivation counts at once.
Guessing: `LIMITS` count wrong passwords per username and address, per address, and per username from anywhere; reaching one
locks for LOCK_SECONDS after the last wrong try. Tries are counted BEFORE the password is checked, so many at once cannot slip
through, and a locked try is not checked at all. An unknown username costs the same time and gives the same answer as a wrong
password. Sessions that are already open are not touched by a lock.
These tables are not audited; nothing here writes accounting data."""

import hashlib
import secrets
import sqlite3
from functools import lru_cache

from db.connection import transaction
from db.errors import ConflictError, ErrorCode, LoginError, LoginLockedError, ValidationError
from db import passwords
from db.timeutil import now_utc, seconds_between, shift_moment
from db.users import any_users, find_for_login, get_user, set_password

IDLE_SECONDS = 3 * 86400
MAX_SECONDS = 30 * 86400
TOUCH_SECONDS = 300  # last_seen_at is written at most this often, so reading screens does not write all the time
LOCK_SECONDS = 15 * 60

# (columns counted together, wrong tries, within this many seconds)
LIMITS = (
    (("username_key", "address"), 5, 15 * 60),
    (("address",), 20, 15 * 60),
    (("username_key",), 50, 3600),
)
_LONGEST = max(window for _, _, window in LIMITS) + LOCK_SECONDS


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def csrf_token(token: str) -> str:
    """The value a write must repeat in a header: made from the session token, which a page of another site cannot read."""
    return hashlib.sha256(b"csrf:" + token.encode("utf-8")).hexdigest()


def username_key(username: str) -> str:
    return hashlib.sha256(username.strip().casefold().encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- the guessing limits


def _locked_for(conn: sqlite3.Connection, values: dict, now: str, before_id: int) -> int:
    """Seconds this username / address must still wait (0 = may try), from the tries recorded before `before_id`."""
    wait = 0
    for columns, tries, window in LIMITS:
        where = " AND ".join(f"{column} = ?" for column in columns)
        rows = conn.execute(
            f"SELECT at FROM login_failures WHERE {where} AND id < ? AND at > ? ORDER BY id DESC LIMIT ?",
            [*(values[c] for c in columns), before_id, shift_moment(now, -(window + LOCK_SECONDS)), tries],
        ).fetchall()
        if len(rows) == tries and seconds_between(rows[-1]["at"], rows[0]["at"]) < window:
            wait = max(wait, LOCK_SECONDS - seconds_between(rows[0]["at"], now))
    return wait


def _count_try(conn: sqlite3.Connection, username: str, address: str) -> int:
    """Record a try as wrong before checking it (its id), or raise LOGIN_LOCKED and record nothing. The insert comes first:
    it takes the write lock, so tries that arrive together are judged one after the other."""
    values = {"username_key": username_key(username), "address": address}
    now = now_utc()
    with transaction(conn):
        try_id = conn.execute(
            "INSERT INTO login_failures (username_key, address, at) VALUES (?, ?, ?)",
            (values["username_key"], address, now),
        ).lastrowid
        wait = _locked_for(conn, values, now, try_id)
        if wait > 0:
            raise LoginLockedError(
                "Too many wrong passwords", code=ErrorCode.LOGIN_LOCKED, details={"retry_after_seconds": wait}
            )
        conn.execute("DELETE FROM login_failures WHERE at < ?", (shift_moment(now, -_LONGEST),))
    return try_id


def _forget_tries(conn: sqlite3.Connection, username: str, address: str) -> None:
    conn.execute(
        "DELETE FROM login_failures WHERE username_key = ? AND address = ?", (username_key(username), address)
    )


def unlock(conn: sqlite3.Connection, username: str) -> int:
    """Forget the wrong tries of a username, and of the addresses they came from. Returns how many were forgotten."""
    key = username_key(username)
    with transaction(conn):
        return conn.execute(
            "DELETE FROM login_failures WHERE username_key = ? OR address IN "
            "(SELECT address FROM login_failures WHERE username_key = ?)", (key, key),
        ).rowcount


# ---------------------------------------------------------------- login and logout


@lru_cache(maxsize=2)
def _decoy(cost: tuple) -> str:
    return passwords.hash_password(secrets.token_urlsafe(16))


def login(conn: sqlite3.Connection, username: str, password: str, address: str) -> str:
    """Check the password and open a session: the token for the cookie."""
    if not any_users(conn):
        raise ConflictError("There is no user yet: make the first manager on the machine", code=ErrorCode.NO_USERS_YET)
    _count_try(conn, username, address)
    user = find_for_login(conn, username)
    right = passwords.verify_password(password, user["password_hash"] if user else _decoy(passwords.COST))
    if user is None or not right or not user["is_active"]:
        raise LoginError("Wrong username or password", code=ErrorCode.LOGIN_FAILED)
    now = now_utc()
    if user["password_expires_at"] is not None and user["password_expires_at"] <= now:
        raise LoginError("This one-time password has expired", code=ErrorCode.ONE_TIME_PASSWORD_EXPIRED)
    fresh_hash = passwords.hash_password(password) if passwords.needs_rehash(user["password_hash"]) else None
    token = secrets.token_urlsafe(32)
    with transaction(conn):
        _forget_tries(conn, username, address)
        conn.execute("DELETE FROM sessions WHERE expires_at <= ? OR last_seen_at <= ?", (now, shift_moment(now, -IDLE_SECONDS)))
        conn.execute(
            "INSERT INTO sessions (token_hash, user_id, created_at, last_seen_at, expires_at) VALUES (?, ?, ?, ?, ?)",
            (token_hash(token), user["id"], now, now, shift_moment(now, MAX_SECONDS)),
        )
        conn.execute("UPDATE users SET last_seen_at = ? WHERE id = ?", (now, user["id"]))
        if fresh_hash is not None:
            conn.execute(
                "UPDATE users SET password_hash = ? WHERE id = ? AND password_hash = ?",
                (fresh_hash, user["id"], user["password_hash"]),
            )
    return token


def session_user(conn: sqlite3.Connection, token: str) -> dict | None:
    """The user of an open session (as `get_user`), or None. Notes the visit at most every TOUCH_SECONDS; when the database
    is busy the note is skipped, never the request."""
    now = now_utc()
    row = conn.execute(
        "SELECT s.user_id, s.last_seen_at FROM sessions AS s JOIN users AS u ON u.id = s.user_id "
        "WHERE s.token_hash = ? AND s.expires_at > ? AND s.last_seen_at > ? AND u.is_active = 1",
        (token_hash(token), now, shift_moment(now, -IDLE_SECONDS)),
    ).fetchone()
    if row is None:
        return None
    if seconds_between(row["last_seen_at"], now) >= TOUCH_SECONDS:
        try:
            with transaction(conn):
                conn.execute("UPDATE sessions SET last_seen_at = ? WHERE token_hash = ?", (now, token_hash(token)))
                conn.execute("UPDATE users SET last_seen_at = ? WHERE id = ?", (now, row["user_id"]))
        except sqlite3.OperationalError:
            pass
    return get_user(conn, row["user_id"])


def logout(conn: sqlite3.Connection, token: str) -> None:
    with transaction(conn):
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash(token),))


def change_password(conn: sqlite3.Connection, user_id: int, current: str, new: str, token: str, address: str) -> None:
    """The user's own change: the current password is asked again (and limited like a login), this session stays, the others end."""
    username = get_user(conn, user_id)["username"]
    _count_try(conn, username, address)
    if not passwords.verify_password(current, find_for_login(conn, username)["password_hash"]):
        raise ValidationError(
            "The current password is wrong", field="current_password", code=ErrorCode.CURRENT_PASSWORD_WRONG
        )
    with transaction(conn):
        _forget_tries(conn, username, address)
    set_password(conn, user_id, new, keep_session=token_hash(token))
