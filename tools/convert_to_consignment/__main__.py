"""python -m tools.convert_to_consignment --db FILE --invoice INV-000144 --consignee-id N [--discount-bps B] [--apply]

Converts an order that was really a consignment into a hand-over (db/consignment_convert.py; accounting-rules section 24):
the books change, the shelf does not. `--db` is required (there is no default database). A DRY RUN is the default: it
rehearses the whole conversion, integrity checks included, on an in-memory copy of the file and prints what it would do; the
file is not written. `--apply` first refuses while the app runs on that database or the file is locked, then makes its own
verified backup (`pre-convert-<time>.db`, next to the other backups), then converts in ONE transaction: the integrity checks
(a-p) run inside it, and if one fails, or any stock level or unit cost differs, everything is rolled back.
The closed-day rule (accounting-rules section 11) is overridden here and only here: the converted order's day is usually inside a closed
period, and its profit leaves that period; the tool prints it.
Exit codes: 0 done, or a dry run that would work; 1 refused, aborted or rolled back (the database is as it was); 2 could not run."""

import argparse
import sqlite3
import sys
from pathlib import Path

from config.store_info import APP_TITLE
from db.audit import set_cli_actor
from db.backup import absolute_db_path, backups_dir_for, make_backup
from db.connection import get_connection, transaction
from db.consignment_convert import closed_period_warning, convert_order_to_consignment, plan_conversion, stock_figures
from db.consignments import consignee_figures
from db.currency import format_display_number
from db.errors import AppError, BackupError
from db.reports import get_profit_and_loss
from tools.go_live_reset.__main__ import _utf8_output, head_schema, lock_problem, server_running
from tools.integrity_check.checks import run_checks
from tools.integrity_check.readonly import fingerprint, open_readonly, schema_version
from tools.integrity_check.report import CannotRun, final_line

PNL_KEYS = ("total_revenue", "cogs", "gross_profit", "net_profit", "order_count")
PNL_NAMES = {"total_revenue": "revenue", "cogs": "COGS", "gross_profit": "gross profit", "net_profit": "net profit", "order_count": "orders"}
NOTHING_OUT = {"units_out": 0, "value_out_cost": 0, "value_out_price": 0, "owed": 0}


class Aborted(Exception):
    """The conversion was written and then failed a safety check: the transaction is rolled back."""


def money(rial: int) -> str:
    return f"{format_display_number(rial, 'RIAL', '.')} Rial ({format_display_number(rial, 'TOMAN', '.')} Toman)"


def verify(conn: sqlite3.Connection) -> tuple[list[str], dict]:
    """(problems, {check: status}) of the integrity checks on `conn`: a FAIL or an ERROR is a problem; a WARN that was there before is not."""
    number, _ = schema_version(conn)
    results = run_checks(conn, number)
    problems = [" / ".join(line.strip() for line in r.render()) for r in results if r.fails or r.error is not None]
    return problems, {r.key: r.status for r in results}


def _pnl(conn: sqlite3.Connection, day: str | None = None) -> dict:
    p = get_profit_and_loss(conn, day, day) if day else get_profit_and_loss(conn)
    return {key: p[key] for key in PNL_KEYS}


def perform(conn: sqlite3.Connection, invoice: str, consignee_id: int, discount_bps: int | None, check=verify) -> dict:
    """Plan, convert, and prove it in ONE transaction: no stock level or unit cost changed, integrity checks (a-p) clean.
    Raises AppError for a refusal and `Aborted` (everything rolled back) when a proof fails."""
    plan = plan_conversion(conn, invoice, consignee_id, discount_bps)
    day = plan["order_day"]
    before = {
        "stock": stock_figures(conn), "day": _pnl(conn, day), "all": _pnl(conn),
        "out": consignee_figures(conn).get(consignee_id, NOTHING_OUT),
    }
    with transaction(conn):
        result = convert_order_to_consignment(conn, invoice, consignee_id, discount_bps)
        after_stock = stock_figures(conn)
        if after_stock != before["stock"]:
            changed = [(t, i) for t in after_stock for i in after_stock[t] if after_stock[t][i] != before["stock"][t].get(i)]
            raise Aborted(f"stock level or unit cost changed for {changed[:5]}")
        problems, statuses = check(conn)
        if problems:
            raise Aborted("the integrity check failed after the conversion: " + " | ".join(problems[:3]))
        after = {
            "day": _pnl(conn, day), "all": _pnl(conn),
            "out": consignee_figures(conn).get(consignee_id, NOTHING_OUT),
        }
    return {
        "plan": plan, "result": result, "before": before, "after": after, "statuses": statuses,
        "stock_counts": {t: len(v) for t, v in after_stock.items()},
    }


def describe_plan(plan: dict, out) -> None:
    out(f"Order          : {plan['invoice_number']} (day {plan['order_day']}), customer total {money(plan['customer_total'])}")
    out(f"Consignee      : {plan['consignee_name']} (id {plan['consignee_id']}), discount {plan['discount_bps'] / 100:g}%")
    out(f"Hand-over      : dated {plan['order_day']}, {len(plan['lines'])} lines, {plan['units']} units, "
        f"at price {money(plan['total_price'])}, at cost {money(plan['total_cost'])}")
    made = sum(line["made_quantity"] for line in plan["lines"])
    out(f"Made units     : {made}; stock movements re-pointed to the hand-over: {len(plan['movement_ids'])}")
    out(f"  {'product id':>10}  {'qty':>4}  {'retail':>12}  {'price':>12}  {'cost':>12}  made")
    for line in plan["lines"]:
        out(f"  {line['product_id']:>10}  {line['quantity']:>4}  {line['list_unit_price']:>12}  {line['unit_price']:>12}  "
            f"{line['unit_cost']:>12}  {line['made_quantity']}")
    closed = plan["closed_day"]
    if closed:
        out(f"CLOSED DAY OVERRIDE: {closed['day']} is inside closing #{closed['closing_id']} (closed up to "
            f"{closed['period_end']}). The conversion takes this order out of that period anyway, so its profit changes; "
            "the closing's own snapshot is not changed.")
    else:
        out(f"The order's day {plan['order_day']} is not a closed day.")
    if plan["closing"]:
        out(closed_period_warning(plan["closing"]))


def describe_result(report: dict, out, applied: bool) -> None:
    plan, before, after = report["plan"], report["before"], report["after"]
    verb = "Written" if applied else "Rehearsed"
    out(f"{verb}: hand-over {report['result']['consignment_number']} ({report['result']['lines']} lines, "
        f"{report['result']['movements_repointed']} movements re-pointed), order {plan['invoice_number']} is now VOIDED.")
    out("Goods out with the consignee (not P&L):")
    for key, label in (("units_out", "units"), ("value_out_cost", "at cost"), ("value_out_price", "at price")):
        b, a = before["out"][key], after["out"][key]
        out(f"  {label:<9}: {b} -> {a}" + (f"   ({money(a)})" if key != "units_out" else ""))
    out(f"Profit and loss of {plan['order_day']} (the order's day), before -> after (change):")
    for key in PNL_KEYS:
        b, a = before["day"][key], after["day"][key]
        out(f"  {PNL_NAMES[key]:<13}: {b} -> {a}   ({a - b:+d})")
    out("All-time profit and loss, change:  " + ", ".join(f"{PNL_NAMES[k]} {after['all'][k] - before['all'][k]:+d}" for k in PNL_KEYS))
    counts = report["stock_counts"]
    out(f"Stock check: {counts['products']} products and {counts['materials']} materials compared; every current_stock and unit_cost is UNCHANGED.")
    out("Integrity checks (inside the same transaction): " + ", ".join(f"{k}={v}" for k, v in report["statuses"].items()))


def main(argv=None, *, out=print, server_check=server_running, backup=make_backup, check=verify) -> int:
    _utf8_output()
    parser = argparse.ArgumentParser(
        prog="python -m tools.convert_to_consignment",
        description="Convert an order that was really a consignment (e.g. INV-000144) into a hand-over. Default is a dry run. "
                    "Exit 0 done, 1 refused or rolled back, 2 could not run.",
    )
    parser.add_argument("--db", required=True, help="the database file (required: there is no default)")
    parser.add_argument("--invoice", required=True, help="the order's invoice number, e.g. INV-000144")
    parser.add_argument("--consignee-id", required=True, type=int,
                        help="an existing, active consignee (create it in the app first; its id is in the address of its page, ?id=N)")
    parser.add_argument("--discount-bps", type=int, help="discount for the hand-over in basis points (3000 = 30%%); default: the consignee's own default")
    parser.add_argument("--apply", action="store_true", help="do it (the default is a dry run that writes nothing)")
    args = parser.parse_args(argv)
    set_cli_actor("convert_to_consignment")
    path = Path(args.db)

    # ---- can it run at all (exit 2), then the plan on an in-memory copy (exit 1 when refused)
    try:
        if not path.is_file():
            raise CannotRun(f"database file not found: {path}")
        conn = open_readonly(path)
        try:
            number, name = schema_version(conn)
            if number != head_schema():
                raise CannotRun(f"the database is at schema {number:03d}; start the app once (or run update-rebel) so it is migrated to {head_schema():03d}")
            facts_before = fingerprint(path)
            memory = sqlite3.connect(":memory:", isolation_level=None)
            conn.backup(memory)
            memory.row_factory = sqlite3.Row
            memory.execute("PRAGMA foreign_keys = ON")
        finally:
            conn.close()
    except (CannotRun, sqlite3.Error) as exc:
        if "locked" in str(exc).lower() or "busy" in str(exc).lower():
            out(f"REFUSED: the database is locked ({exc}). Close every program using it (stop-rebel.cmd), then try again. Nothing was changed.")
            return 1
        out(f"CANNOT RUN: {exc}")
        return 2

    out(f"{APP_TITLE} - convert an order to a consignment hand-over " + ("(APPLY)" if args.apply else "(dry run, changes nothing)"))
    out(f"Database : {path}")
    out(f"Schema   : {name}")
    out(f"Size     : {facts_before['size']} bytes, modified {facts_before['mtime']}, sha256 {facts_before['sha256']}")
    out("-" * 60)
    try:
        plan = plan_conversion(memory, args.invoice, args.consignee_id, args.discount_bps)
    except AppError as exc:
        memory.close()
        out(f"REFUSED: {exc}")
        out("Nothing was changed.")
        return 1
    describe_plan(plan, out)
    out("-" * 60)
    try:
        report = perform(memory, args.invoice, args.consignee_id, args.discount_bps, check)
    except (Aborted, AppError) as exc:
        out(f"REFUSED by the rehearsal (nothing was changed): {exc}")
        return 1
    finally:
        memory.close()
    describe_result(report, out, applied=False)

    if not args.apply:
        facts_after = fingerprint(path)
        same = facts_after == facts_before
        out(f"The database file is {'unchanged' if same else 'CHANGED (unexpected!)'}: {facts_after['size']} bytes, sha256 {facts_after['sha256']}.")
        out("Dry run only. To do it for real: stop the app, then run the same command with --apply.")
        return 0 if same else 1

    # ---- apply: the app, the lock, the backup, the conversion
    reason = server_check(path)
    if reason is None:
        reason = lock_problem(path)
    if reason is not None:
        out(f"REFUSED: {reason}. Run stop-rebel.cmd (and close every program using the database), then try again. Nothing was changed.")
        return 1
    try:
        made = backup(path, backups_dir_for(path), prefix="pre-convert-")
    except BackupError as exc:
        out(f"ABORTED: the backup failed ({exc}). Nothing was changed.")
        return 1
    out("")
    out(f"Backup   : {made['path']} ({made['size']} bytes, checked)")

    conn = get_connection(str(absolute_db_path(path)))
    try:
        report = perform(conn, args.invoice, args.consignee_id, args.discount_bps, check)
    except (Aborted, AppError) as exc:
        out(f"ROLLED BACK: {exc}")
        out(f"The database is as it was. The backup stays at {made['path']}.")
        return 1
    finally:
        conn.close()
    out("DONE. The conversion was written in one transaction.")
    describe_result(report, out, applied=True)

    reader = open_readonly(path)
    try:
        number, _ = schema_version(reader)
        results = run_checks(reader, number)
    finally:
        reader.close()
    for item in results:
        out("\n".join(item.render()))
    last, code = final_line(results)
    out(last)
    facts_after = fingerprint(path)
    out(f"Database now: {facts_after['size']} bytes, modified {facts_after['mtime']}, sha256 {facts_after['sha256']}")
    if code != 0:
        out(f"The integrity check after the commit is not OK. Restore {made['path']} (docs/RUNNING.md, section 4) and report this.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
