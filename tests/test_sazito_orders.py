"""db/sazito_orders.py and db/sazito_mapping.py (accounting-rules section 29). Fictional data only."""

import json

import pytest

import db.orders
from db.awaiting import list_awaiting
from db.errors import AppError, ConflictError, ErrorCode, InsufficientStockError, NotFoundError, ValidationError
from db.order_edits import edit_order
from db.order_voids import correct_order, void_order
from db.orders import get_order, record_order
from db.packaging import create_kit, deactivate_kit
from db.products import deactivate_product
from db.reports import get_profit_and_loss
from db.sazito_mapping import (
    get_link, list_discount_codes, list_payment_types, list_variants, set_link_settings, set_variant_products,
)
from db.sazito_orders import (
    confirm_sazito_order, count_waiting, get_sazito_order, ignore_sazito_order, link_to_order, list_sazito_orders, mark_handled,
    put_back, receive_orders, suggest_kit,
)
from tests.helpers import sale_method
from tests.sazito_shop import NUMBER, PRIVATE, line, raw_order, reason, receive, sazito_shop
from tools.integrity_check.checks import run_checks


@pytest.fixture
def shop(test_db):
    return sazito_shop(test_db)


def _codes(order: dict) -> list[str]:
    return [issue["code"] for issue in order["draft"]["issues"]]


def _refused(code, call, *args, **kwargs) -> AppError:
    with pytest.raises(AppError) as caught:
        call(*args, **kwargs)
    assert caught.value.code == code, caught.value
    return caught.value


def _orders(conn) -> int:
    return conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]


def _confirm(conn, order, **more) -> dict:
    order_id = confirm_sazito_order(conn, order["sazito_id"], order["fingerprint"], None, **more)
    return get_order(conn, order_id) | {"id": order_id}


def _t(conn):
    return next(r for r in run_checks(conn, 24) if r.key == "t")


# ---------------------------------------------------------------- receiving


def test_the_same_order_twice_is_one_row_and_no_sale(test_db, shop):
    before = get_profit_and_loss(test_db)
    assert receive_orders(test_db, [raw_order()]) == {"new": 1, "changed": 0, "unchanged": 0, "skipped": 0, "unreadable": []}
    log = test_db.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    assert receive_orders(test_db, [raw_order(), raw_order()])["unchanged"] == 2
    assert test_db.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == log
    assert [o["order_number"] for o in list_sazito_orders(test_db)] == [NUMBER]
    assert _orders(test_db) == 0 and get_profit_and_loss(test_db) == before


def test_nothing_comes_in_before_the_start_or_without_one(test_db, shop):
    early = raw_order(502, created="2026-11-30T20:29:59Z")  # one second before midnight in Tehran
    first = raw_order(503, created="2026-11-30T20:30:00Z")
    failed = raw_order(504, status="failed")
    assert receive_orders(test_db, [early, first, failed]) == {"new": 1, "changed": 0, "unchanged": 0, "skipped": 2, "unreadable": []}
    set_link_settings(test_db, import_from=None)
    assert receive_orders(test_db, [raw_order()])["skipped"] == 1


def test_one_unreadable_order_does_not_stop_the_others(test_db, shop):
    broken = raw_order(502) | {"created_at": None}
    result = receive_orders(test_db, [broken, "nonsense", raw_order()])
    assert result["new"] == 1 and result["unreadable"] == [502, None]


def test_an_older_answer_never_replaces_a_newer_one(test_db, shop):
    newer = raw_order(lines=[line(quantity=2)], updated="2026-12-21T10:00:00Z")
    receive_orders(test_db, [newer])
    assert receive_orders(test_db, [raw_order()])["unchanged"] == 1
    assert get_sazito_order(test_db, 501)["snapshot"]["lines"][0]["quantity"] == 2


def test_the_database_and_its_log_hold_nothing_private(test_db, shop):
    _confirm(test_db, receive(test_db, raw_order(comment="ring twice"), {901: shop["tape"]}))
    everything = "\n".join(test_db.iterdump())
    assert [value for value in PRIVATE if value in everything] == []
    logged = "".join(r[0] or "" for r in test_db.execute("SELECT after_json FROM audit_log WHERE entity_type = 'sazito_orders'"))
    assert logged and "Nobody" not in logged and "09120000000" not in logged


def test_an_announced_order_keeps_the_first_moment(test_db, shop):
    receive_orders(test_db, [raw_order()])
    assert test_db.execute("SELECT announced_at FROM sazito_orders").fetchone()[0] is None
    receive_orders(test_db, [raw_order()], announced=True)
    assert test_db.execute("SELECT announced_at FROM sazito_orders").fetchone()[0] is not None


# ---------------------------------------------------------------- confirming


def test_a_confirmed_order_is_a_normal_paid_website_sale(test_db, shop):
    raw = raw_order(lines=[line(price=300_000, quantity=2), line(902, 450_000, raw=600_000, title="Sample Shirt")], code="First",
                    discount=105_000, comment="please wrap it", paid_at="2026-12-20T20:45:00Z")
    order = receive(test_db, raw, {901: shop["tape"], 902: shop["shirt"]})
    assert _codes(order) == ["SALE_REASON"]
    sale = _confirm(test_db, order, sale_reason_id=reason(test_db, "بلک فرایدی"))
    row, items = sale["order"], sale["items"]
    assert (row["channel"], row["status"], row["sazito_order_number"], row["stock_committed"]) == ("WEBSITE", "PAID", NUMBER, 1)
    assert row["order_date"] == "2026-12-20 09:15:00" and row["paid_date"] == "2026-12-21"  # 00:15 in Tehran
    assert (row["customer_name"], row["customer_phone"], row["customer_city"], row["customer_province"]) == (
        "Nobody Fictional", "09120000000", "تبریز", "آذربایجان شرقی")
    assert [(i["product_id"], i["quantity"], i["list_price"], i["discount_amount"], i["discount_reason_id"]) for i in items] == [
        (shop["tape"], 2, 6_000_000, 0, None), (shop["shirt"], 1, 6_000_000, 1_500_000, reason(test_db, "بلک فرایدی"))]
    assert row["order_discount"]["amount"] == 1_050_000 and row["order_discount"]["reason_id"] == reason(test_db, "خرید اول")
    assert sale["customer_total"] == 11_250_000 == order["snapshot"]["total"]
    assert row["transaction_fee"] == 61_250  # 0.5% + 5,000
    assert row["notes"] == "توضیح مشتری: please wrap it"
    assert test_db.execute("SELECT current_stock FROM products WHERE id = ?", (shop["tape"],)).fetchone()[0] == 18
    kept = get_sazito_order(test_db, 501)
    assert (kept["state"], kept["order_id"], kept["is_linked"], kept["needs_attention"], kept["draft"]) == ("CONFIRMED", sale["id"], 0, 0, None)
    assert count_waiting(test_db) == {"new": 0, "attention": 0} and _t(test_db).status == "PASS"


def test_a_second_confirmation_is_refused(test_db, shop):
    order = receive(test_db, raw_order(), {901: shop["tape"]})
    first = _confirm(test_db, order)
    error = _refused(ErrorCode.SAZITO_ORDER_WRONG_STATE, _confirm, test_db, order)
    assert error.details == {"sazito_id": 501, "state": "CONFIRMED", "order_id": first["id"]} and _orders(test_db) == 1


def test_an_order_that_changed_since_it_was_shown_is_refused(test_db, shop):
    seen = receive(test_db, raw_order(), {901: shop["tape"]})
    receive_orders(test_db, [raw_order(lines=[line(quantity=2)], updated="2026-12-21T10:00:00Z")])
    for action in (lambda f: confirm_sazito_order(test_db, 501, f, None), lambda f: ignore_sazito_order(test_db, 501, f, "x")):
        _refused(ErrorCode.SAZITO_ORDER_CHANGED, action, seen["fingerprint"])
    assert _orders(test_db) == 0


def test_a_new_shipping_status_does_not_disturb_the_review(test_db, shop):
    seen = receive(test_db, raw_order(), {901: shop["tape"]})
    receive_orders(test_db, [raw_order(status="shipped", updated="2026-12-21T10:00:00Z")])
    assert _confirm(test_db, seen)["order"]["status"] == "PAID"


@pytest.mark.parametrize("more, code", [
    ({"status": "cancelled"}, "CANCELLED"), ({"payment_status": "waiting_for_approval"}, "NOT_PAID"), ({"receipts": []}, "NOT_PAID"),
    ({"status": "teleported"}, "UNKNOWN_STATUS"), ({"final_total": 480_001}, "TOTALS"), ({"vat": 9_000}, "VAT"),
    ({"code": "First", "discount": 300_001}, "DISCOUNT_TOO_LARGE"), ({"lines": [line(999)]}, "PRODUCT_UNMAPPED"),
])
def test_a_block_cannot_be_accepted_away(test_db, shop, more, code):
    receive_orders(test_db, [raw_order(500)])  # so that variant 901 is known
    set_variant_products(test_db, [{"variant_id": 901, "product_id": shop["tape"]}])
    order = receive(test_db, raw_order(**more))
    assert code in _codes(order)
    error = _refused(ErrorCode.SAZITO_ORDER_BLOCKED, _confirm, test_db, order, accept=_codes(order), payment_method_id=shop["zarinpal"],
                     order_discount_reason_id=reason(test_db, "خرید اول"))
    assert code in error.details["issues"] and _orders(test_db) == 0


def test_an_archived_product_blocks(test_db, shop):
    order = receive(test_db, raw_order(), {901: shop["tape"]})
    deactivate_product(test_db, shop["tape"])
    assert _codes(get_sazito_order(test_db, 501)) == ["PRODUCT_INACTIVE"]
    _refused(ErrorCode.SAZITO_ORDER_BLOCKED, _confirm, test_db, order)


@pytest.mark.parametrize("paid, words", [(400_000, "80,000 تومان مشتری بدهکار است"), (500_000, "20,000 تومان باید به مشتری برگردد")])
def test_a_payment_that_differs_needs_a_yes_and_is_in_the_note(test_db, shop, paid, words):
    order = receive(test_db, raw_order(paid=paid), {901: shop["tape"]})
    assert _codes(order) == ["PAID_DIFFERENT"] and order["draft"]["customer_owes"] == (480_000 - paid) * 10
    assert _refused(ErrorCode.SAZITO_ORDER_BLOCKED, _confirm, test_db, order).details["issues"] == ["PAID_DIFFERENT"]
    sale = _confirm(test_db, order, accept=["PAID_DIFFERENT"])
    assert sale["customer_total"] == 4_800_000 and words in sale["order"]["notes"]


def test_a_payment_adjustment_needs_a_yes(test_db, shop):
    order = receive(test_db, raw_order(adjustment=-5_000), {901: shop["tape"]})
    assert _codes(order) == ["ADJUSTMENT"] and _confirm(test_db, order, accept=["ADJUSTMENT"])["customer_total"] == 4_800_000


@pytest.mark.parametrize("code_part, credit, winner", [(30_000, 50_000, "اعتبار"), (50_000, 30_000, "خرید اول")])
def test_code_and_credit_are_one_discount_under_the_larger(test_db, shop, code_part, credit, winner):
    order = receive(test_db, raw_order(code="First", discount=code_part, credit=credit), {901: shop["tape"]})
    row = _confirm(test_db, order)["order"]
    assert row["order_discount"]["amount"] == 800_000 and row["order_discount"]["reason_id"] == reason(test_db, winner)
    assert row["notes"] == f"تخفیف‌ها: First {code_part:,} تومان + اعتبار {credit:,} تومان"


def test_a_sale_price_has_no_reason_until_the_manager_names_one(test_db, shop):
    """Black Friday is only offered. Neither a yes nor the reason of the order's own discount answers the question."""
    raw = raw_order(lines=[line(raw=400_000), line(902, 450_000, raw=600_000), line(903, 100_000)], code="First", discount=10_000)
    order = receive(test_db, raw, {901: shop["tape"], 902: shop["shirt"], 903: shop["shirt"]})
    offered, first, other = (reason(test_db, name) for name in ("بلک فرایدی", "خرید اول", "مشتری ثابت"))
    assert _codes(order) == ["SALE_REASON"] and order["draft"]["is_clean"] == 0
    assert order["draft"]["suggested_sale_reason_id"] == offered
    assert [i["discount_reason_id"] for i in order["draft"]["sale"]["items"]] == [None, None, None]
    for more in ({}, {"accept": ["SALE_REASON"]}, {"order_discount_reason_id": first}):
        assert _refused(ErrorCode.SAZITO_ORDER_BLOCKED, _confirm, test_db, order, **more).details["issues"] == ["SALE_REASON"]
    assert _orders(test_db) == 0
    sale = _confirm(test_db, order, sale_reason_id=other)
    assert [(i["discount_amount"], i["discount_reason_id"]) for i in sale["items"]] == [(1_000_000, other), (1_500_000, other), (0, None)]
    assert sale["order"]["order_discount"]["reason_id"] == first


def test_an_order_without_a_sale_price_is_not_asked_for_its_reason(test_db, shop):
    order = receive(test_db, raw_order(), {901: shop["tape"]})
    assert _codes(order) == [] and _confirm(test_db, order)["items"][0]["discount_reason_id"] is None


def test_a_code_without_a_reason_is_the_managers_choice(test_db, shop):
    order = receive(test_db, raw_order(code="test", discount=10_000), {901: shop["tape"]})
    assert _codes(order) == ["DISCOUNT_REASON"]
    _refused(ErrorCode.SAZITO_ORDER_BLOCKED, _confirm, test_db, order, accept=["DISCOUNT_REASON"])  # a choice, not a yes
    chosen = reason(test_db, "مشتری ثابت")
    assert _confirm(test_db, order, order_discount_reason_id=chosen)["order"]["order_discount"]["reason_id"] == chosen


def test_an_unknown_gateway_is_the_managers_choice(test_db, shop):
    order = receive(test_db, raw_order(gateway="newgateway"), {901: shop["tape"]})
    assert _codes(order) == ["PAYMENT_METHOD"] and "newgateway" in [t["code"] for t in list_payment_types(test_db)]
    assert _confirm(test_db, order, payment_method_id=shop["digipay"])["order"]["transaction_fee"] == 633_600  # 13.2%


def test_lines_of_one_product_at_one_price_become_one(test_db, shop):
    order = receive(test_db, raw_order(lines=[line(901), line(903, quantity=2), line(904, 280_000)]),
                    {901: shop["tape"], 903: shop["tape"], 904: shop["tape"]})
    items = _confirm(test_db, order)["items"]
    assert [(i["quantity"], i["list_price"]) for i in items] == [(3, 9_000_000), (1, 2_800_000)]


def test_a_long_comment_never_pushes_out_the_figures(test_db, shop):
    order = receive(test_db, raw_order(comment="ا" * 900, paid=400_000), {901: shop["tape"]})
    notes = _confirm(test_db, order, accept=["PAID_DIFFERENT"])["order"]["notes"]
    assert len(notes) == 500 and notes.endswith("مشتری بدهکار است") and "…" in notes


def test_short_stock_writes_nothing_or_waits(test_db, shop):
    test_db.execute("UPDATE products SET current_stock = 0 WHERE id = ?", (shop["tape"],))
    order = receive(test_db, raw_order(), {901: shop["tape"]})
    with pytest.raises(InsufficientStockError):
        _confirm(test_db, order)
    assert _orders(test_db) == 0 and get_sazito_order(test_db, 501)["state"] == "NEW"
    sale = _confirm(test_db, order, awaiting_materials=True)
    assert sale["order"]["stock_committed"] == 0 and len(list_awaiting(test_db)["orders"]) == 1


def test_a_failure_after_the_sale_is_written_undoes_it(test_db, shop, monkeypatch):
    order = receive(test_db, raw_order(), {901: shop["tape"]})
    monkeypatch.setattr("db.sazito_orders._decide", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("stop")))
    with pytest.raises(RuntimeError):
        _confirm(test_db, order)
    assert _orders(test_db) == 0
    assert test_db.execute("SELECT current_stock FROM products WHERE id = ?", (shop["tape"],)).fetchone()[0] == 20


# ---------------------------------------------------------------- typed by hand, ignored, changed later


def _typed(conn, shop, **more) -> int:
    fields = {"customer_name": "nobody  fictional", "order_date": "2026-12-22", "payment_method_id": sale_method(conn)} | more
    return record_order(conn, fields.pop("channel", "WEBSITE"), [{"product_id": shop["tape"], "quantity": 1, "unit_price": 3_000_000}],
                        packaging_kit_id=None, status="PAID", **fields)


def test_an_order_typed_by_hand_is_noticed_and_linked(test_db, shop):
    typed = _typed(test_db, shop, customer_phone="09121111111")
    order = receive(test_db, raw_order(), {901: shop["tape"]})
    assert _codes(order) == ["MAYBE_TYPED"] and [t["order_id"] for t in order["draft"]["typed_by_hand"]] == [typed]
    before = get_order(test_db, typed)
    link_to_order(test_db, 501, order["fingerprint"], typed)
    after = get_order(test_db, typed)
    changed = {k for k in after["order"] if after["order"][k] != before["order"][k]}
    assert changed == {"sazito_order_number", "customer_city", "customer_province"}  # the typed phone stays
    assert after["items"] == before["items"] and _orders(test_db) == 1 and _t(test_db).status == "PASS"
    assert get_sazito_order(test_db, 501)["is_linked"] == 1


def test_an_order_of_another_customer_or_week_is_not_suspected(test_db, shop):
    _typed(test_db, shop, customer_name="Somebody Else")
    _typed(test_db, shop, order_date="2026-12-12")
    void_order(test_db, _typed(test_db, shop), "typed twice")
    assert _codes(receive(test_db, raw_order(), {901: shop["tape"]})) == []


def test_what_cannot_be_linked(test_db, shop):
    first, second = receive(test_db, raw_order(), {901: shop["tape"]}), receive(test_db, raw_order(502))
    confirmed = _confirm(test_db, first)["id"]
    voided = _typed(test_db, shop)
    void_order(test_db, voided, "typed twice")
    for order_id, why in ((confirmed, "has_number"), (voided, "status"), (_typed(test_db, shop, channel="IN_PERSON"), "channel")):
        error = _refused(ErrorCode.SAZITO_LINK_REFUSED, link_to_order, test_db, 502, second["fingerprint"], order_id)
        assert error.details == {"order_id": order_id, "reason": why}
    with pytest.raises(NotFoundError):
        link_to_order(test_db, 502, second["fingerprint"], 9999)


def test_ignoring_needs_a_reason_and_can_be_taken_back(test_db, shop):
    order = receive(test_db, raw_order(), {901: shop["tape"]})
    for empty in ("", "  ", None, "x" * 501):
        with pytest.raises(ValidationError):
            ignore_sazito_order(test_db, 501, order["fingerprint"], empty)
    ignore_sazito_order(test_db, 501, order["fingerprint"], " a test ")
    assert [o["ignore_reason"] for o in list_sazito_orders(test_db, "ignored")] == ["a test"] and list_sazito_orders(test_db) == []
    _refused(ErrorCode.SAZITO_ORDER_WRONG_STATE, _confirm, test_db, order)
    put_back(test_db, 501, order["fingerprint"])
    assert _confirm(test_db, order)["order"]["sazito_order_number"] == NUMBER


def test_only_a_voided_sale_can_be_put_back(test_db, shop):
    order = receive(test_db, raw_order(), {901: shop["tape"]})
    first = _confirm(test_db, order)["id"]
    _refused(ErrorCode.SAZITO_ORDER_WRONG_STATE, put_back, test_db, 501, order["fingerprint"])
    void_order(test_db, first, "wrong kit")
    put_back(test_db, 501, order["fingerprint"])
    second = _confirm(test_db, order)["id"]
    assert second != first and _t(test_db).status == "PASS"


def test_a_later_change_is_shown_and_never_applied(test_db, shop):
    order = receive(test_db, raw_order(), {901: shop["tape"]})
    sale = _confirm(test_db, order)
    _refused(ErrorCode.SAZITO_ORDER_WRONG_STATE, mark_handled, test_db, 501, order["fingerprint"])  # nothing to handle
    receive_orders(test_db, [raw_order(status="cancelled", updated="2026-12-23T10:00:00Z")])
    assert get_order(test_db, sale["id"]) | {"id": sale["id"]} == sale
    assert count_waiting(test_db) == {"new": 0, "attention": 1}
    changed = get_sazito_order(test_db, 501)
    assert changed["needs_attention"] == 1 and changed["changes"] == [{"field": "is_cancelled", "before": False, "after": True}]
    mark_handled(test_db, 501, changed["fingerprint"])
    assert count_waiting(test_db) == {"new": 0, "attention": 0} and get_sazito_order(test_db, 501)["order_id"] == sale["id"]


def test_an_ignored_order_that_is_cancelled_needs_nobody(test_db, shop):
    order = receive(test_db, raw_order())
    ignore_sazito_order(test_db, 501, order["fingerprint"], "a test")
    receive_orders(test_db, [raw_order(status="cancelled", updated="2026-12-23T10:00:00Z")])
    assert count_waiting(test_db)["attention"] == 0


def test_the_number_goes_with_a_correction(test_db, shop):
    sale = _confirm(test_db, receive(test_db, raw_order(), {901: shop["tape"]}))
    new = correct_order(test_db, sale["id"], "two of them", "WEBSITE", [{"product_id": shop["tape"], "quantity": 2, "unit_price": 3_000_000}],
                        packaging_kit_id=None, status="PAID", payment_method_id=shop["zarinpal"], order_date="2026-12-20")
    assert get_order(test_db, new)["order"]["sazito_order_number"] == NUMBER
    assert get_sazito_order(test_db, 501)["order_id"] == new and _t(test_db).status == "PASS"


# ---------------------------------------------------------------- mappings, order fields, the check


def test_a_product_with_the_same_name_is_only_suggested(test_db, shop):
    order = receive(test_db, raw_order(lines=[line(title="sample -  TAPE"), line(902, title="Unknown")]))
    assert _codes(order) == ["PRODUCT_UNMAPPED"]
    assert {v["variant_id"]: v["suggested_product_id"] for v in list_variants(test_db)} == {901: shop["tape"], 902: None}
    assert order["draft"]["lines"][0]["product_id"] is None
    with pytest.raises(NotFoundError):
        set_variant_products(test_db, [{"variant_id": 901, "product_id": shop["tape"]}, {"variant_id": 7, "product_id": None}])
    assert all(v["product_id"] is None for v in list_variants(test_db))  # all or nothing


def test_a_code_is_the_same_in_any_case(test_db, shop):
    receive_orders(test_db, [raw_order(code="FIRST", discount=1_000)])
    assert sorted(c["code"] for c in list_discount_codes(test_db)) == ["First", "First1", "test"]


def test_the_settings_refuse_an_unknown_reason(test_db, shop):
    with pytest.raises(NotFoundError):
        set_link_settings(test_db, credit_reason_id=9999)
    assert get_link(test_db)["import_from"] == "2026-11-30 20:30:00"


def test_the_customers_fields_can_be_edited_and_the_number_cannot(test_db, shop):
    sale = _confirm(test_db, receive(test_db, raw_order(), {901: shop["tape"]}))
    edit_order(test_db, sale["id"], customer_phone=" 09122222222 ", customer_city="", customer_province="تهران")
    row = get_order(test_db, sale["id"])["order"]
    assert (row["customer_phone"], row["customer_city"], row["customer_province"]) == ("09122222222", None, "تهران")
    with pytest.raises(ValidationError):
        edit_order(test_db, sale["id"], sazito_order_number="OR1")


def test_check_t_sees_a_broken_link_and_a_touched_snapshot(test_db, shop):
    sale = _confirm(test_db, receive(test_db, raw_order(), {901: shop["tape"]}))
    test_db.execute("UPDATE orders SET sazito_order_number = 'OR9' WHERE id = ?", (sale["id"],))
    assert [f.field for f in _t(test_db).fails] == ["order_number"]
    test_db.execute("UPDATE orders SET sazito_order_number = ? WHERE id = ?", (NUMBER, sale["id"]))
    snapshot = json.loads(test_db.execute("SELECT snapshot FROM sazito_orders").fetchone()[0]) | {"total": 1}
    test_db.execute("UPDATE sazito_orders SET snapshot = ?", (json.dumps(snapshot),))
    assert [f.field for f in _t(test_db).fails] == ["fingerprint"]


# ---------------------------------------------------------------- the suggested packaging, and a clean order


def _packed(conn, product_id: int, units: int, kit_id: int | None, day: str, channel: str = "WEBSITE", **more) -> int:
    return record_order(
        conn, channel, [{"product_id": product_id, "quantity": units, "unit_price": 300_000}], status="PAID", packaging_kit_id=kit_id,
        payment_method_id=sale_method(conn), customer_name="Someone Else", order_date=day, **more,
    )


def test_the_kit_is_suggested_by_how_orders_of_that_size_were_packed(test_db, shop):
    small, middle, large = (create_kit(test_db, name) for name in ("Sample small", "Sample middle", "Sample large"))
    assert suggest_kit(test_db, 1) is None  # nothing to learn from
    for units, kit, day in ((1, small, "2026-12-01"), (1, small, "2026-12-02"), (1, large, "2026-12-03"), (3, middle, "2026-12-04"),
                            (1, None, "2026-12-05"), (1, None, "2026-12-05"), (1, None, "2026-12-05")):
        _packed(test_db, shop["tape"], units, kit, day)
    for _ in range(3):  # another channel is packed in its own way
        _packed(test_db, shop["tape"], 1, middle, "2026-12-06", channel="INSTAGRAM")
    assert [suggest_kit(test_db, n) for n in (1, 2, 3, 9)] == [small, middle, middle, middle]  # 2 is as near to 1 as to 3
    voided = [_packed(test_db, shop["tape"], 3, large, "2026-12-07") for _ in range(2)]
    assert suggest_kit(test_db, 3) == large
    for order_id in voided:
        void_order(test_db, order_id, "typed twice")
    assert suggest_kit(test_db, 3) == middle
    _packed(test_db, shop["tape"], 3, large, "2026-12-08")
    assert suggest_kit(test_db, 3) == large  # level: the latest one
    deactivate_kit(test_db, large)
    assert suggest_kit(test_db, 3) == middle


def test_an_order_is_clean_only_when_nothing_needs_a_look(test_db, shop):
    kit = create_kit(test_db, "Sample small")
    _packed(test_db, shop["tape"], 1, kit, "2026-12-01")
    order = receive(test_db, raw_order())
    assert (order["draft"]["is_clean"], order["draft"]["suggested_packaging_kit_id"]) == (0, kit)
    order = receive(test_db, raw_order(), {901: shop["tape"]})
    assert order["draft"]["issues"] == [] and order["draft"]["is_clean"] == 1
    receive(test_db, raw_order(502, paid=100_000))
    assert {row["sazito_id"]: row["is_clean"] for row in list_sazito_orders(test_db)} == {501: 1, 502: 0}
    _confirm(test_db, order)
    assert list_sazito_orders(test_db, "confirmed")[0]["is_clean"] == 0  # nothing left to confirm
