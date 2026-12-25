import sqlite3

from fastapi import APIRouter, Depends

from api.deps import get_db
from api.schemas.common import DateStr
from api.schemas.reports import (
    CashProfitMonthsOut,
    CashProfitOut,
    CategoryReportOut,
    ChannelBreakdownOut,
    ExpenseBreakdownOut,
    MoneyPositionOut,
    MoneyToComeOut,
    PaymentMethodReportRowOut,
    ProductPerformanceOut,
    DiscountReportOut,
    ProfitAndLossComparisonOut,
    ProfitAndLossOut,
    PurchasesSummaryOut,
    ReconciliationOut,
    RevenueSummaryOut,
    ShippingByChannelOut,
    ShippingSummaryOut,
    WasteReportOut,
)
from db.cash_profit import get_cash_profit, get_money_to_come, reconcile
from db.distributions import get_distributable_by_month
from db.money_position import get_money_position
from db.orders import get_revenue_summary
from db.discount_report import get_discount_report
from db.reports import (
    get_category_performance,
    get_channel_breakdown,
    get_expense_breakdown,
    get_payment_method_report,
    get_product_performance,
    get_profit_and_loss,
    get_profit_and_loss_comparison,
    get_purchases_summary,
    get_shipping_by_channel,
    get_shipping_summary,
    get_waste_report,
)

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("/profit-and-loss", response_model=ProfitAndLossOut)
def read_profit_and_loss(
    start_date: DateStr | None = None,
    end_date: DateStr | None = None,
    conn: sqlite3.Connection = Depends(get_db),
) -> ProfitAndLossOut:
    return ProfitAndLossOut.model_validate(
        get_profit_and_loss(conn, start_date=start_date, end_date=end_date)
    )


@router.get("/profit-and-loss/comparison", response_model=ProfitAndLossComparisonOut)
def read_profit_and_loss_comparison(
    start_date: DateStr | None = None,
    end_date: DateStr | None = None,
    conn: sqlite3.Connection = Depends(get_db),
) -> ProfitAndLossComparisonOut:
    return ProfitAndLossComparisonOut.model_validate(
        get_profit_and_loss_comparison(conn, start_date=start_date, end_date=end_date)
    )


@router.get("/discounts", response_model=DiscountReportOut)
def read_discount_report(
    start_date: DateStr | None = None,
    end_date: DateStr | None = None,
    conn: sqlite3.Connection = Depends(get_db),
) -> DiscountReportOut:
    """What customers got off, by reason and Jalali month: line discounts and order discounts of the P&L's orders."""
    return DiscountReportOut.model_validate(get_discount_report(conn, start_date=start_date, end_date=end_date))


@router.get("/cash-profit", response_model=CashProfitOut)
def read_cash_profit(
    start_date: DateStr | None = None,
    end_date: DateStr | None = None,
    conn: sqlite3.Connection = Depends(get_db),
) -> CashProfitOut:
    return CashProfitOut.model_validate(get_cash_profit(conn, start_date=start_date, end_date=end_date))


@router.get("/cash-profit/months", response_model=CashProfitMonthsOut)
def read_cash_profit_months(conn: sqlite3.Connection = Depends(get_db)) -> CashProfitMonthsOut:
    return CashProfitMonthsOut.model_validate(get_distributable_by_month(conn))


@router.get("/money-to-come", response_model=MoneyToComeOut)
def read_money_to_come(as_of: DateStr | None = None, conn: sqlite3.Connection = Depends(get_db)) -> MoneyToComeOut:
    return MoneyToComeOut.model_validate(get_money_to_come(conn, as_of))


@router.get("/reconciliation", response_model=ReconciliationOut)
def read_reconciliation(as_of: DateStr | None = None, conn: sqlite3.Connection = Depends(get_db)) -> ReconciliationOut:
    return ReconciliationOut.model_validate(reconcile(conn, as_of))


@router.get("/categories", response_model=CategoryReportOut)
def read_category_report(
    start_date: DateStr | None = None,
    end_date: DateStr | None = None,
    conn: sqlite3.Connection = Depends(get_db),
) -> CategoryReportOut:
    return CategoryReportOut.model_validate(
        get_category_performance(conn, start_date=start_date, end_date=end_date)
    )


@router.get("/products", response_model=list[ProductPerformanceOut])
def read_product_performance(
    start_date: DateStr | None = None,
    end_date: DateStr | None = None,
    conn: sqlite3.Connection = Depends(get_db),
) -> list[ProductPerformanceOut]:
    rows = get_product_performance(conn, start_date=start_date, end_date=end_date)
    return [ProductPerformanceOut.model_validate(r) for r in rows]


@router.get("/channels", response_model=list[ChannelBreakdownOut])
def read_channel_breakdown(
    start_date: DateStr | None = None,
    end_date: DateStr | None = None,
    conn: sqlite3.Connection = Depends(get_db),
) -> list[ChannelBreakdownOut]:
    rows = get_channel_breakdown(conn, start_date=start_date, end_date=end_date)
    return [ChannelBreakdownOut.model_validate(r) for r in rows]


@router.get("/shipping", response_model=ShippingSummaryOut)
def read_shipping_summary(
    start_date: DateStr | None = None,
    end_date: DateStr | None = None,
    conn: sqlite3.Connection = Depends(get_db),
) -> ShippingSummaryOut:
    return ShippingSummaryOut.model_validate(
        get_shipping_summary(conn, start_date=start_date, end_date=end_date)
    )


@router.get("/shipping-by-channel", response_model=list[ShippingByChannelOut])
def read_shipping_by_channel(
    start_date: DateStr | None = None,
    end_date: DateStr | None = None,
    conn: sqlite3.Connection = Depends(get_db),
) -> list[ShippingByChannelOut]:
    rows = get_shipping_by_channel(conn, start_date=start_date, end_date=end_date)
    return [ShippingByChannelOut.model_validate(r) for r in rows]


@router.get("/waste", response_model=list[WasteReportOut])
def read_waste_report(
    start_date: DateStr | None = None,
    end_date: DateStr | None = None,
    conn: sqlite3.Connection = Depends(get_db),
) -> list[WasteReportOut]:
    rows = get_waste_report(conn, start_date=start_date, end_date=end_date)
    return [WasteReportOut.model_validate(r) for r in rows]


@router.get("/expenses", response_model=list[ExpenseBreakdownOut])
def read_expense_breakdown(
    start_date: DateStr | None = None,
    end_date: DateStr | None = None,
    conn: sqlite3.Connection = Depends(get_db),
) -> list[ExpenseBreakdownOut]:
    rows = get_expense_breakdown(conn, start_date=start_date, end_date=end_date)
    return [ExpenseBreakdownOut.model_validate(r) for r in rows]


@router.get("/revenue-summary", response_model=RevenueSummaryOut)
def read_revenue_summary(
    start_date: DateStr | None = None,
    end_date: DateStr | None = None,
    conn: sqlite3.Connection = Depends(get_db),
) -> RevenueSummaryOut:
    return RevenueSummaryOut.model_validate(
        get_revenue_summary(conn, start_date=start_date, end_date=end_date)
    )


@router.get("/purchases", response_model=PurchasesSummaryOut)
def read_purchases_summary(
    start_date: DateStr | None = None,
    end_date: DateStr | None = None,
    conn: sqlite3.Connection = Depends(get_db),
) -> PurchasesSummaryOut:
    return PurchasesSummaryOut.model_validate(
        get_purchases_summary(conn, start_date=start_date, end_date=end_date)
    )


@router.get("/payment-methods", response_model=list[PaymentMethodReportRowOut])
def read_payment_method_report(
    start_date: DateStr | None = None,
    end_date: DateStr | None = None,
    conn: sqlite3.Connection = Depends(get_db),
) -> list[PaymentMethodReportRowOut]:
    """Per payment method, then a "no method" row (payment_method_id null).
    order_count / customer_total / transaction_fees cover revenue-eligible
    orders by order_date (their transaction_fees sum to the P&L's);
    fees_lost_on_returns is the fee part of the P&L refund_losses;
    pending_expected covers orders still pending, by order_date;
    settled_* cover settlements by settled_date."""
    rows = get_payment_method_report(conn, start_date=start_date, end_date=end_date)
    return [PaymentMethodReportRowOut.model_validate(r) for r in rows]


@router.get("/money-position", response_model=MoneyPositionOut)
def read_money_position(conn: sqlite3.Connection = Depends(get_db)) -> MoneyPositionOut:
    """What the business has, owes and is worth at the end of each month with a saved bank balance, and why worth moved
    since the previous one (accounting-rules section 26)."""
    return MoneyPositionOut.model_validate(get_money_position(conn))
