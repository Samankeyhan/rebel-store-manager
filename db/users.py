"""The people who may log in: a username, a display name, a role, an optional mobile number and a password hash (db/passwords.py).
A user is never deleted, only deactivated, and a username never changes, so the text in `audit_log.actor` always means one
person. `ROLES` is the one place that says what a role may do; a role that is not in it may do nothing.
A new user and a reset get a one-time password: returned once, never stored in the clear, good for ONE_TIME_DAYS days and only
for choosing a new one (`must_change_password`). Resetting, deactivating or changing a password ends the user's sessions.
The last active MANAGER can be neither deactivated nor given another role (here, and again in a trigger of migration 022).
`mobile` is kept for a later SMS login code; nothing uses it yet.
No row this module returns holds the password hash, except `find_for_login`."""

import re
import sqlite3

from db.audit import audit_operation, audited
from db.errors import ConflictError, ErrorCode, NotFoundError, ValidationError
from db.names import stored_form
from db.passwords import check_new_password, hash_password, one_time_password, verify_password
from db.timeutil import now_utc, shift_moment

READ, WRITE, MANAGE_USERS = "read", "write", "manage_users"
MANAGER, VIEWER = "MANAGER", "VIEWER"
ROLES: dict[str, frozenset[str]] = {
    MANAGER: frozenset({READ, WRITE, MANAGE_USERS}),
    VIEWER: frozenset({READ}),
}

ONE_TIME_DAYS = 3
_USERNAME = re.compile(r"[A-Za-z0-9._-]{3,32}")
_MOBILE = re.compile(r"09[0-9]{9}")
_TO_ASCII_DIGITS = {0x660 + i: 0x30 + i for i in range(10)} | {0x6F0 + i: 0x30 + i for i in range(10)}
_COLUMNS = "id, username, display_name, role, mobile, is_active, must_change_password, last_seen_at, created_at"


def may(role: str, permission: str) -> bool:
    return permission in ROLES.get(role, frozenset())


# ---------------------------------------------------------------- input


def _username(value: str) -> str:
    text = value.strip()
    if not _USERNAME.fullmatch(text):
        raise ValidationError(
            "A username is 3 to 32 Latin letters, digits, dots, dashes or underscores", field="username",
            code=ErrorCode.USERNAME_INVALID,
        )
    return text


def _display_name(value: str) -> str:
    text = stored_form(value)
    if not text or len(text) > 80:
        raise ValidationError("display_name is required (at most 80 characters)", field="display_name")
    return text


def _role(value: str) -> str:
    if value not in ROLES:
        raise ValidationError(f"Unknown role {value!r}. Must be one of: {', '.join(ROLES)}", field="role")
    return value


def normalize_mobile(value: str | None) -> str | None:
    """An Iranian mobile number as 09xxxxxxxxx; Persian digits, spaces, dashes and +98 / 0098 / a missing 0 are fine.
    Blank = none."""
    text = re.sub(r"[\s\-()\u200c\u200e\u200f]", "", (value or "").translate(_TO_ASCII_DIGITS))
    if not text:
        return None
    text = re.sub(r"^(\+98|0098|98(?=9[0-9]{9}$))0?", "0", text)
    if re.fullmatch(r"9[0-9]{9}", text):
        text = "0" + text
    if not _MOBILE.fullmatch(text):
        raise ValidationError(
            "Not an Iranian mobile number (09xxxxxxxxx)", field="mobile", code=ErrorCode.MOBILE_INVALID
        )
    return text


# ---------------------------------------------------------------- reading


def any_users(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None


def list_users(conn: sqlite3.Connection) -> list[dict]:
    """Active first, then by name."""
    return [dict(r) for r in conn.execute(f"SELECT {_COLUMNS} FROM users ORDER BY is_active DESC, display_name, id")]


def get_user(conn: sqlite3.Connection, user_id: int) -> dict:
    row = conn.execute(f"SELECT {_COLUMNS} FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None:
        raise NotFoundError(f"User with id {user_id} does not exist")
    return dict(row)


def find_for_login(conn: sqlite3.Connection, username: str) -> dict | None:
    """The user of a username (any letter case) WITH the password hash: only for checking a password."""
    row = conn.execute("SELECT * FROM users WHERE username = ?", (username.strip(),)).fetchone()
    return dict(row) if row else None


# ---------------------------------------------------------------- writing


def _insert(conn: sqlite3.Connection, username, display_name, role, mobile, password_hash, one_time: bool) -> int:
    now = now_utc()
    with audit_operation(conn, "add_user"):
        try:
            return conn.execute(
                "INSERT INTO users (username, display_name, role, mobile, password_hash, must_change_password, "
                "password_expires_at, password_changed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (username, display_name, role, mobile, password_hash, int(one_time),
                 shift_moment(now, ONE_TIME_DAYS * 86400) if one_time else None, now),
            ).lastrowid
        except sqlite3.IntegrityError as exc:
            if "users.username" in str(exc):
                raise ConflictError(
                    "This username is taken", code=ErrorCode.USERNAME_TAKEN
                ) from None
            raise


def add_user(conn: sqlite3.Connection, username: str, display_name: str, role: str, mobile: str | None = None) -> tuple[int, str]:
    """A new user with a one-time password: (id, the password). It is shown once and cannot be read again."""
    fields = (_username(username), _display_name(display_name), _role(role), normalize_mobile(mobile))
    password = one_time_password()
    return _insert(conn, *fields, hash_password(password), one_time=True), password


def add_user_with_password(conn: sqlite3.Connection, username: str, display_name: str, role: str, password: str) -> int:
    """A new user who typed their own password (the command-line tool, for the first «مدیر»)."""
    fields = (_username(username), _display_name(display_name), _role(role), None)
    check_new_password(password, fields[0])
    return _insert(conn, *fields, hash_password(password), one_time=False)


@audited()
def update_user(conn: sqlite3.Connection, user_id: int, **changes) -> None:
    """Change `display_name`, `role`, `mobile` (None or blank clears it) or `is_active`; only the fields given.
    Deactivating ends the user's sessions; a new role counts from their next request."""
    user = get_user(conn, user_id)
    clean = {"display_name": _display_name, "role": _role, "mobile": normalize_mobile, "is_active": int}
    for field in changes:
        if field not in clean:
            raise ValidationError(f"Unknown field '{field}'", field=field)
    values = {field: clean[field](value) for field, value in changes.items()}
    after = {**user, **values}
    if user["role"] == MANAGER and user["is_active"] and not (after["role"] == MANAGER and after["is_active"]):
        others = conn.execute(
            "SELECT 1 FROM users WHERE role = ? AND is_active = 1 AND id <> ? LIMIT 1", (MANAGER, user_id)
        ).fetchone()
        if others is None:
            raise ConflictError("The last active manager cannot be deactivated or given another role", code=ErrorCode.LAST_MANAGER)
    if values:
        assignments = ", ".join(f"{column} = ?" for column in values)
        conn.execute(f"UPDATE users SET {assignments} WHERE id = ?", [*values.values(), user_id])
    if not after["is_active"]:
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))


def _store_password(conn: sqlite3.Connection, user_id: int, password_hash: str, operation: str, one_time: bool, keep: str | None) -> None:
    now = now_utc()
    with audit_operation(conn, operation):
        conn.execute(
            "UPDATE users SET password_hash = ?, must_change_password = ?, password_expires_at = ?, password_changed_at = ? "
            "WHERE id = ?",
            (password_hash, int(one_time), shift_moment(now, ONE_TIME_DAYS * 86400) if one_time else None, now, user_id),
        )
        conn.execute("DELETE FROM sessions WHERE user_id = ? AND token_hash IS NOT ?", (user_id, keep))


def reset_password(conn: sqlite3.Connection, user_id: int) -> str:
    """Give the user a new one-time password and end all their sessions. Returned once."""
    get_user(conn, user_id)
    password = one_time_password()
    _store_password(conn, user_id, hash_password(password), "reset_user_password", one_time=True, keep=None)
    return password


def set_password(conn: sqlite3.Connection, user_id: int, new_password: str, keep_session: str | None = None,
                 operation: str = "change_password") -> None:
    """Store a password the user chose, and end their other sessions (`keep_session`: the token hash of the one that stays).
    The caller has already made sure it is them (db/sessions.py `change_password`, or the command line)."""
    row = conn.execute("SELECT username, password_hash FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None:
        raise NotFoundError(f"User with id {user_id} does not exist")
    check_new_password(new_password, row["username"])
    if verify_password(new_password, row["password_hash"]):
        raise ValidationError(
            "The new password is the same as the old one", field="new_password", code=ErrorCode.PASSWORD_UNCHANGED
        )
    _store_password(conn, user_id, hash_password(new_password), operation, one_time=False, keep=keep_session)
