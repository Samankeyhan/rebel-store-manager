"""Units (accounting-rules section 28): a shop that counts in ml and grams has the same money, to the Rial, as the same shop in litres
and kilograms; migration 023 turns the second into the first; `cost_per` in the formulas. Fictional data in temporary files only."""

from fractions import Fraction

import pytest

from db.adjustments import list_stock_adjustments
from db.audit import stale_audit_tables
from db.connection import get_connection, init_db
from db.costing import cost_per_sql, per_unit, per_unit_cost
from db.errors import ValidationError
from db.materials import add_material, correct_material_cost, get_low_stock_materials, get_material
from db.money_position import get_money_position
from db.reports import get_profit_and_loss, get_waste_report
from db.stock_value import stock_value_as_of
from tests.units_shop import INK, NEW_UNITS, before_023, contents, continue_trade, database, play
from tools.integrity_check.checks import run_checks
from tools.update_app.invariants import collect, compare

TODAY = "2030-01-01"


def reports(path) -> dict:
    conn = get_connection(path)
    try:
        return {
            "profit and loss": get_profit_and_loss(conn),
            "stock value": stock_value_as_of(conn, TODAY),
            "waste": [{key: value for key, value in row.items() if "cost" in key} for row in get_waste_report(conn)],
            "money position": get_money_position(conn),
            "low stock": [row["id"] for row in get_low_stock_materials(conn)],
        }
    finally:
        conn.close()


def old_database(tmp_path) -> str:
    path = tmp_path / "old.db"
    play(database(path), small=False)
    return before_023(path)


def problems(path) -> list[str]:
    conn = get_connection(path)
    try:
        number = conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0]
        return ["\n".join(r.render()) for r in run_checks(conn, number) if r.fails or r.error is not None]
    finally:
        conn.close()


def test_the_same_shop_in_litres_and_in_ml_has_the_same_money_to_the_rial(tmp_path):
    litres = play(database(tmp_path / "litres.db"), small=False, times=2)
    ml = play(database(tmp_path / "ml.db"), small=True, times=2)
    assert reports(litres) == reports(ml)
    left, right = contents(litres, small=False), contents(ml, small=True)
    for table in left:
        assert left[table] == right[table], table
    assert len(left["order_items"]) >= 6 and len(left["stock_movements"]) > 60
    assert problems(litres) == [] and problems(ml) == []


def test_a_shop_that_is_switched_in_the_middle_goes_on_with_the_same_money(tmp_path):
    ml = play(database(tmp_path / "ml.db"), small=True, times=2)
    switched = old_database(tmp_path)
    init_db(switched)
    continue_trade(switched, small=True)
    assert reports(switched) == reports(ml)
    left, right = contents(switched, small=True), contents(ml, small=True)
    for table in left:
        assert left[table] == right[table], table
    assert problems(switched) == []


@pytest.fixture
def old_shop(tmp_path):
    return old_database(tmp_path)


def test_migration_023_changes_units_and_no_money_and_logs_nothing(old_shop):
    def raw():
        conn = get_connection(old_shop)
        try:
            return {
                "stamps": [tuple(r) for r in conn.execute("SELECT id, updated_at FROM materials ORDER BY id")],
                "log": conn.execute("SELECT COUNT(*), MAX(id) FROM audit_log").fetchone()[0:2],
                "costs": [tuple(r) for r in conn.execute("SELECT id, unit_cost FROM materials ORDER BY id")],
            }
        finally:
            conn.close()

    figures, before, stored = collect(old_shop), reports(old_shop), raw()
    init_db(old_shop)
    failures, info = compare(figures, collect(old_shop), ["023_material_units.sql", "024_sazito_orders.sql"])
    assert failures == []
    assert any("material 23 is now counted in میلی‌لیتر (was لیتر)" in line for line in info)
    assert reports(old_shop) == before and raw() == stored
    conn = get_connection(old_shop)
    try:
        for material_id, unit in NEW_UNITS.items():
            row = get_material(conn, material_id)
            assert (row["unit"], row["cost_per"]) == (unit, 1000)
        assert {r["cost_per"] for r in conn.execute("SELECT cost_per FROM materials WHERE id NOT IN (16, 17, 23)")} == {1}
        assert conn.execute("SELECT quantity_needed FROM product_recipe WHERE material_id = 23 ORDER BY id LIMIT 1").fetchone()[0] == 0.5
        assert get_material(conn, INK)["current_stock"] == round(figures["materials"][INK]["current_stock"] * 1000, 6)
        assert stale_audit_tables(conn) == [] and conn.execute("PRAGMA foreign_key_check").fetchall() == []
        conn.execute("UPDATE materials SET min_stock = 5 WHERE id = 23")  # the triggers are back
        assert conn.execute("SELECT entity_type, entity_id FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()[0:2] == ("materials", "23")
    finally:
        conn.close()
    assert problems(old_shop) == []


@pytest.mark.parametrize("change, named", [
    ("UPDATE materials SET unit_cost = unit_cost + 1 WHERE id = 23", "materials.23.unit_cost"),
    ("UPDATE materials SET current_stock = current_stock + 0.001 WHERE id = 23", "materials.23.current_stock"),
    ("UPDATE materials SET unit = 'متر' WHERE id = 16", "materials.16.unit"),
    ("UPDATE materials SET current_stock = 1 WHERE name = 'Box'", "materials."),
    ("UPDATE product_recipe SET quantity_needed = 0.6 WHERE material_id = 23 AND quantity_needed = 0.5", "quantities.product_recipe:"),
    ("UPDATE stock_movements SET quantity_change = quantity_change / 1000 WHERE id = (SELECT MAX(id) FROM stock_movements WHERE item_type = 'MATERIAL' "
     "AND item_id = 16)", "quantities.stock_movements:"),
    ("UPDATE order_items SET unit_cost_at_time = unit_cost_at_time + 1 WHERE id = 1", "money.order_lines.1.unit_cost_at_time"),
])
def test_the_rehearsal_still_notices_anything_else(old_shop, change, named):
    figures = collect(old_shop)
    init_db(old_shop)
    conn = get_connection(old_shop)
    conn.execute(change)
    conn.close()
    failures, _ = compare(figures, collect(old_shop), ["023_material_units.sql", "024_sazito_orders.sql"])
    assert any(line.startswith(named) for line in failures), failures


def test_the_new_code_checks_a_database_before_the_migration(old_shop):
    """The update reads the shop's database with the new version's checks BEFORE it migrates a copy: not one may stumble over cost_per."""
    assert problems(old_shop) == []
    conn = get_connection(old_shop)
    try:
        assert {row["cost_per"] for row in list_stock_adjustments(conn)} == {1}
    finally:
        conn.close()


def test_a_material_that_is_not_as_expected_is_left_alone(tmp_path):
    """Another unit or another type under the same id: 023 does not touch it."""
    path = database(tmp_path / "other.db", through="022")
    conn = get_connection(path)
    conn.execute("INSERT INTO materials (id, name, name_key, type, unit, unit_cost, current_stock) VALUES (23, 'Paper', 'paper', 'STOCK', 'برگ', 500, 12)")
    conn.execute("INSERT INTO materials (id, name, name_key, type, unit, unit_cost) VALUES (16, 'Cutting', 'cutting', 'SERVICE', 'کیلوگرم', 700)")
    conn.close()
    figures = collect(path)
    init_db(path)
    assert compare(figures, collect(path), ["023_material_units.sql", "024_sazito_orders.sql"])[0] == []
    conn = get_connection(path)
    try:
        assert [tuple(r) for r in conn.execute("SELECT id, unit, current_stock, cost_per FROM materials ORDER BY id")] == [
            (16, "کیلوگرم", None, 1), (23, "برگ", 12, 1)]
    finally:
        conn.close()


def test_the_price_of_one_unit_is_exact_and_rounded_once():
    assert per_unit(123_453_698, 1000) == Fraction(123_453_698, 1000) and per_unit(7) == 7
    assert per_unit_cost(12_340_000, 100, 1000) == 123_400_000  # 100 ml for 1,234,000 Toman: 12,340 Toman a ml
    assert per_unit_cost(1, 3, 1000) == 333
    assert per_unit_cost(10, 4) == 2  # 2.5, half to even


def test_a_new_material_may_keep_its_cost_per_1000(test_db):
    ink = add_material(test_db, "Ink", "STOCK", 123_453_698, "میلی‌لیتر", initial_stock=68.5, cost_per=1000)
    assert get_material(test_db, ink)["cost_per"] == 1000
    assert stock_value_as_of(test_db, TODAY)["materials"]["value"] == 8_456_578  # 68.5 × 123,453.698
    correct_material_cost(test_db, ink, 100_000_000, 123_453_698)
    assert stock_value_as_of(test_db, TODAY)["materials"]["value"] == 6_850_000
    for bad in (0, 10, True, "1000", None):
        with pytest.raises(ValidationError) as refused:
            add_material(test_db, f"Bad {bad}", "STOCK", 5, "گرم", cost_per=bad)
        assert refused.value.field == "cost_per"
    with pytest.raises(ValidationError):  # a service has no stock and a price of its own
        add_material(test_db, "Service", "SERVICE", 5, "گرم", cost_per=1000)


def test_reading_a_database_before_the_migration(tmp_path):
    conn = get_connection(database(tmp_path / "old.db", through="022"))
    try:
        assert cost_per_sql(conn) == "1"
    finally:
        conn.close()
