"""Migration 020 (loans): the two tables with their audit triggers, the expense category «سود و کارمزد وام» and the settings row
that names it, an existing category of that name reused, and the update rehearsal taking those two rows as INFO and nothing else."""

import shutil
from pathlib import Path

import pytest

from db.audit import stale_audit_tables
from db.connection import MIGRATIONS_DIR, get_connection, init_db
from tools.update_app.invariants import collect, compare

NAME = "سود و کارمزد وام"


def _upto(folder: Path, last: str) -> Path:
    folder.mkdir()
    for path in MIGRATIONS_DIR.glob("*.sql"):
        if path.name[:3] <= last:
            shutil.copy(path, folder / path.name)
    return folder


@pytest.fixture
def db_at_019(tmp_path):
    path = str(tmp_path / "old.db")
    init_db(path, migrations_dir=_upto(tmp_path / "to_019", "019"))
    return path


def test_the_category_and_the_setting_are_made_and_the_audit_triggers_are_in_place(db_at_019):
    before = collect(db_at_019)
    init_db(db_at_019)
    conn = get_connection(db_at_019)
    try:
        assert conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == before["counts"]["audit_log"]  # no audit row
        category = conn.execute("SELECT id, name, is_active FROM expense_categories WHERE name = ?", (NAME,)).fetchall()
        assert len(category) == 1 and category[0]["is_active"] == 1
        assert conn.execute("SELECT value FROM settings WHERE key = 'loan_expense_category_id'").fetchone()[0] == str(category[0]["id"])
        assert stale_audit_tables(conn) == [] and conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("SELECT COUNT(*) FROM loans").fetchone()[0] == 0
    finally:
        conn.close()
    failures, info = compare(before, collect(db_at_019), ["020_loans.sql", "021_order_discount.sql", "022_users.sql", "023_material_units.sql", "024_sazito_orders.sql"])
    assert failures == []
    assert any("expense_categories" in line for line in info) and any("settings" in line for line in info)


def test_an_existing_category_of_that_name_is_reused(db_at_019):
    conn = get_connection(db_at_019)
    conn.execute("INSERT INTO expense_categories (name) VALUES (?)", (NAME,))
    conn.commit()
    existing = conn.execute("SELECT id FROM expense_categories WHERE name = ?", (NAME,)).fetchone()[0]
    conn.close()
    before = collect(db_at_019)
    init_db(db_at_019)
    conn = get_connection(db_at_019)
    try:
        assert conn.execute("SELECT COUNT(*) FROM expense_categories WHERE name = ?", (NAME,)).fetchone()[0] == 1
        assert conn.execute("SELECT value FROM settings WHERE key = 'loan_expense_category_id'").fetchone()[0] == str(existing)
    finally:
        conn.close()
    assert compare(before, collect(db_at_019), ["020_loans.sql", "021_order_discount.sql", "022_users.sql", "023_material_units.sql", "024_sazito_orders.sql"])[0] == []


def test_any_other_change_still_fails_the_rehearsal(db_at_019):
    before = collect(db_at_019)
    init_db(db_at_019)
    conn = get_connection(db_at_019)
    conn.execute("INSERT INTO expense_categories (name) VALUES ('Smuggled')")
    conn.commit()
    conn.close()
    failures, _ = compare(before, collect(db_at_019), ["020_loans.sql", "021_order_discount.sql", "022_users.sql", "023_material_units.sql", "024_sazito_orders.sql"])
    assert any("expense_categories" in line for line in failures)


def test_a_loan_and_a_payment_row_are_checked_by_the_database(tmp_path):
    path = str(tmp_path / "new.db")
    init_db(path)
    conn = get_connection(path)
    try:
        for sql in (
            "INSERT INTO loans (lender, received_day, principal, installment_count, installment_amount, first_due_day) "
            "VALUES ('x', '2026-12-01', 1000, 2, 400, '2026-12-10')",            # repays less than lent
            "INSERT INTO loans (lender, received_day, principal, upfront_fee, installment_count, installment_amount, first_due_day) "
            "VALUES ('x', '2026-12-01', 1000, 5, 2, 600, '2026-12-10')",         # a fee with no expense
        ):
            with pytest.raises(Exception):
                conn.execute(sql)
    finally:
        conn.close()
