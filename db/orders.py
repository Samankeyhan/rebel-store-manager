"""Sales orders and line items (a line quantity is a whole number): record, decrement product stock, order total/profit, revenue summary; valid channels and statuses.
Payment side: method (explicit, or channel default via `USE_CHANNEL_DEFAULT`); a new order always has an active one (PAYMENT_METHOD_REQUIRED otherwise, any status incl. DRAFT; orders before this rule may have none and stay valid); `transaction_fee=None` means computed from the method, any int overrides.
`bulk_update_order_status` moves many PAID orders to COMPLETED in one audited operation by calling `update_order_status` per order; all or nothing (ORDER_BULK_NOT_ELIGIBLE).
`shipping_charge`/`postage_cost` None = channel default, 0 = real zero.
`paid_date` freezes `expected_settlement_date` and `paid_jalali_year/month`; `set_paid_date`; closed-month guard; filters `payment_method_id`, `settlement_state`.
The commit freezes each SALE / PACKAGING / PRODUCTION_CONSUMPTION movement's `unit_cost_at_time` (the item's unit cost at that moment), so a void can return the stock at it (section 20).
`record_order(awaiting_materials=True)` records a PENDING / PAID sale that is short of stock as waiting (`stock_committed` 0, nothing taken, in no report); `db/awaiting.py` fulfils it (section 25). `ordered_at` (migration 018) is the moment of the sale; `order_date` is the booking moment."""

import sqlite3
from datetime import date

from db import jalali
from db.audit import audited
from db.connection import next_counter, transaction
from db.costing import check_money, check_quantity
from db.constants import VALID_CHANNELS, VALID_STATUSES  # re-exported for existing importers
from db.errors import ConflictError, ErrorCode, InsufficientStockError, NotFoundError, ValidationError
from db.discount_reasons import reason_names, resolve_reason
from db.materials import get_material
from db.order_discount import (
    COLUMNS as ORDER_DISCOUNT_COLUMNS,
    clean_order_discount,
    discount_view,
    line_revenue,
    line_revenue_sql,
    plan_order_discount,
    stored_discount,
)
from db.packaging import calculate_kit_cost, get_kit
from db.payment_methods import (
    PAID_STATUSES,
    compute_expected_settlement_date,
    compute_fee,
    get_payment_method,
)
from db.postage import get_current_postage_estimate
from db.products import get_product
from db.settings import get_channel_settings, get_setting
from db.stock_take import fetch_recipe, plan_takes, recipe_requirements, write_takes
from db.waiting_stock import keeps_waiting_stock, may_wait
from db.timeutil import (
    normalize_sale_date,
    parse_calendar_date,
    to_utc_range,
    today_local,
)

REVENUE_ELIGIBLE_STATUSES = ("PENDING", "PAID", "COMPLETED")
CREATION_ALLOWED_STATUSES = ("DRAFT", "PENDING", "PAID", "COMPLETED")

USE_CHANNEL_DEFAULT = object()

_RETURN_STATUSES = ("CANCELLED", "REFUNDED")
VOIDED = "VOIDED"
CONSIGNMENT_CHANNEL = "CONSIGNMENT"

SETTLEMENT_STATES = ("pending", "settled")

_ALLOWED_TRANSITIONS = {
    "DRAFT": {"PENDING", "PAID", "COMPLETED"},
    "PENDING": {"PAID", "COMPLETED"},
    "PAID": {"COMPLETED"},
    # Marked completed by mistake (not sent): back to PAID, status only (accounting-rules section 7).
    "COMPLETED": {"PAID"},
}


def _validate_channel(channel: str) -> None:
    if channel not in VALID_CHANNELS:
        valid = ", ".join(VALID_CHANNELS)
        raise ValidationError(
            f"Invalid channel '{channel}'. Must be one of: {valid}", field="channel"
        )


def _validate_status(status: str) -> None:
    if status not in VALID_STATUSES:
        valid = ", ".join(VALID_STATUSES)
        raise ValidationError(
            f"Invalid status '{status}'. Must be one of: {valid}", field="status"
        )


def _validate_creation_status(status: str) -> None:
    if status in ("CANCELLED", "REFUNDED", VOIDED):
        raise ValidationError(
            f"Cannot create an order with status '{status}'. "
            f"CANCELLED and REFUNDED are only set via process_return, VOIDED via void_order.",
            field="status",
        )
    if status not in CREATION_ALLOWED_STATUSES:
        valid = ", ".join(CREATION_ALLOWED_STATUSES)
        raise ValidationError(
            f"Invalid status '{status}'. Must be one of: {valid}", field="status"
        )


def _validate_non_negative(value: int, field_name: str) -> None:
    check_money(value, field_name)
    if value < 0:
        raise ValidationError(f"{field_name} must be >= 0, got {value}", field=field_name)


def compute_order_revenue(order: sqlite3.Row, items: list[sqlite3.Row]) -> int:
    return sum(line_revenue(item) for item in items) + order["shipping_charge"]


def compute_order_profit(order: sqlite3.Row, items: list[sqlite3.Row]) -> int:
    revenue = compute_order_revenue(order, items)
    cogs = sum(item["unit_cost_at_time"] * item["quantity"] for item in items)
    return (
        revenue
        - cogs
        - order["packaging_cost"]
        - order["postage_cost"]
        - order["transaction_fee"]
    )


def refuse_awaiting_order(order, action: str) -> None:
    """An order that waits for materials (PENDING / PAID, stock_committed 0) cannot be completed, refunded or corrected:
    nothing has been sent (409 ORDER_AWAITING_MATERIALS, `action` names the refused action)."""
    if order["status"] in ("PENDING", "PAID") and not order["stock_committed"]:
        raise ConflictError(
            f"Order #{order['id']} is waiting for materials; it takes no '{action}' until it is fulfilled.",
            code=ErrorCode.ORDER_AWAITING_MATERIALS,
            details={"order_id": order["id"], "action": action},
        )


def refuse_consignment_order(order, action: str) -> None:
    """A consignment sale (channel CONSIGNMENT, accounting-rules section 24) takes none of the ordinary order actions: no
    status change, paid date, edit of an amount or line, return, cancel or correction (409 CONSIGNMENT_ORDER_LOCKED,
    `action` names the refused action). Its text fields stay editable and a void undoes it."""
    if order["channel"] == CONSIGNMENT_CHANNEL:
        raise ConflictError(
            f"Order #{order['id']} is a consignment sale; it takes no '{action}' (a void undoes it).",
            code=ErrorCode.CONSIGNMENT_ORDER_LOCKED,
            details={"order_id": order["id"], "action": action},
        )


def _fetch_order_items(conn: sqlite3.Connection, order_id: int) -> list[sqlite3.Row]:
    rows = conn.execute(
        """
        SELECT
            order_items.*,
            products.name AS product_name
        FROM order_items
        JOIN products ON products.id = order_items.product_id
        WHERE order_items.order_id = ?
        ORDER BY order_items.id
        """,
        (order_id,),
    ).fetchall()
    return list(rows)


# Kept under their old names for existing importers; the code lives in db/stock_take.py.
_fetch_recipe = fetch_recipe
_recipe_requirements = recipe_requirements


def _resolve_packaging_kit_id(conn, channel_settings: dict, packaging_kit_id) -> int | None:
    if packaging_kit_id is USE_CHANNEL_DEFAULT:
        resolved = channel_settings["default_packaging_kit_id"]
    else:
        resolved = packaging_kit_id

    if resolved is not None:
        kit = get_kit(conn, resolved)  # raises NotFoundError if missing
        if not kit["is_active"]:
            raise ValidationError(
                f"Packaging kit '{kit['name']}' is not active. Choose another kit "
                f"or update the channel's default packaging kit.",
                field="packaging_kit_id",
                code=ErrorCode.PACKAGING_KIT_INACTIVE,
                details={"packaging_kit_id": resolved},
            )

    return resolved


def _resolve_payment_method(conn, channel_settings: dict, payment_method_id) -> dict | None:
    """The method a new order uses; it must be active. An inactive method's
    existing orders still change status and settle normally."""
    if payment_method_id is USE_CHANNEL_DEFAULT:
        resolved = channel_settings["default_payment_method_id"]
    else:
        resolved = payment_method_id

    if resolved is None:
        return None
    method = get_payment_method(conn, resolved)  # raises NotFoundError if missing
    if not method["is_active"]:
        raise ValidationError(
            f"Payment method '{method['name']}' is not active. Choose another method "
            f"or update the channel's default payment method.",
            field="payment_method_id",
            code=ErrorCode.PAYMENT_METHOD_INACTIVE,
            details={"payment_method_id": method["id"]},
        )
    return method


def _validate_paid_day_not_future(conn: sqlite3.Connection, paid_day: date) -> None:
    today = today_local(conn)
    if paid_day > today:
        raise ValidationError(
            f"paid_date {paid_day.isoformat()} is in the future (today is "
            f"{today.isoformat()})",
            field="paid_date",
            code=ErrorCode.DATE_IN_FUTURE,
            details={"today": today.isoformat()},
        )


def _parse_paid_date(conn: sqlite3.Connection, value: str) -> date:
    try:
        paid_day = parse_calendar_date(value)
    except ValidationError as exc:
        raise ValidationError(str(exc), field="paid_date") from None
    _validate_paid_day_not_future(conn, paid_day)
    return paid_day


def _check_month_open(conn: sqlite3.Connection, method: dict | None, paid_day: date) -> None:
    """Closed-month guard: a DAY_OF_NEXT_MONTH method settles whole Jalali
    months, so no paid order may land in a month that is already settled."""
    if method is None or method["settlement_rule"] != "DAY_OF_NEXT_MONTH":
        return
    jy, jm, _ = jalali.to_jalali(paid_day)
    row = conn.execute(
        """
        SELECT id FROM settlements
        WHERE payment_method_id = ? AND jalali_year = ? AND jalali_month = ?
        """,
        (method["id"], jy, jm),
    ).fetchone()
    if row is not None:
        raise ConflictError(
            f"{method['name']}'s month {jy}/{jm:02d} is already settled "
            f"(settlement #{row['id']}); choose a paid date in an open month.",
            code=ErrorCode.MONTH_ALREADY_SETTLED,
            details={"jalali_year": jy, "jalali_month": jm, "settlement_id": row["id"]},
        )


def _paid_fields(paid_day: date, method: dict | None) -> dict:
    """The columns frozen on an order when it becomes paid (or its paid_date moves)."""
    jy, jm, _ = jalali.to_jalali(paid_day)
    return {
        "paid_date": paid_day.isoformat(),
        "expected_settlement_date": (
            compute_expected_settlement_date(paid_day, method).isoformat()
            if method is not None
            else None
        ),
        "paid_jalali_year": jy,
        "paid_jalali_month": jm,
    }


def _write_paid_fields(conn: sqlite3.Connection, order_id: int, fields: dict) -> None:
    assignments = ", ".join(f"{name} = ?" for name in fields)
    conn.execute(
        f"UPDATE orders SET {assignments} WHERE id = ?", [*fields.values(), order_id]
    )


def _order_method(conn: sqlite3.Connection, order: sqlite3.Row) -> dict | None:
    if order["payment_method_id"] is None:
        return None
    return get_payment_method(conn, order["payment_method_id"])


def _commit_order(
    conn: sqlite3.Connection, order_id: int, postage_cost_override: int | None = None
) -> None:
    with transaction(conn):
        order = conn.execute(
            "SELECT * FROM orders WHERE id = ?", (order_id,)
        ).fetchone()
        items = _fetch_order_items(conn, order_id)

        needed_by_product: dict[int, float] = {}
        for item in items:
            needed_by_product[item["product_id"]] = (
                needed_by_product.get(item["product_id"], 0) + item["quantity"]
            )

        plan = plan_takes(conn, needed_by_product, f"order #{order_id}")

        kit_items: list[dict] = []
        if order["packaging_kit_id"] is not None:
            kit_items = get_kit(conn, order["packaging_kit_id"])["items"]
            needed_by_material: dict[int, float] = {}
            for kit_item in kit_items:
                needed_by_material[kit_item["material_id"]] = (
                    needed_by_material.get(kit_item["material_id"], 0)
                    + kit_item["quantity"]
                )
            for material_id, needed in needed_by_material.items():
                material = get_material(conn, material_id)
                # A material may be in the kit AND in the recipe of a made-to-order line: the stock must cover both.
                needed += plan["material_needed"].get(material_id, 0)
                if material["current_stock"] < needed:
                    raise InsufficientStockError(
                        f"Material '{material['name']}': insufficient stock — "
                        f"need {needed}, available {material['current_stock']}",
                        item_name=material["name"],
                        needed=needed,
                        available=material["current_stock"],
                    )

        for done in write_takes(conn, items, plan, "reference_order_id", order_id):
            conn.execute(
                "UPDATE order_items SET unit_cost_at_time = ? WHERE id = ?",
                (done["unit_cost_at_time"], done["item"]["id"]),
            )

        packaging_cost = 0
        if order["packaging_kit_id"] is not None:
            for kit_item in kit_items:
                conn.execute(
                    "UPDATE materials SET current_stock = current_stock - ? WHERE id = ?",
                    (kit_item["quantity"], kit_item["material_id"]),
                )
                conn.execute(
                    """
                    INSERT INTO stock_movements
                        (item_type, item_id, quantity_change, reason, reference_order_id,
                         unit_cost_at_time)
                    VALUES ('MATERIAL', ?, ?, 'PACKAGING', ?, ?)
                    """,
                    (
                        kit_item["material_id"], -kit_item["quantity"], order_id,
                        kit_item["material_unit_cost"],
                    ),
                )
            packaging_cost = calculate_kit_cost(conn, order["packaging_kit_id"])

        if postage_cost_override is not None:
            postage_cost = postage_cost_override
        else:
            channel_settings = get_channel_settings(conn, order["channel"])
            postage_cost = (
                get_current_postage_estimate(conn)
                if channel_settings["applies_postage"]
                else 0
            )

        conn.execute(
            """
            UPDATE orders
            SET packaging_cost = ?, postage_cost = ?, stock_committed = 1
            WHERE id = ?
            """,
            (packaging_cost, postage_cost, order_id),
        )


@audited()
@keeps_waiting_stock
def record_order(
    conn: sqlite3.Connection,
    channel: str,
    items: list[dict],
    customer_name: str | None = None,
    order_date: str | None = None,
    shipping_charge: int | None = None,
    packaging_kit_id=USE_CHANNEL_DEFAULT,
    postage_cost: int | None = None,
    transaction_fee: int | None = None,
    notes: str | None = None,
    status: str = "COMPLETED",
    payment_method_id=USE_CHANNEL_DEFAULT,
    payment_reference: str | None = None,
    paid_date: str | None = None,
    awaiting_materials: bool = False,
    order_discount: dict | None = None,
    customer_phone: str | None = None,
    customer_city: str | None = None,
    customer_province: str | None = None,
    sazito_order_number: str | None = None,
) -> int:
    """A payment method is required (explicit, or the channel default): no method is
    PAYMENT_METHOD_REQUIRED, for every status. transaction_fee None means computed from
    the payment method; an int, including 0, overrides it. paid_date is only for an order
    created PAID/COMPLETED and defaults to the local day of order_date.
    order_date may be in the past (a backdated sale, accounting-rules section 7;
    a bare past day is stored at 23:59:59 local, `timeutil.normalize_sale_date`)
    but its local day may not be after today (DATE_IN_FUTURE, field order_date).
    awaiting_materials: record the sale as waiting for materials (section 25): only PENDING / PAID, no postage override,
    and only when something is short or older waiting orders need what it would take (409 ORDER_NOT_SHORT otherwise);
    a normal sale that would leave them shorter is refused (409 STOCK_WANTED_BY_WAITING). A waiting order takes no stock, freezes no cost and is
    in no report until `awaiting.fulfil_orders` books it.
    order_discount: {amount | percent_bps, reason_id | reason}, one discount on the whole sale (`db/order_discount.py`),
    taken after the line discounts; an item takes discount_reason_id (a preset) or discount_reason (typed).
    sazito_order_number: only `sazito_orders.confirm_sazito_order` gives it (section 29)."""
    _validate_channel(channel)
    _validate_creation_status(status)
    if awaiting_materials:
        if status not in ("PENDING", "PAID"):
            raise ValidationError(
                f"An order waiting for materials is PENDING or PAID, not {status}", field="status"
            )
        if postage_cost is not None:
            raise ValidationError(
                "The postage of an order waiting for materials is taken when it is fulfilled", field="postage_cost"
            )
    if shipping_charge is not None:
        _validate_non_negative(shipping_charge, "shipping_charge")
    if postage_cost is not None:
        _validate_non_negative(postage_cost, "postage_cost")
    if transaction_fee is not None:
        _validate_non_negative(transaction_fee, "transaction_fee")
    if paid_date is not None and status not in PAID_STATUSES:
        raise ValidationError(
            f"paid_date can only be given for a PAID or COMPLETED order, not {status}",
            field="paid_date",
            code=ErrorCode.PAID_DATE_NOT_ALLOWED,
        )

    requested_discount = clean_order_discount(order_discount)

    if not items:
        raise ValidationError("An order must have at least one item", field="items")

    channel_settings = get_channel_settings(conn, channel)

    if shipping_charge is None:
        shipping_charge = (
            int(get_setting(conn, "default_shipping_charge"))
            if channel_settings["applies_shipping_charge"]
            else 0
        )

    resolved_kit_id = _resolve_packaging_kit_id(conn, channel_settings, packaging_kit_id)
    method = _resolve_payment_method(conn, channel_settings, payment_method_id)
    if method is None:
        raise ValidationError(
            "A payment method is required: choose one, or set the channel's default payment method.",
            field="payment_method_id",
            code=ErrorCode.PAYMENT_METHOD_REQUIRED,
        )

    order_local_day = today_local(conn)
    if order_date is not None:
        raw_order_date = order_date
        order_date = normalize_sale_date(order_date, conn)
        # Valid by now, so its first 10 characters are the local calendar day.
        order_local_day = parse_calendar_date(raw_order_date.strip()[:10])
        today = today_local(conn)
        if order_local_day > today:
            raise ValidationError(
                f"order_date {order_local_day.isoformat()} is in the future (today is "
                f"{today.isoformat()})",
                field="order_date",
                code=ErrorCode.DATE_IN_FUTURE,
                details={"today": today.isoformat()},
            )

    paid_fields: dict = {}
    if status in PAID_STATUSES:
        if paid_date is not None:
            paid_day = _parse_paid_date(conn, paid_date)
        else:
            paid_day = order_local_day
            _validate_paid_day_not_future(conn, paid_day)
        paid_fields = _paid_fields(paid_day, method)

    with transaction(conn):
        validated_items: list[dict] = []

        for index, item in enumerate(items, start=1):
            product_id = item["product_id"]
            quantity = item["quantity"]
            unit_price = item["unit_price"]
            discount_amount = item.get("discount_amount", 0)

            product = get_product(conn, product_id)
            if product is None:
                raise NotFoundError(
                    f"Item {index}: product with id {product_id} does not exist"
                )
            if not product["is_active"]:
                raise ValidationError(
                    f"Item {index}: product '{product['name']}' is not active"
                )
            check_quantity(
                quantity, "quantity", whole=True, prefix=f"Item {index} ('{product['name']}'): "
            )
            check_money(unit_price, "unit_price")
            if unit_price < 0:
                raise ValidationError(
                    f"Item {index} ('{product['name']}'): unit_price must be >= 0, "
                    f"got {unit_price}",
                    field="unit_price",
                )
            check_money(discount_amount, "discount_amount")
            if discount_amount < 0:
                raise ValidationError(
                    f"Item {index} ('{product['name']}'): discount_amount must be >= 0, "
                    f"got {discount_amount}",
                    field="discount_amount",
                )

            list_price = check_money(quantity * unit_price, "unit_price")
            if discount_amount > list_price:
                raise ValidationError(
                    f"Item {index} ('{product['name']}'): discount_amount ({discount_amount}) "
                    f"cannot exceed line total ({list_price})",
                    field="discount_amount",
                )

            reason_id, reason = resolve_reason(
                conn, item.get("discount_reason_id"), item.get("discount_reason"), f"items.{index - 1}", "discount_reason"
            )

            # Legacy display value stored in order_items.unit_price: the floor of the
            # discounted price per unit. Nothing reads it for money; screens and the
            # invoice show the list unit price (`list_unit_price`, derived in get_order).
            legacy_discounted_unit_price = (list_price - discount_amount) // quantity
            placeholder_unit_cost = (
                product["unit_cost"] if product["unit_cost"] is not None else 0
            )

            validated_items.append(
                {
                    "product_id": product_id,
                    "quantity": quantity,
                    "list_price": list_price,
                    "discount_amount": discount_amount,
                    "discount_reason": reason,
                    "discount_reason_id": reason_id,
                    "unit_price": legacy_discounted_unit_price,
                    "unit_cost_at_time": placeholder_unit_cost,
                }
            )

        discount_columns, shares = plan_order_discount(conn, validated_items, requested_discount)
        for item, share in zip(validated_items, shares):
            item["order_discount_share"] = share

        if paid_fields:
            _check_month_open(conn, method, paid_day)

        short = False
        if awaiting_materials:
            from db import awaiting  # db.awaiting imports this module

            needed = {}
            for item in validated_items:
                needed[item["product_id"]] = needed.get(item["product_id"], 0) + item["quantity"]
            short = bool(awaiting.find_shortages(
                conn, [{"product_id": p, "quantity": q} for p, q in needed.items()], resolved_kit_id
            )["short"])

        customer_total = shipping_charge + sum(line_revenue(item) for item in validated_items)
        check_money(customer_total, "shipping_charge")
        if transaction_fee is None:
            transaction_fee = compute_fee(customer_total, method) if method else 0

        insert_columns = [
            "status", "channel", "customer_name", "shipping_charge",
            "postage_cost", "transaction_fee", "notes", "invoice_number",
            "packaging_kit_id", "packaging_cost", "stock_committed",
            "payment_method_id", "payment_reference",
            "customer_phone", "customer_city", "customer_province", "sazito_order_number",
        ]
        insert_values = [
            status, channel, customer_name, shipping_charge,
            0, transaction_fee, notes, f"INV-{next_counter(conn, 'INV'):06d}",
            resolved_kit_id, 0, 0,
            method["id"] if method else None, payment_reference,
            customer_phone, customer_city, customer_province, sazito_order_number,
        ]
        insert_columns.extend(paid_fields)
        insert_values.extend(paid_fields.values())
        insert_columns.extend(discount_columns)
        insert_values.extend(discount_columns.values())
        placeholder_list = ["?"] * len(insert_values)
        # ordered_at = the sale moment = order_date, written together (one statement: the same `now`).
        insert_columns.extend(["order_date", "ordered_at"])
        if order_date is not None:
            insert_values.extend([order_date, order_date])
            placeholder_list.extend(["?", "?"])
        else:
            placeholder_list.extend(["datetime('now')", "datetime('now')"])

        placeholders = ", ".join(placeholder_list)
        cursor = conn.execute(
            f"INSERT INTO orders ({', '.join(insert_columns)}) VALUES ({placeholders})",
            insert_values,
        )
        order_id = cursor.lastrowid

        for item in validated_items:
            conn.execute(
                """
                INSERT INTO order_items
                    (order_id, product_id, quantity, list_price, discount_amount,
                     discount_reason, discount_reason_id, order_discount_share, unit_price, unit_cost_at_time)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    order_id,
                    item["product_id"],
                    item["quantity"],
                    item["list_price"],
                    item["discount_amount"],
                    item["discount_reason"],
                    item["discount_reason_id"],
                    item["order_discount_share"],
                    item["unit_price"],
                    item["unit_cost_at_time"],
                ),
            )

        if status != "DRAFT" and not awaiting_materials:
            _commit_order(conn, order_id, postage_cost_override=postage_cost)
        elif awaiting_materials and not short:
            _require_reason_to_wait(conn, order_id)

    return order_id


def _require_reason_to_wait(conn: sqlite3.Connection, order_id: int) -> None:
    """ORDER_NOT_SHORT unless the uncommitted order is short, or older waiting orders need what it would take."""
    if not may_wait(conn, order_id, lambda: _commit_order(conn, order_id)):
        raise ConflictError(
            "Every product and material this order needs is in stock and free; record it as a normal sale.",
            code=ErrorCode.ORDER_NOT_SHORT,
        )


def list_unit_price(item) -> int:
    """The list price of one unit: list_price ÷ quantity. Exact, because
    list_price = quantity × unit_price when the line is recorded (section 7)."""
    return item["list_price"] // item["quantity"]


def replaced_by_order_id(conn: sqlite3.Connection, order_id: int) -> int | None:
    """The id of the order that replaced this voided one (a correction), or None."""
    row = conn.execute("SELECT id FROM orders WHERE replaces_order_id = ?", (order_id,)).fetchone()
    return row["id"] if row else None


def _correction_links(conn: sqlite3.Connection, order: sqlite3.Row) -> dict:
    """Both sides of a correction (section 20): the invoice number of the voided order this one
    replaces, and the order (id, invoice number) that replaced this one."""
    if "replaces_order_id" not in order.keys():
        # A database before migration 014: the integrity check and the update rehearsal read older ones.
        return {"replaces_invoice_number": None, "replaced_by_order_id": None, "replaced_by_invoice_number": None}
    replaces = None
    if order["replaces_order_id"] is not None:
        replaces = conn.execute(
            "SELECT invoice_number FROM orders WHERE id = ?", (order["replaces_order_id"],)
        ).fetchone()
    replaced_by = conn.execute(
        "SELECT id, invoice_number FROM orders WHERE replaces_order_id = ?", (order["id"],)
    ).fetchone()
    return {
        "replaces_invoice_number": replaces["invoice_number"] if replaces else None,
        "replaced_by_order_id": replaced_by["id"] if replaced_by else None,
        "replaced_by_invoice_number": replaced_by["invoice_number"] if replaced_by else None,
    }


def _with_order_discount(order: dict, names: dict[int, str]) -> dict:
    """The order row with `order_discount` (its amount, percent and reason, or None) in place of the stored columns."""
    view = discount_view(stored_discount(order), names)
    return {**{key: value for key, value in order.items() if key not in ORDER_DISCOUNT_COLUMNS}, "order_discount": view}


def _with_line_reason(item: dict, names: dict[int, str]) -> dict:
    """The line with the reason to show: its preset's name now, else the typed text."""
    reason_id = item.get("discount_reason_id")
    return {
        **item,
        "discount_reason_id": reason_id,
        "discount_reason": names.get(reason_id) if reason_id is not None else item["discount_reason"],
        "order_discount_share": item.get("order_discount_share", 0),
    }


def get_order(conn: sqlite3.Connection, order_id: int) -> dict:
    """The order, its items and totals. Each item carries `list_unit_price`
    (what customers see); its `unit_price` is the legacy floored discounted
    value and must not be shown. The order carries the correction links both ways and
    `order_discount` (None, or its amount, percent and reason); an item's `discount_reason` is the name to show."""
    order = conn.execute(
        """
        SELECT orders.*, payment_methods.name AS payment_method_name
        FROM orders
        LEFT JOIN payment_methods ON payment_methods.id = orders.payment_method_id
        WHERE orders.id = ?
        """,
        (order_id,),
    ).fetchone()
    if order is None:
        raise NotFoundError(f"Order with id {order_id} does not exist")

    items = _fetch_order_items(conn, order_id)
    names = reason_names(conn)
    order_dict = _with_order_discount(dict(order), names)
    order_dict.update(_correction_links(conn, order))
    order_dict["awaiting_materials"] = int(_is_awaiting(order))
    order_dict["sale_moment"] = order_dict.get("ordered_at") or order_dict["order_date"]
    order_dict["consignment_payment"] = None
    if order["channel"] == CONSIGNMENT_CHANNEL:
        paid = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM consignee_payment_allocations WHERE order_id = ?", (order_id,)
        ).fetchone()[0]
        order_dict["consignment_payment"] = _consignment_payment(compute_order_revenue(order, items), paid)
    return {
        "order": order_dict,
        "items": [
            {**_with_line_reason(item, names), "list_unit_price": list_unit_price(item)} for item in map(dict, items)
        ],
        "customer_total": compute_order_revenue(order, items),
        # A waiting order has no frozen costs yet: no profit until it is fulfilled (section 25).
        "profit": None if _no_frozen_costs(order) else compute_order_profit(order, items),
    }


def _no_frozen_costs(order) -> bool:
    """Waiting for materials, or voided while waiting: no cost was ever frozen, so there is no profit to show."""
    return order["status"] in ("PENDING", "PAID", "VOIDED") and not order["stock_committed"]


def _is_awaiting(order) -> bool:
    return order["status"] in ("PENDING", "PAID") and not order["stock_committed"]


def list_orders(
    conn: sqlite3.Connection,
    channel: str | None = None,
    status: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    payment_method_id: int | None = None,
    settlement_state: str | None = None,
    include_voided: bool = False,
    awaiting: bool | None = None,
) -> list[dict]:
    """awaiting True: only orders waiting for materials; False: none of them (section 25).
    settlement_state 'pending': paid, has a method, not yet settled;
    'settled': in a settlement. VOIDED orders are left out unless include_voided
    (or status='VOIDED') asks for them (accounting-rules section 20)."""
    if channel is not None and channel != CONSIGNMENT_CHANNEL:  # the list also filters consignment sales (section 24)
        _validate_channel(channel)
    if status is not None:
        _validate_status(status)
    if settlement_state is not None and settlement_state not in SETTLEMENT_STATES:
        valid = ", ".join(SETTLEMENT_STATES)
        raise ValidationError(
            f"Invalid settlement_state '{settlement_state}'. Must be one of: {valid}",
            field="settlement_state",
        )

    # Migration 017's table is read only where it exists: this also runs on a database that is not migrated yet (the
    # update rehearsal reads the figures before it migrates).
    has_allocations = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'consignee_payment_allocations'"
    ).fetchone() is not None
    consignment_paid = (
        "(SELECT COALESCE(SUM(a.amount), 0) FROM consignee_payment_allocations AS a WHERE a.order_id = orders.id)"
        if has_allocations
        else "0"
    )
    query = """
        SELECT
            orders.*,
            payment_methods.name AS payment_method_name,
            COALESCE(SUM({line_revenue}), 0)
                + orders.shipping_charge AS customer_total,
            CASE
                WHEN orders.status IN ('DRAFT', 'CANCELLED', 'VOIDED') THEN NULL
                WHEN orders.status IN ('PENDING', 'PAID') AND orders.stock_committed = 0 THEN NULL
                ELSE
                    COALESCE(SUM({line_revenue}), 0)
                    + orders.shipping_charge
                    - COALESCE(SUM(order_items.quantity * order_items.unit_cost_at_time), 0)
                    - orders.packaging_cost - orders.postage_cost - orders.transaction_fee
            END AS profit,
            {consignment_paid} AS consignment_paid
        FROM orders
        LEFT JOIN order_items ON order_items.order_id = orders.id
        LEFT JOIN payment_methods ON payment_methods.id = orders.payment_method_id
        WHERE 1=1
    """.replace("{consignment_paid}", consignment_paid).replace("{line_revenue}", line_revenue_sql(conn))
    params: list = []

    if payment_method_id is not None:
        query += " AND orders.payment_method_id = ?"
        params.append(payment_method_id)
    if settlement_state == "pending":
        paid_placeholders = ", ".join("?" for _ in PAID_STATUSES)
        query += (
            " AND orders.payment_method_id IS NOT NULL"
            f" AND orders.status IN ({paid_placeholders})"
            " AND orders.settlement_id IS NULL"
        )
        params.extend(PAID_STATUSES)
    elif settlement_state == "settled":
        query += " AND orders.settlement_id IS NOT NULL"

    if awaiting is not None:
        waiting = "(orders.status IN ('PENDING', 'PAID') AND orders.stock_committed = 0)"
        query += f" AND {waiting}" if awaiting else f" AND NOT {waiting}"
    if channel is not None:
        query += " AND orders.channel = ?"
        params.append(channel)
    if status is not None:
        query += " AND orders.status = ?"
        params.append(status)
    elif not include_voided:
        query += " AND orders.status <> 'VOIDED'"
    start_utc, end_exclusive_utc = to_utc_range(start_date, end_date, conn)
    if start_utc is not None:
        query += " AND orders.order_date >= ?"
        params.append(start_utc)
    if end_exclusive_utc is not None:
        query += " AND orders.order_date < ?"
        params.append(end_exclusive_utc)

    query += """
        GROUP BY orders.id
        ORDER BY orders.order_date DESC, orders.id DESC
    """

    rows = conn.execute(query, params).fetchall()
    names = reason_names(conn)
    orders = []
    for row in rows:
        order = _with_order_discount(dict(row), names)
        paid = order.pop("consignment_paid")
        order["consignment_payment"] = None
        order["awaiting_materials"] = int(_is_awaiting(order))
        order["sale_moment"] = order.get("ordered_at") or order["order_date"]
        if order["channel"] == CONSIGNMENT_CHANNEL:
            order["consignment_payment"] = _consignment_payment(order["customer_total"], paid)
        orders.append(order)
    return orders


def _consignment_payment(total: int, paid: int) -> dict:
    """What a consignee has paid of a consignment sale: {paid, outstanding, status UNPAID | PARTIAL | PAID} (section 24)."""
    from db.supplier_payments import payment_status

    return {"paid": paid, "outstanding": total - paid, "status": payment_status(total, paid)}


def get_revenue_summary(
    conn: sqlite3.Connection,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict:
    status_placeholders = ", ".join("?" for _ in REVENUE_ELIGIBLE_STATUSES)
    query = f"""
        SELECT orders.*
        FROM orders
        WHERE orders.status IN ({status_placeholders}) AND orders.stock_committed = 1
    """
    params: list = list(REVENUE_ELIGIBLE_STATUSES)

    start_utc, end_exclusive_utc = to_utc_range(start_date, end_date, conn)
    if start_utc is not None:
        query += " AND orders.order_date >= ?"
        params.append(start_utc)
    if end_exclusive_utc is not None:
        query += " AND orders.order_date < ?"
        params.append(end_exclusive_utc)

    orders = conn.execute(query, params).fetchall()

    total_revenue = 0
    total_profit = 0
    for order in orders:
        items = _fetch_order_items(conn, order["id"])
        total_revenue += compute_order_revenue(order, items)
        total_profit += compute_order_profit(order, items)

    return {
        "order_count": len(orders),
        "total_revenue": total_revenue,
        "total_profit": total_profit,
    }


@audited()
@keeps_waiting_stock
def update_order_status(
    conn: sqlite3.Connection,
    order_id: int,
    new_status: str,
    paid_date: str | None = None,
    awaiting_materials: bool = False,
) -> None:
    """Moving from DRAFT/PENDING into PAID/COMPLETED is the payment: it sets
    paid_date (default today) and freezes the settlement fields. PAID→COMPLETED
    is not a new payment, so paid_date is refused there, never ignored. COMPLETED→PAID undoes a completion
    marked by mistake: the status only, no money, stock, date, fee, settlement or cost change."""
    _validate_status(new_status)

    order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    if order is None:
        raise NotFoundError(f"Order with id {order_id} does not exist")

    refuse_consignment_order(order, "status")
    if new_status in _RETURN_STATUSES:
        raise ConflictError(
            f"Use process_return to mark an order as {new_status} — "
            f"that restores stock and records RETURN movements."
        )
    if new_status == VOIDED:
        raise ConflictError("Use void_order (db/order_voids.py) to void an order entered by mistake.")
    if new_status == "COMPLETED":
        refuse_awaiting_order(order, "status")

    current_status = order["status"]
    allowed_targets = _ALLOWED_TRANSITIONS.get(current_status, set())
    if new_status not in allowed_targets:
        raise ConflictError(
            f"Cannot transition order #{order_id} from {current_status} to {new_status}"
        )

    becomes_paid = current_status not in PAID_STATUSES and new_status in PAID_STATUSES
    if paid_date is not None and not becomes_paid:
        raise ValidationError(
            f"paid_date can only be given when an order becomes paid; "
            f"{current_status} to {new_status} is not a payment",
            field="paid_date",
            code=ErrorCode.PAID_DATE_NOT_ALLOWED,
        )

    paid_fields: dict = {}
    if becomes_paid:
        paid_day = (
            _parse_paid_date(conn, paid_date) if paid_date is not None else today_local(conn)
        )
        method = _order_method(conn, order)
        paid_fields = _paid_fields(paid_day, method)

    with transaction(conn):
        if paid_fields:
            _check_month_open(conn, method, paid_day)
            _write_paid_fields(conn, order_id, paid_fields)
        conn.execute(
            "UPDATE orders SET status = ? WHERE id = ?",
            (new_status, order_id),
        )
        if current_status == "DRAFT" and not awaiting_materials:
            _commit_order(conn, order_id, postage_cost_override=None)
        elif awaiting_materials:
            _require_reason_to_wait(conn, order_id)


BULK_STATUS_MAX = 200
# new status -> the one status a bulk change moves from.
_BULK_FROM_STATUS = {"COMPLETED": "PAID"}


@audited()
def bulk_update_order_status(
    conn: sqlite3.Connection, order_ids: list[int], new_status: str = "COMPLETED"
) -> list[dict]:
    """Move every listed order to `new_status` (only COMPLETED, from PAID) in ONE audited operation
    and transaction: all or nothing. If any order is not PAID, nothing is written and the refusal
    (ORDER_BULK_NOT_ELIGIBLE) lists them. Each order moves through `update_order_status`, so the
    single-order rules are the only rules. Returns [{id, invoice_number, status}] in the given order."""
    if new_status not in _BULK_FROM_STATUS:
        raise ValidationError(
            f"A bulk status change only moves orders to: {', '.join(_BULK_FROM_STATUS)}", field="status"
        )
    if not isinstance(order_ids, (list, tuple)) or not order_ids:
        raise ValidationError("order_ids must be a non-empty list", field="order_ids")
    if len(order_ids) > BULK_STATUS_MAX:
        raise ValidationError(f"At most {BULK_STATUS_MAX} orders at once", field="order_ids")
    if any(isinstance(i, bool) or not isinstance(i, int) for i in order_ids):
        raise ValidationError("order_ids must be integers", field="order_ids")
    if len(set(order_ids)) != len(order_ids):
        raise ValidationError("order_ids must not repeat an order", field="order_ids")

    from_status = _BULK_FROM_STATUS[new_status]
    with transaction(conn):
        orders = []
        for order_id in order_ids:
            row = conn.execute(
                "SELECT id, invoice_number, status, channel, stock_committed FROM orders WHERE id = ?", (order_id,)
            ).fetchone()
            if row is None:
                raise NotFoundError(f"Order with id {order_id} does not exist")
            refuse_consignment_order(row, "bulk_status")
            orders.append(row)
        ineligible = [
            {
                "order_id": row["id"],
                "invoice_number": row["invoice_number"],
                "status": row["status"],
                "awaiting_materials": int(_is_awaiting(row)),
            }
            for row in orders
            if row["status"] != from_status or _is_awaiting(row)
        ]
        if ineligible:
            raise ConflictError(
                f"{len(ineligible)} of {len(orders)} orders are not {from_status}; nothing was changed.",
                code=ErrorCode.ORDER_BULK_NOT_ELIGIBLE,
                details={"ineligible": ineligible},
            )
        for order_id in order_ids:
            update_order_status(conn, order_id, new_status)
        return [
            dict(conn.execute("SELECT id, invoice_number, status FROM orders WHERE id = ?", (i,)).fetchone())
            for i in order_ids
        ]


@audited()
def set_paid_date(conn: sqlite3.Connection, order_id: int, paid_date: str) -> None:
    """Move a paid, unsettled order's paid_date and recompute its frozen
    expected_settlement_date and Jalali month."""
    order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    if order is None:
        raise NotFoundError(f"Order with id {order_id} does not exist")
    refuse_consignment_order(order, "paid_date")
    if order["status"] not in PAID_STATUSES:
        raise ConflictError(
            f"Order #{order_id} is {order['status']}, not paid; it has no paid date to change.",
            code=ErrorCode.ORDER_NOT_PAID,
            details={"order_id": order_id, "status": order["status"]},
        )
    if order["settlement_id"] is not None:
        raise ConflictError(
            f"Order #{order_id} is part of settlement #{order['settlement_id']}; "
            f"its paid date can no longer change.",
            code=ErrorCode.ORDER_ALREADY_SETTLED,
            details={"order_id": order_id, "settlement_id": order["settlement_id"]},
        )

    paid_day = _parse_paid_date(conn, paid_date)
    method = _order_method(conn, order)
    paid_fields = _paid_fields(paid_day, method)

    with transaction(conn):
        _check_month_open(conn, method, paid_day)
        _write_paid_fields(conn, order_id, paid_fields)
