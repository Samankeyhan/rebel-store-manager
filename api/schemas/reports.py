from typing import Literal

from pydantic import BaseModel, ConfigDict

from api.schemas.common import Rial
from api.schemas.products import MissingMaterialOut


class ProfitAndLossOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items_revenue: Rial
    # The two parts of items_revenue, and the consignment part of cogs: breakdowns, never added again.
    # product_sales_revenue = product_sales_gross − customer_line_discounts − customer_order_discounts (already inside the
    # revenue: an explanation, never subtracted again).
    product_sales_gross: Rial
    customer_line_discounts: Rial
    customer_order_discounts: Rial
    product_sales_revenue: Rial
    consignment_revenue: Rial
    consignment_cogs: Rial
    shipping_revenue: Rial
    total_revenue: Rial
    cogs: Rial
    packaging_cost: Rial
    postage_estimated: Rial
    transaction_fees: Rial
    gross_profit: Rial
    postage_actual: Rial
    postage_committed: Rial
    postage_variance: Rial
    refund_losses: Rial
    refund_fee_losses: Rial
    waste_cost: Rial
    operating_expenses: Rial
    net_profit: Rial
    order_count: int


class ExpenseCategoryChangeOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category_id: int
    category_name: str
    current: Rial
    previous: Rial
    change: Rial


class DiscountReasonChangeOut(BaseModel):
    """`name` None = discounts with no reason; `reason_id` None = a typed reason, or none."""

    model_config = ConfigDict(extra="forbid")

    reason_id: int | None
    name: str | None
    current: Rial
    previous: Rial
    change: Rial


class DiscountFiguresOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line_amount: Rial
    order_amount: Rial
    total: Rial
    # distinct orders with such a discount
    order_count: int


class DiscountReasonRowOut(DiscountFiguresOut):
    reason_id: int | None
    name: str | None


class DiscountMonthOut(DiscountFiguresOut):
    jalali_year: int
    jalali_month: int
    reasons: list[DiscountReasonRowOut]


class DiscountReportOut(DiscountFiguresOut):
    """The discounts of the P&L's orders by reason and by Jalali month (section 9)."""

    reasons: list[DiscountReasonRowOut]
    months: list[DiscountMonthOut]
    # the price cut of the range's consignment sales: beside the report, in no total of it
    consignment_price_cut: Rial


class ProfitAndLossComparisonOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current: ProfitAndLossOut
    # None (all time, an open range, or a range that starts after today): no comparison.
    previous: ProfitAndLossOut | None
    change: ProfitAndLossOut | None
    previous_start: str | None
    previous_end: str | None
    compared_end: str | None
    partial: bool
    expense_categories: list[ExpenseCategoryChangeOut]
    # the customer discounts of either range by reason, largest first; empty when there is no comparison
    discount_reasons: list[DiscountReasonChangeOut]


class CategoryFiguresOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    units_sold: int
    total_revenue: Rial
    total_cost: Rial
    total_profit: Rial
    consignment_units: int
    consignment_revenue: Rial


class CategoryProductOut(CategoryFiguresOut):
    product_id: int
    product_name: str


class CategoryNodeOut(CategoryFiguresOut):
    category_id: int
    name: str
    is_active: int
    subcategories: list["CategoryNodeOut"]
    products: list[CategoryProductOut]


class CategoryReportOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    categories: list[CategoryNodeOut]
    total: CategoryFiguresOut


class ProductPerformanceOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: int
    product_name: str
    units_sold: int
    total_revenue: Rial
    total_cost: Rial
    total_profit: Rial
    # The consignment part of units_sold and total_revenue.
    consignment_units: int
    consignment_revenue: Rial
    # Display only, next to the frozen total_cost: today's stored cost and recipe estimate (not in any total), and
    # today's stock and kind of product, which decide the one that is shown (accounting-rules section 13).
    unit_cost: Rial | None
    made_to_order: int
    current_stock: int
    recipe_cost: Rial | None
    recipe_cost_status: Literal["NONE", "INCOMPLETE", "COMPLETE"]
    recipe_cost_missing: list[MissingMaterialOut]


class ChannelBreakdownOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel: str
    order_count: int
    total_revenue: Rial
    total_profit: Rial
    avg_order_value: Rial


class ShippingSummaryOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    shipping_revenue: Rial
    packaging_cost: Rial
    postage_estimated: Rial
    postage_actual: Rial
    net_shipping_result: Rial
    order_count: int
    shipped_order_count: int
    avg_shipping_revenue: Rial
    avg_packaging_cost: Rial
    avg_postage_actual: Rial
    avg_net_shipping_result: Rial
    net_shipping_result_estimated: Rial
    avg_net_shipping_result_estimated: Rial
    postage_gap: Rial


class ShippingByChannelOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel: str
    shipped_order_count: int
    shipping_revenue: Rial
    packaging_cost: Rial
    postage_estimated: Rial
    net: Rial
    net_per_order: Rial


class WasteReportOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_type: str
    item_id: int
    item_name: str
    # materials.unit; "piece" for a product (whole units).
    unit: str
    total_wasted: float
    waste_event_count: int
    # Integer Rial, rounded half-even per item; the P&L waste_cost is their sum.
    cost: Rial | None
    unknown_cost_count: int


class ExpenseBreakdownOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category_id: int
    category_name: str
    total_amount: Rial
    expense_count: int


class RevenueSummaryOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_count: int
    total_revenue: Rial
    total_profit: Rial


class PurchasesSummaryOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # purchase lines in the range: STOCK materials, services (no stock) and products, kept apart (rules section 9)
    material_purchases_total: Rial
    material_purchases_count: int
    service_purchases_total: Rial
    service_purchases_count: int
    product_purchases_total: Rial
    product_purchases_count: int
    # the purchase invoices dated in the range
    purchase_invoices_count: int
    # cash and debt, never P&L: payments to suppliers by payment_date in the range, and what is owed now (any range)
    supplier_payments_total: Rial
    supplier_payments_count: int
    payables_outstanding: Rial


class PaymentMethodReportRowOut(BaseModel):
    """One payment method, or (payment_method_id null) orders without one."""

    model_config = ConfigDict(extra="forbid")

    payment_method_id: int | None
    name: str | None
    settlement_rule: str | None
    is_active: int | None
    order_count: int
    customer_total: Rial
    transaction_fees: Rial
    fees_lost_on_returns: Rial
    pending_expected: Rial
    settled_expected: Rial
    settled_received: Rial
    settlement_difference: Rial


# ---------------------------------------------------------------- distributable profit (cash basis, section 9)


class CashBridgeOut(BaseModel):
    """accrual_net_profit − booked_not_received + received_booked_earlier + settlement_difference = distributable_profit."""

    model_config = ConfigDict(extra="forbid")

    accrual_net_profit: Rial
    booked_not_received: Rial
    booked_not_received_count: int
    received_booked_earlier: Rial
    received_booked_earlier_count: int
    settlement_difference: Rial
    distributable_profit: Rial
    bridge_difference: Rial


class CashProfitOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_date: str | None
    end_date: str | None
    money_gateway: Rial
    settlement_difference: Rial
    money_direct: Rial
    money_consignees: Rial
    money_received: Rial
    advances_received: Rial
    advances_released: Rial
    cogs: Rial
    packaging_cost: Rial
    postage_estimated: Rial
    profit_from_receipts: Rial
    postage_variance: Rial
    refund_losses: Rial
    waste_cost: Rial
    operating_expenses: Rial
    distributable_profit: Rial
    returned_after_settlement: int
    bridge: CashBridgeOut


class CashTotalOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    distributable_profit: Rial
    paid_out: Rial
    available: Rial
    accrual_undistributed: Rial


class CashMonthOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    jalali_year: int
    jalali_month: int
    start_date: str
    end_date: str
    distributable_profit: Rial
    cumulative: Rial
    paid_out: Rial
    available: Rial
    accrual_undistributed: Rial


class CashProfitMonthsOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    today: str
    months: list[CashMonthOut]
    total: CashTotalOut


# ---------------------------------------------------------------- money still to come (section 9)


class MoneyFiguresOut(BaseModel):
    """Cash and the profit it brings; cash whose profit is not known yet (not booked) is in unknown_profit_cash."""

    model_config = ConfigDict(extra="forbid")

    count: int
    cash: Rial
    profit: Rial
    unknown_profit_cash: Rial


class GatewayGroupOut(MoneyFiguresOut):
    expected_date: str | None
    jalali_year: int | None
    jalali_month: int | None
    overdue: bool
    waiting_count: int


class GatewayMethodOut(MoneyFiguresOut):
    payment_method_id: int
    name: str
    groups: list[GatewayGroupOut]


class UnrecordedDirectOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    count: int
    cash: Rial


class GatewayToComeOut(MoneyFiguresOut):
    overdue_count: int
    overdue_cash: Rial
    direct_unrecorded: UnrecordedDirectOut
    methods: list[GatewayMethodOut]


class UnpaidOrderOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: int
    invoice_number: str | None
    sale_day: str
    method_name: str | None
    cash: Rial
    profit: Rial | None


class UnpaidToComeOut(MoneyFiguresOut):
    oldest_day: str | None
    orders: list[UnpaidOrderOut]


class ConsigneeFiguresOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sale_count: int
    owed: Rial
    profit: Rial
    units_out: int
    value_out_cost: Rial
    value_out_price: Rial


class ConsigneeToComeRowOut(ConsigneeFiguresOut):
    consignee_id: int
    consignee_name: str


class ConsigneesToComeOut(ConsigneeFiguresOut):
    rows: list[ConsigneeToComeRowOut]


class AdvanceOrderOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: int
    invoice_number: str | None
    receipt_day: str
    cash: Rial


class AdvancesOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    count: int
    cash: Rial
    orders: list[AdvanceOrderOut]


class ToComeTotalOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cash: Rial
    profit: Rial
    unknown_profit_cash: Rial


class ToComeMonthOut(BaseModel):
    """jalali_year / jalali_month null = «بدون تاریخ»."""

    model_config = ConfigDict(extra="forbid")

    jalali_year: int | None
    jalali_month: int | None
    cash: Rial
    profit: Rial
    unknown_profit_cash: Rial
    overdue_cash: Rial


class MoneyToComeOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    as_of: str
    gateway: GatewayToComeOut
    unpaid: UnpaidToComeOut
    consignees: ConsigneesToComeOut
    advances: AdvancesOut
    total: ToComeTotalOut
    timeline: list[ToComeMonthOut]


class ReconciliationOut(BaseModel):
    """accrual_net_profit = distributable_profit + profit_to_come − settlement_differences; difference is what is left (0)."""

    model_config = ConfigDict(extra="forbid")

    as_of: str
    accrual_net_profit: Rial
    distributable_profit: Rial
    profit_to_come: Rial
    settlement_differences: Rial
    difference: Rial
    advances: Rial


class MoneyPositionChangeOut(BaseModel):
    """How worth moved since the previous saved month: accrual_net_profit + settlement_differences − withdrawn + deposited =
    expected; change = expected + unexplained."""

    model_config = ConfigDict(extra="forbid")

    previous_balance_day: str
    previous_worth: Rial
    change: Rial
    accrual_net_profit: Rial
    settlement_differences: Rial
    withdrawn: Rial
    deposited: Rial
    expected: Rial
    unexplained: Rial
    distributable_profit: Rial
    net_withdrawn: Rial
    withdrawn_over_profit: Rial
    loan_received: Rial
    loan_principal_repaid: Rial
    loan_interest_and_fees: Rial


class MoneyPositionRowOut(BaseModel):
    """has = bank_balance + to_come_cash + stock_at_cost + goods_out_at_cost + loan_deposits_held; owes = payables + advances + loan_principal_owed; worth = has − owes."""

    model_config = ConfigDict(extra="forbid")

    jalali_year: int
    jalali_month: int
    balance_day: str
    note: str | None
    bank_balance: Rial
    to_come_cash: Rial
    to_come_unknown_cash: Rial
    stock_materials_at_cost: Rial
    stock_products_at_cost: Rial
    stock_at_cost: Rial
    stock_valued_at: str
    goods_out_at_cost: Rial
    has: Rial
    payables: Rial
    advances: Rial
    loan_deposits_held: Rial
    loan_principal_owed: Rial
    owes: Rial
    worth: Rial
    change: MoneyPositionChangeOut | None


class MissingMonthOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    jalali_year: int
    jalali_month: int
    balance_day: str


class MoneyPositionOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rows: list[MoneyPositionRowOut]
    missing_month: MissingMonthOut | None
