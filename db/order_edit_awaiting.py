"""Line side of an edit of an order waiting for materials (docs/accounting-rules.md section 25), used by `order_edits`.
Such an order took nothing from stock and froze no cost, so its lines change with no stock plan: a quantity, a price or a
discount changes, a product is added or removed, and nothing moves. `unit_cost_at_time` stays the placeholder it was
recorded with (a new line gets the product's cost, or 0 when it has none); the real cost is frozen by «ساخت و ارسال».
Refusals of a line (state, not input) are collected like `order_edit_lines.plan_lines` does: an archived product takes no
more units (PRODUCT_INACTIVE) and a made-to-order product without a recipe cannot be added (PRODUCT_NO_RECIPE). A shortage
is never a refusal here: the order waits."""

import sqlite3

from db.errors import ErrorCode, NotFoundError, ValidationError
from db.order_edit_lines import LinePlan, _assemble
from db.orders import _fetch_recipe
from db.products import get_product


def plan_lines_awaiting(conn: sqlite3.Connection, stored: list[dict], lines: list[dict]) -> LinePlan:
    plan = LinePlan()
    by_product = {row["product_id"]: row for row in stored}
    wanted = {line["product_id"] for line in lines}
    state: dict[int, dict] = {}
    for row in stored:
        if row["product_id"] not in wanted:
            state[row["product_id"]] = {"row": row, "line": None, "qty0": row["quantity"], "qty1": 0, "refused": False}
    for line in lines:
        product = get_product(conn, line["product_id"])
        if product is None:
            raise NotFoundError(f"Item {line['index']}: product with id {line['product_id']} does not exist")
        row = by_product.get(line["product_id"])
        qty0 = row["quantity"] if row else 0
        st = {"row": row, "line": line, "qty0": qty0, "qty1": line["quantity"], "refused": False}
        if row is None:
            st["cost1"] = product["unit_cost"] if product["unit_cost"] is not None else 0
        if line["quantity"] > qty0:
            if not product["is_active"]:
                st["refused"] = True
                plan.refusals.append(ValidationError(
                    f"Item {line['index']}: product '{product['name']}' is not active; it takes no more units",
                    field=f"items.{line['index']}.product_id", code=ErrorCode.PRODUCT_INACTIVE,
                    details={"index": line["index"], "product_id": product["id"], "product_name": product["name"]},
                ))
            elif row is None and product["made_to_order"] and not _fetch_recipe(conn, product["id"]):
                st["refused"] = True
                plan.refusals.append(ValidationError(
                    f"Product '{product['name']}' is made-to-order but has no recipe", field="made_to_order",
                    code=ErrorCode.PRODUCT_NO_RECIPE,
                    details={"product_id": product["id"], "product_name": product["name"]},
                ))
        state[line["product_id"]] = st
    _assemble(conn, plan, state, stored, lines)
    # no cost is frozen yet: the views carry none
    for view in plan.views:
        for side in ("before", "after"):
            if view[side] is not None:
                view[side] = {**view[side], "unit_cost_at_time": None}
    return plan
