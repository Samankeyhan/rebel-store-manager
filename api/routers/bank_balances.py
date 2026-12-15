import sqlite3

from fastapi import APIRouter, Depends

from api.deps import get_db
from api.schemas.bank_balances import BankBalanceOut, BankBalanceSave, BankBalancesOut
from db.bank_balances import list_bank_balances, list_bank_months, missing_last_month, save_bank_balance

router = APIRouter(tags=["bank-balances"])


@router.get("/bank-balances", response_model=BankBalancesOut)
def read_bank_balances(conn: sqlite3.Connection = Depends(get_db)) -> BankBalancesOut:
    """Every ended month from the first with any activity, with its saved bank balance (or null), and the month whose
    balance is missing, if the one that just ended has none (accounting-rules section 26)."""
    return BankBalancesOut.model_validate({"months": list_bank_months(conn), "missing_month": missing_last_month(conn)})


@router.put("/bank-balances/{jalali_year}/{jalali_month}", response_model=BankBalanceOut)
def put_bank_balance(
    jalali_year: int, jalali_month: int, body: BankBalanceSave, conn: sqlite3.Connection = Depends(get_db)
) -> BankBalanceOut:
    """Save (or change) the bank balance of an ended month; the stock value is frozen when the month is first saved."""
    entry_id = save_bank_balance(conn, jalali_year, jalali_month, body.amount, body.note)
    return BankBalanceOut.model_validate(next(e for e in list_bank_balances(conn) if e["id"] == entry_id))
