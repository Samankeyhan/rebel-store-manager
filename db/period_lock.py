"""Closed days: a day on or before the period_end of the LATEST closing that is not reopened (docs/accounting-rules.md section 11).
`refuse_closed_day` is the guard for edits and deletes that would change net_profit on such a day (expenses, postage payments); recording a NEW row on a closed day is not guarded.
Reads `period_closings` only, and imports nothing from `db/` but errors, so `expenses` and `postage` can use it without a cycle through `reports`."""

import sqlite3
from datetime import date

from db.errors import ConflictError, ErrorCode


def latest_closing(conn: sqlite3.Connection) -> dict | None:
    """{id, period_end} of the closing (not reopened) with the latest period_end (ties: highest id), or None."""
    row = conn.execute(
        "SELECT id, period_end FROM period_closings WHERE reopened_at IS NULL ORDER BY period_end DESC, id DESC LIMIT 1"
    ).fetchone()
    return dict(row) if row is not None else None


def closing_for_day(conn: sqlite3.Connection, day: date | str) -> dict | None:
    """{id, period_start, period_end} of the closing (not reopened) whose period contains the local day, both ends included, or
    None. Read-only, for the warning before something is recorded on that day (section 11): it refuses nothing. Unlike
    `refuse_closed_day` it needs the day to be INSIDE a period: a day before the first closing, or in a gap, is in none, so no
    closing's profit would change."""
    iso = day.isoformat() if isinstance(day, date) else day
    row = conn.execute(
        "SELECT id, period_start, period_end FROM period_closings "
        "WHERE reopened_at IS NULL AND period_start <= ? AND period_end >= ? ORDER BY period_end DESC, id DESC LIMIT 1",
        (iso, iso),
    ).fetchone()
    return dict(row) if row is not None else None


def refuse_closed_day(conn: sqlite3.Connection, day: date) -> None:
    """ConflictError PERIOD_CLOSED when `day` is on or before the latest closing's period_end."""
    latest = latest_closing(conn)
    if latest is not None and day.isoformat() <= latest["period_end"]:
        raise ConflictError(
            f"{day.isoformat()} is closed by closing #{latest['id']} "
            f"(closed up to {latest['period_end']}); it can no longer be changed",
            code=ErrorCode.PERIOD_CLOSED,
            details={
                "closing_id": latest["id"],
                "period_end": latest["period_end"],
                "date": day.isoformat(),
            },
        )
