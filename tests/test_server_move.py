"""tools/server/move.py: to the server and back, on real databases in temporary folders. The app, the integrity check and SSH are played; the server
behind that SSH restores what it was really sent. Both ways were also walked for real (docs/RUNNING-server.md). The shop laptop's own part of the
move is tests/test_old_laptop.py."""

import hashlib
import io
import json
import shutil
import subprocess
import sys
import tarfile
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from db.connection import PROJECT_ROOT, init_db
from tests.test_server_backup import make, names
from tools.server import move, restore
from tools.update_app import context, log

LOST = 255  # ssh's own exit code


def checksum(path: Path) -> str:
    return f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n"


class Laptop(move.Laptop):
    def __init__(self, root: Path):
        super().__init__(root=root, env={}, out=lambda text: self.lines.append(text), ask=lambda prompt: self.answer, run=self.play,
                         which=lambda name: name, sleep=lambda s: None)
        self.lines, self.commands, self.home = [], [], root.parent / "server-home"
        self.running, self.answer, self.integrity_result, self.start_code = True, "BACK", (0, "OK\n"), 0
        self.now, self.checked_files, self.to_server = lambda: datetime(2026, 12, 28, 13, 40), [], False
        self.scp_code, self.restore_code, self.close_code, self.on_server, self.closed = 0, 0, 0, root.parent / "server.db", False
        self.home.mkdir()

    text = property(lambda self: "\n".join(self.lines))

    # the app here
    def app_info(self):
        return {"pid": 5, "port": 8000} if self.running else None

    image_of = lambda self, pid: "python.exe"  # noqa: E731
    app_is_ours = lambda self, info: True  # noqa: E731
    other_server = db_lock_problem = lambda self: None

    def integrity(self, db):
        self.checked_files.append(Path(db))
        return self.integrity_result

    def migrate(self, db):
        init_db(db)
        return 0, ""

    # the server
    def play(self, command, cwd=None, stdout=None, **_):
        self.commands.append(command)
        assert self.to_server or not self.running, "nothing is fetched while somebody can still enter something here"
        if command[0] == "scp":
            if self.scp_code == 0:
                for name in command[2:-1]:
                    shutil.copy(Path(cwd) / name, self.home)
            return SimpleNamespace(returncode=self.scp_code)
        if "rebel-restore" in command[-1]:
            (sent,) = self.home.glob("daily-*.db")
            if "--check" not in command[-1]:
                assert (self.home / f"{sent.name}.sha256").read_text() == checksum(sent)
            if self.restore_code == 0 and "--check" not in command[-1]:
                shutil.copy(sent, self.on_server)
            for uploaded in self.home.iterdir():
                uploaded.unlink()
            return SimpleNamespace(returncode=self.restore_code)
        self.closed = self.close_code != 1
        return SimpleNamespace(returncode=self.close_code, stdout=self.sent if self.close_code == 0 else b"")

    @property
    def sent(self) -> bytes:
        data, out = self.on_server.read_bytes(), io.BytesIO()
        name = "daily-2026-12-28-101500.db"
        with tarfile.open(fileobj=out, mode="w") as tar:
            for member, content in ((name, data), (name + ".sha256", f"{hashlib.sha256(data).hexdigest()}  {name}\n".encode())):
                info = tarfile.TarInfo(member)
                info.size = len(content)
                tar.addfile(info, io.BytesIO(content))
        return out.getvalue()


@pytest.fixture
def laptop(tmp_path, monkeypatch):
    ctx = Laptop(tmp_path / "shop")
    shutil.copytree(PROJECT_ROOT / "migrations", ctx.root / "migrations")
    make(ctx.db, "from the laptop")

    def stop(self):
        self.running = False
        return 0

    def start(self, no_browser):
        self.running = self.start_code == 0
        return self.start_code

    monkeypatch.setattr(context.Ctx, "stop_app", stop)
    monkeypatch.setattr(context.Ctx, "_start", start)
    return ctx


def run(laptop, *args, answer="BACK") -> int:
    laptop.answer, laptop.to_server = answer, "--back" not in args
    laptop.lines.clear()
    return move.main([str(arg) for arg in args], laptop)


@pytest.fixture
def backup(tmp_path) -> Path:
    """What close-old-laptop.cmd left on the shop laptop's desktop, brought to this PC."""
    path = make(tmp_path / "rebel-move-2026-12-28-133702" / "daily-2026-12-28-133657.db", "from the shop")
    path.with_name(path.name + ".sha256").write_text(checksum(path))
    return path


@pytest.fixture
def moved(laptop):
    """The laptop with the shop's data after the move: closed, and the server works with what it had."""
    shutil.copy(laptop.db, laptop.on_server)
    laptop.running = False
    laptop.moved.write_text(json.dumps({"state": "done", "at": "2026-12-28 13:37", "host": "rebel", "backup": "daily-2026-12-28-133657.db"}))
    return laptop


def marker(laptop) -> bool:
    return laptop.moved.exists()


# ------------------------------------------------------------------ to the server


def test_the_move_puts_the_shop_s_backup_on_the_server(laptop, backup):
    before = laptop.db.read_bytes()
    assert run(laptop, "--file", backup) == 0, laptop.text
    assert names(laptop.on_server) == ["from the shop"]
    assert "Backup made     2026-12-28 13:36   (3 minutes ago)" in laptop.text and "Newest invoice" in laptop.text and "Last change" in laptop.text
    assert "NOT FROM JUST NOW" not in laptop.text and "MOVED in" in laptop.text and "rebel-users create" in laptop.text
    assert "rm -f daily-" in laptop.commands[-1][-1]  # nothing stays in the folder where it was uploaded
    # this PC has nothing to do with it: its app runs on, its data was not read, and it is not marked as moved
    assert laptop.running and laptop.db.read_bytes() == before and not marker(laptop) and laptop.checked_files == [backup]


@pytest.mark.parametrize("args", [[], ["--rehearse"]])
def test_without_a_file_it_only_explains(laptop, args):
    laptop.db.unlink()
    assert run(laptop, *args) == 1 and not laptop.commands and not laptop.checked_files and not laptop.db.exists()
    assert "never sent" in laptop.text and '--file "' in laptop.text and "close-old-laptop.cmd" in laptop.text


def test_the_data_of_this_pc_is_refused(laptop):
    own = laptop.db.parent / "backups" / "daily-2026-12-28-133000.db"
    own.parent.mkdir()
    shutil.copy(laptop.db, own)
    own.with_name(own.name + ".sha256").write_text(checksum(own))
    for file in (laptop.db, own):
        assert run(laptop, "--file", file) == 1 and run(laptop, "--file", file, "--rehearse") == 1 and "this PC's own data" in laptop.text
    assert not laptop.commands and not laptop.checked_files


@pytest.mark.parametrize("trouble, says", [
    ("no file", "There is no file"), ("renamed", "not the name of a backup"), ("no checksum", "Both files"), ("damaged", "does not match its checksum"),
    ("integrity", "integrity check"), ("not a database", "not a healthy database"), ("scp", "did not reach the server"), ("restore", "NOT MOVED"),
])
def test_when_something_goes_wrong_nothing_changes_and_it_says_what_to_do(laptop, backup, trouble, says):
    beside = backup.with_name(backup.name + ".sha256")
    if trouble == "no file":
        backup.unlink()
    if trouble == "renamed":
        backup = backup.rename(backup.with_name("daily-2026-12-28-133657 (1).db"))
    if trouble == "no checksum":
        beside.unlink()
    if trouble == "damaged":
        backup.write_bytes(backup.read_bytes()[:-1] + b"x")
    if trouble == "not a database":
        backup.write_bytes(b"a photo")
        beside.write_text(checksum(backup))
    if trouble == "integrity":
        laptop.integrity_result = (1, "FAIL the stock\n")
    laptop.scp_code, laptop.restore_code = int(trouble == "scp"), int(trouble == "restore")
    assert run(laptop, "--file", backup) in (1, 2)
    assert says in laptop.text and "The shop laptop stays closed" in laptop.text and not laptop.on_server.exists()
    assert bool(laptop.commands) == (trouble in ("scp", "restore"))


def test_an_old_backup_is_pointed_out(laptop, backup):
    laptop.now = lambda: datetime(2026, 12, 29, 15, 0)
    assert run(laptop, "--file", backup) == 0 and "(25 hours ago)" in laptop.text and "NOT FROM JUST NOW" in laptop.text


@pytest.mark.parametrize("code, says", [(LOST, "rebel-status"), (143, "rebel-status"), (3, "rebel-status"), (2, "may not run")])
def test_when_nobody_knows_how_it_ended_it_does_not_say_that_nothing_changed(laptop, backup, code, says):
    laptop.restore_code = code
    assert run(laptop, "--file", backup) == 2 and says in laptop.text and "Nothing was changed" not in laptop.text and "MOVED in" not in laptop.text


@pytest.mark.parametrize("with_checksum", [True, False])
def test_the_rehearsal_changes_nothing(laptop, backup, with_checksum):
    if not with_checksum:  # any backup of the shop laptop will do
        backup.with_name(backup.name + ".sha256").unlink()
    laptop.now = lambda: datetime(2026, 12, 29, 15, 0)
    before = laptop.db.read_bytes()
    assert run(laptop, "--file", backup, "--rehearse") == 0, laptop.text
    assert "REHEARSED" in laptop.text and "Last change" in laptop.text and "NOT FROM JUST NOW" not in laptop.text
    assert "rebel-restore --check daily-" in laptop.commands[-1][-1] and not laptop.on_server.exists() and not list(laptop.home.iterdir())
    assert laptop.running and laptop.db.read_bytes() == before and not marker(laptop)
    laptop.restore_code = 1
    assert run(laptop, "--file", backup, "--rehearse") == 1 and "THE REHEARSAL FAILED" in laptop.text


def test_it_waits_for_an_unfinished_update(laptop, backup):
    log.write_state(laptop.logs, {"step": 7, "pid": 1, "restarted": False})
    assert run(laptop, "--file", backup) == 1 and run(laptop, "--back") == 1 and laptop.running and not laptop.commands


# ------------------------------------------------------------------ and back


def test_back_brings_what_was_entered_on_the_server(moved):
    laptop = moved
    make(laptop.on_server, "entered on the server")
    assert run(laptop, "--back") == 0, laptop.text
    assert names(laptop.db) == ["from the laptop", "entered on the server"]
    assert laptop.running and laptop.closed and not marker(laptop)
    (kept,) = (laptop.db.parent / restore.KEPT).glob("*.db")
    assert names(kept) == ["from the laptop"]
    assert "--send " + max(p.name for p in (PROJECT_ROOT / "migrations").glob("0*.sql")) in laptop.commands[-1][-1]


@pytest.mark.parametrize("trouble", ["answer", "refused", "connection", "torn", "changed", "integrity", "does not start"])
def test_when_the_way_back_goes_wrong_nobody_works_with_old_data(moved, trouble, monkeypatch):
    laptop = moved
    before = laptop.db.read_bytes()
    make(laptop.on_server, "entered on the server")
    laptop.close_code = {"refused": 1, "connection": LOST}.get(trouble, 0)
    if trouble == "integrity":
        laptop.integrity_result = (1, "FAIL the stock\n")
    sent = laptop.sent
    if trouble == "torn":
        monkeypatch.setattr(Laptop, "sent", sent[:len(sent) // 2])
    if trouble == "changed":
        monkeypatch.setattr(Laptop, "sent", sent.replace(b"entered on the server", b"entered 0n the server"))
    if trouble == "does not start":
        laptop.start_code = 1
    assert run(laptop, "--back", answer="no" if trouble == "answer" else "BACK") in (1, 2)
    assert laptop.db.read_bytes() == before and not laptop.running and marker(laptop)
    assert laptop.closed == (trouble not in ("answer", "refused"))
    assert ("sudo rebel-close --open" in laptop.text) == laptop.closed, laptop.text
    assert not restore.folder_of(laptop).exists()


@pytest.mark.parametrize("closed_by_the_mark", [True, False])  # False: an old laptop that was undone and updated first
def test_back_without_the_server_from_a_copy(moved, tmp_path, closed_by_the_mark):
    laptop = moved
    if not closed_by_the_mark:
        laptop.moved.unlink()
    commands = len(laptop.commands)
    copy = make(tmp_path / "copies" / "daily-2026-12-28-061500.db", "from the copy")
    copy.with_name(copy.name + ".sha256").write_text("0" * 64 + f"  {copy.name}\n")
    assert run(laptop, "--back", "--file", str(copy)) == 1 and "checksum" in laptop.text
    copy.with_name(copy.name + ".sha256").write_text(f"{hashlib.sha256(copy.read_bytes()).hexdigest()}  {copy.name}\n")
    assert run(laptop, "--back", "--file", str(copy), answer="no") == 1 and marker(laptop) == closed_by_the_mark
    assert run(laptop, "--back", "--file", str(copy)) == 0
    assert names(laptop.db) == ["from the copy"] and laptop.running and not marker(laptop) and len(laptop.commands) == commands


def test_back_before_anything_was_entered(laptop):
    assert run(laptop, "--back", "--as-it-was") == 1 and "was not moved" in laptop.text
    laptop.moved.write_text("{}")
    laptop.running = False
    before = laptop.db.read_bytes()
    assert run(laptop, "--back", "--as-it-was") == 0
    assert laptop.db.read_bytes() == before and laptop.running and not marker(laptop) and "sudo rebel-close" in laptop.text


# ------------------------------------------------------------------ the laptop stays closed


def test_an_update_of_the_laptop_after_the_move_closes_the_app_again(tmp_path):
    calls = []
    ctx = context.Ctx(root=tmp_path, out=lambda text: None)
    ctx._start = lambda no_browser: calls.append(("start", no_browser)) or 0
    ctx.stop_app = lambda: calls.append("stop") or 0
    assert ctx.start_app() == 0 and calls == [("start", False)]
    (tmp_path / "data").mkdir()
    ctx.moved.write_text("{}")
    calls.clear()
    assert ctx.start_app() == 0 and calls == [("start", True), "stop"]


def test_git_does_not_see_the_mark_of_the_move():
    """An untracked file would stop every update of the laptop."""
    assert f"data/{context.MOVED}" in (PROJECT_ROOT / ".gitignore").read_text().split()


@pytest.mark.skipif(sys.platform != "win32", reason="runs the Windows .cmd files")
@pytest.mark.parametrize("moved, practice, starts", [(False, False, True), (True, False, False), (True, True, True)])
def test_start_refuses_after_the_move_but_opens_a_practice_copy(tmp_path, monkeypatch, moved, practice, starts):
    monkeypatch.delenv("REBEL_DB", raising=False)
    if practice:
        monkeypatch.setenv("REBEL_DB", str(tmp_path / "practice.db"))
    (tmp_path / "data").mkdir()
    if moved:
        (tmp_path / "data" / context.MOVED).write_text("{}")
    shutil.copy(PROJECT_ROOT / "start-rebel.cmd", tmp_path)
    done = subprocess.run(["cmd", "/c", r".\start-rebel.cmd"], cwd=tmp_path, input=b"\n", capture_output=True, timeout=60)
    text = done.stdout.decode("utf-8", "replace")
    assert ("The Python environment was not found" in text) == starts and ("back-to-laptop.cmd" in text) == (not starts), text


@pytest.mark.parametrize("name, call", [("move-to-server.cmd", b"-m tools.server.move %*"), ("back-to-laptop.cmd", b"-m tools.server.move --back %*")])
def test_the_double_click_files(name, call):
    launcher = (PROJECT_ROOT / name).read_bytes()
    assert call in launcher and b'cd /d "%~dp0"' in launcher and b"\n" not in launcher.replace(b"\r\n", b"")


def test_the_server_closes_only_for_a_laptop_that_can_read_its_data():
    script = (PROJECT_ROOT / "server" / "files" / "rebel-close").read_text(encoding="utf-8")
    refusal, closing = script.index("Update the laptop first"), script.index("systemctl disable -q rebel;")
    assert refusal < closing < script.index("/usr/local/sbin/rebel-backup ||")
    restores = (PROJECT_ROOT / "server" / "files" / "rebel-restore").read_text(encoding="utf-8")
    # in the part that goes on when the connection breaks, or the app would be gone after the next restart of the server
    assert "systemctl enable -q rebel;" in restores.split("--apply-now)")[1].split(";;")[0]
