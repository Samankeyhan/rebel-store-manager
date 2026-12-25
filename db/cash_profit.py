"""Distributable profit on a cash basis (docs/accounting-rules.md section 9): the P&L's profit, counted when the money has
arrived, and the money still to come. Read-only.
`load_ledger` is the one source: `order_receipts` (one row per order: its money, the day it arrived, the day it was booked,
its costs) and `consignee_shares` (the same shape per consignee payment allocation), plus the settlement differences.
`statement` turns a ledger and a range into the figures; the deductions that are not order-level come from
`reports.get_profit_and_loss`, never from a second formula, and the bridge back to its net_profit closes exactly.
`money_to_come` is the other side of the same rows (what had not arrived by a day), and `reconcile` checks that the two add up
to the P&L.
Payouts are not here: nothing in this module reads `profit_distributions` (`distributions.get_distributable_by_month` adds them)."""

import sqlite3
from datetime import date
from fractions import Fraction

from db.consignments import lines_out_on, list_sales
from db.costing import round_half_even
from db.orders import CONSIGNMENT_CHANNEL, REVENUE_ELIGIBLE_STATUSES
from db.jalali import to_jalali
from db.order_discount import line_revenue_sql
from db.payment_methods import PAID_STATUSES
from db.reports import get_profit_and_loss
from db.timeutil import local_day, parse_calendar_date, refuse_future_day, today_local, validate_calendar_date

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
    amount (customer_total − fee: its share of a settlement), cogs, packaging_cost, postage_cost, profit, sale_day, paid_day,
    settled_day, expected_day, payment_method_id, method_name, settlement_rule, paid_jalali_year, paid_jalali_month}. A day is
    None when it has not happened: not paid or not settled (receipt), waiting for materials (booking). `profit` is None while
    not booked. `sale_day` is the day of the sale itself (ordered_at; the order day when there is none)."""
    statuses = ", ".join("?" for _ in REVENUE_ELIGIBLE_STATUSES)
    rows = conn.execute(
        f"""
        SELECT o.id, o.invoice_number, o.status, o.order_date, o.ordered_at, o.stock_committed, o.payment_method_id,
               o.paid_date, o.expected_settlement_date, o.paid_jalali_year, o.paid_jalali_month, o.settlement_id,
               o.shipping_charge, o.packaging_cost, o.postage_cost, o.transaction_fee,
               m.name AS method_name, m.settlement_rule, s.settled_date,
               COALESCE(SUM({line_revenue_sql(conn, 'i')}), 0) AS items_revenue,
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
        paid = None
        if row["status"] in PAID_STATUSES:
            paid = parse_calendar_date(row["paid_date"]) if row["paid_date"] else order_day
        settled = parse_calendar_date(row["settled_date"]) if row["settled_date"] else None
        receipt = None
        if paid is not None:
            receipt = paid if direct else settled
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
                "sale_day": local_day(row["ordered_at"], conn) if row["ordered_at"] else order_day,
                "paid_day": paid,
                "settled_day": settled,
                "expected_day": parse_calendar_date(row["expected_settlement_date"]) if row["expected_settlement_date"] else None,
                "payment_method_id": row["payment_method_id"],
                "method_name": row["method_name"],
                "settlement_rule": row["settlement_rule"],
                "paid_jalali_year": row["paid_jalali_year"],
                "paid_jalali_month": row["paid_jalali_month"],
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


# ----------------------------------------------------------------------------- money still to come


def _as_of(conn: sqlite3.Connection, as_of: str | None) -> date:
    """The as-of day: today when omitted; a day after today is refused (422 DATE_IN_FUTURE)."""
    if as_of is None:
        return today_local(conn)
    day = parse_calendar_date(as_of)
    refuse_future_day(conn, day, "as_of")
    return day


def _sums(lines: list[dict]) -> dict:
    """Cash and the profit it brings; a line with profit None (not booked yet) is counted in unknown_profit_cash."""
    return {
        "count": len(lines),
        "cash": sum(line["cash"] for line in lines),
        "profit": sum(line["profit"] for line in lines if line["profit"] is not None),
        "unknown_profit_cash": sum(line["cash"] for line in lines if line["profit"] is None),
    }


def _gateway_methods(lines: list[dict], day: date) -> list[dict]:
    """By method (name, id), then by expected date (none last) and, for a monthly method, the Jalali month paid in."""
    grouped: dict[tuple[str, int], dict[tuple, list[dict]]] = {}
    for line in lines:
        monthly = line["settlement_rule"] == "DAY_OF_NEXT_MONTH"
        month = (line["paid_jalali_year"], line["paid_jalali_month"]) if monthly else (None, None)
        method = grouped.setdefault((line["method_name"], line["payment_method_id"]), {})
        method.setdefault((line["expected_day"], *month), []).append(line)

    methods = []
    for (name, method_id), groups in sorted(grouped.items()):
        rows = []
        for (expected, jy, jm), members in sorted(groups.items(), key=lambda g: (g[0][0] is None, g[0][0] or date.min, g[0][1] or 0, g[0][2] or 0)):
            rows.append(
                {
                    "expected_date": expected.isoformat() if expected else None,
                    "jalali_year": jy,
                    "jalali_month": jm,
                    "overdue": expected is not None and expected < day,
                    "waiting_count": sum(1 for line in members if line["profit"] is None),
                    **_sums(members),
                }
            )
        everything = [line for members in groups.values() for line in members]
        methods.append({"payment_method_id": method_id, "name": name, **_sums(everything), "groups": rows})
    return methods


def _consignees_as_of(conn: sqlite3.Connection, ledger: dict, day: date) -> dict:
    """What consignees owed at the end of `day`, the profit that money will bring, and the goods they still held."""
    received: dict[int, tuple[int, int]] = {}  # per sale, by the day: (money, profit carried)
    for share in ledger["shares"]:
        if share["receipt_day"] <= day:
            money, profit = received.get(share["order_id"], (0, 0))
            received[share["order_id"]] = (money + share["amount"], profit + share["profit"])

    keys = ("sale_count", "owed", "profit", "units_out", "value_out_cost", "value_out_price")
    figures: dict[int, dict] = {}

    def entry(consignee_id: int) -> dict:
        return figures.setdefault(consignee_id, dict.fromkeys(keys, 0))

    for sale in ledger["sales"]:
        if parse_calendar_date(sale["order_day"]) > day:
            continue
        money, profit = received.get(sale["order_id"], (0, 0))
        owed, to_come = sale["total"] - money, sale["total"] - sale["cogs"] - profit
        if owed or to_come:
            row = entry(sale["consignee_id"])
            row["owed"] += owed
            row["profit"] += to_come
            row["sale_count"] += 1 if owed else 0
    for line in lines_out_on(conn, day):
        row = entry(line["consignee_id"])
        row["units_out"] += line["out"]
        row["value_out_cost"] += line["out_value_cost"]
        row["value_out_price"] += line["out_value_price"]

    rows = [
        {"consignee_id": r["id"], "consignee_name": r["name"], **figures[r["id"]]}
        for r in conn.execute("SELECT id, name FROM consignees ORDER BY name, id")
        if r["id"] in figures
    ]
    return {**{key: sum(r[key] for r in rows) for key in keys}, "rows": rows}


def _timeline(gateway: list[dict], undated: list[dict], day: date) -> list[dict]:
    """The total by the Jalali month the money is expected in: overdue under the as-of day's month, `undated` (and a gateway
    line with no expected date) under no month, last."""
    buckets: dict[tuple[int, int] | None, list[dict]] = {}
    for line in gateway:
        expected = line["expected_day"]
        key = None if expected is None else to_jalali(max(expected, day))[:2]
        buckets.setdefault(key, []).append(line)
    if undated:
        buckets.setdefault(None, []).extend(undated)

    rows = []
    for key in sorted(buckets, key=lambda k: (k is None, k or (0, 0))):
        lines = buckets[key]
        figures = _sums(lines)
        del figures["count"]
        rows.append(
            {
                "jalali_year": key[0] if key else None,
                "jalali_month": key[1] if key else None,
                "overdue_cash": sum(
                    line["cash"] for line in lines if line.get("expected_day") is not None and line["expected_day"] < day
                ),
                **figures,
            }
        )
    return rows


def money_to_come(conn: sqlite3.Connection, ledger: dict, day: date) -> dict:
    """The money still to come at the end of the local day `day`, from a loaded ledger (accounting-rules section 9)."""
    gateway: list[dict] = []
    unpaid: list[dict] = []
    advances: list[dict] = []
    direct_unrecorded: list[int] = []
    for row in ledger["orders"]:
        booked = row["booking_day"] is not None and row["booking_day"] <= day
        if row["receipt_day"] is not None and row["receipt_day"] <= day:
            if not booked:
                advances.append(row)
            if row["kind"] == DIRECT and row["payment_method_id"] is not None and (
                row["settled_day"] is None or row["settled_day"] > day
            ):
                direct_unrecorded.append(row["amount"])
            continue
        paid = row["paid_day"] is not None and row["paid_day"] <= day
        if not paid and row["sale_day"] > day:
            continue
        line = {**row, "cash": row["amount"], "profit": row["profit"] if booked else None}
        (gateway if paid else unpaid).append(line)

    consignees = _consignees_as_of(conn, ledger, day)
    owed_lines = [{"cash": r["owed"], "profit": r["profit"]} for r in consignees["rows"] if r["owed"] or r["profit"]]
    everything = gateway + unpaid + owed_lines
    unpaid.sort(key=lambda line: (line["sale_day"], line["order_id"]))
    advances.sort(key=lambda row: (row["receipt_day"], row["order_id"]))
    total = _sums(everything)
    del total["count"]
    overdue = [line for line in gateway if line["expected_day"] is not None and line["expected_day"] < day]

    return {
        "as_of": day.isoformat(),
        "gateway": {
            **_sums(gateway),
            "overdue_count": len(overdue),
            "overdue_cash": sum(line["cash"] for line in overdue),
            "direct_unrecorded": {"count": len(direct_unrecorded), "cash": sum(direct_unrecorded)},
            "methods": _gateway_methods(gateway, day),
        },
        "unpaid": {
            **_sums(unpaid),
            "oldest_day": unpaid[0]["sale_day"].isoformat() if unpaid else None,
            "orders": [
                {
                    "order_id": line["order_id"],
                    "invoice_number": line["invoice_number"],
                    "sale_day": line["sale_day"].isoformat(),
                    "method_name": line["method_name"],
                    "cash": line["cash"],
                    "profit": line["profit"],
                }
                for line in unpaid
            ],
        },
        "consignees": consignees,
        "advances": {
            "count": len(advances),
            "cash": sum(row["amount"] for row in advances),
            "orders": [
                {
                    "order_id": row["order_id"],
                    "invoice_number": row["invoice_number"],
                    "receipt_day": row["receipt_day"].isoformat(),
                    "cash": row["amount"],
                }
                for row in advances
            ],
        },
        "total": total,
        "timeline": _timeline(gateway, unpaid + owed_lines, day),
    }


def get_money_to_come(conn: sqlite3.Connection, as_of: str | None = None) -> dict:
    """The money still to come as of a day (default today): see `money_to_come`."""
    return money_to_come(conn, load_ledger(conn), _as_of(conn, as_of))


def reconciliation(conn: sqlite3.Connection, ledger: dict, day: date) -> dict:
    """accrual net profit through `day` = distributable profit through it + profit still to come − settlement differences;
    `difference` is what is left over (0). Advances are in neither profit figure and are only shown."""
    cash = statement(conn, ledger, None, day.isoformat())
    come = money_to_come(conn, ledger, day)
    accrual = cash["bridge"]["accrual_net_profit"]
    return {
        "as_of": day.isoformat(),
        "accrual_net_profit": accrual,
        "distributable_profit": cash["distributable_profit"],
        "profit_to_come": come["total"]["profit"],
        "settlement_differences": cash["settlement_difference"],
        "difference": accrual - (cash["distributable_profit"] + come["total"]["profit"] - cash["settlement_difference"]),
        "advances": come["advances"]["cash"],
    }


def reconcile(conn: sqlite3.Connection, as_of: str | None = None) -> dict:
    """The reconciliation as of a day (default today): see `reconciliation`."""
    return reconciliation(conn, load_ledger(conn), _as_of(conn, as_of))
