"""Consignment hand-overs, returns and what a consignee still holds (docs/accounting-rules.md section 24).

A hand-over (`consignments`, number CON-000001…, counter `CON`) gives a consignee goods to sell. Its lines freeze, per
product, the retail price (`list_unit_price`), the price the consignee pays (`unit_price`, default: retail × (10000 −
discount_bps) / 10000, half-even to the Rial, editable per line) and the cost (`unit_cost`: the product's cost, or for a
made-to-order product the blend of finished stock and recipe, exactly as a sale, section 13, via `db/stock_take.py`).
- Nothing reaches the P&L. The stock leaves the shelf as ordinary SALE movements (finished units) and
  PRODUCTION_CONSUMPTION movements (materials of the made shortfall) that name the hand-over
  (`reference_consignment_id`, never an order); the made units do not become finished stock (`made_quantity`).
- A line is its own lot: still out = quantity − sold − returned. Sold units are the lines of the consignee's active
  CONSIGNMENT orders (a later build); returned units are `consignment_returns`.
- A return puts units back as a RETURN movement at the line's frozen cost, the product's cost blending by weighted
  average (`order_lots.cost_after_return`); a made unit comes back as a finished one. A return is never undone in v1.
- Cancelling a hand-over (`cancel_handover`, a reason is required) reverses all its movements at their frozen costs, as a
  void does; refused when something was returned or sold (CONSIGNMENT_HAS_ACTIVITY), when a stocktake counted one of its
  items after it (STOCKTAKE_AFTER_HANDOVER) or when it is already cancelled.
- Editing (`update_handover`) changes the day, the note and a line's price only; none moves stock or money. A line with an
  active sale keeps its price, and the day may not move after the first return or sale.
- Sold records (`record_consignment_sale`, a CONSIGNMENT order): what the consignee reports sold becomes ONE order, PENDING,
  channel CONSIGNMENT, whose items name their hand-over line (`consignment_line_id`) and carry the line's frozen price and
  cost: revenue = Σ qty × unit_price, COGS = Σ qty × unit_cost, no stock movement (the goods left at the hand-over), no fee,
  shipping, postage, kit or payment method. List price per unit is the retail price at the hand-over and the discount is
  the difference to the fixed price (a fixed price above retail has no discount). A void (section 20) undoes it.
- Owed: the consignee's PENDING sales minus the payments allocated to them (`db/consignee_payments.py`), computed on read,
  never stored; a sale's status is UNPAID, PARTIAL or PAID from its allocations.
- Reads: `get_handover`, `list_handovers`, `open_lines`, `list_sales`, `consignee_figures` (units out, their value at cost
  and at price, owed), `get_consignment_summary` (the same per consignee, plus sales and payments in a date range).
`plan_handover`, `plan_cancel_handover` and `plan_consignment_return` are the read-only previews: the same checks as the
write, collected as `blockers` ({code, details}); the write raises the first. Hand-over, return and cancel are not
refused on a closed day (section 11): they have no P&L effect."""

import sqlite3
from datetime import date
from fractions import Fraction

from db.audit import audited
from db.connection import next_counter, transaction
from db.consignees import check_bps, require_consignee
from db.costing import check_money, check_quantity, exact_quantity, round_half_even
from db.errors import AppError, ConflictError, ErrorCode, NotFoundError, ValidationError
from db.materials import get_material
from db.order_lots import cost_after_return
from db.order_voids import clean_reason
from db.orders import CONSIGNMENT_CHANNEL, REVENUE_ELIGIBLE_STATUSES
from db.period_lock import refuse_closed_day
from db.products import get_product
from db.stock_take import plan_takes, write_takes
from db.stocktake import stocktake_after
from db.supplier_payments import payment_status
from db.timeutil import (
    local_day,
    move_to_local_day,
    normalize_record_date,
    normalize_sale_date,
    now_utc,
    parse_calendar_date,
    refuse_future_day,
    to_utc_range,
    today_local,
)
from db.waiting_stock import keeps_waiting_stock

HANDOVER_NOTE_PREFIX = "تحویل امانی"
CANCEL_NOTE_PREFIX = "ابطال تحویل امانی"
RETURN_NOTE_PREFIX = "برگشت امانی"
MAX_NOTE_LENGTH = 500

_ACTIVE_SALE = "o.status IN (" + ", ".join(f"'{s}'" for s in REVENUE_ELIGIBLE_STATUSES) + ")"
_SOLD_SQL = (
    "(SELECT COALESCE(SUM(oi.quantity), 0) FROM order_items AS oi JOIN orders AS o ON o.id = oi.order_id "
    f"WHERE oi.consignment_line_id = l.id AND {_ACTIVE_SALE})"
)
_RETURNED_SQL = "(SELECT COALESCE(SUM(r.quantity), 0) FROM consignment_returns AS r WHERE r.consignment_line_id = l.id)"


def _blocker(exc: AppError) -> dict:
    return {"code": str(exc.code), "details": exc.details}


def _note(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if len(text) > MAX_NOTE_LENGTH:
        raise ValidationError(f"notes must be at most {MAX_NOTE_LENGTH} characters", field="notes")
    return text or None


def default_unit_price(retail_price: int, discount_bps: int) -> int:
    """The price per item a consignee pays by default: retail × (10000 − discount_bps) / 10000, exact, half-even."""
    return round_half_even(Fraction(retail_price * (10000 - discount_bps), 10000))


def _record_day(
    conn: sqlite3.Connection, value: str | None, field: str, normalize=normalize_record_date
) -> tuple[str, date]:
    """(stored UTC moment, local day) of a record date: None = now; a day or "YYYY-MM-DD HH:MM" local; never in the
    future (422 DATE_IN_FUTURE, field). `normalize` turns the text into the moment (a sale's: `normalize_sale_date`)."""
    if value is None:
        return now_utc(), today_local(conn)
    if not isinstance(value, str):
        raise ValidationError(f"{field} must be a date", field=field)
    try:
        moment = normalize(value, conn)
    except ValidationError as exc:
        raise ValidationError(str(exc), field=field) from None
    day = parse_calendar_date(value.strip()[:10])
    refuse_future_day(conn, day, field)
    return moment, day


# ----------------------------------------------------------------------------- reads


def _line_rows(conn: sqlite3.Connection, consignment_id: int) -> list[dict]:
    rows = conn.execute(
        f"""
        SELECT l.*, p.name AS product_name, p.made_to_order, {_SOLD_SQL} AS sold, {_RETURNED_SQL} AS returned
        FROM consignment_lines AS l JOIN products AS p ON p.id = l.product_id
        WHERE l.consignment_id = ? ORDER BY l.id
        """,
        (consignment_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def _public_line(line: dict, cancelled: bool) -> dict:
    out = 0 if cancelled else line["quantity"] - line["sold"] - line["returned"]
    return {
        "id": line["id"],
        "product_id": line["product_id"],
        "product_name": line["product_name"],
        "made_to_order": line["made_to_order"],
        "quantity": line["quantity"],
        "list_unit_price": line["list_unit_price"],
        "unit_price": line["unit_price"],
        "unit_cost": line["unit_cost"],
        "made_quantity": line["made_quantity"],
        "sold": line["sold"],
        "returned": line["returned"],
        "out": out,
        "line_total_price": line["quantity"] * line["unit_price"],
        "line_total_cost": line["quantity"] * line["unit_cost"],
        "out_value_cost": out * line["unit_cost"],
        "out_value_price": out * line["unit_price"],
    }


def _handover_row(conn: sqlite3.Connection, consignment_id: int) -> dict:
    row = conn.execute(
        """
        SELECT c.*, e.name AS consignee_name FROM consignments AS c JOIN consignees AS e ON e.id = c.consignee_id
        WHERE c.id = ?
        """,
        (consignment_id,),
    ).fetchone()
    if row is None:
        raise NotFoundError(f"Consignment with id {consignment_id} does not exist")
    return dict(row)


def _returns(conn: sqlite3.Connection, consignment_id: int) -> list[dict]:
    rows = conn.execute(
        """
        SELECT r.id, r.consignment_line_id, l.product_id, p.name AS product_name, r.return_date, r.quantity, r.notes
        FROM consignment_returns AS r
        JOIN consignment_lines AS l ON l.id = r.consignment_line_id
        JOIN products AS p ON p.id = l.product_id
        WHERE l.consignment_id = ? ORDER BY r.id
        """,
        (consignment_id,),
    ).fetchall()
    return [{**dict(row), "return_day": local_day(row["return_date"], conn).isoformat()} for row in rows]


def get_handover(conn: sqlite3.Connection, consignment_id: int) -> dict:
    """One hand-over with its lines (sold, returned, still out, line totals) and its returns."""
    row = _handover_row(conn, consignment_id)
    cancelled = row["status"] == "CANCELLED"
    lines = [_public_line(line, cancelled) for line in _line_rows(conn, consignment_id)]
    return {
        "id": row["id"],
        "consignment_number": row["consignment_number"],
        "consignee_id": row["consignee_id"],
        "consignee_name": row["consignee_name"],
        "handover_date": row["handover_date"],
        "handover_day": local_day(row["handover_date"], conn).isoformat(),
        "discount_bps": row["discount_bps"],
        "notes": row["notes"],
        "status": row["status"],
        "cancel_reason": row["cancel_reason"],
        "cancelled_at": row["cancelled_at"],
        "from_order_id": row["from_order_id"],
        "created_at": row["created_at"],
        "lines": lines,
        "returns": _returns(conn, consignment_id),
        "units": sum(line["quantity"] for line in lines),
        "units_out": sum(line["out"] for line in lines),
        "total_price": sum(line["line_total_price"] for line in lines),
        "total_cost": sum(line["line_total_cost"] for line in lines),
        "value_out_cost": sum(line["out_value_cost"] for line in lines),
        "value_out_price": sum(line["out_value_price"] for line in lines),
    }


def list_handovers(
    conn: sqlite3.Connection, consignee_id: int | None = None, include_cancelled: bool = False
) -> list[dict]:
    """Hand-overs newest first (without their lines); CANCELLED ones only when asked."""
    where, params = [], []
    if consignee_id is not None:
        where.append("consignee_id = ?")
        params.append(consignee_id)
    if not include_cancelled:
        where.append("status = 'ACTIVE'")
    sql = "SELECT id FROM consignments" + (" WHERE " + " AND ".join(where) if where else "")
    ids = [r[0] for r in conn.execute(sql + " ORDER BY handover_date DESC, id DESC", params)]
    rows = []
    for consignment_id in ids:
        full = get_handover(conn, consignment_id)
        rows.append({k: v for k, v in full.items() if k not in ("lines", "returns")})
    return rows


def open_lines(conn: sqlite3.Connection, consignee_id: int | None = None) -> list[dict]:
    """The lines of ACTIVE hand-overs that still have units out (quantity − sold − returned > 0), oldest hand-over first."""
    where, params = "", []
    if consignee_id is not None:
        where, params = "AND c.consignee_id = ?", [consignee_id]
    rows = conn.execute(
        f"""
        SELECT l.id AS line_id, l.consignment_id, c.consignment_number, c.consignee_id, c.handover_date,
               l.product_id, p.name AS product_name, p.made_to_order, l.quantity, l.list_unit_price, l.unit_price,
               l.unit_cost, {_SOLD_SQL} AS sold, {_RETURNED_SQL} AS returned
        FROM consignment_lines AS l
        JOIN consignments AS c ON c.id = l.consignment_id
        JOIN products AS p ON p.id = l.product_id
        WHERE c.status = 'ACTIVE' {where}
        ORDER BY c.handover_date, c.id, l.id
        """,
        params,
    ).fetchall()
    result = []
    for row in rows:
        out = row["quantity"] - row["sold"] - row["returned"]
        if out <= 0:
            continue
        item = dict(row)
        item.update(
            out=out,
            handover_day=local_day(row["handover_date"], conn).isoformat(),
            out_value_cost=out * row["unit_cost"],
            out_value_price=out * row["unit_price"],
        )
        result.append(item)
    return result


def lines_out_on(conn: sqlite3.Connection, day: date) -> list[dict]:
    """`open_lines` as of the end of a local day (read-only): lines of hand-overs made by then and not cancelled by then,
    with units still out = quantity − sold by then − returned by then. A sale voided since counts for nothing (it is a
    mistake, not something that happened that day)."""
    def taken(sql: str) -> dict[int, int]:
        totals: dict[int, int] = {}
        for row in conn.execute(sql):
            if local_day(row["moment"], conn) <= day:
                totals[row["line_id"]] = totals.get(row["line_id"], 0) + row["quantity"]
        return totals

    sold = taken(
        "SELECT i.consignment_line_id AS line_id, i.quantity, o.order_date AS moment FROM order_items AS i "
        f"JOIN orders AS o ON o.id = i.order_id WHERE i.consignment_line_id IS NOT NULL AND {_ACTIVE_SALE}"
    )
    returned = taken("SELECT consignment_line_id AS line_id, quantity, return_date AS moment FROM consignment_returns")

    result = []
    for row in conn.execute(
        """
        SELECT l.id AS line_id, c.consignee_id, c.handover_date, c.cancelled_at, l.quantity, l.unit_price, l.unit_cost
        FROM consignment_lines AS l JOIN consignments AS c ON c.id = l.consignment_id
        ORDER BY c.handover_date, c.id, l.id
        """
    ):
        if local_day(row["handover_date"], conn) > day:
            continue
        if row["cancelled_at"] is not None and local_day(row["cancelled_at"], conn) <= day:
            continue
        out = row["quantity"] - sold.get(row["line_id"], 0) - returned.get(row["line_id"], 0)
        if out > 0:
            result.append(
                {
                    "line_id": row["line_id"],
                    "consignee_id": row["consignee_id"],
                    "out": out,
                    "out_value_cost": out * row["unit_cost"],
                    "out_value_price": out * row["unit_price"],
                }
            )
    return result


def consignee_returns(conn: sqlite3.Connection, consignee_id: int) -> list[dict]:
    """Every return of the consignee's hand-overs, newest first, with the hand-over number."""
    rows = conn.execute(
        """
        SELECT r.id, c.id AS consignment_id, c.consignment_number, r.consignment_line_id, l.product_id,
               p.name AS product_name, r.return_date, r.quantity, r.notes
        FROM consignment_returns AS r
        JOIN consignment_lines AS l ON l.id = r.consignment_line_id
        JOIN consignments AS c ON c.id = l.consignment_id
        JOIN products AS p ON p.id = l.product_id
        WHERE c.consignee_id = ? ORDER BY r.return_date DESC, r.id DESC
        """,
        (consignee_id,),
    ).fetchall()
    return [{**dict(row), "return_day": local_day(row["return_date"], conn).isoformat()} for row in rows]


# A consignment sale never has an order discount (migration 021 checks it), so its lines are list_price - discount_amount.
_SALE_TOTAL_SQL = "(SELECT COALESCE(SUM(oi.list_price - oi.discount_amount), 0) FROM order_items AS oi WHERE oi.order_id = o.id)"
_SALE_COGS_SQL = "(SELECT COALESCE(SUM(oi.quantity * oi.unit_cost_at_time), 0) FROM order_items AS oi WHERE oi.order_id = o.id)"
_SALE_UNITS_SQL = "(SELECT COALESCE(SUM(oi.quantity), 0) FROM order_items AS oi WHERE oi.order_id = o.id)"
_SALE_PAID_SQL = "(SELECT COALESCE(SUM(a.amount), 0) FROM consignee_payment_allocations AS a WHERE a.order_id = o.id)"


def list_sales(conn: sqlite3.Connection, consignee_id: int | None = None, include_voided: bool = False) -> list[dict]:
    """The consignment sales (orders with channel CONSIGNMENT), oldest first (day, then id): the total (Σ items, no shipping),
    COGS, units, what the consignee has paid of it, what is outstanding and the payment status (UNPAID, PARTIAL, PAID). A
    VOIDED sale owes nothing and is left out unless asked."""
    where, params = ["o.channel = ?"], [CONSIGNMENT_CHANNEL]
    if consignee_id is not None:
        where.append("o.consignee_id = ?")
        params.append(consignee_id)
    if not include_voided:
        where.append("o.status <> 'VOIDED'")
    rows = conn.execute(
        f"""
        SELECT o.id AS order_id, o.invoice_number, o.consignee_id, o.order_date, o.status, o.notes,
               {_SALE_TOTAL_SQL} AS total, {_SALE_COGS_SQL} AS cogs, {_SALE_UNITS_SQL} AS units, {_SALE_PAID_SQL} AS paid
        FROM orders AS o WHERE {' AND '.join(where)} ORDER BY o.order_date, o.id
        """,
        params,
    ).fetchall()
    sales = []
    for row in rows:
        sale = dict(row)
        voided = sale["status"] == "VOIDED"
        sale["order_day"] = local_day(sale["order_date"], conn).isoformat()
        sale["outstanding"] = 0 if voided else sale["total"] - sale["paid"]
        sale["payment_status"] = payment_status(sale["total"], sale["paid"])
        sales.append(sale)
    return sales


def open_sales(conn: sqlite3.Connection, consignee_id: int) -> list[dict]:
    """The consignee's PENDING sales that still owe something, oldest first (day, then id): what a payment is spread over."""
    return [s for s in list_sales(conn, consignee_id) if s["outstanding"] > 0]


def consignee_figures(conn: sqlite3.Connection) -> dict[int, dict]:
    """{consignee_id: {units_out, value_out_cost, value_out_price, owed}}: the lines still out of ACTIVE hand-overs, and what
    the consignee owes (its PENDING sales minus the payments allocated to them). A consignee with nothing out and nothing
    owed is absent. Not P&L: goods out are neither revenue nor cost until reported sold; a payment is cash, never P&L."""
    figures: dict[int, dict] = {}
    for line in open_lines(conn):
        entry = figures.setdefault(line["consignee_id"], empty_figures())
        entry["units_out"] += line["out"]
        entry["value_out_cost"] += line["out_value_cost"]
        entry["value_out_price"] += line["out_value_price"]
    for sale in list_sales(conn):
        if sale["outstanding"]:
            figures.setdefault(sale["consignee_id"], empty_figures())["owed"] += sale["outstanding"]
    return figures


def empty_figures() -> dict:
    return {"units_out": 0, "value_out_cost": 0, "value_out_price": 0, "owed": 0}


def get_consignment_summary(conn: sqlite3.Connection, start_date: str | None = None, end_date: str | None = None) -> dict:
    """Per consignee and in total: the goods still out (units, value at cost and at price) and what is owed now, plus, for the
    local days start_date..end_date inclusive (either may be omitted): the consignment sales reported (`sales_total`,
    `sales_count`, by sale day) and the money received (`payments_total`, `payments_count`, by payment day). Payments are
    cash the consignees actually paid; they are never P&L and never part of a settlement (section 14). A consignee with every
    figure 0 and no active flag is left out."""
    figures = consignee_figures(conn)
    start_utc, end_utc = to_utc_range(start_date, end_date, conn)

    def in_range(column: str) -> tuple[str, list]:
        clause, params = "", []
        if start_utc is not None:
            clause += f" AND {column} >= ?"
            params.append(start_utc)
        if end_utc is not None:
            clause += f" AND {column} < ?"
            params.append(end_utc)
        return clause, params

    sold: dict[int, dict] = {}
    clause, params = in_range("o.order_date")
    for row in conn.execute(
        f"SELECT o.consignee_id, COUNT(*) AS n, SUM({_SALE_TOTAL_SQL}) AS total FROM orders AS o "
        f"WHERE o.channel = ? AND o.status IN ({', '.join('?' for _ in REVENUE_ELIGIBLE_STATUSES)}){clause} "
        f"GROUP BY o.consignee_id", [CONSIGNMENT_CHANNEL, *REVENUE_ELIGIBLE_STATUSES, *params],
    ):
        sold[row["consignee_id"]] = {"sales_count": row["n"], "sales_total": row["total"]}
    paid: dict[int, dict] = {}
    clause, params = in_range("payment_date")
    for row in conn.execute(
        f"SELECT consignee_id, COUNT(*) AS n, SUM(amount) AS total FROM consignee_payments WHERE 1 = 1{clause} "
        f"GROUP BY consignee_id", params,
    ):
        paid[row["consignee_id"]] = {"payments_count": row["n"], "payments_total": row["total"]}

    rows = []
    for consignee in conn.execute("SELECT id, name, is_active FROM consignees ORDER BY name, id"):
        entry = {
            "consignee_id": consignee["id"], "consignee_name": consignee["name"], "is_active": consignee["is_active"],
            **figures.get(consignee["id"], empty_figures()),
            **sold.get(consignee["id"], {"sales_count": 0, "sales_total": 0}),
            **paid.get(consignee["id"], {"payments_count": 0, "payments_total": 0}),
        }
        quiet = not entry["is_active"] and not any(
            entry[k] for k in ("units_out", "owed", "sales_count", "payments_count"))
        if not quiet:
            rows.append(entry)
    keys = ("units_out", "value_out_cost", "value_out_price", "owed", "sales_count", "sales_total", "payments_count",
            "payments_total")
    return {"consignees": rows, **{key: sum(r[key] for r in rows) for key in keys}}


# ----------------------------------------------------------------------------- hand-over


def _validate_handover(
    conn: sqlite3.Connection,
    consignee_id: int,
    lines: list[dict],
    handover_date: str | None,
    discount_bps: int | None,
    errors: list[AppError] | None,
) -> dict:
    """Check a hand-over and price it. With `errors` None the first refusal is raised; otherwise refusals are collected
    (the preview) and what can still be priced is returned."""

    def problem(exc: AppError) -> None:
        if errors is None:
            raise exc
        errors.append(exc)

    consignee = require_consignee(conn, consignee_id)
    if not consignee["is_active"]:
        problem(ConflictError(
            f"Consignee '{consignee['name']}' is not active",
            code=ErrorCode.CONSIGNEE_INACTIVE,
            details={"consignee_id": consignee["id"], "consignee_name": consignee["name"]},
        ))

    moment, day = now_utc(), today_local(conn)
    try:
        moment, day = _record_day(conn, handover_date, "handover_date")
    except AppError as exc:
        problem(exc)

    bps = consignee["default_discount_bps"]
    if discount_bps is not None:
        try:
            bps = check_bps(discount_bps, "discount_bps")
        except AppError as exc:
            problem(exc)

    if not lines:
        problem(ValidationError("A hand-over must have at least one line", field="lines"))

    prepared: list[dict] = []
    seen: set[int] = set()
    for index, line in enumerate(lines):
        product_id = line["product_id"]
        product = get_product(conn, product_id)
        if product is None:
            problem(NotFoundError(f"Line {index}: product with id {product_id} does not exist"))
            continue
        field = f"lines.{index}"
        if not product["is_active"]:
            problem(ValidationError(
                f"Line {index}: product '{product['name']}' is not active",
                field=f"{field}.product_id",
                code=ErrorCode.PRODUCT_INACTIVE,
                details={"index": index, "product_id": product_id, "product_name": product["name"]},
            ))
        if product_id in seen:
            problem(ConflictError(
                f"Line {index}: product '{product['name']}' is already on this hand-over",
                code=ErrorCode.CONSIGNMENT_DUPLICATE_ITEM,
                details={"index": index, "product_id": product_id},
            ))
            continue
        seen.add(product_id)
        try:
            quantity = line["quantity"]
            check_quantity(quantity, f"{field}.quantity", whole=True, prefix=f"Line {index} ('{product['name']}'): ")
            unit_price = line.get("unit_price")
            if unit_price is None:
                unit_price = default_unit_price(product["retail_price"], bps)
            else:
                check_money(unit_price, f"{field}.unit_price")
                if unit_price < 0:
                    raise ValidationError(f"Line {index}: unit_price must be >= 0", field=f"{field}.unit_price")
            check_money(quantity * unit_price, f"{field}.unit_price")
        except AppError as exc:
            problem(exc)
            continue
        prepared.append({
            "index": index,
            "product_id": product_id,
            "product": product,
            "quantity": quantity,
            "list_unit_price": product["retail_price"],
            "unit_price": unit_price,
        })

    plan = None
    if prepared:
        try:
            plan = plan_takes(
                conn, {line["product_id"]: line["quantity"] for line in prepared}, f"hand-over to '{consignee['name']}'"
            )
        except AppError as exc:
            problem(exc)
    if plan is not None:
        for line in prepared:
            item_plan = plan["made_to_order_plan"].get(line["product_id"])
            if item_plan is None:
                line.update(unit_cost=line["product"]["unit_cost"], made_quantity=0, from_stock=line["quantity"])
            else:
                made = item_plan["to_make"]
                line.update(
                    unit_cost=item_plan["unit_cost_at_time"], made_quantity=int(made), from_stock=int(item_plan["from_stock"])
                )
    return {
        "consignee": consignee, "moment": moment, "day": day, "discount_bps": bps, "lines": prepared, "plan": plan,
    }


def plan_handover(
    conn: sqlite3.Connection,
    consignee_id: int,
    lines: list[dict],
    handover_date: str | None = None,
    discount_bps: int | None = None,
) -> dict:
    """Read-only: what the hand-over would freeze and take, and every rule that refuses it now (`blockers`, empty when it
    may be recorded). Per line: the retail price, the price (default or the typed one), the frozen cost, the units from
    finished stock and the units to make; `materials` lists what the made shortfall consumes. Nothing is written."""
    errors: list[AppError] = []
    ctx = _validate_handover(conn, consignee_id, lines, handover_date, discount_bps, errors)
    plan = ctx["plan"]
    out_lines = []
    for line in ctx["lines"]:
        priced = "unit_cost" in line
        out_lines.append({
            "index": line["index"],
            "product_id": line["product_id"],
            "product_name": line["product"]["name"],
            "made_to_order": line["product"]["made_to_order"],
            "quantity": line["quantity"],
            "list_unit_price": line["list_unit_price"],
            "unit_price": line["unit_price"],
            "unit_cost": line["unit_cost"] if priced else None,
            "from_stock": line["from_stock"] if priced else None,
            "to_make": line["made_quantity"] if priced else None,
            "line_total_price": line["quantity"] * line["unit_price"],
            "line_total_cost": line["quantity"] * line["unit_cost"] if priced and line["unit_cost"] is not None else None,
        })
    materials = []
    if plan is not None:
        for material_id, needed in plan["material_needed"].items():
            material = get_material(conn, material_id)
            materials.append({
                "item_id": material_id, "name": material["name"], "unit": material["unit"], "quantity": needed,
                "unit_cost": plan["material_costs"][material_id], "cost_per": material["cost_per"], "stock": material["current_stock"],
            })
    return {
        "consignee_id": consignee_id,
        "consignee_name": ctx["consignee"]["name"],
        "handover_date": ctx["moment"],
        "handover_day": ctx["day"].isoformat(),
        "discount_bps": ctx["discount_bps"],
        "blockers": [_blocker(exc) for exc in errors],
        "lines": out_lines,
        "materials": materials,
        "total_price": sum(line["line_total_price"] for line in out_lines),
        "total_cost": sum(line["line_total_cost"] or 0 for line in out_lines),
    }


@audited()
@keeps_waiting_stock
def record_handover(
    conn: sqlite3.Connection,
    consignee_id: int,
    lines: list[dict],
    handover_date: str | None = None,
    discount_bps: int | None = None,
    notes: str | None = None,
) -> int:
    """Hand goods to a consignee: the stock leaves the shelf (section 24), nothing reaches the P&L. `lines` are {product_id,
    quantity, unit_price (None = the default price)}, one line per product. Returns the hand-over id."""
    note = _note(notes)
    with transaction(conn):
        ctx = _validate_handover(conn, consignee_id, lines, handover_date, discount_bps, None)
        # the counter row is created with the first hand-over (migration 017 changes no existing table's rows)
        conn.execute("INSERT OR IGNORE INTO counters (name, value) VALUES ('CON', 0)")
        number = f"CON-{next_counter(conn, 'CON'):06d}"
        consignment_id = conn.execute(
            """
            INSERT INTO consignments (consignment_number, consignee_id, handover_date, discount_bps, notes)
            VALUES (?, ?, ?, ?, ?)
            """,
            (number, consignee_id, ctx["moment"], ctx["discount_bps"], note),
        ).lastrowid
        for line in ctx["lines"]:
            conn.execute(
                """
                INSERT INTO consignment_lines
                    (consignment_id, product_id, quantity, list_unit_price, unit_price, unit_cost, made_quantity)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (consignment_id, line["product_id"], line["quantity"], line["list_unit_price"], line["unit_price"],
                 line["unit_cost"], line["made_quantity"]),
            )
        write_takes(conn, ctx["lines"], ctx["plan"], "reference_consignment_id", consignment_id)
    return consignment_id


# ----------------------------------------------------------------------------- activity of a hand-over


def _activity(conn: sqlite3.Connection, consignment_id: int) -> dict:
    """The returns and active sales of a hand-over: counts and the first day either happened (local, None if none)."""
    returns = conn.execute(
        """
        SELECT r.return_date FROM consignment_returns AS r JOIN consignment_lines AS l ON l.id = r.consignment_line_id
        WHERE l.consignment_id = ?
        """,
        (consignment_id,),
    ).fetchall()
    sales = conn.execute(
        f"""
        SELECT DISTINCT o.id, o.order_date FROM order_items AS oi
        JOIN consignment_lines AS l ON l.id = oi.consignment_line_id
        JOIN orders AS o ON o.id = oi.order_id
        WHERE l.consignment_id = ? AND {_ACTIVE_SALE}
        """,
        (consignment_id,),
    ).fetchall()
    days = [local_day(r[0], conn) for r in returns] + [local_day(r["order_date"], conn) for r in sales]
    return {
        "returns": len(returns),
        "sales": len(sales),
        "first_activity_date": min(days).isoformat() if days else None,
    }


def _has_activity(consignment_id: int, activity: dict) -> ConflictError:
    return ConflictError(
        "The hand-over already has returns or sales",
        code=ErrorCode.CONSIGNMENT_HAS_ACTIVITY,
        details={"consignment_id": consignment_id, **activity},
    )


def _already_cancelled(row: dict) -> ConflictError:
    return ConflictError(
        f"Consignment {row['consignment_number']} is already cancelled",
        code=ErrorCode.CONSIGNMENT_ALREADY_CANCELLED,
        details={"consignment_id": row["id"], "cancelled_at": row["cancelled_at"]},
    )


# ----------------------------------------------------------------------------- edit


@audited()
def update_handover(conn: sqlite3.Connection, consignment_id: int, **fields) -> None:
    """Change a hand-over's day, note or a line's price (`handover_date`, `notes`, `lines` [{line_id, unit_price}]). No stock,
    cost or P&L moves. Refused (409): cancelled; a day after the first return or sale, or the price of a line with an
    active sale (CONSIGNMENT_HAS_ACTIVITY); a line of another hand-over (CONSIGNMENT_LINE_MISMATCH)."""
    unknown = set(fields) - {"handover_date", "notes", "lines"}
    if unknown:
        raise ValidationError(f"Unknown field '{sorted(unknown)[0]}'", field=sorted(unknown)[0])
    with transaction(conn):
        row = _handover_row(conn, consignment_id)
        if row["status"] == "CANCELLED":
            raise _already_cancelled(row)
        updates: dict = {}
        if "handover_date" in fields:
            value = fields["handover_date"]
            if value is None:
                raise ValidationError("handover_date cannot be cleared", field="handover_date")
            _, day = _record_day(conn, value, "handover_date")
            if day != local_day(row["handover_date"], conn):
                activity = _activity(conn, consignment_id)
                first = activity["first_activity_date"]
                if first is not None and day.isoformat() > first:
                    raise _has_activity(consignment_id, activity)
                updates["handover_date"] = move_to_local_day(row["handover_date"], day, conn)
        if "notes" in fields:
            updates["notes"] = _note(fields["notes"])
        price_updates: list[tuple[int, int]] = []
        if "lines" in fields:
            own = {line["id"]: line for line in _line_rows(conn, consignment_id)}
            seen: set[int] = set()
            for index, entry in enumerate(fields["lines"] or []):
                line = own.get(entry["line_id"])
                if line is None:
                    raise ConflictError(
                        f"Line {entry['line_id']} is not a line of this hand-over",
                        code=ErrorCode.CONSIGNMENT_LINE_MISMATCH,
                        details={"index": index, "consignment_line_id": entry["line_id"]},
                    )
                if entry["line_id"] in seen:
                    raise ConflictError(
                        f"Line {entry['line_id']} is listed twice",
                        code=ErrorCode.CONSIGNMENT_DUPLICATE_ITEM,
                        details={"index": index, "product_id": line["product_id"]},
                    )
                seen.add(entry["line_id"])
                price = entry["unit_price"]
                check_money(price, f"lines.{index}.unit_price")
                if price < 0:
                    raise ValidationError("unit_price must be >= 0", field=f"lines.{index}.unit_price")
                check_money(line["quantity"] * price, f"lines.{index}.unit_price")
                if price == line["unit_price"]:
                    continue
                if line["sold"] > 0:
                    raise _has_activity(consignment_id, _activity(conn, consignment_id))
                price_updates.append((entry["line_id"], price))
        if updates:
            sets = ", ".join(f"{column} = ?" for column in updates)
            conn.execute(f"UPDATE consignments SET {sets} WHERE id = ?", [*updates.values(), consignment_id])
        for line_id, price in price_updates:
            conn.execute("UPDATE consignment_lines SET unit_price = ? WHERE id = ?", (price, line_id))


# ----------------------------------------------------------------------------- cancel


def _handover_movements(conn: sqlite3.Connection, consignment_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT id, item_type, item_id, quantity_change, reason, unit_cost_at_time
        FROM stock_movements WHERE reference_consignment_id = ? AND quantity_change < 0 ORDER BY id
        """,
        (consignment_id,),
    ).fetchall()


def _refuse_stocktake_after(conn: sqlite3.Connection, row: dict, movements: list[sqlite3.Row]) -> None:
    """A stocktake after the hand-over that counted an item it took out already shows the shelf without it: putting the
    stock back would count it twice (the rule of section 20)."""
    if not movements:
        return
    point = min(m["id"] for m in movements)
    for item_type, item_id in sorted({(m["item_type"], m["item_id"]) for m in movements}):
        found = stocktake_after(conn, point, {(item_type, item_id)})
        if found is None:
            continue
        table = "products" if item_type == "PRODUCT" else "materials"
        name = conn.execute(f"SELECT name FROM {table} WHERE id = ?", (item_id,)).fetchone()["name"]
        raise ConflictError(
            f"A stocktake counted '{name}' after hand-over {row['consignment_number']}",
            code=ErrorCode.STOCKTAKE_AFTER_HANDOVER,
            details={
                "consignment_id": row["id"], "item_type": item_type, "item_id": item_id, "item_name": name,
                "stocktake_date": local_day(found["movement_date"], conn).isoformat(),
            },
        )


def _cancel_checks(conn: sqlite3.Connection, row: dict, movements: list[sqlite3.Row]):
    def already() -> None:
        if row["status"] == "CANCELLED":
            raise _already_cancelled(row)

    def activity() -> None:
        found = _activity(conn, row["id"])
        if found["returns"] or found["sales"]:
            raise _has_activity(row["id"], found)

    def stocktake() -> None:
        _refuse_stocktake_after(conn, row, movements)

    return (already, activity, stocktake)


def _plan_cancel_items(conn: sqlite3.Connection, movements: list[sqlite3.Row]) -> tuple[list[dict], list[dict]]:
    """(products, materials) the cancel puts back, each with its unit cost before and after (frozen costs, weighted average)."""
    groups: dict[tuple, dict] = {}
    for m in movements:
        group = groups.setdefault((m["item_type"], m["item_id"]), {"movements": [], "reasons": {}})
        quantity = -exact_quantity(m["quantity_change"])
        group["movements"].append({"id": m["id"], "quantity": abs(m["quantity_change"]), "frozen": m["unit_cost_at_time"]})
        group["reasons"][m["reason"]] = group["reasons"].get(m["reason"], Fraction(0)) + quantity
    products, materials = [], []
    for (item_type, item_id), group in groups.items():
        table = "products" if item_type == "PRODUCT" else "materials"
        columns = "name, current_stock, unit_cost" + (", unit, cost_per" if item_type == "MATERIAL" else "")
        item = conn.execute(f"SELECT {columns} FROM {table} WHERE id = ?", (item_id,)).fetchone()
        is_material = item_type == "MATERIAL"
        lots = [(exact_quantity(m["quantity"]), m["frozen"]) for m in group["movements"]]
        total = sum(group["reasons"].values(), Fraction(0))
        entry = {
            "item_id": item_id,
            "name": item["name"],
            "quantity": int(total) if not is_material else float(total),
            "unit_cost_before": item["unit_cost"],
            "unit_cost_after": cost_after_return(item["current_stock"], item["unit_cost"], lots, is_material),
            "movements": group["movements"],
        }
        if is_material:
            entry["unit"] = item["unit"]
            entry["cost_per"] = item["cost_per"]
            materials.append(entry)
        else:
            products.append(entry)
    return products, materials


def plan_cancel_handover(conn: sqlite3.Connection, consignment_id: int) -> dict:
    """Read-only: what cancelling the hand-over puts back (products, materials, with each unit cost before and after) and
    every rule that refuses it now (`blockers`, empty when it may be cancelled)."""
    row = _handover_row(conn, consignment_id)
    movements = _handover_movements(conn, consignment_id)
    blockers = []
    for check in _cancel_checks(conn, row, movements):
        try:
            check()
        except AppError as exc:
            blockers.append(_blocker(exc))
    products, materials = _plan_cancel_items(conn, movements) if row["status"] == "ACTIVE" else ([], [])
    public = lambda e: {k: v for k, v in e.items() if k != "movements"}  # noqa: E731
    return {
        "consignment_id": consignment_id,
        "consignment_number": row["consignment_number"],
        "status": row["status"],
        "blockers": blockers,
        "products": [public(p) for p in products],
        "materials": [public(m) for m in materials],
    }


@audited()
def cancel_handover(conn: sqlite3.Connection, consignment_id: int, reason: str) -> None:
    """Cancel a hand-over entered by mistake: every movement it made is reversed as a RETURN at its frozen cost (weighted
    average into the item's cost), the hand-over keeps its lines and number and holds nothing out. Refusals: see the
    module docstring; a blank reason is 422 VOID_REASON_REQUIRED."""
    text = clean_reason(reason)
    with transaction(conn):
        row = _handover_row(conn, consignment_id)
        movements = _handover_movements(conn, consignment_id)
        for check in _cancel_checks(conn, row, movements):
            check()
        products, materials = _plan_cancel_items(conn, movements)
        note = f"{CANCEL_NOTE_PREFIX} {row['consignment_number']} — {text}"
        for item_type, items in (("PRODUCT", products), ("MATERIAL", materials)):
            table = "products" if item_type == "PRODUCT" else "materials"
            for item in items:
                for movement in item["movements"]:
                    conn.execute(
                        f"UPDATE {table} SET current_stock = current_stock + ? WHERE id = ?",
                        (movement["quantity"], item["item_id"]),
                    )
                    conn.execute(
                        """
                        INSERT INTO stock_movements
                            (item_type, item_id, quantity_change, reason, reference_consignment_id, notes, unit_cost_at_time)
                        VALUES (?, ?, ?, 'RETURN', ?, ?, ?)
                        """,
                        (item_type, item["item_id"], movement["quantity"], consignment_id, note, movement["frozen"]),
                    )
                if item["unit_cost_after"] != item["unit_cost_before"]:
                    conn.execute(
                        f"UPDATE {table} SET unit_cost = ? WHERE id = ?", (item["unit_cost_after"], item["item_id"])
                    )
        conn.execute(
            "UPDATE consignments SET status = 'CANCELLED', cancel_reason = ?, cancelled_at = ? WHERE id = ?",
            (text, now_utc(), consignment_id),
        )


# ----------------------------------------------------------------------------- returns


def _validate_return(
    conn: sqlite3.Connection,
    consignee_id: int,
    lines: list[dict],
    return_date: str | None,
    errors: list[AppError] | None,
) -> dict:
    def problem(exc: AppError) -> None:
        if errors is None:
            raise exc
        errors.append(exc)

    consignee = require_consignee(conn, consignee_id)
    moment, day = now_utc(), today_local(conn)
    try:
        moment, day = _record_day(conn, return_date, "return_date")
    except AppError as exc:
        problem(exc)
    if not lines:
        problem(ValidationError("A return must have at least one line", field="lines"))

    prepared: list[dict] = []
    seen: set[int] = set()
    for index, entry in enumerate(lines):
        line_id = entry["consignment_line_id"]
        row = conn.execute(
            f"""
            SELECT l.*, c.consignee_id, c.consignment_number, c.handover_date, c.status AS consignment_status,
                   p.name AS product_name, {_SOLD_SQL} AS sold, {_RETURNED_SQL} AS returned
            FROM consignment_lines AS l
            JOIN consignments AS c ON c.id = l.consignment_id
            JOIN products AS p ON p.id = l.product_id
            WHERE l.id = ?
            """,
            (line_id,),
        ).fetchone()
        if row is None or row["consignee_id"] != consignee_id or row["consignment_status"] != "ACTIVE":
            problem(ConflictError(
                f"Line {line_id} is not a line of an active hand-over of this consignee",
                code=ErrorCode.CONSIGNMENT_LINE_MISMATCH,
                details={"index": index, "consignment_line_id": line_id},
            ))
            continue
        if line_id in seen:
            problem(ConflictError(
                f"Line {line_id} is listed twice",
                code=ErrorCode.CONSIGNMENT_DUPLICATE_ITEM,
                details={"index": index, "product_id": row["product_id"]},
            ))
            continue
        seen.add(line_id)
        field = f"lines.{index}.quantity"
        try:
            check_quantity(entry["quantity"], field, whole=True, prefix=f"Line {index} ('{row['product_name']}'): ")
        except AppError as exc:
            problem(exc)
            continue
        handover_day = local_day(row["handover_date"], conn)
        if day < handover_day:
            problem(ValidationError(
                f"return_date {day.isoformat()} is before the hand-over day {handover_day.isoformat()}",
                field="return_date",
                code=ErrorCode.CONSIGNMENT_DATE_BEFORE_HANDOVER,
                details={
                    "index": index, "consignment_id": row["consignment_id"],
                    "handover_date": handover_day.isoformat(), "date": day.isoformat(),
                },
            ))
        out = row["quantity"] - row["sold"] - row["returned"]
        if entry["quantity"] > out:
            problem(ConflictError(
                f"Line {index}: {entry['quantity']} units requested, {out} still out",
                code=ErrorCode.CONSIGNMENT_QUANTITY_EXCEEDS_OUT,
                details={
                    "index": index, "consignment_line_id": line_id, "product_id": row["product_id"],
                    "product_name": row["product_name"], "out": out, "requested": entry["quantity"],
                },
            ))
        prepared.append({
            "index": index, "line_id": line_id, "product_id": row["product_id"], "product_name": row["product_name"],
            "consignment_id": row["consignment_id"], "consignment_number": row["consignment_number"],
            "quantity": entry["quantity"], "unit_cost": row["unit_cost"], "out": out,
        })

    # Each line's effect on its product, in order: the stock grows, the cost blends at the line's frozen cost.
    simulated: dict[int, list] = {}
    for line in prepared:
        if line["product_id"] not in simulated:
            product = get_product(conn, line["product_id"])
            simulated[line["product_id"]] = [product["current_stock"], product["unit_cost"]]
        stock, cost = simulated[line["product_id"]]
        after = cost_after_return(stock, cost, [(Fraction(line["quantity"]), line["unit_cost"])], False)
        line.update(stock_before=stock, stock_after=stock + line["quantity"], unit_cost_before=cost, unit_cost_after=after)
        simulated[line["product_id"]] = [stock + line["quantity"], after]
    return {"consignee": consignee, "moment": moment, "day": day, "lines": prepared}


def plan_consignment_return(
    conn: sqlite3.Connection, consignee_id: int, lines: list[dict], return_date: str | None = None
) -> dict:
    """Read-only: what the return puts back (per line: units, units still out, the product's stock and unit cost before and
    after) and every rule that refuses it now (`blockers`)."""
    errors: list[AppError] = []
    ctx = _validate_return(conn, consignee_id, lines, return_date, errors)
    keep = ("index", "line_id", "product_id", "product_name", "consignment_id", "consignment_number", "quantity", "out",
            "unit_cost", "stock_before", "stock_after", "unit_cost_before", "unit_cost_after")
    return {
        "consignee_id": consignee_id,
        "consignee_name": ctx["consignee"]["name"],
        "return_date": ctx["moment"],
        "return_day": ctx["day"].isoformat(),
        "blockers": [_blocker(exc) for exc in errors],
        "lines": [{k: line[k] for k in keep} for line in ctx["lines"]],
    }


@audited()
def record_consignment_return(
    conn: sqlite3.Connection,
    consignee_id: int,
    lines: list[dict],
    return_date: str | None = None,
    notes: str | None = None,
) -> list[int]:
    """Take unsold goods back into stock: `lines` are {consignment_line_id, quantity}. Each unit returns at the line's frozen
    cost (RETURN movement naming the hand-over), the product's cost blending by weighted average; a made unit comes back as
    a finished one. No P&L effect. Returns the new return ids."""
    note_text = _note(notes)
    with transaction(conn):
        ctx = _validate_return(conn, consignee_id, lines, return_date, None)
        ids = []
        for line in ctx["lines"]:
            movement_note = f"{RETURN_NOTE_PREFIX} {line['consignment_number']}" + (f" — {note_text}" if note_text else "")
            conn.execute(
                "UPDATE products SET current_stock = current_stock + ? WHERE id = ?", (line["quantity"], line["product_id"])
            )
            movement_id = conn.execute(
                """
                INSERT INTO stock_movements
                    (item_type, item_id, quantity_change, reason, reference_consignment_id, notes, unit_cost_at_time)
                VALUES ('PRODUCT', ?, ?, 'RETURN', ?, ?, ?)
                """,
                (line["product_id"], line["quantity"], line["consignment_id"], movement_note, line["unit_cost"]),
            ).lastrowid
            if line["unit_cost_after"] != line["unit_cost_before"]:
                conn.execute(
                    "UPDATE products SET unit_cost = ? WHERE id = ?", (line["unit_cost_after"], line["product_id"])
                )
            ids.append(conn.execute(
                """
                INSERT INTO consignment_returns (consignment_line_id, return_date, quantity, stock_movement_id, notes)
                VALUES (?, ?, ?, ?, ?)
                """,
                (line["line_id"], ctx["moment"], line["quantity"], movement_id, note_text),
            ).lastrowid)
    return ids


# ----------------------------------------------------------------------------- sold records


def _validate_sale(
    conn: sqlite3.Connection,
    consignee_id: int,
    lines: list[dict],
    sale_date: str | None,
    errors: list[AppError] | None,
) -> dict:
    def problem(exc: AppError) -> None:
        if errors is None:
            raise exc
        errors.append(exc)

    consignee = require_consignee(conn, consignee_id)
    moment, day = now_utc(), today_local(conn)
    try:
        moment, day = _record_day(conn, sale_date, "sale_date", normalize_sale_date)
        refuse_closed_day(conn, day)
    except AppError as exc:
        problem(exc)
    if not lines:
        problem(ValidationError("A sale must have at least one line", field="lines"))

    prepared: list[dict] = []
    seen: set[int] = set()
    for index, entry in enumerate(lines):
        line_id = entry["consignment_line_id"]
        row = conn.execute(
            f"""
            SELECT l.*, c.consignee_id, c.consignment_number, c.handover_date, c.status AS consignment_status,
                   p.name AS product_name, {_SOLD_SQL} AS sold, {_RETURNED_SQL} AS returned
            FROM consignment_lines AS l
            JOIN consignments AS c ON c.id = l.consignment_id
            JOIN products AS p ON p.id = l.product_id
            WHERE l.id = ?
            """,
            (line_id,),
        ).fetchone()
        if row is None or row["consignee_id"] != consignee_id or row["consignment_status"] != "ACTIVE":
            problem(ConflictError(
                f"Line {line_id} is not a line of an active hand-over of this consignee",
                code=ErrorCode.CONSIGNMENT_LINE_MISMATCH,
                details={"index": index, "consignment_line_id": line_id},
            ))
            continue
        if line_id in seen:
            problem(ConflictError(
                f"Line {line_id} is listed twice",
                code=ErrorCode.CONSIGNMENT_DUPLICATE_ITEM,
                details={"index": index, "product_id": row["product_id"]},
            ))
            continue
        seen.add(line_id)
        quantity = entry["quantity"]
        try:
            check_quantity(quantity, f"lines.{index}.quantity", whole=True, prefix=f"Line {index} ('{row['product_name']}'): ")
        except AppError as exc:
            problem(exc)
            continue
        handover_day = local_day(row["handover_date"], conn)
        if day < handover_day:
            problem(ValidationError(
                f"sale_date {day.isoformat()} is before the hand-over day {handover_day.isoformat()}",
                field="sale_date",
                code=ErrorCode.CONSIGNMENT_DATE_BEFORE_HANDOVER,
                details={
                    "index": index, "consignment_id": row["consignment_id"],
                    "handover_date": handover_day.isoformat(), "date": day.isoformat(),
                },
            ))
        out = row["quantity"] - row["sold"] - row["returned"]
        if quantity > out:
            problem(ConflictError(
                f"Line {index}: {quantity} units reported sold, {out} still out",
                code=ErrorCode.CONSIGNMENT_QUANTITY_EXCEEDS_OUT,
                details={
                    "index": index, "consignment_line_id": line_id, "product_id": row["product_id"],
                    "product_name": row["product_name"], "out": out, "requested": quantity,
                },
            ))
        # what the customer-style line shows: retail at the hand-over, the discount down to the fixed price; a fixed price
        # above retail is its own list price with no discount, so revenue is always quantity x the fixed price
        list_unit = max(row["list_unit_price"], row["unit_price"])
        try:
            list_price = check_money(quantity * list_unit, f"lines.{index}.quantity")
            discount = check_money(quantity * (list_unit - row["unit_price"]), f"lines.{index}.quantity")
        except AppError as exc:
            problem(exc)
            continue
        prepared.append({
            "index": index, "line_id": line_id, "product_id": row["product_id"], "product_name": row["product_name"],
            "consignment_id": row["consignment_id"], "consignment_number": row["consignment_number"],
            "quantity": quantity, "out": out, "unit_price": row["unit_price"], "unit_cost": row["unit_cost"],
            "list_price": list_price, "discount_amount": discount,
            "line_total": list_price - discount, "line_cost": quantity * row["unit_cost"],
        })
    revenue = sum(line["line_total"] for line in prepared)
    try:
        check_money(revenue, "lines")
    except AppError as exc:
        problem(exc)
    return {
        "consignee": consignee, "moment": moment, "day": day, "lines": prepared,
        "revenue": revenue, "cogs": sum(line["line_cost"] for line in prepared),
    }


def plan_consignment_sale(
    conn: sqlite3.Connection, consignee_id: int, lines: list[dict], sale_date: str | None = None
) -> dict:
    """Read-only: the revenue, COGS and profit the sale would book and every rule that refuses it now (`blockers`)."""
    errors: list[AppError] = []
    ctx = _validate_sale(conn, consignee_id, lines, sale_date, errors)
    keep = ("index", "line_id", "product_id", "product_name", "consignment_id", "consignment_number", "quantity", "out",
            "unit_price", "unit_cost", "line_total", "line_cost")
    return {
        "consignee_id": consignee_id,
        "consignee_name": ctx["consignee"]["name"],
        "sale_date": ctx["moment"],
        "sale_day": ctx["day"].isoformat(),
        "blockers": [_blocker(exc) for exc in errors],
        "lines": [{k: line[k] for k in keep} for line in ctx["lines"]],
        "revenue": ctx["revenue"],
        "cogs": ctx["cogs"],
        "profit": ctx["revenue"] - ctx["cogs"],
    }


@audited()
def record_consignment_sale(
    conn: sqlite3.Connection,
    consignee_id: int,
    lines: list[dict],
    sale_date: str | None = None,
    notes: str | None = None,
) -> int:
    """Record what the consignee sold: `lines` are {consignment_line_id, quantity}. One PENDING order with channel CONSIGNMENT
    (an INV number, the consignee's name as customer) whose items carry the hand-over lines' frozen price and cost. Revenue and
    COGS reach the P&L on the sale day; no stock moves; the consignee owes the total. Refused: a line that is not the
    consignee's own active hand-over line, more than is out, a day before the hand-over or in the future, a closed day
    (PERIOD_CLOSED). Returns the order id."""
    note_text = _note(notes)
    with transaction(conn):
        ctx = _validate_sale(conn, consignee_id, lines, sale_date, None)
        order_id = conn.execute(
            """
            INSERT INTO orders (invoice_number, order_date, ordered_at, status, channel, customer_name, notes, stock_committed,
                                consignee_id)
            VALUES (?, ?, ?, 'PENDING', ?, ?, ?, 1, ?)
            """,
            (f"INV-{next_counter(conn, 'INV'):06d}", ctx["moment"], ctx["moment"], CONSIGNMENT_CHANNEL,
             ctx["consignee"]["name"], note_text, consignee_id),
        ).lastrowid
        for line in ctx["lines"]:
            conn.execute(
                """
                INSERT INTO order_items (order_id, product_id, quantity, list_price, discount_amount, unit_price,
                                         unit_cost_at_time, consignment_line_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (order_id, line["product_id"], line["quantity"], line["list_price"], line["discount_amount"],
                 line["line_total"] // line["quantity"], line["unit_cost"], line["line_id"]),
            )
    return order_id
