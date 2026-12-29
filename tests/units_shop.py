"""One fictional shop, played with ink, shrink wrap and bags counted in litres and kilograms or in ml and grams (accounting-rules
section 28). Every amount below is written in ml / grams; `Shop.q` turns it into what that shop types. The three materials have the
ids migration 023 changes."""

import shutil
import sqlite3

from db.adjustments import record_stock_adjustment, update_waste
from db.awaiting import fulfil_orders
from db.connection import MIGRATIONS_DIR, get_connection, init_db
from db.consignees import add_consignee
from db.consignments import cancel_handover, get_handover, record_consignment_return, record_consignment_sale, record_handover
from db.materials import add_material
from db.order_edits import edit_order
from db.order_voids import void_order
from db.orders import record_order
from db.packaging import add_kit_item, create_kit
from db.production import run_production_batch
from db.products import add_product
from db.purchase_cancel import cancel_purchase
from db.purchases import record_purchase
from db.recipes import add_recipe_item
from db.returns import process_return
from db.stocktake import apply_stocktake
from tests.helpers import cat, sale_method

INK, WRAP, BAG = 23, 16, 17
OLD_UNITS = {INK: "لیتر", WRAP: "کیلوگرم", BAG: "کیلوگرم"}
NEW_UNITS = {INK: "میلی‌لیتر", WRAP: "گرم", BAG: "گرم"}
# stock (ml / g), minimum, cost of a litre / a kilogram in Rial: chosen so that nothing divides evenly
STOCKS = {INK: (900.5, 100, 123_453_698), WRAP: (3_836, 250, 11_695_111), BAG: (2_206, None, 18_999_999)}
# what a money amount is not: the columns that hold a quantity of a material
QUANTITY_COLUMNS = {"current_stock", "min_stock", "quantity_needed", "quantity", "quantity_change", "quantity_used", "quantity_bought"}


def database(path, through: str = "999") -> str:
    """A new database with the migrations up to and including number `through`."""
    folder = path.with_suffix(".migrations")
    folder.mkdir()
    for file in MIGRATIONS_DIR.glob("*.sql"):
        if file.name[:3] <= through:
            shutil.copy(file, folder / file.name)
    init_db(str(path), migrations_dir=folder)
    return str(path)


class Shop:
    def __init__(self, conn: sqlite3.Connection, small: bool):
        """`small`: this shop counts in ml and grams. Its costs are then the price of 1000, the same number as per litre."""
        self.conn, self.small = conn, small
        columns = {r["name"] for r in conn.execute("PRAGMA table_info(materials)")}
        for material_id, (stock, minimum, cost) in STOCKS.items():
            values = {"id": material_id, "name": f"Material {material_id}", "name_key": f"material {material_id}", "type": "STOCK", "unit_cost": cost,
                      "unit": (NEW_UNITS if small else OLD_UNITS)[material_id], "current_stock": 0}
            if minimum is not None:
                values["min_stock"] = self.q(minimum)
            if "cost_per" in columns:
                values["cost_per"] = 1000 if small else 1
            conn.execute(f"INSERT INTO materials ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})", list(values.values()))
            record_stock_adjustment(conn, "MATERIAL", material_id, self.q(stock), "ADJUSTMENT", unit_cost=cost)
        self.box = self._plain_material("Box", 7_300, 500)
        self.print_job = self._plain_material("Printing", 41_111, None)
        self.method = sale_method(conn)
        self.cd = add_product(conn, "Fictional CD", cat(conn, "VINYL"), 900_000, 700_000, made_to_order=True)
        self.poster = add_product(conn, "Fictional Poster", cat(conn, "VINYL"), 500_000, 400_000)
        for product, material, amount, basis in (
            (self.cd, INK, 0.5, "PER_UNIT"), (self.cd, WRAP, 3.3, "PER_UNIT"),
            (self.poster, INK, 7, "PER_UNIT"), (self.poster, WRAP, 12.7, "PER_BATCH"),
        ):
            add_recipe_item(conn, product, material, self.q(amount), basis)
        add_recipe_item(conn, self.cd, self.box, 1)
        add_recipe_item(conn, self.cd, self.print_job, 1)
        self.kit = create_kit(conn, "Fictional kit")
        add_kit_item(conn, self.kit, BAG, self.q(11.3))
        add_kit_item(conn, self.kit, self.box, 1)
        self.consignee = add_consignee(conn, "Fictional Records", 2000)

    def _plain_material(self, name: str, cost: int, stock) -> int:
        if stock is None:
            return self.conn.execute("INSERT INTO materials (name, name_key, type, unit, unit_cost) VALUES (?, ?, 'SERVICE', 'عدد', ?)", (name, name.lower(), cost)).lastrowid
        material = self.conn.execute(
            "INSERT INTO materials (name, name_key, type, unit, unit_cost, current_stock) VALUES (?, ?, 'STOCK', 'عدد', ?, 0)", (name, name.lower(), cost)).lastrowid
        record_stock_adjustment(self.conn, "MATERIAL", material, stock, "ADJUSTMENT", unit_cost=cost)
        return material

    def q(self, small_amount) -> float:
        """An amount in ml / grams, as this shop types it."""
        if self.small:
            return small_amount
        from db.costing import exact_quantity

        return float(exact_quantity(small_amount) / 1000)

    def sell(self, product, quantity, **more):
        more = {"packaging_kit_id": self.kit, "payment_method_id": self.method, "order_date": "2026-11-05", **more}
        return record_order(self.conn, "WEBSITE", [{"product_id": product, "quantity": quantity, "unit_price": 800_000}], **more)

    def trade(self) -> None:
        """Everything that moves a material or freezes its cost, once."""
        conn, q = self.conn, self.q
        mistake = record_purchase(conn, [{"kind": "MATERIAL", "item_id": INK, "quantity_bought": q(50), "total_paid": 9_999_999}])
        cancel_purchase(conn, mistake, "typed twice", with_payments=True)
        record_purchase(conn, [
            {"kind": "MATERIAL", "item_id": INK, "quantity_bought": q(100), "total_paid": 12_340_000},
            {"kind": "MATERIAL", "item_id": WRAP, "quantity_bought": q(777), "total_paid": 9_100_001},
        ])
        run_production_batch(conn, self.cd, 7)
        run_production_batch(conn, self.poster, 9)
        kept, voided, returned = self.sell(self.cd, 9), self.sell(self.cd, 3), self.sell(self.poster, 2)
        for order, quantity in ((kept, 11), (kept, 4)):
            edit_order(conn, order, items=[{"product_id": self.cd, "quantity": quantity, "unit_price": 800_000}])
        void_order(conn, voided, "typed twice")
        process_return(conn, returned, "REFUNDED", "damaged")
        undone = record_handover(conn, self.consignee, [{"product_id": self.cd, "quantity": 5, "unit_price": None}])
        cancel_handover(conn, undone, "wrong shop")
        handed = record_handover(conn, self.consignee, [{"product_id": self.cd, "quantity": 6, "unit_price": None}])
        line = get_handover(conn, handed)["lines"][0]["id"]
        record_consignment_sale(conn, self.consignee, [{"consignment_line_id": line, "quantity": 2, "unit_price": 640_000}])
        record_consignment_return(conn, self.consignee, [{"consignment_line_id": line, "quantity": 1}])
        waste = record_stock_adjustment(conn, "MATERIAL", INK, -q(1.5), "WASTE")
        update_waste(conn, waste, quantity=q(2.7))
        record_stock_adjustment(conn, "MATERIAL", WRAP, q(33.3), "ADJUSTMENT", unit_cost=13_000_007)
        ink = conn.execute("SELECT current_stock FROM materials WHERE id = ?", (INK,)).fetchone()[0]
        apply_stocktake(conn, [
            {"item_type": "MATERIAL", "item_id": INK, "system_quantity": ink, "counted": q(1012.25), "unit_cost": 120_000_001},
        ])
        boxes = conn.execute("SELECT current_stock FROM materials WHERE id = ?", (self.box,)).fetchone()[0]
        waiting = self.sell(self.cd, int(boxes) + 1, status="PAID", awaiting_materials=True)
        record_stock_adjustment(conn, "MATERIAL", self.box, 500, "ADJUSTMENT")
        fulfil_orders(conn, [waiting])


def before_023(path) -> str:
    """Take a database played in litres back to migration 022: the app's code only writes on the newest schema, so the shop is
    played there first. No `cost_per` column, none in the audit log, the triggers of a real database at 022."""
    pristine = get_connection(database(path.with_name("pristine.db"), through="022"))
    triggers = [r[0] for r in pristine.execute("SELECT sql FROM sqlite_master WHERE type = 'trigger'")]
    pristine.close()
    conn = get_connection(str(path))
    try:
        for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'").fetchall():
            conn.execute(f"DROP TRIGGER {name}")
        conn.execute("DROP INDEX ux_orders_sazito_order_number")  # 024 came after it
        for column in ("customer_phone", "customer_city", "customer_province", "sazito_order_number"):
            conn.execute(f"ALTER TABLE orders DROP COLUMN {column}")
            conn.execute(f"UPDATE audit_log SET before_json = json_remove(before_json, '$.{column}'), "
                         f"after_json = json_remove(after_json, '$.{column}') WHERE entity_type = 'orders'")
        for table in ("sazito_orders", "sazito_variants", "sazito_discount_codes", "sazito_payment_types", "sazito_link"):
            conn.execute(f"DROP TABLE {table}")
        conn.execute("ALTER TABLE materials DROP COLUMN cost_per")
        conn.execute("UPDATE audit_log SET before_json = json_remove(before_json, '$.cost_per'), after_json = json_remove(after_json, '$.cost_per') "
                     "WHERE entity_type = 'materials'")
        conn.execute("DELETE FROM schema_migrations WHERE filename >= '023'")
        for sql in triggers:
            conn.execute(sql)
    finally:
        conn.close()
    return str(path)


def play(path, small: bool, times: int = 1) -> str:
    conn = get_connection(path)
    try:
        shop = Shop(conn, small)
        for _ in range(times):
            shop.trade()
    finally:
        conn.close()
    return path


def continue_trade(path, small: bool) -> None:
    """The same shop goes on, on a database that is already there."""
    conn = get_connection(path)
    try:
        shop = Shop.__new__(Shop)
        shop.conn, shop.small, shop.method = conn, small, sale_method(conn)
        shop.cd = conn.execute("SELECT id FROM products WHERE name = 'Fictional CD'").fetchone()[0]
        shop.box = conn.execute("SELECT id FROM materials WHERE name = 'Box'").fetchone()[0]
        shop.poster = conn.execute("SELECT id FROM products WHERE name = 'Fictional Poster'").fetchone()[0]
        shop.kit = conn.execute("SELECT id FROM packaging_kits WHERE name = 'Fictional kit'").fetchone()[0]
        shop.consignee = conn.execute("SELECT id FROM consignees").fetchone()[0]
        shop.trade()
    finally:
        conn.close()


def contents(path, small: bool) -> dict:
    """Every row of every business table, a material's quantities in ml / grams whichever way the shop counts, time stamps aside."""
    conn = get_connection(path)
    try:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
        out = {}
        for table in sorted(set(tables) - {"audit_log", "audit_context", "audit_control", "schema_migrations", "settings"}):
            rows = []
            for row in map(dict, conn.execute(f"SELECT * FROM {table} ORDER BY rowid")):
                material = row["id"] if table == "materials" else row["item_id"] if row.get("item_type") == "MATERIAL" else row.get("material_id")
                for column in list(row):
                    if column.endswith("_at") or column.endswith("_date") or column in ("unit", "cost_per"):
                        row.pop(column)
                    elif column in QUANTITY_COLUMNS and row[column] is not None:
                        factor = 1000 if material in STOCKS and not small else 1
                        row[column] = round(row[column] * factor, 6)
                rows.append(row)
            out[table] = rows
        return out
    finally:
        conn.close()
