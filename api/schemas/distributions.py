from pydantic import BaseModel, ConfigDict

from api.schemas.common import Rial


class DistributionListOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    distribution_date: str
    period_start: str
    period_end: str
    total_profit_available: Rial
    total_amount_distributed: Rial
    notes: str | None
    # The period's net profit computed now, and now − total_profit_available (accounting-rules section 11).
    period_net_profit_now: Rial
    change_since_distribution: Rial


class DistributionShareOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    distribution_id: int
    partner_id: int
    percentage_at_time: float
    amount: Rial
    partner_name: str


class DistributionDetailOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    distribution_date: str
    period_start: str
    period_end: str
    total_profit_available: Rial
    total_amount_distributed: Rial
    notes: str | None
    shares: list[DistributionShareOut]


class UndistributedProfitOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    undistributed_profit: Rial
    as_of: str
