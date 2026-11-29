"""Consignees (docs/accounting-rules.md section 24): the people who take goods on consignment («امانت‌دار»), sell them and
pay the shop later. A consignee has a unique name (stored form and `name_key`, section 16), a default discount
(`default_discount_bps`, basis points off the retail price, 0..10000: 3000 = 30%), an optional phone and note, and is
active or not. The discount is only the default of a hand-over: each hand-over freezes its own (`db/consignments.py`).
A deactivated consignee keeps its history and can still return goods and pay, but takes no new hand-over
(CONSIGNEE_INACTIVE). There is no delete: a consignee that has hand-overs is referenced by them. The goods a consignee
holds, and what it owes, are read in `db/consignments.py`."""

import contextlib
import sqlite3

from db.audit import audited
from db.connection import transaction
from db.errors import NotFoundError, ValidationError
from db.name_keys import duplicate_guard
from db.names import name_key, stored_form

UPDATABLE_FIELDS = ("name", "default_discount_bps", "phone", "notes", "is_active")
MAX_BPS = 10000


def _validate_name(name) -> str:
    stripped = stored_form(name) if isinstance(name, str) else ""
    if not stripped:
        raise ValidationError("name is required and cannot be empty", field="name")
    return stripped


def check_bps(value, field: str) -> int:
    """A discount in basis points: an integer 0..10000 (not a bool)."""
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_BPS:
        raise ValidationError(f"{field} must be a whole number of basis points from 0 to {MAX_BPS}", field=field)
    return value


def _text(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


@audited()
def add_consignee(
    conn: sqlite3.Connection,
    name: str,
    default_discount_bps: int = 0,
    phone: str | None = None,
    notes: str | None = None,
) -> int:
    validated_name = _validate_name(name)
    bps = check_bps(default_discount_bps, "default_discount_bps")
    with duplicate_guard(conn, "consignees", validated_name):
        with transaction(conn):
            cursor = conn.execute(
                """
                INSERT INTO consignees (name, name_key, default_discount_bps, phone, notes)
                VALUES (?, ?, ?, ?, ?)
                """,
                (validated_name, name_key(validated_name), bps, _text(phone), _text(notes)),
            )
    return cursor.lastrowid


def list_consignees(conn: sqlite3.Connection, include_inactive: bool = False) -> list[dict]:
    where = "" if include_inactive else "WHERE is_active = 1"
    rows = conn.execute(f"SELECT * FROM consignees {where} ORDER BY name, id").fetchall()
    return [dict(row) for row in rows]


def get_consignee(conn: sqlite3.Connection, consignee_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM consignees WHERE id = ?", (consignee_id,)).fetchone()
    return dict(row) if row is not None else None


def require_consignee(conn: sqlite3.Connection, consignee_id: int) -> dict:
    consignee = get_consignee(conn, consignee_id)
    if consignee is None:
        raise NotFoundError(f"Consignee with id {consignee_id} does not exist")
    return consignee


@audited()
def update_consignee(conn: sqlite3.Connection, consignee_id: int, **fields) -> None:
    require_consignee(conn, consignee_id)

    updates: list[str] = []
    params: list = []
    new_name: str | None = None

    for field_name, value in fields.items():
        if field_name not in UPDATABLE_FIELDS:
            raise ValidationError(f"Unknown field '{field_name}'", field=field_name)
        if field_name == "name":
            value = _validate_name(value)
            new_name = value
            updates.append("name_key = ?")
            params.append(name_key(value))
        elif field_name == "default_discount_bps":
            value = check_bps(value, field_name)
        elif field_name == "is_active":
            if isinstance(value, bool):
                value = int(value)
            if value not in (0, 1):
                raise ValidationError("is_active must be 0 or 1", field="is_active")
        else:
            value = _text(value)
        updates.append(f"{field_name} = ?")
        params.append(value)

    if not updates:
        return

    params.append(consignee_id)
    guard = (
        duplicate_guard(conn, "consignees", new_name, exclude_id=consignee_id)
        if new_name is not None
        else contextlib.nullcontext()
    )
    with guard:
        with transaction(conn):
            conn.execute(f"UPDATE consignees SET {', '.join(updates)} WHERE id = ?", params)
