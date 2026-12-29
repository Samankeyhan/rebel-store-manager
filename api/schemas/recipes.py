from pydantic import BaseModel, ConfigDict

from api.schemas.common import PositiveQuantity, Rial


class RecipeItemOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    product_id: int
    material_id: int
    quantity_needed: float
    cost_basis: str
    material_name: str
    material_type: str
    material_unit: str
    material_unit_cost: Rial
    # how many units a cost of this material is the price of: 1, or 1000 (accounting rules section 28)
    material_cost_per: int


class RecipeOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[RecipeItemOut]
    unit_cost_at_qty_1: Rial
    unit_cost_at_batch_qty: Rial


class RecipeItemCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    material_id: int
    quantity_needed: PositiveQuantity
    cost_basis: str = "PER_UNIT"


class RecipeItemUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quantity_needed: PositiveQuantity
    # None (or omitted) keeps the line's existing cost_basis.
    cost_basis: str | None = None
