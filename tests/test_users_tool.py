"""python -m tools.users and python -m tools.backup: no login, hidden typing, nothing secret printed, the audit actor."""

import os
import subprocess
import sys

import pytest

from db import sessions, users
from db.backup import backups_dir_for, list_backups
from db.connection import PROJECT_ROOT, get_connection, init_db
from db.errors import AppError
from tools.backup.__main__ import main as backup_main
from tools.users.__main__ import Terminal, main

PASSWORD = "copper-lamp-47"


class Typed(Terminal):
    """Answers in order; `lines` is everything printed or asked."""

    def __init__(self, *answers, hidden=()):
        self.answers, self.hidden, self.lines = list(answers), list(hidden), []
        super().__init__(out=self.lines.append, ask=lambda q: self._next(self.answers, q), ask_hidden=lambda q: self._next(self.hidden, q))

    def _next(self, source, question):
        self.lines.append(question)
        if not source:
            raise EOFError
        return source.pop(0)

    @property
    def text(self):
        return "\n".join(self.lines)


@pytest.fixture
def path():
    path = os.environ["REBEL_DB"]  # a temp file (conftest)
    init_db(path)
    return path


@pytest.fixture
def conn(path):
    conn = get_connection(path)
    yield conn
    conn.close()


def test_the_first_manager_from_the_menu_can_log_in(path, conn):
    terminal = Typed("1", "amir", "امیر نمونه", "4", "", hidden=[PASSWORD, PASSWORD])
    assert main([], terminal) == 0
    assert "Nobody can log in yet" in terminal.text and path in terminal.text and PASSWORD not in terminal.text
    token = sessions.login(conn, "amir", PASSWORD, "10.0.0.1")
    user = sessions.session_user(conn, token)
    assert (user["role"], user["must_change_password"]) == ("MANAGER", 0)
    assert conn.execute("SELECT DISTINCT actor FROM audit_log WHERE entity_type = 'users'").fetchall()[0][0] == "cli:users"


def test_a_weak_or_mistyped_password_is_asked_again(path, conn):
    terminal = Typed("amir", "امیر", hidden=["short", PASSWORD, "something-else", PASSWORD, PASSWORD])
    assert main(["create"], terminal) == 0
    assert "too weak" in terminal.text and "not the same" in terminal.text
    assert users.any_users(conn)


@pytest.mark.parametrize("answers, hidden", [
    (("",), ()), (("amir", "امیر"), ("",)), (("amir", "امیر"), ("short",) * 3), (("amir",), ()), (("two words", "x"), (PASSWORD, PASSWORD)),
])
def test_a_cancelled_or_refused_creation_makes_nobody(path, conn, answers, hidden):
    assert main(["create"], Typed(*answers, hidden=hidden)) == 1
    assert not users.any_users(conn)


def test_a_forgotten_password_and_a_lock(path, conn):
    users.add_user_with_password(conn, "amir", "امیر", "MANAGER", PASSWORD)
    token = sessions.login(conn, "amir", PASSWORD, "10.0.0.1")

    def lock():
        for _ in range(5):
            with pytest.raises(AppError):
                sessions.login(conn, "amir", "wrong-password", "10.0.0.1")

    lock()
    terminal = Typed("AMIR")
    assert main(["unlock"], terminal) == 0 and "5 wrong tries forgotten" in terminal.text
    sessions.login(conn, "amir", PASSWORD, "10.0.0.1")
    lock()
    conn.execute("UPDATE users SET password_changed_at = '2026-01-01 00:00:00'")  # the log shows it by its moment (seconds)
    assert main(["password"], Typed("amir", hidden=["silver-door-88", "silver-door-88"])) == 0
    assert sessions.session_user(conn, token) is None  # logged out everywhere
    assert sessions.login(conn, "amir", "silver-door-88", "10.0.0.1")  # and not locked any more
    row = conn.execute("SELECT operation, actor FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
    assert tuple(row) == ("reset_user_password", "cli:users")


def test_the_list_and_an_unknown_name(path, conn):
    users.add_user_with_password(conn, "amir", "امیر", "MANAGER", PASSWORD)
    terminal = Typed()
    assert main(["list"], terminal) == 0 and "amir" in terminal.text and "manager" in terminal.text and "scrypt" not in terminal.text
    assert main(["password"], Typed("nobody")) == 1
    assert main(["create"], Typed("AMIR")) == 1


def test_no_database_or_an_old_one_is_explained(tmp_path):
    terminal = Typed()
    assert main(["--db", str(tmp_path / "missing.db"), "list"], terminal) == 2 and "start-rebel.cmd" in terminal.text
    empty = tmp_path / "old.db"
    get_connection(str(empty)).close()
    empty.touch()
    terminal = Typed()
    assert main(["--db", str(empty), "list"], terminal) == 2 and "start the app once" in terminal.text


def test_a_password_cannot_be_given_on_the_command_line(path):
    with pytest.raises(SystemExit):
        main(["create", "--password", PASSWORD], Typed())


def test_the_backup_tool_needs_no_server_and_no_login(path):
    lines = []
    assert backup_main([], lines.append) == 0
    made = list_backups(backups_dir_for(path))
    assert len(made) == 1 and made[0]["name"] in "\n".join(lines) and path in "\n".join(lines)
    assert backup_main(["--db", path + ".missing"], lines.append) == 2


def test_the_cmd_file_opens_the_menu():
    text = (PROJECT_ROOT / "users-rebel.cmd").read_bytes()
    assert b"\r\n" in text and b"\n" not in text.replace(b"\r\n", b"") and b"-m tools.users %*" in text


@pytest.mark.skipif(sys.platform != "win32", reason="runs the Windows .cmd file")
def test_the_cmd_file_runs(path):
    done = subprocess.run(["cmd", "/c", r".\users-rebel.cmd", "list"], cwd=PROJECT_ROOT, input=b"\n", capture_output=True, timeout=60)
    assert done.returncode == 0 and b"There is no user yet." in done.stdout, done.stdout + done.stderr
