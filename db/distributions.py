"""Profit available to partners month by month, and the old payouts (read-only history).
`paid_out_through` is the one lookup of what partners have taken up to a day (net withdrawals, `db/partner_money.py`):
every figure that subtracts it goes through it. `get_distributable_by_month` puts it next to the cash-basis profit of
`db/cash_profit.py`. `compute_share_amounts` is the pattern for integer rounding with leftover reconciliation (each
partner's earnings use it). The payouts (`profit_distributions`) were turned into withdrawals and closings by migration
019; nothing records new ones. Never writes."""

import sqlite3
from datetime import date, timedelta
from fractions import Fraction

from db import cash_profit
from db.costing import exact_quantity, round_half_even
from db.jalali import month_range, next_month, to_jalali
from db.partner_money import net_withdrawn_through
from db.reports import get_profit_and_loss
from db.timeutil import local_day, to_utc_range, today_local, validate_calendar_date


def _compute_share_amounts(
    partners: list[dict], total_amount_distributed: int
) -> list[dict]:
    rounded_amounts: list[dict] = []
    for partner in partners:
        # Exact: a REAL percentage counts as the decimal it was entered as.
        raw_amount = (
            Fraction(total_amount_distributed)
            * exact_quantity(partner["current_percentage"])
            / 100
        )
        rounded_amounts.append(
            {
                "partner_id": partner["id"],
                "percentage_at_time": partner["current_percentage"],
                "amount": round_half_even(raw_amount),
            }
        )

    total_rounded = sum(share["amount"] for share in rounded_amounts)
    leftover = total_amount_distributed - total_rounded

    if leftover != 0:
        recipient = min(
            rounded_amounts,
            key=lambda share: (
                -share["percentage_at_time"],
                share["partner_id"],
            ),
        )
        recipient["amount"] += leftover

    return rounded_amounts


# Public name of the pure share calculation (read-only, no database): the integrity check recomputes stored shares with it.
compute_share_amounts = _compute_share_amounts


def paid_out_through(conn: sqlite3.Connection, day: str | date) -> int:
    """What partners have taken, net, up to the local day `day`: withdrawals − deposits dated on or before it.
    The one lookup of this (a change in how it is stored changes only this)."""
    return net_withdrawn_through(conn, day)


def get_undistributed_profit(conn: sqlite3.Connection, as_of_date: str) -> int:
    """Section 11: all-time net_profit through *as_of_date* minus the net withdrawals dated on or before it."""
    as_of_date = validate_calendar_date(as_of_date)

    net_profit = get_profit_and_loss(conn, None, as_of_date)["net_profit"]
    return net_profit - paid_out_through(conn, as_of_date)


def get_distributable_by_month(conn: sqlite3.Connection) -> dict:
    """Section 9, cash basis, month by month: {today, months: [...], total}. One row per Jalali month from the first month
    with any activity (a withdrawal or deposit included) to the current one: distributable_profit, cumulative (from the
    start through the month), paid_out (net withdrawals in the month), available (cumulative − net withdrawals up to the
    month's end) and the accrual undistributed profit at that day (today's for the current month). `total` is the same
    through today. Read-only."""
    today = today_local(conn)
    ledger = cash_profit.load_ledger(conn)
    first = cash_profit.first_activity_day(conn, ledger)
    first_movement = conn.execute("SELECT MIN(movement_date) FROM partner_movements").fetchone()[0]
    if first_movement is not None:
        movement_day = local_day(first_movement, conn)
        first = movement_day if first is None else min(first, movement_day)
    months: list[dict] = []
    cumulative = paid = 0
    if first is not None:
        jy, jm, _ = to_jalali(first)
        while True:
            start, end = month_range(jy, jm)
            if start > today:
                break
            figures = cash_profit.statement(conn, ledger, start.isoformat(), end.isoformat())
            cumulative += figures["distributable_profit"]
            paid_before, paid = paid_out_through(conn, start - timedelta(days=1)), paid_out_through(conn, end)
            months.append(
                {
                    "jalali_year": jy,
                    "jalali_month": jm,
                    "start_date": start.isoformat(),
                    "end_date": end.isoformat(),
                    "distributable_profit": figures["distributable_profit"],
                    "cumulative": cumulative,
                    "paid_out": paid - paid_before,
                    "available": cumulative - paid,
                    "accrual_undistributed": get_undistributed_profit(conn, min(end, today).isoformat()),
                }
            )
            jy, jm = next_month(jy, jm)
    return {
        "today": today.isoformat(),
        "months": months,
        "total": {
            "distributable_profit": cumulative,
            "paid_out": paid,
            "available": cumulative - paid,
            "accrual_undistributed": get_undistributed_profit(conn, today.isoformat()),
        },
    }


def get_profit_distribution(
    conn: sqlite3.Connection, distribution_id: int
) -> dict | None:
    distribution = conn.execute(
        "SELECT * FROM profit_distributions WHERE id = ?",
        (distribution_id,),
    ).fetchone()
    if distribution is None:
        return None

    share_rows = conn.execute(
        """
        SELECT
            distribution_shares.*,
            partners.name AS partner_name
        FROM distribution_shares
        JOIN partners ON partners.id = distribution_shares.partner_id
        WHERE distribution_shares.distribution_id = ?
        ORDER BY partners.name
        """,
        (distribution_id,),
    ).fetchall()

    return {
        **dict(distribution),
        "shares": [dict(row) for row in share_rows],
    }


def _append_distribution_date_filters(
    conn: sqlite3.Connection,
    query: str,
    params: list,
    start_date: str | None,
    end_date: str | None,
) -> tuple[str, list]:
    start_utc, end_exclusive_utc = to_utc_range(start_date, end_date, conn)
    if start_utc is not None:
        query += " AND profit_distributions.distribution_date >= ?"
        params.append(start_utc)
    if end_exclusive_utc is not None:
        query += " AND profit_distributions.distribution_date < ?"
        params.append(end_exclusive_utc)
    return query, params


def list_profit_distributions(
    conn: sqlite3.Connection,
    start_date: str | None = None,
    end_date: str | None = None,
) -> list[dict]:
    query = "SELECT * FROM profit_distributions WHERE 1=1"
    params: list = []
    query, params = _append_distribution_date_filters(
        conn, query, params, start_date, end_date
    )
    query += " ORDER BY distribution_date DESC"

    result = []
    for row in conn.execute(query, params).fetchall():
        distribution = dict(row)
        now = get_profit_and_loss(conn, distribution["period_start"], distribution["period_end"])["net_profit"]
        distribution["period_net_profit_now"] = now
        distribution["change_since_distribution"] = now - distribution["total_profit_available"]
        result.append(distribution)
    return result
