"""Orders waiting for materials («در انتظار متریال», docs/accounting-rules.md section 25).

A customer pays for goods the shop cannot make or send yet. The sale is recorded as a PENDING / PAID order with
`stock_committed = 0` (`orders.record_order(awaiting_materials=True)`, allowed when something is short or older waiting
orders need what it would take, see `db/waiting_stock.py`):
it takes nothing from stock, freezes no cost and is in no report. «ساخت و ارسال» (`fulfil_orders`) later commits it
exactly like a normal sale (`orders._commit_order`: finished stock first, the rest made from the recipe at today's
material costs, the kit, today's postage estimate), then moves its `order_date` (the booking moment every report uses) to
the fulfilment moment; `ordered_at` keeps the moment of the sale.

- `find_shortages` (read-only): what an order's lines and kit need against the stock, listing every item that is short.
- `plan_fulfil` (read-only in effect): runs the real commit inside a savepoint it rolls back, so the review shows exactly
  what the write does; every refusal is listed as a blocker.
- `fulfil_orders`: one audited operation, all or nothing, oldest orders first."""

import sqlite3
from datetime import date

from db.audit import audited
from db.connection import transaction
from db.costing import exact_quantity
from db.errors import AppError, ConflictError, ErrorCode, NotFoundError, ValidationError
from db.order_lots import open_movements
from db.materials import get_material
from db.orders import (
    USE_CHANNEL_DEFAULT,
    VOIDED,
    _commit_order,
    _fetch_order_items,
    _resolve_packaging_kit_id,
    _validate_channel,
    get_order,
    refuse_consignment_order,
    replaced_by_order_id,
)
from db.packaging import get_kit
from db.period_lock import refuse_closed_day
from db.products import get_product
from db.settings import get_channel_settings
from db.stock_take import fetch_recipe, recipe_requirements
from db.waiting_stock import keeps_waiting_stock
from db.timeutil import (
    local_day,
    normalize_sale_date,
    now_utc,
    parse_calendar_date,
    refuse_future_day,
    today_local,
)

AWAITING_STATUSES = ("PENDING", "PAID")
FULFIL_MAX = 200


def is_awaiting(order) -> bool:
    """A paid or pending order that has not taken its stock yet."""
    return order["status"] in AWAITING_STATUSES and not order["stock_committed"]


class _Overlay:
    """The stock as it would be after earlier orders took theirs (a fulfil of several orders, oldest first)."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self.products: dict[int, float] = {}
        self.materials: dict[int, float | None] = {}

    def product(self, product_id: int) -> float:
        if product_id not in self.products:
            self.products[product_id] = get_product(self.conn, product_id)["current_stock"]
        return self.products[product_id]

    def material(self, material_id: int) -> float | None:
        if material_id not in self.materials:
            self.materials[material_id] = get_material(self.conn, material_id)["current_stock"]
        return self.materials[material_id]


def _short_row(item_type: str, item_id: int, name: str, unit: str, needed, available, sources: list[str]) -> dict:
    return {
        "item_type": item_type,
        "item_id": item_id,
        "item_name": name,
        "unit": unit,
        "needed": needed,
        "available": available,
        "missing": float(exact_quantity(needed) - exact_quantity(available)),
        "sources": sources,
    }


def _needs(conn: sqlite3.Connection, needed_by_product: dict[int, float], kit_id: int | None, overlay: _Overlay,
           take: bool) -> dict:
    """What `needed_by_product` and the kit need against `overlay`'s stock: {shortages, no_cost}. With `take`, the stock
    the order would take is subtracted from the overlay (so the next order sees what is left). A made-to-order product
    without a recipe raises PRODUCT_NO_RECIPE, as the commit would."""
    shortages: list[dict] = []
    no_cost: list[dict] = []
    needs: dict[tuple[str, int], float] = {}  # every item the order takes from stock: (item_type, id) -> quantity
    material_need: dict[int, float] = {}
    material_sources: dict[int, list[str]] = {}

    def need_material(material_id: int, quantity: float, source: str) -> None:
        material_need[material_id] = material_need.get(material_id, 0) + quantity
        sources = material_sources.setdefault(material_id, [])
        if source not in sources:
            sources.append(source)

    for product_id, needed in needed_by_product.items():
        product = get_product(conn, product_id)
        available = overlay.product(product_id)
        if product["made_to_order"]:
            recipe_rows = fetch_recipe(conn, product_id)
            if not recipe_rows:
                raise ValidationError(
                    f"Product '{product['name']}' is made-to-order but has no recipe",
                    field="made_to_order",
                    code=ErrorCode.PRODUCT_NO_RECIPE,
                    details={"product_id": product["id"], "product_name": product["name"]},
                )
            from_stock = min(available, needed)
            to_make = needed - from_stock
            if from_stock > 0 and product["unit_cost"] is None:
                no_cost.append({"product_id": product["id"], "product_name": product["name"]})
            if to_make > 0:
                for req in recipe_requirements(recipe_rows, to_make):
                    if req["material_type"] == "STOCK":
                        need_material(req["material_id"], req["needed"], "RECIPE")
            taken = from_stock
        else:
            if product["unit_cost"] is None:
                no_cost.append({"product_id": product["id"], "product_name": product["name"]})
            if available < needed:
                shortages.append(_short_row("PRODUCT", product_id, product["name"], "piece", needed, available, ["LINE"]))
            taken = needed
        if taken > 0:
            needs[("PRODUCT", product_id)] = needs.get(("PRODUCT", product_id), 0) + taken
        if take:
            overlay.products[product_id] = available - taken

    if kit_id is not None:
        for kit_item in get_kit(conn, kit_id)["items"]:
            need_material(kit_item["material_id"], kit_item["quantity"], "KIT")

    for material_id, needed in material_need.items():
        material = get_material(conn, material_id)
        available = overlay.material(material_id)
        if available is None:  # a SERVICE has no stock
            continue
        needs[("MATERIAL", material_id)] = needed
        if available < needed:
            shortages.append(
                _short_row("MATERIAL", material_id, material["name"], material["unit"], needed, available,
                           material_sources[material_id])
            )
        if take:
            overlay.materials[material_id] = available - needed
    return {"shortages": shortages, "no_cost": no_cost, "needs": needs}


def _lines_by_product(lines) -> dict[int, float]:
    needed: dict[int, float] = {}
    for line in lines:
        needed[line["product_id"]] = needed.get(line["product_id"], 0) + line["quantity"]
    return needed


def find_shortages(conn: sqlite3.Connection, lines: list[dict], kit_id: int | None) -> dict:
    """Read-only. `lines` = [{product_id, quantity}], `kit_id` the packaging kit (or None). Returns {short, shortages
    [{item_type, item_id, item_name, unit, needed, available, missing, sources (LINE | RECIPE | KIT)}], no_cost
    [{product_id, product_name}], waiting_demand}: `waiting_demand` per short item is what the orders already waiting
    need of it (item_type, item_id -> quantity), so the screen can say the stock is spoken for."""
    result = _needs(conn, _lines_by_product(lines), kit_id, _Overlay(conn), take=False)
    demand = _waiting_demand(conn) if result["shortages"] else {}
    for row in result["shortages"]:
        row["waiting_demand"] = demand.get((row["item_type"], row["item_id"]), 0)
    return {"short": bool(result["shortages"]), "shortages": result["shortages"], "no_cost": result["no_cost"]}


def _waiting_demand(conn: sqlite3.Connection) -> dict[tuple[str, int], float]:
    """What the orders waiting now need of each item, each order counted against the full stock (nothing subtracted)."""
    demand: dict[tuple[str, int], float] = {}
    for order in conn.execute(
        "SELECT id, packaging_kit_id FROM orders WHERE status IN ('PENDING', 'PAID') AND stock_committed = 0"
    ).fetchall():
        needed = _lines_by_product(_fetch_order_items(conn, order["id"]))
        for key, quantity in _needs(conn, needed, order["packaging_kit_id"], _Overlay(conn), take=False)["needs"].items():
            demand[key] = demand.get(key, 0) + quantity
    return demand


def shortages_in_turn(conn: sqlite3.Connection, orders) -> dict[int, dict[tuple[str, int], dict]]:
    """{order_id: {(item_type, item_id): shortage}} of `orders` (waiting, oldest first), each after what the older ones
    need: what an older short order needs is spoken for too. An order that could not be fulfilled whatever the stock (a
    made-to-order product without a recipe) takes nothing."""
    overlay = _Overlay(conn)
    out: dict[int, dict[tuple[str, int], dict]] = {}
    for order in orders:
        needed = _lines_by_product(_fetch_order_items(conn, order["id"]))
        try:
            result = _needs(conn, needed, order["packaging_kit_id"], overlay, take=True)
        except ValidationError:
            continue
        out[order["id"]] = {(row["item_type"], row["item_id"]): row for row in result["shortages"]}
    return out


def stock_check(conn: sqlite3.Connection, channel: str, lines: list[dict], packaging_kit_id=USE_CHANNEL_DEFAULT) -> dict:
    """The read-only check behind POST /orders/stock-check: `find_shortages` for a sale form's channel, lines and kit
    (`USE_CHANNEL_DEFAULT`, None = no kit, or a kit id). Validates the channel and the kit as `record_order` does."""
    _validate_channel(channel)
    kit_id = _resolve_packaging_kit_id(conn, get_channel_settings(conn, channel), packaging_kit_id)
    return find_shortages(conn, lines, kit_id)


# ---------------------------------------------------------------------------------------------------------- fulfil


def _load_awaiting(conn: sqlite3.Connection, order_ids) -> list[sqlite3.Row]:
    if not isinstance(order_ids, (list, tuple)) or not order_ids:
        raise ValidationError("order_ids must be a non-empty list", field="order_ids")
    if len(order_ids) > FULFIL_MAX:
        raise ValidationError(f"At most {FULFIL_MAX} orders at once", field="order_ids")
    if any(isinstance(i, bool) or not isinstance(i, int) for i in order_ids):
        raise ValidationError("order_ids must be integers", field="order_ids")
    if len(set(order_ids)) != len(order_ids):
        raise ValidationError("order_ids must not repeat an order", field="order_ids")
    rows = []
    for order_id in order_ids:
        row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"Order with id {order_id} does not exist")
        rows.append(row)
    return rows


def _refuse_not_awaiting(conn: sqlite3.Connection, order: sqlite3.Row) -> None:
    refuse_consignment_order(order, "fulfil")
    if order["status"] == VOIDED:
        raise ConflictError(
            f"Order #{order['id']} is voided.",
            code=ErrorCode.ORDER_ALREADY_VOIDED,
            details={
                "order_id": order["id"],
                "voided_at": order["voided_at"],
                "replaced_by_order_id": replaced_by_order_id(conn, order["id"]),
            },
        )
    if not is_awaiting(order):
        raise ConflictError(
            f"Order #{order['id']} is not waiting for materials.",
            code=ErrorCode.ORDER_NOT_AWAITING,
            details={"order_id": order["id"], "status": order["status"], "stock_committed": order["stock_committed"]},
        )


def _fulfil_moment(conn: sqlite3.Connection, fulfil_date: str | None) -> tuple[str, date]:
    """(the UTC moment orders are booked at, its local day). None = now; a bare past day = 23:59:59 local of it (as a
    backdated sale, section 7); never after today (DATE_IN_FUTURE, field fulfil_date)."""
    if fulfil_date is None:
        moment = now_utc()
        return moment, local_day(moment, conn)
    raw = fulfil_date.strip()
    moment = normalize_sale_date(raw, conn)
    try:
        day = parse_calendar_date(raw[:10])
    except ValidationError as exc:
        raise ValidationError(str(exc), field="fulfil_date") from None
    refuse_future_day(conn, day, "fulfil_date")
    return moment, day


def _sale_moment(order) -> str:
    return order["ordered_at"] or order["order_date"]


def _static_checks(conn: sqlite3.Connection, orders: list[sqlite3.Row], fulfil_date: str | None) -> list:
    """The refusals that do not depend on stock, as callables in the order they are reported."""
    checks = [lambda: _fulfil_moment(conn, fulfil_date)]
    checks += [lambda order=order: _refuse_not_awaiting(conn, order) for order in orders]
    try:
        _, day = _fulfil_moment(conn, fulfil_date)
    except AppError:
        return checks  # the date check above reports it

    def before(order):
        order_day = local_day(_sale_moment(order), conn)
        if order_day > day:
            raise ValidationError(
                f"Order #{order['id']} was made on {order_day.isoformat()}; it cannot be booked on {day.isoformat()}.",
                field="fulfil_date",
                code=ErrorCode.FULFIL_DATE_BEFORE_ORDER,
                details={"order_id": order["id"], "order_day": order_day.isoformat()},
            )

    checks += [lambda order=order: before(order) for order in orders]
    checks.append(lambda: refuse_closed_day(conn, day))
    return checks


def _shortage_check(conn: sqlite3.Connection, orders: list[sqlite3.Row]) -> None:
    """FULFIL_STOCK_SHORT with every order that is short, oldest first, each after the stock the older ones take."""
    overlay = _Overlay(conn)
    short_orders = []
    for order in orders:
        needed = _lines_by_product(_fetch_order_items(conn, order["id"]))
        result = _needs(conn, needed, order["packaging_kit_id"], overlay, take=True)
        if result["shortages"]:
            short_orders.append(
                {"order_id": order["id"], "invoice_number": order["invoice_number"], "shortages": result["shortages"]}
            )
    if short_orders:
        raise ConflictError(
            f"The stock does not cover {len(short_orders)} of {len(orders)} orders; nothing was changed.",
            code=ErrorCode.FULFIL_STOCK_SHORT,
            details={"orders": short_orders},
        )


def _oldest_first(orders: list[sqlite3.Row]) -> list[sqlite3.Row]:
    return sorted(orders, key=lambda o: (o["order_date"], o["id"]))


def _book(conn: sqlite3.Connection, order: sqlite3.Row, moment: str) -> None:
    """The commit of a normal sale, then the booking moment. ordered_at keeps the sale moment."""
    _commit_order(conn, order["id"], postage_cost_override=None)
    conn.execute(
        "UPDATE orders SET order_date = ?, ordered_at = COALESCE(ordered_at, ?) WHERE id = ?",
        (moment, order["order_date"], order["id"]),
    )


@audited()
@keeps_waiting_stock
def fulfil_orders(conn: sqlite3.Connection, order_ids: list[int], fulfil_date: str | None = None) -> list[dict]:
    """«ساخت و ارسال»: take the stock of every listed waiting order exactly as a normal sale does, today's costs, and book
    each at the fulfilment moment (`fulfil_date`: None = now, a past day = 23:59:59 local of it; never in the future,
    never before the day the order was made, never on a closed day). All or nothing, one audit operation;
    the orders are taken oldest first, and the refusal for a short stock (FULFIL_STOCK_SHORT) lists every order still
    short. Returns [{id, invoice_number, status, order_date, ordered_at}] in the oldest-first order."""
    with transaction(conn):
        orders = _oldest_first(_load_awaiting(conn, order_ids))
        for check in _static_checks(conn, orders, fulfil_date):
            check()
        moment, _ = _fulfil_moment(conn, fulfil_date)
        _shortage_check(conn, orders)
        for order in orders:
            _book(conn, order, moment)
        return [
            dict(conn.execute(
                "SELECT id, invoice_number, status, order_date, ordered_at FROM orders WHERE id = ?", (o["id"],)
            ).fetchone())
            for o in orders
        ]


class _Rollback(Exception):
    """Raised inside the preview's savepoint to undo what the real commit wrote."""


def _blocker(error: AppError) -> dict:
    return {"code": str(error.code), "details": error.details}


def plan_fulfil(conn: sqlite3.Connection, order_ids: list[int], fulfil_date: str | None = None) -> dict:
    """What «ساخت و ارسال» would do and every rule that refuses it now (`blockers`: the code and details the write would
    answer with). The figures come from running the real commit inside a savepoint that is rolled back, so the review
    announces exactly what is written: per order the lines (units from finished stock and to make, frozen cost), the
    materials taken, COGS, packaging, postage, fee, customer total and profit. Nothing is left written."""
    orders = _oldest_first(_load_awaiting(conn, order_ids))
    blockers: list[dict] = []
    for check in _static_checks(conn, orders, fulfil_date):
        try:
            check()
        except AppError as exc:
            blockers.append(_blocker(exc))
    figures: list[dict] = []
    moment, day = (None, None)
    try:
        moment, day = _fulfil_moment(conn, fulfil_date)
    except AppError:
        pass
    if not blockers:
        try:
            _shortage_check(conn, orders)
        except AppError as exc:
            blockers.append(_blocker(exc))
    if not blockers:
        try:
            with transaction(conn):
                for order in orders:
                    _book(conn, order, moment)
                    figures.append(_order_figures(conn, order["id"]))
                raise _Rollback
        except _Rollback:
            pass
        except AppError as exc:
            figures = []
            blockers.append(_blocker(exc))
    return {
        "fulfil_date": day.isoformat() if day else None,
        "orders": figures,
        "blockers": blockers,
    }


def _order_figures(conn: sqlite3.Connection, order_id: int) -> dict:
    detail = get_order(conn, order_id)
    order = detail["order"]
    # what the order holds now: an order that was put back to waiting also has its old take and give-back
    movements = open_movements(conn, order_id)
    taken_from_stock: dict[int, float] = {m["item_id"]: -m["quantity_change"] for m in movements if m["reason"] == "SALE"}
    lines = []
    for item in detail["items"]:
        from_stock = min(taken_from_stock.get(item["product_id"], 0), item["quantity"])
        taken_from_stock[item["product_id"]] = taken_from_stock.get(item["product_id"], 0) - from_stock
        lines.append({
            "product_id": item["product_id"],
            "name": item["product_name"],
            "quantity": item["quantity"],
            "from_stock": from_stock,
            "to_make": item["quantity"] - from_stock,
            "unit_cost_at_time": item["unit_cost_at_time"],
        })
    materials = []
    for m in movements:
        if m["item_type"] != "MATERIAL":
            continue
        material = get_material(conn, m["item_id"])
        materials.append({
            "material_id": m["item_id"],
            "name": material["name"],
            "unit": material["unit"],
            "quantity": -m["quantity_change"],
            "unit_cost": m["unit_cost_at_time"],
            "cost_per": material["cost_per"],
            "reason": m["reason"],
        })
    return {
        "order_id": order_id,
        "invoice_number": order["invoice_number"],
        "lines": lines,
        "materials": materials,
        "cogs": sum(i["quantity"] * i["unit_cost_at_time"] for i in detail["items"]),
        "packaging_cost": order["packaging_cost"],
        "postage_cost": order["postage_cost"],
        "transaction_fee": order["transaction_fee"],
        "customer_total": detail["customer_total"],
        "profit": detail["profit"],
    }


# ------------------------------------------------------------------------------------------- the lists (section 25)


def _exact_diff(a, b) -> float:
    return float(exact_quantity(a) - exact_quantity(b))


def _waiting_orders(conn: sqlite3.Connection) -> list[dict]:
    """The orders waiting for materials, oldest first by (order_date, id), with their list figures."""
    from db.orders import list_orders  # list_orders imports nothing from here; kept local for symmetry with record_order

    rows = list_orders(conn, awaiting=True)
    return sorted(rows, key=lambda o: (o["order_date"], o["id"]))


def _order_needs(conn: sqlite3.Connection, order, overlay: _Overlay, take: bool) -> dict:
    return _needs(conn, _lines_by_product(_fetch_order_items(conn, order["id"])), order["packaging_kit_id"], overlay, take)


def list_awaiting(conn: sqlite3.Connection) -> dict:
    """Read-only: the orders waiting for materials, oldest first, with what each is short of and whether it can be sent.
    - `summary`: count, oldest_order_date (the oldest sale moment), money_held (customer total − fee of the PAID ones:
      money received for goods not yet made, cash and not profit).
    - per order: the list row (`awaiting_materials` 1, `profit` None), `days_waiting` (whole local days since the sale),
      `items` (product, quantity), `shortages_alone` (what it is short of against the whole stock, nothing taken by
      others), `fifo_fulfillable` (1 when, going oldest first and giving each order that fits the stock it takes, this
      one still fits: the screen preselects them) and `problem`: None, or the ErrorCode (PRODUCT_NO_RECIPE,
      PRODUCT_NO_UNIT_COST) that would refuse «ساخت و ارسال» whatever the stock. An order with a problem never fits."""
    today = today_local(conn)
    running = _Overlay(conn)
    orders = []
    money_held = 0
    for order in _waiting_orders(conn):
        items = [
            {"product_id": i["product_id"], "name": i["product_name"], "quantity": i["quantity"]}
            for i in _fetch_order_items(conn, order["id"])
        ]
        problem = None
        shortages_alone: list[dict] = []
        try:
            alone = _order_needs(conn, order, _Overlay(conn), take=False)
            shortages_alone = alone["shortages"]
            if alone["no_cost"]:
                problem = str(ErrorCode.PRODUCT_NO_UNIT_COST)
        except AppError as exc:
            problem = str(exc.code)
        fits = 0
        if problem is None and not _order_needs(conn, order, running, take=False)["shortages"]:
            _order_needs(conn, order, running, take=True)
            fits = 1
        if order["status"] == "PAID":
            money_held += order["customer_total"] - order["transaction_fee"]
        orders.append({
            **order,
            "days_waiting": (today - local_day(order["sale_moment"], conn)).days,
            "items": items,
            "shortages_alone": shortages_alone,
            "fifo_fulfillable": fits,
            "problem": problem,
        })
    return {
        "summary": {
            "count": len(orders),
            "oldest_order_date": orders[0]["sale_moment"] if orders else None,
            "money_held": money_held,
        },
        "orders": orders,
    }


def shopping_list(conn: sqlite3.Connection) -> list[dict]:
    """Read-only: every product (taken from finished stock) and STOCK material that the orders waiting for materials need
    together, oldest order first (finished stock goes to the older orders first, the rest of a made-to-order line is made
    from the recipe). Per item: needed (all waiting orders), in_stock, `to_buy` = max(0, needed − in_stock),
    `to_min` = max(0, needed + min_stock − in_stock) (a material's minimum; none = same as to_buy), `no_cost` (a product
    with no unit cost: it cannot be fulfilled until it has one) and the orders behind it ({order_id, invoice_number,
    quantity}). Sorted by what to buy, most first, then name. Services have no stock and are left out."""
    overlay = _Overlay(conn)
    totals: dict[tuple[str, int], dict] = {}
    for order in _waiting_orders(conn):
        try:
            result = _order_needs(conn, order, overlay, take=True)
        except AppError:
            continue  # a made-to-order product that lost its recipe: the waiting list names the problem
        no_cost = {p["product_id"] for p in result["no_cost"]}
        for (item_type, item_id), quantity in result["needs"].items():
            row = totals.setdefault((item_type, item_id), {"needed": 0, "orders": [], "no_cost": False})
            row["needed"] = float(exact_quantity(row["needed"]) + exact_quantity(quantity))
            row["orders"].append({"order_id": order["id"], "invoice_number": order["invoice_number"], "quantity": quantity})
            if item_type == "PRODUCT" and item_id in no_cost:
                row["no_cost"] = True
    items = []
    for (item_type, item_id), row in totals.items():
        if item_type == "PRODUCT":
            product = get_product(conn, item_id)
            name, unit, stock_now, minimum = product["name"], "piece", product["current_stock"], None
        else:
            material = get_material(conn, item_id)
            name, unit, stock_now, minimum = material["name"], material["unit"], material["current_stock"], material["min_stock"]
        to_buy = max(0.0, _exact_diff(row["needed"], stock_now))
        to_min = max(0.0, float(exact_quantity(row["needed"]) + exact_quantity(minimum or 0) - exact_quantity(stock_now)))
        items.append({
            "item_type": item_type, "item_id": item_id, "item_name": name, "unit": unit,
            "needed": row["needed"], "in_stock": stock_now, "to_buy": to_buy, "min_stock": minimum, "to_min": to_min,
            "no_cost": row["no_cost"], "orders": row["orders"],
        })
    return sorted(items, key=lambda i: (-i["to_buy"], i["item_name"]))
