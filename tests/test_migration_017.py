"""Migration 017 (consignment: consignees, hand-overs and their lines, returns, consignee payments, orders rebuilt for the
CONSIGNMENT channel, links on order_items and stock_movements, the CON counter). Run on a database built from 001-016 with
fictional rows: every order, line and movement keeps every value and id, the AUTOINCREMENT marks survive, nothing is
logged, the new constraints and indexes are there, and the audit triggers match db/audit.py."""

import shutil
import sqlite3
from pathlib import Path

import pytest

from db.audit import stale_audit_tables
from db.connection import MIGRATIONS_DIR, get_connection, init_db

NEW_TABLES = (
    "consignees", "consignments", "consignment_lines", "consignment_returns", "consignee_payments",
    "consignee_payment_allocations",
)


def _migrations_upto(folder: Path, last: str) -> Path:
    folder.mkdir()
    for path in MIGRATIONS_DIR.glob("*.sql"):
        if path.name[:3] <= last:
            shutil.copy(path, folder / path.name)
    return folder


@pytest.fixture
def db_at_016(tmp_path):
    db_path = str(tmp_path / "old.db")
    init_db(db_path, migrations_dir=_migrations_upto(tmp_path / "migrations_to_016", "016"))
    return db_path


def _add_fictional_rows(db_path: str) -> None:
    conn = get_connection(db_path)
    try:
        conn.execute("INSERT INTO products (name, category, category_id, retail_price, wholesale_price, current_stock, unit_cost) "
                     "VALUES ('Fictional LP', 'OTHER', (SELECT id FROM categories WHERE kind = 'PRODUCT' ORDER BY id LIMIT 1), "
                     "30000, 20000, 7, 9000)")
        conn.execute("INSERT INTO payment_methods (name, settlement_rule) VALUES ('Fictional card', 'IMMEDIATE')")
        # 1 paid sale, 2 a voided one, 3 its replacement, 4 deleted again (the AUTOINCREMENT mark stays at 4)
        conn.execute("INSERT INTO orders (invoice_number, order_date, status, channel, customer_name, payment_method_id, paid_date, "
                     "transaction_fee, notes) VALUES ('INV-000001', '2026-10-01 08:00:00', 'COMPLETED', 'WEBSITE', 'Fictional', 1, "
                     "'2026-10-01', 150, 'first')")
        conn.execute("INSERT INTO orders (invoice_number, order_date, status, channel, void_reason, voided_at) "
                     "VALUES ('INV-000002', '2026-10-02 08:00:00', 'VOIDED', 'OTHER', 'entered twice', '2026-10-03 08:00:00')")
        conn.execute("INSERT INTO orders (invoice_number, order_date, status, channel, replaces_order_id, packaging_cost, postage_cost) "
                     "VALUES ('INV-000003', '2026-10-02 09:00:00', 'PENDING', 'OTHER', 2, 20, 30)")
        conn.execute("INSERT INTO orders (invoice_number, status, channel) VALUES ('INV-000004', 'DRAFT', 'IN_PERSON')")
        conn.execute("DELETE FROM orders WHERE id = 4")
        conn.execute("INSERT INTO order_items (order_id, product_id, quantity, list_price, discount_amount, discount_reason, "
                     "unit_price, unit_cost_at_time) VALUES (1, 1, 2, 60000, 6000, 'friend', 27000, 9000)")
        conn.execute("INSERT INTO order_items (order_id, product_id, quantity, list_price, unit_price, unit_cost_at_time) "
                     "VALUES (3, 1, 1, 30000, 30000, 9000)")
        conn.execute("INSERT INTO stock_movements (item_type, item_id, quantity_change, reason, reference_order_id, unit_cost_at_time) "
                     "VALUES ('PRODUCT', 1, -2, 'SALE', 1, 9000)")
        conn.execute("INSERT INTO stock_movements (item_type, item_id, quantity_change, reason, notes) "
                     "VALUES ('PRODUCT', 1, 9, 'ADJUSTMENT', 'opening')")
        conn.commit()
    finally:
        conn.close()


def _snapshot(db_path: str) -> dict:
    conn = get_connection(db_path)
    try:
        snap = {name: [dict(r) for r in conn.execute(f"SELECT * FROM {name} ORDER BY {key}")]
                for name, key in (("orders", "id"), ("order_items", "id"), ("stock_movements", "id"), ("counters", "name"),
                                  ("products", "id"), ("payment_methods", "id"), ("settings", "key"),
                                  ("channel_settings", "channel"))}
        snap["settings"] = [r for r in snap["settings"] if r["key"] != "loan_expense_category_id"]  # seeded by 020
        snap["seq"] = {r["name"]: r["seq"] for r in conn.execute("SELECT name, seq FROM sqlite_sequence")}
        snap["audit_log"] = conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
        return snap
    finally:
        conn.close()


# 021 (its own test covers them)
DISCOUNT_COLUMNS = ("order_discount_amount", "order_discount_bps", "order_discount_reason_id", "order_discount_reason")


# 024 (its own test covers them)
SAZITO_COLUMNS = ("customer_phone", "customer_city", "customer_province", "sazito_order_number")


def _without(rows: list[dict], *columns) -> list[dict]:
    return [{k: v for k, v in row.items() if k not in columns} for row in rows]


def test_the_upgrade_keeps_every_row_and_id_and_logs_nothing(db_at_016):
    _add_fictional_rows(db_at_016)
    before = _snapshot(db_at_016)
    assert before["seq"]["orders"] == 4 and len(before["orders"]) == 3

    init_db(db_at_016)  # applies 017
    after = _snapshot(db_at_016)

    assert _without(after["orders"], "consignee_id", "ordered_at", *DISCOUNT_COLUMNS, *SAZITO_COLUMNS) == before["orders"]
    assert all(row["consignee_id"] is None for row in after["orders"])
    assert _without(after["order_items"], "consignment_line_id", "order_discount_share", "discount_reason_id") == before["order_items"]
    assert _without(after["stock_movements"], "reference_consignment_id") == before["stock_movements"]
    for name in ("products", "payment_methods", "settings", "channel_settings"):
        assert _without(after[name], "name_key") == _without(before[name], "name_key"), name  # init_db fills name_key
    assert after["counters"] == before["counters"]  # the CON counter is created by the first hand-over
    # the AUTOINCREMENT mark of orders survives the rebuild: a deleted id is never reused
    assert after["seq"]["orders"] == before["seq"]["orders"] == 4
    assert {k: v for k, v in after["seq"].items() if k in before["seq"] and k != "schema_migrations"} == {
        k: v for k, v in before["seq"].items() if k != "schema_migrations"}
    assert after["audit_log"] == before["audit_log"]

    conn = get_connection(db_at_016)
    try:
        assert conn.execute("SELECT MAX(filename) FROM schema_migrations").fetchone()[0] == "024_sazito_orders.sql"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert stale_audit_tables(conn) == []
        for table in NEW_TABLES:
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
        new_id = conn.execute("INSERT INTO orders (status, channel) VALUES ('DRAFT', 'IN_PERSON')").lastrowid
        assert new_id == 5
    finally:
        conn.close()


def test_the_upgrade_of_an_empty_database_is_clean(tmp_path):
    db_path = str(tmp_path / "empty.db")
    init_db(db_path, migrations_dir=_migrations_upto(tmp_path / "to_016", "016"))
    init_db(db_path)
    conn = get_connection(db_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM counters WHERE name = 'CON'").fetchone()[0] == 0
        assert stale_audit_tables(conn) == []
    finally:
        conn.close()


def test_indexes_and_triggers_of_orders_come_back_as_they_were(db_at_016):
    conn = sqlite3.connect(db_at_016)
    old = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE tbl_name = 'orders'")}
    conn.close()
    init_db(db_at_016)
    conn = sqlite3.connect(db_at_016)
    new = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE tbl_name = 'orders'")}
    conn.close()
    assert new == old | {"idx_orders_consignee", "ux_orders_sazito_order_number"}  # 017, 024
    assert {"trg_audit_orders_ins", "trg_audit_orders_upd", "trg_audit_orders_del", "ux_orders_replaces_order_id"} <= new


@pytest.fixture
def upgraded(db_at_016):
    init_db(db_at_016)
    conn = get_connection(db_at_016)
    conn.execute("INSERT INTO consignees (name, name_key, default_discount_bps) VALUES ('Fictional', 'fictional', 3000)")
    conn.execute("INSERT INTO payment_methods (name, settlement_rule) VALUES ('Fictional card', 'IMMEDIATE')")
    conn.execute("INSERT INTO products (name, category, category_id, retail_price, wholesale_price, current_stock, unit_cost) "
                 "VALUES ('Fictional LP', 'OTHER', (SELECT id FROM categories WHERE kind = 'PRODUCT' ORDER BY id LIMIT 1), "
                 "30000, 20000, 7, 9000)")
    conn.commit()
    yield conn
    conn.close()


def _refused(conn, sql, params=()):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(sql, params)


def test_a_consignment_order_needs_a_consignee_and_has_no_payment_side(upgraded):
    conn = upgraded
    ok = conn.execute("INSERT INTO orders (status, channel, consignee_id) VALUES ('PENDING', 'CONSIGNMENT', 1)").lastrowid
    assert ok
    conn.execute("UPDATE orders SET status = 'VOIDED', void_reason = 'x', voided_at = '2026-10-01 00:00:00' WHERE id = ?", (ok,))
    _refused(conn, "INSERT INTO orders (status, channel) VALUES ('PENDING', 'CONSIGNMENT')")  # no consignee
    _refused(conn, "INSERT INTO orders (status, channel, consignee_id) VALUES ('PENDING', 'WEBSITE', 1)")  # not a consignment
    for column, value in (("transaction_fee", 1), ("shipping_charge", 1), ("postage_cost", 1), ("packaging_cost", 1),
                          ("paid_date", "'2026-10-01'")):
        _refused(conn, f"INSERT INTO orders (status, channel, consignee_id, {column}) VALUES ('PENDING', 'CONSIGNMENT', 1, {value})")
    for status in ("PAID", "COMPLETED", "DRAFT", "CANCELLED", "REFUNDED"):
        _refused(conn, "INSERT INTO orders (status, channel, consignee_id) VALUES (?, 'CONSIGNMENT', 1)", (status,))
    _refused(conn, "INSERT INTO orders (status, channel, consignee_id, payment_method_id) "
                   "VALUES ('PENDING', 'CONSIGNMENT', 1, 1)")
    _refused(conn, "INSERT INTO orders (status, channel) VALUES ('PENDING', 'NOWHERE')")  # the channel list is still closed


def test_consignee_hand_over_line_and_return_constraints(upgraded):
    conn = upgraded
    _refused(conn, "INSERT INTO consignees (name, name_key) VALUES ('Other', 'fictional')")  # name_key is unique
    conn.execute("INSERT INTO consignees (name, name_key) VALUES ('NoKey 1', NULL)")
    conn.execute("INSERT INTO consignees (name, name_key) VALUES ('NoKey 2', NULL)")  # NULL keys do not collide
    _refused(conn, "INSERT INTO consignees (name) VALUES ('   ')")
    _refused(conn, "INSERT INTO consignees (name, default_discount_bps) VALUES ('Too much', 10001)")
    _refused(conn, "INSERT INTO consignees (name, default_discount_bps) VALUES ('Negative', -1)")

    conn.execute("INSERT INTO consignments (consignment_number, consignee_id, discount_bps) VALUES ('CON-000001', 1, 3000)")
    _refused(conn, "INSERT INTO consignments (consignment_number, consignee_id, discount_bps) VALUES ('CON-000001', 1, 3000)")
    _refused(conn, "INSERT INTO consignments (consignment_number, consignee_id, discount_bps) VALUES ('CON-000002', 1, 10001)")
    _refused(conn, "INSERT INTO consignments (consignment_number, consignee_id, discount_bps, status) "
                   "VALUES ('CON-000003', 1, 0, 'CANCELLED')")  # cancelled needs its moment and reason
    _refused(conn, "INSERT INTO consignments (consignment_number, consignee_id, discount_bps, status, cancelled_at, cancel_reason) "
                   "VALUES ('CON-000003', 1, 0, 'CANCELLED', '2026-10-01 00:00:00', '  ')")
    conn.execute("INSERT INTO consignments (consignment_number, consignee_id, discount_bps, status, cancelled_at, cancel_reason) "
                 "VALUES ('CON-000003', 1, 0, 'CANCELLED', '2026-10-01 00:00:00', 'mistake')")

    line = "INSERT INTO consignment_lines (consignment_id, product_id, quantity, list_unit_price, unit_price, unit_cost, made_quantity) " \
           "VALUES (1, 1, ?, 30000, 21000, 9000, ?)"
    _refused(conn, line, (0, 0))
    _refused(conn, line, (3, 4))  # more made than handed over
    _refused(conn, line, (3, -1))
    conn.execute(line, (3, 1))
    _refused(conn, line, (3, 0))  # one line per product and hand-over
    _refused(conn, "INSERT INTO consignment_lines (consignment_id, product_id, quantity, list_unit_price, unit_price, unit_cost) "
                   "VALUES (1, 1, 1, 30000, -1, 9000)")

    movement = conn.execute("INSERT INTO stock_movements (item_type, item_id, quantity_change, reason, reference_consignment_id) "
                            "VALUES ('PRODUCT', 1, 1, 'RETURN', 1)").lastrowid
    conn.execute("INSERT INTO consignment_returns (consignment_line_id, return_date, quantity, stock_movement_id) "
                 "VALUES (1, '2026-10-02 00:00:00', 1, ?)", (movement,))
    _refused(conn, "INSERT INTO consignment_returns (consignment_line_id, return_date, quantity, stock_movement_id) "
                   "VALUES (1, '2026-10-02 00:00:00', 1, ?)", (movement,))  # one movement, one return
    _refused(conn, "INSERT INTO consignment_returns (consignment_line_id, return_date, quantity, stock_movement_id) "
                   "VALUES (1, '2026-10-02 00:00:00', 0, ?)", (movement + 1,))


def test_consignee_payments_and_allocations_constraints(upgraded):
    conn = upgraded
    pay = "INSERT INTO consignee_payments (consignee_id, payment_date, amount, method) VALUES (1, '2026-10-05', ?, ?)"
    _refused(conn, pay, (0, "CASH"))
    _refused(conn, pay, (100, "BITCOIN"))
    payment = conn.execute(pay, (100, "CARD")).lastrowid
    order_id = conn.execute("INSERT INTO orders (status, channel, consignee_id) VALUES ('PENDING', 'CONSIGNMENT', 1)").lastrowid
    alloc = "INSERT INTO consignee_payment_allocations (payment_id, order_id, amount) VALUES (?, ?, ?)"
    _refused(conn, alloc, (payment, order_id, 0))
    conn.execute(alloc, (payment, order_id, 60))
    _refused(conn, alloc, (payment, order_id, 40))  # one allocation per payment and order
    conn.execute("UPDATE consignee_payments SET note = 'late' WHERE id = ?", (payment,))
    assert conn.execute("SELECT updated_at FROM consignee_payments WHERE id = ?", (payment,)).fetchone()[0] is not None
    conn.execute("DELETE FROM consignee_payments WHERE id = ?", (payment,))
    assert conn.execute("SELECT COUNT(*) FROM consignee_payment_allocations").fetchone()[0] == 0  # ON DELETE CASCADE


def test_the_new_tables_are_audited_and_updated_at_follows_business_columns(upgraded):
    conn = upgraded
    conn.execute("UPDATE consignees SET phone = '0900' WHERE id = 1")
    assert conn.execute("SELECT updated_at FROM consignees WHERE id = 1").fetchone()[0] is not None
    conn.execute("UPDATE consignees SET name_key = 'renamed key' WHERE id = 1")  # name_key alone is not an edit
    rows = conn.execute("SELECT entity_type, action FROM audit_log WHERE entity_type = 'consignees' ORDER BY id").fetchall()
    assert [tuple(r) for r in rows][0] == ("consignees", "INSERT")
    assert ("consignees", "UPDATE") in [tuple(r) for r in rows]
    # the new columns are logged
    conn.execute("INSERT INTO consignments (consignment_number, consignee_id, discount_bps) VALUES ('CON-000001', 1, 3000)")
    conn.execute("INSERT INTO stock_movements (item_type, item_id, quantity_change, reason, reference_consignment_id) "
                 "VALUES ('PRODUCT', 1, -1, 'SALE', 1)")
    logged = conn.execute("SELECT after_json FROM audit_log WHERE entity_type = 'stock_movements' ORDER BY id DESC LIMIT 1").fetchone()[0]
    assert '"reference_consignment_id":1' in logged.replace(" ", "")


def test_orders_can_be_listed_and_read_on_a_database_that_is_not_migrated_yet(db_at_016):
    """The update rehearsal reads the figures BEFORE it migrates, with this code: the order list and detail must not need
    migration 017's tables unless the order is a consignment sale."""
    from db.orders import get_order, list_orders

    _add_fictional_rows(db_at_016)
    conn = get_connection(db_at_016)
    try:
        rows = list_orders(conn, include_voided=True)
        assert [r["id"] for r in rows] == [3, 2, 1]
        assert all(r["consignment_payment"] is None for r in rows)
        assert get_order(conn, 1)["order"]["consignment_payment"] is None
    finally:
        conn.close()
