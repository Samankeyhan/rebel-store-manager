import sqlite3

from fastapi import APIRouter, Depends, Response

from api.deps import get_db
from api.schemas.partners import (
    PartnerBalancesOut,
    PartnerCreate,
    PartnerDetailOut,
    PartnerMovementCreate,
    PartnerMovementOut,
    PartnerMovementPreviewIn,
    PartnerMovementPreviewOut,
    PartnerMovementUpdate,
    PartnerOut,
    PartnerUpdate,
    ProfitToComeSharesOut,
    ShareSetCreate,
    ShareSetsOut,
)
from db.errors import NotFoundError
from db.partner_balances import (
    get_partner_balances,
    get_partner_detail,
    get_profit_to_come_shares,
    preview_partner_movement,
)
from db.partner_money import (
    delete_partner_movement,
    get_partner_movement,
    list_partner_movements,
    record_partner_movement,
    update_partner_movement,
)
from db.partner_shares import delete_share_set, list_share_sets, set_partner_shares
from db.partners import (
    add_partner,
    deactivate_partner,
    get_partner,
    list_partners,
    reactivate_partner,
    update_partner,
)

router = APIRouter(tags=["partners"])


@router.get("/partners", response_model=list[PartnerOut])
def read_partners(
    active_only: bool = True, conn: sqlite3.Connection = Depends(get_db)
) -> list[PartnerOut]:
    return [PartnerOut.model_validate(p) for p in list_partners(conn, active_only)]


@router.get("/partners/profit-to-come", response_model=ProfitToComeSharesOut)
def read_profit_to_come_shares(conn: sqlite3.Connection = Depends(get_db)) -> ProfitToComeSharesOut:
    """For information: each partner's share of the profit still to come (section 11). Changes no balance."""
    return ProfitToComeSharesOut.model_validate(get_profit_to_come_shares(conn))


@router.get("/partners/balances", response_model=PartnerBalancesOut)
def read_partner_balances(conn: sqlite3.Connection = Depends(get_db)) -> PartnerBalancesOut:
    """Every partner (inactive included): earned, withdrawn, deposited and balance through today (section 11)."""
    return PartnerBalancesOut.model_validate(get_partner_balances(conn))


@router.get("/partners/{partner_id}/ledger", response_model=PartnerDetailOut)
def read_partner_ledger(partner_id: int, conn: sqlite3.Connection = Depends(get_db)) -> PartnerDetailOut:
    return PartnerDetailOut.model_validate(get_partner_detail(conn, partner_id))


def build_partner(conn: sqlite3.Connection, partner_id: int) -> PartnerOut:
    partner = get_partner(conn, partner_id)
    if partner is None:
        raise NotFoundError(f"Partner with id {partner_id} does not exist")
    return PartnerOut.model_validate(partner)


@router.post("/partners", response_model=PartnerOut, status_code=201)
def create_partner(
    body: PartnerCreate, conn: sqlite3.Connection = Depends(get_db)
) -> PartnerOut:
    partner_id = add_partner(
        conn,
        body.name,
        body.current_percentage,
        phone=body.phone,
        email=body.email,
        notes=body.notes,
    )
    return build_partner(conn, partner_id)


@router.post("/partners/{partner_id}/deactivate", response_model=PartnerOut)
def deactivate(partner_id: int, conn: sqlite3.Connection = Depends(get_db)) -> PartnerOut:
    """409 PARTNER_HAS_SHARE while the partner has a share this month or later."""
    deactivate_partner(conn, partner_id)
    return build_partner(conn, partner_id)


@router.post("/partners/{partner_id}/reactivate", response_model=PartnerOut)
def reactivate(partner_id: int, conn: sqlite3.Connection = Depends(get_db)) -> PartnerOut:
    """Active again, with no share: a new share set gives one."""
    reactivate_partner(conn, partner_id)
    return build_partner(conn, partner_id)


@router.patch("/partners/{partner_id}", response_model=PartnerOut)
def patch_partner(partner_id: int, body: PartnerUpdate, conn: sqlite3.Connection = Depends(get_db)) -> PartnerOut:
    update_partner(conn, partner_id, **body.model_dump(exclude_unset=True))
    return build_partner(conn, partner_id)


# ---------------------------------------------------------------- shares


@router.get("/partner-shares", response_model=ShareSetsOut)
def read_share_sets(conn: sqlite3.Connection = Depends(get_db)) -> ShareSetsOut:
    return ShareSetsOut.model_validate(list_share_sets(conn))


@router.post("/partner-shares", response_model=ShareSetsOut, status_code=201)
def save_share_set(body: ShareSetCreate, conn: sqlite3.Connection = Depends(get_db)) -> ShareSetsOut:
    """Save the shares in force from the first day of a Jalali month (replacing that month's set); may add partners."""
    set_partner_shares(
        conn,
        body.jalali_year,
        body.jalali_month,
        [line.model_dump() for line in body.lines],
        new_partners=[new.model_dump() for new in body.new_partners],
        note=body.note,
    )
    return ShareSetsOut.model_validate(list_share_sets(conn))


@router.delete("/partner-shares/{set_id}", response_model=ShareSetsOut)
def remove_share_set(set_id: int, conn: sqlite3.Connection = Depends(get_db)) -> ShareSetsOut:
    delete_share_set(conn, set_id)
    return ShareSetsOut.model_validate(list_share_sets(conn))


# ---------------------------------------------------------------- withdrawals and deposits


@router.get("/partner-movements", response_model=list[PartnerMovementOut])
def read_movements(
    partner_id: int | None = None, conn: sqlite3.Connection = Depends(get_db)
) -> list[PartnerMovementOut]:
    return [PartnerMovementOut.model_validate(m) for m in list_partner_movements(conn, partner_id)]


@router.post("/partner-movements/preview", response_model=PartnerMovementPreviewOut)
def preview_movement(
    body: PartnerMovementPreviewIn, conn: sqlite3.Connection = Depends(get_db)
) -> PartnerMovementPreviewOut:
    """The balance before and after; an advance is a warning, never a refusal. Writes nothing."""
    return PartnerMovementPreviewOut.model_validate(
        preview_partner_movement(conn, body.partner_id, body.kind, body.amount, body.exclude_movement_id)
    )


@router.post("/partner-movements", response_model=PartnerMovementOut, status_code=201)
def create_movement(
    body: PartnerMovementCreate, conn: sqlite3.Connection = Depends(get_db)
) -> PartnerMovementOut:
    movement_id = record_partner_movement(
        conn, body.partner_id, body.kind, body.amount, body.movement_date, note=body.note
    )
    return PartnerMovementOut.model_validate(get_partner_movement(conn, movement_id))


@router.patch("/partner-movements/{movement_id}", response_model=PartnerMovementOut)
def edit_movement(
    movement_id: int, body: PartnerMovementUpdate, conn: sqlite3.Connection = Depends(get_db)
) -> PartnerMovementOut:
    """Only the sent fields change; `note: null` clears the note."""
    fields = body.model_dump(exclude_unset=True)
    update_partner_movement(
        conn,
        movement_id,
        kind=fields.get("kind"),
        amount=fields.get("amount"),
        movement_date=fields.get("movement_date"),
        note=fields.get("note"),
        clear_note="note" in fields and fields["note"] is None,
    )
    return PartnerMovementOut.model_validate(get_partner_movement(conn, movement_id))


@router.delete("/partner-movements/{movement_id}", status_code=204)
def remove_movement(movement_id: int, conn: sqlite3.Connection = Depends(get_db)) -> Response:
    delete_partner_movement(conn, movement_id)
    return Response(status_code=204)
