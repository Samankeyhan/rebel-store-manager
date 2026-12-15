"""Withdrawals and deposits of the partners (docs/accounting-rules.md section 11): any partner, any day (never in the future),
any amount above 0. Never refused by a closed day (they change no profit); a movement made from an old payout is read-only.
`net_withdrawn_through` (withdrawals − deposits dated on or before a day) is what `distributions.paid_out_through` returns.
Balances and the advance preview are in `db/partner_balances.py`."""

import sqlite3
from datetime import date

from db.audit import audited
from db.connection import transaction
from db.costing import check_money
from db.errors import ConflictError, ErrorCode, NotFoundError, ValidationError
from db.partners import get_partner
from db.timeutil import local_day, normalize_record_date, refuse_future_day, to_utc_range, validate_calendar_date

WITHDRAWAL = "WITHDRAWAL"
DEPOSIT = "DEPOSIT"
KINDS = (WITHDRAWAL, DEPOSIT)


def signed_amount(kind: str, amount: int) -> int:
    """What a movement adds to net withdrawals."""
    return amount if kind == WITHDRAWAL else -amount


def net_withdrawn_through(conn: sqlite3.Connection, day: str | date) -> int:
    """Withdrawals − deposits dated on or before the local day `day`."""
    day = validate_calendar_date(day.isoformat() if isinstance(day, date) else day)
    _, end_utc = to_utc_range(None, day, conn)
    row = conn.execute(
        "SELECT COALESCE(SUM(CASE WHEN kind = 'WITHDRAWAL' THEN amount ELSE -amount END), 0) AS total "
        "FROM partner_movements WHERE movement_date < ?",
        (end_utc,),
    ).fetchone()
    return row["total"]


def movement_totals(conn: sqlite3.Connection, start_day: str | date, end_day: str | date) -> dict:
    """{withdrawn, deposited}: the movements dated from the local day `start_day` through `end_day`."""
    start_day = validate_calendar_date(start_day.isoformat() if isinstance(start_day, date) else start_day)
    end_day = validate_calendar_date(end_day.isoformat() if isinstance(end_day, date) else end_day)
    start_utc, end_utc = to_utc_range(start_day, end_day, conn)
    row = conn.execute(
        "SELECT COALESCE(SUM(CASE WHEN kind = 'WITHDRAWAL' THEN amount END), 0) AS withdrawn, "
        "COALESCE(SUM(CASE WHEN kind = 'DEPOSIT' THEN amount END), 0) AS deposited FROM partner_movements "
        "WHERE movement_date >= ? AND movement_date < ?",
        (start_utc, end_utc),
    ).fetchone()
    return {"withdrawn": row["withdrawn"], "deposited": row["deposited"]}


def _movement_row(conn: sqlite3.Connection, row: sqlite3.Row) -> dict:
    movement = dict(row)
    movement["day"] = local_day(movement["movement_date"], conn).isoformat()
    movement["from_payout"] = int(movement["distribution_share_id"] is not None)
    return movement


_SELECT = (
    "SELECT m.*, p.name AS partner_name, s.distribution_id FROM partner_movements AS m "
    "JOIN partners AS p ON p.id = m.partner_id "
    "LEFT JOIN distribution_shares AS s ON s.id = m.distribution_share_id"
)


def list_partner_movements(conn: sqlite3.Connection, partner_id: int | None = None) -> list[dict]:
    """Newest first."""
    query = _SELECT
    params: list = []
    if partner_id is not None:
        query += " WHERE m.partner_id = ?"
        params.append(partner_id)
    query += " ORDER BY m.movement_date DESC, m.id DESC"
    return [_movement_row(conn, row) for row in conn.execute(query, params).fetchall()]


def get_partner_movement(conn: sqlite3.Connection, movement_id: int) -> dict:
    row = conn.execute(f"{_SELECT} WHERE m.id = ?", (movement_id,)).fetchone()
    if row is None:
        raise NotFoundError(f"Movement with id {movement_id} does not exist")
    return _movement_row(conn, row)


def _check_kind(kind: str) -> str:
    if kind not in KINDS:
        raise ValidationError(f"kind must be one of {KINDS}, got {kind!r}", field="kind")
    return kind


def _check_amount(amount: int) -> int:
    check_money(amount, "amount")
    if amount <= 0:
        raise ValidationError(f"amount must be > 0, got {amount}", field="amount")
    return amount


def _movement_moment(conn: sqlite3.Connection, value: str) -> str:
    moment = normalize_record_date(value, conn)
    refuse_future_day(conn, local_day(moment, conn), "movement_date")
    return moment


def _check_partner(conn: sqlite3.Connection, partner_id: int) -> None:
    # An inactive partner can still withdraw or put back: that is how a leaving partner is settled.
    if get_partner(conn, partner_id) is None:
        raise NotFoundError(f"Partner with id {partner_id} does not exist")


def _refuse_from_payout(movement: dict) -> None:
    if movement["from_payout"]:
        raise ConflictError(
            f"Movement #{movement['id']} was made from an old payout and cannot be changed",
            code=ErrorCode.PARTNER_MOVEMENT_FROM_PAYOUT,
            details={"movement_id": movement["id"], "distribution_id": movement["distribution_id"]},
        )


@audited()
def record_partner_movement(
    conn: sqlite3.Connection,
    partner_id: int,
    kind: str,
    amount: int,
    movement_date: str,
    note: str | None = None,
) -> int:
    with transaction(conn):
        _check_partner(conn, partner_id)
        cursor = conn.execute(
            "INSERT INTO partner_movements (partner_id, kind, amount, movement_date, note) VALUES (?, ?, ?, ?, ?)",
            (partner_id, _check_kind(kind), _check_amount(amount), _movement_moment(conn, movement_date), note),
        )
    return cursor.lastrowid


@audited()
def update_partner_movement(
    conn: sqlite3.Connection,
    movement_id: int,
    kind: str | None = None,
    amount: int | None = None,
    movement_date: str | None = None,
    note: str | None = None,
    clear_note: bool = False,
) -> None:
    """Change the given fields (None = keep; `clear_note` removes the note)."""
    with transaction(conn):
        movement = get_partner_movement(conn, movement_id)
        _refuse_from_payout(movement)
        moment = movement["movement_date"]
        if movement_date is not None and movement_date != movement["day"]:
            moment = _movement_moment(conn, movement_date)
        conn.execute(
            "UPDATE partner_movements SET kind = ?, amount = ?, movement_date = ?, note = ? WHERE id = ?",
            (
                movement["kind"] if kind is None else _check_kind(kind),
                movement["amount"] if amount is None else _check_amount(amount),
                moment,
                None if clear_note else (movement["note"] if note is None else note),
                movement_id,
            ),
        )


@audited()
def delete_partner_movement(conn: sqlite3.Connection, movement_id: int) -> None:
    """Hard delete (the audit log keeps the old row)."""
    with transaction(conn):
        _refuse_from_payout(get_partner_movement(conn, movement_id))
        conn.execute("DELETE FROM partner_movements WHERE id = ?", (movement_id,))
