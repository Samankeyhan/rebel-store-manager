"""Consignment sales (db/consignments.py, accounting-rules section 24): what the consignee reports sold becomes a CONSIGNMENT
order at the frozen price and cost, moves no stock, undoes with a void, is locked against every ordinary order action, and
reconciles with every report."""

import pytest

from db.adjustments import record_stock_adjustment
from db.consignee_payments import delete_consignee_payment, record_consignee_payment
from db.consignees import add_consignee
from db.consignments import (
    cancel_handover,
    consignee_figures,
    get_handover,
    list_sales,
    open_lines,
    plan_consignment_sale,
    record_consignment_return,
    record_consignment_sale,
    record_handover,
    update_handover,
)
from db.distributions import record_profit_distribution
from db.errors import AppError, ConflictError, ErrorCode, ValidationError
from db.order_edits import edit_order, plan_order_edit
from db.order_voids import correct_order, plan_void, void_order
from db.orders import (
    bulk_update_order_status,
    get_order,
    list_orders,
    record_order,
    set_paid_date,
    update_order_status,
)
from db.partners import add_partner
from db.products import add_product
from db.reports import (
    get_channel_breakdown,
    get_payment_method_report,
    get_product_performance,
    get_profit_and_loss,
)
from db.returns import plan_return, process_return
from db.settlements import get_pending, record_settlement
from tests.helpers import cat, sale_method
from tests.test_integrity_check import run

HANDOVER_DAY = "2026-11-01"
SALE_DAY = "2026-11-05"


@pytest.fixture
def consignee(test_db):
    return add_consignee(test_db, "Test Consignee", default_discount_bps=3000)


def _product(conn, name="Test LP", retail=3000, stock=20, cost=500):
    """A product whose opening stock is a real movement, so the stock replay agrees."""
    product = add_product(conn, name, cat(conn, "VINYL"), retail, 2000)
    record_stock_adjustment(conn, "PRODUCT", product, stock, "ADJUSTMENT", unit_cost=cost)
    return product


@pytest.fixture
def goods(test_db, consignee):
    """10 units of a 3,000 product (cost 500) handed over on HANDOVER_DAY at 30% off: price 2,100 each."""
    product = _product(test_db)
    consignment_id = record_handover(
        test_db, consignee, [{"product_id": product, "quantity": 10}], handover_date=HANDOVER_DAY)
    return {"product": product, "consignment": consignment_id, "line": get_handover(test_db, consignment_id)["lines"][0]["id"]}


def _sell(conn, consignee, line, quantity, day=SALE_DAY, **kwargs):
    return record_consignment_sale(conn, consignee, [{"consignment_line_id": line, "quantity": quantity}], sale_date=day, **kwargs)


def _refused(exc_type, code, function, *args, **kwargs):
    with pytest.raises(exc_type) as info:
        function(*args, **kwargs)
    assert info.value.code == code
    return info.value.details


def _state(conn):
    """Everything an ordinary order action could change: the order rows, items, movements, settlements, audit and counters."""
    return {
        "orders": [tuple(r) for r in conn.execute("SELECT * FROM orders ORDER BY id")],
        "items": [tuple(r) for r in conn.execute("SELECT * FROM order_items ORDER BY id")],
        "movements": conn.execute("SELECT COUNT(*) FROM stock_movements").fetchone()[0],
        "settlements": conn.execute("SELECT COUNT(*) FROM settlements").fetchone()[0],
        "audit": conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0],
        "counters": [tuple(r) for r in conn.execute("SELECT * FROM counters ORDER BY name")],
    }


# ------------------------------------------------------------------ what a sale books


def test_a_sale_books_revenue_and_cogs_at_the_frozen_price_and_cost_and_moves_no_stock(test_db, consignee, goods):
    movements_before = test_db.execute("SELECT COUNT(*) FROM stock_movements").fetchone()[0]
    stock_before = test_db.execute("SELECT current_stock, unit_cost FROM products WHERE id = ?", (goods["product"],)).fetchone()
    order_id = _sell(test_db, consignee, goods["line"], 4, notes=" first four ")

    detail = get_order(test_db, order_id)
    order = detail["order"]
    assert (order["channel"], order["status"], order["consignee_id"], order["customer_name"], order["notes"]) == (
        "CONSIGNMENT", "PENDING", consignee, "Test Consignee", "first four")
    assert order["invoice_number"] == "INV-000001" and order["order_date"][:10] in ("2026-11-04", "2026-11-05")
    assert (order["payment_method_id"], order["transaction_fee"], order["shipping_charge"], order["postage_cost"],
            order["packaging_cost"], order["packaging_kit_id"], order["settlement_id"], order["paid_date"]) == (
        None, 0, 0, 0, 0, None, None, None)
    (item,) = detail["items"]
    # list 3,000 x 4 = 12,000; the 30% discount 900 x 4 = 3,600; revenue 4 x 2,100 = 8,400; cost 4 x 500
    assert (item["quantity"], item["list_price"], item["discount_amount"], item["unit_price"], item["unit_cost_at_time"],
            item["consignment_line_id"], item["list_unit_price"]) == (4, 12_000, 3_600, 2_100, 500, goods["line"], 3_000)
    assert (detail["customer_total"], detail["profit"]) == (8_400, 6_400)
    assert order["consignment_payment"] == {"paid": 0, "outstanding": 8_400, "status": "UNPAID"}

    pnl = get_profit_and_loss(test_db)
    assert (pnl["total_revenue"], pnl["cogs"], pnl["gross_profit"], pnl["order_count"], pnl["net_profit"]) == (8_400, 2_000, 6_400, 1, 6_400)
    assert test_db.execute("SELECT COUNT(*) FROM stock_movements").fetchone()[0] == movements_before  # nothing moved
    assert test_db.execute("SELECT COUNT(*) FROM stock_movements WHERE reference_order_id = ?", (order_id,)).fetchone()[0] == 0
    stock_after = test_db.execute("SELECT current_stock, unit_cost FROM products WHERE id = ?", (goods["product"],)).fetchone()
    assert tuple(stock_after) == tuple(stock_before)
    line = get_handover(test_db, goods["consignment"])["lines"][0]
    assert (line["sold"], line["returned"], line["out"]) == (4, 0, 6)
    assert consignee_figures(test_db)[consignee] == {"units_out": 6, "value_out_cost": 3_000, "value_out_price": 12_600, "owed": 8_400}
    (sale,) = list_sales(test_db, consignee)
    assert (sale["order_id"], sale["total"], sale["cogs"], sale["units"], sale["paid"], sale["outstanding"], sale["payment_status"]) == (
        order_id, 8_400, 2_000, 4, 0, 8_400, "UNPAID")


def test_a_fixed_price_above_retail_has_no_discount_and_a_free_price_books_the_whole_discount(test_db, consignee, goods):
    update_handover(test_db, goods["consignment"], lines=[{"line_id": goods["line"], "unit_price": 3_500}])
    above = get_order(test_db, _sell(test_db, consignee, goods["line"], 2))
    item = above["items"][0]
    assert (item["list_price"], item["discount_amount"], item["unit_price"], item["list_unit_price"]) == (7_000, 0, 3_500, 3_500)
    assert above["customer_total"] == 7_000
    free_product = _product(test_db, "Free LP")
    free = record_handover(test_db, consignee, [{"product_id": free_product, "quantity": 2, "unit_price": 0}], handover_date=HANDOVER_DAY)
    zero = get_order(test_db, _sell(test_db, consignee, get_handover(test_db, free)["lines"][0]["id"], 2))
    assert (zero["items"][0]["list_price"], zero["items"][0]["discount_amount"], zero["customer_total"]) == (6_000, 6_000, 0)
    assert zero["order"]["consignment_payment"] == {"paid": 0, "outstanding": 0, "status": "PAID"}  # nothing is owed


def test_one_sale_can_take_lines_of_two_hand_overs_and_each_keeps_its_own_price(test_db, consignee, goods):
    other_product = _product(test_db, "Other LP", retail=5_000, cost=1_000)
    second = record_handover(test_db, consignee, [{"product_id": other_product, "quantity": 5}], handover_date=HANDOVER_DAY, discount_bps=2000)
    other_line = get_handover(test_db, second)["lines"][0]["id"]  # price 5,000 x 80% = 4,000
    order_id = record_consignment_sale(test_db, consignee, [
        {"consignment_line_id": goods["line"], "quantity": 3}, {"consignment_line_id": other_line, "quantity": 2}], sale_date=SALE_DAY)
    detail = get_order(test_db, order_id)
    assert [(i["quantity"], i["unit_price"], i["unit_cost_at_time"]) for i in detail["items"]] == [(3, 2_100, 500), (2, 4_000, 1_000)]
    assert detail["customer_total"] == 3 * 2_100 + 2 * 4_000
    assert detail["profit"] == 3 * 2_100 + 2 * 4_000 - 3 * 500 - 2 * 1_000


def test_the_sale_day_defaults_to_now_and_a_sale_is_numbered_like_any_order(test_db, consignee, goods):
    first = record_consignment_sale(test_db, consignee, [{"consignment_line_id": goods["line"], "quantity": 1}])
    web = record_order(test_db, "WEBSITE", [{"product_id": _product(test_db, "Web LP"), "quantity": 1, "unit_price": 3_000}],
                       payment_method_id=sale_method(test_db), status="PENDING")
    second = record_consignment_sale(test_db, consignee, [{"consignment_line_id": goods["line"], "quantity": 1}])
    numbers = [get_order(test_db, i)["order"]["invoice_number"] for i in (first, web, second)]
    assert numbers == ["INV-000001", "INV-000002", "INV-000003"]


# ------------------------------------------------------------------ preview and refusals


def test_the_preview_announces_what_the_write_books_and_writes_nothing(test_db, consignee, goods):
    before = _state(test_db)
    lines = [{"consignment_line_id": goods["line"], "quantity": 4}]
    preview = plan_consignment_sale(test_db, consignee, lines, SALE_DAY)
    assert preview["blockers"] == [] and preview["sale_day"] == SALE_DAY
    (line,) = preview["lines"]
    assert (line["unit_price"], line["unit_cost"], line["out"], line["line_total"], line["line_cost"], line["consignment_number"]) == (
        2_100, 500, 10, 8_400, 2_000, "CON-000001")
    assert (preview["revenue"], preview["cogs"], preview["profit"]) == (8_400, 2_000, 6_400)
    assert _state(test_db) == before
    order = get_order(test_db, record_consignment_sale(test_db, consignee, lines, SALE_DAY))
    assert (order["customer_total"], order["profit"]) == (preview["revenue"], preview["profit"])


def test_every_refusal_is_a_blocker_in_the_preview_and_the_write_raises_the_first(test_db, consignee, goods):
    other = add_consignee(test_db, "Someone Else")
    before = _state(test_db)
    preview = plan_consignment_sale(test_db, other, [{"consignment_line_id": goods["line"], "quantity": 99}], "2999-01-01")
    assert [b["code"] for b in preview["blockers"]] == ["DATE_IN_FUTURE", "CONSIGNMENT_LINE_MISMATCH"]
    preview = plan_consignment_sale(test_db, consignee, [{"consignment_line_id": goods["line"], "quantity": 99}], "2026-10-01")
    assert [b["code"] for b in preview["blockers"]] == ["CONSIGNMENT_DATE_BEFORE_HANDOVER", "CONSIGNMENT_QUANTITY_EXCEEDS_OUT"]
    assert _state(test_db) == before


def test_sale_refusals_write_nothing(test_db, consignee, goods):
    other = add_consignee(test_db, "Someone Else")
    first = _sell(test_db, consignee, goods["line"], 6)
    before = _state(test_db)
    line = goods["line"]

    details = _refused(ConflictError, ErrorCode.CONSIGNMENT_QUANTITY_EXCEEDS_OUT, _sell, test_db, consignee, line, 5)
    assert details == {"index": 0, "consignment_line_id": line, "product_id": goods["product"], "product_name": "Test LP",
                       "out": 4, "requested": 5}
    details = _refused(ConflictError, ErrorCode.CONSIGNMENT_LINE_MISMATCH, _sell, test_db, other, line, 1)
    assert details == {"index": 0, "consignment_line_id": line}
    _refused(ConflictError, ErrorCode.CONSIGNMENT_LINE_MISMATCH, _sell, test_db, consignee, 9999, 1)
    _refused(ConflictError, ErrorCode.CONSIGNMENT_DUPLICATE_ITEM, record_consignment_sale, test_db, consignee, [
        {"consignment_line_id": line, "quantity": 1}, {"consignment_line_id": line, "quantity": 1}], sale_date=SALE_DAY)
    details = _refused(ValidationError, ErrorCode.CONSIGNMENT_DATE_BEFORE_HANDOVER, _sell, test_db, consignee, line, 1, day="2026-10-31")
    assert (details["handover_date"], details["date"]) == (HANDOVER_DAY, "2026-10-31")
    _refused(ValidationError, ErrorCode.DATE_IN_FUTURE, _sell, test_db, consignee, line, 1, day="2999-01-01")
    for quantity in (0, -1, 1.5):
        with pytest.raises(ValidationError):
            _sell(test_db, consignee, line, quantity)
    with pytest.raises(ValidationError) as info:
        record_consignment_sale(test_db, consignee, [])
    assert info.value.field == "lines"
    # a valid line next to an invalid one: all or nothing, and no INV number is used up
    details = _refused(ConflictError, ErrorCode.CONSIGNMENT_LINE_MISMATCH, record_consignment_sale, test_db, consignee, [
        {"consignment_line_id": line, "quantity": 1}, {"consignment_line_id": line + 1000, "quantity": 1}])
    assert details["index"] == 1
    assert _state(test_db) == before
    assert get_order(test_db, first)["order"]["invoice_number"] == "INV-000001"


def test_a_sale_from_a_cancelled_hand_over_or_on_a_closed_day_is_refused(test_db, consignee, goods):
    spare = record_handover(test_db, consignee, [{"product_id": _product(test_db, "Spare LP"), "quantity": 2}], handover_date=HANDOVER_DAY)
    spare_line = get_handover(test_db, spare)["lines"][0]["id"]
    cancel_handover(test_db, spare, "mistake")
    _refused(ConflictError, ErrorCode.CONSIGNMENT_LINE_MISMATCH, _sell, test_db, consignee, spare_line, 1)
    add_partner(test_db, "Solo", 100.0)
    distribution = record_profit_distribution(test_db, "2026-11-01", "2026-11-10", 0, allow_exceeding=True)
    before = _state(test_db)
    details = _refused(ConflictError, ErrorCode.PERIOD_ALREADY_DISTRIBUTED, _sell, test_db, consignee, goods["line"], 1, day="2026-11-10")
    assert details == {"distribution_id": distribution, "period_end": "2026-11-10", "date": "2026-11-10"}
    assert [b["code"] for b in plan_consignment_sale(
        test_db, consignee, [{"consignment_line_id": goods["line"], "quantity": 1}], "2026-11-10")["blockers"]] == ["PERIOD_ALREADY_DISTRIBUTED"]
    assert _state(test_db) == before
    assert get_order(test_db, _sell(test_db, consignee, goods["line"], 1, day="2026-11-11"))["order"]["status"] == "PENDING"


def test_returns_and_sales_share_the_units_that_are_out(test_db, consignee, goods):
    _sell(test_db, consignee, goods["line"], 6)
    record_consignment_return(test_db, consignee, [{"consignment_line_id": goods["line"], "quantity": 3}])
    line = get_handover(test_db, goods["consignment"])["lines"][0]
    assert (line["sold"], line["returned"], line["out"]) == (6, 3, 1)
    _refused(ConflictError, ErrorCode.CONSIGNMENT_QUANTITY_EXCEEDS_OUT, _sell, test_db, consignee, goods["line"], 2)
    _refused(ConflictError, ErrorCode.CONSIGNMENT_QUANTITY_EXCEEDS_OUT, record_consignment_return, test_db, consignee,
             [{"consignment_line_id": goods["line"], "quantity": 2}])
    _sell(test_db, consignee, goods["line"], 1)
    assert open_lines(test_db, consignee) == []


# ------------------------------------------------------------------ undo (a void)


def test_voiding_a_sale_undoes_it_completely(test_db, consignee, goods):
    pnl_before = get_profit_and_loss(test_db)
    order_id = _sell(test_db, consignee, goods["line"], 4)
    preview = plan_void(test_db, order_id)
    assert preview["blockers"] == [] and preview["products"] == [] and preview["materials"] == []
    assert preview["customer_total"] == 8_400 and preview["pending_settlement"] == 0
    movements = test_db.execute("SELECT COUNT(*) FROM stock_movements").fetchone()[0]

    void_order(test_db, order_id, "  reported twice ")

    order = get_order(test_db, order_id)["order"]
    assert (order["status"], order["void_reason"], order["consignee_id"]) == ("VOIDED", "reported twice", consignee)
    assert get_profit_and_loss(test_db) == pnl_before
    assert test_db.execute("SELECT COUNT(*) FROM stock_movements").fetchone()[0] == movements  # still nothing moved
    line = get_handover(test_db, goods["consignment"])["lines"][0]
    assert (line["sold"], line["out"]) == (0, 10)
    assert consignee_figures(test_db)[consignee]["owed"] == 0
    assert list_sales(test_db, consignee) == []
    assert [s["status"] for s in list_sales(test_db, consignee, include_voided=True)] == ["VOIDED"]
    assert list_sales(test_db, consignee, include_voided=True)[0]["outstanding"] == 0
    _refused(ConflictError, ErrorCode.ORDER_ALREADY_VOIDED, void_order, test_db, order_id, "again")
    cancel_handover(test_db, goods["consignment"], "now nothing was sold")  # no active sale any more
    assert get_handover(test_db, goods["consignment"])["status"] == "CANCELLED"


def test_a_sale_with_payments_cannot_be_voided_until_they_are_deleted(test_db, consignee, goods):
    order_id = _sell(test_db, consignee, goods["line"], 4)  # owes 8,400
    first = record_consignee_payment(test_db, consignee, "2026-11-06", 3_000, "CASH")
    second = record_consignee_payment(test_db, consignee, "2026-11-07", 1_000, "CARD")
    before = _state(test_db)
    details = _refused(ConflictError, ErrorCode.CONSIGNMENT_SALE_HAS_PAYMENTS, void_order, test_db, order_id, "mistake")
    assert details == {"order_id": order_id, "paid": 4_000, "payment_ids": [first, second]}
    assert [b["code"] for b in plan_void(test_db, order_id)["blockers"]] == ["CONSIGNMENT_SALE_HAS_PAYMENTS"]
    assert _state(test_db) == before
    delete_consignee_payment(test_db, first)
    delete_consignee_payment(test_db, second)
    void_order(test_db, order_id, "mistake")
    assert get_order(test_db, order_id)["order"]["status"] == "VOIDED"


def test_voiding_a_sale_on_a_closed_day_is_refused(test_db, consignee, goods):
    order_id = _sell(test_db, consignee, goods["line"], 4)
    add_partner(test_db, "Solo", 100.0)
    record_profit_distribution(test_db, "2026-11-01", "2026-11-10", 0, allow_exceeding=True)
    _refused(ConflictError, ErrorCode.PERIOD_ALREADY_DISTRIBUTED, void_order, test_db, order_id, "mistake")
    assert get_order(test_db, order_id)["order"]["status"] == "PENDING"


# ------------------------------------------------------------------ the order guards: one test per write path


@pytest.fixture
def sale(test_db, consignee, goods):
    return _sell(test_db, consignee, goods["line"], 4)


def test_guard_status_change(test_db, sale):
    before = _state(test_db)
    for target in ("PAID", "COMPLETED", "PENDING", "CANCELLED", "REFUNDED"):
        details = _refused(ConflictError, ErrorCode.CONSIGNMENT_ORDER_LOCKED, update_order_status, test_db, sale, target)
        assert details == {"order_id": sale, "action": "status"}
    assert _state(test_db) == before


def test_guard_bulk_status(test_db, sale):
    before = _state(test_db)
    details = _refused(ConflictError, ErrorCode.CONSIGNMENT_ORDER_LOCKED, bulk_update_order_status, test_db, [sale])
    assert details == {"order_id": sale, "action": "bulk_status"}
    assert _state(test_db) == before


def test_guard_edit_and_edit_preview_but_the_text_fields_stay_editable(test_db, sale):
    before = _state(test_db)
    for changes in ({"shipping_charge": 5_000}, {"order_date": "2026-11-02"}, {"payment_method_id": 1}, {"postage_cost": 1},
                    {"transaction_fee": 1}, {"packaging_kit_id": None}, {"paid_date": "2026-11-05"},
                    {"items": [{"product_id": 1, "quantity": 1, "unit_price": 1}]}, {"notes": "x", "shipping_charge": 1}):
        for action in (lambda c, o, ch: edit_order(c, o, **ch), plan_order_edit):
            details = _refused(ConflictError, ErrorCode.CONSIGNMENT_ORDER_LOCKED, action, test_db, sale, changes)
            assert details == {"order_id": sale, "action": "edit"}
    assert _state(test_db) == before
    edit_order(test_db, sale, notes="  by hand ", customer_name="Mahdiyar", payment_reference="ref-1")
    order = get_order(test_db, sale)["order"]
    assert (order["notes"], order["customer_name"], order["payment_reference"]) == ("by hand", "Mahdiyar", "ref-1")
    assert get_order(test_db, sale)["customer_total"] == 8_400


def test_guard_return_and_cancel(test_db, sale):
    before = _state(test_db)
    for target in ("CANCELLED", "REFUNDED"):
        details = _refused(ConflictError, ErrorCode.CONSIGNMENT_ORDER_LOCKED, process_return, test_db, sale, target)
        assert details == {"order_id": sale, "action": "return"}
        preview = plan_return(test_db, sale, target)
        assert [b["code"] for b in preview["blockers"]] == ["CONSIGNMENT_ORDER_LOCKED"]
        assert preview["products"] == [] and preview["materials"] == []
    assert _state(test_db) == before


def test_guard_set_paid_date(test_db, sale):
    before = _state(test_db)
    details = _refused(ConflictError, ErrorCode.CONSIGNMENT_ORDER_LOCKED, set_paid_date, test_db, sale, "2026-11-06")
    assert details == {"order_id": sale, "action": "paid_date"}
    assert _state(test_db) == before


def test_guard_correct(test_db, sale):
    before = _state(test_db)
    details = _refused(ConflictError, ErrorCode.CONSIGNMENT_ORDER_LOCKED, correct_order, test_db, sale, "wrong", "WEBSITE",
                       [{"product_id": 1, "quantity": 1, "unit_price": 1}], payment_method_id=1)
    assert details == {"order_id": sale, "action": "correct"}
    assert get_order(test_db, sale)["order"]["status"] == "PENDING"  # not voided
    assert _state(test_db) == before


def test_guard_creating_an_order_with_the_consignment_channel(test_db, goods):
    method = sale_method(test_db)
    before = _state(test_db)
    with pytest.raises(ValidationError) as info:
        record_order(test_db, "CONSIGNMENT", [{"product_id": goods["product"], "quantity": 1, "unit_price": 1}],
                     payment_method_id=method, status="PENDING")
    assert info.value.field == "channel"
    assert _state(test_db) == before


def test_a_consignment_sale_is_never_pending_settlement(test_db, consignee, goods, sale):
    web = record_order(test_db, "WEBSITE", [{"product_id": _product(test_db, "Web LP"), "quantity": 1, "unit_price": 3_000}],
                       payment_method_id=sale_method(test_db), status="PAID")
    assert sale not in [o["id"] for o in list_orders(test_db, settlement_state="pending")]
    assert [o["id"] for o in list_orders(test_db, settlement_state="pending")] == [web]
    pending = repr(get_pending(test_db))
    assert get_order(test_db, web)["order"]["invoice_number"] in pending
    assert get_order(test_db, sale)["order"]["invoice_number"] not in pending
    method = sale_method(test_db)
    before = _state(test_db)
    with pytest.raises(AppError):
        record_settlement(test_db, method, "2026-11-20", 8_400, order_ids=[sale])
    assert _state(test_db) == before


# ------------------------------------------------------------------ the reports agree


def test_every_report_agrees_with_consignment_sales_present(test_db, consignee, goods):
    web = record_order(test_db, "WEBSITE", [{"product_id": _product(test_db, "Web LP", retail=10_000, cost=2_000), "quantity": 2,
                                             "unit_price": 10_000}], payment_method_id=sale_method(test_db), status="PAID",
                       order_date=SALE_DAY, shipping_charge=1_000)
    _sell(test_db, consignee, goods["line"], 4)
    _sell(test_db, consignee, goods["line"], 2, day="2026-11-09")
    voided = _sell(test_db, consignee, goods["line"], 1, day="2026-11-10")
    void_order(test_db, voided, "mistake")  # leaves every figure

    pnl = get_profit_and_loss(test_db)
    # web: items 20,000 + shipping 1,000, cogs 4,000 (fee 0); consignment: 6 x 2,100 = 12,600 and 6 x 500 = 3,000
    assert (pnl["items_revenue"], pnl["shipping_revenue"], pnl["total_revenue"], pnl["cogs"], pnl["order_count"]) == (
        32_600, 1_000, 33_600, 7_000, 3)

    channels = get_channel_breakdown(test_db)
    assert {row["channel"] for row in channels} == {"WEBSITE", "CONSIGNMENT"}
    consignment = next(row for row in channels if row["channel"] == "CONSIGNMENT")
    assert (consignment["order_count"], consignment["total_revenue"], consignment["total_profit"]) == (2, 12_600, 9_600)
    assert sum(r["order_count"] for r in channels) == pnl["order_count"]
    assert sum(r["total_revenue"] for r in channels) == pnl["total_revenue"]
    assert sum(r["total_profit"] for r in channels) == pnl["gross_profit"]

    products = get_product_performance(test_db)
    assert sum(r["total_revenue"] for r in products) == pnl["items_revenue"]
    assert sum(r["total_cost"] for r in products) == pnl["cogs"]
    sold = next(r for r in products if r["product_name"] == "Test LP")
    assert (sold["units_sold"], sold["total_revenue"], sold["total_cost"]) == (6, 12_600, 3_000)

    methods = get_payment_method_report(test_db)
    assert sum(r["order_count"] for r in methods) == pnl["order_count"]
    assert sum(r["customer_total"] for r in methods) == pnl["total_revenue"]
    assert sum(r["transaction_fees"] for r in methods) == pnl["transaction_fees"]
    no_method = next(r for r in methods if r["payment_method_id"] is None)
    assert (no_method["order_count"], no_method["customer_total"]) == (2, 12_600)  # the consignment revenue
    assert no_method["pending_expected"] == 0 and no_method["settled_expected"] == 0

    # dated: the first sale only
    day = get_profit_and_loss(test_db, "2026-11-05", "2026-11-05")
    assert (day["total_revenue"], day["order_count"]) == (21_000 + 8_400, 2)
    assert web  # the web order is the other order of that day

    results = run(test_db)
    assert {k: r.status for k, r in results.items() if k != "d3"} == {k: "PASS" for k in (
        "a", "b", "c", "d1", "d2", "d4", "e", "f", "g", "h", "i", "j", "k", "l", "m", "n", "o")}, [
        r.render() for r in sum((x.fails for x in results.values()), [])]


# ------------------------------------------------------------------ the orders list


def test_the_orders_list_carries_a_consignment_sales_payment_status_and_filters_by_the_channel(test_db, consignee, goods):
    web = record_order(test_db, "WEBSITE", [{"product_id": _product(test_db, "Web LP"), "quantity": 1, "unit_price": 3_000}],
                       payment_method_id=sale_method(test_db), status="PENDING")
    a = _sell(test_db, consignee, goods["line"], 4)  # 8,400
    b = _sell(test_db, consignee, goods["line"], 2, day="2026-11-09")  # 4,200
    voided = _sell(test_db, consignee, goods["line"], 1, day="2026-11-10")
    void_order(test_db, voided, "mistake")
    record_consignee_payment(test_db, consignee, "2026-11-12", 10_000, "CASH")  # A in full, B 1,600

    rows = {o["id"]: o for o in list_orders(test_db)}
    assert set(rows) == {web, a, b}  # the voided sale is left out, as for every order
    assert rows[web]["consignment_payment"] is None and rows[web]["consignee_id"] is None
    assert rows[a]["consignment_payment"] == {"paid": 8_400, "outstanding": 0, "status": "PAID"}
    assert rows[b]["consignment_payment"] == {"paid": 1_600, "outstanding": 2_600, "status": "PARTIAL"}
    assert [o["id"] for o in list_orders(test_db, channel="CONSIGNMENT")] == [b, a]  # newest first
    assert rows[a]["consignment_payment"] == get_order(test_db, a)["order"]["consignment_payment"]
    assert "consignment_paid" not in rows[a]
    assert list_orders(test_db, channel="CONSIGNMENT", status="VOIDED")[0]["id"] == voided
    with pytest.raises(ValidationError):
        list_orders(test_db, channel="NOWHERE")
