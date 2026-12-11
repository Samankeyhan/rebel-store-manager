"""Shared test helpers (plain functions; fixtures live in conftest.py)."""

import sqlite3

from db.constants import LEGACY_PRODUCT_CATEGORIES
from db.distributions import compute_share_amounts
from db.partners import list_partners
from db.payment_methods import add_payment_method
from db.products import add_product
from db.reports import get_profit_and_loss

SALE_METHOD_NAME = "Test cash"


def sale_method(conn: sqlite3.Connection) -> int:
    """Id of an active zero-fee IMMEDIATE payment method for tests that only need *a* method on a sale
    (a new order always has one). Created once per database; nothing else in the shop depends on it."""
    row = conn.execute("SELECT id FROM payment_methods WHERE name = ?", (SALE_METHOD_NAME,)).fetchone()
    return row["id"] if row else add_payment_method(conn, SALE_METHOD_NAME, "IMMEDIATE")


def api_sale_method(client) -> int:
    """`sale_method` over HTTP, for API tests that have a client and no connection."""
    for method in client.get("/payment-methods").json():
        if method["name"] == SALE_METHOD_NAME:
            return method["id"]
    created = client.post("/payment-methods", json={"name": SALE_METHOD_NAME, "settlement_rule": "IMMEDIATE"})
    assert created.status_code == 201, created.text
    return created.json()["id"]


def make_legacy_no_method(conn: sqlite3.Connection, order_id: int) -> int:
    """Turn an order into one recorded before the payment-method rule: no method and so no expected
    settlement date (the state `record_order` left when no method was given). A new order can no longer be
    recorded that way, so a test that needs such a legacy order records it with a method and calls this."""
    conn.execute(
        "UPDATE orders SET payment_method_id = NULL, expected_settlement_date = NULL WHERE id = ?", (order_id,)
    )
    return order_id


def cat(conn: sqlite3.Connection, code: str = "OTHER") -> int:
    """Id of the top-level PRODUCT category migration 005 seeded for a legacy code."""
    row = conn.execute(
        "SELECT id FROM categories WHERE kind = 'PRODUCT' AND parent_id IS NULL AND name = ?",
        (LEGACY_PRODUCT_CATEGORIES[code],),
    ).fetchone()
    return row["id"]


def stocked_product(
    conn: sqlite3.Connection, name: str = "Test LP", stock: int = 100, unit_cost: int = 500
) -> int:
    """An active VINYL product with stock and a unit cost, ready to sell."""
    product_id = add_product(conn, name, cat(conn, "VINYL"), 3000, 2000)
    conn.execute(
        "UPDATE products SET current_stock = ?, unit_cost = ? WHERE id = ?",
        (stock, unit_cost, product_id),
    )
    conn.commit()
    return product_id


def old_payout(conn: sqlite3.Connection, period_start: str, period_end: str, total: int,
               distribution_date: str = "2026-01-01 20:30:00") -> int:
    """An old profit payout as migration 019 leaves it: the distribution and its shares (history, split by the active
    partners' percentages), one withdrawal per share above 0 and one closing of the period. Returns the distribution id."""
    partners = list_partners(conn, active_only=True)
    shares = compute_share_amounts(partners, total)
    snapshot = get_profit_and_loss(conn, period_start, period_end)["net_profit"]
    distribution_id = conn.execute(
        "INSERT INTO profit_distributions (distribution_date, period_start, period_end, total_profit_available, "
        "total_amount_distributed) VALUES (?, ?, ?, ?, ?)",
        (distribution_date, period_start, period_end, snapshot, total),
    ).lastrowid
    for share in shares:
        share_id = conn.execute(
            "INSERT INTO distribution_shares (distribution_id, partner_id, percentage_at_time, amount) VALUES (?, ?, ?, ?)",
            (distribution_id, share["partner_id"], share["percentage_at_time"], share["amount"]),
        ).lastrowid
        if share["amount"] > 0:
            conn.execute(
                "INSERT INTO partner_movements (partner_id, kind, amount, movement_date, distribution_share_id) "
                "VALUES (?, 'WITHDRAWAL', ?, ?, ?)",
                (share["partner_id"], share["amount"], distribution_date, share_id),
            )
    conn.execute(
        "INSERT INTO period_closings (period_start, period_end, closed_at, net_profit_at_closing, distribution_id) "
        "VALUES (?, ?, ?, ?, ?)",
        (period_start, period_end, distribution_date, snapshot, distribution_id),
    )
    conn.commit()
    return distribution_id
