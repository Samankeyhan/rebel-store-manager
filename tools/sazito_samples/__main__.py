"""python -m tools.sazito_samples [--out FOLDER] [--pages 6]

Reads real orders from the shop's Sazito API, so the import is built on what Sazito really answers. It only reads (GET), it never opens
the shop's database, and it runs on the owner's PC.
- The API key is asked at a hidden prompt and nowhere else: no option, no environment variable, no file. It stays in memory for this
  run. It goes only to the domain typed here, over https, and redirects are not followed. Errors are told by their kind, never by text
  that could hold it, and nothing is written if the key is found in what would be written.
- Personal data is taken out BEFORE anything is written: a text is kept only under a name listed here; every other one becomes
  "<text, 12 characters>". Names, phones, emails, addresses, places on the map, notes and order identifiers never reach the disk.
- It writes one order of each kind (`KINDS`), every order whose money changed after it was placed (`changed-<order number>.json`:
  edited, paid another amount than its total, or with a payment adjustment), and `summary.json`, which counts what all the orders it
  read look like and compares the figures of the changed ones. The folder must be outside the repo (which is public).
Exit codes: 0 done; 1 refused, or Sazito did not answer as expected; 2 could not run."""

import argparse
import getpass
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DEFAULT_OUT = Path.home() / "sazito-samples"
PAGE_SIZE = 50
PAUSE_SECONDS = 1.0
TIMEOUT_SECONDS = 60

# Texts that say how Sazito works, not who the customer is.
KEEP_TEXT = {
    "status", "status_title", "payment_status", "payment_status_fa", "reference_code", "payment_sub_type", "title", "title_fa",
    "code", "sku", "third_party_name", "order_number", "shipping_method", "created_at", "updated_at",
}
KEEP_NAME_UNDER = {"invoice_items", "product_variant", "rate", "variant_attributes", "city", "region", "province"}
# Everything below these is about the person, except the city and the region.
PRIVATE = {"user", "shipping_address", "shipping_details_customer", "order_comments", "form_attributes", "tracking_data"}
PRIVATE_NUMBER = re.compile(r"phone|mobile|lat|lng|longitude|postal|card|iban|sheba|national|ref$|token", re.I)
MONEY = re.compile(r"total|price|amount|balance|profit|discount|vat|credit|rate", re.I)
SECRET_NAME = re.compile(r"identifier|token|_ref$|card|image|url", re.I)
SHORT_CODE = re.compile(r"[A-Za-z][A-Za-z_]*(?:\d{1,2}[A-Za-z_]*)?")
DIGIPAY_TYPE = re.compile(r"WALLET|BNPL|CREDIT|INSTALL?MENT|1PAY|XPAY|قسط|اقساط|اعتبار|کیف", re.I)


class Refused(Exception):
    """A message that is safe to print."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def clean_domain(text: str) -> str:
    domain = re.sub(r"^https://", "", text.strip().lower()).split("/")[0].removeprefix("www.")
    if not re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z]{2,}", domain):
        raise Refused("That is not a shop domain. Type it like example.com")
    return domain


def clean_key(text: str) -> str:
    key = text.strip()
    if not re.fullmatch(r"[\x21-\x7e]{8,}", key):
        raise Refused("The key did not arrive whole (empty, too short, or with odd characters). Paste it with a right click and try again.")
    return key


def https_get(domain: str, key: str):
    opener = urllib.request.build_opener(_NoRedirect)

    def get(path: str, params: dict) -> dict:
        url = f"https://{domain}{path}?{urllib.parse.urlencode(params)}"
        request = urllib.request.Request(url, headers={"X-API-Key": key, "Accept": "application/json", "User-Agent": "order-samples/1"}, method="GET")
        for attempt in (1, 2):
            try:
                with opener.open(request, timeout=TIMEOUT_SECONDS) as answer:
                    body = answer.read()
                break
            except urllib.error.HTTPError as error:
                if error.code == 429 and attempt == 1:
                    wait = error.headers.get("Retry-After", "")
                    time.sleep(min(int(wait), 120) if wait.isdigit() else 60)
                    continue
                if error.code in (401, 403):
                    raise Refused(f"Sazito refused the key (HTTP {error.code}).") from None
                raise Refused(f"Sazito answered HTTP {error.code} to {path}.") from None
            except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
                raise Refused(f"No connection to {domain} ({type(getattr(error, 'reason', error)).__name__}).") from None
        try:
            return json.loads(body)
        except ValueError:
            raise Refused(f"{path} did not answer with JSON (a block page, perhaps).") from None

    return get


def scrub(value, path: tuple = ()):
    """The same shape, without the person. Unknown texts are replaced: a new field of Sazito's is hidden until it is listed above."""
    if isinstance(value, dict):
        return {key: scrub(inner, path + (key,)) for key, inner in value.items()}
    if isinstance(value, list):
        return [scrub(inner, path) for inner in value]
    if value is None or isinstance(value, bool) or value == "":
        return value
    name = path[-1] if path else ""
    place = [part for part in path if part in ("city", "region", "province")]
    private = not place and any(part in PRIVATE for part in path)
    if isinstance(value, (int, float)):
        hide = private or PRIVATE_NUMBER.search(name) or (abs(value) >= 10**9 and not MONEY.search(name))
        return "<number>" if hide else value
    if not private:
        if name in KEEP_TEXT or (name in {"name", "value"} and any(part in KEEP_NAME_UNDER for part in path)):
            return value
        if place and path[-1] == place[-1]:
            return value
        if "payment" in path and not SECRET_NAME.search(name) and len(value) <= 24 and SHORT_CODE.fullmatch(value):
            return value
    return f"<text, {len(value)} characters>"


def _dicts(value) -> list[dict]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def payments_of(order: dict) -> list[dict]:
    receipts = _dicts(_dict(order.get("invoice")).get("receipts")) or [_dict(order.get("receipt"))]
    return [_dict(receipt.get("payment")) for receipt in receipts if receipt.get("payment")]


def _payment_words(order: dict) -> str:
    words = []
    for payment in payments_of(order):
        kind = _dict(payment.get("payment_type"))
        words += [payment.get("payment_sub_type"), kind.get("reference_code"), kind.get("title"), kind.get("title_fa")]
    return " ".join(str(word) for word in words if word).lower()


def codes_of(order: dict) -> list[str]:
    usages = _dicts(_dict(order.get("invoice")).get("discount_usages"))
    return [str(code) for code in (_dict(usage.get("discount_code")).get("code") for usage in usages) if code]


def has_sale_price(order: dict) -> bool:
    items = _dicts(_dict(order.get("invoice")).get("invoice_items"))
    return any((item.get("single_item_raw_price") or 0) > (item.get("single_item_price") or 0) for item in items)


def paid_amount(order: dict) -> int:
    return sum(payment.get("payment_amount") or 0 for payment in payments_of(order))


def final_total(order: dict) -> int:
    return _dict(order.get("invoice")).get("final_total") or 0


def adjustment(order: dict) -> int:
    return _dict(order.get("invoice")).get("payment_pricing_adjustment_amount") or 0


def money_changed(order: dict) -> bool:
    return bool(order.get("has_editions") or order.get("editions") or adjustment(order) or paid_amount(order) != final_total(order))


def compare(order: dict) -> dict:
    """The figures of one changed order side by side, and which reading of the adjustment fits them."""
    invoice, paid, final, adjusted = _dict(order.get("invoice")), paid_amount(order), final_total(order), adjustment(order)
    lines = [(i.get("no_of_items") or 0) * (i.get("single_item_price") or 0) for i in _dicts(invoice.get("invoice_items"))]
    from_parts = sum(sign * (invoice.get(name) or 0) for name, sign in (
        ("net_total", 1), ("discount_total", -1), ("credit_total", -1), ("shipping_total", 1), ("vat", 1)))
    return {
        "order_number": order.get("order_number"), "status": order.get("status"), "has_editions": order.get("has_editions"),
        "editions": len(_dicts(order.get("editions"))), "payment_statuses": [p.get("payment_status") for p in payments_of(order)],
        "sum_of_lines": sum(lines), "net_total": invoice.get("net_total"), "total_from_parts": from_parts, "final_total": final,
        "paid": paid, "adjustment": adjusted,
        "adjustment = final - paid": adjusted == final - paid, "adjustment = paid - final": adjusted == paid - final,
        "adjustment = final - parts": adjusted == final - from_parts,
    }


KINDS = {
    "digipay": lambda order: re.search(r"digi|دیجی", _payment_words(order)),
    "zarinpal": lambda order: re.search(r"zarin|زرین", _payment_words(order)),
    "card-to-card": lambda order: re.search(r"card.?to.?card|کارت به کارت", _payment_words(order)),
    "discount-code": lambda order: bool(codes_of(order)),
    "sale-price": has_sale_price,
    "credit": lambda order: (_dict(order.get("invoice")).get("credit_total") or 0) > 0,
    "edited": lambda order: bool(order.get("has_editions")),
    "paid-differently": lambda order: paid_amount(order) != final_total(order),
    "cancelled": lambda order: order.get("status") == "cancelled",
}


def choose(orders: list[dict]) -> dict[str, dict]:
    """The newest order of each kind; a different order for each kind where there is one."""
    chosen: dict[str, dict] = {}
    for kind, matches in KINDS.items():
        found = [order for order in orders if matches(order)]
        taken = [order["id"] for order in chosen.values()]
        if found:
            chosen[kind] = next((order for order in found if order["id"] not in taken), found[0])
    return chosen


def _shape(value) -> str:
    if isinstance(value, dict):
        return "{" + ", ".join(sorted(value)) + "}" if value else "{} (empty)"
    return "null" if value is None else type(value).__name__ + (" (empty)" if value == "" else "")


def _place_name(value):
    return value.get("name") or value.get("title") if isinstance(value, dict) else value


def _walk(value, path=()):
    if isinstance(value, dict):
        for key, inner in value.items():
            yield from _walk(inner, path + (key,))
    elif isinstance(value, list):
        for inner in value:
            yield from _walk(inner, path + ("[]",))
    else:
        yield path, value


TOTALS = ("items_total_raw_price", "items_discount", "net_total", "discount_total", "coupon_total", "credit_total", "shipping_total", "vat", "final_total")


def summarize(orders: list[dict]) -> dict:
    count = {name: Counter() for name in (
        "status", "payment", "receipts_per_order", "payment_status", "shipping_price", "shipping_total", "discount_codes", "codes_per_order",
        "city_shape", "region_shape", "cities", "regions", "variant_shape", "has_raw_price", "digipay_payment_fields", "digipay_type_words",
        "third_party_name", "cancelled_payment_status", "credit_usage", "adjustment")}
    money: dict[str, dict] = {}
    others: Counter = Counter()
    for order in orders:
        invoice = _dict(order.get("invoice"))
        address = _dict(invoice.get("shipping_address"))
        payments = payments_of(order)
        count["status"][str(order.get("status"))] += 1
        count["third_party_name"][str(order.get("third_party_name"))] += 1
        count["receipts_per_order"][str(len(payments))] += 1
        count["codes_per_order"][str(len(codes_of(order)))] += 1
        count["shipping_total"][str(invoice.get("shipping_total"))] += 1
        count["discount_codes"].update(codes_of(order))
        count["adjustment"]["zero" if not adjustment(order) else "not zero"] += 1
        if (invoice.get("credit_total") or 0) > 0:
            usage = _dict(invoice.get("credit_usage"))
            same = "same as" if usage.get("amount") == invoice.get("credit_total") else "not"
            count["credit_usage"][f"type={usage.get('type')}, status={usage.get('status')}, amount {same} credit_total"] += 1
        if order.get("status") == "cancelled":
            count["cancelled_payment_status"][" + ".join(str(p.get("payment_status")) for p in payments) or "no payment"] += 1
        for payment in payments:
            kind = _dict(payment.get("payment_type"))
            count["payment"][" | ".join(str(kind.get(k)) for k in ("reference_code", "title_fa")) + f" | sub_type={payment.get('payment_sub_type')}"] += 1
            count["payment_status"][str(payment.get("payment_status"))] += 1
        for item in _dicts(invoice.get("shipping_items")):
            rate = _dict(item.get("rate"))
            count["shipping_price"][f"{rate.get('name')} = {rate.get('price')}"] += 1
        for place, shapes, names in (("city", "city_shape", "cities"), ("region", "region_shape", "regions")):
            count[shapes][_shape(address.get(place))] += 1
            if isinstance(_place_name(address.get(place)), str):
                count[names][_place_name(address.get(place))] += 1
        for item in _dicts(invoice.get("invoice_items")):
            variant = _dict(item.get("product_variant"))
            count["variant_shape"][f"id={'yes' if variant.get('id') else 'no'}, sku={'yes' if variant.get('sku') else 'no'}"] += 1
            dearer = (item.get("single_item_raw_price") or 0) > (item.get("single_item_price") or 0)
            count["has_raw_price"][f"has_raw_price={item.get('has_raw_price')}, raw above price={dearer}"] += 1
        if KINDS["digipay"](order):
            for payment in payments:
                count["digipay_payment_fields"].update({".".join(p) for p, _ in _walk(payment)})
            for path, value in _walk({k: v for k, v in order.items() if k != "metadata"}):
                if isinstance(value, str) and not set(path) & PRIVATE and "invoice_items" not in path:
                    for word in set(DIGIPAY_TYPE.findall(value)):
                        count["digipay_type_words"][f"{'.'.join(path)}: {word}"] += 1
        # Which totals are not zero: one example of the figures for each combination shows how they add up.
        figures = {name: invoice.get(name) for name in TOTALS}
        combination = " + ".join(name for name in TOTALS if figures[name]) or "all zero"
        paid = [payment.get("payment_amount") for payment in payments]
        entry = money.setdefault(combination, {"orders": 0, "example": {**figures, "payment_amounts": paid}})
        entry["orders"] += 1
        others["edited (has_editions)"] += bool(order.get("has_editions"))
        others["paid amount = final_total"] += sum(p or 0 for p in paid) == (invoice.get("final_total") or 0)
        others["final = net - discount - credit + shipping + vat"] += compare(order)["total_from_parts"] == final_total(order)
    dates = sorted(str(order.get("created_at")) for order in orders)
    return {
        "orders_read": len(orders), "oldest": dates[0] if dates else None, "newest": dates[-1] if dates else None,
        "counts": {name: dict(counter.most_common(40)) for name, counter in count.items()}, "other": dict(others), "money": money,
        "changed_orders": [compare(order) for order in orders if money_changed(order)],
    }


def collect(get, pages: int, pause=time.sleep) -> tuple[list[dict], dict]:
    """The orders, newest first. The key is proved on /orders/list, because /orders answers a wrong key with an empty list."""
    counters = lambda answer: {k: _dict(answer.get("result")).get(k) for k in ("total_count", "seen_count", "not_seen_count")}  # noqa: E731
    before = counters(get("/api/v1/orders/list", {"page_number": 1, "page_size": 1}))
    orders: dict[int, dict] = {}
    for page in range(1, pages + 1):
        pause(PAUSE_SECONDS)
        found = _dicts(_dict(get("/api/v1/orders", {"page_number": page, "page_size": PAGE_SIZE}).get("result")).get("orders"))
        orders.update({order["id"]: order for order in found if "id" in order})
        print(f"  page {page}: {len(found)} orders")
        if not found or len(orders) >= (before["total_count"] or 10**9):
            break
    pause(PAUSE_SECONDS)
    after = counters(get("/api/v1/orders/list", {"page_number": 1, "page_size": 1}))
    return list(orders.values()), {"before": before, "after": after}


def output_folder(text) -> Path:
    folder = Path(text).expanduser().resolve()
    if folder == REPO or REPO in folder.parents:
        raise Refused("The folder is inside the repo, and the repo is public. Choose one outside it.")
    return folder


def write(folder: Path, orders: list[dict], seen: dict, key: str) -> dict[str, str]:
    chosen = choose(orders)
    files = {f"{kind}.json": json.dumps(scrub(order), ensure_ascii=False, indent=2) for kind, order in chosen.items()}
    for order in orders:
        if money_changed(order):
            files[f"changed-{int(order['id'])}.json"] = json.dumps(scrub(order), ensure_ascii=False, indent=2)
    files["summary.json"] = json.dumps({**summarize(orders), "seen_counters": seen}, ensure_ascii=False, indent=2)
    if any(key in text for text in files.values()):
        raise Refused("The key appeared in Sazito's answer. Nothing was written.")
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (folder / name).write_text(text, encoding="utf-8")
    return {kind: "saved" if kind in chosen else "none found" for kind in KINDS}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tools.sazito_samples", description="Read a few real Sazito orders, without personal data.")
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--pages", type=int, default=6, choices=range(1, 21), metavar="1-20", help=f"pages of {PAGE_SIZE} orders to read")
    args = parser.parse_args(argv)
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("Run this in a terminal window: the key is typed at a hidden prompt.")
        return 2
    try:
        folder = output_folder(args.out)
        domain = clean_domain(input("Shop domain (like example.com): "))
        key = clean_key(getpass.getpass("Sazito API key (nothing shows while you paste): "))
        print("Reading, this takes about a minute...")
        orders, seen = collect(https_get(domain, key), args.pages)
        if not orders:
            raise Refused("Sazito accepted the key but gave no orders.")
        result = write(folder, orders, seen, key)
    except Refused as refusal:
        print(f"STOPPED: {refusal}")
        return 1
    except (KeyboardInterrupt, EOFError):
        print("Stopped. Nothing was written.")
        return 1
    except Exception as error:  # a traceback could show a value
        print(f"STOPPED: unexpected {type(error).__name__}.")
        return 1
    for kind, state in result.items():
        print(f"  {kind}: {state}")
    print(f"  orders whose money changed after they were placed: {sum(map(money_changed, orders))}")
    print(f"DONE. {len(orders)} orders read; the samples, without personal data, are in {folder}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
