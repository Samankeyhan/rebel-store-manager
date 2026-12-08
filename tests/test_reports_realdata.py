"""The report reconciliations on a copy of real data. Skipped unless REBEL_REAL_COPY names a database file (a scratch
copy at the current schema, never data/shop.db); it is copied again and opened read-only, so nothing is written."""

import os
import shutil
import sqlite3
from datetime import timedelta
from pathlib import Path

import pytest

from db.jalali import month_range, next_month, to_jalali
from db.reports import (
    get_category_performance,
    get_expense_breakdown,
    get_profit_and_loss,
    get_profit_and_loss_comparison,
)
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
