"""tools/server/move.py: to the server and back, on real databases in temporary folders. The laptop's app, the integrity check and SSH are played;
the server behind that SSH restores what it was really sent. Both ways were also walked for real (docs/RUNNING-server.md)."""

import hashlib
import io
import json
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from db.connection import PROJECT_ROOT, init_db
from tests.test_server_backup import make, names
from tools.server import move, restore
from tools.update_app import context, log

LOST = 255  # ssh's own exit code


class Laptop(move.Laptop):
    def __init__(self, root: Path):
        super().__init__(root=root, env={}, out=lambda text: self.lines.append(text), ask=lambda prompt: self.answer, run=self.play,
                         which=lambda name: name, sleep=lambda s: None)
        self.lines, self.commands, self.home = [], [], root.parent / "server-home"
        self.running, self.answer, self.integrity_result, self.start_code = True, "MOVE", (0, "OK\n"), 0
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
        return self.integrity_result

    def migrate(self, db):
        init_db(db)
        return 0, ""

    # the server
    def play(self, command, cwd=None, stdout=None, **_):
        self.commands.append(command)
        assert not self.running, "nothing is sent while somebody can still enter something"
        if command[0] == "scp":
            if self.scp_code == 0:
                for name in command[2:-1]:
                    shutil.copy(Path(cwd) / name, self.home)
            return SimpleNamespace(returncode=self.scp_code)
        if "rebel-restore" in command[-1]:
            (sent,) = self.home.glob("daily-*.db")
            line = (self.home / f"{sent.name}.sha256").read_text()
            assert line == f"{hashlib.sha256(sent.read_bytes()).hexdigest()}  {sent.name}\n"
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


def run(laptop, *args, answer=None) -> int:
    laptop.answer = answer or ("BACK" if "--back" in args else "MOVE")
    laptop.lines.clear()
    return move.main(list(args), laptop)


def marker(laptop) -> str | None:
    return json.loads(laptop.moved.read_text(encoding="utf-8"))["state"] if laptop.moved.exists() else None


# ------------------------------------------------------------------ to the server


def test_the_move_brings_the_data_over_and_closes_the_laptop(laptop):
    before = laptop.db.read_bytes()
    assert run(laptop) == 0, laptop.text
    assert names(laptop.on_server) == ["from the laptop"] and laptop.db.read_bytes() == before
    assert marker(laptop) == "done" and not laptop.running
    assert "Newest invoice" in laptop.text and "MOVED in" in laptop.text
    assert len(list((laptop.db.parent / move.SENT).glob("daily-*.db"))) == 1
    assert "rm -f daily-" in laptop.commands[-1][-1]  # nothing stays in the folder where it was uploaded


def test_the_old_data_can_not_replace_the_new(laptop):
    assert run(laptop) == 0
    commands = len(laptop.commands)
    assert run(laptop) == 1 and "OLD" in laptop.text and run(laptop, "--rehearse") == 1
    assert len(laptop.commands) == commands


@pytest.mark.parametrize("trouble", ["answer", "integrity", "backup", "scp", "restore"])
def test_when_something_goes_wrong_the_laptop_goes_on(laptop, trouble, monkeypatch):
    before = laptop.db.read_bytes()
    if trouble == "integrity":
        laptop.integrity_result = (1, "FAIL the stock\n")
    if trouble == "backup":
        monkeypatch.setattr(laptop, "make_backup", lambda folder, keep: (_ for _ in ()).throw(OSError("disk full")))
    laptop.scp_code, laptop.restore_code = int(trouble == "scp"), int(trouble == "restore")
    assert run(laptop, answer="no" if trouble == "answer" else None) in (1, 2)
    assert marker(laptop) is None and laptop.db.read_bytes() == before and not laptop.on_server.exists()
    assert laptop.running == (trouble == "answer") and ("start-rebel.cmd opens it again" in laptop.text) == (trouble != "answer")


@pytest.mark.parametrize("code", [LOST, 143, 3])  # the connection, the server going down, a restore that was cut off
def test_when_nobody_knows_how_it_ended_the_laptop_stays_closed_until_somebody_looked(laptop, code):
    laptop.restore_code = code
    assert run(laptop) == 2 and marker(laptop) == "started" and "rebel-status" in laptop.text
    laptop.restore_code = 0
    assert run(laptop) == 0 and marker(laptop) == "done"


def test_the_rehearsal_changes_nothing_and_leaves_no_copy(laptop, monkeypatch):
    monkeypatch.setattr(laptop, "run", lambda command, **kw: laptop.commands.append(command) or SimpleNamespace(returncode=0))
    before = laptop.db.read_bytes()
    assert run(laptop, "--rehearse", answer="nobody is asked") == 0
    assert laptop.running and marker(laptop) is None and laptop.db.read_bytes() == before and "REHEARSED" in laptop.text
    assert "rebel-restore --check daily-" in laptop.commands[-1][-1]
    assert not (laptop.db.parent / move.REHEARSAL).exists() and not (laptop.db.parent / "backups").exists()


def test_it_waits_for_an_unfinished_update(laptop):
    log.write_state(laptop.logs, {"step": 7, "pid": 1, "restarted": False})
    assert run(laptop) == 1 and run(laptop, "--back") == 1 and laptop.running and not laptop.commands


# ------------------------------------------------------------------ and back


def test_back_brings_what_was_entered_on_the_server(laptop):
    run(laptop)
    make(laptop.on_server, "entered on the server")
    assert run(laptop, "--back") == 0, laptop.text
    assert names(laptop.db) == ["from the laptop", "entered on the server"]
    assert laptop.running and laptop.closed and marker(laptop) is None
    (kept,) = (laptop.db.parent / restore.KEPT).glob("*.db")
    assert names(kept) == ["from the laptop"]
    assert "--send " + max(p.name for p in (PROJECT_ROOT / "migrations").glob("0*.sql")) in laptop.commands[-1][-1]
    assert run(laptop) == 0  # and to the server again, another day


@pytest.mark.parametrize("trouble", ["answer", "refused", "connection", "torn", "changed", "integrity", "does not start"])
def test_when_the_way_back_goes_wrong_nobody_works_with_old_data(laptop, trouble, monkeypatch):
    run(laptop)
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
    assert run(laptop, "--back", answer="no" if trouble == "answer" else None) in (1, 2)
    assert laptop.db.read_bytes() == before and not laptop.running and marker(laptop) == "done"
    assert laptop.closed == (trouble not in ("answer", "refused"))
    assert ("sudo rebel-close --open" in laptop.text) == laptop.closed, laptop.text
    assert not restore.folder_of(laptop).exists()


def test_back_without_the_server_from_a_copy_on_this_pc(laptop, tmp_path):
    run(laptop)
    commands = len(laptop.commands)
    copy = make(tmp_path / "copies" / "daily-2026-12-28-061500.db", "from the copy")
    copy.with_name(copy.name + ".sha256").write_text("0" * 64 + f"  {copy.name}\n")
    assert run(laptop, "--back", "--file", str(copy)) == 1 and "checksum" in laptop.text
    copy.with_name(copy.name + ".sha256").write_text(f"{hashlib.sha256(copy.read_bytes()).hexdigest()}  {copy.name}\n")
    assert run(laptop, "--back", "--file", str(copy), answer="no") == 1 and marker(laptop) == "done"
    assert run(laptop, "--back", "--file", str(copy)) == 0
    assert names(laptop.db) == ["from the copy"] and laptop.running and marker(laptop) is None and len(laptop.commands) == commands


def test_back_before_anything_was_entered(laptop):
    assert run(laptop, "--back", "--as-it-was") == 1 and "was not moved" in laptop.text
    run(laptop)
    before = laptop.db.read_bytes()
    assert run(laptop, "--back", "--as-it-was") == 0
    assert laptop.db.read_bytes() == before and laptop.running and marker(laptop) is None and "sudo rebel-close" in laptop.text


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
