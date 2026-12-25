"""The order discount («تخفیف کل فاکتور», accounting-rules section 7): the allocation, recording, edits, returns, voids,
settled and closed orders, waiting orders, the fee base, the reports and integrity check s. Fictional data only."""

import itertools
import random
import sqlite3
from fractions import Fraction

import pytest

from db import cash_profit
from db.adjustments import record_stock_adjustment
from db.audit import list_audit_log
from db.awaiting import fulfil_orders
from db.closings import close_period
from db.consignees import add_consignee
from db.consignments import get_handover, record_consignment_sale, record_handover
from db.discount_reasons import add_discount_reason, get_discount_reason, list_discount_reasons, update_discount_reason
from db.discount_report import get_discount_report
from db.errors import ConflictError, ErrorCode, NotFoundError, ValidationError
from db.order_discount import allocate, amount_of
from db.order_edits import edit_order, plan_order_edit
from db.order_voids import correct_order, return_to_waiting, void_order
from db.orders import get_order, list_orders, record_order, update_order_status
from db.partners import add_partner
from db.payment_methods import add_payment_method
from db.products import add_product
from db.reports import (
    get_category_performance,
    get_channel_breakdown,
    get_payment_method_report,
    get_product_performance,
    get_profit_and_loss,
    get_profit_and_loss_comparison,
)
from db.returns import process_return
from db.settlements import get_pending, record_settlement
from tests.helpers import cat, sale_method
from tests.test_integrity_check import fails, run, writable

DAY = "2026-10-10"


# ------------------------------------------------------------------------------------------------ the allocation


def _check_allocation(amount, nets):
    shares = allocate(amount, nets)
    base = sum(nets)
    assert sum(shares) == amount
    for share, net in zip(shares, nets):
        assert isinstance(share, int) and 0 <= share <= net
        if base:
            assert abs(share - Fraction(amount * net, base)) <= 1


def test_small_allocations_are_exact_for_every_combination():
    for nets in itertools.product(range(5), repeat=4):
        for amount in range(sum(nets) + 1):
            _check_allocation(amount, list(nets))


def test_large_random_allocations_are_exact():
    rng = random.Random(7)
    for _ in range(3000):
        nets = [rng.choice([0, 1, rng.randrange(10**4), rng.randrange(10**12)]) for _ in range(rng.randrange(1, 12))]
        _check_allocation(rng.randrange(sum(nets) + 1), nets)


def test_the_remainder_rule_and_the_edges():
    assert allocate(100_000, [500_000] * 3) == [33_333, 33_334, 33_333]
    assert allocate(0, [5, 6]) == [0, 0]
    assert allocate(0, [0, 0]) == [0, 0]
    assert allocate(11, [5, 0, 6]) == [5, 0, 6]  # 100%: each line whole, a free line nothing


def test_a_percent_rounds_half_even_to_the_rial():
    assert amount_of(5_840_005, None, 1000) == 584_000  # 584,000.5 -> even
    assert amount_of(5_840_015, None, 1000) == 584_002  # 584,001.5 -> even
    assert amount_of(777, None, 10_000) == 777


# ------------------------------------------------------------------------------------------------ the shop


@pytest.fixture
def shop(test_db):
    def product(name, cost):
        product_id = add_product(test_db, name, cat(test_db, "VINYL"), 3_000_000, 2_000_000)
        record_stock_adjustment(test_db, "PRODUCT", product_id, 100, "ADJUSTMENT", unit_cost=cost)
        return product_id

    reasons = {row["name"]: row["id"] for row in list_discount_reasons(test_db)}
    result = {
        "a": product("Fictional LP", 900_000), "b": product("Fictional CD", 400_000), "c": product("Fictional Pin", 100_000),
        "zarinpal": add_payment_method(test_db, "Zarinpal", "DAYS_AFTER", settlement_days=1, fee_bps=50, fee_cap=160_000,
                                       fee_fixed=5_000),
        "cash": sale_method(test_db), "reasons": reasons,
    }
    test_db.commit()
    return result


def _items(shop):
    """The worked example of the rules: line nets 3,600,000 / 1,250,000 / 990,005."""
    return [
        {"product_id": shop["a"], "quantity": 2, "unit_price": 2_000_000, "discount_amount": 400_000,
         "discount_reason_id": shop["reasons"]["خرید اول"]},
        {"product_id": shop["b"], "quantity": 1, "unit_price": 1_250_000},
        {"product_id": shop["c"], "quantity": 1, "unit_price": 990_005},
    ]


def _sell(conn, shop, discount=None, items=None, **kwargs):
    args = dict(order_date=DAY, packaging_kit_id=None, shipping_charge=1_800_000, postage_cost=0, status="PAID",
                payment_method_id=shop["zarinpal"], order_discount=discount)
    args.update(kwargs)
    return record_order(conn, "WEBSITE", items or _items(shop), **args)


def _shares(conn, order_id):
    return [row[0] for row in conn.execute("SELECT order_discount_share FROM order_items WHERE order_id = ? ORDER BY id", (order_id,))]


def _row(conn, order_id):
    return dict(conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone())


def _refused(call, code, kind=ValidationError):
    with pytest.raises(kind) as exc_info:
        call()
    assert exc_info.value.code == code
    return exc_info.value


def _consistent(conn):
    """Check s, the P&L checks and every report that sums the same revenue."""
    conn.commit()
    results = run(conn)
    for key in ("c", "i", "l", "n", "o", "s"):
        assert results[key].status in ("PASS", "WARN"), (key, fails(results, key))
        assert not results[key].fails
    pnl = get_profit_and_loss(conn)
    channels = get_channel_breakdown(conn)
    assert sum(r["total_revenue"] for r in channels) == pnl["total_revenue"]
    assert sum(r["total_profit"] for r in channels) == pnl["gross_profit"]
    assert sum(r["total_revenue"] for r in get_product_performance(conn)) == pnl["items_revenue"]
    assert get_category_performance(conn)["total"]["total_revenue"] == pnl["items_revenue"]
    assert sum(r["customer_total"] for r in get_payment_method_report(conn)) == pnl["total_revenue"]
    report = get_discount_report(conn)
    assert (report["line_amount"], report["order_amount"]) == (pnl["customer_line_discounts"], pnl["customer_order_discounts"])
    assert pnl["product_sales_gross"] - report["total"] == pnl["product_sales_revenue"]
    return pnl


# ------------------------------------------------------------------------------------------------ recording


def test_the_worked_example(test_db, shop):
    order_id = _sell(test_db, shop, {"percent_bps": 1000, "reason": "بلک فرایدی"})
    detail = get_order(test_db, order_id)
    assert detail["order"]["order_discount"] == {
        "amount": 584_000, "percent_bps": 1000, "reason_id": shop["reasons"]["بلک فرایدی"], "reason": "بلک فرایدی"}
    assert [i["order_discount_share"] for i in detail["items"]] == [360_000, 125_000, 99_000]
    assert detail["customer_total"] == 7_056_005 and detail["order"]["transaction_fee"] == 40_280
    assert detail["profit"] == 7_056_005 - (2 * 900_000 + 400_000 + 100_000) - 40_280
    assert [i["discount_reason"] for i in detail["items"]] == ["خرید اول", None, None]
    assert not any(key.startswith("order_discount_") for key in detail["order"])  # the raw columns stay inside db/

    (row,) = list_orders(test_db)
    assert (row["customer_total"], row["profit"]) == (detail["customer_total"], detail["profit"])
    assert row["order_discount"] == detail["order"]["order_discount"]

    pnl = _consistent(test_db)
    assert (pnl["product_sales_gross"], pnl["customer_line_discounts"], pnl["customer_order_discounts"]) == (6_240_005, 400_000, 584_000)
    assert pnl["product_sales_revenue"] == 5_256_005 and pnl["shipping_revenue"] == 1_800_000
    by_product = {r["product_id"]: r["total_revenue"] for r in get_product_performance(test_db)}
    assert by_product == {shop["a"]: 3_240_000, shop["b"]: 1_125_000, shop["c"]: 891_005}


def test_a_typed_amount_has_no_percent_and_the_settlement_expects_what_is_left(test_db, shop):
    order_id = _sell(test_db, shop, {"amount": 100_000})
    row = _row(test_db, order_id)
    assert (row["order_discount_amount"], row["order_discount_bps"], row["order_discount_reason_id"], row["order_discount_reason"]) == (
        100_000, None, None, None)
    total = 5_840_005 - 100_000 + 1_800_000
    fee = row["transaction_fee"]
    assert fee == round(Fraction(total * 50, 10_000)) + 5_000
    (method,) = get_pending(test_db, shop["zarinpal"])
    assert [g["expected_amount"] for g in method["groups"]] == [total - fee]
    settlement = record_settlement(test_db, shop["zarinpal"], "2026-10-12", amount_received=total - fee, order_ids=[order_id])
    assert test_db.execute("SELECT expected_amount FROM settlements WHERE id = ?", (settlement,)).fetchone()[0] == total - fee
    _consistent(test_db)


def test_without_one_nothing_changes(test_db, shop):
    for discount in (None, {"amount": 0}, {"amount": 0, "reason": "x"}):
        order_id = _sell(test_db, shop, discount)
        assert get_order(test_db, order_id)["order"]["order_discount"] is None
        assert _shares(test_db, order_id) == [0, 0, 0] and get_order(test_db, order_id)["customer_total"] == 7_640_005
    _consistent(test_db)


def test_the_whole_of_the_items_can_be_given_away_but_never_the_shipping(test_db, shop):
    for discount in ({"percent_bps": 10_000}, {"amount": 5_840_005}):
        order_id = _sell(test_db, shop, discount)
        assert get_order(test_db, order_id)["customer_total"] == 1_800_000
        assert _shares(test_db, order_id) == [3_600_000, 1_250_000, 990_005]
    exc = _refused(lambda: _sell(test_db, shop, {"amount": 5_840_006}), ErrorCode.ORDER_DISCOUNT_TOO_LARGE)
    assert exc.field == "order_discount.amount" and exc.details == {"amount": 5_840_006, "items_total": 5_840_005}
    _consistent(test_db)


def test_a_percent_that_comes_to_nothing_is_no_discount(test_db, shop):
    items = [{"product_id": shop["a"], "quantity": 1, "unit_price": 0}]
    order_id = _sell(test_db, shop, {"percent_bps": 1000, "reason": "بلک فرایدی"}, items=items)
    assert get_order(test_db, order_id)["order"]["order_discount"] is None
    _consistent(test_db)


@pytest.mark.parametrize("bad, field", [
    ({}, "order_discount"),
    ({"amount": 1, "percent_bps": 1}, "order_discount"),
    ({"amount": -1}, "order_discount.amount"),
    ({"amount": 1.5}, "order_discount.amount"),
    ({"amount": True}, "order_discount.amount"),
    ({"percent_bps": 0}, "order_discount.percent_bps"),
    ({"percent_bps": 10_001}, "order_discount.percent_bps"),
    ({"amount": 1, "other": 1}, "order_discount.other"),
    ({"amount": 1, "reason": "x" * 501}, "order_discount.reason"),
    ({"amount": 1, "reason": "x", "reason_id": 1}, "order_discount.reason"),
    ("10%", "order_discount"),
])
def test_a_bad_request_is_refused_and_nothing_is_written(test_db, shop, bad, field):
    with pytest.raises(ValidationError) as exc_info:
        _sell(test_db, shop, bad)
    assert exc_info.value.field == field
    assert test_db.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0


def test_the_database_refuses_a_share_above_its_line_and_a_consignment_discount(test_db, shop):
    order_id = _sell(test_db, shop)
    for sql in ("UPDATE order_items SET order_discount_share = 1250001 WHERE product_id = :b",
                "UPDATE order_items SET order_discount_share = -1 WHERE product_id = :b",
                "UPDATE orders SET order_discount_amount = -1", "UPDATE orders SET order_discount_bps = 10001",
                "UPDATE orders SET order_discount_amount = 1, channel = 'CONSIGNMENT', consignee_id = 1"):
        with pytest.raises(Exception, match="constraint"):
            test_db.execute(sql, {"b": shop["b"]} if ":b" in sql else {})
    assert _shares(test_db, order_id) == [0, 0, 0]


# ------------------------------------------------------------------------------------------------ reasons


def test_a_typed_reason_with_a_presets_name_becomes_the_preset(test_db, shop):
    items = [{**_items(shop)[0], "discount_reason_id": None, "discount_reason": " خريد اول "}]  # Arabic Yeh, spaces
    order_id = _sell(test_db, shop, {"amount": 5, "reason": "friend of the shop"}, items=items)
    line = test_db.execute("SELECT discount_reason_id, discount_reason FROM order_items").fetchone()
    assert tuple(line) == (shop["reasons"]["خرید اول"], None)
    row = _row(test_db, order_id)
    assert (row["order_discount_reason_id"], row["order_discount_reason"]) == (None, "friend of the shop")


def test_a_rename_shows_everywhere_and_an_inactive_reason_is_only_kept(test_db, shop):
    reason = shop["reasons"]["خرید اول"]
    order_id = _sell(test_db, shop, {"amount": 1000, "reason_id": reason})
    update_discount_reason(test_db, reason, name="سفارش اول", is_active=0)
    detail = get_order(test_db, order_id)
    assert detail["order"]["order_discount"]["reason"] == "سفارش اول" and detail["items"][0]["discount_reason"] == "سفارش اول"
    assert reason not in [r["id"] for r in list_discount_reasons(test_db)]
    assert reason in [r["id"] for r in list_discount_reasons(test_db, include_inactive=True)]

    exc = _refused(lambda: _sell(test_db, shop, {"amount": 1, "reason_id": reason}, items=_items(shop)[1:]),
                   ErrorCode.DISCOUNT_REASON_INACTIVE)
    assert exc.field == "order_discount.reason_id" and exc.details["discount_reason_name"] == "سفارش اول"
    exc = _refused(lambda: _sell(test_db, shop), ErrorCode.DISCOUNT_REASON_INACTIVE)
    assert exc.field == "items.0.discount_reason_id"
    # the order that has it keeps it, on the discount and on the line
    edit_order(test_db, order_id, order_discount={"amount": 2000, "reason_id": reason}, items=_items(shop))
    assert get_order(test_db, order_id)["order"]["order_discount"] == {
        "amount": 2000, "percent_bps": None, "reason_id": reason, "reason": "سفارش اول"}
    _refused(lambda: _sell(test_db, shop, {"amount": 1, "reason_id": 999}, items=_items(shop)[1:]), ErrorCode.DISCOUNT_REASON_NOT_FOUND)
    update_discount_reason(test_db, reason, is_active=1)
    _sell(test_db, shop, {"amount": 1, "reason_id": reason})
    _consistent(test_db)


def test_the_managed_list(test_db):
    assert [r["name"] for r in list_discount_reasons(test_db)] == ["خرید اول", "بلک فرایدی", "اعتبار", "کد تخفیف", "مشتری ثابت"]
    new = add_discount_reason(test_db, "  همکار ")
    assert list_discount_reasons(test_db)[-1]["name"] == "همکار"
    _refused(lambda: add_discount_reason(test_db, "همكار"), ErrorCode.NAME_DUPLICATE, ConflictError)
    _refused(lambda: update_discount_reason(test_db, new, name="اعتبار"), ErrorCode.NAME_DUPLICATE, ConflictError)
    for bad in ("", "  ", "x" * 501):
        with pytest.raises(ValidationError):
            add_discount_reason(test_db, bad)
    with pytest.raises(NotFoundError):
        update_discount_reason(test_db, 999, name="x")
    update_discount_reason(test_db, new)  # nothing sent, nothing written
    update_discount_reason(test_db, new, name="همکاران")
    log = [e for e in list_audit_log(test_db)["items"] if e["entity_type"] == "discount_reasons"]
    assert [(e["action"], e["operation"]) for e in log] == [("UPDATE", "update_discount_reason"), ("INSERT", "add_discount_reason")]


def test_the_default_of_a_reason(test_db, shop):
    first = shop["reasons"]["خرید اول"]
    assert all(r["default_discount"] is None for r in list_discount_reasons(test_db))
    percent = add_discount_reason(test_db, "همکار", {"percent_bps": 1250})
    assert get_discount_reason(test_db, percent)["default_discount"] == {"amount": None, "percent_bps": 1250}
    update_discount_reason(test_db, first, default_discount={"amount": 600_000})
    assert get_discount_reason(test_db, first)["default_discount"] == {"amount": 600_000, "percent_bps": None}
    update_discount_reason(test_db, first, default_discount={"percent_bps": 1000})  # the other type replaces it
    assert get_discount_reason(test_db, first)["default_discount"] == {"amount": None, "percent_bps": 1000}
    update_discount_reason(test_db, first, name="سفارش اول")  # not sent = unchanged
    assert get_discount_reason(test_db, first)["default_discount"]["percent_bps"] == 1000

    # it is never applied by the server: the order gets what it was sent, and a changed default changes no order
    order_id = _sell(test_db, shop, {"amount": 5_000, "reason_id": first})
    before = dict(_row(test_db, order_id))
    update_discount_reason(test_db, first, default_discount=None)
    assert get_discount_reason(test_db, first)["default_discount"] is None
    assert dict(_row(test_db, order_id)) == before and before["order_discount_amount"] == 5_000

    for bad, field in (({}, "default_discount"), ({"amount": 1, "percent_bps": 1}, "default_discount"), (5, "default_discount"),
                       ({"amount": 0}, "default_discount.amount"), ({"amount": 1.5}, "default_discount.amount"),
                       ({"amount": 2**53}, "default_discount.amount"), ({"percent_bps": 10_001}, "default_discount.percent_bps"),
                       ({"percent_bps": 0}, "default_discount.percent_bps"), ({"bps": 1}, "default_discount.bps")):
        for call in (lambda: add_discount_reason(test_db, "تازه", bad),
                     lambda: update_discount_reason(test_db, first, default_discount=bad)):
            with pytest.raises(ValidationError) as caught:
                call()
            assert caught.value.field == field
    with pytest.raises(sqlite3.IntegrityError):
        test_db.execute("UPDATE discount_reasons SET default_amount = 1, default_bps = 1 WHERE id = ?", (first,))


# ------------------------------------------------------------------------------------------------ edits


def _same_as_preview(conn, order_id, **changes):
    """Preview, write, and compare every figure of the two; returns the preview."""
    preview = plan_order_edit(conn, order_id, changes)
    assert preview["blockers"] == []
    edit_order(conn, order_id, **changes)
    detail = get_order(conn, order_id)
    assert preview["figures"]["customer_total"]["after"] == detail["customer_total"]
    assert preview["figures"]["transaction_fee"]["after"] == detail["order"]["transaction_fee"]
    assert preview["figures"]["profit"]["after"] == detail["profit"]
    assert preview["order_discount"]["after"] == detail["order"]["order_discount"]
    _consistent(conn)
    return preview


def test_adding_changing_and_removing_it_in_an_edit(test_db, shop):
    order_id = _sell(test_db, shop)
    preview = _same_as_preview(test_db, order_id, order_discount={"percent_bps": 1000, "reason_id": shop["reasons"]["اعتبار"]})
    assert preview["order_discount"]["before"] is None and preview["lines"] == [] and preview["stock"] == []
    assert _shares(test_db, order_id) == [360_000, 125_000, 99_000]
    assert _row(test_db, order_id)["transaction_fee"] == 40_280
    _same_as_preview(test_db, order_id, order_discount={"amount": 100_000})
    assert _row(test_db, order_id)["order_discount_bps"] is None and sum(_shares(test_db, order_id)) == 100_000
    _same_as_preview(test_db, order_id, order_discount={"amount": 100_000, "reason": "typed"}, transaction_fee=7)
    assert _row(test_db, order_id)["transaction_fee"] == 7
    preview = _same_as_preview(test_db, order_id, order_discount=None)
    assert preview["order_discount"]["after"] is None and _shares(test_db, order_id) == [0, 0, 0]
    assert _row(test_db, order_id)["order_discount_reason"] is None


def test_the_same_discount_again_writes_nothing(test_db, shop):
    order_id = _sell(test_db, shop, {"percent_bps": 1000, "reason": "typed"})
    before = test_db.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    edit_order(test_db, order_id, order_discount={"percent_bps": 1000, "reason": "typed"})
    edit_order(test_db, order_id, items=_items(shop))
    assert test_db.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == before


def test_when_the_lines_change_a_percent_is_computed_again_and_an_amount_stays(test_db, shop):
    percent, fixed = _sell(test_db, shop, {"percent_bps": 1000}), _sell(test_db, shop, {"amount": 584_000})
    fewer = [{**_items(shop)[0], "quantity": 1, "discount_amount": 0}, _items(shop)[2]]  # one A, no B
    for order_id, amount in ((percent, 299_000), (fixed, 584_000)):  # 10% of 2,990,005 = 299,000.5 -> even
        _same_as_preview(test_db, order_id, items=fewer)
        assert _row(test_db, order_id)["order_discount_amount"] == amount == sum(_shares(test_db, order_id))
    more = [*fewer, {"product_id": shop["b"], "quantity": 3, "unit_price": 1_000_000}]
    _same_as_preview(test_db, percent, items=more)
    assert _row(test_db, percent)["order_discount_amount"] == 599_000  # 599,000.5 -> even


def test_the_share_of_an_unchanged_line_moves_but_is_not_a_line_change(test_db, shop):
    order_id = _sell(test_db, shop, {"amount": 300_000})
    items = _items(shop)
    items[2]["unit_price"] = 500_000
    preview = _same_as_preview(test_db, order_id, items=items)
    assert [line["product_id"] for line in preview["lines"]] == [shop["c"]]
    assert _shares(test_db, order_id) == allocate(300_000, [3_600_000, 1_250_000, 500_000])


def test_an_amount_above_the_lines_left_is_refused(test_db, shop):
    order_id = _sell(test_db, shop, {"amount": 2_000_000})
    items = [_items(shop)[1]]
    for call in (lambda: plan_order_edit(test_db, order_id, {"items": items}), lambda: edit_order(test_db, order_id, items=items)):
        assert _refused(call, ErrorCode.ORDER_DISCOUNT_TOO_LARGE).details == {"amount": 2_000_000, "items_total": 1_250_000}
    assert len(_shares(test_db, order_id)) == 3
    _same_as_preview(test_db, order_id, items=items, order_discount={"amount": 250_000})


def test_a_settled_or_closed_order_refuses_it_and_other_edits_keep_it(test_db, shop):
    settled = _sell(test_db, shop, {"amount": 100_000}, payment_method_id=shop["cash"])
    record_settlement(test_db, shop["cash"], "2026-10-12", amount_received=1, order_ids=[settled])
    _refused(lambda: edit_order(test_db, settled, order_discount=None), ErrorCode.ORDER_ALREADY_SETTLED, ConflictError)
    _refused(lambda: edit_order(test_db, settled, order_discount={"amount": 100_000, "reason": "x"}),
             ErrorCode.ORDER_ALREADY_SETTLED, ConflictError)
    edit_order(test_db, settled, notes="n", postage_cost=10)
    assert _row(test_db, settled)["order_discount_amount"] == 100_000

    open_order = _sell(test_db, shop, {"amount": 100_000})
    add_partner(test_db, "Solo", 100.0)
    close_period(test_db, "2026-10-20")
    exc = _refused(lambda: edit_order(test_db, open_order, order_discount={"amount": 5}), ErrorCode.PERIOD_CLOSED, ConflictError)
    assert exc.details["date"] == DAY
    blockers = plan_order_edit(test_db, open_order, {"order_discount": {"amount": 5}})["blockers"]
    assert [b["code"] for b in blockers] == ["PERIOD_CLOSED"]
    _refused(lambda: void_order(test_db, open_order, "mistake"), ErrorCode.PERIOD_CLOSED, ConflictError)
    assert _shares(test_db, open_order) == allocate(100_000, [3_600_000, 1_250_000, 990_005])


def test_an_old_line_reason_stays_as_typed_when_the_line_is_sent_again(test_db, shop):
    """A row migration 021 linked: the id and the old typed text together."""
    order_id = _sell(test_db, shop)
    test_db.execute("UPDATE order_items SET discount_reason = 'First' WHERE order_id = ? AND product_id = ?", (order_id, shop["a"]))
    test_db.commit()
    preview = plan_order_edit(test_db, order_id, {"items": _items(shop)})
    assert preview["lines"] == [] and preview["changes"] == []
    items = _items(shop)
    items[0]["discount_amount"] = 300_000
    edit_order(test_db, order_id, items=items)
    line = test_db.execute("SELECT discount_reason_id, discount_reason FROM order_items WHERE product_id = ?", (shop["a"],)).fetchone()
    assert tuple(line) == (shop["reasons"]["خرید اول"], "First")
    items[0]["discount_reason_id"] = shop["reasons"]["اعتبار"]
    edit_order(test_db, order_id, items=items)
    line = test_db.execute("SELECT discount_reason_id, discount_reason FROM order_items WHERE product_id = ?", (shop["a"],)).fetchone()
    assert tuple(line) == (shop["reasons"]["اعتبار"], None)


# ------------------------------------------------------------------------------------------------ returns, voids, statuses


@pytest.mark.parametrize("target", ["CANCELLED", "REFUNDED", "VOIDED"])
def test_a_return_or_void_takes_the_whole_discount_out_of_every_report(test_db, shop, target):
    order_id = _sell(test_db, shop, {"percent_bps": 1000})
    if target == "VOIDED":
        void_order(test_db, order_id, "mistake")
    else:
        process_return(test_db, order_id, target)
    pnl = _consistent(test_db)
    assert pnl["customer_line_discounts"] == pnl["customer_order_discounts"] == pnl["product_sales_gross"] == 0
    assert get_discount_report(test_db)["reasons"] == []
    assert _shares(test_db, order_id) == [360_000, 125_000, 99_000]  # the order still says what it was


def test_a_correction_and_a_draft_carry_it(test_db, shop):
    old = _sell(test_db, shop, {"amount": 100_000})
    new = correct_order(test_db, old, "wrong discount", "WEBSITE", _items(shop), order_discount={"percent_bps": 1000},
                        packaging_kit_id=None, payment_method_id=shop["zarinpal"], order_date=DAY, status="PAID")
    assert _shares(test_db, new) == [360_000, 125_000, 99_000]
    draft = _sell(test_db, shop, {"amount": 100_000}, status="DRAFT", postage_cost=None)
    assert get_profit_and_loss(test_db)["customer_order_discounts"] == 584_000
    update_order_status(test_db, draft, "PENDING")
    assert get_profit_and_loss(test_db)["customer_order_discounts"] == 684_000
    _consistent(test_db)


# ------------------------------------------------------------------------------------------------ waiting orders


def test_a_waiting_order_is_edited_fulfilled_and_put_back_with_its_discount(test_db, shop):
    items = [{"product_id": shop["a"], "quantity": 101, "unit_price": 1_000_001}, _items(shop)[1]]
    order_id = _sell(test_db, shop, {"percent_bps": 1000, "reason": "بلک فرایدی"}, items=items, awaiting_materials=True, postage_cost=None)
    assert get_profit_and_loss(test_db)["customer_order_discounts"] == 0 and get_discount_report(test_db)["total"] == 0
    detail = get_order(test_db, order_id)
    base = 101 * 1_000_001 + 1_250_000
    assert detail["order"]["order_discount"]["amount"] == round(Fraction(base, 10)) == sum(_shares(test_db, order_id))

    items[0]["quantity"] = 102
    preview = plan_order_edit(test_db, order_id, {"items": items})
    edit_order(test_db, order_id, items=items)
    base += 1_000_001
    assert preview["order_discount"]["after"]["amount"] == round(Fraction(base, 10)) == sum(_shares(test_db, order_id))
    record_stock_adjustment(test_db, "PRODUCT", shop["a"], 5, "ADJUSTMENT")
    shares = _shares(test_db, order_id)
    fulfil_orders(test_db, [order_id])
    assert _shares(test_db, order_id) == shares
    assert get_profit_and_loss(test_db)["customer_order_discounts"] == sum(shares)
    _consistent(test_db)
    return_to_waiting(test_db, _row(test_db, order_id))
    assert _shares(test_db, order_id) == shares and get_discount_report(test_db)["total"] == 0


# ------------------------------------------------------------------------------------------------ reports


def _consignment_sale(conn, shop):
    consignee = add_consignee(conn, "Fictional Consignee", default_discount_bps=3000)
    handover = record_handover(conn, consignee, [{"product_id": shop["a"], "quantity": 2}], handover_date=DAY)
    line = get_handover(conn, handover)["lines"][0]["id"]
    record_consignment_sale(conn, consignee, [{"consignment_line_id": line, "quantity": 1}], sale_date="2026-10-11")


def test_the_report_by_reason_and_month(test_db, shop):
    first, friday = shop["reasons"]["خرید اول"], shop["reasons"]["بلک فرایدی"]
    _sell(test_db, shop, {"amount": 100_000, "reason_id": first})  # Mehr; line 400,000 + order 100,000, one order
    _sell(test_db, shop, {"amount": 50_000, "reason": "Friend"}, items=_items(shop)[1:], order_date="2026-11-01")  # Aban
    _sell(test_db, shop, {"amount": 20_000, "reason": "friend "}, items=_items(shop)[1:], order_date="2026-11-02")
    _sell(test_db, shop, {"amount": 10_000}, items=_items(shop)[1:], order_date="2026-11-02")
    _sell(test_db, shop, {"amount": 30_000, "reason_id": friday}, order_date="2026-11-03")
    _consignment_sale(test_db, shop)

    report = get_discount_report(test_db)
    assert [(r["name"], r["reason_id"], r["line_amount"], r["order_amount"], r["order_count"]) for r in report["reasons"]] == [
        ("خرید اول", first, 800_000, 100_000, 2), ("Friend", None, 0, 70_000, 2), ("بلک فرایدی", friday, 0, 30_000, 1),
        (None, None, 0, 10_000, 1)]
    assert (report["total"], report["order_count"], report["consignment_price_cut"]) == (1_010_000, 5, 900_000)  # 30% of 3,000,000
    assert [(m["jalali_year"], m["jalali_month"], m["total"], m["order_count"]) for m in report["months"]] == [
        (1405, 8, 510_000, 4), (1405, 7, 500_000, 1)]
    for month in report["months"]:
        assert sum(r["total"] for r in month["reasons"]) == month["total"]
    assert get_discount_report(test_db, "2026-11-01", "2026-11-01")["total"] == 50_000
    _consistent(test_db)

    # a preset made later takes over the rows typed with its name
    preset = add_discount_reason(test_db, "friend")
    row = next(r for r in get_discount_report(test_db)["reasons"] if r["reason_id"] == preset)
    assert (row["name"], row["total"]) == ("friend", 70_000)

    comparison = get_profit_and_loss_comparison(test_db, "2026-10-23", "2026-11-21")  # Aban against Mehr
    by_name = {r["name"]: (r["current"], r["previous"], r["change"]) for r in comparison["discount_reasons"]}
    assert by_name["خرید اول"] == (400_000, 500_000, -100_000) and by_name["friend"] == (70_000, 0, 70_000)
    assert sum(r["current"] for r in comparison["discount_reasons"]) == (
        comparison["current"]["customer_line_discounts"] + comparison["current"]["customer_order_discounts"])
    assert comparison["change"]["customer_order_discounts"] == 110_000 - 100_000
    assert get_profit_and_loss_comparison(test_db)["discount_reasons"] == []


def _named(rows, *fields):
    return {row["name"]: tuple(row[field] for field in fields) for row in rows}


def test_a_rename_keeps_every_past_sale_under_the_new_name(test_db, shop):
    first = shop["reasons"]["خرید اول"]
    mehr = _sell(test_db, shop, {"amount": 100_000, "reason_id": first})  # with a line discount of 400,000
    _sell(test_db, shop, {"amount": 50_000, "reason_id": first}, items=_items(shop)[1:], order_date="2026-11-02")  # Aban
    period = ("2026-10-23", "2026-11-21")  # Aban against Mehr
    before, compared = get_discount_report(test_db), get_profit_and_loss_comparison(test_db, *period)["discount_reasons"]
    pnl = get_profit_and_loss(test_db)

    update_discount_reason(test_db, first, name="سفارش اول")
    after = get_discount_report(test_db)
    renamed = lambda rows: [{**row, "name": "سفارش اول"} for row in rows]
    assert after["reasons"] == renamed(before["reasons"]) and len(after["reasons"]) == 1
    assert [m["reasons"] for m in after["months"]] == [renamed(m["reasons"]) for m in before["months"]] and len(after["months"]) == 2
    assert _named(after["reasons"], "reason_id", "total", "order_count") == {"سفارش اول": (first, 550_000, 2)}
    now = get_profit_and_loss_comparison(test_db, *period)["discount_reasons"]
    assert now == renamed(compared) and _named(now, "current", "previous") == {"سفارش اول": (50_000, 500_000)}
    assert get_profit_and_loss(test_db) == pnl
    assert get_order(test_db, mehr)["order"]["order_discount"]["reason"] == "سفارش اول"

    # a new preset with the old name starts empty: the past stays with the renamed one
    add_discount_reason(test_db, "خرید اول")
    assert get_discount_report(test_db) == after
    _consistent(test_db)


def test_a_rename_also_keeps_the_sales_typed_before_the_preset_existed(test_db, shop):
    typed = [{**_items(shop)[0], "discount_reason_id": None, "discount_reason": "Friend"}]
    mehr = _sell(test_db, shop, {"amount": 70_000, "reason": "friend "}, items=typed)
    _sell(test_db, shop, {"amount": 30_000, "reason": "Friend"}, items=_items(shop)[1:], order_date="2026-11-02")
    other = _sell(test_db, shop, {"amount": 9_000, "reason": "Friends"}, items=_items(shop)[1:], order_date="2026-11-02")
    _consignment_sale(test_db, shop)
    amounts = "SELECT id, list_price, discount_amount, order_discount_share, unit_price FROM order_items ORDER BY id"
    rows, pnl = [tuple(r) for r in test_db.execute(amounts)], get_profit_and_loss(test_db)
    preset = add_discount_reason(test_db, "friend")
    assert _named(get_discount_report(test_db)["reasons"], "reason_id", "total") == {"friend": (preset, 500_000), "Friends": (None, 9_000)}

    update_discount_reason(test_db, preset, name="دوست")
    report = get_discount_report(test_db)
    assert _named(report["reasons"], "reason_id", "total") == {"دوست": (preset, 500_000), "Friends": (None, 9_000)}
    assert [_named(m["reasons"], "total").get("دوست") for m in report["months"]] == [(30_000,), (470_000,)]
    # only the label moved: the line keeps its typed text, the other text and every amount stay
    line = test_db.execute("SELECT discount_reason_id, discount_reason FROM order_items WHERE order_id = ?", (mehr,)).fetchone()
    assert tuple(line) == (preset, "Friend")
    assert (_row(test_db, mehr)["order_discount_reason_id"], _row(test_db, mehr)["order_discount_reason"]) == (preset, None)
    assert _row(test_db, other)["order_discount_reason"] == "Friends"
    assert [tuple(r) for r in test_db.execute(amounts)] == rows and get_profit_and_loss(test_db) == pnl
    edit_order(test_db, mehr, order_discount={"amount": 80_000, "reason_id": preset})
    assert get_order(test_db, mehr)["order"]["order_discount"]["reason"] == "دوست"
    operations = {e["operation"] for e in list_audit_log(test_db)["items"] if e["action"] == "UPDATE" and e["entity_type"] == "discount_reasons"}
    assert operations == {"update_discount_reason"}
    _consistent(test_db)


def test_the_cash_profit_agrees_with_the_p_and_l(test_db, shop):
    _sell(test_db, shop, {"percent_bps": 1000}, payment_method_id=shop["cash"])
    _sell(test_db, shop, {"amount": 100_000})
    receipts = cash_profit.order_receipts(test_db)
    orders = {o["id"]: o for o in list_orders(test_db)}
    assert [(r["amount"], r["profit"]) for r in receipts] == [
        (orders[r["order_id"]]["customer_total"] - orders[r["order_id"]]["transaction_fee"], orders[r["order_id"]]["profit"])
        for r in receipts]
    _consistent(test_db)


# ------------------------------------------------------------------------------------------------ check s


@pytest.mark.parametrize("sql, words", [
    ("UPDATE order_items SET order_discount_share = order_discount_share + 1 WHERE product_id = {b}", "sum of the lines' shares"),
    ("UPDATE order_items SET order_discount_share = order_discount_share + CASE product_id WHEN {a} THEN 5 WHEN {b} THEN -5 ELSE 0 END",
     "the allocation of order"),
    ("UPDATE orders SET order_discount_amount = 584001", "basis points of 5840005"),
    ("UPDATE orders SET order_discount_amount = 9000000, order_discount_bps = NULL", "0 .. 5840005"),
    ("UPDATE orders SET order_discount_reason_id = 77", "an existing reason"),
    ("UPDATE order_items SET discount_reason_id = 77 WHERE product_id = {a}", "an existing reason"),
])
def test_check_s_names_a_corrupted_discount(test_db, shop, sql, words):
    _sell(test_db, shop, {"percent_bps": 1000})
    test_db.commit()
    assert run(test_db)["s"].status == "PASS"
    raw = writable(test_db)
    raw.execute("PRAGMA foreign_keys = OFF")
    raw.execute(sql.format(a=shop["a"], b=shop["b"]))
    raw.close()
    result = run(test_db)["s"]
    assert result.status == "FAIL" and any(words in row.render() for row in result.fails), [r.render() for r in result.fails]


def test_check_s_names_a_reason_without_an_amount_and_counts_the_orders(test_db, shop):
    _sell(test_db, shop, {"amount": 5})
    order_id = _sell(test_db, shop)
    test_db.commit()
    assert run(test_db)["s"].summary == "1 orders with an order discount"
    raw = writable(test_db)
    raw.execute("UPDATE orders SET order_discount_reason = 'x' WHERE id = ?", (order_id,))
    raw.close()
    assert any("no discount amount" in line for line in fails(run(test_db), "s"))


# ------------------------------------------------------------------------------------------------ the invoice


def _invoice_words(conn, order_id, folder):
    """(text, pages) of the order's invoice."""
    import pdfplumber

    from pdf.invoice import generate_invoice_pdf

    with pdfplumber.open(generate_invoice_pdf(conn, order_id, output_dir=str(folder))) as pdf:
        pages = [page.extract_text() or "" for page in pdf.pages]
        bottoms = [max(word["bottom"] for word in page.extract_words()) for page in pdf.pages]
    return "\n".join(pages), pages, bottoms


def _shown(rial):
    from db.currency import format_display_number
    from pdf import invoice

    return format_display_number(rial, "TOMAN", decimal_mark=invoice.PERSIAN_DECIMAL_MARK).translate(invoice.PERSIAN_DIGIT_MAP)


def test_the_invoice_shows_the_order_discount_and_nothing_of_the_shop(test_db, shop, tmp_path):
    from pdf.invoice import percent_text, prepare_persian

    order_id = _sell(test_db, shop, {"percent_bps": 1000, "reason": "بلک فرایدی"}, postage_cost=1_234_560)
    text, _, _ = _invoice_words(test_db, order_id, tmp_path)
    for rial in (3_600_000, 400_000, 1_250_000, 990_005, 5_840_005, 584_000, 1_800_000, 7_056_005):
        assert _shown(rial) in text, rial
    assert prepare_persian("تخفیف کل فاکتور:") in text and "۱۰" in text and prepare_persian("بلک فرایدی") in text
    for hidden in (360_000, 125_000, 99_000, 3_240_000, 5_256_005, 1_234_560, 40_280, 900_000):  # shares, postage, fee, cost
        assert _shown(hidden) not in text.split(), hidden
    assert [percent_text(b) for b in (1000, 1250, 1205, 10_000, 5)] == ["۱۰٪", "۱۲٫۵٪", "۱۲٫۰۵٪", "۱۰۰٪", "۰٫۰۵٪"]

    plain = _sell(test_db, shop)
    assert prepare_persian("تخفیف کل فاکتور:") not in _invoice_words(test_db, plain, tmp_path)[0]


@pytest.mark.parametrize("count", range(8, 24))
def test_the_totals_with_a_long_reason_never_reach_the_footer(test_db, shop, tmp_path, count):
    """Whatever the number of lines, the block stays above the footer band; a page is added when it must be."""
    from reportlab.lib.pagesizes import A4

    from pdf import invoice

    items = []
    for number in range(count):
        product_id = add_product(test_db, f"Fictional item {number}", cat(test_db, "VINYL"), 1, 1)
        items.append({"product_id": product_id, "quantity": 1, "unit_price": 100_000})
    test_db.execute("UPDATE products SET current_stock = 10, unit_cost = 5")
    test_db.commit()
    order_id = _sell(test_db, shop, {"amount": 100_000, "reason": "دلیل بلند " * 45}, items=items)
    order = get_order(test_db, order_id)["order"]
    invoice._register_fonts()
    assert len(invoice._order_discount_notes(order["order_discount"])) >= 3
    drawn = {}
    original = invoice._draw_totals_section

    def spy(c, o, i, total, y, currency):
        drawn["after"] = original(c, o, i, total, y, currency)
        return drawn["after"]

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(invoice, "_draw_totals_section", spy)
        text, pages, _ = _invoice_words(test_db, order_id, tmp_path)
    assert drawn["after"] >= invoice._content_bottom(A4[0])  # the thank-you line's baseline
    assert _shown(order["order_discount"]["amount"]) in pages[-1]
