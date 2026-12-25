"""Discounts report (docs/accounting-rules.md section 9): what the shop gave customers off, by reason and by Jalali month.
Read-only. It covers the P&L's orders (revenue-eligible, booked) that are not consignment sales, by order_date, so its totals
are the P&L's customer_line_discounts and customer_order_discounts. A consignment sale's price cut is reported beside them.
A reason is one row: a preset by its id (whatever its name was), a typed text by its comparison key (`name_key`), joined to the
preset of the same name if there is one; no reason is one row (`name` None)."""

import sqlite3
from collections import Counter

from db.discount_reasons import reason_names
from db.jalali import to_jalali
from db.names import name_key
from db.order_discount import has_order_discounts
from db.orders import CONSIGNMENT_CHANNEL, REVENUE_ELIGIBLE_STATUSES
from db.timeutil import local_day, to_utc_range


def _where(conn: sqlite3.Connection, start_date: str | None, end_date: str | None, consignment: bool) -> tuple[str, list]:
    marks = ", ".join("?" for _ in REVENUE_ELIGIBLE_STATUSES)
    clause = f"o.status IN ({marks}) AND o.stock_committed = 1 AND o.channel {'=' if consignment else '<>'} ?"
    params: list = [*REVENUE_ELIGIBLE_STATUSES, CONSIGNMENT_CHANNEL]
    start_utc, end_exclusive_utc = to_utc_range(start_date, end_date, conn)
    if start_utc is not None:
        clause += " AND o.order_date >= ?"
        params.append(start_utc)
    if end_exclusive_utc is not None:
        clause += " AND o.order_date < ?"
        params.append(end_exclusive_utc)
    return clause, params


def _line_total(conn: sqlite3.Connection, start_date, end_date, consignment: bool) -> int:
    clause, params = _where(conn, start_date, end_date, consignment)
    return conn.execute(
        f"SELECT COALESCE(SUM(i.discount_amount), 0) FROM order_items AS i JOIN orders AS o ON o.id = i.order_id WHERE {clause}",
        params,
    ).fetchone()[0]


def discount_totals(conn: sqlite3.Connection, start_date: str | None = None, end_date: str | None = None) -> dict:
    """{line_amount, order_amount} of the range (order_amount 0 on a database before migration 021)."""
    order_amount = 0
    if has_order_discounts(conn):
        clause, params = _where(conn, start_date, end_date, False)
        order_amount = conn.execute(
            f"SELECT COALESCE(SUM(o.order_discount_amount), 0) FROM orders AS o WHERE {clause}", params
        ).fetchone()[0]
    return {"line_amount": _line_total(conn, start_date, end_date, False), "order_amount": order_amount}


def _discounts(conn: sqlite3.Connection, start_date, end_date) -> list[dict]:
    """One row per discount of the range: {order_id, order_date, kind (line | order), amount, reason_id, text}."""
    clause, params = _where(conn, start_date, end_date, False)
    rows = conn.execute(
        f"""
        SELECT o.id AS order_id, o.order_date, 'line' AS kind, i.discount_amount AS amount,
               i.discount_reason_id AS reason_id, i.discount_reason AS text
        FROM order_items AS i JOIN orders AS o ON o.id = i.order_id
        WHERE {clause} AND i.discount_amount > 0
        UNION ALL
        SELECT o.id, o.order_date, 'order', o.order_discount_amount, o.order_discount_reason_id, o.order_discount_reason
        FROM orders AS o
        WHERE {clause} AND o.order_discount_amount > 0
        ORDER BY 2, 1
        """,
        [*params, *params],
    ).fetchall()
    return [dict(row) for row in rows]


def _grouped(conn: sqlite3.Connection, rows: list[dict]) -> dict:
    """Give every row its reason's `group`; returns group -> {reason_id, name}."""
    names = reason_names(conn)
    by_key = {name_key(name): reason_id for reason_id, name in names.items()}
    typed: dict[tuple, Counter] = {}
    for row in rows:
        text = (row["text"] or "").strip()
        reason_id = row["reason_id"]
        if reason_id is None and text:
            reason_id = by_key.get(name_key(text))
        if reason_id is not None:
            row["group"] = ("preset", reason_id)
        elif text:
            row["group"] = ("typed", name_key(text) or text)
            typed.setdefault(row["group"], Counter())[text] += 1
        else:
            row["group"] = ("none", 0)
    return {
        ("none", 0): {"reason_id": None, "name": None},
        **{group: {"reason_id": group[1], "name": names.get(group[1])} for group in {row["group"] for row in rows} if group[0] == "preset"},
        # a typed reason is shown in its most used spelling (the first one used, when equal)
        **{group: {"reason_id": None, "name": spellings.most_common(1)[0][0]} for group, spellings in typed.items()},
    }


def _figures(rows: list[dict]) -> dict:
    line = sum(row["amount"] for row in rows if row["kind"] == "line")
    order = sum(row["amount"] for row in rows if row["kind"] == "order")
    return {
        "line_amount": line, "order_amount": order, "total": line + order,
        "order_count": len({row["order_id"] for row in rows}),
    }


def _by_reason(rows: list[dict], labels: dict) -> list[dict]:
    groups: dict[tuple, list[dict]] = {}
    for row in rows:
        groups.setdefault(row["group"], []).append(row)
    result = [{**labels[group], **_figures(members)} for group, members in groups.items()]
    return sorted(result, key=lambda r: (-r["total"], r["name"] is None, r["name"] or ""))


def get_discount_report(conn: sqlite3.Connection, start_date: str | None = None, end_date: str | None = None) -> dict:
    """{line_amount, order_amount, total, order_count, reasons, months, consignment_price_cut}: `reasons` largest total first,
    each with the same four figures; `months` newest first, each {jalali_year, jalali_month, the figures, reasons}."""
    rows = _discounts(conn, start_date, end_date)
    labels = _grouped(conn, rows)
    months: dict[tuple[int, int], list[dict]] = {}
    for row in rows:
        year, month, _ = to_jalali(local_day(row["order_date"], conn))
        months.setdefault((year, month), []).append(row)
    return {
        **_figures(rows),
        "reasons": _by_reason(rows, labels),
        "months": [
            {"jalali_year": year, "jalali_month": month, **_figures(members), "reasons": _by_reason(members, labels)}
            for (year, month), members in sorted(months.items(), reverse=True)
        ],
        "consignment_price_cut": _line_total(conn, start_date, end_date, True),
    }


def compare_reasons(conn: sqlite3.Connection, current: tuple, previous: tuple) -> list[dict]:
    """For the P&L comparison: every reason of either range, {reason_id, name, current, previous, change} (Rial)."""
    rows = [
        {**row, "side": side}
        for side, bounds in (("current", current), ("previous", previous))
        for row in _discounts(conn, *bounds)
    ]
    labels = _grouped(conn, rows)
    entries: dict[tuple, dict] = {}
    for row in rows:
        entry = entries.setdefault(row["group"], {**labels[row["group"]], "current": 0, "previous": 0})
        entry[row["side"]] += row["amount"]
    for entry in entries.values():
        entry["change"] = entry["current"] - entry["previous"]
    return sorted(entries.values(), key=lambda r: (-r["current"], -r["previous"], r["name"] is None, r["name"] or ""))
