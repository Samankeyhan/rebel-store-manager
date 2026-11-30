"""A sale on a past day is stored at 23:59:59 local time of that day, so it sorts after the sales already entered on it
(accounting-rules section 7, Backdated orders). Everything that reads the day must still read the chosen day."""

from datetime import date

import pytest

import db.consignments
import db.orders
import db.settlements
import db.timeutil
from db import jalali
from db.consignees import add_consignee
from db.consignments import open_lines, plan_consignment_sale, record_consignment_sale, record_handover
from db.errors import ErrorCode, ValidationError
from db.order_edits import edit_order
from db.orders import get_order, list_orders, record_order
from db.payment_methods import add_payment_method
from db.reports import get_profit_and_loss
from db.settlements import get_pending, get_settlement, record_settlement
from db.timeutil import day_sale_moment, local_day, normalize_sale_date
from tests.helpers import stocked_product

TODAY = date(2026, 10, 23)  # 1 Aban 1405
NOW = "2026-10-23 06:30:00"  # 10:00 in Tehran on TODAY


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    for module in (db.orders, db.timeutil, db.settlements, db.consignments):
        monkeypatch.setattr(module, "today_local", lambda conn=None: TODAY)
    for module in (db.timeutil, db.consignments):
        monkeypatch.setattr(module, "now_utc", lambda: NOW)


@pytest.fixture
def shop(test_db):
    return {
        "product": stocked_product(test_db, stock=50, unit_cost=400),
        "card": add_payment_method(test_db, "Card", "IMMEDIATE"),
        "days": add_payment_method(test_db, "Gateway", "DAYS_AFTER", 2),
        "monthly": add_payment_method(test_db, "Digipay", "DAY_OF_NEXT_MONTH", 7),
    }


def _sell(conn, shop, method="card", **kwargs):
    return record_order(
        conn, "IN_PERSON", [{"product_id": shop["product"], "quantity": 1, "unit_price": 1_000}],
        payment_method_id=shop[method], **kwargs,
    )


def _order(conn, order_id):
    return get_order(conn, order_id)["order"]


@pytest.mark.parametrize(
    "day, stored",
    [
        ("2026-10-22", "2026-10-22 20:29:59"),  # 30 Mehr, the last day of a Jalali month
        ("2026-10-23", NOW),  # today, 1 Aban
        ("2026-09-30", "2026-09-30 20:29:59"),  # the last day of a Gregorian month
        ("2026-08-31", "2026-08-31 20:29:59"),
        ("2026-09-22", "2026-09-22 20:29:59"),  # 31 Shahrivar, the last day of a Jalali month
        ("2026-03-20", "2026-03-20 20:29:59"),  # the last day of a Jalali year
        ("2025-12-31", "2025-12-31 20:29:59"),
    ],
)
def test_the_stored_moment_and_the_local_day_of_a_sale(test_db, shop, day, stored):
    order = _order(test_db, _sell(test_db, shop, order_date=day))
    assert order["order_date"] == stored
    assert local_day(order["order_date"], test_db).isoformat() == day


def test_a_sale_without_a_date_keeps_the_database_clock(test_db, shop):
    before = test_db.execute("SELECT strftime('%Y-%m-%d %H:%M:%S', 'now')").fetchone()[0]
    stored = _order(test_db, _sell(test_db, shop))["order_date"]
    after = test_db.execute("SELECT strftime('%Y-%m-%d %H:%M:%S', 'now')").fetchone()[0]
    assert before <= stored <= after


def test_an_explicit_time_is_kept(test_db, shop):
    assert _order(test_db, _sell(test_db, shop, order_date="2026-10-22 14:15"))["order_date"] == "2026-10-22 10:45:00"
    assert normalize_sale_date("2026-10-22 00:00", test_db) == "2026-10-21 20:30:00"


def test_the_timezone_setting_is_used(test_db):
    test_db.execute("UPDATE settings SET value = 'Europe/Berlin' WHERE key = 'timezone'")
    assert day_sale_moment(date(2026, 1, 15), test_db) == "2026-01-15 22:59:59"


def test_backdated_sales_sort_after_that_days_earlier_sales_and_keep_entry_order(test_db, shop):
    day = "2026-10-22"
    earlier = [_sell(test_db, shop, order_date=f"{day} {time}") for time in ("09:00", "12:00", "18:30", "22:00", "23:59")]
    previous_day = _sell(test_db, shop, order_date="2026-10-21")
    sixth = _sell(test_db, shop, order_date=day)
    next_day = _sell(test_db, shop, order_date="2026-10-23")
    seventh = _sell(test_db, shop, order_date=day)

    newest_first = [o["id"] for o in list_orders(test_db)]
    assert newest_first == [next_day, seventh, sixth, *reversed(earlier), previous_day]
    # the whole day, the two 23:59:59 sales included, is inside its own date filter and report
    assert [o["id"] for o in list_orders(test_db, start_date=day, end_date=day)] == [seventh, sixth, *reversed(earlier)]
    assert get_profit_and_loss(test_db, day, day)["order_count"] == 7


def test_settlement_lists_break_a_paid_day_tie_by_order_date_then_id(test_db, shop):
    day = "2026-10-20"
    backdated = _sell(test_db, shop, "days", order_date=day)
    daytime = _sell(test_db, shop, "days", order_date=f"{day} 11:00")
    second = _sell(test_db, shop, "days", order_date=day)
    expected = [daytime, backdated, second]

    pending = get_pending(test_db)[0]
    assert [o["id"] for g in pending["groups"] for o in g["orders"]] == expected
    settlement = record_settlement(test_db, shop["days"], TODAY.isoformat(), 3_000, order_ids=expected)
    assert [o["id"] for o in get_settlement(test_db, settlement)["orders"]] == expected


@pytest.mark.parametrize(
    "method, day, expected_date",
    [
        ("card", "2026-10-22", "2026-10-22"),
        ("days", "2026-09-30", "2026-10-02"),
        ("monthly", "2026-10-22", "2026-10-29"),  # paid in Mehr: 7 Aban
        ("monthly", "2026-10-23", "2026-11-28"),  # paid in Aban: 7 Azar
    ],
)
def test_paid_date_jalali_month_and_expected_settlement_follow_the_chosen_day(test_db, shop, method, day, expected_date):
    order = _order(test_db, _sell(test_db, shop, method, order_date=day))
    assert order["paid_date"] == day
    assert (order["paid_jalali_year"], order["paid_jalali_month"]) == jalali.to_jalali(date.fromisoformat(day))[:2]
    assert order["expected_settlement_date"] == expected_date


def test_a_future_day_is_still_refused(test_db, shop):
    with pytest.raises(ValidationError) as exc_info:
        _sell(test_db, shop, order_date="2026-10-24")
    assert (exc_info.value.code, exc_info.value.field) == (ErrorCode.DATE_IN_FUTURE, "order_date")


def test_an_edit_to_a_past_day_follows_the_same_rule(test_db, shop):
    day = "2026-10-22"
    morning = _sell(test_db, shop, order_date=f"{day} 10:00")
    forgot = _sell(test_db, shop, order_date="2026-10-23 09:00")  # entered the next morning without the date
    edit_order(test_db, forgot, order_date=day)
    assert _order(test_db, forgot)["order_date"] == "2026-10-22 20:29:59"
    assert [o["id"] for o in list_orders(test_db)] == [forgot, morning]


def test_a_consignment_sale_follows_the_rule_and_its_handover_does_not(test_db, shop):
    consignee = add_consignee(test_db, "Test Consignee", 3000)
    handover = record_handover(test_db, consignee, [{"product_id": shop["product"], "quantity": 3}], "2026-10-22")
    assert test_db.execute("SELECT handover_date FROM consignments WHERE id = ?", (handover,)).fetchone()[0] == (
        "2026-10-21 20:30:00"
    )
    line = open_lines(test_db, consignee)[0]["line_id"]
    lines = [{"consignment_line_id": line, "quantity": 1}]

    plan = plan_consignment_sale(test_db, consignee, lines, "2026-10-22")
    assert (plan["sale_date"], plan["sale_day"], plan["blockers"]) == ("2026-10-22 20:29:59", "2026-10-22", [])
    past = record_consignment_sale(test_db, consignee, lines, "2026-10-22")
    assert _order(test_db, past)["order_date"] == "2026-10-22 20:29:59"
    today = record_consignment_sale(test_db, consignee, lines, "2026-10-23")
    assert _order(test_db, today)["order_date"] == NOW
    assert _order(test_db, record_consignment_sale(test_db, consignee, lines))["order_date"] == NOW
