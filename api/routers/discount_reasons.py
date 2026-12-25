import sqlite3

from fastapi import APIRouter, Depends

from api.deps import get_db
from api.schemas.discount_reasons import DiscountReasonCreate, DiscountReasonOut, DiscountReasonUpdate
from db.discount_reasons import add_discount_reason, get_discount_reason, list_discount_reasons, update_discount_reason

router = APIRouter(tags=["discount reasons"])


@router.get("/discount-reasons", response_model=list[DiscountReasonOut])
def read_discount_reasons(
    include_inactive: bool = False, conn: sqlite3.Connection = Depends(get_db)
) -> list[DiscountReasonOut]:
    """The preset reasons for line and order discounts, in the order they were made."""
    return [DiscountReasonOut.model_validate(row) for row in list_discount_reasons(conn, include_inactive)]


@router.post("/discount-reasons", response_model=DiscountReasonOut, status_code=201)
def create_discount_reason(body: DiscountReasonCreate, conn: sqlite3.Connection = Depends(get_db)) -> DiscountReasonOut:
    return DiscountReasonOut.model_validate(get_discount_reason(conn, add_discount_reason(conn, **body.model_dump())))


@router.patch("/discount-reasons/{reason_id}", response_model=DiscountReasonOut)
def patch_discount_reason(
    reason_id: int, body: DiscountReasonUpdate, conn: sqlite3.Connection = Depends(get_db)
) -> DiscountReasonOut:
    """Rename a reason (every discount that has it shows the new name), (de)activate it, or set its default. There is no delete."""
    update_discount_reason(conn, reason_id, **body.model_dump(exclude_unset=True))
    return DiscountReasonOut.model_validate(get_discount_reason(conn, reason_id))
