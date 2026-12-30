"""Migration 024 (orders of the web shop): no row and no figure changes, nothing is logged, the known names are linked."""

import shutil
import sqlite3

import pytest

from db.audit import stale_audit_tables
from db.connection import MIGRATIONS_DIR, get_connection, init_db
from tools.update_app.invariants import collect, compare

NEW_COLUMNS = ("customer_phone", "customer_city", "customer_province", "sazito_order_number")
NEW_TABLES = {"sazito_orders", "sazito_variants", "sazito_discount_codes", "sazito_payment_types", "sazito_link"}


def _at_023(tmp_path, *statements):
    folder = tmp_path / "to_023"
    folder.mkdir()
    for path in MIGRATIONS_DIR.glob("*.sql"):
        if path.name[:3] <= "023":
            shutil.copy(path, folder / path.name)
    path = str(tmp_path / "old.db")
    init_db(path, migrations_dir=folder)
    conn = get_connection(path)
    conn.execute("INSERT INTO orders (invoice_number, order_date, status, channel, customer_name) "
                 "VALUES ('INV-000001', '2026-12-01 08:00:00', 'DRAFT', 'WEBSITE', 'Fictional')")
    for statement in statements:
        conn.execute(statement)
    conn.close()
    return path


def _everything(path):
    conn = get_connection(path)
    try:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
        return {t: [dict(r) for r in conn.execute(f"SELECT * FROM {t}")] for t in tables if t != "schema_migrations"}
    finally:
        conn.close()


def test_the_upgrade_changes_no_row_and_no_figure_and_logs_nothing(tmp_path):
    path = _at_023(tmp_path)
    before, figures = _everything(path), collect(path)
    init_db(path)
    after = _everything(path)
    assert set(after) - set(before) == NEW_TABLES
    assert all(row[column] is None for row in after["orders"] for column in NEW_COLUMNS)
    after["orders"] = [{k: v for k, v in row.items() if k not in NEW_COLUMNS} for row in after["orders"]]
    assert {t: rows for t, rows in after.items() if t not in NEW_TABLES} == before
    failures, _ = compare(figures, collect(path), ["024_sazito_orders.sql"])
    assert failures == []
    conn = get_connection(path)
    try:
        assert stale_audit_tables(conn) == [] and conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()


def test_the_names_of_the_real_shop_are_found(tmp_path):
    path = _at_023(
        tmp_path,
        "UPDATE discount_reasons SET name = 'خرید اول (First)' WHERE name = 'خرید اول'",
        "INSERT INTO payment_methods (id, name, settlement_rule) VALUES (41, 'دیجی پی', 'IMMEDIATE'), (42, 'زرین پال', 'IMMEDIATE')",
    )
    init_db(path)
    rows = _everything(path)
    reasons = {r["name"]: r["id"] for r in rows["discount_reasons"]}
    assert {r["code"]: r["reason_id"] for r in rows["sazito_discount_codes"]} == {
        "First": reasons["خرید اول (First)"], "First1": reasons["خرید اول (First)"], "test": None}
    assert {r["code"]: r["payment_method_id"] for r in rows["sazito_payment_types"]} == {
        "digipaypayment": 41, "zarinpalpayment": 42, "cardtocardpayment": None}
    link = rows["sazito_link"][0]
    assert (link["import_from"], link["credit_reason_id"], link["sale_suggestion_id"]) == (None, reasons["اعتبار"], reasons["بلک فرایدی"])
    assert "sale_reason_id" not in link  # no default reason for a sale price: Black Friday is only what the card offers


def test_the_database_keeps_one_live_order_per_number(test_db):
    insert = "INSERT INTO orders (status, channel, sazito_order_number, voided_at, void_reason) VALUES (?, ?, 'OR1', ?, ?)"
    test_db.execute(insert, ("VOIDED", "WEBSITE", "2026-12-20 10:00:00", "wrong"))
    test_db.execute(insert, ("PAID", "WEBSITE", None, None))
    for status, channel in (("PENDING", "WEBSITE"), ("PENDING", "IN_PERSON")):
        with pytest.raises(sqlite3.IntegrityError):
            test_db.execute(insert, (status, channel, None, None))


def test_the_database_refuses_a_row_that_contradicts_itself(test_db):
    test_db.execute("INSERT INTO sazito_orders (sazito_id, order_number, placed_at, sazito_status, snapshot, fingerprint, received_at, refreshed_at) "
                    "VALUES (1, 'OR1', '2026-12-20 10:00:00', 'started', '{}', 'f', 'x', 'x')")
    for change in ("state = 'CONFIRMED'", "state = 'IGNORED'", "ignore_reason = 'x'", "decided_at = 'x'", "is_linked = 1"):
        with pytest.raises(sqlite3.IntegrityError):
            test_db.execute(f"UPDATE sazito_orders SET {change} WHERE sazito_id = 1")
