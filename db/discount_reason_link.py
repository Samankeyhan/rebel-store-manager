"""One-off: link the old typed line reasons to their preset (docs/accounting-rules.md section 7), as the owner approved them.
Used ONLY by `python -m tools.link_discount_reasons`; no API route or screen calls it.
Migration 021 linked three exact texts; this links the other spellings in `APPROVED`, letter for letter. Only
`order_items.discount_reason_id` is written: the typed text stays in the row, no amount changes, so it works on closed days,
settled and voided orders too. Texts not in `APPROVED` and lines with no reason are left alone.
It runs once: the audit log tells that it ran (a second run is a ConflictError)."""

import sqlite3

from db.audit import audited
from db.connection import transaction
from db.errors import ConflictError, NotFoundError
from db.name_keys import find_existing_id
from db.orders import CONSIGNMENT_CHANNEL
from db.timeutil import local_day

OPERATION = "link_discount_reasons"

# Preset name -> the typed texts that mean it. A text that names two reasons goes to the one the owner chose.
APPROVED: dict[str, tuple[str, ...]] = {
    "خرید اول": ("first",),
    "بلک فرایدی": (
        "black friday", "black Friday", "Black friday",
        "black friday + first", "Black Friday + First", "first + black friday",
        "Black Friday and first", "Black Friday and First", "Black friday and First",
        "First and Black Friday", "first and black friday",
        "black friday و اعتبار", "black friday + اعتبار",
    ),
    "اعتبار": ("اعتبار استفاده شده.",),
}

# A line that has a typed reason and no preset. The price cut of a consignment sale is no customer discount.
_UNLINKED = """
    FROM order_items AS i JOIN orders AS o ON o.id = i.order_id
    WHERE i.discount_reason_id IS NULL AND TRIM(COALESCE(i.discount_reason, '')) <> '' AND o.channel <> ?
"""


def _refuse_second_run(conn: sqlite3.Connection) -> None:
    row = conn.execute("SELECT MIN(ts) FROM audit_log WHERE operation = ?", (OPERATION,)).fetchone()
    if row[0] is not None:
        raise ConflictError(f"The old discount reasons were already linked (on {row[0]} UTC); this runs only once")


def plan_link(conn: sqlite3.Connection) -> dict:
    """What `link_discount_reasons` would write (read-only): {changes: [{item_id, order_id, invoice_number, day, status,
    discount_amount, text, reason_id, reason}], left: [{text, lines}]}. Raises ConflictError when it already ran or nothing is
    left to link, NotFoundError when a preset it needs is not there under its name (renamed)."""
    _refuse_second_run(conn)
    targets: dict[str, tuple[int, str]] = {}
    for preset, texts in APPROVED.items():
        reason_id = find_existing_id(conn, "discount_reasons", preset)
        if reason_id is None:
            raise NotFoundError(f"There is no discount reason named '{preset}' (was it renamed?)")
        targets.update({text: (reason_id, preset) for text in texts})
    changes, left = [], {}
    for row in conn.execute(
        f"SELECT i.id AS item_id, i.order_id, o.invoice_number, o.order_date, o.status, i.discount_amount, i.discount_reason AS text "
        f"{_UNLINKED} ORDER BY i.id",
        (CONSIGNMENT_CHANNEL,),
    ):
        change = dict(row)
        change["day"] = local_day(change.pop("order_date"), conn).isoformat()
        if change["text"] in targets:
            change["reason_id"], change["reason"] = targets[change["text"]]
            changes.append(change)
        else:
            left[change["text"]] = left.get(change["text"], 0) + 1
    if not changes:
        raise ConflictError("There is no old discount reason left to link")
    return {"changes": changes, "left": [{"text": text, "lines": lines} for text, lines in sorted(left.items())]}


@audited(OPERATION)
def link_discount_reasons(conn: sqlite3.Connection) -> dict:
    """Link every line of `plan_link` to its preset, in one transaction and one audit operation. Returns the plan it wrote."""
    with transaction(conn):
        plan = plan_link(conn)
        for change in plan["changes"]:
            conn.execute("UPDATE order_items SET discount_reason_id = ? WHERE id = ?", (change["reason_id"], change["item_id"]))
    return plan


def rows_but_the_link(conn: sqlite3.Connection) -> dict[str, list[tuple]]:
    """Every order and order line without `discount_reason_id`: what linking must leave exactly as it was."""
    columns = [r["name"] for r in conn.execute("PRAGMA table_info(order_items)") if r["name"] != "discount_reason_id"]
    return {
        "orders": [tuple(r) for r in conn.execute("SELECT * FROM orders ORDER BY id")],
        "order_items": [tuple(r) for r in conn.execute(f"SELECT {', '.join(columns)} FROM order_items ORDER BY id")],
    }
