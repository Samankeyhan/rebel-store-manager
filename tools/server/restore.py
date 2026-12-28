"""python -m tools.server.restore --check [--sha256 X] [--accept-problems] < FILE    try a backup out, on a copy; the app keeps running
python -m tools.server.restore --apply                                            put the copy that was tried in place of the database
`rebel-restore` (server/files/rebel-restore) is the command people use. Everything that can go wrong with a backup goes wrong in --check:
is it whole, is it ours, is it not newer than this version; then the missing migrations and the integrity check run on the copy. --apply only
stops the app, swaps the files and starts it again. The database that was in use is never deleted: `data/backups/before-restore/`.
Exit codes: 0 done, 1 refused or put back (nothing changed), 2 the app does not run with either database, or it could not run."""

import argparse
import json
import os
import shutil
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tools.server.update import ServerCtx
from tools.update_app import steps
from tools.update_app.errors import CannotRun, Refused
from tools.update_app.fsutil import sha256_file, sqlite_copy
from tools.update_app.steps import failing_lines

TRIAL = Path("restore-test") / "incoming"  # git ignores it: what a power cut leaves there does not stop the next update
READY = "ready.json"
KEPT = Path("backups") / "before-restore"
TEHRAN = timezone(timedelta(hours=3, minutes=30))
BESIDE = ("-journal", "-wal", "-shm")


def facts(path: Path) -> dict:
    """What lets a person recognise a database: how many orders, the newest invoice, the last change. Raises sqlite3.Error."""
    with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as conn:
        orders = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        invoice = conn.execute("SELECT invoice_number FROM orders WHERE invoice_number IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()
        last = conn.execute("SELECT MAX(ts) FROM audit_log").fetchone()[0]
        schema = conn.execute("SELECT MAX(filename) FROM schema_migrations").fetchone()[0]
        with_users = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'users'").fetchone()
        users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] if with_users else 0
    when = datetime.strptime(last[:19].replace("T", " "), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc) if last else None
    return {
        "Orders": orders,
        "Newest invoice": invoice[0] if invoice else "-",
        "Users": users,
        "Last change": f"{when.astimezone(TEHRAN):%Y-%m-%d %H:%M}" if when else "-",
        "Schema": schema,
    }


def folder_of(ctx: ServerCtx) -> Path:
    return ctx.db.parent / TRIAL


def check(ctx: ServerCtx, source, expected_sha: str | None, accept_problems: bool) -> int:
    folder = folder_of(ctx)
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(mode=0o700, parents=True)
    received, incoming = folder / "received.db", folder / "shop.db"
    with open(received, "wb") as handle:
        shutil.copyfileobj(source, handle)
    if expected_sha and sha256_file(received) != expected_sha.lower():
        raise Refused("The file does not match its checksum: it is damaged. Take another backup.")
    try:
        sqlite_copy(received, incoming)
        applied = _migrations(incoming)
        facts(incoming)
    except (OSError, sqlite3.Error) as exc:
        raise Refused(f"This is not a healthy database of this app ({exc}). Take another backup.") from None
    known = {path.name for path in (ctx.root / "migrations").glob("[0-9]*.sql")}
    if applied - known:
        raise Refused(f"This backup comes from a newer version of the app (it knows {max(applied)}). Update the server first, then restore.")
    code, text = ctx.migrate(incoming)
    if code != 0:
        raise Refused(f"The backup could not be brought to this version: {text.strip()[-400:]}")
    news = sorted(_migrations(incoming) - applied)
    if news:
        ctx.out(f"The backup is of an older version; brought up to date: {', '.join(news)}")
    code, text = ctx.integrity(incoming)
    if code != 0:
        ctx.out(f"The integrity check finds problems in this backup:\n{failing_lines(text)}")
        if not accept_problems:
            raise Refused("Take an older backup, or repeat with --accept-problems when there is no better one.")
    try:
        now = facts(ctx.db)
    except (OSError, sqlite3.Error):
        now = {}
    ctx.out(f"\n{'':<16}{'This backup':<24}In use now")
    new = facts(incoming)
    for name, value in new.items():
        ctx.out(f"{name:<16}{value!s:<24}{now.get(name, 'cannot be read')}")
    if now.get("Orders") and now["Last change"] > new["Last change"]:  # without orders it was only tried out, before move day
        ctx.out("LOOK: the data in use was changed AFTER this backup. What was entered since then is not in it.")
    received.unlink()
    (folder / READY).write_text(json.dumps({"sha256": sha256_file(incoming), "was_healthy": bool(now)}), encoding="utf-8")
    return 0


def _migrations(path: Path) -> set[str]:
    with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as conn:
        return {row[0] for row in conn.execute("SELECT filename FROM schema_migrations")}


def set_aside(ctx: ServerCtx, moment: str) -> Path | None:
    """A second name for the database in use, so that it is never gone; the files SQLite left beside it would spoil the new one."""
    if not ctx.db.exists():
        return None
    try:
        with closing(sqlite3.connect(ctx.db, timeout=5)) as conn:  # the app was cut off: SQLite finishes what was left
            conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()
    except sqlite3.Error:
        pass
    kept = ctx.db.parent / KEPT / f"shop-{moment}.db"
    kept.parent.mkdir(parents=True, exist_ok=True)
    os.link(ctx.db, kept)
    for suffix in BESIDE:
        left = ctx.db.with_name(ctx.db.name + suffix)
        if left.exists():
            os.replace(left, kept.with_name(kept.name + suffix))
    return kept


def apply(ctx: ServerCtx) -> int:
    folder = folder_of(ctx)
    incoming = folder / "shop.db"
    try:
        ready = json.loads((folder / READY).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise Refused("No backup was tried out. Use: sudo rebel-restore FILE") from None
    if sha256_file(incoming) != ready["sha256"]:
        raise Refused("The copy that was tried out has changed since. Start again.")
    steps.refuse_if_unfinished(ctx)
    if ctx.stop_app() != 0:
        raise CannotRun("the app could not be stopped. Nothing was changed.")
    kept = set_aside(ctx, steps.moment_of(ctx))
    with open(incoming, "r+b") as handle:
        os.fsync(handle.fileno())
    os.replace(incoming, ctx.db)  # one step: at every moment there is a whole database under this name
    ctx.sync()
    if kept:
        ctx.out(f"The database that was in use is kept: {kept}")
    if ctx.start_app() == 0:
        ctx.out("RESTORED. The app runs with the backup.")
        return 0
    if kept and ready["was_healthy"]:
        ctx.out("Putting the earlier database back ...")
        for suffix in BESIDE:
            ctx.db.with_name(ctx.db.name + suffix).unlink(missing_ok=True)
        os.replace(kept, ctx.db)
        if ctx.start_app() == 0:
            ctx.out("NOT RESTORED: the app does not start with this backup. It runs with the database from before.")
            return 1
    ctx.out("THE APP DOES NOT RUN. Send this text to the planning chat.")
    return 2


def main(argv: list[str] | None = None, ctx: ServerCtx | None = None, source=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(prog="python -m tools.server.restore", description="Restore a backup (use rebel-restore).")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--apply", action="store_true")
    parser.add_argument("--sha256")
    parser.add_argument("--accept-problems", action="store_true")
    args = parser.parse_args(argv)
    ctx = ctx or ServerCtx()
    code = 2
    try:
        if ctx.env.get("REBEL_DB") and Path(ctx.env["REBEL_DB"]).resolve() != ctx.db:
            raise Refused(f"REBEL_DB is not {ctx.db}.")
        code = check(ctx, source or sys.stdin.buffer, args.sha256, args.accept_problems) if args.check else apply(ctx)
    except Refused as exc:
        ctx.out(f"{exc}\nNothing was changed.")
        code = 1
    except (CannotRun, OSError) as exc:
        ctx.out(f"It could not run: {exc}")
    finally:
        if args.apply or code != 0:
            shutil.rmtree(folder_of(ctx), ignore_errors=True)  # it holds a copy of the data
        ctx.sync()
    return code


if __name__ == "__main__":
    sys.exit(main())
