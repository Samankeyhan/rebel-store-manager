"""tools/server/update.py and send_update.py. git, the bundle, the database, the backup and the restore are real, in a temporary folder;
systemd, activate.sh and the integrity / migration processes are scripted. The shell scripts around it were tried on a real Ubuntu
(docs/RUNNING-server.md); here their fixed parts are only compared with each other."""

import hashlib
import json
import re
import sqlite3
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from db.connection import PROJECT_ROOT, init_db
from tools.server import send_update, update
from tools.server.make_release import Ctx as ReleaseCtx
from tools.server.make_release import github_name
from tools.update_app import log as logmod
from tools.update_app.errors import CannotRun

SERVER = PROJECT_ROOT / "server"
OK = (0, "OK\n")


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git(cwd: Path, *args: str) -> str:
    settings = ["-c", "user.name=t", "-c", "user.email=t@example.test", "-c", "core.autocrlf=false", "-c", "init.defaultBranch=main"]
    return subprocess.run(["git", *settings, *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class PowerCut(BaseException):
    """Nothing in the updater may catch this, as nothing catches a real one."""


class Server(update.ServerCtx):
    """A server in a folder: home/app, home/releases, home/venvs. `cut` / `fail` name the point where the power goes / the step breaks."""

    def __init__(self, home: Path, old: str, new: str):
        super().__init__(root=home / "app", env={}, out=lambda text: self.lines.append(text), sleep=lambda s: None, proc=home / "proc")
        self.run, self.sync = self._run, lambda: self.calls.append("sync")
        self.lines, self.calls = [], []
        self.old, self.new = old, new
        self.active, self.broken_start = True, False
        self.cut = self.fail = None
        self.integrity_results = [OK, OK]
        self.used = old  # the version whose packages and screens are in use
        self.pid = 100

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    @property
    def head(self) -> str:
        return git(self.root, "rev-parse", "HEAD")

    def _point(self, name: str) -> None:
        self.calls.append(name)
        if self.cut == name:
            self.cut = None
            raise PowerCut

    def _run(self, args, **kwargs):
        def result(code=0, out=""):
            return SimpleNamespace(returncode=code, stdout=out, stderr="")

        if args[0] == "git":
            if args[1] in ("archive", "clean"):
                return subprocess.run(args, **kwargs)
            assert args[1:3] == ["-c", "core.fsync=all"]
            if args[3] == "pull" and self.fail == "pull":
                (self.root / "code.txt").write_bytes(b"half of the new")  # a pull that broke half-way
                (self.root / "migrations").mkdir(exist_ok=True)
                (self.root / "migrations" / "999_new.sql").write_bytes(b"-- new")  # the old app must never find this
                self._point("pull")
                return result(1)
            if args[3] == "pull" and self.cut == "pull":
                (self.root / ".git" / "index.lock").write_bytes(b"")
            if args[3] in ("pull", "reset"):
                self._point(args[3])
            done = subprocess.run(args, **kwargs)
            if args[3] == "reset":
                self._point("after reset")
            return done
        if args[0] == "bash":
            version = Path(args[1]).parent.name
            self._point(f"activate {'old' if version == self.old else 'new'}")
            if self.fail == "activate" and version == self.new:
                return result(1, "the screens in the release belong to another version.")
            self.used = version
            return result()
        if args[0] == "systemctl":
            return result(0, f"ActiveState={'active' if self.active else 'inactive'}\nSubState=running\nMainPID=7\n")
        if args[:3] == ["sudo", "-n", "/usr/bin/systemctl"]:
            self._point(args[3])
            if args[3] == "start":
                self.active = not (self.broken_start and self.head == self.new)
            elif args[3] == "stop":
                self.active = False
            return result()
        assert args[0] == "sudo", args
        return result(0, "RuntimeError: cannot start")

    def healthy(self):
        return self.active

    def other_server(self):
        return None

    def integrity(self, db):
        self._point("integrity")
        return self.integrity_results.pop(0)

    def migrate(self, db):
        conn = sqlite3.connect(db)
        conn.execute("CREATE TABLE half_done (id INTEGER)")
        conn.commit()
        conn.close()
        self._point("migrate")
        return (1, "MIGRATION FAILED: no such table") if self.fail == "migrate" else (0, "APPLIED 999_new.sql\nMIGRATION OK\n")


@pytest.fixture
def server(tmp_path) -> Server:
    source, home = tmp_path / "source", tmp_path / "srv"
    (source / "migrations").mkdir(parents=True)
    (source / "server").mkdir()
    (source / ".gitignore").write_text("data/\n.venv\n")
    (source / "code.txt").write_text("old")
    (source / "server" / "requirements.lock").write_text("a")
    git(source, "init", "-q")
    git(source, "add", "-A")
    git(source, "commit", "-qm", "old")
    old = git(source, "rev-parse", "HEAD")
    (home / "releases").mkdir(parents=True)
    bundle = home / "releases" / "repo.bundle"
    git(source, "bundle", "create", "-q", str(bundle), "main")
    git(home, "-c", "core.autocrlf=false", "clone", "-q", "--branch", "main", str(bundle), "app")
    git(home / "app", "config", "core.autocrlf", "false")
    (source / "code.txt").write_text("new")
    (source / "server" / "requirements.lock").write_text("b")
    (source / "migrations" / "999_new.sql").write_text("-- new")
    git(source, "add", "-A")
    git(source, "commit", "-qm", "a better version")
    new = git(source, "rev-parse", "HEAD")
    git(source, "bundle", "create", "-q", str(bundle), "main")
    for commit in (old, new):
        (home / "releases" / commit).mkdir()
        (home / "releases" / commit / "activate.sh").write_text("")
    python = home / "app" / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_bytes(b"")
    (home / "app" / "data").mkdir()
    init_db(str(home / "app" / "data" / "shop.db"))
    return Server(home, old, new)


def run(server, *args) -> int:
    return update.main(list(args) or ["--run"], server)


def assert_as_before(server, database: str | None) -> None:
    """The old version runs, whole, and nothing is left that would stop the next update."""
    assert server.head == server.old and server.used == server.old and server.active
    assert git(server.root, "status", "--porcelain") == "" and (server.root / "code.txt").read_text() == "old"
    assert not logmod.state_exists(server.logs)
    if database:
        assert sha(server.db) == database


def pre_update(server) -> Path:
    (found,) = (server.db.parent / "backups" / "pre-update").glob("daily-*.db")
    return found


# ---------------------------------------------------------------- a good update


def test_a_good_update_runs_the_steps_in_order_and_writes_everything_before_the_app_starts(server):
    assert run(server) == 0
    assert server.calls == ["integrity", "stop", "pull", "activate new", "migrate", "integrity", "sync", "reset-failed", "start", "sync"]
    assert server.head == server.new == server.used and server.active and not logmod.state_exists(server.logs)
    assert "Updated to" in server.text and pre_update(server).is_file()


def test_the_plan_says_what_comes_and_changes_nothing(server):
    assert run(server, "--plan", server.new) == 0
    assert "a better version" in server.text and "999_new.sql" in server.text
    assert server.head == server.old and server.calls == ["sync"]


def test_the_same_version_and_an_older_one_are_told_apart(server):
    assert run(server, "--plan", server.old) == update.UP_TO_DATE and "Already up to date" in server.text
    assert run(server) == 0
    assert run(server, "--plan", server.old) == 1 and "older than the version in use" in server.text


def test_no_update_without_the_way_back(server):
    (server.releases / server.old / "activate.sh").unlink()
    assert run(server, "--plan", server.new) == 1 and "could not be undone" in server.text


# ---------------------------------------------------------------- failures: the previous version comes back


@pytest.mark.parametrize("step, broken", [(5, "pull"), (6, "activate"), (7, "migrate"), (8, "integrity"), (9, "start")])
def test_a_failure_at_every_step_goes_back(server, step, broken):
    server.fail = broken
    if broken == "integrity":
        server.integrity_results = [OK, (1, "FAIL  e. Unit costs\n")]
    server.broken_start = broken == "start"
    before = sha(server.db) if step == 5 else None
    assert run(server) == 1
    assert f"FAILED at step {step}/9" in server.text and "Rolled back to" in server.text
    assert_as_before(server, before or sha(pre_update(server)))
    if step == 9:
        assert "RuntimeError: cannot start" in server.text  # the reason is shown
        assert server.calls.index("stop", server.calls.index("start")) < server.calls.index("reset")  # never restored under a running app
    server.fail, server.broken_start, server.integrity_results = None, False, [OK, OK]
    next(iter((server.db.parent / "backups" / "pre-update").glob("daily-*.db"))).unlink()
    assert run(server) == 0 and server.head == server.new  # and the next, good one goes in


# ---------------------------------------------------------------- the power goes


@pytest.mark.parametrize("cut, step", [("stop", 3), ("pull", 5), ("activate new", 6), ("migrate", 7), ("reset-failed", 9), ("start", 9)])
def test_a_power_cut_at_every_step_is_undone_by_recover(server, cut, step):
    server.cut = cut
    with pytest.raises(PowerCut):
        run(server)
    assert logmod.read_state(server.logs)["step"] == step
    server.active, server.pid = False, 200  # the server started again; the app was kept down
    assert run(server, "--recover") == 0
    assert_as_before(server, sha(pre_update(server)) if step > 5 else None)


@pytest.mark.parametrize("cut", ["reset", "after reset", "activate old", "start"])
def test_a_second_power_cut_in_the_middle_of_the_rollback(server, cut):
    server.fail, server.cut = "migrate", cut
    with pytest.raises(PowerCut):
        run(server)
    (server.root / ".git" / "refs" / "heads" / "main.lock").write_bytes(b"")
    server.active, server.pid = False, 200
    assert run(server, "--recover") == 0
    assert_as_before(server, sha(pre_update(server)))


def test_an_update_that_had_finished_is_not_undone(server):
    assert run(server) == 0
    logmod.write_state(server.logs, {"step": 9, "restarted": True, "pid": 100, "old_head": server.old})
    server.pid, server.active = 200, False
    assert run(server, "--recover") == 0
    assert server.head == server.new and server.active and not logmod.state_exists(server.logs)


def test_a_new_update_does_not_start_over_an_unfinished_one(server):
    logmod.write_state(server.logs, {"step": 7, "restarted": False, "pid": 100, "old_head": server.old})
    server.pid = 200
    assert run(server) == 1 and "sudo rebel-update --recover" in server.text and "stop" not in server.calls
    assert ".venv\\Scripts" not in server.text


def test_only_a_living_updater_counts_as_running(server):
    folder = server.proc / "42"
    folder.mkdir(parents=True)
    (folder / "cmdline").write_bytes(b"python\0-m\0uvicorn\0")
    assert not server.process_alive(42) and not server.process_alive(43)
    (folder / "cmdline").write_bytes(b"python\0-m\0tools.server.update\0--run\0")
    assert server.process_alive(42)


# ---------------------------------------------------------------- the incoming version on a copy


def test_the_incoming_version_is_tried_with_its_own_packages(server, tmp_path):
    folder = tmp_path / "incoming"
    (folder / "server").mkdir(parents=True)
    (folder / "server" / "requirements.lock").write_bytes(b"b")
    seen = []
    server.run = lambda args, **kwargs: seen.append((args, kwargs["env"])) or SimpleNamespace(returncode=0, stdout="", stderr="")
    server.integrity_in(folder, tmp_path / "x.db", 5)
    ((args, env),) = seen
    assert args[0] == str(server.root.parent / "venvs" / hashlib.sha256(b"b").hexdigest()[:12] / "bin" / "python")
    assert env["PYTHONPATH"] == str(folder) and env["REBEL_DB"] == str(tmp_path / "x.db")
    assert server.python == str(server.venv_python)


def test_a_wrong_installed_check_is_cleared_by_the_incoming_version(server, monkeypatch):
    server.integrity_results = [(1, "PASS  a. Database health\nFAIL  e. Unit costs\n"), OK]
    tried = []
    monkeypatch.setattr(Server, "_run_in", lambda self, folder, db, module, timeout: tried.append((folder, db, module)) or OK)
    assert run(server) == 0 and server.head == server.new
    assert [module for _, _, module in tried] == ["tools.integrity_check", "tools.update_app.migrate", "tools.integrity_check"]
    assert all(db != server.db and not folder.exists() for folder, db, _ in tried)


def test_a_rehearsal_changes_nothing_and_leaves_nothing(server):
    before, real, seen = sha(server.db), server.run, []

    def spy(args, **kwargs):
        if "tools.update_app" in args:
            seen.append((args, Path(kwargs["cwd"])))
            assert Path(args[-1]).is_file() and (Path(kwargs["cwd"]) / "migrations" / "999_new.sql").is_file()
            return SimpleNamespace(returncode=1, stdout="REHEARSAL FAILED", stderr="")
        return real(args, **kwargs)

    server.run = spy
    assert run(server, "--rehearse") == 1 and "REHEARSAL FAILED" in server.text
    ((args, cwd),) = seen
    assert "venvs" in args[0] and not cwd.exists() and sha(server.db) == before and server.head == server.old
    assert "stop" not in server.calls


# ---------------------------------------------------------------- the files around it


def test_sudo_allows_exactly_what_the_updater_asks(server):
    rules = (SERVER / "files" / "sudoers").read_text(encoding="utf-8").replace("\\\n", " ")
    allowed = {" ".join(c.split()) for c in rules.split("NOPASSWD:")[1].split(",")}
    asked = []
    server.run = lambda args, **kwargs: asked.append(args) or SimpleNamespace(returncode=1, stdout="", stderr="")
    server.start_app()
    server.stop_app()
    assert {" ".join(a[2:]) for a in asked if a[0] == "sudo"} == allowed
    assert "NoNewPrivileges=yes" in (SERVER / "files" / "rebel.service").read_text(encoding="utf-8")


def test_the_scripts_agree_on_the_lock_and_the_state_file(server):
    texts = {n: (SERVER / n).read_text(encoding="utf-8") for n in ("setup.sh", "files/rebel-update", "files/rebel-may-start", "files/rebel-recover.service", "files/rebel.service")}
    for name in ("setup.sh", "files/rebel-update", "files/rebel-may-start"):
        assert "/run/rebel-update.lock" in texts[name], name
    state = "/data/logs/" + logmod.STATE_FILE
    for name in ("setup.sh", "files/rebel-may-start", "files/rebel-recover.service"):
        assert state in texts[name], name
    logmod.write_state(server.logs, {"restarted": True})
    assert '"restarted": true' in (server.logs / logmod.STATE_FILE).read_text()  # what the scripts look for
    assert "ExecCondition=+/usr/local/lib/rebel/may-start" in texts["files/rebel.service"]


def test_the_recovery_puts_the_old_code_back_before_it_runs_from_it():
    """A real power cut left 0 bytes in a module that the recovery itself imports (tried on Ubuntu, a reset in the middle of git pull)."""
    command = (SERVER / "files" / "rebel-update").read_text(encoding="utf-8")
    for name in ("recover_now", "undo_now"):
        body = command.split(f"{name}() {{", 1)[1].split("\n}\n", 1)[0]
        assert body.index("lock") < body.index("make_whole") < body.index("updater --recover"), name
    body = command.split("make_whole() {")[1].split("\n}")[0]
    order = [body.index(part) for part in ("api/health", "systemctl stop", "reset -q --hard", "git clean -ffdq -e /data/", "activate.sh")]
    assert order == sorted(order)
    assert '"old_head": "' in body and '"old_head": "' in json.dumps({"old_head": "x"}, indent=1)


@pytest.mark.parametrize("url, name", [("https://github.com/some-one/a.shop", "some-one/a.shop"), ("git@github.com:x/y.git", "x/y"), ("/srv/x", "")])
def test_the_release_names_its_repository_on_github(url, name):
    ctx = ReleaseCtx()
    ctx.git = lambda *args, **kwargs: url
    assert github_name(ctx) == name


# ---------------------------------------------------------------- server-update.cmd


@pytest.fixture
def pc(tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / "f").write_text("x")
    git(tmp_path, "add", "f")
    git(tmp_path, "commit", "-qm", "x")
    ctx = send_update.Ctx(root=tmp_path, which=lambda name: name)
    ctx.lines, ctx.sent, ctx.codes = [], [], {"scp": 0, "ssh": 0}
    ctx.say = ctx.lines.append

    def fake(args, **kwargs):
        if args[0] == "git":
            return subprocess.run(args, **kwargs)
        ctx.sent.append((args, kwargs.get("cwd")))
        return SimpleNamespace(returncode=ctx.codes[args[0]])

    ctx.run = fake
    (tmp_path / "dist").mkdir()
    ctx.release = tmp_path / "dist" / f"rebel-release-2026-01-02-{git(tmp_path, 'rev-parse', 'HEAD')[:8]}.tar"
    return ctx


def test_the_release_of_main_is_sent_and_started(pc):
    (pc.root / "dist" / "rebel-release-2026-01-03-00000000.tar").write_bytes(b"another version")
    assert send_update.main([], pc) == 1 and not pc.sent and "make-release.cmd" in "".join(pc.lines)
    pc.release.write_bytes(b"x")
    assert send_update.main([], pc) == 0
    name = pc.release.name
    assert pc.sent == [(["scp", name, f"rebel:{name}"], str(pc.release.parent)), (["ssh", "-t", "rebel", f"sudo rebel-update {name}"], None)]


def test_what_the_server_says_is_passed_on(pc):
    pc.release.write_bytes(b"x")
    pc.codes["ssh"] = 1
    assert send_update.main([str(pc.release), "--trial", "--host", "test"], pc) == 1
    assert pc.sent[-1][0] == ["ssh", "-t", "test", f"sudo rebel-update --trial {pc.release.name}"]
    pc.codes["ssh"] = 255
    assert send_update.main([], pc) == 2 and "--show" in "".join(pc.lines)
    pc.sent.clear()
    pc.codes["scp"] = 1
    assert send_update.main([], pc) == 2 and len(pc.sent) == 1


@pytest.mark.parametrize("args", [["notes.tar"], ["--host", "-oProxyCommand=x"], ["--host", "a b"]])
def test_strange_names_are_refused(pc, args):
    pc.release.write_bytes(b"x")
    (pc.root / "notes.tar").write_bytes(b"x")
    code = send_update.main([str(pc.root / a) if a.endswith(".tar") else a for a in args] if args[0] != "--host" else [f"--host={args[1]}"], pc)
    assert code == 1 and not pc.sent


def test_the_plan_refuses_a_bundle_with_another_version(server):
    with pytest.raises(CannotRun):
        update.plan(server, git(server.root, "commit-tree", "HEAD^{tree}", "-m", "x"))


def test_the_launcher_calls_the_tool():
    launcher = (PROJECT_ROOT / "server-update.cmd").read_bytes()
    assert b"-m tools.server.send_update %*" in launcher and b"\n" not in launcher.replace(b"\r\n", b"")
    assert json.dumps("rebel") and re.search(rb"exit /b %CODE%", launcher)
