import sqlite3
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from api.deps import get_db
from api.schemas.common import DateStr
from api.schemas.closings import (
    ClosingCreate,
    ClosingForDayOut,
    ClosingOut,
    ClosingPreviewIn,
    ClosingPreviewOut,
    ClosingReopen,
)
from db.closings import close_period, list_closings, preview_closing, reopen_closing
from db.period_lock import closing_for_day
from db.timeutil import validate_calendar_date

router = APIRouter(tags=["closings"])


def _closing(conn: sqlite3.Connection, closing_id: int) -> ClosingOut:
    return ClosingOut.model_validate(next(c for c in list_closings(conn) if c["id"] == closing_id))


@router.get("/closings", response_model=list[ClosingOut])
def read_closings(conn: sqlite3.Connection = Depends(get_db)) -> list[ClosingOut]:
    """Latest period first, each with its profit now and the change since the closing (section 11)."""
    return [ClosingOut.model_validate(c) for c in list_closings(conn)]


@router.get("/closings/for-day", response_model=ClosingForDayOut)
def for_day(
    date: Annotated[DateStr, Query(description="A local day, YYYY-MM-DD")], conn: sqlite3.Connection = Depends(get_db)
) -> ClosingForDayOut:
    """The closing whose period contains the day, for the closed-day warning of the forms (section 11)."""
    return ClosingForDayOut.model_validate({"closing": closing_for_day(conn, validate_calendar_date(date))})


@router.post("/closings/preview", response_model=ClosingPreviewOut)
def preview(body: ClosingPreviewIn, conn: sqlite3.Connection = Depends(get_db)) -> ClosingPreviewOut:
    return ClosingPreviewOut.model_validate(preview_closing(conn, body.period_end))


@router.post("/closings", response_model=ClosingOut, status_code=201)
def create(body: ClosingCreate, conn: sqlite3.Connection = Depends(get_db)) -> ClosingOut:
    return _closing(conn, close_period(conn, body.period_end, note=body.note))


@router.post("/closings/{closing_id}/reopen", response_model=ClosingOut)
def reopen(
    closing_id: int, body: ClosingReopen, conn: sqlite3.Connection = Depends(get_db)
) -> ClosingOut:
    reopen_closing(conn, closing_id, note=body.note)
    return _closing(conn, closing_id)
