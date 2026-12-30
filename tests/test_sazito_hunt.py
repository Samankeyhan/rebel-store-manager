"""Attempts to break the inbox (accounting-rules section 29): races, things archived after they were mapped, odd orders.
Fictional data only."""

import threading

import pytest

from db.connection import get_connection
from db.discount_reasons import update_discount_reason
from db.errors import AppError, ErrorCode
from db.order_voids import void_order
from db.orders import get_order, record_order
from db.payment_methods import deactivate_payment_method
from db.sazito_orders import (
    confirm_sazito_order, get_sazito_order, ignore_sazito_order, link_to_order, list_sazito_orders, put_back, receive_orders,
)
from tests.sazito_shop import line, raw_order, reason, receive, sazito_shop


@pytest.fixture
def shop(test_db):
    return sazito_shop(test_db)


def _codes(order):
    return [i["code"] for i in order["draft"]["issues"]]


def _written(conn, order_id: int):
    return conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()


def _confirm(conn, order, **more):
    return confirm_sazito_order(conn, order["sazito_id"], order["fingerprint"], None, **more)


def test_a_gateway_whose_method_was_archived_is_asked_again(test_db, shop):
    order = receive(test_db, raw_order(), {901: shop["tape"]})
    deactivate_payment_method(test_db, shop["zarinpal"])
    assert _codes(get_sazito_order(test_db, 501)) == ["PAYMENT_METHOD"]
    order_id = _confirm(test_db, order, payment_method_id=shop["digipay"])
    assert _written(test_db, order_id)["payment_method_id"] == shop["digipay"]


@pytest.mark.parametrize("raw, name", [
    ({"code": "First", "discount": 60_000}, "خرید اول"), ({"credit": 60_000}, "اعتبار"),
])
def test_a_reason_that_was_archived_is_asked_again(test_db, shop, raw, name):
    order = receive(test_db, raw_order(**raw), {901: shop["tape"]})
    update_discount_reason(test_db, reason(test_db, name), is_active=0)
    assert _codes(get_sazito_order(test_db, 501)) == ["DISCOUNT_REASON"]
    other = reason(test_db, "بلک فرایدی")
    order_id = _confirm(test_db, order, order_discount_reason_id=other)
    assert _written(test_db, order_id)["order_discount_reason_id"] == other


def test_an_archived_suggestion_for_a_sale_price_is_neither_offered_nor_taken(test_db, shop):
    order = receive(test_db, raw_order(lines=[line(raw=400_000)]), {901: shop["tape"]})
    archived = reason(test_db, "بلک فرایدی")
    update_discount_reason(test_db, archived, is_active=0)
    now = get_sazito_order(test_db, 501)
    assert _codes(now) == ["SALE_REASON"] and now["draft"]["suggested_sale_reason_id"] is None
    for more, code in (({}, ErrorCode.SAZITO_ORDER_BLOCKED), ({"sale_reason_id": archived}, ErrorCode.DISCOUNT_REASON_INACTIVE),
                       ({"sale_reason_id": 999}, ErrorCode.DISCOUNT_REASON_NOT_FOUND)):
        with pytest.raises(AppError) as refused:
            _confirm(test_db, order, **more)
        assert refused.value.code == code and get_sazito_order(test_db, 501)["state"] == "NEW"
    other = reason(test_db, "مشتری ثابت")
    item = get_order(test_db, _confirm(test_db, order, sale_reason_id=other))["items"][0]
    assert item["discount_amount"] == 1_000_000 and item["discount_reason_id"] == other


def test_an_unpaid_order_is_not_said_to_be_paid_differently(test_db, shop):
    order = receive(test_db, raw_order(paid=100_000, payment_status="waiting_for_approval"), {901: shop["tape"]})
    assert _codes(order) == ["NOT_PAID"]
    raw = raw_order(502)
    raw["invoice"]["receipts"] = []
    assert _codes(receive(test_db, raw)) == ["NOT_PAID", "PAYMENT_METHOD"]


def test_a_payment_approved_later_opens_the_order(test_db, shop):
    old = receive(test_db, raw_order(payment_status="waiting_for_approval"), {901: shop["tape"]})
    new = receive(test_db, raw_order(payment_status="approved", updated="2026-12-20T12:00:00Z"))
    assert _codes(new) == []
    with pytest.raises(AppError) as refused:  # on the card that was open before the approval
        _confirm(test_db, old)
    assert refused.value.code == ErrorCode.SAZITO_ORDER_CHANGED
    assert _confirm(test_db, new)


def test_a_cancelled_order_asks_nothing_that_only_a_sale_needs(test_db, shop):
    order = receive(test_db, raw_order(status="cancelled", paid=100_000, code="Unknown", discount=50_000, gateway="othergateway"))
    assert _codes(order) == ["CANCELLED"]


def test_a_gift_line_of_price_zero(test_db, shop):
    order = receive(test_db, raw_order(lines=[line(), line(902, price=0, title="Sample Shirt")]), {901: shop["tape"], 902: shop["shirt"]})
    assert len(get_order(test_db, _confirm(test_db, order))["items"]) == 2


def test_two_variants_of_one_product_at_two_prices(test_db, shop):
    order = receive(test_db, raw_order(lines=[line(), line(902, price=250_000)]), {901: shop["tape"], 902: shop["tape"]})
    items = get_order(test_db, _confirm(test_db, order))["items"]
    assert sorted((i["product_id"], i["list_price"]) for i in items) == [(shop["tape"], 2_500_000), (shop["tape"], 3_000_000)]


@pytest.mark.parametrize("both", [("confirm", "confirm"), ("confirm", "ignore"), ("link", "confirm")])
def test_two_decisions_at_the_same_moment(test_db, shop, both):
    order = receive(test_db, raw_order(), {901: shop["tape"]})
    typed = record_order(test_db, "WEBSITE", [{"product_id": shop["tape"], "quantity": 1, "unit_price": 1}], status="PAID",
                         payment_method_id=shop["zarinpal"], customer_name="Somebody Else")
    test_db.commit()
    path = test_db.execute("PRAGMA database_list").fetchone()["file"]
    count = test_db.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
    gate, results = threading.Barrier(2), []

    def act(kind):
        conn = get_connection(path)
        try:
            gate.wait()
            if kind == "confirm":
                _confirm(conn, order)
            elif kind == "ignore":
                ignore_sazito_order(conn, 501, order["fingerprint"], "twice")
            else:
                link_to_order(conn, 501, order["fingerprint"], typed)
            results.append(kind)
        except AppError as error:
            results.append(error.code)
        finally:
            conn.close()

    threads = [threading.Thread(target=act, args=(kind,)) for kind in both]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(ErrorCode.SAZITO_ORDER_WRONG_STATE) == 1, results
    won = next(r for r in results if r in both)
    assert test_db.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == count + (won == "confirm")


def test_confirm_void_put_back_and_confirm_again(test_db, shop):
    order = receive(test_db, raw_order(), {901: shop["tape"]})
    first = _confirm(test_db, order)
    void_order(test_db, first, "mistake")
    put_back(test_db, 501, order["fingerprint"])
    assert _codes(get_sazito_order(test_db, 501)) == []
    second = _confirm(test_db, order)
    row = _written(test_db, second)
    assert second != first and (row["status"], row["sazito_order_number"]) == ("PAID", order["order_number"])


def test_a_linked_order_that_was_voided_goes_back_and_is_linked_to_another(test_db, shop):
    order = receive(test_db, raw_order(), {901: shop["tape"]})
    make = lambda: record_order(test_db, "WEBSITE", [{"product_id": shop["tape"], "quantity": 1, "unit_price": 3_000_000}], status="PAID",
                                payment_method_id=shop["zarinpal"], customer_name="Nobody Fictional", shipping_charge=1_800_000)
    one, two = make(), make()
    link_to_order(test_db, 501, order["fingerprint"], one)
    void_order(test_db, one, "typed twice")
    put_back(test_db, 501, order["fingerprint"])
    link_to_order(test_db, 501, order["fingerprint"], two)
    assert get_sazito_order(test_db, 501)["order_id"] == two


def test_a_draft_cannot_be_linked(test_db, shop):
    order = receive(test_db, raw_order(), {901: shop["tape"]})
    draft = record_order(test_db, "WEBSITE", [{"product_id": shop["tape"], "quantity": 1, "unit_price": 1}], status="DRAFT",
                         payment_method_id=shop["zarinpal"], customer_name="Nobody Fictional", order_date="2026-12-20")
    assert _codes(get_sazito_order(test_db, 501)) == []  # not a sale, so not "typed by hand" either
    with pytest.raises(AppError) as caught:
        link_to_order(test_db, 501, order["fingerprint"], draft)
    assert caught.value.code == ErrorCode.SAZITO_LINK_REFUSED


def test_waiting_for_materials_when_the_stock_came_meanwhile(test_db, shop):
    order = receive(test_db, raw_order(), {901: shop["tape"]})
    with pytest.raises(AppError) as caught:
        _confirm(test_db, order, awaiting_materials=True)
    assert caught.value.code == ErrorCode.ORDER_NOT_SHORT
    assert list_sazito_orders(test_db)[0]["state"] == "NEW"
