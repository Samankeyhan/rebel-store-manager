from pydantic import BaseModel, ConfigDict

from api.schemas.common import DateStr, Rial


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ClosingSpanOut(_Model):
    id: int
    period_start: str
    period_end: str


class ClosingForDayOut(_Model):
    """The closing (not reopened) whose period contains the day, or null. For a warning only: it refuses nothing."""

    closing: ClosingSpanOut | None


class ClosingPreviewIn(_Model):
    period_end: DateStr


class ClosingPreviewOut(_Model):
    period_start: str
    period_end: str
    net_profit: Rial
    distributable_profit: Rial


class ClosingCreate(_Model):
    period_end: DateStr
    note: str | None = None


class ClosingReopen(_Model):
    note: str | None = None


class ClosingOut(_Model):
    id: int
    period_start: str
    period_end: str
    closed_at: str
    net_profit_at_closing: Rial
    distributable_at_closing: Rial | None
    note: str | None
    reopened_at: str | None
    reopen_note: str | None
    distribution_id: int | None
    paid_amount: Rial | None
    net_profit_now: Rial
    change_since_closing: Rial
    distributable_now: Rial
    distributable_change: Rial | None
    can_reopen: int
