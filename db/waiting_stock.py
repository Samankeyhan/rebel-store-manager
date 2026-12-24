"""Stock that orders waiting for materials still need (accounting-rules section 25, «stock wanted by waiting orders»).

Nothing is reserved. Instead, a write that takes stock and would leave an older waiting order shorter than before is
refused (409 STOCK_WANTED_BY_WAITING, listing those orders) until the caller says to take it anyway
(`taking_waiting_stock`; the API's `X-Take-Waiting-Stock` header). The other answer, for a sale or an edit, is to record
it as waiting too (`may_wait` says whether that is allowed).

Every public function that can take stock is decorated `@keeps_waiting_stock`. Only the outermost one judges, on the
stock before and after the whole operation, so a give-back and a take inside one operation count once."""

import contextlib
import functools
import sqlite3
from contextvars import ContextVar

from db.connection import transaction
from db.errors import ConflictError, ErrorCode, InsufficientStockError

_TAKE = ContextVar("take_waiting_stock", default=False)
_INSIDE = ContextVar("inside_waiting_guard", default=False)
_EPS = 1e-9


@contextlib.contextmanager
def taking_waiting_stock(allowed: bool = True):
    """Inside this block (when `allowed`) stock that waiting orders need may be taken."""
    token = _TAKE.set(bool(allowed))
    try:
        yield
    finally:
        _TAKE.reset(token)


def _waiting(conn: sqlite3.Connection, ignore) -> list[sqlite3.Row]:
    """The waiting orders, oldest first."""
    rows = conn.execute(
        "SELECT id, invoice_number, packaging_kit_id, order_date FROM orders "
        "WHERE status IN ('PENDING', 'PAID') AND stock_committed = 0 ORDER BY order_date, id"
    ).fetchall()
    return [row for row in rows if row["id"] not in ignore]


def _stock(conn: sqlite3.Connection) -> dict[tuple[str, int], float]:
    rows = conn.execute(
        "SELECT 'PRODUCT', id, current_stock FROM products UNION ALL "
        "SELECT 'MATERIAL', id, current_stock FROM materials WHERE current_stock IS NOT NULL"
    )
    return {(row[0], row[1]): row[2] for row in rows}


def judge(conn: sqlite3.Connection, write, ignore=frozenset()) -> tuple[object, list[dict]]:
    """Run `write()` and return (its result, the waiting orders it left shorter): [{order_id, invoice_number,
    items: [{item_type, item_id, item_name, unit, needed, missing}]}], oldest first. Empty when it took no stock.
    An operation that books waiting orders («ساخت و ارسال») only answers to the ones older than the youngest it booked.
    `ignore`: order ids that do not count as waiting (the sale being tried)."""
    from db.awaiting import shortages_in_turn  # db.awaiting imports db.orders, which imports this module

    waiting = _waiting(conn, ignore)
    if not waiting:
        return write(), []
    stock_before = _stock(conn)
    before = shortages_in_turn(conn, waiting)
    result = write()
    if not any(left < stock_before.get(key, left) - _EPS for key, left in _stock(conn).items()):
        return result, []

    still = _waiting(conn, ignore)
    after = shortages_in_turn(conn, still)
    still_ids = {row["id"] for row in still}
    booked = [
        (row["order_date"], row["id"]) for row in waiting
        if row["id"] not in still_ids
        and conn.execute("SELECT stock_committed FROM orders WHERE id = ?", (row["id"],)).fetchone()[0]
    ]
    worse = []
    for row in still:
        if booked and (row["order_date"], row["id"]) > max(booked):
            continue
        had = before.get(row["id"], {})
        items = [
            {
                "item_type": s["item_type"], "item_id": s["item_id"], "item_name": s["item_name"], "unit": s["unit"],
                "needed": s["needed"], "missing": min(s["missing"], s["needed"]),
            }
            for key, s in after.get(row["id"], {}).items()
            if s["missing"] > had.get(key, {}).get("missing", 0) + _EPS
        ]
        if items:
            worse.append({"order_id": row["id"], "invoice_number": row["invoice_number"], "items": items})
    return result, worse


def may_wait(conn: sqlite3.Connection, order_id: int, commit) -> bool:
    """Whether the uncommitted order `order_id` has a reason to wait: committing it now (`commit()`, tried in a savepoint
    that is rolled back) is short of stock, or would leave an older waiting order shorter."""
    conn.execute("SAVEPOINT may_wait")
    try:
        _, orders = judge(conn, commit, ignore={order_id})
        return bool(orders)
    except InsufficientStockError:
        return True
    finally:
        conn.execute("ROLLBACK TO may_wait")
        conn.execute("RELEASE may_wait")


def keeps_waiting_stock(func):
    """Refuse (and undo) a write that takes stock older waiting orders need, unless `taking_waiting_stock` is on."""

    @functools.wraps(func)
    def wrapper(conn, *args, **kwargs):
        if _INSIDE.get() or _TAKE.get():
            return func(conn, *args, **kwargs)
        token = _INSIDE.set(True)
        try:
            with transaction(conn):
                result, orders = judge(conn, lambda: func(conn, *args, **kwargs))
                if orders:
                    numbers = ", ".join(o["invoice_number"] or f"#{o['order_id']}" for o in orders)
                    raise ConflictError(
                        f"Orders waiting for materials still need this stock: {numbers}; nothing was changed.",
                        code=ErrorCode.STOCK_WANTED_BY_WAITING,
                        details={"orders": orders},
                    )
                return result
        finally:
            _INSIDE.reset(token)

    return wrapper
