"""python -m tools.server.backup [--db FILE] [--folder DIR]   (rebel-backup, every 6 hours)

A checked copy of the database for the computers that keep it outside the server: `daily-<moment>.db` (db/backup.py makes and checks it,
as for the app's own daily backups), beside it `<name>.sha256`, and `status.json` for rebel-watch and rebel-status. The integrity check
runs on the copy; what it finds is written down, and the copy is kept either way: it may be the best there is.
Exit codes: 0 done, 1 done but the integrity check found problems, 2 no backup was made (nothing older was deleted)."""

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from db.backup import list_backups, make_backup
from db.connection import PROJECT_ROOT
from db.errors import BackupError
from tools.update_app.context import Ctx
from tools.update_app.fsutil import sha256_file

FOLDER = Path("/srv/rebel-backups/database")
KEEP = 120  # 30 days
STATUS = "status.json"


def write(path: Path, text: str) -> None:
    """All or nothing, also when the power goes."""
    temp = path.with_name(path.name + ".new")
    with open(temp, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp, path)


def back_up(ctx: Ctx, db: Path, folder: Path, keep: int = KEEP) -> dict:
    """Makes one backup and returns what status.json says. Raises BackupError or OSError."""
    made = make_backup(db, backups_dir=folder, keep=keep)
    path = Path(made["path"])
    digest = sha256_file(path)
    with open(path, "r+b") as handle:
        os.fsync(handle.fileno())
    write(path.with_name(path.name + ".sha256"), f"{digest}  {path.name}\n")
    kept = {item["name"] for item in list_backups(folder)}
    for old in folder.glob("daily-*.db.sha256"):
        if old.name.removesuffix(".sha256") not in kept:
            old.unlink(missing_ok=True)
    code, _ = ctx.integrity(path)
    return {"ok": True, "name": path.name, "size": made["size"], "sha256": digest, "check": code, "kept": made["kept"]}


def main(argv: list[str] | None = None, ctx: Ctx | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tools.server.backup", description="Make a checked backup for outside the server.")
    parser.add_argument("--db", type=Path, help="the database (default: $REBEL_DB)")
    parser.add_argument("--folder", type=Path, default=FOLDER)
    args = parser.parse_args(argv)
    ctx = ctx or Ctx(root=PROJECT_ROOT)
    db = args.db or Path(ctx.env.get("REBEL_DB") or "")
    now = {"at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    if not db.is_file():
        ctx.out(f"There is no database at {db}. Say which one with --db.")
        return 2
    started = time.monotonic()
    try:
        status = back_up(ctx, db, args.folder)
    except (BackupError, OSError) as exc:
        reason = getattr(exc, "reason", None) or "unknown"
        ctx.out(f"FAILED: {exc}. No older backup was deleted.")
        try:
            write(args.folder / STATUS, json.dumps({**now, "ok": False, "reason": reason}, indent=1) + "\n")
        except OSError:
            pass  # rebel-watch then sees that the newest backup is too old
        return 2
    write(args.folder / STATUS, json.dumps({**now, **status}, indent=1) + "\n")
    ctx.out(f"Backup {status['name']} ({status['size']} bytes, {status['kept']} kept, {time.monotonic() - started:.1f} s)")
    if status["check"] != 0:
        ctx.out("WARNING: the backup was made, but the integrity check finds problems in the data. See them with: sudo rebel-status --check")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
