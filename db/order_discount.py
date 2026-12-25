"""The order discount («تخفیف کل فاکتور», docs/accounting-rules.md section 7): one discount on the whole sale, taken after the
line discounts and never from the shipping charge. This module holds its arithmetic and the one definition of a line's
revenue (`line_revenue` / `line_revenue_sql`: list_price − discount_amount − order_discount_share); it writes nothing.
- `amount_of`: a typed amount as it is, or a percent (basis points) of the base, half-even; above the base is
  ORDER_DISCOUNT_TOO_LARGE; 0 is no discount.
- `allocate`: the lines' shares by cumulative half-even rounding, so they add up exactly and none exceeds its line.
- `clean_order_discount`: the shape of a request ({amount} or {percent_bps}, with {reason_id} or {reason}).
- `plan_order_discount`: the columns of `orders` and the shares for a set of lines, for `record_order` and `edit_order`.
A database before migration 021 has no such columns (the updater and the integrity check read those too): its shares are 0."""

import sqlite3
from fractions import Fraction

from db.costing import check_money, round_half_even
from db.discount_reasons import resolve_reason
from db.errors import ErrorCode, ValidationError

MAX_BPS = 10000
FIELD = "order_discount"
# The columns of `orders` that hold it.
COLUMNS = ("order_discount_amount", "order_discount_bps", "order_discount_reason_id", "order_discount_reason")
NONE = dict(zip(COLUMNS, (0, None, None, None)))


def stored_discount(order) -> dict:
    """The discount columns of an order row (no discount on a database before migration 021)."""
    keys = order.keys()
    return {column: order[column] if column in keys else NONE[column] for column in COLUMNS}


def line_net(item) -> int:
    """What is left of a line after its own discount: the base the order discount is taken from."""
    return item["list_price"] - item["discount_amount"]


def line_revenue(item) -> int:
    """A line's revenue (items_net): after its own discount and its share of the order discount."""
    share = item["order_discount_share"] if "order_discount_share" in item.keys() else 0
    return line_net(item) - share


def has_order_discounts(conn: sqlite3.Connection) -> bool:
    """False on a database before migration 021."""
    return any(row["name"] == "order_discount_share" for row in conn.execute("PRAGMA table_info(order_items)"))


def line_revenue_sql(conn: sqlite3.Connection, alias: str = "order_items") -> str:
    """`line_revenue` as SQL over the table (or alias) of order_items."""
    share = f" - {alias}.order_discount_share" if has_order_discounts(conn) else ""
    return f"({alias}.list_price - {alias}.discount_amount{share})"


def customer_total_sql(conn: sqlite3.Connection) -> str:
    """What the customer pays for a row of `orders`, as SQL (the same formula as `orders.compute_order_revenue`)."""
    return f"""
    (SELECT COALESCE(SUM({line_revenue_sql(conn)}), 0)
     FROM order_items WHERE order_items.order_id = orders.id)
    + orders.shipping_charge
"""


def allocate(amount: int, line_nets: list[int]) -> list[int]:
    """Each line's share of `amount`, in the order given: half_even(amount × running / base) minus the same for the lines
    before it. The shares add up to `amount`; each is between 0 and its own line_net."""
    base = sum(line_nets)
    shares, running, given = [], 0, 0
    for net in line_nets:
        running += net
        upto = round_half_even(Fraction(amount * running, base)) if base else 0
        shares.append(upto - given)
        given = upto
    return shares


def amount_of(base: int, amount: int | None, percent_bps: int | None) -> int:
    if percent_bps is not None:
        return round_half_even(Fraction(base * percent_bps, MAX_BPS))
    if amount > base:
        raise ValidationError(
            f"The order discount ({amount}) cannot exceed the items after their own discounts ({base})",
            field=f"{FIELD}.amount",
            code=ErrorCode.ORDER_DISCOUNT_TOO_LARGE,
            details={"amount": amount, "items_total": base},
        )
    return amount


def _whole(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(f"{field} must be an integer", field=field)
    return value


def clean_order_discount(value) -> dict | None:
    """The request checked for its shape: None = no discount, else {amount, percent_bps, reason_id, reason} with exactly one
    of amount and percent_bps set. The reason is resolved later (`plan_order_discount`)."""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValidationError(f"{FIELD} must be an object", field=FIELD)
    unknown = [key for key in value if key not in ("amount", "percent_bps", "reason_id", "reason")]
    if unknown:
        raise ValidationError(f"Unknown field '{unknown[0]}'", field=f"{FIELD}.{unknown[0]}")
    amount, bps = value.get("amount"), value.get("percent_bps")
    if (amount is None) == (bps is None):
        raise ValidationError("Give the order discount as an amount or as a percent", field=FIELD)
    if amount is not None:
        check_money(_whole(amount, f"{FIELD}.amount"), f"{FIELD}.amount")
        if amount < 0:
            raise ValidationError(f"The order discount must be >= 0, got {amount}", field=f"{FIELD}.amount")
        if amount == 0:
            return None
    elif not 1 <= _whole(bps, f"{FIELD}.percent_bps") <= MAX_BPS:
        raise ValidationError(f"percent_bps must be from 1 to {MAX_BPS}", field=f"{FIELD}.percent_bps")
    return {"amount": amount, "percent_bps": bps, "reason_id": value.get("reason_id"), "reason": value.get("reason")}


def plan_order_discount(conn: sqlite3.Connection, lines, requested: dict | None, stored: dict | None = None) -> tuple[dict, list[int]]:
    """(the discount columns of the order, each line's share) for `lines` in line order and a request already cleaned by
    `clean_order_discount`. `stored` is the discount the order has now: its reason may be kept even when it is inactive."""
    nets = [line_net(line) for line in lines]
    if requested is None:
        return dict(NONE), [0] * len(nets)
    amount = amount_of(sum(nets), requested["amount"], requested["percent_bps"])
    kept = (stored["order_discount_reason_id"], stored["order_discount_reason"]) if stored else (None, None)
    reason_id, reason = resolve_reason(conn, requested["reason_id"], requested["reason"], FIELD, "reason", kept)
    if amount == 0:  # a percent that comes to nothing
        return dict(NONE), [0] * len(nets)
    columns = dict(zip(COLUMNS, (amount, requested["percent_bps"], reason_id, reason)))
    return columns, allocate(amount, nets)


def as_request(stored: dict) -> dict | None:
    """The stored discount as a cleaned request, to compute it again on other lines (a percent stays a percent)."""
    if not stored["order_discount_amount"]:
        return None
    bps = stored["order_discount_bps"]
    return {
        "amount": stored["order_discount_amount"] if bps is None else None, "percent_bps": bps,
        "reason_id": stored["order_discount_reason_id"],
        "reason": stored["order_discount_reason"] if stored["order_discount_reason_id"] is None else None,
    }


def discount_view(columns: dict, names: dict[int, str]) -> dict | None:
    """What a reader gets: {amount, percent_bps, reason_id, reason}, `reason` being the name to show; None = no discount."""
    if not columns["order_discount_amount"]:
        return None
    reason_id = columns["order_discount_reason_id"]
    return {
        "amount": columns["order_discount_amount"],
        "percent_bps": columns["order_discount_bps"],
        "reason_id": reason_id,
        "reason": names.get(reason_id) if reason_id is not None else columns["order_discount_reason"],
    }
