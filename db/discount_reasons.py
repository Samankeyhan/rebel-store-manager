"""Discount reasons («دلایل تخفیف», docs/accounting-rules.md section 7): one managed list of presets for line and order
discounts. Add, rename, deactivate, reactivate; never deleted. Names are unique by `name_key` (section 16).
A discount carries a preset's id, or a typed text, or neither. The id is the authority: the name shown is the preset's name
now (`reason_names`), so a rename shows everywhere; a typed text next to an id (rows linked by migration 021) is only history.
A rename first links the discounts typed with the old name before the preset existed (`_link_typed`), so they stay with it.
A preset may have a default ({amount} or {percent_bps}): only what the sale form fills in when it is picked, never applied here.
`resolve_reason` turns a request into (id, text): a typed text with the same key as a preset becomes that preset; an inactive
preset is DISCOUNT_REASON_INACTIVE for a new discount, while a row that already has it keeps it."""

import contextlib
import sqlite3

from db.audit import audited
from db.connection import transaction
from db.costing import check_money
from db.errors import ErrorCode, NotFoundError, ValidationError
from db.name_keys import duplicate_guard, find_existing_id
from db.names import name_key, stored_form

MAX_REASON_LENGTH = 500
MAX_BPS = 10000
_UNSET = object()
_DEFAULT = "default_discount"


def _validate_name(name) -> str:
    stripped = stored_form(name) if isinstance(name, str) else ""
    if not stripped:
        raise ValidationError("name is required and cannot be empty", field="name")
    if len(stripped) > MAX_REASON_LENGTH:
        raise ValidationError(f"name must be at most {MAX_REASON_LENGTH} characters", field="name")
    return stripped


def _validate_default(value) -> dict:
    """The columns of a default discount: {amount} (Rial, over 0) or {percent_bps} (1..10000), exactly one; None = no default."""
    if value is None:
        return {"default_amount": None, "default_bps": None}
    if not isinstance(value, dict):
        raise ValidationError(f"{_DEFAULT} must be an object", field=_DEFAULT)
    unknown = [key for key in value if key not in ("amount", "percent_bps")]
    if unknown:
        raise ValidationError(f"Unknown field '{unknown[0]}'", field=f"{_DEFAULT}.{unknown[0]}")
    amount, bps = value.get("amount"), value.get("percent_bps")
    if (amount is None) == (bps is None):
        raise ValidationError("Give the default discount as an amount or as a percent", field=_DEFAULT)
    key, number, top = ("amount", amount, None) if bps is None else ("percent_bps", bps, MAX_BPS)
    field = f"{_DEFAULT}.{key}"
    if isinstance(number, bool) or not isinstance(number, int):
        raise ValidationError(f"{field} must be an integer", field=field)
    if top is None:
        check_money(number, field)
    if number < 1 or (top is not None and number > top):
        raise ValidationError(f"{field} must be from 1{f' to {top}' if top else ''}, got {number}", field=field)
    return {"default_amount": amount, "default_bps": bps}


def _view(row: sqlite3.Row) -> dict:
    """A row as readers get it: the two default columns as one `default_discount` {amount, percent_bps}, None = no default."""
    view = dict(row)
    amount, bps = view.pop("default_amount"), view.pop("default_bps")
    view["default_discount"] = None if amount is None and bps is None else {"amount": amount, "percent_bps": bps}
    return view


@audited()
def add_discount_reason(conn: sqlite3.Connection, name: str, default_discount: dict | None = None) -> int:
    validated, default = _validate_name(name), _validate_default(default_discount)
    with duplicate_guard(conn, "discount_reasons", validated):
        with transaction(conn):
            cursor = conn.execute(
                "INSERT INTO discount_reasons (name, name_key, default_amount, default_bps) VALUES (?, ?, ?, ?)",
                (validated, name_key(validated), default["default_amount"], default["default_bps"]),
            )
    return cursor.lastrowid


def list_discount_reasons(conn: sqlite3.Connection, include_inactive: bool = False) -> list[dict]:
    """In the order they were made, so the presets keep their place in the picker."""
    where = "" if include_inactive else "WHERE is_active = 1"
    return [_view(row) for row in conn.execute(f"SELECT * FROM discount_reasons {where} ORDER BY id")]


def get_discount_reason(conn: sqlite3.Connection, reason_id: int) -> dict:
    row = conn.execute("SELECT * FROM discount_reasons WHERE id = ?", (reason_id,)).fetchone()
    if row is None:
        raise NotFoundError(f"Discount reason with id {reason_id} does not exist")
    return _view(row)


def _link_typed(conn: sqlite3.Connection, reason_id: int, name: str) -> None:
    """Give the preset's id to the customer discounts that only carry its name `name` as a typed text (typed before the preset
    existed; the reports count them under it by that name). No amount changes, so closed days and settled orders are included."""
    key = name_key(name)
    for table, id_column, text_column in (
        ("order_items", "discount_reason_id", "discount_reason"),
        ("orders", "order_discount_reason_id", "order_discount_reason"),
    ):
        channel = "(SELECT channel FROM orders WHERE orders.id = order_items.order_id)" if table == "order_items" else "channel"
        rows = conn.execute(
            f"SELECT id, {text_column} AS text FROM {table} WHERE {id_column} IS NULL AND {text_column} IS NOT NULL "
            f"AND {channel} <> 'CONSIGNMENT'"
        ).fetchall()
        # an order's discount names a preset or holds a text, never both; a line keeps its text beside the id, as history
        clear = f", {text_column} = NULL" if table == "orders" else ""
        conn.executemany(
            f"UPDATE {table} SET {id_column} = ?{clear} WHERE id = ?",
            [(reason_id, row["id"]) for row in rows if row["text"].strip() and name_key(row["text"]) == key],
        )


@audited()
def update_discount_reason(
    conn: sqlite3.Connection, reason_id: int, name: str | None = None, is_active: int | None = None, default_discount=_UNSET
) -> None:
    """Rename it, (de)activate it, or set its default. None = unchanged, but default_discount=None clears the default."""
    old_name = get_discount_reason(conn, reason_id)["name"]
    updates: dict = {}
    if name is not None:
        validated = _validate_name(name)
        updates.update(name=validated, name_key=name_key(validated))
    if is_active is not None:
        if is_active not in (0, 1):
            raise ValidationError("is_active must be 0 or 1", field="is_active")
        updates["is_active"] = int(is_active)
    if default_discount is not _UNSET:
        updates.update(_validate_default(default_discount))
    if not updates:
        return
    guard = (
        duplicate_guard(conn, "discount_reasons", updates["name"], exclude_id=reason_id)
        if "name" in updates else contextlib.nullcontext()
    )
    with guard:
        with transaction(conn):
            if "name" in updates and updates["name_key"] != name_key(old_name):
                _link_typed(conn, reason_id, old_name)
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
