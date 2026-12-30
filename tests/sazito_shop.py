"""A fictional order in the shape Sazito's API answers (whole Toman, db/sazito_snapshot.py), and a shop to confirm it in."""

from db.discount_reasons import list_discount_reasons
from db.payment_methods import add_payment_method
from db.sazito_mapping import set_discount_code, set_link_settings, set_payment_type, set_variant_products
from db.sazito_orders import get_sazito_order, receive_orders
from tests.helpers import stocked_product

NUMBER = "OR0000000501"
PRIVATE = ["1 Example Street", "1234567890", "nobody@example.com", "35.123456", "51.654321", "abcdefabcdefabcdefabcdefabcdefab",
           "6037000000000000"]


def line(variant_id=901, price=300_000, quantity=1, raw=0, title="Sample Tape", product_id=91, sku="S-901"):
    return {
        "id": variant_id * 10, "name": title, "no_of_items": quantity, "single_item_price": price, "total_items_price": price * quantity,
        "single_item_raw_price": raw, "has_raw_price": False,
        "product_variant": {"id": variant_id, "title": title, "sku": sku, "price": price, "product": {"id": product_id, "name": title}},
    }


def raw_order(number=501, lines=None, code=None, discount=0, credit=0, shipping=180_000, vat=0, paid=None, adjustment=0, status="started",
              gateway="zarinpalpayment", payment_status="paid", comment=None, created="2026-12-20T09:15:20.5Z", paid_at=None,
              updated="2026-12-20T09:20:00Z", **invoice) -> dict:
    """Totals follow from the lines; `paid` defaults to the total. codes: `code` is one code or a list."""
    lines = lines or [line()]
    net = sum(item["total_items_price"] for item in lines)
    total = net - discount - credit + shipping + vat
    codes = [code] if isinstance(code, str) else code or []
    user = {"id": 28, "first_name": "Nobody", "last_name": "Fictional", "mobile_phone": "+989120000000", "email": PRIVATE[2]}
    return {
        "id": number, "order_number": f"OR{number:010}", "order_identifier": PRIVATE[5], "status": status, "created_at": created,
        "updated_at": updated, "has_editions": False, "editions": [], "note": None, "user": user,
        "invoice": {
            "net_total": net, "discount_total": discount, "credit_total": credit, "coupon_total": 0, "shipping_total": shipping, "vat": vat,
            "final_total": total, "payment_pricing_adjustment_amount": adjustment, "user_comment": comment,
            "discount_usages": [{"discount_code": {"code": c}} for c in codes],
            "receipts": [{"receipt_amount": total, "created_at": paid_at or created, "payment": {
                "payment_status": payment_status, "payment_amount": total if paid is None else paid, "payment_identifier": PRIVATE[5],
                "card_number": PRIVATE[6], "payment_type": {"reference_code": gateway, "title_fa": "درگاه نمونه"}, "payment_sub_type": ""}}],
            "invoice_items": lines,
            "shipping_address": {"first_name": "Nobody", "last_name": "Fictional", "mobile_phone": "+989120000000", "address": PRIVATE[0],
                                 "postal_code": PRIVATE[1], "email": PRIVATE[2], "latitude": 35.123456, "longitude": 51.654321,
                                 "city": {"id": 3, "name": "تبریز"}, "region": {"id": 1, "name": "آذربایجان شرقی"}},
            **invoice,
        },
    }


def reason(conn, name: str) -> int:
    return next(r["id"] for r in list_discount_reasons(conn) if r["name"] == name)


def sazito_shop(conn) -> dict:
    """Two products with stock, the gateways and reasons mapped, the import open from 1 December 2026."""
    ids = {
        "tape": stocked_product(conn, "Sample Tape", stock=20), "shirt": stocked_product(conn, "Sample Shirt", stock=20),
        "zarinpal": add_payment_method(conn, "Test Zarinpal", "DAYS_AFTER", 1, fee_bps=50, fee_fixed=5000),
        "digipay": add_payment_method(conn, "Test Digipay", "DAY_OF_NEXT_MONTH", 7, fee_bps=1320),
    }
    set_link_settings(conn, import_from="2026-12-01", credit_reason_id=reason(conn, "اعتبار"), sale_suggestion_id=reason(conn, "بلک فرایدی"))
    set_payment_type(conn, "zarinpalpayment", ids["zarinpal"])
    set_payment_type(conn, "digipaypayment", ids["digipay"])
    set_discount_code(conn, "First", reason(conn, "خرید اول"))
    return ids


def receive(conn, raw: dict, products: dict | None = None) -> dict:
    """Receive one order, map its variants {variant_id: product_id}, and read it back."""
    receive_orders(conn, [raw])
    if products:
        set_variant_products(conn, [{"variant_id": v, "product_id": p} for v, p in products.items()])
    return get_sazito_order(conn, raw["id"])
