"""Partners (owners/investors): name and contact, soft-deactivate (never deleted). Shares live in `db/partner_shares.py`;
`current_percentage` is a legacy column that nothing computes from."""

import contextlib
import sqlite3

from db.audit import audited
from db.connection import transaction
from db.errors import ConflictError, ErrorCode, NotFoundError, ValidationError
from db.name_keys import duplicate_guard
from db.names import name_key, stored_form


def _validate_percentage(percentage: float, field_name: str = "percentage") -> None:
    if percentage <= 0 or percentage > 100:
        raise ValidationError(
            f"{field_name} must be > 0 and <= 100, got {percentage}", field=field_name
        )


def _validate_name(name: str) -> str:
    stripped = stored_form(name)
    if not stripped:
        raise ValidationError("name is required and cannot be empty", field="name")
    return stripped


def _row_to_dict(row: sqlite3.Row) -> dict:
    return dict(row)


@audited()
def add_partner(
    conn: sqlite3.Connection,
    name: str,
    percentage: float,
    phone: str | None = None,
    email: str | None = None,
    notes: str | None = None,
) -> int:
    validated_name = _validate_name(name)
    _validate_percentage(percentage, "percentage")

    with duplicate_guard(conn, "partners", validated_name):
        with transaction(conn):
            cursor = conn.execute(
                """
                INSERT INTO partners (name, name_key, current_percentage, phone, email, notes)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (validated_name, name_key(validated_name), percentage, phone, email, notes),
            )
    return cursor.lastrowid


@audited()
def deactivate_partner(conn: sqlite3.Connection, partner_id: int) -> None:
    """Mark a partner inactive (a partner is never deleted). Refused while the share set in force this month, or a later
    one, still gives them a share (accounting-rules section 11): change the shares first."""
    from db.partner_shares import has_current_or_later_share  # imports this module

    partner = get_partner(conn, partner_id)
    if partner is None:
        raise NotFoundError(f"Partner with id {partner_id} does not exist")
    if has_current_or_later_share(conn, partner_id):
        raise ConflictError(
            f"Partner with id {partner_id} still has a share this month or later",
            code=ErrorCode.PARTNER_HAS_SHARE,
            details={"partner_id": partner_id},
        )

    with transaction(conn):
        conn.execute("UPDATE partners SET is_active = 0 WHERE id = ?", (partner_id,))


_EDITABLE = ("name", "phone", "notes")


@audited()
def update_partner(conn: sqlite3.Connection, partner_id: int, **fields) -> None:
    """Change a partner's name, phone or notes (only the fields given; a blank phone or notes is cleared). A rename
    keeps everything recorded against the partner, which is linked by id."""
    if get_partner(conn, partner_id) is None:
        raise NotFoundError(f"Partner with id {partner_id} does not exist")
    changes: dict = {}
    for field, value in fields.items():
        if field not in _EDITABLE:
            raise ValidationError(f"Unknown field '{field}'", field=field)
        if field == "name":
            changes["name"] = _validate_name(value or "")
            changes["name_key"] = name_key(changes["name"])
        else:
            changes[field] = (value or "").strip() or None
    if not changes:
        return
    guard = (
        duplicate_guard(conn, "partners", changes["name"], exclude_id=partner_id)
        if "name" in changes
        else contextlib.nullcontext()
    )
    with guard:
        with transaction(conn):
            assignments = ", ".join(f"{column} = ?" for column in changes)
            conn.execute(f"UPDATE partners SET {assignments} WHERE id = ?", [*changes.values(), partner_id])


@audited()
def reactivate_partner(conn: sqlite3.Connection, partner_id: int) -> None:
    """Make an inactive partner active again. It gives them no share: a new share set does that (section 11)."""
    if get_partner(conn, partner_id) is None:
        raise NotFoundError(f"Partner with id {partner_id} does not exist")
    with transaction(conn):
        conn.execute("UPDATE partners SET is_active = 1 WHERE id = ?", (partner_id,))


def list_partners(
    conn: sqlite3.Connection, active_only: bool = True
) -> list[dict]:
    if active_only:
        rows = conn.execute(
            "SELECT * FROM partners WHERE is_active = 1 ORDER BY name"
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM partners ORDER BY name").fetchall()
    return [_row_to_dict(row) for row in rows]


def get_partner(conn: sqlite3.Connection, partner_id: int) -> dict | None:
    row = conn.execute(
        "SELECT * FROM partners WHERE id = ?", (partner_id,)
    ).fetchone()
    return _row_to_dict(row) if row is not None else None


def get_active_percentage_total(conn: sqlite3.Connection) -> float:
    row = conn.execute(
        """
        SELECT COALESCE(SUM(current_percentage), 0) AS total
        FROM partners
        WHERE is_active = 1
        """
    ).fetchone()
    return float(row["total"])
