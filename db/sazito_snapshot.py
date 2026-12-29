"""Reading one order as Sazito's API gives it (docs/accounting-rules.md section 29): pure functions, no database, no network.
`read_order(raw)` keeps only what the shop needs (`snapshot`): a list of names, so an address, an email, a place on the map, the
receipt and Sazito's `order_identifier` (it opens the order without a key) never reach the database. Sazito's amounts are whole
Toman; the snapshot holds Rial (`currency.toman_to_rial`). An order that cannot be read is a ValidationError that names the field,
never its value.
What real orders showed (300 of them, 2026-12-29), and the documents do not say:
- final_total = net_total − discount_total − credit_total + shipping_total + vat. net_total is after sale prices. coupon_total was 0
  in all of them; it is read as one more discount, and `adds_up` refuses the order if that is wrong.
- `single_item_raw_price` is the price before a sale and 0 without one; `has_raw_price` is false either way.
- `payment_status` is paid (gateways) or approved (card to card); waiting_for_approval is a receipt nobody approved yet.
- An edited order keeps the amount that was paid; the total follows the new items. Total − paid is what the customer still owes, or
  gets back. `payment_pricing_adjustment_amount` was 0 in all of them, the edited ones too.
`fingerprint(snapshot)` covers what matters for the sale (`COMPARED`), so a new shipping status or a renamed product does not read as
a changed order; `changes(old, new)` lists what differs."""

import hashlib
import json

from db.currency import toman_to_rial
from db.errors import ValidationError
from db.names import stored_form
from db.timeutil import moment_from_iso

STATUSES = ("started", "shipping", "shipped", "complete", "cancelled", "failed")
CANCELLED, FAILED = "cancelled", "failed"
PAID_PAYMENT_STATUSES = ("paid", "approved")

# What makes a new version of an order: a field of the snapshot each, and the lines without their titles.
COMPARED = (
    "customer_name", "phone", "city", "province", "comment", "codes", "payment_codes",
    "net", "discount", "credit", "coupon", "shipping", "vat", "adjustment", "total", "paid", "is_paid", "is_cancelled",
)
_LINE_COMPARED = ("variant_id", "quantity", "price", "raw_price")


_MOST = 100_000_000_000_000  # larger than any real id or Toman amount, and its Rial still fits the database


class _Unreadable(ValueError):
    pass


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _dicts(value) -> list[dict]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _text(value) -> str | None:
    return (stored_form(value) or None) if isinstance(value, str) else None


def _whole(source: dict, name: str, least: int = 0) -> int:
    value = source.get(name)
    if isinstance(value, bool) or not isinstance(value, int) or not least <= value <= _MOST:
        raise _Unreadable(name)
    return value


def _rial(source: dict, name: str, required: bool = True) -> int:
    if not required and source.get(name) is None:
        return 0
    return toman_to_rial(_whole(source, name))


def _moment(source: dict, name: str) -> str:
    try:
        return moment_from_iso(source.get(name))
    except (TypeError, ValueError, OverflowError):
        raise _Unreadable(name) from None


def _phone(value) -> str | None:
    text = _text(value)
    if text is None:
        return None
    return "0" + text[3:] if text.startswith("+98") else text


def _line(item: dict) -> dict:
    variant = _dict(item.get("product_variant"))
    price, before = _rial(item, "single_item_price"), _rial(item, "single_item_raw_price", required=False)
    variant_id, product_id = variant.get("id"), _dict(variant.get("product")).get("id")
    return {
        "variant_id": variant_id if type(variant_id) is int and 0 < variant_id <= _MOST else None,
        "sazito_product_id": product_id if type(product_id) is int and 0 < product_id <= _MOST else None,
        "sku": _text(variant.get("sku")),
        "title": _text(item.get("name")) or _text(variant.get("title")) or "",
        "quantity": _whole(item, "no_of_items", 1),
        "price": price,
        "raw_price": max(price, before),  # the price before the sale; the price itself without one
        "total": _rial(item, "total_items_price"),
    }


def _payment(receipt: dict) -> dict | None:
    payment = _dict(receipt.get("payment"))
    if not payment:
        return None
    kind = _dict(payment.get("payment_type"))
    return {
        "code": _text(kind.get("reference_code")), "title": _text(kind.get("title_fa")),
        "sub_type": _text(payment.get("payment_sub_type")), "status": _text(payment.get("payment_status")),
        "amount": _rial(payment, "payment_amount"), "at": _moment(receipt, "created_at"),
    }


def read_order(raw) -> dict:
    """The snapshot of one order of `GET /api/v1/orders`."""
    order = _dict(raw)
    try:
        invoice, user = _dict(order.get("invoice")), _dict(order.get("user"))
        address = _dict(invoice.get("shipping_address"))
        number, status = _text(order.get("order_number")), _text(order.get("status"))
        if number is None:
            raise _Unreadable("order_number")
        if status is None:
            raise _Unreadable("status")
        lines = [_line(item) for item in _dicts(invoice.get("invoice_items"))]
        payments = [p for p in map(_payment, _dicts(invoice.get("receipts")) or [_dict(order.get("receipt"))]) if p]
        usages = [_text(_dict(usage.get("discount_code")).get("code")) for usage in _dicts(invoice.get("discount_usages"))]
        adjustment = invoice.get("payment_pricing_adjustment_amount") or 0
        if type(adjustment) is not int or abs(adjustment) > _MOST:
            raise _Unreadable("payment_pricing_adjustment_amount")
        person = address if _text(address.get("first_name")) or _text(address.get("last_name")) else user
        name = " ".join(part for part in (_text(person.get("first_name")), _text(person.get("last_name"))) if part)
        return {
            "sazito_id": _whole(order, "id", 1),
            "order_number": number,
            "status": status,
            "placed_at": _moment(order, "created_at"),
            "sazito_updated_at": _moment(order, "updated_at"),
            "customer_name": name or None,
            "phone": _phone(address.get("mobile_phone")) or _phone(address.get("phone_number")) or _phone(user.get("mobile_phone")),
            "city": _text(_dict(address.get("city")).get("name")),
            "province": _text(_dict(address.get("region")).get("name")),
            "comment": _text(invoice.get("user_comment")),
            "shop_note": _text(order.get("note")),
            "edits": len(_dicts(order.get("editions"))) or int(bool(order.get("has_editions"))),
            "codes": [code for code in usages if code],
            "net": _rial(invoice, "net_total"),
            "discount": _rial(invoice, "discount_total"),
            "credit": _rial(invoice, "credit_total", required=False),
            "coupon": _rial(invoice, "coupon_total", required=False),
            "shipping": _rial(invoice, "shipping_total"),
            "vat": _rial(invoice, "vat", required=False),
            "adjustment": toman_to_rial(adjustment),
            "total": _rial(invoice, "final_total"),
            "paid": sum(p["amount"] for p in payments),
            "is_paid": bool(payments) and all(p["status"] in PAID_PAYMENT_STATUSES for p in payments),
            "is_cancelled": status == CANCELLED,
            "payment_codes": sorted({p["code"] or "" for p in payments}),
            "payments": payments,
            "lines": lines,
        }
    except _Unreadable as unreadable:
        raise ValidationError(f"This Sazito order cannot be read: {unreadable}", field=f"order.{unreadable}") from None


def adds_up(snapshot: dict) -> bool:
    """Whether the lines give the net total and the parts give the final total."""
    lines, discounts = snapshot["lines"], snapshot["discount"] + snapshot["credit"] + snapshot["coupon"]
    return bool(lines) and (
        all(line["price"] * line["quantity"] == line["total"] for line in lines)
        and sum(line["total"] for line in lines) == snapshot["net"]
        and snapshot["net"] - discounts + snapshot["shipping"] + snapshot["vat"] == snapshot["total"]
    )


def _compared_lines(snapshot: dict) -> list:
    return sorted(([line[name] for name in _LINE_COMPARED] for line in snapshot["lines"]), key=str)


def fingerprint(snapshot: dict) -> str:
    compared = {name: snapshot[name] for name in COMPARED} | {"lines": _compared_lines(snapshot)}
    return hashlib.sha256(dump(compared).encode("utf-8")).hexdigest()


def dump(value: dict) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _shown(value):
    """Yes and no are 1 and 0 in what the app answers."""
    return int(value) if isinstance(value, bool) else value


def shown(snapshot: dict) -> dict:
    return {name: _shown(value) for name, value in snapshot.items()}


def changes(before: dict, after: dict) -> list[dict]:
    """What differs between two versions of an order: [{field, before, after}]; `lines` once, with both lists."""
    found = [{"field": name, "before": _shown(before[name]), "after": _shown(after[name])} for name in COMPARED if before[name] != after[name]]
    if _compared_lines(before) != _compared_lines(after):
        found.append({"field": "lines", "before": before["lines"], "after": after["lines"]})
    return found
