"""Consignment returns and consignees (db/consignees.py, db/consignments.py, accounting-rules section 24): unsold goods back
into stock at the line's frozen cost, what is refused, how the preview matches the write, and the consignee rules."""

import pytest

from db.adjustments import record_stock_adjustment
from db.consignees import add_consignee, get_consignee, list_consignees, update_consignee
from db.consignments import (
    cancel_handover,
    consignee_figures,
    consignee_returns,
    get_handover,
    plan_consignment_return,
    record_consignment_return,
    record_handover,
)
from db.errors import ConflictError, ErrorCode, ValidationError
from db.materials import add_material
from db.products import add_product
from db.purchases import record_product_purchase
from db.recipes import add_recipe_item
from db.reports import get_profit_and_loss
from tests.helpers import cat, stocked_product


@pytest.fixture
def consignee(test_db):
    return add_consignee(test_db, "Test Consignee", default_discount_bps=3000)


def _row(conn, table, item_id):
    return conn.execute(f"SELECT current_stock, unit_cost FROM {table} WHERE id = ?", (item_id,)).fetchone()


def _handover(conn, consignee, product, quantity=4, **kwargs):
    return record_handover(conn, consignee, [{"product_id": product, "quantity": quantity}], **kwargs)


def _line(conn, consignment_id, index=0):
    return get_handover(conn, consignment_id)["lines"][index]["id"]


def _return(conn, consignee, line_id, quantity, **kwargs):
    return record_consignment_return(conn, consignee, [{"consignment_line_id": line_id, "quantity": quantity}], **kwargs)


def _refused(exc_type, code, function, *args, **kwargs):
    with pytest.raises(exc_type) as info:
        function(*args, **kwargs)
    assert info.value.code == code
    return info.value.details


# ------------------------------------------------------------------ consignees


def test_a_consignee_has_a_unique_name_a_discount_and_can_be_deactivated(test_db):
    first = add_consignee(test_db, "  Mahdiyar  Test ", default_discount_bps=3000, phone=" 0912 ", notes="  ")
    consignee = get_consignee(test_db, first)
    assert (consignee["name"], consignee["default_discount_bps"], consignee["phone"], consignee["notes"]) == (
        "Mahdiyar Test", 3000, "0912", None)
    assert consignee["is_active"] == 1
    # the same name in another spelling (Arabic Yeh and Kaf) is the same name
    arabic = add_consignee(test_db, "ك Name ي")
    with pytest.raises(ConflictError) as info:
        add_consignee(test_db, "ک name ی")
    assert info.value.code == ErrorCode.NAME_DUPLICATE
    assert info.value.details == {"entity": "consignee", "existing_id": arabic}
    with pytest.raises(ConflictError):
        update_consignee(test_db, first, name="ک NAME ی")
    update_consignee(test_db, first, name="Renamed", default_discount_bps=2500, phone=None, is_active=0)
    consignee = get_consignee(test_db, first)
    assert (consignee["name"], consignee["default_discount_bps"], consignee["phone"], consignee["is_active"]) == (
        "Renamed", 2500, None, 0)
    assert [c["id"] for c in list_consignees(test_db)] == [arabic]
    assert [c["id"] for c in list_consignees(test_db, include_inactive=True)] == [first, arabic]  # by name
    # a deactivated name stays reserved
    with pytest.raises(ConflictError):
        add_consignee(test_db, "Renamed")


def test_consignee_input_is_validated(test_db):
    for name in ("", "   ", None):
        with pytest.raises(ValidationError) as info:
            add_consignee(test_db, name)
        assert info.value.field == "name"
    for bps in (-1, 10001, 30.5, True, "3000"):
        with pytest.raises(ValidationError) as info:
            add_consignee(test_db, "Bad bps", default_discount_bps=bps)
        assert info.value.field == "default_discount_bps"
    consignee = add_consignee(test_db, "Edge", default_discount_bps=10000)
    assert get_consignee(test_db, consignee)["default_discount_bps"] == 10000
    with pytest.raises(ValidationError):
        update_consignee(test_db, consignee, color="red")
    with pytest.raises(ValidationError):
        update_consignee(test_db, consignee, is_active=2)
    update_consignee(test_db, consignee)  # nothing to change


# ------------------------------------------------------------------ returns


def test_a_return_puts_units_back_at_the_frozen_cost_and_never_touches_the_pnl(test_db, consignee):
    product = stocked_product(test_db, stock=10, unit_cost=500)
    consignment_id = _handover(test_db, consignee, product, 4)  # stock 6
    pnl = get_profit_and_loss(test_db)

    (return_id,) = _return(test_db, consignee, _line(test_db, consignment_id), 3, notes=" two were damaged ")

    stock = _row(test_db, "products", product)
    assert (stock["current_stock"], stock["unit_cost"]) == (9, 500)
    handover = get_handover(test_db, consignment_id)
    line = handover["lines"][0]
    assert (line["returned"], line["sold"], line["out"]) == (3, 0, 1)
    assert (handover["units_out"], handover["value_out_cost"], handover["value_out_price"]) == (1, 500, 2100)
    (ret,) = handover["returns"]
    assert (ret["id"], ret["quantity"], ret["notes"]) == (return_id, 3, "two were damaged")
    movement = test_db.execute(
        "SELECT * FROM stock_movements WHERE reference_consignment_id = ? AND reason = 'RETURN'", (consignment_id,)).fetchone()
    assert (movement["quantity_change"], movement["unit_cost_at_time"], movement["reference_order_id"]) == (3, 500, None)
    assert movement["id"] == test_db.execute(
        "SELECT stock_movement_id FROM consignment_returns WHERE id = ?", (return_id,)).fetchone()[0]
    assert get_profit_and_loss(test_db) == pnl
    assert consignee_figures(test_db) == {consignee: {"units_out": 1, "value_out_cost": 500, "value_out_price": 2100, "owed": 0}}
    assert [r["id"] for r in consignee_returns(test_db, consignee)] == [return_id]


def test_a_return_blends_the_frozen_cost_into_a_cost_that_changed_since(test_db, consignee):
    product = stocked_product(test_db, stock=10, unit_cost=500)
    consignment_id = _handover(test_db, consignee, product, 4)  # stock 6 at 500
    record_product_purchase(test_db, product, 10, 8_000)  # stock 16 at 688 (687.5 half-even)
    _return(test_db, consignee, _line(test_db, consignment_id), 2)
    stock = _row(test_db, "products", product)
    # (16 x 688 + 2 x 500) / 18 = 667.1 -> 667
    assert (stock["current_stock"], stock["unit_cost"]) == (18, 667)


def test_several_lines_of_the_same_product_blend_one_after_the_other(test_db, consignee):
    product = stocked_product(test_db, stock=10, unit_cost=500)
    first = _handover(test_db, consignee, product, 3)  # frozen cost 500
    record_product_purchase(test_db, product, 7, 7 * 900)  # stock 14 at round((7x500 + 6,300) / 14) = 700
    second = _handover(test_db, consignee, product, 4)  # frozen cost 700; stock 10 at 700
    assert _row(test_db, "products", product)["unit_cost"] == 700
    record_consignment_return(test_db, consignee, [
        {"consignment_line_id": _line(test_db, first), "quantity": 3},
        {"consignment_line_id": _line(test_db, second), "quantity": 2},
    ])
    # +3 at 500: (10 x 700 + 3 x 500) / 13 = 653.8 -> 654 ; then +2 at 700: (13 x 654 + 2 x 700) / 15 = 660.1 -> 660
    stock = _row(test_db, "products", product)
    assert (stock["current_stock"], stock["unit_cost"]) == (15, 660)


def test_a_made_unit_comes_back_as_a_finished_one_at_the_line_cost(test_db, consignee):
    paper = add_material(test_db, "Paper", "STOCK", 1_250, initial_stock=50)
    poster = add_product(test_db, "Poster", cat(test_db, "POSTER"), 50_000, 40_000, made_to_order=True)
    add_recipe_item(test_db, poster, paper, 2)
    record_stock_adjustment(test_db, "PRODUCT", poster, 1, "ADJUSTMENT", unit_cost=20_000)
    consignment_id = _handover(test_db, consignee, poster, 3)  # 1 finished at 20,000 + 2 made at 2 x 2,500
    line = get_handover(test_db, consignment_id)["lines"][0]
    assert (line["unit_cost"], line["made_quantity"]) == (round((20_000 + 5_000) / 3), 2)  # 8,333
    assert _row(test_db, "products", poster)["current_stock"] == 0
    _return(test_db, consignee, line["id"], 3)
    stock = _row(test_db, "products", poster)
    # stock was 0, so the three units set the cost: their frozen cost
    assert (stock["current_stock"], stock["unit_cost"]) == (3, 8_333)
    assert _row(test_db, "materials", paper)["current_stock"] == 46  # the materials stay used


def test_the_preview_announces_exactly_what_the_write_does_and_writes_nothing(test_db, consignee):
    product = stocked_product(test_db, stock=10, unit_cost=500)
    consignment_id = _handover(test_db, consignee, product, 4)
    record_product_purchase(test_db, product, 10, 8_000)
    line_id = _line(test_db, consignment_id)
    audit_before = test_db.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    preview = plan_consignment_return(test_db, consignee, [{"consignment_line_id": line_id, "quantity": 2}])
    assert preview["blockers"] == []
    (line,) = preview["lines"]
    assert (line["quantity"], line["out"], line["unit_cost"]) == (2, 4, 500)
    assert (line["stock_before"], line["stock_after"], line["unit_cost_before"], line["unit_cost_after"]) == (16, 18, 688, 667)
    assert (line["consignment_number"], line["product_name"]) == ("CON-000001", "Test LP")
    assert test_db.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == audit_before
    _return(test_db, consignee, line_id, 2)
    stock = _row(test_db, "products", product)
    assert (stock["current_stock"], stock["unit_cost"]) == (line["stock_after"], line["unit_cost_after"])


def test_a_return_is_one_audit_operation(test_db, consignee):
    product = stocked_product(test_db, stock=10)
    other = stocked_product(test_db, name="Other LP", stock=10)
    consignment_id = record_handover(test_db, consignee, [
        {"product_id": product, "quantity": 2}, {"product_id": other, "quantity": 2}])
    lines = get_handover(test_db, consignment_id)["lines"]
    record_consignment_return(test_db, consignee, [
        {"consignment_line_id": lines[0]["id"], "quantity": 1}, {"consignment_line_id": lines[1]["id"], "quantity": 2}])
    ops = test_db.execute("SELECT DISTINCT op_id FROM audit_log WHERE operation = 'record_consignment_return'").fetchall()
    assert len(ops) == 1
    assert test_db.execute("SELECT COUNT(*) FROM consignment_returns").fetchone()[0] == 2


# ------------------------------------------------------------------ refusals


def test_more_than_is_out_is_refused_and_writes_nothing(test_db, consignee):
    product = stocked_product(test_db, stock=10)
    other = stocked_product(test_db, name="Other LP", stock=10)
    consignment_id = record_handover(test_db, consignee, [
        {"product_id": product, "quantity": 3}, {"product_id": other, "quantity": 3}])
    lines = get_handover(test_db, consignment_id)["lines"]
    _return(test_db, consignee, lines[0]["id"], 2)
    stock_before = _row(test_db, "products", other)["current_stock"]
    returns_before = test_db.execute("SELECT COUNT(*) FROM consignment_returns").fetchone()[0]
    details = _refused(ConflictError, ErrorCode.CONSIGNMENT_QUANTITY_EXCEEDS_OUT, record_consignment_return, test_db, consignee, [
        {"consignment_line_id": lines[1]["id"], "quantity": 3},  # fine
        {"consignment_line_id": lines[0]["id"], "quantity": 2},  # only 1 still out
    ])
    assert details == {"index": 1, "consignment_line_id": lines[0]["id"], "product_id": product,
                       "product_name": "Test LP", "out": 1, "requested": 2}
    assert _row(test_db, "products", other)["current_stock"] == stock_before  # the valid line was not written either
    assert test_db.execute("SELECT COUNT(*) FROM consignment_returns").fetchone()[0] == returns_before
    # the same line twice in one return cannot take more than is out
    _refused(ConflictError, ErrorCode.CONSIGNMENT_DUPLICATE_ITEM, record_consignment_return, test_db, consignee, [
        {"consignment_line_id": lines[1]["id"], "quantity": 1}, {"consignment_line_id": lines[1]["id"], "quantity": 1}])


def test_only_the_consignees_own_active_lines_can_be_returned(test_db, consignee):
    product = stocked_product(test_db, stock=10)
    other_consignee = add_consignee(test_db, "Other Consignee")
    consignment_id = _handover(test_db, consignee, product, 3)
    line_id = _line(test_db, consignment_id)
    details = _refused(ConflictError, ErrorCode.CONSIGNMENT_LINE_MISMATCH, _return, test_db, other_consignee, line_id, 1)
    assert details == {"index": 0, "consignment_line_id": line_id}
    _refused(ConflictError, ErrorCode.CONSIGNMENT_LINE_MISMATCH, _return, test_db, consignee, 9999, 1)
    cancel_handover(test_db, consignment_id, "mistake")
    _refused(ConflictError, ErrorCode.CONSIGNMENT_LINE_MISMATCH, _return, test_db, consignee, line_id, 1)
    with pytest.raises(Exception) as info:  # an unknown consignee
        _return(test_db, 9999, line_id, 1)
    assert info.value.__class__.__name__ == "NotFoundError"


def test_the_day_of_a_return_is_between_the_hand_over_and_today(test_db, consignee):
    product = stocked_product(test_db, stock=10)
    line_id = _line(test_db, _handover(test_db, consignee, product, 3, handover_date="2026-10-10"))
    details = _refused(ValidationError, ErrorCode.CONSIGNMENT_DATE_BEFORE_HANDOVER, _return, test_db, consignee, line_id, 1,
                       return_date="2026-10-09")
    assert details["handover_date"] == "2026-10-10" and details["date"] == "2026-10-09" and details["index"] == 0
    _refused(ValidationError, ErrorCode.DATE_IN_FUTURE, _return, test_db, consignee, line_id, 1, return_date="2999-01-01")
    _return(test_db, consignee, line_id, 1, return_date="2026-10-10")  # the hand-over day itself is fine
    assert get_handover(test_db, test_db.execute("SELECT consignment_id FROM consignment_lines").fetchone()[0])["returns"][0][
        "return_day"] == "2026-10-10"


def test_quantities_and_lists_are_validated(test_db, consignee):
    product = stocked_product(test_db, stock=10)
    line_id = _line(test_db, _handover(test_db, consignee, product, 3))
    for quantity in (0, -1, 1.5):
        with pytest.raises(ValidationError):
            _return(test_db, consignee, line_id, quantity)
    with pytest.raises(ValidationError) as info:
        record_consignment_return(test_db, consignee, [])
    assert info.value.field == "lines"
    preview = plan_consignment_return(test_db, consignee, [{"consignment_line_id": line_id, "quantity": 9}], return_date="2999-01-01")
    assert [b["code"] for b in preview["blockers"]] == ["DATE_IN_FUTURE", "CONSIGNMENT_QUANTITY_EXCEEDS_OUT"]
    assert test_db.execute("SELECT COUNT(*) FROM consignment_returns").fetchone()[0] == 0
