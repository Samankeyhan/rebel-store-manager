"""Line side of an order edit (docs/accounting-rules.md section 20, "Edit: lines and kit"), used by `order_edits`: an
order's lines change in place (a quantity, a line added, a line removed, a price or discount), the invoice number stays.
Read-only: it registers the stock side with a `StockPlan` (`order_edit_stock`) and returns the rows to write.

Per product (one line per product):
- Quantity DOWN by k (a removed line is k = its whole quantity), normal product: k units come back, closing the order's
  open SALE lots newest first at their frozen costs.
- Quantity DOWN, made-to-order: the made units come back first. A line's made units = its quantity − the open SALE units of
  its product (the order's lots hold no per-line material figures). Made units give back the recipe's STOCK materials,
  PER_UNIT × units, newest PRODUCTION_CONSUMPTION lots first at their frozen costs; PER_BATCH materials once, only when the
  line's made units reach 0 (a line holds at most one batch). The rest of k comes from the finished units the sale took.
  Refused with RECIPE_CHANGED_SINCE_SALE when the recipe changed after the sale or its history is unknown
  (`recipes.recipe_change_after`), because the materials given back come from the recipe as it is now.
- Quantity UP by k (a new line: k = its quantity): taken at TODAY's cost exactly as a new sale (`orders._commit_order`): a
  normal product from stock; a made-to-order product from finished stock first, the rest made from the recipe (PER_UNIT ×
  units; PER_BATCH only when the line had no made units), each material at its cost after this edit's own give-backs.
  PRODUCT_INACTIVE, PRODUCT_NO_UNIT_COST, PRODUCT_NO_RECIPE, INSUFFICIENT_STOCK as a sale.
- The line's `unit_cost_at_time` is re-blended once, exact: UP: round_half_even((old_qty × old_cost + added value) /
  new_qty), added value = from-stock units × product cost + the made units' recipe cost (rounded once, as a sale); DOWN:
  round_half_even(max(0, old_qty × old_cost − value given back) / new_qty), the value given back being each closed lot at
  its frozen cost (no frozen cost: the line's cost for finished units, the material's cost now for materials) plus the
  made units' SERVICE materials at their price now. A line whose quantity does not change keeps its cost.
The lines' shares of the order discount are set by `order_edits` over `LinePlan.after`, never here.
A refusal of a line (state, not input) is collected in `refusals` and the line's stock is left out; the caller reports them
all (preview `blockers`) and the write raises the first. Input errors raise at once."""

import sqlite3
from fractions import Fraction

from db.discount_reasons import resolve_reason
from db.costing import exact_quantity, per_unit, round_half_even
from db.errors import ConflictError, ErrorCode, NotFoundError, ValidationError
from db.order_edit_stock import LotsShort, StockPlan
from db.order_lots import sale_point
from db.orders import _fetch_recipe
from db.products import get_product
from db.recipes import recipe_change_after


def _refusal(code: ErrorCode, message: str, field: str, details: dict, cls=ValidationError) -> Exception:
    if cls is ConflictError:
        return ConflictError(message, code=code, details=details)
    return ValidationError(message, field=field, code=code, details=details)


def made_units(stock: StockPlan, product_id: int, quantity: int) -> int:
    """How many of the line's units were made for the sale: its quantity − the open SALE units of its product."""
    return max(0, int(quantity - stock.open_quantity("PRODUCT", product_id, "SALE")))


def _legacy_unit_price(list_price: int, discount: int, quantity: int) -> int:
    """The display value `record_order` stores in order_items.unit_price (section 7)."""
    return (list_price - discount) // quantity


class LinePlan:
    def __init__(self):
        self.after: list[dict] = []     # every line of the order after the edit (rows, ids None for new lines)
        self.updates: list[dict] = []   # {before, after}: stored lines whose columns change
        self.inserts: list[dict] = []   # new lines
        self.deletes: list[dict] = []   # removed lines (stored rows)
        self.views: list[dict] = []     # preview lines
        self.refusals: list[Exception] = []

    @property
    def changed(self) -> bool:
        return bool(self.updates or self.inserts or self.deletes)


def plan_lines(conn: sqlite3.Connection, order: sqlite3.Row, stored: list[dict], lines: list[dict], stock: StockPlan):
    """Plan the lines: returns (LinePlan, finish) where `finish()` is called after the kit's give-backs are registered and
    prices the units taken (it asks for costs, so every give-back must be registered first)."""
    plan = LinePlan()
    by_product: dict[int, dict] = {}
    for row in stored:
        if row["product_id"] in by_product:
            raise ValidationError("This order has two lines of one product; its lines cannot be edited here", field="items")
        by_product[row["product_id"]] = row
    wanted = {line["product_id"]: line for line in lines}
    state: dict[int, dict] = {}  # product_id -> {row, line, qty0, qty1, cost1, refused}

    # ---- every line's product must exist (input error), removed lines first, then downs
    for line in lines:
        if line["product_id"] not in by_product and get_product(conn, line["product_id"]) is None:
            raise NotFoundError(f"Item {line['index']}: product with id {line['product_id']} does not exist")

    removed = [row for row in stored if row["product_id"] not in wanted]
    for row in removed:
        state[row["product_id"]] = {"row": row, "line": None, "qty0": row["quantity"], "qty1": 0, "refused": False}
    for line in lines:
        row = by_product.get(line["product_id"])
        state[line["product_id"]] = {
            "row": row, "line": line, "qty0": row["quantity"] if row else 0, "qty1": line["quantity"], "refused": False,
        }

    # ---- pass 1: downs (give-backs), in stored line order
    for product_id, st in state.items():
        if st["qty1"] < st["qty0"]:
            _plan_down(conn, order, stock, plan, st, product_id)

    def finish():
        # ---- pass 2: ups (takes), after every give-back of the edit (kit included) is registered
        for product_id, st in state.items():
            if st["qty1"] > st["qty0"] and not st["refused"]:
                _plan_up(conn, stock, plan, st, product_id)
        _assemble(conn, plan, state, stored, lines)
        return plan

    return plan, finish


# ----------------------------------------------------------------- down


def _plan_down(conn, order, stock: StockPlan, plan: LinePlan, st: dict, product_id: int) -> None:
    row, q0, q1 = st["row"], st["qty0"], st["qty1"]
    k = q0 - q1
    made0 = made_units(stock, product_id, q0)
    made_back = min(k, made0)
    stock_back = k - made_back
    value = Fraction(0)
    try:
        if made_back > 0:
            if not _recipe_unchanged(conn, order, plan, product_id, row):
                st["refused"] = True
                return
            release_batch = made0 - made_back == 0
            for r in _fetch_recipe(conn, product_id):
                qn = exact_quantity(r["quantity_needed"])
                needed = qn * made_back if r["cost_basis"] != "PER_BATCH" else (qn if release_batch else Fraction(0))
                if needed == 0:
                    continue
                if r["material_type"] == "STOCK":
                    for closing in stock.give_back("MATERIAL", r["material_id"], "PRODUCTION_CONSUMPTION", needed):
                        cost = closing["cost"] if closing["cost"] is not None else r["material_unit_cost"]
                        value += closing["quantity"] * per_unit(cost, r["material_cost_per"])
                else:
                    value += needed * per_unit(r["material_unit_cost"], r["material_cost_per"])
        if stock_back > 0:
            for closing in stock.give_back("PRODUCT", product_id, "SALE", Fraction(stock_back)):
                cost = closing["cost"] if closing["cost"] is not None else row["unit_cost_at_time"]
                value += closing["quantity"] * cost
    except LotsShort:
        # The order's open lots hold less than the recipe says the made units used: the recipe is not the one they
        # were made with (or the lots were edited another way). The same refusal, no moment known.
        plan.refusals.append(_recipe_changed(order, product_id, row, None))
        st["refused"] = True
        return
    if q1 > 0:
        total = max(Fraction(0), Fraction(q0) * row["unit_cost_at_time"] - value)
        st["cost1"] = round_half_even(total / q1)


def _recipe_changed(order, product_id: int, row: dict, changed_at) -> Exception:
    return ConflictError(
        f"Order #{order['id']}: the recipe of '{row['product_name']}' changed since the sale (or its history is "
        f"unknown), so its materials cannot be given back.",
        code=ErrorCode.RECIPE_CHANGED_SINCE_SALE,
        details={"order_id": order["id"], "product_id": product_id, "product_name": row["product_name"], "changed_at": changed_at},
    )


def _recipe_unchanged(conn, order, plan: LinePlan, product_id: int, row: dict) -> bool:
    change = recipe_change_after(conn, product_id, sale_point(conn, order["id"]))
    if change["known"] and change["changed_at"] is None:
        return True
    plan.refusals.append(_recipe_changed(order, product_id, row, change["changed_at"]))
    return False


# ----------------------------------------------------------------- up


def _plan_up(conn, stock: StockPlan, plan: LinePlan, st: dict, product_id: int) -> None:
    line, row, q0, q1 = st["line"], st["row"], st["qty0"], st["qty1"]
    k = q1 - q0
    product = get_product(conn, product_id)
    index = line["index"]
    base = {"index": index, "product_id": product_id, "product_name": product["name"]}
    if not product["is_active"]:
        plan.refusals.append(_refusal(
            ErrorCode.PRODUCT_INACTIVE, f"Item {index}: product '{product['name']}' is not active",
            f"items.{index}.product_id", base,
        ))
        st["refused"] = True
        return
    cost = product["unit_cost"]
    if not product["made_to_order"]:
        if cost is None:
            plan.refusals.append(_no_cost(product, index))
            st["refused"] = True
            return
        stock.take("PRODUCT", product_id, "SALE", Fraction(k), cost)
        added = Fraction(k) * cost
    else:
        recipe = _fetch_recipe(conn, product_id)
        from_stock = min(int(product["current_stock"]), k)
        to_make = k - from_stock
        if from_stock > 0 and cost is None:
            plan.refusals.append(_no_cost(product, index))
            st["refused"] = True
            return
        if to_make > 0 and not recipe:
            plan.refusals.append(_refusal(
                ErrorCode.PRODUCT_NO_RECIPE,
                f"Cannot add to order: product '{product['name']}' is made-to-order but has no recipe",
                "made_to_order", {"product_id": product_id, "product_name": product["name"]},
            ))
            st["refused"] = True
            return
        added = Fraction(from_stock) * (cost or 0)
        if from_stock > 0:
            stock.take("PRODUCT", product_id, "SALE", Fraction(from_stock), cost)
        if to_make > 0:
            first_batch = made_units(stock, product_id, q0) == 0
            make = Fraction(0)
            for r in recipe:
                qn = exact_quantity(r["quantity_needed"])
                needed = qn * to_make if r["cost_basis"] != "PER_BATCH" else (qn if first_batch else Fraction(0))
                if needed == 0:
                    continue
                if r["material_type"] == "STOCK":
                    make += needed * per_unit(stock.cost_now("MATERIAL", r["material_id"]) or 0, r["material_cost_per"])
                    stock.take("MATERIAL", r["material_id"], "PRODUCTION_CONSUMPTION", needed)
                else:
                    make += needed * per_unit(r["material_unit_cost"], r["material_cost_per"])
            added += round_half_even(make)
    old_value = Fraction(q0) * row["unit_cost_at_time"] if row else Fraction(0)
    st["cost1"] = round_half_even((old_value + added) / q1)


def _no_cost(product: dict, index: int) -> Exception:
    return ValidationError(
        f"Cannot add to order: product '{product['name']}' has no unit_cost",
        field="unit_cost", code=ErrorCode.PRODUCT_NO_UNIT_COST,
        details={"product_id": product["id"], "product_name": product["name"]},
    )


# ----------------------------------------------------------------- the rows


def _view(row: dict) -> dict:
    return {
        "quantity": row["quantity"],
        "list_unit_price": row["list_price"] // row["quantity"],
        "discount_amount": row["discount_amount"],
        "unit_cost_at_time": row["unit_cost_at_time"],
    }


def _set_reason(conn, row: dict | None, line: dict) -> tuple:
    """(preset id, typed text) of the line's own discount; what the stored line has now stays when it is sent again."""
    kept = (row["discount_reason_id"], row["discount_reason"]) if row else (None, None)
    return resolve_reason(
        conn, line["discount_reason_id"], line["discount_reason"], f"items.{line['index']}", "discount_reason", kept
    )


def _assemble(conn, plan: LinePlan, state: dict, stored: list[dict], lines: list[dict]) -> None:
    after_by_product: dict[int, dict] = {}
    for line in lines:
        st = state[line["product_id"]]
        row = st["row"]
        quantity = line["quantity"]
        cost = st.get("cost1", row["unit_cost_at_time"] if row else 0)
        if st["refused"] or quantity == st["qty0"]:
            cost = row["unit_cost_at_time"] if row else 0
        name = row["product_name"] if row else get_product(conn, line["product_id"])["name"]
        reason_id, reason = _set_reason(conn, row, line)
        new = {
            **(row or {"id": None, "order_id": None, "product_id": line["product_id"]}),
            "product_name": name, "quantity": quantity, "list_price": line["list_price"],
            "discount_amount": line["discount_amount"], "discount_reason": reason,
            "discount_reason_id": reason_id, "order_discount_share": row["order_discount_share"] if row else 0,
            "unit_price": _legacy_unit_price(line["list_price"], line["discount_amount"], quantity),
            "unit_cost_at_time": cost,
        }
        after_by_product[line["product_id"]] = new
        if row is None:
            plan.inserts.append(new)
            plan.views.append({"change": "added", "product_id": new["product_id"], "product_name": name,
                               "before": None, "after": _view(new)})
            continue
        old_reason = (row["discount_reason"] or "").strip() or None
        new_reason = (new["discount_reason"] or "").strip() or None
        old_key = (row["quantity"], row["list_price"], row["discount_amount"], row["discount_reason_id"], old_reason,
                   row["unit_cost_at_time"])
        new_key = (new["quantity"], new["list_price"], new["discount_amount"], new["discount_reason_id"], new_reason,
                   new["unit_cost_at_time"])
        if old_key != new_key:
            plan.updates.append({"before": row, "after": new})
            plan.views.append({"change": "changed", "product_id": row["product_id"], "product_name": name,
                               "before": _view(row), "after": _view(new)})
    for row in stored:
        if row["product_id"] not in after_by_product:
            plan.deletes.append(row)
            plan.views.append({"change": "removed", "product_id": row["product_id"], "product_name": row["product_name"],
                               "before": _view(row), "after": None})
    kept = [after_by_product[row["product_id"]] for row in stored if row["product_id"] in after_by_product]
    added = [new for new in plan.inserts]
    plan.after = sorted(kept, key=lambda r: r["id"]) + added
