"""«بستن دوره» (docs/accounting-rules.md section 11): an optional lock of the days up to a chosen date, with that period's
accrual net profit and cash distributable profit stored as they are then. The lock itself is `db/period_lock.py`.
A closing never changes any figure; only the latest one that is not reopened can be reopened."""

import sqlite3
from datetime import timedelta

from db import cash_profit
from db.audit import audited
from db.connection import transaction
from db.errors import ConflictError, ErrorCode, NotFoundError
from db.period_lock import latest_closing
from db.reports import get_profit_and_loss
from db.timeutil import parse_calendar_date, refuse_future_day, validate_calendar_date


def _plan(conn: sqlite3.Connection, period_end: str) -> dict:
    """{period_start, period_end, net_profit, distributable_profit} of the closing that would end on `period_end`."""
    period_end = validate_calendar_date(period_end)
    end = parse_calendar_date(period_end)
    refuse_future_day(conn, end, "period_end")
    latest = latest_closing(conn)
    ledger = cash_profit.load_ledger(conn)
    if latest is not None:
        if period_end <= latest["period_end"]:
            raise ConflictError(
                f"A closing must end after {latest['period_end']} (closing #{latest['id']})",
                code=ErrorCode.CLOSING_NOT_AFTER_LAST,
                details={"period_end": latest["period_end"]},
            )
        start = parse_calendar_date(latest["period_end"]) + timedelta(days=1)
    else:
        # the first day with any activity; with none up to the end, the end day alone
        first = cash_profit.first_activity_day(conn, ledger)
        start = end if first is None or first > end else first
    start_date = start.isoformat()
    return {
        "period_start": start_date,
        "period_end": period_end,
        "net_profit": get_profit_and_loss(conn, start_date, period_end)["net_profit"],
        "distributable_profit": cash_profit.statement(conn, ledger, start_date, period_end)["distributable_profit"],
    }


def preview_closing(conn: sqlite3.Connection, period_end: str) -> dict:
    """What `close_period` would store, without writing. The same errors."""
    return _plan(conn, period_end)


@audited()
def close_period(conn: sqlite3.Connection, period_end: str, note: str | None = None) -> int:
    with transaction(conn):
        plan = _plan(conn, period_end)
        cursor = conn.execute(
            "INSERT INTO period_closings (period_start, period_end, net_profit_at_closing, distributable_at_closing, note) "
            "VALUES (?, ?, ?, ?, ?)",
            (plan["period_start"], plan["period_end"], plan["net_profit"], plan["distributable_profit"], note),
        )
    return cursor.lastrowid


@audited()
def reopen_closing(conn: sqlite3.Connection, closing_id: int, note: str | None = None) -> None:
    """Keep the closing, mark it reopened: the closed days move back to the closing before it."""
    with transaction(conn):
        row = conn.execute("SELECT id, reopened_at FROM period_closings WHERE id = ?", (closing_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"Closing with id {closing_id} does not exist")
        if row["reopened_at"] is not None:
            raise ConflictError(
                f"Closing #{closing_id} is already reopened",
                code=ErrorCode.CLOSING_ALREADY_REOPENED,
                details={"closing_id": closing_id},
            )
        latest = latest_closing(conn)
        if latest["id"] != closing_id:
            raise ConflictError(
                f"Only the latest closing (#{latest['id']}) can be reopened",
                code=ErrorCode.CLOSING_NOT_LATEST,
                details={"closing_id": closing_id, "latest_id": latest["id"]},
            )
        conn.execute(
            "UPDATE period_closings SET reopened_at = datetime('now'), reopen_note = ? WHERE id = ?", (note, closing_id)
        )


def list_closings(conn: sqlite3.Connection) -> list[dict]:
    """Latest period first (reopened ones included), each with the profit of its period now, the change since the closing
    (accrual, and cash when a cash snapshot was taken), whether it can be reopened, and for a closing made from an old
    payout the amount that was paid."""
    ledger = cash_profit.load_ledger(conn)
    latest = latest_closing(conn)
    rows = conn.execute(
        "SELECT c.*, d.total_amount_distributed AS paid_amount FROM period_closings AS c "
        "LEFT JOIN profit_distributions AS d ON d.id = c.distribution_id ORDER BY c.period_end DESC, c.id DESC"
    ).fetchall()
    result = []
    for row in rows:
        closing = dict(row)
        del closing["updated_at"]
        start, end = closing["period_start"], closing["period_end"]
        net = get_profit_and_loss(conn, start, end)["net_profit"]
        distributable = cash_profit.statement(conn, ledger, start, end)["distributable_profit"]
        closing["net_profit_now"] = net
        closing["change_since_closing"] = net - closing["net_profit_at_closing"]
        closing["distributable_now"] = distributable
        closing["distributable_change"] = (
            None if closing["distributable_at_closing"] is None else distributable - closing["distributable_at_closing"]
        )
        closing["can_reopen"] = int(latest is not None and latest["id"] == closing["id"])
        result.append(closing)
    return result
