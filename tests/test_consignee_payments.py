"""Consignee payments (db/consignee_payments.py, accounting-rules section 24): money received, spread oldest sale first or as
given, never more than is owed, never P&L, and the summary that reads them per consignee and per range."""

import pytest

from db.adjustments import record_stock_adjustment
from db.consignee_payments import (
    allocate_oldest_first,
    delete_consignee_payment,
    get_consignee_payment,
    list_consignee_payments,
    record_consignee_payment,
    update_consignee_payment,
)
from db.consignees import add_consignee, update_consignee
from db.consignments import (
    consignee_figures,
    get_consignment_summary,
    get_handover,
    list_sales,
    record_consignment_sale,
    record_handover,
)
from db.distributions import record_profit_distribution
from db.errors import ConflictError, ErrorCode, NotFoundError, ValidationError
from db.order_voids import void_order
from db.orders import get_order, record_order
from db.partners import add_partner
from db.products import add_product
from db.reports import get_profit_and_loss
from tests.helpers import cat, sale_method
from tests.test_integrity_check import run


@pytest.fixture
def shop(test_db):
    """Consignee with 10 units out at 2,100 each (cost 500); sale A (4 units, 8,400) on 2026-11-05, sale B (2 units, 4,200)
    on 2026-11-09. Owed: 12,600."""
    consignee = add_consignee(test_db, "Test Consignee", default_discount_bps=3000)
    product = add_product(test_db, "Test LP", cat(test_db, "VINYL"), 3000, 2000)
    record_stock_adjustment(test_db, "PRODUCT", product, 20, "ADJUSTMENT", unit_cost=500)
    handover = record_handover(test_db, consignee, [{"product_id": product, "quantity": 10}], handover_date="2026-11-01")
    line = get_handover(test_db, handover)["lines"][0]["id"]
    a = record_consignment_sale(test_db, consignee, [{"consignment_line_id": line, "quantity": 4}], sale_date="2026-11-05")
    b = record_consignment_sale(test_db, consignee, [{"consignment_line_id": line, "quantity": 2}], sale_date="2026-11-09")
    return {"consignee": consignee, "line": line, "a": a, "b": b, "product": product}


def _sale(conn, order_id):
    return next(s for s in list_sales(conn) if s["order_id"] == order_id)


def _pay(conn, consignee, amount, day="2026-11-12", method="CARD", **kwargs):
    return record_consignee_payment(conn, consignee, day, amount, method, **kwargs)


def _refused(exc_type, code, function, *args, **kwargs):
    with pytest.raises(exc_type) as info:
        function(*args, **kwargs)
    assert info.value.code == code
    return info.value.details


def _counts(conn):
    return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("consignee_payments", "consignee_payment_allocations")}


# ------------------------------------------------------------------ oldest first


def test_a_lump_sum_pays_the_oldest_sale_first_and_leaves_the_rest_partial(test_db, shop):
    pnl = get_profit_and_loss(test_db)
    preview = allocate_oldest_first(test_db, shop["consignee"], 10_000)
    assert [(a["order_id"], a["outstanding"], a["amount"], a["order_day"]) for a in preview] == [
        (shop["a"], 8_400, 8_400, "2026-11-05"), (shop["b"], 4_200, 1_600, "2026-11-09")]

    payment_id = _pay(test_db, shop["consignee"], 10_000, reference="ref-7", note=" lump ")

    payment = get_consignee_payment(test_db, payment_id)
    assert (payment["amount"], payment["method"], payment["reference"], payment["payment_day"], payment["consignee_name"]) == (
        10_000, "CARD", "ref-7", "2026-11-12", "Test Consignee")
    assert [(a["order_id"], a["amount"]) for a in payment["allocations"]] == [(shop["a"], 8_400), (shop["b"], 1_600)]
    assert [(a["order_id"], a["amount"]) for a in preview] == [(a["order_id"], a["amount"]) for a in payment["allocations"]]
    a, b = _sale(test_db, shop["a"]), _sale(test_db, shop["b"])
    assert (a["paid"], a["outstanding"], a["payment_status"]) == (8_400, 0, "PAID")
    assert (b["paid"], b["outstanding"], b["payment_status"]) == (1_600, 2_600, "PARTIAL")
    assert consignee_figures(test_db)[shop["consignee"]]["owed"] == 2_600
    assert get_order(test_db, shop["b"])["order"]["consignment_payment"] == {"paid": 1_600, "outstanding": 2_600, "status": "PARTIAL"}
    assert get_profit_and_loss(test_db) == pnl  # cash is never P&L
    assert test_db.execute("SELECT COUNT(*) FROM settlements").fetchone()[0] == 0


def test_payments_in_parts_and_the_rest_later_settle_everything(test_db, shop):
    _pay(test_db, shop["consignee"], 3_000, day="2026-11-06")  # inside sale A
    assert (_sale(test_db, shop["a"])["paid"], _sale(test_db, shop["b"])["paid"]) == (3_000, 0)
    _pay(test_db, shop["consignee"], 5_400, day="2026-11-07")  # finishes A
    _pay(test_db, shop["consignee"], 4_200, day="2026-11-10")  # all of B
    assert [s["payment_status"] for s in list_sales(test_db)] == ["PAID", "PAID"]
    assert consignee_figures(test_db)[shop["consignee"]]["owed"] == 0
    assert [p["amount"] for p in list_consignee_payments(test_db, shop["consignee"])] == [4_200, 5_400, 3_000]  # newest first
    _refused(ConflictError, ErrorCode.CONSIGNEE_PAYMENT_EXCEEDS_BALANCE, _pay, test_db, shop["consignee"], 1)


def test_given_allocations_are_used_as_they_are(test_db, shop):
    payment_id = _pay(test_db, shop["consignee"], 5_000, day="2026-11-10", allocations=[
        {"order_id": shop["b"], "amount": 4_200}, {"order_id": shop["a"], "amount": 800}])
    allocations = {a["order_id"]: a["amount"] for a in get_consignee_payment(test_db, payment_id)["allocations"]}
    assert allocations == {shop["a"]: 800, shop["b"]: 4_200}
    assert (_sale(test_db, shop["a"])["outstanding"], _sale(test_db, shop["b"])["outstanding"]) == (7_600, 0)


# ------------------------------------------------------------------ refusals


def test_no_advances_and_the_allocations_must_add_up(test_db, shop):
    before = _counts(test_db)
    details = _refused(ConflictError, ErrorCode.CONSIGNEE_PAYMENT_EXCEEDS_BALANCE, _pay, test_db, shop["consignee"], 12_601)
    assert details == {"consignee_id": shop["consignee"], "amount": 12_601, "balance": 12_600}
    details = _refused(ValidationError, ErrorCode.CONSIGNEE_PAYMENT_ALLOCATION_MISMATCH, _pay, test_db, shop["consignee"], 5_000,
                       allocations=[{"order_id": shop["a"], "amount": 4_000}])
    assert details == {"amount": 5_000, "allocated": 4_000}
    details = _refused(ConflictError, ErrorCode.CONSIGNEE_PAYMENT_EXCEEDS_DUE, _pay, test_db, shop["consignee"], 5_000, day="2026-11-10",
                       allocations=[{"order_id": shop["b"], "amount": 4_201}, {"order_id": shop["a"], "amount": 799}])
    assert details == {"index": 0, "order_id": shop["b"], "due": 4_200, "requested": 4_201}
    assert _counts(test_db) == before


def test_only_open_consignment_sales_of_that_consignee_can_be_paid(test_db, shop):
    other = add_consignee(test_db, "Other Consignee")
    web = record_order(test_db, "WEBSITE", [{"product_id": shop["product"], "quantity": 1, "unit_price": 3_000}],
                       payment_method_id=sale_method(test_db), status="PENDING")
    voided = record_consignment_sale(test_db, shop["consignee"], [{"consignment_line_id": shop["line"], "quantity": 1}], sale_date="2026-11-10")
    void_order(test_db, voided, "mistake")
    before = _counts(test_db)
    for order_id in (web, voided, 9999):
        details = _refused(ValidationError, ErrorCode.CONSIGNEE_PAYMENT_ORDER_MISMATCH, _pay, test_db, shop["consignee"], 100,
                           allocations=[{"order_id": order_id, "amount": 100}])
        assert details == {"index": 0, "order_id": order_id}
    _refused(ValidationError, ErrorCode.CONSIGNEE_PAYMENT_ORDER_MISMATCH, _pay, test_db, other, 100,
             allocations=[{"order_id": shop["a"], "amount": 100}])
    with pytest.raises(ValidationError):  # the same order twice
        _pay(test_db, shop["consignee"], 200, allocations=[{"order_id": shop["a"], "amount": 100}, {"order_id": shop["a"], "amount": 100}])
    assert _counts(test_db) == before


def test_a_payment_cannot_be_dated_before_the_sale_it_pays(test_db, shop):
    before = _counts(test_db)
    details = _refused(ValidationError, ErrorCode.CONSIGNEE_PAYMENT_BEFORE_SALE, _pay, test_db, shop["consignee"], 100, day="2026-11-04")
    assert details == {"index": 0, "order_id": shop["a"], "sale_date": "2026-11-05", "payment_date": "2026-11-04"}
    # the lump sum reaches sale B (day 11-09) with the second part: a payment dated 11-07 cannot pay it
    details = _refused(ValidationError, ErrorCode.CONSIGNEE_PAYMENT_BEFORE_SALE, _pay, test_db, shop["consignee"], 10_000, day="2026-11-07")
    assert (details["index"], details["order_id"]) == (1, shop["b"])
    assert _counts(test_db) == before
    _pay(test_db, shop["consignee"], 8_400, day="2026-11-07")  # exactly sale A


def test_amounts_methods_and_days_are_validated(test_db, shop):
    for amount in (0, -5, 1.5, True, "100", None):
        with pytest.raises(ValidationError) as info:
            _pay(test_db, shop["consignee"], amount)
        assert info.value.field == "amount"
    _refused(ValidationError, ErrorCode.AMOUNT_TOO_LARGE, _pay, test_db, shop["consignee"], 2**53)
    with pytest.raises(ValidationError) as info:
        _pay(test_db, shop["consignee"], 100, method="BITCOIN")
    assert info.value.field == "method"
    _refused(ValidationError, ErrorCode.DATE_IN_FUTURE, _pay, test_db, shop["consignee"], 100, day="2999-01-01")
    with pytest.raises(ValidationError):
        _pay(test_db, shop["consignee"], 100, day="yesterday")
    with pytest.raises(NotFoundError):
        _pay(test_db, 9999, 100)
    with pytest.raises(NotFoundError):
        allocate_oldest_first(test_db, 9999, 100)


def test_an_inactive_consignee_can_still_pay(test_db, shop):
    update_consignee(test_db, shop["consignee"], is_active=0)
    _pay(test_db, shop["consignee"], 100)
    assert consignee_figures(test_db)[shop["consignee"]]["owed"] == 12_500


def test_a_closed_day_never_refuses_a_payment(test_db, shop):
    add_partner(test_db, "Solo", 100.0)
    record_profit_distribution(test_db, "2026-11-01", "2026-11-10", 0, allow_exceeding=True)
    payment_id = _pay(test_db, shop["consignee"], 8_400, day="2026-11-06")  # inside the closed period
    update_consignee_payment(test_db, payment_id, payment_date="2026-11-07", note="moved")
    delete_consignee_payment(test_db, payment_id)


# ------------------------------------------------------------------ correct and undo


def test_a_payment_keeps_its_amount_and_allocations_but_its_day_method_and_notes_can_be_corrected(test_db, shop):
    payment_id = _pay(test_db, shop["consignee"], 8_400, day="2026-11-06", reference="r1")
    stored = get_consignee_payment(test_db, payment_id)["payment_date"]
    update_consignee_payment(test_db, payment_id, payment_date="2026-11-06")  # same local day: the moment stays
    assert get_consignee_payment(test_db, payment_id)["payment_date"] == stored
    update_consignee_payment(test_db, payment_id, payment_date="2026-11-08", method="CASH", reference=None, note="late")
    payment = get_consignee_payment(test_db, payment_id)
    assert (payment["payment_day"], payment["method"], payment["reference"], payment["note"], payment["updated_at"] is not None) == (
        "2026-11-08", "CASH", None, "late", True)
    assert [(a["order_id"], a["amount"]) for a in payment["allocations"]] == [(shop["a"], 8_400)]
    details = _refused(ValidationError, ErrorCode.CONSIGNEE_PAYMENT_BEFORE_SALE, update_consignee_payment, test_db, payment_id,
                       payment_date="2026-11-04")
    assert details["order_id"] == shop["a"]
    _refused(ValidationError, ErrorCode.DATE_IN_FUTURE, update_consignee_payment, test_db, payment_id, payment_date="2999-01-01")
    for field in ("amount", "consignee_id", "allocations"):
        with pytest.raises(ValidationError):
            update_consignee_payment(test_db, payment_id, **{field: 1})
    with pytest.raises(ValidationError):
        update_consignee_payment(test_db, payment_id, method="BITCOIN")
    with pytest.raises(NotFoundError):
        update_consignee_payment(test_db, 9999, note="x")
    assert get_consignee_payment(test_db, payment_id)["amount"] == 8_400


def test_deleting_a_payment_makes_the_consignee_owe_it_again(test_db, shop):
    payment_id = _pay(test_db, shop["consignee"], 10_000)
    assert consignee_figures(test_db)[shop["consignee"]]["owed"] == 2_600
    delete_consignee_payment(test_db, payment_id)
    assert consignee_figures(test_db)[shop["consignee"]]["owed"] == 12_600
    assert _counts(test_db) == {"consignee_payments": 0, "consignee_payment_allocations": 0}
    assert [s["payment_status"] for s in list_sales(test_db)] == ["UNPAID", "UNPAID"]
    with pytest.raises(NotFoundError):
        delete_consignee_payment(test_db, payment_id)
    with pytest.raises(NotFoundError):
        get_consignee_payment(test_db, payment_id)


def test_a_payment_is_one_audit_operation_and_the_delete_keeps_every_row_in_the_log(test_db, shop):
    payment_id = _pay(test_db, shop["consignee"], 10_000)
    ops = test_db.execute("SELECT DISTINCT op_id FROM audit_log WHERE operation = 'record_consignee_payment'").fetchall()
    assert len(ops) == 1
    tables = [r[0] for r in test_db.execute("SELECT entity_type FROM audit_log WHERE op_id = ?", (ops[0][0],))]
    assert tables.count("consignee_payments") == 1 and tables.count("consignee_payment_allocations") == 2
    delete_consignee_payment(test_db, payment_id)
    logged = test_db.execute("SELECT COUNT(*) FROM audit_log WHERE operation = 'delete_consignee_payment' AND action = 'DELETE'").fetchone()[0]
    assert logged == 3  # the payment and its two allocations


# ------------------------------------------------------------------ the summary


def test_the_summary_gives_goods_out_owed_sales_and_payments_per_consignee_and_range(test_db, shop):
    other = add_consignee(test_db, "Other Consignee")
    idle = add_consignee(test_db, "Idle Consignee")
    update_consignee(test_db, idle, is_active=0)
    _pay(test_db, shop["consignee"], 5_000, day="2026-11-10")
    _pay(test_db, shop["consignee"], 1_000, day="2026-11-20")

    everything = get_consignment_summary(test_db)
    rows = {r["consignee_id"]: r for r in everything["consignees"]}
    assert set(rows) == {shop["consignee"], other}  # an inactive consignee with nothing is left out
    mine = rows[shop["consignee"]]
    # 10 out, 6 sold: 4 units out = 2,000 at cost, 8,400 at price; sales 12,600; paid 6,000; owed 6,600
    assert (mine["units_out"], mine["value_out_cost"], mine["value_out_price"], mine["owed"]) == (4, 2_000, 8_400, 6_600)
    assert (mine["sales_count"], mine["sales_total"], mine["payments_count"], mine["payments_total"]) == (2, 12_600, 2, 6_000)
    assert (rows[other]["units_out"], rows[other]["owed"], rows[other]["payments_total"]) == (0, 0, 0)
    assert (everything["owed"], everything["payments_total"], everything["sales_total"], everything["units_out"]) == (6_600, 6_000, 12_600, 4)

    early = get_consignment_summary(test_db, "2026-11-01", "2026-11-07")
    mine = next(r for r in early["consignees"] if r["consignee_id"] == shop["consignee"])
    assert (mine["sales_count"], mine["sales_total"], mine["payments_count"], mine["payments_total"], mine["owed"]) == (1, 8_400, 0, 0, 6_600)
    late = get_consignment_summary(test_db, "2026-11-11", None)
    mine = next(r for r in late["consignees"] if r["consignee_id"] == shop["consignee"])
    assert (mine["sales_count"], mine["payments_count"], mine["payments_total"]) == (0, 1, 1_000)
    one_day = get_consignment_summary(test_db, "2026-11-10", "2026-11-10")
    assert (one_day["sales_count"], one_day["payments_total"], one_day["payments_count"]) == (0, 5_000, 1)
    # payments are cash received, never mixed into settlements
    assert test_db.execute("SELECT COUNT(*) FROM settlements").fetchone()[0] == 0


def test_a_voided_sale_leaves_the_summary_and_the_integrity_check_passes_with_payments(test_db, shop):
    _pay(test_db, shop["consignee"], 8_400, day="2026-11-06")
    void_order(test_db, shop["b"], "mistake")
    summary = get_consignment_summary(test_db)
    assert (summary["sales_count"], summary["sales_total"], summary["owed"]) == (1, 8_400, 0)
    results = run(test_db)
    assert results["m"].status == "PASS", [r.render() for r in results["m"].fails]
    assert results["m"].summary.endswith("2 sales, 1 payments")
    assert {k: r.status for k, r in results.items() if k != "d3"} == {k: "PASS" for k in (
        "a", "b", "c", "d1", "d2", "d4", "e", "f", "g", "h", "i", "j", "k", "l", "m", "n", "o")}
