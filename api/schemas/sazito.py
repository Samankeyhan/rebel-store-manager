"""The inbox of the web shop's orders (db/sazito_orders.py, accounting-rules section 29). Amounts are Rial; moments UTC."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, StrictBool, StrictInt

from api.schemas.common import Rial

State = Literal["NEW", "CONFIRMED", "IGNORED"]
IssueCode = Literal[
    "CANCELLED", "NOT_PAID", "UNKNOWN_STATUS", "TOTALS", "VAT", "DISCOUNT_TOO_LARGE", "PRODUCT_UNMAPPED", "PRODUCT_INACTIVE",
    "PAID_DIFFERENT", "ADJUSTMENT", "MAYBE_TYPED", "PAYMENT_METHOD", "DISCOUNT_REASON", "SALE_REASON",
]


class _SazitoModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------- answers


class IssueOut(_SazitoModel):
    """BLOCK: solved elsewhere. ACCEPT: the manager says yes (`accept`). CHOOSE: the manager gives the value."""

    code: IssueCode
    kind: Literal["BLOCK", "ACCEPT", "CHOOSE"]


class SazitoOrderRowOut(_SazitoModel):
    sazito_id: int
    order_number: str
    placed_at: str
    sazito_status: str
    state: State
    order_id: int | None
    is_linked: int
    ignore_reason: str | None
    decided_by: str | None
    decided_at: str | None
    received_at: str
    refreshed_at: str
    # it changed on Sazito after the decision, and nobody said it was handled
    needs_attention: int
    # the version shown: every action sends it back
    fingerprint: str
    customer_name: str | None
    city: str | None
    province: str | None
    total: Rial
    paid: Rial
    edits: int
    units: int
    issues: list[IssueOut]
    # NEW and nothing in it needs a person's look
    is_clean: int


class SnapshotLineOut(_SazitoModel):
    variant_id: int | None
    sazito_product_id: int | None
    sku: str | None
    title: str
    quantity: int
    price: Rial
    raw_price: Rial
    total: Rial


class SnapshotPaymentOut(_SazitoModel):
    code: str | None
    title: str | None
    sub_type: str | None
    status: str | None
    amount: Rial
    at: str


class SnapshotOut(_SazitoModel):
    """What Sazito said, as it was kept."""

    sazito_id: int
    order_number: str
    status: str
    placed_at: str
    sazito_updated_at: str
    customer_name: str | None
    phone: str | None
    city: str | None
    province: str | None
    comment: str | None
    shop_note: str | None
    edits: int
    codes: list[str]
    net: Rial
    discount: Rial
    credit: Rial
    coupon: Rial
    shipping: Rial
    vat: Rial
    adjustment: Rial
    total: Rial
    paid: Rial
    is_paid: int
    is_cancelled: int
    payment_codes: list[str]
    payments: list[SnapshotPaymentOut]
    lines: list[SnapshotLineOut]


class DraftItemOut(_SazitoModel):
    product_id: int
    quantity: int
    unit_price: Rial
    discount_amount: Rial
    discount_reason_id: int | None


class DraftOrderDiscountOut(_SazitoModel):
    amount: Rial
    reason_id: int | None


class DraftSaleOut(_SazitoModel):
    """order_date: local "YYYY-MM-DD HH:MM"; paid_date: a local day."""

    order_date: str
    paid_date: str
    customer_name: str | None
    customer_phone: str | None
    customer_city: str | None
    customer_province: str | None
    items: list[DraftItemOut]
    shipping_charge: Rial
    payment_method_id: int | None
    notes: str | None
    order_discount: DraftOrderDiscountOut | None


class DraftLineOut(SnapshotLineOut):
    product_id: int | None
    product_name: str | None
    suggested_product_id: int | None


class DraftDiscountOut(_SazitoModel):
    label: str
    amount: Rial
    reason_id: int | None


class TypedByHandOut(_SazitoModel):
    order_id: int
    invoice_number: str | None
    order_day: str
    customer_total: Rial
    same_total: int


class DraftOut(_SazitoModel):
    """The sale a confirmation would record, and what still stops it."""

    issues: list[IssueOut]
    sale: DraftSaleOut
    lines: list[DraftLineOut]
    discounts: list[DraftDiscountOut]
    typed_by_hand: list[TypedByHandOut]
    # total less paid: above 0 the customer owes it, below 0 it goes back
    customer_owes: Rial
    is_clean: int
    # by how past website orders with as many items were packed; null when there is none
    suggested_packaging_kit_id: int | None
    # offered with one click when SALE_REASON is asked; null = none is set or it was archived
    suggested_sale_reason_id: int | None


class ChangeOut(_SazitoModel):
    """One thing that differs from the version the manager decided on; `lines` holds both lists."""

    field: str
    before: int | str | list[str] | list[SnapshotLineOut] | None
    after: int | str | list[str] | list[SnapshotLineOut] | None


class SazitoOrderOut(_SazitoModel):
    sazito_id: int
    order_number: str
    placed_at: str
    sazito_status: str
    state: State
    order_id: int | None
    is_linked: int
    ignore_reason: str | None
    decided_by: str | None
    decided_at: str | None
    received_at: str
    refreshed_at: str
    needs_attention: int
    fingerprint: str
    snapshot: SnapshotOut
    draft: DraftOut | None
    changes: list[ChangeOut]


class SazitoStatusOut(_SazitoModel):
    """The connection. `is_set_up` 0: this computer was given no key (every PC). last_error is a code: KEY_REFUSED, RATE_LIMITED,
    UNREACHABLE, BAD_ANSWER or HTTP_<status>; None once a read went well again."""

    is_set_up: int
    webhook_ready: int
    running: int
    next_read_in_seconds: int | None
    # ids Sazito sent that could not be read
    unreadable_orders: list[int]
    import_from: str | None
    credit_reason_id: int | None
    # only what the card offers with one click for a sale price; never used by itself
    sale_suggestion_id: int | None
    last_webhook_at: str | None
    last_read_at: str | None
    last_error_at: str | None
    last_error: str | None
    new_count: int
    attention_count: int


class VariantOut(_SazitoModel):
    variant_id: int
    sazito_product_id: int | None
    sku: str | None
    title: str
    product_id: int | None
    product_name: str | None
    product_is_active: int | None
    suggested_product_id: int | None


class DiscountCodeOut(_SazitoModel):
    code: str
    reason_id: int | None
    reason_name: str | None


class PaymentTypeOut(_SazitoModel):
    code: str
    title: str | None
    payment_method_id: int | None
    payment_method_name: str | None


class WebhookOut(_SazitoModel):
    status: Literal["ok"] = "ok"


# ---------------------------------------------------------------- requests


class Seen(_SazitoModel):
    """The version the screen showed; another one is 409 SAZITO_ORDER_CHANGED."""

    fingerprint: str


class SazitoConfirm(Seen):
    """Only the manager's choices: everything else of the sale comes from the stored order. packaging_kit_id must be sent; null = no
    packaging. payment_method_id / order_discount_reason_id: in place of what the mappings say. sale_reason_id: why the
    items have a sale price; asked every time (SALE_REASON), there is no default. accept: the ACCEPT issues agreed to."""

    packaging_kit_id: StrictInt | None
    payment_method_id: StrictInt | None = None
    order_discount_reason_id: StrictInt | None = None
    sale_reason_id: StrictInt | None = None
    accept: list[IssueCode] = []
    awaiting_materials: StrictBool = False


class SazitoLinkOrder(Seen):
    order_id: StrictInt


class SazitoIgnore(Seen):
    reason: str


class VariantChoice(_SazitoModel):
    variant_id: StrictInt
    product_id: StrictInt | None


class VariantChoices(_SazitoModel):
    choices: list[VariantChoice]


class DiscountCodeChoice(_SazitoModel):
    code: str
    reason_id: StrictInt | None


class PaymentTypeChoice(_SazitoModel):
    code: str
    payment_method_id: StrictInt | None


class SazitoSettingsUpdate(_SazitoModel):
    """import_from: local "YYYY-MM-DD HH:MM" or a day (its midnight); null = take nothing. Omitted = unchanged."""

    import_from: str | None = None
    credit_reason_id: StrictInt | None = None
    sale_suggestion_id: StrictInt | None = None
