from pydantic import BaseModel, ConfigDict, Field

from api.schemas.common import Money, Rial


class _BankModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BankBalanceOut(_BankModel):
    id: int
    jalali_year: int
    jalali_month: int
    balance_day: str
    amount: Rial
    materials_value_at_cost: Rial
    products_value_at_cost: Rial
    stock_value_at_cost: Rial
    stock_valued_at: str
    note: str | None
    created_at: str
    updated_at: str | None


class BankMonthOut(_BankModel):
    """One ended month; `entry` is its saved bank balance, or null."""

    jalali_year: int
    jalali_month: int
    balance_day: str
    entry: BankBalanceOut | None


class MissingBankMonthOut(_BankModel):
    jalali_year: int
    jalali_month: int
    balance_day: str


class BankBalancesOut(_BankModel):
    months: list[BankMonthOut]
    missing_month: MissingBankMonthOut | None


class BankBalanceSave(_BankModel):
    amount: Money
    note: str | None = Field(default=None, max_length=500)
