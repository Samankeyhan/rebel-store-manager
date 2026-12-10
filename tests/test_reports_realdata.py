"""The report reconciliations on a copy of real data. Skipped unless REBEL_REAL_COPY names a database file (a scratch
copy at the current schema, never data/shop.db); it is copied again and opened read-only, so nothing is written."""

import os
import shutil
import sqlite3
from datetime import timedelta
from pathlib import Path

import pytest

from db.cash_profit import get_money_to_come, load_ledger, reconciliation, statement
from db.consignments import consignee_figures
from db.distributions import get_distributable_by_month, list_profit_distributions, paid_out_through
from db.jalali import month_range, next_month, to_jalali
from db.reports import (
    get_category_performance,
    get_expense_breakdown,
    get_profit_and_loss,
    get_profit_and_loss_comparison,
)
from db.settlements import get_pending
from db.timeutil import local_day, today_local

SOURCE = os.environ.get("REBEL_REAL_COPY")
pytestmark = pytest.mark.skipif(not SOURCE, reason="REBEL_REAL_COPY is not set")


@pytest.fixture(scope="module")
def conn(tmp_path_factory):
    copy = tmp_path_factory.mktemp("real") / "copy.db"
    shutil.copyfile(SOURCE, copy)
    connection = sqlite3.connect(f"{Path(copy).as_uri()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    yield connection
    connection.close()


def _ranges(conn):
    """All time, and every Jalali month from the first order to today."""
    first = conn.execute("SELECT MIN(order_date) FROM orders").fetchone()[0]
    ranges = [(None, None)]
    if first is None:
        return ranges
    jy, jm, _ = to_jalali(local_day(first, conn))
    today = today_local(conn)
    while True:
        start, end = month_range(jy, jm)
        if start > today:
            return ranges
        ranges.append((start.isoformat(), end.isoformat()))
        jy, jm = next_month(jy, jm)


def test_months_add_up_to_all_time(conn):
    months = [get_profit_and_loss(conn, *r) for r in _ranges(conn)[1:]]
    total = get_profit_and_loss(conn)
    for key in ("total_revenue", "gross_profit", "operating_expenses", "order_count", "consignment_revenue"):
        assert sum(m[key] for m in months) == total[key], key


def test_category_totals_and_the_pnl_parts(conn):
    for bounds in _ranges(conn):
        pnl = get_profit_and_loss(conn, *bounds)
        report = get_category_performance(conn, *bounds)
        assert (report["total"]["total_revenue"], report["total"]["total_cost"], report["total"]["consignment_revenue"]) == (
            pnl["items_revenue"], pnl["cogs"], pnl["consignment_revenue"]), bounds
        assert sum(n["total_revenue"] for n in report["categories"]) == pnl["items_revenue"], bounds
        assert pnl["product_sales_revenue"] + pnl["consignment_revenue"] == pnl["items_revenue"], bounds
        assert sum(r["total_amount"] for r in get_expense_breakdown(conn, *bounds)) == pnl["operating_expenses"], bounds


def test_every_months_comparison(conn):
    for bounds in _ranges(conn)[1:]:
        result = get_profit_and_loss_comparison(conn, *bounds)
        assert result["current"] == get_profit_and_loss(conn, *bounds)
        assert result["change"] == {k: result["current"][k] - result["previous"][k] for k in result["current"]}
        for column in ("current", "previous"):
            assert sum(r[column] for r in result["expense_categories"]) == result[column]["operating_expenses"], bounds


def test_cash_profit_ladder_bridge_and_months(conn):
    ledger = load_ledger(conn)
    total = statement(conn, ledger)
    table = get_distributable_by_month(conn)
    months = [(m["start_date"], m["end_date"]) for m in table["months"]]
    payments = [(local_day(r["payment_date"], conn).isoformat(), r["amount"])
                for r in conn.execute("SELECT payment_date, amount FROM consignee_payments")]
    for bounds in [(None, None), *months]:
        cash = statement(conn, ledger, *bounds)
        assert cash["bridge"]["bridge_difference"] == 0, bounds
        assert cash["bridge"]["accrual_net_profit"] == get_profit_and_loss(conn, *bounds)["net_profit"], bounds
        assert cash["money_received"] == (cash["money_gateway"] + cash["settlement_difference"] + cash["money_direct"]
                                          + cash["money_consignees"]), bounds
        assert cash["profit_from_receipts"] == (cash["money_received"] - cash["advances_received"] + cash["advances_released"]
                                                - cash["cogs"] - cash["packaging_cost"] - cash["postage_estimated"]), bounds
        assert cash["distributable_profit"] == (cash["profit_from_receipts"] - cash["postage_variance"] - cash["refund_losses"]
                                                - cash["waste_cost"] - cash["operating_expenses"]), bounds
        start, end = bounds
        assert cash["money_consignees"] == sum(a for day, a in payments if (start is None or start <= day <= end)), bounds

    assert sum(m["distributable_profit"] for m in table["months"]) == total["distributable_profit"]
    assert table["total"]["distributable_profit"] == total["distributable_profit"]
    running = 0
    for month in table["months"]:
        running += month["distributable_profit"]
        assert month["cumulative"] == running
        assert month["paid_out"] <= paid_out_through(conn, month["end_date"])
        assert month["available"] == month["cumulative"] - paid_out_through(conn, month["end_date"])


def test_every_settlement_is_the_sum_of_its_orders_receipts(conn):
    """Each order's share of a settlement is exactly total − fee; only money returned later is missing from the receipts."""
    amounts: dict[int, int] = {}
    for row in load_ledger(conn)["orders"]:
        if row["settlement_id"] is not None:
            amounts[row["settlement_id"]] = amounts.get(row["settlement_id"], 0) + row["amount"]
    returned = dict(conn.execute(
        """
        SELECT o.settlement_id,
               SUM(o.shipping_charge - o.transaction_fee
                   + COALESCE((SELECT SUM(i.list_price - i.discount_amount) FROM order_items AS i WHERE i.order_id = o.id), 0))
        FROM orders AS o WHERE o.settlement_id IS NOT NULL AND o.status IN ('REFUNDED', 'CANCELLED')
        GROUP BY o.settlement_id
        """
    ).fetchall())
    for row in conn.execute("SELECT id, expected_amount FROM settlements"):
        assert amounts.get(row["id"], 0) + returned.get(row["id"], 0) == row["expected_amount"], row["id"]


def test_money_to_come_reconciles_on_every_day(conn):
    ledger = load_ledger(conn)
    day = local_day(conn.execute("SELECT MIN(order_date) FROM orders").fetchone()[0], conn)
    while day <= today_local(conn):
        result = reconciliation(conn, ledger, day)
        assert result["difference"] == 0, result
        assert result["advances"] == statement(conn, ledger, None, day.isoformat())["advances_received"], result
        day += timedelta(days=1)


def test_money_to_come_today_matches_the_settlements_and_consignment_screens(conn):
    report = get_money_to_come(conn)
    gateway = report["gateway"]
    assert gateway["cash"] + gateway["direct_unrecorded"]["cash"] == sum(m["total_expected"] for m in get_pending(conn))
    figures = consignee_figures(conn).values()
    for key in ("owed", "units_out", "value_out_cost", "value_out_price"):
        assert report["consignees"][key] == sum(f[key] for f in figures), key
    for key in ("cash", "profit"):
        assert sum(m[key] for m in report["timeline"]) == report["total"][key], key


def test_the_change_since_each_payout(conn):
    for payout in list_profit_distributions(conn):
        now = get_profit_and_loss(conn, payout["period_start"], payout["period_end"])["net_profit"]
        assert (payout["period_net_profit_now"], payout["change_since_distribution"]) == (
            now, now - payout["total_profit_available"])
