"""Discount reasons («دلایل تخفیف», docs/accounting-rules.md section 7): one managed list of presets for line and order
discounts. Add, rename, deactivate, reactivate; never deleted. Names are unique by `name_key` (section 16).
A discount carries a preset's id, or a typed text, or neither. The id is the authority: the name shown is the preset's name
now (`reason_names`), so a rename shows everywhere; a typed text next to an id (rows linked by migration 021) is only history.
`resolve_reason` turns a request into (id, text): a typed text with the same key as a preset becomes that preset; an inactive
preset is DISCOUNT_REASON_INACTIVE for a new discount, while a row that already has it keeps it."""

import contextlib
import sqlite3

from db.audit import audited
from db.connection import transaction
from db.errors import ErrorCode, NotFoundError, ValidationError
from db.name_keys import duplicate_guard, find_existing_id
from db.names import name_key, stored_form

MAX_REASON_LENGTH = 500


def _validate_name(name) -> str:
    stripped = stored_form(name) if isinstance(name, str) else ""
    if not stripped:
        raise ValidationError("name is required and cannot be empty", field="name")
    if len(stripped) > MAX_REASON_LENGTH:
        raise ValidationError(f"name must be at most {MAX_REASON_LENGTH} characters", field="name")
    return stripped


@audited()
def add_discount_reason(conn: sqlite3.Connection, name: str) -> int:
    validated = _validate_name(name)
    with duplicate_guard(conn, "discount_reasons", validated):
        with transaction(conn):
            cursor = conn.execute(
                "INSERT INTO discount_reasons (name, name_key) VALUES (?, ?)", (validated, name_key(validated))
            )
    return cursor.lastrowid


def list_discount_reasons(conn: sqlite3.Connection, include_inactive: bool = False) -> list[dict]:
    """In the order they were made, so the presets keep their place in the picker."""
    where = "" if include_inactive else "WHERE is_active = 1"
    return [dict(row) for row in conn.execute(f"SELECT * FROM discount_reasons {where} ORDER BY id")]


def get_discount_reason(conn: sqlite3.Connection, reason_id: int) -> dict:
    row = conn.execute("SELECT * FROM discount_reasons WHERE id = ?", (reason_id,)).fetchone()
    if row is None:
        raise NotFoundError(f"Discount reason with id {reason_id} does not exist")
    return dict(row)


@audited()
def update_discount_reason(conn: sqlite3.Connection, reason_id: int, name: str | None = None, is_active: int | None = None) -> None:
    """Rename it, or (de)activate it; None = unchanged."""
    get_discount_reason(conn, reason_id)
    updates: dict = {}
    if name is not None:
        validated = _validate_name(name)
        updates.update(name=validated, name_key=name_key(validated))
    if is_active is not None:
        if is_active not in (0, 1):
            raise ValidationError("is_active must be 0 or 1", field="is_active")
        updates["is_active"] = int(is_active)
    if not updates:
        return
    guard = (
        duplicate_guard(conn, "discount_reasons", updates["name"], exclude_id=reason_id)
        if "name" in updates else contextlib.nullcontext()
    )
    with guard:
        with transaction(conn):
            conn.execute(
                f"UPDATE discount_reasons SET {', '.join(f'{column} = ?' for column in updates)} WHERE id = ?",
                [*updates.values(), reason_id],
            )


def reason_names(conn: sqlite3.Connection) -> dict[int, str]:
    """id -> name of every preset; empty on a database before migration 021."""
    exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'discount_reasons'").fetchone()
    return {row["id"]: row["name"] for row in conn.execute("SELECT id, name FROM discount_reasons")} if exists else {}


def clean_reason_text(value, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValidationError(f"{field} must be text", field=field)
    text = value.strip()
    if len(text) > MAX_REASON_LENGTH:
        raise ValidationError(f"{field} must be at most {MAX_REASON_LENGTH} characters", field=field)
    return text or None


def resolve_reason(
    conn: sqlite3.Connection, reason_id, text, prefix: str, name: str, kept: tuple = (None, None)
) -> tuple[int | None, str | None]:
    """(preset id, typed text) to store. `prefix`.`name`_id / `prefix`.`name` are the request's fields (for errors); `kept` is
    the (id, text) the row holds now: sent again, it stays exactly as it is."""
    id_field, text_field = f"{prefix}.{name}_id" if prefix else f"{name}_id", f"{prefix}.{name}" if prefix else name
    text = clean_reason_text(text, text_field)
    if reason_id is not None:
        if text is not None:
            raise ValidationError("Give a preset reason or a typed one, not both", field=text_field)
        if isinstance(reason_id, bool) or not isinstance(reason_id, int):
            raise ValidationError(f"{id_field} must be an integer", field=id_field)
    elif text is None:
        return None, None
    elif kept[0] is None and text == (kept[1] or "").strip():
        return kept
    else:
        reason_id = find_existing_id(conn, "discount_reasons", text)
        if reason_id is None:
            return None, text
    if reason_id == kept[0]:
        return kept
    row = conn.execute("SELECT id, name, is_active FROM discount_reasons WHERE id = ?", (reason_id,)).fetchone()
    if row is None:
        raise ValidationError(
            f"Discount reason with id {reason_id} does not exist", field=id_field,
            code=ErrorCode.DISCOUNT_REASON_NOT_FOUND, details={"discount_reason_id": reason_id},
        )
    if not row["is_active"]:
        raise ValidationError(
            f"Discount reason '{row['name']}' is not active", field=id_field,
            code=ErrorCode.DISCOUNT_REASON_INACTIVE,
            details={"discount_reason_id": reason_id, "discount_reason_name": row["name"]},
        )
    return reason_id, None
