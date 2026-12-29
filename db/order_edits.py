"""Order edit in place («ویرایش سفارش», docs/accounting-rules.md section 20, "Light edit" and "Edit: lines and kit"):
fields, lines, quantities and the packaging kit of an order change without a void and a new sale, and the invoice number
stays; `order_voids.correct_order` is no longer needed for a wrong product or quantity. No settlement row is written.

Fields (`EDITABLE_FIELDS`):
- items (money): the full list of lines as {product_id, quantity, unit_price, discount_amount, discount_reason or
  discount_reason_id}, at least one, one per product (ORDER_DUPLICATE_ITEM). A quantity may change, a product may be added or removed; the stock and
  the line's frozen cost follow `order_edit_lines` (units back at their lot costs, units taken at today's cost; refused
  with RECIPE_CHANGED_SINCE_SALE, PRODUCT_INACTIVE, PRODUCT_NO_UNIT_COST, PRODUCT_NO_RECIPE, INSUFFICIENT_STOCK).
  list_price = quantity × unit_price; revenue, customer_total and the fee (recomputed unless transaction_fee is given)
  follow. Unchanged lines never move.
- packaging_kit_id (money): a kit id or None. The order's open PACKAGING lots come back and the new kit is taken, in
  the same `StockPlan` as the lines (`order_edit_stock`: stock, costs, counted items, packaging_cost); refused with
  INSUFFICIENT_STOCK when a material is short, PACKAGING_KIT_INACTIVE / PACKAGING_KIT_NOT_FOUND for the kit.
- order_discount (money): {amount | percent_bps, reason_id | reason} or None (no discount), section 7. When the lines
  change and it is not sent, a percent is computed again from the new lines and an amount stays; the lines' shares are
  allocated again either way (`order_discount.plan_order_discount`). More than the lines: ORDER_DISCOUNT_TOO_LARGE.
- money/date: order_date (a local day; a new day is stored as a sale of that day: now for today, else 23:59:59 local,
  `timeutil.day_sale_moment`), payment_method_id (active, never None),
  transaction_fee (only with payment_method_id, shipping_charge, order_discount or items: keeps a hand fee), paid_date,
  shipping_charge, postage_cost. A method, shipping, line price or order discount change recomputes the fee from the method's current
  rule unless
  transaction_fee is given; a method or paid_date change on a paid order recomputes expected_settlement_date and
  the paid Jalali month (`orders._paid_fields`). A paid order with no paid_date (a legacy order) that gets a
  method takes the local day of its order_date, as `record_order` does.
- text: payment_reference, customer_name, customer_phone, customer_city, customer_province, notes (stripped; blank = None).

Refused (conflicts, in this order; `plan_order_edit` lists them all as `blockers`):
- ORDER_ALREADY_VOIDED: any field of a VOIDED order.
- ORDER_EDIT_NOT_ALLOWED: a money/date field of an order that is not PENDING/PAID/COMPLETED and committed
  (DRAFT, CANCELLED, REFUNDED).
- ORDER_NOT_PAID: paid_date on an order that is not PAID/COMPLETED.
- ORDER_ALREADY_SETTLED: a money/date field of a settled order, except postage_cost (it is not in the settlement).
- PERIOD_CLOSED: a money/date field when the order's old or new local day is closed (section 11).
- MONTH_ALREADY_SETTLED: a new paid day or method lands in a month its DAY_OF_NEXT_MONTH method already settled.
- The refusals of a line (RECIPE_CHANGED_SINCE_SALE 409; PRODUCT_INACTIVE, PRODUCT_NO_UNIT_COST, PRODUCT_NO_RECIPE 422), one blocker each.
- INSUFFICIENT_STOCK: lines and kit need more of a product or material than there is, counting what the same edit gives back (counted items do not move, so never).
Input errors (an unknown field, a wrong type, a negative amount, DATE_IN_FUTURE, PAYMENT_METHOD_REQUIRED,
PAYMENT_METHOD_INACTIVE) are raised at once, by the preview too. A value equal to the stored one is no change.
`edit_order` is one audited operation (one op_id; the triggers log each changed column before and after)."""

import sqlite3
from datetime import date

from db.audit import audited
from db.connection import transaction
from db.costing import check_money, check_quantity
from db.errors import AppError, ConflictError, ErrorCode, NotFoundError, ValidationError
from db.awaiting import is_awaiting
from db.discount_reasons import reason_names
from db.order_discount import (
    COLUMNS as ORDER_DISCOUNT_COLUMNS,
    as_request,
    clean_order_discount,
    discount_view,
    plan_order_discount,
    stored_discount,
)
from db.order_voids import return_to_waiting
from db.waiting_stock import keeps_waiting_stock
from db.order_edit_awaiting import plan_lines_awaiting
from db.order_edit_lines import plan_lines
from db.order_edit_stock import StockPlan, apply_stock, packaging_cost, register_kit_change, register_kit_takes
from db.orders import (
    REVENUE_ELIGIBLE_STATUSES,
    VOIDED,
    _check_month_open,
    _fetch_order_items,
    _paid_fields,
    _parse_paid_date,
    _resolve_packaging_kit_id,
    compute_order_profit,
    compute_order_revenue,
    _require_reason_to_wait,
    refuse_awaiting_order,
    refuse_consignment_order,
    replaced_by_order_id,
)
from db.payment_methods import PAID_STATUSES, compute_fee, get_payment_method
from db.period_lock import refuse_closed_day
from db.timeutil import day_sale_moment, local_day, parse_calendar_date, refuse_future_day

TEXT_FIELDS = ("payment_reference", "customer_name", "customer_phone", "customer_city", "customer_province", "notes")
MONEY_DATE_FIELDS = (
    "order_date", "payment_method_id", "transaction_fee", "paid_date", "shipping_charge", "postage_cost",
    "items", "packaging_kit_id", "order_discount",
)
EDITABLE_FIELDS = (
    "order_date", "payment_method_id", "transaction_fee", "payment_reference", "paid_date",
    "shipping_charge", "postage_cost", "customer_name", "customer_phone", "customer_city", "customer_province", "notes",
    "items", "packaging_kit_id",
    "order_discount",
)
# The fields whose change recomputes the fee (and so may come with a hand transaction_fee).
_FEE_FIELDS = ("payment_method_id", "shipping_charge", "items", "order_discount")
# Money/date fields a settled order may still change: they are not part of the settlement.
SETTLED_EDITABLE = ("postage_cost",)
MAX_TEXT_LENGTH = 500
# A changed column -> the field it is reported under.
_COLUMN_FIELD = {
    "expected_settlement_date": "paid_date", "paid_jalali_year": "paid_date", "paid_jalali_month": "paid_date",
    "packaging_cost": "packaging_kit_id",
    **{column: "order_discount" for column in ORDER_DISCOUNT_COLUMNS},
}


def _order_row(conn: sqlite3.Connection, order_id: int) -> sqlite3.Row:
    order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    if order is None:
        raise NotFoundError(f"Order with id {order_id} does not exist")
    return order


# ----------------------------------------------------------------- input


def _int(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(f"{field} must be an integer", field=field)
    return value


def _amount(value, field: str) -> int:
    check_money(_int(value, field), field)
    if value < 0:
        raise ValidationError(f"{field} must be >= 0, got {value}", field=field)
    return value


def _text(value, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValidationError(f"{field} must be text", field=field)
    text = value.strip()
    if len(text) > MAX_TEXT_LENGTH:
        raise ValidationError(f"{field} must be at most {MAX_TEXT_LENGTH} characters", field=field)
    return text or None


def _day(conn: sqlite3.Connection, value, field: str) -> date:
    if not isinstance(value, str):
        raise ValidationError(f"{field} must be a 'YYYY-MM-DD' day", field=field)
    try:
        day = parse_calendar_date(value)
    except ValidationError as exc:
        raise ValidationError(str(exc), field=field) from None
    refuse_future_day(conn, day, field)
    return day


def _clean(conn: sqlite3.Connection, changes: dict) -> dict:
    """The requested values, checked one by one (an input error raises)."""
    unknown = [key for key in changes if key not in EDITABLE_FIELDS]
    if unknown:
        raise ValidationError(f"Cannot edit: {', '.join(unknown)}", field=unknown[0])
    if not changes:
        raise ValidationError("Nothing to edit", field="order")
    if "transaction_fee" in changes and not set(_FEE_FIELDS) & changes.keys():
        raise ValidationError(
            "transaction_fee is only edited with payment_method_id, shipping_charge, order_discount or items", field="transaction_fee"
        )
    clean: dict = {}
    for key, value in changes.items():
        if key == "items":
            clean[key] = _clean_items(value)
        elif key == "order_discount":
            clean[key] = clean_order_discount(value)
        elif key == "packaging_kit_id":
            clean[key] = None if value is None else _int(value, key)
        elif key in TEXT_FIELDS:
            clean[key] = _text(value, key)
        elif key in ("shipping_charge", "postage_cost", "transaction_fee"):
            clean[key] = _amount(value, key)
        elif key == "order_date":
            clean[key] = _day(conn, value, key)
        elif key == "paid_date":
            if value is None:
                raise ValidationError("paid_date cannot be cleared", field="paid_date")
            clean[key] = _parse_paid_date(conn, value)
        elif key == "payment_method_id":
            if value is None:
                raise ValidationError(
                    "A payment method is required", field="payment_method_id", code=ErrorCode.PAYMENT_METHOD_REQUIRED
                )
            clean[key] = _int(value, key)
    return clean


def _clean_items(value) -> list[dict]:
    """The lines as sent, each checked (field items.N.<name>); one line per product."""
    if not isinstance(value, (list, tuple)) or not value:
        raise ValidationError("An order must have at least one item", field="items")
    lines, seen = [], {}
    for index, line in enumerate(value):
        if not isinstance(line, dict):
            raise ValidationError("Each item must be an object", field=f"items.{index}")
        unknown = [key for key in line if key not in ("product_id", "quantity", "unit_price", "discount_amount", "discount_reason",
                                                      "discount_reason_id")]
        if unknown:
            raise ValidationError(f"Cannot edit: {', '.join(unknown)}", field=f"items.{index}.{unknown[0]}")
        product_id = _int(line.get("product_id"), f"items.{index}.product_id")
        if product_id in seen:
            raise ValidationError(
                f"Product {product_id} is on two lines; an order has one line per product",
                field=f"items.{index}.product_id",
                code=ErrorCode.ORDER_DUPLICATE_ITEM,
                details={"index": index, "product_id": product_id},
            )
        seen[product_id] = index
        quantity = line.get("quantity")
        check_quantity(quantity, f"items.{index}.quantity", whole=True)
        unit_price = _amount(line.get("unit_price"), f"items.{index}.unit_price")
        discount = _amount(line.get("discount_amount", 0), f"items.{index}.discount_amount")
        list_price = check_money(quantity * unit_price, f"items.{index}.unit_price")
        if discount > list_price:
            raise ValidationError(
                f"Item {index}: discount_amount ({discount}) cannot exceed line total ({list_price})",
                field=f"items.{index}.discount_amount",
            )
        lines.append({
            "index": index, "product_id": product_id, "quantity": quantity, "list_price": list_price,
            "discount_amount": discount, "discount_reason": _text(line.get("discount_reason"), f"items.{index}.discount_reason"),
            "discount_reason_id": line.get("discount_reason_id"),
        })
    return lines


def _cogs(items) -> int:
    return sum(item["unit_cost_at_time"] * item["quantity"] for item in items)


# ----------------------------------------------------------------- the plan


def _plan(conn: sqlite3.Connection, order: sqlite3.Row, changes: dict) -> tuple[dict, dict, list]:
    """(new column values, the preview, the refusal checks) for the requested changes."""
    clean = _clean(conn, changes)
    old_day = local_day(order["order_date"], conn)
    columns: dict = {}

    for key in TEXT_FIELDS + ("shipping_charge", "postage_cost"):
        if key in clean and clean[key] != order[key]:
            columns[key] = clean[key]

    new_day = old_day
    if "order_date" in clean and clean["order_date"] != old_day:
        new_day = clean["order_date"]
        columns["order_date"] = day_sale_moment(new_day, conn)
        if "ordered_at" in order.keys() and order["ordered_at"] is not None and order["ordered_at"] == order["order_date"]:
            columns["ordered_at"] = columns["order_date"]  # the sale moment moves with it (never waited, section 25)

    old_method = get_payment_method(conn, order["payment_method_id"]) if order["payment_method_id"] else None
    method = old_method
    if "payment_method_id" in clean and clean["payment_method_id"] != order["payment_method_id"]:
        method = get_payment_method(conn, clean["payment_method_id"])
        if not method["is_active"]:
            raise ValidationError(
                f"Payment method '{method['name']}' is not active",
                field="payment_method_id",
                code=ErrorCode.PAYMENT_METHOD_INACTIVE,
                details={"payment_method_id": method["id"]},
            )
        columns["payment_method_id"] = method["id"]

    items = _fetch_order_items(conn, order["id"])
    new_items, line_plan, stock_result = list(items), None, None
    kit_changed = "packaging_kit_id" in clean and clean["packaging_kit_id"] != order["packaging_kit_id"]
    kit_id = clean.get("packaging_kit_id")
    if kit_changed and kit_id is not None:
        _resolve_packaging_kit_id(conn, {}, kit_id)  # PACKAGING_KIT_NOT_FOUND / PACKAGING_KIT_INACTIVE
    waiting = is_awaiting(order)
    if waiting and ("items" in clean or kit_changed):
        # An order waiting for materials took nothing and froze no cost (section 25): no stock plan, nothing moves.
        if kit_changed:
            columns["packaging_kit_id"] = kit_id
        if "items" in clean:
            line_plan = plan_lines_awaiting(conn, [dict(row) for row in items], clean["items"])
            new_items = line_plan.after
    elif "items" in clean or kit_changed:
        # One stock plan for the lines and the kit: every give-back first, then the takes at the blended costs.
        stock = StockPlan(conn, order)
        if kit_changed:
            register_kit_change(conn, stock, kit_id)
        finish = None
        if "items" in clean:
            line_plan, finish = plan_lines(conn, order, [dict(row) for row in items], clean["items"], stock)
        if finish is not None:
            line_plan = finish()
            new_items = line_plan.after
        if kit_changed:
            register_kit_takes(conn, stock, kit_id)
        stock_result = stock.finish()
        if kit_changed:
            columns["packaging_kit_id"] = kit_id
            cost = packaging_cost(stock_result)
            if cost != order["packaging_cost"]:
                columns["packaging_cost"] = cost
    item_updates = line_plan.changed if line_plan else False

    # The order discount follows the lines: what was asked, else what is stored (a percent is computed again).
    old_discount = stored_discount(order)
    requested_discount = clean["order_discount"] if "order_discount" in clean else as_request(old_discount)
    new_discount, shares = plan_order_discount(conn, new_items, requested_discount, old_discount)
    columns.update({column: value for column, value in new_discount.items() if value != old_discount[column]})
    share_updates = []  # (share, line id) of stored lines whose part of it changes
    for number, (item, share) in enumerate(zip(new_items, shares)):
        if item["order_discount_share"] == share:
            continue
        if line_plan is None:
            new_items[number] = {**dict(item), "order_discount_share": share}
        else:
            item["order_discount_share"] = share  # the row an update or an insert of the plan writes
        if item["id"] is not None:
            share_updates.append((share, item["id"]))

    after = {**dict(order), **columns}
    customer_total = compute_order_revenue(after, new_items)
    check_money(customer_total, "shipping_charge")
    if "transaction_fee" in clean:
        fee = clean["transaction_fee"]
    elif (item_updates or {"payment_method_id", "shipping_charge", "order_discount_amount"} & columns.keys()) and method is not None:
        fee = compute_fee(customer_total, method)
    else:
        fee = order["transaction_fee"]
    if fee != order["transaction_fee"]:
        columns["transaction_fee"] = fee

    paid = order["status"] in PAID_STATUSES
    paid_day = None
    if paid and ("paid_date" in clean or "payment_method_id" in columns):
        paid_day = clean.get("paid_date")
        if paid_day is None:
            paid_day = parse_calendar_date(order["paid_date"]) if order["paid_date"] else new_day
        for key, value in _paid_fields(paid_day, method).items():
            if value != order[key]:
                columns[key] = value
        if not any(key in columns for key in ("paid_date", "expected_settlement_date", "paid_jalali_year")):
            paid_day = None  # nothing of the payment moves: no month to check

    after = {**dict(order), **columns}
    requested = set(clean)
    changed = {_COLUMN_FIELD.get(column, column) for column in columns}
    if item_updates:
        changed.add("items")
    money_date = [key for key in MONEY_DATE_FIELDS if key in changed]
    checks = _checks(
        conn, order, money_date, requested, old_day, new_day, method, paid_day, stock_result,
        line_plan.refusals if line_plan else [],
    )
    shown_cogs = (None, None) if waiting else (_cogs(items), _cogs(new_items))
    shown_profit = (
        (None, None) if waiting
        else (compute_order_profit(order, items), compute_order_profit(after, new_items))
    )

    names = reason_names(conn)

    def _figure(before, value):
        return {"before": before, "after": value}

    preview = {
        "order_id": order["id"],
        "invoice_number": order["invoice_number"],
        "status": order["status"],
        "changes": [
            {
                "field": key,
                "before": old_day.isoformat() if key == "order_date" else order[key],
                "after": new_day.isoformat() if key == "order_date" else columns[key],
            }
            for key in EDITABLE_FIELDS
            if key in columns
        ],
        # its amount, percent and reason, before and after (equal when it does not change; None = no order discount)
        "order_discount": _figure(discount_view(old_discount, names), discount_view(new_discount, names)),
        "figures": {
            "order_day": _figure(old_day.isoformat(), new_day.isoformat()),
            "customer_total": _figure(compute_order_revenue(order, items), customer_total),
            "transaction_fee": _figure(order["transaction_fee"], fee),
            "cogs": _figure(*shown_cogs),
            "packaging_cost": _figure(order["packaging_cost"], after["packaging_cost"]),
            "profit": _figure(*shown_profit),
            "expected_settlement_date": _figure(order["expected_settlement_date"], after["expected_settlement_date"]
            ),
            "paid_date": _figure(order["paid_date"], after["paid_date"]),
            "settlement_amount": _figure(_settlement_amount(order, compute_order_revenue(order, items)),
                _settlement_amount(after, customer_total),
            ),
        },
        "lines": line_plan.views if line_plan else [],
        "stock": stock_result["rows"] if stock_result else [],
    }
    return columns, preview, checks, {"lines": line_plan, "stock": stock_result, "shares": share_updates}


def _settlement_amount(order, customer_total: int) -> int | None:
    """customer_total − fee of an order pending settlement (section 14), else None."""
    if order["payment_method_id"] is None or order["status"] not in PAID_STATUSES or order["settlement_id"] is not None:
        return None
    return customer_total - order["transaction_fee"]


def _checks(conn, order, money_date: list, requested: set, old_day: date, new_day: date, method, paid_day,
            stock_result=None, line_refusals=()):
    """The refusal rules, in the order they are reported."""
    def voided():
        if order["status"] == VOIDED:
            raise ConflictError(
                f"Order #{order['id']} is voided; it can no longer be edited.",
                code=ErrorCode.ORDER_ALREADY_VOIDED,
                details={
                    "order_id": order["id"],
                    "voided_at": order["voided_at"],
                    "replaced_by_order_id": replaced_by_order_id(conn, order["id"]),
                },
            )

    def status():
        # a waiting order (section 25) is a real sale that has not taken its stock: its amounts and dates may be edited
        committed = order["status"] in REVENUE_ELIGIBLE_STATUSES and (order["stock_committed"] or is_awaiting(order))
        if money_date and order["status"] != VOIDED and not committed:
            raise ConflictError(
                f"Order #{order['id']} is {order['status']}: its amounts and dates cannot be edited.",
                code=ErrorCode.ORDER_EDIT_NOT_ALLOWED,
                details={"order_id": order["id"], "status": order["status"], "fields": money_date},
            )

    def postage():
        # the postage is the estimate of the fulfilment day (section 25)
        if "postage_cost" in money_date and is_awaiting(order):
            refuse_awaiting_order(order, "edit_postage")

    def not_paid():
        if "paid_date" in requested and order["status"] not in PAID_STATUSES and order["status"] != VOIDED:
            raise ConflictError(
                f"Order #{order['id']} is {order['status']}, not paid; it has no paid date to change.",
                code=ErrorCode.ORDER_NOT_PAID,
                details={"order_id": order["id"], "status": order["status"]},
            )

    def settled():
        if order["settlement_id"] is not None and any(key not in SETTLED_EDITABLE for key in money_date):
            raise ConflictError(
                f"Order #{order['id']} is part of settlement #{order['settlement_id']}; "
                f"its amounts and dates can no longer change.",
                code=ErrorCode.ORDER_ALREADY_SETTLED,
                details={"order_id": order["id"], "settlement_id": order["settlement_id"]},
            )

    def closed():
        # a waiting order is in no figure, so no closed day protects it
        if money_date and not is_awaiting(order):
            refuse_closed_day(conn, old_day)
            refuse_closed_day(conn, new_day)

    def month():
        if paid_day is not None:
            _check_month_open(conn, method, paid_day)

    def stock():
        if stock_result is not None and stock_result["shortage"] is not None:
            raise stock_result["shortage"]

    def refusal(error):
        def check():
            raise error
        return check

    # One check per refused line, so the preview lists them all; the write raises the first.
    return (voided, status, postage, not_paid, settled, closed, month, *(refusal(e) for e in line_refusals), stock)


def _refuse_consignment_edit(order, changes: dict) -> None:
    """A consignment sale (section 24) takes only the text fields; any other field, even one that would not change, is
    refused (409 CONSIGNMENT_ORDER_LOCKED, action edit), by the preview too."""
    if set(changes) - set(TEXT_FIELDS):
        refuse_consignment_order(order, "edit")


def _blocker(check) -> dict | None:
    try:
        check()
    except AppError as exc:
        return {"code": str(exc.code), "details": exc.details}
    return None


def plan_order_edit(conn: sqlite3.Connection, order_id: int, changes: dict) -> dict:
    """Read-only: what `edit_order(conn, order_id, **changes)` would change (`changes`: each changed field before
    and after; `figures`: the order day, customer total, fee, profit, expected settlement date, paid date and the
    amount pending settlement, before and after) and every rule that refuses it now (`blockers`, empty when it may be
    saved). Input errors raise, as the edit would."""
    order = _order_row(conn, order_id)
    _refuse_consignment_edit(order, changes)
    _, preview, checks, _ = _plan(conn, order, changes)
    preview["blockers"] = [b for b in (_blocker(check) for check in checks) if b is not None]
    return preview


@audited()
@keeps_waiting_stock
def edit_order(conn: sqlite3.Connection, order_id: int, awaiting_materials: bool = False, **changes) -> None:
    """Change the given fields of the order in place (module docstring); nothing else is written. A request whose
    values all equal the stored ones writes nothing.
    `awaiting_materials`: save the edited order as waiting for materials (section 25): a committed PENDING / PAID order
    first hands its stock back (`order_voids.return_to_waiting`), then takes the edit as a waiting order does; refused
    with ORDER_NOT_SHORT when the edited order has no reason to wait."""
    with transaction(conn):
        order = _order_row(conn, order_id)
        _refuse_consignment_edit(order, changes)
        if awaiting_materials:
            changes.pop("postage_cost", None)  # the postage is the estimate of the fulfilment day
            if not is_awaiting(order):
                return_to_waiting(conn, order)
                order = _order_row(conn, order_id)
        columns, _, checks, extra = _plan(conn, order, changes)
        for check in checks:
            check()
        lines = extra["lines"]
        if lines is not None:
            for row in lines.deletes:
                conn.execute("DELETE FROM order_items WHERE id = ?", (row["id"],))
            for update in lines.updates:
                new = update["after"]
                conn.execute(
                    "UPDATE order_items SET quantity = ?, list_price = ?, discount_amount = ?, discount_reason = ?, "
                    "discount_reason_id = ?, order_discount_share = ?, unit_price = ?, unit_cost_at_time = ? WHERE id = ?",
                    (new["quantity"], new["list_price"], new["discount_amount"], new["discount_reason"],
                     new["discount_reason_id"], new["order_discount_share"], new["unit_price"], new["unit_cost_at_time"], new["id"]),
                )
            for new in lines.inserts:
                conn.execute(
                    "INSERT INTO order_items (order_id, product_id, quantity, list_price, discount_amount, discount_reason, "
                    "discount_reason_id, order_discount_share, unit_price, unit_cost_at_time) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (order_id, new["product_id"], new["quantity"], new["list_price"], new["discount_amount"],
                     new["discount_reason"], new["discount_reason_id"], new["order_discount_share"], new["unit_price"],
                     new["unit_cost_at_time"]),
                )
        written = {update["after"]["id"] for update in lines.updates} if lines is not None else set()
        for share, item_id in extra["shares"]:
            if item_id not in written:
                conn.execute("UPDATE order_items SET order_discount_share = ? WHERE id = ?", (share, item_id))
        if extra["stock"] is not None:
            apply_stock(conn, order, extra["stock"])
        if columns:
            assignments = ", ".join(f"{name} = ?" for name in columns)
            conn.execute(f"UPDATE orders SET {assignments} WHERE id = ?", [*columns.values(), order_id])
        if awaiting_materials:
            _require_reason_to_wait(conn, order_id)
