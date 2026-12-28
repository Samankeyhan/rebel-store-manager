"""python -m tools.server.move --file FILE [--rehearse] [--host rebel]       put the shop's last backup on the server (move-to-server.cmd)
python -m tools.server.move --back [--file FILE | --as-it-was]          back to this laptop (back-to-laptop.cmd)

There, on the PC with the admin key: FILE is the backup that `close-old-laptop.cmd` made on the shop laptop (tools/old_laptop/), which also closed
the app there. It is checked here, sent, and restored on the server with `rebel-restore`, which checks it again, shows it beside the data in use
and asks. The data of this PC is never sent, opened or changed; without FILE it only explains. `--rehearse` does the same the day before, up to
the question, and changes nothing. `data/moved-to-server.json` on the shop laptop keeps a newer version of the app closed (start-rebel.cmd).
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

from tools.server import restore
from tools.server.send_update import HOST
from tools.update_app import steps
from tools.update_app.context import Ctx
from tools.update_app.errors import CannotRun, Refused
from tools.update_app.fsutil import sha256_file
from tools.update_app.steps import failing_lines

BACKUP_NAME = re.compile(r"daily-[0-9-]+\.db")
SHOP_BACKUP = re.compile(r"daily-(\d{4}-\d{2}-\d{2}-\d{6})(-\d+)?\.db")
OLD_MINUTES = 60
WHICH_FILE = """Which backup? This PC's own data is never sent, so the file must be named:

  move-to-server.cmd --file "...\\daily-2026-12-28-133657.db"              move the shop to the server
  move-to-server.cmd --file "...\\daily-2026-12-28-133657.db" --rehearse   the day before: changes nothing

It is the file that close-old-laptop.cmd made on the shop laptop, with its .sha256 beside it (docs\\RUNNING-server.md, section 15)."""
STILL_CLOSED = ("Nothing was changed on the server. The shop laptop stays closed: solve this and run the same again, or open the old app again "
                "with close-old-laptop.cmd --undo.")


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


def show_facts(ctx: Ctx, path: Path) -> dict:
    facts = restore.facts(path)
    for name, value in facts.items():
        ctx.out(f"  {name:<16}{value}")
    return facts


# ---------------------------------------------------------------------- to the server


def checked(ctx: Laptop, file: Path, rehearse: bool) -> list[str]:
    """Is it a whole and healthy backup of the shop? Returns the names to send. Raises Refused."""
    name = SHOP_BACKUP.fullmatch(file.name)
    if file.resolve().is_relative_to(ctx.db.parent):
        raise Refused(f"{file} is this PC's own data, not the shop's. Take the file that came from the shop laptop.")
    if name is None:
        raise Refused(f"{file.name} is not the name of a backup (daily-2026-12-28-133657.db). If it was renamed on the way, give it back its name.")
    if not file.is_file():
        raise Refused(f"There is no file {file}.")
    names, beside = [file.name], file.with_name(file.name + ".sha256")
    if beside.is_file():
        if beside.read_text(encoding="ascii", errors="replace")[:64].lower() != sha256_file(file):
            raise Refused("The file does not match its checksum: it was damaged on the way, or the two files do not belong together. Get both again.")
        names.append(beside.name)
    elif rehearse:
        ctx.out(f"NOTE: there is no {beside.name} beside it. That is enough for a rehearsal, not for the move.")
    else:
        raise Refused(f"There is no {beside.name} beside it. Both files of the folder from the shop laptop are needed.")
    ctx.out("Checking the backup ...")
    code, text = ctx.integrity(file)
    if code != 0:
        raise Refused(f"The integrity check finds problems. Send this to the planning chat:\n{failing_lines(text)}")
    try:
        made = datetime.strptime(name[1], "%Y-%m-%d-%H%M%S")
        minutes = int((ctx.now() - made).total_seconds() // 60)
        ctx.out(f"\nTHE SHOP'S BACKUP. Compare it with what the shop staff entered last:\n  {'Backup made':<16}{made:%Y-%m-%d %H:%M}   ({age(minutes)})")
        show_facts(ctx, file)
    except (sqlite3.Error, ValueError) as exc:
        raise Refused(f"This is not a healthy database of this app ({exc}).") from None
    if minutes > OLD_MINUTES and not rehearse:
        ctx.out("  LOOK: THIS BACKUP IS NOT FROM JUST NOW. What the shop entered after it would be missing on the server.")
    return names


def age(minutes: int) -> str:
    if minutes < -1:
        return "later than the clock of this PC"
    return f"{max(minutes, 0)} minutes ago" if minutes < 120 else f"{minutes // 60} hours ago" if minutes < 2880 else f"{minutes // 1440} days ago"


def move(ctx: Laptop, host: str, file: Path, rehearse: bool) -> int:
    say, started = ctx.out, time.monotonic()
    ssh, scp = ctx.program("ssh"), ctx.program("scp")
    try:
        names = checked(ctx, file, rehearse)
        users = restore.facts(file)["Users"]
        say(f"\nSending it to {host} (it asks for the passphrase of your key, and once more for the next step) ...")
        if ctx.run([scp, "-C", *names, f"{host}:"], cwd=str(file.parent)).returncode != 0:
            raise CannotRun("the file did not reach the server. Check the internet")
        say("\nOn the server ...")
        command = f"trap 'rm -f {' '.join(names)}' EXIT; sudo rebel-restore {'--check ' if rehearse else ''}{file.name}"
        code = ctx.run([ssh, "-t", host, command]).returncode
        if code == 1 and not rehearse:
            raise Refused("THE DATA WAS NOT MOVED (the reason is above).")
    except (Refused, CannotRun) as exc:
        raise type(exc)(f"{exc}\n{'Nothing was changed.' if rehearse else STILL_CLOSED}") from None
    seconds = int(time.monotonic() - started)
    took = f"{seconds // 60} min {seconds % 60} s"
    if rehearse:
        say(f"\nREHEARSED in {took}. Nothing was changed." if code == 0 else "\nTHE REHEARSAL FAILED, see above. Nothing was changed.")
        return min(code, 2)
    if code == 2:
        say("\nTHE DATA WAS NOT MOVED (the reason is above), and the app on the server may not run. Send the text above to the planning chat.\n"
            "The shop laptop stays closed; to work there again meanwhile: close-old-laptop.cmd --undo.")
        return 2
    if code != 0:  # it may have gone through
        say(f"\nThe connection broke, or the server went down. A restore that had started goes on by itself. Look: ssh -t {host} sudo rebel-status\n"
            "and open the app on the server. If the data is there, all is done. If not, run the same again. The shop laptop stays closed.")
        return 2
    say(f"\nMOVED in {took}. From now on everybody works on the server.")
    if not users:
        say(f"This data has no users yet, so nobody can log in. For each «مدیر»: ssh -t {host} sudo rebel-users create\n"
            "A «بازدیدکننده» is made by a «مدیر» afterwards, on the users screen of the app.")
    return 0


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
    mode.add_argument("--rehearse", action="store_true", help="the day before: everything up to the restore; nothing is changed")
    mode.add_argument("--back", action="store_true", help="back to this laptop (back-to-laptop.cmd)")
    parser.add_argument("--file", type=Path, help="the backup from the shop laptop; with --back: this one instead of the server's")
    parser.add_argument("--as-it-was", action="store_true", help="with --back: the data this laptop had at the move")
    parser.add_argument("--accept-problems", action="store_true", help="with --back: also when the integrity check finds problems")
    parser.add_argument("--port", type=int, default=8000, help="with --back: first port to try when the app starts (default 8000)")
    parser.add_argument("--no-browser", action="store_true", help="with --back: do not open the browser")
    args = parser.parse_args(argv)
    if args.as_it_was and (args.file or not args.back):
        parser.error("--as-it-was goes with --back, without --file")
    ctx = ctx or Laptop()
    ctx.port, ctx.no_browser = args.port, args.no_browser
    try:
        if not HOST.fullmatch(args.host):
            raise Refused(f"{args.host} is not the name of a server.")
        file = args.file.resolve() if args.file else None
        if not args.back and file is None:
            raise Refused(WHICH_FILE)
        steps.refuse_if_unfinished(ctx)
        if args.back:
            steps.check_database_choice(ctx)
            return back(ctx, args.host, file, args.as_it_was, args.accept_problems)
        return move(ctx, args.host, file, args.rehearse)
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
