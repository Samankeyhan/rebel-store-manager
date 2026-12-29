"""Migration 018 (orders.ordered_at: the moment of the sale, for orders waiting for materials, accounting-rules section 25).
Run on a database built from 001-017: every order keeps every value and id, ordered_at is NULL on all of them, nothing
is logged, the audit triggers log the new column, and a new order stores ordered_at = order_date."""

import json
import shutil
from pathlib import Path

import pytest

from db.audit import stale_audit_tables
from db.connection import MIGRATIONS_DIR, get_connection, init_db
from db.orders import record_order
from tests.helpers import cat, sale_method, stocked_product


def _migrations_upto(folder: Path, last: str) -> Path:
    folder.mkdir()
    for path in MIGRATIONS_DIR.glob("*.sql"):
        if path.name[:3] <= last:
            shutil.copy(path, folder / path.name)
    return folder


@pytest.fixture
def db_at_017(tmp_path):
    db_path = str(tmp_path / "old.db")
    init_db(db_path, migrations_dir=_migrations_upto(tmp_path / "migrations_to_017", "017"))
    return db_path


def _fictional_orders(db_path):
    conn = get_connection(db_path)
    try:
        conn.execute("INSERT INTO payment_methods (name, settlement_rule) VALUES ('Fictional card', 'IMMEDIATE')")
        conn.execute("INSERT INTO orders (invoice_number, order_date, status, channel, payment_method_id, paid_date, "
                     "transaction_fee, notes) VALUES ('INV-000001', '2026-10-01 08:00:00', 'COMPLETED', 'WEBSITE', 1, "
                     "'2026-10-01', 150, 'first')")
        conn.execute("INSERT INTO orders (invoice_number, order_date, status, channel, void_reason, voided_at) "
                     "VALUES ('INV-000002', '2026-10-02 08:00:00', 'VOIDED', 'OTHER', 'twice', '2026-10-03 08:00:00')")
        conn.execute("INSERT INTO orders (invoice_number, status, channel, stock_committed) "
                     "VALUES ('INV-000003', 'DRAFT', 'IN_PERSON', 0)")
        conn.commit()
        return [dict(r) for r in conn.execute("SELECT * FROM orders ORDER BY id")]
    finally:
        conn.close()


LATER = ("order_discount_", "customer_phone", "customer_city", "customer_province", "sazito_")  # 021, 024


def test_the_upgrade_keeps_every_order_leaves_ordered_at_null_and_logs_nothing(db_at_017):
    before = _fictional_orders(db_at_017)
    conn = get_connection(db_at_017)
    audit_before = conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    seq_before = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = 'orders'").fetchone()[0]
    conn.close()

    init_db(db_at_017)  # applies 018

    conn = get_connection(db_at_017)
    try:
        after = [dict(r) for r in conn.execute("SELECT * FROM orders ORDER BY id")]
        assert [{k: v for k, v in row.items() if k != "ordered_at" and not k.startswith(LATER)} for row in after] == before
        assert all(row["ordered_at"] is None for row in after)
        assert [k for k in after[0] if not k.startswith(LATER)][-1] == "ordered_at"  # it came last (021 and 024 add more)
        assert conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == audit_before
        assert conn.execute("SELECT seq FROM sqlite_sequence WHERE name = 'orders'").fetchone()[0] == seq_before
        assert conn.execute("SELECT filename FROM schema_migrations ORDER BY id DESC LIMIT 1").fetchone()[0].startswith("024_")
        assert stale_audit_tables(conn) == []
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()


def test_a_new_order_stores_ordered_at_equal_to_order_date_and_the_audit_log_shows_it(test_db):
    product = stocked_product(test_db)
    order_id = record_order(test_db, "IN_PERSON", [{"product_id": product, "quantity": 1, "unit_price": 3000}],
                            packaging_kit_id=None, payment_method_id=sale_method(test_db), order_date="2026-11-02")
    row = test_db.execute("SELECT order_date, ordered_at FROM orders WHERE id = ?", (order_id,)).fetchone()
    assert row["ordered_at"] == row["order_date"] and row["ordered_at"] is not None
    inserted = test_db.execute("SELECT after_json FROM audit_log WHERE entity_type = 'orders' AND entity_id = ? "
                               "AND action = 'INSERT'", (str(order_id),)).fetchone()
    assert json.loads(inserted["after_json"])["ordered_at"] == row["ordered_at"]
    test_db.execute("UPDATE orders SET ordered_at = '2026-11-01 08:00:00' WHERE id = ?", (order_id,))
    changed = test_db.execute("SELECT before_json, after_json FROM audit_log WHERE entity_type = 'orders' AND entity_id = ? "
                              "AND action = 'UPDATE' ORDER BY id DESC", (str(order_id),)).fetchone()
    assert json.loads(changed["after_json"]) == {"ordered_at": "2026-11-01 08:00:00"}
    assert json.loads(changed["before_json"]) == {"ordered_at": row["ordered_at"]}
