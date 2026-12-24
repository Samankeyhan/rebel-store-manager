"""The materials check of a sale against the payment method (accounting-rules section 25), written for the report
"a card-to-card sale skipped «در انتظار متریال»".

The check has no payment-method branch: with nothing on the shelf every method is refused or waits alike. What the report
saw is the other half: stock is not reserved, so a newer sale takes the material an older waiting order needs, and that
newer sale cannot even be recorded as waiting (ORDER_NOT_SHORT). The last test states that gap and is expected to fail
until the fix is agreed."""

import pytest

from db.awaiting import stock_check
from db.errors import InsufficientStockError
from db.orders import record_order
from db.payment_methods import add_payment_method
from tests.awaiting_helpers import album_line, build_shop, movements, order_row, stock

RULES = {"IMMEDIATE": None, "DAYS_AFTER": 1, "DAY_OF_NEXT_MONTH": 6}


def _sell(conn, shop, method, quantity=1, status="PAID", **kwargs):
    return record_order(conn, "WEBSITE", [album_line(shop, quantity)], status=status, packaging_kit_id=shop["kit"],
                        payment_method_id=method, **kwargs)


@pytest.mark.parametrize("rule", RULES)
@pytest.mark.parametrize("status", ["PENDING", "PAID", "COMPLETED"])
def test_without_the_material_every_payment_method_is_refused(test_db, rule, status):
    shop = build_shop(test_db, case_stock=0)
    method = add_payment_method(test_db, "Fictional method", rule, settlement_days=RULES[rule])
    with pytest.raises(InsufficientStockError):
        _sell(test_db, shop, method, status=status)
    assert test_db.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0
    assert stock(test_db, "materials", shop["case"]) == 0


@pytest.mark.parametrize("rule", RULES)
@pytest.mark.parametrize("status", ["PENDING", "PAID"])
def test_without_the_material_every_payment_method_can_wait(test_db, rule, status):
    shop = build_shop(test_db, case_stock=0)
    method = add_payment_method(test_db, "Fictional method", rule, settlement_days=RULES[rule])
    order_id = _sell(test_db, shop, method, status=status, awaiting_materials=True)
    assert order_row(test_db, order_id)["stock_committed"] == 0
    assert movements(test_db, order_id) == []


def test_a_newer_card_sale_takes_the_case_an_older_order_waits_for(test_db):
    """What happened in the shop: nothing is reserved, and the stock never goes below zero."""
    shop = build_shop(test_db, case_stock=1)
    card = add_payment_method(test_db, "Fictional card to card", "IMMEDIATE")
    older = _sell(test_db, shop, shop["zarinpal"], quantity=3, awaiting_materials=True)
    newer = _sell(test_db, shop, card)
    assert order_row(test_db, newer)["stock_committed"] == 1
    assert order_row(test_db, older)["stock_committed"] == 0
    assert stock(test_db, "materials", shop["case"]) == 0


@pytest.mark.xfail(strict=True, reason="awaiting fix: material that older waiting orders need does not count as short")
def test_a_sale_of_material_that_older_orders_wait_for_can_wait_too(test_db):
    shop = build_shop(test_db, case_stock=1)
    card = add_payment_method(test_db, "Fictional card to card", "IMMEDIATE")
    _sell(test_db, shop, shop["zarinpal"], quantity=3, awaiting_materials=True)
    check = stock_check(test_db, "WEBSITE", [{"product_id": shop["album"], "quantity": 1}], shop["kit"])
    newer = _sell(test_db, shop, card, awaiting_materials=True)  # today: 409 ORDER_NOT_SHORT
    assert check["short"] == 0  # one case is on the shelf: the sale itself is not short
    assert order_row(test_db, newer)["stock_committed"] == 0
    assert stock(test_db, "materials", shop["case"]) == 1
