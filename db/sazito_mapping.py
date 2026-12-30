"""What Sazito's products, discount codes and gateways are in this shop, and the settings of the import (accounting-rules section 29).
A variant, a code or a gateway gets its row when an order first brings it (`remember`), with nothing chosen (NULL): a product must
be chosen before an order with it can be confirmed; without a reason or a method the manager chooses on the order itself.
Several variants may be one product. `suggest_product` only proposes a product with the same name; nobody's order uses a guess."""

import sqlite3

from db.audit import audited
from db.connection import transaction
from db.discount_reasons import get_discount_reason
from db.errors import NotFoundError, ValidationError
from db.names import name_key
from db.payment_methods import get_payment_method
from db.products import get_product
from db.timeutil import normalize_record_date, now_utc

_UNSET = object()


def _same_name(text: str) -> str:
    """Letters and digits only: Sazito and the shop differ in spaces, dashes and brackets."""
    return "".join(ch for ch in name_key(text) if ch.isalnum())


def _products_by_name(conn: sqlite3.Connection) -> dict[str, list[int]]:
    found: dict[str, list[int]] = {}
    for row in conn.execute("SELECT id, name FROM products WHERE is_active = 1 ORDER BY id"):
        found.setdefault(_same_name(row["name"]), []).append(row["id"])
    return found


def suggest_product(title: str, by_name: dict[str, list[int]]) -> int | None:
    """The one active product with this name, None when there is none or more than one."""
    ids = by_name.get(_same_name(title), []) if _same_name(title) else []
    return ids[0] if len(ids) == 1 else None


def remember(conn: sqlite3.Connection, snapshot: dict) -> None:
    """Rows for the variants, codes and gateways of an order (inside the caller's audited operation). A renamed product keeps its choice."""
    for line in snapshot["lines"]:
        if line["variant_id"] is None:
            continue
        conn.execute(
            """
            INSERT INTO sazito_variants (variant_id, sazito_product_id, sku, title) VALUES (?, ?, ?, ?)
            ON CONFLICT (variant_id) DO UPDATE SET sazito_product_id = excluded.sazito_product_id, sku = excluded.sku, title = excluded.title
            WHERE (sazito_product_id, sku, title) IS NOT (excluded.sazito_product_id, excluded.sku, excluded.title)
            """,
            (line["variant_id"], line["sazito_product_id"], line["sku"], line["title"]),
        )
    for code in snapshot["codes"]:
        conn.execute("INSERT INTO sazito_discount_codes (code) VALUES (?) ON CONFLICT DO NOTHING", (code,))
    for payment in snapshot["payments"]:
        if payment["code"]:
            conn.execute(
                "INSERT INTO sazito_payment_types (code, title) VALUES (?, ?) ON CONFLICT DO NOTHING", (payment["code"], payment["title"])
            )


def list_variants(conn: sqlite3.Connection) -> list[dict]:
    """Every Sazito product met so far, the unmapped first, each with the product it is and, without one, a suggestion."""
    by_name = _products_by_name(conn)
    rows = conn.execute(
        """
        SELECT v.*, p.name AS product_name, p.is_active AS product_is_active
        FROM sazito_variants AS v LEFT JOIN products AS p ON p.id = v.product_id
        ORDER BY v.product_id IS NOT NULL, v.title, v.variant_id
        """
    )
    return [
        {**dict(row), "suggested_product_id": suggest_product(row["title"], by_name) if row["product_id"] is None else None}
        for row in rows
    ]


@audited()
def set_variant_products(conn: sqlite3.Connection, choices: list[dict]) -> None:
    """[{variant_id, product_id}]: all or nothing. product_id None takes the choice back. Orders already confirmed do not change."""
    with transaction(conn):
        for index, choice in enumerate(choices):
            product_id = choice["product_id"]
            if product_id is not None:
                product = get_product(conn, product_id)
                if product is None:
                    raise NotFoundError(f"Product with id {product_id} does not exist")
                if not product["is_active"]:
                    raise ValidationError(f"Product '{product['name']}' is not active", field=f"choices.{index}.product_id")
            changed = conn.execute(
                "UPDATE sazito_variants SET product_id = ? WHERE variant_id = ?", (product_id, choice["variant_id"])
            ).rowcount
            if not changed:
                raise NotFoundError(f"Sazito variant {choice['variant_id']} is not known")


def list_discount_codes(conn: sqlite3.Connection) -> list[dict]:
    return [dict(row) for row in conn.execute(
        """
        SELECT c.*, r.name AS reason_name FROM sazito_discount_codes AS c
        LEFT JOIN discount_reasons AS r ON r.id = c.reason_id ORDER BY c.reason_id IS NOT NULL, c.code
        """
    )]


@audited()
def set_discount_code(conn: sqlite3.Connection, code: str, reason_id: int | None) -> None:
    """reason_id None: the manager says what it is on every order that has it."""
    if reason_id is not None:
        get_discount_reason(conn, reason_id)
    with transaction(conn):
        if not conn.execute("UPDATE sazito_discount_codes SET reason_id = ? WHERE code = ?", (reason_id, code)).rowcount:
            raise NotFoundError(f"The discount code '{code}' is not known")


def list_payment_types(conn: sqlite3.Connection) -> list[dict]:
    return [dict(row) for row in conn.execute(
        """
        SELECT t.*, m.name AS payment_method_name FROM sazito_payment_types AS t
        LEFT JOIN payment_methods AS m ON m.id = t.payment_method_id ORDER BY t.payment_method_id IS NOT NULL, t.code
        """
    )]


@audited()
def set_payment_type(conn: sqlite3.Connection, code: str, payment_method_id: int | None) -> None:
    if payment_method_id is not None:
        get_payment_method(conn, payment_method_id)
    with transaction(conn):
        if not conn.execute(
            "UPDATE sazito_payment_types SET payment_method_id = ? WHERE code = ?", (payment_method_id, code)
        ).rowcount:
            raise NotFoundError(f"The payment type '{code}' is not known")


def get_link(conn: sqlite3.Connection) -> dict:
    return dict(conn.execute("SELECT * FROM sazito_link WHERE id = 1").fetchone())


@audited()
def set_link_settings(conn: sqlite3.Connection, import_from=_UNSET, credit_reason_id=_UNSET, sale_suggestion_id=_UNSET) -> None:
    """import_from: a local "YYYY-MM-DD HH:MM" (or a day, its midnight); orders placed before it are never taken, they were typed
    by hand. None = take nothing. credit_reason_id: what Sazito's credit is recorded as (None = the manager says).
    sale_suggestion_id: the reason the card offers for a sale price; nothing uses it by itself (None = no suggestion)."""
    updates = {}
    if import_from is not _UNSET:
        updates["import_from"] = None if import_from is None else normalize_record_date(import_from, conn)
    for column, reason_id in (("credit_reason_id", credit_reason_id), ("sale_suggestion_id", sale_suggestion_id)):
        if reason_id is not _UNSET:
            if reason_id is not None:
                get_discount_reason(conn, reason_id)
            updates[column] = reason_id
    if updates:
        with transaction(conn):
            conn.execute(f"UPDATE sazito_link SET {', '.join(f'{c} = ?' for c in updates)} WHERE id = 1", [*updates.values()])


@audited()
def note_webhook(conn: sqlite3.Connection) -> None:
    """Sazito's webhook came just now."""
    with transaction(conn):
        conn.execute("UPDATE sazito_link SET last_webhook_at = ? WHERE id = 1", (now_utc(),))


@audited()
def note_read(conn: sqlite3.Connection, error: str | None = None) -> None:
    """A read of Sazito ended just now: well (the last error is over), or with this error code."""
    with transaction(conn):
        if error is None:
            conn.execute("UPDATE sazito_link SET last_read_at = ?, last_error_at = NULL, last_error = NULL WHERE id = 1", (now_utc(),))
        else:
            conn.execute("UPDATE sazito_link SET last_error_at = ?, last_error = ? WHERE id = 1", (now_utc(), error))
