"""Consignees, hand-overs, returns, sales and payments on the wire (docs/accounting-rules.md section 24). Money is integer
Rial; a discount is in basis points (3000 = 30%)."""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, Strict, field_validator

from api.schemas.common import DateStr, Money, NamedOut, Rial, WholeQuantity
from api.schemas.purchases import SupplierPaymentMethod

Bps = Annotated[int, Strict(), Field(ge=0, le=10000, description="Basis points off the retail price: 3000 = 30%")]


# ----------------------------------------------------------------------------- consignees


class ConsigneeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    default_discount_bps: Bps = 0
    phone: str | None = None
    notes: str | None = None


class ConsigneeUpdate(BaseModel):
    """Only the fields present in the body change. phone and notes can be cleared with null; the rest cannot."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    default_discount_bps: Bps | None = None
    phone: str | None = None
    notes: str | None = None
    is_active: Annotated[int, Strict(), Field(ge=0, le=1)] | None = None

    @field_validator("name", "default_discount_bps", "is_active")
    @classmethod
    def _not_null(cls, value, info):
        if value is None:
            raise ValueError(f"{info.field_name} cannot be cleared")
        return value


class ConsigneeOut(NamedOut):
    """A consignee and the goods it still holds (units and value at cost and at price; not P&L)."""

    model_config = ConfigDict(extra="forbid")

    id: int
    name: str
    default_discount_bps: int
    phone: str | None
    notes: str | None
    is_active: int
    created_at: str
    updated_at: str | None
    units_out: int
    value_out_cost: Rial
    value_out_price: Rial
    # what the consignee owes now: its PENDING sales minus the payments allocated to them (section 24)
    owed: Rial


class OpenLineOut(BaseModel):
    """A hand-over line that still has units out."""

    model_config = ConfigDict(extra="forbid")

    line_id: int
    consignment_id: int
    consignment_number: str
    consignee_id: int
    handover_date: str
    handover_day: str
    product_id: int
    product_name: str
    made_to_order: int
    quantity: int
    list_unit_price: Rial
    unit_price: Rial
    unit_cost: Rial
    sold: int
    returned: int
    out: int
    out_value_cost: Rial
    out_value_price: Rial


class ConsigneeReturnOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    consignment_id: int
    consignment_number: str
    consignment_line_id: int
    product_id: int
    product_name: str
    return_date: str
    return_day: str
    quantity: int
    notes: str | None


# ----------------------------------------------------------------------------- hand-overs


class HandoverLineIn(BaseModel):
    """`unit_price` omitted or null = the default: retail × (10000 − discount) / 10000, half-even to the Rial."""

    model_config = ConfigDict(extra="forbid")

    product_id: Annotated[int, Strict()]
    quantity: WholeQuantity
    unit_price: Money | None = None


class HandoverCreate(BaseModel):
    """`discount_bps` omitted or null = the consignee's default; the date omitted = now (today or past, never later)."""

    model_config = ConfigDict(extra="forbid")

    consignee_id: Annotated[int, Strict()]
    handover_date: DateStr | None = None
    discount_bps: Bps | None = None
    notes: str | None = None
    lines: Annotated[list[HandoverLineIn], Field(min_length=1)]


class HandoverLineEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line_id: Annotated[int, Strict()]
    unit_price: Money


class HandoverUpdate(BaseModel):
    """Only the fields present change: the day, the note (null clears it) and the price of lines. No stock or money moves."""

    model_config = ConfigDict(extra="forbid")

    handover_date: DateStr | None = None
    notes: str | None = None
    lines: list[HandoverLineEdit] | None = None

    @field_validator("handover_date", "lines")
    @classmethod
    def _not_null(cls, value, info):
        if value is None:
            raise ValueError(f"{info.field_name} cannot be cleared")
        return value


class HandoverCancel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str


class BlockerOut(BaseModel):
    """A rule that refuses the action now: the ErrorCode the write would answer with, and its details."""

    model_config = ConfigDict(extra="forbid")

    code: str
    details: dict[str, Any]


class HandoverLineOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    product_id: int
    product_name: str
    made_to_order: int
    quantity: int
    list_unit_price: Rial
    unit_price: Rial
    unit_cost: Rial
    made_quantity: int
    sold: int
    returned: int
    out: int
    line_total_price: Rial
    line_total_cost: Rial
    out_value_cost: Rial
    out_value_price: Rial


class HandoverReturnOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    consignment_line_id: int
    product_id: int
    product_name: str
    return_date: str
    return_day: str
    quantity: int
    notes: str | None


class HandoverSummaryOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    consignment_number: str
    consignee_id: int
    consignee_name: str
    handover_date: str
    handover_day: str
    discount_bps: int
    notes: str | None
    status: str
    cancel_reason: str | None
    cancelled_at: str | None
    from_order_id: int | None
    created_at: str
    units: int
    units_out: int
    total_price: Rial
    total_cost: Rial
    value_out_cost: Rial
    value_out_price: Rial


class HandoverOut(HandoverSummaryOut):
    lines: list[HandoverLineOut]
    returns: list[HandoverReturnOut]


class ConsigneeDetailOut(ConsigneeOut):
    open_lines: list[OpenLineOut]
    handovers: list[HandoverSummaryOut]
    returns: list[ConsigneeReturnOut]
    sales: list["SaleOut"]
    payments: list["ConsigneePaymentOut"]


class HandoverPreviewLineOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: int
    product_id: int
    product_name: str
    made_to_order: int
    quantity: int
    list_unit_price: Rial
    unit_price: Rial
    # None while the line cannot be priced (a blocker explains)
    unit_cost: Rial | None
    from_stock: int | None
    to_make: int | None
    line_total_price: Rial
    line_total_cost: Rial | None


class HandoverPreviewMaterialOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: int
    name: str
    unit: str
    quantity: float
    unit_cost: Rial
    # how many units a cost of this material is the price of: 1, or 1000 (accounting rules section 28)
    cost_per: int
    stock: float


class HandoverPreviewOut(BaseModel):
    """What the hand-over would freeze and take; `blockers` is empty when it may be recorded."""

    model_config = ConfigDict(extra="forbid")

    consignee_id: int
    consignee_name: str
    handover_date: str
    handover_day: str
    discount_bps: int
    blockers: list[BlockerOut]
    lines: list[HandoverPreviewLineOut]
    materials: list[HandoverPreviewMaterialOut]
    total_price: Rial
    total_cost: Rial


class CancelItemOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: int
    name: str
    quantity: float
    unit: str | None = None
    unit_cost_before: Rial | None
    unit_cost_after: Rial | None
    # how many units a cost of this material is the price of: 1, or 1000 (accounting rules section 28)
    cost_per: int = 1


class HandoverCancelPreviewOut(BaseModel):
    """What cancelling the hand-over puts back; `blockers` is empty when it may be cancelled."""

    model_config = ConfigDict(extra="forbid")

    consignment_id: int
    consignment_number: str
    status: str
    blockers: list[BlockerOut]
    products: list[CancelItemOut]
    materials: list[CancelItemOut]


# ----------------------------------------------------------------------------- returns


class ReturnLineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    consignment_line_id: Annotated[int, Strict()]
    quantity: WholeQuantity


class ConsigneeReturnCreate(BaseModel):
    """Unsold units coming back into stock; the date omitted = now (today or past, never before the hand-over)."""

    model_config = ConfigDict(extra="forbid")

    return_date: DateStr | None = None
    notes: str | None = None
    lines: Annotated[list[ReturnLineIn], Field(min_length=1)]


class ReturnPreviewLineOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: int
    line_id: int
    product_id: int
    product_name: str
    consignment_id: int
    consignment_number: str
    quantity: int
    out: int
    unit_cost: Rial
    stock_before: float
    stock_after: float
    unit_cost_before: Rial | None
    unit_cost_after: Rial | None


class ConsigneeReturnPreviewOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    consignee_id: int
    consignee_name: str
    return_date: str
    return_day: str
    blockers: list[BlockerOut]
    lines: list[ReturnPreviewLineOut]


# ----------------------------------------------------------------------------- sales


class SaleLineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    consignment_line_id: Annotated[int, Strict()]
    quantity: WholeQuantity


class ConsigneeSaleCreate(BaseModel):
    """What the consignee reported sold; the day omitted = now (today or past, never before the hand-over)."""

    model_config = ConfigDict(extra="forbid")

    sale_date: DateStr | None = None
    notes: str | None = None
    lines: Annotated[list[SaleLineIn], Field(min_length=1)]


class SalePreviewLineOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: int
    line_id: int
    product_id: int
    product_name: str
    consignment_id: int
    consignment_number: str
    quantity: int
    out: int
    unit_price: Rial
    unit_cost: Rial
    line_total: Rial
    line_cost: Rial


class SalePreviewOut(BaseModel):
    """What the sale would book (revenue, COGS, profit); `blockers` is empty when it may be recorded."""

    model_config = ConfigDict(extra="forbid")

    consignee_id: int
    consignee_name: str
    sale_date: str
    sale_day: str
    blockers: list[BlockerOut]
    lines: list[SalePreviewLineOut]
    revenue: Rial
    cogs: Rial
    profit: Rial


class SaleOut(BaseModel):
    """A consignment sale (an order with channel CONSIGNMENT) with what the consignee has paid of it."""

    model_config = ConfigDict(extra="forbid")

    order_id: int
    invoice_number: str | None
    consignee_id: int
    order_date: str
    order_day: str
    status: str
    notes: str | None
    total: Rial
    cogs: Rial
    units: int
    paid: Rial
    outstanding: Rial
    payment_status: Literal["UNPAID", "PARTIAL", "PAID"]


# ----------------------------------------------------------------------------- payments


class PaymentAllocationIn(BaseModel):
    """The part of a payment that pays one consignment sale (an order)."""

    model_config = ConfigDict(extra="forbid")

    order_id: Annotated[int, Strict()]
    amount: Money


class ConsigneePaymentCreate(BaseModel):
    """Money received from a consignee. `allocations` must add up to `amount` exactly; omitted = oldest open sale first. No
    advances: never more than the consignee owes."""

    model_config = ConfigDict(extra="forbid")

    consignee_id: Annotated[int, Strict()]
    payment_date: DateStr
    amount: Money
    method: SupplierPaymentMethod
    reference: str | None = None
    note: str | None = None
    allocations: list[PaymentAllocationIn] | None = None


class ConsigneePaymentUpdate(BaseModel):
    """Only these change; the amount and the allocations never do (delete and record again)."""

    model_config = ConfigDict(extra="forbid")

    payment_date: DateStr | None = None
    method: SupplierPaymentMethod | None = None
    reference: str | None = None
    note: str | None = None

    @field_validator("payment_date", "method")
    @classmethod
    def _not_null(cls, value, info):
        if value is None:
            raise ValueError(f"{info.field_name} cannot be cleared")
        return value


class PaymentAllocationOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    order_id: int
    amount: Rial
    invoice_number: str | None
    order_day: str


class ConsigneePaymentOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    consignee_id: int
    consignee_name: str
    payment_date: str
    payment_day: str
    amount: Rial
    method: SupplierPaymentMethod
    reference: str | None
    note: str | None
    created_at: str
    updated_at: str | None
    allocations: list[PaymentAllocationOut]


class AllocationPreviewOut(BaseModel):
    """One sale an amount would pay, oldest first (what the form shows before the payment is recorded)."""

    model_config = ConfigDict(extra="forbid")

    order_id: int
    invoice_number: str | None
    order_day: str
    outstanding: Rial
    amount: Rial


# ----------------------------------------------------------------------------- summary


class ConsignmentSummaryRowOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    consignee_id: int
    consignee_name: str
    is_active: int
    units_out: int
    value_out_cost: Rial
    value_out_price: Rial
    owed: Rial
    sales_count: int
    sales_total: Rial
    payments_count: int
    payments_total: Rial


class ConsignmentSummaryOut(BaseModel):
    """Per consignee and in total: the goods still out and what is owed now, and for the range the sales reported and the money
    received. Payments are cash received, never P&L and never part of a settlement."""

    model_config = ConfigDict(extra="forbid")

    consignees: list[ConsignmentSummaryRowOut]
    units_out: int
    value_out_cost: Rial
    value_out_price: Rial
    owed: Rial
    sales_count: int
    sales_total: Rial
    payments_count: int
    payments_total: Rial


ConsigneeDetailOut.model_rebuild()
