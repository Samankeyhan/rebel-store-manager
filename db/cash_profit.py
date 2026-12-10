"""Distributable profit on a cash basis (docs/accounting-rules.md section 9): the P&L's profit, counted when the money has
arrived. Read-only.
`load_ledger` is the one source: `order_receipts` (one row per order: its money, the day it arrived, the day it was booked,
its costs) and `consignee_shares` (the same shape per consignee payment allocation), plus the settlement differences.
`statement` turns a ledger and a range into the figures; the deductions that are not order-level come from
`reports.get_profit_and_loss`, never from a second formula, and the bridge back to its net_profit closes exactly.
Payouts are not here: nothing in this module reads `profit_distributions` (`distributions.get_distributable_by_month` adds them)."""

import sqlite3
from datetime import date
from fractions import Fraction

from db.consignments import list_sales
from db.costing import round_half_even
from db.orders import CONSIGNMENT_CHANNEL, REVENUE_ELIGIBLE_STATUSES
from db.payment_methods import PAID_STATUSES
from db.reports import get_profit_and_loss
from db.timeutil import local_day, parse_calendar_date, validate_calendar_date

DIRECT = "direct"
GATEWAY = "gateway"
CONSIGNEE = "consignee"


def _in_range(day: date | None, start: date | None, end: date | None) -> bool:
    return day is not None and (start is None or day >= start) and (end is None or day <= end)


def _recognition_day(receipt: date | None, booking: date | None) -> date | None:
    """Profit counts on the later of the day the money arrived and the day the sale was booked; never without both."""
    return max(receipt, booking) if receipt is not None and booking is not None else None


def order_receipts(conn: sqlite3.Connection) -> list[dict]:
    """One row per revenue-eligible order that is not a consignment sale, waiting orders included:
    {order_id, invoice_number, kind ("direct" | "gateway"), settlement_id, receipt_day, booking_day, recognition_day,
    amount (customer_total − fee: its share of a settlement), cogs, packaging_cost, postage_cost, profit}. A day is None when
    it has not happened: not paid or not settled (receipt), waiting for materials (booking). `profit` is None while not booked."""
    statuses = ", ".join("?" for _ in REVENUE_ELIGIBLE_STATUSES)
    rows = conn.execute(
        f"""
        SELECT o.id, o.invoice_number, o.status, o.order_date, o.stock_committed, o.payment_method_id, o.paid_date,
               o.expected_settlement_date, o.settlement_id, o.shipping_charge, o.packaging_cost, o.postage_cost,
               o.transaction_fee, m.settlement_rule, s.settled_date,
               COALESCE(SUM(i.list_price - i.discount_amount), 0) AS items_revenue,
               COALESCE(SUM(i.quantity * i.unit_cost_at_time), 0) AS cogs
        FROM orders AS o
        LEFT JOIN order_items AS i ON i.order_id = o.id
        LEFT JOIN payment_methods AS m ON m.id = o.payment_method_id
        LEFT JOIN settlements AS s ON s.id = o.settlement_id
        WHERE o.status IN ({statuses}) AND o.channel <> ?
        GROUP BY o.id
        ORDER BY o.order_date, o.id
        """,
        [*REVENUE_ELIGIBLE_STATUSES, CONSIGNMENT_CHANNEL],
    ).fetchall()

    result = []
    for row in rows:
        order_day = local_day(row["order_date"], conn)
        direct = row["payment_method_id"] is None or (
            row["expected_settlement_date"] == row["paid_date"]
            if row["expected_settlement_date"] is not None
            else row["settlement_rule"] == "IMMEDIATE"
        )
        receipt = None
        if row["status"] in PAID_STATUSES:
            if direct:
                receipt = parse_calendar_date(row["paid_date"]) if row["paid_date"] else order_day
            elif row["settled_date"]:
                receipt = parse_calendar_date(row["settled_date"])
        booking = order_day if row["stock_committed"] else None
        amount = row["items_revenue"] + row["shipping_charge"] - row["transaction_fee"]
        booked = booking is not None
        result.append(
            {
                "order_id": row["id"],
                "invoice_number": row["invoice_number"],
                "kind": DIRECT if direct else GATEWAY,
                "settlement_id": row["settlement_id"],
                "receipt_day": receipt,
                "booking_day": booking,
                "recognition_day": _recognition_day(receipt, booking),
                "amount": amount,
                "cogs": row["cogs"] if booked else 0,
                "packaging_cost": row["packaging_cost"] if booked else 0,
                "postage_cost": row["postage_cost"] if booked else 0,
                "profit": amount - row["cogs"] - row["packaging_cost"] - row["postage_cost"] if booked else None,
            }
        )
    return result


def consignee_shares(conn: sqlite3.Connection, sales: list[dict] | None = None) -> list[dict]:
    """The same shape per consignee payment allocation (kind "consignee", plus payment_id): `amount` is what was allocated to
    the sale, `profit` its share of the sale's profit (cumulative half-even, in payment order, so a fully paid sale carries
    its profit exactly) and `cogs` the rest. A sale with total 0 has nothing to receive: one row with amount 0 on its day."""
    sales = list_sales(conn) if sales is None else sales
    by_order = {sale["order_id"]: sale for sale in sales}
    allocations = [
        {**dict(row), "day": local_day(row["payment_date"], conn)}
        for row in conn.execute(
            """
            SELECT a.id, a.payment_id, a.order_id, a.amount, p.payment_date
            FROM consignee_payment_allocations AS a JOIN consignee_payments AS p ON p.id = a.payment_id
            """
        )
    ]
    allocations.sort(key=lambda a: (a["day"], a["payment_id"], a["id"]))

    def row_for(sale: dict, payment_id: int | None, day: date, amount: int, profit: int) -> dict:
        booking = parse_calendar_date(sale["order_day"])
        return {
            "order_id": sale["order_id"],
            "invoice_number": sale["invoice_number"],
            "kind": CONSIGNEE,
            "payment_id": payment_id,
            "settlement_id": None,
            "receipt_day": day,
            "booking_day": booking,
            "recognition_day": _recognition_day(day, booking),
            "amount": amount,
            "cogs": amount - profit,
            "packaging_cost": 0,
            "postage_cost": 0,
            "profit": profit,
        }

    result = []
    paid: dict[int, int] = {}
    carried: dict[int, int] = {}
    for allocation in allocations:
        sale = by_order[allocation["order_id"]]
        order_id = sale["order_id"]
        paid[order_id] = paid.get(order_id, 0) + allocation["amount"]
        so_far = round_half_even(Fraction(paid[order_id] * (sale["total"] - sale["cogs"]), sale["total"]))
        result.append(
            row_for(sale, allocation["payment_id"], allocation["day"], allocation["amount"], so_far - carried.get(order_id, 0))
        )
        carried[order_id] = so_far
    for sale in sales:
        if sale["total"] == 0:
            result.append(row_for(sale, None, parse_calendar_date(sale["order_day"]), 0, -sale["cogs"]))
    return result


def load_ledger(conn: sqlite3.Connection) -> dict:
    """Everything the cash figures read, loaded once for any number of ranges."""
    sales = list_sales(conn)
    settlements = [
        {"settlement_id": r["id"], "day": parse_calendar_date(r["settled_date"]), "difference": r["amount_received"] - r["expected_amount"]}
        for r in conn.execute("SELECT id, settled_date, expected_amount, amount_received FROM settlements")
    ]
    # Money that went into a settlement and back to the customer: in no receipt, only counted.
    returned = [
        parse_calendar_date(r["settled_date"])
        for r in conn.execute(
            """
            SELECT s.settled_date FROM orders AS o JOIN settlements AS s ON s.id = o.settlement_id
            WHERE o.status IN ('REFUNDED', 'CANCELLED')
            """
        )
    ]
    return {
        "orders": order_receipts(conn),
        "sales": sales,
        "shares": consignee_shares(conn, sales),
        "settlements": settlements,
        "returned_after_settlement": returned,
    }


def first_activity_day(conn: sqlite3.Connection, ledger: dict) -> date | None:
    """The first local day anything in these figures can happen on (None for an empty shop)."""
    days = [d for row in ledger["orders"] + ledger["shares"] for d in (row["receipt_day"], row["booking_day"]) if d is not None]
    days += [s["day"] for s in ledger["settlements"]]
    for query in (
        "SELECT MIN(order_date) FROM orders",
        "SELECT MIN(expense_date) FROM expenses",
        "SELECT MIN(paid_date) FROM postage_batches",
        "SELECT MIN(movement_date) FROM stock_movements WHERE reason = 'WASTE'",
    ):
        moment = conn.execute(query).fetchone()[0]
        if moment is not None:
            days.append(local_day(moment, conn))
    return min(days, default=None)


def _bridge(ledger: dict, start: date | None, end: date | None, accrual_net_profit: int, difference: int, distributable: int) -> dict:
    """Why the cash figure differs from the accrual one: accrual_net_profit − booked_not_received + received_booked_earlier +
    settlement_difference = distributable_profit; `bridge_difference` is what is left over (0)."""

    def recognised_by_end(row: dict) -> bool:
        return row["recognition_day"] is not None and (end is None or row["recognition_day"] <= end)

    waiting_for_money = [r for r in ledger["orders"] if _in_range(r["booking_day"], start, end) and not recognised_by_end(r)]
    not_received = sum(r["profit"] for r in waiting_for_money)
    not_received_count = len(waiting_for_money)

    received: dict[int, tuple[int, int]] = {}  # per sale, by the range's end: (money, profit carried)
    for share in ledger["shares"]:
        if recognised_by_end(share):
            money, profit = received.get(share["order_id"], (0, 0))
            received[share["order_id"]] = (money + share["amount"], profit + share["profit"])
    for sale in ledger["sales"]:
        if _in_range(parse_calendar_date(sale["order_day"]), start, end):
            money, profit = received.get(sale["order_id"], (0, 0))
            not_received += sale["total"] - sale["cogs"] - profit
            not_received_count += 1 if money < sale["total"] else 0

    earlier = [
        r for r in ledger["orders"] + ledger["shares"]
        if start is not None and _in_range(r["recognition_day"], start, end) and r["booking_day"] < start
    ]
    received_earlier = sum(r["profit"] for r in earlier)

    return {
        "accrual_net_profit": accrual_net_profit,
        "booked_not_received": not_received,
        "booked_not_received_count": not_received_count,
        "received_booked_earlier": received_earlier,
        "received_booked_earlier_count": len({r["order_id"] for r in earlier}),
        "settlement_difference": difference,
        "distributable_profit": distributable,
        "bridge_difference": accrual_net_profit - not_received + received_earlier + difference - distributable,
    }


def statement(conn: sqlite3.Connection, ledger: dict, start_date: str | None = None, end_date: str | None = None) -> dict:
    """The cash statement of the local days start_date..end_date (either may be omitted) from a loaded ledger."""
    start_date = validate_calendar_date(start_date) if start_date is not None else None
    end_date = validate_calendar_date(end_date) if end_date is not None else None
    start = parse_calendar_date(start_date) if start_date else None
    end = parse_calendar_date(end_date) if end_date else None
    rows = ledger["orders"] + ledger["shares"]

    money = {GATEWAY: 0, DIRECT: 0, CONSIGNEE: 0}
    advances_received = advances_released = cogs = packaging = postage = 0
    for row in rows:
        received_here = _in_range(row["receipt_day"], start, end)
        recognised_here = _in_range(row["recognition_day"], start, end)
        if received_here:
            money[row["kind"]] += row["amount"]
            if row["recognition_day"] is None or (end is not None and row["recognition_day"] > end):
                advances_received += row["amount"]
        if recognised_here:
            cogs += row["cogs"]
            packaging += row["packaging_cost"]
            postage += row["postage_cost"]
            if start is not None and row["receipt_day"] < start:
                advances_released += row["amount"]

    difference = sum(s["difference"] for s in ledger["settlements"] if _in_range(s["day"], start, end))
    money_received = money[GATEWAY] + difference + money[DIRECT] + money[CONSIGNEE]
    from_receipts = money_received - advances_received + advances_released - cogs - packaging - postage

    pnl = get_profit_and_loss(conn, start_date, end_date)
    distributable = from_receipts - pnl["postage_variance"] - pnl["refund_losses"] - pnl["waste_cost"] - pnl["operating_expenses"]

    return {
        "start_date": start_date,
        "end_date": end_date,
        "money_gateway": money[GATEWAY],
        "settlement_difference": difference,
        "money_direct": money[DIRECT],
        "money_consignees": money[CONSIGNEE],
        "money_received": money_received,
        "advances_received": advances_received,
        "advances_released": advances_released,
        "cogs": cogs,
        "packaging_cost": packaging,
        "postage_estimated": postage,
        "profit_from_receipts": from_receipts,
        "postage_variance": pnl["postage_variance"],
        "refund_losses": pnl["refund_losses"],
        "waste_cost": pnl["waste_cost"],
        "operating_expenses": pnl["operating_expenses"],
        "distributable_profit": distributable,
        "returned_after_settlement": sum(1 for day in ledger["returned_after_settlement"] if _in_range(day, start, end)),
        "bridge": _bridge(ledger, start, end, pnl["net_profit"], difference, distributable),
    }


def get_cash_profit(conn: sqlite3.Connection, start_date: str | None = None, end_date: str | None = None) -> dict:
    """The cash statement for a range and its bridge to the accrual P&L (see `statement`)."""
    return statement(conn, load_ledger(conn), start_date, end_date)
