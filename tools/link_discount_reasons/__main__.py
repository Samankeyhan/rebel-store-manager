"""python -m tools.link_discount_reasons --db FILE [--apply]

Links the old typed discount reasons to their preset, once, with the mapping the owner approved (db/discount_reason_link.py;
accounting-rules section 7). The typed text stays; no amount changes. `--db` is required (there is no default database).
A DRY RUN is the default: it rehearses everything, integrity checks included, on an in-memory copy of the file and prints each
line it would change; the file is not written. `--apply` first refuses while the app runs on that database or the file is
locked, then makes its own verified backup (`pre-link-reasons-<time>.db`, next to the other backups), then links in ONE audited
transaction: if any other value of an order or a line, the profit and loss or the total of the discounts differs, or an
integrity check fails, everything is rolled back. A second run is refused.
Exit codes: 0 done, or a dry run that would work; 1 refused, aborted or rolled back (the database is as it was); 2 could not run."""

import argparse
import sqlite3
import sys
from collections import Counter
from pathlib import Path

from config.store_info import APP_TITLE
from db.audit import set_cli_actor
from db.backup import absolute_db_path, backups_dir_for, make_backup
from db.connection import get_connection, transaction
from db.discount_reason_link import link_discount_reasons, plan_link, rows_but_the_link
from db.discount_report import get_discount_report
from db.errors import AppError, BackupError
from db.reports import get_profit_and_loss
from tools.convert_to_consignment.__main__ import Aborted, money, verify
from tools.go_live_reset.__main__ import _utf8_output, head_schema, lock_problem, server_running
from tools.integrity_check.checks import run_checks
from tools.integrity_check.readonly import fingerprint, open_readonly, schema_version
from tools.integrity_check.report import CannotRun, final_line

TOTALS = ("line_amount", "order_amount", "total", "order_count", "consignment_price_cut")


def perform(conn: sqlite3.Connection, check=verify) -> dict:
    """Link, and prove in the SAME transaction that nothing but the link changed and the integrity checks are clean.
    Raises AppError for a refusal and `Aborted` (everything rolled back) when a proof fails."""
    with transaction(conn):
        rows, pnl, report = rows_but_the_link(conn), get_profit_and_loss(conn), get_discount_report(conn)
        plan = link_discount_reasons(conn)
        after = get_discount_report(conn)
        if rows_but_the_link(conn) != rows:
            raise Aborted("a value other than the linked reason changed")
        if get_profit_and_loss(conn) != pnl or any(after[key] != report[key] for key in TOTALS):
            raise Aborted("the profit and loss or the total of the discounts changed")
        problems, statuses = check(conn)
        if problems:
            raise Aborted("the integrity check failed after linking: " + " | ".join(problems[:3]))
    return {"plan": plan, "before": report, "after": after, "net_profit": pnl["net_profit"], "statuses": statuses}


def describe_plan(plan: dict, out) -> None:
    out(f"Lines to link  : {len(plan['changes'])}")
    out(f"  {'line':>6}  {'invoice':<10}  {'day':<10}  {'status':<9}  {'discount (Rial)':>15}  typed reason -> preset")
    for c in plan["changes"]:
        out(f"  {c['item_id']:>6}  {c['invoice_number'] or '-':<10}  {c['day']:<10}  {c['status']:<9}  {c['discount_amount']:>15}  "
            f"\"{c['text']}\" -> «{c['reason']}»")
    out("By typed reason:")
    for (text, reason), lines in Counter((c["text"], c["reason"]) for c in plan["changes"]).most_common():
        out(f"  {lines:>4}  \"{text}\" -> «{reason}»")
    if plan["left"]:
        out("Typed reasons that are NOT linked (left as they are):")
        for item in plan["left"]:
            out(f"  {item['lines']:>4}  \"{item['text']}\"")


def describe_result(report: dict, out, applied: bool) -> None:
    out(f"{'Written' if applied else 'Rehearsed'}: {len(report['plan']['changes'])} lines linked; every typed text is still in its row.")
    out("Discounts report by preset, all time, before -> after (Rial):")
    before = {r["reason_id"]: r["total"] for r in report["before"]["reasons"] if r["reason_id"] is not None}
    for row in report["after"]["reasons"]:
        if row["reason_id"] is not None:
            out(f"  «{row['name']}»: {before.get(row['reason_id'], 0)} -> {row['total']}")
    out(f"Unchanged: total discounts {money(report['after']['total'])}, net profit {money(report['net_profit'])}, "
        "and every other value of every order and line.")
    out("Integrity checks (inside the same transaction): " + ", ".join(f"{k}={v}" for k, v in report["statuses"].items()))


def main(argv=None, *, out=print, server_check=server_running, backup=make_backup, check=verify) -> int:
    _utf8_output()
    parser = argparse.ArgumentParser(
        prog="python -m tools.link_discount_reasons",
        description="Link the old typed discount reasons to their preset, once. Default is a dry run. "
                    "Exit 0 done, 1 refused or rolled back, 2 could not run.",
    )
    parser.add_argument("--db", required=True, help="the database file (required: there is no default)")
    parser.add_argument("--apply", action="store_true", help="do it (the default is a dry run that writes nothing)")
    args = parser.parse_args(argv)
    set_cli_actor("link_discount_reasons")
    path = Path(args.db)

    # ---- can it run at all (exit 2), then the plan and the rehearsal on an in-memory copy (exit 1 when refused)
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

    out(f"{APP_TITLE} - link the old discount reasons to the presets " + ("(APPLY)" if args.apply else "(dry run, changes nothing)"))
    out(f"Database : {path}")
    out(f"Schema   : {name}")
    out(f"Size     : {facts_before['size']} bytes, modified {facts_before['mtime']}, sha256 {facts_before['sha256']}")
    out("-" * 60)
    try:
        describe_plan(plan_link(memory), out)
        out("-" * 60)
        report = perform(memory, check)
    except AppError as exc:
        out(f"REFUSED: {exc}. Nothing was changed.")
        return 1
    except Aborted as exc:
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

    # ---- apply: the app, the lock, the backup, the links
    reason = server_check(path)
    if reason is None:
        reason = lock_problem(path)
    if reason is not None:
        out(f"REFUSED: {reason}. Run stop-rebel.cmd (and close every program using the database), then try again. Nothing was changed.")
        return 1
    try:
        made = backup(path, backups_dir_for(path), prefix="pre-link-reasons-")
    except BackupError as exc:
        out(f"ABORTED: the backup failed ({exc}). Nothing was changed.")
        return 1
    out("")
    out(f"Backup   : {made['path']} ({made['size']} bytes, checked)")

    conn = get_connection(str(absolute_db_path(path)))
    try:
        report = perform(conn, check)
    except (Aborted, AppError) as exc:
        out(f"ROLLED BACK: {exc}")
        out(f"The database is as it was. The backup stays at {made['path']}.")
        return 1
    finally:
        conn.close()
    out("DONE. The links were written in one transaction.")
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
