"""Share history of the partners (docs/accounting-rules.md section 11): share sets in basis points, each in force from the first
day of a Jalali month; the set in force for a month is the latest one starting on or before it, and months before the first
set use the first set. A set is saved or deleted only for the current month or a later one, so an ended month never changes."""

import sqlite3
from datetime import date

from db.audit import audited
from db.connection import transaction
from db.errors import ConflictError, ErrorCode, NotFoundError, ValidationError
from db.jalali import month_range, to_jalali
from db.partners import add_partner, get_partner
from db.timeutil import parse_calendar_date, today_local

TOTAL_BASIS_POINTS = 10000


def _month_start(jy: int, jm: int) -> date:
    return month_range(jy, jm)[0]


def current_month_start(conn: sqlite3.Connection) -> date:
    jy, jm, _ = to_jalali(today_local(conn))
    return _month_start(jy, jm)


def load_share_sets(conn: sqlite3.Connection) -> list[dict]:
    """[{id, effective_from (date), note, lines: [{partner_id, basis_points}]}], oldest first."""
    sets = [
        {"id": r["id"], "effective_from": parse_calendar_date(r["effective_from"]), "note": r["note"], "lines": []}
        for r in conn.execute("SELECT id, effective_from, note FROM partner_share_sets ORDER BY effective_from")
    ]
    by_id = {s["id"]: s for s in sets}
    for row in conn.execute("SELECT set_id, partner_id, basis_points FROM partner_share_lines ORDER BY partner_id"):
        by_id[row["set_id"]]["lines"].append({"partner_id": row["partner_id"], "basis_points": row["basis_points"]})
    return sets


def set_in_force(sets: list[dict], month_start: date) -> dict | None:
    """The set in force for the month that starts on `month_start`, from `load_share_sets` (None without any set)."""
    if not sets:
        return None
    started = [s for s in sets if s["effective_from"] <= month_start]
    return started[-1] if started else sets[0]


def shares_in_force(conn: sqlite3.Connection, jalali_year: int, jalali_month: int) -> dict[int, int]:
    """{partner_id: basis_points} for that Jalali month."""
    found = set_in_force(load_share_sets(conn), _month_start(jalali_year, jalali_month))
    return {} if found is None else {line["partner_id"]: line["basis_points"] for line in found["lines"]}


def has_current_or_later_share(conn: sqlite3.Connection, partner_id: int) -> bool:
    """True when the set in force this month, or a set that starts later, gives the partner a share."""
    sets = load_share_sets(conn)
    start = current_month_start(conn)
    relevant = [set_in_force(sets, start)] + [s for s in sets if s["effective_from"] > start]
    return any(line["partner_id"] == partner_id for s in relevant if s is not None for line in s["lines"])


def list_share_sets(conn: sqlite3.Connection) -> dict:
    """{sets: oldest first (with jalali_year/month, partner names, editable, deletable), current_set_id, current_month}."""
    sets = load_share_sets(conn)
    start = current_month_start(conn)
    names = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM partners")}
    result = []
    for index, share_set in enumerate(sets):
        jy, jm, _ = to_jalali(share_set["effective_from"])
        editable = share_set["effective_from"] >= start
        result.append(
            {
                "id": share_set["id"],
                "effective_from": share_set["effective_from"].isoformat(),
                "jalali_year": jy,
                "jalali_month": jm,
                "note": share_set["note"],
                "editable": int(editable),
                "deletable": int(editable and index > 0),
                "lines": [{**line, "partner_name": names[line["partner_id"]]} for line in share_set["lines"]],
            }
        )
    current = set_in_force(sets, start)
    jy, jm, _ = to_jalali(start)
    return {
        "sets": result,
        "current_set_id": None if current is None else current["id"],
        "current_jalali_year": jy,
        "current_jalali_month": jm,
    }


def _check_basis_points(value) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= TOTAL_BASIS_POINTS:
        raise ValidationError(
            f"basis_points must be an integer from 1 to {TOTAL_BASIS_POINTS}, got {value!r}", field="lines"
        )
    return value


@audited()
def set_partner_shares(
    conn: sqlite3.Connection,
    jalali_year: int,
    jalali_month: int,
    lines: list[dict],
    new_partners: list[dict] | None = None,
    note: str | None = None,
) -> int:
    """Save the share set in force from the first day of that Jalali month (replacing the one that starts there).
    `lines` = [{partner_id, basis_points}] of existing active partners, `new_partners` = [{name, basis_points}] added in
    the same transaction. All shares sum to exactly 10000. Returns the set id."""
    if not 1 <= jalali_month <= 12:
        raise ValidationError(f"jalali_month must be 1-12, got {jalali_month}", field="jalali_month")
    start = _month_start(jalali_year, jalali_month)
    new_partners = new_partners or []

    with transaction(conn):
        has_sets = conn.execute("SELECT 1 FROM partner_share_sets LIMIT 1").fetchone() is not None
        if has_sets and start < current_month_start(conn):
            raise ConflictError(
                f"Shares of an ended month cannot be changed ({jalali_year}-{jalali_month:02d})",
                code=ErrorCode.SHARE_MONTH_PAST,
                details={"jalali_year": jalali_year, "jalali_month": jalali_month},
            )
        total = sum(_check_basis_points(x["basis_points"]) for x in [*lines, *new_partners])
        if total != TOTAL_BASIS_POINTS:
            raise ValidationError(
                f"Shares must add up to 100%, they add up to {total / 100:g}%",
                field="lines",
                code=ErrorCode.SHARE_SUM,
                details={"total_basis_points": total},
            )
        seen: set[int] = set()
        for line in lines:
            partner = get_partner(conn, line["partner_id"])
            if partner is None:
                raise NotFoundError(f"Partner with id {line['partner_id']} does not exist")
            if not partner["is_active"]:
                raise ValidationError(f"Partner with id {partner['id']} is not active", field="lines")
            if partner["id"] in seen:
                raise ValidationError(f"Partner with id {partner['id']} is listed twice", field="lines")
            seen.add(partner["id"])

        resolved = [(line["partner_id"], line["basis_points"]) for line in lines]
        for new in new_partners:
            # current_percentage is a legacy NOT NULL column; nothing computes from it.
            partner_id = add_partner(conn, new["name"], new["basis_points"] / 100)
            resolved.append((partner_id, new["basis_points"]))

        row = conn.execute(
            "SELECT id FROM partner_share_sets WHERE effective_from = ?", (start.isoformat(),)
        ).fetchone()
        if row is None:
            set_id = conn.execute(
                "INSERT INTO partner_share_sets (effective_from, note) VALUES (?, ?)", (start.isoformat(), note)
            ).lastrowid
        else:
            set_id = row["id"]
            conn.execute("UPDATE partner_share_sets SET note = ? WHERE id = ?", (note, set_id))
            conn.execute("DELETE FROM partner_share_lines WHERE set_id = ?", (set_id,))
        for partner_id, basis_points in resolved:
            conn.execute(
                "INSERT INTO partner_share_lines (set_id, partner_id, basis_points) VALUES (?, ?, ?)",
                (set_id, partner_id, basis_points),
            )
    return set_id


@audited()
def delete_share_set(conn: sqlite3.Connection, set_id: int) -> None:
    """Delete a set of the current month or later; never the earliest one (it covers all history before it)."""
    with transaction(conn):
        sets = load_share_sets(conn)
        found = next((s for s in sets if s["id"] == set_id), None)
        if found is None:
            raise NotFoundError(f"Share set with id {set_id} does not exist")
        if found is sets[0] or found["effective_from"] < current_month_start(conn):
            raise ConflictError(
                "Only a share change of the current or a later month, not the first one, can be deleted",
                code=ErrorCode.SHARE_SET_NOT_DELETABLE,
                details={"set_id": set_id},
            )
        conn.execute("DELETE FROM partner_share_lines WHERE set_id = ?", (set_id,))
        conn.execute("DELETE FROM partner_share_sets WHERE id = ?", (set_id,))
