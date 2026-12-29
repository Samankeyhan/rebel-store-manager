"""Migration 022 (users, sessions, failed logins): no row and no figure changes, nothing is logged, nobody can log in yet."""

import shutil

import pytest

from db.audit import stale_audit_tables
from db.connection import MIGRATIONS_DIR, get_connection, init_db
from db.users import any_users
from tools.update_app.invariants import collect, compare

NEW_TABLES = {"users", "sessions", "login_failures"}
SAZITO_TABLES = {"sazito_orders", "sazito_variants", "sazito_discount_codes", "sazito_payment_types", "sazito_link"}  # 024


@pytest.fixture
def db_at_021(tmp_path):
    folder = tmp_path / "to_021"
    folder.mkdir()
    for path in MIGRATIONS_DIR.glob("*.sql"):
        if path.name[:3] <= "021":
            shutil.copy(path, folder / path.name)
    path = str(tmp_path / "old.db")
    init_db(path, migrations_dir=folder)
    conn = get_connection(path)
    conn.execute("INSERT INTO suppliers (name, name_key) VALUES ('Fictional Print Co', 'fictional print co')")
    conn.close()
    return path


def _everything(path):
    conn = get_connection(path)
    try:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
        return {t: [tuple(r) for r in conn.execute(f"SELECT * FROM {t}")] for t in tables if t != "schema_migrations"}
    finally:
        conn.close()


def test_the_upgrade_adds_three_empty_tables_and_changes_nothing_else(db_at_021):
    before, figures = _everything(db_at_021), collect(db_at_021)
    init_db(db_at_021)
    after = {t: rows for t, rows in _everything(db_at_021).items() if t not in SAZITO_TABLES}
    assert set(after) - set(before) == NEW_TABLES
    # 023 adds `cost_per` (1) to every material, the last column
    before["materials"] = [(*row, 1) for row in before["materials"]]
    assert {t: rows for t, rows in after.items() if t not in NEW_TABLES} == before
    assert all(after[t] == [] for t in NEW_TABLES)
    failures, _ = compare(figures, collect(db_at_021), ["022_users.sql", "023_material_units.sql", "024_sazito_orders.sql"])
    assert failures == []


def test_old_audit_rows_have_no_actor_and_the_triggers_are_fresh(db_at_021):
    init_db(db_at_021)
    conn = get_connection(db_at_021)
    try:
        assert stale_audit_tables(conn) == []
        assert {r[0] for r in conn.execute("SELECT actor FROM audit_log")} == {None}
        assert not any_users(conn)
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        plan = " ".join(r[3] for r in conn.execute("EXPLAIN QUERY PLAN SELECT * FROM audit_log WHERE actor = 'x' ORDER BY id DESC"))
        assert "idx_audit_log_actor" in plan
    finally:
        conn.close()
