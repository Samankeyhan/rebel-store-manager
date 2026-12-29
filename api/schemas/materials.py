from typing import Literal

from pydantic import BaseModel, ConfigDict

from api.schemas.common import Money, NamedOut, Quantity, Rial


class MaterialOut(NamedOut):
    model_config = ConfigDict(extra="forbid")

    id: int
    name: str
    type: str
    unit: str
    current_stock: float | None
    # Quantity in the material's unit; null = no minimum (SERVICE: always null).
    min_stock: float | None
    # 1 = low stock (db/materials.py: active STOCK at stock <= 0 or <= min_stock).
    is_low_stock: int
    # The price of `cost_per` units.
    unit_cost: Rial
    # how many units a cost of this material is the price of: 1, or 1000 (accounting rules section 28)
    cost_per: int
    is_active: int
    category_id: int | None
    category_name: str | None
    parent_category_id: int | None
    parent_category_name: str | None
    created_at: str
    updated_at: str | None


class MaterialCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    type: str
    # The price of `cost_per` units: 1000 for a STOCK material counted in ml or grams, whose price per unit is no whole Rial.
    unit_cost: Money
    cost_per: Literal[1, 1000] = 1
    unit: str = "piece"
    initial_stock: Quantity | None = None
    category_id: int | None = None
    # Optional minimum stock in the material's unit; null/omitted = none.
    # STOCK only: a SERVICE material with a minimum is a 422 (field "min_stock").
    min_stock: Quantity | None = None


class MaterialCostSet(BaseModel):
    """«ثبت بها»: the cost (the price of its `cost_per` units) of a material that is still at 0, in Rial (at least 1).
    A material that already has a cost is a 409 COST_ALREADY_SET; 0 or less is a 422 (field "unit_cost")."""

    model_config = ConfigDict(extra="forbid")

    unit_cost: Money


class MaterialCostCorrection(BaseModel):
    """«اصلاح بها»: the new cost (the price of its `cost_per` units), in Rial (at least 1), and the cost that was shown when the owner typed it."""

    model_config = ConfigDict(extra="forbid")

    unit_cost: Money
    expected_unit_cost: Money


class MaterialUpdate(BaseModel):
    """The name and min_stock are editable: omitted = unchanged; min_stock null = clear, the name cannot be cleared.
    Negative, non-number or a minimum on a SERVICE material: 422 (field "min_stock")."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    min_stock: Quantity | None = None
