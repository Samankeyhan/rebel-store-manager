"""Migration 021 (order discount and discount reasons, accounting-rules section 7): every row and figure stays, only the three
exact old texts are linked to their preset, nothing is logged, and the update rehearsal sees no change."""

import shutil
from pathlib import Path

import pytest

from db.audit import stale_audit_tables
from db.connection import MIGRATIONS_DIR, get_connection, init_db
from tools.update_app.invariants import collect, compare

NEW_ORDER = ("order_discount_amount", "order_discount_bps", "order_discount_reason_id", "order_discount_reason")
NEW_LINE = ("order_discount_share", "discount_reason_id")
TEXTS = ["First", "first", "Black Friday", "black friday", "Black Friday ", "اعتبار", "اعتبار استفاده شده.", "first + black friday",
         None]


def _upto(folder: Path, last: str) -> Path:
    folder.mkdir()
    for path in MIGRATIONS_DIR.glob("*.sql"):
        if path.name[:3] <= last:
            shutil.copy(path, folder / path.name)
    return folder


@pytest.fixture
def db_at_020(tmp_path):
    """One order per old reason text (each line 1,000 off 10,000), written as schema 020 stores them."""
    path = str(tmp_path / "old.db")
    init_db(path, migrations_dir=_upto(tmp_path / "to_020", "020"))
    conn = get_connection(path)
    category = conn.execute("SELECT id FROM categories WHERE kind = 'PRODUCT' ORDER BY id").fetchone()[0]
    product = conn.execute(
        "INSERT INTO products (name, name_key, category, category_id, retail_price, wholesale_price, current_stock, unit_cost) "
        "VALUES ('Fictional LP', 'fictional lp', 'OTHER', ?, 100, 80, 0, 4000)", (category,)).lastrowid
    for number, text in enumerate(TEXTS, start=1):
        conn.execute(
            "INSERT INTO orders (invoice_number, order_date, ordered_at, status, channel, shipping_charge, stock_committed) "
            "VALUES (?, '2026-10-01 08:00:00', '2026-10-01 08:00:00', 'COMPLETED', 'WEBSITE', 500, 1)", (f"INV-{number:06d}",))
        conn.execute(
            "INSERT INTO order_items (order_id, product_id, quantity, list_price, discount_amount, discount_reason, unit_price, "
            "unit_cost_at_time) VALUES (?, ?, 1, 10000, 1000, ?, 9000, 4000)", (number, product, text))
    conn.commit()
    conn.close()
    return path


SAZITO_COLUMNS = ("customer_phone", "customer_city", "customer_province", "sazito_order_number")  # 024


def _rows(path, table, without=()):
    conn = get_connection(path)
    try:
        return [{k: r[k] for k in r.keys() if k not in without} for r in conn.execute(f"SELECT * FROM {table} ORDER BY id")]
    finally:
        conn.close()


def test_the_upgrade_keeps_every_row_and_figure_and_logs_nothing(db_at_020):
    before = collect(db_at_020)  # the new code reads the old schema
    orders, items, log = _rows(db_at_020, "orders"), _rows(db_at_020, "order_items"), _rows(db_at_020, "audit_log")
    init_db(db_at_020)
    assert _rows(db_at_020, "orders", (*NEW_ORDER, *SAZITO_COLUMNS)) == orders
    assert _rows(db_at_020, "order_items", NEW_LINE) == items  # the typed text stays too
    assert _rows(db_at_020, "audit_log") == log
    assert all(r["order_discount_amount"] == 0 and r["order_discount_bps"] is None for r in _rows(db_at_020, "orders"))
    assert all(r["order_discount_share"] == 0 for r in _rows(db_at_020, "order_items"))
    failures, info = compare(before, collect(db_at_020), ["021_order_discount.sql", "022_users.sql", "023_material_units.sql", "024_sazito_orders.sql"])
    assert failures == [] and any("discount_reasons" in line for line in info)


def test_only_the_three_exact_texts_are_linked(db_at_020):
    init_db(db_at_020)
    names = {r["id"]: r["name"] for r in _rows(db_at_020, "discount_reasons")}
    linked = {r["discount_reason"]: names.get(r["discount_reason_id"]) for r in _rows(db_at_020, "order_items")}
    assert linked == {**dict.fromkeys(TEXTS), "First": "خرید اول", "Black Friday": "بلک فرایدی", "اعتبار": "اعتبار"}


def test_the_presets_the_triggers_and_a_second_start(db_at_020):
    init_db(db_at_020)
    first = _rows(db_at_020, "discount_reasons")
    assert [r["name"] for r in first] == ["خرید اول", "بلک فرایدی", "اعتبار", "کد تخفیف", "مشتری ثابت"]
    assert all(r["name_key"] and r["is_active"] == 1 and r["updated_at"] is None for r in first)
    init_db(db_at_020)
    assert _rows(db_at_020, "discount_reasons") == first
    conn = get_connection(db_at_020)
    try:
        assert stale_audit_tables(conn) == []
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        conn.execute("UPDATE discount_reasons SET is_active = 0 WHERE id = 1")
        assert conn.execute("SELECT updated_at FROM discount_reasons WHERE id = 1").fetchone()[0] is not None
    finally:
        conn.close()
