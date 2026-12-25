from pydantic import BaseModel, ConfigDict

from api.schemas.common import NamedOut


class DiscountReasonOut(NamedOut):
    model_config = ConfigDict(extra="forbid")

    id: int
    name: str
    is_active: int
    created_at: str
    updated_at: str | None


class DiscountReasonCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str


class DiscountReasonUpdate(BaseModel):
    """Only the fields sent change; neither can be cleared (null = unchanged)."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    is_active: bool | None = None
