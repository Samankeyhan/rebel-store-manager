"""Read-only aggregates: product performance, channel breakdown, low stock, waste, expenses, profit & loss (revenue − COGS/fees − expenses), payment-method report (reconciled with the P&L's transaction_fees and refund_fee_losses).
Channel breakdown rows are the per-order profit of section 7, so they sum to the P&L's order_count, total_revenue and gross_profit (never net_profit); avg_order_value = total_revenue ÷ order_count, half-even.
Waste rows carry item_id and unit (products: "piece"); expense rows are grouped by category_id.
P&L also reports postage_committed (the baseline of postage_variance) and refund_fee_losses (the fee part of refund_losses); both are breakdowns, not new deductions.
The P&L comparison (previous period: `jalali.previous_period`) and the category tree are compositions of these figures, never a second formula.
The customer discounts by reason are in `db/discount_report.py`; the P&L shows their two totals next to the gross product sales, an explanation of the revenue and no deduction.
Never query `partners`, `profit_distributions` or `distribution_shares`: distributions are owner payouts, not expenses."""

import sqlite3
from fractions import Fraction

from db.costing import cost_per_sql, exact_quantity, per_unit, round_half_even
from db.discount_report import compare_reasons, discount_totals
from db.expenses import get_total_expenses, list_expenses
from db.jalali import previous_period
from db.orders import (
    CONSIGNMENT_CHANNEL,
    REVENUE_ELIGIBLE_STATUSES,
    _fetch_order_items,
    compute_order_profit,
    compute_order_revenue,
)
from db.order_discount import customer_total_sql, line_revenue_sql
from db.payment_methods import PAID_STATUSES, list_payment_methods
from db.supplier_payments import payables_outstanding
from db.timeutil import parse_calendar_date, to_utc_range, today_local, validate_calendar_date

REFUND_INCLUDED_STATUSES = REVENUE_ELIGIBLE_STATUSES + ("REFUNDED",)


def _revenue_eligible_status_clause() -> tuple[str, list[str]]:
    # Booked orders only: an order waiting for materials (stock_committed = 0, section 25) is in no figure yet.
    placeholders = ", ".join("?" for _ in REVENUE_ELIGIBLE_STATUSES)
    return f"orders.status IN ({placeholders}) AND orders.stock_committed = 1", list(REVENUE_ELIGIBLE_STATUSES)


def _append_order_date_filters(
    conn: sqlite3.Connection,
    query: str,
    params: list,
    start_date: str | None,
    end_date: str | None,
) -> tuple[str, list]:
    start_utc, end_exclusive_utc = to_utc_range(start_date, end_date, conn)
    if start_utc is not None:
        query += " AND orders.order_date >= ?"
        params.append(start_utc)
    if end_exclusive_utc is not None:
        query += " AND orders.order_date < ?"
        params.append(end_exclusive_utc)
    return query, params


def _date_range_clause(
    conn: sqlite3.Connection,
    column: str,
    start_date: str | None,
    end_date: str | None,
) -> tuple[str, list]:
    """An " AND <column> >= ? AND <column> < ?"-style clause plus its params."""
    start_utc, end_exclusive_utc = to_utc_range(start_date, end_date, conn)
    clause = ""
    params: list = []
    if start_utc is not None:
        clause += f" AND {column} >= ?"
        params.append(start_utc)
    if end_exclusive_utc is not None:
        clause += f" AND {column} < ?"
        params.append(end_exclusive_utc)
    return clause, params


def _eligible_order_aggregates(
    conn: sqlite3.Connection, start_date: str | None, end_date: str | None
) -> dict:
    """Sums over PENDING/PAID/COMPLETED orders in the date range."""
    date_clause, date_params = _date_range_clause(
        conn, "orders.order_date", start_date, end_date
    )
    status_placeholders = ", ".join("?" for _ in REVENUE_ELIGIBLE_STATUSES)

    line_revenue = line_revenue_sql(conn)
    items_row = conn.execute(
        f"""
        SELECT
            COALESCE(SUM({line_revenue}), 0) AS items_revenue,
            COALESCE(SUM(order_items.quantity * order_items.unit_cost_at_time), 0)
                AS cogs,
            COALESCE(SUM(CASE WHEN orders.channel = ?
                THEN {line_revenue} ELSE 0 END), 0)
                AS consignment_revenue,
            COALESCE(SUM(CASE WHEN orders.channel = ?
                THEN order_items.quantity * order_items.unit_cost_at_time ELSE 0 END), 0)
                AS consignment_cogs,
            COALESCE(SUM(CASE WHEN orders.channel <> ? THEN order_items.list_price ELSE 0 END), 0)
                AS product_sales_gross
        FROM order_items
        JOIN orders ON orders.id = order_items.order_id
        WHERE orders.status IN ({status_placeholders}) AND orders.stock_committed = 1
        {date_clause}
        """,
        [*[CONSIGNMENT_CHANNEL] * 3, *REVENUE_ELIGIBLE_STATUSES, *date_params],
    ).fetchone()

    orders_row = conn.execute(
        f"""
        SELECT
            COALESCE(SUM(shipping_charge), 0) AS shipping_revenue,
            COALESCE(SUM(packaging_cost), 0) AS packaging_cost,
            COALESCE(SUM(postage_cost), 0) AS postage_estimated,
            COALESCE(SUM(transaction_fee), 0) AS transaction_fees,
            COUNT(*) AS order_count
        FROM orders
        WHERE status IN ({status_placeholders}) AND stock_committed = 1
        {date_clause}
        """,
        list(REVENUE_ELIGIBLE_STATUSES) + date_params,
    ).fetchone()

    return {
        "items_revenue": items_row["items_revenue"],
        "cogs": items_row["cogs"],
        "consignment_revenue": items_row["consignment_revenue"],
        "consignment_cogs": items_row["consignment_cogs"],
        "product_sales_gross": items_row["product_sales_gross"],
        "shipping_revenue": orders_row["shipping_revenue"],
        "packaging_cost": orders_row["packaging_cost"],
        "postage_estimated": orders_row["postage_estimated"],
        "transaction_fees": orders_row["transaction_fees"],
        "order_count": orders_row["order_count"],
    }


def _postage_actual(
    conn: sqlite3.Connection, start_date: str | None, end_date: str | None
) -> int:
    date_clause, date_params = _date_range_clause(conn, "paid_date", start_date, end_date)
    row = conn.execute(
        f"SELECT COALESCE(SUM(total_paid), 0) AS total FROM postage_batches WHERE 1=1 {date_clause}",
        date_params,
    ).fetchone()
    return row["total"]


def _postage_committed_on_shipped_orders(
    conn: sqlite3.Connection, start_date: str | None, end_date: str | None
) -> int:
    """Sum of postage_cost over orders that actually shipped (eligible or
    REFUNDED) in the date range — the baseline postage_variance compares
    postage_actual against.
    """
    date_clause, date_params = _date_range_clause(
        conn, "orders.order_date", start_date, end_date
    )
    status_placeholders = ", ".join("?" for _ in REFUND_INCLUDED_STATUSES)
    row = conn.execute(
        f"""
        SELECT COALESCE(SUM(postage_cost), 0) AS total
        FROM orders
        WHERE status IN ({status_placeholders}) AND stock_committed = 1
        {date_clause}
        """,
        list(REFUND_INCLUDED_STATUSES) + date_params,
    ).fetchone()
    return row["total"]


def _shipped_order_aggregates(
    conn: sqlite3.Connection, start_date: str | None, end_date: str | None
) -> dict:
    """Sums over the orders that make up the shipping economics: revenue-
    eligible orders in range whose channel ships (applies_postage = 1) — the
    same set get_shipping_by_channel groups. A channel like IN_PERSON never
    ships, so its orders stay out of every shipping figure, even when one used
    a packaging kit or was given a shipping charge.
    """
    date_clause, date_params = _date_range_clause(
        conn, "orders.order_date", start_date, end_date
    )
    status_clause, status_params = _revenue_eligible_status_clause()
    row = conn.execute(
        f"""
        SELECT
            COUNT(*) AS shipped_order_count,
            COALESCE(SUM(orders.shipping_charge), 0) AS shipping_revenue,
            COALESCE(SUM(orders.packaging_cost), 0) AS packaging_cost,
            COALESCE(SUM(orders.postage_cost), 0) AS postage_estimated
        FROM orders
        JOIN channel_settings ON channel_settings.channel = orders.channel
        WHERE {status_clause}
          AND channel_settings.applies_postage = 1
        {date_clause}
        """,
        status_params + date_params,
    ).fetchone()
    return dict(row)


def _refund_losses(
    conn: sqlite3.Connection, start_date: str | None, end_date: str | None
) -> tuple[int, int]:
    """(refund_losses, refund_fee_losses) for orders in the date range.

    refund_fee_losses = transaction_fee of REFUNDED orders + CANCELLED orders
    with stock_committed = 1. refund_losses = refund_fee_losses + packaging_cost
    + postage_cost of the REFUNDED orders.
    """
    date_clause, date_params = _date_range_clause(
        conn, "orders.order_date", start_date, end_date
    )

    refunded_row = conn.execute(
        f"""
        SELECT
            COALESCE(SUM(packaging_cost + postage_cost), 0) AS non_fee,
            COALESCE(SUM(transaction_fee), 0) AS fees
        FROM orders
        WHERE status = 'REFUNDED'
        {date_clause}
        """,
        date_params,
    ).fetchone()

    cancelled_row = conn.execute(
        f"""
        SELECT COALESCE(SUM(transaction_fee), 0) AS total
        FROM orders
        WHERE status = 'CANCELLED' AND (stock_committed = 1 OR paid_date IS NOT NULL)
        {date_clause}
        """,
        date_params,
    ).fetchone()

    refund_fee_losses = refunded_row["fees"] + cancelled_row["total"]
    return refunded_row["non_fee"] + refund_fee_losses, refund_fee_losses


def _waste_cost(
    conn: sqlite3.Connection, start_date: str | None, end_date: str | None
) -> int:
    """The P&L waste figure: the sum of the waste report's per-item costs (each
    already rounded half-even), so the two always agree exactly."""
    return sum(
        row["cost"]
        for row in get_waste_report(conn, start_date, end_date)
        if row["cost"] is not None
    )


def _waste_costs_by_item(
    conn: sqlite3.Connection, date_clause: str, date_params: list
) -> dict[tuple[str, int], int]:
    """{(item_type, item_id): cost} over WASTE movements with a known
    unit_cost_at_time: sum(|quantity_change| × the price of one unit then) per item,
    in exact arithmetic, rounded once, half-even, to the Rial. Items whose
    every movement has an unknown cost are absent."""
    totals: dict[tuple[str, int], Fraction] = {}
    rows = conn.execute(
        f"""
        SELECT item_type, item_id, quantity_change, unit_cost_at_time,
               CASE WHEN item_type = 'MATERIAL' THEN {cost_per_sql(conn)} ELSE 1 END AS cost_per
        FROM stock_movements
        LEFT JOIN materials ON item_type = 'MATERIAL' AND materials.id = item_id
        WHERE reason = 'WASTE'
          AND unit_cost_at_time IS NOT NULL
          {date_clause}
        """,
        date_params,
    ).fetchall()
    for row in rows:
        key = (row["item_type"], row["item_id"])
        value = abs(exact_quantity(row["quantity_change"])) * per_unit(row["unit_cost_at_time"], row["cost_per"])
        totals[key] = totals.get(key, Fraction(0)) + value
    # round() on a Fraction is exact half-even.
    return {key: round(total) for key, total in totals.items()}


def get_product_performance(
    conn: sqlite3.Connection,
    start_date: str | None = None,
    end_date: str | None = None,
) -> list[dict]:
    status_clause, status_params = _revenue_eligible_status_clause()
    line_revenue = line_revenue_sql(conn)
    query = f"""
        SELECT
            order_items.product_id,
            products.name AS product_name,
            SUM(order_items.quantity) AS units_sold,
            SUM({line_revenue}) AS total_revenue,
            SUM(order_items.quantity * order_items.unit_cost_at_time) AS total_cost,
            SUM(CASE WHEN orders.channel = ? THEN order_items.quantity ELSE 0 END) AS consignment_units,
            SUM(CASE WHEN orders.channel = ?
                THEN {line_revenue} ELSE 0 END) AS consignment_revenue
        FROM order_items
        JOIN orders ON orders.id = order_items.order_id
        JOIN products ON products.id = order_items.product_id
        WHERE {status_clause}
    """
    params: list = [CONSIGNMENT_CHANNEL, CONSIGNMENT_CHANNEL, *status_params]
    query, params = _append_order_date_filters(conn, query, params, start_date, end_date)
    query += """
        GROUP BY order_items.product_id, products.name
        ORDER BY (total_revenue - total_cost) DESC
    """

    rows = conn.execute(query, params).fetchall()
    # Display only, next to the frozen cost: today's stored cost and recipe estimate, and what decides which of the two
    # the screen shows (section 13). Never part of the totals.
    from db.recipes import recipe_costs

    current = recipe_costs(conn, [row["product_id"] for row in rows])
    stored = {
        r["id"]: {"unit_cost": r["unit_cost"], "made_to_order": r["made_to_order"], "current_stock": r["current_stock"]}
        for r in conn.execute("SELECT id, unit_cost, made_to_order, current_stock FROM products")
    }
    return [
        {
            "product_id": row["product_id"],
            "product_name": row["product_name"],
            "units_sold": row["units_sold"],
            "total_revenue": row["total_revenue"],
            "total_cost": row["total_cost"],
            "total_profit": row["total_revenue"] - row["total_cost"],
            "consignment_units": row["consignment_units"],
            "consignment_revenue": row["consignment_revenue"],
            **stored[row["product_id"]],
            **current[row["product_id"]],
        }
        for row in rows
    ]


def get_channel_breakdown(
    conn: sqlite3.Connection,
    start_date: str | None = None,
    end_date: str | None = None,
) -> list[dict]:
    status_clause, status_params = _revenue_eligible_status_clause()
    query = f"""
        SELECT orders.*
        FROM orders
        WHERE {status_clause}
    """
    params: list = list(status_params)
    query, params = _append_order_date_filters(conn, query, params, start_date, end_date)

    orders = conn.execute(query, params).fetchall()

    by_channel: dict[str, dict] = {}
    for order in orders:
        channel = order["channel"]
        items = _fetch_order_items(conn, order["id"])
        revenue = compute_order_revenue(order, items)
        profit = compute_order_profit(order, items)

        if channel not in by_channel:
            by_channel[channel] = {
                "channel": channel,
                "order_count": 0,
                "total_revenue": 0,
                "total_profit": 0,
            }
        by_channel[channel]["order_count"] += 1
        by_channel[channel]["total_revenue"] += revenue
        by_channel[channel]["total_profit"] += profit

    # Every row has order_count >= 1; round() on a Fraction is exact half-even.
    for row in by_channel.values():
        row["avg_order_value"] = round(Fraction(row["total_revenue"], row["order_count"]))

    return sorted(
        by_channel.values(),
        key=lambda row: row["total_revenue"],
        reverse=True,
    )


def get_low_stock_products(
    conn: sqlite3.Connection, threshold: float
) -> list[dict]:
    """Products at or below *threshold* stock.

    Recipe-built products are often kept at zero stock and produced on demand,
    so a low-stock alert may not be meaningful for them — this function
    reports the raw threshold comparison only.
    """
    rows = conn.execute(
        """
        SELECT * FROM products
        WHERE is_active = 1
          AND current_stock <= ?
        ORDER BY name
        """,
        (threshold,),
    ).fetchall()
    return [dict(row) for row in rows]


def get_waste_report(
    conn: sqlite3.Connection,
    start_date: str | None = None,
    end_date: str | None = None,
) -> list[dict]:
    """Waste grouped by item, valued at each movement's own frozen
    unit_cost_at_time (never the item's current cost).

    A movement with no recorded unit_cost_at_time still counts toward
    total_wasted/waste_event_count, but is excluded from the cost sum and
    counted separately in unknown_cost_count; if every movement for an item
    is unknown, cost is reported as None.

    cost is integer Rial: the item's exact sum(|quantity| × unit_cost_at_time),
    rounded once, half-even. The P&L waste_cost is the sum of these costs.

    unit is materials.unit for a material; products have no unit column and
    count whole units, so a product's unit is "piece" (the materials default).
    """
    date_clause, date_params = _date_range_clause(
        conn, "stock_movements.movement_date", start_date, end_date
    )
    costs = _waste_costs_by_item(conn, date_clause, date_params)

    material_rows = conn.execute(
        f"""
        SELECT
            'MATERIAL' AS item_type,
            materials.id AS item_id,
            materials.name AS item_name,
            materials.unit AS unit,
            SUM(ABS(stock_movements.quantity_change)) AS total_wasted,
            COUNT(*) AS waste_event_count,
            SUM(CASE WHEN stock_movements.unit_cost_at_time IS NULL THEN 1 ELSE 0 END)
                AS unknown_cost_count
        FROM stock_movements
        JOIN materials ON materials.id = stock_movements.item_id
        WHERE stock_movements.reason = 'WASTE'
          AND stock_movements.item_type = 'MATERIAL'
          {date_clause}
        GROUP BY materials.id, materials.name, materials.unit
        """,
        date_params,
    ).fetchall()

    product_rows = conn.execute(
        f"""
        SELECT
            'PRODUCT' AS item_type,
            products.id AS item_id,
            products.name AS item_name,
            'piece' AS unit,
            SUM(ABS(stock_movements.quantity_change)) AS total_wasted,
            COUNT(*) AS waste_event_count,
            SUM(CASE WHEN stock_movements.unit_cost_at_time IS NULL THEN 1 ELSE 0 END)
                AS unknown_cost_count
        FROM stock_movements
        JOIN products ON products.id = stock_movements.item_id
        WHERE stock_movements.reason = 'WASTE'
          AND stock_movements.item_type = 'PRODUCT'
          {date_clause}
        GROUP BY products.id, products.name
        """,
        date_params,
    ).fetchall()

    results = [
        {
            "item_type": row["item_type"],
            "item_id": row["item_id"],
            "item_name": row["item_name"],
            "unit": row["unit"],
            "total_wasted": row["total_wasted"],
            "waste_event_count": row["waste_event_count"],
            "cost": costs.get((row["item_type"], row["item_id"])),
            "unknown_cost_count": row["unknown_cost_count"],
        }
        for row in material_rows + product_rows
    ]

    results.sort(
        key=lambda row: (row["cost"] is None, -(row["cost"] or 0)),
    )
    return results


def get_expense_breakdown(
    conn: sqlite3.Connection,
    start_date: str | None = None,
    end_date: str | None = None,
) -> list[dict]:
    expenses = list_expenses(conn, start_date=start_date, end_date=end_date)

    by_category: dict[int, dict] = {}
    for expense in expenses:
        category_id = expense["expense_category_id"]
        if category_id not in by_category:
            by_category[category_id] = {
                "category_id": category_id,
                "category_name": expense["category_name"],
                "total_amount": 0,
                "expense_count": 0,
            }
        by_category[category_id]["total_amount"] += expense["amount"]
        by_category[category_id]["expense_count"] += 1

    return sorted(
        by_category.values(),
        key=lambda row: row["total_amount"],
        reverse=True,
    )


def get_purchases_summary(
    conn: sqlite3.Connection,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict:
    """What was spent buying stock and services in the date range, per
    accounting-rules.md section 9: Σ line total (total_paid) and the line count
    of the ACTIVE purchase invoices dated in the range (a cancelled one, section
    23, is in no figure), STOCK materials, services and
    finished products kept apart, plus the number of invoices (section 22).
    Purchases are not expenses — stock reaches the P&L only as COGS when it is
    sold or consumed, a service only as it is consumed or wasted — so nothing
    here feeds get_profit_and_loss.
    Cash and debt (section 21): supplier_payments_total / _count = payments by
    payment_date in the range; payables_outstanding = what is owed to suppliers
    now, whatever the range.
    """
    date_clause, date_params = _date_range_clause(conn, "pi.purchase_date", start_date, end_date)
    result = {}
    for prefix, table, condition in (
        ("material", "material_purchases", "AND m.type = 'STOCK'"),
        ("service", "material_purchases", "AND m.type = 'SERVICE'"),
        ("product", "product_purchases", ""),
    ):
        item_join = "JOIN materials AS m ON m.id = l.material_id" if table == "material_purchases" else ""
        row = conn.execute(
            f"""
            SELECT COALESCE(SUM(l.total_paid), 0) AS total, COUNT(*) AS count
            FROM {table} AS l
            JOIN purchase_invoices AS pi ON pi.id = l.purchase_invoice_id
            {item_join}
            WHERE pi.status = 'ACTIVE' {condition} {date_clause}
            """,
            date_params,
        ).fetchone()
        result[f"{prefix}_purchases_total"] = row["total"]
        result[f"{prefix}_purchases_count"] = row["count"]
    result["purchase_invoices_count"] = conn.execute(
        f"SELECT COUNT(*) FROM purchase_invoices AS pi WHERE pi.status = 'ACTIVE' {date_clause}", date_params
    ).fetchone()[0]
    payment_clause, payment_params = _date_range_clause(conn, "payment_date", start_date, end_date)
    row = conn.execute(
        f"""
        SELECT COALESCE(SUM(amount), 0) AS total, COUNT(*) AS count
        FROM supplier_payments
        WHERE 1=1 {payment_clause}
        """,
        payment_params,
    ).fetchone()
    result["supplier_payments_total"] = row["total"]
    result["supplier_payments_count"] = row["count"]
    result["payables_outstanding"] = payables_outstanding(conn)
    return result


def get_profit_and_loss(
    conn: sqlite3.Connection,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict:
    """Full profit & loss per accounting-rules.md section 9."""
    agg = _eligible_order_aggregates(conn, start_date, end_date)
    items_revenue = agg["items_revenue"]
    shipping_revenue = agg["shipping_revenue"]
    total_revenue = items_revenue + shipping_revenue
    cogs = agg["cogs"]
    packaging_cost = agg["packaging_cost"]
    postage_estimated = agg["postage_estimated"]
    transaction_fees = agg["transaction_fees"]
    order_count = agg["order_count"]

    gross_profit = (
        total_revenue - cogs - packaging_cost - postage_estimated - transaction_fees
    )

    postage_actual = _postage_actual(conn, start_date, end_date)
    postage_committed = _postage_committed_on_shipped_orders(conn, start_date, end_date)
    postage_variance = postage_actual - postage_committed

    refund_losses, refund_fee_losses = _refund_losses(conn, start_date, end_date)
    waste_cost = _waste_cost(conn, start_date, end_date)
    operating_expenses = get_total_expenses(conn, start_date, end_date)

    # Already inside the revenue (an explanation of it), never subtracted again.
    discounts = discount_totals(conn, start_date, end_date)

    net_profit = (
        gross_profit - postage_variance - refund_losses - waste_cost - operating_expenses
    )

    return {
        "items_revenue": items_revenue,
        "product_sales_gross": agg["product_sales_gross"],
        "customer_line_discounts": discounts["line_amount"],
        "customer_order_discounts": discounts["order_amount"],
        "product_sales_revenue": items_revenue - agg["consignment_revenue"],
        "consignment_revenue": agg["consignment_revenue"],
        "consignment_cogs": agg["consignment_cogs"],
        "shipping_revenue": shipping_revenue,
        "total_revenue": total_revenue,
        "cogs": cogs,
        "packaging_cost": packaging_cost,
        "postage_estimated": postage_estimated,
        "transaction_fees": transaction_fees,
        "gross_profit": gross_profit,
        "postage_actual": postage_actual,
        "postage_committed": postage_committed,
        "postage_variance": postage_variance,
        "refund_losses": refund_losses,
        "refund_fee_losses": refund_fee_losses,
        "waste_cost": waste_cost,
        "operating_expenses": operating_expenses,
        "net_profit": net_profit,
        "order_count": order_count,
    }


def get_profit_and_loss_comparison(
    conn: sqlite3.Connection,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict:
    """The P&L of the range next to the previous period's (section 9, P&L comparison).

    `previous` and `change` (current − previous, every figure) are None, and
    `expense_categories` and `discount_reasons` empty, when either bound is missing or the range starts
    after today. `compared_end` is the last day of the range the previous period
    is measured against (today while the range is not finished, `partial`).
    """
    current = get_profit_and_loss(conn, start_date, end_date)
    result = {
        "current": current,
        "previous": None,
        "change": None,
        "previous_start": None,
        "previous_end": None,
        "compared_end": None,
        "partial": False,
        "expense_categories": [],
        "discount_reasons": [],
    }
    if start_date is None or end_date is None:
        return result
    period = previous_period(
        parse_calendar_date(start_date), parse_calendar_date(end_date), today_local(conn)
    )
    if period is None:
        return result
    first, last, compared_end, partial = period
    previous = get_profit_and_loss(conn, first.isoformat(), last.isoformat())

    categories: dict[int, dict] = {}
    for column, bounds in (
        ("current", (start_date, end_date)),
        ("previous", (first.isoformat(), last.isoformat())),
    ):
        for row in get_expense_breakdown(conn, *bounds):
            entry = categories.setdefault(
                row["category_id"],
                {
                    "category_id": row["category_id"],
                    "category_name": row["category_name"],
                    "current": 0,
                    "previous": 0,
                },
            )
            entry[column] = row["total_amount"]
    for entry in categories.values():
        entry["change"] = entry["current"] - entry["previous"]

    result.update(
        previous=previous,
        change={key: current[key] - previous[key] for key in current},
        previous_start=first.isoformat(),
        previous_end=last.isoformat(),
        compared_end=compared_end.isoformat(),
        partial=partial,
        expense_categories=sorted(
            categories.values(),
            key=lambda row: (-row["current"], -row["previous"], row["category_name"]),
        ),
        discount_reasons=compare_reasons(conn, (start_date, end_date), (first.isoformat(), last.isoformat())),
    )
    return result


_CATEGORY_FIGURES = (
    "units_sold",
    "total_revenue",
    "total_cost",
    "total_profit",
    "consignment_units",
    "consignment_revenue",
)


def get_category_performance(
    conn: sqlite3.Connection,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict:
    """Product performance as a category tree (section 9, Category report).

    {"categories": [node], "total": figures}. A node is a top-level category
    with its figures, its `subcategories` (nodes) and the `products` that sit on
    it directly. Grouped by each product's category today (every product has one). Largest revenue first at every level.
    """
    products = get_product_performance(conn, start_date, end_date)
    category_of = {
        row["id"]: row["category_id"] for row in conn.execute("SELECT id, category_id FROM products")
    }
    categories = {
        row["id"]: row
        for row in conn.execute("SELECT id, name, parent_id, is_active FROM categories")
    }

    def node(category_id: int) -> dict:
        row = categories[category_id]
        return {
            "category_id": category_id,
            "name": row["name"],
            "is_active": row["is_active"],
            **{key: 0 for key in _CATEGORY_FIGURES},
            "subcategories": {},
            "products": [],
        }

    tree: dict[int, dict] = {}
    for product in products:
        category_id = category_of[product["product_id"]]
        parent_id = categories[category_id]["parent_id"]
        root_id = parent_id if parent_id is not None else category_id
        path = [tree.setdefault(root_id, node(root_id))]
        if parent_id is not None:
            path.append(path[0]["subcategories"].setdefault(category_id, node(category_id)))
        for level in path:
            for key in _CATEGORY_FIGURES:
                level[key] += product[key]
        path[-1]["products"].append(
            {
                "product_id": product["product_id"],
                "product_name": product["product_name"],
                **{key: product[key] for key in _CATEGORY_FIGURES},
            }
        )

    def ordered(nodes) -> list[dict]:
        result = sorted(nodes, key=lambda n: (-n["total_revenue"], n["name"]))
        for entry in result:
            entry["subcategories"] = ordered(entry["subcategories"].values())
            entry["products"].sort(key=lambda p: (-p["total_revenue"], p["product_name"]))
        return result

    return {
        "categories": ordered(tree.values()),
        "total": {key: sum(p[key] for p in products) for key in _CATEGORY_FIGURES},
    }


def get_shipping_summary(
    conn: sqlite3.Connection,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict:
    """Shipping economics per accounting-rules.md section 9.

    shipping_revenue, packaging_cost, postage_estimated and every figure
    derived from them cover shipped orders only (revenue-eligible orders on
    channels with applies_postage = 1), the same set as shipped_order_count
    and get_shipping_by_channel, so the totals equal the per-channel report's
    and each avg_* is a true per-shipped-order figure. order_count stays the
    number of all revenue-eligible orders in range. postage_actual is the sum
    of postage batches paid in range: batches pay for parcels, which only
    shipped orders produce, so it needs no channel filter.
    """
    shipped = _shipped_order_aggregates(conn, start_date, end_date)
    shipping_revenue = shipped["shipping_revenue"]
    packaging_cost = shipped["packaging_cost"]
    postage_estimated = shipped["postage_estimated"]
    shipped_order_count = shipped["shipped_order_count"]
    order_count = _eligible_order_aggregates(conn, start_date, end_date)["order_count"]

    postage_actual = _postage_actual(conn, start_date, end_date)
    net_shipping_result = shipping_revenue - packaging_cost - postage_actual
    # The estimate-based result counts every shipped order at the postage
    # frozen on it, so it doesn't look profitable while batches are unpaid.
    net_shipping_result_estimated = shipping_revenue - packaging_cost - postage_estimated
    # Positive: estimated postage in range not yet paid (or not yet recorded).
    postage_gap = postage_estimated - postage_actual

    def _avg(total: int) -> int:
        return round_half_even(Fraction(total, shipped_order_count)) if shipped_order_count else 0

    return {
        "shipping_revenue": shipping_revenue,
        "packaging_cost": packaging_cost,
        "postage_estimated": postage_estimated,
        "postage_actual": postage_actual,
        "net_shipping_result": net_shipping_result,
        "order_count": order_count,
        "shipped_order_count": shipped_order_count,
        "avg_shipping_revenue": _avg(shipping_revenue),
        "avg_packaging_cost": _avg(packaging_cost),
        "avg_postage_actual": _avg(postage_actual),
        "avg_net_shipping_result": _avg(net_shipping_result),
        "net_shipping_result_estimated": net_shipping_result_estimated,
        "avg_net_shipping_result_estimated": _avg(net_shipping_result_estimated),
        "postage_gap": postage_gap,
    }


def get_shipping_by_channel(
    conn: sqlite3.Connection,
    start_date: str | None = None,
    end_date: str | None = None,
) -> list[dict]:
    """Shipping economics broken down per channel — only channels with at
    least one shipped (applies_postage = 1) order in range appear, matching
    get_channel_breakdown's precedent of omitting channels with no activity.
    """
    date_clause, date_params = _date_range_clause(
        conn, "orders.order_date", start_date, end_date
    )
    status_clause, status_params = _revenue_eligible_status_clause()
    rows = conn.execute(
        f"""
        SELECT
            orders.channel AS channel,
            COUNT(*) AS shipped_order_count,
            COALESCE(SUM(orders.shipping_charge), 0) AS shipping_revenue,
            COALESCE(SUM(orders.packaging_cost), 0) AS packaging_cost,
            COALESCE(SUM(orders.postage_cost), 0) AS postage_estimated
        FROM orders
        JOIN channel_settings ON channel_settings.channel = orders.channel
        WHERE {status_clause}
          AND channel_settings.applies_postage = 1
        {date_clause}
        GROUP BY orders.channel
        """,
        status_params + date_params,
    ).fetchall()

    results = []
    for row in rows:
        shipped = row["shipped_order_count"]
        net = row["shipping_revenue"] - row["packaging_cost"] - row["postage_estimated"]
        results.append(
            {
                "channel": row["channel"],
                "shipped_order_count": shipped,
                "shipping_revenue": row["shipping_revenue"],
                "packaging_cost": row["packaging_cost"],
                "postage_estimated": row["postage_estimated"],
                "net": net,
                "net_per_order": round_half_even(Fraction(net, shipped)) if shipped else 0,
            }
        )

    return sorted(results, key=lambda row: row["shipping_revenue"], reverse=True)


_PAYMENT_REPORT_FIGURES = (
    "order_count",
    "customer_total",
    "transaction_fees",
    "fees_lost_on_returns",
    "pending_expected",
    "settled_expected",
    "settled_received",
    "settlement_difference",
)


def _sums_by_method(conn: sqlite3.Connection, query: str, params: list) -> dict:
    """{payment_method_id (None = no method): row dict} for a GROUP BY query."""
    return {row["method_id"]: dict(row) for row in conn.execute(query, params).fetchall()}


def get_payment_method_report(
    conn: sqlite3.Connection,
    start_date: str | None = None,
    end_date: str | None = None,
) -> list[dict]:
    """Fees and settlements per payment method (accounting-rules.md section 14).

    One row per payment method (active, or inactive with any non-zero figure),
    sorted by name, then one "no method" row (payment_method_id None).
    - order_count, customer_total, transaction_fees: revenue-eligible orders
      (PENDING, PAID, COMPLETED) with order_date in range, the P&L's order set.
      Summed over all rows they equal the P&L order_count, total_revenue and
      transaction_fees.
    - fees_lost_on_returns: transaction_fee of REFUNDED orders, plus CANCELLED
      orders with stock_committed = 1, order_date in range. Summed over all
      rows it equals the P&L refund_fee_losses.
    - pending_expected: sum(customer_total - transaction_fee) of orders still
      pending settlement now (has a method, PAID or COMPLETED, no
      settlement_id) with order_date in range.
    - settled_expected, settled_received: sum(expected_amount) and
      sum(amount_received) of settlements whose settled_date (a local
      calendar day) is in range; settlement_difference = received - expected.
      Always 0 on the no-method row.
    """
    order_clause, order_params = _date_range_clause(
        conn, "orders.order_date", start_date, end_date
    )
    eligible_placeholders = ", ".join("?" for _ in REVENUE_ELIGIBLE_STATUSES)
    paid_placeholders = ", ".join("?" for _ in PAID_STATUSES)
    order_total = customer_total_sql(conn)

    eligible = _sums_by_method(
        conn,
        f"""
        SELECT orders.payment_method_id AS method_id,
               COUNT(*) AS order_count,
               COALESCE(SUM({order_total}), 0) AS customer_total,
               COALESCE(SUM(orders.transaction_fee), 0) AS transaction_fees
        FROM orders
        WHERE orders.status IN ({eligible_placeholders}) AND orders.stock_committed = 1
        {order_clause}
        GROUP BY orders.payment_method_id
        """,
        list(REVENUE_ELIGIBLE_STATUSES) + order_params,
    )

    returned = _sums_by_method(
        conn,
        f"""
        SELECT orders.payment_method_id AS method_id,
               COALESCE(SUM(orders.transaction_fee), 0) AS fees_lost_on_returns
        FROM orders
        WHERE (orders.status = 'REFUNDED'
               OR (orders.status = 'CANCELLED' AND (orders.stock_committed = 1 OR orders.paid_date IS NOT NULL)))
        {order_clause}
        GROUP BY orders.payment_method_id
        """,
        order_params,
    )

    pending = _sums_by_method(
        conn,
        f"""
        SELECT orders.payment_method_id AS method_id,
               COALESCE(SUM({order_total} - orders.transaction_fee), 0)
                   AS pending_expected
        FROM orders
        WHERE orders.payment_method_id IS NOT NULL
          AND orders.status IN ({paid_placeholders})
          AND orders.settlement_id IS NULL
        {order_clause}
        GROUP BY orders.payment_method_id
        """,
        list(PAID_STATUSES) + order_params,
    )

    settled_query = """
        SELECT settlements.payment_method_id AS method_id,
               COALESCE(SUM(settlements.expected_amount), 0) AS settled_expected,
               COALESCE(SUM(settlements.amount_received), 0) AS settled_received
        FROM settlements
        WHERE 1=1
    """
    settled_params: list = []
    if start_date is not None:
        settled_query += " AND settlements.settled_date >= ?"
        settled_params.append(validate_calendar_date(start_date))
    if end_date is not None:
        settled_query += " AND settlements.settled_date <= ?"
        settled_params.append(validate_calendar_date(end_date))
    settled_query += " GROUP BY settlements.payment_method_id"
    settled = _sums_by_method(conn, settled_query, settled_params)

    def figures(method_id: int | None) -> dict:
        row = {
            "order_count": eligible.get(method_id, {}).get("order_count", 0),
            "customer_total": eligible.get(method_id, {}).get("customer_total", 0),
            "transaction_fees": eligible.get(method_id, {}).get("transaction_fees", 0),
            "fees_lost_on_returns": returned.get(method_id, {}).get("fees_lost_on_returns", 0),
            "pending_expected": pending.get(method_id, {}).get("pending_expected", 0),
            "settled_expected": settled.get(method_id, {}).get("settled_expected", 0),
            "settled_received": settled.get(method_id, {}).get("settled_received", 0),
        }
        row["settlement_difference"] = row["settled_received"] - row["settled_expected"]
        return row

    report = []
    for method in list_payment_methods(conn, include_inactive=True):
        row = figures(method["id"])
        if not method["is_active"] and not any(row.values()):
            continue
        report.append(
            {
                "payment_method_id": method["id"],
                "name": method["name"],
                "settlement_rule": method["settlement_rule"],
                "is_active": method["is_active"],
                **row,
            }
        )
    report.append(
        {
            "payment_method_id": None,
            "name": None,
            "settlement_rule": None,
            "is_active": None,
            **figures(None),
        }
    )
    return report
