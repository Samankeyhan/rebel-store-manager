"""The key property of orders waiting for materials (accounting-rules section 25): recording one changes no report figure
(P&L, products, channels, shipping, payment methods, revenue summary, integrity totals) compared with the same shop
without it; once fulfilled the P&L of the fulfil day rises by exactly the order's profit."""

import os
import tempfile

import pytest

from db.adjustments import record_stock_adjustment
from db.awaiting import fulfil_orders
from db.connection import get_connection, init_db
from db.expenses import add_expense, add_expense_category
from db.orders import get_order, get_revenue_summary, record_order
from db.postage import record_postage_batch
from db.reports import (
    get_channel_breakdown,
    get_payment_method_report,
    get_product_performance,
    get_profit_and_loss,
    get_shipping_by_channel,
    get_shipping_summary,
)
from db.returns import process_return
from db.timeutil import today_local
from tests.awaiting_helpers import album_line, build_shop, shirt_line
from tests.test_integrity_check import run as run_integrity


@pytest.fixture
def twin_shops():
    """Two identical shops (same rows, same ids); the second one also gets a waiting order."""
    paths, conns = [], []
    for _ in range(2):
        handle = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        handle.close()
        init_db(handle.name)
        paths.append(handle.name)
        conns.append(get_connection(handle.name))
    shops = [build_shop(conn, case_stock=30, disc_stock=60, box_stock=30, shirt_stock=20) for conn in conns]
    try:
        yield list(zip(conns, shops))
    finally:
        for conn in conns:
            conn.close()
        for path in paths:
            os.unlink(path)


def _busy_shop(conn, shop):
    """A month of ordinary business: sales on two channels and methods, a refund, a cancel, waste, postage, an expense."""
    first = record_order(conn, "WEBSITE", [album_line(shop, 2), shirt_line(shop, 1)], packaging_kit_id=shop["kit"],
                         payment_method_id=shop["zarinpal"], status="PAID", order_date="2026-11-10")
    record_order(conn, "IN_PERSON", [shirt_line(shop, 2)], packaging_kit_id=None, payment_method_id=shop["cash"],
                 status="COMPLETED", order_date="2026-11-11")
    refunded = record_order(conn, "WEBSITE", [shirt_line(shop, 1)], packaging_kit_id=shop["kit"],
                            payment_method_id=shop["zarinpal"], status="COMPLETED", order_date="2026-11-12")
    process_return(conn, refunded, "REFUNDED", "damaged")
    cancelled = record_order(conn, "WEBSITE", [shirt_line(shop, 1)], packaging_kit_id=None,
                             payment_method_id=shop["zarinpal"], status="PAID", order_date="2026-11-13")
    process_return(conn, cancelled, "CANCELLED", "changed mind")
    record_order(conn, "INSTAGRAM", [album_line(shop, 1)], packaging_kit_id=shop["kit"], payment_method_id=shop["cash"],
                 status="PENDING", order_date="2026-11-14")
    record_stock_adjustment(conn, "MATERIAL", shop["box"], -1, "WASTE")
    record_postage_batch(conn, 6_000_000, 10, paid_date="2026-11-15")
    add_expense(conn, add_expense_category(conn, "Rent"), 5_000_000, "2026-11-16")
    conn.commit()
    return first


def _reports(conn):
    today = today_local(conn).isoformat()
    ranges = [(None, None), ("2026-11-01", "2026-11-30"), (today, today)]
    figures = {}
    for start, end in ranges:
        figures[("pnl", start, end)] = get_profit_and_loss(conn, start, end)
        figures[("products", start, end)] = get_product_performance(conn, start, end)
        figures[("channels", start, end)] = get_channel_breakdown(conn, start, end)
        figures[("shipping", start, end)] = get_shipping_summary(conn, start, end)
        figures[("shipping_by_channel", start, end)] = get_shipping_by_channel(conn, start, end)
        figures[("revenue_summary", start, end)] = get_revenue_summary(conn, start, end)
        figures[("payment_methods", start, end)] = [
            {k: v for k, v in row.items() if k != "pending_expected"} for row in get_payment_method_report(conn, start, end)
        ]
    return figures


def _record_waiting(conn, shop):
    # 40 albums need 40 cases against 30 in stock; the waiting order is paid online and shipped later
    return record_order(conn, "WEBSITE", [album_line(shop, 40)], packaging_kit_id=shop["kit"],
                        payment_method_id=shop["zarinpal"], status="PAID", order_date="2026-11-18",
                        awaiting_materials=True)


def test_a_waiting_order_changes_no_report_figure(twin_shops):
    (plain_conn, plain_shop), (wait_conn, wait_shop) = twin_shops
    _busy_shop(plain_conn, plain_shop)
    _busy_shop(wait_conn, wait_shop)
    waiting = _record_waiting(wait_conn, wait_shop)
    assert get_order(wait_conn, waiting)["order"]["awaiting_materials"] == 1

    assert _reports(wait_conn) == _reports(plain_conn)
    # every report is not just equal but non-trivial
    assert get_profit_and_loss(plain_conn)["order_count"] == 3 and get_profit_and_loss(plain_conn)["refund_losses"] > 0


def test_the_one_figure_a_waiting_order_changes_is_the_money_waiting_for_settlement(twin_shops):
    (plain_conn, _), (wait_conn, wait_shop) = twin_shops
    _busy_shop(plain_conn, twin_shops[0][1])
    _busy_shop(wait_conn, wait_shop)
    waiting = _record_waiting(wait_conn, wait_shop)
    detail = get_order(wait_conn, waiting)
    expected = detail["customer_total"] - detail["order"]["transaction_fee"]

    def pending(conn):
        return {r["name"]: r["pending_expected"] for r in get_payment_method_report(conn)}

    assert pending(wait_conn)["Zarinpal"] - pending(plain_conn)["Zarinpal"] == expected


def test_the_integrity_check_passes_with_a_waiting_order_and_after_it_is_fulfilled(twin_shops):
    (_, _), (conn, shop) = twin_shops
    _busy_shop(conn, shop)
    waiting = _record_waiting(conn, shop)
    results = run_integrity(conn)
    assert {k: r.status for k, r in results.items() if k != "d3"} == {
        k: "PASS" for k in ("a", "b", "c", "d1", "d2", "d4", "e", "f", "g", "h", "i", "j", "k", "l", "m", "n")}
    assert results["n"].summary.startswith("1 orders waiting for materials")
    record_stock_adjustment(conn, "MATERIAL", shop["case"], 100, "ADJUSTMENT")
    conn.commit()
    fulfil_orders(conn, [waiting])
    results = run_integrity(conn)
    assert {k: r.status for k, r in results.items() if k != "d3"} == {
        k: "PASS" for k in ("a", "b", "c", "d1", "d2", "d4", "e", "f", "g", "h", "i", "j", "k", "l", "m", "n")}
    assert results["n"].summary.startswith("0 orders waiting for materials")


def test_after_fulfilment_the_fulfil_day_pnl_rises_by_exactly_the_orders_profit(twin_shops):
    _, (conn, shop) = twin_shops
    _busy_shop(conn, shop)
    waiting = _record_waiting(conn, shop)
    conn.execute("UPDATE materials SET current_stock = 100, unit_cost = 900 WHERE id = ?", (shop["case"],))
    conn.commit()
    today = today_local(conn).isoformat()
    before_day, before_all = get_profit_and_loss(conn, today, today), get_profit_and_loss(conn)
    assert before_day["order_count"] == 0 and before_day["total_revenue"] == 0

    fulfil_orders(conn, [waiting])

    detail = get_order(conn, waiting)
    order = detail["order"]
    after_day, after_all = get_profit_and_loss(conn, today, today), get_profit_and_loss(conn)
    assert after_day["order_count"] == 1 and after_all["order_count"] == before_all["order_count"] + 1
    assert after_day["total_revenue"] == detail["customer_total"] == 40 * 9_500_000 + 1_800_000
    assert after_day["cogs"] == 40 * (900 + 750 + 400)  # today's material costs
    assert after_day["transaction_fees"] == order["transaction_fee"]
    assert after_day["packaging_cost"] == order["packaging_cost"] == 100
    assert after_day["postage_estimated"] == order["postage_cost"] == 600_000  # the estimate of today: 6,000,000 / 10
    assert after_day["gross_profit"] - before_day["gross_profit"] == detail["profit"]
    assert after_all["gross_profit"] - before_all["gross_profit"] == detail["profit"]
    # postage_variance = paid - committed: the order's postage is committed now, so the net rises by profit + postage
    assert after_all["net_profit"] - before_all["net_profit"] == detail["profit"] + order["postage_cost"]
    # the sale day (18 Aban) is unchanged by the booking
    assert get_profit_and_loss(conn, "2026-11-18", "2026-11-18")["order_count"] == 0
    assert after_all["total_revenue"] - before_all["total_revenue"] == detail["customer_total"]
