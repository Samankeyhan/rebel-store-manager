"""The web shop's orders: the inbox a manager decides on (a viewer only looks: api/auth.py), the mappings, the connection, and the
one address Sazito itself calls."""

import json
import sqlite3
from typing import Literal

from fastapi import APIRouter, Depends, Request

from api import sazito_pull
from api.deps import get_db
from api.schemas.sazito import (
    DiscountCodeChoice,
    DiscountCodeOut,
    PaymentTypeChoice,
    PaymentTypeOut,
    SazitoConfirm,
    SazitoIgnore,
    SazitoLinkOrder,
    SazitoOrderOut,
    SazitoOrderRowOut,
    SazitoSettingsUpdate,
    SazitoStatusOut,
    Seen,
    VariantChoices,
    VariantOut,
    WebhookOut,
)
from db import sazito_mapping, sazito_orders

router = APIRouter(tags=["sazito"])

MOST_WEBHOOK_BYTES = 1_000_000


def _status(conn: sqlite3.Connection) -> SazitoStatusOut:
    link = sazito_mapping.get_link(conn)
    del link["id"]
    waiting = sazito_orders.count_waiting(conn)
    return SazitoStatusOut(**link, **sazito_pull.state(), new_count=waiting["new"], attention_count=waiting["attention"])


def _order(conn: sqlite3.Connection, sazito_id: int) -> SazitoOrderOut:
    return SazitoOrderOut.model_validate(sazito_orders.get_sazito_order(conn, sazito_id))


@router.post("/hooks/sazito", response_model=WebhookOut, include_in_schema=False)
async def sazito_webhook(request: Request) -> WebhookOut:
    """Sazito says that something happened. Its token was checked before this runs (api/auth.py `TOKEN_ONLY`). Of the body only the
    order's id is used, to read that order from Sazito; it must be answered with 200 within 5 seconds, so nothing is read or stored here."""
    body = b""
    async for part in request.stream():
        body += part
        if len(body) > MOST_WEBHOOK_BYTES:
            break
    sazito_pull.announce(_order_id(body))
    return WebhookOut()


def _order_id(body: bytes) -> int | None:
    try:
        entity = json.loads(body)["entity"]
        # a second event of every update carries an audit record instead of the order: no order_identifier
        return entity["id"] if entity["order_identifier"] and type(entity["id"]) is int and 0 < entity["id"] < 2**53 else None
    except (ValueError, KeyError, TypeError, RecursionError):
        return None


# ---------------------------------------------------------------- the connection


@router.get("/sazito/status", response_model=SazitoStatusOut)
def read_status(conn: sqlite3.Connection = Depends(get_db)) -> SazitoStatusOut:
    return _status(conn)


@router.post("/sazito/pull", response_model=SazitoStatusOut)
def pull_now(conn: sqlite3.Connection = Depends(get_db)) -> SazitoStatusOut:
    """«دریافت الآن»: starts reading the last 3 days and answers at once with `running` 1; `GET /sazito/status` tells when it ended.
    409 SAZITO_NOT_CONNECTED, SAZITO_PULL_TOO_SOON."""
    sazito_pull.ask(sazito_mapping.get_link(conn)["import_from"])
    return _status(conn)


@router.patch("/sazito/settings", response_model=SazitoStatusOut)
def patch_settings(body: SazitoSettingsUpdate, conn: sqlite3.Connection = Depends(get_db)) -> SazitoStatusOut:
    sazito_mapping.set_link_settings(conn, **body.model_dump(exclude_unset=True))
    return _status(conn)


# ---------------------------------------------------------------- the inbox


@router.get("/sazito/orders", response_model=list[SazitoOrderRowOut])
def read_orders(
    view: Literal["new", "attention", "confirmed", "ignored"] = "new", conn: sqlite3.Connection = Depends(get_db)
) -> list[SazitoOrderRowOut]:
    """One view of the inbox, newest first. attention: changed on Sazito after the decision."""
    return [SazitoOrderRowOut.model_validate(row) for row in sazito_orders.list_sazito_orders(conn, view)]


@router.get("/sazito/orders/{sazito_id}", response_model=SazitoOrderOut)
def read_order(sazito_id: int, conn: sqlite3.Connection = Depends(get_db)) -> SazitoOrderOut:
    return _order(conn, sazito_id)


@router.post("/sazito/orders/{sazito_id}/confirm", response_model=SazitoOrderOut)
def confirm(sazito_id: int, body: SazitoConfirm, conn: sqlite3.Connection = Depends(get_db)) -> SazitoOrderOut:
    """Record the sale; `order_id` of the answer is the new order. 409 SAZITO_ORDER_CHANGED, SAZITO_ORDER_WRONG_STATE,
    SAZITO_ORDER_BLOCKED, and every refusal of a normal sale."""
    choices = body.model_dump()
    sazito_orders.confirm_sazito_order(conn, sazito_id, choices.pop("fingerprint"), **choices)
    return _order(conn, sazito_id)


@router.post("/sazito/orders/{sazito_id}/link", response_model=SazitoOrderOut)
def link(sazito_id: int, body: SazitoLinkOrder, conn: sqlite3.Connection = Depends(get_db)) -> SazitoOrderOut:
    """It was already typed by hand as this order. 409 SAZITO_LINK_REFUSED."""
    sazito_orders.link_to_order(conn, sazito_id, body.fingerprint, body.order_id)
    return _order(conn, sazito_id)


@router.post("/sazito/orders/{sazito_id}/ignore", response_model=SazitoOrderOut)
def ignore(sazito_id: int, body: SazitoIgnore, conn: sqlite3.Connection = Depends(get_db)) -> SazitoOrderOut:
    sazito_orders.ignore_sazito_order(conn, sazito_id, body.fingerprint, body.reason)
    return _order(conn, sazito_id)


@router.post("/sazito/orders/{sazito_id}/put-back", response_model=SazitoOrderOut)
def put_back(sazito_id: int, body: Seen, conn: sqlite3.Connection = Depends(get_db)) -> SazitoOrderOut:
    """An ignored one, or one whose order was voided, waits for a decision again."""
    sazito_orders.put_back(conn, sazito_id, body.fingerprint)
    return _order(conn, sazito_id)


@router.post("/sazito/orders/{sazito_id}/mark-handled", response_model=SazitoOrderOut)
def mark_handled(sazito_id: int, body: Seen, conn: sqlite3.Connection = Depends(get_db)) -> SazitoOrderOut:
    """The later change on Sazito was dealt with by hand; the order in the app is not touched."""
    sazito_orders.mark_handled(conn, sazito_id, body.fingerprint)
    return _order(conn, sazito_id)


# ---------------------------------------------------------------- the mappings


@router.get("/sazito/variants", response_model=list[VariantOut])
def read_variants(conn: sqlite3.Connection = Depends(get_db)) -> list[VariantOut]:
    return [VariantOut.model_validate(row) for row in sazito_mapping.list_variants(conn)]


@router.put("/sazito/variants", response_model=list[VariantOut])
def put_variants(body: VariantChoices, conn: sqlite3.Connection = Depends(get_db)) -> list[VariantOut]:
    """Only the variants sent change, all or none; `product_id` null takes a choice back."""
    sazito_mapping.set_variant_products(conn, [choice.model_dump() for choice in body.choices])
    return read_variants(conn)


@router.get("/sazito/discount-codes", response_model=list[DiscountCodeOut])
def read_discount_codes(conn: sqlite3.Connection = Depends(get_db)) -> list[DiscountCodeOut]:
    return [DiscountCodeOut.model_validate(row) for row in sazito_mapping.list_discount_codes(conn)]


@router.put("/sazito/discount-codes", response_model=list[DiscountCodeOut])
def put_discount_code(body: DiscountCodeChoice, conn: sqlite3.Connection = Depends(get_db)) -> list[DiscountCodeOut]:
    sazito_mapping.set_discount_code(conn, body.code, body.reason_id)
    return read_discount_codes(conn)


@router.get("/sazito/payment-types", response_model=list[PaymentTypeOut])
def read_payment_types(conn: sqlite3.Connection = Depends(get_db)) -> list[PaymentTypeOut]:
    return [PaymentTypeOut.model_validate(row) for row in sazito_mapping.list_payment_types(conn)]


@router.put("/sazito/payment-types", response_model=list[PaymentTypeOut])
def put_payment_type(body: PaymentTypeChoice, conn: sqlite3.Connection = Depends(get_db)) -> list[PaymentTypeOut]:
    sazito_mapping.set_payment_type(conn, body.code, body.payment_method_id)
    return read_payment_types(conn)
