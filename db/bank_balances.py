"""The money in the bank at the end of a Jalali month (docs/accounting-rules.md section 26), typed in by the owner.
One figure per month: every account and the cash box together, 0 or more, integer Rial. Only a month that has ended can be
entered (409 BANK_MONTH_NOT_ENDED); its day is the month's last local day. Saving a month again changes the amount and
the note only: the value of the stock (`db/stock_value.py`) is taken once, when the month is first saved, and kept, so an
old month does not shift when costs change later. Nothing here touches profit, a partner's balance or a closing."""

import sqlite3
from datetime import date

from db import jalali
from db.audit import audited
from db.connection import transaction
from db.costing import check_money
from db.errors import ConflictError, ErrorCode, ValidationError
from db.stock_value import stock_value_as_of
from db.timeutil import local_day, now_utc, today_local

MIN_YEAR, MAX_YEAR = 1300, 1700


def _entry(row: sqlite3.Row) -> dict:
    entry = dict(row)
    entry["stock_value_at_cost"] = entry["materials_value_at_cost"] + entry["products_value_at_cost"]
    return entry


def _check_month(conn: sqlite3.Connection, jalali_year: int, jalali_month: int) -> date:
    """The month's last local day; the month must have ended."""
    if not isinstance(jalali_year, int) or not MIN_YEAR <= jalali_year <= MAX_YEAR:
        raise ValidationError(f"jalali_year must be {MIN_YEAR}..{MAX_YEAR}, got {jalali_year!r}", field="jalali_year")
    if not isinstance(jalali_month, int) or not 1 <= jalali_month <= 12:
        raise ValidationError(f"jalali_month must be 1..12, got {jalali_month!r}", field="jalali_month")
    last_day = jalali.month_range(jalali_year, jalali_month)[1]
    if not last_day < today_local(conn):
        raise ConflictError(
            f"Month {jalali_year}/{jalali_month:02d} has not ended yet (it ends {last_day.isoformat()})",
            code=ErrorCode.BANK_MONTH_NOT_ENDED,
            details={"jalali_year": jalali_year, "jalali_month": jalali_month, "month_end": last_day.isoformat()},
        )
    return last_day


def list_bank_balances(conn: sqlite3.Connection) -> list[dict]:
    """Every saved month, oldest first."""
    rows = conn.execute("SELECT * FROM bank_balances ORDER BY jalali_year, jalali_month").fetchall()
    return [_entry(row) for row in rows]


def _first_activity_day(conn: sqlite3.Connection) -> date | None:
    days = []
    for query in (
        "SELECT MIN(order_date) FROM orders",
        "SELECT MIN(purchase_date) FROM purchase_invoices",
        "SELECT MIN(movement_date) FROM partner_movements",
        "SELECT MIN(expense_date) FROM expenses",
    ):
        moment = conn.execute(query).fetchone()[0]
        if moment is not None:
            days.append(local_day(moment, conn))
    return min(days, default=None)


def last_ended_month(conn: sqlite3.Connection) -> tuple[int, int]:
    """The Jalali month before the current one."""
    year, month, _ = jalali.to_jalali(today_local(conn))
    return (year - 1, 12) if month == 1 else (year, month - 1)


def list_bank_months(conn: sqlite3.Connection) -> list[dict]:
    """One row per ended month from the first month with any activity (or the first saved one) through the last ended
    month, oldest first: {jalali_year, jalali_month, balance_day, entry (the saved row, or None)}."""
    saved = {(e["jalali_year"], e["jalali_month"]): e for e in list_bank_balances(conn)}
    first = _first_activity_day(conn)
    start = jalali.to_jalali(first)[:2] if first is not None else None
    if saved:
        earliest = min(saved)
        start = earliest if start is None else min(start, earliest)
    if start is None:
        return []
    last = last_ended_month(conn)
    months = []
    current = start
    while current <= last:
        months.append({
            "jalali_year": current[0],
            "jalali_month": current[1],
            "balance_day": jalali.month_range(*current)[1].isoformat(),
            "entry": saved.get(current),
        })
        current = jalali.next_month(*current)
    return months


def missing_last_month(conn: sqlite3.Connection) -> dict | None:
    """The month that has just ended when its bank balance is not saved yet (and the shop had any activity by then):
    {jalali_year, jalali_month, balance_day}. This is the reminder."""
    year, month = last_ended_month(conn)
    if conn.execute("SELECT 1 FROM bank_balances WHERE jalali_year = ? AND jalali_month = ?", (year, month)).fetchone():
        return None
    last_day = jalali.month_range(year, month)[1]
    first = _first_activity_day(conn)
    if first is None or first > last_day:
        return None
    return {"jalali_year": year, "jalali_month": month, "balance_day": last_day.isoformat()}


@audited()
def save_bank_balance(
    conn: sqlite3.Connection, jalali_year: int, jalali_month: int, amount: int, note: str | None = None
) -> int:
    """Save the bank balance of an ended month. A new month also freezes the stock at cost on its last day; a saved month
    keeps the stock value it got and changes only the amount and the note. Returns the row id."""
    with transaction(conn):
        day = _check_month(conn, jalali_year, jalali_month)
        check_money(amount, "amount")
        if amount < 0:
            raise ValidationError(f"amount must be 0 or more, got {amount}", field="amount")
        note = (note or "").strip() or None
        row = conn.execute(
            "SELECT id FROM bank_balances WHERE jalali_year = ? AND jalali_month = ?", (jalali_year, jalali_month)
        ).fetchone()
        if row is not None:
            conn.execute("UPDATE bank_balances SET amount = ?, note = ? WHERE id = ?", (amount, note, row["id"]))
            return row["id"]
        stock = stock_value_as_of(conn, day)
        cursor = conn.execute(
            "INSERT INTO bank_balances (jalali_year, jalali_month, balance_day, amount, materials_value_at_cost, "
            "products_value_at_cost, stock_valued_at, note) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (jalali_year, jalali_month, day.isoformat(), amount, stock["materials"]["value"],
             stock["products"]["value"], now_utc(), note),
        )
    return cursor.lastrowid
