"""The P&L's consignment split, the comparison with the previous period and the category report (accounting-rules
section 9). Month edges are Tehran time: 1 Azar 1405 00:00 local is 2026-11-21 20:30 UTC."""

from datetime import date

import pytest
from fastapi.testclient import TestClient

import db.reports
from api.main import app
from db.categories import create_category
from db.consignees import add_consignee
from db.consignments import get_handover, record_consignment_sale, record_handover
from db.expenses import add_expense, add_expense_category
from db.jalali import month_range, previous_period
from db.order_voids import void_order
from db.orders import record_order
from db.postage import record_postage_batch
from db.products import add_product
from db.reports import (
    get_category_performance,
    get_product_performance,
    get_profit_and_loss,
    get_profit_and_loss_comparison,
)
from db.returns import process_return
from tests.helpers import cat, sale_method

MEHR = ("2026-09-23", "2026-10-22")
ABAN = ("2026-10-23", "2026-11-21")
AZAR = ("2026-11-22", "2026-12-21")


def _days(*texts):
    return tuple(date.fromisoformat(t) for t in texts)


def _today(monkeypatch, day: str):
    monkeypatch.setattr(db.reports, "today_local", lambda conn=None: date.fromisoformat(day))


# ------------------------------------------------------------------ which days are compared


@pytest.mark.parametrize(
    "start, end, today, previous",
    [
        # a finished month: the whole previous month, whatever the lengths
        (*ABAN, "2026-12-08", (*MEHR, ABAN[1], False)),
        # an unfinished month: the same number of days (1-16 Azar against 1-16 Aban)
        (*AZAR, "2026-12-07", ("2026-10-23", "2026-11-07", "2026-12-07", True)),
        (*AZAR, "2026-11-22", ("2026-10-23", "2026-10-23", "2026-11-22", True)),
        # its last day is today: still not finished
        (*ABAN, "2026-11-21", ("2026-09-23", "2026-10-22", "2026-11-21", True)),
        # a finished custom range: the same length right before it
        ("2026-11-10", "2026-11-14", "2026-12-08", ("2026-11-05", "2026-11-09", "2026-11-14", False)),
        # an unfinished custom range: as many days as it has had, from `length` days earlier
        ("2026-11-10", "2026-11-19", "2026-11-12", ("2026-10-31", "2026-11-02", "2026-11-12", True)),
    ],
)
def test_previous_period(start, end, today, previous):
    *days, partial = previous
    assert previous_period(*_days(start, end, today)) == (*_days(*days), partial)


def test_previous_period_never_runs_past_the_shorter_previous_month():
    first, last = month_range(1406, 1)  # Farvardin, 31 days, after Esfand 1405 (29 days)
    esfand = month_range(1405, 12)
    assert previous_period(first, last, last)[:2] == esfand
    mehr, shahrivar = month_range(1405, 7), month_range(1405, 6)
    assert previous_period(*mehr, date(2027, 1, 1))[:2] == shahrivar  # finished: all 31 days of Shahrivar


def test_previous_period_of_a_whole_year_is_the_year_before():
    start, end = month_range(1405, 1)[0], month_range(1405, 12)[1]
    today = date(2026, 12, 8)
    first, last, compared_end, partial = previous_period(start, end, today)
    assert (first, compared_end, partial) == (month_range(1404, 1)[0], today, True)
    assert last - first == today - start
    assert previous_period(start, end, date(2027, 6, 1))[:2] == (month_range(1404, 1)[0], month_range(1404, 12)[1])


def test_a_range_that_has_not_started_has_no_previous_period():
    assert previous_period(*_days("2026-12-22", "2027-01-20", "2026-12-08")) is None
    assert previous_period(*_days("2026-11-10", "2026-11-09", "2026-12-08")) is None


# ------------------------------------------------------------------ the shop


def _product(conn, name, category_id, cost=400):
    product = add_product(conn, name, category_id, 3000, 2000)
    conn.execute("UPDATE products SET current_stock = 100, unit_cost = ? WHERE id = ?", (cost, product))
    conn.commit()
    return product


def _sell(conn, product, quantity=1, price=3000, when="2026-11-10", status="PAID"):
    return record_order(
        conn, "IN_PERSON", [{"product_id": product, "quantity": quantity, "unit_price": price}],
        packaging_kit_id=None, payment_method_id=sale_method(conn), status=status, order_date=when,
    )


@pytest.fixture
def shop(test_db):
    """Vinyl with a subcategory (and one product left on the parent), a cassette, another category,
    sales either side of the Aban/Azar edge, a consignment sale, and a voided and a cancelled order."""
    conn = test_db
    vinyl = cat(conn, "VINYL")
    on_parent = _product(conn, "Parent LP", vinyl)
    seven_inch = create_category(conn, "PRODUCT", "7 inch", parent_id=vinyl)
    single = _product(conn, "Single", seven_inch, cost=100)
    tape = _product(conn, "Tape", cat(conn, "CASSETTE"), cost=200)
    loose = _product(conn, "Loose item", cat(conn, "OTHER"), cost=50)

    _sell(conn, on_parent, 2, when="2026-11-21 23:59")  # 20:29 UTC: still Aban
    _sell(conn, single, 3, price=1000, when="2026-11-22 00:01")  # 20:31 UTC: Azar
    _sell(conn, tape, 1, price=2000, when="2026-11-25")
    _sell(conn, loose, 1, price=500, when="2026-11-26")
    void_order(conn, _sell(conn, tape, 5, when="2026-11-26"), "entered by mistake")
    process_return(conn, _sell(conn, tape, 7, when="2026-11-27"), "CANCELLED", "changed mind")

    consignee = add_consignee(conn, "Test Consignee", default_discount_bps=3000)
    handover = record_handover(conn, consignee, [{"product_id": single, "quantity": 10}], handover_date="2026-11-23")
    line = get_handover(conn, handover)["lines"][0]["id"]
    record_consignment_sale(conn, consignee, [{"consignment_line_id": line, "quantity": 4}], sale_date="2026-11-24")

    rent, ads = add_expense_category(conn, "Rent"), add_expense_category(conn, "Ads")
    add_expense(conn, rent, 700, expense_date="2026-11-21 23:59")
    add_expense(conn, rent, 900, expense_date="2026-11-22 00:01")
    add_expense(conn, ads, 150, expense_date="2026-11-30")
    record_postage_batch(conn, 300, 1, paid_date="2026-11-21 23:59")
    return {"vinyl": vinyl, "seven_inch": seven_inch, "on_parent": on_parent, "single": single, "tape": tape, "loose": loose}


def test_the_month_edge_is_tehran_midnight(test_db, shop):
    moments = [r[0] for r in test_db.execute("SELECT order_date FROM orders WHERE id <= 2 ORDER BY id")]
    assert moments == ["2026-11-21 20:29:00", "2026-11-21 20:31:00"]
    aban, azar = get_profit_and_loss(test_db, *ABAN), get_profit_and_loss(test_db, *AZAR)
    assert (aban["order_count"], aban["items_revenue"], aban["operating_expenses"], aban["postage_actual"]) == (1, 6000, 700, 300)
    assert (azar["operating_expenses"], azar["postage_actual"]) == (1050, 0)


def test_consignment_sales_are_their_own_part_of_items_revenue(test_db, shop):
    azar = get_profit_and_loss(test_db, *AZAR)
    # consignment: 4 x 2,100 = 8,400, cost 4 x 100; shop sales: 3 x 1,000 + 2,000 + 500
    assert (azar["consignment_revenue"], azar["consignment_cogs"], azar["product_sales_revenue"]) == (8400, 400, 5500)
    assert azar["items_revenue"] == azar["product_sales_revenue"] + azar["consignment_revenue"] == 13_900
    assert azar["total_revenue"] == azar["items_revenue"] + azar["shipping_revenue"]
    assert azar["cogs"] == 300 + 200 + 50 + 400


# ------------------------------------------------------------------ the comparison


def test_comparison_of_an_unfinished_month_takes_the_same_days_of_the_month_before(test_db, shop, monkeypatch):
    _today(monkeypatch, "2026-12-07")  # 16 Azar
    result = get_profit_and_loss_comparison(test_db, *AZAR)
    assert (result["previous_start"], result["previous_end"], result["compared_end"], result["partial"]) == (
        "2026-10-23", "2026-11-07", "2026-12-07", True)
    assert result["current"] == get_profit_and_loss(test_db, *AZAR)
    assert result["previous"] == get_profit_and_loss(test_db, "2026-10-23", "2026-11-07")
    assert result["previous"]["order_count"] == 0  # the 30 Aban sale is past day 16


def test_comparison_of_a_finished_month_takes_the_whole_month_before(test_db, shop, monkeypatch):
    _today(monkeypatch, "2027-01-05")
    result = get_profit_and_loss_comparison(test_db, *AZAR)
    assert (result["previous_start"], result["previous_end"], result["partial"]) == (*ABAN, False)
    assert result["previous"] == get_profit_and_loss(test_db, *ABAN)
    assert result["change"] == {k: result["current"][k] - result["previous"][k] for k in result["current"]}
    assert result["change"]["order_count"] == result["current"]["order_count"] - 1

    rows = {r["category_name"]: (r["current"], r["previous"], r["change"]) for r in result["expense_categories"]}
    assert rows == {"Rent": (900, 700, 200), "Ads": (150, 0, 150)}
    for column, pnl in (("current", result["current"]), ("previous", result["previous"])):
        assert sum(r[column] for r in result["expense_categories"]) == pnl["operating_expenses"]


@pytest.mark.parametrize("bounds", [(None, None), (AZAR[0], None), (None, AZAR[1])])
def test_without_both_bounds_there_is_no_comparison(test_db, shop, bounds):
    result = get_profit_and_loss_comparison(test_db, *bounds)
    assert result["previous"] is None and result["change"] is None and result["expense_categories"] == []
    assert result["current"] == get_profit_and_loss(test_db, *bounds)


# ------------------------------------------------------------------ categories


@pytest.mark.parametrize("bounds", [(None, None), ABAN, AZAR, ("2026-01-01", "2026-01-31")])
def test_category_totals_equal_the_pnl_product_lines(test_db, shop, bounds):
    report = get_category_performance(test_db, *bounds)
    pnl = get_profit_and_loss(test_db, *bounds)
    total = report["total"]
    assert (total["total_revenue"], total["total_cost"], total["consignment_revenue"]) == (
        pnl["items_revenue"], pnl["cogs"], pnl["consignment_revenue"])
    assert total["total_profit"] == total["total_revenue"] - total["total_cost"]
    assert total["units_sold"] == sum(p["units_sold"] for p in get_product_performance(test_db, *bounds))
    for key in total:
        assert sum(node[key] for node in report["categories"]) == total[key]
        for node in report["categories"]:
            assert node[key] == sum(s[key] for s in node["subcategories"]) + sum(p[key] for p in node["products"])


def test_the_category_tree(test_db, shop):
    report = get_category_performance(test_db)
    nodes = {node["category_id"]: node for node in report["categories"]}
    assert set(nodes) == {shop["vinyl"], cat(test_db, "CASSETTE"), cat(test_db, "OTHER")}
    vinyl = nodes[shop["vinyl"]]
    # the parent holds its own product and its subcategory
    assert [p["product_id"] for p in vinyl["products"]] == [shop["on_parent"]]
    (sub,) = vinyl["subcategories"]
    assert (sub["category_id"], sub["units_sold"], sub["total_revenue"]) == (shop["seven_inch"], 7, 11_400)
    assert (sub["consignment_units"], sub["consignment_revenue"]) == (4, 8400)
    assert (vinyl["units_sold"], vinyl["total_revenue"], vinyl["total_cost"]) == (9, 17_400, 1500)
    # the voided and the cancelled sales are not counted
    tape = nodes[cat(test_db, "CASSETTE")]
    assert (tape["units_sold"], tape["total_revenue"]) == (1, 2000)
    assert nodes[cat(test_db, "OTHER")]["total_revenue"] == 500
    assert [n["total_revenue"] for n in report["categories"]] == [17_400, 2000, 500]


def test_an_empty_period_has_no_categories(test_db, shop):
    report = get_category_performance(test_db, "2026-01-01", "2026-01-31")
    assert report["categories"] == [] and set(report["total"].values()) == {0}


# ------------------------------------------------------------------ API


def test_the_endpoints(tmp_path, monkeypatch):
    monkeypatch.setenv("REBEL_DB", str(tmp_path / "api.db"))
    with TestClient(app) as client:
        empty = client.get("/reports/categories").json()
        assert empty["categories"] == [] and empty["total"]["total_revenue"] == 0
        compared = client.get(
            "/reports/profit-and-loss/comparison", params={"start_date": ABAN[0], "end_date": ABAN[1]}
        )
        assert compared.status_code == 200, compared.text
        body = compared.json()
        assert body["previous_start"] == MEHR[0] and body["change"]["net_profit"] == 0
        assert body["current"]["consignment_revenue"] == 0
        assert client.get("/reports/profit-and-loss/comparison").json()["previous"] is None
        assert client.get("/reports/categories", params={"start_date": "not-a-day"}).status_code == 422
