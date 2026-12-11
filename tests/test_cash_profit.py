"""Distributable profit on a cash basis (accounting-rules section 9): when money counts, what profit it carries, the bridge
back to the accrual P&L, the month table with payouts, and check o. Month edges are Tehran time: 1 Azar 1405 00:00 local is
2026-11-21 20:30 UTC. Amounts are small fictional Rial figures, worked out by hand below."""

from datetime import date

import pytest
from fastapi.testclient import TestClient

import db.cash_profit
import db.distributions
from api.main import app
from db.adjustments import record_stock_adjustment
from db.awaiting import fulfil_orders
from db.cash_profit import consignee_shares, get_cash_profit, order_receipts
from db.consignee_payments import record_consignee_payment
from db.consignees import add_consignee
from db.consignments import get_handover, record_consignment_sale, record_handover
from db.distributions import (
    get_distributable_by_month,
    get_undistributed_profit,
    paid_out_through,
)
from db.expenses import add_expense, add_expense_category
from db.orders import record_order
from db.partner_money import record_partner_movement
from db.partners import add_partner
from db.payment_methods import add_payment_method
from db.postage import record_postage_batch
from db.products import add_product
from db.reports import get_profit_and_loss
from db.returns import process_return
from db.settlements import record_settlement
from tests.helpers import cat, make_legacy_no_method, sale_method
from tests.test_integrity_check import run as run_integrity

ABAN = ("2026-10-23", "2026-11-21")
AZAR = ("2026-11-22", "2026-12-21")


def _today(monkeypatch, day: str):
    monkeypatch.setattr(db.distributions, "today_local", lambda conn=None: date.fromisoformat(day))


def _product(conn, name, stock=100, cost=400):
    product = add_product(conn, name, cat(conn), 3000, 2000)
    conn.execute("UPDATE products SET current_stock = ?, unit_cost = ? WHERE id = ?", (stock, cost, product))
    conn.commit()
    return product


def _sell(conn, product, method, when, status="PAID", **kwargs):
    return record_order(conn, "IN_PERSON", [{"product_id": product, "quantity": 1, "unit_price": 3000}],
                        packaging_kit_id=None, payment_method_id=method, status=status, order_date=when, **kwargs)


@pytest.fixture
def shop(test_db):
    """Aban and Azar with every kind of money:
    card (paid at once), a gateway paid next day (1%), a monthly gateway (10%), an unpaid order, a waiting order paid in Aban
    and sent in Azar, an order refunded after its settlement, a consignment sale paid in two parts across the month edge,
    waste, an expense and a postage payment."""
    conn = test_db
    ids = {"card": sale_method(conn),
           "gateway": add_payment_method(conn, "درگاه نمونه", "DAYS_AFTER", settlement_days=1, fee_bps=100),
           "monthly": add_payment_method(conn, "ماهانه نمونه", "DAY_OF_NEXT_MONTH", settlement_days=7, fee_bps=1000)}
    product = _product(conn, "کالای نمونه")
    scarce = _product(conn, "کالای ناموجود", stock=0, cost=700)
    shelf = _product(conn, "کالای امانی")

    ids["card_order"] = _sell(conn, product, ids["card"], "2026-11-10", postage_cost=200)
    ids["next_day"] = _sell(conn, product, ids["gateway"], "2026-11-21")
    ids["unsettled"] = _sell(conn, product, ids["gateway"], "2026-11-18")
    ids["unpaid"] = _sell(conn, product, ids["card"], "2026-11-12", status="PENDING")
    ids["waiting"] = _sell(conn, scarce, ids["card"], "2026-11-15", awaiting_materials=True)
    ids["month_end"] = _sell(conn, product, ids["monthly"], "2026-11-01")
    ids["refunded"] = _sell(conn, product, ids["gateway"], "2026-11-05")

    record_settlement(conn, ids["gateway"], "2026-11-06", 2970, order_ids=[ids["refunded"]])
    process_return(conn, ids["refunded"], "REFUNDED", "damaged")
    record_settlement(conn, ids["gateway"], "2026-11-22", 2980, order_ids=[ids["next_day"]])
    record_settlement(conn, ids["monthly"], "2026-11-28", 2700, jalali_year=1405, jalali_month=8)

    conn.execute("UPDATE products SET current_stock = 10 WHERE id = ?", (scarce,))
    conn.commit()
    fulfil_orders(conn, [ids["waiting"]], fulfil_date="2026-11-25")

    consignee = add_consignee(conn, "امانت‌دار نمونه", default_discount_bps=3000)
    handover = record_handover(conn, consignee, [{"product_id": shelf, "quantity": 10}], handover_date="2026-11-19")
    line = get_handover(conn, handover)["lines"][0]["id"]
    ids["sale"] = record_consignment_sale(conn, consignee, [{"consignment_line_id": line, "quantity": 3}], sale_date="2026-11-20")
    ids["consignee"], ids["line"] = consignee, line
    ids["first_payment"] = record_consignee_payment(conn, consignee, "2026-11-21", 1000, "CASH")
    record_consignee_payment(conn, consignee, "2026-11-23", 2000, "CASH")

    record_stock_adjustment(conn, "PRODUCT", product, -1, "WASTE", movement_date="2026-11-11")
    add_expense(conn, add_expense_category(conn, "اجاره نمونه"), 100, expense_date="2026-11-26")
    record_postage_batch(conn, 500, 1, paid_date="2026-11-27")
    ids["product"] = product
    return conn, ids


def _pick(report, *keys):
    return {key: report[key] for key in keys}


MONEY = ("money_gateway", "settlement_difference", "money_direct", "money_consignees", "money_received")
COSTS = ("advances_received", "advances_released", "cogs", "packaging_cost", "postage_estimated", "profit_from_receipts")
DEDUCTIONS = ("postage_variance", "refund_losses", "waste_cost", "operating_expenses", "distributable_profit")


def test_receipt_and_recognition_days(shop):
    conn, ids = shop
    rows = {r["order_id"]: r for r in order_receipts(conn)}
    day = date.fromisoformat
    assert rows[ids["card_order"]]["kind"] == "direct"
    assert (rows[ids["card_order"]]["receipt_day"], rows[ids["card_order"]]["profit"]) == (day("2026-11-10"), 2400)
    assert (rows[ids["next_day"]]["kind"], rows[ids["next_day"]]["receipt_day"], rows[ids["next_day"]]["amount"]) == (
        "gateway", day("2026-11-22"), 2970)
    assert rows[ids["unsettled"]]["receipt_day"] is None
    assert rows[ids["unpaid"]]["receipt_day"] is None
    waiting = rows[ids["waiting"]]
    assert (waiting["receipt_day"], waiting["booking_day"], waiting["recognition_day"]) == (
        day("2026-11-15"), day("2026-11-25"), day("2026-11-25"))
    assert ids["refunded"] not in rows and ids["sale"] not in rows


def test_aban_statement_and_bridge(shop):
    conn, _ = shop
    report = get_cash_profit(conn, *ABAN)
    assert _pick(report, *MONEY) == {"money_gateway": 0, "settlement_difference": 0, "money_direct": 6000,
                                     "money_consignees": 1000, "money_received": 7000}
    # the waiting order's 3000 is in but not yet profit; the first consignee payment carries 810 of 1000
    assert _pick(report, *COSTS) == {"advances_received": 3000, "advances_released": 0, "cogs": 590, "packaging_cost": 0,
                                     "postage_estimated": 200, "profit_from_receipts": 3210}
    assert _pick(report, *DEDUCTIONS) == {"postage_variance": -200, "refund_losses": 30, "waste_cost": 400,
                                          "operating_expenses": 0, "distributable_profit": 2980}
    assert report["returned_after_settlement"] == 1
    assert report["bridge"] == {
        "accrual_net_profit": 17310, "booked_not_received": 14330, "booked_not_received_count": 5,
        "received_booked_earlier": 0, "received_booked_earlier_count": 0, "settlement_difference": 0,
        "distributable_profit": 2980, "bridge_difference": 0}


def test_azar_statement_and_bridge(shop):
    conn, _ = shop
    report = get_cash_profit(conn, *AZAR)
    assert _pick(report, *MONEY) == {"money_gateway": 5670, "settlement_difference": 10, "money_direct": 0,
                                     "money_consignees": 2000, "money_received": 7680}
    assert _pick(report, *COSTS) == {"advances_received": 0, "advances_released": 3000, "cogs": 1881, "packaging_cost": 0,
                                     "postage_estimated": 0, "profit_from_receipts": 8799}
    assert _pick(report, *DEDUCTIONS) == {"postage_variance": 500, "refund_losses": 0, "waste_cost": 0,
                                          "operating_expenses": 100, "distributable_profit": 8199}
    bridge = report["bridge"]
    assert (bridge["accrual_net_profit"], bridge["booked_not_received"], bridge["received_booked_earlier"],
            bridge["received_booked_earlier_count"], bridge["bridge_difference"]) == (1700, 0, 6489, 3, 0)


def test_all_time_is_the_sum_of_the_months(shop):
    conn, _ = shop
    report = get_cash_profit(conn)
    assert report["distributable_profit"] == 2980 + 8199
    assert report["advances_received"] == report["advances_released"] == 0
    assert report["bridge"]["accrual_net_profit"] == get_profit_and_loss(conn)["net_profit"]
    assert report["bridge"]["bridge_difference"] == 0


def test_the_tehran_month_edge(shop):
    conn, ids = shop
    # 20:29 UTC is still 30 Aban in Tehran, 20:31 UTC is 1 Azar.
    conn.execute("UPDATE consignee_payments SET payment_date = '2026-11-21 20:29:00' WHERE id = ?", (ids["first_payment"],))
    conn.commit()
    assert get_cash_profit(conn, *ABAN)["money_consignees"] == 1000
    conn.execute("UPDATE consignee_payments SET payment_date = '2026-11-21 20:31:00' WHERE id = ?", (ids["first_payment"],))
    conn.commit()
    assert get_cash_profit(conn, *ABAN)["money_consignees"] == 0
    assert get_cash_profit(conn, *AZAR)["money_consignees"] == 3000


def test_money_paid_before_the_booking_day_is_an_advance(shop):
    conn, ids = shop
    conn.execute("UPDATE orders SET order_date = '2026-11-21 20:31:00' WHERE id = ?", (ids["card_order"],))
    conn.commit()
    aban, azar = get_cash_profit(conn, *ABAN), get_cash_profit(conn, *AZAR)
    assert aban["money_direct"] == 6000 and aban["advances_received"] == 6000
    assert azar["advances_released"] == 6000
    assert aban["bridge"]["bridge_difference"] == azar["bridge"]["bridge_difference"] == 0


def test_a_fully_paid_consignment_sale_carries_its_profit_exactly(shop):
    conn, ids = shop
    for amount in (1001, 1000, 1299):  # the remaining 3300 of 6300, in awkward parts
        record_consignee_payment(conn, ids["consignee"], "2026-11-24", amount, "CASH")
    shares = [s for s in consignee_shares(conn) if s["order_id"] == ids["sale"]]
    assert sum(s["amount"] for s in shares) == 6300
    assert sum(s["profit"] for s in shares) == 6300 - 1200
    assert all(s["cogs"] == s["amount"] - s["profit"] for s in shares)
    assert get_cash_profit(conn)["bridge"]["bridge_difference"] == 0


def test_a_legacy_order_with_no_method_counts_on_its_paid_date(shop):
    conn, ids = shop
    make_legacy_no_method(conn, ids["unsettled"])
    conn.commit()
    row = next(r for r in order_receipts(conn) if r["order_id"] == ids["unsettled"])
    assert (row["kind"], row["receipt_day"]) == ("direct", date(2026, 11, 18))


def test_a_voided_order_leaves_every_figure(shop):
    from db.order_voids import void_order

    conn, ids = shop
    void_order(conn, ids["card_order"], "entered by mistake")
    report = get_cash_profit(conn, *ABAN)
    assert report["money_direct"] == 3000
    assert report["bridge"]["bridge_difference"] == 0


def test_paid_out_through_counts_net_withdrawals_by_their_day(shop):
    conn, _ = shop
    partner = add_partner(conn, "شریک نمونه", 100)
    record_partner_movement(conn, partner, "WITHDRAWAL", 1500, ABAN[1])
    record_partner_movement(conn, partner, "DEPOSIT", 500, ABAN[1])
    assert paid_out_through(conn, "2026-11-20") == 0
    assert paid_out_through(conn, "2026-11-21") == 1000
    assert paid_out_through(conn, date(2027, 1, 1)) == 1000
    assert get_undistributed_profit(conn, ABAN[1]) == 17310 - 1000


def test_the_month_table(shop, monkeypatch):
    conn, _ = shop
    _today(monkeypatch, "2026-12-08")
    partner = add_partner(conn, "شریک نمونه", 100)
    record_partner_movement(conn, partner, "WITHDRAWAL", 1000, ABAN[1])
    report = get_distributable_by_month(conn)
    assert report["today"] == "2026-12-08"
    assert report["months"] == [
        {"jalali_year": 1405, "jalali_month": 8, "start_date": ABAN[0], "end_date": ABAN[1], "distributable_profit": 2980,
         "cumulative": 2980, "paid_out": 1000, "available": 1980, "accrual_undistributed": 16310},
        {"jalali_year": 1405, "jalali_month": 9, "start_date": AZAR[0], "end_date": AZAR[1], "distributable_profit": 8199,
         "cumulative": 11179, "paid_out": 0, "available": 10179, "accrual_undistributed": 18010},
    ]
    assert report["total"] == {"distributable_profit": 11179, "paid_out": 1000, "available": 10179, "accrual_undistributed": 18010}


def test_an_empty_shop(test_db):
    report = get_cash_profit(test_db)
    assert report["distributable_profit"] == 0 and report["bridge"]["bridge_difference"] == 0
    months = get_distributable_by_month(test_db)
    assert months["months"] == [] and months["total"]["available"] == 0


def test_check_o_passes_and_catches_a_missing_order(shop, monkeypatch):
    conn, _ = shop
    assert run_integrity(conn)["o"].status == "PASS"
    complete = db.cash_profit.order_receipts
    monkeypatch.setattr(db.cash_profit, "order_receipts", lambda c: complete(c)[1:])
    result = run_integrity(conn)["o"]
    assert result.status == "FAIL"
    assert {row.field for row in result.fails} == {"bridge_difference", "difference"}


def test_the_api(shop, test_db, monkeypatch, tmp_path):
    conn, _ = shop
    _today(monkeypatch, "2026-12-08")
    path = conn.execute("PRAGMA database_list").fetchone()["file"]
    monkeypatch.setenv("REBEL_DB", path)
    with TestClient(app) as client:
        report = client.get("/reports/cash-profit", params={"start_date": ABAN[0], "end_date": ABAN[1]})
        assert report.status_code == 200, report.text
        assert report.json() == get_cash_profit(conn, *ABAN)
        months = client.get("/reports/cash-profit/months")
        assert months.status_code == 200, months.text
        assert months.json() == get_distributable_by_month(conn)
        assert client.get("/reports/cash-profit", params={"start_date": "not-a-day"}).status_code == 422
