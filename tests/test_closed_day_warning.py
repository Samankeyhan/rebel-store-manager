"""The closed-day warning (accounting-rules section 11): which closing a local day is in, what the forms ask before saving,
what a cancel or a refund would change, and that the closing list shows the change once the row is saved. Fictional data.
"Today" is 8 December 2026 (17 Azar 1405). Closing A is 23 October .. 18 November 2026 (1 .. 27 Aban 1405); in Tehran the
last closed moment is 2026-11-18 23:59 local = 20:29 UTC, and 20:30 UTC is already 28 Aban."""

from datetime import date

import pytest
from fastapi.testclient import TestClient

import db.cash_profit
import db.distributions
import db.orders
import db.partner_shares
import db.returns
import db.timeutil
from api.main import app
from db.adjustments import record_service_waste
from db.closings import close_period, list_closings, reopen_closing
from db.consignment_convert import closed_period_warning
from db.expenses import add_expense, add_expense_category
from db.materials import add_material
from db.orders import record_order
from db.period_lock import closing_for_day
from db.postage import record_postage_batch
from db.returns import plan_return, process_return
from tests.helpers import sale_method, stocked_product

TODAY = date(2026, 12, 8)
FIRST, LAST = "2026-10-23", "2026-11-18"


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    for module in (db.cash_profit, db.distributions, db.orders, db.partner_shares, db.returns, db.timeutil):
        monkeypatch.setattr(module, "today_local", lambda conn=None: TODAY)


def _closing(conn, start=FIRST, end=LAST):
    closing_id = conn.execute(
        "INSERT INTO period_closings (period_start, period_end, net_profit_at_closing) VALUES (?, ?, 0)", (start, end)
    ).lastrowid
    conn.commit()
    return closing_id


# ------------------------------------------------------------------ which closing a day is in


@pytest.mark.parametrize(
    ("day", "inside"),
    [("2026-10-22", False), (FIRST, True), ("2026-11-05", True), (LAST, True), ("2026-11-19", False)],
    ids=["the day before it starts", "its first day", "a day in the middle", "its last day", "the day after it ends"],
)
def test_the_boundary_days(test_db, day, inside):
    closing_id = _closing(test_db)
    expected = {"id": closing_id, "period_start": FIRST, "period_end": LAST} if inside else None
    assert closing_for_day(test_db, day) == expected
    assert closing_for_day(test_db, date.fromisoformat(day)) == expected


def test_no_closing_at_all(test_db):
    assert closing_for_day(test_db, LAST) is None


def test_a_reopened_closing_is_not_in_force(test_db):
    closing_id = _closing(test_db)
    reopen_closing(test_db, closing_id)
    assert closing_for_day(test_db, LAST) is None


def test_each_day_names_its_own_closing_and_a_gap_names_none(test_db):
    first = _closing(test_db)
    second = _closing(test_db, "2026-11-25", "2026-12-01")
    assert closing_for_day(test_db, LAST)["id"] == first
    assert closing_for_day(test_db, "2026-11-20") is None
    assert closing_for_day(test_db, "2026-11-25")["id"] == second


def test_a_day_before_the_first_closing_is_locked_but_in_no_period(test_db):
    _closing(test_db)
    assert closing_for_day(test_db, "2026-09-01") is None


def test_the_warning_the_conversion_tool_prints():
    assert closed_period_warning({"period_start": FIRST, "period_end": LAST}) == (
        "این روز در دورهٔ بسته‌شدهٔ ۱۴۰۵/۰۸/۰۱ تا ۱۴۰۵/۰۸/۲۷ است؛ ثبت آن سود آن دوره را تغییر می‌دهد"
    )


# ------------------------------------------------------------------ the API the forms ask


def test_the_endpoint(test_db, monkeypatch):
    closing_id = _closing(test_db)
    monkeypatch.setenv("REBEL_DB", test_db.execute("PRAGMA database_list").fetchone()["file"])
    with TestClient(app) as client:
        inside = client.get("/closings/for-day", params={"date": LAST})
        assert inside.status_code == 200
        assert inside.json() == {"closing": {"id": closing_id, "period_start": FIRST, "period_end": LAST}}
        assert client.get("/closings/for-day", params={"date": "2026-11-19"}).json() == {"closing": None}
        assert client.get("/closings/for-day", params={"date": "not-a-day"}).status_code == 422
        assert client.get("/closings/for-day").status_code == 422


# ------------------------------------------------------------------ a cancel or a refund


def _sale(conn, day, status="PAID"):
    product = stocked_product(conn, f"LP {day} {status}")
    return record_order(conn, "IN_PERSON", [{"product_id": product, "quantity": 1, "unit_price": 3000}],
                        payment_method_id=sale_method(conn), packaging_kit_id=None, status=status, order_date=day)


@pytest.mark.parametrize(
    ("moment", "inside"),
    [("2026-11-18 20:29:00", True), ("2026-11-18 20:31:00", False)],
    ids=["23:59 on the last closed day", "00:01 on the next day"],
)
def test_the_order_day_is_the_local_day(test_db, moment, inside):
    order_id = _sale(test_db, LAST)
    test_db.execute("UPDATE orders SET order_date = ? WHERE id = ?", (moment, order_id))
    test_db.commit()
    _closing(test_db)
    assert (plan_return(test_db, order_id, "CANCELLED")["closing"] is not None) is inside
    assert (plan_return(test_db, order_id, "REFUNDED")["closing"] is not None) is inside


def test_a_cancel_or_refund_of_a_closed_sale_warns_and_is_not_refused(test_db):
    order_id = _sale(test_db, "2026-11-05")
    closing_id = close_period(test_db, LAST)
    plan = plan_return(test_db, order_id, "REFUNDED")
    assert plan["blockers"] == []
    assert plan["closing"]["id"] == closing_id
    process_return(test_db, order_id, "REFUNDED")
    assert list_closings(test_db)[0]["change_since_closing"] != 0


def test_a_draft_is_in_no_figure(test_db):
    order_id = _sale(test_db, "2026-11-05", status="DRAFT")
    _closing(test_db)
    assert plan_return(test_db, order_id, "CANCELLED")["closing"] is None


def test_a_refused_cancel_or_refund_does_not_warn(test_db):
    order_id = _sale(test_db, "2026-11-05")
    process_return(test_db, order_id, "CANCELLED")
    _closing(test_db)
    plan = plan_return(test_db, order_id, "CANCELLED")
    assert plan["blockers"] != [] and plan["closing"] is None


@pytest.mark.parametrize(("paid", "end", "warns"), [(True, "2026-12-08", True), (True, LAST, False), (False, "2026-12-08", False)],
                         ids=["paid, today is closed", "paid, today is open", "unpaid: no loss at all"])
def test_a_waiting_order_is_booked_on_the_cancel_day(test_db, paid, end, warns):
    order_id = _sale(test_db, "2026-11-05")
    test_db.execute(
        "UPDATE orders SET stock_committed = 0, status = ?, paid_date = ? WHERE id = ?",
        ("PAID" if paid else "PENDING", "2026-11-05" if paid else None, order_id),
    )
    test_db.commit()
    _closing(test_db, FIRST, end)
    assert (plan_return(test_db, order_id, "CANCELLED")["closing"] is not None) is warns


# ------------------------------------------------------------------ after saving, the closing list shows the change


@pytest.fixture
def closed(test_db):
    _sale(test_db, "2026-11-05")
    close_period(test_db, LAST)
    assert list_closings(test_db)[0]["change_since_closing"] == 0
    return test_db


def _change(conn):
    return list_closings(conn)[0]["change_since_closing"]


def test_a_new_sale_on_the_last_closed_day(closed):
    _sale(closed, LAST)
    assert _change(closed) > 0


def test_a_new_sale_on_the_day_after_changes_nothing(closed):
    _sale(closed, "2026-11-19")
    assert _change(closed) == 0


def test_a_new_expense(closed):
    add_expense(closed, add_expense_category(closed, "rent"), 700, expense_date=LAST)
    assert _change(closed) == -700


def test_a_new_postage_payment(closed):
    record_postage_batch(closed, 900, 1, paid_date=LAST)
    assert _change(closed) == -900


def test_a_service_waste(closed):
    service = add_material(closed, "design", "SERVICE", 450)
    record_service_waste(closed, service, 2, movement_date=LAST)
    assert _change(closed) == -900
