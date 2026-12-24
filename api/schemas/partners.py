from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from api.schemas.common import DateStr, Money, NamedOut, Rial

MovementKind = Literal["WITHDRAWAL", "DEPOSIT"]


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PartnerOut(NamedOut):
    model_config = ConfigDict(extra="forbid")

    id: int
    name: str
    current_percentage: float
    phone: str | None
    email: str | None
    notes: str | None
    is_active: int
    created_at: str
    updated_at: str | None


class PartnerCreate(_In):
    name: str
    current_percentage: float
    phone: str | None = None
    email: str | None = None
    notes: str | None = None


class PartnerUpdate(_In):
    """Omitted = unchanged; phone and notes are cleared with null. The name cannot be cleared."""

    name: str | None = None
    phone: str | None = None
    notes: str | None = None


# ---------------------------------------------------------------- balances (accounting-rules section 11)


class _Money(_Out):
    earned: Rial
    earned_accrual: Rial
    withdrawn: Rial
    deposited: Rial
    balance: Rial


class PartnerBalanceOut(_Money):
    partner_id: int
    name: str
    is_active: int
    share_bp: int
    leaving: int
    has_history: int


class PartnerTotalsOut(_Money):
    pass


class PartnerBalancesOut(_Out):
    today: str
    partners: list[PartnerBalanceOut]
    total: PartnerTotalsOut
    unallocated: Rial
    available: Rial
    has_share_set: int


class ProfitToComeShareOut(_Out):
    partner_id: int
    name: str
    is_active: int
    share_bp: int
    amount: Rial
    last_share_bp: int
    last_amount: Rial


class ProfitToComeSharesOut(_Out):
    """Each partner's share of the profit still to come, under today's shares (information; changes no balance)."""

    as_of: str
    profit_to_come: Rial
    unknown_profit_cash: Rial
    has_share_set: int
    partners: list[ProfitToComeShareOut]


class PartnerMovementOut(_Out):
    id: int
    partner_id: int
    partner_name: str
    kind: MovementKind
    amount: Rial
    movement_date: str
    day: str
    note: str | None
    distribution_share_id: int | None
    distribution_id: int | None
    from_payout: int
    created_at: str
    updated_at: str | None


class PartnerMonthOut(_Money):
    """`balance` is the running balance at the end of the month."""

    jalali_year: int
    jalali_month: int
    start_date: str
    end_date: str
    distributable_profit: Rial
    share_bp: int


class PartnerDetailOut(PartnerBalanceOut):
    today: str
    months: list[PartnerMonthOut]
    movements: list[PartnerMovementOut]


# ---------------------------------------------------------------- withdrawals and deposits


class PartnerMovementCreate(_In):
    partner_id: int
    kind: MovementKind
    amount: Money
    movement_date: DateStr
    note: str | None = None


class PartnerMovementUpdate(_In):
    kind: MovementKind | None = None
    amount: Money | None = None
    movement_date: DateStr | None = None
    note: str | None = None


class PartnerMovementPreviewIn(_In):
    partner_id: int
    kind: MovementKind
    amount: Money
    exclude_movement_id: int | None = None


class PartnerMovementPreviewOut(_Out):
    balance_before: Rial
    balance_after: Rial
    advance_after: Rial
    makes_or_deepens_advance: int


# ---------------------------------------------------------------- shares


class ShareLineOut(_Out):
    partner_id: int
    partner_name: str
    basis_points: int


class ShareSetOut(_Out):
    id: int
    effective_from: str
    jalali_year: int
    jalali_month: int
    note: str | None
    editable: int
    deletable: int
    lines: list[ShareLineOut]


class ShareSetsOut(_Out):
    sets: list[ShareSetOut]
    current_set_id: int | None
    current_jalali_year: int
    current_jalali_month: int


class ShareLineIn(_In):
    partner_id: int
    basis_points: int = Field(strict=True)


class NewPartnerShareIn(_In):
    name: str
    basis_points: int = Field(strict=True)


class ShareSetCreate(_In):
    jalali_year: int = Field(strict=True, ge=1300, le=1600)
    jalali_month: int = Field(strict=True, ge=1, le=12)
    lines: list[ShareLineIn]
    new_partners: list[NewPartnerShareIn] = []
    note: str | None = None
