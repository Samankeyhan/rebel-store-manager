"""The money position: what the business has, what it owes and what it is worth at the end of each month that has a bank
balance (docs/accounting-rules.md section 26). Read-only; nothing here is stored except the bank balance and the stock value
`db/bank_balances.py` froze with it.
  has  = bank balance + money still to come (without orders not yet made) + stock at cost + goods a consignee holds, at cost
  owes = what was owed to suppliers that day + money received for orders not yet made (advances)
  worth = has − owes
Between two saved months the change in worth is explained: accrual net profit + settlement differences − withdrawals +
deposits = expected; the rest is `unexplained` (spending not recorded, stocktake corrections, «ثبت بها», purchased
services not yet consumed...). The cash profit and the summary «withdrawn over profit» are for information."""

import sqlite3
from datetime import date, timedelta

from db.bank_balances import list_bank_balances, missing_last_month
from db.cash_profit import load_ledger, money_to_come, statement
from db.partner_money import movement_totals
from db.supplier_payments import payables_as_of


def _change(conn: sqlite3.Connection, ledger: dict, previous: dict, day: date, worth: int) -> dict:
    """How worth moved since the previous saved month, and why (the span is the day after the previous month's day through
    `day`, so a month that was not saved is inside one span)."""
    start = previous["day"] + timedelta(days=1)
    cash = statement(conn, ledger, start.isoformat(), day.isoformat())
    moves = movement_totals(conn, start, day)
    accrual = cash["bridge"]["accrual_net_profit"]
    expected = accrual + cash["settlement_difference"] - moves["withdrawn"] + moves["deposited"]
    change = worth - previous["worth"]
    net_withdrawn = moves["withdrawn"] - moves["deposited"]
    return {
        "previous_balance_day": previous["day"].isoformat(),
        "previous_worth": previous["worth"],
        "change": change,
        "accrual_net_profit": accrual,
        "settlement_differences": cash["settlement_difference"],
        "withdrawn": moves["withdrawn"],
        "deposited": moves["deposited"],
        "expected": expected,
        "unexplained": change - expected,
        "distributable_profit": cash["distributable_profit"],
        "net_withdrawn": net_withdrawn,
        "withdrawn_over_profit": net_withdrawn - cash["distributable_profit"],
    }


def get_money_position(conn: sqlite3.Connection) -> dict:
    """{rows, missing_month}: one row per saved bank balance, oldest first. The first row has no `change`."""
    ledger = load_ledger(conn)
    rows: list[dict] = []
    previous: dict | None = None
    for entry in list_bank_balances(conn):
        day = date.fromisoformat(entry["balance_day"])
        to_come = money_to_come(conn, ledger, day)
        # an order that waits for materials has not left the stock, so its money is not a receivable yet
        receivables = to_come["total"]["cash"] - to_come["total"]["unknown_profit_cash"]
        goods_out = to_come["consignees"]["value_out_cost"]
        payables = payables_as_of(conn, day)
        advances = to_come["advances"]["cash"]
        has = entry["amount"] + receivables + entry["stock_value_at_cost"] + goods_out
        owes = payables + advances
        worth = has - owes
        row = {
            "jalali_year": entry["jalali_year"],
            "jalali_month": entry["jalali_month"],
            "balance_day": entry["balance_day"],
            "note": entry["note"],
            "bank_balance": entry["amount"],
            "to_come_cash": receivables,
            "to_come_unknown_cash": to_come["total"]["unknown_profit_cash"],
            "stock_materials_at_cost": entry["materials_value_at_cost"],
            "stock_products_at_cost": entry["products_value_at_cost"],
            "stock_at_cost": entry["stock_value_at_cost"],
            "stock_valued_at": entry["stock_valued_at"],
            "goods_out_at_cost": goods_out,
            "has": has,
            "payables": payables,
            "advances": advances,
            "owes": owes,
            "worth": worth,
            "change": None if previous is None else _change(conn, ledger, previous, day, worth),
        }
        rows.append(row)
        previous = {"day": day, "worth": worth}
    return {"rows": rows, "missing_month": missing_last_month(conn)}
