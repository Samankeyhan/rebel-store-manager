"""Money still to come and the reconciliation (accounting-rules section 9), and the change since a payout (section 11).
The shop is tests/test_cash_profit.py's: Aban and Azar 1405 with every kind of money; figures worked out by hand below.
Month edges are Tehran time: 1 Azar 00:00 local is 2026-11-21 20:30 UTC."""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

import db.cash_profit
import db.distributions
import db.timeutil
from api.main import app
from db.cash_profit import get_cash_profit, get_money_to_come, reconcile
from db.consignments import cancel_handover, consignee_figures, record_consignment_return, record_handover
from db.distributions import list_profit_distributions, record_profit_distribution
from db.errors import ErrorCode, ValidationError
from db.expenses import add_expense, add_expense_category
from db.partners import add_partner
from db.settlements import get_pending
from tests.test_cash_profit import _sell, shop  # noqa: F401  (shop is a fixture)

TODAY = "2026-12-08"


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    for module in (db.cash_profit, db.distributions, db.timeutil):
        monkeypatch.setattr(module, "today_local", lambda conn=None: date.fromisoformat(TODAY))


def _figures(section, *keys):
    return {key: section[key] for key in keys or ("count", "cash", "profit", "unknown_profit_cash")}


def _timeline(report):
    return [(r["jalali_year"], r["jalali_month"], r["cash"], r["profit"], r["overdue_cash"]) for r in report["timeline"]]


def _moment(conn, table, column, row_id, value):
    conn.execute(f"UPDATE {table} SET {column} = ? WHERE id = ?", (value, row_id))
    conn.commit()


def test_today(shop):
    conn, ids = shop
    report = get_money_to_come(conn)
    assert report["as_of"] == TODAY
    gateway = report["gateway"]
    assert _figures(gateway) == {"count": 1, "cash": 2970, "profit": 2570, "unknown_profit_cash": 0}
    assert (gateway["overdue_count"], gateway["overdue_cash"]) == (1, 2970)
    assert [(m["payment_method_id"], len(m["groups"])) for m in gateway["methods"]] == [(ids["gateway"], 1)]
    group = gateway["methods"][0]["groups"][0]
    assert (group["expected_date"], group["jalali_month"], group["overdue"]) == ("2026-11-19", None, True)
    assert _figures(report["unpaid"]) == {"count": 1, "cash": 3000, "profit": 2600, "unknown_profit_cash": 0}
    assert report["unpaid"]["oldest_day"] == "2026-11-12"
    assert [o["order_id"] for o in report["unpaid"]["orders"]] == [ids["unpaid"]]
    consignees = report["consignees"]
    # 6300 sold, 3000 paid; the two payments carried round(3000 × 5100 / 6300) = 2429 of the 5100 profit
    assert _figures(consignees, "sale_count", "owed", "profit", "units_out", "value_out_cost", "value_out_price") == {
        "sale_count": 1, "owed": 3300, "profit": 2671, "units_out": 7, "value_out_cost": 2800, "value_out_price": 14700}
    assert report["advances"] == {"count": 0, "cash": 0, "orders": []}
    assert report["total"] == {"cash": 9270, "profit": 7841, "unknown_profit_cash": 0}
    assert _timeline(report) == [(1405, 9, 2970, 2570, 2970), (None, None, 6300, 5271, 0)]


def test_todays_gateway_total_is_the_pending_settlements(shop):
    conn, _ = shop
    gateway = get_money_to_come(conn)["gateway"]
    pending = sum(m["total_expected"] for m in get_pending(conn))
    # card to card is already in the owner's account; the two card orders are only not recorded in a settlement
    assert gateway["direct_unrecorded"] == {"count": 2, "cash": 6000}
    assert gateway["cash"] + gateway["direct_unrecorded"]["cash"] == pending == 8970


def test_the_consignees_today_match_their_own_figures(shop):
    conn, ids = shop
    figures = consignee_figures(conn)[ids["consignee"]]
    consignees = get_money_to_come(conn)["consignees"]
    assert {k: consignees[k] for k in figures} == figures


def test_the_end_of_aban(shop):
    conn, ids = shop
    report = get_money_to_come(conn, "2026-11-21")
    # settled on 22 and 28 November, so both are still to come as of the 21st
    assert _figures(report["gateway"]) == {"count": 3, "cash": 8640, "profit": 7440, "unknown_profit_cash": 0}
    assert (report["gateway"]["overdue_count"], report["gateway"]["overdue_cash"]) == (1, 2970)
    monthly = next(m for m in report["gateway"]["methods"] if m["payment_method_id"] == ids["monthly"])["groups"]
    assert [(g["expected_date"], g["jalali_year"], g["jalali_month"], g["overdue"]) for g in monthly] == [
        ("2026-11-28", 1405, 8, False)]
    assert _figures(report["unpaid"]) == {"count": 1, "cash": 3000, "profit": 2600, "unknown_profit_cash": 0}
    assert _figures(report["consignees"], "owed", "profit", "units_out") == {"owed": 5300, "profit": 4290, "units_out": 7}
    assert (report["advances"]["count"], report["advances"]["cash"]) == (1, 3000)  # the waiting order, sent on the 25th
    assert report["total"] == {"cash": 16940, "profit": 14330, "unknown_profit_cash": 0}
    assert _timeline(report) == [(1405, 8, 2970, 2570, 2970), (1405, 9, 5670, 4870, 0), (None, None, 8300, 6890, 0)]
    assert reconcile(conn, "2026-11-21") == {
        "as_of": "2026-11-21", "accrual_net_profit": 17310, "distributable_profit": 2980, "profit_to_come": 14330,
        "settlement_differences": 0, "difference": 0, "advances": 3000}


def test_an_earlier_day_leaves_out_what_had_not_happened(shop):
    conn, _ = shop
    report = get_money_to_come(conn, "2026-11-18")
    # not sold yet: the order of the 21st and the consignment sale of the 20th
    assert _figures(report["gateway"], "count", "cash", "profit") == {"count": 2, "cash": 5670, "profit": 4870}
    assert report["gateway"]["overdue_count"] == 0
    assert report["consignees"]["rows"] == []
    assert report["total"] == {"cash": 8670, "profit": 7470, "unknown_profit_cash": 0}


def test_a_settlement_counts_from_its_day(shop):
    conn, ids = shop
    on_27 = get_money_to_come(conn, "2026-11-27")["gateway"]
    on_28 = get_money_to_come(conn, "2026-11-28")["gateway"]
    assert on_27["cash"] - on_28["cash"] == 2700


def test_every_day_reconciles(shop):
    conn, _ = shop
    day = date(2026, 10, 23)
    while day <= date.fromisoformat(TODAY):
        result = reconcile(conn, day.isoformat())
        assert result["difference"] == 0, result
        assert result["advances"] == get_cash_profit(conn, None, day.isoformat())["advances_received"], result
        day += timedelta(days=1)


def test_the_reconciliation_today(shop):
    conn, _ = shop
    assert reconcile(conn) == {
        "as_of": TODAY, "accrual_net_profit": 19010, "distributable_profit": 11179, "profit_to_come": 7841,
        "settlement_differences": 10, "difference": 0, "advances": 0}


def test_a_waiting_order_has_no_profit_yet(shop):
    conn, ids = shop
    scarce = conn.execute("SELECT id FROM products WHERE name = 'کالای ناموجود'").fetchone()[0]
    conn.execute("UPDATE products SET current_stock = 0 WHERE id = ?", (scarce,))
    conn.commit()
    _sell(conn, scarce, ids["gateway"], "2026-11-16", awaiting_materials=True)
    _sell(conn, scarce, ids["card"], "2026-11-16", status="PENDING", awaiting_materials=True)
    report = get_money_to_come(conn)
    assert _figures(report["gateway"]) == {"count": 2, "cash": 5940, "profit": 2570, "unknown_profit_cash": 2970}
    assert sum(g["waiting_count"] for m in report["gateway"]["methods"] for g in m["groups"]) == 1
    assert _figures(report["unpaid"]) == {"count": 2, "cash": 6000, "profit": 2600, "unknown_profit_cash": 3000}
    assert [o["profit"] for o in report["unpaid"]["orders"]] == [2600, None]
    assert report["total"] == {"cash": 15240, "profit": 7841, "unknown_profit_cash": 5970}
    assert reconcile(conn)["difference"] == 0


def test_the_tehran_month_edge(shop):
    conn, ids = shop
    # 20:29 UTC is still 30 Aban (2026-11-21) in Tehran, 20:31 UTC is already 1 Azar.
    _moment(conn, "consignee_payments", "payment_date", ids["first_payment"], "2026-11-21 20:29:00")
    assert get_money_to_come(conn, "2026-11-21")["consignees"]["owed"] == 5300
    _moment(conn, "consignee_payments", "payment_date", ids["first_payment"], "2026-11-21 20:31:00")
    assert get_money_to_come(conn, "2026-11-21")["consignees"]["owed"] == 6300

    # paid on 10 November, booked just after midnight of 1 Azar: an advance on the last day of Aban
    _moment(conn, "orders", "order_date", ids["card_order"], "2026-11-21 20:31:00")
    assert get_money_to_come(conn, "2026-11-21")["advances"]["cash"] == 6000
    assert get_money_to_come(conn, "2026-11-22")["advances"]["cash"] == 3000
    _moment(conn, "orders", "order_date", ids["card_order"], "2026-11-21 20:29:00")
    assert get_money_to_come(conn, "2026-11-21")["advances"]["cash"] == 3000
    for day in ("2026-11-21", "2026-11-22"):
        assert reconcile(conn, day)["difference"] == 0


def test_goods_out_follow_the_hand_over_return_and_cancel_days(shop):
    conn, ids = shop
    units = lambda day: get_money_to_come(conn, day)["consignees"]["units_out"]
    assert (units("2026-11-18"), units("2026-11-19"), units("2026-11-20")) == (0, 10, 7)
    record_consignment_return(conn, ids["consignee"], [{"consignment_line_id": ids["line"], "quantity": 2}],
                              return_date="2026-11-30")
    assert (units("2026-11-29"), units("2026-11-30")) == (7, 5)

    shelf = conn.execute("SELECT id FROM products WHERE name = 'کالای امانی'").fetchone()[0]
    mistake = record_handover(conn, ids["consignee"], [{"product_id": shelf, "quantity": 4}], handover_date="2026-12-01")
    cancel_handover(conn, mistake, "entered by mistake")
    _moment(conn, "consignments", "cancelled_at", mistake, "2026-12-02 20:31:00")  # 3 December in Tehran
    assert (units("2026-12-02"), units("2026-12-03")) == (9, 5)
    assert units(TODAY) == consignee_figures(conn)[ids["consignee"]]["units_out"] == 5


def test_a_day_after_today_is_refused(shop):
    conn, _ = shop
    for read in (get_money_to_come, reconcile):
        with pytest.raises(ValidationError) as refused:
            read(conn, "2026-12-09")
        assert (refused.value.code, refused.value.field) == (ErrorCode.DATE_IN_FUTURE, "as_of")


def test_an_empty_shop(test_db):
    report = get_money_to_come(test_db)
    assert report["total"] == {"cash": 0, "profit": 0, "unknown_profit_cash": 0}
    assert report["timeline"] == [] and report["gateway"]["methods"] == [] and report["consignees"]["rows"] == []
    assert reconcile(test_db)["difference"] == 0


def test_the_change_since_a_payout(shop):
    conn, _ = shop
    add_partner(conn, "شریک نمونه", 100)
    record_profit_distribution(conn, "2026-10-23", "2026-11-21", 1000)
    first = list_profit_distributions(conn)[0]
    assert (first["total_profit_available"], first["period_net_profit_now"], first["change_since_distribution"]) == (
        17310, 17310, 0)
    # an expense recorded afterwards on a day of the paid-out period (not refused, section 11)
    add_expense(conn, add_expense_category(conn, "دیرثبت نمونه"), 250, expense_date="2026-11-15")
    after = list_profit_distributions(conn)[0]
    assert (after["total_profit_available"], after["period_net_profit_now"], after["change_since_distribution"]) == (
        17310, 17060, -250)


def test_the_api(shop):
    conn, _ = shop
    path = conn.execute("PRAGMA database_list").fetchone()["file"]
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("REBEL_DB", path)
        with TestClient(app) as client:
            for url, read in (("/reports/money-to-come", get_money_to_come), ("/reports/reconciliation", reconcile)):
                for params in ({}, {"as_of": "2026-11-21"}):
                    response = client.get(url, params=params)
                    assert response.status_code == 200, response.text
                    assert response.json() == read(conn, params.get("as_of"))
                assert client.get(url, params={"as_of": "not-a-day"}).status_code == 422
                future = client.get(url, params={"as_of": "2026-12-09"})
                assert (future.status_code, future.json()["error"]["code"]) == (422, "DATE_IN_FUTURE")
