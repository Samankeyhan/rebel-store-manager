import sqlite3
import tempfile
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends
from fastapi.responses import Response

from api.deps import get_db
from api.schemas.common import DateStr
from api.schemas.orders import (
    OrderBulkStatus,
    OrderBulkStatusOut,
    OrderCorrection,
    OrderCreate,
    OrderDetailOut,
    OrderEdit,
    OrderEditPreviewOut,
    OrderListItemOut,
    OrderPaidDateUpdate,
    OrderReturn,
    OrderStatusUpdate,
    OrderVoid,
    AwaitingOut,
    FulfilIn,
    FulfilOut,
    FulfilPreviewOut,
    ReturnPreviewOut,
    ShoppingListOut,
    StockCheckIn,
    StockCheckOut,
    VoidPreviewOut,
)
from db.awaiting import fulfil_orders, list_awaiting, plan_fulfil, shopping_list, stock_check
from db.orders import (
    USE_CHANNEL_DEFAULT,
    bulk_update_order_status,
    get_order,
    list_orders,
    record_order,
    set_paid_date,
    update_order_status,
)
from db.order_edits import edit_order, plan_order_edit
from db.order_voids import correct_order, plan_void, void_order
from db.returns import plan_return, process_return
from pdf.invoice import generate_invoice_pdf

router = APIRouter(tags=["orders"])


@router.get("/orders", response_model=list[OrderListItemOut])
def read_orders(
    channel: str | None = None,
    status: str | None = None,
    start_date: DateStr | None = None,
    end_date: DateStr | None = None,
    payment_method_id: int | None = None,
    settlement_state: str | None = None,
    include_voided: bool = False,
    awaiting: bool | None = None,
    conn: sqlite3.Connection = Depends(get_db),
) -> list[OrderListItemOut]:
    """settlement_state: "pending" (paid, has a payment method, not yet
    settled) or "settled" (in a settlement); anything else is a 422.
    VOIDED orders are left out unless include_voided=true or status=VOIDED.
    awaiting=true: only orders waiting for materials; awaiting=false: none of them (section 25)."""
    orders = list_orders(
        conn,
        channel=channel,
        status=status,
        start_date=start_date,
        end_date=end_date,
        payment_method_id=payment_method_id,
        settlement_state=settlement_state,
        include_voided=include_voided,
        awaiting=awaiting,
    )
    return [OrderListItemOut.model_validate(o) for o in orders]


@router.get("/orders/awaiting", response_model=AwaitingOut)
def read_awaiting_orders(conn: sqlite3.Connection = Depends(get_db)) -> AwaitingOut:
    """The orders waiting for materials, oldest first: what each is short of, `fifo_fulfillable` (can be sent, going
    oldest first), days waiting, and the summary (count, oldest, money held). Read-only (section 25)."""
    return AwaitingOut.model_validate(list_awaiting(conn))


@router.get("/orders/awaiting/shopping-list", response_model=ShoppingListOut)
def read_awaiting_shopping_list(conn: sqlite3.Connection = Depends(get_db)) -> ShoppingListOut:
    """What the waiting orders need together minus the stock: per product and material `to_buy` and `to_min`, with the
    orders behind each item. Read-only (section 25)."""
    return ShoppingListOut(items=shopping_list(conn))


@router.post("/orders/stock-check", response_model=StockCheckOut)
def check_order_stock(body: StockCheckIn, conn: sqlite3.Connection = Depends(get_db)) -> StockCheckOut:
    """Read-only: the lines and kit of a sale form against the stock. `short` false = a normal sale commits; true lists
    every product and material that is short (`missing`), and the sale may be recorded as waiting for materials
    (POST /orders with awaiting_materials). Writes nothing."""
    result = stock_check(
        conn,
        body.channel,
        [item.model_dump() for item in body.items],
        USE_CHANNEL_DEFAULT if body.packaging_kit_id == "default" else body.packaging_kit_id,
    )
    return StockCheckOut.model_validate({**result, "short": int(result["short"])})


@router.post("/orders/fulfil-preview", response_model=FulfilPreviewOut)
def preview_fulfil(body: FulfilIn, conn: sqlite3.Connection = Depends(get_db)) -> FulfilPreviewOut:
    """What «ساخت و ارسال» would do to these waiting orders (oldest first) and every refusal (`blockers`). The figures
    are the real commit's, rolled back: nothing is written."""
    return FulfilPreviewOut.model_validate(plan_fulfil(conn, body.order_ids, body.fulfil_date))


@router.post("/orders/fulfil", response_model=FulfilOut)
def fulfil(body: FulfilIn, conn: sqlite3.Connection = Depends(get_db)) -> FulfilOut:
    """«ساخت و ارسال»: take the stock of the waiting orders as a normal sale does (today's costs) and book them at the
    fulfilment moment. All or nothing, one audit operation."""
    rows = fulfil_orders(conn, body.order_ids, body.fulfil_date)
    return FulfilOut(count=len(rows), orders=rows)


@router.get("/orders/{order_id}", response_model=OrderDetailOut)
def read_order(order_id: int, conn: sqlite3.Connection = Depends(get_db)) -> OrderDetailOut:
    # get_order raises NotFoundError itself.
    return OrderDetailOut.model_validate(get_order(conn, order_id))


@router.post("/orders", response_model=OrderDetailOut, status_code=201)
def create_order(
    body: OrderCreate, conn: sqlite3.Connection = Depends(get_db)
) -> OrderDetailOut:
    """Record a sales order.

    **packaging_kit_id** has three cases:
    - `"default"` (or omitted): use the channel's default packaging kit (none if
      the channel has no default).
    - `null`: no packaging at all; packaging_cost is 0.
    - an integer: use that kit.

    **shipping_charge** and **postage_cost**: `null` (or omitted) means *use the
    channel default*, not zero. shipping_charge defaults to the
    default_shipping_charge setting if the channel applies shipping, else 0;
    postage_cost defaults to the current postage estimate if the channel
    applies postage, else 0. Sending `0` is a real zero override.

    **payment_method_id**: required in effect. `"default"` (or omitted) = the
    channel's default method, an integer = that method (must be active). `null`,
    or `"default"` on a channel with no default, is a 422 `PAYMENT_METHOD_REQUIRED`
    (field `payment_method_id`), for every status including DRAFT. Orders recorded
    before this rule may have no method; they are unchanged.

    **transaction_fee**: `null` (or omitted) = computed from the payment method;
    an integer, including 0, overrides it.

    **order_date**: omitted = now (as is today's day); a past day backdates the sale,
    stored at 23:59:59 local time of that day (cost, stock and packaging are still
    frozen as of today); after today = 422 `DATE_IN_FUTURE`, field `order_date`.

    **paid_date**: only for a PAID/COMPLETED order; defaults to the local day
    of order_date (or today). Never in the future.

    **order_discount**: one discount on the whole sale, an amount or a percent of the items after their own
    discounts; above them = 422 `ORDER_DISCOUNT_TOO_LARGE`. A reason (here or on a line) is a preset of
    `GET /discount-reasons` or a typed text; a deactivated preset = 422 `DISCOUNT_REASON_INACTIVE`.

    DRAFT orders commit no stock and freeze no costs until they leave DRAFT.
    """
    order_id = record_order(conn, **_record_args(body))
    return OrderDetailOut.model_validate(get_order(conn, order_id))


def _record_args(body: OrderCreate) -> dict:
    """record_order's arguments from a POST /orders body ("default" = the channel default)."""
    return {
        "channel": body.channel,
        "items": [item.model_dump() for item in body.items],
        "customer_name": body.customer_name,
        "order_date": body.order_date,
        "shipping_charge": body.shipping_charge,
        "packaging_kit_id": USE_CHANNEL_DEFAULT if body.packaging_kit_id == "default" else body.packaging_kit_id,
        "postage_cost": body.postage_cost,
        "transaction_fee": body.transaction_fee,
        "notes": body.notes,
        "status": body.status,
        "payment_method_id": USE_CHANNEL_DEFAULT if body.payment_method_id == "default" else body.payment_method_id,
        "payment_reference": body.payment_reference,
        "paid_date": body.paid_date,
        "awaiting_materials": body.awaiting_materials,
        "order_discount": body.order_discount.model_dump() if body.order_discount is not None else None,
    }


@router.get("/orders/{order_id}/void-preview", response_model=VoidPreviewOut)
def read_void_preview(order_id: int, conn: sqlite3.Connection = Depends(get_db)) -> VoidPreviewOut:
    """Read-only: what voiding this order would put back (stock, each unit cost before and after) and take
    out of the figures, and every rule that refuses it now (`blockers`: the ErrorCode and details a void
    would answer with). Accounting rules section 20."""
    return VoidPreviewOut.model_validate(plan_void(conn, order_id))


@router.post("/orders/{order_id}/void", response_model=OrderDetailOut)
def void(order_id: int, body: OrderVoid, conn: sqlite3.Connection = Depends(get_db)) -> OrderDetailOut:
    """Void a PENDING / PAID / COMPLETED order entered by mistake (status VOIDED, reason required): its
    stock comes back and it leaves every figure. 409 with the codes of `void-preview`; 422
    VOID_REASON_REQUIRED for a blank reason."""
    void_order(conn, order_id, body.reason)
    return OrderDetailOut.model_validate(get_order(conn, order_id))


@router.post("/orders/{order_id}/correct", response_model=OrderDetailOut, status_code=201)
def correct(order_id: int, body: OrderCorrection, conn: sqlite3.Connection = Depends(get_db)) -> OrderDetailOut:
    """Void this order and record `order` (a POST /orders body; PENDING, PAID or COMPLETED) in its place, in
    one operation; returns the NEW order, whose replaces_order_id is this one. Every refusal of either part
    (the void's, the new sale's, a closed new day) leaves both as they were."""
    args = _record_args(body.order)
    new_id = correct_order(conn, order_id, body.reason, args.pop("channel"), args.pop("items"), **args)
    return OrderDetailOut.model_validate(get_order(conn, new_id))


@router.post("/orders/{order_id}/edit-preview", response_model=OrderEditPreviewOut)
def read_edit_preview(
    order_id: int, body: OrderEdit, conn: sqlite3.Connection = Depends(get_db)
) -> OrderEditPreviewOut:
    """Read-only: what PATCH /orders/{order_id} with this body would change (each field, each line added, removed or
    changed, the stock it moves, and the derived figures, before and after) and every rule that refuses it now
    (`blockers`, one per refused line too). Input errors are 422, as the edit's."""
    changes = body.model_dump(exclude_unset=True, exclude={"awaiting_materials"})
    return OrderEditPreviewOut.model_validate(plan_order_edit(conn, order_id, changes))


@router.patch("/orders/{order_id}", response_model=OrderDetailOut)
def edit(order_id: int, body: OrderEdit, conn: sqlite3.Connection = Depends(get_db)) -> OrderDetailOut:
    """Edit in place (accounting-rules section 20): change the sent fields, lines included, in one audited operation;
    the invoice number stays. `items` is the full list of lines: quantities may change and products be added or removed
    (stock moves with them), 409 RECIPE_CHANGED_SINCE_SALE when made units would go back by a recipe changed since the
    sale, 422 INSUFFICIENT_STOCK, PRODUCT_INACTIVE, PRODUCT_NO_UNIT_COST, PRODUCT_NO_RECIPE, ORDER_DUPLICATE_ITEM.
    409 ORDER_ALREADY_VOIDED, ORDER_EDIT_NOT_ALLOWED, ORDER_NOT_PAID, ORDER_ALREADY_SETTLED (postage_cost and the text
    fields are still allowed), PERIOD_CLOSED, MONTH_ALREADY_SETTLED; 422 for an empty body or a bad value."""
    edit_order(conn, order_id, **body.model_dump(exclude_unset=True))
    return OrderDetailOut.model_validate(get_order(conn, order_id))


@router.post("/orders/{order_id}/status", response_model=OrderDetailOut)
def change_order_status(
    order_id: int,
    body: OrderStatusUpdate,
    conn: sqlite3.Connection = Depends(get_db),
) -> OrderDetailOut:
    """Move an order (DRAFT → PENDING/PAID/COMPLETED, PENDING → PAID/COMPLETED,
    PAID → COMPLETED, and COMPLETED → PAID for a completion marked by mistake:
    the status only, nothing else changes). Anything else is a 409. CANCELLED and
    REFUNDED go through /orders/{order_id}/return. Becoming paid sets
    paid_date (body value, default today)."""
    update_order_status(
        conn, order_id, body.status, paid_date=body.paid_date, awaiting_materials=body.awaiting_materials
    )
    return OrderDetailOut.model_validate(get_order(conn, order_id))


@router.post("/orders/bulk-status", response_model=OrderBulkStatusOut)
def bulk_change_order_status(
    body: OrderBulkStatus, conn: sqlite3.Connection = Depends(get_db)
) -> OrderBulkStatusOut:
    """Move several PAID orders to COMPLETED in one call, one transaction and one audit operation (the same
    rules as /orders/{id}/status for each). All or nothing: if any listed order is not PAID the whole call is a
    409 `ORDER_BULK_NOT_ELIGIBLE` whose details list them; an unknown id is a 404."""
    rows = bulk_update_order_status(conn, body.order_ids, body.status)
    return OrderBulkStatusOut(count=len(rows), orders=rows)


@router.patch("/orders/{order_id}/paid-date", response_model=OrderDetailOut)
def change_paid_date(
    order_id: int,
    body: OrderPaidDateUpdate,
    conn: sqlite3.Connection = Depends(get_db),
) -> OrderDetailOut:
    """Move a paid, unsettled order's paid_date; its expected settlement date
    and Jalali month follow. 409 if the order is unpaid or settled, or if the
    new day falls in a month its DAY_OF_NEXT_MONTH method has already settled."""
    set_paid_date(conn, order_id, body.paid_date)
    return OrderDetailOut.model_validate(get_order(conn, order_id))


@router.get("/orders/{order_id}/return-preview", response_model=ReturnPreviewOut)
def read_return_preview(
    order_id: int, status: Literal["CANCELLED", "REFUNDED"], conn: sqlite3.Connection = Depends(get_db)
) -> ReturnPreviewOut:
    """Read-only: what cancelling (`status=CANCELLED`) or refunding (`REFUNDED`) this order would put back to stock,
    from the same open lots the write reads, and every rule that refuses it now (`blockers`: the ErrorCode and
    details the write would answer with). Accounting rules section 20."""
    return ReturnPreviewOut.model_validate(plan_return(conn, order_id, status))


@router.post("/orders/{order_id}/return", response_model=OrderDetailOut)
def return_order(
    order_id: int,
    body: OrderReturn,
    conn: sqlite3.Connection = Depends(get_db),
) -> OrderDetailOut:
    """Cancel (from DRAFT/PENDING/PAID) or refund (from PAID/COMPLETED) an order,
    restoring stock. Any other starting status is a 409."""
    process_return(conn, order_id, body.status, reason=body.reason)
    return OrderDetailOut.model_validate(get_order(conn, order_id))


@router.get(
    "/orders/{order_id}/invoice.pdf",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}}},
)
def read_invoice_pdf(order_id: int, conn: sqlite3.Connection = Depends(get_db)) -> Response:
    """The customer-facing Persian invoice PDF for an order."""
    # generate_invoice_pdf re-raises a missing order as a plain ValueError
    # (a 500 here), so check first: get_order raises NotFoundError (404).
    get_order(conn, order_id)
    with tempfile.TemporaryDirectory() as tmp_dir:
        pdf_path = Path(generate_invoice_pdf(conn, order_id, output_dir=tmp_dir))
        content = pdf_path.read_bytes()
    return Response(
        content=content,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{pdf_path.name}"'},
    )
