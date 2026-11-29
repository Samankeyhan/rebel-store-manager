import sqlite3

from fastapi import APIRouter, Depends

from api.deps import get_db
from api.schemas.consignments import (
    ConsigneeCreate,
    ConsigneeDetailOut,
    ConsigneeOut,
    ConsigneeReturnCreate,
    ConsigneeUpdate,
    HandoverCancel,
    HandoverCancelPreviewOut,
    HandoverCreate,
    HandoverOut,
    HandoverPreviewOut,
    HandoverSummaryOut,
    HandoverUpdate,
    ReturnPreviewOut,
)
from db.consignees import add_consignee, list_consignees, require_consignee, update_consignee
from db.consignments import (
    cancel_handover,
    consignee_figures,
    consignee_returns,
    empty_figures,
    get_handover,
    list_handovers,
    open_lines,
    plan_cancel_handover,
    plan_consignment_return,
    plan_handover,
    record_consignment_return,
    record_handover,
    update_handover,
)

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


@router.post("/consignees/{consignee_id}/returns/preview", response_model=ReturnPreviewOut)
def preview_consignee_return(
    consignee_id: int, body: ConsigneeReturnCreate, conn: sqlite3.Connection = Depends(get_db)
) -> ReturnPreviewOut:
    """Read-only: what the return puts back and every rule that refuses it now (`blockers`). Writes nothing."""
    return ReturnPreviewOut.model_validate(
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
