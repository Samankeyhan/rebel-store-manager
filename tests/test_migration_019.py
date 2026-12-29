"""Migration 019 (partner money): the old payouts become withdrawals and closings and the first share set is made, without
changing what is available to distribute, and without audit rows. Run on a database built from 001-018."""

import shutil
from pathlib import Path

import pytest

from db.audit import stale_audit_tables
from db.connection import MIGRATIONS_DIR, get_connection, init_db
from db.distributions import get_distributable_by_month, get_undistributed_profit
from db.partner_balances import get_partner_balances
from db.partner_shares import load_share_sets
from tools.integrity_check.checks import run_checks
from tools.update_app.invariants import collect, compare


def _migrations_upto(folder: Path, last: str) -> Path:
    folder.mkdir()
    for path in MIGRATIONS_DIR.glob("*.sql"):
        if path.name[:3] <= last:
            shutil.copy(path, folder / path.name)
    return folder


@pytest.fixture
def db_at_018(tmp_path):
    db_path = str(tmp_path / "old.db")
    init_db(db_path, migrations_dir=_migrations_upto(tmp_path / "migrations_to_018", "018"))
    return db_path


def _fictional_payout(db_path, percentages=(35, 35, 30), total=60_000):
    conn = get_connection(db_path)
    try:
        for index, percentage in enumerate(percentages):
            conn.execute("INSERT INTO partners (name, current_percentage) VALUES (?, ?)", (f"Fictional {index}", percentage))
        conn.execute("INSERT INTO expense_categories (name) VALUES ('Fictional')")
        conn.execute("INSERT INTO expenses (expense_category_id, amount, expense_date) VALUES (1, 5, '2026-03-25 08:00:00')")
        conn.execute("INSERT INTO profit_distributions (distribution_date, period_start, period_end, total_profit_available, "
                     "total_amount_distributed, notes) VALUES ('2026-11-14 20:30:00', '2026-03-21', '2026-11-18', 99000, ?, 'one')",
                     (total,))
        for partner_id, percentage in enumerate(percentages, start=1):
            conn.execute("INSERT INTO distribution_shares (distribution_id, partner_id, percentage_at_time, amount) "
                         "VALUES (1, ?, ?, ?)", (partner_id, percentage, total * percentage // 100))
    finally:
        conn.close()


def test_the_payout_becomes_withdrawals_a_closing_and_a_share_set(db_at_018):
    _fictional_payout(db_at_018)
    before = collect(db_at_018)
    conn = get_connection(db_at_018)
    audit_before = conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    undistributed = conn.execute("SELECT -60000 - 5").fetchone()[0]
    conn.close()

    init_db(db_at_018)  # applies 019

    conn = get_connection(db_at_018)
    try:
        movements = [tuple(r) for r in conn.execute(
            "SELECT partner_id, kind, amount, movement_date, note, distribution_share_id FROM partner_movements ORDER BY id")]
        assert movements == [
            (1, "WITHDRAWAL", 21_000, "2026-11-14 20:30:00", "one", 1),
            (2, "WITHDRAWAL", 21_000, "2026-11-14 20:30:00", "one", 2),
            (3, "WITHDRAWAL", 18_000, "2026-11-14 20:30:00", "one", 3),
        ]
        closing = dict(conn.execute("SELECT * FROM period_closings").fetchone())
        assert (closing["period_start"], closing["period_end"], closing["net_profit_at_closing"],
                closing["distributable_at_closing"], closing["distribution_id"], closing["closed_at"]) == (
            "2026-03-21", "2026-11-18", 99_000, None, 1, "2026-11-14 20:30:00")
        (share_set,) = load_share_sets(conn)
        assert share_set["effective_from"].isoformat() == "2026-03-21"
        assert [(x["partner_id"], x["basis_points"]) for x in share_set["lines"]] == [(1, 3500), (2, 3500), (3, 3000)]
        assert conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == audit_before
        assert conn.execute("SELECT COUNT(*) FROM profit_distributions").fetchone()[0] == 1  # history stays
        assert conn.execute("SELECT COUNT(*) FROM distribution_shares").fetchone()[0] == 3
        assert stale_audit_tables(conn) == [] and conn.execute("PRAGMA foreign_key_check").fetchall() == []
        # what is available is the same: all profit minus what was taken
        report = get_distributable_by_month(conn)["total"]
        assert report["paid_out"] == 60_000 and report["available"] == report["distributable_profit"] - 60_000
        assert get_undistributed_profit(conn, "2027-01-01") == undistributed
        balances = get_partner_balances(conn)
        assert [p["withdrawn"] for p in balances["partners"]] == [21_000, 21_000, 18_000]
        assert balances["total"]["balance"] == balances["available"]
        results = {r.key: r for r in run_checks(conn, 19)}
        assert results["g"].status == "PASS" and results["p"].status == "PASS", (results["g"].fails, results["p"].fails)
    finally:
        conn.close()

    failures, _ = compare(before, collect(db_at_018), ["019_partner_money.sql", "020_loans.sql", "021_order_discount.sql", "022_users.sql", "023_material_units.sql", "024_sazito_orders.sql"])
    assert failures == []


def test_percentages_that_do_not_sum_to_100_make_no_share_set(db_at_018):
    _fictional_payout(db_at_018, percentages=(35, 35, 20))
    init_db(db_at_018)
    conn = get_connection(db_at_018)
    try:
        assert load_share_sets(conn) == []
        assert conn.execute("SELECT COUNT(*) FROM partner_movements").fetchone()[0] == 3
    finally:
        conn.close()


def test_a_shop_with_no_payout_migrates_to_empty_tables(db_at_018):
    init_db(db_at_018)
    conn = get_connection(db_at_018)
    try:
        for table in ("partner_share_sets", "partner_share_lines", "partner_movements", "period_closings", "bank_balances"):
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
    finally:
        conn.close()


def test_every_check_runs_on_a_database_from_before_the_migration(db_at_018):
    """The update tool checks the old database with the new code: no check may need a table of 019."""
    _fictional_payout(db_at_018)
    conn = get_connection(db_at_018)
    try:
        results = run_checks(conn, 18)
        assert [(r.key, r.error) for r in results if r.error] == []
        assert {"o", "p"} <= {r.key for r in results if r.skipped}
    finally:
        conn.close()

