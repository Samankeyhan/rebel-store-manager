from fastapi import APIRouter

from api.integrity import current_status
from api.schemas.integrity import IntegrityStatusOut

router = APIRouter(tags=["integrity"])


@router.get("/integrity-status", response_model=IntegrityStatusOut)
def read_integrity_status() -> IntegrityStatusOut:
    """The result of the check made after this start: "pending" until it has run. Warnings count as "ok"."""
    status = current_status()
    return IntegrityStatusOut(
        state=status.state,
        problem_checks=list(status.problem_checks),
        unfinished_checks=list(status.unfinished_checks),
        checked_at=status.checked_at,
    )
