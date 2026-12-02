"""A material used by both a made-to-order recipe and the packaging kit must cover both together: a shortage is
INSUFFICIENT_STOCK (422), never a database CHECK failure (accounting-rules section 7)."""

import pytest

from db.errors import InsufficientStockError
from db.materials import add_material, get_material
from db.orders import record_order
from db.packaging import add_kit_item, create_kit
from db.products import add_product
from db.recipes import add_recipe_item
from tests.helpers import cat, sale_method


def _setup(conn, sticker_stock):
    sticker = add_material(conn, "Sticker", "STOCK", 100, initial_stock=sticker_stock)
    product = add_product(conn, "Poster", cat(conn, "POSTER"), 5000, 4000, made_to_order=True)
    add_recipe_item(conn, product, sticker, 2)
    kit = create_kit(conn, "Small")
    add_kit_item(conn, kit, sticker, 1)
    return sticker, product, kit


def test_recipe_and_kit_together_exceed_the_stock(test_db):
    sticker, product, kit = _setup(test_db, sticker_stock=2)  # the recipe alone fits (2), recipe + kit needs 3
    with pytest.raises(InsufficientStockError) as raised:
        record_order(test_db, "IN_PERSON", [{"product_id": product, "quantity": 1, "unit_price": 5000}],
                     packaging_kit_id=kit, payment_method_id=sale_method(test_db))
    assert raised.value.needed == 3 and raised.value.available == 2
    assert get_material(test_db, sticker)["current_stock"] == 2
    assert test_db.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0


def test_recipe_and_kit_together_fit_exactly(test_db):
    sticker, product, kit = _setup(test_db, sticker_stock=3)
    record_order(test_db, "IN_PERSON", [{"product_id": product, "quantity": 1, "unit_price": 5000}],
                 packaging_kit_id=kit, payment_method_id=sale_method(test_db))
    assert get_material(test_db, sticker)["current_stock"] == 0
