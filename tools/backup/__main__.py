"""python -m tools.backup [--db FILE]   make a backup now, whether the app runs or not

The same verified daily backup the app makes (db/backup.py), straight from the database file: no login and no server.
Without `--db` it is the database the app uses ($REBEL_DB, else data/shop.db); the file is always printed.
Exit codes: 0 done, 1 the backup failed (nothing older was deleted), 2 no such database."""

import argparse
import sys
from pathlib import Path
from typing import Callable

from db.backup import make_backup
from db.errors import BackupError
from tools.run_app.__main__ import Ctx, StartError, choose_database


def database(explicit: str | None) -> Path:
    """The database a command-line tool works on: `--db`, or the one the app uses. It must exist (StartError)."""
    if explicit:
        path = Path(explicit).resolve()
        missing = not path.is_file()
    else:
        path, missing = choose_database(Ctx())
    if missing:
        raise StartError(f"There is no database at {path}. Start the app once first (start-rebel.cmd).")
    return path


def main(argv: list[str] | None = None, out: Callable[[str], None] = print) -> int:
    parser = argparse.ArgumentParser(prog="python -m tools.backup", description="Make a backup of the database now.")
    parser.add_argument("--db", help="the database file (default: the one the app uses)")
    args = parser.parse_args(argv)
    try:
        path = database(args.db)
    except StartError as exc:
        out(str(exc))
        return exc.code
    out(f"Database : {path}")
    try:
        made = make_backup(path)
    except BackupError as exc:
        out(f"FAILED: {exc}. No older backup was deleted.")
        return 1
    out(f"Backup   : {made['path']} ({made['size']} bytes, checked)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
