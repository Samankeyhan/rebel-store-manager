"""python -m tools.server.move [--host rebel] [--rehearse]            move the shop's data from this laptop to the server (move-to-server.cmd)
python -m tools.server.move --back [--file FILE | --as-it-was]     back to this laptop (back-to-laptop.cmd)

There: closes the app here, checks the database, makes a last checked backup, sends it, and restores it on the server with `rebel-restore`,
which checks it again and asks. From then on `data/moved-to-server.json` keeps the app closed here (start-rebel.cmd), so that nobody enters
anything in the old place. `--rehearse` does the same the day before without closing or changing anything, here or there.
Back: `rebel-close` closes the app on the server and sends its last backup, which takes the same way in as on the server (restore.py): tried
out on a copy first, and the database that was here is kept in `data/backups/before-restore`. Without the server: `--file` with a copy that
pull-backups.cmd brought, or `--as-it-was` with the data of the moment of the move.
Exit codes: 0 done, 1 refused or cancelled, 2 could not be done or the connection broke."""

import argparse
import io
import json
import re
import shutil
import sqlite3
import sys
import tarfile
import time
from datetime import datetime
from pathlib import Path

from db.errors import BackupError
from tools.server import restore
from tools.server.backup import write
from tools.server.send_update import HOST
from tools.update_app import steps
from tools.update_app.context import Ctx
from tools.update_app.errors import CannotRun, Refused
from tools.update_app.fsutil import sha256_file
from tools.update_app.steps import failing_lines

SENT = Path("backups") / "move-to-server"
REHEARSAL = Path("restore-test") / "move-rehearsal"
KEEP = 10
BACKUP_NAME = re.compile(r"daily-[0-9-]+\.db")
OPEN_HERE = "The app on this laptop is closed; nothing in its data was changed. start-rebel.cmd opens it again."


class Laptop(Ctx):
    coming_back = True  # start_app() is to leave the app open (context.py)

    def sync(self) -> None:
        pass  # Windows has no such thing; every file here was flushed when it was written

    def stop_app(self) -> int:
        """0 also when it did not run. Refused when something else has the database, as before an update."""
        info = self.app_info()
        if info is not None and self.image_of(info["pid"]) is not None:
            if not self.app_is_ours(info) or super().stop_app() != 0:
                raise Refused("The app could not be stopped (see above). Close it by hand, then run this again.")
        elif info is not None:
            self.remove_pid_file()
        problem = self.other_server() or self.db_lock_problem()
        if problem:
            raise Refused(f"{problem}. Close it, then run this again.")
        return 0

    def program(self, name: str) -> str:
        found = self.which(name)
        if found is None:
            raise CannotRun("Windows has no SSH. Settings > System > Optional features > OpenSSH Client.")
        return found

    def confirmed(self, question: str, word: str) -> bool:
        self.out(f"{question} Type {word} to continue; anything else cancels.")
        try:
            return self.ask("> ").strip().lstrip(chr(0xFEFF)).strip() == word
        except (EOFError, KeyboardInterrupt):
            return False


def read_marker(ctx: Ctx) -> dict | None:
    try:
        found = json.loads(ctx.moved.read_text(encoding="utf-8"))
        return found if isinstance(found, dict) else {}
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {}


def write_marker(ctx: Ctx, state: str, host: str, backup: str) -> None:
    write(ctx.moved, json.dumps({"state": state, "at": f"{ctx.now():%Y-%m-%d %H:%M}", "host": host, "backup": backup}, indent=1) + "\n")


def show_facts(ctx: Ctx, path: Path) -> dict:
    facts = restore.facts(path)
    for name, value in facts.items():
        ctx.out(f"  {name:<16}{value}")
    return facts


# ---------------------------------------------------------------------- to the server


def move(ctx: Laptop, host: str, rehearse: bool) -> int:
    say, started = ctx.out, time.monotonic()
    ssh, scp = ctx.program("ssh"), ctx.program("scp")
    earlier = read_marker(ctx)
    if earlier is not None and earlier.get("state") != "started":
        raise Refused(f"The data was already moved to the server ({earlier.get('at', '?')}). What is on this laptop is OLD and must not replace it.\n"
                      "To go back to this laptop: back-to-laptop.cmd")
    if not rehearse and not ctx.confirmed("MOVE THE SHOP TO THE SERVER. The app on this laptop closes now. Is anyone entering data?", "MOVE"):
        raise Refused("Cancelled. Nothing was changed.")
    folder = ctx.db.parent / (REHEARSAL if rehearse else SENT)
    try:
        if not rehearse:
            ctx.stop_app()
        say("Checking the database ...")
        code, text = ctx.integrity(ctx.db)
        if code != 0:
            raise Refused(f"The integrity check finds problems. Send this to the planning chat:\n{failing_lines(text)}")
        try:
            path = Path(ctx.make_backup(folder, KEEP)["path"])
        except (BackupError, OSError) as exc:
            raise CannotRun(f"the backup failed ({exc})") from None
        write(path.with_name(path.name + ".sha256"), f"{sha256_file(path)}  {path.name}\n")
        say(f"OK. {'A' if rehearse else 'The last'} backup: {path} ({path.stat().st_size / 1e6:.1f} MB)")
        facts = show_facts(ctx, path)
        say(f"\nSending it to {host} (it asks for the passphrase of your key, and once more for the next step) ...")
        names = [path.name, path.name + ".sha256"]
        if ctx.run([scp, "-C", *names, f"{host}:"], cwd=str(path.parent)).returncode != 0:
            raise CannotRun("the file did not reach the server. Nothing was changed there. Check the internet and run this again")
        if not rehearse:
            write_marker(ctx, "started", host, path.name)
        say("\nOn the server ...")
        command = f"trap 'rm -f {' '.join(names)}' EXIT; sudo rebel-restore {'--check ' if rehearse else ''}{path.name}"
        code = ctx.run([ssh, "-t", host, command]).returncode
        took = f"{int(time.monotonic() - started) // 60} min {int(time.monotonic() - started) % 60} s"
        if rehearse:
            say(f"\nREHEARSED in {took}. Nothing was changed." if code == 0 else "\nTHE REHEARSAL FAILED, see above. Nothing was changed.")
            return min(code, 2)
        if code not in (0, 1, 2):
            # It may have gone through: the marker stays, so the app here stays closed until somebody has looked.
            say(f"\nThe connection broke, or the server went down. A restore that had started goes on by itself. Look: ssh -t {host} sudo rebel-status\n"
                "and open the app on the server. If your data is there, all is done. If not, run move-to-server.cmd again.")
            return 2
        if code != 0:
            ctx.moved.unlink(missing_ok=True)
            raise Refused("THE DATA WAS NOT MOVED (the reason is above).")
        write_marker(ctx, "done", host, path.name)
        say(f"\nMOVED in {took}. From now on everybody works on the server; start-rebel.cmd no longer opens the app here.\n"
            "Compare the figures there with those you wrote down. To go back: back-to-laptop.cmd")
        if not facts["Users"]:
            say(f"This data has no users yet, so nobody can log in. Make the first one: ssh -t {host} sudo rebel-users create")
        return 0
    except (Refused, CannotRun) as exc:
        raise exc if rehearse else type(exc)(f"{exc}\n{OPEN_HERE}") from None
    finally:
        if rehearse:
            shutil.rmtree(folder, ignore_errors=True)


# ---------------------------------------------------------------------- and back


def fetch(ctx: Laptop, host: str) -> tuple[bytes, str]:
    """Closes the app on the server and returns its last backup and the checksum that came with it."""
    newest = max(path.name for path in (ctx.root / "migrations").glob("[0-9][0-9][0-9]_*.sql"))
    ctx.out("On the server (it asks for the passphrase of your key) ...")
    reopen = f"To open the app on the server again: ssh -t {host} sudo rebel-close --open"
    result = ctx.run([ctx.program("ssh"), "-C", host, f"sudo rebel-close --send {newest}"], stdout=-1)
    if result.returncode == 1:
        raise Refused("The server refused (the reason is above).")
    if result.returncode != 0:
        raise CannotRun(f"the last backup of the server did not arrive. The app there may be closed now. Run this again.\n{reopen}")
    try:
        with tarfile.open(fileobj=io.BytesIO(result.stdout)) as tar:
            found = {member.name: tar.extractfile(member).read() for member in tar.getmembers() if member.isfile()}
        (name,) = (name for name in found if BACKUP_NAME.fullmatch(name))
        return found[name], found[name + ".sha256"].decode("ascii")[:64]
    except (tarfile.TarError, ValueError, KeyError) as exc:
        raise CannotRun(f"what the server sent is not whole ({type(exc).__name__}). Run this again.\n{reopen}") from None


def back(ctx: Laptop, host: str, file: Path | None, as_it_was: bool, accept_problems: bool) -> int:
    say, marker = ctx.out, read_marker(ctx)
    from_server = file is None and not as_it_was
    if as_it_was:
        if marker is None:
            raise Refused("The data of this laptop was not moved. Just double-click start-rebel.cmd.")
        say(f"The data of this laptop, from before the move ({marker.get('at', '?')}):")
        show_facts(ctx, ctx.db)
        if not ctx.confirmed("WHAT WAS ENTERED ON THE SERVER SINCE THEN IS NOT IN IT.", "BACK"):
            raise Refused("Cancelled. Nothing was changed.")
        ctx.stop_app()
        ctx.moved.unlink()
        say(f"If the server can be reached, close the app there, so that nobody enters anything: ssh -t {host} sudo rebel-close")
        return 1 if ctx.start_app() != 0 else 0

    if from_server:
        if not ctx.confirmed("BACK TO THIS LAPTOP. The app on the server closes now, and its data comes here. Is anyone entering data?", "BACK"):
            raise Refused("Cancelled. Nothing was changed.")
        ctx.stop_app()
        data, digest = fetch(ctx, host)
    else:
        if not file.is_file():
            raise Refused(f"There is no file {file}.")
        beside = file.with_name(file.name + ".sha256")
        data, digest = file.read_bytes(), beside.read_text(encoding="ascii")[:64] if beside.is_file() else None
        if digest is None:
            say(f"NOTE: there is no {beside.name} beside it, so only the file itself is checked.")
    reopen = f"The app on the server is closed. To open it again: ssh -t {host} sudo rebel-close --open" if from_server else ""
    try:
        say("Trying the backup out on a copy ...")
        restore.check(ctx, io.BytesIO(data), digest, accept_problems)
        if not from_server:
            if not ctx.confirmed("\nThis replaces all data of the app on this laptop. What was entered after the last change above is not in it.", "BACK"):
                raise Refused("Cancelled.")
            ctx.stop_app()
        if restore.apply(ctx) != 0:
            if marker is not None:
                ctx.stop_app()  # it runs with the old data again, which nobody may work with
            raise CannotRun("the app does not start with this backup (see above). Send this to the planning chat")
    except (Refused, CannotRun) as exc:
        raise type(exc)(f"{exc}\nThe data of this laptop is still the old one. {reopen}") from None
    finally:
        shutil.rmtree(restore.folder_of(ctx), ignore_errors=True)  # it holds a copy of the data
    ctx.moved.unlink(missing_ok=True)
    say("BACK ON THIS LAPTOP. Everybody works here again" + ("; the app on the server is closed." if from_server else f". If the server can be reached, close the app there: ssh -t {host} sudo rebel-close"))
    return 0


def main(argv: list[str] | None = None, ctx: Laptop | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(prog="python -m tools.server.move", description="Move the shop's data to the server, or back to this laptop.")
    parser.add_argument("--host", default="rebel", help="the server's short name in the SSH settings (default: rebel)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--rehearse", action="store_true", help="the day before: everything up to the restore; nothing is closed or changed")
    mode.add_argument("--back", action="store_true", help="back to this laptop (back-to-laptop.cmd)")
    parser.add_argument("--file", type=Path, help="with --back: this backup instead of the one of the server")
    parser.add_argument("--as-it-was", action="store_true", help="with --back: the data this laptop had at the move")
    parser.add_argument("--accept-problems", action="store_true", help="with --back: also when the integrity check finds problems")
    parser.add_argument("--port", type=int, default=8000, help="with --back: first port to try when the app starts (default 8000)")
    parser.add_argument("--no-browser", action="store_true", help="with --back: do not open the browser")
    args = parser.parse_args(argv)
    if (args.file or args.as_it_was) and not args.back or (args.file and args.as_it_was):
        parser.error("--file or --as-it-was, and only with --back")
    ctx = ctx or Laptop()
    ctx.port, ctx.no_browser = args.port, args.no_browser
    try:
        if not HOST.fullmatch(args.host):
            raise Refused(f"{args.host} is not the name of a server.")
        steps.check_database_choice(ctx)
        steps.refuse_if_unfinished(ctx)
        if args.back:
            return back(ctx, args.host, args.file.resolve() if args.file else None, args.as_it_was, args.accept_problems)
        return move(ctx, args.host, args.rehearse)
    except Refused as exc:
        ctx.out(str(exc))
        return 1
    except KeyboardInterrupt:
        ctx.out("\nStopped. Run the same again to go on.")
        return 2
    except (CannotRun, OSError, sqlite3.Error) as exc:
        ctx.out(f"FAILED: {exc}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
