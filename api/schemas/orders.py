from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, Strict, StrictInt

from api.schemas.closings import ClosingSpanOut
from api.schemas.common import DateStr, Money, Rial, WholeQuantity


class ConsignmentPaymentOut(BaseModel):
    """What the consignee has paid of a consignment sale; the status is UNPAID, PARTIAL or PAID."""

    model_config = ConfigDict(extra="forbid")

    paid: Rial
    outstanding: Rial
    status: Literal["UNPAID", "PARTIAL", "PAID"]


class OrderListItemOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    invoice_number: str | None
    order_date: str
    status: str
    channel: str
    customer_name: str | None
    shipping_charge: Rial
    postage_cost: Rial
    transaction_fee: Rial
    notes: str | None
    packaging_kit_id: int | None
    packaging_cost: Rial
    stock_committed: int
    # Migration 008: payment method and settlement state. NULL on orders
    # recorded before it; paid/expected dates are local calendar days.
    payment_method_id: int | None
    payment_reference: str | None
    paid_date: str | None
    expected_settlement_date: str | None
    paid_jalali_year: int | None
    paid_jalali_month: int | None
    settlement_id: int | None
    payment_method_name: str | None
    # Migration 014: a VOIDED order's reason and moment (UTC), and on a correction the
    # voided order it replaces. NULL otherwise.
    void_reason: str | None
    voided_at: str | None
    replaces_order_id: int | None
    # the consignee of a CONSIGNMENT order (section 24); None for every other order
    consignee_id: int | None
    # a consignment sale: what its consignee has paid of it; None for every other order
    consignment_payment: ConsignmentPaymentOut | None = None
    # Migration 018: the moment of the sale (UTC; NULL = the same as order_date). order_date is the booking moment.
    ordered_at: str | None
    # ordered_at, else order_date: the sale moment to show next to the booking day
    sale_moment: str
    # a paid / pending order that waits for materials: nothing taken from stock yet, in no report (section 25)
    awaiting_materials: int
    # Migration 024: where the customer is reached, and the number of the Sazito order it came from (section 29)
    customer_phone: str | None
    customer_city: str | None
    customer_province: str | None
    sazito_order_number: str | None
    # Migration 021: the discount on the whole sale; None = none
    order_discount: "OrderDiscountOut | None"
    customer_total: Rial
    profit: Rial | None


class OrderDiscountOut(BaseModel):
    """The discount on the whole sale (section 7): the amount taken, the percent when it was given as one (basis points)
    and its reason: a preset (`reason_id`, `reason` = its name now), a typed text, or none."""

    model_config = ConfigDict(extra="forbid")

    amount: Rial
    percent_bps: int | None
    reason_id: int | None
    reason: str | None


class OrderDiscountIn(BaseModel):
    """`amount` (0 = no discount) or `percent_bps` (1..10000, of the items after their own discounts), exactly one of them;
    `reason_id` (a preset) or `reason` (typed), or neither."""

    model_config = ConfigDict(extra="forbid")

    amount: Money | None = None
    percent_bps: Annotated[int, Strict(), Field(ge=1, le=10000)] | None = None
    reason_id: StrictInt | None = None
    reason: str | None = None


class OrderOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    invoice_number: str | None
    order_date: str
    status: str
    channel: str
    customer_name: str | None
    shipping_charge: Rial
    postage_cost: Rial
    transaction_fee: Rial
    notes: str | None
    packaging_kit_id: int | None
    packaging_cost: Rial
    stock_committed: int
    # Migration 008: payment method and settlement state. NULL on orders
    # recorded before it; paid/expected dates are local calendar days.
    payment_method_id: int | None
    payment_reference: str | None
    paid_date: str | None
    expected_settlement_date: str | None
    paid_jalali_year: int | None
    paid_jalali_month: int | None
    settlement_id: int | None
    payment_method_name: str | None
    # Migration 014: a VOIDED order's reason and moment (UTC), and on a correction the
    # voided order it replaces. NULL otherwise.
    void_reason: str | None
    voided_at: str | None
    replaces_order_id: int | None
    # the consignee of a CONSIGNMENT order (a later build writes them); None for every other order
    consignee_id: int | None
    # a consignment sale: what its consignee has paid of it (section 24); None for every other order
    consignment_payment: "ConsignmentPaymentOut | None" = None
    # Migration 018: the moment of the sale (UTC; NULL = the same as order_date). order_date is the booking moment.
    ordered_at: str | None
    # ordered_at, else order_date: the sale moment to show next to the booking day
    sale_moment: str
    # a paid / pending order that waits for materials: nothing taken from stock yet, in no report (section 25)
    awaiting_materials: int
    # Migration 024: where the customer is reached, and the number of the Sazito order it came from (section 29)
    customer_phone: str | None
    customer_city: str | None
    customer_province: str | None
    sazito_order_number: str | None
    # Migration 021: the discount on the whole sale; None = none
    order_discount: OrderDiscountOut | None
    # Both sides of a correction: the invoice number of the order this one replaces,
    # and the order that replaced this one (None when there is none).
    replaces_invoice_number: str | None
    replaced_by_order_id: int | None
    replaced_by_invoice_number: str | None


class OrderItemOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    order_id: int
    product_id: int
    quantity: int
    list_price: Rial
    discount_amount: Rial
    # the reason to show: the name of the preset `discount_reason_id` now, else the typed text
    discount_reason: str | None
    discount_reason_id: int | None
    # the line's part of the order discount: its revenue is list_price − discount_amount − order_discount_share
    order_discount_share: Rial
    list_unit_price: Rial = Field(
        description="List price of one unit (list_price ÷ quantity, exact): what screens "
        "and the invoice show. Integer Rial."
    )
    unit_price: Rial = Field(
        description="Legacy: floor((list_price - discount_amount) / quantity), integer "
        "Rial. Not the list price (the unit_price sent when recording is); do not show it, "
        "use list_unit_price."
    )
    unit_cost_at_time: Rial
    # the hand-over line a CONSIGNMENT order item sells (a later build); None for every other order
    consignment_line_id: int | None
    product_name: str


class OrderDetailOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order: OrderOut
    items: list[OrderItemOut]
    customer_total: Rial
    # None while the order waits for materials: no cost is frozen yet (section 25)
    profit: Rial | None


class OrderItemCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: int
    quantity: WholeQuantity
    unit_price: Money
    discount_amount: Money = 0
    # a preset, or a typed text, not both; a typed text with the name of a preset is stored as that preset
    discount_reason_id: StrictInt | None = None
    discount_reason: str | None = None


class OrderCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel: str
    items: list[OrderItemCreate]
    customer_name: str | None = None
    # The sale day: omitted = now (as is today's day). A past day backdates the sale, stored
    # at 23:59:59 local time of that day (cost, stock and packaging stay as of today,
    # accounting-rules section 7); a day after today is a 422 DATE_IN_FUTURE on field order_date.
    order_date: DateStr | None = None
    # null = use the channel default; 0 = a real zero override.
    shipping_charge: Money | None = None
    # "default" = the channel's default kit; null = no packaging; int = that kit.
    packaging_kit_id: int | Literal["default"] | None = "default"
    # null = use the channel default (current estimate if the channel applies
    # postage, else 0); 0 = a real zero override.
    postage_cost: Money | None = None
    # null (or omitted) = computed from the payment method;
    # an integer, including 0, overrides it.
    transaction_fee: Money | None = None
    notes: str | None = None
    status: str = "COMPLETED"
    # "default" = the channel's default payment method; int = that method (must be
    # active). null, or "default" on a channel with no default, is a 422
    # PAYMENT_METHOD_REQUIRED: a sale always has a method.
    payment_method_id: StrictInt | Literal["default"] | None = "default"
    payment_reference: str | None = None
    # Only for a PAID/COMPLETED order: the local day the money was paid
    # (default: the local day of order_date, or today). Never in the future.
    paid_date: DateStr | None = None
    # One discount on the whole sale, after the line discounts and never from the shipping charge (section 7).
    order_discount: OrderDiscountIn | None = None
    # Record the sale as waiting for materials (section 25): PENDING or PAID only, no postage_cost, and only when
    # something is short or older waiting orders need it (409 ORDER_NOT_SHORT otherwise). Takes no stock; booked by
    # POST /orders/fulfil.
    awaiting_materials: bool = False


class OrderStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str
    # Only when the order becomes paid (DRAFT/PENDING -> PAID/COMPLETED);
    # default today. Anything else with a paid_date is a 422.
    paid_date: DateStr | None = None
    # DRAFT -> PENDING/PAID only: make it a sale that waits for materials (section 25) instead of taking its stock.
    awaiting_materials: bool = False


class OrderBulkStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # 1..200 distinct orders, all of them PAID (anything else is a 409 for the whole call).
    order_ids: list[StrictInt] = Field(min_length=1, max_length=200)
    # The only bulk move: PAID -> COMPLETED.
    status: Literal["COMPLETED"]


class OrderBulkStatusRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    invoice_number: str | None
    status: str


class OrderBulkStatusOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    count: int
    orders: list[OrderBulkStatusRow]


class OrderPaidDateUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    paid_date: DateStr


class OrderReturn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["CANCELLED", "REFUNDED"]
    reason: str | None = None


class OrderVoid(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Required; why the sale was entered by mistake (stored form, at most 500 characters).
    reason: str


class OrderCorrection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str
    # The corrected sale, exactly as POST /orders takes it (status PENDING, PAID or COMPLETED).
    order: OrderCreate


class VoidBlockerOut(BaseModel):
    """A rule that refuses the void now: the ErrorCode the void would answer with, and its details."""

    model_config = ConfigDict(extra="forbid")

    code: str
    details: dict[str, str | int | list[int] | None]


class VoidProductOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: int
    name: str
    quantity: int
    unit_cost_before: Rial | None
    unit_cost_after: Rial | None
    # 1 = every unit comes back at its frozen cost; 0 = some at today's cost (an order from before section 20).
    frozen_cost_known: int


class VoidMaterialOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: int
    name: str
    unit: str
    quantity: float
    # PACKAGING / PRODUCTION_CONSUMPTION -> quantity put back for that reason.
    reasons: dict[str, float]
    unit_cost_before: Rial | None
    unit_cost_after: Rial | None
    # how many units a cost of this material is the price of: 1, or 1000 (accounting rules section 28)
    cost_per: int
    frozen_cost_known: int


class VoidPreviewOut(BaseModel):
    """What voiding the order would put back and take out of the figures; `blockers` is empty when it may be voided."""

    model_config = ConfigDict(extra="forbid")

    order_id: int
    invoice_number: str | None
    status: str
    blockers: list[VoidBlockerOut]
    products: list[VoidProductOut]
    materials: list[VoidMaterialOut]
    customer_total: Rial
    profit: Rial | None
    transaction_fee: Rial
    pending_settlement: int
    order_day: str
    order_jalali_year: int
    order_jalali_month: int


class ReturnProductOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: int
    name: str
    quantity: int


class ReturnMaterialOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: int
    name: str
    unit: str
    quantity: float
    # SALE never; PACKAGING / PRODUCTION_CONSUMPTION -> quantity put back for that reason.
    reasons: dict[str, float]


class ReturnPreviewOut(BaseModel):
    """What cancelling or refunding the order would put back (from the same open lots the write uses); `blockers` is
    empty when it may be done."""

    model_config = ConfigDict(extra="forbid")

    order_id: int
    invoice_number: str | None
    status: str
    target: str
    blockers: list[VoidBlockerOut]
    products: list[ReturnProductOut]
    materials: list[ReturnMaterialOut]
    closing: ClosingSpanOut | None


class OrderEditItem(BaseModel):
    """One line of an edit: a product (one line per product), its new quantity, unit price and discount."""

    model_config = ConfigDict(extra="forbid")

    product_id: StrictInt
    quantity: WholeQuantity
    unit_price: Money
    discount_amount: Money = 0
    # a preset, or a typed text, not both; a typed text with the name of a preset is stored as that preset
    discount_reason_id: StrictInt | None = None
    discount_reason: str | None = None


class OrderEdit(BaseModel):
    """An edit in place (accounting-rules section 20, "Light edit" and "Edit: lines and kit"): only the fields sent
    change; omitted = unchanged. Days are local "YYYY-MM-DD"; a new order_date is stored as a sale of that day (past: 23:59:59 local; today: now).
    payment_method_id and paid_date cannot be cleared; transaction_fee only with payment_method_id, shipping_charge,
    order_discount or items (omitted = recomputed). `order_discount` null = no order discount; omitted, a percent is computed
    again when the lines change and an amount stays. `items` is the full list of lines, at least one, one per product: a quantity may change,
    a product may be added (a line that is not stored) or removed (a stored product that is not listed), and every
    price and discount; `packaging_kit_id` null = no kit."""

    model_config = ConfigDict(extra="forbid")

    items: list[OrderEditItem] | None = None
    packaging_kit_id: StrictInt | None = None

    order_date: DateStr | None = None
    payment_method_id: StrictInt | None = None
    transaction_fee: Money | None = None
    payment_reference: str | None = None
    paid_date: DateStr | None = None
    shipping_charge: Money | None = None
    postage_cost: Money | None = None
    customer_name: str | None = None
    customer_phone: str | None = None
    customer_city: str | None = None
    customer_province: str | None = None
    notes: str | None = None
    order_discount: OrderDiscountIn | None = None
    # Save the edited order as waiting for materials (section 25): a committed PENDING / PAID order hands its stock back.
    awaiting_materials: bool = False


class OrderEditBlockerOut(BaseModel):
    """A rule that refuses the edit now: the ErrorCode the edit would answer with, and its details."""

    model_config = ConfigDict(extra="forbid")

    code: str
    details: dict[str, str | int | float | list[str] | None]


class OrderEditChangeOut(BaseModel):
    """One edited field, before and after (order_date as the local day; money as integer Rial)."""

    model_config = ConfigDict(extra="forbid")

    field: str
    before: int | str | None
    after: int | str | None


class FigureRialOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    before: Rial
    after: Rial


class FigureRialOrNoneOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    before: Rial | None
    after: Rial | None


class FigureDayOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    before: str | None
    after: str | None


class FigureOrderDiscountOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    before: OrderDiscountOut | None
    after: OrderDiscountOut | None


class OrderEditFiguresOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_day: FigureDayOut
    customer_total: FigureRialOut
    transaction_fee: FigureRialOut
    # None while the order waits for materials: no cost is frozen yet (section 25)
    cogs: FigureRialOrNoneOut
    packaging_cost: FigureRialOut
    profit: FigureRialOrNoneOut
    expected_settlement_date: FigureDayOut
    paid_date: FigureDayOut
    # customer_total − fee while the order is pending settlement (None when it is not).
    settlement_amount: FigureRialOrNoneOut


class OrderEditLineValueOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quantity: int
    list_unit_price: Rial
    discount_amount: Rial
    # None on a line of an order waiting for materials (section 25)
    unit_cost_at_time: Rial | None


class OrderEditLineOut(BaseModel):
    """A line the edit changes (`change` changed: quantity, price, discount or cost), adds (no `before`) or removes
    (no `after`), before and after."""

    model_config = ConfigDict(extra="forbid")

    change: Literal["added", "removed", "changed"]
    product_id: int
    product_name: str
    before: OrderEditLineValueOut | None
    after: OrderEditLineValueOut | None


class OrderEditStockReasonOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    out: float
    returned: float


class OrderEditStockOut(BaseModel):
    """A product or material an edit moves (lines and kit): how much goes out and comes back, in total and per reason
    (SALE, PRODUCTION_CONSUMPTION, PACKAGING), its unit cost before and after, and the local day of the stocktake that
    counted it after the sale (then its stock does not move, only the order's cost). A product has no unit."""

    model_config = ConfigDict(extra="forbid")

    item_type: str
    item_id: int
    name: str
    unit: str | None
    out: float
    returned: float
    unit_cost_before: Rial | None
    unit_cost_after: Rial | None
    # how many units a cost of this material is the price of: 1, or 1000 (accounting rules section 28)
    cost_per: int
    counted_on: str | None
    reasons: dict[str, OrderEditStockReasonOut]


class OrderEditPreviewOut(BaseModel):
    """What the edit would change; `blockers` is empty when it may be saved."""

    model_config = ConfigDict(extra="forbid")

    order_id: int
    invoice_number: str | None
    status: str
    changes: list[OrderEditChangeOut]
    # equal on both sides when the edit does not change it
    order_discount: FigureOrderDiscountOut
    figures: OrderEditFiguresOut
    lines: list[OrderEditLineOut]
    stock: list[OrderEditStockOut]
    blockers: list[OrderEditBlockerOut]


# --------------------------------------------------------------- orders waiting for materials (section 25)


class StockCheckItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: int
    quantity: WholeQuantity


class StockCheckIn(BaseModel):
    """The lines of a sale form and its kit, checked against the stock without writing anything."""

    model_config = ConfigDict(extra="forbid")

    channel: str
    items: list[StockCheckItem] = Field(min_length=1)
    # "default" = the channel's default kit; null = no packaging; int = that kit (as POST /orders).
    packaging_kit_id: int | Literal["default"] | None = "default"


class StockShortageOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_type: Literal["PRODUCT", "MATERIAL"]
    item_id: int
    item_name: str
    unit: str
    needed: float
    available: float
    missing: float
    # where the need comes from: LINE (a finished product), RECIPE (a made-to-order line) or KIT (packaging)
    sources: list[Literal["LINE", "RECIPE", "KIT"]]
    # what the orders already waiting need of this item (it is spoken for)
    waiting_demand: float


class StockNoCostOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: int
    product_name: str


class StockCheckOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # 1 = something is short: the sale may be recorded as waiting for materials
    short: int
    shortages: list[StockShortageOut]
    no_cost: list[StockNoCostOut]


class FulfilIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # 1..200 distinct orders that wait for materials
    order_ids: list[StrictInt] = Field(min_length=1, max_length=200)
    # The booking day: omitted = now; a past day = 23:59:59 local of it; never in the future.
    fulfil_date: DateStr | None = None


class FulfilLineOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: int
    name: str
    quantity: int
    from_stock: int
    to_make: int
    unit_cost_at_time: Rial


class FulfilMaterialOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    material_id: int
    name: str
    unit: str
    quantity: float
    unit_cost: Rial | None
    # how many units a cost of this material is the price of: 1, or 1000 (accounting rules section 28)
    cost_per: int
    reason: Literal["PRODUCTION_CONSUMPTION", "PACKAGING"]


class FulfilOrderPreviewOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: int
    invoice_number: str | None
    lines: list[FulfilLineOut]
    materials: list[FulfilMaterialOut]
    cogs: Rial
    packaging_cost: Rial
    postage_cost: Rial
    transaction_fee: Rial
    customer_total: Rial
    profit: Rial | None


class FulfilPreviewOut(BaseModel):
    """What «ساخت و ارسال» would do; `blockers` ({code, details}) is empty when it may be done, and then `orders` holds
    each order's figures (oldest first)."""

    model_config = ConfigDict(extra="forbid")

    fulfil_date: str | None
    orders: list[FulfilOrderPreviewOut]
    blockers: list[dict]


class FulfilRowOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    invoice_number: str | None
    status: str
    order_date: str
    ordered_at: str | None


class FulfilOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    count: int
    orders: list[FulfilRowOut]


class AwaitingItemOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: int
    name: str
    quantity: int


class AwaitingShortageOut(BaseModel):
    """What a waiting order is short of against the whole stock (the others take nothing)."""

    model_config = ConfigDict(extra="forbid")

    item_type: Literal["PRODUCT", "MATERIAL"]
    item_id: int
    item_name: str
    unit: str
    needed: float
    available: float
    missing: float
    sources: list[Literal["LINE", "RECIPE", "KIT"]]


class AwaitingOrderOut(OrderListItemOut):
    """A waiting order's list row plus what the waiting screen needs (section 25)."""

    days_waiting: int
    items: list[AwaitingItemOut]
    shortages_alone: list[AwaitingShortageOut]
    # 1 = going oldest first, giving each fitting order the stock it takes, this one still fits
    fifo_fulfillable: int
    # None, or the ErrorCode (PRODUCT_NO_RECIPE, PRODUCT_NO_UNIT_COST) that would refuse «ساخت و ارسال» whatever the stock
    problem: str | None


class AwaitingSummaryOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    count: int
    oldest_order_date: str | None
    # customer total − fee of the PAID waiting orders: money received for goods not yet made (cash, not profit)
    money_held: Rial


class AwaitingOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: AwaitingSummaryOut
    orders: list[AwaitingOrderOut]


class ShoppingOrderOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: int
    invoice_number: str | None
    quantity: float


class ShoppingItemOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_type: Literal["PRODUCT", "MATERIAL"]
    item_id: int
    item_name: str
    unit: str
    needed: float
    in_stock: float
    # max(0, needed - in_stock)
    to_buy: float
    min_stock: float | None
    # max(0, needed + min_stock - in_stock); with no minimum it equals to_buy
    to_min: float
    # a product with no unit cost cannot be fulfilled until it has one
    no_cost: bool
    orders: list[ShoppingOrderOut]


class ShoppingListOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ShoppingItemOut]
