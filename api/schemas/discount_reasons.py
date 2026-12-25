from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, Strict

from api.schemas.common import Money, NamedOut, Rial


class DefaultDiscountOut(BaseModel):
    """What the sale form fills in when the reason is picked: an amount (Rial) or a percent (basis points), one of them."""

    model_config = ConfigDict(extra="forbid")

    amount: Rial | None
    percent_bps: int | None


class DefaultDiscountIn(BaseModel):
    """`amount` (over 0) or `percent_bps` (1..10000), exactly one of them."""

    model_config = ConfigDict(extra="forbid")

    amount: Money | None = None
    percent_bps: Annotated[int, Strict(), Field(ge=1, le=10000)] | None = None


class DiscountReasonOut(NamedOut):
    model_config = ConfigDict(extra="forbid")

    id: int
    name: str
    is_active: int
    default_discount: DefaultDiscountOut | None
    created_at: str
    updated_at: str | None


class DiscountReasonCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    default_discount: DefaultDiscountIn | None = None


class DiscountReasonUpdate(BaseModel):
    """Only the fields sent change. `default_discount` null = no default; null for the other two = unchanged."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    is_active: bool | None = None
    default_discount: DefaultDiscountIn | None = None
