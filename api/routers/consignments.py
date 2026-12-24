import sqlite3
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, Response

from api.deps import get_db
from api.schemas.common import DateStr
from api.schemas.consignments import (
    AllocationPreviewOut,
    ConsigneeCreate,
    ConsigneeDetailOut,
    ConsigneeOut,
    ConsigneePaymentCreate,
    ConsigneePaymentOut,
    ConsigneePaymentUpdate,
    ConsigneeReturnCreate,
    ConsigneeSaleCreate,
    ConsigneeUpdate,
    ConsignmentSummaryOut,
    HandoverCancel,
    HandoverCancelPreviewOut,
    HandoverCreate,
    HandoverOut,
    HandoverPreviewOut,
    HandoverSummaryOut,
    HandoverUpdate,
    ConsigneeReturnPreviewOut,
    SalePreviewOut,
)
from api.schemas.orders import OrderDetailOut
from db.consignee_payments import (
    allocate_oldest_first,
    delete_consignee_payment,
    get_consignee_payment,
    list_consignee_payments,
    record_consignee_payment,
    update_consignee_payment,
)
from db.consignees import add_consignee, list_consignees, require_consignee, update_consignee
from db.consignments import (
    cancel_handover,
    consignee_figures,
    consignee_returns,
    empty_figures,
    get_consignment_summary,
    get_handover,
    list_handovers,
    list_sales,
    open_lines,
    plan_cancel_handover,
    plan_consignment_return,
    plan_consignment_sale,
    plan_handover,
    record_consignment_return,
    record_consignment_sale,
    record_handover,
    update_handover,
)
from db.orders import get_order
from pdf.handover_sheet import generate_handover_pdf

router = APIRouter(tags=["consignment"])


def _consignee_row(conn: sqlite3.Connection, consignee_id: int, figures: dict | None = None) -> dict:
    row = require_consignee(conn, consignee_id)
    figures = figures if figures is not None else consignee_figures(conn)
    return {**row, **figures.get(consignee_id, empty_figures())}


def build_consignee(conn: sqlite3.Connection, consignee_id: int) -> ConsigneeDetailOut:
    row = _consignee_row(conn, consignee_id)
    return ConsigneeDetailOut.model_validate({
        **row,
        "open_lines": open_lines(conn, consignee_id),
        "handovers": list_handovers(conn, consignee_id, include_cancelled=True),
        "returns": consignee_returns(conn, consignee_id),
        "sales": list_sales(conn, consignee_id, include_voided=True),
        "payments": list_consignee_payments(conn, consignee_id),
    })


def build_handover(conn: sqlite3.Connection, consignment_id: int) -> HandoverOut:
    return HandoverOut.model_validate(get_handover(conn, consignment_id))


def _lines(body_lines) -> list[dict]:
    return [line.model_dump() for line in body_lines]


# ----------------------------------------------------------------------------- consignees


@router.get("/consignees", response_model=list[ConsigneeOut])
def read_consignees(include_inactive: bool = False, conn: sqlite3.Connection = Depends(get_db)) -> list[ConsigneeOut]:
    """Consignees by name, each with the goods it still holds (units, value at cost and at price)."""
    figures = consignee_figures(conn)
    return [
        ConsigneeOut.model_validate({**row, **figures.get(row["id"], empty_figures())})
        for row in list_consignees(conn, include_inactive)
    ]


@router.post("/consignees", response_model=ConsigneeDetailOut, status_code=201)
def create_consignee(body: ConsigneeCreate, conn: sqlite3.Connection = Depends(get_db)) -> ConsigneeDetailOut:
    consignee_id = add_consignee(
        conn, body.name, default_discount_bps=body.default_discount_bps, phone=body.phone, notes=body.notes
    )
    return build_consignee(conn, consignee_id)


@router.get("/consignees/{consignee_id}", response_model=ConsigneeDetailOut)
def read_consignee(consignee_id: int, conn: sqlite3.Connection = Depends(get_db)) -> ConsigneeDetailOut:
    return build_consignee(conn, consignee_id)


@router.patch("/consignees/{consignee_id}", response_model=ConsigneeDetailOut)
def patch_consignee(
    consignee_id: int, body: ConsigneeUpdate, conn: sqlite3.Connection = Depends(get_db)
) -> ConsigneeDetailOut:
    """Only the fields present in the body change. phone and notes can be cleared with null; the others cannot."""
    update_consignee(conn, consignee_id, **body.model_dump(exclude_unset=True))
    return build_consignee(conn, consignee_id)


# ----------------------------------------------------------------------------- returns


@router.post("/consignees/{consignee_id}/returns/preview", response_model=ConsigneeReturnPreviewOut)
def preview_consignee_return(
    consignee_id: int, body: ConsigneeReturnCreate, conn: sqlite3.Connection = Depends(get_db)
) -> ConsigneeReturnPreviewOut:
    """Read-only: what the return puts back and every rule that refuses it now (`blockers`). Writes nothing."""
    return ConsigneeReturnPreviewOut.model_validate(
        plan_consignment_return(conn, consignee_id, _lines_of_return(body), body.return_date)
    )


def _lines_of_return(body: ConsigneeReturnCreate) -> list[dict]:
    return _lines(body.lines)


@router.post("/consignees/{consignee_id}/returns", response_model=ConsigneeDetailOut, status_code=201)
def create_consignee_return(
    consignee_id: int, body: ConsigneeReturnCreate, conn: sqlite3.Connection = Depends(get_db)
) -> ConsigneeDetailOut:
    """Unsold units back into stock at the hand-over lines' frozen cost; no P&L effect."""
    record_consignment_return(conn, consignee_id, _lines_of_return(body), body.return_date, body.notes)
    return build_consignee(conn, consignee_id)


# ----------------------------------------------------------------------------- hand-overs


@router.get("/consignments", response_model=list[HandoverSummaryOut])
def read_handovers(
    consignee_id: int | None = None, include_cancelled: bool = False, conn: sqlite3.Connection = Depends(get_db)
) -> list[HandoverSummaryOut]:
    return [
        HandoverSummaryOut.model_validate(row) for row in list_handovers(conn, consignee_id, include_cancelled)
    ]


@router.post("/consignments/preview", response_model=HandoverPreviewOut)
def preview_handover(body: HandoverCreate, conn: sqlite3.Connection = Depends(get_db)) -> HandoverPreviewOut:
    """Read-only: per line the price, the frozen cost and the units from stock / to make, and every rule that refuses the
    hand-over now (`blockers`). Writes nothing."""
    return HandoverPreviewOut.model_validate(
        plan_handover(conn, body.consignee_id, _lines(body.lines), body.handover_date, body.discount_bps)
    )


@router.post("/consignments", response_model=HandoverOut, status_code=201)
def create_handover(body: HandoverCreate, conn: sqlite3.Connection = Depends(get_db)) -> HandoverOut:
    """Goods leave the shelf; nothing reaches the P&L until they are reported sold."""
    consignment_id = record_handover(
        conn, body.consignee_id, _lines(body.lines), body.handover_date, body.discount_bps, body.notes
    )
    return build_handover(conn, consignment_id)


@router.get("/consignments/{consignment_id}", response_model=HandoverOut)
def read_handover(consignment_id: int, conn: sqlite3.Connection = Depends(get_db)) -> HandoverOut:
    return build_handover(conn, consignment_id)


@router.get(
    "/consignments/{consignment_id}/sheet.pdf",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}}},
)
def read_handover_sheet(consignment_id: int, conn: sqlite3.Connection = Depends(get_db)) -> Response:
    """The hand-over sheet to print and sign (consignment prices, never a cost). 404 unknown id."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        pdf_path = Path(generate_handover_pdf(conn, consignment_id, output_dir=tmp_dir))
        content = pdf_path.read_bytes()
    return Response(
        content=content,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{pdf_path.name}"'},
    )


@router.patch("/consignments/{consignment_id}", response_model=HandoverOut)
def patch_handover(
    consignment_id: int, body: HandoverUpdate, conn: sqlite3.Connection = Depends(get_db)
) -> HandoverOut:
    """Only the fields present change: the day, the note (null clears it), line prices. No stock or money moves."""
    fields = body.model_dump(exclude_unset=True)
    update_handover(conn, consignment_id, **fields)
    return build_handover(conn, consignment_id)


@router.get("/consignments/{consignment_id}/cancel-preview", response_model=HandoverCancelPreviewOut)
def read_cancel_preview(consignment_id: int, conn: sqlite3.Connection = Depends(get_db)) -> HandoverCancelPreviewOut:
    """Read-only: what cancelling puts back and every rule that refuses it now (`blockers`)."""
    return HandoverCancelPreviewOut.model_validate(plan_cancel_handover(conn, consignment_id))


@router.post("/consignments/{consignment_id}/cancel", response_model=HandoverOut)
def post_cancel_handover(
    consignment_id: int, body: HandoverCancel, conn: sqlite3.Connection = Depends(get_db)
) -> HandoverOut:
    cancel_handover(conn, consignment_id, body.reason)
    return build_handover(conn, consignment_id)


# ----------------------------------------------------------------------------- sold records


@router.post("/consignees/{consignee_id}/sales/preview", response_model=SalePreviewOut)
def preview_consignee_sale(
    consignee_id: int, body: ConsigneeSaleCreate, conn: sqlite3.Connection = Depends(get_db)
) -> SalePreviewOut:
    """Read-only: the revenue, COGS and profit the sale would book and every rule that refuses it now (`blockers`)."""
    return SalePreviewOut.model_validate(plan_consignment_sale(conn, consignee_id, _sale_lines(body), body.sale_date))


def _sale_lines(body: ConsigneeSaleCreate) -> list[dict]:
    return _lines(body.lines)


@router.post("/consignees/{consignee_id}/sales", response_model=OrderDetailOut, status_code=201)
def create_consignee_sale(
    consignee_id: int, body: ConsigneeSaleCreate, conn: sqlite3.Connection = Depends(get_db)
) -> OrderDetailOut:
    """What the consignee sold, as one CONSIGNMENT order (PENDING): revenue and COGS at the frozen price and cost; the
    consignee owes the total. Undo it with POST /orders/{id}/void."""
    order_id = record_consignment_sale(conn, consignee_id, _sale_lines(body), body.sale_date, body.notes)
    return OrderDetailOut.model_validate(get_order(conn, order_id))


# ----------------------------------------------------------------------------- payments


def build_payment(conn: sqlite3.Connection, payment_id: int) -> ConsigneePaymentOut:
    return ConsigneePaymentOut.model_validate(get_consignee_payment(conn, payment_id))


@router.get("/consignee-payments", response_model=list[ConsigneePaymentOut])
def read_consignee_payments(
    consignee_id: int | None = None,
    start_date: DateStr | None = None,
    end_date: DateStr | None = None,
    conn: sqlite3.Connection = Depends(get_db),
) -> list[ConsigneePaymentOut]:
    """Money received from consignees, newest first, with how each payment was spread. Dates are local days."""
    return [
        ConsigneePaymentOut.model_validate(p) for p in list_consignee_payments(conn, consignee_id, start_date, end_date)
    ]


@router.get("/consignee-payments/allocation-preview", response_model=list[AllocationPreviewOut])
def read_allocation_preview(
    consignee_id: int, amount: int, conn: sqlite3.Connection = Depends(get_db)
) -> list[AllocationPreviewOut]:
    """Read-only: how `amount` would be spread over the consignee's open sales, oldest first."""
    return [AllocationPreviewOut.model_validate(a) for a in allocate_oldest_first(conn, consignee_id, amount)]


@router.get("/consignee-payments/{payment_id}", response_model=ConsigneePaymentOut)
def read_consignee_payment(payment_id: int, conn: sqlite3.Connection = Depends(get_db)) -> ConsigneePaymentOut:
    return build_payment(conn, payment_id)


@router.post("/consignee-payments", response_model=ConsigneePaymentOut, status_code=201)
def create_consignee_payment(
    body: ConsigneePaymentCreate, conn: sqlite3.Connection = Depends(get_db)
) -> ConsigneePaymentOut:
    allocations = None if body.allocations is None else [a.model_dump() for a in body.allocations]
    payment_id = record_consignee_payment(
        conn, body.consignee_id, body.payment_date, body.amount, body.method, body.reference, body.note, allocations
    )
    return build_payment(conn, payment_id)


@router.patch("/consignee-payments/{payment_id}", response_model=ConsigneePaymentOut)
def patch_consignee_payment(
    payment_id: int, body: ConsigneePaymentUpdate, conn: sqlite3.Connection = Depends(get_db)
) -> ConsigneePaymentOut:
    """Only the day, method, reference and note change (reference and note can be cleared with null)."""
    update_consignee_payment(conn, payment_id, **body.model_dump(exclude_unset=True))
    return build_payment(conn, payment_id)


@router.delete("/consignee-payments/{payment_id}", status_code=204)
def remove_consignee_payment(payment_id: int, conn: sqlite3.Connection = Depends(get_db)) -> Response:
    """Remove a payment entered by mistake with its allocations; the consignee owes it again."""
    delete_consignee_payment(conn, payment_id)
    return Response(status_code=204)


# ----------------------------------------------------------------------------- summary


@router.get("/consignment/summary", response_model=ConsignmentSummaryOut)
def read_consignment_summary(
    start_date: DateStr | None = None, end_date: DateStr | None = None, conn: sqlite3.Connection = Depends(get_db)
) -> ConsignmentSummaryOut:
    """Per consignee and in total: goods still out, what is owed now, and for the local days start_date..end_date the sales
    reported and the money received. Payments are cash, never P&L, never part of a settlement."""
    return ConsignmentSummaryOut.model_validate(get_consignment_summary(conn, start_date, end_date))
