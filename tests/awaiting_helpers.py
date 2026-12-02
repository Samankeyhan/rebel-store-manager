"""A fictional shop for the orders-waiting-for-materials tests (accounting-rules section 25): a made-to-order album whose
recipe uses a CD case, a blank disc and a printing service, a finished-stock shirt, a packaging box kit, a zero-fee and a
Zarinpal-like payment method."""

from db.adjustments import record_stock_adjustment
from db.materials import add_material
from db.packaging import add_kit_item, create_kit
from db.payment_methods import add_payment_method
from db.products import add_product
from db.recipes import add_recipe_item
from tests.helpers import cat, sale_method

ALBUM_UNIT_COST = 800 + 750 + 400  # case + disc + print service


def build_shop(conn, case_stock=1, disc_stock=40, box_stock=5, shirt_stock=2) -> dict:
    case = add_material(conn, "CD case", "STOCK", 800, initial_stock=case_stock)
    disc = add_material(conn, "Blank CD", "STOCK", 750, initial_stock=disc_stock)
    printing = add_material(conn, "Printing", "SERVICE", 400)
    box = add_material(conn, "Postal box", "STOCK", 100, initial_stock=box_stock)
    album = add_product(conn, "Fictional Album", cat(conn, "ALBUM"), 9_500_000, 7_000_000, made_to_order=True)
    add_recipe_item(conn, album, case, 1)
    add_recipe_item(conn, album, disc, 1)
    add_recipe_item(conn, album, printing, 1)
    shirt = add_product(conn, "Fictional Shirt", cat(conn, "TSHIRT"), 3_000_000, 2_000_000)
    if shirt_stock:
        record_stock_adjustment(conn, "PRODUCT", shirt, shirt_stock, "ADJUSTMENT", unit_cost=500)
    kit = create_kit(conn, "Box kit")
    add_kit_item(conn, kit, box, 1)
    conn.commit()
    return {
        "case": case, "disc": disc, "printing": printing, "box": box, "album": album, "shirt": shirt, "kit": kit,
        "cash": sale_method(conn),
        "zarinpal": add_payment_method(conn, "Zarinpal", "DAYS_AFTER", settlement_days=1, fee_bps=50, fee_cap=160_000,
                                       fee_fixed=5_000),
    }


def album_line(shop, quantity=1, price=9_500_000):
    return {"product_id": shop["album"], "quantity": quantity, "unit_price": price}


def shirt_line(shop, quantity=1, price=3_000_000):
    return {"product_id": shop["shirt"], "quantity": quantity, "unit_price": price}


def stock(conn, table, item_id):
    return conn.execute(f"SELECT current_stock FROM {table} WHERE id = ?", (item_id,)).fetchone()[0]


def movements(conn, order_id):
    return [dict(r) for r in conn.execute(
        "SELECT item_type, item_id, quantity_change, reason, unit_cost_at_time FROM stock_movements "
        "WHERE reference_order_id = ? ORDER BY id", (order_id,))]


def order_row(conn, order_id):
    return dict(conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone())
