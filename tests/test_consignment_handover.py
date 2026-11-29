"""Consignment hand-overs (db/consignments.py, accounting-rules section 24): what is frozen, what leaves the shelf, what
never reaches the P&L, what is refused, how a made-to-order product is taken, and how a hand-over is edited and cancelled."""

import pytest

from db.adjustments import record_stock_adjustment
from db.consignees import add_consignee, update_consignee
from db.consignments import (
    cancel_handover,
    consignee_figures,
    get_handover,
    list_handovers,
    open_lines,
    plan_cancel_handover,
    plan_handover,
    record_consignment_return,
    record_handover,
    update_handover,
)
from db.distributions import record_profit_distribution
from db.errors import ConflictError, ErrorCode, InsufficientStockError, NotFoundError, ValidationError
from db.materials import add_material
from db.partners import add_partner
from db.products import add_product
from db.purchases import record_product_purchase
from db.recipes import add_recipe_item
from db.reports import get_profit_and_loss
from db.stocktake import apply_stocktake
from tests.helpers import cat, stocked_product


@pytest.fixture
def consignee(test_db):
    """A consignee with a 30% default discount (3000 basis points)."""
    return add_consignee(test_db, "Test Consignee", default_discount_bps=3000)


@pytest.fixture
def poster(test_db):
    """A made-to-order poster: 2 Paper (STOCK, 1,250 each, 50 in stock) + 1 Print (SERVICE, 9,000) per unit; one
    finished poster in stock at 20,000."""
    paper = add_material(test_db, "Paper", "STOCK", 1_250, initial_stock=50)
    print_service = add_material(test_db, "Print", "SERVICE", 9_000)
    product = add_product(test_db, "Poster", cat(test_db, "POSTER"), 50_000, 40_000, made_to_order=True)
    add_recipe_item(test_db, product, paper, 2)
    add_recipe_item(test_db, product, print_service, 1)
    record_stock_adjustment(test_db, "PRODUCT", product, 1, "ADJUSTMENT", unit_cost=20_000)
    return {"product": product, "paper": paper, "print": print_service}


def _product(conn, name, retail, stock=10, cost=500):
    product = add_product(conn, name, cat(conn, "VINYL"), retail, 2000)
    conn.execute("UPDATE products SET current_stock = ?, unit_cost = ? WHERE id = ?", (stock, cost, product))
    conn.commit()
    return product


def _con_counter(conn):
    row = conn.execute("SELECT value FROM counters WHERE name = 'CON'").fetchone()
    return row[0] if row else 0


def _row(conn, table, item_id):
    return conn.execute(f"SELECT current_stock, unit_cost FROM {table} WHERE id = ?", (item_id,)).fetchone()


def _moves(conn, consignment_id):
    return [dict(r) for r in conn.execute(
        "SELECT * FROM stock_movements WHERE reference_consignment_id = ? ORDER BY id", (consignment_id,))]


def _handover(conn, consignee, product, quantity=4, **kwargs):
    return record_handover(conn, consignee, [{"product_id": product, "quantity": quantity}], **kwargs)


def _refused(exc_type, code, function, *args, **kwargs):
    with pytest.raises(exc_type) as info:
        function(*args, **kwargs)
    assert info.value.code == code
    return info.value.details


def _raw_sale(conn, consignee, line_id, product, quantity, price, status="PENDING"):
    """What the sold-record build will write: a CONSIGNMENT order whose item names the hand-over line (no movements)."""
    order_id = conn.execute(
        "INSERT INTO orders (status, channel, consignee_id, order_date, void_reason, voided_at) "
        "VALUES (?, 'CONSIGNMENT', ?, '2026-11-20 08:00:00', ?, ?)",
        (status, consignee, "test" if status == "VOIDED" else None, "2026-11-21 08:00:00" if status == "VOIDED" else None),
    ).lastrowid
    conn.execute(
        "INSERT INTO order_items (order_id, product_id, quantity, list_price, discount_amount, unit_price, "
        "unit_cost_at_time, consignment_line_id) VALUES (?, ?, ?, ?, 0, ?, 500, ?)",
        (order_id, product, quantity, quantity * price, price, line_id),
    )
    conn.commit()
    return order_id


# ------------------------------------------------------------------ what a hand-over freezes and takes


def test_a_handover_freezes_price_and_cost_takes_the_stock_and_never_touches_the_pnl(test_db, consignee):
    product = stocked_product(test_db, stock=10, unit_cost=500)  # retail 3000
    pnl_before = get_profit_and_loss(test_db)

    consignment_id = _handover(test_db, consignee, product, 4)

    handover = get_handover(test_db, consignment_id)
    assert (handover["consignment_number"], handover["status"], handover["discount_bps"]) == ("CON-000001", "ACTIVE", 3000)
    (line,) = handover["lines"]
    assert (line["quantity"], line["list_unit_price"], line["unit_price"], line["unit_cost"], line["made_quantity"]) == (
        4, 3000, 2100, 500, 0)
    assert (line["sold"], line["returned"], line["out"]) == (0, 0, 4)
    assert (line["line_total_price"], line["line_total_cost"]) == (8400, 2000)
    assert (handover["units"], handover["units_out"], handover["value_out_cost"], handover["value_out_price"]) == (
        4, 4, 2000, 8400)
    stock = _row(test_db, "products", product)
    assert (stock["current_stock"], stock["unit_cost"]) == (6, 500)
    (move,) = _moves(test_db, consignment_id)
    assert (move["reason"], move["quantity_change"], move["unit_cost_at_time"], move["reference_order_id"]) == (
        "SALE", -4, 500, None)
    assert get_profit_and_loss(test_db) == pnl_before
    assert test_db.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0
    assert consignee_figures(test_db) == {consignee: {"units_out": 4, "value_out_cost": 2000, "value_out_price": 8400, "owed": 0}}


def test_hand_over_numbers_count_up(test_db, consignee):
    product = stocked_product(test_db, stock=10)
    first = _handover(test_db, consignee, product, 1)
    second = _handover(test_db, consignee, product, 1)
    assert [get_handover(test_db, i)["consignment_number"] for i in (first, second)] == ["CON-000001", "CON-000002"]
    assert _con_counter(test_db) == 2


def test_the_default_price_is_exact_and_half_even(test_db, consignee):
    # 3005 x 70% = 2103.5 -> 2104 (even); 3015 x 70% = 2110.5 -> 2110 (even)
    a = _product(test_db, "Half Up", 3005)
    b = _product(test_db, "Half Down", 3015)
    consignment_id = record_handover(
        test_db, consignee, [{"product_id": a, "quantity": 1}, {"product_id": b, "quantity": 1}])
    assert [line["unit_price"] for line in get_handover(test_db, consignment_id)["lines"]] == [2104, 2110]


def test_a_typed_price_and_a_handover_discount_override_the_default(test_db, consignee):
    product = stocked_product(test_db, stock=10)
    half = _handover(test_db, consignee, product, 1, discount_bps=5000)
    assert get_handover(test_db, half)["discount_bps"] == 5000
    assert get_handover(test_db, half)["lines"][0]["unit_price"] == 1500
    typed = record_handover(test_db, consignee, [{"product_id": product, "quantity": 2, "unit_price": 2500}])
    line = get_handover(test_db, typed)["lines"][0]
    assert (line["unit_price"], line["list_unit_price"], line["line_total_price"]) == (2500, 3000, 5000)
    free = record_handover(test_db, consignee, [{"product_id": product, "quantity": 1, "unit_price": 0}])
    assert get_handover(test_db, free)["lines"][0]["unit_price"] == 0


def test_bad_prices_and_discounts_are_refused_and_write_nothing(test_db, consignee):
    product = stocked_product(test_db, stock=10)
    with pytest.raises(ValidationError) as info:
        record_handover(test_db, consignee, [{"product_id": product, "quantity": 1, "unit_price": -1}])
    assert info.value.field == "lines.0.unit_price"
    _refused(ValidationError, ErrorCode.AMOUNT_TOO_LARGE, record_handover, test_db, consignee,
             [{"product_id": product, "quantity": 1, "unit_price": 2**53}])
    for bps in (-1, 10001, True):
        with pytest.raises(ValidationError) as info:
            _handover(test_db, consignee, product, 1, discount_bps=bps)
        assert info.value.field == "discount_bps"
    assert test_db.execute("SELECT COUNT(*) FROM consignments").fetchone()[0] == 0
    assert _con_counter(test_db) == 0
    assert _row(test_db, "products", product)["current_stock"] == 10


# ------------------------------------------------------------------ refusals


def test_not_enough_stock_is_refused_and_nothing_is_written(test_db, consignee):
    product = stocked_product(test_db, stock=3)
    with pytest.raises(InsufficientStockError):
        _handover(test_db, consignee, product, 4)
    assert _row(test_db, "products", product)["current_stock"] == 3
    assert test_db.execute("SELECT COUNT(*) FROM consignments").fetchone()[0] == 0
    assert test_db.execute("SELECT COUNT(*) FROM stock_movements WHERE reference_consignment_id IS NOT NULL").fetchone()[0] == 0
    assert _con_counter(test_db) == 0


def test_a_product_with_no_cost_cannot_be_handed_over(test_db, consignee):
    product = add_product(test_db, "Costless", cat(test_db, "VINYL"), 3000, 2000)
    test_db.execute("UPDATE products SET current_stock = 5 WHERE id = ?", (product,))
    test_db.commit()
    details = _refused(ValidationError, ErrorCode.PRODUCT_NO_UNIT_COST, _handover, test_db, consignee, product, 1)
    assert details == {"product_id": product, "product_name": "Costless"}


def test_one_line_per_product_and_active_products_and_consignees_only(test_db, consignee):
    product = stocked_product(test_db, stock=10)
    other = stocked_product(test_db, name="Other LP", stock=10)
    details = _refused(ConflictError, ErrorCode.CONSIGNMENT_DUPLICATE_ITEM, record_handover, test_db, consignee, [
        {"product_id": product, "quantity": 1}, {"product_id": other, "quantity": 1}, {"product_id": product, "quantity": 2}])
    assert details == {"index": 2, "product_id": product}
    test_db.execute("UPDATE products SET is_active = 0 WHERE id = ?", (other,))
    test_db.commit()
    details = _refused(ValidationError, ErrorCode.PRODUCT_INACTIVE, _handover, test_db, consignee, other, 1)
    assert details == {"index": 0, "product_id": other, "product_name": "Other LP"}
    update_consignee(test_db, consignee, is_active=0)
    details = _refused(ConflictError, ErrorCode.CONSIGNEE_INACTIVE, _handover, test_db, consignee, product, 1)
    assert details == {"consignee_id": consignee, "consignee_name": "Test Consignee"}
    with pytest.raises(NotFoundError):
        _handover(test_db, 9999, product, 1)
    update_consignee(test_db, consignee, is_active=1)
    with pytest.raises(NotFoundError):
        _handover(test_db, consignee, 9999, 1)
    with pytest.raises(ValidationError) as info:
        record_handover(test_db, consignee, [])
    assert info.value.field == "lines"
    for quantity in (0, -1, 1.5):
        with pytest.raises(ValidationError):
            _handover(test_db, consignee, product, quantity)


def test_the_day_is_today_or_past_never_future(test_db, consignee):
    product = stocked_product(test_db, stock=10)
    details = _refused(ValidationError, ErrorCode.DATE_IN_FUTURE, _handover, test_db, consignee, product, 1,
                       handover_date="2999-01-01")
    assert "today" in details
    past = _handover(test_db, consignee, product, 1, handover_date="2026-10-10")
    handover = get_handover(test_db, past)
    assert handover["handover_day"] == "2026-10-10"
    # a past day moves only the date; the stock still left now, at today's cost
    assert _moves(test_db, past)[0]["movement_date"][:10] != "2026-10-10"


def test_a_closed_day_does_not_refuse_a_handover_it_has_no_pnl_effect(test_db, consignee):
    product = stocked_product(test_db, stock=10)
    add_partner(test_db, "Solo", 100.0)
    record_profit_distribution(test_db, "2026-10-01", "2026-10-31", 0, allow_exceeding=True)
    consignment_id = _handover(test_db, consignee, product, 1, handover_date="2026-10-10")
    assert get_handover(test_db, consignment_id)["handover_day"] == "2026-10-10"


# ------------------------------------------------------------------ made-to-order products


def test_a_made_to_order_product_takes_finished_stock_first_then_makes_the_rest_at_todays_cost(test_db, consignee, poster):
    # 3 posters: 1 finished at 20,000 + 2 made = 2 x (2 Paper x 1,250 + 1 Print x 9,000) = 23,000
    # line cost = round((1 x 20,000 + 23,000) / 3) = 14,333
    consignment_id = _handover(test_db, consignee, poster["product"], 3)
    (line,) = get_handover(test_db, consignment_id)["lines"]
    assert (line["unit_cost"], line["made_quantity"], line["unit_price"]) == (14_333, 2, 35_000)
    assert _row(test_db, "products", poster["product"])["current_stock"] == 0
    assert _row(test_db, "products", poster["product"])["unit_cost"] == 20_000  # making does not re-cost the product
    assert _row(test_db, "materials", poster["paper"])["current_stock"] == 46
    moves = _moves(test_db, consignment_id)
    assert [(m["item_type"], m["reason"], m["quantity_change"], m["unit_cost_at_time"]) for m in moves] == [
        ("PRODUCT", "SALE", -1, 20_000), ("MATERIAL", "PRODUCTION_CONSUMPTION", -4.0, 1_250)]
    assert all(m["reference_order_id"] is None for m in moves)
    assert test_db.execute("SELECT COUNT(*) FROM production_batches").fetchone()[0] == 0


def test_the_preview_announces_exactly_what_the_write_does_and_writes_nothing(test_db, consignee, poster):
    audit_before = test_db.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    lines = [{"product_id": poster["product"], "quantity": 3}]
    preview = plan_handover(test_db, consignee, lines)
    assert preview["blockers"] == []
    (line,) = preview["lines"]
    assert (line["unit_cost"], line["from_stock"], line["to_make"], line["unit_price"], line["list_unit_price"]) == (
        14_333, 1, 2, 35_000, 50_000)
    assert (line["line_total_price"], line["line_total_cost"]) == (105_000, 42_999)
    (material,) = preview["materials"]
    assert (material["name"], material["quantity"], material["unit_cost"]) == ("Paper", 4.0, 1_250)
    assert (preview["total_price"], preview["total_cost"], preview["discount_bps"]) == (105_000, 42_999, 3000)
    assert test_db.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == audit_before
    assert test_db.execute("SELECT COUNT(*) FROM consignments").fetchone()[0] == 0
    consignment_id = record_handover(test_db, consignee, lines)
    (written,) = get_handover(test_db, consignment_id)["lines"]
    assert (written["unit_cost"], written["made_quantity"], written["unit_price"]) == (line["unit_cost"], line["to_make"], line["unit_price"])


def test_the_preview_lists_every_refusal_as_a_blocker_and_still_writes_nothing(test_db, consignee):
    product = stocked_product(test_db, stock=2)
    update_consignee(test_db, consignee, is_active=0)
    preview = plan_handover(test_db, consignee, [
        {"product_id": product, "quantity": 5}], handover_date="2999-01-01")
    codes = [b["code"] for b in preview["blockers"]]
    assert codes == ["CONSIGNEE_INACTIVE", "DATE_IN_FUTURE", "INSUFFICIENT_STOCK"]
    assert test_db.execute("SELECT COUNT(*) FROM consignments").fetchone()[0] == 0


def test_a_made_to_order_product_without_a_recipe_is_refused(test_db, consignee):
    product = add_product(test_db, "No recipe", cat(test_db, "POSTER"), 50_000, 40_000, made_to_order=True)
    details = _refused(ValidationError, ErrorCode.PRODUCT_NO_RECIPE, _handover, test_db, consignee, product, 1)
    assert details["product_id"] == product


# ------------------------------------------------------------------ reads


def test_open_lines_and_lists_follow_the_hand_overs(test_db, consignee):
    product = stocked_product(test_db, stock=10)
    other = add_consignee(test_db, "Other Consignee")
    first = _handover(test_db, consignee, product, 4, handover_date="2026-10-10")
    second = _handover(test_db, other, product, 2, handover_date="2026-10-12")
    assert [line["consignment_id"] for line in open_lines(test_db)] == [first, second]
    assert [line["out"] for line in open_lines(test_db, consignee)] == [4]
    assert [h["id"] for h in list_handovers(test_db)] == [second, first]  # newest first
    assert [h["id"] for h in list_handovers(test_db, consignee)] == [first]
    cancel_handover(test_db, first, "mistake")
    assert [h["id"] for h in list_handovers(test_db)] == [second]
    assert [h["id"] for h in list_handovers(test_db, include_cancelled=True)] == [second, first]
    assert consignee_figures(test_db).keys() == {other}


# ------------------------------------------------------------------ edit


def test_an_edit_changes_the_day_the_note_and_prices_and_moves_no_stock(test_db, consignee):
    product = stocked_product(test_db, stock=10)
    consignment_id = _handover(test_db, consignee, product, 4, handover_date="2026-10-10")
    line_id = get_handover(test_db, consignment_id)["lines"][0]["id"]
    moves_before = _moves(test_db, consignment_id)
    update_handover(test_db, consignment_id, handover_date="2026-10-08", notes="  first batch  ",
                    lines=[{"line_id": line_id, "unit_price": 2000}])
    handover = get_handover(test_db, consignment_id)
    assert (handover["handover_day"], handover["notes"]) == ("2026-10-08", "first batch")
    assert handover["lines"][0]["unit_price"] == 2000
    assert handover["lines"][0]["unit_cost"] == 500 and handover["lines"][0]["list_unit_price"] == 3000
    assert _moves(test_db, consignment_id) == moves_before
    assert _row(test_db, "products", product)["current_stock"] == 6
    update_handover(test_db, consignment_id, notes=None)
    assert get_handover(test_db, consignment_id)["notes"] is None


def test_an_edit_keeps_the_time_of_day_when_the_day_does_not_change(test_db, consignee):
    product = stocked_product(test_db, stock=10)
    consignment_id = _handover(test_db, consignee, product, 1)
    moment = get_handover(test_db, consignment_id)["handover_date"]
    update_handover(test_db, consignment_id, handover_date=get_handover(test_db, consignment_id)["handover_day"])
    assert get_handover(test_db, consignment_id)["handover_date"] == moment


def test_edit_refusals(test_db, consignee):
    product = stocked_product(test_db, stock=10)
    other = stocked_product(test_db, name="Other LP", stock=10)
    consignment_id = _handover(test_db, consignee, product, 4, handover_date="2026-10-10")
    elsewhere = _handover(test_db, consignee, other, 1)
    foreign_line = get_handover(test_db, elsewhere)["lines"][0]["id"]
    line_id = get_handover(test_db, consignment_id)["lines"][0]["id"]
    _refused(ValidationError, ErrorCode.DATE_IN_FUTURE, update_handover, test_db, consignment_id, handover_date="2999-01-01")
    details = _refused(ConflictError, ErrorCode.CONSIGNMENT_LINE_MISMATCH, update_handover, test_db, consignment_id,
                       lines=[{"line_id": foreign_line, "unit_price": 1}])
    assert details == {"index": 0, "consignment_line_id": foreign_line}
    _refused(ConflictError, ErrorCode.CONSIGNMENT_DUPLICATE_ITEM, update_handover, test_db, consignment_id,
             lines=[{"line_id": line_id, "unit_price": 1}, {"line_id": line_id, "unit_price": 2}])
    with pytest.raises(ValidationError):
        update_handover(test_db, consignment_id, lines=[{"line_id": line_id, "unit_price": -5}])
    with pytest.raises(ValidationError):
        update_handover(test_db, consignment_id, handover_date=None)
    with pytest.raises(ValidationError):
        update_handover(test_db, consignment_id, status="CANCELLED")
    with pytest.raises(NotFoundError):
        update_handover(test_db, 9999, notes="x")
    cancel_handover(test_db, consignment_id, "mistake")
    details = _refused(ConflictError, ErrorCode.CONSIGNMENT_ALREADY_CANCELLED, update_handover, test_db, consignment_id, notes="x")
    assert details["consignment_id"] == consignment_id


def test_after_a_return_the_day_cannot_move_past_it_and_after_a_sale_the_price_is_fixed(test_db, consignee):
    product = stocked_product(test_db, stock=10)
    consignment_id = _handover(test_db, consignee, product, 6, handover_date="2026-10-10")
    line_id = get_handover(test_db, consignment_id)["lines"][0]["id"]
    record_consignment_return(test_db, consignee, [{"consignment_line_id": line_id, "quantity": 1}], return_date="2026-10-15")
    details = _refused(ConflictError, ErrorCode.CONSIGNMENT_HAS_ACTIVITY, update_handover, test_db, consignment_id,
                       handover_date="2026-10-20")
    assert details == {"consignment_id": consignment_id, "returns": 1, "sales": 0, "first_activity_date": "2026-10-15"}
    update_handover(test_db, consignment_id, handover_date="2026-10-15")  # up to the first return's day is fine
    update_handover(test_db, consignment_id, lines=[{"line_id": line_id, "unit_price": 1900}])  # a return fixes no price
    _raw_sale(test_db, consignee, line_id, product, 2, 1900)
    details = _refused(ConflictError, ErrorCode.CONSIGNMENT_HAS_ACTIVITY, update_handover, test_db, consignment_id,
                       lines=[{"line_id": line_id, "unit_price": 1800}])
    assert details["sales"] == 1
    update_handover(test_db, consignment_id, lines=[{"line_id": line_id, "unit_price": 1900}])  # same price: no change


# ------------------------------------------------------------------ cancel


def test_a_cancel_puts_the_stock_back_at_the_frozen_cost_and_keeps_the_hand_over(test_db, consignee):
    product = stocked_product(test_db, stock=10, unit_cost=500)
    consignment_id = _handover(test_db, consignee, product, 4)
    pnl = get_profit_and_loss(test_db)
    cancel_handover(test_db, consignment_id, "  entered twice ")
    handover = get_handover(test_db, consignment_id)
    assert (handover["status"], handover["cancel_reason"]) == ("CANCELLED", "entered twice")
    assert handover["cancelled_at"] is not None and handover["consignment_number"] == "CON-000001"
    assert handover["lines"][0]["quantity"] == 4 and handover["lines"][0]["out"] == 0
    assert (handover["units_out"], handover["value_out_cost"], handover["value_out_price"]) == (0, 0, 0)
    stock = _row(test_db, "products", product)
    assert (stock["current_stock"], stock["unit_cost"]) == (10, 500)
    reason = [(m["reason"], m["quantity_change"], m["unit_cost_at_time"]) for m in _moves(test_db, consignment_id)]
    assert reason == [("SALE", -4, 500), ("RETURN", 4, 500)]
    assert get_profit_and_loss(test_db) == pnl
    assert consignee_figures(test_db) == {}


def test_a_cancel_blends_the_frozen_cost_into_a_cost_that_changed_since(test_db, consignee):
    product = stocked_product(test_db, stock=10, unit_cost=500)
    consignment_id = _handover(test_db, consignee, product, 4)  # stock 6 at 500
    record_product_purchase(test_db, product, 10, 8_000)  # stock 16; cost round((6x500 + 8,000) / 16) = 688 (687.5)
    assert _row(test_db, "products", product)["unit_cost"] == 688
    preview = plan_cancel_handover(test_db, consignment_id)
    assert preview["blockers"] == []
    assert preview["products"] == [{"item_id": product, "name": "Test LP", "quantity": 4,
                                    "unit_cost_before": 688, "unit_cost_after": 650}]
    cancel_handover(test_db, consignment_id, "mistake")
    stock = _row(test_db, "products", product)
    # (16 x 688 + 4 x 500) / 20 = 650.4 -> 650
    assert (stock["current_stock"], stock["unit_cost"]) == (20, 650)


def test_a_cancel_of_a_made_to_order_hand_over_returns_the_finished_unit_and_the_materials(test_db, consignee, poster):
    consignment_id = _handover(test_db, consignee, poster["product"], 3)
    preview = plan_cancel_handover(test_db, consignment_id)
    assert preview["blockers"] == []
    assert [(p["item_id"], p["quantity"]) for p in preview["products"]] == [(poster["product"], 1)]
    assert [(m["item_id"], m["quantity"]) for m in preview["materials"]] == [(poster["paper"], 4.0)]
    cancel_handover(test_db, consignment_id, "mistake")
    assert _row(test_db, "products", poster["product"])["current_stock"] == 1  # the made units do not become stock
    assert _row(test_db, "products", poster["product"])["unit_cost"] == 20_000
    assert _row(test_db, "materials", poster["paper"])["current_stock"] == 50


def test_cancel_refusals(test_db, consignee):
    product = stocked_product(test_db, stock=10)
    consignment_id = _handover(test_db, consignee, product, 4)
    for blank in ("", "   "):
        _refused(ValidationError, ErrorCode.VOID_REASON_REQUIRED, cancel_handover, test_db, consignment_id, blank)
    line_id = get_handover(test_db, consignment_id)["lines"][0]["id"]
    record_consignment_return(test_db, consignee, [{"consignment_line_id": line_id, "quantity": 1}])
    details = _refused(ConflictError, ErrorCode.CONSIGNMENT_HAS_ACTIVITY, cancel_handover, test_db, consignment_id, "x")
    assert (details["returns"], details["sales"]) == (1, 0)
    assert [b["code"] for b in plan_cancel_handover(test_db, consignment_id)["blockers"]] == ["CONSIGNMENT_HAS_ACTIVITY"]
    assert get_handover(test_db, consignment_id)["status"] == "ACTIVE"
    with pytest.raises(NotFoundError):
        cancel_handover(test_db, 9999, "x")


def test_an_active_sale_blocks_a_cancel_but_a_voided_sale_does_not(test_db, consignee):
    product = stocked_product(test_db, stock=10)
    consignment_id = _handover(test_db, consignee, product, 4)
    line_id = get_handover(test_db, consignment_id)["lines"][0]["id"]
    _raw_sale(test_db, consignee, line_id, product, 1, 2100, status="VOIDED")
    assert get_handover(test_db, consignment_id)["lines"][0]["sold"] == 0
    _raw_sale(test_db, consignee, line_id, product, 3, 2100)
    handover = get_handover(test_db, consignment_id)["lines"][0]
    assert (handover["sold"], handover["out"]) == (3, 1)
    details = _refused(ConflictError, ErrorCode.CONSIGNMENT_HAS_ACTIVITY, cancel_handover, test_db, consignment_id, "x")
    assert (details["returns"], details["sales"]) == (0, 1)


def test_cancelling_twice_and_cancelling_after_a_stocktake_are_refused(test_db, consignee):
    product = stocked_product(test_db, stock=10)
    counted = _handover(test_db, consignee, product, 4)
    # a count after the hand-over already saw the shelf without those 4 units
    apply_stocktake(test_db, [{"item_type": "PRODUCT", "item_id": product, "counted": 7, "system_quantity": 6}])
    details = _refused(ConflictError, ErrorCode.STOCKTAKE_AFTER_HANDOVER, cancel_handover, test_db, counted, "x")
    assert (details["consignment_id"], details["item_type"], details["item_id"]) == (counted, "PRODUCT", product)
    assert [b["code"] for b in plan_cancel_handover(test_db, counted)["blockers"]] == ["STOCKTAKE_AFTER_HANDOVER"]
    # a hand-over made after the count is fine, and cancelling it twice is not
    later = _handover(test_db, consignee, product, 2)
    cancel_handover(test_db, later, "mistake")
    details = _refused(ConflictError, ErrorCode.CONSIGNMENT_ALREADY_CANCELLED, cancel_handover, test_db, later, "again")
    assert details["consignment_id"] == later and details["cancelled_at"] is not None
    assert [b["code"] for b in plan_cancel_handover(test_db, later)["blockers"]] == ["CONSIGNMENT_ALREADY_CANCELLED"]


def test_a_handover_is_one_audit_operation(test_db, consignee, poster):
    consignment_id = _handover(test_db, consignee, poster["product"], 3)
    ops = test_db.execute(
        "SELECT DISTINCT op_id FROM audit_log WHERE operation = 'record_handover'").fetchall()
    assert len(ops) == 1
    tables = {r[0] for r in test_db.execute(
        "SELECT DISTINCT entity_type FROM audit_log WHERE op_id = ?", (ops[0][0],))}
    assert {"consignments", "consignment_lines", "stock_movements", "products", "materials"} <= tables
    cancel_handover(test_db, consignment_id, "mistake")
    assert len(test_db.execute("SELECT DISTINCT op_id FROM audit_log WHERE operation = 'cancel_handover'").fetchall()) == 1
