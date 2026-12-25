"""python -m tools.users [--db FILE] [create | password | unlock | list]   (users-rebel.cmd opens the menu)

The way in when nobody can log in: the first «مدیر» of a new install, a forgotten password, a lock after too many wrong tries.
It works on the database file itself, so it needs no login and it works while the app runs; who can start it already has the file.
There is no default password. A password is typed hidden and twice; it is never an argument, never printed and never logged.
Without `--db` it is the database the app uses ($REBEL_DB, else data/shop.db); the file is always printed.
What it writes is in the audit log as `cli:users`. Exit codes: 0 done, 1 refused or cancelled, 2 no usable database."""

import argparse
import getpass
import sqlite3
import sys
from dataclasses import dataclass
from typing import Callable

from db import sessions, users
from db.audit import set_cli_actor
from db.connection import get_connection
from db.errors import AppError, ErrorCode
from db.passwords import MIN_LENGTH, check_new_password
from tools.backup.__main__ import database
from tools.run_app.__main__ import StartError

ROLE_NAMES = {users.MANAGER: "manager", users.VIEWER: "viewer (reads only)"}
TRIES = 3


@dataclass
class Terminal:
    """What the tool says and asks; tests pass fakes."""

    out: Callable[[str], None] = print
    ask: Callable[[str], str] = input
    ask_hidden: Callable[[str], str] = getpass.getpass


class Cancelled(Exception):
    pass


def _ask(terminal: Terminal, question: str) -> str:
    answer = terminal.ask(question).strip()
    if not answer:
        raise Cancelled
    return answer


def _new_password(terminal: Terminal, username: str) -> str:
    terminal.out(f"Choose a password of at least {MIN_LENGTH} characters. Nothing shows while you type.")
    for _ in range(TRIES):
        password = terminal.ask_hidden("Password: ")
        if not password:
            raise Cancelled
        try:
            check_new_password(password, username)
        except AppError as exc:
            terminal.out(f"{exc}. Try again.")
            continue
        if terminal.ask_hidden("The same password again: ") == password:
            return password
        terminal.out("The two were not the same. Try again.")
    raise Cancelled


def _pick(conn: sqlite3.Connection, terminal: Terminal) -> dict:
    show(conn, terminal)
    username = _ask(terminal, "Username (Enter alone cancels): ")
    user = users.find_for_login(conn, username)
    if user is None:
        terminal.out(f"There is no user '{username}'.")
        raise Cancelled
    return user


# ---------------------------------------------------------------- the four commands


def show(conn: sqlite3.Connection, terminal: Terminal) -> None:
    rows = users.list_users(conn)
    if not rows:
        terminal.out("There is no user yet.")
    for user in rows:
        state = "" if user["is_active"] else ", deactivated"
        terminal.out(f"  {user['username']:<20} {ROLE_NAMES.get(user['role'], user['role'])}{state}   {user['display_name']}")


def create(conn: sqlite3.Connection, terminal: Terminal) -> None:
    """A «مدیر» who types their own password. Viewers are made in the app (Users), by a manager."""
    username = _ask(terminal, "Username (Latin letters, no spaces; Enter alone cancels): ")
    if users.find_for_login(conn, username) is not None:
        terminal.out(f"There is already a user '{username}'. To give them a new password use: password")
        raise Cancelled
    name = _ask(terminal, "Name shown in the app: ")
    password = _new_password(terminal, username)
    users.add_user_with_password(conn, username, name, users.MANAGER, password)
    terminal.out(f"DONE. '{username}' is a manager and can log in now.")


def password(conn: sqlite3.Connection, terminal: Terminal) -> None:
    user = _pick(conn, terminal)
    if not user["is_active"]:
        terminal.out(f"'{user['username']}' is deactivated: a manager must reactivate them in the app (Users) as well.")
    new = _new_password(terminal, user["username"])
    users.set_password(conn, user["id"], new, operation="reset_user_password")
    sessions.unlock(conn, user["username"])
    terminal.out(f"DONE. '{user['username']}' has a new password; they were logged out everywhere.")


def unlock(conn: sqlite3.Connection, terminal: Terminal) -> None:
    username = _pick(conn, terminal)["username"]
    forgotten = sessions.unlock(conn, username)
    terminal.out(f"DONE. {forgotten} wrong tries forgotten; '{username}' can try again now." if forgotten
                 else f"'{username}' was not locked.")


COMMANDS = {"create": create, "password": password, "unlock": unlock, "list": show}
MENU = (("1", "create", "Make a manager"), ("2", "password", "Give a user a new password"),
        ("3", "unlock", "Unlock a user after too many wrong passwords"), ("4", "list", "List the users"))


def run(command: str, conn: sqlite3.Connection, terminal: Terminal) -> int:
    try:
        COMMANDS[command](conn, terminal)
        return 0
    except Cancelled:
        terminal.out("Cancelled. Nothing was changed.")
    except AppError as exc:
        terminal.out(f"REFUSED: {exc}. Nothing was changed.")
        if exc.code == ErrorCode.USERNAME_INVALID:
            terminal.out("Example: sara or sara.k")
    except sqlite3.OperationalError as exc:
        terminal.out(f"The database is busy ({exc}). Try again in a moment.")
    return 1


def menu(conn: sqlite3.Connection, terminal: Terminal) -> int:
    code = 0
    while True:
        terminal.out("")
        if not users.any_users(conn):
            terminal.out("Nobody can log in yet. Choose 1 to make the first manager.")
        for key, _, text in MENU:
            terminal.out(f"  {key}  {text}")
        choice = terminal.ask("Your choice (Enter alone ends): ").strip()
        if not choice:
            return code
        command = next((name for key, name, _ in MENU if key == choice), None)
        if command is None:
            terminal.out("Type one of the numbers.")
            continue
        code = run(command, conn, terminal)


def main(argv: list[str] | None = None, terminal: Terminal | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    terminal = terminal or Terminal()
    parser = argparse.ArgumentParser(prog="python -m tools.users", description="Make a manager, reset a password, unlock.")
    parser.add_argument("--db", help="the database file (default: the one the app uses)")
    parser.add_argument("command", nargs="?", choices=sorted(COMMANDS), help="without one: a menu")
    args = parser.parse_args(argv)
    try:
        path = database(args.db)
    except StartError as exc:
        terminal.out(str(exc))
        return exc.code
    terminal.out(f"Database: {path}")
    set_cli_actor("users")
    conn = get_connection(str(path))
    try:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'users'").fetchone() is None:
            terminal.out("This database has no users yet: start the app once with this version (start-rebel.cmd), then come back.")
            return 2
        return run(args.command, conn, terminal) if args.command else menu(conn, terminal)
    except (EOFError, KeyboardInterrupt):
        terminal.out("\nCancelled.")
        return 1
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
