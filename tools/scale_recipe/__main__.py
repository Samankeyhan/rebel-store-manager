"""python -m tools.scale_recipe --db FILE --material ID --factor 0.5 (--preview | --apply) [--again]

Multiplies the amount of one material in every recipe by one factor (db/recipe_scaling.py; accounting-rules section 28), for when
a real amount replaces a guess. Only recipes change: stock, costs, past sales and past production stay as recorded.
`--db` is required (there is no default database). `--preview` rehearses everything, integrity checks included, on an in-memory
copy and prints every recipe line before -> after, the new recipe costs and what it does to the orders waiting for materials; the
file is not written. `--apply` prints the same, makes its own verified backup (`pre-scale-recipe-<time>.db`, next to the other
backups), then writes in ONE audited transaction: if anything but those amounts differs, or an integrity check fails, everything is
rolled back. Both run while the app is open: to the app it is one more save, and the others wait for it (db/connection.py). When
something else holds the database for longer than that wait, it is refused. A factor outside 0.1 to 10 is refused, and so is the
same factor on the same material a second time (`--again` allows it).
Exit codes: 0 done, or a preview that would work; 1 refused, aborted or rolled back (the database is as it was); 2 could not run."""

import argparse
import sqlite3
import sys
from pathlib import Path

from config.store_info import APP_TITLE
from db.audit import set_cli_actor
from db.awaiting import list_awaiting
from db.backup import absolute_db_path, backups_dir_for, make_backup
from db.connection import get_connection, transaction
from db.errors import AppError, BackupError
from db.recipe_scaling import plan_scale, rows_but_the_amounts, scale_recipe
from db.recipes import recipe_costs
from tools.convert_to_consignment.__main__ import Aborted, money, verify
from tools.go_live_reset.__main__ import _utf8_output, head_schema
from tools.integrity_check.checks import run_checks
from tools.integrity_check.readonly import fingerprint, open_readonly, schema_version
from tools.integrity_check.report import CannotRun, final_line


def _amount(quantity: float) -> str:
    return f"{quantity:.9f}".rstrip("0").rstrip(".")


def _snapshot(conn: sqlite3.Connection) -> sqlite3.Connection:
    """An in-memory copy of this moment, in one step. The checks compare many figures: people who save in between would make them differ."""
    memory = sqlite3.connect(":memory:", isolation_level=None)
    conn.backup(memory)
    memory.row_factory = sqlite3.Row
    memory.execute("PRAGMA foreign_keys = ON")
    return memory


def perform(conn: sqlite3.Connection, material_id: int, factor, again: bool = False, check=verify) -> dict:
    """Scale, and prove in the SAME transaction that nothing but these amounts changed and the integrity checks are clean.
    Raises AppError for a refusal and `Aborted` (everything rolled back) when a proof fails."""
    with transaction(conn):
        rows, costs, waiting = rows_but_the_amounts(conn, material_id), recipe_costs(conn), list_awaiting(conn)["orders"]
        plan = scale_recipe(conn, material_id, factor, again)
        if rows_but_the_amounts(conn, material_id) != rows:
            raise Aborted("something other than the amounts in the recipes changed")
        written = {r["id"]: r["quantity_needed"] for r in conn.execute("SELECT id, quantity_needed FROM product_recipe WHERE material_id = ?", (material_id,))}
        if written != {line["recipe_id"]: line["after"] for line in plan["lines"]}:
            raise Aborted("the amounts in the recipes are not the planned ones")
        problems, statuses = check(conn)
        if problems:
            raise Aborted("the integrity check failed after the change: " + " | ".join(problems[:3]))
        after = recipe_costs(conn)
        waiting_after = {order["id"]: order for order in list_awaiting(conn)["orders"]}
    return {
        "plan": plan, "statuses": statuses,
        "costs": {line["product_id"]: (costs[line["product_id"]], after[line["product_id"]]) for line in plan["lines"]},
        "waiting": [(order, waiting_after[order["id"]]) for order in waiting],
    }


def describe_plan(plan: dict, out) -> None:
    material, unit = plan["material"], plan["material"]["unit"]
    out(f"Material       : «{material['name']}» (id {material['id']}), counted in {unit}")
    out(f"Factor         : {plan['factor']}")
    out(f"Recipe lines   : {len(plan['lines'])}")
    changes: dict[tuple[float, float], int] = {}
    for line in plan["lines"]:
        changes[(line["before"], line["after"])] = changes.get((line["before"], line["after"]), 0) + 1
    for (before, after), count in sorted(changes.items()):
        out(f"  {count:>4} x  {_amount(before)} -> {_amount(after)} {unit}")
    if plan["kits"]:
        out("Packaging kits that use it and are NOT changed: " + ", ".join(f"«{name}»" for name in plan["kits"]))


def describe_result(report: dict, out, applied: bool) -> None:
    plan, unit = report["plan"], report["plan"]["material"]["unit"]
    out(f"{'Written' if applied else 'Rehearsed'}: {len(plan['lines'])} recipe lines. Each one, and what one unit costs to make by its recipe today (Toman):")
    for line in plan["lines"]:
        cost = [c["recipe_cost"] for c in report["costs"][line["product_id"]]]
        price = "recipe incomplete" if None in cost else " -> ".join(money(c).split("(")[1].split(" Toman")[0] for c in cost)
        notes = ("  [once per batch]" if line["cost_basis"] == "PER_BATCH" else "") + ("" if line["is_active"] else "  [inactive product]")
        out(f"  {_amount(line['before']):>8} -> {_amount(line['after']):<8} {unit}   {price:<26} «{line['product_name']}»{notes}")
    if report["waiting"]:
        out(f"Orders waiting for materials: {len(report['waiting'])}")
        for before, after in report["waiting"]:
            can = ["can be sent" if o["fifo_fulfillable"] else "is short" for o in (before, after)]
            out(f"  {before['invoice_number'] or before['id']}: {can[0] if can[0] == can[1] else can[0] + ' -> ' + can[1]}")
    else:
        out("Orders waiting for materials: none")
    out("Unchanged: stock, costs, past sales, past production, stock history, and every other value in the database.")
    out("From now on, the sales of these products made BEFORE this change cannot have a quantity reduced by «ویرایش سفارش» (their recipe is")
    out("no longer the one they were made with): void the order and enter it again.")
    out("Integrity checks (inside the same transaction): " + ", ".join(f"{k}={v}" for k, v in report["statuses"].items()))


def describe_next(material: dict, factor, out) -> None:
    out("")
    out(f"NOW COUNT «{material['name']}» AND RECORD A STOCK COUNT («شمارش موجودی»).")
    really = "MORE" if factor < 1 else "LESS"
    out(f"The stock in the app is {_amount(material['current_stock'])} {material['unit']}, but past production took out the OLD amounts: what is really there is")
    out(f"probably {really}. Until it is counted, the stock, its value and the low-stock warning cannot be trusted.")


def main(argv=None, *, out=print, backup=make_backup, check=verify) -> int:
    _utf8_output()
    parser = argparse.ArgumentParser(
        prog="python -m tools.scale_recipe",
        description="Multiply one material's amount in every recipe by one factor. Exit 0 done, 1 refused or rolled back, 2 could not run.",
    )
    parser.add_argument("--db", required=True, help="the database file (required: there is no default)")
    parser.add_argument("--material", required=True, type=int, help="the material's id")
    parser.add_argument("--factor", required=True, help="from 0.1 to 10, for example 0.5")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--preview", action="store_true", help="only show what it would do")
    mode.add_argument("--apply", action="store_true", help="do it, after a backup of its own")
    parser.add_argument("--again", action="store_true", help="allow a factor that was already applied to this material")
    args = parser.parse_args(argv)
    set_cli_actor("scale_recipe")
    path = Path(args.db)

    # ---- can it run at all (exit 2), then the plan and the rehearsal on an in-memory copy (exit 1 when refused)
    try:
        if not path.is_file():
            raise CannotRun(f"database file not found: {path}")
        conn = open_readonly(path)
        try:
            number, name = schema_version(conn)
            if number != head_schema():
                raise CannotRun(f"the database is at schema {number:03d}; update and start the app once so it is migrated to {head_schema():03d}")
            facts_before = fingerprint(path)
            memory = _snapshot(conn)
        finally:
            conn.close()
    except (CannotRun, sqlite3.Error) as exc:
        if "locked" in str(exc).lower() or "busy" in str(exc).lower():
            out(f"REFUSED: another program is using the database ({exc}). Try again in a moment. Nothing was changed.")
            return 1
        out(f"CANNOT RUN: {exc}")
        return 2

    out(f"{APP_TITLE} - change the amount of one material in every recipe " + ("(APPLY)" if args.apply else "(preview, changes nothing)"))
    out(f"Database : {path}")
    out(f"Schema   : {name}")
    out("-" * 60)
    try:
        describe_plan(plan_scale(memory, args.material, args.factor, args.again), out)
        out("-" * 60)
        report = perform(memory, args.material, args.factor, args.again, check)
    except AppError as exc:
        out(f"REFUSED: {exc}. Nothing was changed.")
        return 1
    except Aborted as exc:
        out(f"REFUSED by the rehearsal (nothing was changed): {exc}")
        return 1
    finally:
        memory.close()

    if args.preview:
        describe_result(report, out, applied=False)
        same = fingerprint(path) == facts_before
        out("The database file is unchanged." if same else "This preview wrote nothing. The database file changed meanwhile: somebody is working in the app.")
        out("PREVIEW ONLY: nothing was changed. To do it, run the same command with --apply instead of --preview. The app can stay open.")
        return 0

    # ---- apply: the backup, then the recipes; the app may be open
    try:
        made = backup(path, backups_dir_for(path), prefix="pre-scale-recipe-")
    except BackupError as exc:
        out(f"ABORTED: the backup failed ({exc}). Nothing was changed.")
        return 1
    out(f"Backup   : {made['path']} ({made['size']} bytes, checked)")

    conn = get_connection(str(absolute_db_path(path)))
    try:
        report = perform(conn, args.material, args.factor, args.again, check)
    except (Aborted, AppError) as exc:
        out(f"ROLLED BACK: {exc}")
        out(f"The recipes are as they were. The backup stays at {made['path']}.")
        return 1
    except sqlite3.OperationalError as exc:
        out(f"REFUSED: another program is using the database ({exc}). Try again in a moment. Nothing was changed.")
        return 1
    finally:
        conn.close()
    describe_result(report, out, applied=True)

    reader = open_readonly(path)
    try:
        copy = _snapshot(reader)
    finally:
        reader.close()
    try:
        number, _ = schema_version(copy)
        results = run_checks(copy, number)
    finally:
        copy.close()
    last, code = final_line(results)
    if code != 0:
        for item in results:
            out("\n".join(item.render()))
        out(last)
        out(f"The integrity check after the change is not OK. Enter nothing more in the app and report this. The backup from before: {made['path']}")
        return 1
    out(last)
    out("DONE. The recipes were changed in one transaction. A page of the app that is open now shows the old amounts until it is refreshed (F5).")
    if report["plan"]["material"]["type"] == "STOCK":
        describe_next(report["plan"]["material"], report["plan"]["factor"], out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
