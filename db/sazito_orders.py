"""The inbox of the web shop's orders («سفارش‌های سازیتو», docs/accounting-rules.md section 29).
`receive_orders` stores what Sazito's API answered, once per Sazito id however often it comes. Nothing there is a sale: a «مدیر»
confirms a row (`confirm_sazito_order`) and `orders.record_order` writes the order, so stock, orders waiting for materials, fees and
discounts work as for any other sale. A confirmed order is never changed from here.
States: NEW -> CONFIRMED (an order was made, or `link_to_order` named one typed by hand) or IGNORED (with a reason); `put_back` returns an
ignored row, or one whose order was voided, to NEW. A row that changes on Sazito after the decision keeps its state and shows as
`needs_attention` with what changed, until `mark_handled`.
`draft` is the sale as it would be recorded: built only from the stored snapshot and the mappings, never from what a screen sends, with
the `ISSUES` that stop it. A BLOCK is solved elsewhere (map the product, wait for the payment); an ACCEPT is a thing the manager must
say yes to; a CHOOSE is a value the manager must give.
Every action takes the fingerprint the screen showed: when the order changed since, it is SAZITO_ORDER_CHANGED."""

import json
import sqlite3
from datetime import timedelta

from db.audit import audited, current_actor
from db.connection import transaction
from db.currency import currency_label, format_display_number
from db.errors import ConflictError, ErrorCode, NotFoundError, ValidationError
from db.names import name_key, stored_form
from db.order_discount import customer_total_sql
from db.orders import record_order
from db.payment_methods import PAID_STATUSES
from db.products import get_product
from db.sazito_mapping import _products_by_name, get_link, remember, suggest_product
from db.sazito_snapshot import FAILED, STATUSES, adds_up, changes, dump, fingerprint, read_order, shown
from db.timeutil import local_day, local_minute, now_utc

BLOCK, ACCEPT, CHOOSE = "BLOCK", "ACCEPT", "CHOOSE"
ISSUES = {
    "CANCELLED": BLOCK,           # cancelled on Sazito
    "NOT_PAID": BLOCK,            # no approved payment (a card receipt that waits for approval, too)
    "UNKNOWN_STATUS": BLOCK,      # a status the documents do not list
    "TOTALS": BLOCK,              # the lines or the parts do not give the total
    "VAT": BLOCK,                 # the app has no VAT
    "DISCOUNT_TOO_LARGE": BLOCK,  # more than the goods: the app never takes a discount from the shipping charge
    "PRODUCT_UNMAPPED": BLOCK,
    "PRODUCT_INACTIVE": BLOCK,
    "PAID_DIFFERENT": ACCEPT,     # edited after the payment: the customer owes the difference or gets it back
    "ADJUSTMENT": ACCEPT,         # Sazito's payment adjustment is not 0 (never seen)
    "MAYBE_TYPED": ACCEPT,        # an order typed by hand for the same customer within a week
    "PAYMENT_METHOD": CHOOSE,
    "DISCOUNT_REASON": CHOOSE,
    "SALE_REASON": CHOOSE,        # a sale price: Sazito does not say why, so the manager always does; there is no default
}
WEBSITE = "WEBSITE"
CREDIT_LABEL = "اعتبار"
NEAR_DAYS = 7
MAX_NOTE = 500  # the length an order's note can be edited at (order_edits.MAX_TEXT_LENGTH)
MAX_REASON = 500

_ATTENTION = (
    "(state <> 'NEW' AND fingerprint <> decided_fingerprint AND NOT (state = 'IGNORED' AND sazito_status = 'cancelled'))"
)
VIEWS = {
    "new": "state = 'NEW'",
    "attention": _ATTENTION,
    "confirmed": "state = 'CONFIRMED'",
    "ignored": "state = 'IGNORED'",
}


# ----------------------------------------------------------------- receiving


@audited()
def receive_orders(conn: sqlite3.Connection, raw_orders: list, announced: bool = False) -> dict:
    """Store the orders of one answer of Sazito's API. Returns how many were {new, changed, unchanged, skipped} and `unreadable`: the
    ids that could not be read (the others are stored all the same). Skipped: placed before `import_from` (or it is not set), or never
    paid (`failed`). An older version of a stored order (its updated_at) never replaces a newer one. `announced`: the webhook named them."""
    counts = {"new": 0, "changed": 0, "unchanged": 0, "skipped": 0, "unreadable": []}
    now = now_utc()
    with transaction(conn):
        start = get_link(conn)["import_from"]
        for raw in raw_orders:
            try:
                snapshot = read_order(raw)
            except ValidationError:
                sazito_id = raw.get("id") if isinstance(raw, dict) else None
                counts["unreadable"].append(sazito_id if type(sazito_id) is int else None)
                continue
            counts[_store(conn, snapshot, start, now, announced)] += 1
    return counts


def _store(conn: sqlite3.Connection, snapshot: dict, start: str | None, now: str, announced: bool) -> str:
    sazito_id, text = snapshot["sazito_id"], dump(snapshot)
    row = conn.execute("SELECT snapshot, announced_at FROM sazito_orders WHERE sazito_id = ?", (sazito_id,)).fetchone()
    if row is None:
        if start is None or snapshot["placed_at"] < start or snapshot["status"] == FAILED:
            return "skipped"
        conn.execute(
            """
            INSERT INTO sazito_orders (sazito_id, order_number, placed_at, sazito_status, snapshot, fingerprint, announced_at,
                                       received_at, refreshed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (sazito_id, snapshot["order_number"], snapshot["placed_at"], snapshot["status"], text, fingerprint(snapshot),
             now if announced else None, now, now),
        )
        remember(conn, snapshot)
        return "new"
    if announced and row["announced_at"] is None:
        conn.execute("UPDATE sazito_orders SET announced_at = ? WHERE sazito_id = ?", (now, sazito_id))
    if row["snapshot"] == text or snapshot["sazito_updated_at"] < json.loads(row["snapshot"])["sazito_updated_at"]:
        return "unchanged"
    conn.execute(
        "UPDATE sazito_orders SET order_number = ?, placed_at = ?, sazito_status = ?, snapshot = ?, fingerprint = ?, refreshed_at = ? "
        "WHERE sazito_id = ?",
        (snapshot["order_number"], snapshot["placed_at"], snapshot["status"], text, fingerprint(snapshot), now, sazito_id),
    )
    remember(conn, snapshot)
    return "changed"


def count_unheard(conn: sqlite3.Connection, since: str, before: str) -> int:
    """Paid orders placed after `since` and received until `before` (UTC) that the webhook never named: with more than one, it is silent.
    An unpaid order does not count, because Sazito tells of an order when it is paid."""
    rows = conn.execute(
        "SELECT snapshot FROM sazito_orders WHERE announced_at IS NULL AND placed_at > ? AND received_at <= ?", (since, before)
    )
    return sum(1 for row in rows if json.loads(row["snapshot"])["is_paid"])


# ----------------------------------------------------------------- the draft of the sale


def _money(rial: int) -> str:
    """In Toman, whatever the display currency is now: a stored note does not follow a setting."""
    return f"{format_display_number(rial, 'TOMAN')} {currency_label('TOMAN')}"


def _active(conn: sqlite3.Connection, table: str, chosen_id: int | None) -> int | None:
    """What was chosen in the settings, unless it was archived since: a sale cannot be recorded with it, so it counts as not chosen."""
    row = conn.execute(f"SELECT id FROM {table} WHERE id = ? AND is_active = 1", (chosen_id,)).fetchone()
    return row["id"] if row else None


def _discount_parts(conn: sqlite3.Connection, snapshot: dict, link: dict) -> list[dict]:
    """The whole-invoice discounts of the order, each with what it is here: [{label, amount, reason_id}]."""
    parts = []
    if snapshot["discount"]:
        # Sazito gives one amount for all the codes together, so two codes have a reason only when it is the same one.
        reasons = {
            _active(conn, "discount_reasons", row["reason_id"]) if row else None
            for row in (conn.execute("SELECT reason_id FROM sazito_discount_codes WHERE code = ?", (code,)).fetchone()
                        for code in snapshot["codes"])
        }
        parts.append({
            "label": " + ".join(snapshot["codes"]) or "تخفیف", "amount": snapshot["discount"],
            "reason_id": next(iter(reasons)) if len(reasons) == 1 else None,
        })
    if snapshot["credit"]:
        parts.append({"label": CREDIT_LABEL, "amount": snapshot["credit"],
                      "reason_id": _active(conn, "discount_reasons", link["credit_reason_id"])})
    if snapshot["coupon"]:
        parts.append({"label": "کوپن", "amount": snapshot["coupon"], "reason_id": None})
    return parts


def _note(snapshot: dict, parts: list[dict]) -> str | None:
    """The note of the order: what must not be lost once it is an order. The customer's words are cut before the figures are."""
    facts = []
    if len(parts) > 1:
        facts.append("تخفیف‌ها: " + " + ".join(f"{part['label']} {_money(part['amount'])}" for part in parts))
    difference = snapshot["total"] - snapshot["paid"]
    if difference:
        side = "مشتری بدهکار است" if difference > 0 else "باید به مشتری برگردد"
        facts.append(
            f"بعد از پرداخت تغییر کرده: پرداخت‌شده {_money(snapshot['paid'])}، جمع تازه {_money(snapshot['total'])}، "
            f"{_money(abs(difference))} {side}"
        )
    text = "\n".join(facts)
    if snapshot["comment"]:
        comment, room = f"توضیح مشتری: {snapshot['comment']}", MAX_NOTE - (len(text) + 1 if text else 0)
        if len(comment) > room:
            comment = comment[: room - 1] + "…"
        text = f"{comment}\n{text}" if text else comment
    return text or None


def _items(conn: sqlite3.Connection, snapshot: dict) -> tuple[list[dict], set[str], list[dict]]:
    """(the lines of the sale, the codes of what is wrong with them, the lines to show). A sale price is the list price less a line
    discount, whose reason only `confirm_sazito_order` fills in. Lines that are the same product at the same prices become one, as the shop's own orders have it."""
    by_name = _products_by_name(conn)
    items: dict[tuple, dict] = {}
    problems, shown = set(), []
    for line in snapshot["lines"]:
        row = conn.execute("SELECT product_id FROM sazito_variants WHERE variant_id = ?", (line["variant_id"],)).fetchone()
        product = get_product(conn, row["product_id"]) if row and row["product_id"] is not None else None
        suggested = None
        if product is None:
            problems.add("PRODUCT_UNMAPPED")
            suggested = suggest_product(line["title"], by_name) if line["variant_id"] is not None else None
        elif not product["is_active"]:
            problems.add("PRODUCT_INACTIVE")
        shown.append({
            **line, "product_id": product["id"] if product else None, "product_name": product["name"] if product else None,
            "suggested_product_id": suggested,
        })
        if product is None:
            continue
        discount = (line["raw_price"] - line["price"]) * line["quantity"]
        item = items.setdefault((product["id"], line["raw_price"], line["price"]), {
            "product_id": product["id"], "quantity": 0, "unit_price": line["raw_price"], "discount_amount": 0,
            "discount_reason_id": None,
        })
        item["quantity"] += line["quantity"]
        item["discount_amount"] += discount
    return list(items.values()), problems, shown


def _typed_by_hand(conn: sqlite3.Connection, snapshot: dict) -> list[dict]:
    """Website orders of the same customer within a week that carry no Sazito number: this one may be among them."""
    if not snapshot["customer_name"]:
        return []
    placed, wanted = local_day(snapshot["placed_at"], conn), name_key(snapshot["customer_name"])
    rows = conn.execute(
        f"SELECT id, invoice_number, customer_name, COALESCE(ordered_at, order_date) AS moment, {customer_total_sql(conn)} AS total "
        "FROM orders WHERE channel = 'WEBSITE' AND status NOT IN ('VOIDED', 'DRAFT') AND sazito_order_number IS NULL "
        "AND customer_name IS NOT NULL "
        "AND date(COALESCE(ordered_at, order_date)) BETWEEN ? AND ? ORDER BY id",
        ((placed - timedelta(days=NEAR_DAYS + 1)).isoformat(), (placed + timedelta(days=NEAR_DAYS + 1)).isoformat()),
    ).fetchall()
    found = []
    for row in rows:
        day = local_day(row["moment"], conn)
        if name_key(row["customer_name"]) == wanted and abs((day - placed).days) <= NEAR_DAYS:
            found.append({
                "order_id": row["id"], "invoice_number": row["invoice_number"], "order_day": day.isoformat(),
                "customer_total": row["total"], "same_total": int(row["total"] == snapshot["total"]),
            })
    return found


def _paid_day(conn: sqlite3.Connection, snapshot: dict) -> str:
    """The local day of the payment; never before the day of the order."""
    placed = local_day(snapshot["placed_at"], conn)
    return max([placed, *(local_day(payment["at"], conn) for payment in snapshot["payments"])]).isoformat()


def suggest_kit(conn: sqlite3.Connection, units: int) -> int | None:
    """The active kit most paid website orders with this many items were packed in (the latest one when two are level); without such an
    order, that of the nearest number, the larger one first. Only a suggestion: the manager's choice is what is recorded."""
    row = conn.execute(
        f"""
        SELECT kit_id FROM (
            SELECT o.packaging_kit_id AS kit_id, SUM(i.quantity) AS units, o.order_date AS moment
            FROM orders o JOIN order_items i ON i.order_id = o.id JOIN packaging_kits k ON k.id = o.packaging_kit_id
            WHERE o.channel = ? AND o.status IN ({', '.join('?' * len(PAID_STATUSES))}) AND k.is_active = 1
            GROUP BY o.id
        )
        GROUP BY units, kit_id ORDER BY ABS(units - ?), units DESC, COUNT(*) DESC, MAX(moment) DESC, kit_id LIMIT 1
        """,
        (WEBSITE, *PAID_STATUSES, units),
    ).fetchone()
    return row["kit_id"] if row else None


def is_clean(plan: dict) -> bool:
    """Is there nothing about this order that a person must look at? The one test of it (a `draft`), for the screens and for anything
    that would ever confirm by itself. Stock is not part of it: `record_order` decides that at the moment of the sale."""
    return not plan["issues"]


def draft(conn: sqlite3.Connection, snapshot: dict) -> dict:
    """The sale this order would become, and what still stops it: {issues: [{code, kind}], sale, lines, discounts, typed_by_hand, ...}."""
    link = get_link(conn)
    parts = _discount_parts(conn, snapshot, link)
    items, codes, lines = _items(conn, snapshot)
    typed = _typed_by_hand(conn, snapshot)
    methods = {
        _active(conn, "payment_methods", row["payment_method_id"]) if row else None
        for row in (conn.execute("SELECT payment_method_id FROM sazito_payment_types WHERE code = ?", (code,)).fetchone()
                    for code in snapshot["payment_codes"])
    }
    method_id = next(iter(methods)) if len(methods) == 1 else None
    discount = sum(part["amount"] for part in parts)
    # Two discounts on one order: the app keeps one reason, the one of the larger part; the note keeps both.
    reason_id = max(parts, key=lambda part: part["amount"])["reason_id"] if parts and all(p["reason_id"] for p in parts) else None

    codes |= {code for code, found in (
        ("CANCELLED", snapshot["is_cancelled"]),
        ("UNKNOWN_STATUS", snapshot["status"] not in STATUSES),
        ("NOT_PAID", not snapshot["is_paid"] or snapshot["status"] == FAILED),
        ("TOTALS", not adds_up(snapshot)),
        ("VAT", snapshot["vat"] != 0),
        ("DISCOUNT_TOO_LARGE", discount > snapshot["net"]),
        ("PAID_DIFFERENT", snapshot["is_paid"] and snapshot["paid"] != snapshot["total"]),
        ("ADJUSTMENT", snapshot["adjustment"] != 0),
        ("MAYBE_TYPED", bool(typed)),
        ("PAYMENT_METHOD", method_id is None),
        ("DISCOUNT_REASON", discount > 0 and reason_id is None),
        ("SALE_REASON", any(line["raw_price"] != line["price"] for line in snapshot["lines"])),
    ) if found}
    if "CANCELLED" in codes:  # it will not become a sale: ask nothing that only a sale needs
        codes &= {"CANCELLED", "MAYBE_TYPED"}
    return {
        "issues": [{"code": code, "kind": kind} for code, kind in ISSUES.items() if code in codes],
        "sale": {
            "order_date": local_minute(snapshot["placed_at"], conn), "paid_date": _paid_day(conn, snapshot),
            "customer_name": snapshot["customer_name"], "customer_phone": snapshot["phone"], "customer_city": snapshot["city"],
            "customer_province": snapshot["province"], "items": items, "shipping_charge": snapshot["shipping"],
            "payment_method_id": method_id, "notes": _note(snapshot, parts),
            "order_discount": {"amount": discount, "reason_id": reason_id} if discount else None,
        },
        "lines": lines,
        "discounts": parts,
        "suggested_sale_reason_id": _active(conn, "discount_reasons", link["sale_suggestion_id"]),
        "typed_by_hand": typed,
        "customer_owes": snapshot["total"] - snapshot["paid"],  # below 0: goes back to the customer
    }


# ----------------------------------------------------------------- reading the inbox


def _row(conn: sqlite3.Connection, sazito_id: int) -> sqlite3.Row:
    row = conn.execute(f"SELECT *, {_ATTENTION} AS needs_attention FROM sazito_orders WHERE sazito_id = ?", (sazito_id,)).fetchone()
    if row is None:
        raise NotFoundError(f"Sazito order {sazito_id} is not in the list")
    return row


_COLUMNS = (
    "sazito_id", "order_number", "placed_at", "sazito_status", "state", "order_id", "is_linked", "ignore_reason", "decided_by",
    "decided_at", "received_at", "refreshed_at", "needs_attention", "fingerprint",
)


def list_sazito_orders(conn: sqlite3.Connection, view: str = "new") -> list[dict]:
    """The rows of one view (`VIEWS`), newest first; a NEW one with the codes of its issues."""
    if view not in VIEWS:
        raise ValidationError(f"view must be one of: {', '.join(VIEWS)}", field="view")
    rows = conn.execute(
        f"SELECT *, {_ATTENTION} AS needs_attention FROM sazito_orders WHERE {VIEWS[view]} ORDER BY placed_at DESC, sazito_id DESC"
    ).fetchall()
    result = []
    for row in rows:
        snapshot = json.loads(row["snapshot"])
        plan = draft(conn, snapshot) if row["state"] == "NEW" else None
        result.append({
            **{name: row[name] for name in _COLUMNS},
            **{name: snapshot[name] for name in ("customer_name", "city", "province", "total", "paid", "edits")},
            "units": sum(line["quantity"] for line in snapshot["lines"]),
            "issues": plan["issues"] if plan else [],
            "is_clean": int(plan is not None and is_clean(plan)),
        })
    return result


def count_waiting(conn: sqlite3.Connection) -> dict:
    """{new, attention}: what the tab «از سازیتو» and the menu show."""
    return {
        view: conn.execute(f"SELECT COUNT(*) FROM sazito_orders WHERE {VIEWS[view]}").fetchone()[0] for view in ("new", "attention")
    }


def get_sazito_order(conn: sqlite3.Connection, sazito_id: int) -> dict:
    """One order with everything the review needs: the snapshot, the draft while it is NEW, and what changed since the decision."""
    row = _row(conn, sazito_id)
    snapshot = json.loads(row["snapshot"])
    plan = draft(conn, snapshot) if row["state"] == "NEW" else None
    if plan:
        plan["is_clean"] = int(is_clean(plan))
        plan["suggested_packaging_kit_id"] = suggest_kit(conn, sum(line["quantity"] for line in snapshot["lines"]))
    return {
        **{name: row[name] for name in _COLUMNS},
        "snapshot": shown(snapshot),
        "draft": plan,
        "changes": changes(json.loads(row["decided_snapshot"]), snapshot) if row["state"] != "NEW" else [],
    }


# ----------------------------------------------------------------- deciding


def _wrong_state(row: sqlite3.Row) -> ConflictError:
    return ConflictError(
        f"Sazito order {row['order_number']} is {row['state']}; this is not possible now.",
        code=ErrorCode.SAZITO_ORDER_WRONG_STATE,
        details={"sazito_id": row["sazito_id"], "state": row["state"], "order_id": row["order_id"]},
    )


def _current(conn: sqlite3.Connection, sazito_id: int, seen_fingerprint: str, *states: str) -> sqlite3.Row:
    """The row, in one of `states` and as the screen showed it."""
    row = _row(conn, sazito_id)
    if row["state"] not in states:
        raise _wrong_state(row)
    if row["fingerprint"] != seen_fingerprint:
        raise ConflictError(
            f"Sazito order {row['order_number']} changed since it was shown.",
            code=ErrorCode.SAZITO_ORDER_CHANGED,
            details={"sazito_id": sazito_id},
        )
    return row


def _decide(conn: sqlite3.Connection, row: sqlite3.Row, state: str, order_id=None, is_linked: int = 0, ignore_reason=None) -> None:
    conn.execute(
        "UPDATE sazito_orders SET state = ?, order_id = ?, is_linked = ?, ignore_reason = ?, decided_snapshot = snapshot, "
        "decided_fingerprint = fingerprint, decided_by = ?, decided_at = ? WHERE sazito_id = ?",
        (state, order_id, is_linked, ignore_reason, current_actor.get(), now_utc(), row["sazito_id"]),
    )


@audited()
def confirm_sazito_order(
    conn: sqlite3.Connection,
    sazito_id: int,
    seen_fingerprint: str,
    packaging_kit_id: int | None,
    payment_method_id: int | None = None,
    order_discount_reason_id: int | None = None,
    sale_reason_id: int | None = None,
    accept: tuple | list = (),
    awaiting_materials: bool = False,
) -> int:
    """Record the order as a PAID website sale of its own day and return its id. packaging_kit_id has no default on purpose (None = sent
    without packaging). payment_method_id and order_discount_reason_id: the manager's choice, in place of the mapping. sale_reason_id: the
    reason of every sale price of the order; an order with one is refused without it. accept: the codes of the ACCEPT issues the manager said yes to. What still stops it is SAZITO_ORDER_BLOCKED; the refusals of `record_order` (stock,
    a settled month, an inactive method) come through as they are, and nothing is written."""
    with transaction(conn):
        row = _current(conn, sazito_id, seen_fingerprint, "NEW")
        snapshot = json.loads(row["snapshot"])
        plan = draft(conn, snapshot)
        solved = set(accept) & {code for code, kind in ISSUES.items() if kind == ACCEPT}
        if payment_method_id is not None:
            solved.add("PAYMENT_METHOD")
        if order_discount_reason_id is not None:
            solved.add("DISCOUNT_REASON")
        if sale_reason_id is not None:
            solved.add("SALE_REASON")
        left = [issue["code"] for issue in plan["issues"] if issue["code"] not in solved]
        if left:
            raise _blocked(row, left)
        sale = dict(plan["sale"])
        if payment_method_id is not None:
            sale["payment_method_id"] = payment_method_id
        if sale["order_discount"] and order_discount_reason_id is not None:
            sale["order_discount"] = {**sale["order_discount"], "reason_id": order_discount_reason_id}
        sale["items"] = [{**item, "discount_reason_id": sale_reason_id if item["discount_amount"] else None} for item in sale["items"]]
        order_id = record_order(
            conn, WEBSITE, sale.pop("items"), status="PAID", packaging_kit_id=packaging_kit_id,
            awaiting_materials=awaiting_materials, sazito_order_number=row["order_number"], **sale,
        )
        recorded = conn.execute(f"SELECT {customer_total_sql(conn)} FROM orders WHERE id = ?", (order_id,)).fetchone()[0]
        if recorded != snapshot["total"]:  # never seen: the draft adds up, so the order does; nothing is kept if it ever does not
            raise _blocked(row, ["TOTALS"])
        _decide(conn, row, "CONFIRMED", order_id=order_id)
    return order_id


def _blocked(row: sqlite3.Row, codes: list[str]) -> ConflictError:
    return ConflictError(
        f"Sazito order {row['order_number']} cannot be confirmed yet: {', '.join(codes)}",
        code=ErrorCode.SAZITO_ORDER_BLOCKED,
        details={"sazito_id": row["sazito_id"], "issues": codes},
    )


@audited()
def link_to_order(conn: sqlite3.Connection, sazito_id: int, seen_fingerprint: str, order_id: int) -> None:
    """This order was already typed by hand as `order_id`: no second sale. That order gets the Sazito number, and the phone, city and
    province where it has none; no amount, date or name of it changes."""
    with transaction(conn):
        row = _current(conn, sazito_id, seen_fingerprint, "NEW")
        order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        if order is None:
            raise NotFoundError(f"Order with id {order_id} does not exist")
        for reason, refused in (
            ("channel", order["channel"] != WEBSITE), ("status", order["status"] in ("VOIDED", "DRAFT")),
            ("has_number", order["sazito_order_number"] is not None),
        ):
            if refused:
                raise ConflictError(
                    f"Order #{order_id} cannot be linked to a Sazito order ({reason}).",
                    code=ErrorCode.SAZITO_LINK_REFUSED,
                    details={"order_id": order_id, "reason": reason},
                )
        snapshot = json.loads(row["snapshot"])
        conn.execute(
            "UPDATE orders SET sazito_order_number = ?, customer_phone = COALESCE(customer_phone, ?), "
            "customer_city = COALESCE(customer_city, ?), customer_province = COALESCE(customer_province, ?) WHERE id = ?",
            (row["order_number"], snapshot["phone"], snapshot["city"], snapshot["province"], order_id),
        )
        _decide(conn, row, "CONFIRMED", order_id=order_id, is_linked=1)


@audited()
def ignore_sazito_order(conn: sqlite3.Connection, sazito_id: int, seen_fingerprint: str, reason: str) -> None:
    """Take it out of the queue without a sale; the reason is required."""
    text = stored_form(reason) if isinstance(reason, str) else ""
    if not text or len(text) > MAX_REASON:
        raise ValidationError(f"A reason of 1 to {MAX_REASON} characters is required", field="reason")
    with transaction(conn):
        _decide(conn, _current(conn, sazito_id, seen_fingerprint, "NEW"), "IGNORED", ignore_reason=text)


@audited()
def put_back(conn: sqlite3.Connection, sazito_id: int, seen_fingerprint: str) -> None:
    """An ignored order, or one whose order in the app was voided, waits for a decision again."""
    with transaction(conn):
        row = _current(conn, sazito_id, seen_fingerprint, "IGNORED", "CONFIRMED")
        if row["state"] == "CONFIRMED":
            status = conn.execute("SELECT status FROM orders WHERE id = ?", (row["order_id"],)).fetchone()["status"]
            if status != "VOIDED":
                raise _wrong_state(row)
        conn.execute(
            "UPDATE sazito_orders SET state = 'NEW', order_id = NULL, is_linked = 0, ignore_reason = NULL, decided_snapshot = NULL, "
            "decided_fingerprint = NULL, decided_by = NULL, decided_at = NULL WHERE sazito_id = ?",
            (sazito_id,),
        )


@audited()
def mark_handled(conn: sqlite3.Connection, sazito_id: int, seen_fingerprint: str) -> None:
    """The manager did by hand what the change on Sazito asked for: this version is the known one now. The order is not touched."""
    with transaction(conn):
        row = _current(conn, sazito_id, seen_fingerprint, "CONFIRMED", "IGNORED")
        if not row["needs_attention"]:
            raise _wrong_state(row)
        _decide(conn, row, row["state"], row["order_id"], row["is_linked"], row["ignore_reason"])
